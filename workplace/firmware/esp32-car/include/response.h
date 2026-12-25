// 响应序列化：HTTP 与串口共用同一套字段，避免两条链路语义漂移
#pragma once

#include <ArduinoJson.h>

#include "car_types.h"

namespace carapi {

void addEnvelope(JsonDocument &doc, int32_t seq, bool ok, ErrCode code, uint32_t now);

void fillConfigJson(JsonObject obj, const RuntimeConfig &cfg);

void fillStatusJson(JsonObject obj, const MotionStatus &st, const RuntimeConfig &cfg);

//: 按指令类型填充 data 并组装完整响应（含错误分支）
void buildResultDoc(JsonDocument &doc, const Command &cmd, const HandleResult &res, uint32_t now);

//: 解析/校验错误响应
void buildErrorDoc(JsonDocument &doc, ErrCode code, int32_t seq, const char *message, uint32_t now);

}  // namespace carapi
