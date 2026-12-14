"""观测模型与元素凭证（M1-1）。

约定：
- 一次 Observation = 一次屏幕状态快照，持有唯一 observation_id
- Element.ref 只在所属 Observation 内有效
- 任何动作必须携带 observation_id；与最新观测不一致即 STALE_OBSERVATION
- 坐标一律虚拟屏物理像素，bbox = (left, top, right, bottom) 半开区间
- Element.native 存后端 COM 对象，不参与序列化
"""

from __future__ import annotations

import itertools
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from .coords import Screen, virtual_screen

_seq = itertools.count(1)

OK = "OK"
NO_OBSERVATION = "NO_OBSERVATION"
STALE_OBSERVATION = "STALE_OBSERVATION"
UNKNOWN_REF = "UNKNOWN_REF"


def _new_id() -> str:
    return f"obs-{int(time.time() * 1000):x}-{next(_seq)}"


@dataclass
class Element:
    ref: int
    role: str = ""
    name: str = ""
    value: Optional[str] = None
    bbox: tuple = (0, 0, 0, 0)
    enabled: bool = True
    patterns: list = field(default_factory=list)
    source: str = "uia"
    hwnd: Optional[int] = None
    control_type_id: Optional[int] = None
    native: Any = None  # 后端 COM 对象，不序列化

    @property
    def center(self) -> tuple:
        l, t, r, b = self.bbox
        return (l + r) // 2, (t + b) // 2

    @property
    def width(self) -> int:
        return max(0, self.bbox[2] - self.bbox[0])

    @property
    def height(self) -> int:
        return max(0, self.bbox[3] - self.bbox[1])

    def as_dict(self) -> dict:
        d = {
            "ref": self.ref,
            "role": self.role,
            "name": self.name,
            "value": self.value,
            "bbox": list(self.bbox),
            "enabled": self.enabled,
            "patterns": list(self.patterns),
            "source": self.source,
        }
        if self.hwnd is not None:
            d["hwnd"] = self.hwnd
        return d


@dataclass
class Observation:
    observation_id: str
    created_at: float
    screen: Screen
    backend: str
    elements: list = field(default_factory=list)
    truncated: bool = False
    note: str = ""

    def find(self, ref: int) -> Optional[Element]:
        for e in self.elements:
            if e.ref == ref:
                return e
        return None

    def as_dict(self, include_elements: bool = True) -> dict:
        d = {
            "observation_id": self.observation_id,
            "created_at": self.created_at,
            "screen": self.screen.as_dict(),
            "backend": self.backend,
            "element_count": len(self.elements),
            "truncated": self.truncated,
        }
        if include_elements:
            d["elements"] = [e.as_dict() for e in self.elements]
        if self.note:
            d["note"] = self.note
        return d


_latest: Optional[Observation] = None


def new_observation(
    backend: str,
    elements: Optional[list] = None,
    *,
    screen: Optional[Screen] = None,
    truncated: bool = False,
    note: str = "",
) -> Observation:
    """创建一条新观测（不自动发布）。"""
    return Observation(
        observation_id=_new_id(),
        created_at=time.time(),
        screen=screen or virtual_screen(),
        backend=backend,
        elements=elements or [],
        truncated=truncated,
        note=note,
    )


def publish(obs: Observation) -> Observation:
    """把观测设为当前最新。"""
    global _latest
    _latest = obs
    return obs


def latest() -> Optional[Observation]:
    return _latest


def invalidate() -> None:
    """作废当前观测（如显示器配置变化）。"""
    global _latest
    _latest = None


def check_fresh(observation_id: str) -> tuple:
    """校验 observation_id 是否为最新观测。返回 (ok, msg, obs)。"""
    if _latest is None:
        return False, NO_OBSERVATION, None
    if observation_id != _latest.observation_id:
        return (
            False,
            f"{STALE_OBSERVATION}: {observation_id} 已过期，最新为 {_latest.observation_id}",
            _latest,
        )
    return True, OK, _latest


def resolve_ref(observation_id: str, ref: int) -> tuple:
    """按凭证解析元素；失败返回 (None, 错误说明)。"""
    ok, msg, obs = check_fresh(observation_id)
    if not ok or obs is None:
        return None, msg
    e = obs.find(ref)
    if e is None:
        return None, f"{UNKNOWN_REF}: 观测 {observation_id} 中没有 ref={ref}"
    return e, OK