"""离线评估层：切分、指标与报告。"""

from .evaluator import cross_validate
from .metrics import accuracy, confusion_matrix, itr_bits_per_minute, per_class_accuracy
from .split import block_folds

__all__ = [
    "cross_validate",
    "accuracy",
    "confusion_matrix",
    "itr_bits_per_minute",
    "per_class_accuracy",
    "block_folds",
]
