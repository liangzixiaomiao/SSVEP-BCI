#include "motor.h"

#include <math.h>

#include "board_pins.h"

namespace carapi {

DifferentialMotorDriver::DifferentialMotorDriver(const DiffPins &pins, uint32_t pwm_hz,
                                                 uint8_t resolution_bits, bool invert_left,
                                                 bool invert_right)
    : pins_(pins),
      pwm_hz_(pwm_hz),
      resolution_bits_(resolution_bits),
      max_duty_((1u << resolution_bits) - 1),
      invert_left_(invert_left),
      invert_right_(invert_right) {}

void DifferentialMotorDriver::begin() {
  pinMode(pins_.in1, OUTPUT);
  pinMode(pins_.in2, OUTPUT);
  pinMode(pins_.in3, OUTPUT);
  pinMode(pins_.in4, OUTPUT);

#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcAttach(pins_.ena, pwm_hz_, resolution_bits_);
  ledcAttach(pins_.enb, pwm_hz_, resolution_bits_);
#else
  ledcSetup(board::kPwmChannelLeft, pwm_hz_, resolution_bits_);
  ledcSetup(board::kPwmChannelRight, pwm_hz_, resolution_bits_);
  ledcAttachPin(pins_.ena, board::kPwmChannelLeft);
  ledcAttachPin(pins_.enb, board::kPwmChannelRight);
#endif

  ready_ = true;
  brake();
}

uint32_t DifferentialMotorDriver::dutyFrom(float magnitude) const {
  float clamped = fabsf(magnitude);
  if (clamped > 1.0f) clamped = 1.0f;
  if (clamped < board::kDeadband) return 0;
  return (uint32_t)(clamped * (float)max_duty_ + 0.5f);
}

void DifferentialMotorDriver::applySide(uint8_t channel, int en_pin, int pin_a, int pin_b,
                                        float value, bool invert) {
  if (invert) value = -value;
  uint32_t duty = dutyFrom(value);
  if (duty == 0) {
    // 死区内刹车：两相都拉低，避免低速啸叫与发热
    digitalWrite(pin_a, LOW);
    digitalWrite(pin_b, LOW);
  } else if (value > 0.0f) {
    digitalWrite(pin_a, HIGH);
    digitalWrite(pin_b, LOW);
  } else {
    digitalWrite(pin_a, LOW);
    digitalWrite(pin_b, HIGH);
  }
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcWrite(en_pin, duty);
#else
  ledcWrite(channel, duty);
#endif
}

void DifferentialMotorDriver::setNormalized(const MotorOutputs &out) {
  if (!ready_) return;
  applySide(board::kPwmChannelLeft, pins_.ena, pins_.in1, pins_.in2, out.left, invert_left_);
  applySide(board::kPwmChannelRight, pins_.enb, pins_.in3, pins_.in4, out.right, invert_right_);
}

void DifferentialMotorDriver::brake() {
  if (!ready_) return;
  digitalWrite(pins_.in1, LOW);
  digitalWrite(pins_.in2, LOW);
  digitalWrite(pins_.in3, LOW);
  digitalWrite(pins_.in4, LOW);
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcWrite(pins_.ena, 0);
  ledcWrite(pins_.enb, 0);
#else
  ledcWrite(board::kPwmChannelLeft, 0);
  ledcWrite(board::kPwmChannelRight, 0);
#endif
}

}  // namespace carapi
