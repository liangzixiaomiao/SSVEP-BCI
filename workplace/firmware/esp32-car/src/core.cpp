#include "core.h"

#include <math.h>
#include <string.h>

namespace carapi {
namespace {

constexpr float kEps = 1e-6f;

float clampf(float v, float lo, float hi) { return v < lo ? lo : (v > hi ? hi : v); }

//: 运行时配置键的取值范围（与主机侧 RUNTIME_LIMITS 保持一致）
struct Range {
  const char *key;
  float lo;
  float hi;
};

const Range kRanges[] = {
    {"max_linear", 0.05f, 1.5f},
    {"max_angular", 0.2f, 5.0f},
    {"max_accel_linear", 0.2f, 5.0f},
    {"max_accel_angular", 0.5f, 15.0f},
    {"watchdog_ms", 100.0f, 5000.0f},
    {"action_duration_ms", 50.0f, 5000.0f},
    {"action_speed", 0.05f, 1.0f},
};

bool isFinite(float v) { return !isnan(v) && !isinf(v); }

}  // namespace

void CarCore::begin(const RuntimeConfig &cfg, uint32_t now_ms) {
  cfg_ = cfg;
  boot_ms_ = now_ms;
  last_now_ms_ = now_ms;
  last_cmd_ms_ = now_ms;
  last_motion_ms_ = now_ms;
  lease_deadline_ms_ = now_ms;
  last_seq_ = -1;
  stopped_ = true;
  stop_reason_ = "boot";
  outputs_ = MotorOutputs{};
}

void CarCore::tick(uint32_t now_ms) {
  uint32_t dt_ms = now_ms >= last_now_ms_ ? now_ms - last_now_ms_ : 0;
  if (now_ms > last_now_ms_) last_now_ms_ = now_ms;

  if (!stopped_) {
    // 看门狗 / 租约 / 动作时长，谁先到期用谁的理由停车
    const char *reason = nullptr;
    uint32_t earliest = 0xFFFFFFFFu;

    uint32_t watchdog_deadline = last_motion_ms_ + cfg_.watchdog_ms;
    if (now_ms >= watchdog_deadline) {
      reason = "watchdog";
      earliest = watchdog_deadline;
    }
    if (now_ms >= lease_deadline_ms_ && lease_deadline_ms_ < earliest) {
      reason = "ttl_expired";
      earliest = lease_deadline_ms_;
    }
    if (has_action_deadline_ && now_ms >= action_deadline_ms_ && action_deadline_ms_ < earliest) {
      reason = "action_done";
      earliest = action_deadline_ms_;
    }
    if (reason != nullptr) {
      bool is_watchdog = strcmp(reason, "watchdog") == 0;
      stopMotion(now_ms, reason, is_watchdog);
    }
  }

  float dt_s = dt_ms / 1000.0f;
  if (dt_s > 0.0f) rampToward(dt_s);
  outputs_ = MotorOutputs{};
  if (!stopped_) {
    float half = cfg_.wheel_base_m / 2.0f;
    float v_left = cmd_linear_ - cmd_angular_ * half;
    float v_right = cmd_linear_ + cmd_angular_ * half;
    float max_wheel = cfg_.max_linear + cfg_.max_angular * half;
    if (max_wheel > kEps) {
      outputs_.left = clampf(v_left / max_wheel, -1.0f, 1.0f);
      outputs_.right = clampf(v_right / max_wheel, -1.0f, 1.0f);
    }
  }
}

void CarCore::rampToward(float dt_s) {
  float max_dv = cfg_.max_accel_linear * dt_s;
  float max_dw = cfg_.max_accel_angular * dt_s;
  float dv = target_linear_ - cmd_linear_;
  float dw = target_angular_ - cmd_angular_;
  cmd_linear_ += clampf(dv, -max_dv, max_dv);
  cmd_angular_ += clampf(dw, -max_dw, max_dw);
  if (fabsf(target_linear_ - cmd_linear_) < kEps) cmd_linear_ = target_linear_;
  if (fabsf(target_angular_ - cmd_angular_) < kEps) cmd_angular_ = target_angular_;
}

void CarCore::stopMotion(uint32_t now_ms, const char *reason, bool watchdog) {
  target_linear_ = 0.0f;
  target_angular_ = 0.0f;
  cmd_linear_ = 0.0f;
  cmd_angular_ = 0.0f;
  outputs_ = MotorOutputs{};
  lease_deadline_ms_ = now_ms;
  has_action_deadline_ = false;
  stopped_ = true;
  stop_reason_ = reason;
  if (watchdog) {
    watchdog_stops_++;
  } else if (strcmp(reason, "ttl_expired") == 0 || strcmp(reason, "action_done") == 0) {
    expired_++;
  }
}

void CarCore::forceStop(uint32_t now_ms, const char *reason) {
  stopMotion(now_ms, reason, false);
  last_cmd_ms_ = now_ms;
}

HandleResult CarCore::handle(const Command &cmd, uint32_t now_ms) {
  tick(now_ms);

  HandleResult res;
  res.seq = cmd.seq;
  res.stopped = stopped_;

  // 1) 速率限制（stop 豁免）
  if (cmd.type != CmdType::Stop && cfg_.rate_limit_per_s > 0) {
    // 统计最近 1 秒内的指令数
    int in_window = 0;
    for (int i = 0; i < rate_count_; i++) {
      int idx = (rate_head_ - 1 - i + kRateWindow * 2) % kRateWindow;
      if (now_ms - rate_ts_[idx] <= 1000) in_window++;
    }
    if (in_window >= (int)cfg_.rate_limit_per_s) {
      rejected_++;
      res.code = ErrCode::RateLimited;
      res.message = "指令速率过高";
      return res;
    }
    rate_ts_[rate_head_] = now_ms;
    rate_head_ = (rate_head_ + 1) % kRateWindow;
    if (rate_count_ < kRateWindow) rate_count_++;
  }

  // 2) stop：最高优先级 + 幂等，跳过 seq/TTL 检查
  if (cmd.type == CmdType::Stop) {
    bool was_moving = !stopped_;
    const char *reason = cmd.reason[0] != '\0' ? cmd.reason : "host_stop";
    stopMotion(now_ms, reason, false);
    if (cmd.seq > last_seq_) last_seq_ = cmd.seq;
    last_type_ = CmdType::Stop;
    last_cmd_ms_ = now_ms;
    accepted_++;
    res.code = ErrCode::Ok;
    res.was_moving = was_moving;
    res.stopped = true;
    strncpy(res.reason, reason, sizeof(res.reason) - 1);
    return res;
  }

  // 3) 顺序检查
  if (cmd.seq < last_seq_) {
    rejected_++;
    res.code = ErrCode::StaleSeq;
    res.message = "seq 小于上一条指令";
    return res;
  }
  if (cmd.seq == last_seq_) {
    if (cmd.type == last_type_) {
      replayed_++;
      res.code = ErrCode::Ok;
      res.replayed = true;
      res.stopped = stopped_;
      return res;
    }
    rejected_++;
    res.code = ErrCode::StaleSeq;
    res.message = "seq 重复但类型不同";
    return res;
  }

  if (cmd.type == CmdType::Ping) {
    last_seq_ = cmd.seq;
    last_type_ = CmdType::Ping;
    last_cmd_ms_ = now_ms;
    accepted_++;
    res.code = ErrCode::Ok;
    res.stopped = stopped_;
    return res;
  }

  if (cmd.type == CmdType::ConfigSet) {
    ErrCode err = ErrCode::Ok;
    if (!applyPatch(cmd.patch, err)) {
      rejected_++;
      res.code = err;
      res.message = "配置补丁非法";
      return res;
    }
    last_seq_ = cmd.seq;
    last_type_ = CmdType::ConfigSet;
    last_cmd_ms_ = now_ms;
    accepted_++;
    res.code = ErrCode::Ok;
    res.stopped = stopped_;
    res.config_snapshot = cfg_;
    return res;
  }

  // 4) drive / action
  if (cmd.type == CmdType::Drive) {
    if (!isFinite(cmd.linear) || !isFinite(cmd.angular)) {
      rejected_++;
      res.code = ErrCode::InvalidParams;
      res.message = "linear/angular 非法";
      return res;
    }
    float lin = cmd.linear;
    float ang = cmd.angular;
    res.clamped_linear = fabsf(lin) > 1.0f;
    res.clamped_angular = fabsf(ang) > 1.0f;
    lin = clampf(lin, -1.0f, 1.0f);
    ang = clampf(ang, -1.0f, 1.0f);

    target_linear_ = clampf(lin * cfg_.max_linear, -cfg_.max_linear, cfg_.max_linear);
    target_angular_ = clampf(ang * cfg_.max_angular, -cfg_.max_angular, cfg_.max_angular);
    last_seq_ = cmd.seq;
    last_type_ = CmdType::Drive;
    last_cmd_ms_ = now_ms;
    last_motion_ms_ = now_ms;
    lease_deadline_ms_ = now_ms + cmd.ttl_ms;
    has_action_deadline_ = false;
    stopped_ = false;
    stop_reason_ = "";
    accepted_++;

    res.code = ErrCode::Ok;
    res.linear = lin;
    res.angular = ang;
    res.target_linear = target_linear_;
    res.target_angular = target_angular_;
    res.lease_ms = cmd.ttl_ms;
    res.stopped = false;
    return res;
  }

  // action
  if (cmd.action == ActionKind::Stop) {
    stopMotion(now_ms, "action_stop", false);
    last_seq_ = cmd.seq;
    last_type_ = CmdType::Action;
    last_cmd_ms_ = now_ms;
    accepted_++;
    res.code = ErrCode::Ok;
    res.action = ActionKind::Stop;
    res.stopped = true;
    strncpy(res.reason, "action_stop", sizeof(res.reason) - 1);
    return res;
  }

  float speed = cmd.has_speed ? clampf(cmd.speed, 0.0f, 1.0f) : clampf(cfg_.action_speed, 0.0f, 1.0f);
  uint16_t duration = cmd.has_duration ? cmd.duration_ms : cfg_.action_duration_ms;
  if (duration < 1) duration = 1;
  if (duration > 5000) duration = 5000;

  float lin_n = 0.0f;
  float ang_n = 0.0f;
  switch (cmd.action) {
    case ActionKind::Forward:
      lin_n = speed;
      ang_n = 0.0f;
      break;
    case ActionKind::Left:
      lin_n = cfg_.turn_in_place ? 0.0f : speed;
      ang_n = speed;
      break;
    case ActionKind::Right:
      lin_n = cfg_.turn_in_place ? 0.0f : speed;
      ang_n = -speed;
      break;
    default:
      break;
  }

  target_linear_ = lin_n * cfg_.max_linear;
  target_angular_ = ang_n * cfg_.max_angular;
  last_seq_ = cmd.seq;
  last_type_ = CmdType::Action;
  last_cmd_ms_ = now_ms;
  last_motion_ms_ = now_ms;
  lease_deadline_ms_ = now_ms + cmd.ttl_ms;
  action_deadline_ms_ = now_ms + duration;
  has_action_deadline_ = true;
  stopped_ = false;
  stop_reason_ = "";
  accepted_++;

  res.code = ErrCode::Ok;
  res.action = cmd.action;
  res.applied_duration_ms = duration;
  res.applied_speed = speed;
  res.target_linear = target_linear_;
  res.target_angular = target_angular_;
  res.lease_ms = cmd.ttl_ms;
  res.stopped = false;
  return res;
}

bool CarCore::applyPatch(const ConfigPatch &patch, ErrCode &err) {
  // 先整体校验，再一次性生效（避免半截配置）
  RuntimeConfig next = cfg_;
  for (int i = 0; i < patch.count; i++) {
    const ConfigPatch::Item &item = patch.items[i];
    bool known = false;
    for (const Range &r : kRanges) {
      if (strcmp(item.key, r.key) != 0) continue;
      known = true;
      if (item.is_bool) {
        err = ErrCode::InvalidParams;
        return false;
      }
      if (!isFinite(item.float_value) || item.float_value < r.lo || item.float_value > r.hi) {
        err = ErrCode::InvalidParams;
        return false;
      }
      if (strcmp(item.key, "max_linear") == 0) next.max_linear = item.float_value;
      else if (strcmp(item.key, "max_angular") == 0) next.max_angular = item.float_value;
      else if (strcmp(item.key, "max_accel_linear") == 0) next.max_accel_linear = item.float_value;
      else if (strcmp(item.key, "max_accel_angular") == 0) next.max_accel_angular = item.float_value;
      else if (strcmp(item.key, "watchdog_ms") == 0) next.watchdog_ms = (uint16_t)item.float_value;
      else if (strcmp(item.key, "action_duration_ms") == 0) next.action_duration_ms = (uint16_t)item.float_value;
      else if (strcmp(item.key, "action_speed") == 0) next.action_speed = item.float_value;
      break;
    }
    if (!known) {
      if (strcmp(item.key, "turn_in_place") == 0) {
        if (!item.is_bool) {
          err = ErrCode::InvalidParams;
          return false;
        }
        next.turn_in_place = item.bool_value;
        continue;
      }
      // 只读键（引脚 / PWM / 轮距）或不认识：明确拒绝
      err = ErrCode::InvalidParams;
      return false;
    }
  }
  cfg_ = next;
  err = ErrCode::Ok;
  return true;
}

MotionStatus CarCore::status(uint32_t now_ms) {
  MotionStatus st;
  st.stopped = stopped_;
  st.linear = cmd_linear_;
  st.angular = cmd_angular_;
  st.target_linear = target_linear_;
  st.target_angular = target_angular_;
  st.motors = outputs_;
  st.last_seq = last_seq_;
  st.last_cmd_age_ms = now_ms >= last_cmd_ms_ ? now_ms - last_cmd_ms_ : 0;
  st.lease_remaining_ms = (!stopped_ && lease_deadline_ms_ > now_ms) ? lease_deadline_ms_ - now_ms : 0;
  st.stop_reason = stop_reason_;
  st.accepted = accepted_;
  st.rejected = rejected_;
  st.expired = expired_;
  st.watchdog_stops = watchdog_stops_;
  st.replayed = replayed_;
  return st;
}

}  // namespace carapi
