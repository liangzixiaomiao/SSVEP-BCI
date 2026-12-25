# 小车控制协议 v1（Car Control Protocol v1）

本协议用于「主机侧（PC / SSVEP 解码进程）」向「ESP32 差速小车」下发运动指令。
设计目标：**传输无关、可复现、安全优先**。

- 编码：UTF-8 JSON
- 主传输：HTTP/1.1 + JSON（默认）
- 可选传输：串口 JSON 行（UART，一行一条消息，`\n` 结尾）
- 版本字段：`v`，当前固定 `1`
- 时钟：**不要求主机与设备时钟同步**（见 §7 TTL）

---

## 1. 消息信封（Envelope）

所有「主机 → 设备」的指令都是同一个信封结构，与传输层无关。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `v` | int | 是 | 协议版本，必须为 `1` |
| `seq` | int | 是 | 单调递增序号，`0 ~ 2^31-1`，由主机维护 |
| `type` | string | 是 | `drive` / `action` / `stop` / `ping` / `config.set` |
| `ttl_ms` | int | drive/action 必填 | 本条指令有效期（毫秒），`1 ~ 2000` |
| `ts` | int | 否 | 主机发送时刻（Unix ms），**仅供参考**，设备不用于安全判断 |
| `params` | object | 视 type | 指令参数 |

示例：

```json
{
  "v": 1,
  "seq": 128,
  "type": "drive",
  "ttl_ms": 300,
  "ts": 1766551200123,
  "params": {"linear": 0.35, "angular": -0.2}
}
```

### 1.1 `drive`（连续速度控制，归一化）

`params`：

| 字段 | 类型 | 范围 | 说明 |
|---|---|---|---|
| `linear` | number | `[-1, 1]` | 线速度归一化；正=前进 |
| `angular` | number | `[-1, 1]` | 角速度归一化；正=左转（右手定则，Z 轴向上） |

设备将归一化值乘以配置上限得到物理量：
`v = linear * max_linear`（m/s），`ω = angular * max_angular`（rad/s）。
超出 `[-1,1]` 的数值会被**钳制**并在响应中返回 `data.clamped` 非空列表（明确告知被钳制的字段）。

`drive` 是**带租约的指令**：只在 `ttl_ms` 内有效，过期由设备自动停车（见 §7）。

### 1.2 `action`（离散动作，对应 SSVEP 四类）

`params`：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `action` | string | 是 | `forward` / `left` / `right` / `stop` |
| `duration_ms` | int | 否 | 动作保持时长，默认取设备配置 `action_duration_ms`，上限 5000 |
| `speed` | number | 否 | 归一化速度倍率 `[0,1]`，默认取配置 `action_speed` |

语义：设备把离散动作**映射为一条 drive 目标**并保持 `duration_ms`，到期自动停车。

| action | 等效 drive（差速） |
|---|---|
| `forward` | `linear=+speed`, `angular=0` |
| `left` | `linear=+speed*factor`, `angular=+speed`（弧线左转；配置 `turn_in_place` 时为原地左转 `linear=0`） |
| `right` | `linear=+speed*factor`, `angular=-speed`（弧线右转） |
| `stop` | 立即停止，等价于 `stop` 指令 |

### 1.3 `stop`（最高优先级、幂等）

`params` 可省略，或 `{"reason": "<≤32 字符>"}`。

安全语义（**必须实现**）：

1. `stop` **跳过** `seq` 单调性检查与 TTL 检查，任何时刻到达都立即生效；
2. `stop` 幂等：重复调用不改变状态，始终返回 `ok:true`；
3. 设备收到 `stop` 后必须清空速度租约、置目标速度 0，并在响应中返回 `data.stopped=true`；
4. `stop` 之后要恢复运动，必须收到新的、`seq` 更大的 `drive`/`action`。

### 1.4 `ping`（链路探测）

`params` 为空，返回 `ok:true` 与 `data.uptime_ms`。不改变运动状态，不受 TTL 约束（`ttl_ms` 缺省视为 1000）。

### 1.5 `config.set`（运行时配置，白名单）

`params`：

```json
{"patch": {"watchdog_ms": 600, "max_linear": 0.30, "action_duration_ms": 800}}
```

只允许修改下表「可运行时修改」的键，其它键（引脚、PWM 频率、轮距等）在编译期固定，运行期只读，修改请求返回 `invalid_params`。
写入成功后配置持久化到 NVS，重启后仍生效，并返回完整配置。

---

## 2. 响应结构

设备对所有指令返回同一结构（HTTP body 或串口一行）：

```json
{
  "v": 1,
  "seq": 128,
  "ok": true,
  "code": "ok",
  "ts": 182340,
  "data": {"linear": 0.35, "angular": -0.2, "clamped": [], "lease_ms": 300}
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `v` | int | 协议版本（恒为 1） |
| `seq` | int | 回显对应请求的 seq；无法解析时为 `-1` |
| `ok` | bool | 是否成功 |
| `code` | string | `"ok"` 或错误码（§3） |
| `error` | string | 仅失败时出现，人类可读说明 |
| `ts` | int | 设备运行时间（毫秒，uptime），便于延迟估算（非墙钟） |
| `data` | object | 类型相关数据 |

---

## 3. 错误码与 HTTP 状态映射

| code | HTTP | 含义 | 设备动作 |
|---|---|---|---|
| `ok` | 200 | 成功 | 执行 |
| `bad_request` | 400 | JSON 非法 / 信封缺字段 / 类型错误 | 不执行 |
| `unsupported_version` | 400 | `v != 1` | 不执行 |
| `unknown_type` | 400 | `type` 不在枚举内 | 不执行 |
| `invalid_params` | 400 | 参数越界（如 `ttl_ms>2000`）、非法 action、config 键只读 | 不执行 |
| `unauthorized` | 401 | 缺少/错误 `X-Car-Key` | 不执行 |
| `stale_seq` | 409 | `seq <= last_seq`（非 stop） | 不执行 |
| `expired` | 410 | 预留：指令在设备侧判定已过期（当前实现收到即执行或由 TTL 自动停车，不会返回此码） | 不执行 |
| `too_large` | 413 | body > 1024 字节 | 不执行 |
| `rate_limited` | 429 | 指令速率超限（>50 条/秒） | 不执行 |
| `not_ready` | 503 | 预留：运动控制未初始化 / 急停锁定 | 不执行 |
| `internal` | 500 | 内部错误 | 不执行 |

`stop` 永远不会因为 `expired` / `stale_seq` 被拒绝；`stop` 只可能返回 `unauthorized`（鉴权失败无法执行）或 `ok`。

---

## 4. HTTP 端点

Base path：`/api/v1`。鉴权：除 `GET /health` 外均需 `X-Car-Key: <key>` 或 `Authorization: Bearer <key>`。

| 方法 | 路径 | 鉴权 | 说明 |
|---|---|---|---|
| GET | `/api/v1/health` | 否 | 存活/网络/看门狗状态，用于发现设备 |
| GET | `/api/v1/state` | 是 | 当前运动状态、最近指令信息、计数器 |
| POST | `/api/v1/drive` | 是 | 信封 `type=drive`（`type` 可省略，端点即语义） |
| POST | `/api/v1/stop` | 是 | 停止；body 可为空 |
| GET | `/api/v1/config` | 是 | 读取生效配置 |
| POST | `/api/v1/config` | 是 | 等价 `config.set`，body 为 `{"patch":{...}}` 或完整信封 |
| POST | `/api/v1/command` | 是 | 通用入口，按信封 `type` 分发（串口/HTTP 行为一致） |

### 4.1 `GET /health`

```json
{"v":1,"ok":true,"code":"ok","ts":182340,
 "data":{"fw":"0.1.0","uptime_ms":182340,"mode":"sta","ip":"192.168.1.42","rssi":-63,
         "watchdog_ms":800,"moving":false,"stopped":true,"last_cmd_age_ms":120}}
```

`mode`：`sta` / `ap` / `ap_fallback`（STA 连接失败后启用的兜底热点）。

### 4.2 `GET /state`

```json
{"v":1,"ok":true,"code":"ok","ts":182340,
 "data":{
   "moving":true,
   "stopped":false,
   "linear":0.32,"angular":-0.18,
   "target_linear":0.35,"target_angular":-0.2,
   "motors":{"left":0.28,"right":0.41},
   "last_seq":128,"last_cmd_age_ms":45,"last_stop_reason":"",
   "lease_remaining_ms":255,"watchdog_ms":800,
   "counters":{"accepted":97,"rejected":3,"expired":0,"watchdog_stops":1},
   "config":{"max_linear":0.45,"max_angular":1.6,"max_accel_linear":1.2,
             "max_accel_angular":4.0,"wheel_base_m":0.16,"watchdog_ms":800,
             "action_duration_ms":800,"action_speed":0.5,"turn_in_place":false}
 }}
```

---

## 5. 串口 JSON 行（可选传输）

- 物理层：UART，默认 `115200 8N1`，一行一条 JSON，`\n` 结尾，单行 ≤ 1024 字节。
- 与 HTTP 完全同构：同一信封、同一响应、同一错误码。
- 串口鉴权：设备侧可用编译期 `SERIAL_API_TOKEN`；为空表示串口免鉴权（仅限本地调试，**默认关闭串口指令通道**）。
- 超长行直接丢弃并回 `{"ok":false,"code":"too_large"}`。

---

## 6. 限速与加速度限制

1. **归一化钳制**（主机 + 设备双重）：`linear/angular` 落入 `[-1,1]`。
2. **物理上限**（设备）：`|v| ≤ max_linear`，`|ω| ≤ max_angular`。
3. **加速度限幅**（设备）：每个控制周期（默认 20 ms）按
   `max_accel_linear`（m/s²）、`max_accel_angular`（rad/s²）对实际输出做斜坡，
   因此指令阶跃会被平滑，避免打滑/过流。
4. 差速运动学（默认底盘）：
   `v_left = v - ω*W/2`，`v_right = v + ω*W/2`，`W` = 轮距；
   占空比 `d = v_wheel / (max_linear + max_angular*W/2)`，再钳制到 `[-1,1]`。

---

## 7. 安全语义：TTL、看门狗、断线

| 机制 | 参数 | 行为 |
|---|---|---|
| 指令租约（TTL） | `ttl_ms`，默认 300，上限 2000 | 设备在**收到指令时刻**开始计时（不依赖跨机时钟，最坏多算单程网络延迟）。租约到期仍无新指令 → 自动停车，`last_stop_reason="ttl_expired"` |
| 看门狗 | `watchdog_ms`，默认 800 | 超过该时间**任何**合法运动指令都未到达（链接断开/主机崩溃）→ 自动停车，`last_stop_reason="watchdog"` |
| 超时恢复 | — | 自动停车后必须收到新指令才恢复运动；不接受「自动续跑」 |
| 非法/过期指令 | — | 不改变当前运动状态，仅返回错误码；不延长租约 |

优先级（高 → 低）：`stop` 指令 > 看门狗/租约超时 > `drive`/`action` > `config.set` > `ping`。

关于时钟：因为所有安全判断都用**设备本地单调时钟 + 到达时刻**，所以不存在时间戳不同步导致的误判；
主机 `ts` 只用于离线测延迟，设备从不据此拒绝指令。

---

## 8. 扩展预留

- `type` 为开放枚举，未知值返回 `unknown_type`，便于后续加 `mecanum`（横移）、`led`、`calib` 等；
- 底盘运动学由 `ChassisKinematics` 抽象，差速为默认实现，麦轮/全向可新增实现而不改协议；
- 协议版本升级：`v=2` 时设备对 `v=1` 保持兼容或返回 `unsupported_version`，由 `PROTOCOL_MIN/MAX` 编译期声明。

---

## 9. 与 SSVEP 的衔接

主机侧解码输出（四类概率）→ `ActionMapper`（阈值 + 连续帧确认 + 低置信度回落到 `stop`）→ `CarClient.action(...)` / `CarClient.drive(...)`。
详见 `docs/car-api/ssvep-mapping.md`。
