"""统一截图后端：抓整个虚拟屏（物理像素）。

Windows: GDI BitBlt（ctypes 直调，无额外依赖）
POSIX: mss 优先，回退 PIL.ImageGrab

返回类型与 coords.Screen 保持一致，原点为虚拟屏左上角。
"""

from __future__ import annotations

import ctypes
import time
from dataclasses import dataclass
from io import BytesIO

from PIL import Image

from .coords import IS_WIN, Screen, set_dpi_aware, virtual_screen


@dataclass
class Capture:
    """一次截屏结果。"""

    image: Image.Image
    screen: Screen
    elapsed_ms: float
    backend: str

    def to_jpeg_bytes(self, quality: int = 80) -> bytes:
        buf = BytesIO()
        self.image.convert("RGB").save(buf, format="JPEG", quality=quality)
        return buf.getvalue()

    def to_png_bytes(self) -> bytes:
        buf = BytesIO()
        self.image.save(buf, format="PNG")
        return buf.getvalue()


if IS_WIN:
    from ctypes import wintypes

    _user32 = ctypes.windll.user32
    _gdi32 = ctypes.windll.gdi32

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]


def _grab_windows(screen: Screen) -> Image.Image:
    w, h = screen.width, screen.height
    if w <= 0 or h <= 0:
        raise RuntimeError(f"虚拟屏尺寸非法: {screen}")

    hdesktop = _user32.GetDesktopWindow()
    hdc_src = _user32.GetWindowDC(hdesktop)
    hdc_mem = _gdi32.CreateCompatibleDC(hdc_src)
    hbm = _gdi32.CreateCompatibleBitmap(hdc_src, w, h)
    try:
        _gdi32.SelectObject(hdc_mem, hbm)
        SRCCOPY = 0x00CC0020
        # 源坐标用虚拟屏左上角
        _gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_src, screen.left, screen.top, SRCCOPY)

        bmi = _BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.biWidth = w
        bmi.biHeight = -h  # 负值 = 自上而下
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0  # BI_RGB

        buf = ctypes.create_string_buffer(w * h * 4)
        _gdi32.GetDIBits(hdc_mem, hbm, 0, h, buf, ctypes.byref(bmi), 0)
        return Image.frombytes("RGB", (w, h), bytes(buf), "raw", "BGRX", 0, 1)
    finally:
        _gdi32.DeleteObject(hbm)
        _gdi32.DeleteDC(hdc_mem)
        _user32.ReleaseDC(hdesktop, hdc_src)


def _grab_posix(screen: Screen) -> tuple[Image.Image, str]:
    try:
        import mss

        with mss.mss() as sct:
            mon = {
                "left": screen.left,
                "top": screen.top,
                "width": screen.width,
                "height": screen.height,
            }
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            return img, "mss"
    except Exception:
        pass
    from PIL import ImageGrab

    img = ImageGrab.grab(
        bbox=(screen.left, screen.top, screen.right, screen.bottom)
    )
    return img, "pil"


def grab(screen: Screen | None = None) -> Capture:
    """抓取一次虚拟屏截图。"""
    set_dpi_aware()
    s = screen or virtual_screen()
    t0 = time.perf_counter()
    if IS_WIN:
        img, backend = _grab_windows(s), "gdi"
    else:
        img, backend = _grab_posix(s)
    elapsed = (time.perf_counter() - t0) * 1000.0
    return Capture(image=img, screen=s, elapsed_ms=elapsed, backend=backend)


def grab_region(left: int, top: int, right: int, bottom: int) -> Capture:
    """抓取虚拟屏的一个区域（半开区间），返回图尺寸为区域尺寸。"""
    full = grab()
    region = full.image.crop((left, top, right, bottom))
    sub = Screen(
        left=left, top=top, width=right - left, height=bottom - top
    )
    return Capture(
        image=region, screen=sub, elapsed_ms=full.elapsed_ms, backend=full.backend
    )