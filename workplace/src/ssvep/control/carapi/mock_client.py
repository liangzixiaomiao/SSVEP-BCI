"""Mock 客户端：进程内复用 `DeviceModel`，用于无硬件联调与回放测试。"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional

from .client import CarClient, SeqSource
from .device_model import DeviceConfig, DeviceModel
from .errors import CarApiError
from .protocol import Command, Response


class MockCarClient(CarClient):
    """零网络依赖的设备模拟器。

    - 时间默认跟随 `time.monotonic()`；测试可用 `use_virtual_clock=True` + `advance(ms)` 精确控时；
    - `link_down=True` 或 `fail_next(n, code)` 可注入故障，验证客户端重试/超时逻辑。
    """

    def __init__(
        self,
        config: Optional[DeviceConfig] = None,
        ttl_ms: int = 300,
        seq_source: Optional[SeqSource] = None,
        timeout_s: float = 0.5,
        retries: int = 0,
        use_virtual_clock: bool = False,
    ):
        super().__init__(ttl_ms=ttl_ms, seq_source=seq_source, timeout_s=timeout_s, retries=retries)
        self.model = DeviceModel(config)
        self._virtual = use_virtual_clock
        self._vclock_ms = 0
        self._t0 = time.monotonic()
        self.link_down = False
        self._fail_plan: list = []
        self.stats: Dict[str, Any] = {"requests": 0, "rejected": 0}

    # ---------------------------------------------------------------- 时钟

    def now_ms(self) -> int:
        if self._virtual:
            return self._vclock_ms
        return int((time.monotonic() - self._t0) * 1000)

    def advance(self, ms: int) -> None:
        """虚拟时钟前进（仅 `use_virtual_clock=True` 生效）。"""
        if not self._virtual:
            raise RuntimeError("advance() 需要 use_virtual_clock=True")
        self._vclock_ms += int(ms)
        self.model.tick(self._vclock_ms)

    # ---------------------------------------------------------------- 故障注入

    def set_link_down(self, down: bool) -> None:
        self.link_down = down

    def fail_next(self, count: int, code: str = "transport") -> None:
        """接下来 count 次调用抛指定 code 的错误（模拟丢包/超时）。"""
        self._fail_plan.extend([code] * int(count))

    # ---------------------------------------------------------------- 指令

    def _send(self, cmd: Command) -> Response:
        self.stats["requests"] += 1
        if self.link_down:
            self.stats["rejected"] += 1
            raise CarApiError("transport", "模拟链路断开")
        if self._fail_plan:
            code = self._fail_plan.pop(0)
            self.stats["rejected"] += 1
            raise CarApiError(code, f"模拟故障 {code}")
        now = self.now_ms()
        resp = self.model.handle(cmd, now)
        if not resp.ok:
            self.stats["rejected"] += 1
        return self._check(resp)

    def _health(self) -> Dict[str, Any]:
        self.model.tick(self.now_ms())
        return self.model.health()

    def _state(self) -> Dict[str, Any]:
        self.model.tick(self.now_ms())
        return self.model.state()

    def _get_config(self) -> Dict[str, Any]:
        return self.model.cfg.to_dict()

    def close(self) -> None:
        self.model.tick(self.now_ms())
