// 板级配置：引脚 / PWM / 底盘几何（编译期固定，运行期只读）
#pragma once

#include <stdint.h>

namespace board {

// ---------------------------------------------------------------- 电机驱动
// 默认接线（L298N / TB6612 双路 H 桥，差速两轮 + 万向轮）
//   ENA / ENB -> PWM 使能（ESP32 LEDC）
//   IN1/IN2  -> 左电机方向；IN3/IN4 -> 右电机方向
constexpr int kPinEna = 25;
constexpr int kPinIn1 = 26;
constexpr int kPinIn2 = 27;
constexpr int kPinIn3 = 14;
constexpr int kPinIn4 = 12;
constexpr int kPinEnb = 13;

constexpr uint32_t kPwmHz = 20000;      // 20 kHz，避开可听噪声
constexpr uint8_t kPwmResolution = 10;  // 10 bit -> 0..1023
constexpr uint8_t kPwmChannelLeft = 0;
constexpr uint8_t kPwmChannelRight = 1;

//: 低于该占空比视为死区，直接刹车（防止电机堵转啸叫）
constexpr float kDeadband = 0.02f;

//: 左/右电机方向是否需要取反（按实际接线调整）
constexpr bool kInvertLeft = false;
constexpr bool kInvertRight = false;

// ---------------------------------------------------------------- 底盘几何
//: 轮距（左右轮中心距），米；按实车测量修改
constexpr float kWheelBaseM = 0.16f;
//: 轮径，米（仅用于文档/换算，开环 PWM 不参与闭环）
constexpr float kWheelDiameterM = 0.065f;

// ---------------------------------------------------------------- 网络/服务
constexpr uint16_t kHttpPort = 80;
constexpr uint32_t kStaConnectTimeoutMs = 15000;  // STA 连接超时后启用 AP
constexpr uint32_t kStaRetryIntervalMs = 30000;   // AP 模式下重试 STA 的间隔
constexpr uint32_t kCtlPeriodMs = 20;             // 控制周期 50Hz
constexpr uint32_t kHealthLogPeriodMs = 5000;

//: 1 = 启用串口 JSON 行指令通道（默认关闭，避免误下发）
#ifndef SERIAL_API_ENABLED
#define SERIAL_API_ENABLED 0
#endif

}  // namespace board
