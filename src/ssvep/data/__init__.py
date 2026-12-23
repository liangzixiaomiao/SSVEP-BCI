"""数据集注册表：新增数据格式只需在这里挂一行。"""

from __future__ import annotations

from typing import Any, Iterator

from .base import DatasetAdapter, RawRecording, StimulusSet
from .benchmark import BenchmarkAdapter
from .bhb import BHBAdapter
from .synthetic import SyntheticAdapter

ADAPTERS: dict[str, type] = {
    "synthetic": SyntheticAdapter,
    "benchmark": BenchmarkAdapter,   # 公开 Benchmark（35 被试 / 40 类 / 250 Hz）
    "bhb": BHBAdapter,               # 自采 BHB-EEGsuite 导出 v1（小样本）
}


def get_adapter(name: str) -> Any:
    if name not in ADAPTERS:
        raise KeyError(f"未注册的数据集适配器: {name}，可用: {sorted(ADAPTERS)}")
    return ADAPTERS[name]()


def _adapter_kwargs(cfg: Any) -> tuple[str, Any, dict[str, Any]]:
    dataset = cfg.get("dataset", {}) or {}
    params = dict(dataset.get("params") or {})
    root = params.pop("root", None) or cfg.get("paths.data_root")
    return str(dataset.get("name", "synthetic")), root, params


def iter_recordings(cfg: Any) -> Iterator[RawRecording]:
    """按配置逐条产出记录；多被试数据集在此处天然支持流式处理（避免整库驻留内存）。"""
    name, root, params = _adapter_kwargs(cfg)
    adapter = get_adapter(name)
    if hasattr(adapter, "iter_records"):
        yield from adapter.iter_records(root, **params)
    else:
        yield adapter.load(root, **params)


def load_recordings(cfg: Any) -> list[RawRecording]:
    """一次性取回全部记录（单被试数据集只有一条）。"""
    return list(iter_recordings(cfg))


def load_recording(cfg: Any) -> RawRecording:
    """只取第一条记录：实时回放等单流场景使用。"""
    for record in iter_recordings(cfg):
        return record
    raise FileNotFoundError("没有加载到任何记录，请检查 dataset 配置与数据目录")


__all__ = [
    "DatasetAdapter",
    "RawRecording",
    "StimulusSet",
    "ADAPTERS",
    "get_adapter",
    "iter_recordings",
    "load_recordings",
    "load_recording",
]
