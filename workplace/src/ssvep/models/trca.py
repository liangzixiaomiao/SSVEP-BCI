"""TRCA 基线：为每个刺激频率学习空间滤波器与平均模板（需训练）。

参考 Nakanishi et al. 2018 的 ensemble TRCA 思路，做最小实现：
1. 每类试次估计空间协方差，取最大特征向量作为空间滤波器；
2. 用滤波器投影后的类内平均波形作为模板；
3. 测试时按与各模板的皮尔逊相关打分。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from ..data.base import StimulusSet
from .base import BaseDecoder


class TRCADecoder(BaseDecoder):
    name = "trca"
    requires_fit = True
    phase_sensitive = True  # 模板与刺激相位锁定，滑窗会使相位错位

    def __init__(self, stimuli: StimulusSet, srate: float, **params: Any):
        super().__init__(stimuli, srate, **params)
        # 协方差收缩系数：cov = (1-reg)*cov + reg*trace(cov)/n_ch*I。
        # 0 表示不收缩（试次足够时的默认）；小样本/自采建议 0.01–0.1，抑制协方差估计噪声。
        self.reg = float(params.get("reg", 0.0))
        self.classes_: np.ndarray | None = None
        self.filters_: np.ndarray | None = None      # (n_classes, n_channels)
        self.templates_: np.ndarray | None = None    # (n_classes, n_times)

    def fit(self, X: np.ndarray, y: np.ndarray) -> "TRCADecoder":
        classes = np.unique(y)
        if len(classes) < 2:
            raise ValueError("TRCA 至少需要 2 个类别")
        n_channels = X.shape[1]
        filters = np.zeros((len(classes), n_channels))
        templates = np.zeros((len(classes), X.shape[-1]))

        for i, label in enumerate(classes):
            trials = X[y == label]
            if len(trials) == 0:
                raise ValueError(f"类别 {label} 没有训练试次")
            cov = np.zeros((n_channels, n_channels))
            for trial in trials:
                cov += trial @ trial.T
            if self.reg > 0.0:
                cov = (1.0 - self.reg) * cov + self.reg * np.trace(cov) / n_channels * np.eye(n_channels)
            eigvals, eigvecs = np.linalg.eigh(cov)
            w = eigvecs[:, int(np.argmax(eigvals))]
            if w[int(np.argmax(np.abs(w)))] < 0:  # 固定符号，保证可复现
                w = -w
            w /= np.linalg.norm(w) + 1e-12
            filters[i] = w
            templates[i] = np.einsum("nct,c->nt", trials, w).mean(axis=0)

        self.classes_ = classes
        self.filters_ = filters
        self.templates_ = templates
        return self

    def scores(self, X: np.ndarray) -> np.ndarray:
        if self.classes_ is None or self.filters_ is None or self.templates_ is None:
            raise RuntimeError("TRCA 需要先 fit()")
        out = np.zeros((len(X), len(self.classes_)))
        for i, template in enumerate(self.templates_):
            projected = np.einsum("nct,c->nt", X, self.filters_[i])  # (n_trials, n_times)
            p = projected - projected.mean(axis=1, keepdims=True)
            t = template - template.mean()
            denom = np.linalg.norm(p, axis=1) * np.linalg.norm(t) + 1e-12
            out[:, i] = (p @ t) / denom
        return out

    def predict_from_scores(self, scores: np.ndarray) -> np.ndarray:
        if self.classes_ is None:
            raise RuntimeError("TRCA 需要先 fit()")
        return self.classes_[scores.argmax(axis=1)]

    def save(self, path: str | Path) -> Path:
        """保存空间滤波器与模板（推理只需这两项 + 类别映射）。"""
        if self.filters_ is None or self.templates_ is None:
            raise RuntimeError("TRCA 需要先 fit() 才能保存")
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez(
            path,
            model=self.name,
            classes=self.classes_,
            filters=self.filters_,
            templates=self.templates_,
            freqs=self.stimuli.freqs,
            phases=self.stimuli.phases,
            labels=np.asarray(self.stimuli.labels, dtype=object),
            srate=self.srate,
            reg=self.reg,
        )
        return path

    @classmethod
    def load(cls, path: str | Path, stimuli: StimulusSet | None = None) -> "TRCADecoder":
        payload = np.load(Path(path), allow_pickle=True)
        if stimuli is None:
            stimuli = StimulusSet(
                freqs=payload["freqs"], phases=payload["phases"],
                labels=[str(v) for v in payload["labels"]],
            )
        decoder = cls(stimuli, float(payload["srate"]), reg=float(payload["reg"]))
        decoder.classes_ = payload["classes"]
        decoder.filters_ = payload["filters"]
        decoder.templates_ = payload["templates"]
        return decoder
