"""在线指标：窗口准确率、指令正确率、试次命中率与延迟分位数。"""

from __future__ import annotations

from pytest import approx

from ssvep.control.safety import SafetyEvent
from ssvep.realtime.metrics import latency_stats, summarize
from ssvep.realtime.service import Decision


def _decision(trial, window, true_label, pred_label, command, emitted=True, reason="decoder",
              algorithmic_ms=1400.0, pipeline_ms=10.0):
    mapping = ["forward", "left", "right", "stop"]
    return Decision(
        trial=trial,
        window=window,
        timestamp=round(window * 0.2, 3),
        window_end=round(window * 0.2 + 1.4, 3),
        true_label=true_label,
        pred_label=pred_label,
        confidence=0.5,
        votes=[pred_label],
        command=command,
        command_label=(mapping.index(command) if command else None),
        emitted=emitted,
        expected_command=mapping[true_label] if true_label is not None else None,
        reason=reason,
        algorithmic_ms=algorithmic_ms,
        pipeline_ms=pipeline_ms,
        e2e_ms=round(algorithmic_ms + pipeline_ms, 3),
    )


def test_empty_run_returns_none_metrics():
    summary = summarize([], [], elapsed_seconds=None)
    assert summary["n_windows"] == 0
    assert summary["window_accuracy"] == 0.0
    assert summary["command_accuracy"] is None
    assert summary["latency_ms"]["end_to_end"]["n"] == 0


def test_accuracy_and_trial_metrics():
    decisions = [
        _decision(0, 0, 0, 0, "forward"),   # 试次 0 正确
        _decision(0, 1, 0, 0, None, emitted=False),
        _decision(1, 0, 1, 2, "right"),     # 试次 1 错误指令
        _decision(2, 0, 2, 2, None, emitted=False),  # 试次 2 无指令（漏选）
    ]
    summary = summarize(decisions, [], elapsed_seconds=2.0)
    assert summary["window_accuracy"] == 0.75
    assert summary["command_accuracy"] == 0.5
    assert summary["trial_first_command_accuracy"] == round(1 / 3, 4)  # 仅试次 0 首指令正确
    assert summary["trial_coverage"] == round(2 / 3, 4)
    assert summary["trials_without_command"] == 1
    assert summary["n_decoder_commands"] == 2


def test_safety_events_are_counted_but_excluded_from_accuracy():
    decisions = [_decision(0, 0, 0, 0, "forward")]
    events = [
        SafetyEvent(2.0, "timeout", "stop", 2.0),
        SafetyEvent(5.0, "timeout", "stop", 2.0),
        SafetyEvent(9.0, "stream_end", "stop", 0.0),
    ]
    summary = summarize(decisions, events, elapsed_seconds=1.0)
    assert summary["safety_stops"]["total"] == 3
    assert summary["safety_stops"]["by_reason"] == {"stream_end": 1, "timeout": 2}
    assert summary["n_decoder_commands"] == 1
    assert summary["command_accuracy"] == 1.0


def test_latency_stats_percentiles():
    stats = latency_stats([10.0, 20.0, 30.0, 40.0, 50.0])
    assert stats["n"] == 5
    assert stats["p50_ms"] == 30.0
    assert stats["max_ms"] == 50.0
    assert stats["p95_ms"] == approx(48.0)
