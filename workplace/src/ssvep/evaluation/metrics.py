"""评估指标：准确率、混淆矩阵、信息传输率（ITR）。"""

from __future__ import annotations

import numpy as np


def accuracy(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.mean(np.asarray(y_true) == np.asarray(y_pred))) if len(y_true) else 0.0


def confusion_matrix(y_true: np.ndarray, y_pred: np.ndarray, n_classes: int) -> np.ndarray:
    matrix = np.zeros((n_classes, n_classes), dtype=int)
    for t, p in zip(np.asarray(y_true, dtype=int), np.asarray(y_pred, dtype=int)):
        if 0 <= t < n_classes and 0 <= p < n_classes:
            matrix[t, p] += 1
    return matrix


def per_class_accuracy(matrix: np.ndarray) -> list[float]:
    result = []
    for i, row in enumerate(matrix):
        total = row.sum()
        result.append(float(matrix[i, i] / total) if total else 0.0)
    return result


def itr_bits_per_minute(acc: float, n_classes: int, trial_seconds: float) -> float:
    """Wolpaw ITR：bits/min = bits/selection * 60 / 选择耗时。"""
    if n_classes < 2 or trial_seconds <= 0 or acc <= 0.0:
        return 0.0
    if acc >= 1.0:
        bits = float(np.log2(n_classes))
    else:
        p = min(max(float(acc), 1e-6), 1.0 - 1e-6)
        bits = np.log2(n_classes) + p * np.log2(p) + (1 - p) * np.log2((1 - p) / (n_classes - 1))
    return float(max(bits, 0.0) * 60.0 / trial_seconds)
