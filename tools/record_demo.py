"""Record the V2 demo video: the real WearLoop Flask app, driven in Chromium, 1920x1080.

    LD_LIBRARY_PATH=... python3 tools/record_demo.py
    ffmpeg -i .tmp/v2/rec/*.webm -c:v libx264 -preset medium -crf 20 -pix_fmt yuv420p -movflags +faststart -an docs/demo_v2_live.mp4

The app runs in-process against a copy of data/ (the 22 Dec live run) with no
API key, so every click is a real HTTP call to the local Flask server and no
Clothsy credits are spent.

The app runs in-process against a copy of data/ (the 22 Dec live run) with no
API key, so every click is a real HTTP call to the local Flask server and no
Clothsy credits are spent.
"""
import os
import shutil
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from werkzeug.serving import make_server  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

import app as app_module  # noqa: E402

DATA = os.path.join(ROOT, ".tmp/v2/data_rec")
shutil.rmtree(DATA, ignore_errors=True)
shutil.copytree(os.path.join(ROOT, "data"), DATA)
application = app_module.create_app({"DATA_DIR": DATA, "CLOTHSY_API_KEY": ""})
server = make_server("127.0.0.1", 5072, application)
threading.Thread(target=server.serve_forever, daemon=True).start()
time.sleep(1.0)
URL = "http://127.0.0.1:5072/"
PHOTO = os.path.join(ROOT, "demo_assets/person_woman_8788797.jpg")

OUT = os.path.join(ROOT, ".tmp/v2/rec")
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)

OVERLAY = r"""
() => {
  if (document.getElementById('__cur')) return;
  const st = document.createElement('style');
  st.textContent = `
    #__cur { position: fixed; left: 0; top: 0; width: 24px; height: 24px; border-radius: 50%;
      border: 2px solid #ffffff; background: rgba(47,111,94,.45);
      box-shadow: 0 0 0 1px rgba(0,0,0,.55), 0 2px 10px rgba(0,0,0,.5);
      z-index: 2147483647; pointer-events: none; transition: background .12s; }
    #__cur.down { background: rgba(47,111,94,.92); }
    .__ripple { position: fixed; width: 24px; height: 24px; margin: -12px 0 0 -12px; border-radius: 50%;
      border: 2px solid #2f6f5e; z-index: 2147483646; pointer-events: none;
      animation: __rip .45s ease-out forwards; }
    @keyframes __rip { from { transform: scale(1); opacity: .9; } to { transform: scale(3.2); opacity: 0; } }
    #__cap { position: fixed; left: 50%; bottom: 86px; transform: translateX(-50%); max-width: 1640px;
      padding: 12px 26px; border-radius: 12px; background: rgba(18,16,14,.90);
      border: 1px solid rgba(47,111,94,.45); color: #f6f1e9;
      font: 500 25px/1.36 -apple-system, "Segoe UI", "Helvetica Neue", Arial, sans-serif;
      letter-spacing: .005em; text-align: center; z-index: 2147483647; pointer-events: none;
      opacity: 0; transition: opacity .25s; }
    #__src { position: fixed; left: 18px; bottom: 16px; padding: 4px 10px; border-radius: 6px;
      background: rgba(246,241,233,.86); color: #5b544a; border: 1px solid rgba(18,16,14,.12);
      font: 15px/1.3 ui-monospace, Menlo, Consolas, monospace; z-index: 2147483647; pointer-events: none; }
  `;
  document.head.appendChild(st);
  const cur = document.createElement('div'); cur.id = '__cur';
  const cap = document.createElement('div'); cap.id = '__cap';
  const src = document.createElement('div'); src.id = '__src';
  src.textContent = 'WearLoop · local Flask app · 22 Dec live run';
  document.body.appendChild(cur); document.body.appendChild(cap); document.body.appendChild(src);
  const place = (x, y) => { cur.style.transform = `translate(${x - 12}px, ${y - 12}px)`; };
  window.__pt = {x: 960, y: 560};
  place(960, 560);
  document.addEventListener('mousemove', e => { window.__pt.x = e.clientX; window.__pt.y = e.clientY; place(e.clientX, e.clientY); }, true);
  document.addEventListener('mousedown', e => {
    cur.classList.add('down');
    const r = document.createElement('div'); r.className = '__ripple';
    r.style.left = e.clientX + 'px'; r.style.top = e.clientY + 'px';
    document.body.appendChild(r); setTimeout(() => r.remove(), 500);
  }, true);
  document.addEventListener('mouseup', () => cur.classList.remove('down'), true);
}
"""


class Rec:
    def __init__(self, pg):
        self.pg = pg
        self.x, self.y = 960.0, 560.0

    def glide(self, x, y, dur=0.5, steps=22):
        for i in range(1, steps + 1):
            t = i / steps
            e = t * t * (3 - 2 * t)
            self.pg.mouse.move(self.x + (x - self.x) * e, self.y + (y - self.y) * e)
            time.sleep(dur / steps)
        self.x, self.y = x, y

    def to_loc(self, loc, dur=0.5):
        b = loc.bounding_box()
        if b is None or b["y"] < 0 or b["y"] + b["height"] > 1080:
            loc.scroll_into_view_if_needed()
            b = loc.bounding_box()
        self.glide(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, dur)
        return b

    def click_box(self, b, settle=0.25, dur=0.45, after=0.4):
        self.glide(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, dur)
        time.sleep(settle)
        self.pg.mouse.down()
        time.sleep(0.07)
        self.pg.mouse.up()
        time.sleep(after)

    def click_loc(self, loc, settle=0.25, dur=0.45, after=0.4):
        b = loc.bounding_box()
        if b is None or b["y"] < 0 or b["y"] + b["height"] > 1080:
            loc.scroll_into_view_if_needed()
            b = loc.bounding_box()
        self.click_box(b, settle, dur, after)

    def type_into(self, loc, text, delay=38):
        self.click_loc(loc, dur=0.4, after=0.25)
        self.pg.keyboard.type(text, delay=delay)
        time.sleep(0.25)

    def scroll_to(self, y, dur=0.9, steps=28):
        y = max(0, min(y, self.pg.evaluate("document.documentElement.scrollHeight - window.innerHeight")))
        y0 = self.pg.evaluate("window.scrollY")
        if abs(y - y0) < 2:
            return
        for i in range(1, steps + 1):
            t = i / steps
            e = t * t * (3 - 2 * t)
            self.pg.evaluate("(v) => window.scrollTo(0, v)", y0 + (y - y0) * e)
            time.sleep(dur / steps)

    def y_of(self, loc, offset=130):
        return loc.evaluate("(el, off) => el.getBoundingClientRect().top + window.scrollY - off", offset)

    def cap(self, text):
        self.pg.evaluate("(t) => { const c = document.getElementById('__cap'); c.textContent = t; c.style.opacity = '1'; }", text)

    def uncap(self):
        self.pg.evaluate("() => { document.getElementById('__cap').style.opacity = '0'; }")

    def wait(self, s):
        time.sleep(s)


def main():
    t0 = time.time()
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage", "--enable-unsafe-swiftshader", "--force-device-scale-factor=1"])
        ctx = b.new_context(viewport={"width": 1920, "height": 1080}, device_scale_factor=1,
                            record_video_dir=OUT, record_video_size={"width": 1920, "height": 1080})
        pg = ctx.new_page()
        pg.goto(URL, wait_until="networkidle")
        pg.wait_for_selector("#looks article")
        pg.evaluate(OVERLAY)
        pg.mouse.move(960, 560)
        r = Rec(pg)
        T = lambda label: print(f"[{time.time()-t0:6.1f}s] {label}", flush=True)

        # ---------- opening ----------
        pg.wait_for_timeout(600)
        r.cap("WearLoop: try on what you already own, before you buy one more.")
        T("open")
        r.wait(2.4)
        flow = pg.locator(".flow li")
        for i in range(flow.count()):
            r.to_loc(flow.nth(i), 0.5)
            r.wait(0.55)
        r.cap("Four steps: add your photo, list your wardrobe, try a piece on, then check a purchase before you buy.")
        r.wait(2.8)
        T("flow")

        # ---------- step 1: photo + consent gate ----------
        r.scroll_to(r.y_of(pg.locator("#step-photo"), 150), 0.9)
        r.cap("Step 1: one full-body photo. The try-on will not run without an adult consent tick.")
        r.wait(2.4)
        with pg.expect_file_chooser() as fc:
            r.click_loc(pg.locator("#dropzone"), dur=0.5, after=0.25)
        fc.value.set_files(PHOTO)
        r.wait(0.9)
        T("refused upload")
        r.cap("No consent tick, no upload. The photo is refused before anything leaves the page.")
        r.wait(2.3)
        r.click_loc(pg.locator("#consent"), dur=0.45, after=0.5)
        r.cap("Tick consent, choose the photo again.")
        r.wait(1.0)
        with pg.expect_file_chooser() as fc:
            r.click_loc(pg.locator("#dropzone"), dur=0.45, after=0.25)
        fc.value.set_files(PHOTO)
        pg.wait_for_selector("#photo-state img", timeout=10000)
        r.wait(0.6)
        T("photo uploaded")
        r.cap("Photo ready. It stays on the server and goes only to the try-on engine. The upload id lasts 24 hours and is refreshed on its own.")
        r.wait(3.4)

        # ---------- step 2: wardrobe ----------
        r.scroll_to(r.y_of(pg.locator("#step-wardrobe"), 110), 0.9)
        r.cap("Step 2: the wardrobe. Every piece shows its cost per wear and how many more wears it needs to reach the ₩3,000 target.")
        r.wait(2.8)
        stat = pg.locator("#summary > div")
        for i in range(stat.count()):
            r.to_loc(stat.nth(i), 0.45)
            r.wait(0.5)
        r.cap("Four pieces, 27 wears logged, ₩9,926 average cost per wear. Four are still under the target.")
        r.wait(2.0)
        T("wardrobe intro")

        # +1 wear on the red cardigan
        red = pg.locator("#items li", has_text="Red rib-knit cardigan")
        r.click_loc(red.locator("button[data-wear]"), dur=0.5, after=0.7)
        T("wear logged")
        r.cap("Log a wear: ₩5,778 drops to ₩5,200 per wear, and the gap to target closes by one.")
        r.wait(2.4)

        # add a piece
        form = pg.locator("#item-form")
        r.type_into(form.locator("input[name=name]"), "Black wool coat")
        r.type_into(form.locator("input[name=colour]"), "black")
        r.type_into(form.locator("input[name=price]"), "79000")
        r.type_into(form.locator("input[name=wears]"), "3")
        r.cap("Add a piece: name, category, colour, what you paid and how many times you wore it.")
        r.wait(1.4)
        r.click_loc(form.locator("button[type=submit]"), dur=0.45, after=0.8)
        T("item added")
        r.cap("A ₩79,000 coat worn three times sits at ₩26,333 a wear, 24 wears away from the target.")
        r.wait(2.6)

        # ---------- step 3: looks ----------
        r.scroll_to(r.y_of(pg.locator("#step-looks"), 90), 0.9)
        r.cap("Step 3: the looks. Four real Clothsy AI try-on renders from the 22 December live run. The header says demo mode because this replay spends no credits.")
        r.wait(3.4)
        cards = pg.locator("#looks article.look")
        for i in range(4):
            r.to_loc(cards.nth(i).locator(".media"), 0.5)
            r.wait(0.6)
        T("looks glide")
        r.cap("Each card keeps the job: POST /tryons answered 202, then the app polled every 2.5 seconds until the image was ready.")
        r.wait(2.9)
        r.cap("During the hackathon queue each render took 10 to 17 minutes, so the card shows the elapsed time and the job id instead of a blocking spinner.")
        r.wait(3.2)
        T("latency caption")
        failed = pg.locator("#looks article.look.failed")
        r.scroll_to(r.y_of(failed, 640), 0.8)
        r.cap("One start came back rate_limited. The API's own message stays on the card, next to a Try again button.")
        r.wait(2.8)
        T("error card")

        # approve the denim pinafore set
        pina = pg.locator("#looks article", has_text="Denim pinafore set")
        r.scroll_to(r.y_of(pina, 200), 0.8)
        r.click_loc(pina.locator("button[data-approve]"), dur=0.5, after=0.7)
        T("approved")
        r.cap("Approve keeps the look. Every render carries an AI try-on label in the card, the alt text and the file's own metadata.")
        r.wait(3.0)

        # cached try-on from the wardrobe
        r.scroll_to(r.y_of(pg.locator("#step-wardrobe"), 110), 0.85)
        red2 = pg.locator("#items li", has_text="Red rib-knit cardigan")
        r.click_loc(red2.locator("button[data-look]"), dur=0.5, after=0.9)
        T("cached try on")
        r.cap("Try on again for a piece that already has a render returns the cached look: no new job, no new credit.")
        r.wait(2.4)

        # ---------- step 4: before you buy ----------
        r.scroll_to(r.y_of(pg.locator("#step-buy"), 90), 0.9)
        r.cap("Step 4: before you buy. Paste the piece you are looking at.")
        r.wait(1.9)
        cf = pg.locator("#check-form")
        r.type_into(cf.locator("input[name=name]"), "cropped denim jacket")
        r.type_into(cf.locator("input[name=colour]"), "blue")
        r.type_into(cf.locator("input[name=price]"), "129000")
        r.wait(0.4)
        r.click_loc(cf.locator("button[type=submit]"), dur=0.5, after=0.8)
        r.scroll_to(r.y_of(pg.locator("#verdict"), 230), 0.8)
        T("verdict")
        r.cap("The verdict: your wardrobe already covers this. The closest match is the oversized denim jacket you own, 100 percent overlap.")
        r.wait(3.3)
        r.cap("At ₩129,000 it needs 43 wears to break even, and the list shows why each piece counts.")
        r.wait(3.0)
        T("verdict captions")

        # ---------- wrap ----------
        r.scroll_to(0, 1.1)
        r.cap("WearLoop: try on what you already own, before you buy one more. Flask, 155 tests, the Clothsy AI try-on API.")
        r.wait(2.8)
        T("wrap")
        r.uncap()
        r.wait(0.9)
        path = pg.video.path()
        ctx.close()
        b.close()
        print("VIDEO", path, f"script {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
