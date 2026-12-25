"""数据层与 CLI 的集成：数据校验日志、多被试加载、按被试切分评估。"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ssvep.cli import main
from ssvep.config import load_config
from ssvep.data import iter_recordings
from ssvep.data.synthetic import SyntheticAdapter
from ssvep.preprocess.pipeline import preprocess_recordings

ROOT = Path(__file__).resolve().parents[1]


def test_synthetic_multi_subject_shares_geometry():
    records = list(SyntheticAdapter().iter_records(n_subjects=3, n_trials_per_class=2))
    assert [r.meta["subject"] for r in records] == ["S01", "S02", "S03"]
    freqs = [r.stimuli.freqs.tolist() for r in records]
    assert freqs[0] == freqs[1] == freqs[2]
    assert not np.array_equal(records[0].data[:, :200], records[1].data[:, :200])


def test_preprocess_recordings_merges_subject_and_block_labels():
    records = list(SyntheticAdapter().iter_records(n_subjects=2, n_trials_per_class=3))
    cfg = load_config(ROOT / "configs/default.yaml")
    epochs = preprocess_recordings(records, cfg)
    assert len(epochs) == 24
    assert set(np.unique(epochs.meta["subject"])) == {"S01", "S02"}
    assert np.asarray(epochs.meta["subject"]).shape == (24,)


def test_data_check_writes_report(tmp_path):
    code = main(["data", "check", "--set", f"paths.outputs={tmp_path}"])
    assert code == 0
    reports = list(tmp_path.rglob("report.json"))
    assert len(reports) == 1
    report = json.loads(reports[0].read_text(encoding="utf-8"))
    assert report["status"] == "ok"
    assert report["n_recordings"] == 1
    assert report["errors"] == []
    assert report["records"][0]["n_events"] > 0
    assert report["records"][0]["event_interval_seconds"] > 0


def test_evaluate_subject_split_is_subject_disjoint(tmp_path):
    code = main(
        [
            "evaluate",
            "--model", "cca",
            "--split", "subject",
            "--folds", "2",
            "--set", "dataset.params.n_subjects=2",
            "--set", "dataset.params.n_trials_per_class=4",
            "--set", f"paths.outputs={tmp_path}",
        ]
    )
    assert code == 0
    metrics = json.loads(next(tmp_path.rglob("metrics.json")).read_text(encoding="utf-8"))
    assert metrics["split"]["strategy"] == "subject"
    assert metrics["split"]["group_kind"] == "subject"
    assert metrics["n_groups"] == 2
    for fold in metrics["folds"]:
        assert len(fold["test_groups"]) == 1
    assert metrics["n_trials"] == 32


def test_iter_recordings_reads_benchmark_like_root(tmp_path):
    """用极小的假 Benchmark 目录验证注册表分发（不依赖真实下载）。"""
    from scipy.io import savemat

    root = tmp_path / "benchmark"
    root.mkdir()
    savemat(root / "Freq_Phase.mat", {"freqs": np.array([[8.0, 10.0]]), "phases": np.array([[0.0, 1.0]])})
    (root / "64-channels.loc").write_text("1\t0\t0\tPZ\n2\t0\t0\tOZ\n", encoding="utf-8")
    savemat(root / "S1.mat", {"data": np.random.default_rng(0).standard_normal((2, 50, 2, 2))})

    cfg = load_config(ROOT / "configs/default.yaml")
    cfg.set("dataset.name", "benchmark")
    cfg.set("dataset.params", {"root": str(root), "prestim_seconds": 0.0, "srate": 250.0})
    records = list(iter_recordings(cfg))
    assert len(records) == 1
    assert records[0].meta["subject"] == "S01"
    assert len(records[0].events) == 4
