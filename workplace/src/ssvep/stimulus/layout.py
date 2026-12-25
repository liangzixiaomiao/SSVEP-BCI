"""刺激块布局：视角 -> 像素，按行列居中排布。

PsychoPy 使用 pix 单位时，原点在屏幕中心、y 轴向上，本模块与之一致。
"""

from __future__ import annotations

import math
from typing import Any

from .errors import ParadigmError


def deg_to_px(deg: float, px_per_cm: float, distance_cm: float) -> float:
    """视角（度）转像素：屏幕上的弦长 2*d*tan(θ/2)。"""
    return 2.0 * distance_cm * math.tan(math.radians(deg) / 2.0) * px_per_cm


def compute_layout(screen: dict[str, Any], layout: dict[str, Any], n_blocks: int) -> dict[str, Any]:
    rows = int(layout.get("rows", 1))
    cols = int(layout.get("cols", max(n_blocks, 1)))
    if rows <= 0 or cols <= 0:
        raise ParadigmError("布局行列数必须为正")
    if rows * cols < n_blocks:
        raise ParadigmError(f"布局 {rows}x{cols} 容纳不下 {n_blocks} 个刺激块")

    width_px = float(screen.get("width_px", 1920))
    width_cm = float(screen.get("width_cm", 53.0))
    distance_cm = float(screen.get("distance_cm", 60.0))
    if width_cm <= 0 or distance_cm <= 0:
        raise ParadigmError("屏幕宽度/眼屏距离必须为正")

    px_per_cm = width_px / width_cm
    block_px = deg_to_px(float(layout.get("block_size_deg", 5.0)), px_per_cm, distance_cm)
    gap_px = deg_to_px(float(layout.get("gap_deg", 2.0)), px_per_cm, distance_cm)
    pitch = block_px + gap_px

    positions: list[list[float]] = []
    for index in range(n_blocks):
        row, col = divmod(index, cols)
        x = (col - (cols - 1) / 2.0) * pitch
        y = ((rows - 1) / 2.0 - row) * pitch
        positions.append([round(x, 1), round(y, 1)])

    return {
        "rows": rows,
        "cols": cols,
        "block_px": round(block_px, 1),
        "gap_px": round(gap_px, 1),
        "px_per_cm": round(px_per_cm, 3),
        "positions": positions,
    }
