PhotoSheet Studio Suite v1.1 — Passport Photo Studio (Windows)
===============================================================
v1.1 = tomar ORIGINAL app-er code (decompiled app.py) + ClipDrop API.
remove.bg-r bodle ekhon ClipDrop Remove Background API bebohar hoy
(free tier: 100 credit, 1 photo = 1 credit, kono watermark nei).

CHALANO (sabcheye sohoj):
  1. ZIP-ta unzip koro (jekono folder-e).
  2. run.bat double-click koro.
  3. Prothombar dorkar hole packages (requests, Pillow, python-dotenv,
     OpenCV) ekbar install hobe — internet lagbe, admin dorkar nei.
  4. App khulle: Upload Photo -> crop koro -> background remove hobe
     -> Add to Sheet -> Print Out.

FLOW (multi-photo, ekbar-e onek photo):
  1. Upload Photo — ekbar-e onek photo select kora jay.
  2. Crop editor nije theke khulbe prothom photo-r jonno
     ("Photo 1 of 3" dekhabe). Crop kore Apply chaple porer photo
     nije theke asbe. Sob photo crop sesh hole background remove
     nije theke hobe, ekta ekta kore (status bar-e dekhabe
     "Photo 2 of 3 background remove hocche...").
  3. Copies boshao -> Add to Sheet -> SOB photo ek A4 sheet-e
     line by line asbe (6 per row). Print Out - Choose Printer
     chaple Windows printer chooser khulbe.
  - Remove Last Photo: proti click-e SUDHU EKTA photo jay.
  - Notun upload kokhono sheet clear kore na.

KI ACHE:
  - app.py ............................. main app (original code + ClipDrop)
  - core.py ............................ CropBox, photo_output, make_sheet, EFFECTS
  - tools.py ........................... PDF Tools, Search, Social Links, Web Shortcuts
  - printing.py ........................ Windows printer dialog + GDI print
  - haarcascade_frontalface_default.xml  Face auto-detect-er model file
  - run.bat ............................ double-click kore chalao
  - requirements.txt ................... Python packages-er list
  - README.txt ......................... ei file-ta

FEATURES:
  - ClipDrop API diye automatic background remove (watermark nei)
  - Manual Crop Editor (FULLSCREEN, photo puro screen jure, green
    rectangle + corner handles, dashed guides, side-e Apply Crop
    button). Crop ALWAYS 1.2 x 1.4 inch @ 300 DPI (6:7, 360x420px),
    aspect lock ON. Apply Crop WYSIWYG — green box-er vitore ja
    dekhcho, thik tai pabe, ek pixel-o edik-odik na.
  - Auto Centre Crop, Rotate Right, Flip Horizontal, Undo,
    Restore Original, Reset Original
  - Passport size ALWAYS 1.2 x 1.4 inch @ 300 DPI (360x420px)
  - Brightness / Contrast / Saturation / Sharpness / Softening sliders
    (live preview, lag nei)
  - Photo Effects (Grayscale, Sepia, Warm, Cool, Vintage, Vignette)
  - A4 sheet (2480x3508 @ 300 DPI) — asol A4 kagoj-er moto preview
    (sada page, thik 1:1.4142 ratio), poriskar grid, soman gap,
    6 per row (minimum 6), Copies 1-42, line by line upor theke
  - Photo Library (save + reopen with edit settings)
  - Menu bar: File / Photo / Print / PDF Tools / Search / Social Links /
    Web Shortcuts / Keyboard / View
  - Keyboard shortcuts (Ctrl+O/K/A/P/S/L/B/R/H/Z/0, F11 fullscreen, F1 help)
    + shortcut bodlano jay (Keyboard menu)
  - Print: "Print Out - Choose Printer" - Windows printer chooser dialog
  - Save: single photo PNG/JPG, A4 sheet PDF/PNG
  - Photoshop vertical toolbar: move, select, crop, brush, eraser,
    clone stamp, text, rectangle, ellipse, Face
    (Zoom + Eyedropper sorano hoyeche — user-er nirdesh)
  - Background multi-colour palette (auto blue default, side theke choose)
  - Face tool (auto-detect + colour + size)
  - API Key Settings (header-e Settings button): ClipDrop key bodlano
    jay — masked field, Save korlei permanent hoy, restart dorkar nei.
    Credit sesh hole (HTTP 402) app nije theke bole debe ki korte hobe.

LAG NEI ("Not Responding" hobe na):
  - Sob API call + file save + photo load background thread-e hoy.
  - Slider drag-e sudhu choto preview render hoy, debounce kora.
  - A4 sheet preview cached thumbnail theke ase.

LIMITS (sotti kotha):
  - ClipDrop free tier: 100 credit, 1 photo = 1 credit, 60 req/min.
    Credit sesh hole notun Gmail diye ClipDrop account baniye notun
    key niye Settings-e paste koro.
  - Prothombar Windows SmartScreen warning dekhate pare ("More info ->
    Run anyway" chaple cholbe).
  - Real Windows printer-e print test ekhono baki (user-er PC-te hobe).
