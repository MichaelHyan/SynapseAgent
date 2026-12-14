"""动作阶梯控制器（M1/M2）。

职责：
- observe():    抓观测（UIA 优先 / CV 兜底）并发布为最新
- act():        校验凭证 → 按阶梯执行 → 自动验证 → 返回回执
- text_input(): ValuePattern → 剪贴板 → SendInput 的输入封装

动作阶梯（从最稳到最弱）：
  L0 语义 Pattern（Invoke / Value），不依赖坐标
  L1 UIA 元素 bbox 中心 + 后台点击（不抢焦点、不移动光标）
  L2 CV 轮廓元素中心 + 后台点击
  L3 给定坐标点 + 后台点击
  L4 前台重试（仅当后台点击实测无效果且允许时，最多一次）

所有动作必须携带 observation_id；与最新观测不一致即 STALE_OBSERVATION。
动作后自动重新观测并 diff，给 observed_effect。

注意：后台点击（PostMessage）发送成功不等于生效——Chromium / WinUI / UWP
常忽略合成消息。因此后台点击一律要靠观测 diff 判定效果，必要时降级到 L4。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

from . import elements_cv, elements_uia, input_send
from . import observation as O
from .coords import IS_WIN, validate_point

# 当前观测的抓取范围，用于动作后重新观测同一范围
_scope = {"mode": "window", "hwnd": None, "max_elements": 200}


@dataclass
class ActResult:
    ok: bool
    code: str
    message: str = ""
    trace: list = field(default_factory=list)
    observed_effect: dict = field(default_factory=dict)
    new_observation: Optional[dict] = None

    def as_dict(self) -> dict:
        d = {
            "ok": self.ok,
            "code": self.code,
            "message": self.message,
            "trace": self.trace,
            "observed_effect": self.observed_effect,
        }
        if self.new_observation is not None:
            d["new_observation"] = self.new_observation
        return d


# ---- 观测 ----

def observe(
    mode: str = "window",
    hwnd: Optional[int] = None,
    max_elements: int = 200,
    publish: bool = True,
) -> O.Observation:
    """抓一份观测。

    mode:
      - "window":   只抓指定窗口（默认取前台窗口），快，适合单应用操作
      - "desktop":  抓整桌面 UIA（慢，秒级）
      - "cv":       直接用 CV 轮廓
      - "auto":     优先 UIA，空则回退 CV
    """
    global _scope

    if mode == "auto":
        if IS_WIN and elements_uia.available():
            mode = "window"
        else:
            mode = "cv"

    target_hwnd = hwnd
    if mode == "cv":
        obs = elements_cv.build_observation(max_elements=max_elements)
    elif mode == "desktop":
        obs = elements_uia.build_observation(max_elements=max_elements)
    else:  # window
        target_hwnd = hwnd if hwnd is not None else (
            elements_uia.foreground_hwnd() if IS_WIN else 0
        )
        if IS_WIN and elements_uia.available() and target_hwnd:
            obs = elements_uia.build_window_observation(
                target_hwnd, max_elements=max_elements, max_children=max_elements
            )
        else:
            obs = elements_cv.build_observation(max_elements=max_elements)

    _scope = {
        "mode": "cv" if obs.backend == "cv" else ("window" if mode == "window" else "desktop"),
        "hwnd": target_hwnd,
        "max_elements": max_elements,
    }
    if publish:
        O.publish(obs)
    return obs


def _reobserve_like(obs: O.Observation) -> Optional[O.Observation]:
    """按上一次抓取范围重新抓观测（不发布）。"""
    try:
        if obs.backend == "cv":
            return elements_cv.build_observation(max_elements=_scope["max_elements"])
        if _scope["mode"] == "window":
            hwnd = _scope["hwnd"] or elements_uia.foreground_hwnd()
            if hwnd and elements_uia.available():
                return elements_uia.build_window_observation(
                    hwnd, max_elements=_scope["max_elements"],
                    max_children=_scope["max_elements"],
                )
            return elements_cv.build_observation(max_elements=_scope["max_elements"])
        return elements_uia.build_observation(max_elements=_scope["max_elements"])
    except Exception:
        return None


def _signature(obs: O.Observation) -> set:
    """元素签名集合，用于前后 diff。"""
    return {(e.role, e.name) for e in obs.elements if e.name}


def _diff(before: O.Observation, after: O.Observation) -> dict:
    """比较两次观测，给出变化描述。"""
    if before is None or after is None:
        return {"changed": False, "delta": "无观测可比较"}
    a, b = _signature(before), _signature(after)
    added = b - a
    removed = a - b
    count_delta = len(after.elements) - len(before.elements)
    changed = bool(added or removed) or count_delta != 0
    parts = []
    if added:
        parts.append("新增元素: " + ", ".join(f"{r}:{n[:16]}" for r, n in list(added)[:3]))
    if removed:
        parts.append("消失元素: " + ", ".join(f"{r}:{n[:16]}" for r, n in list(removed)[:3]))
    if count_delta:
        parts.append(f"元素数 {len(before.elements)}→{len(after.elements)}")
    delta = "; ".join(parts) if parts else "画面无明显变化"
    return {"changed": changed, "delta": delta}


# ---- 动作执行 ----

def _do_invoke(elem, trace: list) -> tuple:
    """L0: Invoke Pattern。返回 (ok, code, msg)。"""
    if "Invoke" in elem.patterns:
        ok, msg = elements_uia.invoke(elem)
        trace.append("L0:uia_invoke")
        if ok:
            return True, "OK", ""
        return False, "NO_EFFECT", f"Invoke 失败: {msg}"
    return False, "NOT_SUPPORTED", "元素不支持 Invoke，需降级为坐标点击"


def _do_set_value(elem, text: str, trace: list) -> tuple:
    """L0: ValuePattern.SetValue。"""
    if "Value" in elem.patterns:
        ok, msg = elements_uia.set_value(elem, text)
        trace.append("L0:uia_set_value")
        if ok:
            return True, "OK", ""
        return False, "NO_EFFECT", f"SetValue 失败: {msg}"
    return False, "NOT_SUPPORTED", "元素不支持 Value，需降级为键入"


def _fg_click(x: int, y: int, button: str, clicks: int, trace: list) -> tuple:
    """L4: 前台真实点击（会移动光标、改变前台窗口）。"""
    ok, msg = validate_point(x, y)
    if not ok:
        return False, "OUT_OF_BOUNDS", msg
    ok, msg = input_send.click_point(x, y, button=button, clicks=clicks)
    trace.append(f"L4:fg_click({x},{y})")
    if ok:
        return True, "OK", ""
    return False, "FAILED", msg


def _bg_click(
    x: int, y: int, button: str, clicks: int, hwnd: int, source: str, trace: list
) -> tuple:
    """L1/L2/L3: 后台点击（PostMessage），不移动真实光标。"""
    level = {"uia": 1, "cv": 2}.get(source, 3)
    ok, msg, target = input_send.background_click(hwnd, x, y, button=button, clicks=clicks)
    trace.append(f"L{level}:bg_click({x},{y})->hwnd={target}")
    if ok:
        return True, "OK", msg
    return False, "BG_FAILED", msg


def _click_target(
    elem, point, button: str, clicks: int, hwnd: int, trace: list
) -> tuple:
    """按目标做后台点击；返回 (ok, code, msg, used_foreground)。"""
    if elem is not None:
        x, y = elem.center
        source = elem.source
        target_hwnd = hwnd or elem.hwnd or 0
    elif point is not None:
        x, y = point
        source = "point"
        target_hwnd = hwnd or 0
    else:
        return False, "NEEDS_TARGET", "需要 ref 或 point", False

    ok, msg = validate_point(x, y)
    if not ok:
        trace.append("L3:point_rejected")
        return False, "OUT_OF_BOUNDS", msg, False

    ok, code, msg = _bg_click(x, y, button, clicks, target_hwnd, source, trace)
    return ok, code, msg, False


def act(
    observation_id: str,
    action: str = "click",
    ref: Optional[int] = None,
    point: Optional[tuple] = None,
    *,
    text: Optional[str] = None,
    button: str = "left",
    clicks: int = 1,
    verify: bool = True,
    allow_foreground: bool = True,
) -> ActResult:
    """统一动作入口。

    action: invoke / set_value / click / double_click / right_click
    ref 或 point 至少给一个（invoke/set_value 必须给 ref）。

    allow_foreground: 后台点击实测无效果时，是否允许降级到 L4 前台点击（最多一次）。
    """
    trace: list = []
    ok, msg, obs = O.check_fresh(observation_id)
    if not ok:
        return ActResult(False, "STALE_OBSERVATION", msg, trace)

    elem = None
    if ref is not None:
        elem = obs.find(ref)
        if elem is None:
            return ActResult(False, "UNKNOWN_REF", f"观测中没有 ref={ref}", trace)

    hwnd = _scope.get("hwnd") or 0

    # ---- 分发 ----
    if action == "invoke":
        if elem is None:
            return ActResult(False, "NEEDS_REF", "invoke 需要 ref", trace)
        ok, code, m = _do_invoke(elem, trace)
        if not ok and code == "NOT_SUPPORTED":
            ok, code, m, _ = _click_target(elem, None, button, 1, hwnd, trace)
    elif action == "set_value":
        if elem is None:
            return ActResult(False, "NEEDS_REF", "set_value 需要 ref", trace)
        if text is None:
            return ActResult(False, "NEEDS_TEXT", "set_value 需要 text", trace)
        ok, code, m = _do_set_value(elem, text, trace)
        if not ok and code == "NOT_SUPPORTED":
            return ActResult(False, "NOT_SUPPORTED", m, trace)
        rb = elements_uia.read_value(elem) if elem.source == "uia" else None
        if rb is not None:
            matched = rb == text
            trace.append(f"verify:read_back={'match' if matched else 'mismatch'}")
            if verify:
                new_obs = _reobserve_like(obs)
                if new_obs is not None:
                    O.publish(new_obs)
                return ActResult(
                    ok=matched,
                    code="OK" if matched else "NO_EFFECT",
                    message="" if matched else f"回读值不一致: {rb!r}",
                    trace=trace,
                    observed_effect={"changed": matched, "delta": "值已更新" if matched else "值未变化"},
                    new_observation=new_obs.as_dict(include_elements=False) if new_obs else None,
                )
    elif action in ("click", "double_click", "right_click"):
        btn = "right" if action == "right_click" else button
        cnt = 2 if action == "double_click" else clicks
        ok, code, m, _ = _click_target(elem, point, btn, cnt, hwnd, trace)
    else:
        return ActResult(False, "UNKNOWN_ACTION", f"未知动作: {action}", trace)

    if not ok:
        return ActResult(False, code, m, trace)

    # ---- 动作后验证 ----
    effect = {"changed": False, "delta": "未验证"}
    new_obs = None
    if verify:
        time.sleep(0.15)
        new_obs = _reobserve_like(obs)
        if new_obs is not None:
            effect = _diff(obs, new_obs)
            trace.append(f"verify:changed={effect['changed']}")

            # 后台点击发送成功但实测无效果 → 可降级到 L4 前台重试一次
            if not effect["changed"] and allow_foreground and action in (
                "click", "double_click", "right_click"
            ):
                if elem is not None:
                    x, y = elem.center
                elif point is not None:
                    x, y = point
                else:
                    x = y = None
                if x is not None:
                    trace.append("L4:bg_no_effect_retry")
                    ok2, code2, m2 = _fg_click(
                        x, y,
                        "right" if action == "right_click" else button,
                        2 if action == "double_click" else clicks,
                        trace,
                    )
                    if ok2:
                        time.sleep(0.2)
                        new_obs2 = _reobserve_like(new_obs)
                        if new_obs2 is not None:
                            effect2 = _diff(new_obs, new_obs2)
                            trace.append(f"verify2:changed={effect2['changed']}")
                            if effect2["changed"]:
                                effect = effect2
                                new_obs = new_obs2
                            else:
                                effect = {
                                    "changed": False,
                                    "delta": "后台+前台点击均无明显变化（可能操作本就无视觉变化）",
                                }
                                new_obs = new_obs2

            O.publish(new_obs)

    return ActResult(
        ok=True,
        code="OK",
        message=effect.get("delta", ""),
        trace=trace,
        observed_effect=effect,
        new_observation=new_obs.as_dict(include_elements=False) if new_obs else None,
    )


# ---- 输入封装 ----

def text_input(
    observation_id: str,
    ref: int,
    text: str,
    *,
    clear: bool = True,
) -> ActResult:
    """往元素里输入文本，优先级：ValuePattern → 剪贴板粘贴 → SendInput。"""
    trace: list = []
    ok, msg, obs = O.check_fresh(observation_id)
    if not ok:
        return ActResult(False, "STALE_OBSERVATION", msg, trace)
    elem = obs.find(ref)
    if elem is None:
        return ActResult(False, "UNKNOWN_REF", f"观测中没有 ref={ref}", trace)

    # L0: ValuePattern（最优，无输入法干扰）
    if "Value" in elem.patterns and clear:
        ok, m = elements_uia.set_value(elem, text)
        trace.append("L0:uia_set_value")
        if ok:
            rb = elements_uia.read_value(elem)
            trace.append(f"verify:read_back={'match' if rb == text else 'mismatch'}")
            matched = (rb is None) or (rb == text)
            new_obs = _reobserve_like(obs)
            if new_obs is not None:
                O.publish(new_obs)
            return ActResult(
                ok=matched,
                code="OK" if matched else "NO_EFFECT",
                message="值已更新" if matched else f"回读不一致: {rb!r}",
                trace=trace,
                observed_effect={"changed": matched, "delta": "值已更新" if matched else "值未更新"},
                new_observation=new_obs.as_dict(include_elements=False) if new_obs else None,
            )

    # L1: 聚焦 → 清空 → SendInput Unicode
    # 键盘输入必须有焦点：必要时先把所属窗口临时置前
    hwnd = _scope.get("hwnd") or elem.hwnd or 0
    if hwnd and IS_WIN:
        fg_ok, fg_msg = input_send.force_foreground(int(hwnd))
        trace.append(f"focus:force_foreground={fg_ok}({fg_msg})")

    x, y = elem.center
    ok, m = input_send.click_point(x, y)
    trace.append(f"L1:focus_click({x},{y})")
    if not ok:
        return ActResult(False, "FAILED", m, trace)

    if clear:
        input_send.hotkey(["ctrl", "a"])
        time.sleep(0.05)
        input_send.press_key("delete")
        time.sleep(0.05)
        trace.append("L1:clear")

    ok, m = input_send.type_text(text)
    trace.append("L1:sendinput_unicode")
    if not ok:
        return ActResult(False, "FAILED", m, trace)

    matched = True
    if elem.source == "uia":
        rb = None
        for _ in range(8):
            rb = elements_uia.read_value(elem)
            if rb is not None and (rb == text or ((not clear) and text in rb)):
                break
            time.sleep(0.08)
        hit = (rb == text) or ((not clear) and rb is not None and text in rb)
        trace.append(f"verify:read_back={'match' if hit else 'mismatch'}")
        matched = (rb is None) or hit

    new_obs = _reobserve_like(obs)
    if new_obs is not None:
        O.publish(new_obs)

    return ActResult(
        ok=matched,
        code="OK" if matched else "NO_EFFECT",
        message="文本已输入" if matched else "回读不一致",
        trace=trace,
        observed_effect={
            "changed": matched,
            "delta": f"已输入 {len(text)} 字符" if matched else "回读不一致",
        },
        new_observation=new_obs.as_dict(include_elements=False) if new_obs else None,
    )