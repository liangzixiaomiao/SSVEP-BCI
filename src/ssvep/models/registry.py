"""解码器注册表：模型名 -> 实现类，命令行与评估模块的唯一入口。"""

from __future__ import annotations

from typing import Any

from ..data.base import StimulusSet
from .base import BaseDecoder
from .cca import CCADecoder, FBCCADecoder
from .trca import TRCADecoder

DECODERS: dict[str, type[BaseDecoder]] = {
    "cca": CCADecoder,
    "fbcca": FBCCADecoder,
    "trca": TRCADecoder,
}

DEEP_MODELS = {"eegnet"}


def available_models() -> list[str]:
    return sorted([*DECODERS, *DEEP_MODELS])


def create_decoder(
    name: str, stimuli: StimulusSet, srate: float, params: dict[str, Any] | None = None
) -> BaseDecoder:
    params = params or {}
    if name in DEEP_MODELS:
        if name == "eegnet":
            from .deep.eegnet import EEGNetDecoder

            return EEGNetDecoder(stimuli, srate, **params)
        raise KeyError(f"未实现的深度模型: {name}")
    if name not in DECODERS:
        raise KeyError(f"未注册的解码器: {name}，可用: {available_models()}")
    return DECODERS[name](stimuli, srate, **params)
