"""深度学习独立开关：默认关闭 / 开启但缺 torch / 开启且有（替身）模型。

CI 不安装 torch，因此“缺 torch”用 monkeypatch 替换探测函数，“有模型”用替身解码器，
三条路径都不依赖 torch。
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from ssvep import cli
from ssvep.config import load_config
from ssvep.data.base import StimulusSet
from ssvep.models import deep as deep_mod
from ssvep.models import registry
from ssvep.models.base import BaseDecoder
from ssvep.models.deep import DEEP_DISABLED_HINT, DEEP_TORCH_HINT, DeepUnavailableError

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs/default.yaml"


def _stimuli(n_classes: int = 2) -> StimulusSet:
    return StimulusSet(
        freqs=np.arange(n_classes) * 2.0 + 8.0,
        phases=np.zeros(n_classes),
        labels=[f"{8 + 2 * i}Hz" for i in range(n_classes)],
    )


class _StubDeepDecoder(BaseDecoder):
    """替身深度模型：类均值最近邻，只验证装配链路，不依赖 torch。"""

    name = "eegnet"
    requires_fit = True

    def fit(self, X: np.ndarray, y: np.ndarray) -> "_StubDeepDecoder":
        self.classes_ = np.unique(y)
        self.means_ = np.stack([X[y == cls].mean(axis=0) for cls in self.classes_])
        return self

    def scores(self, X: np.ndarray) -> np.ndarray:
        diff = X[:, None, :, :] - self.means_[None, :, :, :]
        return -(diff**2).sum(axis=(2, 3))


@pytest.fixture
def cli_errors(monkeypatch):
    """截获 CLI 的错误提示（logger 自带 handler，不经过 caplog）。"""
    messages: list[str] = []

    def _error(fmt, *args):
        messages.append(fmt % args if args else fmt)

    monkeypatch.setattr(cli.logger, "error", _error)
    return messages


# ---------------- 路径一：默认关闭 ----------------

def test_default_config_keeps_deep_disabled():
    cfg = load_config(CONFIG)
    assert cfg.get("models.deep.enabled") is False
    assert cfg.get("models.deep.weights") is None
    assert cfg.get("model.name") == "fbcca"      # 默认模型仍是免训练基线


def test_create_decoder_rejects_deep_model_when_disabled():
    with pytest.raises(DeepUnavailableError) as excinfo:
        registry.create_decoder("eegnet", _stimuli(), 250.0, {}, deep={"enabled": False})
    assert "--deep" in str(excinfo.value)


def test_cli_eegnet_fails_cleanly_when_deep_disabled(cli_errors):
    code = cli.main(["evaluate", "--config", str(CONFIG), "--model", "eegnet", "--folds", "2"])
    assert code == 2
    assert any(DEEP_DISABLED_HINT in message for message in cli_errors)


def test_deep_flag_only_toggles_switch():
    """--deep 只改开关，不动任何模型超参（正则化/训练逻辑保持配置原样）。"""
    args = cli.build_parser().parse_args(["evaluate", "--deep", "--model", "eegnet"])
    cfg = cli._resolve_config(args)
    assert cfg.get("models.deep.enabled") is True
    baseline = load_config(CONFIG, model="eegnet")
    assert cfg.get("model.params") == baseline.get("model.params")
    assert cfg.get("model.name") == "eegnet"


# ---------------- 路径二：开启但没装 torch ----------------

def test_deep_enabled_without_torch_reports_install_hint(monkeypatch, cli_errors):
    monkeypatch.setattr(deep_mod, "torch_available", lambda: False)

    with pytest.raises(DeepUnavailableError) as excinfo:
        deep_mod.ensure_available({"enabled": True})
    assert ".[deep]" in str(excinfo.value)

    code = cli.main(
        ["evaluate", "--config", str(CONFIG), "--model", "eegnet", "--deep", "--folds", "2"]
    )
    assert code == 2
    assert any(DEEP_TORCH_HINT in message for message in cli_errors)


# ---------------- 路径三：开启且模型可用（替身） ----------------

def test_create_decoder_allows_deep_model_when_enabled(monkeypatch):
    monkeypatch.setattr(deep_mod, "torch_available", lambda: True)
    monkeypatch.setattr(registry, "_deep_decoder_class", lambda name: _StubDeepDecoder)

    decoder = registry.create_decoder("eegnet", _stimuli(), 250.0, {}, deep={"enabled": True})
    assert isinstance(decoder, _StubDeepDecoder)


def test_evaluate_runs_deep_model_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(deep_mod, "torch_available", lambda: True)
    monkeypatch.setattr(registry, "_deep_decoder_class", lambda name: _StubDeepDecoder)

    code = cli.main(
        [
            "evaluate",
            "--config", str(CONFIG),
            "--model", "eegnet",
            "--deep",
            "--folds", "2",
            "--set", "dataset.params.n_trials_per_class=6",
            "--set", f"paths.outputs={tmp_path}",
        ]
    )
    assert code == 0
    metrics = sorted((tmp_path / "runs").glob("*/metrics.json"))
    assert len(metrics) == 1
    report = json.loads(metrics[0].read_text(encoding="utf-8"))
    assert report["model"] == "eegnet"
    assert report["n_trials"] == 24
    assert 0.0 <= report["accuracy"] <= 1.0


def test_compare_runs_deep_model_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(deep_mod, "torch_available", lambda: True)
    monkeypatch.setattr(registry, "_deep_decoder_class", lambda name: _StubDeepDecoder)

    code = cli.main(
        [
            "compare",
            "--config", str(CONFIG),
            "--models", "cca,eegnet",
            "--deep",
            "--folds", "2",
            "--tag", "deep_switch",
            "--set", "dataset.params.n_trials_per_class=6",
            "--set", f"paths.outputs={tmp_path}",
        ]
    )
    assert code == 0
    comparison = sorted((tmp_path / "comparisons").glob("*/comparison.json"))
    assert len(comparison) == 1
    result = json.loads(comparison[0].read_text(encoding="utf-8"))
    assert [row["model"] for row in result["models"]] == ["cca", "eegnet"]


def test_realtime_eegnet_without_weights_reports_hint(monkeypatch, cli_errors):
    monkeypatch.setattr(deep_mod, "torch_available", lambda: True)

    code = cli.main(
        [
            "realtime",
            "--config", str(CONFIG),
            "--model", "eegnet",
            "--deep",
            "--no-pace",
            "--duration", "1",
        ]
    )
    assert code == 2
    assert any("--weights" in message for message in cli_errors)


def test_realtime_weights_rejected_for_non_deep_model(cli_errors):
    code = cli.main(
        ["realtime", "--config", str(CONFIG), "--weights", "x.pt", "--no-pace", "--duration", "1"]
    )
    assert code == 2
    assert any("只用于深度模型" in message for message in cli_errors)
