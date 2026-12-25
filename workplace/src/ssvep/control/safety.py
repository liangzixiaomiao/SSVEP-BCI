"""安全兜底：超时停车与低置信度停车。

只输出语义 ``stop`` 指令，不依赖任何硬件；状态机保证同一停滞期内只发一次 stop，
直到收到新的解码指令才解除闩锁（避免刷屏，也避免停车后误恢复运动）。

约束：
- 所有时间均为数据源时间轴（秒），与 ``Command.timestamp`` 同一口径；
- 关闭 ``enabled`` 时完全旁路，仅用于对照实验。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class SafetyEvent:
    timestamp: float     # 触发时刻（窗口结束，数据时间轴）
    reason: str          # timeout | low_confidence | stream_end
    intent: str          # 固定为 stop_intent
    gap_seconds: float   # 距上一条指令的间隔；低置信度触发时为 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SafetySupervisor:
    def __init__(
        self,
        timeout_seconds: float = 2.0,
        low_confidence: float = 0.27,
        low_conf_patience: int = 3,
        stop_intent: str = "stop",
        enabled: bool = True,
    ):
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds 必须为正")
        if low_conf_patience <= 0:
            raise ValueError("low_conf_patience 必须为正")
        self.timeout_seconds = float(timeout_seconds)
        self.low_confidence = float(low_confidence)
        self.low_conf_patience = int(low_conf_patience)
        self.stop_intent = str(stop_intent)
        self.enabled = bool(enabled)
        self.reset()

    def reset(self) -> None:
        self._streak = 0
        self._latched = False
        self._last_command_time: float | None = None
        self._last_intent: str | None = None

    # ---------- 状态更新 ----------
    def note_command(self, intent: str, timestamp: float) -> None:
        """记录一条已下发指令；stop 会保持闩锁，其他指令解除闩锁。"""
        self._last_command_time = float(timestamp)
        self._last_intent = str(intent)
        self._streak = 0
        self._latched = str(intent) == self.stop_intent

    def check_timeout(self, timestamp: float) -> SafetyEvent | None:
        """距上一条指令超过 timeout 且当前不在停车态时，返回一次 stop 事件。"""
        if not self.enabled or self._latched or self._last_command_time is None:
            return None
        if self._last_intent == self.stop_intent:
            return None
        gap = float(timestamp) - self._last_command_time
        if gap < self.timeout_seconds:
            return None
        self._latched = True
        return SafetyEvent(round(float(timestamp), 3), "timeout", self.stop_intent, round(gap, 3))

    def observe(self, confidence: float, timestamp: float) -> SafetyEvent | None:
        """连续 low_conf_patience 个窗口低于置信度门限时，返回一次 stop 事件。"""
        if not self.enabled or self._latched:
            return None
        if float(confidence) < self.low_confidence:
            self._streak += 1
        else:
            self._streak = 0
        if self._streak < self.low_conf_patience:
            return None
        self._streak = 0
        self._latched = True
        return SafetyEvent(round(float(timestamp), 3), "low_confidence", self.stop_intent, 0.0)

    def finish(self, timestamp: float) -> SafetyEvent | None:
        """数据流结束：若最后一条指令不是 stop，则补一条收尾停车。"""
        if not self.enabled or self._latched or self._last_intent in (None, self.stop_intent):
            return None
        gap = float(timestamp) - float(self._last_command_time or timestamp)
        self._latched = True
        return SafetyEvent(round(float(timestamp), 3), "stream_end", self.stop_intent, round(max(gap, 0.0), 3))
