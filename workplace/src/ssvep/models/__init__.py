"""模型层：基线与深度学习解码器，统一 BaseDecoder 接口。"""

from .base import BaseDecoder
from .cca import CCADecoder, FBCCADecoder, cca_correlation, reference_signals
from .registry import available_models, create_decoder
from .trca import TRCADecoder

__all__ = [
    "BaseDecoder",
    "CCADecoder",
    "FBCCADecoder",
    "TRCADecoder",
    "cca_correlation",
    "reference_signals",
    "available_models",
    "create_decoder",
]
