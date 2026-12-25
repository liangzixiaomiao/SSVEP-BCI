"""协议 v1 常量、信封校验与指令构造（纯标准库，无第三方依赖）。"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

PROTOCOL_VERSION = 1
MAX_TTL_MS = 2000
MIN_TTL_MS = 1
DEFAULT_TTL_MS = 300
MAX_BODY_BYTES = 1024
MAX_SEQ = 2**31 - 1

#: 离散动作（与 SSVEP 四类一一对应）
ACTIONS = ("forward", "left", "right", "stop")

COMMAND_TYPES = ("drive", "action", "stop", "ping", "config.set")

ERROR_HTTP_STATUS: Dict[str, int] = {
    "ok": 200,
    "bad_request": 400,
    "unsupported_version": 400,
    "unknown_type": 400,
    "invalid_params": 400,
    "unauthorized": 401,
    "stale_seq": 409,
    "expired": 410,
    "too_large": 413,
    "rate_limited": 429,
    "internal": 500,
    "not_ready": 503,
    # 仅主机侧使用
    "transport": 0,
    "timeout": 0,
}


def now_ms() -> int:
    """主机墙钟毫秒（仅用于 ts 字段，不参与安全判断）。"""
    return int(time.time() * 1000)


def clamp(value: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return lo if value < lo else hi if value > hi else value


@dataclass
class Command:
    """一条已校验的指令信封。"""

    seq: int
    type: str
    params: Dict[str, Any] = field(default_factory=dict)
    ttl_ms: int = DEFAULT_TTL_MS
    ts: Optional[int] = None
    version: int = PROTOCOL_VERSION

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "v": self.version,
            "seq": self.seq,
            "type": self.type,
            "ttl_ms": self.ttl_ms,
            "params": self.params,
        }
        if self.ts is not None:
            out["ts"] = self.ts
        return out


@dataclass
class Response:
    """设备响应。"""

    ok: bool
    code: str = "ok"
    seq: int = -1
    data: Dict[str, Any] = field(default_factory=dict)
    error: str = ""
    ts: int = 0
    http_status: int = 200

    @classmethod
    def from_dict(cls, obj: Dict[str, Any], http_status: int = 200) -> "Response":
        return cls(
            ok=bool(obj.get("ok", False)),
            code=str(obj.get("code", "ok")),
            seq=int(obj.get("seq", -1)),
            data=dict(obj.get("data") or {}),
            error=str(obj.get("error", "")),
            ts=int(obj.get("ts", 0)),
            http_status=http_status,
        )

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "v": PROTOCOL_VERSION,
            "seq": self.seq,
            "ok": self.ok,
            "code": self.code,
            "ts": self.ts,
        }
        if not self.ok and self.error:
            out["error"] = self.error
        if self.data:
            out["data"] = self.data
        return out


class ProtocolError(ValueError):
    """协议层错误，携带机器可读 code。"""

    def __init__(self, code: str, message: str = "", seq: int = -1):
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.seq = seq

    @property
    def http_status(self) -> int:
        return ERROR_HTTP_STATUS.get(self.code, 400)


def _require_int(obj: Dict[str, Any], key: str, seq: int = -1) -> int:
    value = obj.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProtocolError("bad_request", f"字段 {key} 必须是整数", seq)
    return value


def _require_number(obj: Dict[str, Any], key: str, seq: int = -1) -> float:
    value = obj.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProtocolError("invalid_params", f"字段 {key} 必须是数值", seq)
    if not math.isfinite(float(value)):
        raise ProtocolError("invalid_params", f"字段 {key} 必须是有限数值", seq)
    return float(value)


def validate_envelope(obj: Any, default_type: Optional[str] = None) -> Command:
    """校验信封，返回 Command；失败抛 ProtocolError。"""
    if not isinstance(obj, dict):
        raise ProtocolError("bad_request", "消息必须是 JSON 对象")

    seq = obj.get("seq", -1)
    seq = seq if isinstance(seq, int) and not isinstance(seq, bool) else -1

    version = obj.get("v")
    if version is None:
        raise ProtocolError("bad_request", "缺少字段 v", seq)
    if not isinstance(version, int) or isinstance(version, bool):
        raise ProtocolError("bad_request", "字段 v 必须是整数", seq)
    if version != PROTOCOL_VERSION:
        raise ProtocolError("unsupported_version", f"不支持的协议版本 {version}", seq)

    if "seq" not in obj:
        raise ProtocolError("bad_request", "缺少字段 seq", seq)
    seq = _require_int(obj, "seq", seq)
    if not 0 <= seq <= MAX_SEQ:
        raise ProtocolError("invalid_params", f"seq 超出范围 0..{MAX_SEQ}", seq)

    ctype = obj.get("type", default_type)
    if ctype is None:
        raise ProtocolError("bad_request", "缺少字段 type", seq)
    if not isinstance(ctype, str):
        raise ProtocolError("bad_request", "字段 type 必须是字符串", seq)
    if ctype not in COMMAND_TYPES:
        raise ProtocolError("unknown_type", f"未知指令类型 {ctype}", seq)

    params = obj.get("params", {})
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise ProtocolError("bad_request", "字段 params 必须是对象", seq)

    ts = obj.get("ts")
    if ts is not None and (isinstance(ts, bool) or not isinstance(ts, int)):
        raise ProtocolError("bad_request", "字段 ts 必须是整数或省略", seq)

    # ttl：drive/action 必填；stop 忽略；ping/config.set 允许缺省
    if ctype in ("drive", "action"):
        if "ttl_ms" not in obj:
            raise ProtocolError("bad_request", f"{ctype} 必须带 ttl_ms", seq)
        ttl = _require_int(obj, "ttl_ms", seq)
        if not MIN_TTL_MS <= ttl <= MAX_TTL_MS:
            raise ProtocolError(
                "invalid_params", f"ttl_ms 必须在 {MIN_TTL_MS}..{MAX_TTL_MS}", seq
            )
    else:
        ttl = obj.get("ttl_ms", DEFAULT_TTL_MS)
        if isinstance(ttl, bool) or not isinstance(ttl, int):
            raise ProtocolError("bad_request", "字段 ttl_ms 必须是整数", seq)
        ttl = int(clamp(ttl, MIN_TTL_MS, MAX_TTL_MS))

    cmd = Command(seq=seq, type=ctype, params=dict(params), ttl_ms=ttl, ts=ts)
    validate_params(cmd)
    return cmd


def validate_params(cmd: Command) -> None:
    """按 type 校验 params。"""
    p = cmd.params
    seq = cmd.seq
    if cmd.type == "drive":
        if "linear" not in p or "angular" not in p:
            raise ProtocolError("invalid_params", "drive 需要 linear 与 angular", seq)
        _require_number(p, "linear", seq)
        _require_number(p, "angular", seq)
    elif cmd.type == "action":
        action = p.get("action")
        if not isinstance(action, str) or action not in ACTIONS:
            raise ProtocolError("invalid_params", f"action 必须是 {ACTIONS} 之一", seq)
        if "duration_ms" in p:
            dur = _require_number(p, "duration_ms", seq)
            if not 1 <= dur <= 5000:
                raise ProtocolError("invalid_params", "duration_ms 必须在 1..5000", seq)
        if "speed" in p:
            spd = _require_number(p, "speed", seq)
            if not 0.0 <= spd <= 1.0:
                raise ProtocolError("invalid_params", "speed 必须在 0..1", seq)
    elif cmd.type == "stop":
        reason = p.get("reason")
        if reason is not None and (not isinstance(reason, str) or len(reason) > 32):
            raise ProtocolError("invalid_params", "reason 必须是 ≤32 字符字符串", seq)
    elif cmd.type == "config.set":
        patch = p.get("patch")
        if not isinstance(patch, dict) or not patch:
            raise ProtocolError("invalid_params", "config.set 需要非空 patch 对象", seq)


# ---------------------------------------------------------------- 构造辅助


def build_drive(
    seq: int,
    linear: float,
    angular: float,
    ttl_ms: int = DEFAULT_TTL_MS,
    ts: Optional[int] = None,
) -> Command:
    return Command(
        seq=seq,
        type="drive",
        params={"linear": float(clamp(float(linear))), "angular": float(clamp(float(angular)))},
        ttl_ms=int(clamp(ttl_ms, MIN_TTL_MS, MAX_TTL_MS)),
        ts=ts,
    )


def build_action(
    seq: int,
    action: str,
    duration_ms: Optional[int] = None,
    speed: Optional[float] = None,
    ttl_ms: int = DEFAULT_TTL_MS,
    ts: Optional[int] = None,
) -> Command:
    params: Dict[str, Any] = {"action": action}
    if duration_ms is not None:
        params["duration_ms"] = int(duration_ms)
    if speed is not None:
        params["speed"] = float(clamp(speed, 0.0, 1.0))
    return Command(seq=seq, type="action", params=params, ttl_ms=ttl_ms, ts=ts)


def build_stop(seq: int, reason: str = "host_stop") -> Command:
    return Command(seq=seq, type="stop", params={"reason": reason}, ttl_ms=DEFAULT_TTL_MS)


def build_ping(seq: int) -> Command:
    return Command(seq=seq, type="ping", params={}, ttl_ms=DEFAULT_TTL_MS)


def build_config_patch(seq: int, patch: Dict[str, Any]) -> Command:
    return Command(seq=seq, type="config.set", params={"patch": patch}, ttl_ms=DEFAULT_TTL_MS)
