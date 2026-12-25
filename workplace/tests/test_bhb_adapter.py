"""自采数据适配器：项目导入契约 v1 的读取与 trigger 严格校验。"""

from __future__ import annotations

import json

import numpy as np
import pytest

from ssvep.data.bhb import BHBAdapter


def _write_session(root, subject="sub-01", session="ses-01", onsets=(100, 1100, 2100, 3100),
                   labels=(0, 1, 0, 1), trigger_codes=(10, 20, 10, 20), srate=250.0):
    session_dir = root / subject / session
    session_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(0)
    np.save(session_dir / "eeg.npy", rng.standard_normal((4, 4000)) * 5.0)
    meta = {
        "srate": srate,
        "ch_names": ["O1", "OZ", "O2", "PO3"],
        "unit": "uV",
        "reference": "vertex",
        "freqs": [8.0, 10.0],
        "phases": [0.0, 1.5708],
        "event_codes": {"10": 0, "20": 1},
        "trial_seconds": 2.0,
        "session": session,
        "device": "BHB-EEGsuite",
    }
    (session_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    lines = ["onset_sample,label,trigger_code"]
    lines += [f"{o},{l},{t}" for o, l, t in zip(onsets, labels, trigger_codes)]
    (session_dir / "events.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return session_dir


def test_loads_session_and_maps_labels(tmp_path):
    _write_session(tmp_path)
    record = BHBAdapter().load(tmp_path)
    assert record.meta["subject"] == "sub-01"
    assert record.meta["session"] == "ses-01"
    assert record.ch_names == ["O1", "OZ", "O2", "PO3"]
    assert record.events.tolist() == [100, 1100, 2100, 3100]
    assert record.labels.tolist() == [0, 1, 0, 1]
    assert record.trial_meta["trigger_code"].tolist() == [10, 20, 10, 20]
    assert record.stimuli.freqs.tolist() == [8.0, 10.0]
    assert record.meta["format"] == "bhb-import-contract-v1"


def test_channel_and_class_subset(tmp_path):
    _write_session(tmp_path)
    record = BHBAdapter().load(tmp_path, channels=["OZ"], freqs=[10.0])
    assert record.ch_names == ["OZ"]
    assert record.stimuli.freqs.tolist() == [10.0]
    # 只保留 10 Hz（原 label 1 → 新 label 0）
    assert record.events.tolist() == [1100, 3100]
    assert record.labels.tolist() == [0, 0]


def test_seconds_instead_of_samples_rejected(tmp_path):
    _write_session(tmp_path, onsets=(0.4, 4.4, 8.4, 12.4))
    with pytest.raises(ValueError, match="整数样点"):
        BHBAdapter().load(tmp_path)


def test_trigger_mismatch_rejected(tmp_path):
    _write_session(tmp_path, labels=(0, 0, 0, 0), trigger_codes=(10, 20, 10, 20))
    with pytest.raises(ValueError, match="trigger 与 label 不一致"):
        BHBAdapter().load(tmp_path)


def test_non_monotonic_onsets_rejected(tmp_path):
    _write_session(tmp_path, onsets=(100, 1100, 900, 3100))
    with pytest.raises(ValueError, match="严格递增"):
        BHBAdapter().load(tmp_path)


def test_missing_meta_rejected(tmp_path):
    (tmp_path / "sub-01" / "ses-01").mkdir(parents=True)
    with pytest.raises(FileNotFoundError):
        BHBAdapter().load(tmp_path)


def test_missing_root_rejected(tmp_path):
    with pytest.raises(FileNotFoundError):
        BHBAdapter().load(tmp_path / "not-exist")
