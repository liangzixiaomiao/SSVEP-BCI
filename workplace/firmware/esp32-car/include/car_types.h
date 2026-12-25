// 协议 v1 公共类型（纯 C++，不依赖 Arduino，可被 native 单元测试直接编译）
#pragma once

#include <stddef.h>
#include <stdint.h>
#include <string.h>

namespace carapi {

constexpr int kProtocolVersion = 1;
constexpr size_t kMaxBodyBytes = 1024;   // 单条指令最大字节数
constexpr int kMaxTtlMs = 2000;
constexpr int kMinTtlMs = 1;
constexpr int kMaxSeq = 2147483647;

// ---------------------------------------------------------------- 错误码

enum class ErrCode : uint8_t {
  Ok = 0,
  BadRequest,
  UnsupportedVersion,
  UnknownType,
  InvalidParams,
  Unauthorized,
  StaleSeq,
  Expired,
  TooLarge,
  RateLimited,
  NotReady,
  Internal,
};

inline const char *errName(ErrCode code) {
  switch (code) {
    case ErrCode::Ok: return "ok";
    case ErrCode::BadRequest: return "bad_request";
    case ErrCode::UnsupportedVersion: return "unsupported_version";
    case ErrCode::UnknownType: return "unknown_type";
    case ErrCode::InvalidParams: return "invalid_params";
    case ErrCode::Unauthorized: return "unauthorized";
    case ErrCode::StaleSeq: return "stale_seq";
    case ErrCode::Expired: return "expired";
    case ErrCode::TooLarge: return "too_large";
    case ErrCode::RateLimited: return "rate_limited";
    case ErrCode::NotReady: return "not_ready";
    default: return "internal";
  }
}

inline int httpStatus(ErrCode code) {
  switch (code) {
    case ErrCode::Ok: return 200;
    case ErrCode::BadRequest:
    case ErrCode::UnsupportedVersion:
    case ErrCode::UnknownType:
    case ErrCode::InvalidParams: return 400;
    case ErrCode::Unauthorized: return 401;
    case ErrCode::StaleSeq: return 409;
    case ErrCode::Expired: return 410;
    case ErrCode::TooLarge: return 413;
    case ErrCode::RateLimited: return 429;
    case ErrCode::NotReady: return 503;
    default: return 500;
  }
}

// ---------------------------------------------------------------- 指令

enum class CmdType : uint8_t { Drive, Action, Stop, Ping, ConfigSet };
enum class ActionKind : uint8_t { Forward, Left, Right, Stop };

inline const char *actionName(ActionKind kind) {
  switch (kind) {
    case ActionKind::Forward: return "forward";
    case ActionKind::Left: return "left";
    case ActionKind::Right: return "right";
    default: return "stop";
  }
}

//: 运行时配置补丁（避免核心逻辑依赖 JSON 库）
struct ConfigPatch {
  static constexpr int kMaxItems = 10;
  struct Item {
    char key[24];
    bool is_bool;
    bool bool_value;
    float float_value;
  };
  Item items[kMaxItems];
  int count = 0;

  bool addNumber(const char *key, float value) {
    if (count >= kMaxItems) return false;
    Item &it = items[count++];
    strncpy(it.key, key, sizeof(it.key) - 1);
    it.key[sizeof(it.key) - 1] = '\0';
    it.is_bool = false;
    it.float_value = value;
    it.bool_value = false;
    return true;
  }
  bool addBool(const char *key, bool value) {
    if (count >= kMaxItems) return false;
    Item &it = items[count++];
    strncpy(it.key, key, sizeof(it.key) - 1);
    it.key[sizeof(it.key) - 1] = '\0';
    it.is_bool = true;
    it.bool_value = value;
    it.float_value = 0.0f;
    return true;
  }
};

struct Command {
  CmdType type = CmdType::Ping;
  int32_t seq = -1;
  uint16_t ttl_ms = 0;
  // drive
  float linear = 0.0f;
  float angular = 0.0f;
  // action
  ActionKind action = ActionKind::Stop;
  bool has_duration = false;
  uint16_t duration_ms = 0;
  bool has_speed = false;
  float speed = 0.0f;
  // stop
  char reason[33] = {0};
  // config.set
  ConfigPatch patch;
};

// ---------------------------------------------------------------- 配置

struct RuntimeConfig {
  // 可运行时修改（并持久化到 NVS）
  float max_linear = 0.45f;        // m/s
  float max_angular = 1.6f;        // rad/s
  float max_accel_linear = 1.2f;   // m/s^2
  float max_accel_angular = 4.0f;  // rad/s^2
  uint16_t watchdog_ms = 800;
  uint16_t action_duration_ms = 800;
  float action_speed = 0.5f;
  bool turn_in_place = false;
  // 编译期/系统项
  float wheel_base_m = 0.16f;      // 轮距（只读）
  uint16_t rate_limit_per_s = 50;  // 只读（防指令风暴）
  bool serial_enabled = false;     // 串口指令通道开关（默认关闭）
};

// ---------------------------------------------------------------- 观测结果

struct MotorOutputs {
  float left = 0.0f;
  float right = 0.0f;
};

struct MotionStatus {
  bool stopped = true;
  float linear = 0.0f;
  float angular = 0.0f;
  float target_linear = 0.0f;
  float target_angular = 0.0f;
  MotorOutputs motors;
  int32_t last_seq = -1;
  uint32_t last_cmd_age_ms = 0;
  uint32_t lease_remaining_ms = 0;
  const char *stop_reason = "boot";
  uint32_t accepted = 0;
  uint32_t rejected = 0;
  uint32_t expired = 0;
  uint32_t watchdog_stops = 0;
  uint32_t replayed = 0;
};

struct HandleResult {
  ErrCode code = ErrCode::Ok;
  int32_t seq = -1;
  // drive 回显
  float linear = 0.0f;
  float angular = 0.0f;
  float target_linear = 0.0f;
  float target_angular = 0.0f;
  bool clamped_linear = false;
  bool clamped_angular = false;
  uint16_t lease_ms = 0;
  // action 回显
  ActionKind action = ActionKind::Stop;
  uint16_t applied_duration_ms = 0;
  float applied_speed = 0.0f;
  // stop
  bool was_moving = false;
  bool stopped = true;
  char reason[33] = {0};
  // config.set 回显
  RuntimeConfig config_snapshot;
  // 通用
  bool replayed = false;
  const char *message = "";

  bool ok() const { return code == ErrCode::Ok; }
};

}  // namespace carapi
