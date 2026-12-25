"""深度学习模型扩展位。

新增模型请实现 BaseDecoder 的 scores()/fit()，并在 models/registry.py 注册。

深度学习模型默认关闭（`models.deep.enabled=false`），原因是：
- 核心链路（CCA/FBCCA/TRCA）不依赖 torch，未装 torch 的环境必须能跑通全量测试；
- 深度学习只作为对照实验，默认路径上不应该被自动装配。

开关的三条路径都在这里收敛，CLI 捕获 `DeepUnavailableError` 后只打印提示并返回非零退出码：
- 关闭时选深度模型 -> 提示加 `--deep` 或改配置；
- 打开但没装 torch -> 提示 `pip install -e '.[deep]'`；
- 打开且有 torch -> 正常装配（是否可导入由 registry 的延迟导入兜底）。
"""

from __future__ import annotations

import importlib.util
from typing import Any

DEEP_DISABLED_HINT = "deep 已关闭，用 --deep 或改配置（models.deep.enabled=true）"
DEEP_TORCH_HINT = "deep 已开启，但未安装 torch：请执行 pip install -e '.[deep]'"


class DeepUnavailableError(ImportError):
    """深度模型不可用：开关关闭或缺 torch。继承 ImportError，复用 CLI 现有的错误出口。"""


def enabled(deep: dict[str, Any] | None) -> bool:
    return bool((deep or {}).get("enabled", False))


def weights_path(deep: dict[str, Any] | None) -> str | None:
    weights = (deep or {}).get("weights")
    return str(weights) if weights else None


def torch_available() -> bool:
    """只探测是否安装，不导入 torch（导入成本高且可能缺 .so）。"""
    try:
        return importlib.util.find_spec("torch") is not None
    except (ImportError, ValueError):  # 环境损坏时按未安装处理
        return False


def ensure_available(deep: dict[str, Any] | None) -> None:
    """按开关与依赖情况校验；不满足时抛 DeepUnavailableError。"""
    if not enabled(deep):
        raise DeepUnavailableError(DEEP_DISABLED_HINT)
    if not torch_available():
        raise DeepUnavailableError(DEEP_TORCH_HINT)
