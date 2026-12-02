"""core.py — PhotoSheet Studio Suite v1.1 (reconstructed)

Rebuilt from what app.py uses: CropBox (6:7 / 19:14 fixed-ratio crop),
photo_output (filters + effects + background + border, 300 DPI),
make_sheet (A4 layout, top aligned) and the EFFECTS / DEFAULT tables.

Photo sizes (300 DPI):
  1.2 x 1.4 inch -> 360 x 420 px, ratio 6:7
  1.9 x 1.4 inch -> 570 x 420 px, ratio 19:14
A4 sheet: 2480 x 3508 px @ 300 DPI, max 7 rows per sheet, min 6 per row.
Photos are laid out in a perfectly neat centred grid: equal gaps,
straight rows, equal left/right margins, top aligned.
"""

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

DPI = 300

# size key -> (width px, height px, ratio w, ratio h)
SIZES = {
    "1.2x1.4": (360, 420, 6, 7),
    "1.9x1.4": (570, 420, 19, 14),
}
DEFAULT_SIZE = "1.2x1.4"

A4_W, A4_H = 2480, 3508
SHEET_MARGIN = 60
SHEET_GAP = 20
SHEET_MAX_ROWS = 7

DEFAULT = dict(
    background="#2196F3",
    border=True,
    width=3,
    colour="#000000",
    filters=[1, 1, 1, 1, 0],
    effects=[],
    size=DEFAULT_SIZE,
)


def _hex_to_rgb(value):
    """'#2196F3' -> (33, 150, 243); passes (r, g, b) tuples through."""
    if isinstance(value, (tuple, list)):
        return tuple(int(v) for v in value[:3])
    value = str(value).strip().lstrip("#")
    if len(value) == 6:
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
    return (33, 150, 243)


def _grayscale(img):
    g = ImageOps.grayscale(img.convert("RGB")).convert("RGBA")
    g.putalpha(img.split()[3])
    return g


def _sepia(img):
    rgb = img.convert("RGB")
    px = rgb.load()
    w, h = rgb.size
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            px[x, y] = (
                min(255, int(r * 0.393 + g * 0.769 + b * 0.189)),
                min(255, int(r * 0.349 + g * 0.686 + b * 0.168)),
                min(255, int(r * 0.272 + g * 0.534 + b * 0.131)),
            )
    out = rgb.convert("RGBA")
    out.putalpha(img.split()[3])
    return out


def _warm(img):
    rgb = ImageEnhance.Color(img.convert("RGB")).enhance(1.25)
    r, g, b = rgb.split()
    r = r.point(lambda v: min(255, int(v * 1.08)))
    b = b.point(lambda v: int(v * 0.92))
    out = Image.merge("RGB", (r, g, b)).convert("RGBA")
    out.putalpha(img.split()[3])
    return out


def _cool(img):
    rgb = img.convert("RGB")
    r, g, b = rgb.split()
    r = r.point(lambda v: int(v * 0.92))
    b = b.point(lambda v: min(255, int(v * 1.08)))
    out = Image.merge("RGB", (r, g, b)).convert("RGBA")
    out.putalpha(img.split()[3])
    return out


def _vintage(img):
    out = _sepia(img)
    out = ImageEnhance.Contrast(out.convert("RGB")).enhance(0.9).convert("RGBA")
    out.putalpha(img.split()[3])
    return out


def _vignette(img):
    rgb = img.convert("RGBA")
    w, h = rgb.size
    mask = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(mask)
    d.ellipse([-w * 0.25, -h * 0.25, w * 1.25, h * 1.25], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(radius=max(10, w // 6)))
    dark = Image.new("RGBA", (w, h), (0, 0, 0, 110))
    rgb.paste(Image.composite(dark, Image.new("RGBA", (w, h), (0, 0, 0, 0)), mask),
              (0, 0), mask)
    return rgb


EFFECTS = {
    "Grayscale": _grayscale,
    "Sepia": _sepia,
    "Warm": _warm,
    "Cool": _cool,
    "Vintage": _vintage,
    "Vignette": _vignette,
}


class CropBox:
    """Fixed-ratio crop rectangle in image pixels.

    box is (left, top, right, bottom) as floats. Starts as the largest
    ratio-sized rectangle centred on the image.
    """

    def __init__(self, width, height, ratio=(6, 7)):
        self.w, self.h = int(width), int(height)
        self.rw, self.rh = ratio
        self.box = self._initial()

    def _initial(self):
        rw, rh = self.rw, self.rh
        # largest ratio box that fits
        if self.w * rh <= self.h * rw:
            bw, bh = self.w, self.w * rh / rw
        else:
            bh, bw = self.h, self.h * rw / rh
        x0 = (self.w - bw) / 2
        y0 = (self.h - bh) / 2
        return (x0, y0, x0 + bw, y0 + bh)

    def _clamp(self, box):
        a, b, c, d = box
        w, h = c - a, d - b
        if w < 10:
            w = 10
        if h < 10:
            h = 10
        a = max(0, min(self.w - w, a))
        b = max(0, min(self.h - h, b))
        return (a, b, a + w, b + h)

    def _enforce_ratio(self, box, anchor="center"):
        a, b, c, d = box
        w, h = c - a, d - b
        if w <= 0 or h <= 0:
            return box
        # keep width, adjust height to ratio
        h2 = w * self.rh / self.rw
        if b + h2 <= self.h:
            d = b + h2
        else:
            h2 = self.h - b
            w = h2 * self.rw / self.rh
            c = a + w
            d = b + h2
        return (a, b, c, d)

    def pixels(self):
        a, b, c, d = self.box
        return (int(round(a)), int(round(b)), int(round(c)), int(round(d)))

    def move(self, dx, dy, old=None):
        if old is None:
            old = self.box
        a, b, c, d = old
        self.box = self._clamp((a + dx, b + dy, c + dx, d + dy))

    def resize(self, corner, x, y, old=None):
        if old is None:
            old = self.box
        a, b, c, d = old
        if corner == "nw":
            a, b = x, y
        elif corner == "ne":
            b, c = y, x
        elif corner == "sw":
            a, d = x, y
        else:  # se
            c, d = x, y
        a, c = min(a, c), max(a, c)
        b, d = min(b, d), max(b, d)
        self.box = self._clamp(self._enforce_ratio((a, b, c, d)))

    def scale(self, factor):
        a, b, c, d = self.box
        cx, cy = (a + c) / 2, (b + d) / 2
        w, h = (c - a) * factor, (d - b) * factor
        self.box = self._clamp((cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2))


def _apply_filters(img, filters):
    """filters = [brightness, contrast, saturation, sharpness, softening]
    Slider range 0..2, defaults [1, 1, 1, 1, 0]. Alpha is preserved."""
    if not filters:
        return img
    vals = list(filters) + [1, 1, 1, 1, 0]
    bright, contrast, sat, sharp, soft = vals[:5]
    rgb = img.convert("RGB")
    if bright != 1:
        rgb = ImageEnhance.Brightness(rgb).enhance(float(bright))
    if contrast != 1:
        rgb = ImageEnhance.Contrast(rgb).enhance(float(contrast))
    if sat != 1:
        rgb = ImageEnhance.Color(rgb).enhance(float(sat))
    if sharp != 1:
        rgb = ImageEnhance.Sharpness(rgb).enhance(float(sharp))
    if soft:
        rgb = rgb.filter(ImageFilter.GaussianBlur(radius=float(soft)))
    out = rgb.convert("RGBA")
    if img.mode == "RGBA":
        out.putalpha(img.split()[3])
    return out


def finish_photo(img, state):
    """Filters + effects + background + border on an ALREADY-SIZED image.

    The App keeps a cached fitted copy (360x420 / 570x420) so slider
    drags only re-run this cheap chain instead of re-fitting the
    full-resolution source on every tick. Full resolution is used only
    at export / print time.
    """
    img = _apply_filters(img, state.get("filters"))
    for name in state.get("effects", []):
        fn = EFFECTS.get(name)
        if fn is not None:
            img = fn(img)
    bg = state.get("background", "#2196F3")
    if bg != "transparent":
        base = Image.new("RGBA", img.size, _hex_to_rgb(bg) + (255,))
        base.alpha_composite(img)
        img = base
    if state.get("border"):
        width = max(1, min(5, int(state.get("width", 3))))
        colour = _hex_to_rgb(state.get("colour", "#000000"))
        tw, th = img.size
        d = ImageDraw.Draw(img)
        for i in range(width):
            d.rectangle([i, i, tw - 1 - i, th - 1 - i], outline=colour + (255,))
    return img


def photo_output(image, state):
    """Final passport photo: exact size @ 300 DPI, filters, effects,
    background colour (or transparent), border.

    state: dict(background, border, width, colour, filters, effects, size)
    Returns an RGBA image at the target pixel size.
    """
    if image is None:
        return None
    size_key = state.get("size", DEFAULT_SIZE)
    tw, th, _rw, _rh = SIZES.get(size_key, SIZES[DEFAULT_SIZE])
    img = image.convert("RGBA")
    # exact target size (centre-crop fill)
    img = ImageOps.fit(img, (tw, th), method=Image.LANCZOS)
    return finish_photo(img, state)


def _sheet_cell_size(items, cols):
    """Cell size for the sheet, from the first item's aspect ratio."""
    cols = max(6, int(cols))
    avail_w = A4_W - 2 * SHEET_MARGIN - (cols - 1) * SHEET_GAP
    first = items[0]
    iw, ih = first.size
    cell_w = min(iw, avail_w // cols)
    cell_h = int(round(cell_w * ih / iw))
    return cell_w, cell_h


def make_sheet(items, cols):
    """Lay photos out row by row on ONE A4 sheet (2480x3508 @ 300 DPI),
    top aligned, perfectly neat: a centred grid with equal gaps between
    photos, straight rows, equal left/right margins, no overlap.
    Minimum 6 photos per row. Raises ValueError if more photos than
    fit (7 rows)."""
    cols = max(6, int(cols))
    if not items:
        return Image.new("RGB", (A4_W, A4_H), (255, 255, 255))
    cell_w, cell_h = _sheet_cell_size(items, cols)
    per_sheet = cols * SHEET_MAX_ROWS
    if len(items) > per_sheet:
        raise ValueError(
            "A4 sheet full — max %d photos (%d per row x %d rows). "
            "Clear the sheet or save/print first." % (per_sheet, cols, SHEET_MAX_ROWS)
        )
    sheet = Image.new("RGB", (A4_W, A4_H), (255, 255, 255))
    # Centre the grid horizontally so left and right margins are equal.
    row_w = cols * cell_w + (cols - 1) * SHEET_GAP
    x0 = (A4_W - row_w) // 2
    for i, im in enumerate(items):
        r, c = divmod(i, cols)
        x = x0 + c * (cell_w + SHEET_GAP)
        y = SHEET_MARGIN + r * (cell_h + SHEET_GAP)
        cell = im.convert("RGBA").resize((cell_w, cell_h), Image.LANCZOS)
        sheet.paste(cell.convert("RGB"), (x, y))
    return sheet
