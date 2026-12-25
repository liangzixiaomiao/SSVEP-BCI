"""LSL 采集源：默认流名、末尾 TRIG 剥离与通道数一致性（用假 pylsl，不依赖硬件）。"""

from __future__ import annotations

import sys

import numpy as np
import pytest

from ssvep.realtime.sources import LSLSource


class _FakeDesc:
    def __init__(self, xml: str) -> None:
        self._xml = xml

    def xml(self) -> str:
        return self._xml


class _FakeInfo:
    def __init__(self, n_channels: int, labels: list[str] | None = None, srate: float = 10.0) -> None:
        self._n_channels = n_channels
        self._labels = labels
        self._srate = srate

    def channel_count(self) -> int:
        return self._n_channels

    def nominal_srate(self) -> float:
        return self._srate

    def desc(self):
        if self._labels is None:
            return None
        channels = "".join(f"<channel><label>{label}</label></channel>" for label in self._labels)
        return _FakeDesc(f"<desc><channels>{channels}</channels></desc>")


class _FakeInlet:
    def __init__(self, info: _FakeInfo, chunks: list[np.ndarray]) -> None:
        self._info = info
        self._chunks = list(chunks)

    def info(self) -> _FakeInfo:
        return self._info

    def pull_chunk(self, timeout: float, max_samples: int):
        if not self._chunks:
            return [], []
        chunk = self._chunks.pop(0)
        return chunk[:max_samples].tolist(), [0.0] * len(chunk[:max_samples])


class _FakePylsl:
    def __init__(self, info: _FakeInfo, chunks: list[np.ndarray]) -> None:
        self.info = info
        self.chunks = chunks
        self.requests: list[tuple[str, str, float]] = []
        self.inlet: _FakeInlet | None = None

    def resolve_byprop(self, prop: str, value: str, timeout: float = 0.0):
        self.requests.append((prop, value, timeout))
        return [object()]

    def StreamInlet(self, stream, max_buflen: int = 360):
        self.inlet = _FakeInlet(self.info, self.chunks)
        return self.inlet


def _chunks(n_samples: int = 10, n_channels: int = 5) -> list[np.ndarray]:
    return [np.arange(n_samples * n_channels, dtype=float).reshape(n_samples, n_channels)]


def _source(fake: _FakePylsl, **kwargs) -> LSLSource:
    return LSLSource(pylsl_module=fake, **kwargs)


def test_default_stream_name_is_bhb_eeg():
    fake = _FakePylsl(_FakeInfo(5, ["P3", "P4", "O1", "O2", "TRIG"]), _chunks())
    source = _source(fake)
    assert fake.requests[0][:2] == ("name", "BHB-EEG")
    assert source.srate == 10.0


def test_trailing_trigger_channel_stripped_by_label():
    info = _FakeInfo(5, ["P3", "P4", "O1", "O2", "TRIG"])
    source = _source(_FakePylsl(info, _chunks()))
    assert source.n_channels_raw == 5
    assert source.n_channels == 4
    assert source.drop_trigger is True
    assert source.ch_names == ["P3", "P4", "O1", "O2"]

    assert source.read_until(10)
    window = source.window(0, 10)
    assert window is not None and window.shape == (4, 10)
    # 只剩前 4 列（EEG），TRIG 列不能进环形缓冲
    assert np.allclose(window[:, 0], [0, 1, 2, 3])
    assert np.allclose(window[:, -1], [45, 46, 47, 48])


def test_keeps_all_channels_when_last_label_not_trigger():
    info = _FakeInfo(5, ["P3", "P4", "O1", "O2", "Cz"])
    source = _source(_FakePylsl(info, _chunks()))
    assert source.drop_trigger is False
    assert source.n_channels == 5
    source.read_until(10)
    window = source.window(0, 10)
    assert window is not None and window.shape == (5, 10)
    assert np.allclose(window[-1, 0], 4.0)


def test_strips_last_channel_without_descriptor():
    info = _FakeInfo(5, labels=None)
    source = _source(_FakePylsl(info, _chunks()))
    assert source.ch_names is None
    assert source.drop_trigger is True
    assert source.n_channels == 4


def test_strip_can_be_disabled():
    info = _FakeInfo(5, ["P3", "P4", "O1", "O2", "TRIG"])
    source = _source(_FakePylsl(info, _chunks()), strip_trigger=False)
    assert source.drop_trigger is False
    assert source.n_channels == 5


def test_channel_count_change_is_rejected():
    info = _FakeInfo(5, ["P3", "P4", "O1", "O2", "TRIG"])
    source = _source(_FakePylsl(info, _chunks(n_channels=4)))
    with pytest.raises(RuntimeError, match="LSL 通道数变化"):
        source.read_until(10)


def test_missing_stream_raises():
    class _NoStream(_FakePylsl):
        def resolve_byprop(self, prop: str, value: str, timeout: float = 0.0):
            return []

    with pytest.raises(RuntimeError, match="未找到 LSL 流"):
        _source(_NoStream(_FakeInfo(5, ["P3", "P4", "O1", "O2", "TRIG"]), _chunks()))


def test_missing_pylsl_dependency_raises(monkeypatch):
    monkeypatch.setitem(sys.modules, "pylsl", None)
    with pytest.raises(ImportError, match="pylsl"):
        LSLSource()
