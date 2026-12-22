import io

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 32


def _photo(client):
    data = {"photo": (io.BytesIO(JPEG), "me.jpg", "image/jpeg")}
    return client.post("/api/photo", data=data, content_type="multipart/form-data")


def _item(client, **kwargs):
    payload = {"name": "washed denim jacket", "category": "outer", "colour": "blue", "price": 89000, "wears": 12}
    payload.update(kwargs)
    return client.post("/api/items", json=payload)


def test_index_renders(app_client):
    res = app_client.get("/")
    assert res.status_code == 200
    assert b"WearLoop" in res.data


def test_healthz(app_client):
    res = app_client.get("/healthz")
    assert res.get_json()["ok"] is True
    assert res.get_json()["mode"] in {"demo", "live"}


def test_state_empty(app_client):
    body = app_client.get("/api/state").get_json()
    assert body["items"] == [] and body["looks"] == []
    assert body["summary"]["items"] == 0


def test_upload_photo_without_file(app_client):
    res = app_client.post("/api/photo", data={}, content_type="multipart/form-data")
    assert res.status_code == 400


def test_upload_photo_ok(app_client):
    res = _photo(app_client)
    assert res.status_code == 200
    assert res.get_json()["photo"]["image_id"].startswith("img_mock_")


def test_state_reports_photo(app_client):
    _photo(app_client)
    body = app_client.get("/api/state").get_json()
    assert body["photo"]["image_id"]


def test_add_item_created(app_client):
    res = _item(app_client)
    assert res.status_code == 201
    assert res.get_json()["item"]["name"] == "washed denim jacket"


def test_add_item_missing_name(app_client):
    res = app_client.post("/api/items", json={"category": "outer"})
    assert res.status_code == 400
    assert res.get_json()["error"] == "invalid_request"


def test_add_item_bad_category(app_client):
    res = app_client.post("/api/items", json={"name": "hat", "category": "headwear"})
    assert res.status_code == 400


def test_state_lists_items_with_cost_per_wear(app_client):
    _item(app_client)
    body = app_client.get("/api/state").get_json()
    assert body["items"][0]["cost_per_wear"] == 7417


def test_add_wear_endpoint(app_client):
    item = _item(app_client).get_json()["item"]
    res = app_client.post(f"/api/items/{item['id']}/wear", json={"count": 18})
    assert res.get_json()["item"]["wears"] == 30


def test_add_wear_unknown_item(app_client):
    res = app_client.post("/api/items/item_missing/wear", json={})
    assert res.status_code == 404


def test_delete_item(app_client):
    item = _item(app_client).get_json()["item"]
    assert app_client.delete(f"/api/items/{item['id']}").status_code == 200
    assert app_client.get("/api/state").get_json()["items"] == []


def test_delete_unknown_item(app_client):
    assert app_client.delete("/api/items/item_missing").status_code == 404


def test_look_requires_item(app_client):
    assert app_client.post("/api/looks", json={}).status_code == 400


def test_look_requires_photo(app_client):
    item = _item(app_client, garment_url="https://example.com/a.jpg").get_json()["item"]
    res = app_client.post("/api/looks", json={"item_id": item["id"]})
    assert res.status_code == 400
    assert "photo" in res.get_json()["message"]


def test_look_renders_in_demo_mode(app_client):
    _photo(app_client)
    item = _item(app_client, garment_url="https://example.com/a.jpg").get_json()["item"]
    res = app_client.post("/api/looks", json={"item_id": item["id"], "sync": True})
    body = res.get_json()
    assert res.status_code == 200
    assert body["look"]["status"] == "success"
    assert body["look"]["result_path"].startswith("/media/")


def test_look_result_is_served(app_client):
    _photo(app_client)
    item = _item(app_client, garment_url="https://example.com/a.jpg").get_json()["item"]
    path = app_client.post("/api/looks", json={"item_id": item["id"], "sync": True}).get_json()["look"]["result_path"]
    res = app_client.get(path)
    assert res.status_code == 200
    assert res.data[:8] == b"\x89PNG\r\n\x1a\n"


def test_look_cached_flag(app_client):
    _photo(app_client)
    item = _item(app_client, garment_url="https://example.com/a.jpg").get_json()["item"]
    app_client.post("/api/looks", json={"item_id": item["id"], "sync": True})
    body = app_client.post("/api/looks", json={"item_id": item["id"], "sync": True}).get_json()
    assert body["cached"] is True


def test_approve_look_endpoint(app_client):
    _photo(app_client)
    item = _item(app_client, garment_url="https://example.com/a.jpg").get_json()["item"]
    look = app_client.post("/api/looks", json={"item_id": item["id"], "sync": True}).get_json()["look"]
    res = app_client.post(f"/api/looks/{look['id']}/approve", json={"approved": True})
    assert res.get_json()["look"]["approved"] is True


def test_approve_unknown_look(app_client):
    assert app_client.post("/api/looks/look_missing/approve", json={}).status_code == 404


def test_purchase_check_wait(app_client):
    _item(app_client)
    res = app_client.post(
        "/api/purchase-check",
        json={"name": "cropped denim jacket", "category": "outer", "colour": "blue", "price": 120000},
    )
    body = res.get_json()
    assert body["check"]["verdict"]["decision"] == "wait"
    assert body["check"]["overlaps"]


def test_purchase_check_buy(app_client):
    _item(app_client)
    res = app_client.post(
        "/api/purchase-check",
        json={"name": "silk scarf", "category": "accessory", "colour": "pink", "price": 45000},
    )
    assert res.get_json()["check"]["verdict"]["decision"] == "buy"


def test_purchase_check_requires_name(app_client):
    assert app_client.post("/api/purchase-check", json={"price": 1000}).status_code == 400


def test_unknown_path_returns_json_404(app_client):
    res = app_client.get("/api/nope")
    assert res.status_code == 404
    assert res.get_json()["error"] == "not_found"


# -- async try-on flow and garment upload ----------------------------------

def _wait_look(client, look_id, tries=100):
    import time

    for _ in range(tries):
        body = client.get(f"/api/looks/{look_id}").get_json()
        if body["look"]["status"] in {"success", "failed"}:
            return body["look"]
        time.sleep(0.02)
    return body["look"]


def test_look_returns_202_and_can_be_polled(app_client):
    _photo(app_client)
    item = _item(app_client, garment_url="https://example.com/a.jpg").get_json()["item"]
    res = app_client.post("/api/looks", json={"item_id": item["id"]})
    assert res.status_code == 202
    look_id = res.get_json()["look"]["id"]
    look = _wait_look(app_client, look_id)
    assert look["status"] == "success" and look["result_path"].startswith("/media/")


def test_look_status_unknown_returns_404(app_client):
    res = app_client.get("/api/looks/look_missing")
    assert res.status_code == 404
    assert res.get_json()["error"] == "not_found"


def test_add_item_with_uploaded_garment_photo(app_client):
    data = {
        "name": "red knit cardigan",
        "category": "outer",
        "colour": "red",
        "price": "64000",
        "wears": "4",
        "garment_file": (io.BytesIO(JPEG + b"1" * 100), "cardigan.jpg", "image/jpeg"),
    }
    res = app_client.post("/api/items", data=data, content_type="multipart/form-data")
    assert res.status_code == 201
    item = res.get_json()["item"]
    assert item["garment_image_id"].startswith("img_mock_")
    assert app_client.get("/api/state").get_json()["items"][0]["has_garment_image"] is True


def test_upload_garment_to_existing_item(app_client):
    item = _item(app_client).get_json()["item"]
    res = app_client.post(
        f"/api/items/{item['id']}/garment",
        data={"garment": (io.BytesIO(JPEG + b"2" * 100), "jacket.jpg", "image/jpeg")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 200
    assert res.get_json()["item"]["garment_image_id"].startswith("img_mock_")


def test_upload_garment_unknown_item_404(app_client):
    res = app_client.post(
        "/api/items/item_missing/garment",
        data={"garment": (io.BytesIO(JPEG), "j.jpg", "image/jpeg")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 404


def test_photo_state_hides_local_path(app_client):
    _photo(app_client)
    photo = app_client.get("/api/state").get_json()["photo"]
    assert "local_path" not in photo and "path" not in photo
    assert photo["expires_at"]
