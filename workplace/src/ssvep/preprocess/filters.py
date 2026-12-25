"""滤波工具：只做信号处理，不涉及分段与配置读取的副作用。"""

from __future__ import annotations

import numpy as np
from scipy.signal import butter, filtfilt, iirnotch, sosfiltfilt


def notch_filter(data: np.ndarray, srate: float, freq: float, q: float = 30.0) -> np.ndarray:
    """工频陷波；freq<=0 或超过奈奎斯特时原样返回。"""
    if not freq or freq <= 0 or freq >= srate / 2:
        return data
    b, a = iirnotch(freq / (srate / 2), q)
    return filtfilt(b, a, data, axis=-1)


def bandpass_filter(
    data: np.ndarray, srate: float, low: float, high: float, order: int = 4
) -> np.ndarray:
    """零相位 Butterworth 带通，自动收敛到合法频段。"""
    nyq = srate / 2.0
    low = max(float(low), 0.1)
    high = min(float(high), nyq * 0.95)
    if low >= high:
        raise ValueError(f"带通范围非法: [{low}, {high}]，采样率 {srate}")
    sos = butter(order, [low / nyq, high / nyq], btype="bandpass", output="sos")
    return sosfiltfilt(sos, data, axis=-1)
