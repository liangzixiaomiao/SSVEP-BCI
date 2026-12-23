"""切分策略：块/被试/LOSO 的不相交性与校准集抽样。"""

from __future__ import annotations

import numpy as np
import pytest

from ssvep.evaluation.split import (
    LeakageError,
    block_folds,
    calibration_indices,
    make_folds,
    subject_folds,
)


def test_block_folds_cover_all_trials_without_overlap():
    folds = block_folds(24, 4)
    assert len(folds) == 4
    seen = np.concatenate([test for _, test in folds])
    assert sorted(seen.tolist()) == list(range(24))
    for train, test in folds:
        assert set(train).isdisjoint(set(test))
        assert len(train) + len(test) == 24


def test_block_folds_keep_groups_whole():
    groups = np.repeat(np.arange(6), 4)          # 6 个 block，每块 4 个试次
    folds = block_folds(24, 3, groups)
    assert len(folds) == 3
    for train, test in folds:
        assert set(groups[train]).isdisjoint(set(groups[test]))
        # 每个 block 要么整块在训练集，要么整块在测试集
        for block in np.unique(groups):
            in_train = set(np.where(groups == block)[0]).issubset(set(train.tolist()))
            in_test = set(np.where(groups == block)[0]).issubset(set(test.tolist()))
            assert in_train or in_test


def test_subject_folds_are_subject_disjoint():
    subjects = np.repeat([f"S{i:02d}" for i in range(1, 6)], 6)
    folds = subject_folds(subjects, n_folds=5)
    assert len(folds) == 5
    for train, test in folds:
        assert set(subjects[train]).isdisjoint(set(subjects[test]))


def test_loso_has_one_fold_per_subject():
    subjects = np.repeat(["A", "B", "C"], 5)
    plan = make_folds(len(subjects), "loso", n_folds=2, groups=subjects)
    assert plan.n_folds == 3
    assert [f.test_groups for f in plan.folds] == [["A"], ["B"], ["C"]]


def test_make_folds_requires_groups_for_subject_split():
    with pytest.raises(ValueError):
        make_folds(10, "subject", 2)


def test_make_folds_reports_group_kind():
    groups = np.repeat(np.arange(4), 3)
    plan = make_folds(len(groups), "block", 2, groups)
    assert plan.group_kind == "block"
    assert plan.describe()["n_folds"] == 2


def test_leakage_error_is_raised_on_overlap():
    groups = np.array(["A", "A", "B", "B"])
    # 人为构造重叠的 fold，确认守卫会拦截而不是静默评估
    from ssvep.evaluation import split as split_mod

    original = split_mod.block_folds
    split_mod.block_folds = lambda n, k, g=None: [(np.array([0, 2]), np.array([1, 3]))]
    try:
        with pytest.raises(LeakageError):
            make_folds(4, "block", 2, groups)
    finally:
        split_mod.block_folds = original


def test_calibration_indices_are_stratified_and_inside_train():
    y = np.repeat(np.arange(4), 10)
    train = np.arange(40)
    picked = calibration_indices(train, y, n_per_class=3, seed=0)
    counts = np.bincount(y[picked], minlength=4)
    assert counts.tolist() == [3, 3, 3, 3]
    assert set(picked.tolist()).issubset(set(train.tolist()))
    assert np.array_equal(picked, calibration_indices(train, y, 3, seed=0))  # 可复现
