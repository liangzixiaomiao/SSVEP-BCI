// SSVEP 小车控制固件入口（ESP32 + 差速底盘）
//
// 职责：WiFi（STA 优先 / AP 兜底）→ HTTP + 可选串口接口 → 协议核心 → 电机
// 安全：所有运动指令带 TTL 租约；看门狗超时自动停车；stop 最高优先级且幂等。
#include <Arduino.h>

#include "board_pins.h"
#include "car_types.h"
#include "config_store.h"
#include "core.h"
#include "motor.h"
#include "protocol.h"
#include "serial_api.h"
#include "web_api.h"
#include "wifi_manager.h"

#ifndef CAR_FW_VERSION
#define CAR_FW_VERSION "0.1.0"
#endif

// secrets.h 不入库；缺失时退回占位示例，便于静态检查与首次编译通过
#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets.example.h"
#warning "未找到 secrets.h，正在使用 secrets.example.h 占位值：请复制并填写后再烧录"
#endif

using namespace carapi;

namespace {

CarCore core;
ConfigStore store;
WifiManager wifiManager;

DifferentialMotorDriver motorDriver(
    DiffPins{board::kPinEna, board::kPinIn1, board::kPinIn2, board::kPinIn3, board::kPinIn4,
             board::kPinEnb},
    board::kPwmHz, board::kPwmResolution, board::kInvertLeft, board::kInvertRight);

SerialApi serialApi(core, &store, CAR_SERIAL_TOKEN, 115200);
WebApi webApi(core, wifiManager, store, CAR_API_KEY, board::kHttpPort);

RuntimeConfig defaultConfig() {
  RuntimeConfig cfg;
  cfg.max_linear = CAR_DEFAULT_MAX_LINEAR;
  cfg.max_angular = CAR_DEFAULT_MAX_ANGULAR;
  cfg.max_accel_linear = CAR_DEFAULT_MAX_ACCEL_LINEAR;
  cfg.max_accel_angular = CAR_DEFAULT_MAX_ACCEL_ANGULAR;
  cfg.watchdog_ms = CAR_DEFAULT_WATCHDOG_MS;
  cfg.action_duration_ms = CAR_DEFAULT_ACTION_DURATION_MS;
  cfg.action_speed = CAR_DEFAULT_ACTION_SPEED;
  cfg.wheel_base_m = board::kWheelBaseM;
  cfg.serial_enabled = (SERIAL_API_ENABLED != 0);
  return cfg;
}

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println();
  Serial.println("[car] ===== SSVEP 差速小车固件 v" CAR_FW_VERSION " =====");

  RuntimeConfig cfg = defaultConfig();
  bool fromNvs = store.load(cfg);
  cfg.serial_enabled = (SERIAL_API_ENABLED != 0);

  uint32_t now = millis();
  motorDriver.begin();       // 先让电机处于刹车状态
  motorDriver.brake();
  core.begin(cfg, now);

  wifiManager.begin(CAR_WIFI_SSID, CAR_WIFI_PASSWORD, CAR_AP_SSID_PREFIX, CAR_AP_PASSWORD,
                    board::kStaConnectTimeoutMs, now);
  webApi.begin();
  serialApi.begin();

  Serial.printf("[car] 配置来源=%s max_linear=%.2f m/s max_angular=%.2f rad/s watchdog=%ums\n",
                fromNvs ? "NVS" : "默认", cfg.max_linear, cfg.max_angular, cfg.watchdog_ms);
  Serial.println("[car] 提示：运动指令需带 ttl_ms；超时自动停车；POST /api/v1/stop 为最高优先级");
}

void loop() {
  static uint32_t lastControl = 0;
  static uint32_t lastLog = 0;
  const uint32_t now = millis();

  wifiManager.loop(now);
  webApi.loop();
  serialApi.loop();

  if (now - lastControl >= board::kCtlPeriodMs) {
    lastControl = now;
    core.tick(now);
    if (core.stopped()) {
      motorDriver.brake();
    } else {
      motorDriver.setNormalized(core.motorOutputs());
    }
  }

  if (now - lastLog >= board::kHealthLogPeriodMs) {
    lastLog = now;
    MotionStatus st = core.status(now);
    Serial.printf("[car] uptime=%lus state=%s stop_reason=%s seq=%ld acc=%lu rej=%lu wdog=%lu\n",
                  (unsigned long)(now / 1000), st.stopped ? "STOP" : "MOVE", st.stop_reason,
                  (long)st.last_seq, (unsigned long)st.accepted, (unsigned long)st.rejected,
                  (unsigned long)st.watchdog_stops);
  }

  delay(1);  // 让 WiFi 协议栈获得调度
}
