"""Mock 客户端测试：行为对齐 + 故障注入 + 虚拟时钟下的 TTL。"""

from __future__ import annotations

import unittest

from ssvep.control.carapi.client import make_client
from ssvep.control.carapi.errors import CarApiError
from ssvep.control.carapi.mock_client import MockCarClient

class TestMockClient(unittest.TestCase):
    def setUp(self):
        self.client = MockCarClient(use_virtual_clock=True)

    def test_drive_and_state(self):
        self.client.drive(0.5, 0.0, ttl_ms=2000)
        self.client.advance(300)
        st = self.client.state()
        self.assertGreater(st["linear"], 0.1)

    def test_ttl_expiry_with_virtual_clock(self):
        self.client.drive(0.5, 0.0, ttl_ms=200)
        self.client.advance(199)
        self.assertFalse(self.client.state()["stopped"])
        self.client.advance(2)
        st = self.client.state()
        self.assertTrue(st["stopped"])
        self.assertEqual(st["last_stop_reason"], "ttl_expired")

    def test_watchdog_with_virtual_clock(self):
        self.client.drive(0.5, 0.0, ttl_ms=2000)
        self.client.advance(700)
        self.assertFalse(self.client.state()["stopped"])
        self.client.advance(150)
        st = self.client.state()
        self.assertEqual(st["last_stop_reason"], "watchdog")

    def test_stop_idempotent(self):
        self.client.drive(0.5, 0.0)
        for _ in range(3):
            self.assertTrue(self.client.stop().ok)
        self.assertTrue(self.client.state()["stopped"])

    def test_action_left(self):
        resp = self.client.action("left", duration_ms=200, speed=0.5)
        self.assertTrue(resp.ok)
        self.assertGreater(resp.data["target_angular_rps"], 0)
        self.client.advance(201)
        self.assertEqual(self.client.state()["last_stop_reason"], "action_done")

    def test_link_down(self):
        self.client.set_link_down(True)
        with self.assertRaises(CarApiError) as ctx:
            self.client.drive(0.1, 0.0)
        self.assertEqual(ctx.exception.code, "transport")
        self.assertFalse(self.client.stop_safe())

    def test_fail_next(self):
        self.client.fail_next(1, "timeout")
        with self.assertRaises(CarApiError) as ctx:
            self.client.drive(0.1, 0.0)
        self.assertEqual(ctx.exception.code, "timeout")
        self.assertTrue(self.client.drive(0.1, 0.0).ok)

    def test_stale_seq_rejected(self):
        self.client.drive(0.1, 0.0)
        old = self.client.seqs.last
        from ssvep.control.carapi.protocol import build_drive

        resp = self.client.model.handle(build_drive(old - 1, 0.0, 0.0), self.client.now_ms())
        self.assertEqual(resp.code, "stale_seq")

    def test_config(self):
        cfg = self.client.set_config({"action_speed": 0.8})
        self.assertEqual(cfg["action_speed"], 0.8)
        self.assertEqual(self.client.config()["action_speed"], 0.8)

    def test_invalid_action_name_raises_value_error(self):
        with self.assertRaises(ValueError):
            self.client.action("up")

    def test_factory(self):
        client = make_client("mock", use_virtual_clock=True)
        self.assertIsInstance(client, MockCarClient)

if __name__ == "__main__":
    unittest.main()
