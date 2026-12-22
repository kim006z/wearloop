"""The WearLoop product logic, independent of Flask and of the network client."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

from . import cpe
from .clothsy import ClothsyError, TryOnJob
from .store import Store, new_id, now_iso

JPEG_MAGIC = b"\xff\xd8"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class TryOnProvider(Protocol):
    """What the service needs from a try-on backend (real API, or a local mock)."""

    def upload_image(self, content: bytes, content_type: str | None = None) -> str: ...

    def run_sync(
        self,
        person_image_id: str,
        garment_url: str | None,
        title: str,
        consent: bool = True,
        **kwargs,
    ) -> TryOnJob: ...

    def download_result(self, url: str) -> bytes: ...


@dataclass
class RenderResult:
    look: dict
    cached: bool = False


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _image_extension(content: bytes) -> str:
    if content[:8] == PNG_MAGIC:
        return ".png"
    return ".jpg"


class WearLoopService:
    def __init__(self, store: Store, provider: TryOnProvider, media_dir: str, target_cpe: float = cpe.DEFAULT_TARGET_CPE):
        self.store = store
        self.provider = provider
        self.media_dir = media_dir
        self.target_cpe = target_cpe
        os.makedirs(media_dir, exist_ok=True)
        # The shopper's own photo copy lives next to (not inside) the served media
        # folder: it is kept only so an expired upload id can be refreshed silently.
        self.photo_path = os.path.join(os.path.dirname(os.path.abspath(media_dir)), "shopper_photo.jpg")
        self.poll_interval = float(os.environ.get("WEARLOOP_POLL_INTERVAL", 2.5))
        self.poll_timeout = float(os.environ.get("WEARLOOP_POLL_TIMEOUT", 1800))
        self._active: set[str] = set()
        self._active_lock = threading.Lock()

    # -- profile -------------------------------------------------------
    def set_person_photo(self, content: bytes, content_type: str | None) -> dict:
        image_id = self.provider.upload_image(content, content_type)
        try:
            with open(self.photo_path, "wb") as fh:
                fh.write(content)
        except OSError:  # pragma: no cover - read-only disk
            pass
        record = {
            "id": new_id("photo"),
            "image_id": image_id,
            "size": len(content),
            "content_type": content_type or "",
            "expires_at": self._upload_expiry(),
            "reuploads": 0,
        }
        self.store.put("photos", record)
        return record

    def _upload_expiry(self) -> str:
        last = getattr(self.provider, "last_upload", None) or {}
        if last.get("expiresAt"):
            return str(last["expiresAt"])
        return (_utcnow() + timedelta(hours=24)).replace(microsecond=0).isoformat()

    def person_photo(self) -> dict | None:
        photos = self.store.list("photos")
        return photos[0] if photos else None

    def fresh_photo(self) -> dict | None:
        """The shopper's photo, re-uploaded if its 24 h image id has expired."""
        photo = self.person_photo()
        if not photo:
            return None
        expires = _parse_iso(photo.get("expires_at"))
        if expires is not None and expires > _utcnow():
            return photo
        if not os.path.exists(self.photo_path):
            return photo  # nothing to re-upload with; the API will say image_expired
        with open(self.photo_path, "rb") as fh:
            content = fh.read()
        image_id = self.provider.upload_image(content, photo.get("content_type") or "image/jpeg")
        updated = self.store.update(
            "photos",
            photo["id"],
            image_id=image_id,
            expires_at=self._upload_expiry(),
            reuploads=int(photo.get("reuploads") or 0) + 1,
        )
        return updated or photo

    # -- wardrobe ------------------------------------------------------
    def add_item(self, payload: dict, garment: tuple[bytes, str | None] | None = None) -> dict:
        name = (payload.get("name") or "").strip()
        if not name:
            raise ValueError("name is required")
        category = payload.get("category") or "top"
        if category not in cpe.CATEGORIES:
            raise ValueError(f"category must be one of {', '.join(cpe.CATEGORIES)}")
        price = float(payload.get("price") or 0)
        if price < 0:
            raise ValueError("price must be zero or more")
        wears = int(payload.get("wears") or 0)
        if wears < 0:
            raise ValueError("wears must be zero or more")
        item_id = new_id("item")
        garment_image_id = (payload.get("garment_image_id") or "").strip()
        garment_file = ""
        if garment is not None:
            content, content_type = garment
            garment_image_id = self.provider.upload_image(content, content_type)
            garment_file = self._store_garment_thumb(item_id, content)
        item = {
            "id": item_id,
            "name": name,
            "category": category,
            "colour": (payload.get("colour") or "").strip(),
            "price": price,
            "wears": wears,
            "garment_url": (payload.get("garment_url") or "").strip(),
            "garment_image_id": garment_image_id,
            "garment_file": garment_file,
            "slug": cpe.slug(name),
        }
        return self.store.put("items", item)

    def _store_garment_thumb(self, item_id: str, content: bytes) -> str:
        name = f"garment_{item_id}{_image_extension(content)}"
        try:
            with open(os.path.join(self.media_dir, name), "wb") as fh:
                fh.write(content)
        except OSError:  # pragma: no cover
            return ""
        return name

    def attach_garment_image(self, item_id: str, content: bytes, content_type: str | None) -> dict | None:
        """Upload a photo of the piece itself (POST /images) and store its id."""
        item = self.store.get("items", item_id)
        if not item:
            return None
        image_id = self.provider.upload_image(content, content_type)
        name = self._store_garment_thumb(item_id, content)
        return self.store.update("items", item_id, garment_image_id=image_id, garment_file=name)


    def add_wear(self, item_id: str, count: int = 1) -> dict | None:
        item = self.store.get("items", item_id)
        if not item:
            return None
        wears = int(item.get("wears") or 0) + max(0, int(count))
        return self.store.update("items", item_id, wears=wears, cost_per_wear=cpe.cost_per_wear(item["price"], wears))

    def wardrobe(self) -> dict:
        items = self.store.list("items")
        for item in items:
            item["cost_per_wear"] = cpe.cost_per_wear(item.get("price") or 0, int(item.get("wears") or 0))
            item["wears_to_target"] = cpe.wears_to_target(
                item.get("price") or 0, int(item.get("wears") or 0), self.target_cpe
            )
            item["has_garment_image"] = bool(item.get("garment_url") or item.get("garment_image_id"))
            item["garment_thumb"] = ("/media/" + item["garment_file"]) if item.get("garment_file") else ""
        return {"items": items, "summary": cpe.wardrobe_value(items, self.target_cpe)}

    # -- try-on --------------------------------------------------------
    def prepare_look(self, item_id: str, force: bool = False) -> tuple[RenderResult, dict, dict]:
        """Validate, return a cached look when there is one, else create a pending look."""
        item = self.store.get("items", item_id)
        if not item:
            raise ValueError("unknown item")
        photo = self.fresh_photo()
        if not photo:
            raise ValueError("upload your photo first")

        existing = [lk for lk in self.store.list("looks") if lk.get("item_id") == item_id]
        for look in existing:
            if look.get("status") == "success" and look.get("result_path") and not force:
                return RenderResult(look=look, cached=True), item, photo

        if not (item.get("garment_url") or item.get("garment_image_id")):
            raise ValueError("item has no garment image URL")

        look = {
            "id": new_id("look"),
            "item_id": item_id,
            "item_name": item["name"],
            "status": "processing",
            "approved": False,
            "cost_per_wear": cpe.cost_per_wear(item.get("price") or 0, int(item.get("wears") or 0)),
            "started_at": now_iso(),
            "started_epoch": time.time(),
        }
        self.store.put("looks", look)
        return RenderResult(look=look, cached=False), item, photo

    def _call_provider(self, photo: dict, item: dict) -> TryOnJob:
        """Start the job. Real client: POST /tryons (returns at once). Simple providers: blocking."""
        kwargs = {}
        if item.get("garment_image_id"):
            kwargs["garment_image_id"] = item["garment_image_id"]
        title = item["name"]
        garment_url = item.get("garment_url") or None
        if hasattr(self.provider, "create_tryon"):
            return self.provider.create_tryon(photo["image_id"], garment_url, title, consent=True, **kwargs)
        return self.provider.run_sync(photo["image_id"], garment_url, title, consent=True, **kwargs)

    def _mark_failed(self, look_id: str, code: str, message: str, started: float | None = None) -> None:
        fields: dict = {"status": "failed", "error": code, "error_message": message}
        if started is not None:
            fields["latency_ms"] = int((time.monotonic() - started) * 1000)
        self.store.update("looks", look_id, **fields)

    def execute_look(self, look: dict, item: dict, photo: dict) -> dict:
        """Run the try-on and persist the result. Marks the look failed on any error."""
        started = time.monotonic()
        try:
            job = self._call_provider(photo, item)
        except ClothsyError as exc:
            self._mark_failed(look["id"], exc.code, exc.message, started)
            raise

        if job.id and job.id != "sync":
            # Record the API job id straight away so a restart can pick the poll back up.
            self.store.update("looks", look["id"], tryon_id=job.id)

        if not job.finished and hasattr(self.provider, "poll"):
            base_polls = int(look.get("polls") or 0)

            def on_tick(tick: TryOnJob, waited: float) -> None:
                # polls accumulate across polling sessions (e.g. after a restart)
                self.store.update("looks", look["id"], polls=base_polls + tick.polls, waited_s=int(waited))

            try:
                job = self.provider.poll(
                    job.id, interval=self.poll_interval, timeout=self.poll_timeout, on_tick=on_tick
                )
            except ClothsyError as exc:
                self._mark_failed(look["id"], exc.code, exc.message, started)
                raise

        latency_ms = int((time.time() - float(look.get("started_epoch") or time.time())) * 1000)
        if not job.finished:
            # Still pending on the API side when the wait ran out: leave the record
            # resumable (it carries tryon_id) rather than throwing the job away.
            self.store.update("looks", look["id"], status="processing", waited_s=latency_ms // 1000)
            raise ClothsyError("timeout", "try-on is still pending on the Clothsy API")
        if not job.succeeded or not job.result_url:
            self._mark_failed(look["id"], job.status or "failed", job.error or "try-on did not finish", started)
            raise ClothsyError("server_error", "try-on did not finish")

        content = self.provider.download_result(job.result_url)
        path = os.path.join(self.media_dir, f"{look['id']}{_image_extension(content)}")
        with open(path, "wb") as fh:
            fh.write(content)  # written as-is: keeps the API's embedded AI label
        return self.store.update(
            "looks",
            look["id"],
            status="success",
            result_path=path,
            result_url=job.result_url,
            latency_ms=latency_ms,
            tryon_id=job.id,
            polls=job.polls,
        )

    def resume_pending_looks(self) -> list[str]:
        """After a restart, keep polling looks that were left processing (they have tryon_id)."""
        if not hasattr(self.provider, "get_tryon"):
            return []
        resumed: list[str] = []
        for look in self.store.list("looks"):
            if look.get("status") == "processing" and look.get("tryon_id"):
                if self._claim(look["id"]):
                    thread = threading.Thread(
                        target=self._resume_look_safely, args=(look["id"],), daemon=True, name=f"wearloop-resume-{look['id']}"
                    )
                    thread.start()
                    resumed.append(look["id"])
        return resumed

    def _claim(self, look_id: str) -> bool:
        with self._active_lock:
            if look_id in self._active:
                return False
            self._active.add(look_id)
            return True

    def _release(self, look_id: str) -> None:
        with self._active_lock:
            self._active.discard(look_id)

    def _resume_look_safely(self, look_id: str) -> None:
        try:
            look = self.store.get("looks", look_id)
            if not look or look.get("status") != "processing":
                return
            job = TryOnJob(id=str(look["tryon_id"]), status="pending")
            base_polls = int(look.get("polls") or 0)

            def on_tick(tick: TryOnJob, waited: float) -> None:
                self.store.update("looks", look_id, polls=base_polls + tick.polls, waited_s=int(waited))

            job = self.provider.poll(job.id, interval=self.poll_interval, timeout=self.poll_timeout, on_tick=on_tick)
            if not job.finished:
                self.store.update("looks", look_id, status="processing")
                return
            if not job.succeeded or not job.result_url:
                self._mark_failed(look_id, job.status, job.error or "try-on did not finish")
                return
            content = self.provider.download_result(job.result_url)
            path = os.path.join(self.media_dir, f"{look_id}{_image_extension(content)}")
            with open(path, "wb") as fh:
                fh.write(content)
            self.store.update(
                "looks", look_id, status="success", result_path=path, result_url=job.result_url,
                latency_ms=int((time.time() - float(look.get("started_epoch") or time.time())) * 1000), polls=job.polls,
            )
        except ClothsyError as exc:
            self._mark_failed(look_id, exc.code, exc.message)
        finally:
            self._release(look_id)

    def render_look(self, item_id: str, force: bool = False) -> RenderResult:
        """Synchronous render: waits for the result and returns the finished look."""
        prepared, item, photo = self.prepare_look(item_id, force)
        if prepared.cached:
            return prepared
        self.execute_look(prepared.look, item, photo)
        return RenderResult(look=self.store.get("looks", prepared.look["id"]) or prepared.look)

    def start_look(self, item_id: str, force: bool = False) -> RenderResult:
        """Start a render in the background; the caller polls look_status() for progress."""
        prepared, item, photo = self.prepare_look(item_id, force)
        if prepared.cached:
            return prepared
        if self._claim(prepared.look["id"]):
            thread = threading.Thread(
                target=self._run_look_safely,
                args=(prepared.look, item, photo),
                daemon=True,
                name=f"wearloop-{prepared.look['id']}",
            )
            thread.start()
        return prepared

    def _run_look_safely(self, look: dict, item: dict, photo: dict) -> None:
        try:
            self.execute_look(look, item, photo)
        except ClothsyError:
            pass  # already recorded on the look record
        except Exception as exc:  # pragma: no cover - defensive
            self.store.update("looks", look["id"], status="failed", error="server_error", error_message=str(exc))
        finally:
            self._release(look["id"])

    def look_status(self, look_id: str) -> dict | None:
        return self.store.get("looks", look_id)

    def approve_look(self, look_id: str, approved: bool = True) -> dict | None:
        """A person signs off on each render before it is saved to the wardrobe."""
        return self.store.update("looks", look_id, approved=approved, approved_at=now_iso() if approved else None)

    def looks(self) -> list[dict]:
        return cpe.rank_looks(self.store.list("looks"))

    # -- before you buy ------------------------------------------------
    def purchase_check(self, payload: dict) -> dict:
        name = (payload.get("name") or "").strip()
        if not name:
            raise ValueError("name is required")
        price = float(payload.get("price") or 0)
        candidate = {
            "name": name,
            "category": payload.get("category") or "top",
            "colour": (payload.get("colour") or "").strip(),
        }
        items = self.store.list("items")
        overlaps = cpe.find_overlaps(candidate, items)
        verdict = cpe.purchase_verdict(price, overlaps, self.target_cpe)
        record = {
            "id": new_id("check"),
            "candidate": candidate,
            "price": price,
            "overlaps": [o.__dict__ for o in overlaps],
            "verdict": verdict,
        }
        self.store.put("checks", record)
        return record
