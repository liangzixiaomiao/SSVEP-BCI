"""网关：log/mock/http 三档；串口始终关闭；http 默认禁止真实下发。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from ssvep.config import Config
from ssvep.control.carapi import MockCarClient
from ssvep.control.commands import Command
from ssvep.control.gateway import CarClientGateway, LogGateway, build_gateway

ROOT = Path(__file__).resolve().parents[1]
CONTROL_DIR = ROOT / "src" / "ssvep" / "control"


def test_log_gateway_records_without_hardware(tmp_path):
    sink = tmp_path / "commands.jsonl"
    gw = LogGateway(sink=sink, echo=False)
    gw.send(Command(intent="forward", label=0, confidence=0.5, timestamp=1.0))
    gw.close()
    assert len(gw.sent) == 1
    text = sink.read_text(encoding="utf-8")
    assert '"intent": "forward"' in text
    assert '"reason": "decoder"' in text


def test_mock_gateway_drives_car_client_mock():
    gw = build_gateway(
        Config({"control": {"gateway": "mock", "car": {"ttl_ms": 300}}}), echo=False
    )
    assert isinstance(gw, CarClientGateway)
    assert isinstance(gw.client, MockCarClient)

    gw.send(Command(intent="forward", label=0, confidence=0.6, timestamp=1.0))
    assert gw.sent[-1].intent == "forward"
    assert gw.results[-1]["ok"] is True

    gw.send(
        Command(
            intent="stop", label=3, confidence=0.0, timestamp=1.1, reason="safety:timeout"
        )
    )
    state = gw.client.state()
    assert state["stopped"] is True
    assert state["last_stop_reason"] == "safety:timeout"
    gw.close()


@pytest.mark.parametrize("kind", ["serial", "ros2", "unknown"])
def test_build_gateway_rejects_serial_downlink(kind):
    cfg = Config({"control": {"gateway": kind, "serial": {"port": "/dev/ttyUSB0", "baud": 115200}}})
    with pytest.raises(ValueError, match="仅支持 log/mock/http"):
        build_gateway(cfg)


def test_http_gateway_requires_explicit_real_send():
    cfg = Config(
        {"control": {"gateway": "http", "car": {"base_url": "http://192.168.4.1", "token": "k"}}}
    )
    with pytest.raises(ValueError, match="allow_real_send"):
        build_gateway(cfg)


def test_http_gateway_allows_loopback():
    cfg = Config(
        {"control": {"gateway": "http", "car": {"base_url": "http://127.0.0.1:8099", "token": "k"}}}
    )
    gw = build_gateway(cfg, echo=False)
    assert isinstance(gw, CarClientGateway)
    assert gw.client.base_url == "http://127.0.0.1:8099"
    gw.close()


def test_control_source_has_no_serial_send_path():
    """回归保护：控制层（含 carapi 子包）不得导入 pyserial 或构造串口写口。"""
    forbidden = [re.compile(r"^\s*import\s+serial\b", re.M), re.compile(r"^\s*from\s+serial\s+import", re.M)]
    files = list(CONTROL_DIR.rglob("*.py"))
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        for pattern in forbidden:
            assert not pattern.search(text), f"{path.name} 出现串口导入"
        assert "serial.Serial(" not in text, f"{path.name} 出现串口写口构造"


def test_firmware_serial_channel_defaults_off():
    """固件串口指令通道默认编译关闭（需显式 -DSERIAL_API_ENABLED=1）。"""
    lines = (ROOT / "firmware" / "esp32-car" / "platformio.ini").read_text(encoding="utf-8").splitlines()
    flags = [line.strip() for line in lines if not line.lstrip().startswith(";")]
    assert "-DSERIAL_API_ENABLED=0" in flags
    assert not any("-DSERIAL_API_ENABLED=1" in line for line in flags)


def test_no_pyserial_dependency_declared():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "pyserial" not in pyproject
