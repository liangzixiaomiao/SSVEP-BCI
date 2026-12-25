"""训练口径：按被试训练/池化训练的边界与防泄漏。

用一个只依赖类均值的替身解码器（不依赖 torch），验证：
1. per_subject 时每个折内为每个被试单独 fit，模型只见过该被试的训练块；
2. pooled 时折内只 fit 一个模型，且训练口径被如实记录；
3. subject/loso 切分下测试被试不在训练集中，per_subject 自动退化为 pooled；
4. 校准集抽样只发生在训练折内部，且每类数量被严格限制。
"""

from __future__ import annotations

import numpy as np

from ssvep.data.base import StimulusSet
from ssvep.evaluation.evaluator import cross_validate
from ssvep.models.base import BaseDecoder
from ssvep.preprocess.epoching import EpochSet


class CentroidDecoder(BaseDecoder):
    """类均值最近邻：可训练、可复现，便于检查“谁被 fit 了”。"""

    name = "centroid"
    requires_fit = True

    def __init__(self, stimuli: StimulusSet, srate: float, **params):
        super().__init__(stimuli, srate, **params)
        self.classes_: np.ndarray | None = None
        self.centroids_: np.ndarray | None = None
        self.fit_subjects: list[str] = []
        self.n_fit_ = 0

    def fit(self, X: np.ndarray, y: np.ndarray, subjects: np.ndarray | None = None):
        self.classes_ = np.unique(y)
        self.centroids_ = np.stack([X[y == label].mean(axis=0) for label in self.classes_])
        self.n_fit_ = int(len(y))
        return self

    def scores(self, X: np.ndarray) -> np.ndarray:
        dist = ((X[:, None] - self.centroids_[None]) ** 2).mean(axis=(2, 3))
        return -dist

    def predict_from_scores(self, scores: np.ndarray) -> np.ndarray:
        return self.classes_[scores.argmax(axis=1)]


def _epochs(n_subjects: int = 2, n_blocks: int = 3, n_classes: int = 4, seed: int = 0):
    rng = np.random.default_rng(seed)
    subjects = np.repeat([f"S{i + 1:02d}" for i in range(n_subjects)], n_blocks * n_classes)
    blocks = np.tile(np.repeat(np.arange(n_blocks), n_classes), n_subjects)
    y = np.tile(np.arange(n_classes), n_subjects * n_blocks)
    n_channels, n_times = 4, 40
    X = rng.normal(scale=0.01, size=(len(y), n_channels, n_times))
    for i, label in enumerate(y):  # 给每类一个强判别信号，保证替身解码器能学会
        X[i, label % n_channels] += 1.0
    stimuli = StimulusSet(
        freqs=np.arange(n_classes) + 8.0,
        phases=np.zeros(n_classes),
        labels=[f"{8 + i}Hz" for i in range(n_classes)],
    )
    return EpochSet(
        X=X,
        y=y,
        srate=250.0,
        stimuli=stimuli,
        ch_names=[f"CH{i}" for i in range(n_channels)],
        meta={"subject": subjects, "block": blocks},
    )


def _run(epochs, scope: str, strategy: str = "block", n_folds: int = 3, calibration=None):
    created: list[CentroidDecoder] = []

    def factory():
        decoder = CentroidDecoder(epochs.stimuli, epochs.srate)
        created.append(decoder)
        return decoder

    groups = epochs.meta["subject"] if strategy != "block" else epochs.meta["block"]
    report = cross_validate(
        epochs,
        factory,
        model_name="centroid",
        n_folds=n_folds,
        verbose=False,
        split_strategy=strategy,
        groups=groups,
        calibration=calibration,
        subject_labels=epochs.meta["subject"],
        training_scope=scope,
    )
    return report, created


def test_per_subject_trains_one_model_per_subject_inside_fold():
    epochs = _epochs()
    report, created = _run(epochs, "per_subject")
    subjects = epochs.meta["subject"]
    blocks = epochs.meta["block"]

    # 3 折 × 2 被试 = 6 个模型，每个模型只见过一个被试的训练块
    assert len(created) == report["n_folds"] * 2
    assert report["training_scope"] == "per_subject"
    for decoder in created:
        assert decoder.n_fit_ == 8  # 2 个训练块 × 4 类
    assert report["accuracy"] == 1.0
    assert set(report["per_subject_accuracy"]) == set(subjects.tolist())
    assert report["subject_accuracy_min"] == 1.0
    assert all(fold["n_models"] == 2 for fold in report["folds"])
    assert blocks.size == len(epochs)


def test_per_subject_never_fits_on_test_block():
    epochs = _epochs()
    # 用首通道首样点作为试次指纹（浮点随机数，不会重复），反查每次 fit 用到的原始下标
    index_of = {value: i for i, value in enumerate(epochs.X[:, 0, 0])}
    used: list[set[int]] = []

    def factory():
        decoder = CentroidDecoder(epochs.stimuli, epochs.srate)
        original_fit = decoder.fit

        def fit(X, y):
            used.append({index_of[value] for value in X[:, 0, 0]})
            return original_fit(X, y)

        decoder.fit = fit  # type: ignore[method-assign]
        return decoder

    cross_validate(
        epochs,
        factory,
        model_name="centroid",
        n_folds=3,
        verbose=False,
        split_strategy="block",
        groups=epochs.meta["block"],
        subject_labels=epochs.meta["subject"],
        training_scope="per_subject",
    )

    from ssvep.evaluation.split import make_folds

    plan = make_folds(len(epochs), "block", 3, epochs.meta["block"])
    assert len(used) == len(plan.folds) * 2  # 每折每被试一个模型
    for fold_id, fold in enumerate(plan.folds):
        for fit_idx in used[fold_id * 2 : (fold_id + 1) * 2]:
            assert fit_idx.isdisjoint(set(fold.test.tolist()))
            assert fit_idx.issubset(set(fold.train.tolist()))


def test_pooled_trains_single_model_per_fold():
    epochs = _epochs()
    report, created = _run(epochs, "pooled")
    assert len(created) == report["n_folds"]
    assert report["training_scope"] == "pooled"
    assert all(fold["n_models"] == 1 for fold in report["folds"])
    assert all(decoder.n_fit_ == 16 for decoder in created)


def test_loso_falls_back_to_pooled():
    epochs = _epochs()
    report, created = _run(epochs, "per_subject", strategy="loso", n_folds=2)
    assert report["training_scope"] == "pooled"
    assert len(created) == 2
    # 每个折的模型都不能见过测试被试
    for decoder, fold in zip(created, report["folds"]):
        assert decoder.n_fit_ == 4 * 3  # 另一名被试的 3 个 block × 4 类
        assert len(fold["test_groups"]) == 1


def test_calibration_limits_fit_trials_per_class():
    epochs = _epochs()
    report, created = _run(
        epochs, "per_subject", calibration={"n_per_class": 1, "seed": 42}
    )
    assert all(decoder.n_fit_ == 4 for decoder in created)  # 每被试每类 1 个
    assert report["calibration"] == {"n_per_class": 1, "seed": 42}
    assert all(fold["n_train_used"] == 8 for fold in report["folds"])


def test_unknown_training_scope_is_rejected():
    epochs = _epochs()
    import pytest

    with pytest.raises(ValueError):
        _run(epochs, "cross_session")
