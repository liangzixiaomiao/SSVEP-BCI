"""SSVEP 四类输出 → 小车动作的安全映射（阈值 + 连续确认 + 低置信度停车）。

本模块只做「决策」，不假设解码器实现：输入是类别索引 + 置信度，
输出是离散动作名（`forward` / `left` / `right` / `stop`）或 `None`（保持当前状态）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Sequence, Tuple

from .client import CarClient

#: 与固件 `action` 枚举一致
SSVEP_ACTIONS = ("forward", "left", "right", "stop")

#: 默认类别 → 动作（可在构造时覆盖）
DEFAULT_CLASS_MAP = {0: "forward", 1: "left", 2: "right", 3: "stop"}


@dataclass
class Decision:
    action: Optional[str]
    reason: str
    confidence: float
    confirmed: bool


class ActionMapper:
    """把逐帧分类结果变成稳定的动作指令。

    规则：
    1. `confidence < threshold` 视为「不确定」，连续 `low_conf_ms` 毫秒不确定 → 输出 `stop`；
    2. 同一类需连续 `confirm_frames` 帧才被确认（抑制抖动/眨眼伪迹）；
    3. 类别切换立即生效（安全优先：错判为 stop 无副作用）。
    """

    def __init__(
        self,
        threshold: float = 0.55,
        confirm_frames: int = 2,
        low_conf_ms: int = 350,
        class_map: Optional[Dict[int, str]] = None,
    ):
        self.threshold = float(threshold)
        self.confirm_frames = max(1, int(confirm_frames))
        self.low_conf_ms = int(low_conf_ms)
        self.class_map = dict(class_map or DEFAULT_CLASS_MAP)

        self._candidate: Optional[str] = None
        self._streak = 0
        self._last_confident_ms: Optional[int] = None
        self._current: str = "stop"
        self._low_conf_since: Optional[int] = None

    @property
    def current(self) -> str:
        return self._current

    def reset(self) -> None:
        self._candidate = None
        self._streak = 0
        self._last_confident_ms = None
        self._low_conf_since = None
        self._current = "stop"

    def update(self, class_index: int, confidence: float, now_ms: int = 0) -> Decision:
        if class_index not in self.class_map:
            raise ValueError(f"未知类别索引 {class_index}，应为 {sorted(self.class_map)}")
        conf = float(confidence)

        if conf < self.threshold:
            self._candidate = None
            self._streak = 0
            if self._low_conf_since is None:
                self._low_conf_since = now_ms
            elapsed = now_ms - self._low_conf_since if now_ms else 0
            if self._current != "stop" and elapsed >= self.low_conf_ms:
                self._current = "stop"
                return Decision("stop", "low_confidence", conf, True)
            return Decision(None, "low_confidence_hold", conf, False)

        self._low_conf_since = None
        action = self.class_map[class_index]
        self._last_confident_ms = now_ms
        if action == self._candidate:
            self._streak += 1
        else:
            self._candidate = action
            self._streak = 1
        # stop 不需要多帧确认（安全动作立即生效）
        if action == "stop" or self._streak >= self.confirm_frames:
            if action != self._current:
                self._current = action
                return Decision(action, "confirmed", conf, True)
            self._current = action
            return Decision(action, "steady", conf, True)
        return Decision(None, "confirming", conf, False)


class SSVEPCarDriver:
    """把 `ActionMapper` 接到 `CarClient` 上，并负责按需刷新指令。

    - 动作切换时立即下发；
    - 同一非 stop 动作按 `refresh_ms` 刷新（保活，避免设备 TTL 到期停车）；
    - 低置信度 → stop；
    - 任何异常都不会让车继续跑：捕获异常后调用 `stop_safe`。
    """

    def __init__(
        self,
        client: CarClient,
        mapper: Optional[ActionMapper] = None,
        refresh_ms: int = 150,
        duration_ms: int = 400,
    ):
        self.client = client
        self.mapper = mapper or ActionMapper()
        self.refresh_ms = int(refresh_ms)
        self.duration_ms = int(duration_ms)
        self._last_sent_ms = -10**9
        self._last_action: Optional[str] = None

    def step(self, class_index: int, confidence: float, now_ms: int) -> Optional[Decision]:
        decision = self.mapper.update(class_index, confidence, now_ms)
        if decision.action is None:
            return decision
        changed = decision.action != self._last_action
        due = (now_ms - self._last_sent_ms) >= self.refresh_ms
        if changed or (due and decision.action != "stop"):
            try:
                self.client.action(decision.action, duration_ms=self.duration_ms)
                self._last_sent_ms = now_ms
                self._last_action = decision.action
            except Exception:
                self.client.stop_safe("ssvep_error")
                self._last_action = "stop"
                raise
        return decision

    def emergency_stop(self, reason: str = "ssvep_estop") -> bool:
        ok = self.client.stop_safe(reason)
        self.mapper.reset()
        self._last_action = "stop"
        return ok

    def stats(self) -> Dict[str, Any]:
        return {"current": self.mapper.current, "last_action": self._last_action}


def actions_from_labels(labels: Sequence[str]) -> Tuple[str, ...]:
    """校验外部传入的类别标签顺序（例如 ['forward','left','right','stop']）。"""
    for label in labels:
        if label not in SSVEP_ACTIONS:
            raise ValueError(f"未知动作标签 {label!r}")
    return tuple(labels)
