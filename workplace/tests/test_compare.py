"""对比表：同折评估、结果落盘与 Markdown 渲染。"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ssvep.data.base import StimulusSet
from ssvep.evaluation.compare import compare_models, render_markdown
from ssvep.preprocess.epoching import EpochSet


def _epochs(n_classes: int = 4, n_blocks: int = 3, seed: int = 3):
    rng = np.random.default_rng(seed)
    y = np.tile(np.arange(n_classes), n_blocks)
    blocks = np.repeat(np.arange(n_blocks), n_classes)
    subjects = np.full(len(y), "S01", dtype=object)
    X = rng.normal(scale=0.05, size=(len(y), 2, 200))
    t = np.arange(200) / 250.0
    for i, label in enumerate(y):  # 每个类别一个不同频率的正弦，保证可解码
        X[i, 0] += np.sin(2 * np.pi * (8 + 2 * label) * t)
    stimuli = StimulusSet(
        freqs=np.arange(n_classes) * 2.0 + 8.0,
        phases=np.zeros(n_classes),
        labels=[f"{8 + 2 * i}Hz" for i in range(n_classes)],
    )
    return EpochSet(
        X=X,
        y=y,
        srate=250.0,
        stimuli=stimuli,
        ch_names=["O1", "O2"],
        meta={"subject": subjects, "block": blocks},
    )


def test_compare_models_writes_json_and_markdown(tmp_path: Path):
    epochs = _epochs()
    result = compare_models(
        epochs,
        {"cca": {}, "trca": {"reg": 0.01}},
        n_folds=3,
        split_strategy="block",
        groups=epochs.meta["block"],
        subject_labels=epochs.meta["subject"],
        outputs_dir=str(tmp_path),
        tag="unit",
        verbose=False,
    )

    run_dir = Path(result["outputs"])
    assert (run_dir / "comparison.md").exists()
    assert (run_dir / "comparison.json").exists()
    assert (run_dir / "cca_metrics.json").exists()

    payload = json.loads((run_dir / "comparison.json").read_text(encoding="utf-8"))
    names = [row["model"] for row in payload["models"]]
    assert names == ["cca", "trca"]
    assert payload["split"]["n_folds"] == 3
    assert len(payload["folds"]) == 3
    for row in payload["models"]:
        assert 0.0 <= row["accuracy"] <= 1.0
        assert len(row["fold_accuracy"]) == 3
        assert row["itr_bpm"] >= 0.0

    markdown = (run_dir / "comparison.md").read_text(encoding="utf-8")
    assert "| 模型 |" in markdown
    assert "cca" in markdown and "trca" in markdown
    assert markdown == render_markdown(payload)


def test_compare_models_records_training_scope(tmp_path: Path):
    epochs = _epochs()
    result = compare_models(
        epochs,
        {"trca": {}},
        n_folds=3,
        split_strategy="block",
        groups=epochs.meta["block"],
        subject_labels=epochs.meta["subject"],
        training_scope="per_subject",
        outputs_dir=str(tmp_path),
        tag="scope",
        verbose=False,
    )
    row = result["models"][0]
    assert row["requires_fit"] is True
    assert row["training_scope"] == "per_subject"
    assert row["per_subject_accuracy"]["S01"] == row["accuracy"]
