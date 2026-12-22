import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from werkzeug.serving import make_server

import app as app_module

DATA = "/tmp/wearloop_shot"
os.makedirs(DATA, exist_ok=True)

application = app_module.create_app({"DATA_DIR": DATA})
server = make_server("127.0.0.1", 5056, application)
threading.Thread(target=server.serve_forever, daemon=True).start()
time.sleep(1.0)

from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1280, "height": 1600}, device_scale_factor=1)
    page.goto("http://127.0.0.1:5056/", wait_until="networkidle")
    page.wait_for_timeout(400)

    # add three wardrobe pieces through the real form
    pieces = [
        ("Washed denim jacket", "outer", "blue", "89000", "12"),
        ("Wool blend coat", "outer", "charcoal", "210000", "8"),
        ("Ivory knit cardigan", "top", "ivory", "64000", "31"),
    ]
    for name, cat, colour, price, wears in pieces:
        page.fill("#item-form input[name=name]", name)
        page.select_option("#item-form select[name=category]", cat)
        page.fill("#item-form input[name=colour]", colour)
        page.fill("#item-form input[name=price]", price)
        page.fill("#item-form input[name=wears]", wears)
        page.fill("#item-form input[name=garment_url]", "https://example.com/" + name.split()[0].lower() + ".jpg")
        page.click("#item-form button[type=submit]")
        page.wait_for_timeout(500)

    # demo photo upload (mock provider accepts any jpeg bytes)
    jpeg = b"\xff\xd8\xff\xe0" + b"0" * 400
    page.set_input_files("#photo-input", files=[{"name": "me.jpg", "mimeType": "image/jpeg", "buffer": jpeg}])
    page.check("#consent")
    page.wait_for_timeout(200)
    page.set_input_files("#photo-input", files=[{"name": "me.jpg", "mimeType": "image/jpeg", "buffer": jpeg}])
    page.wait_for_timeout(900)

    # render a look for the first piece
    page.click("#items li button.primary")
    page.wait_for_timeout(1500)

    # purchase check
    page.fill("#check-form input[name=name]", "Cropped denim jacket")
    page.select_option("#check-form select[name=category]", "outer")
    page.fill("#check-form input[name=colour]", "blue")
    page.fill("#check-form input[name=price]", "129000")
    page.click("#check-form button[type=submit]")
    page.wait_for_timeout(800)

    page.screenshot(path="work/competition/hackthefashion-wearloop/shot_demo.png", full_page=True)
    browser.close()

server.shutdown()
print("done")
