"""Benchmark 适配器：用与官方发布完全一致的 .mat 结构做格式夹具，不依赖真实数据下载。"""

from __future__ import annotations

import numpy as np
import pytest
from scipy.io import savemat

from ssvep.data.benchmark import BenchmarkAdapter

FREQS = np.array([[8.0, 10.0, 12.0, 15.0]])
PHASES = np.array([[0.0, np.pi / 2, np.pi, 3 * np.pi / 2]])
CH_NAMES = ["PZ", "PO3", "PO4", "OZ"]


def _write_fixture(root, n_times: int = 250, n_blocks: int = 2, seed: int = 0):
    root.mkdir(parents=True, exist_ok=True)
    savemat(root / "Freq_Phase.mat", {"freqs": FREQS, "phases": PHASES})
    (root / "64-channels.loc").write_text(
        "\n".join(f"{i + 1}\t0\t0.5\t{name}" for i, name in enumerate(CH_NAMES)) + "\n",
        encoding="utf-8",
    )
    rng = np.random.default_rng(seed)
    data = rng.standard_normal((len(CH_NAMES), n_times, FREQS.size, n_blocks))
    savemat(root / "S1.mat", {"data": data})
    return data


def test_reconstructs_continuous_record_and_events(tmp_path):
    raw = _write_fixture(tmp_path, n_times=250, n_blocks=2)
    record = BenchmarkAdapter().load(tmp_path, prestim_seconds=0.2, srate=250.0, subjects=[1])

    assert record.n_channels == len(CH_NAMES)
    assert record.ch_names == CH_NAMES
    assert record.srate == 250.0
    assert len(record.events) == 8                      # 2 block × 4 类
    # onset = k*250 + 50（0.2 s 预刺激）
    assert record.events.tolist() == [50, 300, 550, 800, 1050, 1300, 1550, 1800]
    assert record.data.shape == (len(CH_NAMES), 8 * 250)
    # 首试次（block0, target0）与原始 4-D 矩阵逐点一致
    np.testing.assert_allclose(record.data[:, :250], raw[:, :, 0, 0])
    # 第 5 个试次是 block1/target0
    np.testing.assert_allclose(record.data[:, 4 * 250: 5 * 250], raw[:, :, 0, 1])
    assert record.trial_meta["block"].tolist() == [0, 0, 0, 0, 1, 1, 1, 1]
    assert record.trial_meta["target_index"].tolist() == [0, 1, 2, 3, 0, 1, 2, 3]
    assert record.labels.tolist() == [0, 1, 2, 3, 0, 1, 2, 3]
    assert record.meta["subject"] == "S01"
    assert record.meta["trigger_source"].startswith("epoched_matrix")


def test_channel_and_class_subset(tmp_path):
    _write_fixture(tmp_path)
    record = BenchmarkAdapter().load(
        tmp_path, prestim_seconds=0.2, subjects=[1], channels=["PZ", "OZ"], freqs=[8, 12]
    )
    assert record.ch_names == ["PZ", "OZ"]
    assert record.n_channels == 2
    assert record.stimuli.n_classes == 2
    np.testing.assert_allclose(record.stimuli.freqs, [8.0, 12.0])
    assert record.labels.tolist() == [0, 1, 0, 1]
    assert record.trial_meta["target_index"].tolist() == [0, 2, 0, 2]


def test_unknown_channel_rejected(tmp_path):
    _write_fixture(tmp_path)
    with pytest.raises(KeyError):
        BenchmarkAdapter().load(tmp_path, subjects=[1], channels=["O9"])


def test_missing_subject_file_raises(tmp_path):
    _write_fixture(tmp_path)
    with pytest.raises(FileNotFoundError):
        BenchmarkAdapter().load(tmp_path, subjects=[2])


def test_missing_metadata_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        BenchmarkAdapter().load(tmp_path, subjects=[1])
