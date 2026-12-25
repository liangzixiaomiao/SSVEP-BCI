"""统一客户端接口：Http 与 Mock 两种实现共享同一套语义与异常。"""

from __future__ import annotations

import itertools
import threading
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, Optional

from .errors import CarApiError
from .protocol import (
    ACTIONS,
    DEFAULT_TTL_MS,
    MAX_SEQ,
    Command,
    Response,
    build_action,
    build_config_patch,
    build_drive,
    build_ping,
    build_stop,
    clamp,
)


class SeqSource:
    """线程安全的 seq 递增器（多线程 / 多进程共用一个 client 时用）。"""

    def __init__(self, start: int = 0):
        self._counter = itertools.count(start)
        self._lock = threading.Lock()
        self._last = start - 1

    def next(self) -> int:
        with self._lock:
            seq = next(self._counter) % MAX_SEQ
            self._last = seq
            return seq

    @property
    def last(self) -> int:
        return self._last


class CarClient(ABC):
    """小车控制客户端统一接口。

    - `seq` 由客户端自动递增，调用方不需要关心；
    - 所有归一化输入在构造指令时立即钳制到 [-1,1]（或 [0,1]）；
    - 设备返回 `ok=false` 时抛 `CarApiError`（子类区分链路/超时/鉴权）。
    """

    def __init__(
        self,
        ttl_ms: int = DEFAULT_TTL_MS,
        seq_source: Optional[SeqSource] = None,
        timeout_s: float = 0.5,
        retries: int = 2,
    ):
        self.ttl_ms = int(clamp(ttl_ms, 1, 2000))
        self.seqs = seq_source or SeqSource()
        self.timeout_s = float(timeout_s)
        self.retries = max(0, int(retries))

    # ---------------------------------------------------------------- 抽象

    @abstractmethod
    def _send(self, cmd: Command) -> Response:
        """发送一条指令并返回响应；链路错误抛 CarApiError 子类。"""

    def _health(self) -> Dict[str, Any]:
        raise NotImplementedError

    def _state(self) -> Dict[str, Any]:
        raise NotImplementedError

    def _get_config(self) -> Dict[str, Any]:
        raise NotImplementedError

    def close(self) -> None:  # pragma: no cover - 子类按需实现
        pass

    # ---------------------------------------------------------------- 指令

    def drive(self, linear: float, angular: float, ttl_ms: Optional[int] = None) -> Response:
        """连续速度控制（归一化，正线性=前进，正角速度=左转）。"""
        cmd = build_drive(
            self.seqs.next(),
            clamp(float(linear)),
            clamp(float(angular)),
            ttl_ms or self.ttl_ms,
        )
        return self._send(cmd)

    def action(
        self,
        action: str,
        duration_ms: Optional[int] = None,
        speed: Optional[float] = None,
        ttl_ms: Optional[int] = None,
    ) -> Response:
        """离散动作：forward / left / right / stop。"""
        if action not in ACTIONS:
            raise ValueError(f"action 必须是 {ACTIONS} 之一，收到 {action!r}")
        cmd = build_action(
            self.seqs.next(),
            action,
            duration_ms=duration_ms,
            speed=speed,
            ttl_ms=ttl_ms or self.ttl_ms,
        )
        return self._send(cmd)

    def stop(self, reason: str = "host_stop") -> Response:
        """安全停车（幂等、最高优先级）。"""
        return self._send(build_stop(self.seqs.next(), reason))

    def stop_safe(self, reason: str = "host_stop") -> bool:
        """安全循环里使用：吞掉异常，返回是否成功送达。"""
        try:
            self.stop(reason)
            return True
        except CarApiError:
            return False

    def ping(self) -> Response:
        return self._send(build_ping(self.seqs.next()))

    def health(self) -> Dict[str, Any]:
        return self._health()

    def state(self) -> Dict[str, Any]:
        return self._state()

    def config(self) -> Dict[str, Any]:
        return self._get_config()

    def set_config(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        resp = self._send(build_config_patch(self.seqs.next(), patch))
        return dict(resp.data.get("config") or {})

    # ---------------------------------------------------------------- 上下文

    def __enter__(self) -> "CarClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # ---------------------------------------------------------------- 工具

    @staticmethod
    def _check(resp: Response) -> Response:
        if not resp.ok:
            from .errors import CarAuthError

            if resp.code == "unauthorized":
                raise CarAuthError(resp.error or "鉴权失败", resp.to_dict())
            raise CarApiError(
                resp.code or "internal",
                resp.error or "设备拒绝指令",
                resp.http_status,
                resp.to_dict(),
            )
        return resp


def make_client(
    kind: str = "http",
    base_url: str = "http://192.168.4.1",
    token: str = "",
    **kwargs: Any,
) -> CarClient:
    """工厂：`kind` 为 `http` 或 `mock`。"""
    if kind == "mock":
        from .mock_client import MockCarClient

        return MockCarClient(**kwargs)
    if kind == "http":
        from .http_client import HttpCarClient

        return HttpCarClient(base_url=base_url, token=token, **kwargs)
    raise ValueError(f"未知客户端类型 {kind!r}")


#: 供 demo / 测试注入的时钟类型
Clock = Callable[[], float]
