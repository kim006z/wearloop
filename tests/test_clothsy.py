import json

import pytest

from wearloop import clothsy
from wearloop.clothsy import ClothsyClient, ClothsyError, TryOnJob, validate_image

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 32
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


class FakeResponse:
    def __init__(self, status=200, payload=None, reason="OK", content=b"", headers=None):
        self.status_code = status
        self._payload = payload if payload is not None else {}
        self.reason = reason
        self.content = content
        self.headers = headers or {}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def request(self, method, url, **kwargs):
        self.requests.append((method, url, kwargs))
        return self.responses.pop(0)

    def get(self, url, **kwargs):
        self.requests.append(("GET", url, kwargs))
        return self.responses.pop(0)


# -- image validation ------------------------------------------------------

def test_validate_image_accepts_jpeg():
    ctype, content = validate_image(JPEG, "image/jpeg")
    assert ctype == "image/jpeg" and content == JPEG


def test_validate_image_accepts_png_with_charset():
    ctype, _ = validate_image(PNG, "image/png; charset=binary")
    assert ctype == "image/png"


def test_validate_image_rejects_empty():
    with pytest.raises(ClothsyError) as err:
        validate_image(b"", "image/jpeg")
    assert err.value.code == "invalid_request"


def test_validate_image_rejects_oversize():
    with pytest.raises(ClothsyError) as err:
        validate_image(JPEG + b"0" * clothsy.MAX_IMAGE_BYTES, "image/jpeg")
    assert err.value.code == "image_too_large"


def test_validate_image_rejects_other_types():
    with pytest.raises(ClothsyError) as err:
        validate_image(b"GIF89a" + b"0" * 16, "image/gif")
    assert err.value.code == "unsupported_image"


def test_validate_image_rejects_bytes_that_are_not_an_image():
    with pytest.raises(ClothsyError) as err:
        validate_image(b"hello world", "image/jpeg")
    assert err.value.code == "unsupported_image"


def test_images_just_under_the_limit_pass():
    ctype, _ = validate_image(JPEG + b"0" * (clothsy.MAX_IMAGE_BYTES - len(JPEG)), "image/jpeg")
    assert ctype == "image/jpeg"


# -- error handling --------------------------------------------------------

def test_error_retryable_flag():
    assert ClothsyError("rate_limited").retryable is True
    assert ClothsyError("server_error").retryable is True
    assert ClothsyError("invalid_request").retryable is False
    assert ClothsyError("person_photo_rejected").retryable is False


def test_error_as_dict_includes_api_code():
    err = ClothsyError("person_photo_rejected", "clear photo of one adult", 422, "PERSON_PHOTO_REJECTED")
    assert err.as_dict()["api_code"] == "PERSON_PHOTO_REJECTED"
    assert err.as_dict()["code"] == "person_photo_rejected"


def test_status_to_code_mapping():
    assert clothsy._status_to_code(401) == "unauthorized"
    assert clothsy._status_to_code(402) == "insufficient_credits"
    assert clothsy._status_to_code(404) == "not_found"
    assert clothsy._status_to_code(413) == "image_too_large"
    assert clothsy._status_to_code(429) == "rate_limited"
    assert clothsy._status_to_code(503) == "server_error"
    assert clothsy._status_to_code(422) == "invalid_request"


def test_api_code_map_folds_screaming_case_codes():
    assert clothsy.API_CODE_MAP["INVALID_API_KEY"] == "unauthorized"
    assert clothsy.API_CODE_MAP["INSUFFICIENT_CREDITS"] == "insufficient_credits"
    assert clothsy.API_CODE_MAP["CONSENT_REQUIRED"] == "consent_required"
    assert clothsy.API_CODE_MAP["PERSON_PHOTO_REJECTED"] == "person_photo_rejected"
    assert clothsy.API_CODE_MAP["GARMENT_REJECTED"] == "garment_rejected"
    assert clothsy.API_CODE_MAP["UNAVAILABLE"] == "server_error"


def test_parse_error_falls_back_to_status_code():
    resp = FakeResponse(502, ValueError("not json"), reason="Bad Gateway")
    code, message, api_code = clothsy._parse_error(resp)
    assert code == "server_error" and message == "Bad Gateway" and api_code is None


def test_parse_error_uses_body_code():
    resp = FakeResponse(429, {"error": "slow down", "code": "rate_limited"})
    code, message, _ = clothsy._parse_error(resp)
    assert code == "rate_limited" and message == "slow down"


def test_parse_error_maps_api_screaming_case_code():
    resp = FakeResponse(422, {"error": "Please use a clear photo of one adult person.", "code": "PERSON_PHOTO_REJECTED"})
    code, message, api_code = clothsy._parse_error(resp)
    assert code == "person_photo_rejected"
    assert api_code == "PERSON_PHOTO_REJECTED"
    assert "clear photo" in message


def test_api_error_keeps_api_code_on_exception():
    body = {"error": "no credits", "code": "INSUFFICIENT_CREDITS"}
    session = FakeSession([FakeResponse(402, body)])
    client = ClothsyClient(api_key="k", session=session)
    with pytest.raises(ClothsyError) as err:
        client.create_tryon("img_1", "https://example.com/a.jpg", "jacket")
    assert err.value.code == "insufficient_credits"
    assert err.value.api_code == "INSUFFICIENT_CREDITS"
    assert err.value.status == 402


# -- client basics ---------------------------------------------------------

def test_client_requires_key(monkeypatch):
    monkeypatch.delenv("CLOTHSY_API_KEY", raising=False)
    with pytest.raises(ClothsyError) as err:
        ClothsyClient(api_key="")
    assert err.value.code == "unauthorized"


def test_client_reads_key_from_environment(monkeypatch):
    monkeypatch.setenv("CLOTHSY_API_KEY", "clothsy_live_env")
    client = ClothsyClient(session=FakeSession([]))
    assert client.api_key == "clothsy_live_env"


def test_upload_image_returns_id_and_expiry():
    session = FakeSession([FakeResponse(201, {"id": "img_123", "expiresAt": "2026-12-23T11:08:50.187Z"})])
    client = ClothsyClient(api_key="clothsy_live_test", session=session)
    assert client.upload_image(JPEG, "image/jpeg") == "img_123"
    method, url, kwargs = session.requests[0]
    assert method == "POST" and url.endswith("/images")
    assert kwargs["headers"]["Authorization"] == "Bearer clothsy_live_test"
    assert "file" in kwargs["files"]  # the API's multipart field name
    assert client.last_upload == {"id": "img_123", "expiresAt": "2026-12-23T11:08:50.187Z"}


def test_upload_image_without_id_raises():
    session = FakeSession([FakeResponse(201, {})])
    client = ClothsyClient(api_key="k", session=session)
    with pytest.raises(ClothsyError):
        client.upload_image(JPEG, "image/jpeg")


def test_upload_image_surfaces_api_error():
    body = {"error": "image too large", "code": "IMAGE_TOO_LARGE"}
    session = FakeSession([FakeResponse(413, body)])
    client = ClothsyClient(api_key="k", session=session)
    with pytest.raises(ClothsyError) as err:
        client.upload_image(JPEG, "image/jpeg")
    assert err.value.code == "image_too_large"
    assert "too large" in err.value.message


# -- try-on requests -------------------------------------------------------

def test_create_tryon_requires_consent():
    client = ClothsyClient(api_key="k", session=FakeSession([]))
    with pytest.raises(ClothsyError) as err:
        client.create_tryon("img_1", "https://example.com/a.jpg", "jacket", consent=False)
    assert err.value.code == "consent_required"


def test_create_tryon_requires_https_garment():
    client = ClothsyClient(api_key="k", session=FakeSession([]))
    with pytest.raises(ClothsyError):
        client.create_tryon("img_1", "http://example.com/a.jpg", "jacket")


def test_create_tryon_requires_person_image():
    client = ClothsyClient(api_key="k", session=FakeSession([]))
    with pytest.raises(ClothsyError):
        client.create_tryon("", "https://example.com/a.jpg", "jacket")


def test_create_tryon_returns_job():
    session = FakeSession([FakeResponse(202, {"id": "tryon_1", "status": "pending", "pollUrl": "/api/v1/tryons/tryon_1"})])
    client = ClothsyClient(api_key="k", session=session)
    job = client.create_tryon("img_1", "https://example.com/a.jpg", "Cropped denim jacket")
    assert job.id == "tryon_1" and not job.finished


def test_create_tryon_body_matches_api_contract():
    session = FakeSession([FakeResponse(202, {"id": "tryon_1", "status": "pending"})])
    client = ClothsyClient(api_key="k", session=session)
    client.create_tryon("img_1", "https://example.com/a.jpg", "Cropped denim jacket")
    _method, _url, kwargs = session.requests[0]
    body = kwargs["json"]
    assert body == {
        "personImageId": "img_1",
        "garmentImageUrl": "https://example.com/a.jpg",
        "title": "Cropped denim jacket",
        "consent": True,
    }
    assert "person" not in body and "garment" not in body  # flat fields, not nested


def test_create_tryon_sends_idempotency_key_header():
    session = FakeSession([FakeResponse(202, {"id": "t1", "status": "pending"})])
    client = ClothsyClient(api_key="k", session=session)
    client.create_tryon("img_1", "https://example.com/a.jpg", "jacket")
    key = session.requests[0][2]["headers"]["Idempotency-Key"]
    assert clothsy.IDEMPOTENCY_RE.match(key)


def test_create_tryon_reuses_given_idempotency_key():
    session = FakeSession(
        [
            FakeResponse(503, {"code": "UNAVAILABLE", "error": "busy"}, headers={"Retry-After": "0"}),
            FakeResponse(202, {"id": "t1", "status": "pending"}),
        ]
    )
    client = ClothsyClient(api_key="k", session=session, sleep=lambda _s: None)
    client.create_tryon("img_1", "https://example.com/a.jpg", "jacket", idempotency_key="click-0001")
    first = session.requests[0][2]["headers"]["Idempotency-Key"]
    second = session.requests[1][2]["headers"]["Idempotency-Key"]
    assert first == second == "click-0001"


def test_create_tryon_rejects_short_idempotency_key():
    client = ClothsyClient(api_key="k", session=FakeSession([]))
    with pytest.raises(ClothsyError) as err:
        client.create_tryon("img_1", "https://example.com/a.jpg", "jacket", idempotency_key="abc")
    assert err.value.code == "invalid_request"


def test_create_tryon_with_uploaded_garment_id():
    session = FakeSession([FakeResponse(202, {"id": "t1", "status": "pending"})])
    client = ClothsyClient(api_key="k", session=session)
    client.create_tryon("img_1", None, "jacket", garment_image_id="img_g1")
    body = session.requests[0][2]["json"]
    assert body["garmentImageId"] == "img_g1" and "garmentImageUrl" not in body


def test_create_tryon_without_garment_raises():
    client = ClothsyClient(api_key="k", session=FakeSession([]))
    with pytest.raises(ClothsyError):
        client.create_tryon("img_1", None, "jacket")


def test_title_is_capped_at_api_limit():
    session = FakeSession([FakeResponse(202, {"id": "t1", "status": "pending"})])
    client = ClothsyClient(api_key="k", session=session)
    client.create_tryon("img_1", "https://example.com/a.jpg", "x" * 200)
    assert len(session.requests[0][2]["json"]["title"]) == clothsy.MAX_TITLE_CHARS


def test_get_tryon_success():
    session = FakeSession([FakeResponse(200, {"id": "t1", "status": "success", "resultUrl": "https://r/1.png"})])
    client = ClothsyClient(api_key="k", session=session)
    job = client.get_tryon("t1")
    assert job.succeeded and job.result_url == "https://r/1.png"


def test_get_tryon_failed_carries_error():
    session = FakeSession(
        [FakeResponse(200, {"id": "t1", "status": "failed", "resultUrl": None, "message": "That try-on did not finish."})]
    )
    client = ClothsyClient(api_key="k", session=session)
    job = client.get_tryon("t1")
    assert job.finished and not job.succeeded and job.error == "That try-on did not finish."


def test_poll_returns_when_finished():
    session = FakeSession([FakeResponse(200, {"id": "t1", "status": "success", "resultUrl": "https://r/1.png"})])
    sleeps = []
    client = ClothsyClient(api_key="k", session=session, sleep=sleeps.append)
    job = client.poll("t1", interval=2.5, timeout=10)
    assert job.succeeded
    assert sleeps == []


def test_poll_waits_between_attempts():
    session = FakeSession(
        [
            FakeResponse(200, {"id": "t1", "status": "pending"}),
            FakeResponse(200, {"id": "t1", "status": "success", "resultUrl": "https://r/1.png"}),
        ]
    )
    sleeps = []
    client = ClothsyClient(api_key="k", session=session, sleep=sleeps.append)
    job = client.poll("t1", interval=2.5, timeout=30)
    assert job.succeeded
    assert sleeps == [2.5]


def test_poll_gives_up_after_timeout():
    session = FakeSession([FakeResponse(200, {"id": "t1", "status": "pending"})] * 3)
    client = ClothsyClient(api_key="k", session=session, sleep=lambda _s: None)
    job = client.poll("t1", interval=2.5, timeout=0)
    assert not job.finished


def test_poll_on_tick_callback():
    session = FakeSession(
        [
            FakeResponse(200, {"id": "t1", "status": "pending"}),
            FakeResponse(200, {"id": "t1", "status": "success", "resultUrl": "https://r/1.png"}),
        ]
    )
    ticks = []
    client = ClothsyClient(api_key="k", session=session, sleep=lambda _s: None)
    client.poll("t1", timeout=30, on_tick=lambda job, waited: ticks.append(job.status))
    assert ticks == ["pending", "success"]


def test_run_sync_returns_result():
    session = FakeSession([FakeResponse(200, {"id": "t2", "status": "success", "resultUrl": "https://r/2.png"})])
    client = ClothsyClient(api_key="k", session=session)
    job = client.run_sync("img_1", "https://example.com/a.jpg", "jacket")
    assert job.succeeded
    kwargs = session.requests[0][2]
    assert kwargs["json"]["consent"] is True
    assert kwargs["headers"]["Idempotency-Key"]
    assert kwargs["timeout"] == 70


def test_run_sync_requires_consent():
    client = ClothsyClient(api_key="k", session=FakeSession([]))
    with pytest.raises(ClothsyError):
        client.run_sync("img_1", "https://example.com/a.jpg", "jacket", consent=False)


def test_run_sync_follows_202_by_polling():
    session = FakeSession(
        [
            FakeResponse(202, {"id": "t2", "status": "pending", "pollUrl": "/api/v1/tryons/t2"}),
            FakeResponse(200, {"id": "t2", "status": "pending"}),
            FakeResponse(200, {"id": "t2", "status": "success", "resultUrl": "https://r/2.png"}),
        ]
    )
    client = ClothsyClient(api_key="k", session=session, sleep=lambda _s: None)
    job = client.run_sync("img_1", "https://example.com/a.jpg", "jacket")
    assert job.succeeded and job.result_url == "https://r/2.png"
    assert [r[0] for r in session.requests] == ["POST", "GET", "GET"]


def test_run_sync_failed_result_is_not_polled():
    session = FakeSession(
        [FakeResponse(200, {"id": "t2", "status": "failed", "resultUrl": None, "message": "credit returned"})]
    )
    client = ClothsyClient(api_key="k", session=session)
    job = client.run_sync("img_1", "https://example.com/a.jpg", "jacket")
    assert job.finished and not job.succeeded and job.error == "credit returned"
    assert len(session.requests) == 1


def test_retry_on_unavailable_then_success():
    session = FakeSession(
        [
            FakeResponse(503, {"code": "UNAVAILABLE", "error": "busy"}),
            FakeResponse(200, {"id": "t2", "status": "success", "resultUrl": "https://r/2.png"}),
        ]
    )
    sleeps = []
    client = ClothsyClient(api_key="k", session=session, sleep=sleeps.append)
    job = client.run_sync("img_1", "https://example.com/a.jpg", "jacket")
    assert job.succeeded
    assert sleeps == [1.0]


def test_retry_honours_retry_after_header():
    session = FakeSession(
        [
            FakeResponse(429, {"code": "RATE_LIMITED", "error": "slow down"}, headers={"Retry-After": "7"}),
            FakeResponse(200, {"id": "t2", "status": "success", "resultUrl": "https://r/2.png"}),
        ]
    )
    sleeps = []
    client = ClothsyClient(api_key="k", session=session, sleep=sleeps.append)
    client.run_sync("img_1", "https://example.com/a.jpg", "jacket")
    assert sleeps == [7.0]


def test_retry_is_bounded():
    session = FakeSession([FakeResponse(503, {"code": "UNAVAILABLE", "error": "busy"})] * 3)
    client = ClothsyClient(api_key="k", session=session, sleep=lambda _s: None)
    with pytest.raises(ClothsyError) as err:
        client.run_sync("img_1", "https://example.com/a.jpg", "jacket")
    assert err.value.code == "server_error"
    assert len(session.requests) == 3


def test_non_retryable_error_is_not_retried():
    session = FakeSession([FakeResponse(422, {"code": "PERSON_PHOTO_REJECTED", "error": "clear photo"})])
    client = ClothsyClient(api_key="k", session=session, sleep=lambda _s: None)
    with pytest.raises(ClothsyError) as err:
        client.run_sync("img_1", "https://example.com/a.jpg", "jacket")
    assert err.value.code == "person_photo_rejected"
    assert len(session.requests) == 1


def test_download_result_returns_bytes():
    session = FakeSession([FakeResponse(200, {}, content=b"PNGDATA")])
    client = ClothsyClient(api_key="k", session=session)
    assert client.download_result("https://r/1.png") == b"PNGDATA"


def test_download_result_expired():
    session = FakeSession([FakeResponse(404, {})])
    client = ClothsyClient(api_key="k", session=session)
    with pytest.raises(ClothsyError) as err:
        client.download_result("https://r/old.png")
    assert err.value.code == "not_found"


def test_tryon_job_properties():
    job = TryOnJob(id="x", status="success", result_url="https://r/1.png")
    assert job.finished and job.succeeded
    assert not TryOnJob(id="x", status="pending").finished
    assert not TryOnJob(id="x", status="success").succeeded


def test_error_body_is_json_serialisable():
    err = ClothsyError("invalid_request", "bad", 400)
    payload = json.dumps({"code": err.code, "message": err.message})
    assert json.loads(payload)["code"] == "invalid_request"
