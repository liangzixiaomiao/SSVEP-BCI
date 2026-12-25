"""carapi —— 通用小车控制 API（协议 v1）主机侧实现。

并入 SSVEP 工程后位于 ``ssvep.control.carapi``，仅依赖 Python 标准库（>=3.9）。
"""

from __future__ import annotations

from .client import CarClient, SeqSource, make_client
from .device_model import DeviceConfig, DeviceModel
from .errors import (
    CarApiError,
    CarAuthError,
    CarProtocolError,
    CarTimeoutError,
    CarTransportError,
)
from .http_client import HttpCarClient
from .mock_client import MockCarClient
from .protocol import (
    ACTIONS,
    DEFAULT_TTL_MS,
    MAX_TTL_MS,
    PROTOCOL_VERSION,
    Command,
    ProtocolError,
    Response,
    build_action,
    build_drive,
    build_stop,
    validate_envelope,
)
from .ssvep_mapping import ActionMapper, SSVEP_ACTIONS

__all__ = [
    "ACTIONS",
    "ActionMapper",
    "CarApiError",
    "CarAuthError",
    "CarClient",
    "CarProtocolError",
    "CarTimeoutError",
    "CarTransportError",
    "Command",
    "DEFAULT_TTL_MS",
    "DeviceConfig",
    "DeviceModel",
    "HttpCarClient",
    "MAX_TTL_MS",
    "MockCarClient",
    "PROTOCOL_VERSION",
    "ProtocolError",
    "Response",
    "SSVEP_ACTIONS",
    "SeqSource",
    "build_action",
    "build_drive",
    "build_stop",
    "make_client",
    "validate_envelope",
]

__version__ = "0.1.0"
