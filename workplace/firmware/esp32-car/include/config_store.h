// 配置加载/持久化：编译期默认值 -> NVS 覆盖（只持久化可运行时修改的键）
#pragma once

#include <Arduino.h>
#include <Preferences.h>

#include "car_types.h"

namespace carapi {

class ConfigStore {
 public:
  //: 读取 NVS 并覆盖默认配置；返回是否曾保存过
  bool load(RuntimeConfig &cfg);
  bool save(const RuntimeConfig &cfg);
  void reset();
  const char *lastError() const { return error_; }

 private:
  Preferences prefs_;
  char error_[64] = {0};
  static constexpr const char *kNamespace = "carapi";
};

}  // namespace carapi
