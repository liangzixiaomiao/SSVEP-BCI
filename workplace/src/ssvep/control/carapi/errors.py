"""主机侧异常类型。"""

from __future__ import annotations

from typing import Any, Dict, Optional


class CarApiError(RuntimeError):
    """协议错误（设备返回 ok=false）或主机侧链路错误。"""

    def __init__(
        self,
        code: str,
        message: str = "",
        http_status: int = 400,
        response: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(f"[{code}] {message}" if message else f"[{code}]")
        self.code = code
        self.message = message
        self.http_status = http_status
        self.response = response or {}


class CarAuthError(CarApiError):
    def __init__(self, message: str = "鉴权失败", response=None):
        super().__init__("unauthorized", message, 401, response)


class CarTransportError(CarApiError):
    def __init__(self, message: str = "链路错误", response=None):
        super().__init__("transport", message, 0, response)


class CarTimeoutError(CarApiError):
    def __init__(self, message: str = "请求超时", response=None):
        super().__init__("timeout", message, 0, response)


class CarProtocolError(CarApiError):
    def __init__(self, message: str = "响应格式非法", response=None):
        super().__init__("bad_response", message, 0, response)
