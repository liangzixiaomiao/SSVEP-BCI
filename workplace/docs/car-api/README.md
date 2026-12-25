# car-api —— 通用小车控制 API（协议 v1，已并入 SSVEP 工程）

面向 SSVEP 脑控场景的小车控制模块：协议 + ESP32 固件 + 主机侧 Python 客户端 + 测试。
现已并入本仓库的工程层，位置如下：

| 组成 | 本项目路径 | 说明 |
| --- | --- | --- |
| 主机侧客户端 | `workplace/src/ssvep/control/carapi/` | 统一 `CarClient`，含 HTTP / Mock 两种实现，仅标准库 |
| 实时网关 | `workplace/src/ssvep/control/gateway.py` | `build_gateway()` 把解码指令接到 `CarClient` |
| 协议文档 | `workplace/docs/car-api/protocol.md` | 协议 v1 规范（端点/字段/错误码/安全语义） |
| 四类映射 | `workplace/docs/car-api/ssvep-mapping.md` | SSVEP 四类 → 动作映射与安全红线 |
| 接线烧录 | `workplace/docs/car-api/wiring-and-flash.md` | 接线、密钥、编译烧录步骤 |
| JSON Schema | `workplace/docs/car-api/car-api-v1.schema.json` | 指令信封 schema（与代码枚举同步校验） |
| 固件 | `workplace/firmware/esp32-car/` | PlatformIO 工程（ESP32 + Arduino） |

## 1. 主机侧包结构

```
src/ssvep/control/carapi/
├── protocol.py        # 信封校验、指令构造、错误码
├── device_model.py    # 设备侧参考状态机（协议语义单一事实来源）
├── client.py          # 统一接口 CarClient + seq 管理
├── http_client.py     # HTTP/JSON 实现（超时/重试/限幅）
├── mock_client.py     # 进程内 Mock（虚拟时钟 + 故障注入）
├── fake_server.py     # 本地假服务器（真实 HTTP，无硬件）
├── ssvep_mapping.py   # 四类映射 + 阈值/确认/低置信度停车
├── errors.py          # 主机侧异常类型
├── demo.py            # 可执行 Demo（假服务器 / Mock）
└── bench.py           # 链路延迟基准（仅模拟环境）
```

## 2. 快速开始（不需要任何硬件）

```bash
cd workplace
export PYTHONPATH=src            # 未 pip install -e 时

# 单元测试（全量 161 项，含 car-api 的 83 项）
python -m pytest

# Demo：自动起本地假服务器，跑 health → config → drive 扫描 → 四类动作 → stop → TTL 自动停车
python -m ssvep.control.carapi.demo

# Demo：进程内 Mock（零网络）
python -m ssvep.control.carapi.demo --mock

# 链路延迟基准（默认本地假服务器；实机需 --url 并现场标注网络环境）
python -m ssvep.control.carapi.bench --count 200

# 端到端：回放 → 滑窗 → 防抖 → CarClient(http) → 假服务器
python scripts/car_gateway_demo.py
```

## 3. 主机侧接口速览

```python
from ssvep.control.carapi import make_client

client = make_client("mock")          # 进程内设备；或 "http" + base_url/token
client.health()                       # 无需鉴权，用于发现设备
client.drive(0.35, 0.0)               # 归一化线速度/角速度，自动钳制到 [-1,1]
client.action("left", duration_ms=400) # 离散动作（SSVEP 四类）
client.stop()                         # 幂等、最高优先级
client.set_config({"watchdog_ms": 600})
client.state()                        # 实际速度、电机输出、计数器、最近停止原因
```

- `seq` 自动递增，无需手工维护；
- 归一化值在构造指令时钳制；设备侧还有物理上限 + 加速度限幅（双重保护）；
- 超时抛 `CarTimeoutError`，链路异常抛 `CarTransportError`，鉴权失败抛 `CarAuthError`，
  设备拒绝（`stale_seq`/`invalid_params`/...）抛 `CarApiError`（带 `code` 与 `http_status`）；
- 重试使用**同一个 seq**，设备按幂等重放处理，不会重复执行运动。

### 3.1 接到实时网关

`build_gateway()` 支持三档，串口通道保持关闭：

| `control.gateway` | 实际网关 | 网络 | 用途 |
| --- | --- | --- | --- |
| `log`（默认） | `LogGateway` | 无 | 离线回放，仅记录指令 |
| `mock` | `CarClientGateway(MockCarClient)` | 无 | 联调协议/防抖/停车语义 |
| `http` | `CarClientGateway(HttpCarClient)` | 有 | 对接假服务器或实车 |

- `http` 默认**禁止真实下发**：`control.car.base_url` 必须是环回地址（`127.0.0.1`/`localhost`），
  否则需经项目经理报备用户确认后显式设置 `control.car.allow_real_send=true`；
- `serial` / `ros2` 等类型直接抛错；固件串口 JSON 通道默认编译关闭（`-DSERIAL_API_ENABLED=0`）。

## 4. 固件

```bash
cd workplace/firmware/esp32-car
cp include/secrets.example.h include/secrets.h   # 填写 WiFi/API_KEY，secrets.h 不入库
pio run -e esp32dev              # 编译
pio run -e esp32dev -t upload    # 烧录（需实物，默认不做）
pio test -e native               # 协议核心单元测试（无硬件）
```

关键实现点：

- WiFi **STA 优先 / AP 兜底**（15s 超时；AP 期间每 30s 重试 STA，成功后关闭 AP）；
- HTTP 端点：`/api/v1/{health,state,drive,stop,config,command}`；
- 可选串口 JSON 行通道（默认关闭，`-DSERIAL_API_ENABLED=1` 打开，需 `AUTH <token>` 握手）；
- 差速运动学 + 20ms 控制周期 + 加速度限幅；`MotorDriver` 抽象预留麦轮等实现；
- 安全：TTL 租约 + 看门狗 + `stop` 最高优先级/幂等 + 非法指令只返回错误码不改状态；
- 配置：引脚/PWM/轮距编译期固定；速度上限、加速度、看门狗、动作默认值可运行时改并写入 NVS。

## 5. 协议要点（详见 [protocol.md](protocol.md)）

| 项目 | 约定 |
|---|---|
| 信封 | `{v, seq, type, ttl_ms, params, ts?}`，HTTP body 与串口行完全一致 |
| 指令 | `drive` / `action` / `stop` / `ping` / `config.set` |
| 响应 | `{v, seq, ok, code, ts, data, error?}` |
| 错误码 | `bad_request / unsupported_version / unknown_type / invalid_params / unauthorized / stale_seq / expired / too_large / rate_limited / not_ready / internal` |
| TTL | 设备收到指令起算，到期自动停车（不依赖跨机时钟） |
| 看门狗 | `watchdog_ms`（默认 800）内无任何合法运动指令 → 自动停车 |
| stop | 跳过 seq/TTL 检查、幂等、立即生效，只有鉴权失败才会被执行拒绝 |

## 6. 验证结果

完整命令与输出见 [verification.md](verification.md)；摘要：

- 主机侧：三路合并 + 深度学习开关后全量 `pytest` **214 passed**（无 torch 环境 213 passed, 1 skipped；其中 car-api 83 项：协议/设备状态机/HTTP 集成/Mock/四类映射）；
- 本地假服务器：真实 socket 跑通 health/drive/stop/config、401/404/409/410/413 分支；
- SSVEP 端到端：回放 → 滑窗 → 防抖 → `CarClient(mock/http)`，指令序列与安全停车有测试断言；
- **未做真机验证**：本环境无 ESP32 实物、无电机与底盘，时序/延迟数据均为模拟环境结论；
  实机需按 [wiring-and-flash.md](wiring-and-flash.md) 第 7 节清单逐项确认。

## 7. 安全红线

1. 真实下发默认关闭；打开必须经项目经理报备用户确认，并在配置里显式写 `allow_real_send: true`；
2. 预测置信度不足 → `stop`，绝不“沿用上一类”继续跑；
3. 任何网络/协议异常 → `stop_safe()`，并记录原因；
4. 主机侧不使用“无限时长”运动指令：`drive` 必须带 `ttl_ms`，`action` 必须带 `duration_ms`；
5. 串口通道保持关闭，固件默认 `SERIAL_API_ENABLED=0`。
