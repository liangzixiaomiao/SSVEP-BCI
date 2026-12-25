// 设备侧核心状态机（纯 C++，无 Arduino 依赖，便于 native 单元测试）
#pragma once

#include "car_types.h"

namespace carapi {

class CarCore {
 public:
  void begin(const RuntimeConfig &cfg, uint32_t now_ms);

  //: 处理一条已通过语法校验的指令
  HandleResult handle(const Command &cmd, uint32_t now_ms);

  //: 控制周期（安全超时 + 加速度限幅）；建议 20ms 调用一次
  void tick(uint32_t now_ms);

  MotionStatus status(uint32_t now_ms);
  const RuntimeConfig &config() const { return cfg_; }

  //: 运行时配置补丁，失败时 err 给出错误码
  bool applyPatch(const ConfigPatch &patch, ErrCode &err);
  void setSerialEnabled(bool enabled) { cfg_.serial_enabled = enabled; }

  //: 外部强制停车（例如 MQTT/串口急停、OTA 前）
  void forceStop(uint32_t now_ms, const char *reason);

  bool stopped() const { return stopped_; }
  MotorOutputs motorOutputs() const { return outputs_; }

 private:
  void stopMotion(uint32_t now_ms, const char *reason, bool watchdog);
  void rampToward(float dt_s);

  RuntimeConfig cfg_;
  uint32_t boot_ms_ = 0;
  uint32_t last_now_ms_ = 0;

  int32_t last_seq_ = -1;
  CmdType last_type_ = CmdType::Stop;
  uint32_t last_cmd_ms_ = 0;
  uint32_t last_motion_ms_ = 0;
  uint32_t lease_deadline_ms_ = 0;
  bool has_action_deadline_ = false;
  uint32_t action_deadline_ms_ = 0;

  float target_linear_ = 0.0f;
  float target_angular_ = 0.0f;
  float cmd_linear_ = 0.0f;
  float cmd_angular_ = 0.0f;
  bool stopped_ = true;
  const char *stop_reason_ = "boot";

  MotorOutputs outputs_;

  uint32_t accepted_ = 0;
  uint32_t rejected_ = 0;
  uint32_t expired_ = 0;
  uint32_t watchdog_stops_ = 0;
  uint32_t replayed_ = 0;

  static constexpr int kRateWindow = 64;
  uint32_t rate_ts_[kRateWindow] = {0};
  int rate_count_ = 0;
  int rate_head_ = 0;
};

}  // namespace carapi
