// 串口 JSON 行通道（可选，默认关闭）：与 HTTP 完全同构的信封/响应
#pragma once

#include <Arduino.h>

#include "car_types.h"
#include "config_store.h"
#include "core.h"

namespace carapi {

class SerialApi {
 public:
  SerialApi(CarCore &core, ConfigStore *store, const char *token, uint32_t baud);

  void begin();
  void loop();

  bool enabled() const { return enabled_; }

 private:
  void handleLine(char *line, size_t len);
  bool checkAuth(const char *line);

  CarCore &core_;
  ConfigStore *store_;
  const char *token_;
  uint32_t baud_;
  bool enabled_ = false;
  bool authenticated_ = false;
  char buf_[kMaxBodyBytes + 2] = {0};
  size_t len_ = 0;
  bool overflow_ = false;
};

}  // namespace carapi
