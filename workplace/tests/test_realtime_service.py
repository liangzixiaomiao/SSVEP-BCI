"""在线服务端到端：回放 -> 滑窗 -> 防抖 -> mock 网关，并验证安全兜底接线。"""

from __future__ import annotations

import pytest

from ssvep.config import Config
from ssvep.control.gateway import LogGateway
from ssvep.data.synthetic import SyntheticAdapter
from ssvep.models.cca import CCADecoder
from ssvep.realtime.metrics import summarize
from ssvep.realtime.service import RealtimeService
from ssvep.realtime.sources import ReplaySource

MAPPING = ["forward", "left", "right", "stop"]


def _recording():
    return SyntheticAdapter().load(
        n_classes=4, n_channels=8, srate=250.0, trial_seconds=2.2, rest_seconds=0.8,
        n_trials_per_class=2, snr_db=-12.0, seed=7,
    )


def _cfg(**safety) -> Config:
    return Config(
        {
            "preprocess": {
                "notch_hz": 0.0,
                "bandpass_hz": [6.0, 40.0],
                "tmin": 0.14,
                "tmax": 1.54,
                "detrend": True,
                "normalize": True,
            },
            "realtime": {
                "window_seconds": 1.4,
                "step_seconds": 0.2,
                "trial_seconds": 2.2,
                "max_windows_per_trial": 4,
                "confidence_threshold": 0.0,
                "debounce": {"window": 5, "min_votes": 2, "cooldown_seconds": 0.0},
                "safety": {"enabled": False, **safety},
            },
            "control": {"mapping": MAPPING, "gateway": "log"},
        }
    )


def _run(cfg: Config):
    recording = _recording()
    decoder = CCADecoder(recording.stimuli, recording.srate)
    service = RealtimeService(decoder, cfg)
    gateway = LogGateway(echo=False)
    source = ReplaySource(recording, step_seconds=0.2, pace=False)
    decisions = service.run(source, gateway=gateway, verbose=False)
    return service, gateway, decisions


def test_run_produces_decisions_with_latency_and_commands():
    service, gateway, decisions = _run(_cfg())
    assert decisions, "应至少产生一个解码窗口"
    assert len({d.trial for d in decisions}) == 8
    assert all(d.e2e_ms == pytest.approx(d.algorithmic_ms + d.pipeline_ms, abs=1e-2) for d in decisions)
    assert all(d.algorithmic_ms >= 1400 for d in decisions)  # 窗口 1.4 s 之后才有判决
    assert gateway.sent and all(c.reason == "decoder" for c in gateway.sent)
    assert service.safety_events == []


def test_low_confidence_forces_single_stop_per_stall():
    cfg = _cfg(
        enabled=True,
        low_confidence=0.99,
        low_conf_patience=2,
        timeout_seconds=100.0,
    )
    # 提高投票门槛，确保只由安全逻辑出指令
    cfg.set("realtime.debounce.min_votes", 5)
    service, gateway, decisions = _run(cfg)
    assert len(service.safety_events) >= 1
    assert len(service.safety_events) == 1  # 闩锁保证不刷屏
    event = service.safety_events[0]
    assert event.reason == "low_confidence"
    stops = [c for c in gateway.sent if c.intent == "stop"]
    assert stops and stops[0].reason == "safety:low_confidence"
    assert stops[0].label == MAPPING.index("stop")
    assert decisions  # 安全停车不改变解码记录


def test_timeout_after_command_gap():
    cfg = _cfg(enabled=True, low_confidence=0.0, low_conf_patience=3, timeout_seconds=0.5)
    service, gateway, _ = _run(cfg)
    reasons = [e.reason for e in service.safety_events]
    assert "timeout" in reasons or "stream_end" in reasons
    assert all(c.reason != "decoder" or c.intent in MAPPING for c in gateway.sent)


def test_summary_reports_required_metrics():
    _, _, decisions = _run(_cfg())
    summary = summarize(decisions, [], elapsed_seconds=1.0)
    for key in [
        "window_accuracy",
        "command_accuracy",
        "trial_first_command_accuracy",
        "trial_coverage",
        "latency_ms",
        "safety_stops",
    ]:
        assert key in summary
    assert summary["n_windows"] == len(decisions)
    assert summary["latency_ms"]["end_to_end"]["p50_ms"] is not None
    assert 0.0 <= summary["window_accuracy"] <= 1.0
