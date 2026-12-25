// 复制为 secrets.h 后填写真实值；secrets.h 已在 .gitignore 中忽略，禁止入库。
#pragma once

// ---------------------------------------------------------------- WiFi
// STA（优先）：连接实验室/家里路由器
#define CAR_WIFI_SSID "your-wifi-ssid"
#define CAR_WIFI_PASSWORD "your-wifi-password"

// AP 兜底：STA 连不上时自动开热点，手机/PC 直连调试
// 密码至少 8 位；留空 "" 表示开放热点（不推荐）
#define CAR_AP_SSID_PREFIX "SSVEP-Car"
#define CAR_AP_PASSWORD "car12345678"

// ---------------------------------------------------------------- 鉴权
// 主机侧 HTTP 头 X-Car-Key 必须与此一致；上线前务必修改
#define CAR_API_KEY "change-me-please"

// ---------------------------------------------------------------- 串口通道（可选）
// 与 board_pins.h 的 SERIAL_API_ENABLED 配合：为 1 时串口指令行需要 auth 字段
#define CAR_SERIAL_TOKEN ""

// ---------------------------------------------------------------- 运行参数（首次启动默认值，可被 NVS 覆盖）
#define CAR_DEFAULT_MAX_LINEAR 0.45f
#define CAR_DEFAULT_MAX_ANGULAR 1.6f
#define CAR_DEFAULT_MAX_ACCEL_LINEAR 1.2f
#define CAR_DEFAULT_MAX_ACCEL_ANGULAR 4.0f
#define CAR_DEFAULT_WATCHDOG_MS 800
#define CAR_DEFAULT_ACTION_DURATION_MS 800
#define CAR_DEFAULT_ACTION_SPEED 0.5f
