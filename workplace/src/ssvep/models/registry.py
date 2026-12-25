"""解码器注册表：模型名 -> 实现类，命令行与评估模块的唯一入口。"""

from __future__ import annotations

from typing import Any

from ..data.base import StimulusSet
from .base import BaseDecoder
from .cca import CCADecoder, FBCCADecoder
from .deep import DEEP_TORCH_HINT, DeepUnavailableError, ensure_available
from .trca import TRCADecoder

DECODERS: dict[str, type[BaseDecoder]] = {
    "cca": CCADecoder,
    "fbcca": FBCCADecoder,
    "trca": TRCADecoder,
}

DEEP_MODELS = {"eegnet"}


def available_models() -> list[str]:
    return sorted([*DECODERS, *DEEP_MODELS])


def _deep_decoder_class(name: str) -> type[BaseDecoder]:
    """深度模型延迟导入：未装 torch 时把 ImportError 统一成带安装提示的错误。"""
    if name == "eegnet":
        try:
            from .deep.eegnet import EEGNetDecoder
        except (ImportError, OSError) as exc:
            raise DeepUnavailableError(DEEP_TORCH_HINT) from exc
        return EEGNetDecoder
    raise KeyError(f"未实现的深度模型: {name}")


def create_decoder(
    name: str,
    stimuli: StimulusSet,
    srate: float,
    params: dict[str, Any] | None = None,
    *,
    deep: dict[str, Any] | None = None,
) -> BaseDecoder:
    """按名字构造解码器。

    `deep` 为 `models.deep` 配置段：传了就按开关校验（关闭/缺 torch 抛
    `DeepUnavailableError`），不传则视为直接调用库接口、不做开关校验。
    """
    params = params or {}
    if name in DEEP_MODELS:
        if deep is not None:
            ensure_available(deep)
        return _deep_decoder_class(name)(stimuli, srate, **params)
    if name not in DECODERS:
        raise KeyError(f"未注册的解码器: {name}，可用: {available_models()}")
    return DECODERS[name](stimuli, srate, **params)
