"""环形缓冲区：在线采集与滑动窗口解码的解耦点。"""

from __future__ import annotations

import numpy as np


class RingBuffer:
    """按通道保存最近 N 个样点，支持按绝对样点下标读取。"""

    def __init__(self, n_channels: int, capacity: int):
        if capacity <= 0:
            raise ValueError("capacity 必须为正")
        self.n_channels = int(n_channels)
        self.capacity = int(capacity)
        self._data = np.zeros((self.n_channels, self.capacity), dtype=np.float64)
        self.n_pushed = 0  # 已写入的绝对样点数

    def push(self, chunk: np.ndarray) -> None:
        chunk = np.asarray(chunk, dtype=np.float64)
        if chunk.ndim != 2 or chunk.shape[0] != self.n_channels:
            raise ValueError(f"chunk 形状应为 ({self.n_channels}, n)，实际 {chunk.shape}")
        n = chunk.shape[1]
        if n >= self.capacity:
            self._data[:] = chunk[:, -self.capacity :]
            self.n_pushed += n
            return
        start = self.n_pushed % self.capacity
        stop = start + n
        if stop <= self.capacity:
            self._data[:, start:stop] = chunk
        else:
            head = self.capacity - start
            self._data[:, start:] = chunk[:, :head]
            self._data[:, : n - head] = chunk[:, head:]
        self.n_pushed += n

    @property
    def available_start(self) -> int:
        return max(0, self.n_pushed - self.capacity)

    def get(self, start: int, stop: int) -> np.ndarray | None:
        """读取绝对区间 [start, stop)，已被覆盖则返回 None。"""
        if start < self.available_start or stop > self.n_pushed or stop <= start:
            return None
        indices = np.arange(start, stop) % self.capacity
        return self._data[:, indices].copy()
