"""交叉验证评估器：解耦“如何切分”和“如何打分”。

训练口径（`training_scope`）只对需要 `fit()` 的模型生效：

- ``per_subject``（默认）：折内按被试分别训练、分别预测。被测被试只用自己的训练折试次，
  不会把其他被试的试次喂进同一个模型，符合 SSVEP 空间模式被试相关的物理事实；
- ``pooled``：折内把所有训练试次合并训练一个模型。跨被试切分（subject/loso）只能这样做，
  因为测试被试在训练集中完全缺席；也可用于对照“池化训练”的代价。

两种口径都不改变划分本身：训练集与测试集始终由 `make_folds` 保证分组不相交。
"""

from __future__ import annotations

from typing import Any, Callable

import numpy as np

from ..models.base import BaseDecoder
from ..preprocess.epoching import EpochSet
from .metrics import accuracy, confusion_matrix, itr_bits_per_minute, per_class_accuracy
from .split import calibration_indices, make_folds

TRAINING_SCOPES = ("per_subject", "pooled")


def _fit_indices(
    train_idx: np.ndarray,
    y: np.ndarray,
    calibration: dict[str, Any] | None,
) -> np.ndarray:
    """需要训练的模型实际用于 fit 的试次下标（校准集只从训练折内抽取）。"""
    n_per_class = (calibration or {}).get("n_per_class")
    if not n_per_class:
        return train_idx
    return calibration_indices(train_idx, y, int(n_per_class), int((calibration or {}).get("seed", 42)))


def _subject_stats(
    y_true: np.ndarray, y_pred: np.ndarray, subjects: np.ndarray, n_classes: int, seconds: float
) -> dict[str, Any]:
    """被试级准确率分布：池化均值会掩盖 SSVEP 典型的低响应者。"""
    per_subject: dict[str, float] = {}
    per_subject_itr: dict[str, float] = {}
    for subject in sorted({str(s) for s in subjects}):
        mask = np.asarray([str(s) == subject for s in subjects])
        acc = accuracy(y_true[mask], y_pred[mask])
        per_subject[subject] = round(acc, 4)
        per_subject_itr[subject] = round(itr_bits_per_minute(acc, n_classes, seconds), 2)
    values = np.asarray(list(per_subject.values()), dtype=float)
    return {
        "per_subject_accuracy": per_subject,
        "per_subject_itr_bpm": per_subject_itr,
        "subject_accuracy_mean": round(float(values.mean()), 4),
        "subject_accuracy_std": round(float(values.std(ddof=0)), 4),
        "subject_accuracy_min": round(float(values.min()), 4),
        "subject_accuracy_max": round(float(values.max()), 4),
    }


def cross_validate(
    epochs: EpochSet,
    decoder_factory: Callable[[], BaseDecoder],
    model_name: str,
    n_folds: int = 4,
    trial_seconds: float | None = None,
    verbose: bool = True,
    split_strategy: str = "block",
    groups: np.ndarray | None = None,
    calibration: dict[str, Any] | None = None,
    subject_labels: np.ndarray | None = None,
    training_scope: str = "per_subject",
) -> dict[str, Any]:
    """按 `split_strategy` 切分并评估。

    - `groups`：切分用的分组标签；block 策略传 block（多被试时用
      `compose_block_groups` 组合 subject+block），subject/loso 传被试标签。
    - `subject_labels`：逐试次被试标签，用于按被试训练与报告被试级分布。
    - `training_scope`：`per_subject`（默认）或 `pooled`，仅影响需要训练的模型。
    - `calibration`：小样本约定 `{"n_per_class": 5, "seed": 42}`，
      仅对需要训练的模型生效，从训练折内按类抽样作为校准集，测试折始终不参与校准。
    """
    scope = (training_scope or "per_subject").lower()
    if scope not in TRAINING_SCOPES:
        raise ValueError(f"未知训练口径: {training_scope}（可用: {TRAINING_SCOPES}）")

    y = epochs.y
    subjects = np.asarray(subject_labels) if subject_labels is not None else None
    if subjects is not None and len(subjects) != len(epochs):
        raise ValueError(f"被试标签数 {len(subjects)} 与试次数 {len(epochs)} 不一致")

    plan = make_folds(len(epochs), split_strategy, n_folds, groups)
    all_true: list[int] = []
    all_pred: list[int] = []
    all_subjects: list[str] = []
    per_fold: list[dict[str, Any]] = []
    used_scopes: set[str] = set()
    calib_cfg = dict(calibration or {})

    for fold_id, fold in enumerate(plan.folds):
        test = fold.test
        pred = np.empty(len(test), dtype=int)
        probe = decoder_factory()
        fold_info: dict[str, Any] = {
            "fold": fold_id,
            "n_train": fold.n_train,
            "n_test": fold.n_test,
            "test_groups": fold.test_groups,
        }

        if not probe.requires_fit:
            pred = probe.predict(epochs.X[test])
            fold_info.update(n_train_used=0, n_models=0, training_scope="none")
            used_scopes.add("none")
        else:
            use_per_subject = (
                scope == "per_subject"
                and subjects is not None
                and set(np.unique(subjects[test])) <= set(np.unique(subjects[fold.train]))
            )
            if use_per_subject:
                used = 0
                for index, subject in enumerate(np.unique(subjects[test])):
                    fold_subject = str(subject)
                    train_subject = fold.train[np.asarray(subjects[fold.train] == subject)]
                    test_mask = np.asarray(subjects[test] == subject)
                    test_subject = test[test_mask]
                    fit_idx = _fit_indices(train_subject, y, calib_cfg)
                    decoder = probe if index == 0 else decoder_factory()
                    decoder.fit(epochs.X[fit_idx], y[fit_idx])
                    pred[test_mask] = decoder.predict(epochs.X[test_subject])
                    used += len(fit_idx)
                    if verbose:
                        print(
                            f"    {fold_subject}: fit={len(fit_idx):3d} "
                            f"predict={len(test_subject):3d}"
                        )
                fold_info.update(
                    n_train_used=int(used),
                    n_models=int(len(np.unique(subjects[test]))),
                    training_scope="per_subject",
                )
                used_scopes.add("per_subject")
            else:
                fit_idx = _fit_indices(fold.train, y, calib_cfg)
                probe.fit(epochs.X[fit_idx], y[fit_idx])
                pred = probe.predict(epochs.X[test])
                fold_info.update(
                    n_train_used=int(len(fit_idx)), n_models=1, training_scope="pooled"
                )
                used_scopes.add("pooled")

        true = y[test]
        all_true.extend(true.tolist())
        all_pred.extend(np.asarray(pred).tolist())
        if subjects is not None:
            all_subjects.extend([str(s) for s in subjects[test]])
        fold_info["accuracy"] = accuracy(true, pred)
        per_fold.append(fold_info)
        if verbose:
            extra = ""
            if probe.requires_fit:
                extra = (
                    f" [{fold_info['training_scope']} models={fold_info['n_models']}"
                    f" used={fold_info['n_train_used']}]"
                )
            print(
                f"  fold {fold_id}: train={fold.n_train:3d} test={fold.n_test:3d} "
                f"acc={fold_info['accuracy']:.3f}{extra}  "
                f"test_groups={fold.test_groups[:3]}{'…' if len(fold.test_groups) > 3 else ''}"
            )

    y_true = np.asarray(all_true)
    y_pred = np.asarray(all_pred)
    n_classes = epochs.n_classes
    matrix = confusion_matrix(y_true, y_pred, n_classes)
    overall = accuracy(y_true, y_pred)
    seconds = trial_seconds if trial_seconds is not None else epochs.window_seconds

    report: dict[str, Any] = {
        "model": model_name,
        "n_trials": int(len(epochs)),
        "n_classes": int(n_classes),
        "n_folds": plan.n_folds,
        "window_seconds": round(epochs.window_seconds, 3),
        "accuracy": round(overall, 4),
        "itr_bpm": round(itr_bits_per_minute(overall, n_classes, seconds), 2),
        "itr_trial_seconds": round(float(seconds), 3),
        "per_class_accuracy": [round(v, 4) for v in per_class_accuracy(matrix)],
        "confusion": matrix.tolist(),
        "split": plan.describe(),
        "folds": per_fold,
        "y_true": y_true.tolist(),
        "y_pred": y_pred.tolist(),
        "training_scope": (
            next(iter(used_scopes)) if len(used_scopes) == 1 else sorted(used_scopes)
        ),
    }
    fold_acc = np.asarray([f["accuracy"] for f in per_fold], dtype=float)
    report["fold_accuracy_mean"] = round(float(fold_acc.mean()), 4)
    report["fold_accuracy_std"] = round(float(fold_acc.std(ddof=0)), 4)
    if groups is not None:
        report["n_groups"] = int(len(np.unique(groups)))
        report["group_kind"] = plan.group_kind
    if calib_cfg.get("n_per_class"):
        report["calibration"] = {
            "n_per_class": int(calib_cfg["n_per_class"]),
            "seed": int(calib_cfg.get("seed", 42)),
        }
    if subjects is not None:
        report["n_subjects"] = int(len(np.unique(subjects)))
        report.update(
            _subject_stats(
                y_true, y_pred, np.asarray(all_subjects), n_classes, seconds
            )
        )
    return report
