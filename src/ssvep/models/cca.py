"""CCA / FBCCA 基线。

CCA：把多通道试次与候选频率的正余弦参考做典型相关，取最大相关系数作为分数。
FBCCA：对试次做多子带滤波，按子带权重加权各次谐波的相关系数平方，是 SSVEP 的强基线。
"""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy.linalg import eigvalsh

from ..data.base import StimulusSet
from ..preprocess.filters import bandpass_filter
from .base import BaseDecoder


def reference_signals(
    freqs: np.ndarray,
    phases: np.ndarray,
    srate: float,
    n_times: int,
    n_harmonics: int = 5,
) -> list[np.ndarray]:
    """为每个候选频率生成 [sin, cos] 谐波参考，形状 (2*h, n_times)。"""
    t = np.arange(n_times) / srate
    refs: list[np.ndarray] = []
    for freq, phase in zip(freqs, phases):
        rows = []
        for h in range(1, int(n_harmonics) + 1):
            if freq * h >= srate / 2.0:
                break
            angle = 2.0 * np.pi * freq * h * t + h * phase
            rows.append(np.sin(angle))
            rows.append(np.cos(angle))
        refs.append(np.asarray(rows) if rows else np.zeros((1, n_times)))
    return refs


def cca_correlation(x: np.ndarray, y: np.ndarray, reg: float = 1e-6) -> float:
    """两组多通道信号的最大典型相关系数，x:(n_x,n), y:(n_y,n)。"""
    x = x - x.mean(axis=1, keepdims=True)
    y = y - y.mean(axis=1, keepdims=True)
    n = x.shape[1]
    cxx = x @ x.T / n
    cyy = y @ y.T / n
    cxy = x @ y.T / n

    cxx += reg * np.trace(cxx) / max(x.shape[0], 1) * np.eye(x.shape[0])
    cyy += reg * np.trace(cyy) / max(y.shape[0], 1) * np.eye(y.shape[0])

    # 解广义特征值问题 (Cxy Cyy^-1 Cyx) v = λ Cxx v，λ 的平方根即典型相关系数
    a = cxy @ np.linalg.solve(cyy, cxy.T)
    eigvals = eigvalsh(a, cxx)
    return float(np.sqrt(max(eigvals[-1], 0.0)))


class CCADecoder(BaseDecoder):
    name = "cca"
    requires_fit = False

    def __init__(self, stimuli: StimulusSet, srate: float, **params: Any):
        super().__init__(stimuli, srate, **params)
        self.n_harmonics = int(params.get("n_harmonics", 5))
        self.reg = float(params.get("reg", 1e-6))
        self._cache: dict[int, list[np.ndarray]] = {}

    def _refs(self, n_times: int) -> list[np.ndarray]:
        if n_times not in self._cache:
            self._cache[n_times] = reference_signals(
                self.stimuli.freqs, self.stimuli.phases, self.srate, n_times, self.n_harmonics
            )
        return self._cache[n_times]

    def scores(self, X: np.ndarray) -> np.ndarray:
        refs = self._refs(X.shape[-1])
        out = np.zeros((len(X), len(refs)))
        for i, trial in enumerate(X):
            for c, ref in enumerate(refs):
                out[i, c] = cca_correlation(trial, ref, self.reg)
        return out


class FBCCADecoder(BaseDecoder):
    name = "fbcca"
    requires_fit = False

    def __init__(self, stimuli: StimulusSet, srate: float, **params: Any):
        super().__init__(stimuli, srate, **params)
        self.n_harmonics = int(params.get("n_harmonics", 5))
        self.n_bands = int(params.get("n_bands", 5))
        self.low_start = float(params.get("low_start", 6.0))
        self.band_width = float(params.get("band_width", 8.0))
        self.high = float(params.get("high", 90.0))
        self.weight_a = float(params.get("weight_a", 1.25))
        self.weight_b = float(params.get("weight_b", 0.25))
        self.reg = float(params.get("reg", 1e-6))

        self.bands: list[tuple[float, float]] = []
        for k in range(self.n_bands):
            low = self.low_start + k * self.band_width
            high = min(self.high, 0.45 * self.srate)
            if low >= high:
                break
            self.bands.append((low, high))
        if not self.bands:
            raise ValueError("FBCCA 子带为空，请检查 low_start/band_width/high 配置")

        self._refs: dict[int, list[np.ndarray]] = {}
        self._band_cache: dict[tuple[int, tuple[float, float]], list[np.ndarray]] = {}

    def _references(self, n_times: int) -> list[np.ndarray]:
        if n_times not in self._refs:
            self._refs[n_times] = reference_signals(
                self.stimuli.freqs, self.stimuli.phases, self.srate, n_times, self.n_harmonics
            )
        return self._refs[n_times]

    def _filtered_references(self, n_times: int, band: tuple[float, float]) -> list[np.ndarray]:
        """子带参考信号：与试次使用同一带通，避免引入带外谐波。"""
        key = (n_times, band)
        if key not in self._band_cache:
            low, high = band
            self._band_cache[key] = [
                bandpass_filter(ref, self.srate, low, high) for ref in self._references(n_times)
            ]
        return self._band_cache[key]

    def scores(self, X: np.ndarray) -> np.ndarray:
        refs = self._references(X.shape[-1])
        weights = [k ** (-self.weight_a) + self.weight_b for k in range(1, len(self.bands) + 1)]
        total = np.zeros((len(X), len(refs)))
        for weight, band in zip(weights, self.bands):
            filtered = bandpass_filter(X, self.srate, band[0], band[1])
            band_refs = self._filtered_references(X.shape[-1], band)
            for i, trial in enumerate(filtered):
                for c, ref in enumerate(band_refs):
                    rho = cca_correlation(trial, ref, self.reg)
                    total[i, c] += weight * rho**2
        return total
