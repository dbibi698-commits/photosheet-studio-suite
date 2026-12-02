"""PhotoSheet Studio Suite — web version (Flask).

Passport-photo studio: upload photos -> background remove (ClipDrop API)
-> manual crop (6:7 / 1.2x1.4 inch @ 300 DPI) -> finish settings
(background colour, border, brightness/contrast/...) -> A4 sheet
(2480x3508 @ 300 DPI, 6 per row, line by line) -> download PNG/PDF/print.

The ClipDrop API key comes ONLY from the CLIPDROP_API_KEY environment
variable. It is never stored in the repo, never hardcoded, never logged.
If it is missing, /api/remove answers with a clear error instead of
crashing. 1 ClipDrop credit = 1 photo.
"""

import io
import os
import sys

from flask import Flask, jsonify, render_template, request, send_file
import requests
from PIL import Image, ImageOps

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core import DEFAULT_SIZE, SIZES, make_sheet, photo_output  # noqa: E402

CLIPDROP_URL = "https://clipdrop-api.co/remove-background/v1"
CLIPDROP_KEY_ENV = "CLIPDROP_API_KEY"
MAX_PHOTOS_PER_SHEET = 42  # 6 per row x 7 rows

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024  # 32 MB uploads


def _clipdrop_key():
    return (os.environ.get(CLIPDROP_KEY_ENV) or "").strip()


# ------------------------------------------------------------------ pages
@app.get("/")
def index():
    return render_template("index.html")


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


@app.get("/api/status")
def status():
    """Tells the UI whether background removal is available (key set)."""
    return jsonify({"key_set": bool(_clipdrop_key())})


# ------------------------------------------------------- background remove
@app.post("/api/remove")
def remove():
    """POST multipart image_file -> cutout PNG (RGBA).

    Headers on success: X-Remaining-Credits, X-Credits-Consumed.
    """
    key = _clipdrop_key()
    if not key:
        return jsonify({
            "error": "CLIPDROP_API_KEY is not set on the server. "
                     "Set it in the Render dashboard (Environment -> "
                     "CLIPDROP_API_KEY) and redeploy, or run locally with "
                     "CLIPDROP_API_KEY set in the environment."
        }), 503

    f = request.files.get("image_file")
    if f is None or not f.filename:
        return jsonify({"error": "No image uploaded (field name: image_file)."}), 400
    try:
        img = Image.open(f.stream)
        img.load()
    except Exception:
        return jsonify({
            "error": "Could not read the uploaded image. Use a JPG, PNG or WEBP photo."
        }), 400

    buf = io.BytesIO()
    ImageOps.exif_transpose(img.convert("RGBA")).save(buf, format="PNG")
    try:
        r = requests.post(
            CLIPDROP_URL,
            headers={"x-api-key": key},
            files={"image_file": ("photo.png", buf.getvalue(), "image/png")},
            timeout=(15, 120),
        )
    except requests.RequestException as exc:
        return jsonify({
            "error": "Could not reach the background-removal service: %s" % exc
        }), 502

    if not r.ok:
        if r.status_code == 402:
            return jsonify({
                "error": "ClipDrop credits are finished (0 left). Create a new "
                         "free ClipDrop account, get a new API key, and set it "
                         "as CLIPDROP_API_KEY."
            }), 402
        if r.status_code in (401, 403):
            return jsonify({
                "error": "ClipDrop API key is not working (HTTP %s). "
                         "Check CLIPDROP_API_KEY." % r.status_code
            }), r.status_code
        if r.status_code == 429:
            return jsonify({
                "error": "ClipDrop rate limit (HTTP 429). Wait a minute and try again."
            }), 429
        return jsonify({
            "error": "Background removal failed (HTTP %s)." % r.status_code
        }), 502

    resp = send_file(io.BytesIO(r.content), mimetype="image/png",
                     download_name="cutout.png")
    for h in ("x-remaining-credits", "x-credits-consumed"):
        if h in r.headers:
            resp.headers[h.replace("x-", "X-").title().replace("-", "-")] = r.headers[h]
    return resp


# ---------------------------------------------------------------- A4 sheet
def _float_field(form, name, default):
    try:
        return float(form.get(name, default))
    except (TypeError, ValueError):
        return float(default)


@app.post("/api/sheet")
def sheet():
    """POST multipart photos[] (cutout PNGs) + finish settings
    -> A4 sheet PNG (or PDF with format=pdf).

    Form fields: copies (1-42, used when no counts are given),
    counts (JSON array of per-file copy counts, same order as photos),
    bg (hex or 'transparent'),
    border (on/off), border_width (1-5), border_colour (hex),
    size (1.2x1.4 | 1.9x1.4), brightness, contrast, saturation,
    sharpness, softening, format (png | pdf).
    """
    files = request.files.getlist("photos")
    if not files:
        return jsonify({"error": "No photos sent (field name: photos)."}), 400

    try:
        copies = max(1, min(42, int(request.form.get("copies", "6"))))
    except ValueError:
        return jsonify({"error": "Copies must be a number from 1 to 42."}), 400
    counts = None
    if request.form.get("counts"):
        try:
            import json
            counts = [max(1, min(42, int(n)))
                      for n in json.loads(request.form["counts"])]
        except (ValueError, TypeError):
            counts = None
    if counts and len(counts) != len(files):
        counts = None

    bg = (request.form.get("bg") or "#2196F3").strip()
    border = (request.form.get("border") or "on").lower() in ("on", "true", "1", "yes")
    try:
        border_width = max(1, min(5, int(request.form.get("border_width", "3"))))
    except ValueError:
        border_width = 3
    border_colour = (request.form.get("border_colour") or "#000000").strip()
    size = request.form.get("size") or DEFAULT_SIZE
    if size not in SIZES:
        size = DEFAULT_SIZE
    filters = [
        _float_field(request.form, "brightness", 1),
        _float_field(request.form, "contrast", 1),
        _float_field(request.form, "saturation", 1),
        _float_field(request.form, "sharpness", 1),
        _float_field(request.form, "softening", 0),
    ]
    state = dict(background=bg, border=border, width=border_width,
                 colour=border_colour, filters=filters, effects=[], size=size)

    items = []
    for i, f in enumerate(files):
        try:
            im = Image.open(f.stream).convert("RGBA")
            im.load()
        except Exception:
            continue
        out = photo_output(im, state)
        if out is not None:
            n = counts[i] if counts else copies
            items.extend([out] * n)
    if not items:
        return jsonify({"error": "No usable photos in the upload."}), 400

    try:
        sheet_img = make_sheet(items, 6)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    fmt = (request.form.get("format") or "png").lower()
    if fmt == "pdf":
        buf = io.BytesIO()
        sheet_img.save(buf, "PDF", resolution=300)
        buf.seek(0)
        return send_file(buf, mimetype="application/pdf", as_attachment=True,
                         download_name="a4-sheet.pdf")
    buf = io.BytesIO()
    sheet_img.save(buf, "PNG", dpi=(300, 300))
    buf.seek(0)
    return send_file(buf, mimetype="image/png", download_name="a4-sheet.png")


# ------------------------------------------------------------- error pages
@app.errorhandler(413)
def too_large(_exc):
    return jsonify({"error": "File too large (max 32 MB)."}), 413


@app.errorhandler(404)
def not_found(_exc):
    return jsonify({"error": "Not found."}), 404


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
