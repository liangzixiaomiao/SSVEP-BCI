"""离线评估：数据切分与防泄漏约定。

三种切分策略（由 `evaluation.split` 配置选择）：

1. ``block``：在同一被试内按**连续时间块**切分，训练/测试之间不共享相邻试次。
   公开 Benchmark 每个 block 有 40 个试次，若给 `groups`（每个试次的 block 编号），
   则整块作为最小切分单位，避免“同一 block 的相邻试次一半训练一半测试”的泄漏。
2. ``subject``：按**被试**切分（k 折），测试被试的全部试次都不参与训练，
   对应“公开数据训练 → 新被试使用”的迁移场景。
3. ``loso``：留一被试（leave-one-subject-out），subject 的特例。

所有策略都带显式泄漏检查（`LeakageError`）：只要训练集与测试集出现同一个
block 或被试，就直接报错而不是静默继续。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np


class LeakageError(RuntimeError):
    """训练集与测试集共享了同一个 block / 被试。"""


@dataclass(frozen=True)
class Fold:
    train: np.ndarray
    test: np.ndarray
    train_groups: list[str]
    test_groups: list[str]

    @property
    def n_train(self) -> int:
        return int(len(self.train))

    @property
    def n_test(self) -> int:
        return int(len(self.test))


@dataclass(frozen=True)
class SplitPlan:
    strategy: str
    group_kind: str
    folds: list[Fold]

    @property
    def n_folds(self) -> int:
        return len(self.folds)

    def describe(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy,
            "group_kind": self.group_kind,
            "n_folds": self.n_folds,
            "n_train": [f.n_train for f in self.folds],
            "n_test": [f.n_test for f in self.folds],
            "test_groups": [f.test_groups for f in self.folds],
        }


def _chunk_bounds(n_items: int, k: int) -> list[tuple[int, int]]:
    edges = np.linspace(0, n_items, min(k, n_items) + 1).astype(int)
    return [(int(edges[i]), int(edges[i + 1])) for i in range(len(edges) - 1) if edges[i + 1] > edges[i]]


def _ordered_unique(values: np.ndarray) -> list:
    seen: dict = {}
    for value in values:
        seen.setdefault(value, None)
    return list(seen.keys())


def block_folds(
    n_trials: int, n_folds: int, groups: np.ndarray | None = None
) -> list[tuple[np.ndarray, np.ndarray]]:
    """按时间顺序分块切分，避免相邻试次泄漏。

    `groups` 给定时以**整组**为最小切分单位（如每个试次所属的 block/run），
    返回的 fold 中训练集不含测试集的任何组。
    """
    if n_trials < 2 or n_folds < 2:
        idx = np.arange(n_trials)
        return [(idx, idx)]

    if groups is None:
        folds: list[tuple[np.ndarray, np.ndarray]] = []
        for start, stop in _chunk_bounds(n_trials, int(n_folds)):
            test = np.arange(start, stop)
            train = np.concatenate([np.arange(0, start), np.arange(stop, n_trials)])
            if len(train):
                folds.append((train, test))
        return folds or [(np.arange(n_trials), np.arange(n_trials))]

    groups = np.asarray(groups)
    if len(groups) != n_trials:
        raise ValueError(f"groups 长度 {len(groups)} 与试次数 {n_trials} 不一致")
    unique = _ordered_unique(groups)
    folds = []
    for gi, gj in _chunk_bounds(len(unique), int(n_folds)):
        test_groups = set(unique[gi:gj])
        is_test = np.isin(groups, list(test_groups))
        test = np.where(is_test)[0]
        train = np.where(~is_test)[0]
        if len(train) and len(test):
            folds.append((train, test))
    return folds or [(np.arange(n_trials), np.arange(n_trials))]


def subject_folds(
    subjects: np.ndarray, n_folds: int | None = None, leave_one_out: bool = False
) -> list[tuple[np.ndarray, np.ndarray]]:
    """按被试切分：测试被试的所有试次都不出现在训练集里。"""
    subjects = np.asarray(subjects)
    unique = _ordered_unique(subjects)
    if len(unique) < 2:
        idx = np.arange(len(subjects))
        return [(idx, idx)]
    k = len(unique) if leave_one_out else int(n_folds or len(unique))
    folds: list[tuple[np.ndarray, np.ndarray]] = []
    for start, stop in _chunk_bounds(len(unique), k):
        test_subjects = set(unique[start:stop])
        is_test = np.isin(subjects, list(test_subjects))
        test = np.where(is_test)[0]
        train = np.where(~is_test)[0]
        if len(train) and len(test):
            folds.append((train, test))
    return folds


def make_folds(
    n_trials: int,
    strategy: str,
    n_folds: int,
    groups: np.ndarray | None = None,
) -> SplitPlan:
    """按策略生成切分计划；策略与所需 group 标签不匹配时立即报错。"""
    strategy = (strategy or "block").lower()
    if strategy == "block":
        group_kind = "block" if groups is not None else "trial"
        raw = block_folds(n_trials, n_folds, groups)
    elif strategy in {"subject", "loso"}:
        if groups is None:
            raise ValueError(f"{strategy} 切分需要被试标签（epochs.meta['subject'] 为空）")
        group_kind = "subject"
        raw = subject_folds(groups, n_folds=n_folds, leave_one_out=(strategy == "loso"))
    else:
        raise ValueError(f"未知切分策略: {strategy}（可用: block / subject / loso）")

    folds: list[Fold] = []
    for train, test in raw:
        train_groups = _ordered_unique(np.asarray(groups)[train]) if groups is not None else []
        test_groups = _ordered_unique(np.asarray(groups)[test]) if groups is not None else []
        overlap = set(map(str, train_groups)) & set(map(str, test_groups))
        if overlap:
            raise LeakageError(
                f"{strategy} 切分出现泄漏：{sorted(overlap)[:5]} 同时出现在训练与测试集"
            )
        folds.append(
            Fold(train=train, test=test,
                 train_groups=[str(g) for g in train_groups],
                 test_groups=[str(g) for g in test_groups])
        )
    return SplitPlan(strategy=strategy, group_kind=group_kind, folds=folds)


def calibration_indices(
    train_idx: np.ndarray, y: np.ndarray, n_per_class: int, seed: int = 42
) -> np.ndarray:
    """小样本校准集：从训练折中按类别各取 n_per_class 个试次（确定性抽样）。

    约定：校准试次只能来自训练折，且与测试折不共享 block/被试；
    该函数不做补偿，调用方保证 train_idx 已满足上述约束。
    """
    rng = np.random.default_rng(seed)
    picked: list[np.ndarray] = []
    for label in np.unique(y[train_idx]):
        pool = train_idx[y[train_idx] == label]
        take = min(int(n_per_class), len(pool))
        picked.append(np.sort(rng.choice(pool, size=take, replace=False)))
    return np.sort(np.concatenate(picked)) if picked else np.asarray([], dtype=int)
