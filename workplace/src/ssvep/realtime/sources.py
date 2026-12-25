"""实时数据源：可配置回放源（无硬件可用）与 LSL 采集源（真实设备接入点）。

统一接口：
- `read_until(sample)`：把数据推进到指定绝对样点（内部用环形缓冲）；
- `window(start, n)`：取出解算窗口；
- `cues`：刺激起始事件序列（回放源可用于自测，LSL 源待接标记流）。

回放源支持按真实时间节奏推进（`pace=True`），用于模拟“在线”采集；
`pace=False` 时全速跑完，用于快速统计准确率与算力压测。

LSL 源对接 BHB-EEGsuite：工具配置 `eeg.lsl.stream_name=BHB-EEG`
且 `include_trigger_channel=true`，即 EEG 流的**最后一列是 TRIG 电平**。
解码链路只接受纯 EEG，因此 LSLSource 默认按通道名剥离末尾 TRIG；
若描述里没有通道名，则按团队约定仍剥离最后一列（`strip_trigger=False` 可关闭）。
"""

from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any, Callable, Iterator, Protocol

import numpy as np

from ..data.base import RawRecording
from .buffer import RingBuffer

LSL_EEG_STREAM = "BHB-EEG"
LSL_TRIGGER_LABEL = "TRIG"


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


def _inlet_channel_labels(info: Any) -> list[str] | None:
    """从 LSL 流的 desc XML 里取通道名；缺失或格式异常返回 None。"""
    try:
        desc = info.desc()
        xml = desc.xml()
    except (AttributeError, RuntimeError):
        return None
    if not xml:
        return None
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None
    labels = [el.text.strip() for el in root.iter("label") if el.text and el.text.strip()]
    return labels or None


def should_drop_trigger(
    labels: list[str] | None, n_channels: int, trigger_label: str, strip_trigger: bool
) -> bool:
    """是否剥离末尾 TRIG 通道。

    有通道名时以末位名字为准（避免把真正的 EEG 通道切掉）；没有通道名时按团队约定
    （BHB-EEG 流固定末尾 TRIG）剥离，但至少保留 1 路 EEG。
    """
    if not strip_trigger or n_channels <= 1:
        return False
    if labels is not None and len(labels) == n_channels:
        return labels[-1].strip().upper() == trigger_label.strip().upper()
    return True


class LSLSource:
    """Lab Streaming Layer 采集源（BHB-EEG 流，待硬件联调）。

    对端是 BHB-EEGsuite 的 LSL 输出：`eeg.lsl.stream_name=BHB-EEG`，
    `include_trigger_channel=true` 时末尾多一列 TRIG 电平；本类默认剥离该列，
    只把 EEG 送进解码链路，避免 TRIG 电平被当成一个通道参与 CCA/TRCA。

    TODO(待定 D4)：
    - 接入 marker 流，把刺激 onset 映射为绝对样点并产出 `Cue`；
    - 断流重连与时间戳漂移校正。
    """

    def __init__(
        self,
        stream_name: str = LSL_EEG_STREAM,
        marker_name: str = "SSVEP-Markers",
        buffer_seconds: float = 30.0,
        timeout: float = 5.0,
        trigger_label: str = LSL_TRIGGER_LABEL,
        strip_trigger: bool = True,
        pylsl_module: Any | None = None,
    ):
        if pylsl_module is None:
            try:
                import pylsl as pylsl_module  # type: ignore[no-redef]
            except ImportError as exc:  # pragma: no cover - 依赖硬件环境
                raise ImportError("LSL 采集需要可选依赖 pylsl：pip install -e '.[lsl]'") from exc

        self._pylsl = pylsl_module
        self.stream_name = stream_name
        self.timeout = timeout
        streams = self._pylsl.resolve_byprop("name", stream_name, timeout=timeout)
        if not streams:
            raise RuntimeError(f"未找到 LSL 流: {stream_name}")
        self.inlet = self._pylsl.StreamInlet(streams[0], max_buflen=int(buffer_seconds))
        info = self.inlet.info()
        self.srate = float(info.nominal_srate())
        self.n_channels_raw = int(info.channel_count())
        labels = _inlet_channel_labels(info)
        if labels is not None and len(labels) != self.n_channels_raw:
            labels = None  # 描述与通道数不一致时按“无通道名”处理，避免 ch_names 与数据错位
        self.drop_trigger = should_drop_trigger(
            labels, self.n_channels_raw, trigger_label, strip_trigger
        )
        self.ch_names = labels[:-1] if (labels is not None and self.drop_trigger) else labels
        self.n_channels = self.n_channels_raw - (1 if self.drop_trigger else 0)
        if self.n_channels < 1:
            raise RuntimeError(f"LSL 流 {stream_name} 只有 1 路且被判为 TRIG，没有可用 EEG 通道")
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
            if arr.shape[0] != self.n_channels_raw:
                raise RuntimeError(
                    f"LSL 通道数变化：期望 {self.n_channels_raw}，实际 {arr.shape[0]}；"
                    "请检查设备配置是否被改动"
                )
            if self.drop_trigger:
                arr = arr[:-1]
            self.buffer.push(arr)
            self.cursor += arr.shape[1]
        return True

    def window(self, start: int, n_samples: int) -> np.ndarray | None:
        return self.buffer.get(int(start), int(start) + int(n_samples))
