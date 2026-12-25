"""预处理流水线：陷波 -> 带通 -> 分段 -> 去趋势 -> 归一化。

离线与在线必须共用本模块，避免训练/推理分布不一致。
"""

from __future__ import annotations

from typing import Any, Iterable

import numpy as np
from scipy.signal import detrend

from ..data.base import RawRecording
from .epoching import EpochSet, concat_epoch_sets, extract_epochs
from .filters import bandpass_filter, notch_filter


def filter_continuous(data: np.ndarray, srate: float, cfg: Any) -> np.ndarray:
    """连续信号滤波（离线整段、在线滑动窗口均适用）。"""
    p = cfg.get("preprocess", {}) or {}
    out = notch_filter(data, srate, float(p.get("notch_hz") or 0.0))
    low, high = p.get("bandpass_hz", [6.0, 90.0])
    return bandpass_filter(out, srate, low, high)


def normalize_epochs(X: np.ndarray, detrend_data: bool, zscore: bool) -> np.ndarray:
    """逐试次处理；时间轴为最后一维。"""
    out = X.astype(np.float64, copy=True)
    if detrend_data:
        out = detrend(out, axis=-1, type="linear")
    if zscore:
        mean = out.mean(axis=-1, keepdims=True)
        std = out.std(axis=-1, keepdims=True)
        out = (out - mean) / (std + 1e-12)
    return out


def preprocess_recording(recording: RawRecording, cfg: Any) -> EpochSet:
    """离线主入口：连续记录 -> 干净试次。"""
    p = cfg.get("preprocess", {}) or {}
    data = filter_continuous(recording.data, recording.srate, cfg)
    epochs = extract_epochs(
        data=data,
        events=recording.events,
        labels=recording.labels,
        srate=recording.srate,
        stimuli=recording.stimuli,
        ch_names=recording.ch_names,
        tmin=float(p.get("tmin", 0.14)),
        tmax=float(p.get("tmax", 2.14)),
        meta=recording.meta,
        trial_meta=recording.trial_meta,
    )
    epochs.X = normalize_epochs(
        epochs.X, bool(p.get("detrend", True)), bool(p.get("normalize", True))
    )
    return epochs


def preprocess_recordings(recordings: Iterable[RawRecording], cfg: Any) -> EpochSet:
    """多被试离线入口：逐被试预处理后合并，`meta["subject"]` 为逐试次被试标签。

    逐被试处理（而不是拼成一条超长记录）保证滤波边界不跨被试，
    也让 `evaluation.split` 能直接按 subject 做不相交划分；
    传入迭代器时原始连续信号在处理完即释放，避免 35 名被试同时驻留内存。
    """
    sets: list[EpochSet] = []
    for i, recording in enumerate(recordings):
        epochs = preprocess_recording(recording, cfg)
        subject = str(recording.meta.get("subject") or f"rec{i:02d}")
        epochs.meta["subject"] = np.full(len(epochs), subject, dtype=object)
        sets.append(epochs)
    return concat_epoch_sets(sets)


def preprocess_window(window: np.ndarray, srate: float, cfg: Any) -> np.ndarray:
    """在线单窗口预处理，返回 (1, n_channels, n_times)。"""
    p = cfg.get("preprocess", {}) or {}
    data = filter_continuous(np.asarray(window, dtype=np.float64), srate, cfg)
    data = normalize_epochs(
        data[None, ...], bool(p.get("detrend", True)), bool(p.get("normalize", True))
    )
    return data
