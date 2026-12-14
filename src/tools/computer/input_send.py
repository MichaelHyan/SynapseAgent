"""底层输入执行（鼠标 / 键盘 / 剪贴板）。

Windows: user32 直调，鼠标/键盘输入统一走 SendInput
POSIX: pyautogui 回退

要点：
- 所有坐标先经 coords.validate_point 校验，越界直接拒绝
- 文本输入优先 SendInput KEYEVENTF_UNICODE（绕过输入法，中文也能打）
- 按键与组合键用虚拟键码表
"""

from __future__ import annotations

import ctypes
import platform
import time

from .coords import IS_WIN, validate_point

_HAS_PYAUTOGUI = False
if not IS_WIN:
    try:
        import pyautogui  # noqa
        _HAS_PYAUTOGUI = True
    except Exception:
        pass

# ---- Windows SendInput 结构 ----

if IS_WIN:
    from ctypes import wintypes

    _user32 = ctypes.windll.user32

    INPUT_MOUSE = 0
    INPUT_KEYBOARD = 1
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004

    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_RIGHTDOWN = 0x0008
    MOUSEEVENTF_RIGHTUP = 0x0010
    MOUSEEVENTF_MIDDLEDOWN = 0x0020
    MOUSEEVENTF_MIDDLEUP = 0x0040
    MOUSEEVENTF_WHEEL = 0x0800
    MOUSEEVENTF_HWHEEL = 0x01000

    _ULP = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", ctypes.c_long), ("dy", ctypes.c_long),
            ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
            ("time", ctypes.c_ulong), ("dwExtraInfo", _ULP),
        ]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
            ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
            ("dwExtraInfo", _ULP),
        ]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", ctypes.c_ulong), ("union", _INPUTUNION)]

# 虚拟键码表
_VK = {
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "escape": 0x1B, "esc": 0x1B,
    "space": 0x20, "backspace": 0x08, "delete": 0x2E, "del": 0x2E,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
    "capslock": 0x14, "insert": 0x2D, "printscreen": 0x2C,
}


def _vk_of(key: str) -> int:
    k = key.lower()
    if k in _VK:
        return _VK[k]
    if len(k) == 1:
        return ord(k.upper())
    raise ValueError(f"未知键名: {key}")


# ---- 鼠标 ----

def move_to(x: int, y: int) -> tuple:
    ok, msg = validate_point(x, y)
    if not ok:
        return False, msg
    if IS_WIN:
        return sendinput_move(int(x), int(y))
    if _HAS_PYAUTOGUI:
        pyautogui.moveTo(x, y)
        return True, "OK"
    return False, "无可用后端"


def position() -> tuple:
    if IS_WIN:
        pt = wintypes.POINT()
        _user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y
    if _HAS_PYAUTOGUI:
        return pyautogui.position()
    return (0, 0)


_BUTTON_FLAGS = (
    (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
) if IS_WIN else ()


def click_point(x: int, y: int, button: str = "left", clicks: int = 1,
                interval: float = 0.05) -> tuple:
    """在坐标点点击。"""
    ok, msg = validate_point(x, y)
    if not ok:
        return False, msg
    if IS_WIN:
        return sendinput_click(int(x), int(y), button=button, clicks=clicks,
                               hold=0.10, interval=interval)
    if _HAS_PYAUTOGUI:
        pyautogui.click(x, y, clicks=clicks, button=button, interval=interval)
        return True, "OK"
    return False, "无可用后端"


def drag(from_xy: tuple, to_xy: tuple, button: str = "left", duration: float = 0.3) -> tuple:
    """从 from_xy 拖到 to_xy。"""
    ok1, m1 = validate_point(from_xy[0], from_xy[1])
    ok2, m2 = validate_point(to_xy[0], to_xy[1])
    if not ok1:
        return False, m1
    if not ok2:
        return False, m2
    if IS_WIN:
        ok, m = sendinput_move(int(from_xy[0]), int(from_xy[1]))
        if not ok:
            return False, m
        time.sleep(0.05)
        idx = {"left": 0, "right": 1, "middle": 2}.get(button, 0)
        down, up = (
            (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
            (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
            (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
        )[idx]
        _send_mouse_raw(down)
        time.sleep(0.05)
        steps = max(5, int(duration * 60))
        x0, y0 = from_xy
        x1, y1 = to_xy
        for i in range(1, steps + 1):
            t = i / steps
            sendinput_move(int(x0 + (x1 - x0) * t), int(y0 + (y1 - y0) * t))
            time.sleep(duration / steps)
        _send_mouse_raw(up)
        return True, "OK"
    if _HAS_PYAUTOGUI:
        pyautogui.moveTo(*from_xy)
        pyautogui.dragTo(to_xy[0], to_xy[1], duration=duration, button=button)
        return True, "OK"
    return False, "无可用后端"


def scroll(direction: str = "down", amount: int = 3, at_xy: tuple | None = None) -> tuple:
    """滚动滚轮。direction: up/down/left/right。amount 为档位。"""
    if IS_WIN:
        if at_xy is not None:
            ok, msg = sendinput_move(int(at_xy[0]), int(at_xy[1]))
            if not ok:
                return False, msg
            time.sleep(0.05)
        if direction in ("up", "down"):
            delta = 120 * (amount if direction == "up" else -amount)
            _send_mouse_raw(MOUSEEVENTF_WHEEL, 0, 0, delta)
        elif direction in ("left", "right"):
            delta = 120 * (amount if direction == "right" else -amount)
            _send_mouse_raw(MOUSEEVENTF_HWHEEL, 0, 0, delta)
        else:
            return False, f"未知方向: {direction}"
        time.sleep(0.05)
        return True, "OK"
    if _HAS_PYAUTOGUI:
        v = amount if direction in ("up", "right") else -amount
        if direction in ("up", "down"):
            pyautogui.scroll(v)
        else:
            pyautogui.hscroll(v)
        return True, "OK"
    return False, "无可用后端"


# ---- 键盘 ----

def _send_unicode_text(text: str) -> bool:
    """用 SendInput KEYEVENTF_UNICODE 直接输入文本，绕过输入法。"""
    if not IS_WIN:
        return False
    n = len(text) * 2
    if n == 0:
        return True
    arr = (_INPUT * n)()
    i = 0
    for ch in text:
        code = ord(ch)
        # UTF-16 代理对处理
        if code > 0xFFFF:
            code -= 0x10000
            hi = 0xD800 + (code >> 10)
            lo = 0xDC00 + (code & 0x3FF)
            for unit in (hi, lo):
                for up in (0, KEYEVENTF_KEYUP):
                    arr[i].type = INPUT_KEYBOARD
                    arr[i].union.ki.wVk = 0
                    arr[i].union.ki.wScan = unit
                    arr[i].union.ki.dwFlags = KEYEVENTF_UNICODE | up
                    arr[i].union.ki.time = 0
                    arr[i].union.ki.dwExtraInfo = 0
                    i += 1
        else:
            for up in (0, KEYEVENTF_KEYUP):
                arr[i].type = INPUT_KEYBOARD
                arr[i].union.ki.wVk = 0
                arr[i].union.ki.wScan = code
                arr[i].union.ki.dwFlags = KEYEVENTF_UNICODE | up
                arr[i].union.ki.time = 0
                arr[i].union.ki.dwExtraInfo = 0
                i += 1
    sent = _user32.SendInput(i, arr, ctypes.sizeof(_INPUT))
    return sent == i


def type_text(text: str, interval: float = 0.0) -> tuple:
    """输入一段文本。"""
    if not text:
        return True, "OK"
    if IS_WIN:
        if _send_unicode_text(text):
            return True, "OK"
        # 回退：逐字符
        for ch in text:
            if not _send_unicode_text(ch):
                return False, "SendInput 失败"
            if interval:
                time.sleep(interval)
        return True, "OK"
    if _HAS_PYAUTOGUI:
        pyautogui.typewrite(text, interval=interval)
        return True, "OK"
    return False, "无可用后端"


def press_key(key: str, presses: int = 1) -> tuple:
    """按单个键。"""
    try:
        vk = _vk_of(key)
    except ValueError as e:
        return False, str(e)
    if IS_WIN:
        return sendinput_press(key, presses=presses, hold=0.05)
    if _HAS_PYAUTOGUI:
        pyautogui.press(key, presses=presses)
        return True, "OK"
    return False, "无可用后端"


def hotkey(keys: list) -> tuple:
    """组合键：依次按下，反序释放。"""
    try:
        vks = [_vk_of(k) for k in keys]
    except ValueError as e:
        return False, str(e)
    if IS_WIN:
        return sendinput_hotkey(list(keys), hold=0.06)
    if _HAS_PYAUTOGUI:
        pyautogui.hotkey(*keys)
        return True, "OK"
    return False, "无可用后端"


# ---- 剪贴板 ----

def clipboard_get() -> tuple:
    try:
        import pyperclip
        return True, pyperclip.paste()
    except Exception as e:
        return False, str(e)


def clipboard_set(text: str) -> tuple:
    try:
        import pyperclip
        pyperclip.copy(text)
        return True, "OK"
    except Exception as e:
        return False, str(e)

# ---- 窗口 / 焦点辅助（后台输入与前台重试） ----

if IS_WIN:
    _user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.PostMessageW.restype = wintypes.BOOL
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.SetForegroundWindow.restype = wintypes.BOOL
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    _user32.ScreenToClient.restype = wintypes.BOOL
    _user32.WindowFromPoint.argtypes = [wintypes.POINT]
    _user32.WindowFromPoint.restype = wintypes.HWND
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.ShowWindow.restype = wintypes.BOOL
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    _user32.AttachThreadInput.restype = wintypes.BOOL


def get_foreground() -> int:
    if not IS_WIN:
        return 0
    return int(_user32.GetForegroundWindow() or 0)


def window_from_point(x: int, y: int) -> int:
    if not IS_WIN:
        return 0
    pt = wintypes.POINT(int(x), int(y))
    return int(_user32.WindowFromPoint(pt) or 0)


def screen_to_client(hwnd: int, x: int, y: int):
    if not IS_WIN or not hwnd:
        return None
    pt = wintypes.POINT(int(x), int(y))
    if not _user32.ScreenToClient(int(hwnd), ctypes.byref(pt)):
        return None
    return int(pt.x), int(pt.y)


def get_window_rect(hwnd: int):
    if not IS_WIN or not hwnd:
        return None
    r = wintypes.RECT()
    if not _user32.GetWindowRect(int(hwnd), ctypes.byref(r)):
        return None
    return int(r.left), int(r.top), int(r.right), int(r.bottom)


def force_foreground(hwnd: int) -> tuple:
    """把窗口临时置前（绕过前台锁定）。返回 (ok, msg)。"""
    if not IS_WIN:
        return False, "非 Windows"
    hwnd = int(hwnd)
    if not hwnd:
        return False, "hwnd 无效"
    if get_foreground() == hwnd:
        return True, "已是前台"
    fg = _user32.GetForegroundWindow()
    fg_tid = int(_user32.GetWindowThreadProcessId(fg, None)) if fg else 0
    cur_tid = int(ctypes.windll.kernel32.GetCurrentThreadId())
    attached = False
    if fg_tid and fg_tid != cur_tid:
        attached = bool(_user32.AttachThreadInput(cur_tid, fg_tid, True))
    try:
        _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        ok = bool(_user32.SetForegroundWindow(hwnd))
        return (True, "OK") if ok else (False, "SetForegroundWindow 被拒绝")
    finally:
        if attached:
            _user32.AttachThreadInput(cur_tid, fg_tid, False)


def background_click(hwnd: int, x: int, y: int, button: str = "left",
                     clicks: int = 1) -> tuple:
    """后台点击：向命中窗口 PostMessage 鼠标消息，不移动真实光标。

    返回 (ok, msg, target_hwnd)。
    注意：很多现代应用（Chromium / UWP）会忽略 PostMessage，
    发送成功不等于生效，必须靠后续观测 diff 判断。
    """
    if not IS_WIN:
        return False, "非 Windows", 0
    ok, msg = validate_point(x, y)
    if not ok:
        return False, msg, 0

    target = window_from_point(x, y) or int(hwnd or 0)
    if not target:
        return False, "未找到目标窗口", 0

    client = screen_to_client(target, x, y)
    if client is None:
        return False, "ScreenToClient 失败", target
    cx, cy = client
    lp = ((cy & 0xFFFF) << 16) | (cx & 0xFFFF)

    if button == "right":
        down, up = 0x0204, 0x0205
    elif button == "middle":
        down, up = 0x0207, 0x0208
    else:
        down, up = 0x0201, 0x0202
    msg_move = 0x0200

    sent = 0
    for i in range(clicks):
        if _user32.PostMessageW(target, msg_move, 0, lp):
            sent += 1
        if _user32.PostMessageW(target, down, 1, lp):
            sent += 1
        time.sleep(0.01)
        if _user32.PostMessageW(target, up, 0, lp):
            sent += 1
        if i + 1 < clicks:
            time.sleep(0.05)

    if sent == 0:
        return False, "PostMessage 全部失败", target
    return True, f"sent={sent}", target


# ---- SendInput 统一实现（唯一真实输入通道） ----

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000


def _send_input_arr(arr, count: int) -> int:
    if not IS_WIN:
        return 0
    return int(_user32.SendInput(count, ctypes.byref(arr), ctypes.sizeof(_INPUT)))


def _send_mouse_raw(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> int:
    arr = (_INPUT * 1)()
    arr[0].type = INPUT_MOUSE
    arr[0].union.mi.dx = int(dx)
    arr[0].union.mi.dy = int(dy)
    arr[0].union.mi.mouseData = int(data)
    arr[0].union.mi.dwFlags = flags
    arr[0].union.mi.time = 0
    arr[0].union.mi.dwExtraInfo = 0
    return _send_input_arr(arr, 1)


def _abs_norm(x: int, y: int):
    """把物理像素坐标换算成 SendInput 绝对坐标(0..65535)。"""
    from .coords import virtual_screen as _vs
    vs = _vs()
    extra = 0
    if vs.left == 0 and vs.top == 0:
        nx = x
        ny = y
    else:
        nx = x - vs.left
        ny = y - vs.top
        extra = MOUSEEVENTF_VIRTUALDESK
    ax = int(nx * 65535 / max(1, vs.width - 1))
    ay = int(ny * 65535 / max(1, vs.height - 1))
    return ax, ay, extra


def sendinput_move(x: int, y: int) -> tuple:
    """SendInput 绝对移动到物理坐标 (x,y)。"""
    if not IS_WIN:
        return move_to(x, y)
    ok, msg = validate_point(x, y)
    if not ok:
        return False, msg
    ax, ay, extra = _abs_norm(int(x), int(y))
    n = _send_mouse_raw(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | extra, ax, ay)
    if n != 1:
        return False, "SendInput 移动失败"
    time.sleep(0.03)
    return True, "OK"


def sendinput_click(x: int, y: int, button: str = "left", clicks: int = 1,
                    hold: float = 0.10, interval: float = 0.06) -> tuple:
    """SendInput 点击（先绝对移动再按下/抬起）。"""
    ok, msg = sendinput_move(x, y)
    if not ok:
        return False, msg
    time.sleep(0.12)
    fmap = {
        "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
        "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
        "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
    }
    down, up = fmap.get(button, fmap["left"])
    for i in range(int(clicks)):
        _send_mouse_raw(down)
        time.sleep(hold)
        _send_mouse_raw(up)
        if i + 1 < clicks:
            time.sleep(interval)
    return True, "OK"


def _send_key_raw(vk: int, up: bool = False) -> int:
    arr = (_INPUT * 1)()
    arr[0].type = INPUT_KEYBOARD
    arr[0].union.ki.wVk = int(vk)
    arr[0].union.ki.wScan = 0
    arr[0].union.ki.dwFlags = KEYEVENTF_KEYUP if up else 0
    arr[0].union.ki.time = 0
    arr[0].union.ki.dwExtraInfo = 0
    return _send_input_arr(arr, 1)


def sendinput_press(key: str, presses: int = 1, hold: float = 0.05) -> tuple:
    """SendInput 按键（vw 触发按/松开）。"""
    try:
        vk = _vk_of(key)
    except ValueError as e:
        return False, str(e)
    if not IS_WIN:
        return press_key(key, presses)
    for _ in range(int(presses)):
        _send_key_raw(vk, False)
        time.sleep(hold)
        _send_key_raw(vk, True)
        time.sleep(0.04)
    return True, "OK"


def sendinput_hotkey(keys: list, hold: float = 0.06) -> tuple:
    """SendInput 组合键：依次按下再反序抬起。"""
    try:
        vks = [_vk_of(k) for k in keys]
    except ValueError as e:
        return False, str(e)
    if not IS_WIN:
        return hotkey(keys)
    for vk in vks:
        _send_key_raw(vk, False)
        time.sleep(0.02)
    time.sleep(hold)
    for vk in reversed(vks):
        _send_key_raw(vk, True)
        time.sleep(0.02)
    return True, "OK"
