#include "web_api.h"

#include <string.h>

#include "board_pins.h"
#include "protocol.h"
#include "response.h"

#ifndef CAR_FW_VERSION
#define CAR_FW_VERSION "0.1.0"
#endif

namespace carapi {
namespace {
constexpr const char *kApi = "/api/v1";
const char *kHeaderKeys[] = {"X-Car-Key", "Authorization"};
}  // namespace

WebApi::WebApi(CarCore &core, WifiManager &wifi, ConfigStore &store, const char *token,
               uint16_t port)
    : core_(core), wifi_(wifi), store_(store), token_(token), server_(port) {}

void WebApi::begin() {
  server_.collectHeaders(kHeaderKeys, 2);
  server_.on(String(kApi) + "/health", HTTP_GET, [this]() { handleHealth(); });
  server_.on(String(kApi) + "/state", HTTP_GET, [this]() { handleState(); });
  server_.on(String(kApi) + "/drive", HTTP_POST, [this]() { handleDrive(); });
  server_.on(String(kApi) + "/stop", HTTP_POST, [this]() { handleStop(); });
  server_.on(String(kApi) + "/command", HTTP_POST, [this]() { handleCommand(); });
  server_.on(String(kApi) + "/config", HTTP_GET, [this]() { handleConfigGet(); });
  server_.on(String(kApi) + "/config", HTTP_POST, [this]() { handleConfigPost(); });
  server_.onNotFound([this]() { handleNotFound(); });
  server_.begin();
  Serial.println("[http] HTTP 服务已启动");
}

void WebApi::loop() { server_.handleClient(); }

// ---------------------------------------------------------------- 鉴权

bool WebApi::authorized() {
  if (token_ == nullptr || token_[0] == '\0') return true;
  String key = server_.header("X-Car-Key");
  if (key.length() == 0) {
    String auth = server_.header("Authorization");
    if (auth.startsWith("Bearer ")) key = auth.substring(7);
  }
  return key == token_;
}

// ---------------------------------------------------------------- 发送

void WebApi::sendDoc(JsonDocument &doc, int http_code) {
  String payload;
  payload.reserve(512);
  serializeJson(doc, payload);
  server_.sendHeader("Connection", "close");
  server_.send(http_code, "application/json", payload);
}

void WebApi::sendError(ErrCode code, int32_t seq, const char *msg, uint32_t now) {
  JsonDocument doc;
  buildErrorDoc(doc, code, seq, msg, now);
  sendDoc(doc, httpStatus(code));
}

void WebApi::sendResult(const Command &cmd, const HandleResult &res, uint32_t now) {
  JsonDocument doc;
  buildResultDoc(doc, cmd, res, now);
  sendDoc(doc, res.ok() ? 200 : httpStatus(res.code));
}

// ---------------------------------------------------------------- 处理器

void WebApi::handleHealth() {
  requests_++;
  uint32_t now = millis();
  JsonDocument doc;
  addEnvelope(doc, -1, true, ErrCode::Ok, now);
  JsonObject data = doc["data"].to<JsonObject>();
  WifiInfo info = wifi_.info();
  data["fw"] = CAR_FW_VERSION;
  data["uptime_ms"] = now;
  data["mode"] = info.mode;
  data["ip"] = info.ip;
  data["rssi"] = info.rssi;
  data["watchdog_ms"] = core_.config().watchdog_ms;
  MotionStatus st = core_.status(now);
  data["moving"] = !st.stopped;
  data["stopped"] = st.stopped;
  data["last_cmd_age_ms"] = st.last_cmd_age_ms;
  sendDoc(doc, 200);
}

void WebApi::handleState() {
  requests_++;
  if (!authorized()) {
    sendError(ErrCode::Unauthorized, -1, "缺少或错误的 X-Car-Key", millis());
    return;
  }
  uint32_t now = millis();
  JsonDocument doc;
  addEnvelope(doc, -1, true, ErrCode::Ok, now);
  JsonObject data = doc["data"].to<JsonObject>();
  fillStatusJson(data, core_.status(now), core_.config());
  sendDoc(doc, 200);
}

void WebApi::handleDrive() {
  requests_++;
  if (!authorized()) {
    sendError(ErrCode::Unauthorized, -1, "缺少或错误的 X-Car-Key", millis());
    return;
  }
  String body = server_.arg("plain");
  if (body.length() > kMaxBodyBytes) {
    sendError(ErrCode::TooLarge, -1, "请求体超过 1024 字节", millis());
    return;
  }
  uint32_t now = millis();
  Command cmd;
  char err[64] = {0};
  ErrCode code = parseCommand(body.c_str(), body.length(), cmd, "drive", err, sizeof(err));
  if (code != ErrCode::Ok) {
    sendError(code, cmd.seq, err, now);
    return;
  }
  sendResult(cmd, core_.handle(cmd, now), now);
}

void WebApi::handleStop() {
  requests_++;
  if (!authorized()) {
    sendError(ErrCode::Unauthorized, -1, "缺少或错误的 X-Car-Key", millis());
    return;
  }
  String body = server_.arg("plain");
  uint32_t now = millis();
  Command cmd;
  cmd.type = CmdType::Stop;
  cmd.seq = -1;
  copyReason(cmd.reason, sizeof(cmd.reason), "host_stop");
  if (body.length() > 0) {  // 空 body 也允许停车（安全性优先）
    char err[64] = {0};
    Command parsed;
    ErrCode code = parseCommand(body.c_str(), body.length(), parsed, "stop", err, sizeof(err));
    if (code != ErrCode::Ok) {
      sendError(code, parsed.seq, err, now);
      return;
    }
    cmd = parsed;
  }
  sendResult(cmd, core_.handle(cmd, now), now);
}

void WebApi::handleCommand() {
  requests_++;
  if (!authorized()) {
    sendError(ErrCode::Unauthorized, -1, "缺少或错误的 X-Car-Key", millis());
    return;
  }
  String body = server_.arg("plain");
  if (body.length() > kMaxBodyBytes) {
    sendError(ErrCode::TooLarge, -1, "请求体超过 1024 字节", millis());
    return;
  }
  uint32_t now = millis();
  Command cmd;
  char err[64] = {0};
  ErrCode code = parseCommand(body.c_str(), body.length(), cmd, nullptr, err, sizeof(err));
  if (code != ErrCode::Ok) {
    sendError(code, cmd.seq, err, now);
    return;
  }
  HandleResult res = core_.handle(cmd, now);
  if (cmd.type == CmdType::ConfigSet && res.ok()) store_.save(core_.config());
  sendResult(cmd, res, now);
}

void WebApi::handleConfigGet() {
  requests_++;
  if (!authorized()) {
    sendError(ErrCode::Unauthorized, -1, "缺少或错误的 X-Car-Key", millis());
    return;
  }
  uint32_t now = millis();
  JsonDocument doc;
  addEnvelope(doc, -1, true, ErrCode::Ok, now);
  JsonObject data = doc["data"].to<JsonObject>();
  JsonObject cfg = data["config"].to<JsonObject>();
  fillConfigJson(cfg, core_.config());
  sendDoc(doc, 200);
}

void WebApi::handleConfigPost() {
  requests_++;
  if (!authorized()) {
    sendError(ErrCode::Unauthorized, -1, "缺少或错误的 X-Car-Key", millis());
    return;
  }
  String body = server_.arg("plain");
  uint32_t now = millis();

  // 允许三种 body：完整信封 / {"patch":{...}} / 裸配置对象
  JsonDocument probe;
  DeserializationError jerr = deserializeJson(probe, body);
  if (jerr || !probe.is<JsonObject>()) {
    sendError(ErrCode::BadRequest, -1, "JSON 解析失败", now);
    return;
  }
  String envelope = body;
  if (probe["v"].isNull() && probe["params"].isNull()) {
    JsonDocument wrap;
    wrap["v"] = kProtocolVersion;
    wrap["seq"] = core_.status(now).last_seq + 1;
    wrap["type"] = "config.set";
    if (probe["patch"].isNull()) {
      wrap["params"]["patch"] = probe.as<JsonObject>();
    } else {
      wrap["params"]["patch"] = probe["patch"];
    }
    envelope = "";
    serializeJson(wrap, envelope);
  }

  Command cmd;
  char err[64] = {0};
  ErrCode code = parseCommand(envelope.c_str(), envelope.length(), cmd, "config.set", err, sizeof(err));
  if (code != ErrCode::Ok) {
    sendError(code, cmd.seq, err, now);
    return;
  }
  HandleResult res = core_.handle(cmd, now);
  if (res.ok()) store_.save(core_.config());
  sendResult(cmd, res, now);
}

void WebApi::handleNotFound() {
  requests_++;
  JsonDocument doc;
  buildErrorDoc(doc, ErrCode::BadRequest, -1, "未知端点", millis());
  sendDoc(doc, 404);
}

}  // namespace carapi
