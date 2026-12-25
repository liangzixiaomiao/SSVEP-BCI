#include "protocol.h"

#include <ArduinoJson.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

namespace carapi {
namespace {

void setError(char *err, size_t err_len, const char *msg) {
  if (err != nullptr && err_len > 0) {
    strncpy(err, msg, err_len - 1);
    err[err_len - 1] = '\0';
  }
}

bool parseActionKind(const char *name, ActionKind &out) {
  if (name == nullptr) return false;
  if (strcmp(name, "forward") == 0) {
    out = ActionKind::Forward;
    return true;
  }
  if (strcmp(name, "left") == 0) {
    out = ActionKind::Left;
    return true;
  }
  if (strcmp(name, "right") == 0) {
    out = ActionKind::Right;
    return true;
  }
  if (strcmp(name, "stop") == 0) {
    out = ActionKind::Stop;
    return true;
  }
  return false;
}

bool isFiniteNumber(float v) { return !isnan(v) && !isinf(v); }

}  // namespace

void copyReason(char *dst, size_t dst_len, const char *src) {
  if (dst == nullptr || dst_len == 0) return;
  if (src == nullptr) {
    dst[0] = '\0';
    return;
  }
  strncpy(dst, src, dst_len - 1);
  dst[dst_len - 1] = '\0';
}

ErrCode parseCommand(const char *body, size_t len, Command &out, const char *default_type,
                     char *err, size_t err_len) {
  if (body == nullptr || len == 0) {
    setError(err, err_len, "请求体为空");
    return ErrCode::BadRequest;
  }
  if (len > kMaxBodyBytes) {
    setError(err, err_len, "请求体超过 1024 字节");
    return ErrCode::TooLarge;
  }

  JsonDocument doc;
  DeserializationError jerr = deserializeJson(doc, body, len);
  if (jerr) {
    setError(err, err_len, "JSON 解析失败");
    return ErrCode::BadRequest;
  }
  if (!doc.is<JsonObject>()) {
    setError(err, err_len, "消息必须是 JSON 对象");
    return ErrCode::BadRequest;
  }

  JsonVariantConst v = doc["v"];
  if (v.isNull()) {
    setError(err, err_len, "缺少字段 v");
    return ErrCode::BadRequest;
  }
  if (!v.is<int>()) {
    setError(err, err_len, "字段 v 必须是整数");
    return ErrCode::BadRequest;
  }
  if (v.as<int>() != kProtocolVersion) {
    setError(err, err_len, "不支持的协议版本");
    return ErrCode::UnsupportedVersion;
  }

  JsonVariantConst seq = doc["seq"];
  if (seq.isNull()) {
    setError(err, err_len, "缺少字段 seq");
    return ErrCode::BadRequest;
  }
  if (!seq.is<int>()) {
    setError(err, err_len, "字段 seq 必须是整数");
    return ErrCode::BadRequest;
  }
  out.seq = seq.as<int>();
  if (out.seq < 0 || out.seq > kMaxSeq) {
    setError(err, err_len, "seq 超出范围");
    return ErrCode::InvalidParams;
  }

  const char *type = doc["type"] | default_type;
  if (type == nullptr) {
    setError(err, err_len, "缺少字段 type");
    return ErrCode::BadRequest;
  }

  JsonVariantConst params = doc["params"];
  if (!params.isNull() && !params.is<JsonObjectConst>()) {
    setError(err, err_len, "字段 params 必须是对象");
    return ErrCode::BadRequest;
  }

  // ---- 按类型填充
  if (strcmp(type, "drive") == 0) {
    out.type = CmdType::Drive;
    if (doc["ttl_ms"].isNull()) {
      setError(err, err_len, "drive 必须带 ttl_ms");
      return ErrCode::BadRequest;
    }
    if (!doc["ttl_ms"].is<int>()) {
      setError(err, err_len, "ttl_ms 必须是整数");
      return ErrCode::BadRequest;
    }
    int ttl = doc["ttl_ms"].as<int>();
    if (ttl < kMinTtlMs || ttl > kMaxTtlMs) {
      setError(err, err_len, "ttl_ms 超出 1..2000");
      return ErrCode::InvalidParams;
    }
    out.ttl_ms = (uint16_t)ttl;

    JsonVariantConst lin = params["linear"];
    JsonVariantConst ang = params["angular"];
    if (lin.isNull() || ang.isNull()) {
      setError(err, err_len, "drive 需要 linear 与 angular");
      return ErrCode::InvalidParams;
    }
    if (!lin.is<float>() || !ang.is<float>() || !isFiniteNumber(lin.as<float>()) ||
        !isFiniteNumber(ang.as<float>())) {
      setError(err, err_len, "linear/angular 必须是有限数值");
      return ErrCode::InvalidParams;
    }
    out.linear = lin.as<float>();
    out.angular = ang.as<float>();
    return ErrCode::Ok;
  }

  if (strcmp(type, "action") == 0) {
    out.type = CmdType::Action;
    if (doc["ttl_ms"].isNull()) {
      setError(err, err_len, "action 必须带 ttl_ms");
      return ErrCode::BadRequest;
    }
    int ttl = doc["ttl_ms"] | kMaxTtlMs;
    if (ttl < kMinTtlMs || ttl > kMaxTtlMs) {
      setError(err, err_len, "ttl_ms 超出 1..2000");
      return ErrCode::InvalidParams;
    }
    out.ttl_ms = (uint16_t)ttl;

    JsonVariantConst action = params["action"];
    if (!action.is<const char *>() || !parseActionKind(action.as<const char *>(), out.action)) {
      setError(err, err_len, "action 必须是 forward/left/right/stop");
      return ErrCode::InvalidParams;
    }
    if (!params["duration_ms"].isNull()) {
      if (!params["duration_ms"].is<int>()) {
        setError(err, err_len, "duration_ms 必须是整数");
        return ErrCode::InvalidParams;
      }
      int duration = params["duration_ms"].as<int>();
      if (duration < 1 || duration > 5000) {
        setError(err, err_len, "duration_ms 超出 1..5000");
        return ErrCode::InvalidParams;
      }
      out.has_duration = true;
      out.duration_ms = (uint16_t)duration;
    }
    if (!params["speed"].isNull()) {
      if (!params["speed"].is<float>()) {
        setError(err, err_len, "speed 必须是数值");
        return ErrCode::InvalidParams;
      }
      float speed = params["speed"].as<float>();
      if (!isFiniteNumber(speed) || speed < 0.0f || speed > 1.0f) {
        setError(err, err_len, "speed 超出 0..1");
        return ErrCode::InvalidParams;
      }
      out.has_speed = true;
      out.speed = speed;
    }
    return ErrCode::Ok;
  }

  if (strcmp(type, "stop") == 0) {
    out.type = CmdType::Stop;
    JsonVariantConst reason = params["reason"];
    if (!reason.isNull()) {
      if (!reason.is<const char *>()) {
        setError(err, err_len, "reason 必须是字符串");
        return ErrCode::InvalidParams;
      }
      const char *text = reason.as<const char *>();
      if (strlen(text) > 32) {
        setError(err, err_len, "reason 最长 32 字符");
        return ErrCode::InvalidParams;
      }
      copyReason(out.reason, sizeof(out.reason), text);
    } else {
      copyReason(out.reason, sizeof(out.reason), "host_stop");
    }
    return ErrCode::Ok;
  }

  if (strcmp(type, "ping") == 0) {
    out.type = CmdType::Ping;
    return ErrCode::Ok;
  }

  if (strcmp(type, "config.set") == 0) {
    out.type = CmdType::ConfigSet;
    JsonVariantConst patch = params["patch"];
    if (!patch.is<JsonObjectConst>() || patch.as<JsonObjectConst>().size() == 0) {
      setError(err, err_len, "config.set 需要非空 patch 对象");
      return ErrCode::InvalidParams;
    }
    for (JsonPairConst kv : patch.as<JsonObjectConst>()) {
      const char *key = kv.key().c_str();
      if (kv.value().is<bool>()) {
        if (!out.patch.addBool(key, kv.value().as<bool>())) {
          setError(err, err_len, "patch 项过多");
          return ErrCode::InvalidParams;
        }
      } else if (kv.value().is<float>()) {
        if (!out.patch.addNumber(key, kv.value().as<float>())) {
          setError(err, err_len, "patch 项过多");
          return ErrCode::InvalidParams;
        }
      } else {
        setError(err, err_len, "patch 值必须是数值或布尔");
        return ErrCode::InvalidParams;
      }
    }
    return ErrCode::Ok;
  }

  setError(err, err_len, "未知指令类型");
  return ErrCode::UnknownType;
}

}  // namespace carapi
