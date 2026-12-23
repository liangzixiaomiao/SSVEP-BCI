"""指令防抖：抑制误触发，保证输出指令稳定、可解释。

当前策略：滑窗多数投票（N 中 M）+ 冷却时间。
后续可扩展：置信度加权、连续确认次数、空闲态检测（未注视时不出指令）。
"""

from __future__ import annotations

from collections import Counter, deque


class Debouncer:
    def __init__(self, window: int = 5, min_votes: int = 3, cooldown_seconds: float = 1.0):
        if window <= 0 or min_votes <= 0:
            raise ValueError("window/min_votes 必须为正")
        if min_votes > window:
            raise ValueError("min_votes 不能大于 window")
        self.window = int(window)
        self.min_votes = int(min_votes)
        self.cooldown_seconds = float(cooldown_seconds)
        self._votes: deque[int] = deque(maxlen=self.window)
        self._last_emit_time = float("-inf")
        self._last_emit_label: int | None = None
        self.emitted = 0

    def update(self, label: int, timestamp: float) -> int | None:
        """输入一次解码结果，返回本帧应下发的指令类别（无则 None）。"""
        self._votes.append(int(label))
        if len(self._votes) < self.min_votes:
            return None

        winner, votes = Counter(self._votes).most_common(1)[0]
        if votes < self.min_votes:
            return None
        if winner == self._last_emit_label and timestamp - self._last_emit_time < self.cooldown_seconds:
            return None

        self._last_emit_time = float(timestamp)
        self._last_emit_label = int(winner)
        self.emitted += 1
        return int(winner)

    @property
    def votes(self) -> list[int]:
        return list(self._votes)

    def reset(self) -> None:
        self._votes.clear()
        self._last_emit_time = float("-inf")
        self._last_emit_label = None
        self.emitted = 0

    def reset_votes(self) -> None:
        """清空投票窗但保留冷却状态（用于切换新的刺激试次）。"""
        self._votes.clear()
