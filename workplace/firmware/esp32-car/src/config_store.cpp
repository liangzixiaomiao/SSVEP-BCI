#include "config_store.h"

#include <string.h>

namespace carapi {

bool ConfigStore::load(RuntimeConfig &cfg) {
  if (!prefs_.begin(kNamespace, false)) {
    snprintf(error_, sizeof(error_), "NVS 打开失败");
    return false;
  }
  bool stored = prefs_.isKey("ver");
  if (stored) {
    cfg.max_linear = prefs_.getFloat("max_lin", cfg.max_linear);
    cfg.max_angular = prefs_.getFloat("max_ang", cfg.max_angular);
    cfg.max_accel_linear = prefs_.getFloat("acc_lin", cfg.max_accel_linear);
    cfg.max_accel_angular = prefs_.getFloat("acc_ang", cfg.max_accel_angular);
    cfg.watchdog_ms = prefs_.getUShort("wdog", cfg.watchdog_ms);
    cfg.action_duration_ms = prefs_.getUShort("act_dur", cfg.action_duration_ms);
    cfg.action_speed = prefs_.getFloat("act_spd", cfg.action_speed);
    cfg.turn_in_place = prefs_.getBool("turn_ip", cfg.turn_in_place);
  }
  prefs_.end();
  return stored;
}

bool ConfigStore::save(const RuntimeConfig &cfg) {
  if (!prefs_.begin(kNamespace, false)) {
    snprintf(error_, sizeof(error_), "NVS 打开失败");
    return false;
  }
  prefs_.putUChar("ver", 1);
  prefs_.putFloat("max_lin", cfg.max_linear);
  prefs_.putFloat("max_ang", cfg.max_angular);
  prefs_.putFloat("acc_lin", cfg.max_accel_linear);
  prefs_.putFloat("acc_ang", cfg.max_accel_angular);
  prefs_.putUShort("wdog", cfg.watchdog_ms);
  prefs_.putUShort("act_dur", cfg.action_duration_ms);
  prefs_.putFloat("act_spd", cfg.action_speed);
  prefs_.putBool("turn_ip", cfg.turn_in_place);
  prefs_.end();
  error_[0] = '\0';
  return true;
}

void ConfigStore::reset() {
  if (prefs_.begin(kNamespace, false)) {
    prefs_.clear();
    prefs_.end();
  }
}

}  // namespace carapi
