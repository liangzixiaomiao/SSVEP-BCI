#include "serial_api.h"

#include <string.h>

#include "board_pins.h"
#include "protocol.h"
#include "response.h"

namespace carapi {

SerialApi::SerialApi(CarCore &core, ConfigStore *store, const char *token, uint32_t baud)
    : core_(core), store_(store), token_(token), baud_(baud) {}

void SerialApi::begin() {
#if SERIAL_API_ENABLED
  enabled_ = true;
  authenticated_ = (token_ == nullptr || token_[0] == '\0');
  Serial.printf("[serial] JSON 行通道已启用（%u 8N1，鉴权=%s）\n", (unsigned)baud_,
                authenticated_ ? "off" : "on");
#else
  enabled_ = false;
  Serial.println("[serial] JSON 行通道已关闭（编译期 SERIAL_API_ENABLED=0，仅输出日志）");
#endif
}

bool SerialApi::checkAuth(const char *line) {
  if (token_ == nullptr || token_[0] == '\0') return true;
  if (strncmp(line, "AUTH ", 5) != 0) return false;
  const char *given = line + 5;
  size_t n = strlen(given);
  while (n > 0 && (given[n - 1] == '\r' || given[n - 1] == ' ')) n--;
  return strlen(token_) == n && strncmp(given, token_, n) == 0;
}

void SerialApi::loop() {
  if (!enabled_) {
    // 关闭时只清空缓冲，避免误把调试输出当成指令
    while (Serial.available()) Serial.read();
    return;
  }
  while (Serial.available()) {
    int ch = Serial.read();
    if (ch < 0) break;
    if (ch == '\n') {
      if (!overflow_) {
        buf_[len_] = '\0';
        handleLine(buf_, len_);
      } else {
        JsonDocument doc;
        buildErrorDoc(doc, ErrCode::TooLarge, -1, "单行超过 1024 字节", millis());
        String out;
        serializeJson(doc, out);
        Serial.println(out);
      }
      len_ = 0;
      overflow_ = false;
      continue;
    }
    if (ch == '\r') continue;
    if (len_ < sizeof(buf_) - 1) {
      buf_[len_++] = (char)ch;
    } else {
      overflow_ = true;
    }
  }
}

void SerialApi::handleLine(char *line, size_t len) {
  if (len == 0) return;
  uint32_t now = millis();

  if (!authenticated_) {
    if (checkAuth(line)) {
      authenticated_ = true;
      JsonDocument doc;
      addEnvelope(doc, -1, true, ErrCode::Ok, now);
      doc["data"]["authenticated"] = true;
      String out;
      serializeJson(doc, out);
      Serial.println(out);
    } else {
      JsonDocument doc;
      buildErrorDoc(doc, ErrCode::Unauthorized, -1, "先发送 AUTH <token> 完成鉴权", now);
      String out;
      serializeJson(doc, out);
      Serial.println(out);
    }
    return;
  }

  Command cmd;
  char err[64] = {0};
  ErrCode code = parseCommand(line, len, cmd, nullptr, err, sizeof(err));
  if (code != ErrCode::Ok) {
    JsonDocument doc;
    buildErrorDoc(doc, code, cmd.seq, err, now);
    String out;
    serializeJson(doc, out);
    Serial.println(out);
    return;
  }
  HandleResult res = core_.handle(cmd, now);
  if (cmd.type == CmdType::ConfigSet && res.ok() && store_ != nullptr) {
    store_->save(core_.config());
  }
  JsonDocument doc;
  buildResultDoc(doc, cmd, res, now);
  String out;
  serializeJson(doc, out);
  Serial.println(out);
}

}  // namespace carapi
