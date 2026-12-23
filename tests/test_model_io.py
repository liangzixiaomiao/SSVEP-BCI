"""模型产物：save/load 后推理结果一致（TRCA 用 numpy，EEGNet 用 torch）。"""

from __future__ import annotations

import numpy as np
import pytest

from ssvep.data.base import StimulusSet
from ssvep.models.trca import TRCADecoder


def _data(n_classes: int = 3, n_trials: int = 6, n_channels: int = 4, n_times: int = 250):
    rng = np.random.default_rng(0)
    y = np.tile(np.arange(n_classes), n_trials // n_classes + 1)[:n_trials]
    X = rng.normal(scale=0.1, size=(n_trials, n_channels, n_times))
    t = np.arange(n_times) / 250.0
    for i, label in enumerate(y):
        X[i, label % n_channels] += np.sin(2 * np.pi * (8 + 2 * label) * t)
    stimuli = StimulusSet(
        freqs=np.arange(n_classes) * 2.0 + 8.0,
        phases=np.zeros(n_classes),
        labels=[f"{8 + 2 * i}Hz" for i in range(n_classes)],
    )
    return X, y, stimuli


def test_trca_save_load_roundtrip(tmp_path):
    X, y, stimuli = _data()
    decoder = TRCADecoder(stimuli, 250.0, reg=0.05).fit(X, y)
    path = decoder.save(tmp_path / "trca.npz")
    restored = TRCADecoder.load(path)
    assert np.allclose(decoder.scores(X), restored.scores(X))
    assert np.array_equal(decoder.predict(X), restored.predict(X))


def test_eegnet_save_load_roundtrip(tmp_path):
    pytest.importorskip("torch")
    from ssvep.models.deep.eegnet import EEGNetDecoder

    X, y, stimuli = _data(n_classes=2, n_trials=8, n_channels=3, n_times=100)
    decoder = EEGNetDecoder(stimuli, 250.0, epochs=2, batch_size=4, seed=42)
    decoder.fit(X, y)
    path = decoder.save(tmp_path / "eegnet.pt")
    restored = EEGNetDecoder.load(path)
    assert np.allclose(decoder.scores(X), restored.scores(X), atol=1e-5)
    assert np.array_equal(decoder.predict(X), restored.predict(X))
    assert restored.stimuli.labels == stimuli.labels
