// 底盘执行器抽象：默认差速；麦轮等可新增实现，不影响协议与核心逻辑
#pragma once

#include <Arduino.h>

#include "car_types.h"

namespace carapi {

class MotorDriver {
 public:
  virtual ~MotorDriver() {}
  virtual void begin() = 0;
  //: 归一化输出 [-1,1]，正=前进
  virtual void setNormalized(const MotorOutputs &out) = 0;
  virtual void brake() = 0;
};

struct DiffPins {
  int ena;
  int in1;
  int in2;
  int in3;
  int in4;
  int enb;
};

//: 双路 H 桥 + 两轮差速（左：ena/in1/in2，右：en b/in3/in4）
class DifferentialMotorDriver : public MotorDriver {
 public:
  DifferentialMotorDriver(const DiffPins &pins, uint32_t pwm_hz, uint8_t resolution_bits,
                          bool invert_left = false, bool invert_right = false);

  void begin() override;
  void setNormalized(const MotorOutputs &out) override;
  void brake() override;

 private:
  void applySide(uint8_t channel, int en_pin, int pin_a, int pin_b, float value, bool invert);
  uint32_t dutyFrom(float magnitude) const;

  DiffPins pins_;
  uint32_t pwm_hz_;
  uint8_t resolution_bits_;
  uint32_t max_duty_;
  bool invert_left_;
  bool invert_right_;
  bool ready_ = false;
};

}  // namespace carapi
