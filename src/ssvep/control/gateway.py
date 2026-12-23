"""指令网关：本阶段只有 mock/log 两种实现，不存在任何真实串口发送路径。

设计约束（与阶段目标一致）：
- 默认 ``log``：只记录指令，不下发到任何硬件；
- 本模块**不导入** pyserial，也不提供 ``serial.Serial`` 之类的写口；
- 真实小车下发需另行评审与用户确认，届时以独立模块接入，不在本阶段代码内。

安全边界：网关只负责“记录/下发 + 协议封装”，不做解码与防抖；
执行端必须自带超时停车/急停，控制层不承诺安全兜底。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol

from ..utils import get_logger
from .commands import Command

logger = get_logger("control.gateway")


class CommandGateway(Protocol):
    def send(self, command: Command) -> None:
        ...

    def close(self) -> None:
        ...


class LogGateway:
    """仅记录指令的网关（mock）：内存留痕 + 可选 JSONL 落盘，用于离线联调与延迟测量。"""

    def __init__(self, sink: str | Path | None = None, echo: bool = True) -> None:
        self.sent: list[Command] = []
        self.echo = bool(echo)
        self.sink = Path(sink) if sink is not None else None
        self._fh = None
        if self.sink is not None:
            self.sink.parent.mkdir(parents=True, exist_ok=True)
            self._fh = self.sink.open("a", encoding="utf-8")

    def send(self, command: Command) -> None:
        self.sent.append(command)
        if self._fh is not None:
            self._fh.write(json.dumps(command.to_dict(), ensure_ascii=False) + "\n")
            self._fh.flush()
        if self.echo:
            logger.info(
                "指令 | intent=%-7s label=%d conf=%.2f t=%.2fs reason=%s",
                command.intent,
                command.label,
                command.confidence,
                command.timestamp,
                command.reason,
            )

    def close(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None


def build_gateway(cfg: Any, echo: bool = True, sink: str | Path | None = None) -> CommandGateway:
    """按配置构造网关；任何真实下发类型都在此阶段被拒绝。"""
    kind = str(cfg.get("control.gateway", "log")).lower()
    if kind == "log":
        return LogGateway(sink=sink, echo=echo)
    if kind == "mock":
        return LogGateway(sink=sink, echo=False)
    raise ValueError(
        f"control.gateway={kind} 在本阶段不可用：仅支持 log/mock（模拟输出）。"
        "真实串口/ROS2 下发需经项目经理报备用户确认后单独接入。"
    )
