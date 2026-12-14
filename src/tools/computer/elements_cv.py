"""CV 兜底元素提供者（L2）。

把原 screenshot.get_screen_cord 的"轮廓分割 → 编号"逻辑迁移过来，
输出 observation.Element 列表（source="cv"），作为 UIA 拿不到树时的降级路径。

注意：CV 轮廓只是"形状"，不知道框里是什么，序号与语义没有对应——
这是设计文档里明确的"兜底"，不是主路径。
"""

from __future__ import annotations

import numpy as np
import cv2

from . import observation as O
from .capture import grab

MIN_AREA = 500
MAX_ELEMENTS = 200


def build_observation(
    max_elements: int = MAX_ELEMENTS,
    min_area: int = MIN_AREA,
    annotate: bool = False,
) -> O.Observation:
    """对当前虚拟屏做轮廓分割，返回 cv 观测。"""
    cap = grab()
    screen = cap.screen
    rgb = cap.image
    img_bgr = cv2.cvtColor(np.array(rgb), cv2.COLOR_RGB2BGR)
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)

    thresh = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 15, 15
    )
    kh = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 1))
    merged = cv2.dilate(thresh, kh, iterations=3)
    kv = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 5))
    merged = cv2.morphologyEx(merged, cv2.MORPH_CLOSE, kv)

    contours, _ = cv2.findContours(merged, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if w * h < min_area:
            continue
        boxes.append((x, y, w, h))
    boxes.sort(key=lambda b: (b[1], b[0]))

    elements = []
    for i, (x, y, w, h) in enumerate(boxes[:max_elements], start=1):
        abs_l = x + screen.left
        abs_t = y + screen.top
        elements.append(
            O.Element(
                ref=i,
                role="unknown",
                name="",
                value=None,
                bbox=(abs_l, abs_t, abs_l + w, abs_t + h),
                enabled=True,
                patterns=["cv"],
                source="cv",
            )
        )
        if annotate:
            cv2.rectangle(img_bgr, (x, y), (x + w, y + h), (0, 0, 255), 2)
            cv2.putText(img_bgr, str(i), (x + w - 20, y + h + 15),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)

    truncated = len(boxes) > max_elements
    return O.new_observation(
        "cv",
        elements,
        screen=screen,
        truncated=truncated,
        note=f"contours={len(boxes)} elements={len(elements)}",
    )