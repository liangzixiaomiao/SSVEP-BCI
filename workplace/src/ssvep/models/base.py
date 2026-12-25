"""解码器统一接口。

约定：
- 输入 X: (n_trials, n_channels, n_times)，已完成预处理；
- `scores()` 输出 (n_trials, n_classes) 的判别分数，越大越可信；
- 免训练基线（CCA/FBCCA）`requires_fit=False`，其余在评估/上线前必须 `fit`。
"""

from __future__ import annotations

from typing import Any

import numpy as np

from ..data.base import StimulusSet


class BaseDecoder:
    name = "base"
    requires_fit = False
    # True 表示判决依赖刺激相位（模板锁定 onset），在线只应使用 onset 对齐窗口
    phase_sensitive = False

    def __init__(self, stimuli: StimulusSet, srate: float, **params: Any):
        self.stimuli = stimuli
        self.srate = float(srate)
        self.params = dict(params)

    def fit(self, X: np.ndarray, y: np.ndarray) -> "BaseDecoder":
        return self

    def scores(self, X: np.ndarray) -> np.ndarray:
        raise NotImplementedError

    def probabilities(self, scores: np.ndarray) -> np.ndarray:
        """把任意判别分数转成类别概率式的置信度（非负、行和 1）。"""
        clipped = np.clip(scores, 0.0, None)
        total = clipped.sum(axis=1, keepdims=True)
        uniform = np.full_like(clipped, 1.0 / clipped.shape[1])
        return np.divide(clipped, total, out=uniform, where=total > 1e-12)

    def predict_from_scores(self, scores: np.ndarray) -> np.ndarray:
        return scores.argmax(axis=1)

    def predict(self, X: np.ndarray) -> np.ndarray:
        return self.predict_from_scores(self.scores(X))

    def confidence(self, X: np.ndarray) -> np.ndarray:
        return self.probabilities(self.scores(X))
