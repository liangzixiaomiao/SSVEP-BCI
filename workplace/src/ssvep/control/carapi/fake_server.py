"""本地假服务器：用 `DeviceModel` 提供真实 HTTP/JSON 端点，供主机客户端联调与测试。

与 ESP32 固件的端点、鉴权、错误码保持一致，但**不接触任何真实硬件**。
"""

from __future__ import annotations

import json
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional, Tuple

from .device_model import DeviceConfig, DeviceModel
from .protocol import ERROR_HTTP_STATUS, MAX_BODY_BYTES, PROTOCOL_VERSION, Response

API_PREFIX = "/api/v1"


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "FakeCarServer/0.1"

    # ---------------------------------------------------------------- 工具

    @property
    def app(self) -> "LocalFakeCarServer":
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: Any) -> None:  # 静默
        if self.app.verbose:
            super().log_message(fmt, *args)

    def _read_body(self) -> Tuple[Optional[bytes], Optional[Response]]:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY_BYTES:
            return None, Response(ok=False, code="too_large", error="body 超过 1024 字节", http_status=413)
        return self.rfile.read(length) if length else b"", None

    def _auth_ok(self) -> bool:
        token = self.app.token
        if not token:
            return True
        header = self.headers.get("X-Car-Key") or ""
        if not header:
            auth = self.headers.get("Authorization") or ""
            if auth.lower().startswith("bearer "):
                header = auth[7:].strip()
        return header == token

    def _write(self, resp: Response, status: Optional[int] = None) -> None:
        body = json.dumps(resp.to_dict(), separators=(",", ":")).encode("utf-8")
        try:
            self.send_response(status or resp.http_status or 200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # 客户端超时/主动断开属正常现象（延迟注入测试会触发）
            self.close_connection = True

    def _guard(self) -> bool:
        """模拟网络质量：延迟 / 丢包（直接断开，客户端会看到 transport 错误）。"""
        if self.app.latency_ms:
            time.sleep(self.app.latency_ms / 1000.0)
        if self.app.drop_rate and random.random() < self.app.drop_rate:
            self.app.counters["dropped"] += 1
            self.close_connection = True
            try:
                self.wfile.flush()
                self.connection.close()
            except OSError:
                pass
            return False
        return True

    # ---------------------------------------------------------------- 方法分发

    def do_GET(self) -> None:  # noqa: N802
        if not self._guard():
            return
        path = self.path.split("?")[0]
        if path == f"{API_PREFIX}/health":
            self._write(Response(ok=True, data=self.app.snapshot("health")))
            return
        if not self._auth_ok():
            self._write(Response(ok=False, code="unauthorized", error="缺少或错误的 X-Car-Key", http_status=401))
            return
        if path == f"{API_PREFIX}/state":
            self._write(Response(ok=True, data=self.app.snapshot("state")))
            return
        if path == f"{API_PREFIX}/config":
            self._write(Response(ok=True, data={"config": self.app.snapshot("config")}))
            return
        self._write(Response(ok=False, code="bad_request", error=f"未知端点 GET {path}", http_status=404))

    def do_POST(self) -> None:  # noqa: N802
        if not self._guard():
            return
        path = self.path.split("?")[0]
        raw, err = self._read_body()
        if err is not None:
            self._write(err)
            return
        if not self._auth_ok():
            self._write(Response(ok=False, code="unauthorized", error="缺少或错误的 X-Car-Key", http_status=401))
            return

        if path == f"{API_PREFIX}/config":
            self._write(self.app.handle_config(raw or b"{}"))
            return
        if path == f"{API_PREFIX}/stop":
            self._write(self.app.handle_command(raw or b"", default_type="stop"))
            return
        if path == f"{API_PREFIX}/drive":
            self._write(self.app.handle_command(raw or b"", default_type="drive"))
            return
        if path == f"{API_PREFIX}/command":
            self._write(self.app.handle_command(raw or b"", default_type=None))
            return
        self._write(Response(ok=False, code="bad_request", error=f"未知端点 POST {path}", http_status=404))


class LocalFakeCarServer:
    """可执行本地假小车。默认监听 127.0.0.1 随机端口。"""

    def __init__(
        self,
        config: Optional[DeviceConfig] = None,
        token: str = "dev-token",
        host: str = "127.0.0.1",
        port: int = 0,
        latency_ms: int = 0,
        drop_rate: float = 0.0,
        tick_ms: int = 20,
        verbose: bool = False,
    ):
        self.model = DeviceModel(config)
        self.token = token
        self.host = host
        self.port = port
        self.latency_ms = max(0, int(latency_ms))
        self.drop_rate = max(0.0, min(1.0, drop_rate))
        self.tick_ms = tick_ms
        self.verbose = verbose
        self.counters: Dict[str, int] = {"dropped": 0, "requests": 0}
        self._config_seq = 0
        self._lock = threading.RLock()
        self._t0 = time.monotonic()
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._tick_thread: Optional[threading.Thread] = None
        self._running = False

    # ---------------------------------------------------------------- 生命周期

    def start(self) -> "LocalFakeCarServer":
        self._httpd = ThreadingHTTPServer((self.host, self.port), _Handler)
        self._httpd.daemon_threads = True
        self._httpd.app = self  # type: ignore[attr-defined]
        self.port = self._httpd.server_address[1]
        self._running = True
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="fake-car-http", daemon=True)
        self._thread.start()
        self._tick_thread = threading.Thread(target=self._tick_loop, name="fake-car-tick", daemon=True)
        self._tick_thread.start()
        return self

    def stop(self) -> None:
        self._running = False
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        for th in (self._thread, self._tick_thread):
            if th is not None:
                th.join(timeout=2.0)
        self._thread = None
        self._tick_thread = None

    def __enter__(self) -> "LocalFakeCarServer":
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.stop()

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def now_ms(self) -> int:
        return int((time.monotonic() - self._t0) * 1000)

    def _tick_loop(self) -> None:
        while self._running:
            with self._lock:
                self.model.tick(self.now_ms())
            time.sleep(self.tick_ms / 1000.0)

    # ---------------------------------------------------------------- 处理

    def snapshot(self, kind: str) -> Dict[str, Any]:
        with self._lock:
            self.model.tick(self.now_ms())
            if kind == "health":
                return self.model.health()
            if kind == "state":
                return self.model.state()
            return self.model.cfg.to_dict()

    def handle_command(self, raw: bytes, default_type: Optional[str]) -> Response:
        self.counters["requests"] += 1
        if not raw.strip():
            if default_type == "stop":
                raw = json.dumps(
                    {"v": PROTOCOL_VERSION, "seq": 0, "type": "stop", "params": {"reason": "empty_body"}}
                ).encode()
            else:
                return Response(ok=False, code="bad_request", error="请求体为空", http_status=400)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return Response(ok=False, code="bad_request", error="JSON 解析失败", http_status=400)
        if isinstance(payload, dict) and default_type and "type" not in payload:
            payload["type"] = default_type
        with self._lock:
            resp = self.model.process(payload, self.now_ms())
        status = ERROR_HTTP_STATUS.get(resp.code, resp.http_status or 200)
        resp.http_status = status if not resp.ok else 200
        return resp

    def handle_config(self, raw: bytes) -> Response:
        self.counters["requests"] += 1
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError):
            return Response(ok=False, code="bad_request", error="JSON 解析失败", http_status=400)
        if not isinstance(payload, dict):
            return Response(ok=False, code="bad_request", error="必须为 JSON 对象", http_status=400)
        if "params" not in payload:  # 允许直接 {"patch":{...}} 或裸配置
            patch = payload.get("patch", payload)
            self._config_seq = max(self._config_seq + 1, self.model.last_seq + 1)
            payload = {
                "v": PROTOCOL_VERSION,
                "seq": self._config_seq,
                "type": "config.set",
                "params": {"patch": patch},
            }
        with self._lock:
            resp = self.model.process(payload, self.now_ms())
        resp.http_status = 200 if resp.ok else ERROR_HTTP_STATUS.get(resp.code, 400)
        return resp
