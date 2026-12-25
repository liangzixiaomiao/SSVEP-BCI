"""设备状态机（参考实现）单元测试：TTL / 看门狗 / seq / 幂等 / 限幅。"""

from __future__ import annotations

import unittest

from ssvep.control.carapi.device_model import DeviceConfig, DeviceModel
from ssvep.control.carapi.protocol import Command, build_action, build_drive, build_stop

class DeviceTestBase(unittest.TestCase):
    def setUp(self):
        self.cfg = DeviceConfig()
        self.dev = DeviceModel(self.cfg)
        self.t = 0

    def at(self, ms: int):
        """把设备时间推进到绝对时刻 ms。"""
        self.t = ms
        self.dev.tick(ms)
        return ms

class TestDriveAndLimits(DeviceTestBase):
    def test_drive_accepted_and_clamped_by_accel(self):
        resp = self.dev.handle(build_drive(1, 0.5, 0.0, ttl_ms=2000), self.at(0))
        self.assertTrue(resp.ok)
        self.assertEqual(resp.data["target_linear_mps"], 0.225)
        # 立即读状态：加速度限幅尚未生效，实际速度仍接近 0
        st = self.dev.state()
        self.assertLess(abs(st["linear"]), 0.05)
        # 500ms 后应接近目标
        self.at(500)
        st = self.dev.state()
        self.assertAlmostEqual(st["linear"], 0.225, places=3)

    def test_out_of_range_is_clamped_and_reported(self):
        cmd = Command(seq=1, type="drive", params={"linear": 3.0, "angular": -2.0}, ttl_ms=300)
        resp = self.dev.handle(cmd, 0)
        self.assertTrue(resp.ok)
        self.assertEqual(set(resp.data["clamped"]), {"linear", "angular"})
        self.assertEqual(resp.data["linear"], 1.0)
        self.assertEqual(resp.data["angular"], -1.0)

    def test_accel_limit_rate(self):
        self.dev.handle(build_drive(1, 1.0, 0.0, ttl_ms=2000), 0)
        self.at(100)  # 0.1s * 1.2 m/s^2 = 0.12 m/s
        self.assertAlmostEqual(self.dev.state()["linear"], 0.12, places=3)

    def test_stale_seq_rejected(self):
        self.dev.handle(build_drive(5, 0.2, 0.0), 0)
        resp = self.dev.handle(build_drive(4, 0.2, 0.0), 10)
        self.assertFalse(resp.ok)
        self.assertEqual(resp.code, "stale_seq")
        self.assertEqual(resp.http_status, 409)

    def test_duplicate_seq_is_idempotent_replay(self):
        cmd = build_drive(1, 0.2, 0.0, ttl_ms=300)
        self.assertTrue(self.dev.handle(cmd, 0).ok)
        resp = self.dev.handle(cmd, 200)
        self.assertTrue(resp.ok)
        self.assertTrue(resp.data["replayed"])
        self.assertEqual(self.dev.counters["replayed"], 1)

class TestSafetyTimeouts(DeviceTestBase):
    def test_ttl_expiry_stops_car(self):
        self.dev.handle(build_drive(1, 0.5, 0.0, ttl_ms=300), self.at(0))
        self.assertTrue(self.dev.state()["moving"])
        self.at(299)
        self.assertTrue(self.dev.state()["moving"])
        self.at(300)
        st = self.dev.state()
        self.assertTrue(st["stopped"])
        self.assertEqual(st["last_stop_reason"], "ttl_expired")

    def test_watchdog_when_ttl_longer(self):
        self.dev.handle(build_drive(1, 0.5, 0.0, ttl_ms=2000), self.at(0))
        self.at(799)
        self.assertFalse(self.dev.state()["stopped"])
        self.at(800)
        st = self.dev.state()
        self.assertEqual(st["last_stop_reason"], "watchdog")
        self.assertEqual(st["counters"]["watchdog_stops"], 1)

    def test_refresh_keeps_moving(self):
        for i in range(5):
            self.dev.handle(build_drive(i + 1, 0.5, 0.0, ttl_ms=300), self.at(i * 200))
        self.assertFalse(self.dev.state()["stopped"])
        self.at(1100)
        self.assertEqual(self.dev.state()["last_stop_reason"], "ttl_expired")

    def test_action_duration(self):
        self.dev.handle(build_action(1, "forward", duration_ms=200), self.at(0))
        self.at(199)
        self.assertFalse(self.dev.state()["stopped"])
        self.at(200)
        self.assertEqual(self.dev.state()["last_stop_reason"], "action_done")

class TestStopSemantics(DeviceTestBase):
    def test_stop_is_idempotent(self):
        for seq in (10, 11, 12):
            resp = self.dev.handle(build_stop(seq), self.at(seq * 10))
            self.assertTrue(resp.ok)
            self.assertTrue(resp.data["stopped"])
        self.assertTrue(self.dev.state()["stopped"])

    def test_stop_bypasses_stale_seq(self):
        self.dev.handle(build_drive(50, 0.5, 0.0, ttl_ms=2000), 0)
        resp = self.dev.handle(build_stop(3, "estop"), 10)
        self.assertTrue(resp.ok)
        self.assertEqual(resp.data["reason"], "estop")
        self.assertTrue(self.dev.state()["stopped"])

    def test_stop_after_stop_was_moving_false(self):
        self.dev.handle(build_stop(1), 0)
        resp = self.dev.handle(build_stop(2), 5)
        self.assertFalse(resp.data["was_moving"])

    def test_action_stop(self):
        self.dev.handle(build_drive(1, 0.5, 0.0, ttl_ms=2000), 0)
        resp = self.dev.handle(build_action(2, "stop"), 10)
        self.assertTrue(resp.ok)
        self.assertTrue(self.dev.state()["stopped"])

    def test_motion_can_resume_after_stop(self):
        self.dev.handle(build_drive(1, 0.5, 0.0, ttl_ms=2000), 0)
        self.dev.handle(build_stop(2), 10)
        self.dev.handle(build_drive(3, 0.3, 0.0, ttl_ms=300), 20)
        self.assertFalse(self.dev.state()["stopped"])

class TestActionMapping(DeviceTestBase):
    def test_left_is_positive_angular(self):
        resp = self.dev.handle(build_action(1, "left", speed=0.5), 0)
        self.assertGreater(resp.data["target_angular_rps"], 0)
        self.assertGreater(resp.data["target_linear_mps"], 0)

    def test_right_is_negative_angular(self):
        resp = self.dev.handle(build_action(1, "right", speed=0.5), 0)
        self.assertLess(resp.data["target_angular_rps"], 0)

    def test_turn_in_place(self):
        self.dev.cfg.turn_in_place = True
        resp = self.dev.handle(build_action(1, "left", speed=0.5), 0)
        self.assertEqual(resp.data["target_linear_mps"], 0.0)

class TestConfigAndErrors(DeviceTestBase):
    def test_config_patch_applied(self):
        resp = self.dev.handle(
            Command(seq=1, type="config.set", params={"patch": {"watchdog_ms": 600, "max_linear": 0.3}}), 0
        )
        self.assertTrue(resp.ok)
        self.assertEqual(self.dev.cfg.watchdog_ms, 600)
        self.assertEqual(resp.data["config"]["max_linear"], 0.3)

    def test_config_readonly_key_rejected(self):
        resp = self.dev.handle(
            Command(seq=1, type="config.set", params={"patch": {"pin_ena": 5}}), 0
        )
        self.assertFalse(resp.ok)
        self.assertEqual(resp.code, "invalid_params")

    def test_config_out_of_range(self):
        resp = self.dev.handle(
            Command(seq=1, type="config.set", params={"patch": {"max_linear": 99}}), 0
        )
        self.assertFalse(resp.ok)
        self.assertEqual(resp.code, "invalid_params")

    def test_rate_limit(self):
        codes = []
        for i in range(60):
            codes.append(self.dev.handle(build_drive(i, 0.1, 0.0), i * 10).code)
        self.assertIn("rate_limited", codes)

    def test_bad_json(self):
        resp = self.dev.process("{not json", 0)
        self.assertFalse(resp.ok)
        self.assertEqual(resp.code, "bad_request")

    def test_ping(self):
        resp = self.dev.handle(Command(seq=1, type="ping", params={}), 100)
        self.assertTrue(resp.ok)
        self.assertEqual(resp.data["uptime_ms"], 100)

    def test_health_and_state_shape(self):
        health = self.dev.health()
        for key in ("fw", "uptime_ms", "mode", "watchdog_ms", "stopped"):
            self.assertIn(key, health)
        state = self.dev.state()
        for key in ("moving", "linear", "angular", "motors", "counters", "config"):
            self.assertIn(key, state)

if __name__ == "__main__":
    unittest.main()
