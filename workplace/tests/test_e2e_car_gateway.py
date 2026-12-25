"""端到端：回放 -> 滑窗解码 -> 防抖 -> CarClient(mock/http)，断言指令序列与安全停车。

不接真实硬件：mock 为进程内设备，http 指向本地假服务器（环回地址）。
"""

from __future__ import annotations

from ssvep.config import Config
from ssvep.control.carapi import MockCarClient
from ssvep.control.carapi.fake_server import LocalFakeCarServer
from ssvep.control.commands import Command
from ssvep.control.gateway import CarClientGateway, build_gateway
from ssvep.data.synthetic import SyntheticAdapter
from ssvep.models.cca import CCADecoder
from ssvep.realtime.service import RealtimeService
from ssvep.realtime.sources import ReplaySource

MAPPING = ["forward", "left", "right", "stop"]


def _recording():
    return SyntheticAdapter().load(
        n_classes=4,
        n_channels=8,
        srate=250.0,
        trial_seconds=2.2,
        rest_seconds=0.8,
        n_trials_per_class=2,
        snr_db=-12.0,
        seed=7,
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
                "safety": {
                    "enabled": True,
                    "timeout_seconds": 0.5,
                    "low_confidence": 0.0,
                    "low_conf_patience": 100,
                    **safety,
                },
            },
            "control": {
                "mapping": MAPPING,
                "gateway": "mock",
                "car": {"ttl_ms": 300, "action_duration_ms": 400},
            },
        }
    )


def test_replay_to_car_client_mock_emits_commands_and_safety_stop():
    recording = _recording()
    cfg = _cfg()
    decoder = CCADecoder(recording.stimuli, recording.srate)
    service = RealtimeService(decoder, cfg)
    client = MockCarClient(ttl_ms=300)
    gateway = CarClientGateway(client, echo=False, action_duration_ms=400)
    source = ReplaySource(recording, step_seconds=0.2, pace=False)

    decisions = service.run(source, gateway=gateway, verbose=False)

    # 1) 防抖后的解码指令序列与网关下发序列逐条一致（不丢、不乱序、不重复）
    emitted = [d.command for d in decisions if d.emitted]
    decoder_cmds = [c.intent for c in gateway.sent if c.reason == "decoder"]
    assert emitted == decoder_cmds
    assert decoder_cmds, "至少应下发一条解码指令"

    # 2) 只下发协议动作，且与实际类别映射一致
    assert set(decoder_cmds) <= set(MAPPING)
    for decision in decisions:
        if decision.emitted:
            assert decision.command == MAPPING[decision.command_label]

    # 3) 安全停车：试次间隙超时 / 数据流结束必须落到 CarClient，且最后一条是 stop
    stops = [c for c in gateway.sent if c.intent == "stop" and c.reason.startswith("safety:")]
    assert stops, "应至少触发一次安全停车"
    assert gateway.sent[-1].intent == "stop"
    assert {s.reason for s in stops} & {"safety:timeout", "safety:stream_end"}
    assert all(e.intent == "stop" for e in service.safety_events)

    # 4) 设备侧确实停车，并记录了停车原因
    state = client.state()
    assert state["stopped"] is True
    assert state["last_stop_reason"].startswith("safety:")
    assert state["counters"]["accepted"] == len(gateway.results)
    assert state["counters"]["rejected"] == 0

    # 5) 设备接受了全部指令，客户端未触发兜底停车异常
    assert gateway.results and all(r["ok"] for r in gateway.results)


def test_http_gateway_reaches_fake_server_and_stops():
    server = LocalFakeCarServer(token="e2e-token").start()
    try:
        cfg = Config(
            {
                "control": {
                    "gateway": "http",
                    "car": {
                        "base_url": server.base_url,
                        "token": "e2e-token",
                        "ttl_ms": 300,
                        "timeout_s": 1.0,
                        "retries": 0,
                    },
                }
            }
        )
        gateway = build_gateway(cfg, echo=False)
        assert isinstance(gateway, CarClientGateway)

        gateway.send(Command(intent="left", label=1, confidence=0.6, timestamp=1.0))
        assert gateway.results[-1]["ok"] is True
        gateway.send(
            Command(
                intent="stop", label=3, confidence=0.0, timestamp=1.2, reason="safety:timeout"
            )
        )
        state = gateway.client.state()
        assert state["stopped"] is True
        assert state["last_stop_reason"] == "safety:timeout"
        gateway.close()
    finally:
        server.stop()
