#!/usr/bin/env python3
"""Screenshots of the working WearLoop app for the Devpost gallery.

    python3 tools/shots.py [--data data] [--out screenshots]

Starts the Flask app on 127.0.0.1 (live mode when CLOTHSY_API_KEY is set) and
drives Chromium (Playwright) through the real UI: consent + photo upload, the
wardrobe, the looks, one approval and a purchase check.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time

from werkzeug.serving import make_server

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import app as app_module  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default=os.path.join(ROOT, "data"))
    parser.add_argument("--out", default=os.path.join(ROOT, "screenshots"))
    parser.add_argument("--port", type=int, default=5057)
    parser.add_argument("--no-upload", action="store_true", help="skip the live photo upload step")
    args = parser.parse_args()

    os.makedirs(args.out, exist_ok=True)
    application = app_module.create_app({"DATA_DIR": args.data})
    server = make_server("127.0.0.1", args.port, application)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    time.sleep(1.0)

    from playwright.sync_api import sync_playwright

    url = f"http://127.0.0.1:{args.port}/"
    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url, wait_until="networkidle")
        # the sticky topbar would overlap element screenshots further down the page
        page.add_style_tag(content=".topbar { position: static; }")
        page.wait_for_timeout(600)

        if not args.no_upload:
            page.check("#consent")
            page.set_input_files("#photo-input", os.path.join(ROOT, "demo_assets", "person_woman_8788797.jpg"))
            page.wait_for_selector("#photo-state img", timeout=15000)
            page.wait_for_timeout(600)

        has_processing = page.evaluate("() => document.querySelectorAll('#looks .look.pending').length > 0")
        page.screenshot(path=os.path.join(args.out, "01-overview.png"))

        # replace-photo / wardrobe area
        page.locator("#step-wardrobe").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        page.screenshot(path=os.path.join(args.out, "02-wardrobe.png"))

        # looks panel (element screenshot: whole panel, even past the fold)
        page.locator("#step-looks").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        page.locator("#step-looks").screenshot(path=os.path.join(args.out, "03-looks.png"))

        if has_processing:
            pending = page.locator("#looks .look.pending").first
            pending.scroll_into_view_if_needed()
            page.wait_for_timeout(300)
            pending.screenshot(path=os.path.join(args.out, "04-rendering.png"))

        # approve the first finished look through the real button
        approve = page.locator("#looks .look:not(.pending):not(.failed) button.primary").first
        if approve.count():
            approve.click()
            page.wait_for_timeout(700)
            page.locator("#step-looks").scroll_into_view_if_needed()
            page.wait_for_timeout(300)
            page.locator("#step-looks").screenshot(path=os.path.join(args.out, "05-look-approved.png"))

        # purchase check
        page.locator("#step-buy").scroll_into_view_if_needed()
        page.fill("#check-form input[name=name]", "cropped denim jacket")
        page.select_option("#check-form select[name=category]", "outer")
        page.fill("#check-form input[name=colour]", "blue")
        page.fill("#check-form input[name=price]", "129000")
        page.click("#check-form button[type=submit]")
        page.wait_for_selector("#verdict .card", timeout=5000)
        page.wait_for_timeout(400)
        page.locator("#step-buy").screenshot(path=os.path.join(args.out, "06-buy-check.png"))

        page.screenshot(path=os.path.join(args.out, "07-full-page.png"), full_page=True)
        browser.close()

    server.shutdown()
    if errors:
        print("console errors:", json.dumps(errors[:10], ensure_ascii=False))
    print("screenshots written to", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
