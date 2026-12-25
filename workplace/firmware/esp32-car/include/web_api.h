// HTTP/JSON 接口层：只做 IO 与序列化，安全语义全部来自 CarCore
#pragma once

#include <Arduino.h>
#include <ArduinoJson.h>
#include <WebServer.h>

#include "car_types.h"
#include "config_store.h"
#include "core.h"
#include "wifi_manager.h"

namespace carapi {

class WebApi {
 public:
  WebApi(CarCore &core, WifiManager &wifi, ConfigStore &store, const char *token,
         uint16_t port = 80);

  void begin();
  void loop();

  uint32_t requestCount() const { return requests_; }
  const char *lastError() const { return last_error_; }

 private:
  void handleHealth();
  void handleState();
  void handleDrive();
  void handleStop();
  void handleCommand();
  void handleConfigGet();
  void handleConfigPost();
  void handleNotFound();

  bool authorized();
  void sendDoc(JsonDocument &doc, int http_code);
  void sendError(ErrCode code, int32_t seq, const char *msg, uint32_t now);
  void sendResult(const Command &cmd, const HandleResult &res, uint32_t now);

  CarCore &core_;
  WifiManager &wifi_;
  ConfigStore &store_;
  const char *token_;
  WebServer server_;
  uint32_t requests_ = 0;
  char last_error_[64] = {0};
};

}  // namespace carapi
