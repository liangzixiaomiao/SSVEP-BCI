"""Trigger 发送：并口 / 串口 / 模拟（无硬件）。

编号规则（默认值，全部可在 `stimulus.trigger` 配置中改）：

| 码值 | 含义 |
| --- | --- |
| 1 | 实验开始 |
| 2 | 组开始 |
| 3 | 目标提示开始 |
| 5 | 休息开始（本范式未使用，预留） |
| 6 | 组结束 |
| 7 | 实验结束 |
| 8 | 中止（被试按 ESC） |
| 100 + label | 刺激起始，携带类别标签（离线训练 / 有提示条件） |
| 200 + label | 刺激结束，携带类别标签 |
| 120 | 刺激起始，不带标签（在线自由注视条件） |
| 255 | 同步校验脉冲（光电二极管 / 示波器联调用） |

注意：
- 并口后端在 `win.callOnFlip` 回调内写端口，与刷新同步，误差 < 1 帧；
- 串口后端在 flip 之后写，真实延迟由日志中的 `latency_ms` 给出，不假设为 0；
- 模拟后端只落盘不驱动硬件，用于无设备时验证时序与码序。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from .errors import ParadigmError

DEFAULT_EVENT_CODES: dict[str, int] = {
    "experiment_start": 1,
    "block_start": 2,
    "cue_onset": 3,
    "rest_start": 5,
    "block_end": 6,
    "experiment_end": 7,
    "abort": 8,
    "sync_pulse": 255,
}


@dataclass
class TriggerEvent:
    """一次 trigger 发送记录。"""

    index: int
    code: int
    name: str
    label: int | None
    trial: int
    block: int
    phase: str
    frame: int
    mode: str            # on_flip（与刷新同步）/ after_flip（flip 后发送）
    t_send: float
    latency_ms: float | None

    def to_row(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "code": self.code,
            "name": self.name,
            "label": "" if self.label is None else self.label,
            "trial": self.trial,
            "block": self.block,
            "phase": self.phase,
            "frame": self.frame,
            "mode": self.mode,
            "t_send": round(self.t_send, 6),
            "latency_ms": "" if self.latency_ms is None else round(self.latency_ms, 3),
        }


def event_codes(cfg: Any) -> dict[str, int]:
    configured = cfg.get("stimulus.trigger.event_codes") or {}
    return {**DEFAULT_EVENT_CODES, **{k: int(v) for k, v in configured.items()}}


def class_onset_code(cfg: Any, label: int) -> int:
    return int(cfg.get("stimulus.trigger.class_code_base", 100)) + int(label)


def class_offset_code(cfg: Any, label: int) -> int:
    return int(cfg.get("stimulus.trigger.offset_code_base", 200)) + int(label)


def decode_code(cfg: Any, code: int) -> tuple[str, int | None]:
    """码值 -> (事件名, 类别下标)。供采集端/离线对齐复用。"""
    for name, value in event_codes(cfg).items():
        if int(code) == int(value):
            return name, None
    base = int(cfg.get("stimulus.trigger.class_code_base", 100))
    offset = int(cfg.get("stimulus.trigger.offset_code_base", 200))
    if int(code) == int(cfg.get("stimulus.trigger.unlabeled_onset_code", 120)):
        return "class_onset_unlabeled", None
    if base <= int(code) < base + 64:
        return "class_onset", int(code) - base
    if offset <= int(code) < offset + 64:
        return "class_offset", int(code) - offset
    return "unknown", None


def validate_code_map(cfg: Any, n_classes: int) -> None:
    """保证三类码值区间不重叠，避免采集端把类别码误判成事件码。"""
    if n_classes > 64:
        raise ParadigmError("类别数超过 64，码值区间不足")
    events = event_codes(cfg)
    base = int(cfg.get("stimulus.trigger.class_code_base", 100))
    offset = int(cfg.get("stimulus.trigger.offset_code_base", 200))
    unlabeled = int(cfg.get("stimulus.trigger.unlabeled_onset_code", 120))
    occupied: dict[int, str] = {}
    ranges = [
        *[(int(v), f"事件 {name}") for name, v in events.items()],
        *[(base + i, f"类别起始 {i}") for i in range(n_classes)],
        *[(offset + i, f"类别结束 {i}") for i in range(n_classes)],
        (unlabeled, "无标签起始"),
    ]
    for code, label in ranges:
        if not 0 <= code <= 255:
            raise ParadigmError(f"trigger 码 {code}（{label}）超出 0~255")
        if code in occupied and occupied[code] != label:
            raise ParadigmError(f"trigger 码 {code} 被 {occupied[code]} 与 {label} 同时占用")
        occupied[code] = label


class BaseTrigger:
    """trigger 发送基类；所有后端都把事件写入 `self.events`。"""

    name = "base"
    synchronous = False   # True 表示由显示端在 flip 回调内发送

    def __init__(self, cfg: Any):
        self.cfg = cfg
        self.events: list[TriggerEvent] = []

    def open(self) -> "BaseTrigger":
        return self

    def close(self) -> None:
        pass

    def clear(self) -> None:
        """复位端口（并口脉冲宽度用），默认无操作。"""

    def send(
        self,
        code: int,
        *,
        name: str = "",
        label: int | None = None,
        trial: int = -1,
        block: int = -1,
        phase: str = "",
        frame: int = -1,
        mode: str = "after_flip",
        t_flip: float | None = None,
    ) -> TriggerEvent:
        raise NotImplementedError

    def _record(self, event: TriggerEvent) -> TriggerEvent:
        self.events.append(event)
        return event


class MockTrigger(BaseTrigger):
    """无硬件验证：只记录码值与（建模的）发送时刻。"""

    name = "mock"
    synchronous = True

    def __init__(self, cfg: Any):
        super().__init__(cfg)
        self.synchronous = bool(cfg.get("stimulus.trigger.mock.synchronous", True))
        self.write_latency_ms = float(cfg.get("stimulus.trigger.mock.write_latency_ms", 0.0) or 0.0)

    def send(self, code, *, name="", label=None, trial=-1, block=-1, phase="", frame=-1, mode="after_flip", t_flip=None):
        latency_ms = 0.0 if mode == "on_flip" else self.write_latency_ms
        base_time = t_flip if t_flip is not None else 0.0
        return self._record(
            TriggerEvent(
                index=len(self.events),
                code=int(code),
                name=name,
                label=label,
                trial=trial,
                block=block,
                phase=phase,
                frame=frame,
                mode=mode,
                t_send=base_time + latency_ms / 1000.0,
                latency_ms=latency_ms,
            )
        )


class ParallelTrigger(BaseTrigger):
    """并口后端（PsychoPy.parallel 或 pyparallel），码值直接写数据线。"""

    name = "parallel"
    synchronous = True

    def __init__(self, cfg: Any):
        super().__init__(cfg)
        self.address = int(cfg.get("stimulus.trigger.parallel.address", 0x0378) or 0x0378)
        self.port = None

    def open(self) -> "ParallelTrigger":
        try:
            from psychopy import parallel
        except ImportError:
            try:
                import parallel  # pyparallel
            except ImportError as exc:
                raise RuntimeError(
                    "并口后端需要 PsychoPy 或 pyparallel：pip install psychopy / pyparallel"
                ) from exc
        try:
            self.port = parallel.Parallel(address=self.address)
        except Exception as exc:  # 硬件/权限问题不应该掩盖
            raise RuntimeError(f"并口打开失败（地址 0x{self.address:04X}）：{exc}") from exc
        self.port.setData(0)
        return self

    def send(self, code, *, name="", label=None, trial=-1, block=-1, phase="", frame=-1, mode="after_flip", t_flip=None):
        if self.port is None:
            raise RuntimeError("并口未打开，请先调用 open()")
        self.port.setData(int(code) & 0xFF)
        return self._record(
            TriggerEvent(
                index=len(self.events),
                code=int(code),
                name=name,
                label=label,
                trial=trial,
                block=block,
                phase=phase,
                frame=frame,
                mode="on_flip",
                t_send=float(t_flip) if t_flip is not None else 0.0,
                latency_ms=0.0,
            )
        )

    def clear(self) -> None:
        if self.port is not None:
            self.port.setData(0)

    def close(self) -> None:
        if self.port is not None:
            self.port.setData(0)
            self.port = None


class SerialTrigger(BaseTrigger):
    """串口后端：默认发送十进制 ASCII + 终止符，也可切二进制单字节。"""

    name = "serial"
    synchronous = False

    def __init__(self, cfg: Any):
        super().__init__(cfg)
        self.port_name = str(cfg.get("stimulus.trigger.serial.port", "/dev/ttyUSB0"))
        self.baud = int(cfg.get("stimulus.trigger.serial.baud", 115200))
        self.binary = bool(cfg.get("stimulus.trigger.serial.binary", False))
        self.terminating = str(cfg.get("stimulus.trigger.serial.terminating", "\n"))
        self.port = None

    def open(self) -> "SerialTrigger":
        try:
            import serial
        except ImportError as exc:
            raise RuntimeError("串口后端需要 pyserial：pip install pyserial") from exc
        self.port = serial.Serial(self.port_name, self.baud, timeout=0)
        return self

    def send(self, code, *, name="", label=None, trial=-1, block=-1, phase="", frame=-1, mode="after_flip", t_flip=None):
        if self.port is None:
            raise RuntimeError("串口未打开，请先调用 open()")
        payload = bytes([int(code) & 0xFF]) if self.binary else f"{int(code)}{self.terminating}".encode()
        started = time.perf_counter()
        self.port.write(payload)
        self.port.flush()
        finished = time.perf_counter()
        latency = (finished - t_flip) * 1000.0 if t_flip is not None else (finished - started) * 1000.0
        return self._record(
            TriggerEvent(
                index=len(self.events),
                code=int(code),
                name=name,
                label=label,
                trial=trial,
                block=block,
                phase=phase,
                frame=frame,
                mode="after_flip",
                t_send=finished,
                latency_ms=latency,
            )
        )

    def close(self) -> None:
        if self.port is not None:
            self.port.close()
            self.port = None


BACKENDS = {
    "mock": MockTrigger,
    "parallel": ParallelTrigger,
    "serial": SerialTrigger,
}


def build_trigger(cfg: Any, backend: str | None = None) -> BaseTrigger:
    name = str(backend or cfg.get("stimulus.trigger.backend", "mock")).lower()
    if name not in BACKENDS:
        raise ParadigmError(f"未知 trigger 后端: {name}，可选: {', '.join(BACKENDS)}")
    return BACKENDS[name](cfg)
