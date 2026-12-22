"""Clothsy AI try-on client.

Server-side only. The API key is read from the environment and never leaves the
process; nothing here is rendered into a template.

Docs: https://clothsyai.fabricvton.com/docs/api/
"""

from __future__ import annotations

import os
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import requests

BASE_URL = "https://api.clothsyai.fabricvton.com/api/v1"
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_TITLE_CHARS = 120
ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png"}

# Canonical codes the caller branches on. The API sends SCREAMING_CASE codes;
# API_CODE_MAP folds them into these short names.
RETRYABLE = {"rate_limited", "server_error", "timeout"}
FATAL = {
    "invalid_request",
    "unauthorized",
    "insufficient_credits",
    "not_found",
    "consent_required",
    "person_photo_rejected",
    "garment_rejected",
    "image_rejected",
    "image_too_large",
    "unsupported_image",
    "image_expired",
}
TERMINAL_STATUSES = {"success", "failed", "canceled", "cancelled"}
RETRYABLE_HTTP = {429, 500, 502, 503}

# API error code -> canonical code used across WearLoop.
API_CODE_MAP = {
    "INVALID_API_KEY": "unauthorized",
    "INSUFFICIENT_CREDITS": "insufficient_credits",
    "CONSENT_REQUIRED": "consent_required",
    "RATE_LIMITED": "rate_limited",
    "NOT_FOUND": "not_found",
    "INTERNAL_ERROR": "server_error",
    "START_FAILED": "server_error",
    "UNAVAILABLE": "server_error",
    "PERSON_PHOTO_REJECTED": "person_photo_rejected",
    "GARMENT_REJECTED": "garment_rejected",
    "IMAGE_REJECTED": "image_rejected",
    "IMAGE_TOO_LARGE": "image_too_large",
    "UNSUPPORTED_IMAGE": "unsupported_image",
    "INVALID_IMAGE_ID": "image_expired",
    "INVALID_IMAGE_URL": "invalid_request",
    "IMAGE_DOWNLOAD_FAILED": "invalid_request",
    "MISSING_IDEMPOTENCY_KEY": "invalid_request",
    "METHOD_NOT_ALLOWED": "invalid_request",
}

IDEMPOTENCY_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")


class ClothsyError(RuntimeError):
    """An error returned by the Clothsy API or raised while talking to it."""

    def __init__(self, code: str, message: str = "", status: int | None = None, api_code: str | None = None):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code
        self.message = message
        self.status = status
        self.api_code = api_code

    @property
    def retryable(self) -> bool:
        return self.code in RETRYABLE

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "status": self.status, "api_code": self.api_code}


@dataclass
class TryOnJob:
    id: str
    status: str
    result_url: Optional[str] = None
    error: Optional[str] = None
    raw: dict[str, Any] = field(default_factory=dict)
    polls: int = 0

    @property
    def finished(self) -> bool:
        return self.status in TERMINAL_STATUSES

    @property
    def succeeded(self) -> bool:
        return self.status == "success" and bool(self.result_url)


def validate_image(content: bytes, content_type: str | None) -> tuple[str, bytes]:
    """Reject images the API would reject, before spending a request or a credit."""
    if not content:
        raise ClothsyError("invalid_request", "empty image")
    if len(content) > MAX_IMAGE_BYTES:
        raise ClothsyError("image_too_large", "image larger than 4 MB")
    if content_type and content_type.split(";")[0].strip().lower() not in ALLOWED_CONTENT_TYPES:
        raise ClothsyError("unsupported_image", f"unsupported content type {content_type}")
    head = content[:8]
    if head[:2] == b"\xff\xd8":
        return "image/jpeg", content
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", content
    raise ClothsyError("unsupported_image", "not a JPEG or PNG")


def new_idempotency_key() -> str:
    return str(uuid.uuid4())


class ClothsyClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = BASE_URL,
        session: requests.Session | None = None,
        timeout: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
        max_attempts: int = 3,
    ):
        self.api_key = api_key or os.environ.get("CLOTHSY_API_KEY", "")
        if not self.api_key:
            raise ClothsyError("unauthorized", "CLOTHSY_API_KEY is not set")
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.timeout = timeout
        self._sleep = sleep
        self.max_attempts = max_attempts
        # Set by upload_image so the caller can record when the id expires.
        self.last_upload: dict[str, Any] | None = None

    # -- low level -----------------------------------------------------
    def _request_with_status(self, method: str, path: str, **kwargs: Any) -> tuple[int, dict[str, Any]]:
        url = f"{self.base_url}{path}"
        headers = {"Authorization": f"Bearer {self.api_key}"}
        extra_headers = kwargs.pop("headers", None)
        if extra_headers:
            headers.update(extra_headers)
        timeout = kwargs.pop("timeout", self.timeout)
        delay = 1.0
        resp = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                resp = self.session.request(method, url, headers=headers, timeout=timeout, **kwargs)
            except requests.Timeout as exc:
                if attempt == self.max_attempts:
                    raise ClothsyError("timeout", str(exc)) from exc
                self._sleep(delay)
                delay *= 2
                continue
            except requests.RequestException as exc:  # pragma: no cover - network path
                if attempt == self.max_attempts:
                    raise ClothsyError("server_error", str(exc)) from exc
                self._sleep(delay)
                delay *= 2
                continue
            if resp.status_code in RETRYABLE_HTTP and attempt < self.max_attempts:
                # Honour Retry-After when the API sends one, otherwise back off 1s, 2s, 4s...
                retry_after = _retry_after_seconds(resp)
                self._sleep(retry_after if retry_after is not None else delay)
                delay *= 2
                continue
            break
        assert resp is not None
        if resp.status_code >= 400:
            code, message, api_code = _parse_error(resp)
            raise ClothsyError(code, message, resp.status_code, api_code)
        try:
            data = resp.json()
        except ValueError:  # pragma: no cover - defensive
            data = {}
        return resp.status_code, data if isinstance(data, dict) else {}

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        return self._request_with_status(method, path, **kwargs)[1]

    # -- endpoints -----------------------------------------------------
    def upload_image(self, content: bytes, content_type: str | None = None) -> str:
        """POST /images - free, returns an img_... id that lives 24 hours."""
        ctype, content = validate_image(content, content_type)
        suffix = "png" if ctype == "image/png" else "jpg"
        data = self._request(
            "POST",
            "/images",
            files={"file": (f"upload.{suffix}", content, ctype)},
        )
        image_id = data.get("id") or data.get("imageId")
        if not image_id:
            raise ClothsyError("server_error", "upload returned no image id")
        self.last_upload = {"id": str(image_id), "expiresAt": data.get("expiresAt")}
        return str(image_id)

    @staticmethod
    def _idempotency_key(value: str | None) -> str:
        key = value or new_idempotency_key()
        if not IDEMPOTENCY_RE.match(key):
            raise ClothsyError("invalid_request", "Idempotency-Key must be 8-128 letters, digits, _ or -")
        return key

    @staticmethod
    def _tryon_payload(
        person_image_id: str,
        garment_url: str | None,
        title: str,
        consent: bool,
        garment_image_id: str | None = None,
    ) -> dict[str, Any]:
        if not consent:
            raise ClothsyError("consent_required", "the shopper must agree to their photo being processed")
        if not person_image_id:
            raise ClothsyError("invalid_request", "missing person image id")
        payload: dict[str, Any] = {"personImageId": person_image_id}
        if garment_image_id:
            payload["garmentImageId"] = garment_image_id
        elif garment_url:
            if not garment_url.lower().startswith("https://"):
                raise ClothsyError("invalid_request", "garment must be a public https URL or an uploaded id")
            payload["garmentImageUrl"] = garment_url
        else:
            raise ClothsyError("invalid_request", "missing garment image url or id")
        title = (title or "").strip()
        if title:
            payload["title"] = title[:MAX_TITLE_CHARS]
        payload["consent"] = True
        return payload

    def create_tryon(
        self,
        person_image_id: str,
        garment_url: str | None = None,
        title: str = "",
        consent: bool = True,
        *,
        garment_image_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> TryOnJob:
        """POST /tryons - returns straight away with an id to poll."""
        payload = self._tryon_payload(person_image_id, garment_url, title, consent, garment_image_id)
        key = self._idempotency_key(idempotency_key)
        status, data = self._request_with_status(
            "POST", "/tryons", json=payload, headers={"Idempotency-Key": key}
        )
        job_id = data.get("id")
        if not job_id:
            raise ClothsyError("server_error", "create returned no id")
        return TryOnJob(
            id=str(job_id),
            status=str(data.get("status", "pending")),
            error=data.get("message") or data.get("error"),
            raw=data,
        )

    def get_tryon(self, job_id: str) -> TryOnJob:
        data = self._request("GET", f"/tryons/{job_id}")
        return TryOnJob(
            id=str(data.get("id", job_id)),
            status=str(data.get("status", "pending")),
            result_url=data.get("resultUrl") or data.get("result_url"),
            error=data.get("message") or data.get("error"),
            raw=data,
        )

    def run_sync(
        self,
        person_image_id: str,
        garment_url: str | None = None,
        title: str = "",
        consent: bool = True,
        *,
        garment_image_id: str | None = None,
        idempotency_key: str | None = None,
        poll_interval: float = 2.5,
        poll_timeout: float = 900.0,
        on_tick: Callable[[TryOnJob, float], None] | None = None,
    ) -> TryOnJob:
        """POST /tryons/sync - one call that waits ~45 s, then polls if still pending (202)."""
        payload = self._tryon_payload(person_image_id, garment_url, title, consent, garment_image_id)
        key = self._idempotency_key(idempotency_key)
        started = time.monotonic()
        status_code, data = self._request_with_status(
            "POST",
            "/tryons/sync",
            json=payload,
            headers={"Idempotency-Key": key},
            timeout=70,
        )
        job = TryOnJob(
            id=str(data.get("id", "")) or "sync",
            status=str(data.get("status", "success" if data.get("resultUrl") else "pending")),
            result_url=data.get("resultUrl") or data.get("result_url"),
            error=data.get("message") or data.get("error"),
            raw=data,
        )
        if status_code == 202 or (not job.finished and job.id and job.id != "sync"):
            # Still working after the sync wait - carry on by polling (same job id).
            remaining = max(0.0, poll_timeout - (time.monotonic() - started))
            if on_tick:
                on_tick(job, time.monotonic() - started)
            return self.poll(job.id, interval=poll_interval, timeout=remaining, on_tick=on_tick)
        return job

    def poll(
        self,
        job_id: str,
        interval: float = 2.5,
        timeout: float = 900.0,
        on_tick: Callable[[TryOnJob, float], None] | None = None,
    ) -> TryOnJob:
        """Poll every `interval` s until the job finishes or `timeout` seconds pass."""
        started = time.monotonic()
        last = TryOnJob(id=job_id, status="pending")
        polls = 0
        while True:
            last = self.get_tryon(job_id)
            polls += 1
            last.polls = polls
            waited = time.monotonic() - started
            if on_tick:
                on_tick(last, waited)
            if last.finished:
                return last
            if waited + interval > timeout:
                return last
            self._sleep(interval)

    def download_result(self, url: str) -> bytes:
        """Result URLs expire after 24 h, so the caller stores the bytes as-is."""
        try:
            resp = self.session.get(url, timeout=self.timeout)
        except requests.RequestException as exc:  # pragma: no cover - network path
            raise ClothsyError("timeout", str(exc)) from exc
        if resp.status_code >= 400:  # pragma: no cover - network path
            raise ClothsyError("not_found", "result expired or unavailable", resp.status_code)
        return resp.content


def _retry_after_seconds(resp: Any) -> float | None:
    headers = getattr(resp, "headers", None) or {}
    value = headers.get("Retry-After") or headers.get("retry-after")
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return None


def _normalize_code(raw: str | None, status: int) -> tuple[str, str | None]:
    if raw:
        upper = str(raw).upper()
        if upper in API_CODE_MAP:
            return API_CODE_MAP[upper], upper
        return str(raw).lower(), None
    return _status_to_code(status), None


def _parse_error(resp: requests.Response) -> tuple[str, str, str | None]:
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    code, api_code = _normalize_code(body.get("code"), resp.status_code)
    return code, str(body.get("error") or resp.reason or ""), api_code


def _status_to_code(status: int) -> str:
    if status == 401 or status == 403:
        return "unauthorized"
    if status == 402:
        return "insufficient_credits"
    if status == 404:
        return "not_found"
    if status == 413:
        return "image_too_large"
    if status == 422:
        return "invalid_request"
    if status == 429:
        return "rate_limited"
    if status >= 500:
        return "server_error"
    return "invalid_request"
