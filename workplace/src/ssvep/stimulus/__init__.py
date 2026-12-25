"""SSVEP 刺激呈现（PsychoPy）与无硬件时序自检。

模块划分：
- `paradigm`：频率帧量化、试次排程、参数表（纯数学，可单测）；
- `layout`：视角 -> 像素布局；
- `triggers`：并口 / 串口 / 模拟三种 trigger 后端与编号规则；
- `display`：PsychoPy 窗口与模拟窗口（同一接口）；
- `runner`：按帧推进的会话调度，逐帧记录时间戳；
- `timing`：刷新率、抖动、闪烁频率、trigger 延迟统计与判定；
- `verify`：离线同步校验（模拟会话 + 解码交叉验证 + 产物落盘）。
"""

from .display import FrameState, MockDisplay, PsychoPyDisplay
from .layout import compute_layout, deg_to_px
from .paradigm import (
    ParadigmError,
    StimClass,
    StimulusPlan,
    TimingFrames,
    Trial,
    build_plan,
    quantize_frequency,
)
from .runner import Session, run_session
from .timing import build_checks, checks_passed, frame_stats, measure_refresh, summarize_session
from .triggers import (
    BACKENDS,
    BaseTrigger,
    MockTrigger,
    ParallelTrigger,
    SerialTrigger,
    TriggerEvent,
    build_trigger,
    class_offset_code,
    class_onset_code,
    decode_code,
    event_codes,
)
from .verify import decode_cross_check, run_verification, synth_from_plan

__all__ = [
    "BACKENDS",
    "BaseTrigger",
    "FrameState",
    "MockDisplay",
    "MockTrigger",
    "ParadigmError",
    "ParallelTrigger",
    "PsychoPyDisplay",
    "SerialTrigger",
    "Session",
    "StimClass",
    "StimulusPlan",
    "TimingFrames",
    "Trial",
    "TriggerEvent",
    "build_checks",
    "build_plan",
    "build_trigger",
    "checks_passed",
    "class_offset_code",
    "class_onset_code",
    "compute_layout",
    "decode_code",
    "decode_cross_check",
    "deg_to_px",
    "event_codes",
    "frame_stats",
    "measure_refresh",
    "quantize_frequency",
    "run_session",
    "run_verification",
    "summarize_session",
    "synth_from_plan",
]
