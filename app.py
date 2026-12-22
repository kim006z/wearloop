"""WearLoop — try on what you already own, before you buy one more.

Flask app. The Clothsy API key stays in the server process; the browser only
sees ids and result paths.
"""

from __future__ import annotations

import os

from flask import Flask, abort, jsonify, render_template, request, send_from_directory

from wearloop.clothsy import ClothsyClient, ClothsyError
from wearloop.mock import MockProvider
from wearloop.service import WearLoopService
from wearloop.store import Store


def create_app(config: dict | None = None) -> Flask:
    config = config or {}
    app = Flask(__name__)

    data_dir = config.get("DATA_DIR") or os.environ.get("WEARLOOP_DATA", "data")
    media_dir = os.path.join(data_dir, "media")
    os.makedirs(media_dir, exist_ok=True)

    api_key = config["CLOTHSY_API_KEY"] if "CLOTHSY_API_KEY" in config else os.environ.get("CLOTHSY_API_KEY", "")
    if api_key:
        provider = ClothsyClient(api_key=api_key)
        mode = "live"
    else:
        provider = MockProvider(media_dir)
        mode = "demo"

    service = WearLoopService(
        store=Store(os.path.join(data_dir, "store.json")),
        provider=provider,
        media_dir=media_dir,
        target_cpe=float(config.get("TARGET_CPE") or os.environ.get("WEARLOOP_TARGET_CPE", 3000)),
    )
    app.config["WEARLOOP"] = service
    app.config["WEARLOOP_MODE"] = mode
    # A look left in "processing" with a tryon_id (e.g. the server restarted) keeps polling.
    service.resume_pending_looks()

    if config.get("TESTING_STORE") is not None:  # tests swap the store in
        service.store = config["TESTING_STORE"]

    # -- pages ---------------------------------------------------------
    @app.get("/")
    def index():
        return render_template("index.html", mode=mode)

    @app.get("/media/<path:name>")
    def media(name: str):
        return send_from_directory(media_dir, name)

    @app.get("/healthz")
    def healthz():
        return jsonify({"ok": True, "mode": mode})

    # -- api -----------------------------------------------------------
    @app.get("/api/state")
    def state():
        wardrobe = service.wardrobe()
        return jsonify(
            {
                "mode": mode,
                "photo": _public_photo(service.person_photo()),
                "items": wardrobe["items"],
                "summary": wardrobe["summary"],
                "looks": _public_looks(service.looks()),
            }
        )

    @app.post("/api/photo")
    def upload_photo():
        file = request.files.get("photo")
        if not file:
            abort(400, "photo is required")
        content = file.read()
        if not content:
            abort(400, "photo is empty")
        try:
            photo = service.set_person_photo(content, file.mimetype)
        except ClothsyError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), 400
        return jsonify({"ok": True, "photo": photo})

    @app.post("/api/items")
    def add_item():
        if request.files.get("garment_file") or request.files.get("garment"):
            payload = request.form.to_dict()
        else:
            payload = request.get_json(silent=True) or request.form.to_dict()
        file = request.files.get("garment_file") or request.files.get("garment")
        garment = None
        if file and file.filename:
            content = file.read()
            if not content:
                abort(400, "garment image is empty")
            garment = (content, file.mimetype)
        try:
            item = service.add_item(payload, garment=garment)
        except ValueError as exc:
            return jsonify({"error": "invalid_request", "message": str(exc)}), 400
        except ClothsyError as exc:
            return jsonify({"error": exc.code, "message": exc.message or str(exc), "retryable": exc.retryable}), 502
        return jsonify({"ok": True, "item": item}), 201

    @app.post("/api/items/<item_id>/garment")
    def upload_garment(item_id: str):
        file = request.files.get("garment")
        if not file or not file.filename:
            abort(400, "garment image is required")
        content = file.read()
        try:
            item = service.attach_garment_image(item_id, content, file.mimetype)
        except ClothsyError as exc:
            return jsonify({"error": exc.code, "message": str(exc), "retryable": exc.retryable}), 502
        if not item:
            abort(404)
        return jsonify({"ok": True, "item": item})

    @app.post("/api/items/<item_id>/wear")
    def add_wear(item_id: str):
        body = request.get_json(silent=True) or {}
        item = service.add_wear(item_id, int(body.get("count", 1)))
        if not item:
            abort(404)
        return jsonify({"ok": True, "item": item})

    @app.delete("/api/items/<item_id>")
    def remove_item(item_id: str):
        if not service.store.delete("items", item_id):
            abort(404)
        return jsonify({"ok": True})

    @app.post("/api/looks")
    def render_look():
        body = request.get_json(silent=True) or {}
        item_id = body.get("item_id")
        if not item_id:
            abort(400, "item_id is required")
        force = bool(body.get("force"))
        try:
            if body.get("sync"):
                # Convenience path for scripts and tests: wait for the finished image.
                result = service.render_look(item_id, force=force)
                return jsonify({"ok": True, "look": _public_look(result.look), "cached": result.cached})
            # Storefront path: return at once with a pending look, then poll GET /api/looks/<id>.
            result = service.start_look(item_id, force=force)
        except ValueError as exc:
            return jsonify({"error": "invalid_request", "message": str(exc)}), 400
        except ClothsyError as exc:
            return jsonify({"error": exc.code, "message": exc.message or str(exc), "retryable": exc.retryable}), 502
        return jsonify({"ok": True, "look": _public_look(result.look), "cached": result.cached}), 202

    @app.get("/api/looks/<look_id>")
    def look_status(look_id: str):
        look = service.look_status(look_id)
        if not look:
            abort(404)
        return jsonify({"ok": True, "look": _public_look(look)})

    @app.post("/api/looks/<look_id>/approve")
    def approve(look_id: str):
        body = request.get_json(silent=True) or {}
        look = service.approve_look(look_id, bool(body.get("approved", True)))
        if not look:
            abort(404)
        return jsonify({"ok": True, "look": _public_look(look)})

    @app.post("/api/purchase-check")
    def purchase_check():
        body = request.get_json(silent=True) or {}
        try:
            record = service.purchase_check(body)
        except ValueError as exc:
            return jsonify({"error": "invalid_request", "message": str(exc)}), 400
        return jsonify({"ok": True, "check": record})

    @app.errorhandler(400)
    def bad_request(err):
        return jsonify({"error": "invalid_request", "message": getattr(err, "description", "bad request")}), 400

    @app.errorhandler(404)
    def not_found(err):
        return jsonify({"error": "not_found", "message": "not found"}), 404

    return app


def _public_photo(photo: dict | None) -> dict | None:
    if not photo:
        return None
    return {k: photo.get(k) for k in ("id", "image_id", "size", "content_type", "expires_at", "reuploads")}


def _public_look(look: dict) -> dict:
    out = dict(look)
    if out.get("result_path"):
        out["result_path"] = "/media/" + os.path.basename(out["result_path"])
    return out


def _public_looks(looks: list[dict]) -> list[dict]:
    return [_public_look(look) for look in looks]


app = create_app()

if __name__ == "__main__":  # pragma: no cover
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5055)), debug=False)
