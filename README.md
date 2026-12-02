# PhotoSheet Studio Suite — Passport Photo Studio (Web + Desktop)

Passport-photo studio: upload photos → background remove → manual crop
(1.2 x 1.4 inch @ 300 DPI, locked 6:7) → finish settings (background
colour, border, brightness/contrast/…) → A4 sheet (2480 x 3508 px @
300 DPI, 6 copies per row, line by line) → download PNG/PDF or print.

This repo has two parts:

- **`web/` — the hosted web app (Flask).** This is what runs on Render.
- **`desktop/` — the Windows desktop app (Tkinter, v1.1 source).**
  Run it on a PC with `run.bat`. Same features, same ClipDrop engine.

## How background removal works

Both apps use the **ClipDrop Remove Background API**
(`POST https://clipdrop-api.co/remove-background/v1`).

- Free tier: **100 credits**, 1 photo = 1 credit, 60 requests/minute.
- No watermark on the output.
- When the credits run out, the API answers HTTP 402 — make a new free
  ClipDrop account with a new Gmail, get a new key, and set it again.

## API key — never in this repo

The key comes **only** from the `CLIPDROP_API_KEY` environment variable.

- **On Render:** Dashboard → your web service → Environment → add
  `CLIPDROP_API_KEY` → Save (the service restarts). `render.yaml` declares
  the variable with `sync: false` so its value is never stored in git.
- **Locally:** `export CLIPDROP_API_KEY=your_key_here` before starting.
- **Desktop app:** Settings button (top of the window) → paste the key →
  Save. It is stored in `%APPDATA%/PhotoSheetStudioSuite/.env` on that PC
  only — never in this repo.

If the key is missing, the web app still starts; `/api/remove` answers
with a clear error telling the user to set the key. Nothing crashes,
and no key is ever hardcoded anywhere in this repo.

## Run the web app locally

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r web/requirements.txt
export CLIPDROP_API_KEY=your_key_here
python -m web.app                # or: python web/app.py
```

Open http://localhost:5000

## Deploy on Render (free)

1. Push this repo to GitHub.
2. Render Dashboard → New → Web Service → pick the repo.
   Render reads `render.yaml` automatically: free plan, Python,
   build `pip install -r web/requirements.txt`,
   start `gunicorn web.app:app --bind 0.0.0.0:$PORT`.
3. Set the `CLIPDROP_API_KEY` environment variable in the dashboard.
4. Deploy. Your URL is `https://photosheet-studio.onrender.com`
   (or whatever name Render gives it).

Notes for the free plan: the service sleeps after 15 minutes of no
traffic and wakes on the next visit (first load takes ~30 seconds).
Uploads are held in memory only — nothing is stored on the server.

## Web app endpoints

| Route | What it does |
|---|---|
| `GET /` | The studio page (upload → crop → finish → A4 sheet) |
| `GET /health` | `{"status": "ok"}` |
| `GET /api/status` | `{"key_set": true/false}` — is background removal available? |
| `POST /api/remove` | multipart `image_file` → cutout PNG + `X-Remaining-Credits` header |
| `POST /api/sheet` | multipart `photos[]` + finish settings → A4 sheet PNG (or PDF with `format=pdf`) |

## Desktop app (Windows)

In `desktop/`: double-click `run.bat`. First run installs Python
packages once (internet needed, no admin). Then: Upload Photo → crop
each photo (the editor opens by itself, one photo after another) →
background is removed automatically → Copies → Add to Sheet → Print Out.
