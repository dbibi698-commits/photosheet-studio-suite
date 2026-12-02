"""printing.py — PhotoSheet Studio Suite v1.1 (reconstructed)

Native Windows printing via ctypes (PrintDlgW printer-selection
dialog + GDI StretchDIBits). Windows-only; on any other OS the
functions raise a plain RuntimeError.

API used by app.py:
  select(hwnd, saved, setup=False) -> (hdc or None, settings dict)
  release(hdc)                     -> close the printer DC
  send(hdc, image)                 -> print one PIL image (A4 sheet)
If select() cannot open the dialog it returns (None, {}) and send()
falls back to the default printer via ShellExecute 'print'.
"""

import os
import tempfile

try:
    import ctypes
    from ctypes import wintypes
except Exception:  # noqa: BLE001
    ctypes = None


class _PRINTDLG(ctypes.Structure if ctypes else object):
    if ctypes:
        _fields_ = [
            ("lStructSize", wintypes.DWORD),
            ("hwndOwner", wintypes.HWND),
            ("hDevMode", wintypes.HGLOBAL),
            ("hDevNames", wintypes.HGLOBAL),
            ("hDC", wintypes.HDC),
            ("Flags", wintypes.DWORD),
            ("nFromPage", wintypes.WORD),
            ("nToPage", wintypes.WORD),
            ("nMinPage", wintypes.WORD),
            ("nMaxPage", wintypes.WORD),
            ("nCopies", wintypes.WORD),
            ("hInstance", wintypes.HINSTANCE),
            ("lCustData", wintypes.LPARAM),
            ("lpfnPrintHook", ctypes.c_void_p),
            ("lpfnSetupHook", ctypes.c_void_p),
            ("lpPrintTemplateName", wintypes.LPCWSTR),
            ("lpSetupTemplateName", wintypes.LPCWSTR),
            ("hPrintTemplate", wintypes.HGLOBAL),
            ("hSetupTemplate", wintypes.HGLOBAL),
        ]


class _BITMAPINFOHEADER(ctypes.Structure if ctypes else object):
    if ctypes:
        _fields_ = [
            ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]


class _BITMAPINFO(ctypes.Structure if ctypes else object):
    if ctypes:
        _fields_ = [("bmiHeader", _BITMAPINFOHEADER),
                    ("bmiColors", wintypes.DWORD * 1)]


class _DOCINFOW(ctypes.Structure if ctypes else object):
    if ctypes:
        _fields_ = [("cbSize", ctypes.c_int),
                    ("lpszDocName", wintypes.LPCWSTR),
                    ("lpszOutput", wintypes.LPCWSTR),
                    ("lpszDatatype", wintypes.LPCWSTR),
                    ("fwType", wintypes.DWORD)]


def _printer_name_from_devnames(h_dev_names):
    """Read the printer name out of a DEVNAMES global handle."""
    if not h_dev_names:
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        ptr = kernel32.GlobalLock(h_dev_names)
        if not ptr:
            return None
        try:
            # DEVNAMES: wDriverOffset, wDeviceOffset, wOutputOffset, wDefault
            import struct as _struct
            vals = _struct.unpack_from("<4H", ctypes.string_at(ptr, 8))
            off = vals[1]
            raw = ctypes.string_at(ptr + off)
            return raw.split(b"\x00")[0].decode("utf-8", "replace")
        finally:
            kernel32.GlobalUnlock(h_dev_names)
    except Exception:  # noqa: BLE001
        return None


def select(hwnd=0, saved=None, setup=False):
    """Open the Windows printer dialog.

    Returns (hdc, settings). hdc is None when the user cancels (or on
    non-Windows). settings is a small JSON-safe dict the app persists
    (printer name), so the next print can re-offer the same printer.
    setup=True opens the Print Setup sheet instead of the print dialog.
    """
    if os.name != "nt" or ctypes is None:
        raise RuntimeError("Print sudhu Windows PC-te cholbe.")
    comdlg32 = ctypes.windll.comdlg32
    PD_RETURNDC = 0x00000100
    PD_NOSELECTION = 0x00000004
    PD_NOPAGENUMS = 0x00000008
    PD_ALLPAGES = 0x00000000
    PD_COLLATE = 0x00000010
    PD_PRINTSETUP = 0x00000040
    pd = _PRINTDLG()
    pd.lStructSize = ctypes.sizeof(_PRINTDLG)
    pd.hwndOwner = hwnd or 0
    pd.Flags = PD_RETURNDC | PD_NOSELECTION | PD_NOPAGENUMS | PD_ALLPAGES | PD_COLLATE
    if setup:
        pd.Flags |= PD_PRINTSETUP
    pd.nCopies = 1
    if not comdlg32.PrintDlgW(ctypes.byref(pd)):
        return None, (saved or {})
    settings = dict(saved or {})
    name = _printer_name_from_devnames(pd.hDevNames)
    if name:
        settings["printer"] = name
    if setup:
        if pd.hDC:
            release(pd.hDC)
        return None, settings
    return pd.hDC, settings


def release(hdc):
    if hdc:
        try:
            ctypes.windll.gdi32.DeleteDC(hdc)
        except Exception:  # noqa: BLE001
            pass


def _gdi_send(hdc, image):
    """Print one PIL image to an open printer DC via StretchDIBits."""
    gdi32 = ctypes.windll.gdi32
    HORZRES, VERTRES = 8, 10
    page_w = gdi32.GetDeviceCaps(hdc, HORZRES)
    page_h = gdi32.GetDeviceCaps(hdc, VERTRES)
    margin = max(8, page_w // 40)
    dw = page_w - 2 * margin
    dh = int(dw * image.size[1] / image.size[0])
    if dh > page_h - 2 * margin:
        dh = page_h - 2 * margin
        dw = int(dh * image.size[0] / image.size[1])
    dx, dy = (page_w - dw) // 2, (page_h - dh) // 2

    rgb = image.convert("RGB")
    w, h = rgb.size
    raw = rgb.tobytes()
    stride = ((w * 3 + 3) // 4) * 4
    dib = bytearray()
    for y in range(h - 1, -1, -1):  # DIB rows are bottom-up
        row = raw[y * w * 3:(y + 1) * w * 3]
        dib += row + b"\x00" * (stride - w * 3)

    bmi = _BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = w
    bmi.bmiHeader.biHeight = h
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 24
    bmi.bmiHeader.biCompression = 0
    bmi.bmiHeader.biSizeImage = len(dib)

    doc = _DOCINFOW()
    doc.cbSize = ctypes.sizeof(_DOCINFOW)
    doc.lpszDocName = "PhotoSheet Studio Suite - A4 Sheet"
    if gdi32.StartDocW(hdc, ctypes.byref(doc)) <= 0:
        raise RuntimeError("StartDoc failed")
    try:
        if gdi32.StartPage(hdc) <= 0:
            raise RuntimeError("StartPage failed")
        res = gdi32.StretchDIBits(hdc, dx, dy, dw, dh, 0, 0, w, h,
                                  bytes(dib), ctypes.byref(bmi),
                                  0, 0x00CC0020)  # DIB_RGB_COLORS, SRCCOPY
        if res == 0:
            raise RuntimeError("StretchDIBits failed")
        gdi32.EndPage(hdc)
    finally:
        gdi32.EndDocW(hdc)


def _fallback_print(image):
    """Default-printer fallback: hand a temp PNG to Windows printing."""
    tmpdir = tempfile.mkdtemp(prefix="photosheet_")
    path = os.path.join(tmpdir, "a4_sheet.png")
    image.convert("RGB").save(path, "PNG")
    try:
        import win32api  # noqa: PLC0415
        win32api.ShellExecute(0, "print", path, None, ".", 0)
        return tmpdir
    except ImportError:
        os.startfile(path, "print")  # noqa: S606 - Windows only
        return tmpdir


def send(hdc, image):
    """Print one PIL image. hdc=None -> default-printer fallback.
    Returns the temp folder path when the fallback was used, else None."""
    if hdc is None:
        return _fallback_print(image)
    _gdi_send(hdc, image)
    return None
