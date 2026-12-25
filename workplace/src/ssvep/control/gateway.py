"""指令网关：log（只记录）/ mock（CarClient 进程内设备）/ http（CarClient HTTP）。

串口通道保持关闭：本模块不导入 pyserial，也不提供任何串口写口，
`build_gateway()` 对 serial / ros2 直接抛错。真实硬件下发默认关闭：
- ``gateway=mock`` 只在进程内模拟，不产生任何网络 IO；
- ``gateway=http`` 仅当 ``control.car.base_url`` 为环回地址，或经报备用户确认后
  显式设置 ``control.car.allow_real_send=true`` 时才允许构造。

安全边界：网关只负责“协议封装 + 下发/记录”，不做解码与防抖；
设备侧自带 TTL/看门狗停车，控制层的 ``SafetySupervisor`` 负责超时与低置信度停车。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from ..utils import get_logger
from .carapi import ACTIONS, CarClient, make_client
from .commands import Command

logger = get_logger("control.gateway")

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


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


class CarClientGateway:
    """把语义指令转成 CarClient 调用：stop 走最高优先级停车，其余走离散 action。

    - 只允许 ``ACTIONS``（forward/left/right/stop）内的意图，越界直接拒绝；
    - 任何下发异常先尝试 ``stop_safe()`` 再抛出，避免“带着最后一条运动指令继续跑”；
    - ``sent`` 保留语义指令序列，``results`` 记录设备响应用于端到端断言。
    """

    def __init__(
        self,
        client: CarClient,
        echo: bool = True,
        sink: str | Path | None = None,
        action_duration_ms: int = 400,
    ) -> None:
        self.client = client
        self.echo = bool(echo)
        self.action_duration_ms = int(action_duration_ms)
        self.sent: list[Command] = []
        self.results: list[dict[str, Any]] = []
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
                "下发 | intent=%-7s label=%d conf=%.2f t=%.2fs reason=%s",
                command.intent,
                command.label,
                command.confidence,
                command.timestamp,
                command.reason,
            )

        try:
            if command.intent == "stop":
                response = self.client.stop(reason=str(command.reason)[:32])
            elif command.intent in ACTIONS:
                response = self.client.action(
                    command.intent, duration_ms=self.action_duration_ms
                )
            else:
                raise ValueError(
                    f"指令 {command.intent!r} 不在协议动作 {ACTIONS} 内，拒绝下发"
                )
        except Exception:
            logger.exception("下发失败，触发兜底停车 | intent=%s", command.intent)
            self.client.stop_safe("gateway_error")
            raise

        self.results.append(
            {
                "seq": int(getattr(response, "seq", -1)),
                "intent": command.intent,
                "ok": bool(response.ok),
                "code": str(response.code),
                "reason": command.reason,
            }
        )

    def close(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None
        self.client.close()


def _is_loopback(url: str) -> bool:
    host = urlsplit(url if "://" in url else f"http://{url}").hostname
    return str(host).lower() in _LOOPBACK_HOSTS


def build_gateway(cfg: Any, echo: bool = True, sink: str | Path | None = None) -> CommandGateway:
    """按配置构造网关；串口/ROS2 在本阶段一律拒绝，真实下发需显式放开。"""
    kind = str(cfg.get("control.gateway", "log")).lower()
    if kind == "log":
        return LogGateway(sink=sink, echo=echo)

    car = cfg.get("control.car", {}) or {}
    ttl_ms = int(car.get("ttl_ms", 300))
    action_duration_ms = int(car.get("action_duration_ms", 400))

    if kind == "mock":
        client = make_client("mock", ttl_ms=ttl_ms)
        return CarClientGateway(
            client, echo=echo, sink=sink, action_duration_ms=action_duration_ms
        )

    if kind == "http":
        base_url = str(car.get("base_url", "") or "")
        if not base_url:
            raise ValueError("control.gateway=http 需要配置 control.car.base_url")
        if not (bool(car.get("allow_real_send", False)) or _is_loopback(base_url)):
            raise ValueError(
                "control.gateway=http 默认关闭真实下发：base_url 必须为环回地址（127.0.0.1/localhost），"
                "或经项目经理报备用户确认后显式设置 control.car.allow_real_send=true"
            )
        client = make_client(
            "http",
            base_url=base_url,
            token=str(car.get("token", "")),
            ttl_ms=ttl_ms,
            timeout_s=float(car.get("timeout_s", 0.5)),
            retries=int(car.get("retries", 0)),
        )
        return CarClientGateway(
            client, echo=echo, sink=sink, action_duration_ms=action_duration_ms
        )

    raise ValueError(
        f"control.gateway={kind} 在本阶段不可用：仅支持 log/mock/http，串口通道保持关闭。"
        "真实串口/ROS2 下发需经项目经理报备用户确认后单独接入。"
    )
