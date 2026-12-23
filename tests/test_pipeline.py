"""端到端冒烟：合成数据 -> 预处理 -> CCA/TRCA -> 指标。"""

from __future__ import annotations

import numpy as np

from ssvep.config import Config
from ssvep.data.synthetic import SyntheticAdapter
from ssvep.evaluation.metrics import accuracy, itr_bits_per_minute
from ssvep.models.cca import CCADecoder
from ssvep.models.trca import TRCADecoder
from ssvep.preprocess.pipeline import preprocess_recording


def _make_epochs(n_trials_per_class: int = 8, snr_db: float = -6.0):
    cfg = Config(
        {
            "preprocess": {
                "notch_hz": 50.0,
                "bandpass_hz": [6.0, 90.0],
                "tmin": 0.14,
                "tmax": 2.14,
                "detrend": True,
                "normalize": True,
            }
        }
    )
    recording = SyntheticAdapter().load(
        n_trials_per_class=n_trials_per_class, snr_db=snr_db, seed=7
    )
    return preprocess_recording(recording, cfg)


def test_epoch_shapes():
    epochs = _make_epochs(n_trials_per_class=3)
    assert epochs.X.ndim == 3
    assert len(epochs) == 12
    assert epochs.X.shape[-1] == int(round(2.0 * epochs.srate))
    assert np.isfinite(epochs.X).all()


def test_cca_above_chance():
    epochs = _make_epochs()
    decoder = CCADecoder(epochs.stimuli, epochs.srate, n_harmonics=5)
    pred = decoder.predict(epochs.X)
    assert accuracy(epochs.y, pred) >= 0.7


def test_trca_fit_and_predict():
    epochs = _make_epochs()
    decoder = TRCADecoder(epochs.stimuli, epochs.srate)
    decoder.fit(epochs.X, epochs.y)
    pred = decoder.predict(epochs.X)
    assert accuracy(epochs.y, pred) >= 0.9


def test_itr_bounds():
    assert itr_bits_per_minute(1.0, 4, 2.0) == 60.0
    assert itr_bits_per_minute(0.25, 4, 2.0) == 0.0
    assert itr_bits_per_minute(0.0, 4, 2.0) == 0.0
