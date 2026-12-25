"""设备侧参考实现（协议语义的单一事实来源）。

`DeviceModel` 不做网络 IO，只做「收到一条指令 → 更新状态 → 返回响应」，
因此既被本地假服务器（HTTP）复用，也被 Mock 客户端进程内复用。
ESP32 固件 `firmware/src/motion.cpp` 与 `firmware/src/protocol.cpp` 必须与这里保持一致。
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import asdict, dataclass, fields
from typing import Any, Deque, Dict, Optional

from .protocol import (
    MAX_TTL_MS,
    PROTOCOL_VERSION,
    Command,
    ProtocolError,
    Response,
    clamp,
    validate_envelope,
)

#: 可运行时修改（NVS 持久化）的配置键及其取值范围
RUNTIME_LIMITS: Dict[str, tuple] = {
    "max_linear": (0.05, 1.5),
    "max_angular": (0.2, 5.0),
    "max_accel_linear": (0.2, 5.0),
    "max_accel_angular": (0.5, 15.0),
    "watchdog_ms": (100, 5000),
    "action_duration_ms": (50, 5000),
    "action_speed": (0.05, 1.0),
}

#: 编译期固定（引脚 / 运动学 / PWM），运行期只读
FIXED_CONFIG = {
    "pwm_hz": 20000,
    "chassis": "differential",
    "pin_ena": 25,
    "pin_in1": 26,
    "pin_in2": 27,
    "pin_in3": 14,
    "pin_in4": 12,
    "pin_enb": 13,
}


@dataclass
class DeviceConfig:
    max_linear: float = 0.45
    max_angular: float = 1.6
    max_accel_linear: float = 1.2
    max_accel_angular: float = 4.0
    wheel_base_m: float = 0.16
    watchdog_ms: int = 800
    action_duration_ms: int = 800
    action_speed: float = 0.5
    turn_in_place: bool = False
    rate_limit_per_s: int = 50

    def to_dict(self) -> Dict[str, Any]:
        out = asdict(self)
        out.update(FIXED_CONFIG)
        out["ctl_period_ms"] = 20
        out["max_ttl_ms"] = MAX_TTL_MS
        return out

    def apply_patch(self, patch: Dict[str, Any]) -> None:
        for key, value in patch.items():
            if key not in RUNTIME_LIMITS and key != "turn_in_place":
                raise ProtocolError("invalid_params", f"配置键 {key} 只读或不支持")
            if key == "turn_in_place":
                if not isinstance(value, bool):
                    raise ProtocolError("invalid_params", "turn_in_place 必须是布尔值")
                self.turn_in_place = value
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ProtocolError("invalid_params", f"配置键 {key} 必须是数值")
            lo, hi = RUNTIME_LIMITS[key]
            if not math.isfinite(float(value)) or not lo <= float(value) <= hi:
                raise ProtocolError("invalid_params", f"配置键 {key} 必须在 {lo}..{hi}")
            setattr(self, key, int(value) if isinstance(getattr(self, key), int) else float(value))


class DeviceModel:
    """协议 v1 设备状态机（参考实现）。"""

    def __init__(self, config: Optional[DeviceConfig] = None, start_ms: int = 0):
        self.cfg = config or DeviceConfig()
        self.boot_ms = start_ms
        self.last_now = start_ms

        self.last_seq: int = -1
        self.last_type: str = ""
        self.last_cmd_ms: int = start_ms
        self.last_motion_ms: int = start_ms
        self.lease_deadline: int = start_ms
        self.action_deadline: Optional[int] = None

        self.target_linear: float = 0.0
        self.target_angular: float = 0.0
        self.cmd_linear: float = 0.0
        self.cmd_angular: float = 0.0

        self.stopped: bool = True
        self.last_stop_reason: str = "boot"
        self.counters: Dict[str, int] = {
            "accepted": 0,
            "rejected": 0,
            "expired": 0,
            "watchdog_stops": 0,
            "replayed": 0,
        }
        self._rate_window: Deque[int] = deque(maxlen=256)

    # ------------------------------------------------------------ 入口

    def process(self, payload: Any, now_ms: int) -> Response:
        """处理一条原始消息（dict 或 JSON 字符串）。线程安全由调用方保证。"""
        self.tick(now_ms)
        if isinstance(payload, (bytes, bytearray)):
            payload = payload.decode("utf-8", "replace")
        if isinstance(payload, str):
            import json

            try:
                payload = json.loads(payload)
            except json.JSONDecodeError:
                return self._reject(ProtocolError("bad_request", "JSON 解析失败", -1), now_ms)

        try:
            cmd = validate_envelope(payload)
        except ProtocolError as exc:
            # stop 指令即便信封残缺也尽量执行（安全优先），此处仅在无法解析 type 时拒绝
            return self._reject(exc, now_ms)

        return self.handle(cmd, now_ms)

    def handle(self, cmd: Command, now_ms: int) -> Response:
        self.tick(now_ms)

        # 1) 速率限制（stop 不受限制）
        if cmd.type != "stop" and self.cfg.rate_limit_per_s > 0:
            while self._rate_window and now_ms - self._rate_window[0] > 1000:
                self._rate_window.popleft()
            if len(self._rate_window) >= self.cfg.rate_limit_per_s:
                return self._reject(ProtocolError("rate_limited", "指令速率过高", cmd.seq), now_ms)
            self._rate_window.append(now_ms)

        # 2) stop：最高优先级 + 幂等，跳过 seq/TTL
        if cmd.type == "stop":
            was_moving = not self.stopped
            reason = str(cmd.params.get("reason") or "host_stop")[:32]
            self._stop(now_ms, reason, watchdog=False)
            if cmd.seq > self.last_seq:
                self.last_seq = cmd.seq
            self.last_type = cmd.type
            self.last_cmd_ms = now_ms
            self.counters["accepted"] += 1
            return Response(
                ok=True,
                code="ok",
                seq=cmd.seq,
                ts=now_ms - self.boot_ms,
                data={"stopped": True, "was_moving": was_moving, "reason": reason},
            )

        # 3) 顺序检查：重复 seq 视为幂等重放，旧 seq 拒绝
        if cmd.seq < self.last_seq:
            return self._reject(ProtocolError("stale_seq", f"seq {cmd.seq} < {self.last_seq}", cmd.seq), now_ms)
        if cmd.seq == self.last_seq:
            if cmd.type == self.last_type:
                self.counters["replayed"] += 1
                return Response(
                    ok=True,
                    code="ok",
                    seq=cmd.seq,
                    ts=now_ms - self.boot_ms,
                    data={"replayed": True, "stopped": self.stopped},
                )
            return self._reject(ProtocolError("stale_seq", "seq 重复但类型不同", cmd.seq), now_ms)

        if cmd.type == "ping":
            self.last_seq = cmd.seq
            self.last_type = cmd.type
            self.last_cmd_ms = now_ms
            self.counters["accepted"] += 1
            return Response(
                ok=True,
                code="ok",
                seq=cmd.seq,
                ts=now_ms - self.boot_ms,
                data={"uptime_ms": now_ms - self.boot_ms, "stopped": self.stopped},
            )

        if cmd.type == "config.set":
            patch = dict(cmd.params.get("patch") or {})
            try:
                self.cfg.apply_patch(patch)
            except ProtocolError as exc:
                return self._reject(ProtocolError(exc.code, exc.message, cmd.seq), now_ms)
            self.last_seq = cmd.seq
            self.last_type = cmd.type
            self.last_cmd_ms = now_ms
            self.counters["accepted"] += 1
            return Response(
                ok=True,
                code="ok",
                seq=cmd.seq,
                ts=now_ms - self.boot_ms,
                data={"config": self.cfg.to_dict()},
            )

        # 4) drive / action
        if cmd.type == "drive":
            clamped = []
            lin = float(cmd.params["linear"])
            ang = float(cmd.params["angular"])
            if abs(lin) > 1.0:
                clamped.append("linear")
            if abs(ang) > 1.0:
                clamped.append("angular")
            lin = clamp(lin)
            ang = clamp(ang)
            target_lin = lin * self.cfg.max_linear
            target_ang = ang * self.cfg.max_angular
            self._apply_motion(cmd, now_ms, target_lin, target_ang, None)
            self.counters["accepted"] += 1
            return Response(
                ok=True,
                code="ok",
                seq=cmd.seq,
                ts=now_ms - self.boot_ms,
                data={
                    "linear": round(lin, 4),
                    "angular": round(ang, 4),
                    "target_linear_mps": round(target_lin, 4),
                    "target_angular_rps": round(target_ang, 4),
                    "clamped": clamped,
                    "lease_ms": cmd.ttl_ms,
                    "stopped": self.stopped,
                },
            )

        # action
        action = cmd.params["action"]
        if action == "stop":
            self._stop(now_ms, "action_stop", watchdog=False)
            self.last_seq = cmd.seq
            self.last_type = cmd.type
            self.last_cmd_ms = now_ms
            self.counters["accepted"] += 1
            return Response(
                ok=True,
                code="ok",
                seq=cmd.seq,
                ts=now_ms - self.boot_ms,
                data={"stopped": True, "action": "stop", "reason": "action_stop"},
            )

        speed = float(cmd.params.get("speed", self.cfg.action_speed))
        speed = clamp(speed, 0.0, 1.0)
        duration = int(cmd.params.get("duration_ms", self.cfg.action_duration_ms))
        duration = max(1, min(5000, duration))
        if action == "forward":
            lin_n, ang_n = speed, 0.0
        elif action == "left":
            lin_n, ang_n = (0.0 if self.cfg.turn_in_place else speed), speed
        else:  # right
            lin_n, ang_n = (0.0 if self.cfg.turn_in_place else speed), -speed
        target_lin = lin_n * self.cfg.max_linear
        target_ang = ang_n * self.cfg.max_angular
        deadline = now_ms + duration
        self._apply_motion(cmd, now_ms, target_lin, target_ang, deadline)
        self.counters["accepted"] += 1
        return Response(
            ok=True,
            code="ok",
            seq=cmd.seq,
            ts=now_ms - self.boot_ms,
            data={
                "action": action,
                "duration_ms": duration,
                "speed": round(speed, 4),
                "target_linear_mps": round(target_lin, 4),
                "target_angular_rps": round(target_ang, 4),
                "stopped": self.stopped,
            },
        )

    # ------------------------------------------------------------ 内部

    def _apply_motion(
        self,
        cmd: Command,
        now_ms: int,
        target_lin: float,
        target_ang: float,
        action_deadline: Optional[int],
    ) -> None:
        self.last_seq = cmd.seq
        self.last_type = cmd.type
        self.last_cmd_ms = now_ms
        self.last_motion_ms = now_ms
        self.target_linear = float(clamp(target_lin, -self.cfg.max_linear, self.cfg.max_linear))
        self.target_angular = float(clamp(target_ang, -self.cfg.max_angular, self.cfg.max_angular))
        self.lease_deadline = now_ms + cmd.ttl_ms
        self.action_deadline = action_deadline
        self.stopped = False
        self.last_stop_reason = ""

    def _stop(self, now_ms: int, reason: str, watchdog: bool) -> None:
        self.target_linear = 0.0
        self.target_angular = 0.0
        self.cmd_linear = 0.0
        self.cmd_angular = 0.0
        self.lease_deadline = now_ms
        self.action_deadline = None
        self.stopped = True
        self.last_stop_reason = reason
        if watchdog:
            self.counters["watchdog_stops"] += 1
        else:
            self.counters["expired"] += 1

    def _reject(self, exc: ProtocolError, now_ms: int) -> Response:
        self.counters["rejected"] += 1
        return Response(
            ok=False,
            code=exc.code,
            seq=exc.seq,
            error=exc.message,
            ts=now_ms - self.boot_ms,
            http_status=exc.http_status,
        )

    def tick(self, now_ms: int) -> None:
        """推进控制周期：安全超时判定 + 加速度限幅。"""
        dt_ms = max(0, now_ms - self.last_now)
        self.last_now = max(self.last_now, now_ms)

        if not self.stopped:
            reasons = []
            watchdog_deadline = self.last_motion_ms + self.cfg.watchdog_ms
            if now_ms >= watchdog_deadline:
                reasons.append(("watchdog", watchdog_deadline))
            if now_ms >= self.lease_deadline:
                reasons.append(("ttl_expired", self.lease_deadline))
            if self.action_deadline is not None and now_ms >= self.action_deadline:
                reasons.append(("action_done", self.action_deadline))
            if reasons:
                reason = min(reasons, key=lambda item: item[1])[0]
                self._stop(now_ms, reason, watchdog=(reason == "watchdog"))

        # 加速度限幅（物理单位）
        dt_s = dt_ms / 1000.0
        if dt_s > 0:
            max_dv = self.cfg.max_accel_linear * dt_s
            max_dw = self.cfg.max_accel_angular * dt_s
            dv = self.target_linear - self.cmd_linear
            dw = self.target_angular - self.cmd_angular
            self.cmd_linear += clamp(dv, -max_dv, max_dv)
            self.cmd_angular += clamp(dw, -max_dw, max_dw)
            if abs(self.target_linear - self.cmd_linear) < 1e-6:
                self.cmd_linear = self.target_linear
            if abs(self.target_angular - self.cmd_angular) < 1e-6:
                self.cmd_angular = self.target_angular

    # ------------------------------------------------------------ 观测

    def motors(self) -> Dict[str, float]:
        half = self.cfg.wheel_base_m / 2.0
        v_left = self.cmd_linear - self.cmd_angular * half
        v_right = self.cmd_linear + self.cmd_angular * half
        max_wheel = self.cfg.max_linear + self.cfg.max_angular * half
        return {
            "left": round(clamp(v_left / max_wheel), 3),
            "right": round(clamp(v_right / max_wheel), 3),
        }

    def health(self) -> Dict[str, Any]:
        return {
            "fw": "0.1.0",
            "uptime_ms": self.last_now - self.boot_ms,
            "mode": "mock",
            "ip": "127.0.0.1",
            "rssi": 0,
            "watchdog_ms": self.cfg.watchdog_ms,
            "moving": not self.stopped,
            "stopped": self.stopped,
            "last_cmd_age_ms": max(0, self.last_now - self.last_cmd_ms),
        }

    def state(self) -> Dict[str, Any]:
        lease_remaining = 0 if self.stopped else max(0, self.lease_deadline - self.last_now)
        return {
            "moving": not self.stopped,
            "stopped": self.stopped,
            "linear": round(self.cmd_linear, 4),
            "angular": round(self.cmd_angular, 4),
            "target_linear": round(self.target_linear, 4),
            "target_angular": round(self.target_angular, 4),
            "motors": self.motors(),
            "last_seq": self.last_seq,
            "last_cmd_age_ms": max(0, self.last_now - self.last_cmd_ms),
            "last_stop_reason": self.last_stop_reason,
            "lease_remaining_ms": lease_remaining,
            "watchdog_ms": self.cfg.watchdog_ms,
            "counters": dict(self.counters),
            "config": {
                k: getattr(self.cfg, k)
                for k in [f.name for f in fields(self.cfg)]
            },
        }
