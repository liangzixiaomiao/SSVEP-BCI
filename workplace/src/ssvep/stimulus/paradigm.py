"""SSVEP 刺激范式：频率帧量化、布局、试次排程与参数表。

两条硬约束：

1. 显示器只能按整帧切换，因此每个刺激频率都必须量化为「整数帧周期」，
   实际频率 = 刷新率 / 帧数。解码端的参考信号必须使用这个**实际频率**，
   否则 CCA/FBCCA 的谐波结构与实测刺激不匹配，精度会直接下降。
2. 帧计划（第几帧哪些块点亮）是纯数学描述，与渲染后端解耦，因此没有屏幕、
   没有 PsychoPy 时也能对时序做离线校验（见 `verify.py`）。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..data.base import StimulusSet
from .errors import ParadigmError
from .layout import compute_layout
from .triggers import validate_code_map


@dataclass(frozen=True)
class StimClass:
    """一个闪烁刺激块：请求频率 + 量化后的帧周期。"""

    index: int
    requested_hz: float
    actual_hz: float
    frames_per_cycle: int
    phase_pi: float
    phase_frames: int
    duty: float
    freq_error: float

    @property
    def phase_rad(self) -> float:
        return self.phase_pi * math.pi

    @property
    def label(self) -> str:
        return f"{self.actual_hz:.3f}Hz"

    def on_at(self, frame_in_stim: int) -> bool:
        """刺激期内第 n 帧是否为「亮」。占空比对半，边沿即刺激起始相位。"""
        half = (self.frames_per_cycle + 1) // 2
        return ((frame_in_stim + self.phase_frames) % self.frames_per_cycle) < half

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "requested_hz": self.requested_hz,
            "actual_hz": round(self.actual_hz, 6),
            "frames_per_cycle": self.frames_per_cycle,
            "duty": round(self.duty, 4),
            "phase_pi": self.phase_pi,
            "phase_frames": self.phase_frames,
            "freq_error": round(self.freq_error, 6),
        }


@dataclass(frozen=True)
class TimingFrames:
    """试次时序（帧）。所有时长在运行时都按帧推进，避免 sleep 抖动。"""

    refresh_hz: float
    pre_frames: int
    cue_frames: int
    stim_frames: int
    iti_frames: int
    warmup_frames: int

    @property
    def trial_frames(self) -> int:
        return self.pre_frames + self.cue_frames + self.stim_frames + self.iti_frames

    def to_dict(self) -> dict[str, Any]:
        return {
            "refresh_hz": self.refresh_hz,
            "pre_frames": self.pre_frames,
            "cue_frames": self.cue_frames,
            "stim_frames": self.stim_frames,
            "iti_frames": self.iti_frames,
            "warmup_frames": self.warmup_frames,
            "trial_frames": self.trial_frames,
            "stim_seconds": round(self.stim_frames / self.refresh_hz, 4),
            "trial_seconds": round(self.trial_frames / self.refresh_hz, 4),
        }


@dataclass(frozen=True)
class Trial:
    index: int
    block: int
    label: int


@dataclass
class StimulusPlan:
    """完整的刺激计划：类别表 + 试次表 + 时序 + 布局。"""

    classes: list[StimClass]
    trials: list[Trial]
    timing: TimingFrames
    refresh_hz: float
    layout: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    decode_window: tuple[float, float] | None = None

    @property
    def n_classes(self) -> int:
        return len(self.classes)

    @property
    def n_trials(self) -> int:
        return len(self.trials)

    @property
    def n_blocks(self) -> int:
        return len({t.block for t in self.trials})

    def trials_of_block(self, block: int) -> list[Trial]:
        return [t for t in self.trials if t.block == block]

    def stimulus_set(self) -> StimulusSet:
        """解码端唯一可信的频率表：量化后的实际频率 + 相位（弧度）。"""
        return StimulusSet(
            freqs=np.asarray([c.actual_hz for c in self.classes]),
            phases=np.asarray([c.phase_rad for c in self.classes]),
            labels=[c.label for c in self.classes],
        )

    def requested_stimulus_set(self) -> StimulusSet:
        """仅用于对照实验：请求频率表（与实测刺激不一致）。"""
        return StimulusSet(
            freqs=np.asarray([c.requested_hz for c in self.classes]),
            phases=np.asarray([c.phase_rad for c in self.classes]),
            labels=[f"{c.requested_hz:g}Hz" for c in self.classes],
        )

    @property
    def total_frames(self) -> int:
        """会话有效帧数（不含预热）：每块 block_start/block_end 共 2 帧 + 每试次 trial_frames + 首尾各 1 帧。"""
        return self.n_trials * self.timing.trial_frames + 2 * self.n_blocks + 2

    @property
    def total_seconds(self) -> float:
        return self.total_frames / self.refresh_hz

    def to_dict(self) -> dict[str, Any]:
        stimulus_set = self.stimulus_set()
        return {
            "refresh_hz": self.refresh_hz,
            "n_classes": self.n_classes,
            "n_trials": self.n_trials,
            "n_blocks": self.n_blocks,
            "timing": self.timing.to_dict(),
            "classes": [c.to_dict() for c in self.classes],
            "layout": self.layout,
            "decode_window": list(self.decode_window) if self.decode_window else None,
            "warnings": self.warnings,
            "stimulus_set": {
                "freqs": [round(float(f), 6) for f in stimulus_set.freqs],
                "phases_rad": [round(float(p), 6) for p in stimulus_set.phases],
                "labels": list(stimulus_set.labels),
            },
            "trials": [
                {"index": t.index, "block": t.block, "label": t.label} for t in self.trials
            ],
        }


def quantize_frequency(requested_hz: float, refresh_hz: float) -> tuple[int, float, float]:
    """请求频率 -> (每周期帧数, 实际频率, 相对误差)。"""
    if requested_hz <= 0 or refresh_hz <= 0:
        raise ParadigmError(f"频率必须为正：requested={requested_hz}, refresh={refresh_hz}")
    frames = max(int(round(refresh_hz / requested_hz)), 2)   # 至少 2 帧才能组成一个亮/暗周期
    actual = refresh_hz / frames
    return frames, actual, (actual - requested_hz) / requested_hz


def _frames_for(seconds: float, refresh_hz: float, field_name: str) -> int:
    frames = int(round(float(seconds) * refresh_hz))
    if frames <= 0:
        raise ParadigmError(f"{field_name} 至少 1 帧，当前 {seconds}s @ {refresh_hz}Hz")
    return frames


def build_plan(cfg: Any, refresh_hz: float | None = None) -> StimulusPlan:
    """从配置生成刺激计划；任何不可实现的参数都在这里报错。"""
    stim = cfg.get("stimulus") or {}
    if not stim:
        raise ParadigmError("配置缺少 stimulus 段")

    screen = stim.get("screen") or {}
    layout_cfg = stim.get("layout") or {}
    timing_cfg = stim.get("timing") or {}
    freq_cfg = stim.get("frequencies") or {}
    trial_cfg = stim.get("trials") or {}

    refresh = float(refresh_hz if refresh_hz is not None else screen.get("nominal_refresh_hz", 60.0))
    if refresh <= 0:
        raise ParadigmError("刷新率必须为正")

    requested = [float(v) for v in (freq_cfg.get("requested_hz") or [])]
    if len(requested) < 2:
        raise ParadigmError("至少需要 2 个刺激频率（configs/stimulus/<paradigm>.yaml）")
    phases_pi = [float(v) for v in (freq_cfg.get("phases_pi") or [0.0] * len(requested))]
    if len(phases_pi) != len(requested):
        raise ParadigmError("phases_pi 与 requested_hz 长度必须一致")

    max_error = float(freq_cfg.get("max_freq_error", 0.10))
    warn_error = float(freq_cfg.get("max_freq_error_warn", 0.02))
    min_spacing = float(freq_cfg.get("min_spacing_hz", 0.0))
    min_cycles = float(freq_cfg.get("min_cycles", 1.0))

    warnings: list[str] = []
    classes: list[StimClass] = []
    for index, (requested_hz, phase_pi) in enumerate(zip(requested, phases_pi)):
        frames_per_cycle, actual_hz, error = quantize_frequency(requested_hz, refresh)
        if abs(error) > max_error:
            raise ParadigmError(
                f"类别 {index} 请求 {requested_hz:g}Hz 在 {refresh:g}Hz 刷新率下量化为 "
                f"{actual_hz:.3f}Hz（误差 {error:+.1%}），超过上限 {max_error:.0%}；请调整频率集合"
            )
        if abs(error) > warn_error:
            warnings.append(
                f"类别 {index}: 请求 {requested_hz:g}Hz -> 实际 {actual_hz:.3f}Hz"
                f"（{frames_per_cycle} 帧/周期，误差 {error:+.1%}），解码必须使用实际频率"
            )
        if frames_per_cycle % 2:
            warnings.append(
                f"类别 {index}: 周期 {frames_per_cycle} 帧为奇数，占空比 "
                f"{((frames_per_cycle + 1) // 2) / frames_per_cycle:.2f}（非 50%）"
            )
        phase_frames = int(round(phase_pi * frames_per_cycle / 2.0)) % frames_per_cycle
        duty = ((frames_per_cycle + 1) // 2) / frames_per_cycle
        classes.append(
            StimClass(
                index=index,
                requested_hz=requested_hz,
                actual_hz=actual_hz,
                frames_per_cycle=frames_per_cycle,
                phase_pi=phase_pi,
                phase_frames=phase_frames,
                duty=duty,
                freq_error=error,
            )
        )

    for a in range(len(classes)):
        for b in range(a + 1, len(classes)):
            gap = abs(classes[a].actual_hz - classes[b].actual_hz)
            if gap < min_spacing:
                raise ParadigmError(
                    f"类别 {a} 与 {b} 量化后间隔 {gap:.3f}Hz < {min_spacing}Hz，易解码混淆"
                )

    timing = TimingFrames(
        refresh_hz=refresh,
        pre_frames=_frames_for(timing_cfg.get("pre_seconds", 0.5), refresh, "pre_seconds"),
        cue_frames=_frames_for(timing_cfg.get("cue_seconds", 0.6), refresh, "cue_seconds"),
        stim_frames=_frames_for(timing_cfg.get("stim_seconds", 2.5), refresh, "stim_seconds"),
        iti_frames=_frames_for(timing_cfg.get("iti_seconds", 1.0), refresh, "iti_seconds"),
        warmup_frames=int(timing_cfg.get("warmup_frames", 60)),
    )

    for stim_class in classes:
        cycles = timing.stim_frames / stim_class.frames_per_cycle
        if cycles < min_cycles:
            raise ParadigmError(
                f"类别 {stim_class.index} 在 {timing.stim_frames} 帧刺激期内只有 {cycles:.1f} 个周期，"
                f"少于 min_cycles={min_cycles}"
            )

    tmin = float(cfg.get("preprocess.tmin", 0.0) or 0.0)
    tmax = float(cfg.get("preprocess.tmax", 0.0) or 0.0)
    decode_window = (tmin, tmax) if tmax > tmin else None
    if decode_window and timing.stim_frames / refresh < tmax:
        warnings.append(
            f"闪烁时长 {timing.stim_frames / refresh:.2f}s 短于解码窗口终点 {tmax:.2f}s，"
            "试次尾部会被截断"
        )

    validate_code_map(cfg, len(classes))

    blocks = max(int(trial_cfg.get("blocks", 1)), 1)
    repeats = max(int(trial_cfg.get("repeats_per_block", 1)), 1)
    rng = np.random.default_rng(int(trial_cfg.get("seed", 42)))
    trials: list[Trial] = []
    for block in range(blocks):
        labels = np.repeat(np.arange(len(classes)), repeats)
        if bool(trial_cfg.get("shuffle", True)):
            rng.shuffle(labels)
        for label in labels:
            trials.append(Trial(index=len(trials), block=block, label=int(label)))

    layout = compute_layout(screen, layout_cfg, len(classes))

    return StimulusPlan(
        classes=classes,
        trials=trials,
        timing=timing,
        refresh_hz=refresh,
        layout=layout,
        warnings=warnings,
        decode_window=decode_window,
    )
