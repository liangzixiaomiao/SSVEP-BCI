"""回放源：分块推进、环形缓冲窗口、实时节奏（可注入假时钟）。"""

from __future__ import annotations

import numpy as np

from ssvep.data.base import RawRecording, StimulusSet
from ssvep.realtime.sources import ReplaySource


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, delay: float) -> None:
        self.slept.append(delay)
        self.now += delay


def _recording(n_samples: int = 100, srate: float = 10.0, n_channels: int = 2) -> RawRecording:
    data = np.arange(n_channels * n_samples, dtype=float).reshape(n_channels, n_samples)
    return RawRecording(
        data=data,
        srate=srate,
        ch_names=[f"ch{i}" for i in range(n_channels)],
        events=np.array([0]),
        labels=np.array([0]),
        stimuli=StimulusSet(freqs=np.array([8.0]), phases=np.array([0.0]), labels=["8Hz"]),
    )


def test_read_until_and_window_slices_exact_data():
    src = ReplaySource(_recording(), step_seconds=0.2, buffer_seconds=5.0)
    assert src.read_until(20)
    window = src.window(0, 10)
    assert window is not None and window.shape == (2, 10)
    assert window[0, 0] == 0 and window[1, 9] == 109
    assert src.window(5, 30) is None  # 终点超过已推进样点


def test_pacing_sleeps_to_match_data_time():
    clock = FakeClock()
    src = ReplaySource(
        _recording(), step_seconds=0.5, buffer_seconds=5.0, pace=True, speed=1.0,
        clock=clock.clock, sleep=clock.sleep,
    )
    src.read_until(20)  # 2 s 数据，块长 0.5 s
    assert len(clock.slept) == 4
    assert abs(sum(clock.slept) - 2.0) < 1e-6


def test_pacing_speed_scales_waiting():
    clock = FakeClock()
    src = ReplaySource(
        _recording(), step_seconds=0.5, buffer_seconds=5.0, pace=True, speed=2.0,
        clock=clock.clock, sleep=clock.sleep,
    )
    src.read_until(20)
    assert abs(sum(clock.slept) - 1.0) < 1e-6


def test_no_pacing_does_not_sleep():
    clock = FakeClock()
    src = ReplaySource(
        _recording(), step_seconds=0.5, pace=False, clock=clock.clock, sleep=clock.sleep
    )
    src.read_until(20)
    assert clock.slept == []


def test_buffer_overwrite_returns_none_for_old_windows():
    src = ReplaySource(_recording(), step_seconds=0.5, buffer_seconds=0.5)  # 容量 5 样点
    assert src.read_until(30)
    assert src.window(0, 5) is None
    assert src.window(25, 5) is not None
