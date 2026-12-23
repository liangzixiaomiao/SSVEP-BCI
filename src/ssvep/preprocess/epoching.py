"""试次分段：连续信号 + 事件 -> 固定长度 epoch。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..data.base import StimulusSet


@dataclass
class EpochSet:
    """离线/在线共用的试次集合。X: (n_trials, n_channels, n_times)。"""

    X: np.ndarray
    y: np.ndarray
    srate: float
    stimuli: StimulusSet
    ch_names: list[str]
    meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.X = np.asarray(self.X, dtype=np.float64)
        self.y = np.asarray(self.y, dtype=int)
        if self.X.ndim != 3:
            raise ValueError(f"X 需为 (n_trials, n_channels, n_times)，实际 {self.X.shape}")
        if len(self.X) != len(self.y):
            raise ValueError("X 与 y 数量不一致")

    def __len__(self) -> int:
        return len(self.X)

    @property
    def n_classes(self) -> int:
        return self.stimuli.n_classes

    @property
    def window_seconds(self) -> float:
        return self.X.shape[-1] / self.srate

    def subset(self, indices: np.ndarray) -> "EpochSet":
        return EpochSet(
            X=self.X[indices],
            y=self.y[indices],
            srate=self.srate,
            stimuli=self.stimuli,
            ch_names=self.ch_names,
            meta=dict(self.meta),
        )


def extract_epochs(
    data: np.ndarray,
    events: np.ndarray,
    labels: np.ndarray,
    srate: float,
    stimuli: StimulusSet,
    ch_names: list[str],
    tmin: float,
    tmax: float,
    meta: dict[str, Any] | None = None,
    trial_meta: dict[str, Any] | None = None,
) -> EpochSet:
    """按事件截取 [onset+tmin, onset+tmax)，越界的试次直接丢弃并记录数量。

    `trial_meta` 是逐事件信息（block、原始 trigger 等），与试次同步裁剪后写入
    `EpochSet.meta`，保证划分/追溯时不会错位。
    """
    start_offset = int(round(tmin * srate))
    n_times = int(round((tmax - tmin) * srate))
    if n_times <= 0:
        raise ValueError("tmax 必须大于 tmin")

    epochs, targets, dropped, kept = [], [], 0, []
    for i, (onset, label) in enumerate(zip(events, labels)):
        start = int(onset) + start_offset
        stop = start + n_times
        if start < 0 or stop > data.shape[1]:
            dropped += 1
            continue
        epochs.append(data[:, start:stop])
        targets.append(int(label))
        kept.append(i)

    if not epochs:
        raise ValueError("没有任何试次可用，请检查事件戳与截取窗口设置")

    meta = dict(meta or {})
    for key, value in (trial_meta or {}).items():
        arr = np.asarray(value)
        if len(arr) == len(events):
            meta[key] = arr[np.asarray(kept, dtype=int)]
    meta["dropped_trials"] = dropped
    return EpochSet(
        X=np.stack(epochs),
        y=np.asarray(targets),
        srate=srate,
        stimuli=stimuli,
        ch_names=list(ch_names),
        meta=meta,
    )


def concat_epoch_sets(sets: list[EpochSet]) -> EpochSet:
    """合并多个被试/会话的 epoch；逐试次 meta（subject/block/trigger）按顺序拼接。"""
    sets = [s for s in sets if len(s)]
    if not sets:
        raise ValueError("没有可合并的 epoch")
    first = sets[0]
    for other in sets[1:]:
        if other.srate != first.srate:
            raise ValueError(f"采样率不一致: {first.srate} vs {other.srate}")
        if other.X.shape[1:] != first.X.shape[1:]:
            raise ValueError(f"通道/窗口形状不一致: {first.X.shape[1:]} vs {other.X.shape[1:]}")
        if list(other.ch_names) != list(first.ch_names):
            raise ValueError("通道顺序不一致，不能直接合并")
        if not np.allclose(other.stimuli.freqs, first.stimuli.freqs):
            raise ValueError("刺激频率不一致，不能直接合并")
        if not np.allclose(other.stimuli.phases, first.stimuli.phases):
            raise ValueError(
                "刺激相位不一致，不能直接合并（TRCA 模板依赖 onset 相位）；"
                "请按被试/会话分别评估，或在 adapter 中统一相位口径"
            )

    meta: dict[str, Any] = {}
    keys = set().union(*(s.meta.keys() for s in sets))
    for key in sorted(keys):
        values = [s.meta.get(key) for s in sets]
        lengths = [len(s) for s in sets]
        if all(isinstance(v, np.ndarray) and len(v) == n for v, n in zip(values, lengths)):
            meta[key] = np.concatenate(values)
        elif all(v == values[0] for v in values[1:]):
            meta[key] = values[0]
        else:
            meta[key] = values  # 各记录取值不同，保留列表，避免读出误导性的“统一值”
    meta["n_recordings"] = len(sets)
    meta["dropped_trials"] = int(sum(int(s.meta.get("dropped_trials", 0)) for s in sets))

    return EpochSet(
        X=np.concatenate([s.X for s in sets], axis=0),
        y=np.concatenate([s.y for s in sets]),
        srate=first.srate,
        stimuli=first.stimuli,
        ch_names=list(first.ch_names),
        meta=meta,
    )
