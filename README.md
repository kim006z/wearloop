# WearLoop

**Try on what you already own — before you buy one more.**

WearLoop is a wardrobe app built on the [Clothsy AI try-on API](https://clothsyai.fabricvton.com/docs/api/). You upload one photo of yourself and the pieces you already own, see them on your body, and get a straight answer when you are about to buy something that duplicates your wardrobe.

Track: **Styling & Wardrobe** (HackTheFashion Global'26). Demo video (1:47, screen recording of the local app on the 22 Dec live run): <https://youtu.be/mZ5Og7dAlTs> · Devpost: <https://devpost.com/software/wearloop-try-on-what-you-already-own>

The V2 submission story is in `docs/submission_v2.md`, with the three-step review notes in `docs/submission_v2_review.md`. The shorter original text is kept in `docs/submission.md`. Earlier narrated slideshow video: <https://youtu.be/k-bZfZU0gHE>.

---

## Why

Online shopping is guesswork and the cost of that guesswork is a return. But the bigger waste is quieter: we buy a fourth black jacket, wear it twice, and it sits at ₩2,900 a wear while three others wait in the closet. WearLoop attacks both halves: what will it look like on *me* (virtual try-on), and do I already own this (wardrobe overlap + cost per wear).

## What it does

1. **One photo.** Upload a full-body photo once. It is sent to the try-on engine from the server only, and the app refuses to run a try-on without an explicit adult-consent tick.
2. **Your wardrobe.** Add pieces with name, category, colour, price paid and times worn — and a photo of the piece (uploaded to `POST /images`) or a product image URL. Each piece shows its live **cost per wear** and how many more wears it needs to reach your target (default ₩3,000).
3. **Looks on you.** Press *Try on* and the garment is rendered on your photo. The app returns at once with a pending look and polls the job until the image is ready — a real try-on queues behind the API sometimes, so the card shows an elapsed timer. Every render is **kept only after you approve it** — the human check happens before anything enters your wardrobe. Every render carries a visible **AI try-on** badge and alt text (the API also embeds a machine-readable AI label in the file, which WearLoop keeps by storing the bytes untouched).
4. **Before you buy.** Paste the product you are considering. WearLoop scores it against what you own (category, colour distance in RGB, name-word overlap) and answers in one line: *"Your wardrobe already covers this: washed denim jacket — 2 pieces overlap, break-even at 40 wears."*

## The Clothsy API in this app

| Step | Endpoint | Where |
| --- | --- | --- |
| Upload the shopper's photo → `img_…` id (24 h) | `POST /images` | `wearloop/clothsy.py` → `upload_image`; `WearLoopService.set_person_photo` |
| Upload a garment photo → `img_…` id | `POST /images` | `attach_garment_image`, `add_item(..., garment=…)` |
| Start a try-on (`personImageId` + `garmentImageId` or `garmentImageUrl` + `title` + `consent`, `Idempotency-Key`) | `POST /tryons` → 202 `{id, pollUrl}` | `create_tryon` (storefront path) |
| Poll every 2.5 s until `success` / `failed` | `GET /tryons/{id}` | `poll` (background worker thread; resumes after a restart) |
| One blocking call (fallback / scripts) | `POST /tryons/sync` → 200 or 202, then poll | `run_sync` |
| Fetch the finished image (`resultUrl`, valid 24 h) | `resultUrl` | `download_result` — bytes written to `data/media/` as-is |

Details that come straight from the API docs and are covered by tests:

- **Payload shape**: flat `personImageId` / `garmentImageUrl` / `garmentImageId` / `title` (≤120 chars) / `consent: true`.
- **Idempotency-Key** on every `POST /tryons*` (8–128 chars of `A-Za-z0-9_-`, a UUID per click, reused on retry so a retry can never charge twice).
- **202 means "still working"** — `run_sync` follows a 202 with `GET /tryons/{id}` polling.
- **Error codes**: the API's SCREAMING_CASE codes (`PERSON_PHOTO_REJECTED`, `INSUFFICIENT_CREDITS`, `RATE_LIMITED`, `UNAVAILABLE`, …) are folded into canonical codes; `429/500/502/503` and network timeouts retry with backoff 1-2-4 s and honour `Retry-After`; `400/401/402/403/413/422` are not retried and are shown to the user with their code.
- **Image id lifetime (24 h)**: the record stores `expiresAt`; when it passes, WearLoop silently re-uploads the shopper's own copy (kept server-side at `data/shopper_photo.jpg`, not in the served media folder) before the next try-on.
- **Pre-flight validation**: JPEG/PNG magic bytes, ≤ 4 MB and consent are checked before any request, so a bad file never costs a credit.
- **Rate limit (12 starts/min)**: surfaced as `rate_limited` with a *Try again* button on the look card.

The API key lives in `CLOTHSY_API_KEY` on the server and is never rendered into a template or returned by an endpoint.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# demo mode: no key needed, renders a placeholder image
python app.py            # http://localhost:5055

# live mode
export CLOTHSY_API_KEY=clothsy_live_…
python app.py
```

The header badge shows **Live try-on** or **Demo mode**, so nobody mistakes a placeholder for a real render.

`data/` in this repository holds a real demo run made with the live API (one shopper photo, four wardrobe pieces, the rendered looks and their records). Start the app with the same `data/` folder to see the finished looks; without a key the app starts in demo mode.

To regenerate the demo video, `tools/record_demo.py` drives the local app in Chromium (demo mode on a copy of `data/`, no API calls) and records it to `.tmp/v2/rec/`; the 1:47 cut is `docs/demo_v2_live.mp4`.

## Tests

```bash
python -m pytest -q
```

**155 tests**, no network, no API key:

- `tests/test_cpe.py` — cost per wear, break-even, colour distance, duplicate scoring, verdict, ranking.
- `tests/test_clothsy.py` — image validation before upload, consent gate, https-only garments, the flat payload contract, `Idempotency-Key` (generated / reused / rejected), 202 → poll follow-up, retry with `Retry-After`, API code mapping, polling cadence, timeout, error mapping.
- `tests/test_service.py` — wardrobe operations, garment upload, photo-id expiry re-upload, create-tryon → poll path, resume after restart, render caching/force, provider failure paths, approval.
- `tests/test_api.py` — Flask routes including the 202 pending look + `GET /api/looks/<id>` polling, multipart garment upload and a full try-on round trip in demo mode.

CI runs the same suite on every push (`.github/workflows/ci.yml`).

## Design notes

- **Server-only key.** The browser never sees the key; the app is a thin client over its own `/api/*`.
- **Consent is a hard gate** in both the UI and `ClothsyClient` (`consent_required`), and the app is for adults, per the API's terms.
- **Renders are labelled AI.** The result card carries an `AI try-on` badge, alt text says "AI-generated try-on", and the stored file keeps the API's embedded XMP label (written as-is, never re-encoded).
- **Human in the loop.** `approved` is a separate state; approved looks sort first.
- **Storefront-shaped job flow.** `POST /api/looks` returns 202 with a pending look; the browser polls `GET /api/looks/<id>`. A look left processing when the server restarts keeps polling from its stored `tryon_id`.
- **Storage** is a JSON file with atomic writes (`wearloop/store.py`) — enough for a demo instance, isolated behind a small interface so it can become Postgres later.
- **Failure is data.** `insufficient_credits`, `rate_limited`, `person_photo_rejected` and the rest are surfaced with their codes, and `retryable` tells the UI whether a retry is worth it.

## Demo assets and credits

`demo_assets/` holds the photos used for the demo run. They are free Pexels stock photos (Pexels licence — free to use): shopper photo by Darina Belonogova (pexels.com/photo/8788797), garment photos by Polina Chistyakova (36129313), Eugenia Remark (13918752) and a crop of Ron Lach's rack photo (8386639). The shopper is a stock model, not the author; in a real deployment the shopper uploads their own photo with the consent tick. See `demo_assets/CREDITS.md`.

## What I would build next

- A wear log from calendar/photo metadata so cost per wear updates without typing.
- Outfit-level try-on: several garments in one look.
- A shopping URL import that fills title, colour and price automatically.

## Licence

MIT — see `LICENSE`.
