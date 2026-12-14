"""坐标系与 DPI 单一入口。

全项目唯一坐标规范：
- 基准：虚拟屏物理像素（virtual screen, physical pixels）
- 原点：整个虚拟屏左上角；左侧/上方存在副屏时坐标可为负
- 区域：半开区间 (left, top, right, bottom)，不含右/下边界
- DPI：进程启动调用一次 set_dpi_aware()，之后全进程统一
"""

from __future__ import annotations

import ctypes
import platform
import subprocess
from dataclasses import dataclass

IS_WIN = platform.system() == "Windows"

_dpi_state: str | None = None


@dataclass(frozen=True)
class Screen:
    """虚拟屏几何，物理像素。"""

    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom

    def as_dict(self) -> dict:
        return {
            "left": self.left,
            "top": self.top,
            "width": self.width,
            "height": self.height,
        }


def set_dpi_aware() -> str:
    """把进程设为 PER_MONITOR_AWARE_V2，只调用一次。返回生效档位描述。"""
    global _dpi_state
    if _dpi_state is not None:
        return _dpi_state
    if not IS_WIN:
        _dpi_state = "non-windows"
        return _dpi_state
    try:
        ok = ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        _dpi_state = "per-monitor-v2" if ok else "per-monitor-v2-denied"
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
            _dpi_state = "system-v2"
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
                _dpi_state = "legacy"
            except Exception:
                _dpi_state = "none"
    return _dpi_state


def dpi_state() -> str:
    return _dpi_state or "unset"


def virtual_screen() -> Screen:
    """返回虚拟屏几何（物理像素）。"""
    if IS_WIN:
        u = ctypes.windll.user32
        return Screen(
            left=int(u.GetSystemMetrics(76)),   # SM_XVIRTUALSCREEN
            top=int(u.GetSystemMetrics(77)),    # SM_YVIRTUALSCREEN
            width=int(u.GetSystemMetrics(78)),  # SM_CXVIRTUALSCREEN
            height=int(u.GetSystemMetrics(79)), # SM_CYVIRTUALSCREEN
        )
    return _virtual_screen_posix()


def _virtual_screen_posix() -> Screen:
    """Linux 回退队列：mss → xrandr → PIL.ImageGrab。"""
    try:
        import mss

        with mss.mss() as sct:
            m = sct.monitors[0]
            return Screen(
                left=int(m["left"]),
                top=int(m["top"]),
                width=int(m["width"]),
                height=int(m["height"]),
            )
    except Exception:
        pass

    try:
        out = subprocess.check_output(["xrandr", "--listmonitors"]).decode("utf-8")
        boxes = []
        for line in out.splitlines():
            if ":" not in line:
                continue
            geo = line.split()[2]  # 2256/285x1504/190+1462+1440
            wh, *pos = geo.split("+")
            w = int(wh.split("x")[0].split("/")[0])
            h = int(wh.split("x")[1].split("/")[0])
            x = int(pos[0]) if len(pos) > 0 else 0
            y = int(pos[1]) if len(pos) > 1 else 0
            boxes.append((x, y, w, h))
        if boxes:
            l = min(b[0] for b in boxes)
            t = min(b[1] for b in boxes)
            r = max(b[0] + b[2] for b in boxes)
            b = max(b[1] + b[3] for b in boxes)
            return Screen(left=l, top=t, width=r - l, height=b - t)
    except Exception:
        pass

    from PIL import ImageGrab

    img = ImageGrab.grab()
    return Screen(0, 0, img.width, img.height)


def _is_int(v) -> bool:
    """判定是否为整数（含 numpy 整数）。"""
    import numbers
    return isinstance(v, numbers.Integral) and not isinstance(v, bool)


def validate_point(
    x: int, y: int, screen: Screen | None = None
) -> tuple[bool, str]:
    """校验一个坐标点是否在虚拟屏内。"""
    if isinstance(x, bool) or isinstance(y, bool):
        return False, "坐标不能是布尔值"
    # 接受 int 以及 numpy 整数等 Integral 类型
    if not _is_int(x) or not _is_int(y):
        return False, f"坐标必须为整数，收到 ({type(x).__name__}, {type(y).__name__})"
    x, y = int(x), int(y)
    s = screen or virtual_screen()
    if not s.contains(x, y):
        return False, f"({x},{y}) 超出虚拟屏 {s.as_dict()}"
    return True, "ok"


def validate_rect(
    left: int, top: int, right: int, bottom: int, screen: Screen | None = None
) -> tuple[bool, str]:
    """校验一个半开区间矩形是否合法且在虚拟屏内。"""
    if right <= left or bottom <= top:
        return False, f"矩形非法 [{left},{top},{right},{bottom}]"
    ok, msg = validate_point(left, top, screen)
    if not ok:
        return False, msg
    ok, msg = validate_point(right - 1, bottom - 1, screen)
    if not ok:
        return False, msg
    return True, "ok"

# 导入即设置 DPI 感知：避免后续 GetWindowRect / SetCursorPos 被系统虚拟化
set_dpi_aware()
