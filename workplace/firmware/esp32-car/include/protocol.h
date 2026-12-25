// 协议 v1 解析：JSON -> Command（依赖 ArduinoJson，可在 native 环境编译测试）
#pragma once

#include <stddef.h>

#include "car_types.h"

namespace carapi {

//: 解析并校验一条指令信封。
//: default_type 用于 `/api/v1/drive`、`/api/v1/stop` 这类"端点即语义"的场景；
//: 传 nullptr 表示必须显式带 type 字段。
//: 失败时返回错误码，并把人类可读原因写入 err（可为 nullptr）。
ErrCode parseCommand(const char *body, size_t len, Command &out,
                     const char *default_type, char *err, size_t err_len);

//: 供串口/HTTP 文本入口复用的 32 字节 reason 复制
void copyReason(char *dst, size_t dst_len, const char *src);

}  // namespace carapi
