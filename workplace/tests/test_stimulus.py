"""刺激范式：频率量化、帧计划、trigger 码序、模拟会话与离线校验。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from ssvep.config import load_config
from ssvep.stimulus import (
    MockDisplay,
    ParadigmError,
    build_plan,
    build_trigger,
    class_offset_code,
    class_onset_code,
    compute_layout,
    decode_code,
    quantize_frequency,
    run_session,
    run_verification,
)
from ssvep.stimulus.triggers import validate_code_map

ROOT = Path(__file__).resolve().parents[1]


def make_cfg(**overrides):
    cfg = load_config(ROOT / "configs/default.yaml")
    cfg.merge_file(ROOT / "configs/stimulus/ssvep_4class.yaml")
    for key, value in overrides.items():
        cfg.set(key.replace("__", "."), value)
    return cfg


# ---------- 频率量化 ----------
def test_quantize_frequency_at_60hz():
    frames, actual, error = quantize_frequency(8.0, 60.0)
    assert frames == 8
    assert actual == pytest.approx(7.5)
    assert error == pytest.approx(-0.0625)

    frames, actual, error = quantize_frequency(15.0, 60.0)
    assert (frames, actual) == (4, 15.0)
    assert error == pytest.approx(0.0)

    # 120 Hz 下所有默认频率都能精确整除
    for requested in (8.0, 10.0, 12.0, 15.0):
        _, actual, error = quantize_frequency(requested, 120.0)
        assert abs(error) < 1e-12


def test_plan_frequency_table_and_trials():
    plan = build_plan(make_cfg())
    assert plan.n_classes == 4
    assert [c.actual_hz for c in plan.classes] == [7.5, 10.0, 12.0, 15.0]
    assert plan.n_trials == 16
    assert plan.timing.stim_frames == 150
    assert plan.timing.trial_frames == 276

    # 每块内类别平衡
    for block in range(plan.n_blocks):
        labels = [t.label for t in plan.trials_of_block(block)]
        assert sorted(labels) == [0, 0, 1, 1, 2, 2, 3, 3]

    # 量化误差告警必须显式提示「用实际频率」
    assert any("实际 7.500Hz" in w for w in plan.warnings)
    # 解码频率表与设计一致
    assert plan.stimulus_set().freqs.tolist() == [7.5, 10.0, 12.0, 15.0]


def test_plan_rejects_unrealizable_frequency():
    cfg = make_cfg(stimulus__frequencies__requested_hz=[25.0, 10.0, 12.0, 15.0])
    with pytest.raises(ParadigmError, match="超过上限"):
        build_plan(cfg)


def test_plan_rejects_frequency_collision():
    # 60 Hz 下 11.5 与 12 Hz 都量化到 5 帧（12 Hz），间隔为 0
    cfg = make_cfg(stimulus__frequencies__requested_hz=[11.5, 12.0, 15.0, 10.0])
    with pytest.raises(ParadigmError, match="间隔"):
        build_plan(cfg)


# ---------- 帧计划 ----------
def test_flicker_duty_and_period():
    plan = build_plan(make_cfg())
    class_8 = plan.classes[0]
    pattern = [class_8.on_at(frame) for frame in range(16)]
    assert pattern == [True] * 4 + [False] * 4 + [True] * 4 + [False] * 4
    assert class_8.duty == pytest.approx(0.5)

    class_12 = plan.classes[2]   # 5 帧/周期 -> 3 亮 2 暗
    assert [class_12.on_at(i) for i in range(5)] == [True, True, True, False, False]
    assert class_12.duty == pytest.approx(0.6)


def test_phase_shift_changes_first_frame():
    cfg = make_cfg(stimulus__frequencies__phases_pi=[0.0, 0.0, 0.0, 1.0])
    plan = build_plan(cfg)
    shifted = plan.classes[3]
    assert shifted.phase_frames == shifted.frames_per_cycle // 2
    assert shifted.on_at(0) is False


def test_layout_is_centered_and_fits_screen():
    plan = build_plan(make_cfg())
    positions = plan.layout["positions"]
    assert len(positions) == 4
    xs = [p[0] for p in positions]
    assert xs == sorted(xs)
    assert sum(xs) == pytest.approx(0.0, abs=1e-6)
    assert max(abs(x) for x in xs) + plan.layout["block_px"] / 2 <= 1920 / 2

    layout = compute_layout(
        {"width_px": 1920, "width_cm": 53.0, "distance_cm": 60.0},
        {"rows": 1, "cols": 4, "block_size_deg": 5.0, "gap_deg": 2.0},
        4,
    )
    assert layout["block_px"] > 0 and layout["gap_px"] > 0


# ---------- trigger 码值 ----------
def test_trigger_codes_roundtrip():
    cfg = make_cfg()
    assert class_onset_code(cfg, 0) == 100
    assert class_offset_code(cfg, 3) == 203
    assert decode_code(cfg, 100) == ("class_onset", 0)
    assert decode_code(cfg, 203) == ("class_offset", 3)
    assert decode_code(cfg, 1) == ("experiment_start", None)
    assert decode_code(cfg, 120) == ("class_onset_unlabeled", None)
    assert decode_code(cfg, 90) == ("unknown", None)


def test_trigger_code_collision_detected():
    cfg = make_cfg()
    cfg.set("stimulus.trigger.class_code_base", 2)   # 与 block_start=2 冲突
    with pytest.raises(ParadigmError, match="同时占用"):
        validate_code_map(cfg, 4)


# ---------- 会话时序 ----------
def _small_session(overrides=None, max_trials=4):
    cfg = make_cfg(**(overrides or {}))
    plan = build_plan(cfg)
    display = MockDisplay(plan.refresh_hz)
    trigger = build_trigger(cfg, backend="mock")
    session = run_session(plan, display, trigger, cfg, max_trials=max_trials, verbose=False)
    return cfg, plan, session


def test_session_frame_and_trigger_alignment():
    cfg, plan, session = _small_session()
    assert len(session.frames) == 4 * plan.timing.trial_frames + 2 + 2

    onsets = [e for e in session.triggers if e.name == "class_onset"]
    assert len(onsets) == 4
    assert [e.code for e in onsets] == [class_onset_code(cfg, t.label) for t in plan.trials[:4]]
    assert [e.label for e in onsets] == [t.label for t in plan.trials[:4]]

    # 起始码必须落在该试次闪烁期的第一帧
    for onset, trial in zip(onsets, plan.trials[:4]):
        row = session.frames[onset.frame]
        assert row["phase"] == "stim"
        assert row["trigger_name"] == "class_onset"
        assert row["t_expected"] == pytest.approx(onset.frame / plan.refresh_hz, abs=1e-6)
        # 同一试次内，闪烁第 0 帧的 blocks_on 必须与 on_at(0) 一致
        expected = ",".join("1" if c.on_at(0) else "0" for c in plan.classes)
        assert row["blocks_on"] == expected
        assert trial.index == onset.trial

    # 每试次三个码：cue -> onset -> offset，且顺序正确
    per_trial = {}
    for event in session.triggers:
        if event.trial >= 0:
            per_trial.setdefault(event.trial, []).append(event.name)
    for names in per_trial.values():
        assert names == ["cue_onset", "class_onset", "class_offset"]


def test_after_flip_trigger_records_latency():
    cfg, plan, session = _small_session(
        {
            "stimulus__trigger__mock__synchronous": False,
            "stimulus__trigger__mock__write_latency_ms": 0.4,
        }
    )
    assert all(event.mode == "after_flip" for event in session.triggers)
    assert all(event.latency_ms == pytest.approx(0.4) for event in session.triggers)


def test_manual_abort_emits_abort_code():
    class QuitDisplay(MockDisplay):
        def should_quit(self):
            return True

    cfg = make_cfg()
    plan = build_plan(cfg)
    trigger = build_trigger(cfg, backend="mock")
    session = run_session(plan, QuitDisplay(plan.refresh_hz), trigger, cfg, max_trials=2, verbose=False)
    assert session.aborted
    assert any(event.name == "abort" for event in session.triggers)


# ---------- 离线同步校验 ----------
def test_verification_passes_and_writes_artifacts(tmp_path):
    cfg = make_cfg()
    plan = build_plan(cfg)
    result = run_verification(
        cfg, plan, max_trials=4, decoder="cca", out_dir=tmp_path / "verify"
    )
    summary = result["summary"]
    assert summary["passed"], [c for c in summary["checks"] if not c["ok"]]
    assert summary["decode"]["accuracy_actual"] >= 0.75
    assert summary["simulated"] is True

    for name in ["plan.json", "freq_table.csv", "frames.csv", "triggers.csv", "summary.json", "config.yaml"]:
        assert (tmp_path / "verify" / name).exists(), name


def test_verification_flags_jitter_within_tolerance(tmp_path):
    cfg = make_cfg()
    plan = build_plan(cfg)
    result = run_verification(
        cfg, plan, jitter_ms=0.8, max_trials=2, skip_decode=True, out_dir=tmp_path / "jitter"
    )
    refresh = result["summary"]["refresh"]
    assert refresh["std_ms"] > 0.3
    assert refresh["p99_ms"] <= 1.5 * refresh["nominal_period_ms"]
