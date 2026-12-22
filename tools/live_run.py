#!/usr/bin/env python3
"""Drive the real shopper flow against a local WearLoop server with the live Clothsy key.

    CLOTHSY_API_KEY=... python3 tools/live_run.py start
    CLOTHSY_API_KEY=... python3 tools/live_run.py wait --wait-sec 240

`start` uploads the shopper photo, fills the wardrobe (garment photos upload via
POST /images) and starts a try-on per outerwear piece through the same HTTP API
the browser uses. `wait` re-opens the app (which resumes any look left in
"processing" that already carries a tryon_id) and polls until the looks finish
or the time budget runs out. Progress is written to data/live_run_status.json.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from datetime import datetime

import requests
from werkzeug.serving import make_server

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import app as app_module  # noqa: E402

ASSETS = os.path.join(ROOT, "demo_assets")


def now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def log(message: str) -> None:
    print(f"[{now()}] {message}", flush=True)


def load_status(path: str) -> dict:
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    return {"steps": {}, "looks": {}}


def save_status(path: str, status: dict) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(status, fh, ensure_ascii=False, indent=1)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["start", "wait", "retry"])
    parser.add_argument("--port", type=int, default=5056)
    parser.add_argument("--data", default=os.path.join(ROOT, "data"))
    parser.add_argument("--wait-sec", type=float, default=240.0)
    parser.add_argument("--skip-url-item", action="store_true", help="do not add the URL-path wardrobe piece")
    parser.add_argument("--item", default="Oversized denim jacket", help="wardrobe piece to retry in the retry phase")
    args = parser.parse_args()

    os.makedirs(args.data, exist_ok=True)
    status_path = os.path.join(args.data, "live_run_status.json")
    status = load_status(status_path)

    application = app_module.create_app({"DATA_DIR": args.data})
    server = make_server("127.0.0.1", args.port, application)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    time.sleep(1.0)
    base = f"http://127.0.0.1:{args.port}"
    s = requests.Session()

    if args.phase == "start":
        status = {"started": datetime.now().isoformat(timespec="seconds"), "steps": {}, "looks": {}}
        save_status(status_path, status)

        with open(os.path.join(ASSETS, "person_woman_8788797.jpg"), "rb") as fh:
            r = s.post(f"{base}/api/photo", files={"photo": ("shopper.jpg", fh, "image/jpeg")}, timeout=120)
        r.raise_for_status()
        status["steps"]["photo"] = r.json()["photo"]
        log(f"photo uploaded: {status['steps']['photo']['image_id'][:24]}…")
        save_status(status_path, status)

        pieces = [
            ("Red rib-knit cardigan", "outer", "red", 52000, 9, "garment_red_cardigan.jpg"),
            ("Cream tie-front cardigan", "outer", "ivory", 68000, 4, "garment_cream_cardigan.jpg"),
            ("Oversized denim jacket", "outer", "blue", 89000, 12, "garment_denim_jacket.jpg"),
        ]
        items = []
        for name, category, colour, price, wears, filename in pieces:
            with open(os.path.join(ASSETS, filename), "rb") as fh:
                r = s.post(
                    f"{base}/api/items",
                    data={"name": name, "category": category, "colour": colour, "price": str(price), "wears": str(wears)},
                    files={"garment_file": (filename, fh, "image/jpeg")},
                    timeout=120,
                )
            r.raise_for_status()
            item = r.json()["item"]
            items.append(item)
            log(f"item added: {name}")
        if not args.skip_url_item:
            r = s.post(
                f"{base}/api/items",
                json={
                    "name": "Denim pinafore set",
                    "category": "dress",
                    "colour": "blue",
                    "price": 59000,
                    "wears": 2,
                    "garment_url": "https://images.pexels.com/photos/6770820/pexels-photo-6770820.jpeg",
                },
                timeout=60,
            )
            r.raise_for_status()
            items.append(r.json()["item"])
            log("item added via URL: Denim pinafore set")
        status["steps"]["items"] = items
        save_status(status_path, status)

        for item in items[:3]:
            r = s.post(f"{base}/api/looks", json={"item_id": item["id"]}, timeout=60)
            if r.status_code not in (200, 202):
                log(f"look start failed for {item['name']}: {r.status_code} {r.text[:200]}")
                continue
            look = r.json()["look"]
            status["looks"][look["id"]] = {"item": item["name"], "status": "processing", "started": now()}
            log(f"look started: {item['name']} -> {look['id']}")
        # Wait (up to 120 s) for the worker threads to receive the tryon id from POST /tryons.
        id_deadline = time.time() + 120
        while time.time() < id_deadline:
            time.sleep(2)
            missing = 0
            for look_id, rec in status["looks"].items():
                look = s.get(f"{base}/api/looks/{look_id}", timeout=30).json()["look"]
                rec["tryon_id"] = look.get("tryon_id")
                rec["status"] = look.get("status")
                if look["status"] == "processing" and not look.get("tryon_id"):
                    missing += 1
            save_status(status_path, status)
            if missing == 0:
                break
        for look_id, rec in status["looks"].items():
            log(f"  {rec['item']}: status={rec['status']} tryon={str(rec.get('tryon_id'))[:14]}")
        save_status(status_path, status)
        server.shutdown()
        return 0

    if args.phase == "retry":
        item = next((i for i in status["steps"]["items"] if i["name"] == args.item), None)
        if item is None:
            log(f"no such item: {args.item}")
            server.shutdown()
            return 1
        r = s.post(f"{base}/api/looks", json={"item_id": item["id"], "force": True}, timeout=60)
        log(f"retry {args.item}: HTTP {r.status_code}")
        if r.status_code in (200, 202):
            look = r.json()["look"]
            status["looks"][look["id"]] = {"item": item["name"], "status": look["status"], "started": now()}
            id_deadline = time.time() + 120
            while time.time() < id_deadline:
                time.sleep(2)
                look = s.get(f"{base}/api/looks/{look['id']}", timeout=30).json()["look"]
                status["looks"][look["id"]].update(
                    status=look["status"], tryon_id=look.get("tryon_id"), error=look.get("error"), error_message=look.get("error_message")
                )
                if look.get("tryon_id") or look["status"] in ("success", "failed"):
                    break
            log(f"  {item['name']}: status={look['status']} tryon={str(look.get('tryon_id'))[:14]} {look.get('error') or ''}")
            save_status(status_path, status)
        else:
            log(r.text[:200])
        server.shutdown()
        return 0

    # -- wait phase ----------------------------------------------------
    deadline = time.time() + args.wait_sec
    last_log = 0.0
    while time.time() < deadline:
        time.sleep(3)
        pending = []
        for look_id, rec in list(status["looks"].items()):
            resp = s.get(f"{base}/api/looks/{look_id}", timeout=30)
            if resp.status_code == 404:
                status["looks"].pop(look_id, None)
                continue
            look = resp.json()["look"]
            rec["status"] = look["status"]
            rec["polls"] = look.get("polls")
            rec["tryon_id"] = look.get("tryon_id")
            if look["status"] == "processing":
                pending.append(f"{rec['item']}({look.get('waited_s') or 0}s,{look.get('polls') or 0}p)")
            elif rec.get("reported") != look["status"]:
                rec["reported"] = look["status"]
                rec["latency_ms"] = look.get("latency_ms")
                rec["error"] = look.get("error")
                rec["error_message"] = look.get("error_message")
                if look["status"] == "success":
                    log(f"look success: {rec['item']} in {(look.get('latency_ms') or 0) / 1000:.1f}s ({look.get('polls')} polls)")
                else:
                    log(f"look failed: {rec['item']}: {look.get('error')} {look.get('error_message')}")
        save_status(status_path, status)
        if not pending:
            break
        if time.time() - last_log >= 30:
            last_log = time.time()
            log("pending: " + ", ".join(pending))

    if args.phase == "wait":
        r = s.post(
            f"{base}/api/purchase-check",
            json={"name": "cropped denim jacket", "category": "outer", "colour": "blue", "price": 129000},
            timeout=30,
        )
        if r.ok:
            status["steps"]["purchase_check"] = r.json()["check"]
        status["last_wait"] = datetime.now().isoformat(timespec="seconds")
        save_status(status_path, status)
    server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
