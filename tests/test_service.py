import os

import pytest

from wearloop import cpe
from wearloop.clothsy import ClothsyError, TryOnJob

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 32


class FailingProvider:
    def upload_image(self, content, content_type=None):
        return "img_fail"

    def run_sync(self, person_image_id, garment_url, title, consent=True, **kwargs):
        raise ClothsyError("insufficient_credits", "no credits")

    def download_result(self, url):
        return b""


class SlowProvider:
    def upload_image(self, content, content_type=None):
        return "img_slow"

    def run_sync(self, person_image_id, garment_url, title, consent=True, **kwargs):
        return TryOnJob(id="t", status="failed", error="person not detected")

    def download_result(self, url):
        return b""


def _add(service, **kwargs):
    payload = {"name": "washed denim jacket", "category": "outer", "colour": "blue", "price": 89000, "wears": 12}
    payload.update(kwargs)
    return service.add_item(payload)


def test_add_item_requires_name(service):
    with pytest.raises(ValueError):
        service.add_item({"category": "outer"})


def test_add_item_validates_category(service):
    with pytest.raises(ValueError):
        service.add_item({"name": "hat", "category": "headwear"})


def test_add_item_rejects_negative_price(service):
    with pytest.raises(ValueError):
        service.add_item({"name": "hat", "category": "accessory", "price": -5})


def test_add_item_rejects_negative_wears(service):
    with pytest.raises(ValueError):
        service.add_item({"name": "hat", "category": "accessory", "wears": -2})


def test_add_item_sets_slug(service):
    item = _add(service)
    assert item["slug"] == "washed-denim-jacket"
    assert item["id"].startswith("item_")


def test_add_wear_updates_cost_per_wear(service):
    item = _add(service, price=90000, wears=9)
    updated = service.add_wear(item["id"], 21)
    assert updated["wears"] == 30
    assert updated["cost_per_wear"] == 3000


def test_add_wear_unknown_item(service):
    assert service.add_wear("item_missing") is None


def test_wardrobe_summary(service):
    _add(service, price=90000, wears=30)
    _add(service, name="wool coat", category="outer", price=30000, wears=10)
    wardrobe = service.wardrobe()
    assert wardrobe["summary"]["items"] == 2
    assert wardrobe["summary"]["average_cost_per_wear"] == 3000
    assert wardrobe["items"][0]["wears_to_target"] == 0


def test_set_person_photo(service):
    photo = service.set_person_photo(JPEG, "image/jpeg")
    assert photo["image_id"].startswith("img_mock_")
    assert service.person_photo()["id"] == photo["id"]


def test_render_look_requires_photo(service):
    item = _add(service, garment_url="https://example.com/jacket.jpg")
    with pytest.raises(ValueError) as err:
        service.render_look(item["id"])
    assert "photo" in str(err.value)


def test_render_look_requires_garment_url(service):
    service.set_person_photo(JPEG, "image/jpeg")
    item = _add(service)
    with pytest.raises(ValueError) as err:
        service.render_look(item["id"])
    assert "garment" in str(err.value)


def test_render_look_unknown_item(service):
    with pytest.raises(ValueError):
        service.render_look("item_missing")


def test_render_look_success_writes_file(service, provider):
    service.set_person_photo(JPEG, "image/jpeg")
    item = _add(service, garment_url="https://example.com/jacket.jpg")
    result = service.render_look(item["id"])
    assert result.look["status"] == "success"
    assert os.path.exists(result.look["result_path"])
    assert result.look["approved"] is False
    assert provider.calls[0][0] == "upload_image"
    assert provider.calls[-1][0] == "download_result"


def test_render_look_is_cached(service):
    service.set_person_photo(JPEG, "image/jpeg")
    item = _add(service, garment_url="https://example.com/jacket.jpg")
    service.render_look(item["id"])
    second = service.render_look(item["id"])
    assert second.cached is True


def test_render_look_force_rerenders(service):
    service.set_person_photo(JPEG, "image/jpeg")
    item = _add(service, garment_url="https://example.com/jacket.jpg")
    first = service.render_look(item["id"])
    second = service.render_look(item["id"], force=True)
    assert second.cached is False
    assert second.look["id"] != first.look["id"]


def test_render_look_records_latency(service):
    service.set_person_photo(JPEG, "image/jpeg")
    item = _add(service, garment_url="https://example.com/jacket.jpg")
    result = service.render_look(item["id"])
    assert result.look["latency_ms"] >= 0


def test_render_look_provider_error_marks_failed(tmp_path):
    from wearloop.service import WearLoopService
    from wearloop.store import Store

    service = WearLoopService(Store(str(tmp_path / "s.json")), FailingProvider(), str(tmp_path / "m"))
    service.set_person_photo(JPEG, "image/jpeg")
    item = _add(service, garment_url="https://example.com/jacket.jpg")
    with pytest.raises(ClothsyError) as err:
        service.render_look(item["id"])
    assert err.value.code == "insufficient_credits"
    looks = service.looks()
    assert looks[0]["status"] == "failed"


def test_render_look_unfinished_job_marks_failed(tmp_path):
    from wearloop.service import WearLoopService
    from wearloop.store import Store

    service = WearLoopService(Store(str(tmp_path / "s2.json")), SlowProvider(), str(tmp_path / "m2"))
    service.set_person_photo(JPEG, "image/jpeg")
    item = _add(service, garment_url="https://example.com/jacket.jpg")
    with pytest.raises(ClothsyError):
        service.render_look(item["id"])
    assert service.looks()[0]["status"] == "failed"


def test_approve_look(service):
    service.set_person_photo(JPEG, "image/jpeg")
    item = _add(service, garment_url="https://example.com/jacket.jpg")
    result = service.render_look(item["id"])
    approved = service.approve_look(result.look["id"])
    assert approved["approved"] is True
    assert approved["approved_at"]


def test_approve_unknown_look(service):
    assert service.approve_look("look_missing") is None


def test_looks_sorted_with_approved_first(service):
    service.set_person_photo(JPEG, "image/jpeg")
    a = _add(service, name="washed denim jacket", garment_url="https://example.com/a.jpg")
    b = _add(service, name="wool coat", garment_url="https://example.com/b.jpg")
    la = service.render_look(a["id"]).look
    service.render_look(b["id"])
    service.approve_look(la["id"])
    assert service.looks()[0]["approved"] is True


def test_purchase_check_finds_overlap(service):
    _add(service, price=89000, wears=12)
    record = service.purchase_check({"name": "cropped denim jacket", "category": "outer", "colour": "blue", "price": 120000})
    assert record["verdict"]["decision"] == "wait"
    assert record["overlaps"][0]["name"] == "washed denim jacket"


def test_purchase_check_clear_gap(service):
    _add(service)
    record = service.purchase_check({"name": "silk scarf", "category": "accessory", "colour": "pink", "price": 45000})
    assert record["verdict"]["decision"] == "buy"
    assert record["overlaps"] == []


def test_purchase_check_requires_name(service):
    with pytest.raises(ValueError):
        service.purchase_check({"price": 1000})


def test_purchase_check_break_even_uses_target(service):
    record = service.purchase_check({"name": "silk scarf", "category": "accessory", "price": 9000})
    assert record["verdict"]["break_even_wears"] == 3


def test_wardrobe_value_matches_cpe_module(service):
    _add(service, price=60000, wears=1)
    summary = service.wardrobe()["summary"]
    expected = cpe.wardrobe_value(service.store.list("items"), service.target_cpe)
    assert summary["under_used"] == expected["under_used"]


# -- API-contract additions (after the live Clothsy key arrived) -----------

def test_fresh_photo_reuploads_after_id_expires(service, provider):
    photo = service.set_person_photo(JPEG, "image/jpeg")
    service.store.update("photos", photo["id"], expires_at="2020-01-01T00:00:00+00:00")
    before = len([c for c in provider.calls if c[0] == "upload_image"])
    fresh = service.fresh_photo()
    after = len([c for c in provider.calls if c[0] == "upload_image"])
    assert fresh["image_id"] != photo["image_id"]
    assert after == before + 1
    assert fresh["reuploads"] == 1


def test_fresh_photo_does_not_reupload_while_valid(service, provider):
    service.set_person_photo(JPEG, "image/jpeg")
    before = len([c for c in provider.calls if c[0] == "upload_image"])
    service.fresh_photo()
    assert len([c for c in provider.calls if c[0] == "upload_image"]) == before


def test_attach_garment_image_sets_image_id(service, provider):
    item = _add(service)
    updated = service.attach_garment_image(item["id"], JPEG, "image/jpeg")
    assert updated["garment_image_id"].startswith("img_mock_")
    assert service.attach_garment_image("item_missing", JPEG, "image/jpeg") is None


def test_render_look_uses_uploaded_garment_image_id(service, provider):
    service.set_person_photo(JPEG, "image/jpeg")
    item = _add(service)
    service.attach_garment_image(item["id"], JPEG, "image/jpeg")
    result = service.render_look(item["id"])
    assert result.look["status"] == "success"
    run_calls = [c for c in provider.calls if c[0] == "run_sync"]
    assert run_calls[-1][2] is None  # no URL; the uploaded image id is used instead


def test_start_look_returns_processing_then_finishes(service):
    import time

    service.set_person_photo(JPEG, "image/jpeg")
    item = _add(service, garment_url="https://example.com/jacket.jpg")
    started = service.start_look(item["id"])
    assert started.cached is False
    for _ in range(100):
        look = service.look_status(started.look["id"])
        if look["status"] in {"success", "failed"}:
            break
        time.sleep(0.02)
    assert service.look_status(started.look["id"])["status"] == "success"


def test_start_look_returns_cached_without_new_record(service):
    service.set_person_photo(JPEG, "image/jpeg")
    item = _add(service, garment_url="https://example.com/jacket.jpg")
    first = service.render_look(item["id"])
    again = service.start_look(item["id"])
    assert again.cached is True and again.look["id"] == first.look["id"]


class PollProvider:
    """Behaves like ClothsyClient: POST /tryons returns pending, poll() finishes it."""

    def __init__(self):
        self.calls = []
        self.last_upload = None

    def upload_image(self, content, content_type=None):
        self.calls.append(("upload_image",))
        self.last_upload = {"id": "img_p1", "expiresAt": "2099-01-01T00:00:00Z"}
        return "img_p1"

    def create_tryon(self, person_image_id, garment_url=None, title="", consent=True, **kwargs):
        self.calls.append(("create_tryon", person_image_id, garment_url, title, consent, kwargs))
        return TryOnJob(id="job_123", status="pending")

    def get_tryon(self, job_id):
        self.calls.append(("get_tryon", job_id))
        return TryOnJob(id=job_id, status="success", result_url="https://r/x.png")

    def poll(self, job_id, interval=2.5, timeout=900, on_tick=None):
        job = self.get_tryon(job_id)
        job.polls = 1
        if on_tick:
            on_tick(job, interval)
        return job

    def download_result(self, url):
        self.calls.append(("download_result", url))
        return b"\xff\xd8\xff\xe0" + b"0" * 64


def test_execute_look_uses_create_tryon_then_poll(tmp_path):
    from wearloop.service import WearLoopService
    from wearloop.store import Store

    provider = PollProvider()
    service = WearLoopService(Store(str(tmp_path / "s.json")), provider, str(tmp_path / "m"))
    service.set_person_photo(JPEG, "image/jpeg")
    item = _add(service, garment_url="https://example.com/jacket.jpg")
    look = service.render_look(item["id"]).look
    assert look["status"] == "success"
    assert look["tryon_id"] == "job_123"
    assert look["polls"] == 1
    assert look["result_path"].endswith(".jpg")
    assert [c[0] for c in provider.calls] == ["upload_image", "create_tryon", "get_tryon", "download_result"]


def test_resume_pending_looks_finishes_a_restarted_job(tmp_path):
    import time as _time

    from wearloop.service import WearLoopService
    from wearloop.store import Store

    store = Store(str(tmp_path / "s.json"))
    provider = PollProvider()
    service = WearLoopService(store, provider, str(tmp_path / "m"))
    service.set_person_photo(JPEG, "image/jpeg")
    item = _add(service, garment_url="https://example.com/jacket.jpg")
    # a look the previous process left behind after POST /tryons returned
    store.put(
        "looks",
        {
            "id": "look_leftover",
            "item_id": item["id"],
            "item_name": item["name"],
            "status": "processing",
            "approved": False,
            "tryon_id": "job_123",
            "started_epoch": _time.time(),
        },
    )
    resumed = service.resume_pending_looks()
    assert resumed == ["look_leftover"]
    for _ in range(100):
        look = store.get("looks", "look_leftover")
        if look["status"] != "processing":
            break
        _time.sleep(0.02)
    look = store.get("looks", "look_leftover")
    assert look["status"] == "success" and look["result_path"].endswith(".jpg")


def test_resume_pending_looks_is_a_noop_for_simple_providers(service):
    assert service.resume_pending_looks() == []
