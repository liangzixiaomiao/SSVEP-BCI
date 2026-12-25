"""协议层单元测试（纯标准库 unittest，可用 pytest 直接跑）。"""

from __future__ import annotations

import json
import math
import unittest
from pathlib import Path

from ssvep.control.carapi.protocol import (
    ACTIONS,
    COMMAND_TYPES,
    ERROR_HTTP_STATUS,
    MAX_TTL_MS,
    Command,
    ProtocolError,
    Response,
    build_action,
    build_drive,
    build_stop,
    validate_envelope,
)

class TestValidateEnvelope(unittest.TestCase):
    def _base(self, **over):
        msg = {
            "v": 1,
            "seq": 1,
            "type": "drive",
            "ttl_ms": 300,
            "params": {"linear": 0.5, "angular": -0.2},
        }
        msg.update(over)
        return msg

    def test_valid_drive(self):
        cmd = validate_envelope(self._base())
        self.assertEqual(cmd.type, "drive")
        self.assertEqual(cmd.seq, 1)
        self.assertEqual(cmd.ttl_ms, 300)

    def test_missing_version(self):
        with self.assertRaises(ProtocolError) as ctx:
            validate_envelope(self._base(v=None))
        self.assertEqual(ctx.exception.code, "bad_request")

    def test_unsupported_version(self):
        with self.assertRaises(ProtocolError) as ctx:
            validate_envelope(self._base(v=2))
        self.assertEqual(ctx.exception.code, "unsupported_version")
        self.assertEqual(ctx.exception.http_status, 400)

    def test_unknown_type(self):
        with self.assertRaises(ProtocolError) as ctx:
            validate_envelope(self._base(type="jump"))
        self.assertEqual(ctx.exception.code, "unknown_type")

    def test_missing_seq(self):
        msg = self._base()
        del msg["seq"]
        with self.assertRaises(ProtocolError) as ctx:
            validate_envelope(msg)
        self.assertEqual(ctx.exception.code, "bad_request")

    def test_drive_requires_ttl(self):
        msg = self._base()
        del msg["ttl_ms"]
        with self.assertRaises(ProtocolError) as ctx:
            validate_envelope(msg)
        self.assertEqual(ctx.exception.code, "bad_request")

    def test_ttl_out_of_range(self):
        with self.assertRaises(ProtocolError) as ctx:
            validate_envelope(self._base(ttl_ms=MAX_TTL_MS + 1))
        self.assertEqual(ctx.exception.code, "invalid_params")
        with self.assertRaises(ProtocolError):
            validate_envelope(self._base(ttl_ms=0))

    def test_seq_out_of_range(self):
        with self.assertRaises(ProtocolError) as ctx:
            validate_envelope(self._base(seq=2**31))
        self.assertEqual(ctx.exception.code, "invalid_params")

    def test_non_finite_rejected(self):
        with self.assertRaises(ProtocolError) as ctx:
            validate_envelope(self._base(params={"linear": math.nan, "angular": 0}))
        self.assertEqual(ctx.exception.code, "invalid_params")

    def test_bool_is_not_number(self):
        with self.assertRaises(ProtocolError) as ctx:
            validate_envelope(self._base(params={"linear": True, "angular": 0}))
        self.assertEqual(ctx.exception.code, "invalid_params")

    def test_missing_param(self):
        with self.assertRaises(ProtocolError) as ctx:
            validate_envelope(self._base(params={"linear": 0.1}))
        self.assertEqual(ctx.exception.code, "invalid_params")

    def test_bad_action(self):
        with self.assertRaises(ProtocolError) as ctx:
            validate_envelope(
                self._base(type="action", params={"action": "up"})
            )
        self.assertEqual(ctx.exception.code, "invalid_params")

    def test_action_ok(self):
        cmd = validate_envelope(self._base(type="action", params={"action": "left", "duration_ms": 500}))
        self.assertEqual(cmd.params["action"], "left")

    def test_stop_without_params(self):
        cmd = validate_envelope({"v": 1, "seq": 9, "type": "stop"})
        self.assertEqual(cmd.type, "stop")

    def test_stop_reason_too_long(self):
        with self.assertRaises(ProtocolError) as ctx:
            validate_envelope({"v": 1, "seq": 9, "type": "stop", "params": {"reason": "x" * 33}})
        self.assertEqual(ctx.exception.code, "invalid_params")

    def test_not_a_dict(self):
        with self.assertRaises(ProtocolError) as ctx:
            validate_envelope([1, 2, 3])
        self.assertEqual(ctx.exception.code, "bad_request")

class TestBuilders(unittest.TestCase):
    def test_drive_clamps(self):
        cmd = build_drive(3, 2.5, -7.0)
        self.assertEqual(cmd.params["linear"], 1.0)
        self.assertEqual(cmd.params["angular"], -1.0)

    def test_action_builder_clamps_speed(self):
        cmd = build_action(4, "forward", duration_ms=200, speed=3.0)
        self.assertEqual(cmd.params["speed"], 1.0)

    def test_stop_builder(self):
        cmd = build_stop(5, "test")
        self.assertEqual(cmd.type, "stop")
        self.assertEqual(cmd.params["reason"], "test")

    def test_to_dict_roundtrip(self):
        cmd = build_drive(7, 0.25, 0.5, ttl_ms=250, ts=1766551200123)
        again = validate_envelope(json.loads(json.dumps(cmd.to_dict())))
        self.assertEqual(again.seq, 7)
        self.assertEqual(again.params["linear"], 0.25)

class TestResponse(unittest.TestCase):
    def test_roundtrip_error(self):
        resp = Response(ok=False, code="stale_seq", seq=3, error="旧指令", http_status=409)
        again = Response.from_dict(json.loads(json.dumps(resp.to_dict())), 409)
        self.assertFalse(again.ok)
        self.assertEqual(again.code, "stale_seq")
        self.assertEqual(again.error, "旧指令")
        self.assertEqual(again.seq, 3)

    def test_http_status_map(self):
        self.assertEqual(ERROR_HTTP_STATUS["stale_seq"], 409)
        self.assertEqual(ERROR_HTTP_STATUS["expired"], 410)
        self.assertEqual(ERROR_HTTP_STATUS["unauthorized"], 401)

class TestSchemaSync(unittest.TestCase):
    """确保 JSON Schema 与代码枚举不漂移。"""

    def test_schema_matches_constants(self):
        path = Path(__file__).resolve().parents[1] / "docs" / "car-api" / "car-api-v1.schema.json"
        with open(path, "r", encoding="utf-8") as fh:
            schema = json.load(fh)
        props = schema["properties"]
        self.assertEqual(props["v"]["const"], 1)
        self.assertEqual(set(props["type"]["enum"]), set(COMMAND_TYPES))
        self.assertEqual(set(schema["$defs"]["actionParams"]["properties"]["action"]["enum"]), set(ACTIONS))
        self.assertEqual(props["ttl_ms"]["maximum"], MAX_TTL_MS)

if __name__ == "__main__":
    unittest.main()
