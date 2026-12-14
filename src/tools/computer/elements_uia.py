"""Windows UIA 元素树 provider（本地工具链，comtypes 直调）。

职责：把当前桌面/指定窗口的元素树抓成 observation.Element 列表。
- role / name / value / bbox / enabled / patterns 全部来自 UIA
- 元素带原生 COM 对象（native），供 controller 做 Invoke / Value 等语义操作
- 非 Windows 或无 UIA 时返回空列表并标注 backend

注意：comtypes 的 GetCurrentPattern 在不支持时可能返回空指针而非抛异常，
因此 pattern 支持判定必须以 QueryInterface 成具体接口成功为准。

性能：全量抓整棵桌面树较慢（秒级）；已知目标窗口时用
build_window_observation(hwnd) 只抓该窗口子树，快很多。
"""

from __future__ import annotations

import ctypes

from . import observation as O
from .coords import IS_WIN, set_dpi_aware, virtual_screen

_ROLE = {
    50000: "Button", 50002: "CheckBox", 50003: "ComboBox", 50004: "Edit",
    50005: "Hyperlink", 50006: "Image", 50007: "ListItem", 50008: "List",
    50009: "Menu", 50010: "MenuBar", 50011: "MenuItem", 50012: "ProgressBar",
    50013: "RadioButton", 50014: "ScrollBar", 50015: "Slider", 50016: "Spinner",
    50017: "StatusBar", 50018: "Tab", 50019: "TabItem", 50020: "Text",
    50021: "ToolBar", 50022: "ToolTip", 50023: "Tree", 50024: "TreeItem",
    50025: "Custom", 50026: "Group", 50027: "Thumb", 50028: "DataGrid",
    50029: "DataItem", 50030: "Document", 50031: "SplitButton", 50032: "Window",
    50033: "Pane", 50034: "Header", 50035: "HeaderItem", 50036: "Table",
    50037: "TitleBar", 50038: "Separator", 50039: "SemanticZoom", 50040: "AppBar",
}

_uia_mod = None
_uia = None


def available() -> bool:
    if not IS_WIN:
        return False
    try:
        _get_uia()
        return True
    except Exception:
        return False


def _get_uia():
    """惰性初始化 UIA 对象（进程内单例）。"""
    global _uia_mod, _uia
    if _uia is not None:
        return _uia
    set_dpi_aware()
    import comtypes
    import comtypes.client

    comtypes.client.GetModule("UIAutomationCore.dll")
    from comtypes.gen import UIAutomationClient as U

    _uia_mod = U
    _uia = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
    return _uia


def _get_uia_mod_safe():
    try:
        _get_uia()
        return _uia_mod
    except Exception:
        return None


def _safe(fn, default=None):
    try:
        return fn()
    except Exception:
        return default


def foreground_hwnd() -> int:
    """当前前台窗口句柄；非 Windows 返回 0。"""
    if not IS_WIN:
        return 0
    return int(ctypes.windll.user32.GetForegroundWindow())


def _pattern_checks(U):
    return (
        ("Invoke", U.UIA_InvokePatternId, U.IUIAutomationInvokePattern),
        ("Value", U.UIA_ValuePatternId, U.IUIAutomationValuePattern),
        ("Toggle", U.UIA_TogglePatternId, U.IUIAutomationTogglePattern),
        ("SelectionItem", U.UIA_SelectionItemPatternId, U.IUIAutomationSelectionItemPattern),
        ("ExpandCollapse", U.UIA_ExpandCollapsePatternId, U.IUIAutomationExpandCollapsePattern),
        ("Scroll", U.UIA_ScrollPatternId, U.IUIAutomationScrollPattern),
    )


def _try_pattern(elem, U, name: str):
    for label, pid, iface in _pattern_checks(U):
        if label != name:
            continue
        try:
            raw = elem.GetCurrentPattern(pid)
            if not raw:
                return None
            return raw.QueryInterface(iface)
        except Exception:
            return None
    return None


def _detect_patterns(elem, U) -> list:
    found = []
    for name, pid, iface in _pattern_checks(U):
        try:
            raw = elem.GetCurrentPattern(pid)
            if not raw:
                continue
            raw.QueryInterface(iface)
            found.append(name)
        except Exception:
            pass
    return found


def _read_value(elem, U, patterns: list):
    if "Value" not in patterns:
        return None
    p = _try_pattern(elem, U, "Value")
    if p is None:
        return None
    if _safe(lambda: p.CurrentIsPassword, False):
        return None
    return _safe(lambda: p.CurrentValue)


def _window_element(win, U, ref: int, hwnd):
    """把窗口自身包成 Element。"""
    wrect = _safe(lambda: win.CurrentBoundingRectangle)
    if wrect is None or wrect.right <= wrect.left or wrect.bottom <= wrect.top:
        return None
    return O.Element(
        ref=ref,
        role="Window",
        name=_safe(lambda: win.CurrentName, "") or "",
        value=None,
        bbox=(int(wrect.left), int(wrect.top), int(wrect.right), int(wrect.bottom)),
        enabled=True,
        patterns=[],
        source="uia",
        hwnd=hwnd,
        control_type_id=50032,
        native=win,
    )


def _element_to_element(elem, U, ref: int):
    ct = _safe(lambda: elem.CurrentControlType)
    role = _ROLE.get(int(ct), f"Control{ct}") if ct is not None else ""

    rect = _safe(lambda: elem.CurrentBoundingRectangle)
    if rect is None:
        return None
    bbox = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
        return None

    patterns = _detect_patterns(elem, U)
    return O.Element(
        ref=ref,
        role=role,
        name=_safe(lambda: elem.CurrentName, "") or "",
        value=_read_value(elem, U, patterns),
        bbox=bbox,
        enabled=bool(_safe(lambda: elem.CurrentIsEnabled, True)),
        patterns=patterns,
        source="uia",
        hwnd=_safe(lambda: int(elem.CurrentNativeWindowHandle), None),
        control_type_id=int(ct) if ct is not None else None,
        native=elem,
    )


def _collect_children(win, U, uia, elements, max_elements, budget, hwnd=0):
    """抓一个窗口的子树，追加进 elements。返回 (truncated, taken)。"""
    try:
        kids = win.FindAll(U.TreeScope_Descendants, uia.CreateTrueCondition())
    except Exception:
        return False, 0

    taken = 0
    truncated = False
    for j in range(kids.Length):
        if len(elements) >= max_elements:
            truncated = True
            break
        if taken >= budget:
            truncated = True
            break
        k = _safe(lambda: kids.GetElement(j))
        if k is None:
            continue
        ref = len(elements) + 1
        el = _element_to_element(k, U, ref)
        if el is None:
            continue
        if (not getattr(el, 'hwnd', None)) and hwnd:
            el.hwnd = hwnd
        elements.append(el)
        taken += 1
    return truncated, taken


def build_observation(
    max_elements: int = 400,
    max_children_per_window: int = 80,
    include_windows: bool = True,
) -> O.Observation:
    """抓一份当前整桌面的 UIA 观测（较慢，秒级）。"""
    if not IS_WIN:
        return O.new_observation("none", [], note="非 Windows 环境，无 UIA")
    U = _get_uia_mod_safe()
    if U is None:
        return O.new_observation("none", [], note="UIA 初始化失败")

    uia = _get_uia()
    screen = virtual_screen()
    elements: list = []
    truncated = False

    try:
        top = uia.GetRootElement().FindAll(
            U.TreeScope_Children, uia.CreateTrueCondition()
        )
    except Exception as e:
        return O.new_observation("uia", [], screen=screen, note=f"枚举顶层窗口失败: {e}")

    for i in range(top.Length):
        if len(elements) >= max_elements:
            truncated = True
            break
        win = _safe(lambda: top.GetElement(i))
        if win is None:
            continue

        if include_windows:
            ref = len(elements) + 1
            we = _window_element(
                win, U, ref, _safe(lambda: int(win.CurrentNativeWindowHandle), None)
            )
            if we is not None:
                elements.append(we)

        win_hwnd = _safe(lambda: int(win.CurrentNativeWindowHandle), 0) or 0
        t, _ = _collect_children(
            win, U, uia, elements, max_elements, max_children_per_window,
            hwnd=win_hwnd,
        )
        truncated = truncated or t

    return O.new_observation(
        "uia",
        elements,
        screen=screen,
        truncated=truncated,
        note=f"windows={top.Length} elements={len(elements)}",
    )


def build_window_observation(
    hwnd: int,
    max_elements: int = 200,
    max_children: int = 60,
) -> O.Observation:
    """只抓指定窗口的 UIA 子树（比全量快很多）。"""
    if not IS_WIN:
        return O.new_observation("none", [], note="非 Windows 环境，无 UIA")
    U = _get_uia_mod_safe()
    if U is None:
        return O.new_observation("none", [], note="UIA 初始化失败")

    uia = _get_uia()
    screen = virtual_screen()
    try:
        win = uia.ElementFromHandle(int(hwnd))
    except Exception as e:
        return O.new_observation("uia", [], screen=screen, note=f"取窗口失败: {e}")

    elements: list = []
    we = _window_element(win, U, 1, int(hwnd))
    if we is not None:
        elements.append(we)

    truncated, _ = _collect_children(
        win, U, uia, elements, max_elements, max_children, hwnd=int(hwnd)
    )

    return O.new_observation(
        "uia",
        elements,
        screen=screen,
        truncated=truncated,
        note=f"hwnd={hwnd} elements={len(elements)}",
    )


# ---- 语义动作（controller 用） ----

def invoke(elem) -> tuple:
    U = _get_uia_mod_safe()
    if U is None:
        return False, "UIA 不可用"
    p = _try_pattern(elem.native, U, "Invoke")
    if p is None:
        return False, "元素不支持 Invoke"
    try:
        p.Invoke()
        return True, "OK"
    except Exception as e:
        return False, str(e)


def set_value(elem, text: str) -> tuple:
    U = _get_uia_mod_safe()
    if U is None:
        return False, "UIA 不可用"
    p = _try_pattern(elem.native, U, "Value")
    if p is None:
        return False, "元素不支持 Value"
    try:
        p.SetValue(text)
        return True, "OK"
    except Exception as e:
        return False, str(e)


def read_value(elem):
    U = _get_uia_mod_safe()
    if U is None:
        return None
    p = _try_pattern(elem.native, U, "Value")
    if p is None:
        return None
    if _safe(lambda: p.CurrentIsPassword, False):
        return None
    return _safe(lambda: p.CurrentValue)