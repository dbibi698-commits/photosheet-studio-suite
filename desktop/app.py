import os
import sys
import io
import json
import uuid
import threading
import copy
from pathlib import Path
from datetime import datetime
import tkinter as tk
from tkinter import (ttk, filedialog, messagebox, colorchooser, simpledialog)
from PIL import (Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont,
                 ImageOps, ImageTk)
import requests
from dotenv import dotenv_values, set_key
from core import (CropBox, photo_output, finish_photo, make_sheet, EFFECTS, DEFAULT)
from tools import Tools, SOCIAL
import printing
import webbrowser

# --- Background-removal engine (ONE place to swap the engine) ---
# ClipDrop Remove Background API (free tier: 100 credits, 1 call = 1
# credit, 60 req/min, NO watermark). Host is clipdrop-api.co — the
# api.clipdrop.co host returns 404.
BG_API_URL = "https://clipdrop-api.co/remove-background/v1"
BG_API_KEY_DEFAULT = ""  # no key in the repo — set CLIPDROP_API_KEY env var or use Settings
BG_API_KEY_ENV = "CLIPDROP_API_KEY"
DATA = Path(os.environ.get('APPDATA', str(Path.home()))) / 'PhotoSheetStudioSuite'
LIB = DATA / 'library'
LIB.mkdir(parents=True, exist_ok=True)
CONFIG = DATA / 'settings.json'
ENV = DATA / '.env'
BINDINGS = {'Upload Photo': '<Control-o>', 'Manual Crop': '<Control-k>', 'Auto Centre Crop': '<Control-Shift-C>', 'Add to Sheet': '<Control-a>', 'Print Out': '<Control-p>', 'Print Setup': '<Control-Shift-P>', 'Print Preview': '<Control-Shift-V>', 'Save Photo': '<Control-s>', 'Save Sheet': '<Control-Shift-S>', 'Library': '<Control-l>', 'Save Library': '<Control-Shift-L>', 'Remove Background': '<Control-b>', 'Rotate': '<Control-r>', 'Flip': '<Control-h>', 'Undo': '<Control-z>', 'Reset Filters': '<Control-Key-0>'}
CREDIT_MSG = 'Credit sesh hoye geche — notun Gmail diye ClipDrop account baniye notun key niye Settings-e paste koro'

def load(p, default):
    try:
        return json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default

def save(p, value):
    temp = p.with_suffix('.tmp')
    temp.write_text(json.dumps(value, indent=2), encoding='utf-8')
    temp.replace(p)

class ScrollPanel(ttk.Frame):
    def __init__(self, parent, width):
        super().__init__(parent, width=width)
        self.pack_propagate(False)
        self.c = tk.Canvas(self, highlightthickness=0, bg='#e6f1f7')
        sb = ttk.Scrollbar(self, command=self.c.yview)
        sb.pack(side='right', fill='y')
        self.c.pack(fill='both', expand=True)
        self.c.configure(yscrollcommand=sb.set)
        self.inner = ttk.Frame(self.c, padding=8)
        wid = self.c.create_window(0, 0, window=self.inner, anchor='nw')
        self.c.bind('<Configure>', (lambda e: self.c.itemconfigure(wid, width=e.width)))
        self.inner.bind('<Configure>', (lambda e: self.c.configure(scrollregion=self.c.bbox('all'))))

    def contains(self, w):
        while w is not None:
            if w == self:
                return True
            w = getattr(w, 'master', None)
        return False


class CropEditor:
    def __init__(self, app, queue=None):
        """Manual crop editor, fullscreen.

        queue: None for a single manual crop, or a dict
        {'entries': [batch entries], 'index': int} for the multi-photo
        flow — Apply advances to the next photo automatically and the
        editor shows 'Photo X of N'. When the last photo is cropped the
        editor closes and background removal starts automatically.
        """
        self.app = app
        self.queue = queue
        self.image = app.image.copy()
        self.mode, self.model = None, CropBox(*self.image.size,
                                              ratio=app.crop_ratio())
        self._disp_cache = None
        self.w = tk.Toplevel(app.root)
        self.w.title('Manual Crop - Move / Corner Resize')
        # Fullscreen (user's instruction). Layout is computed in draw(),
        # which is re-run on every <Configure> — so the photo fills the
        # screen once the window has its real size (v1.0 bug fix: v1.0
        # measured the canvas once at open time and the photo came out
        # tiny at the top-left).
        self.w.attributes('-fullscreen', True)
        self.w.grab_set()
        ttk.Label(self.w, text='Drag inside to move, corners to resize. Arrows move; Shift = 10px; +/- scales; Ctrl+Enter applies.').pack(pady=6)
        body = ttk.Frame(self.w)
        body.pack(fill='both', expand=True)
        self.c = tk.Canvas(body, bg='#283a49', highlightthickness=0)
        self.c.pack(side='left', fill='both', expand=True)
        side = ttk.Frame(body, width=200)
        side.pack(side='right', fill='y')
        side.pack_propagate(False)
        ttk.Label(side, text='Aspect lock ON\n1.2 x 1.4 inch @ 300 DPI',
                  justify='center').pack(pady=6)
        self.queue_var = tk.StringVar(value='')
        self.queue_label = ttk.Label(side, textvariable=self.queue_var,
                                     font=('', 12, 'bold'), justify='center')
        self.queue_label.pack(pady=4)
        self._update_queue_label()
        self.p = tk.Canvas(side, bg='#ccdee7', highlightthickness=0)
        self.p.pack(fill='both', expand=True)
        ttk.Button(side, text='Apply Crop', command=self.apply).pack(fill='x', pady=4, padx=6)
        ttk.Button(side, text='Cancel', command=self.cancel).pack(fill='x', pady=4, padx=6)
        ttk.Button(side, text='Reset Selection', command=self.reset).pack(fill='x', pady=4, padx=6)
        self.c.bind('<Configure>', (lambda e: self.draw()))
        self.c.bind('<Button-1>', self.down)
        self.c.bind('<B1-Motion>', self.move)
        self.c.bind('<ButtonRelease-1>', (lambda e: setattr(self, 'mode', None)))
        self.w.bind('<KeyPress>', self.key)
        self.w.bind('<Control-Return>', (lambda e: self.apply()))
        self.w.bind('<Escape>', (lambda e: self.cancel()))
        self.w.bind('<Destroy>', self._on_destroy)
        self.w.after(50, self.draw)

    def _update_queue_label(self):
        if self.queue is not None:
            n = len(self.queue['entries'])
            self.queue_var.set('Photo %d of %d' % (self.queue['index'] + 1, n))
            self.w.title('Manual Crop - Photo %d of %d' % (self.queue['index'] + 1, n))
        else:
            self.queue_var.set('')
            self.w.title('Manual Crop - Move / Corner Resize')

    def _on_destroy(self, e):
        if e.widget is self.w and self.app._crop_editor is self:
            self.app._crop_editor = None
            self.app._crop_queue = None

    def cancel(self):
        # Stops the queue (already-cropped photos keep their crop).
        if self.queue is not None:
            self.app._crop_queue = None
            self.app.say('Crop queue bondho — baki photo-gulo pore crop koro.')
        self.w.destroy()

    def reset(self):
        self.model = CropBox(*self.image.size, ratio=self.app.crop_ratio())
        self.draw()

    def point(self, e):
        return (e.x - self.ox) / self.scale, (e.y - self.oy) / self.scale

    def draw(self):
        if self.c.winfo_width() < 50 or self.c.winfo_height() < 50:
            # Fullscreen window not laid out yet — retry instead of
            # drawing a tiny photo (the v1.0 crop-editor bug).
            self.w.after(50, self.draw)
            return
        # Display image is cached by canvas size + image identity, so
        # dragging the crop box never re-resizes the photo (no lag).
        cw, ch = self.c.winfo_width(), self.c.winfo_height()
        dkey = (cw // 20, ch // 20, id(self.image))
        if self._disp_cache is None or self._disp_cache[0] != dkey:
            scale = min(max(10, cw - 20) / self.image.width, max(10, ch - 20) / self.image.height)
            sz = max(1, round(self.image.width * scale)), max(1, round(self.image.height * scale))
            # Pixel-exact mapping (WYSIWYG): the effective scale is
            # derived from the ACTUAL resized size, and the same scale
            # and offset are used for drawing the rectangle AND for
            # converting mouse positions back (point()). apply() crops
            # with the very same model box — what you see is what you
            # get, not even a pixel off.
            scale = sz[0] / self.image.width
            im = self.image.resize(sz, Image.Resampling.LANCZOS)
            base = Image.new('RGBA', sz, '#d0d0d0' if self.app.bg == 'transparent' else self.app.bg)
            base.alpha_composite(im)
            ref = ImageTk.PhotoImage(base)
            ox = (cw - sz[0]) / 2
            oy = (ch - sz[1]) / 2
            self._disp_cache = (dkey, ref, scale, ox, oy)
        _k, self.ref, self.scale, self.ox, self.oy = self._disp_cache
        self.c.delete('all')
        self.c.create_image(self.ox, self.oy, image=self.ref, anchor='nw')
        a, b, c, d = self.model.box
        x = self.ox + a * self.scale
        y = self.oy + b * self.scale
        r = self.ox + c * self.scale
        bt = self.oy + d * self.scale
        self.c.create_rectangle(x, y, r, bt, outline='#00ffb3', width=2)
        self.handles = {}
        for n, xx, yy in ('nw', x, y), ('ne', r, y), ('sw', x, bt), ('se', r, bt):
            self.c.create_rectangle(xx - 5, yy - 5, xx + 5, yy + 5, fill='white', outline='#00996e')
            self.handles[n] = xx, yy
        for f in (0.3333333333333333, 0.6666666666666666):
            self.c.create_line(x + (r - x) * f, y, x + (r - x) * f, bt, fill='#b4ddcd', dash=(3, 4))
            self.c.create_line(x, y + (bt - y) * f, r, y + (bt - y) * f, fill='#b4ddcd', dash=(3, 4))
        preview = photo_output(self.image.crop(self.model.pixels()), self.app.state())
        preview.thumbnail((155, 190))
        self.pref = ImageTk.PhotoImage(preview)
        self.p.delete('all')
        self.p.create_image(10, 20, image=self.pref, anchor='nw')
        tw, th, rw, rh, _k = self.app.size_info()
        self.p.create_text(10, 225, text='Live Final Preview\n%d:%d fixed ratio\n%d x %dpx / 300 DPI' % (rw, rh, tw, th), anchor='nw', fill='#173b51')

    def down(self, e):
        self.mode = None
        for n, (x, y) in self.handles.items():
            if not abs(e.x - x) <= 12:
                continue
            if not abs(e.y - y) <= 12:
                continue
            self.mode = n
            break
        px, py = self.point(e)
        a, b, c, d = self.model.box
        if self.mode is None:
            if a <= px <= c:
                if b <= py <= d:
                    self.mode = 'move'
        self.anchor = px, py
        self.old = self.model.box

    def move(self, e):
        if not self.mode:
            return
        x, y = self.point(e)
        if self.mode == 'move':
            self.model.move(x - self.anchor[0], y - self.anchor[1], self.old)
        else:
            self.model.resize(self.mode, x, y, self.old)
        self.draw()

    def key(self, e):
        n = 10 if e.state & 1 else 1
        directions = {'Left': (-n, 0), 'Right': (n, 0), 'Up': (0, -n), 'Down': (0, n)}
        if e.keysym in directions:
            self.model.move(*directions[e.keysym])
            self.draw()
            return 'break'
        if e.char in ('+', '='):
            self.model.scale(1.04)
            self.draw()
            return 'break'
        if e.char == '-':
            self.model.scale(0.96)
            self.draw()
            return 'break'

    def apply(self):
        # WYSIWYG: crop EXACTLY the region inside the green rectangle —
        # the model box was built from the same scale/offset used to
        # draw it, so apply() crops those exact image pixels.
        self.app.history.append(self.app.image.copy())
        box = self.model.pixels()
        self.app.image = self.image.crop(box)
        if self.app.paint_layer is not None:
            self.app.paint_layer = self.app.paint_layer.crop(box)
        self.app.crop_box = None
        self.app._fit_cache, self.app._paint_small = None, None
        if self.queue is not None:
            # Save the crop back into this batch entry, then advance.
            entry = self.queue['entries'][self.queue['index']]
            entry['image'] = self.app.image.copy()
            entry['cropped'] = True
            self.queue['index'] += 1
            if self.queue['index'] < len(self.queue['entries']):
                nxt = self.queue['entries'][self.queue['index']]
                self.app._select_batch_entry(nxt)
                self.image = self.app.image.copy()
                self.model = CropBox(*self.image.size, ratio=self.app.crop_ratio())
                self._disp_cache = None
                self._update_queue_label()
                self.app.render()
                self.draw()
                return
            # All photos cropped — close and remove backgrounds
            # automatically (Auto Remove + Blue ON by default).
            self.app._crop_queue = None
            self.w.destroy()
            self.app.render()
            self.app.say('Sob photo crop hoyeche.')
            if self.app.auto.get():
                self.app.start_batch_remove()
            else:
                self.app.say('Sob photo crop hoyeche — Remove All Backgrounds chaple background remove hobe.')
            return
        self.app.render()
        self.w.destroy()
        self.app.say('Crop applied. Undo restores the previous source image.')


class App:
    def __init__(self, root):
        self.root = root
        self.image, self.cfg = None, load(CONFIG, {})
        self.history, self.original = [], None
        self.busy, self.items = False, []
        self.pending, self.printing = None, False
        self.colour, self.bg = '#000000', '#2196F3'
        self.border = tk.BooleanVar(value=True)
        self.width = tk.IntVar(value=3)
        self.auto = tk.BooleanVar(value=self.cfg.get('auto', True))
        self.cols = tk.IntVar(value=6)
        self.copies = tk.IntVar(value=6)
        self.filters = [tk.DoubleVar(value=n) for n in [1, 1, 1, 1, 0]]
        self.effects = {n: tk.BooleanVar(value=False) for n in EFFECTS}
        self.status = tk.StringVar(value='Ready. Print Out opens the Windows printer-selection dialog.')
        self.tools = Tools(self)
        # Photo size: 1.2 x 1.4 inch is the default (always selected).
        self.size_var = tk.StringVar(value='1.2 x 1.4 inch')
        self.crop_box = None  # toolbar Select tool: non-destructive crop box
        # Photoshop toolbar / paint state (the original photo is never modified)
        self.paint_layer = None
        self.tool_fg = (0, 0, 0)
        self.tool_bg = (255, 255, 255)
        self.brush_size = tk.IntVar(value=8)
        self.active_tool = 'move'
        self._paint_last = None
        self._clone_src = None
        self._clone_offset = None
        self._shape_start = None
        self._shape_kind = None
        self._pv_scale = 1.0
        self._pv_ox = 0
        self._pv_oy = 0
        self._pv_out = None
        self._tool_icons = {}
        self._tool_buttons = {}
        self._face_bbox = None
        # In-memory key override (set by Settings save; cleared on restart)
        self._key_override = None
        # Batch upload queue: each entry is a dict(name, path, original,
        # image, cutout, status, error). Main preview shows one at a time.
        self.batch = []
        self._current_entry = None
        self._batch_busy = False
        # Crop queue: the CropEditor advancing through uploaded photos.
        self._crop_queue = None
        self._crop_editor = None
        # No-lag caches (invalidated whenever the source changes)
        self._fit_cache = None
        self._paint_small = None
        self._sheet_cache = None
        self._sliders = []
        root.title('PhotoSheet Studio Suite')
        root.geometry('1400x900')
        root.minsize(1050, 720)
        root.attributes('-fullscreen', True)
        root.bind('<Escape>', (lambda e: root.attributes('-fullscreen', False)))
        root.bind('<F11>', (lambda e: self.fullscreen()))
        root.bind('<F1>', (lambda e: self.help()))
        root.protocol('WM_DELETE_WINDOW', self.close)
        style = ttk.Style()
        style.theme_use('clam')
        for n in ('TFrame', 'TLabel', 'TCheckbutton', 'TRadiobutton'):
            style.configure(n, background='#e6f1f7', foreground='#183b50')
        style.configure('TButton', padding=7, background='#c9e5f1')
        style.map('TButton', background=[('pressed', '#75c4dc'), ('active', '#adddea')])
        # Visible hover / click animation for every button (the original's
        # hover pulse, strengthened): hover = brighter, press = deeper.
        style.configure('Pulse.TButton', padding=7, background='#8fd0ea')
        style.configure('Pressed.TButton', padding=7, background='#5fb6d4')
        head = ttk.Frame(root, padding=8)
        head.pack(fill='x')
        ttk.Label(head, text='PhotoSheet Studio Suite', font=('Segoe UI', 19, 'bold')).pack(side='left')
        for t, f in ('Close', self.close), ('Windowed / Fullscreen', self.fullscreen), ('Settings', self.settings), ('Photo Library', self.library):
            ttk.Button(head, text=t, command=f).pack(side='right', padx=4)
        footer = ttk.Frame(root, padding=6)
        footer.pack(side='bottom', fill='x')
        for t, f in ('Print Out', self.print_now), ('Print Setup', self.print_setup), ('Print Preview', self.preview), ('Add + Print', self.add_print), ('Save Photo', self.save_photo):
            ttk.Button(footer, text=t, command=f).pack(side='right', padx=3)
        ttk.Label(root, textvariable=self.status, padding=6).pack(side='bottom', fill='x')
        body = ttk.Frame(root)
        body.pack(fill='both', expand=True)
        self.left = ScrollPanel(body, 255)
        self.left.pack(side='left', fill='y')
        self.right = ScrollPanel(body, 350)
        self.right.pack(side='right', fill='y')
        middle = ttk.Frame(body, padding=8)
        middle.pack(fill='both', expand=True)
        l = self.left.inner
        r = self.right.inner
        def btn(p, t, f):
            ttk.Button(p, text=t, command=f).pack(fill='x', pady=3)

        for t, f in ('Upload Photo', self.upload), ('Manual Crop / Move / Resize', self.crop), ('Auto Centre Crop', self.auto_crop), ('API Key / .env Settings', self.settings), ('Remove Background', self.remove_bg), ('Background Colour', self.pick_bg), ('Transparent Background', (lambda: self.set_bg('transparent'))):
            btn(l, t, f)
        ttk.Label(l, text='Background Colours').pack(anchor='w', pady=(6, 2))
        _palette = [('White', (255, 255, 255)), ('Black', (0, 0, 0)),
                    ('Red', (220, 0, 0)), ('Green', (0, 180, 0)),
                    ('Yellow', (255, 220, 0)), ('Grey', (128, 128, 128)),
                    ('Sky Blue', (135, 206, 235)), ('Pink', (255, 182, 193)),
                    ('Orange', (255, 140, 0)), ('Purple', (128, 0, 128)),
                    ('Navy', (0, 0, 128)), ('Brown', (139, 69, 19))]
        _prow = None
        for _i, (_name, _rgb) in enumerate(_palette):
            if _i % 4 == 0:
                _prow = ttk.Frame(l)
                _prow.pack(fill='x', pady=1)
            tk.Button(_prow, bg='#%02x%02x%02x' % _rgb, width=4, height=1,
                      relief='groove', bd=1,
                      command=(lambda c=_rgb: self.set_bg_colour(c))).pack(side='left', padx=2)
        ttk.Checkbutton(l, text='Auto Remove + Blue', variable=self.auto).pack(anchor='w')
        ttk.Checkbutton(l, text='Automatic Border', variable=self.border, command=self.schedule_render).pack(anchor='w', pady=5)
        row = ttk.Frame(l)
        row.pack()
        for n in range(1, 6):
            ttk.Radiobutton(row, text=str(n), variable=self.width, value=n, command=self.schedule_render).pack(side='left')
        btn(l, 'Border Colour', self.pick_border)
        for n, v in zip(['Brightness', 'Contrast', 'Saturation', 'Sharpness', 'Softening'], self.filters):
            ttk.Label(l, text=n).pack(anchor='w')
            sc = ttk.Scale(l, from_=0, to=2, variable=v, command=(lambda _: self.schedule_render()))
            sc.pack(fill='x')
            # Release = final full render (drags render the cached preview).
            sc.bind('<ButtonRelease-1>', (lambda e: self.render()))
            self._sliders.append(sc)
        ttk.Label(l, text='Photo Effects').pack(pady=6)
        for n, v in self.effects.items():
            ttk.Checkbutton(l, text=n, variable=v, command=self.schedule_render).pack(anchor='w')
        for t, f in ('Reset Filters + Effects', self.reset_filters), ('Rotate Right', self.rotate), ('Flip Horizontal', self.flip), ('Undo Image Edit', self.undo), ('Restore Original', self.restore), ('Reset Original', self.reset_original), ('Save to Library', self.save_library):
            btn(l, t, f)
        ttk.Label(l, text='ClipDrop free key — 100 credit, watermark nei.',
                  font=('', 8), foreground='#555555').pack(pady=(10, 0))
        ttk.Label(l, text='Batch Queue — ekbar-e onek photo (prottek photo 1 ClipDrop credit).').pack(anchor='w', pady=(8, 2))
        self.batch_list = tk.Listbox(l, height=6)
        self.batch_list.pack(fill='x', pady=2)
        self.batch_list.bind('<<ListboxSelect>>', (lambda e: self._on_batch_select()))
        for t, f in ('Remove All Backgrounds', self.start_batch_remove), ('Add All Ready to Sheet', self.add_all_ready), ('Clear Batch', self.clear_batch):
            btn(l, t, f)
        size_row = ttk.Frame(middle)
        size_row.pack(fill='x')
        # Crop is ALWAYS 1.2 x 1.4 inch @ 300 DPI (6:7, 360x420px) — no
        # exceptions, no size selector. The aspect lock stays ON.
        self.preview_label = ttk.Label(size_row, text='Live final photo preview | 1.2 x 1.4 inch | 300 DPI')
        self.preview_label.pack(side='left')
        edit_body = ttk.Frame(middle)
        edit_body.pack(fill='both', expand=True)
        self._build_toolbar(edit_body)
        self.editor = tk.Canvas(edit_body, bg='#293c49', highlightthickness=0)
        self.editor.pack(side='left', fill='both', expand=True)
        self.editor.bind('<Configure>', (lambda e: self.schedule_render()))
        self.editor.bind('<ButtonPress-1>', self._tool_press)
        self.editor.bind('<B1-Motion>', self._tool_drag)
        self.editor.bind('<ButtonRelease-1>', self._tool_release)
        btn(middle, 'Open Manual Crop Editor', self.crop)
        ttk.Label(r, text='A4 Sheet — 210 x 297 mm', font=('Segoe UI', 13, 'bold')).pack()
        row = ttk.Frame(r)
        row.pack(pady=6)
        ttk.Label(row, text='Per Row ').pack(side='left')
        # Minimum 6 per row — the 3-per-row option is gone (6 is the floor).
        cb = ttk.Combobox(row, textvariable=self.cols, values=[6, 7, 8], width=3, state='readonly')
        cb.pack(side='left')
        cb.bind('<<ComboboxSelected>>', (lambda e: self.layout()))
        ttk.Label(row, text=' Copies ').pack(side='left')
        ttk.Spinbox(row, from_=1, to=42, textvariable=self.copies, width=4).pack(side='left')
        btn(r, 'Add to Sheet', self.add)
        self.paper = tk.Canvas(r, height=420, bg='#ccdfe8', highlightthickness=0)
        self.paper.pack(fill='x', pady=8)
        self.paper.bind('<Configure>', (lambda e: self.render_sheet()))
        for t, f in ('Remove Last Photo', self.remove_last), ('Clear Sheet', self.clear), ('Save A4 PDF / PNG', self.save_sheet), ('Print Preview', self.preview), ('Print Setup', self.print_setup), ('Print Out - Choose Printer', self.print_now):
            btn(r, t, f)
        self.bound, self.actions = [], {'Upload Photo': self.upload, 'Manual Crop': self.crop, 'Auto Centre Crop': self.auto_crop, 'Add to Sheet': self.add, 'Print Out': self.print_now, 'Print Setup': self.print_setup, 'Print Preview': self.preview, 'Save Photo': self.save_photo, 'Save Sheet': self.save_sheet, 'Library': self.library, 'Save Library': self.save_library, 'Remove Background': self.remove_bg, 'Rotate': self.rotate, 'Flip': self.flip, 'Undo': self.undo, 'Reset Filters': self.reset_filters}
        self.apply_shortcuts()
        self.build_menu()
        self.seen = set()
        self.animation_scan()
        root.bind_all('<MouseWheel>', self.wheel, add='+')
        self.restore_state(self.cfg.get('last_edit', {}))
        self.render_sheet()

    def build_menu(self):
        bar = tk.Menu(self.root)
        self.root.configure(menu=bar)
        def menu(title, items):
            m = tk.Menu(bar, tearoff=0)
            bar.add_cascade(label=title, menu=m)
            for text, fn in items:
                m.add_command(label=text, command=fn)
            return m

        menu('File', [('Upload Photo', self.upload), ('Save Single Photo', self.save_photo), ('Save A4 Sheet', self.save_sheet), ('Photo Library', self.library), ('Save to Library', self.save_library), ('Exit', self.close)])
        menu('Photo', [('Manual Crop', self.crop), ('Auto Centre Crop', self.auto_crop), ('Remove Background', self.remove_bg), ('API Settings', self.settings), ('Rotate Right', self.rotate), ('Flip Horizontal', self.flip), ('Undo Image Edit', self.undo), ('Reset Filters / Effects', self.reset_filters)])
        menu('Print', [('Print Out - Select Printer', self.print_now), ('Print Setup', self.print_setup), ('Print Preview', self.preview), ('Reset Saved Printer Settings', self.reset_printer), ('Windows Printers', self.windows_printers)])
        menu('PDF Tools', [('JPG / Images to PDF', self.tools.jpg_pdf), ('PDF to JPG', self.tools.pdf_jpg), ('PDF Page Resizer', self.tools.pdf_resize)])
        menu('Search', [(n + ' Search', (lambda n=n: self.tools.search(n))) for n in ['Google', 'Bing', 'DuckDuckGo']])
        menu('Social Links', [(n, (lambda u=u: webbrowser.open(u, new=2))) for n, u in SOCIAL.items()])
        _web_items = [('Add Website Shortcut', self.tools.custom_link)]
        for _name, _url in self.cfg.get('links', {}).items():
            _web_items.append((_name, (lambda u=_url: webbrowser.open(u, new=2))))
        menu('Web Shortcuts', _web_items)
        menu('Keyboard', [('Shortcut List', self.help), ('Add / Change Shortcut', self.edit_shortcut), ('Reset Keyboard Shortcuts', self.reset_shortcuts)])
        menu('View', [('Windowed / Fullscreen', self.fullscreen)])

    def say(self, s):
        self.status.set(s)

    def fullscreen(self):
        self.root.attributes('-fullscreen', not self.root.attributes('-fullscreen'))

    def windows_printers(self):
        if os.name == 'nt':
            os.startfile('ms-settings:printers')
            return
        messagebox.showinfo('Windows Required', 'Printer Settings is available on Windows.')

    def wheel(self, e):
        if e.widget.winfo_toplevel() != self.root or isinstance(e.widget, (ttk.Entry, ttk.Combobox, ttk.Spinbox, ttk.Scale)):
            return
        for p in self.left, self.right:
            if not p.contains(e.widget):
                continue
            p.c.yview_scroll(-int(e.delta / 120) or (-1 if e.delta > 0 else 1), 'units')
            break

    def animation_scan(self):
        def walk(w):
            if str(w) not in self.seen:
                self.seen.add(str(w))
                if isinstance(w, ttk.Button):
                    # Clear visible hover + click animation on every button.
                    w.bind('<Enter>', (lambda e: e.widget.configure(style='Pulse.TButton')), add='+')
                    w.bind('<Leave>', (lambda e: e.widget.configure(style='TButton')), add='+')
                    w.bind('<ButtonPress-1>', (lambda e: e.widget.configure(style='Pressed.TButton')), add='+')
                    w.bind('<ButtonRelease-1>', (lambda e: e.widget.configure(style='Pulse.TButton')), add='+')
                elif isinstance(w, (ttk.Checkbutton, ttk.Radiobutton, ttk.Scale, ttk.Combobox, ttk.Spinbox)):
                    w.bind('<Enter>', (lambda e: self.pulse(e.widget)), add='+')
                    w.bind('<ButtonPress-1>', (lambda e: self.pulse(e.widget)), add='+')
            for child in w.winfo_children():
                walk(child)

        walk(self.root)
        self.root.after(200, self.animation_scan)

    def pulse(self, w):
        w.state(['active'])
        w.after(110, (lambda: None))

    def shortcut_map(self):
        return {**BINDINGS, **self.cfg.get('shortcuts', {})}

    def apply_shortcuts(self):
        for key in self.bound:
            self.root.unbind(key)
        self.bound = []
        for action, key in self.shortcut_map().items():
            if action not in self.actions:
                continue
            def invoke(e, action=action):
                if e.widget.winfo_toplevel() != self.root or isinstance(e.widget, (tk.Entry, ttk.Entry, ttk.Combobox, ttk.Spinbox, tk.Text)):
                    return
                self.actions[action]()
                return 'break'

            try:
                self.root.bind(key, invoke)
                self.bound.append(key)
            except tk.TclError:
                continue

    def help(self):
        messagebox.showinfo('Shortcuts', '\n'.join((f'{action}: {key}' for action, key in self.shortcut_map().items())) + '\n\nF11: fullscreen | Esc: windowed\nCrop: arrows move; Shift = 10px; +/- resize; Ctrl+Enter applies.\nText fields keep normal text shortcuts.')

    def edit_shortcut(self):
        w = tk.Toplevel(self.root)
        w.title('Add / Change Keyboard Shortcut')
        w.geometry('560x210')
        action = tk.StringVar(value='Upload Photo')
        key = tk.StringVar(value='<Control-o>')
        ttk.Label(w, text='Action').pack()
        cb = ttk.Combobox(w, textvariable=action, values=list(self.actions), state='readonly', width=45)
        cb.pack()
        ttk.Label(w, text='Tk key sequence, e.g. <Control-Shift-U>').pack(pady=5)
        ttk.Entry(w, textvariable=key, width=45).pack()
        cb.bind('<<ComboboxSelected>>', (lambda e: key.set(self.shortcut_map().get(action.get(), ''))))
        def done():
            seq = key.get().strip()
            if seq in ('<Escape>', '<F11>', '<F1>'):
                messagebox.showerror('Shortcut', 'This key is reserved.')
                return
            if any(s.lower() == seq.lower() for a, s in self.shortcut_map().items() if a != action.get()):
                messagebox.showerror('Shortcut', 'Sequence already assigned.')
                return
            try:
                probe = tk.Frame(w)
                probe.bind(seq, (lambda e: None))
                probe.destroy()
                self.cfg.setdefault('shortcuts', {})[action.get()] = seq
                self.persist()
                self.apply_shortcuts()
                w.destroy()
            except tk.TclError as e:
                messagebox.showerror('Shortcut', str(e))
                return

        ttk.Button(w, text='Save Shortcut', command=done).pack(pady=10)

    def reset_shortcuts(self):
        self.cfg['shortcuts'] = {}
        self.persist()
        self.apply_shortcuts()

    def state(self):
        _tw, _th, _rw, _rh, key = self.size_info()
        return dict(background=self.bg, border=self.border.get(), width=self.width.get(), colour=self.colour, filters=[v.get() for v in self.filters], effects=[n for n, v in self.effects.items() if v.get()], size=key)

    def restore_state(self, s):
        if not s:
            return
        self.bg = s.get('background', '#2196F3')
        self.border.set(s.get('border', True))
        self.width.set(max(1, min(5, int(s.get('width', s.get('border_width', 3))))))
        self.colour = s.get('colour', s.get('border_colour', '#000000'))
        for v, n in zip(self.filters, s.get('filters', [1, 1, 1, 1, 0])):
            v.set(n)
        for n, v in self.effects.items():
            v.set(n in s.get('effects', []))
        if s.get('size') == '1.9x1.4':
            self.size_var.set('1.9 x 1.4 inch')
        else:
            self.size_var.set('1.2 x 1.4 inch')
        self._update_size_label()
        self.schedule_render()

    def persist(self):
        self.cfg.update(auto=self.auto.get(), last_edit=self.state())
        save(CONFIG, self.cfg)

    def ready(self):
        if self.busy:
            messagebox.showinfo('Please Wait', 'Background removal is running.')
            return False
        if self.image is None:
            messagebox.showinfo('Photo Required', 'Upload a photo first.')
            return False
        return True

    def key(self):
        # Load order: this session's saved key -> .env file(s) -> env var
        # -> no baked-in key (env-var / Settings only).
        if getattr(self, '_key_override', None):
            return self._key_override
        base = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).parent
        paths = [ENV, DATA.parent / 'PhotoSheetStudioPro' / '.env', DATA.parent / 'PhotoSheetStudio' / '.env', base / '.env']
        found = next((dotenv_values(p).get(BG_API_KEY_ENV) for p in paths if dotenv_values(p).get(BG_API_KEY_ENV)), None) or os.environ.get(BG_API_KEY_ENV)
        return found or BG_API_KEY_DEFAULT

    def upload(self):
        """Upload Photo — multi-select: one dialog, many photos.

        New uploads NEVER clear the sheet: already-added photos stay
        put, and the new ones line up after them when added.
        Photos are decoded in a BACKGROUND thread (never the UI thread,
        so the window never says 'Not Responding'), then the crop
        editor opens automatically for the first photo.
        """
        if self.busy:
            return
        paths = filedialog.askopenfilenames(filetypes=[('Images', '*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff')])
        if not paths:
            return
        self.say('Photo load hocche — %d ta...' % len(paths))
        def load_work():
            loaded, failed = [], []
            for i, p in enumerate(paths, 1):
                try:
                    with Image.open(p) as im:
                        orig = ImageOps.exif_transpose(im).convert('RGBA')
                    loaded.append((p, orig))
                except Exception as e:
                    failed.append((os.path.basename(p), str(e)))
                self.root.after(0, (lambda i=i, n=len(paths): self.say('Photo load hocche — %d of %d...' % (i, n))))
            def done():
                if failed:
                    messagebox.showerror('Upload', '\n'.join('%s: %s' % f for f in failed))
                if not loaded:
                    self.say('Kono photo load holo na.')
                    return
                added = []
                for p, orig in loaded:
                    entry = {'name': os.path.basename(p), 'path': p, 'original': orig,
                             'image': orig.copy(), 'cutout': None, 'status': 'Uploaded',
                             'error': '', 'cropped': False, 'added': False}
                    self.batch.append(entry)
                    added.append(entry)
                self._refresh_batch_list()
                self._select_batch_entry(added[0])
                self.say('%d photo upload hoyeche.' % len(added))
                self._start_crop_queue(added)
            self.root.after(0, done)
        threading.Thread(target=load_work, daemon=True).start()

    def _start_crop_queue(self, entries):
        """Open the crop editor for the first photo; Apply advances to
        the next one automatically until every photo is cropped."""
        if self._crop_editor is not None:
            return
        queue = {'entries': list(entries), 'index': 0}
        self._crop_queue = queue
        self._select_batch_entry(entries[0])
        self._crop_editor = CropEditor(self, queue=queue)

    def crop(self):
        if self.ready():
            self._crop_editor = CropEditor(self)

    def settings(self):
        """API Key Settings dialog (header Settings button + left-panel
        'API Key / .env Settings' button open the same dialog).

        One masked field + Show/Hide toggle + Save Key + status line.
        No key is baked in — the field starts empty unless a key was saved before.
        Saving writes the key to the .env file (permanent) AND updates
        the running app at once (no restart needed).
        """
        w = tk.Toplevel(self.root)
        w.title('API Key Settings')
        w.geometry('520x280')
        w.transient(self.root)
        w.grab_set()
        ttk.Label(w, text='ClipDrop API key', font=('', 13, 'bold')).pack(pady=(12, 4))
        ttk.Label(w, text='Notun key paste koro. Baked-in key kokhono dekhano hoy na.',
                  justify='center').pack(pady=4)
        status_var = tk.StringVar(value='Key set ache' if self.key() else 'Key nei — key paste koro')
        ttk.Label(w, textvariable=status_var).pack(pady=4)
        entry = ttk.Entry(w, show='*', width=60)
        entry.pack(fill='x', padx=16, pady=6)
        show_var = tk.BooleanVar(value=False)
        def toggle_show():
            entry.config(show='' if show_var.get() else '*')
        ttk.Checkbutton(w, text='Show key', variable=show_var, command=toggle_show).pack(anchor='w', padx=16)
        def save_key():
            new_key = entry.get().strip()
            if not new_key:
                messagebox.showinfo('API Key Settings', 'Key khali — age key paste koro.')
                return
            try:
                ENV.parent.mkdir(parents=True, exist_ok=True)
                ENV.touch(exist_ok=True)
                set_key(str(ENV), BG_API_KEY_ENV, new_key)
                self._key_override = new_key
                status_var.set('Key set ache')
                entry.delete(0, 'end')
                messagebox.showinfo('API Key Settings', 'Notun key save hoyeche — ekhuni kaj korbe, restart dorkar nei.')
            except Exception as e:
                messagebox.showerror('API Key Settings', str(e))
                return
        btn_row = ttk.Frame(w)
        btn_row.pack(pady=10)
        ttk.Button(btn_row, text='Save Key', command=save_key).pack(side='left', padx=4)
        ttk.Button(btn_row, text='Close', command=w.destroy).pack(side='left', padx=4)

    def _bg_remove(self, im, key):
        """One ClipDrop background-removal call. Returns the RGBA cutout
        or raises RuntimeError with a plain message."""
        b = io.BytesIO()
        im.save(b, format='PNG')
        r = requests.post(BG_API_URL, headers={'x-api-key': key}, files={'image_file': ('photo.png', b.getvalue(), 'image/png')}, timeout=(15, 120))
        if not r.ok:
            if r.status_code == 402:
                raise RuntimeError(CREDIT_MSG)
            if r.status_code in (401, 403):
                raise RuntimeError('API key kaj korche na (HTTP %s). Key sesh / limit sesh hote pare.' % r.status_code)
            if r.status_code == 429:
                raise RuntimeError('API limit sesh (HTTP 429). Ektu pore abar try koro.')
            raise RuntimeError(f'API {r.status_code}: {r.text[:350]}')
        return Image.open(io.BytesIO(r.content)).convert('RGBA')

    def remove_bg(self):
        if not self.ready():
            return
        key = self.key()
        if not key:
            self.settings()
            return
        self.busy, im = True, self.image.copy()
        self.loading(0)
        def work():
            try:
                result = self._bg_remove(im, key)
                self.root.after(0, (lambda: self.removed(result)))
            except Exception as e:
                self.root.after(0, (lambda msg=str(e): self.failed(msg)))
                return

        threading.Thread(target=work, daemon=True).start()

    # ---------------------------------------------------------- batch queue
    def _refresh_batch_list(self):
        lb = getattr(self, 'batch_list', None)
        if lb is None:
            return
        lb.delete(0, 'end')
        for i, e in enumerate(self.batch):
            lb.insert('end', '%s — %s' % (e['name'], e['status']))
            if e is self._current_entry:
                lb.selection_set(i)

    def _select_batch_entry(self, entry):
        # Save the current photo's working image back into its entry.
        if self._current_entry is not None and self._current_entry in self.batch and self.image is not None:
            self._current_entry['image'] = self.image.copy()
        self._current_entry = entry
        self.original = entry['original'].copy()
        self.image = entry['image'].copy() if entry.get('image') is not None else entry['original'].copy()
        self.history = []
        self.paint_layer = None
        self.crop_box = None
        self._fit_cache, self._paint_small = None, None
        self.render()
        self._refresh_batch_list()

    def _on_batch_select(self):
        sel = self.batch_list.curselection()
        if not sel:
            return
        entry = self.batch[sel[0]]
        if entry is not self._current_entry:
            self._select_batch_entry(entry)

    def start_batch_remove(self):
        """Remove backgrounds for every 'Uploaded' batch photo, one by
        one, in a background thread. Each photo costs 1 ClipDrop credit.
        Removal runs on the CROPPED working image (entry['image']), so
        the crop is never lost."""
        pending = [e for e in self.batch if e['status'] == 'Uploaded']
        if not pending:
            if not self.batch:
                messagebox.showinfo('Batch khali', 'Age photo upload koro.')
            return
        if self._batch_busy:
            return
        # Sync the current photo's working image into its entry, then
        # snapshot every removal input on the UI thread — the worker
        # thread never touches live UI state (no freeze, no race).
        if self._current_entry is not None and self.image is not None:
            self._current_entry['image'] = self.image.copy()
        work = [(e, e['image'].copy()) for e in pending]
        self._batch_busy = True
        threading.Thread(target=self._batch_remove_worker, args=(work,), daemon=True).start()

    def _batch_remove_worker(self, work):
        total = len(work)
        for i, (entry, snapshot) in enumerate(work, 1):
            if entry['status'] != 'Uploaded':
                continue
            entry['status'] = 'Removing'
            self.root.after(0, self._refresh_batch_list)
            self.root.after(0, (lambda i=i, t=total: self.say('Photo %d of %d background remove hocche...' % (i, t))))
            try:
                result = self._bg_remove(snapshot, self.key())
            except Exception as e:
                entry['status'] = 'Failed'
                entry['error'] = str(e)
                self.root.after(0, self._refresh_batch_list)
                if entry is self._current_entry:
                    self.root.after(0, (lambda msg=str(e): self.failed(msg)))
                continue
            entry['cutout'] = result
            entry['image'] = result.copy()
            entry['status'] = 'Ready'
            self.root.after(0, self._refresh_batch_list)
            if entry is self._current_entry:
                def _apply_current(e=entry, r=result):
                    self.history.append(self.image.copy())
                    self.bg, self.image = '#2196F3', r
                    self._fit_cache, self._paint_small = None, None
                    self.render()
                    self.say('Background removed; blue applied.')
                self.root.after(0, _apply_current)
        self._batch_busy = False
        if any(e['status'] == 'Uploaded' for e in self.batch):
            self.start_batch_remove()
            return
        self.root.after(0, (lambda: self.say('Batch background remove sesh — Ready photo-gulo sheet-e add koro.')))

    def add_all_ready(self):
        """Add every Ready batch photo to the sheet — same as Add to
        Sheet (which is batch-aware too)."""
        return self.add()

    def add(self):
        """Add to Sheet — batch-aware (the multi-photo flow):
        if Ready batch photos are waiting, ALL of them go onto the A4
        sheet line by line (Copies each), AFTER the photos already on
        the sheet. Otherwise the current photo is added (Copies)."""
        if not self.ready():
            return False
        try:
            n = self.copies.get()
            if not 1 <= n <= 42:
                raise ValueError('Copies must be 1 to 42.')
        except Exception as e:
            messagebox.showerror('Sheet', str(e))
            return False
        pending = [e for e in self.batch if e['status'] == 'Ready' and not e.get('added')]
        try:
            if pending:
                new_items = []
                for e in pending:
                    im = photo_output(e['cutout'], self.state())
                    new_items.extend([im.copy() for _ in range(n)])
                make_sheet(self.items + new_items, self.cols.get())
                self.items += new_items
                for e in pending:
                    e['added'] = True
                self.render_sheet()
                self.say(f'{len(new_items)} photos on A4 ({len(pending)} photo x {n} copies).')
                return True
            im = self.final_photo()
            new = self.items + [im.copy() for _ in range(n)]
            make_sheet(new, self.cols.get())
            self.items = new
            self.render_sheet()
            self.say(f'{len(new)} photos on A4. Save to Library separately to preserve editable photo.')
        except Exception as e:
            messagebox.showerror('Sheet', str(e))
            return False
        return True

    def clear_batch(self):
        if self._batch_busy:
            messagebox.showinfo('Please Wait', 'Background removal is running.')
            return
        self.batch = []
        self._current_entry = None
        self._refresh_batch_list()
        self.say('Batch clear hoyeche.')

    def loading(self, n):
        if self.busy:
            self.say('Removing background' + '.' * (n % 4))
            self.root.after(350, (lambda: self.loading(n + 1)))

    def removed(self, result):
        self.busy = False
        self.history.append(self.image.copy())
        self.bg, self.image = '#2196F3', result
        if self._current_entry is not None:
            self._current_entry['cutout'] = result
            self._current_entry['image'] = result.copy()
            self._current_entry['status'] = 'Ready'
            self._refresh_batch_list()
        self.render()
        self.say('Background removed; blue applied.')

    def failed(self, msg):
        self.busy = False
        self.say('Removal failed; original background remains.')
        if msg == CREDIT_MSG:
            w = tk.Toplevel(self.root)
            w.title('Credit Sesh')
            w.geometry('460x200')
            w.transient(self.root)
            w.grab_set()
            ttk.Label(w, text=msg, wraplength=420, justify='center').pack(pady=16, padx=12)
            row = ttk.Frame(w)
            row.pack(pady=8)
            ttk.Button(row, text='Settings-e Key Boshao',
                       command=(lambda: (w.destroy(), self.settings()))).pack(side='left', padx=4)
            ttk.Button(row, text='Close', command=w.destroy).pack(side='left', padx=4)
            return
        messagebox.showerror('Background Removal', msg)

    def _fitted(self):
        """Cached downscaled copy of the working image at target size.

        Rebuilt only when the source image or the photo size changes —
        so slider drags re-run only the cheap filter chain, never the
        full-resolution fit. Two-step downscale (fast BILINEAR to
        <=800px first, then LANCZOS) so even a 12MP phone photo never
        blocks the UI thread. Full resolution is used at export/print.
        """
        if self.image is None:
            return None
        tw, th, _rw, _rh, key = self.size_info()
        cache_key = (id(self.image), key)
        if self._fit_cache is None or self._fit_cache[0] != cache_key:
            src = self.image.convert('RGBA')
            if src.width > 800 or src.height > 800:
                src = src.copy()
                src.thumbnail((800, 800), Image.BILINEAR)
            self._fit_cache = (cache_key, ImageOps.fit(
                src, (tw, th), method=Image.LANCZOS))
        return self._fit_cache[1]

    def output(self):
        out = finish_photo(self._fitted().copy(), self.state())
        if self.paint_layer is not None and out is not None:
            if self._paint_small is None:
                self._paint_small = self.paint_layer.resize(out.size, Image.LANCZOS)
            out.alpha_composite(self._paint_small)
        return out

    def final_photo(self):
        """output() cropped to the toolbar Select box (if any)."""
        im = self.output()
        if self.crop_box is not None and self.image is not None:
            iw, ih = self.image.size
            sx, sy = im.size[0] / iw, im.size[1] / ih
            x0, y0, x1, y1 = self.crop_box
            box = (int(x0 * sx), int(y0 * sy), int(x1 * sx), int(y1 * sy))
            im = im.crop(box).resize(im.size, Image.LANCZOS)
        return im

    def schedule_render(self):
        if self.pending is not None:
            self.root.after_cancel(self.pending)
        self.pending = self.root.after(40, self.render)

    def render(self):
        if self.pending is not None:
            self.root.after_cancel(self.pending)
            self.pending = None
        if self.image is None:
            return
        im = self.output()
        base = Image.new('RGBA', im.size, '#d0d0d0')
        base.alpha_composite(im)
        base.thumbnail((max(10, self.editor.winfo_width() - 24), max(10, self.editor.winfo_height() - 24)))
        self.ref = ImageTk.PhotoImage(base)
        self.editor.delete('all')
        cx, cy = self.editor.winfo_width() / 2, self.editor.winfo_height() / 2
        self.editor.create_image(cx, cy, image=self.ref)
        # display mapping: output-image coords -> canvas coords
        self._pv_scale = base.size[0] / im.size[0] if im.size[0] else 1.0
        self._pv_ox = cx - base.size[0] / 2
        self._pv_oy = cy - base.size[1] / 2
        self._pv_out = im.size
        if self.crop_box is not None:
            x0, y0, x1, y1 = self.crop_box
            iw, ih = self.image.size
            fx, fy = im.size[0] / iw, im.size[1] / ih
            self.editor.create_rectangle(self._pv_ox + x0 * fx * self._pv_scale,
                                         self._pv_oy + y0 * fy * self._pv_scale,
                                         self._pv_ox + x1 * fx * self._pv_scale,
                                         self._pv_oy + y1 * fy * self._pv_scale,
                                         outline='#19E68C', width=2)

    def auto_crop(self):
        if not self.ready():
            return
        w, h = self.image.size
        rw, rh = self.crop_ratio()
        tw = min(w, max(1, round(h * rw / rh)))
        th = min(h, max(1, round(tw * rh / rw)))
        self.history.append(self.image.copy())
        # Two-step fit (fast BILINEAR to <=800px first) — a 12MP photo
        # never blocks the UI thread here.
        src = self.image
        if src.width > 800 or src.height > 800:
            src = src.copy()
            src.thumbnail((800, 800), Image.BILINEAR)
        self.image = ImageOps.fit(src, (tw, th))
        self.paint_layer = None
        self._fit_cache, self._paint_small = None, None
        self.render()
        self.say('Auto centre crop applied, not face detection.')

    def rotate(self):
        if self.ready():
            self.history.append(self.image.copy())
            self.image = self.image.transpose(Image.Transpose.ROTATE_270)
            if self.paint_layer is not None:
                self.paint_layer = self.paint_layer.transpose(Image.Transpose.ROTATE_270)
            self.crop_box = None
            self._fit_cache, self._paint_small = None, None
            self.render()

    def flip(self):
        if self.ready():
            self.history.append(self.image.copy())
            self.image = ImageOps.mirror(self.image)
            if self.paint_layer is not None:
                self.paint_layer = ImageOps.mirror(self.paint_layer)
            self.crop_box = None
            self._fit_cache, self._paint_small = None, None
            self.render()

    def undo(self):
        if not self.busy:
            if self.history:
                self.image = self.history.pop()
                self.render()

    def restore(self):
        if self.ready():
            self.history.append(self.image.copy())
            self.image = self.original.copy()
            self.paint_layer = None
            self.crop_box = None
            self._fit_cache, self._paint_small = None, None
            self.render()

    def reset_filters(self):
        for v, n in zip(self.filters, [1, 1, 1, 1, 0]):
            v.set(n)
        for v in self.effects.values():
            v.set(False)
        self.render()

    def set_bg(self, c):
        self.bg = c
        self.render()

    def pick_bg(self):
        c = colorchooser.askcolor(title='Background Colour')[1]
        if c:
            self.set_bg(c)

    def pick_border(self):
        c = colorchooser.askcolor(title='Border Colour')[1]
        if c:
            self.colour = c
            self.render()

    def save_library(self):
        if not self.ready():
            return
        folder = LIB / uuid.uuid4().hex
        src, orig, final, state = self.image.copy(), self.original.copy(), self.final_photo(), self.state()
        self.say('Library-te save hocche...')
        def work():
            try:
                folder.mkdir()
                src.save(folder / 'source.png')
                orig.save(folder / 'original.png')
                final.save(folder / 'photo.png', dpi=(300, 300))
                save(folder / 'edit.json', dict(name=datetime.now().strftime('%Y-%m-%d %H:%M:%S'), state=state))
                self.persist()
                self.root.after(0, (lambda: self.say('Photo and edit settings saved to Library.')))
            except Exception as e:
                self.root.after(0, (lambda msg=str(e): messagebox.showerror('Library Save', msg)))
        threading.Thread(target=work, daemon=True).start()

    def library(self):
        w = tk.Toplevel(self.root)
        w.title('Photo Library')
        w.geometry('850x600')
        body = ttk.Frame(w)
        body.pack(fill='both', expand=True)
        listing = tk.Listbox(body, width=36)
        sb = ttk.Scrollbar(body, command=listing.yview)
        listing.configure(yscrollcommand=sb.set)
        listing.pack(side='left', fill='both')
        sb.pack(side='left', fill='y')
        c = tk.Canvas(body, bg='#ccdde7')
        c.pack(fill='both', expand=True)
        records = [p for p in LIB.iterdir() if p.is_dir() and (p / 'edit.json').exists()]
        for p in records:
            listing.insert('end', load(p / 'edit.json', {}).get('name', p.name))
        def selected():
            if listing.curselection():
                return records[listing.curselection()[0]]

        def show(e=None):
            p = selected()
            if p is None:
                return
            try:
                with Image.open(p / 'photo.png') as im:
                    im.thumbnail((max(50, c.winfo_width() - 20), max(50, c.winfo_height() - 20)))
                    c.ref = ImageTk.PhotoImage(im)
                c.delete('all')
                c.create_image(10, 10, image=c.ref, anchor='nw')
            except Exception as e:
                messagebox.showerror('Library', str(e))
                return

        def reopen():
            if self.busy:
                return
            p = selected()
            if p is None:
                return
            try:
                with Image.open(p / 'source.png') as im:
                    self.image = im.convert('RGBA').copy()
                with Image.open(p / 'original.png') as im:
                    self.original = im.convert('RGBA').copy()
                self.history = []
                self.paint_layer = None
                self.crop_box = None
                self._current_entry = None
                self._fit_cache, self._paint_small = None, None
                self.restore_state(load(p / 'edit.json', {}).get('state', {}))
                self.render()
                w.destroy()
            except Exception as e:
                messagebox.showerror('Library', str(e))
                return

        listing.bind('<<ListboxSelect>>', show)
        listing.bind('<Double-Button-1>', (lambda e: reopen()))
        ttk.Button(w, text='Open for Editing', command=reopen).pack(pady=8)

    def layout(self):
        if len(self.items) > 7 * self.cols.get():
            self.cols.set(6)
            messagebox.showwarning('Layout', 'Too many photos for %d columns; kept 6.' % self.cols.get())
        self.render_sheet()

    def sheet_thumb(self, max_w, max_h):
        """Small preview thumbnail of the cached A4 sheet, exact A4
        ratio (1:1.4142), cached by sheet + size bucket so Configure
        events never re-resize the full 2480x3508 image."""
        key = (len(self.items), self.cols.get(), tuple(id(im) for im in self.items))
        if self._sheet_cache is None or self._sheet_cache[0] != key:
            try:
                self._sheet_cache = (key, make_sheet(self.items, self.cols.get()))
            except Exception as e:
                self.say(str(e))
                return None
        tw = max(10, int(max_w // 20) * 20)
        th = max(10, int(max_h // 20) * 20)
        tkey = (key, tw, th)
        if getattr(self, '_sheet_thumb_cache', None) is None or self._sheet_thumb_cache[0] != tkey:
            sheet = self._sheet_cache[1]
            scale = min(tw / sheet.width, th / sheet.height)
            size = (max(1, int(sheet.width * scale)), max(1, int(sheet.height * scale)))
            self._sheet_thumb_cache = (tkey, sheet.resize(size, Image.BILINEAR))
        return self._sheet_thumb_cache[1]

    def render_sheet(self):
        # The preview looks like a real white A4 paper page: exact A4
        # ratio (letterboxed — fit whole page, never stretched/cropped),
        # white page on a grey-blue desk with a subtle page shadow.
        thumb = self.sheet_thumb(max(10, self.paper.winfo_width() - 12), 410)
        if thumb is None:
            return
        self.sheet_ref = ImageTk.PhotoImage(thumb)
        cw, ch = self.paper.winfo_width(), 420
        px = (cw - thumb.width) / 2
        py = (ch - thumb.height) / 2
        self.paper.delete('all')
        # subtle page edge / shadow so it reads as physical paper
        self.paper.create_rectangle(px + 4, py + 4, px + thumb.width + 4, py + thumb.height + 4,
                                    fill='#8fa5b3', outline='')
        self.paper.create_image(px, py, image=self.sheet_ref, anchor='nw')

    def remove_last(self):
        if self.items:
            self.items.pop()
            self.render_sheet()

    def clear(self):
        if messagebox.askyesno('Clear Sheet', 'Remove all photos from this sheet? Library photos remain.'):
            self.items = []
            self.render_sheet()

    def save_photo(self):
        if not self.ready():
            return
        p = filedialog.asksaveasfilename(defaultextension='.png', filetypes=[('PNG', '*.png'), ('JPEG', '*.jpg')])
        if not p:
            return
        im = self.final_photo()
        self.say('Photo save hocche...')
        def work():
            try:
                if Path(p).suffix.lower() in ('.jpg', '.jpeg'):
                    bg = Image.new('RGB', im.size, 'white')
                    bg.paste(im, mask=im.getchannel('A'))
                    out = bg
                else:
                    out = im
                out.save(p, dpi=(300, 300))
                self.persist()
                self.root.after(0, (lambda: self.say('Single photo saved.')))
            except Exception as e:
                self.root.after(0, (lambda msg=str(e): messagebox.showerror('Save', msg)))
        threading.Thread(target=work, daemon=True).start()

    def save_sheet(self):
        p = filedialog.asksaveasfilename(defaultextension='.pdf', filetypes=[('A4 PDF', '*.pdf'), ('A4 PNG', '*.png')])
        if not p:
            return
        cols = self.cols.get()
        items = list(self.items)
        self.say('Sheet save hocche...')
        def work():
            try:
                im = make_sheet(items, cols)
                if Path(p).suffix.lower() == '.pdf':
                    im.save(p, 'PDF', resolution=300)
                else:
                    im.save(p, dpi=(300, 300))
                self.root.after(0, (lambda: self.say('Sheet saved. Print at Actual Size / 100%.')))
            except Exception as e:
                self.root.after(0, (lambda msg=str(e): messagebox.showerror('Save', msg)))
        threading.Thread(target=work, daemon=True).start()

    def preview(self):
        w = tk.Toplevel(self.root)
        w.title('Print Preview')
        w.geometry('700x850')
        c = tk.Canvas(w, bg='#ccdfe8')
        c.pack(fill='both', expand=True)
        ttk.Button(w, text='Print Out - Select Printer', command=self.print_now).pack(pady=6)
        def draw(e=None):
            # Real A4 paper look: exact 1:1.4142 ratio, letterboxed,
            # white page with a subtle shadow on the grey-blue desk.
            thumb = self.sheet_thumb(max(10, c.winfo_width() - 20), max(10, c.winfo_height() - 20))
            if thumb is None:
                return
            c.ref = ImageTk.PhotoImage(thumb)
            cw, ch = c.winfo_width(), c.winfo_height()
            px = (cw - thumb.width) / 2
            py = (ch - thumb.height) / 2
            c.delete('all')
            c.create_rectangle(px + 5, py + 5, px + thumb.width + 5, py + thumb.height + 5,
                               fill='#8fa5b3', outline='')
            c.create_image(px, py, image=c.ref, anchor='nw')

        c.bind('<Configure>', draw)

    def reset_printer(self):
        self.cfg.pop('native_printer', None)
        self.persist()
        self.say('Saved printer settings cleared. Choose a printer again.')

    def print_setup(self):
        try:
            dc, settings = printing.select(self.root.winfo_id(), self.cfg.get('native_printer'), setup=True)
            if dc:
                printing.release(dc)
            if settings:
                self.cfg['native_printer'] = settings
                self.persist()
                self.say('Printer setup saved for this Windows user.')
                return
        except Exception as e:
            messagebox.showerror('Print Setup', str(e))
            return

    def add_print(self):
        if self.add():
            self.print_now()

    def print_now(self):
        if self.printing:
            return
        if not self.items:
            messagebox.showinfo('Empty Sheet', 'Add photos first.')
            return
        dc = None
        try:
            image = make_sheet(self.items, self.cols.get())
            dc, settings = printing.select(self.root.winfo_id(), self.cfg.get('native_printer'))
            if not dc:
                return
            self.cfg['native_printer'] = settings
            self.persist()
        except Exception as e:
            if dc:
                printing.release(dc)
            messagebox.showerror('Print', str(e))
            return
        self.printing = True
        self.say('Submitting to the printer selected in Windows...')
        def work():
            try:
                printing.send(dc, image)
                self.root.after(0, (lambda: self.print_done('Sheet submitted to the Windows print queue.')))
            except Exception as e:
                self.root.after(0, (lambda msg=str(e): self.print_done(msg, True)))
                return

        threading.Thread(target=work, daemon=True).start()

    def print_done(self, msg, error=False):
        self.printing = False
        self.say(msg)
        if error:
            messagebox.showerror('Print', msg)

    # ---------------------------------------------------------- size
    # Crop is ALWAYS locked to 1.2 x 1.4 inch @ 300 DPI (6:7, 360x420px).
    def size_info(self):
        return (360, 420, 6, 7, '1.2x1.4')

    def crop_ratio(self):
        return (6, 7)

    def on_size_change(self):
        self._update_size_label()
        self.schedule_render()

    def _update_size_label(self):
        self.preview_label.config(text='Live final photo preview | 1.2 x 1.4 inch | 300 DPI')

    # ---------------------------------------------------------- background colour
    def set_bg_colour(self, rgb):
        """Palette click: apply the colour as background immediately."""
        self.bg = '#%02x%02x%02x' % tuple(rgb)
        self.render()

    # ---------------------------------------------------------- reset original
    def reset_original(self):
        """Restore the ORIGINAL uploaded photo: every edit undone in one go.

        Sliders back to default, crop undone, brush/eraser/clone/text/
        shape paint undone, background changes undone. The original photo
        was kept in memory untouched from upload time, so this always works.
        """
        if self.original is None and self.image is None:
            messagebox.showinfo('Photo nei', 'Age ekta photo kholo.')
            return
        if self.original is not None:
            self.image = self.original.copy()
        self.history = []
        self.paint_layer = None
        self.crop_box = None
        self._fit_cache, self._paint_small = None, None
        for v, n in zip(self.filters, [1, 1, 1, 1, 0]):
            v.set(n)
        for v in self.effects.values():
            v.set(False)
        self.bg = '#2196F3'
        self.border.set(True)
        self.width.set(3)
        self.colour = '#000000'
        self.size_var.set('1.2 x 1.4 inch')
        self._update_size_label()
        self._select_tool('move')
        self.render()
        self.say('Original photo restore hoyeche — abar Remove Background chap dao.')

    # ---------------------------------------------------------- Photoshop toolbar
    def _make_tool_icon(self, name):
        """Draw a 24x24 Photoshop-style tool icon with PIL."""
        s = 24
        img = Image.new('RGBA', (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        ink = (11, 61, 102, 255)
        if name == 'move':
            d.line([12, 4, 12, 20], fill=ink, width=2)
            d.line([4, 12, 20, 12], fill=ink, width=2)
            d.polygon([(12, 2), (9, 6), (15, 6)], fill=ink)
            d.polygon([(12, 22), (9, 18), (15, 18)], fill=ink)
            d.polygon([(2, 12), (6, 9), (6, 15)], fill=ink)
            d.polygon([(22, 12), (18, 9), (18, 15)], fill=ink)
        elif name == 'select':
            for i in range(0, 15, 5):
                d.line([5 + i, 5, 5 + i + 3, 5], fill=ink, width=2)
                d.line([5 + i, 18, 5 + i + 3, 18], fill=ink, width=2)
                d.line([5, 5 + i, 5, 5 + i + 3], fill=ink, width=2)
                d.line([18, 5 + i, 18, 5 + i + 3], fill=ink, width=2)
        elif name == 'crop':
            d.line([4, 9, 4, 4, 9, 4], fill=ink, width=2)
            d.line([15, 4, 20, 4, 20, 9], fill=ink, width=2)
            d.line([4, 15, 4, 20, 9, 20], fill=ink, width=2)
            d.line([15, 20, 20, 20, 20, 15], fill=ink, width=2)
        elif name == 'brush':
            d.line([5, 19, 16, 8], fill=ink, width=3)
            d.ellipse([14, 4, 20, 10], fill=ink)
        elif name == 'eraser':
            d.polygon([(6, 14), (12, 8), (19, 15), (13, 21)],
                      fill=(255, 182, 193, 255), outline=ink)
        elif name == 'clone':
            d.ellipse([7, 4, 17, 14], outline=ink, width=2)
            d.line([12, 14, 12, 20], fill=ink, width=3)
            d.line([8, 20, 16, 20], fill=ink, width=2)
        elif name == 'text':
            try:
                fnt = ImageFont.load_default(size=18)
            except Exception:  # noqa: BLE001
                fnt = ImageFont.load_default()
            d.text((7, 3), 'T', font=fnt, fill=ink)
        elif name == 'rect':
            d.rectangle([5, 6, 19, 18], outline=ink, width=2)
        elif name == 'ellipse':
            d.ellipse([5, 6, 19, 18], outline=ink, width=2)
        elif name == 'face':
            d.ellipse([5, 4, 19, 20], outline=ink, width=2)
            d.ellipse([9, 10, 11, 12], fill=ink)
            d.ellipse([13, 10, 15, 12], fill=ink)
            d.arc([9, 13, 15, 18], start=20, end=160, fill=ink, width=1)
        return ImageTk.PhotoImage(img)

    def _build_toolbar(self, parent):
        bar = tk.Frame(parent, bg='#E8E8E8', width=48)
        bar.pack(side='left', fill='y', padx=(0, 6))
        bar.pack_propagate(False)
        # NOTE: no Zoom tool and no Eyedropper tool (both removed at the
        # user's request — delete kore dao). Colour picking is covered by
        # the background multi-colour palette and the Border Colour picker.
        tools = [
            ('move', 'Move'), ('select', 'Select / Crop box'),
            ('crop', 'Crop editor'), ('brush', 'Brush'),
            ('eraser', 'Eraser'), ('clone', 'Clone stamp'),
            ('text', 'Text'), ('rect', 'Rectangle'),
            ('ellipse', 'Ellipse'), ('face', 'Face tool'),
        ]
        for name, _tip in tools:
            icon = self._make_tool_icon(name)
            self._tool_icons[name] = icon
            b = tk.Button(bar, image=icon, bg='#F5F5F5', relief='raised', bd=1,
                          width=28, height=28,
                          command=lambda n=name: self._select_tool(n))
            b.pack(pady=2)
            self._tool_buttons[name] = b
        self._fg_btn = tk.Button(bar, bg='#000000', width=3, height=1,
                                 command=self._pick_tool_fg)
        self._fg_btn.pack(pady=2)
        self._bg_btn = tk.Button(bar, bg='#FFFFFF', width=3, height=1,
                                 command=self._pick_tool_bg)
        self._bg_btn.pack(pady=2)
        tk.Button(bar, text='⇄', command=self._swap_tool_colours, width=3).pack(pady=1)
        tk.Label(bar, text='Size', bg='#E8E8E8', font=('', 8)).pack()
        tk.Spinbox(bar, from_=2, to=60, textvariable=self.brush_size, width=4).pack()
        self._select_tool('move')

    def _select_tool(self, name):
        self.active_tool = name
        for n, b in self._tool_buttons.items():
            b.config(relief='sunken' if n == name else 'raised',
                     bg='#BFE3F2' if n == name else '#F5F5F5')
        hints = {
            'move': 'Move: crop box drag kore sorao.',
            'select': 'Select: drag kore crop box banao.',
            'crop': 'Crop: fullscreen crop editor khulbe.',
            'brush': 'Brush: photo-te paint koro.',
            'eraser': 'Eraser: paint muche dao.',
            'clone': 'Clone: age source-e click koro, tarpor stamp koro.',
            'text': 'Text: click kore lekha boshao.',
            'rect': 'Rectangle: drag kore box aanko.',
            'ellipse': 'Ellipse: drag kore gol aanko.',
            'face': 'Face: drag kore face select koro.',
        }
        self.say(hints.get(name, 'Ready.'))

    def _pick_tool_fg(self):
        c = colorchooser.askcolor(title='Brush colour', initialcolor=self.tool_fg)
        if c and c[0]:
            self.tool_fg = tuple(int(v) for v in c[0])
            self._fg_btn.config(bg='#%02x%02x%02x' % self.tool_fg)

    def _pick_tool_bg(self):
        c = colorchooser.askcolor(title='Background colour', initialcolor=self.tool_bg)
        if c and c[0]:
            self.tool_bg = tuple(int(v) for v in c[0])
            self._bg_btn.config(bg='#%02x%02x%02x' % self.tool_bg)

    def _swap_tool_colours(self):
        self.tool_fg, self.tool_bg = self.tool_bg, self.tool_fg
        self._fg_btn.config(bg='#%02x%02x%02x' % self.tool_fg)
        self._bg_btn.config(bg='#%02x%02x%02x' % self.tool_bg)

    # ---------------------------------------------------------- tool actions
    def _canvas_to_image(self, cx, cy):
        if self.image is None or self._pv_out is None:
            return None
        ow, oh = self._pv_out
        iw, ih = self.image.size
        ix = (cx - self._pv_ox) / self._pv_scale * iw / ow
        iy = (cy - self._pv_oy) / self._pv_scale * ih / oh
        return (max(0, min(iw - 1, ix)), max(0, min(ih - 1, iy)))

    def _disp_point(self, ix, iy):
        if self._pv_out is None or self.image is None:
            return (ix, iy)
        ow, oh = self._pv_out
        iw, ih = self.image.size
        return (self._pv_ox + ix * ow / iw * self._pv_scale,
                self._pv_oy + iy * oh / ih * self._pv_scale)

    def _ensure_paint_layer(self):
        if self.paint_layer is None and self.image is not None:
            self.paint_layer = Image.new('RGBA', self.image.size, (0, 0, 0, 0))

    def _tool_press(self, event):
        if self.image is None:
            return
        pt = self._canvas_to_image(event.x, event.y)
        if pt is None:
            return
        tool = self.active_tool
        if tool == 'crop':
            self.crop()
        elif tool == 'brush':
            self._ensure_paint_layer()
            self._paint_last = pt
            self._paint_dot(pt)
            self.render()
        elif tool == 'eraser':
            self._ensure_paint_layer()
            self._erase_at(pt)
            self.render()
        elif tool == 'clone':
            if self._clone_src is None:
                self._clone_src = pt
                self._clone_offset = None
                self.say('Clone source set — ekhon jekhane drag korbe sekhane copy hobe.')
            else:
                self._clone_offset = (pt[0] - self._clone_src[0],
                                      pt[1] - self._clone_src[1])
                self._clone_stamp(pt)
                self.render()
        elif tool == 'text':
            self._text_at(pt)
        elif tool in ('rect', 'ellipse', 'face', 'select'):
            self._shape_start = pt
            self._shape_kind = tool
        elif tool == 'move':
            self._paint_last = pt

    def _tool_drag(self, event):
        if self.image is None:
            return
        pt = self._canvas_to_image(event.x, event.y)
        if pt is None:
            return
        tool = self.active_tool
        if tool == 'brush' and self._paint_last is not None:
            self._paint_line(self._paint_last, pt)
            self._paint_last = pt
            self.render()
        elif tool == 'eraser':
            self._erase_at(pt)
            self.render()
        elif tool == 'clone' and self._clone_offset is not None:
            self._clone_stamp(pt)
            self.render()
        elif tool in ('rect', 'ellipse', 'face', 'select') and self._shape_start is not None:
            self._draw_shape_tmp(self._shape_start, pt, tool)
        elif tool == 'move' and self.crop_box is not None and self._paint_last is not None:
            dx, dy = pt[0] - self._paint_last[0], pt[1] - self._paint_last[1]
            x0, y0, x1, y1 = self.crop_box
            w, h = x1 - x0, y1 - y0
            iw, ih = self.image.size
            nx0 = max(0, min(iw - w, x0 + dx))
            ny0 = max(0, min(ih - h, y0 + dy))
            self.crop_box = (nx0, ny0, nx0 + w, ny0 + h)
            self._paint_last = pt
            self.render()

    def _tool_release(self, event):
        if self.image is None:
            return
        tool = self.active_tool
        if tool in ('rect', 'ellipse') and self._shape_start is not None:
            pt = self._canvas_to_image(event.x, event.y)
            if pt is not None:
                self._commit_shape(self._shape_start, pt, tool)
            self.editor.delete('shape_tmp')
            self._shape_start = None
            self.render()
        elif tool == 'face' and self._shape_start is not None:
            pt = self._canvas_to_image(event.x, event.y)
            self.editor.delete('shape_tmp')
            if pt is not None:
                x0, y0 = self._shape_start
                x1, y1 = pt
                bbox = (int(min(x0, x1)), int(min(y0, y1)),
                        int(max(x0, x1)), int(max(y0, y1)))
                if (bbox[2] - bbox[0]) >= 20 and (bbox[3] - bbox[1]) >= 20:
                    self._face_open_panel(bbox)
            self._shape_start = None
        elif tool == 'select' and self._shape_start is not None:
            pt = self._canvas_to_image(event.x, event.y)
            if pt is not None:
                x0, y0 = self._shape_start
                x1, y1 = pt
                box = (int(min(x0, x1)), int(min(y0, y1)),
                       int(max(x0, x1)), int(max(y0, y1)))
                if (box[2] - box[0]) >= 20 and (box[3] - box[1]) >= 20:
                    self.crop_box = box
                else:
                    self.crop_box = None
                self.render()
            self._shape_start = None
        self._paint_last = None

    def _draw_shape_tmp(self, start, pt, kind):
        self.editor.delete('shape_tmp')
        x0, y0 = self._disp_point(*start)
        x1, y1 = self._disp_point(*pt)
        if kind == 'face':
            self.editor.create_oval(x0, y0, x1, y1, outline='#19E68C',
                                    width=2, tags='shape_tmp')
        elif kind == 'ellipse':
            self.editor.create_oval(x0, y0, x1, y1, outline='red',
                                    width=2, tags='shape_tmp')
        else:
            self.editor.create_rectangle(x0, y0, x1, y1, outline='red',
                                         width=2, tags='shape_tmp')

    def _paint_dot(self, pt):
        r = max(1, int(self.brush_size.get()) // 2)
        d = ImageDraw.Draw(self.paint_layer)
        d.ellipse([pt[0] - r, pt[1] - r, pt[0] + r, pt[1] + r],
                  fill=self.tool_fg + (255,))
        self._paint_small = None

    def _paint_line(self, p0, p1):
        w = max(1, int(self.brush_size.get()))
        d = ImageDraw.Draw(self.paint_layer)
        d.line([p0, p1], fill=self.tool_fg + (255,), width=w, joint='curve')
        self._paint_dot(p1)

    def _erase_at(self, pt):
        r = max(1, int(self.brush_size.get()))
        mask = Image.new('L', self.paint_layer.size, 0)
        d = ImageDraw.Draw(mask)
        d.ellipse([pt[0] - r, pt[1] - r, pt[0] + r, pt[1] + r], fill=255)
        clear = Image.new('RGBA', self.paint_layer.size, (0, 0, 0, 0))
        self.paint_layer = Image.composite(clear, self.paint_layer, mask)
        self._paint_small = None

    def _clone_stamp(self, pt):
        if self._clone_offset is None:
            return
        r = max(1, int(self.brush_size.get()))
        base = self.output()
        if base is None:
            return
        sx, sy = pt[0] - self._clone_offset[0], pt[1] - self._clone_offset[1]
        self._ensure_paint_layer()
        patch = base.convert('RGBA').crop(
            (int(sx - r), int(sy - r), int(sx + r), int(sy + r)))
        mask = Image.new('L', (r * 2, r * 2), 0)
        ImageDraw.Draw(mask).ellipse([0, 0, r * 2, r * 2], fill=255)
        self.paint_layer.paste(patch, (int(pt[0] - r), int(pt[1] - r)), mask)
        self._paint_small = None

    def _text_at(self, pt):
        dlg = tk.Toplevel(self.root)
        dlg.title('Text boshao')
        dlg.geometry('360x140')
        dlg.transient(self.root)
        dlg.grab_set()
        ttk.Label(dlg, text='Lekha:').pack(anchor='w', padx=12, pady=(10, 0))
        entry = tk.Entry(dlg, width=40)
        entry.pack(fill='x', padx=12, pady=6)
        entry.focus_set()

        def apply():
            text = entry.get().strip()
            dlg.destroy()
            if not text:
                return
            self._ensure_paint_layer()
            try:
                fnt = ImageFont.load_default(size=36)
            except Exception:  # noqa: BLE001
                fnt = ImageFont.load_default()
            ImageDraw.Draw(self.paint_layer).text(
                (pt[0], pt[1]), text, font=fnt, fill=self.tool_fg + (255,))
            self._paint_small = None
            self.render()
            self.say('Text bosano hoyeche.')

        ttk.Button(dlg, text='Apply', command=apply).pack(pady=6)
        entry.bind('<Return>', lambda _e: apply())

    def _commit_shape(self, start, pt, kind):
        self._ensure_paint_layer()
        x0, y0 = int(min(start[0], pt[0])), int(min(start[1], pt[1]))
        x1, y1 = int(max(start[0], pt[0])), int(max(start[1], pt[1]))
        if (x1 - x0) < 5 or (y1 - y0) < 5:
            return
        d = ImageDraw.Draw(self.paint_layer)
        if kind == 'rect':
            d.rectangle([x0, y0, x1, y1], fill=self.tool_fg + (255,))
        else:
            d.ellipse([x0, y0, x1, y1], fill=self.tool_fg + (255,))
        self._paint_small = None
        self.say('Shape aanka hoyeche.')

    # ---------------------------------------------------------- face tool
    def _cascade_path(self):
        for cand in (os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  'haarcascade_frontalface_default.xml'),
                     os.path.join(getattr(sys, '_MEIPASS', ''),
                                  'haarcascade_frontalface_default.xml')):
            if cand and os.path.exists(cand):
                return cand
        return None

    def _face_open_panel(self, bbox):
        panel = tk.Toplevel(self.root)
        panel.title('Face Tool')
        panel.geometry('320x380')
        panel.transient(self.root)

        ttk.Label(panel, text='Face colour beche nao:',
                  font=('', 10, 'bold')).pack(anchor='w', padx=12, pady=(10, 2))
        face_colours = [
            ('Pink', (255, 182, 193)), ('Peach', (255, 218, 185)),
            ('Light Brown', (210, 166, 121)), ('Rose', (229, 115, 115)),
        ]
        chosen = {'rgb': face_colours[0][1]}
        frow = ttk.Frame(panel)
        frow.pack(fill='x', padx=12)
        for _name, rgb in face_colours:
            hexcol = '#%02x%02x%02x' % rgb
            tk.Button(frow, bg=hexcol, width=4, height=1,
                      relief='groove', bd=1,
                      command=lambda c=rgb: chosen.update(rgb=c)).pack(side='left', padx=3)

        def pick_custom():
            c = colorchooser.askcolor(title='Face colour')
            if c and c[0]:
                chosen['rgb'] = tuple(int(v) for v in c[0])

        ttk.Button(panel, text='Custom Colour...', command=pick_custom).pack(fill='x', padx=12, pady=6)

        ttk.Label(panel, text='Brush size:').pack(anchor='w', padx=12)
        size_var = tk.IntVar(value=40)
        tk.Spinbox(panel, from_=10, to=100, textvariable=size_var, width=8).pack(anchor='w', padx=12)
        ttk.Label(panel, text='Opacity (%):').pack(anchor='w', padx=12, pady=(8, 0))
        op_var = tk.IntVar(value=35)
        tk.Scale(panel, from_=10, to=80, orient='horizontal', variable=op_var).pack(fill='x', padx=12)

        def autodetect():
            found = self._face_autodetect()
            if found is None:
                messagebox.showinfo(
                    'Auto-detect hoyni',
                    'Face auto-detect korte parlam na (OpenCV nei ba face paoa jayni).\n'
                    'Drag kore face select koro.')
                return
            self._face_bbox = found
            self._draw_face_ellipse(found)
            messagebox.showinfo('Face paoa geche', 'Face auto-detect hoyeche.')

        ttk.Button(panel, text='Auto-Detect Face', command=autodetect).pack(fill='x', padx=12, pady=8)

        def apply():
            self._face_apply(bbox, chosen['rgb'], int(size_var.get()),
                             int(op_var.get()) / 100.0)
            panel.destroy()
            self.render()
            self.say('Face colour apply hoyeche.')

        self._face_bbox = bbox
        self._draw_face_ellipse(bbox)
        ttk.Button(panel, text='Apply', command=apply).pack(fill='x', padx=12, pady=4)
        ttk.Button(panel, text='Cancel', command=panel.destroy).pack(fill='x', padx=12, pady=4)

    def _draw_face_ellipse(self, bbox):
        self.editor.delete('face_tmp')
        x0, y0 = self._disp_point(bbox[0], bbox[1])
        x1, y1 = self._disp_point(bbox[2], bbox[3])
        self.editor.create_oval(x0, y0, x1, y1, outline='#19E68C',
                                width=2, tags='face_tmp')

    def _face_autodetect(self):
        """Try OpenCV Haar face detection; None if unavailable / no face."""
        try:
            import cv2
            import numpy as np
        except Exception:  # noqa: BLE001
            return None
        try:
            cascade_path = self._cascade_path()
            if cascade_path is None:
                cascade_path = os.path.join(
                    cv2.data.haarcascades, 'haarcascade_frontalface_default.xml')
            clf = cv2.CascadeClassifier(cascade_path)
            if clf.empty():
                return None
            img = self.output()
            if img is None:
                return None
            gray = cv2.cvtColor(np.array(img.convert('RGB')), cv2.COLOR_RGB2GRAY)
            faces = clf.detectMultiScale(gray, 1.1, 5, minSize=(60, 60))
            if len(faces) == 0:
                return None
            x, y, w, h = (int(v) for v in faces[0])
            # output() is resized to target px — map back to image coords
            iw, ih = self.image.size
            ow, oh = img.size
            return (int(x * iw / ow), int(y * ih / oh),
                    int((x + w) * iw / ow), int((y + h) * ih / oh))
        except Exception:  # noqa: BLE001
            return None

    def _face_apply(self, bbox, rgb, size, opacity):
        """Paint the chosen colour softly inside the face ellipse."""
        self._ensure_paint_layer()
        tmp = Image.new('RGBA', self.paint_layer.size, (0, 0, 0, 0))
        ImageDraw.Draw(tmp).ellipse(
            [int(v) for v in bbox], fill=tuple(rgb) + (int(255 * opacity),))
        tmp = tmp.filter(ImageFilter.GaussianBlur(radius=max(2, size // 2)))
        self.paint_layer = Image.alpha_composite(self.paint_layer, tmp)
        self._paint_small = None

    def close(self):
        if self.busy or self.printing or self.tools.busy:
            messagebox.showinfo('Please Wait', 'Wait for the current operation to finish.')
            return
        if self.items and not messagebox.askyesno('Close', 'Sheet layout is only in memory. Export first if needed. Close now?'):
            return
        try:
            self.persist()
        except Exception as e:
            messagebox.showerror('Save Settings', str(e))
            return
        self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    App(root)
    root.mainloop()
