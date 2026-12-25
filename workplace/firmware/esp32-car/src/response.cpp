#include "response.h"

#include <string.h>

#include "board_pins.h"

namespace carapi {

void addEnvelope(JsonDocument &doc, int32_t seq, bool ok, ErrCode code, uint32_t now) {
  doc["v"] = kProtocolVersion;
  doc["seq"] = seq;
  doc["ok"] = ok;
  doc["code"] = errName(code);
  doc["ts"] = now;
}

void fillConfigJson(JsonObject obj, const RuntimeConfig &cfg) {
  obj["max_linear"] = cfg.max_linear;
  obj["max_angular"] = cfg.max_angular;
  obj["max_accel_linear"] = cfg.max_accel_linear;
  obj["max_accel_angular"] = cfg.max_accel_angular;
  obj["watchdog_ms"] = cfg.watchdog_ms;
  obj["action_duration_ms"] = cfg.action_duration_ms;
  obj["action_speed"] = cfg.action_speed;
  obj["turn_in_place"] = cfg.turn_in_place;
  obj["serial_enabled"] = cfg.serial_enabled;
  // 只读项（编译期固定）
  obj["wheel_base_m"] = cfg.wheel_base_m;
  obj["chassis"] = "differential";
  obj["pwm_hz"] = board::kPwmHz;
  obj["ctl_period_ms"] = board::kCtlPeriodMs;
  obj["max_ttl_ms"] = kMaxTtlMs;
  obj["pin_ena"] = board::kPinEna;
  obj["pin_in1"] = board::kPinIn1;
  obj["pin_in2"] = board::kPinIn2;
  obj["pin_in3"] = board::kPinIn3;
  obj["pin_in4"] = board::kPinIn4;
  obj["pin_enb"] = board::kPinEnb;
}

void fillStatusJson(JsonObject obj, const MotionStatus &st, const RuntimeConfig &cfg) {
  obj["moving"] = !st.stopped;
  obj["stopped"] = st.stopped;
  obj["linear"] = st.linear;
  obj["angular"] = st.angular;
  obj["target_linear"] = st.target_linear;
  obj["target_angular"] = st.target_angular;
  JsonObject motors = obj["motors"].to<JsonObject>();
  motors["left"] = st.motors.left;
  motors["right"] = st.motors.right;
  obj["last_seq"] = st.last_seq;
  obj["last_cmd_age_ms"] = st.last_cmd_age_ms;
  obj["last_stop_reason"] = st.stop_reason;
  obj["lease_remaining_ms"] = st.lease_remaining_ms;
  obj["watchdog_ms"] = cfg.watchdog_ms;
  JsonObject counters = obj["counters"].to<JsonObject>();
  counters["accepted"] = st.accepted;
  counters["rejected"] = st.rejected;
  counters["expired"] = st.expired;
  counters["watchdog_stops"] = st.watchdog_stops;
  counters["replayed"] = st.replayed;
  JsonObject cfgObj = obj["config"].to<JsonObject>();
  fillConfigJson(cfgObj, cfg);
}

void buildErrorDoc(JsonDocument &doc, ErrCode code, int32_t seq, const char *message, uint32_t now) {
  addEnvelope(doc, seq, false, code, now);
  doc["error"] = (message != nullptr && message[0] != '\0') ? message : errName(code);
}

void buildResultDoc(JsonDocument &doc, const Command &cmd, const HandleResult &res, uint32_t now) {
  if (!res.ok()) {
    buildErrorDoc(doc, res.code, res.seq, res.message, now);
    return;
  }
  addEnvelope(doc, res.seq, true, ErrCode::Ok, now);
  JsonObject data = doc["data"].to<JsonObject>();
  if (res.replayed) data["replayed"] = true;
  switch (cmd.type) {
    case CmdType::Drive: {
      data["linear"] = res.linear;
      data["angular"] = res.angular;
      data["target_linear_mps"] = res.target_linear;
      data["target_angular_rps"] = res.target_angular;
      JsonArray clamped = data["clamped"].to<JsonArray>();
      if (res.clamped_linear) clamped.add("linear");
      if (res.clamped_angular) clamped.add("angular");
      data["lease_ms"] = res.lease_ms;
      data["stopped"] = res.stopped;
      break;
    }
    case CmdType::Action:
      data["action"] = actionName(res.action);
      if (res.action == ActionKind::Stop) {
        data["stopped"] = true;
        data["reason"] = res.reason[0] != '\0' ? res.reason : "action_stop";
      } else {
        data["duration_ms"] = res.applied_duration_ms;
        data["speed"] = res.applied_speed;
        data["target_linear_mps"] = res.target_linear;
        data["target_angular_rps"] = res.target_angular;
        data["stopped"] = res.stopped;
      }
      break;
    case CmdType::Stop:
      data["stopped"] = true;
      data["was_moving"] = res.was_moving;
      data["reason"] = res.reason;
      break;
    case CmdType::Ping:
      data["uptime_ms"] = now;
      data["stopped"] = res.stopped;
      break;
    case CmdType::ConfigSet: {
      JsonObject cfg = data["config"].to<JsonObject>();
      fillConfigJson(cfg, res.config_snapshot);
      break;
    }
  }
}

}  // namespace carapi
