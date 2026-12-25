"""显示后端：PsychoPy 真实窗口 + 无硬件的模拟窗口。

两者实现同一接口，`runner` 只面向接口编程，因此：
- 真机运行时：PsychoPy 窗口 + 并口/串口 trigger；
- 无屏幕/无设备时：模拟窗口 + 模拟 trigger，仍走完全相同的调度与发送代码路径，
  可以离线验证「帧计划、trigger 码序、时序统计」是否正确。

注意：模拟窗口给出的是**模型时间**，不是屏幕实测值，报告里必须区分。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np


@dataclass(frozen=True)
class FrameState:
    """一帧要画什么：哪些块亮、目标提示是哪个、当前阶段。"""

    phase: str
    blocks_on: tuple[bool, ...] = ()
    cue_label: int | None = None
    trial: int = -1


def _rgb(rgb: Any) -> tuple[float, float, float]:
    """0~255 整数 -> PsychoPy 的 -1~1 色彩空间。"""
    values = list(rgb)[:3]
    return tuple(round(float(v) / 127.5 - 1.0, 4) for v in values)  # type: ignore[return-value]


class MockDisplay:
    """按标称刷新率推进虚拟时钟；可选加入抖动与丢帧模型。"""

    supports_on_flip = True

    def __init__(
        self,
        refresh_hz: float,
        *,
        jitter_ms: float = 0.0,
        drop_rate: float = 0.0,
        seed: int = 0,
        start_time: float = 0.0,
    ):
        self.refresh_hz = float(refresh_hz)
        self.period = 1.0 / self.refresh_hz
        self.jitter_s = max(float(jitter_ms), 0.0) / 1000.0
        self.drop_rate = float(drop_rate)
        self.rng = np.random.default_rng(seed)
        self._t = float(start_time)
        self._callbacks: list[tuple[Callable[..., Any], tuple, dict]] = []
        self._opened = False
        self.frame = 0

    def open(self) -> "MockDisplay":
        self._opened = True
        return self

    def close(self) -> None:
        self._opened = False

    def draw_frame(self, state: FrameState) -> None:
        self._state = state

    def on_flip(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        self._callbacks.append((fn, args, kwargs))

    def flip(self) -> float:
        now = self._t
        callbacks, self._callbacks = self._callbacks, []
        for fn, args, kwargs in callbacks:
            fn(*args, **kwargs)
        interval = self.period
        if self.drop_rate > 0 and self.rng.random() < self.drop_rate:
            interval *= 2.0
        if self.jitter_s > 0:
            interval += float(self.rng.normal(0.0, self.jitter_s))
        self._t = now + max(interval, self.period * 0.5)
        self.frame += 1
        return now

    def should_quit(self) -> bool:
        return False


class PsychoPyDisplay:
    """PsychoPy 窗口：pix 单位、逐帧 flip，trigger 通过 callOnFlip 与刷新同步。"""

    supports_on_flip = True

    def __init__(self, plan: Any, cfg: Any):
        self.plan = plan
        self.cfg = cfg
        self.win = None
        self.frame = 0
        self._opened = False
        self._visual = None
        self._event = None
        self._core = None

    # ---------- 生命周期 ----------
    def open(self) -> "PsychoPyDisplay":
        if self._opened:
            return self
        try:
            from psychopy import core, event, visual
        except ImportError as exc:
            raise RuntimeError(
                "未安装 PsychoPy：当前解释器无法渲染刺激窗口。\n"
                "请用 Python 3.9~3.12 创建环境后执行 `pip install psychopy`；"
                "无环境时可先用 `python -m ssvep stimulus verify`（模拟时序自检）。"
            ) from exc

        self._visual, self._event, self._core = visual, event, core
        screen = self.cfg.get("stimulus.screen") or {}
        self.on_rgb = _rgb(screen.get("stim_on_rgb", [255, 255, 255]))
        self.off_rgb = _rgb(screen.get("stim_off_rgb", [60, 60, 60]))
        self.cue_rgb = _rgb(screen.get("cue_rgb", [0, 220, 0]))
        self.line_rgb = _rgb([70, 70, 70])
        self.background = _rgb(screen.get("background_rgb", [0, 0, 0]))

        self.win = visual.Window(
            size=(int(screen.get("width_px", 1920)), int(screen.get("height_px", 1080))),
            fullscr=bool(screen.get("fullscreen", False)),
            screen=int(screen.get("screen_index", 0)),
            color=self.background,
            units="pix",
            allowGUI=False,
        )
        layout = self.plan.layout
        size = float(layout["block_px"])
        self.blocks = [
            visual.Rect(
                self.win,
                width=size,
                height=size,
                pos=tuple(pos),
                fillColor=self.off_rgb,
                lineColor=self.line_rgb,
                lineWidth=2,
            )
            for pos in layout["positions"]
        ]
        self.texts = [
            visual.TextStim(
                self.win,
                text=str(i + 1),
                pos=(pos[0], pos[1] - size / 2 - 28),
                height=max(16, int(size * 0.16)),
                color=(0.45, 0.45, 0.45),
            )
            for i, pos in enumerate(layout["positions"])
        ]
        self.fixation = visual.TextStim(self.win, text="+", pos=(0, 0), height=36, color=(-1, -1, -1))
        self.show_fixation = bool(self.cfg.get("stimulus.layout.fixation", True))
        self._opened = True
        return self

    def close(self) -> None:
        if self.win is not None:
            self.win.close()
            self.win = None
        self._opened = False

    # ---------- 绘制与翻页 ----------
    def draw_frame(self, state: FrameState) -> None:
        if self.win is None:
            raise RuntimeError("窗口未打开，请先调用 open()")
        for index, rect in enumerate(self.blocks):
            is_on = bool(state.blocks_on[index]) if index < len(state.blocks_on) else False
            rect.setFillColor(self.on_rgb if is_on else self.off_rgb)
            if state.cue_label == index:
                rect.setLineColor(self.cue_rgb)
                rect.setLineWidth(6)
            else:
                rect.setLineColor(self.line_rgb)
                rect.setLineWidth(2)
            rect.draw()
            self.texts[index].draw()
        if self.show_fixation:
            self.fixation.draw()

    def on_flip(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        self.win.callOnFlip(fn, *args, **kwargs)

    def flip(self) -> float:
        stamp = self.win.flip()
        self.frame += 1
        if isinstance(stamp, (int, float)):
            return float(stamp)
        return float(self._core.getTime())

    def should_quit(self) -> bool:
        return bool(self._event.getKeys(keyList=["escape"]))

    def measure_refresh(self, n_frames: int) -> dict:
        times = []
        blank = FrameState(phase="refresh")
        for _ in range(int(n_frames)):
            self.draw_frame(blank)
            times.append(self.flip())
        from .timing import frame_stats

        return frame_stats(times, float(self.plan.refresh_hz))
