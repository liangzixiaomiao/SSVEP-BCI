"""HTTP/JSON 客户端实现（仅标准库 urllib，无第三方依赖）。"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple

from .client import CarClient, SeqSource
from .errors import CarApiError, CarAuthError, CarTimeoutError, CarTransportError, CarProtocolError
from .protocol import ERROR_HTTP_STATUS, Command, Response

_DEFAULT_PORTS = {"http": 80, "https": 443}


class HttpCarClient(CarClient):
    """通过 HTTP/1.1 访问 ESP32 小车。

    参数：
        base_url: 例如 ``http://192.168.4.1`` 或 ``http://car.local:8080``
        token:    设备 `X-Car-Key`，与固件 secrets 中 `API_KEY` 一致
        timeout_s: 单次请求超时（秒）
        retries:  幂等重试次数（同 seq 重发，设备侧去重）
    """

    def __init__(
        self,
        base_url: str,
        token: str = "",
        ttl_ms: int = 300,
        timeout_s: float = 0.5,
        retries: int = 2,
        seq_source: Optional[SeqSource] = None,
        backoff_s: float = 0.05,
    ):
        super().__init__(ttl_ms=ttl_ms, seq_source=seq_source, timeout_s=timeout_s, retries=retries)
        if not base_url.startswith(("http://", "https://")):
            base_url = "http://" + base_url
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.backoff_s = backoff_s
        self.stats: Dict[str, Any] = {
            "requests": 0,
            "retries": 0,
            "errors": 0,
            "last_latency_ms": 0.0,
            "max_latency_ms": 0.0,
        }

    # ---------------------------------------------------------------- HTTP

    def _http(
        self, method: str, path: str, body: Optional[Dict[str, Any]] = None, auth: bool = True
    ) -> Tuple[int, Dict[str, Any]]:
        url = f"{self.base_url}{path}"
        data = None
        headers = {"Accept": "application/json", "Connection": "close"}
        if body is not None:
            data = json.dumps(body, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if auth and self.token:
            headers["X-Car-Key"] = self.token

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                raw = resp.read()
                status = resp.status
        except urllib.error.HTTPError as exc:  # 4xx/5xx 也带 JSON body
            raw = exc.read()
            status = exc.code
        except (socket.timeout, TimeoutError) as exc:
            raise CarTimeoutError(f"请求 {path} 超时（{self.timeout_s}s）") from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise CarTimeoutError(f"请求 {path} 超时（{self.timeout_s}s）") from exc
            raise CarTransportError(f"无法连接 {url}: {reason}") from exc
        except OSError as exc:
            raise CarTransportError(f"链路异常 {url}: {exc}") from exc
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            self.stats["last_latency_ms"] = round(elapsed_ms, 2)
            self.stats["max_latency_ms"] = max(self.stats["max_latency_ms"], round(elapsed_ms, 2))

        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CarProtocolError(f"{path} 返回非 JSON（HTTP {status}）") from exc
        if not isinstance(payload, dict):
            raise CarProtocolError(f"{path} 返回非对象 JSON")
        return status, payload

    def _http_with_retry(
        self, method: str, path: str, body: Optional[Dict[str, Any]] = None, auth: bool = True
    ) -> Tuple[int, Dict[str, Any]]:
        last_exc: Optional[Exception] = None
        for attempt in range(self.retries + 1):
            self.stats["requests"] += 1
            try:
                status, payload = self._http(method, path, body, auth)
                if status >= 500 and attempt < self.retries:
                    self.stats["retries"] += 1
                    time.sleep(self.backoff_s * (2**attempt))
                    continue
                return status, payload
            except CarAuthError:
                raise
            except (CarTimeoutError, CarTransportError) as exc:
                last_exc = exc
                self.stats["errors"] += 1
                if attempt < self.retries:
                    self.stats["retries"] += 1
                    time.sleep(self.backoff_s * (2**attempt))
                    continue
                raise
        raise last_exc if last_exc else CarTransportError("未知链路错误")

    @staticmethod
    def _to_response(status: int, payload: Dict[str, Any]) -> Response:
        resp = Response.from_dict(payload, http_status=status)
        if not resp.ok:
            code = resp.code or f"http_{status}"
            resp.code = code
            if code in ERROR_HTTP_STATUS and ERROR_HTTP_STATUS[code] == 0:
                resp.http_status = 400
        return resp

    # ---------------------------------------------------------------- 指令

    def _send(self, cmd: Command) -> Response:
        body = cmd.to_dict()
        try:
            status, payload = self._http_with_retry("POST", "/api/v1/command", body)
        except CarApiError as exc:
            if exc.code == "unauthorized":
                raise CarAuthError(exc.message, exc.response) from exc
            raise
        resp = self._to_response(status, payload)
        return self._check(resp)

    def _get(self, path: str, auth: bool = True) -> Dict[str, Any]:
        status, payload = self._http_with_retry("GET", path, None, auth)
        resp = self._to_response(status, payload)
        self._check(resp)
        return dict(resp.data or {})

    def _post(self, path: str, body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        status, payload = self._http_with_retry("POST", path, body)
        resp = self._to_response(status, payload)
        self._check(resp)
        return dict(resp.data or {})

    def _health(self) -> Dict[str, Any]:
        return self._get("/api/v1/health", auth=False)

    def _state(self) -> Dict[str, Any]:
        return self._get("/api/v1/state")

    def _get_config(self) -> Dict[str, Any]:
        data = self._get("/api/v1/config")
        return dict(data.get("config") or data)

    # ---------------------------------------------------------------- 快速路径

    def drive_fast(self, linear: float, angular: float) -> Response:
        """走 `/api/v1/drive` 专用端点（语义等价，便于压测对比）。"""
        body = {
            "v": 1,
            "seq": self.seqs.next(),
            "type": "drive",
            "ttl_ms": self.ttl_ms,
            "params": {"linear": max(-1.0, min(1.0, float(linear))), "angular": max(-1.0, min(1.0, float(angular)))},
        }
        return self._check(self._to_response(*self._http_with_retry("POST", "/api/v1/drive", body)))

    def stop_fast(self, reason: str = "host_stop") -> Response:
        body = {"v": 1, "seq": self.seqs.next(), "type": "stop", "params": {"reason": reason}}
        return self._check(self._to_response(*self._http_with_retry("POST", "/api/v1/stop", body)))
