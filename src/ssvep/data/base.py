"""数据接入的数据契约。

所有数据集适配器只需把任意原始格式转换为 `RawRecording`，下游不感知文件格式。
连续信号统一约定：`data` 形状为 (n_channels, n_samples)，单位 µV，按通道维度的原始顺序。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import numpy as np


@dataclass
class StimulusSet:
    """刺激集合：类别下标与频率/相位一一对应。"""

    freqs: np.ndarray          # (n_classes,) Hz
    phases: np.ndarray         # (n_classes,) rad，参考信号用
    labels: list[str]          # 类别名称，如 ["8Hz", "10Hz", ...]

    def __post_init__(self) -> None:
        self.freqs = np.asarray(self.freqs, dtype=float)
        self.phases = np.asarray(self.phases, dtype=float)
        if self.freqs.shape != self.phases.shape:
            raise ValueError("freqs 与 phases 长度必须一致")
        if not self.labels:
            self.labels = [f"{f:g}Hz" for f in self.freqs]

    @property
    def n_classes(self) -> int:
        return len(self.freqs)

    def subset(self, indices: np.ndarray | list[int]) -> "StimulusSet":
        return StimulusSet(
            freqs=self.freqs[indices],
            phases=self.phases[indices],
            labels=[self.labels[i] for i in indices],
        )


@dataclass
class RawRecording:
    """一段连续记录 + 事件标记，预处理与实时模块的统一输入。"""

    data: np.ndarray                 # (n_channels, n_samples)，µV
    srate: float
    ch_names: list[str]
    events: np.ndarray               # (n_events,) 刺激起始样点下标
    labels: np.ndarray               # (n_events,) 类别下标
    stimuli: StimulusSet
    meta: dict[str, Any] = field(default_factory=dict)
    # 逐事件附加信息（如 block 编号、原始 trigger 码），长度必须等于 len(events)；
    # 分段时会随试次一起被裁剪，用于后续按 block/subject 划分，避免试次错位。
    trial_meta: dict[str, np.ndarray] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.data = np.asarray(self.data, dtype=np.float64)
        self.events = np.asarray(self.events, dtype=int)
        self.labels = np.asarray(self.labels, dtype=int)
        if self.data.ndim != 2:
            raise ValueError(f"data 需为 (n_channels, n_samples)，实际 {self.data.shape}")
        if len(self.ch_names) != self.data.shape[0]:
            raise ValueError("ch_names 与通道数不一致")
        if len(self.events) != len(self.labels):
            raise ValueError("events 与 labels 数量不一致")
        for key, value in self.trial_meta.items():
            value = np.asarray(value)
            if len(value) != len(self.events):
                raise ValueError(f"trial_meta[{key}] 长度 {len(value)} 与事件数 {len(self.events)} 不一致")
            self.trial_meta[key] = value
        self.srate = float(self.srate)

    @property
    def n_channels(self) -> int:
        return self.data.shape[0]

    @property
    def n_samples(self) -> int:
        return self.data.shape[1]

    @property
    def duration(self) -> float:
        return self.n_samples / self.srate


class DatasetAdapter(Protocol):
    """数据集适配器协议：一种数据格式 = 一个实现。

    - 单记录数据集实现 `load()` 即可；
    - 多被试/多会话数据集（如公开 Benchmark）额外实现 `load_many()`，
      返回 `list[RawRecording]`，注册表据此自动选择，下游无需分支。
    """

    name: str

    def load(self, root: str | Path | None = None, **params: Any) -> RawRecording:
        ...
