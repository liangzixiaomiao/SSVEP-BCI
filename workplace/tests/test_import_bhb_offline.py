"""BHB offlinedata 导入器：真实格式 → 项目导入契约 v1，及对齐审计（正确/错误路径）。"""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from ssvep.data.bhb import BHBAdapter

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "import_bhb_offline.py"
_spec = importlib.util.spec_from_file_location("import_bhb_offline", SCRIPT)
importer = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(importer)

CODES = {"10": 0, "20": 1, "30": 2, "40": 3}
DEFAULT_ONSETS = (250, 1000, 1750, 2500)


def _write_protocol(path: Path, *, freqs=(8.0, 10.0, 12.0, 15.0), codes=None, **extra) -> Path:
    payload = {
        "freqs": list(freqs),
        "event_codes": dict(CODES) if codes is None else codes,
        "trial_seconds": 2.0,
        "reference": "Pz",
    }
    payload.update(extra)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _write_session(
    tmp_path: Path,
    *,
    n_eeg: int = 3,
    srate: float = 250.0,
    n_samples: int = 4000,
    event_samples=DEFAULT_ONSETS,
    high_len: int = 20,
    units_per_count: float | None = 1 / 120,
    count_divisor: float | None = None,
    channel_names=(),
    trigger_label: str = "TRIG",
    extra_pulses=(),
    trigger_values=None,
    meta_overrides: dict | None = None,
    omit_meta_keys=(),
):
    session_dir = tmp_path / "offlinedata" / "20261224" / "ses-01"
    session_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(0)
    counts = np.round(rng.standard_normal((n_samples, n_eeg)) * 100).astype(np.float32)
    if trigger_values is None:
        trig = np.zeros(n_samples, dtype=np.float32)
        for onset in tuple(event_samples) + tuple(extra_pulses):
            trig[int(onset) : int(onset) + high_len] = 1.0
    else:
        trig = np.asarray(trigger_values, dtype=np.float32)
    raw = np.column_stack([counts, trig]).astype("<f4")
    raw.tofile(session_dir / "raw_float32.bin")

    names = list(channel_names) if channel_names else [f"CH{i + 1}" for i in range(n_eeg)]
    meta = {
        "sampling_rate_hz": srate,
        "n_channels": n_eeg + 1,
        "channel_names": names + [trigger_label],
        "n_samples": n_samples,
        "device": "BHB-EEGsuite",
        "session": "ses-01",
    }
    if units_per_count is not None:
        meta["units_per_count"] = units_per_count
    if count_divisor is not None:
        meta["count_divisor"] = count_divisor
    if meta_overrides:
        meta.update(meta_overrides)
    for key in omit_meta_keys:
        meta.pop(key, None)
    (session_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return session_dir, counts, np.asarray(event_samples, dtype=int)


def _write_log(
    path: Path,
    event_samples,
    codes,
    *,
    offset: int = 137,
    srate: float = 250.0,
    t0: float = 1000.0,
    time_unit: str = "s",
    delimiter: str = ",",
    onset_field: str = "onset",
    code_field: str = "code",
) -> Path:
    scale = 1.0 if time_unit == "s" else 1000.0
    times = np.asarray(event_samples, dtype=float)
    lines = [delimiter.join(["trial_index", onset_field, code_field])]
    lines.append(delimiter.join(["", "", ""]))  # 非刺激事件行必须被忽略
    for index, (sample, code) in enumerate(zip(times, codes)):
        seconds = t0 + (sample - offset) / srate
        lines.append(delimiter.join([str(index), f"{seconds * scale:.6f}", str(code)]))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _run(tmp_path: Path, session_dir: Path, log: Path, protocol: Path, **kwargs) -> dict:
    return importer.import_session(
        source=session_dir,
        psychopy_log=log,
        protocol=protocol,
        subject="sub-01",
        out_root=tmp_path / "out",
        session="ses-01",
        **kwargs,
    )


def test_import_writes_contract_and_audit(tmp_path):
    session_dir, counts, onsets = _write_session(tmp_path, channel_names=("P3", "P4", "O1"))
    log = _write_log(tmp_path / "psychopy.csv", onsets, [10, 20, 30, 40])
    protocol = _write_protocol(tmp_path / "protocol.json")

    audit = _run(tmp_path, session_dir, log, protocol)
    out_dir = tmp_path / "out" / "sub-01" / "ses-01"

    assert {p.name for p in out_dir.iterdir()} == {
        "eeg.npy",
        "meta.json",
        "events.csv",
        "alignment_audit.json",
    }
    assert audit["alignment"]["n_matched"] == 4
    assert audit["alignment"]["n_dropped_edges"] == 0
    assert audit["alignment"]["n_dropped_log_events"] == 0
    assert abs(audit["alignment"]["offset_samples"] - 137) <= 0.5
    assert audit["alignment"]["residual_samples"]["max"] == 0.0
    assert audit["trigger"]["n_rising_edges"] == 4

    eeg = np.load(out_dir / "eeg.npy")
    assert eeg.shape == (3, 4000)
    assert eeg.dtype == np.float32
    assert np.allclose(eeg, counts.T / 120.0, atol=1e-4)

    events_text = (out_dir / "events.csv").read_text(encoding="utf-8").strip().splitlines()
    assert events_text[0] == "onset_sample,label,trigger_code"
    assert events_text[1:] == ["250,0,10", "1000,1,20", "1750,2,30", "2500,3,40"]

    meta = json.loads((out_dir / "meta.json").read_text(encoding="utf-8"))
    assert meta["unit"] == "uV"
    assert meta["ch_names"] == ["P3", "P4", "O1"]
    assert meta["freqs"] == [8.0, 10.0, 12.0, 15.0]
    assert meta["phases"] == [0.0, 0.0, 0.0, 0.0]
    assert meta["event_codes"] == CODES

    # 产物必须能被项目适配器直接读取（同一份契约）
    record = BHBAdapter().load(tmp_path / "out")
    assert record.ch_names == ["P3", "P4", "O1"]
    assert record.events.tolist() == onsets.tolist()
    assert record.labels.tolist() == [0, 1, 2, 3]
    assert record.stimuli.freqs.tolist() == [8.0, 10.0, 12.0, 15.0]
    assert record.meta["format"] == "bhb-import-contract-v1"


def test_absolute_epoch_log_times_are_aligned(tmp_path):
    """日志时间是 epoch 绝对秒（1.7e9）时，仍按整数秒原点还原样点，不丢精度。"""
    session_dir, _, onsets = _write_session(tmp_path, channel_names=("O1", "O2", "Oz"))
    log = _write_log(
        tmp_path / "psychopy.csv", onsets, [10, 20, 30, 40], t0=1.7e9, offset=0
    )
    audit = _run(tmp_path, session_dir, log, _write_protocol(tmp_path / "protocol.json"))
    assert audit["alignment"]["n_matched"] == 4
    assert audit["psychopy"]["time_origin"] == 1.7e9 + 250 / 250.0
    # offsets 是“日志原点对应的 EEG 样点”，正好等于首个刺激 onset
    assert abs(audit["alignment"]["offset_samples"] - 250) <= 1
    assert audit["alignment"]["residual_samples"]["max"] <= 1


def test_count_divisor_fallback_scaling(tmp_path):
    session_dir, counts, onsets = _write_session(
        tmp_path, channel_names=("P3", "P4", "O1"), units_per_count=None, count_divisor=120.0
    )
    log = _write_log(tmp_path / "psychopy.csv", onsets, [10, 20, 30, 40])
    audit = _run(tmp_path, session_dir, log, _write_protocol(tmp_path / "protocol.json"))
    assert audit["units"]["source"] == "count_divisor"
    eeg = np.load(tmp_path / "out" / "sub-01" / "ses-01" / "eeg.npy")
    assert np.allclose(eeg, counts.T / 120.0, atol=1e-4)


def test_meta_field_aliases_and_optional_csv(tmp_path):
    """meta 用 srate/ch_names 别名且不带 n_channels，同时目录里有 eeg.csv：仍应正确导入。"""
    session_dir, counts, onsets = _write_session(
        tmp_path, channel_names=("P3", "P4", "O1"), units_per_count=None
    )
    meta_path = session_dir / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["srate"] = meta.pop("sampling_rate_hz")
    meta["ch_names"] = meta.pop("channel_names")
    meta.pop("n_channels")
    meta["count_divisor"] = 120.0
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    (session_dir / "eeg.csv").write_text("ignored\n", encoding="utf-8")

    log = _write_log(tmp_path / "psychopy.csv", onsets, [10, 20, 30, 40])
    audit = _run(tmp_path, session_dir, log, _write_protocol(tmp_path / "protocol.json"))
    assert audit["channels"]["eeg_names"] == ["P3", "P4", "O1"]
    assert audit["units"]["source"] == "count_divisor"
    eeg = np.load(tmp_path / "out" / "sub-01" / "ses-01" / "eeg.npy")
    assert np.allclose(eeg, counts.T / 120.0, atol=1e-4)


def test_custom_log_fields_and_milliseconds(tmp_path):
    session_dir, _, onsets = _write_session(tmp_path, channel_names=("P3", "P4", "O1"))
    log = _write_log(
        tmp_path / "psychopy.tsv",
        onsets,
        [10, 20, 30, 40],
        time_unit="ms",
        delimiter="\t",
        onset_field="stim_onset",
        code_field="trigger_code",
    )
    audit = _run(
        tmp_path,
        session_dir,
        log,
        _write_protocol(tmp_path / "protocol.json"),
        onset_field="stim_onset",
        code_field="trigger_code",
        time_unit="ms",
    )
    assert audit["alignment"]["n_matched"] == 4
    assert audit["psychopy"]["time_unit"] == "ms"


def test_dropped_log_event_is_reported(tmp_path):
    session_dir, _, onsets = _write_session(tmp_path, channel_names=("P3", "P4", "O1"))
    # 日志里多出一个没有对应电平沿的事件（第 5 个落在 2900 样点）
    log = _write_log(tmp_path / "psychopy.csv", (250, 1000, 1750, 2500, 2900), [10, 20, 30, 40, 10])
    protocol = _write_protocol(tmp_path / "protocol.json")

    with pytest.raises(ValueError, match="丢弃比例超限"):
        _run(tmp_path, session_dir, log, protocol)

    audit = _run(tmp_path, session_dir, log, protocol, max_drop_ratio=0.5)
    assert audit["alignment"]["n_matched"] == 4
    assert audit["alignment"]["n_dropped_log_events"] == 1
    assert audit["dropped"]["log_events"]["items"][0]["code"] == 10


def test_spurious_trigger_edge_is_reported(tmp_path):
    session_dir, _, onsets = _write_session(
        tmp_path, channel_names=("P3", "P4", "O1"), extra_pulses=(3000,)
    )
    log = _write_log(tmp_path / "psychopy.csv", onsets, [10, 20, 30, 40])
    audit = _run(tmp_path, session_dir, log, _write_protocol(tmp_path / "protocol.json"), max_drop_ratio=0.5)
    assert audit["alignment"]["n_matched"] == 4
    assert audit["alignment"]["n_dropped_edges"] == 1
    assert audit["dropped"]["edges"]["items"][0]["sample"] == 3000


def test_conflicting_unit_keys_rejected(tmp_path):
    session_dir, _, onsets = _write_session(
        tmp_path, channel_names=("P3", "P4", "O1"), count_divisor=100.0
    )
    log = _write_log(tmp_path / "psychopy.csv", onsets, [10, 20, 30, 40])
    with pytest.raises(ValueError, match="相互矛盾"):
        _run(tmp_path, session_dir, log, _write_protocol(tmp_path / "protocol.json"))


def test_missing_unit_conversion_rejected(tmp_path):
    session_dir, _, onsets = _write_session(
        tmp_path, channel_names=("P3", "P4", "O1"), units_per_count=None
    )
    log = _write_log(tmp_path / "psychopy.csv", onsets, [10, 20, 30, 40])
    with pytest.raises(ValueError, match="units_per_count"):
        _run(tmp_path, session_dir, log, _write_protocol(tmp_path / "protocol.json"))


def test_non_binary_trigger_rejected(tmp_path):
    session_dir, _, onsets = _write_session(tmp_path, channel_names=("P3", "P4", "O1"))
    raw_path = session_dir / "raw_float32.bin"
    raw = np.fromfile(raw_path, dtype="<f4").reshape(-1, 4)
    raw[10, -1] = 2.0
    raw.tofile(raw_path)
    log = _write_log(tmp_path / "psychopy.csv", onsets, [10, 20, 30, 40])
    with pytest.raises(ValueError, match="二值电平"):
        _run(tmp_path, session_dir, log, _write_protocol(tmp_path / "protocol.json"))


def test_truncated_raw_rejected(tmp_path):
    session_dir, _, onsets = _write_session(tmp_path, channel_names=("P3", "P4", "O1"))
    with (session_dir / "raw_float32.bin").open("ab") as fh:
        fh.write(b"\x00\x00")
    log = _write_log(tmp_path / "psychopy.csv", onsets, [10, 20, 30, 40])
    with pytest.raises(ValueError, match="整数倍"):
        _run(tmp_path, session_dir, log, _write_protocol(tmp_path / "protocol.json"))


def test_meta_sample_count_mismatch_rejected(tmp_path):
    session_dir, _, onsets = _write_session(
        tmp_path, channel_names=("P3", "P4", "O1"), meta_overrides={"n_samples": 3999}
    )
    log = _write_log(tmp_path / "psychopy.csv", onsets, [10, 20, 30, 40])
    with pytest.raises(ValueError, match="不一致"):
        _run(tmp_path, session_dir, log, _write_protocol(tmp_path / "protocol.json"))


def test_duplicate_channel_names_rejected(tmp_path):
    session_dir, _, onsets = _write_session(tmp_path, channel_names=("P3", "P3", "O1"))
    log = _write_log(tmp_path / "psychopy.csv", onsets, [10, 20, 30, 40])
    with pytest.raises(ValueError, match="重复"):
        _run(tmp_path, session_dir, log, _write_protocol(tmp_path / "protocol.json"))


def test_unknown_event_code_rejected(tmp_path):
    session_dir, _, onsets = _write_session(tmp_path, channel_names=("P3", "P4", "O1"))
    log = _write_log(tmp_path / "psychopy.csv", onsets, [10, 20, 30, 99])
    with pytest.raises(ValueError, match="不在协议 event_codes"):
        _run(tmp_path, session_dir, log, _write_protocol(tmp_path / "protocol.json"))


def test_non_monotonic_log_rejected(tmp_path):
    session_dir, _, onsets = _write_session(tmp_path, channel_names=("P3", "P4", "O1"))
    log = tmp_path / "psychopy.csv"
    log.write_text("onset,code\n1.0,10\n0.5,20\n", encoding="utf-8")
    with pytest.raises(ValueError, match="严格递增"):
        _run(tmp_path, session_dir, log, _write_protocol(tmp_path / "protocol.json"))


def test_log_time_axis_drift_rejected(tmp_path):
    """日志按 500 Hz 记时（采集是 250 Hz）：前两点能对齐，后面漂移超过容差 -> 丢弃比例超限。"""
    session_dir, _, onsets = _write_session(tmp_path, channel_names=("P3", "P4", "O1"))
    log = _write_log(
        tmp_path / "psychopy.csv", onsets, [10, 20, 30, 40], srate=500.0, offset=0
    )
    with pytest.raises(ValueError, match="丢弃比例超限"):
        _run(tmp_path, session_dir, log, _write_protocol(tmp_path / "protocol.json"))


def test_missing_channel_names_synthesized(tmp_path):
    session_dir, _, onsets = _write_session(
        tmp_path, omit_meta_keys=("channel_names",), meta_overrides={"n_channels": 4}
    )
    log = _write_log(tmp_path / "psychopy.csv", onsets, [10, 20, 30, 40])
    audit = _run(
        tmp_path,
        session_dir,
        log,
        _write_protocol(tmp_path / "protocol.json"),
        n_channels=4,
    )
    assert audit["channels"]["eeg_names"] == ["CH1", "CH2", "CH3"]
    assert any("缺少通道名" in warning for warning in audit["warnings"])


def test_single_channel_file_rejected(tmp_path):
    session_dir, _, onsets = _write_session(tmp_path, n_eeg=0, channel_names=())
    log = _write_log(tmp_path / "psychopy.csv", onsets, [10, 20, 30, 40])
    with pytest.raises(ValueError, match="至少需要"):
        _run(tmp_path, session_dir, log, _write_protocol(tmp_path / "protocol.json"))


def test_source_can_be_date_directory(tmp_path):
    session_dir, _, onsets = _write_session(tmp_path, channel_names=("P3", "P4", "O1"))
    log = _write_log(tmp_path / "psychopy.csv", onsets, [10, 20, 30, 40])
    protocol = _write_protocol(tmp_path / "protocol.json")
    audit = _run(tmp_path, session_dir.parent, log, protocol)
    assert audit["alignment"]["n_matched"] == 4

    # 同级再放一个会话后，必须显式指定 --source-session
    second = session_dir.parent / "ses-02"
    second.mkdir()
    shutil.copy(session_dir / "raw_float32.bin", second / "raw_float32.bin")
    shutil.copy(session_dir / "meta.json", second / "meta.json")
    with pytest.raises(ValueError, match="多个会话"):
        _run(tmp_path, session_dir.parent, log, protocol)
    audit = _run(tmp_path, session_dir.parent, log, protocol, source_session="ses-01")
    assert audit["session"]["session"] == "ses-01"


def test_contract_validator_rejects_bad_events():
    """契约落地前的最后一道闸门：整数、严格递增、越界、类别范围。"""
    labels = np.array([0, 1])
    with pytest.raises(ValueError, match="整数"):
        importer._validate_contract_events(np.array([10.0, 20.0]), labels, 4000, 2)
    with pytest.raises(ValueError, match="严格递增"):
        importer._validate_contract_events(np.array([10, 10]), labels, 4000, 2)
    with pytest.raises(ValueError, match="越界"):
        importer._validate_contract_events(np.array([10, 4000]), labels, 4000, 2)
    with pytest.raises(ValueError, match="类别下标越界"):
        importer._validate_contract_events(np.array([10, 20]), np.array([0, 5]), 4000, 2)


def test_cli_main_exit_codes(tmp_path, capsys):
    session_dir, _, onsets = _write_session(tmp_path, channel_names=("P3", "P4", "O1"))
    log = _write_log(tmp_path / "psychopy.csv", onsets, [10, 20, 30, 40])
    protocol = _write_protocol(tmp_path / "protocol.json")
    argv = [
        "--source", str(session_dir),
        "--psychopy-log", str(log),
        "--protocol", str(protocol),
        "--subject", "sub-01",
        "--out", str(tmp_path / "out"),
    ]
    assert importer.main(argv) == 0
    stdout = capsys.readouterr().out
    assert "整体偏移" in stdout and "审计" in stdout

    bad = list(argv)
    bad[1] = str(tmp_path / "not-exist")
    assert importer.main(bad) == 2
    assert "导入失败" in capsys.readouterr().err
