"""配置合并与命令行覆盖。"""

from __future__ import annotations

from pathlib import Path

from ssvep.config import load_config

ROOT = Path(__file__).resolve().parents[1]


def test_default_config_has_required_sections():
    cfg = load_config(ROOT / "configs/default.yaml")
    for key in ["dataset.name", "preprocess.bandpass_hz", "model.name", "evaluation.n_folds", "realtime.window_seconds"]:
        assert cfg.get(key) is not None, key


def test_model_fragment_switch_replaces_model_section():
    cfg = load_config(ROOT / "configs/default.yaml", model="trca")
    assert cfg.get("model.name") == "trca"
    assert cfg.get("model.params") == {"reg": 0.0}


def test_overrides_are_yaml_parsed():
    cfg = load_config(
        ROOT / "configs/default.yaml",
        overrides=["preprocess.bandpass_hz=[8, 30]", "evaluation.n_folds=2"],
    )
    assert cfg.get("preprocess.bandpass_hz") == [8, 30]
    assert cfg.get("evaluation.n_folds") == 2


def test_dataset_fragment_includes_default_and_replaces_dataset_section():
    """数据集片段通过 include 继承默认配置，dataset 段整段替换（不残留合成数据参数）。"""
    cfg = load_config(ROOT / "configs/datasets/benchmark_ssvep.yaml")
    assert cfg.get("dataset.name") == "benchmark"
    assert cfg.get("dataset.params.channels") == "occipital9"
    assert cfg.get("dataset.params.n_classes") is None      # 不残留 synthetic 的参数
    assert cfg.get("paths.outputs") == "outputs"            # 继承自 default.yaml
    assert cfg.get("model.name") == "fbcca"
    assert cfg.get("realtime.window_seconds") is not None


def test_dataset_fragment_can_switch_model():
    cfg = load_config(ROOT / "configs/datasets/benchmark_ssvep.yaml", model="trca")
    assert cfg.get("model.name") == "trca"
    assert cfg.get("model.params") == {"reg": 0.0}
