"""SSVEP 四类 → 动作映射测试（阈值、确认帧、低置信度停车、刷新与异常兜底）。"""

from __future__ import annotations

import unittest

from ssvep.control.carapi.mock_client import MockCarClient
from ssvep.control.carapi.ssvep_mapping import ActionMapper, SSVEPCarDriver

class TestActionMapper(unittest.TestCase):
    def test_requires_confirmation_frames(self):
        m = ActionMapper(threshold=0.5, confirm_frames=3)
        self.assertIsNone(m.update(0, 0.9, 0).action)   # 第 1 帧
        self.assertIsNone(m.update(0, 0.9, 100).action)  # 第 2 帧
        d = m.update(0, 0.9, 200)                        # 第 3 帧确认
        self.assertEqual(d.action, "forward")
        self.assertTrue(d.confirmed)

    def test_low_confidence_stops_after_timeout(self):
        m = ActionMapper(threshold=0.6, confirm_frames=1, low_conf_ms=300)
        self.assertEqual(m.update(1, 0.9, 0).action, "left")
        self.assertIsNone(m.update(1, 0.2, 100).action)
        self.assertIsNone(m.update(1, 0.2, 350).action)
        d = m.update(1, 0.2, 400)
        self.assertEqual(d.action, "stop")
        self.assertEqual(d.reason, "low_confidence")

    def test_stop_immediate_without_confirmation(self):
        m = ActionMapper(confirm_frames=3)
        d = m.update(3, 0.95, 0)
        self.assertEqual(d.action, "stop")

    def test_class_switch(self):
        m = ActionMapper(confirm_frames=2)
        m.update(0, 0.9, 0)
        m.update(0, 0.9, 50)
        self.assertEqual(m.current, "forward")
        m.update(2, 0.9, 100)
        d = m.update(2, 0.9, 150)
        self.assertEqual(d.action, "right")

    def test_unknown_class(self):
        m = ActionMapper()
        with self.assertRaises(ValueError):
            m.update(7, 0.9, 0)

class TestSSVEPCarDriver(unittest.TestCase):
    def setUp(self):
        self.client = MockCarClient(use_virtual_clock=True)
        self.driver = SSVEPCarDriver(self.client, refresh_ms=150, duration_ms=300)

    def test_sends_action_on_confirm(self):
        self.driver.step(0, 0.9, 0)
        self.driver.step(0, 0.9, 20)
        st = self.client.state()
        self.assertFalse(st["stopped"])

    def test_refresh_keeps_alive(self):
        for t in range(0, 600, 50):
            self.driver.step(0, 0.9, t)
        self.assertFalse(self.client.state()["stopped"])

    def test_emergency_stop(self):
        self.driver.step(0, 0.9, 0)
        self.driver.step(0, 0.9, 20)
        self.assertTrue(self.driver.emergency_stop())
        self.assertTrue(self.client.state()["stopped"])

    def test_error_path_stops(self):
        self.client.set_link_down(True)
        with self.assertRaises(Exception):
            self.driver.step(0, 0.9, 0)
            self.driver.step(0, 0.9, 20)
        self.assertEqual(self.driver.stats()["last_action"], "stop")

if __name__ == "__main__":
    unittest.main()
