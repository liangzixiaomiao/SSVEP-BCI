"""HTTP 客户端 + 本地假服务器集成测试（真实 socket，但无硬件）。"""

from __future__ import annotations

import json
import time
import unittest
import urllib.request

from ssvep.control.carapi.client import SeqSource
from ssvep.control.carapi.errors import CarApiError, CarAuthError, CarTimeoutError, CarTransportError
from ssvep.control.carapi.fake_server import LocalFakeCarServer
from ssvep.control.carapi.http_client import HttpCarClient

TOKEN = "test-token"

class HttpTestBase(unittest.TestCase):
    server_kwargs: dict = {}

    def setUp(self):
        self.server = LocalFakeCarServer(token=TOKEN, **self.server_kwargs).start()
        self.client = HttpCarClient(self.server.base_url, token=TOKEN, timeout_s=0.5, retries=0)

    def tearDown(self):
        self.client.close()
        self.server.stop()

class TestEndpoints(HttpTestBase):
    def test_health_without_auth(self):
        data = self.client.health()
        self.assertIn("watchdog_ms", data)
        self.assertEqual(data["mode"], "mock")

    def test_state_requires_auth(self):
        bad = HttpCarClient(self.server.base_url, token="wrong", retries=0)
        with self.assertRaises(CarAuthError) as ctx:
            bad.state()
        self.assertEqual(ctx.exception.http_status, 401)

    def test_drive_updates_state(self):
        resp = self.client.drive(0.5, -0.25)
        self.assertTrue(resp.ok)
        st = self.client.state()
        self.assertTrue(st["moving"])
        self.assertAlmostEqual(st["target_linear"], 0.225, places=3)

    def test_seq_increases(self):
        a = self.client.drive(0.1, 0.0).seq
        b = self.client.drive(0.1, 0.0).seq
        self.assertEqual(b, a + 1)

    def test_stop_idempotent(self):
        self.client.drive(0.5, 0.0)
        for _ in range(3):
            self.assertTrue(self.client.stop().ok)
        self.assertTrue(self.client.state()["stopped"])

    def test_config_roundtrip(self):
        cfg = self.client.set_config({"watchdog_ms": 600, "max_linear": 0.3})
        self.assertEqual(cfg["watchdog_ms"], 600)
        self.assertEqual(self.client.config()["max_linear"], 0.3)

    def test_config_readonly_rejected(self):
        with self.assertRaises(CarApiError) as ctx:
            self.client.set_config({"pin_ena": 2})
        self.assertEqual(ctx.exception.code, "invalid_params")
        self.assertEqual(ctx.exception.http_status, 400)

    def test_stale_seq_over_http(self):
        # 先用一个客户端把 seq 推高
        first = HttpCarClient(self.server.base_url, token=TOKEN, retries=0)
        for _ in range(3):
            first.drive(0.1, 0.0)
        stale = HttpCarClient(self.server.base_url, token=TOKEN, retries=0, seq_source=SeqSource(0))
        with self.assertRaises(CarApiError) as ctx:
            stale.drive(0.1, 0.0)
        self.assertEqual(ctx.exception.code, "stale_seq")
        self.assertEqual(ctx.exception.http_status, 409)

    def test_empty_body_stop_endpoint(self):
        req = urllib.request.Request(
            f"{self.server.base_url}/api/v1/stop",
            data=b"",
            headers={"X-Car-Key": TOKEN, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=2) as resp:
            payload = json.loads(resp.read())
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["data"]["stopped"])

    def test_unknown_endpoint(self):
        with self.assertRaises(CarApiError) as ctx:
            self.client._get("/api/v1/nope")
        self.assertEqual(ctx.exception.http_status, 404)

    def test_drive_fast_endpoint(self):
        resp = self.client.drive_fast(0.2, 0.1)
        self.assertTrue(resp.ok)
        self.assertTrue(self.client.stop_fast().ok)

    def test_ttl_expiry_over_http(self):
        self.client.drive(0.4, 0.0, ttl_ms=200)
        time.sleep(0.45)
        st = self.client.state()
        self.assertTrue(st["stopped"])
        self.assertEqual(st["last_stop_reason"], "ttl_expired")

class TestRetryAndTimeout(unittest.TestCase):
    def test_retry_on_drop_then_success(self):
        """先丢 2 个请求，第 3 次成功：客户端应自动重试。"""
        server = LocalFakeCarServer(token=TOKEN).start()
        client = HttpCarClient(server.base_url, token=TOKEN, retries=5, backoff_s=0.02)
        try:
            server.drop_rate = 1.0
            # 手动放行：先丢包 2 次后把 drop_rate 归零
            import threading

            threading.Timer(0.05, lambda: setattr(server, "drop_rate", 0.0)).start()
            resp = client.drive(0.2, 0.0)
            self.assertTrue(resp.ok)
            self.assertGreaterEqual(client.stats["retries"], 1)
        finally:
            client.close()
            server.stop()

    def test_retry_exhausted_raises_transport(self):
        server = LocalFakeCarServer(token=TOKEN, drop_rate=1.0).start()
        client = HttpCarClient(server.base_url, token=TOKEN, retries=2, backoff_s=0.01)
        try:
            with self.assertRaises(CarTransportError):
                client.drive(0.2, 0.0)
            self.assertEqual(client.stats["retries"], 2)
        finally:
            client.close()
            server.stop()

    def test_timeout_raises(self):
        server = LocalFakeCarServer(token=TOKEN, latency_ms=400).start()
        client = HttpCarClient(server.base_url, token=TOKEN, timeout_s=0.1, retries=0)
        try:
            with self.assertRaises(CarTimeoutError):
                client.state()
        finally:
            client.close()
            server.stop()

    def test_connection_refused(self):
        client = HttpCarClient("http://127.0.0.1:1", token=TOKEN, timeout_s=0.2, retries=0)
        with self.assertRaises(CarTransportError):
            client.health()

if __name__ == "__main__":
    unittest.main()
