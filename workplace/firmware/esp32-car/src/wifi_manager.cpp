#include "wifi_manager.h"

#include <Esp.h>

namespace carapi {
namespace {

String macSuffix() {
  uint64_t mac = ESP.getEfuseMac();
  char buf[7];
  snprintf(buf, sizeof(buf), "%06X", (uint32_t)(mac & 0xFFFFFF));
  return String(buf);
}

}  // namespace

void WifiManager::begin(const char *ssid, const char *password, const char *ap_prefix,
                        const char *ap_password, uint32_t sta_timeout_ms, uint32_t now_ms) {
  ssid_ = ssid;
  password_ = password;
  ap_password_ = ap_password;
  ap_ssid_ = String(ap_prefix) + "-" + macSuffix();
  sta_timeout_ms_ = sta_timeout_ms;

  WiFi.persistent(false);
  WiFi.setAutoReconnect(true);
  WiFi.mode(WIFI_STA);
  WiFi.setHostname("ssvep-car");
  trySta(now_ms);
  state_ = State::Connecting;
}

void WifiManager::trySta(uint32_t now_ms) {
  WiFi.begin(ssid_.c_str(), password_.c_str());
  deadline_ms_ = now_ms + sta_timeout_ms_;
}

void WifiManager::startAp(uint32_t now_ms) {
  WiFi.mode(WIFI_AP_STA);  // 保留 STA 重试能力
  bool ok = ap_password_.length() >= 8
                ? WiFi.softAP(ap_ssid_.c_str(), ap_password_.c_str())
                : WiFi.softAP(ap_ssid_.c_str());
  ap_active_ = ok;
  next_retry_ms_ = now_ms + 30000;
  Serial.printf("[wifi] STA 连接失败，已启用 AP 兜底: %s (%s)\n", ap_ssid_.c_str(),
                ok ? "ok" : "failed");
}

void WifiManager::loop(uint32_t now_ms) {
  switch (state_) {
    case State::Connecting:
      if (WiFi.status() == WL_CONNECTED) {
        state_ = State::Sta;
        Serial.printf("[wifi] STA 已连接: %s (rssi %d dBm)\n", WiFi.localIP().toString().c_str(),
                      WiFi.RSSI());
      } else if ((int32_t)(now_ms - deadline_ms_) >= 0) {
        startAp(now_ms);
        state_ = State::ApFallback;
      }
      break;

    case State::Sta:
      if (WiFi.status() != WL_CONNECTED) {
        Serial.println("[wifi] STA 断开，重新连接");
        state_ = State::Connecting;
        trySta(now_ms);
      }
      break;

    case State::ApFallback:
      // AP 兜底期间周期性重试 STA；成功后关闭 AP，避免双网段混乱
      if ((int32_t)(now_ms - next_retry_ms_) >= 0) {
        next_retry_ms_ = now_ms + 30000;
        if (WiFi.status() != WL_CONNECTED) {
          WiFi.begin(ssid_.c_str(), password_.c_str());
        }
      }
      if (WiFi.status() == WL_CONNECTED && ap_active_) {
        WiFi.softAPdisconnect(true);
        WiFi.mode(WIFI_STA);
        ap_active_ = false;
        state_ = State::Sta;
        Serial.printf("[wifi] 已切换到 STA: %s\n", WiFi.localIP().toString().c_str());
      }
      break;
  }
}

WifiInfo WifiManager::info() const {
  WifiInfo out;
  out.sta_connected = WiFi.status() == WL_CONNECTED;
  out.ap_active = ap_active_;
  if (out.sta_connected) {
    out.mode = state_ == State::Sta ? "sta" : "ap_fallback";
    out.ip = WiFi.localIP().toString();
    out.rssi = WiFi.RSSI();
  } else {
    out.mode = ap_active_ ? "ap_fallback" : "connecting";
    out.ip = ap_active_ ? WiFi.softAPIP().toString() : String("0.0.0.0");
    out.rssi = 0;
  }
  return out;
}

}  // namespace carapi
