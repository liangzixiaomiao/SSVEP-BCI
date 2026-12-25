// WiFi 管理：STA 优先，失败后开 AP 兜底；AP 期间周期性重试 STA
#pragma once

#include <Arduino.h>
#include <WiFi.h>

namespace carapi {

struct WifiInfo {
  const char *mode;  // "sta" / "ap_fallback" / "connecting"
  String ip;
  int rssi;
  bool sta_connected;
  bool ap_active;
};

class WifiManager {
 public:
  void begin(const char *ssid, const char *password, const char *ap_prefix,
             const char *ap_password, uint32_t sta_timeout_ms, uint32_t now_ms);
  void loop(uint32_t now_ms);
  WifiInfo info() const;
  bool staConnected() const { return WiFi.status() == WL_CONNECTED; }

 private:
  void startAp(uint32_t now_ms);
  void trySta(uint32_t now_ms);

  enum class State : uint8_t { Connecting, Sta, ApFallback };
  State state_ = State::Connecting;
  uint32_t deadline_ms_ = 0;
  uint32_t next_retry_ms_ = 0;
  String ssid_;
  String password_;
  String ap_ssid_;
  String ap_password_;
  uint32_t sta_timeout_ms_ = 15000;
  bool ap_active_ = false;
};

}  // namespace carapi
