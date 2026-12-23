"""网关：本阶段只允许 log/mock，且代码中不得存在真实串口发送路径。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from ssvep.config import Config
from ssvep.control.commands import Command
from ssvep.control.gateway import LogGateway, build_gateway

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


def test_build_gateway_mock_and_log_are_both_local():
    assert isinstance(build_gateway(Config({"control": {"gateway": "log"}})), LogGateway)
    mock = build_gateway(Config({"control": {"gateway": "mock"}}))
    assert isinstance(mock, LogGateway) and mock.echo is False


@pytest.mark.parametrize("kind", ["serial", "ros2", "unknown"])
def test_build_gateway_rejects_real_downlink(kind):
    cfg = Config({"control": {"gateway": kind, "serial": {"port": "/dev/ttyUSB0", "baud": 115200}}})
    with pytest.raises(ValueError, match="仅支持 log/mock"):
        build_gateway(cfg)


def test_control_source_has_no_serial_send_path():
    """回归保护：控制层不得导入 pyserial 或构造串口写口。"""
    forbidden = [re.compile(r"^\s*import\s+serial\b", re.M), re.compile(r"^\s*from\s+serial\s+import", re.M)]
    for path in CONTROL_DIR.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for pattern in forbidden:
            assert not pattern.search(text), f"{path.name} 出现串口导入"
        assert "serial.Serial(" not in text, f"{path.name} 出现串口写口构造"


def test_no_pyserial_dependency_declared():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "pyserial" not in pyproject
