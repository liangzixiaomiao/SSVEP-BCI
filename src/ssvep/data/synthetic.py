"""合成 SSVEP 数据。

用途：
1. 数据源未定 / 无硬件时跑通全链路与回归测试；
2. 实时链路的可复现压测（已知真值，便于统计端到端延迟与指令正确率）；
3. 多被试划分策略的单元测试（`n_subjects>1`，各被试独立噪声、共享频率/相位）。

合成信号 = 多谐波正弦（带空间权重）+ 1/f 噪声，按目标信噪比缩放。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from .base import RawRecording, StimulusSet

DEFAULTS: dict[str, Any] = {
    "n_classes": 4,
    "n_channels": 8,
    "srate": 250.0,
    "trial_seconds": 2.2,     # 略长于解码窗口，留出视觉潜伏期偏移
    "rest_seconds": 0.8,
    "n_trials_per_class": 40,
    "n_subjects": 1,          # >1 时用于验证 subject / loso 切分
    "snr_db": -12.0,
    "freq_start": 8.0,
    "freq_step": 1.0,
    "seed": 42,
}


def _pink_noise(shape: tuple[int, int], rng: np.random.Generator, srate: float) -> np.ndarray:
    """1/f 噪声，逐通道单位标准差。"""
    white = rng.standard_normal(shape)
    freqs = np.fft.rfftfreq(shape[1], d=1.0 / srate)
    freqs[0] = freqs[1] if len(freqs) > 1 else 1.0
    spectrum = np.fft.rfft(white, axis=1) / np.sqrt(freqs)[None, :]
    noise = np.fft.irfft(spectrum, n=shape[1], axis=1)
    return noise / (noise.std(axis=1, keepdims=True) + 1e-12)


class SyntheticAdapter:
    """内置合成数据适配器，接口与其他数据集适配器完全一致。"""

    name = "synthetic"

    def load(self, root: str | Path | None = None, **params: Any) -> RawRecording:
        for record in self.iter_records(root, **params):
            return record
        raise RuntimeError("合成数据生成失败")  # pragma: no cover

    def iter_records(self, root: str | Path | None = None, **params: Any):
        p = {**DEFAULTS, **{k: v for k, v in params.items() if v is not None}}
        n_classes = int(p["n_classes"])
        freqs = p["freq_start"] + p["freq_step"] * np.arange(n_classes)

        n_subjects = max(1, int(p.get("n_subjects", 1)))
        if n_subjects == 1:  # 保持与单被试时代完全相同的数据生成序列（回归基线不变）
            yield _build(p, seed=int(p["seed"]), freqs=freqs, phases=None, subject="S01")
            return

        # 多被试：共享频率/相位（否则 concat 与 TRCA 模板口径不一致），各自独立噪声
        phases = np.random.default_rng(int(p["seed"])).uniform(0.0, 2.0 * np.pi, n_classes)
        for s in range(n_subjects):
            yield _build(
                p,
                seed=int(p["seed"]) + 997 * (s + 1),
                freqs=freqs,
                phases=phases,
                subject=f"S{s + 1:02d}",
            )


def _build(p: dict[str, Any], seed: int, freqs: np.ndarray, phases: np.ndarray | None, subject: str) -> RawRecording:
    rng = np.random.default_rng(seed)
    srate = float(p["srate"])
    n_classes = int(p["n_classes"])
    n_channels = int(p["n_channels"])

    if phases is None:
        phases = rng.uniform(0.0, 2.0 * np.pi, n_classes)
    labels_all = np.repeat(np.arange(n_classes), int(p["n_trials_per_class"]))
    rng.shuffle(labels_all)

    trial_len = int(round(p["trial_seconds"] * srate))
    rest_len = int(round(p["rest_seconds"] * srate))
    total = int(len(labels_all) * (trial_len + rest_len) + rest_len)

    data = _pink_noise((n_channels, total), rng, srate)
    # 空间权重：枕区（通道中部）响应最强，模拟真实导联分布
    ch_pos = np.linspace(-1.0, 1.0, n_channels)
    spatial = np.exp(-(ch_pos**2) / (2 * 0.55**2))

    events: list[int] = []
    labels: list[int] = []
    cursor = rest_len // 2
    t = np.arange(trial_len) / srate
    for label in labels_all:
        onset = cursor
        src = np.zeros(trial_len)
        for h in range(1, 4):
            if freqs[label] * h < srate / 2:
                src += np.sin(2 * np.pi * freqs[label] * h * t + h * phases[label]) / h
        gain = np.sqrt(10.0 ** (float(p["snr_db"]) / 10.0) / (np.mean(src**2) + 1e-12))
        data[:, onset : onset + trial_len] += gain * np.outer(spatial, src)
        events.append(onset)
        labels.append(int(label))
        cursor += trial_len + rest_len

    return RawRecording(
        data=data,
        srate=srate,
        ch_names=[f"O{i + 1}" for i in range(n_channels)],
        events=np.asarray(events),
        labels=np.asarray(labels),
        stimuli=StimulusSet(freqs=freqs, phases=phases, labels=[f"{f:g}Hz" for f in freqs]),
        meta={
            "subject": subject,
            "session": "synthetic",
            "snr_db": float(p["snr_db"]),
            "source": "synthetic",
        },
    )
