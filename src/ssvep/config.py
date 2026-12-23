"""配置加载：YAML 默认配置 + 模型片段 + 命令行覆盖。

只允许通过本模块产出配置，避免超参散落在代码里。
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml


class Config:
    """支持 `a.b.c` 点号访问的嵌套配置。"""

    def __init__(self, data: dict[str, Any] | None = None, path: Path | None = None):
        self._data: dict[str, Any] = data or {}
        self.path = path

    # ---------- 读取 ----------
    def get(self, key: str, default: Any = None) -> Any:
        node: Any = self._data
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def __getitem__(self, key: str) -> Any:
        sentinel = object()
        value = self.get(key, sentinel)
        if value is sentinel:
            raise KeyError(key)
        return value

    def as_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self._data)

    # ---------- 写入 ----------
    def set(self, key: str, value: Any) -> None:
        parts = key.split(".")
        node = self._data
        for part in parts[:-1]:
            child = node.setdefault(part, {})
            if child is None:  # 允许把 null 占位项展开成字典（如 evaluation.calibration）
                child = node[part] = {}
            if not isinstance(child, dict):
                raise TypeError(f"配置项 {part} 不是字典，无法写入 {key}")
            node = child
        node[parts[-1]] = value

    def merge(self, patch: dict[str, Any]) -> "Config":
        """深合并；若片段指定了不同的 model.name / dataset.name，则整段替换对应段落。

        整段替换是为了避免上一套配置的残留参数（如合成数据的 n_classes）混进新数据集。
        """
        for section in ("model", "dataset"):
            incoming = (patch.get(section) or {}).get("name")
            current = (self._data.get(section) or {}).get("name")
            if incoming and current and incoming != current:
                self._data[section] = copy.deepcopy(patch[section])
                patch = {k: v for k, v in patch.items() if k != section}
        _deep_merge(self._data, patch)
        return self

    def merge_file(self, path: str | Path) -> "Config":
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"配置文件不存在: {path}")
        return self.merge(yaml.safe_load(path.read_text(encoding="utf-8")) or {})

    # ---------- 构造 ----------
    @classmethod
    def load(cls, path: str | Path) -> "Config":
        path = Path(path)
        return cls(yaml.safe_load(path.read_text(encoding="utf-8")) or {}, path)


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> None:
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = copy.deepcopy(value)


def apply_overrides(cfg: Config, items: list[str] | None) -> Config:
    """解析 `--set a.b=value`，值按 YAML 语法解析（列表、数字、布尔）。"""
    for item in items or []:
        key, sep, raw = item.partition("=")
        if not sep:
            raise ValueError(f"--set 参数格式应为 key=value，收到: {item}")
        cfg.set(key.strip(), yaml.safe_load(raw))
    return cfg


def _load_with_include(path: Path) -> Config:
    """支持片段通过 `include: ../default.yaml` 复用默认配置（单一默认值来源）。

    数据集片段只写“需要改的字段”，其余（seed、paths、realtime、control…）继承默认配置，
    避免每个数据集复制一份默认值后逐渐漂移。
    """
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    include = payload.pop("include", None)
    if not include:
        return Config(payload, path)

    base_path = Path(include)
    if not base_path.is_absolute() and not base_path.exists():
        base_path = path.parent / include
    if not base_path.exists():
        raise FileNotFoundError(f"{path} 的 include 目标不存在: {include}")
    cfg = Config.load(base_path)
    cfg = cfg.merge(payload)
    cfg.path = path
    return cfg


def load_config(
    path: str | Path | None = None,
    model: str | None = None,
    overrides: list[str] | None = None,
) -> Config:
    """加载默认配置，可选合并 configs/models/<model>.yaml 与命令行覆盖。"""
    config_path = Path(path or "configs/default.yaml")
    cfg = _load_with_include(config_path)

    model_name = model or cfg.get("model.name")
    if model_name:
        # 数据集片段放在 configs/datasets/ 下时，模型片段仍在 configs/models/，逐级向上找一层
        candidates = [
            config_path.parent / "models" / f"{model_name}.yaml",
            config_path.parent.parent / "models" / f"{model_name}.yaml",
        ]
        fragment = next((p for p in candidates if p.exists()), candidates[0])
        if fragment.exists():
            cfg.merge_file(fragment)
        elif model:
            raise FileNotFoundError(f"找不到模型配置片段: {fragment}")
        cfg.set("model.name", model_name)

    return apply_overrides(cfg, overrides)
