"""tools.py — PhotoSheet Studio Suite v1.1 (reconstructed)

PDF tools, web search shortcuts, social links and custom website
shortcuts for the app's menu bar. PDF-to-JPG / PDF resize need an
optional library (PyMuPDF / pypdf); if it is missing the tool says so
plainly instead of failing silently.
"""

import os
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog
import webbrowser

SOCIAL = {
    "Facebook": "https://www.facebook.com/",
    "Instagram": "https://www.instagram.com/",
    "YouTube": "https://www.youtube.com/",
    "X (Twitter)": "https://x.com/",
    "WhatsApp Web": "https://web.whatsapp.com/",
}

SEARCH_URLS = {
    "Google": "https://www.google.com/search?q={q}",
    "Bing": "https://www.bing.com/search?q={q}",
    "DuckDuckGo": "https://duckduckgo.com/?q={q}",
}


class Tools:
    def __init__(self, app):
        self.app = app
        self.busy = False

    # ---------------------------------------------------------- PDF tools
    def jpg_pdf(self):
        paths = filedialog.askopenfilenames(
            title="JPG / Images to PDF — images beche nao",
            filetypes=[("Images", "*.jpg *.jpeg *.png *.webp *.bmp"),
                       ("All files", "*.*")])
        if not paths:
            return
        out = filedialog.asksaveasfilename(
            defaultextension=".pdf", filetypes=[("PDF", "*.pdf")])
        if not out:
            return
        try:
            from PIL import Image
            imgs = []
            for p in paths:
                im = Image.open(p).convert("RGB")
                imgs.append(im)
            imgs[0].save(out, "PDF", save_all=True, append_images=imgs[1:],
                         resolution=300.0)
            messagebox.showinfo("PDF hoyeche", "PDF save hoyeche:\n%s" % out)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("PDF hoyni", str(exc))

    def pdf_jpg(self):
        path = filedialog.askopenfilename(
            title="PDF to JPG — PDF beche nao",
            filetypes=[("PDF", "*.pdf")])
        if not path:
            return
        try:
            import fitz  # PyMuPDF
        except ImportError:
            messagebox.showinfo(
                "PyMuPDF dorkar",
                "PDF to JPG-er jonno PyMuPDF install korte hobe:\n"
                "pip install PyMuPDF\n\n"
                "Tarpor abar try koro.")
            return
        try:
            folder = filedialog.askdirectory(title="JPG-gulo kothay save korbo?")
            if not folder:
                return
            doc = fitz.open(path)
            saved = []
            for i, page in enumerate(doc, 1):
                pix = page.get_pixmap(dpi=200)
                out = os.path.join(folder, "page_%d.jpg" % i)
                pix.save(out)
                saved.append(out)
            messagebox.showinfo("JPG hoyeche",
                                "%d page JPG hoyeche:\n%s" % (len(saved), folder))
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("PDF to JPG hoyni", str(exc))

    def pdf_resize(self):
        path = filedialog.askopenfilename(
            title="PDF Page Resizer — PDF beche nao",
            filetypes=[("PDF", "*.pdf")])
        if not path:
            return
        try:
            from pypdf import PdfReader, PdfWriter
        except ImportError:
            messagebox.showinfo(
                "pypdf dorkar",
                "PDF Page Resizer-er jonno pypdf install korte hobe:\n"
                "pip install pypdf\n\n"
                "Tarpor abar try koro.")
            return
        try:
            out = filedialog.asksaveasfilename(
                defaultextension=".pdf", filetypes=[("PDF", "*.pdf")])
            if not out:
                return
            reader = PdfReader(path)
            writer = PdfWriter()
            # A4 at 72 DPI points
            for page in reader.pages:
                page.scale_to(width=595.27, height=841.89)
                writer.add_page(page)
            with open(out, "wb") as f:
                writer.write(f)
            messagebox.showinfo("PDF resize hoyeche",
                                "A4 size-e resize kore save hoyeche:\n%s" % out)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("PDF resize hoyni", str(exc))

    # ---------------------------------------------------------- web
    def search(self, engine):
        q = simpledialog.askstring("%s Search" % engine,
                                   "Ki search korbo?")
        if not q:
            return
        import urllib.parse
        url = SEARCH_URLS.get(engine, SEARCH_URLS["Google"]).format(
            q=urllib.parse.quote_plus(q))
        webbrowser.open(url, new=2)

    def custom_link(self):
        name = simpledialog.askstring("Add Website Shortcut",
                                      "Website-er naam:")
        if not name:
            return
        url = simpledialog.askstring("Add Website Shortcut",
                                     "Website-er link (https://...):")
        if not url:
            return
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        links = self.app.cfg.setdefault("links", {})
        links[name] = url
        self.app.persist()
        self.app.build_menu()
        messagebox.showinfo("Shortcut add hoyeche",
                            "'%s' Web Shortcuts menu-te add hoyeche." % name)
