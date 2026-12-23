"""实时数据源：可配置回放源（无硬件可用）与 LSL 采集源（真实设备接入点）。

统一接口：
- `read_until(sample)`：把数据推进到指定绝对样点（内部用环形缓冲）；
- `window(start, n)`：取出解算窗口；
- `cues`：刺激起始事件序列（回放源可用于自测，LSL 源待接标记流）。

回放源支持按真实时间节奏推进（`pace=True`），用于模拟“在线”采集；
`pace=False` 时全速跑完，用于快速统计准确率与算力压测。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Iterator, Protocol

import numpy as np

from ..data.base import RawRecording
from .buffer import RingBuffer


@dataclass(frozen=True)
class Cue:
    onset_sample: int
    label: int


class Source(Protocol):
    srate: float

    def read_until(self, sample: int) -> bool:
        ...

    def window(self, start: int, n_samples: int) -> np.ndarray | None:
        ...

    def cues(self) -> Iterator[Cue]:
        ...


class ReplaySource:
    """把一段离线记录当作在线流回放。

    参数
    ----
    step_seconds   : 每次“采集”推进的块长（模拟设备送数节奏）
    buffer_seconds : 环形缓冲容量，需大于解码窗口
    pace           : 是否按真实时间节奏 sleep（模拟实时采集）
    speed          : 回放倍速（1.0 = 实时；pace=False 时忽略）
    """

    def __init__(
        self,
        recording: RawRecording,
        step_seconds: float = 0.1,
        buffer_seconds: float = 30.0,
        on_chunk: Callable[[np.ndarray, int], None] | None = None,
        pace: bool = False,
        speed: float = 1.0,
        clock: Callable[[], float] = time.perf_counter,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if step_seconds <= 0:
            raise ValueError("step_seconds 必须为正")
        if buffer_seconds <= 0:
            raise ValueError("buffer_seconds 必须为正")
        if speed <= 0:
            raise ValueError("speed 必须为正")
        self.recording = recording
        self.srate = recording.srate
        self.step = max(1, int(round(step_seconds * self.srate)))
        self.cursor = 0
        self.on_chunk = on_chunk
        self.pace = bool(pace)
        self.speed = float(speed)
        self.buffer = RingBuffer(recording.n_channels, int(buffer_seconds * self.srate))
        self._clock = clock
        self._sleep = sleep
        self._started_at: float | None = None

    def cues(self) -> Iterator[Cue]:
        for onset, label in zip(self.recording.events, self.recording.labels):
            yield Cue(int(onset), int(label))

    def read_until(self, sample: int) -> bool:
        target = min(int(sample), self.recording.n_samples)
        while self.cursor < target:
            n = min(self.step, self.recording.n_samples - self.cursor)
            chunk = self.recording.data[:, self.cursor : self.cursor + n]
            self.buffer.push(chunk)
            if self.on_chunk is not None:
                self.on_chunk(chunk, self.cursor)
            self.cursor += n
            if self.pace:
                self._wait_until_due()
        return self.cursor >= target

    def _wait_until_due(self) -> None:
        """按已推进的数据时长等待，使 wall clock 与数据时间轴一致。"""
        if self._started_at is None:
            self._started_at = self._clock()
        due = self._started_at + (self.cursor / self.srate) / self.speed
        delay = due - self._clock()
        if delay > 0:
            self._sleep(delay)

    def window(self, start: int, n_samples: int) -> np.ndarray | None:
        return self.buffer.get(int(start), int(start) + int(n_samples))

    def reset(self) -> None:
        self.cursor = 0
        self._started_at = None
        self.buffer = RingBuffer(self.recording.n_channels, self.buffer.capacity)


class LSLSource:
    """Lab Streaming Layer 采集源（待硬件联调，接口已固定）。

    TODO(待定 D4)：
    - 确认 EEG 流名称/通道顺序/单位（µV 还是 V）；
    - 接入 marker 流，把刺激 onset 映射为绝对样点并产出 `Cue`；
    - 断流重连与时间戳漂移校正。
    """

    def __init__(
        self,
        stream_name: str = "SSVEP-EEG",
        marker_name: str = "SSVEP-Markers",
        buffer_seconds: float = 30.0,
        timeout: float = 5.0,
    ):
        try:
            import pylsl
        except ImportError as exc:  # pragma: no cover - 依赖硬件环境
            raise ImportError("LSL 采集需要可选依赖 pylsl：pip install -e '.[lsl]'") from exc

        self._pylsl = pylsl
        self.timeout = timeout
        streams = pylsl.resolve_byprop("name", stream_name, timeout=timeout)
        if not streams:
            raise RuntimeError(f"未找到 LSL 流: {stream_name}")
        self.inlet = pylsl.StreamInlet(streams[0], max_buflen=int(buffer_seconds))
        info = self.inlet.info()
        self.srate = float(info.nominal_srate())
        self.n_channels = int(info.channel_count())
        self.buffer = RingBuffer(self.n_channels, int(buffer_seconds * self.srate))
        self.cursor = 0
        self._marker_name = marker_name

    def cues(self) -> Iterator[Cue]:
        raise NotImplementedError("待接入 marker 流后实现（见 TODO D4）")

    def read_until(self, sample: int) -> bool:
        while self.cursor < sample:
            chunk, _ = self.inlet.pull_chunk(timeout=self.timeout, max_samples=256)
            if not chunk:
                return False
            arr = np.asarray(chunk, dtype=np.float64).T
            self.buffer.push(arr)
            self.cursor += arr.shape[1]
        return True

    def window(self, start: int, n_samples: int) -> np.ndarray | None:
        return self.buffer.get(int(start), int(start) + int(n_samples))
