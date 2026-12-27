This is the first submission text, kept for history. The current story is docs/submission_v2.md and the current demo video is https://youtu.be/mZ5Og7dAlTs.

## Inspiration

Online clothes shopping is guesswork, and a return is the receipt of one bad guess. But the quieter waste is the wardrobe already sitting in the closet: a fourth black jacket worn twice, sitting at ₩2,900 a wear while three others wait.

WearLoop asks both halves of the question in one app. **What will it look like on me?** — a Clothsy AI try-on of your own piece on your own photo. **And do I already own this?** — live cost per wear for every piece, plus an overlap check against what you own before you buy one more.

## What it does

1. **One photo.** Upload a full-body photo once. The app refuses to run a try-on without an explicit adult-consent tick.
2. **Your wardrobe.** Add pieces with name, category, colour, price paid and times worn, plus a photo of the piece (or a product image URL). Every piece shows its live **cost per wear** and how many more wears it needs to reach your target (default ₩3,000).
3. **Looks on you.** Press *Try on* and the piece is rendered on your photo. The app returns at once with a pending look and polls until the image is ready, showing an elapsed timer. Every render carries an **AI try-on** badge and alt text, and is kept only after you approve it.
4. **Before you buy.** Paste what you are about to buy; WearLoop scores it against your wardrobe (category, colour distance, name overlap) and answers in one line: *"Your wardrobe already covers this: Oversized denim jacket — 4 pieces overlap, 43 wears to break even at ₩3,000 per wear."*

## How we used the Clothsy AI try-on API

The key lives only on the server (`CLOTHSY_API_KEY`); the browser talks to WearLoop's own `/api/*`.

- **`POST /images`** — the shopper photo (one upload, reusable 24 h) and garment photos (`garmentImageId` path). Product-image pieces go by URL (`garmentImageUrl`). Both paths were exercised in the live run.
- **`POST /tryons`** with an **`Idempotency-Key`** (a UUID per click, reused on every retry so a retry can never charge twice) and the flat payload: `personImageId`, `garmentImageId` or `garmentImageUrl`, `title` (≤ 120 chars), `consent: true`. The API answers **202** `{id, pollUrl}` at once.
- **`GET /tryons/{id}`** every 2.5 s in a worker thread until `success` or `failed`. The look record stores the try-on id and poll count, so if the server restarts mid-render the next start resumes polling from the stored id. (`run_sync` and its 202 → poll follow-up are kept for scripts.)
- **`resultUrl`** (valid 24 h) is downloaded immediately as bytes and written untouched to server storage, so the API's embedded XMP AI label survives: `Iptc4xmpExt:DigitalSourceType = compositeWithTrainedAlgorithmicMedia`, `xmp:CreatorTool = Clothsy AI`, description "AI-generated virtual try-on preview made with Clothsy AI…".
- **Error codes are data.** The API's SCREAMING_CASE codes are folded into canonical codes (`PERSON_PHOTO_REJECTED` → `person_photo_rejected`, `INSUFFICIENT_CREDITS`, `RATE_LIMITED`, `UNAVAILABLE` → `server_error`, …). `429/500/502/503` and network timeouts retry with backoff 1-2-4 s and honour `Retry-After`; `400/401/402/403/413/422` are never retried and are shown on the look card with their code and message.
- **Lifetimes handled.** Image ids live 24 h: the record stores `expiresAt`, and WearLoop silently re-uploads the shopper's own copy (kept at `data/shopper_photo.jpg` next to, not inside, the served media folder) before the next try-on once it has expired.
- **Pre-flight validation** — JPEG/PNG magic bytes, ≤ 4 MB, https-only garment URLs and the consent gate are checked before any request is sent, so a bad file never costs a credit.

What happened on the live run (HackTheFashion week, evening of 22 Dec): four looks finished for four wardrobe pieces — **10 m 37 s** (red cardigan), **10 m 34 s** (cream cardigan), **17 m 12 s** (denim pinafore set, the product-URL path) and **16 m 15 s** (oversized denim jacket, retried after a rate limit). The API docs say most results are ready in under 30 s; during hackathon peak the queue was clearly much longer. That is why WearLoop treats a try-on as a **job with an elapsed timer**, not a blocking spinner. Starting several try-ons in one minute also hit the documented rate limit (12 starts/min): one look came back `rate_limited`, showed the API message and a *Try again* button, and was retried afterwards (one earlier retry came back `START_FAILED`, "No credit was used", and the next attempt succeeded).

## How we built it

- **`wearloop/clothsy.py`** — the API client: image validation, the flat try-on payload, `Idempotency-Key`, retry/backoff with `Retry-After`, error-code mapping, `create_tryon` → `poll` → `download_result`, plus the `run_sync` path.
- **`wearloop/service.py`** — wardrobe, cost per wear, purchase check, the render lifecycle (prepare → execute → approve), photo-id refresh and resume-after-restart.
- **`wearloop/cpe.py`** — cost per wear, break-even, colour distance, duplicate scoring and verdict (pure functions).
- **`wearloop/store.py`** — atomic JSON store behind a small interface; **`wearloop/mock.py`** — a network-free demo provider so the app runs without a key.
- **Flask app (`app.py`, `templates/`, `static/`)** — `POST /api/looks` → 202 pending look, `GET /api/looks/<id>` polling, multipart garment upload, `POST /api/purchase-check`.
- **Tests: 155 with pytest**, no network, no key — `test_cpe.py` (wardrobe maths), `test_clothsy.py` (validation, consent gate, payload contract, idempotency key generated/reused/rejected, 202 → poll follow-up, retry + `Retry-After`, API code mapping, polling cadence, timeout), `test_service.py` (garment upload, expired photo-id re-upload, create-tryon → poll path, resume after restart, caching, error paths, approval), `test_api.py` (routes, 202 + polling, multipart upload, full demo round trip). GitHub Actions runs the suite on every push.
- **Tooling**: `tools/live_run.py` drives the real flow against a local server with the live key (results in `data/`); `tools/shots.py` screenshots the real app in Chromium (Playwright); `tools/make_thumb.py` builds the 1350×900 thumbnail from the real render.

## Challenges

- **The client was written before the key arrived.** When the Clothsy key landed, checking it against the live API showed the payload is flat (`personImageId` / `garmentImageUrl`), `Idempotency-Key` is required, `POST /tryons` answers 202 and must then be polled, a failed try-on carries `message`, and error codes are SCREAMING_CASE. We rewrote the client to the real contract and pinned every point with tests.
- **A 10-minute queue breaks a blocking request.** The sync endpoint itself returns 202 after ~45 s. Moving to create → poll with the job id stored on the look means a page reload or server restart keeps the render alive, and the shopper sees how long it has been.
- **The rate limit is real.** Three simultaneous starts hit `rate_limited`; the look card shows the API's own message and offers *Try again* instead of silently dying.
- **Consent and labels.** Consent is a hard gate in both UI and client (`consent_required`); every render is labelled in the card, in alt text and in the file's own metadata.

## Accomplishments

- A live end-to-end run: one shopper photo uploaded, four wardrobe pieces (three garment photos uploaded via `POST /images`, one product-URL piece via `garmentImageUrl`), four real try-on renders stored (10–17 minutes each during the hackathon queue), approvals, and a purchase check verdict computed from the wardrobe.
- 155 passing tests and a green CI workflow covering the API contract point by point.
- A UI that stays honest under API reality: pending timer, error codes, rate-limit messages, AI badges, photo-id expiry handling.

## What we learned

- Try-on latency is a UX problem before it is a model problem: a timer and a resumable job made a 10-minute wait usable.
- The most useful try-on is your *own* wardrobe: uploading a photo of a piece you already own (`garmentImageId`) is the flow people would keep using.
- Branching on API codes instead of prose is what keeps the error states honest.

## Honest limits

- The demo shopper is a Pexels stock model (credited in `demo_assets/CREDITS.md`), not the author; in real use the shopper uploads their own photo and ticks consent.
- The demo wardrobe's prices and wear counts are illustrative.
- Try-on time depends on the API queue (10.5–17 minutes during hackathon peak in our run; docs say typically under 30 s).
- Storage is a single JSON file; there is no multi-user auth.
- There is no hosted URL: a live try-on needs a server-side API key. Run `python app.py` for demo mode with no key, or `CLOTHSY_API_KEY=… python app.py` for live mode — the repository's `data/` folder contains the demo run's real results.

## Credits and AI assistance

Built solo by **KIM JUNGHYUN** (@kim006z) for HackTheFashion Global'26 (submission period 8–31 Dec 2026; project started 15–16 Dec 2026). An AI coding assistant (Pickle) was used as a pair-programmer for code and copy. Demo photos are free stock photos from Pexels (see `demo_assets/CREDITS.md`). The demo video uses a text-to-speech narration.
