# 验证记录（合并进 SSVEP 工程后的实际执行结果）

> 本记录为 **car 分支合并前**（161 项）的执行快照；三路工程合并并叠加深度学习开关后，
> 全量测试为 **214 passed**（无 torch 环境 213 passed, 1 skipped），
> 数字以仓库根 `README.md` 与 `outputs/` 下的新产物为准。

> 环境：Linux / Python 3.13.5 / numpy 2.5.3 / scipy 1.18.0 / pytest 9.1.1；
> PlatformIO Core 6.1.18（espressif32 6.9.0）。
> **没有 ESP32 实物、没有电机与底盘，未烧录、未做真机时序测试。**
> 下列结果均为本机模拟/静态验证；网络延迟为环回数字，不可外推到实机。

## 1. 全量测试

```bash
cd workplace
PYTHONPATH=src python -m pytest
```

```
161 passed in 33.90s
```

其中 car-api 迁移过来的 83 项覆盖：

| 测试文件 | 覆盖点 |
|---|---|
| `tests/test_car_api_protocol.py` | 信封字段校验、版本、类型、ttl 上下界、seq 越界、NaN/bool 拒绝、构造器钳制、响应往返、schema 与代码枚举一致性 |
| `tests/test_car_api_device_model.py` | drive 加速度限幅、越界钳制标记、stale seq、幂等重放、TTL 到期停车、看门狗、动作时长、stop 幂等/跳过 seq、action 映射、config 白名单与越界、速率限制、非法 JSON |
| `tests/test_car_api_http_client.py` | health 免鉴权、401/404/409 状态映射、drive 生效、seq 递增、stop 幂等、config 往返与只读键拒绝、空 body stop、`/drive` `/stop` 快速端点、TTL 到期、丢包重试成功、重试耗尽、超时、连接拒绝 |
| `tests/test_car_api_mock_client.py` | 虚拟时钟下的 TTL/看门狗、链路断开、故障注入、config、工厂函数 |
| `tests/test_car_api_ssvep_mapping.py` | 连续帧确认、低置信度停车、类别切换、立即 stop、刷新保活、异常兜底停车 |

本次新增/改造的接线测试：

| 测试文件 | 覆盖点 |
|---|---|
| `tests/test_gateway.py` | `log`/`mock`/`http` 三档网关；`serial/ros2` 拒绝；http 非环回地址默认拒绝真实下发；控制层（含 carapi 子包）无 pyserial/串口写口；固件 `SERIAL_API_ENABLED=0` |
| `tests/test_e2e_car_gateway.py` | 回放 → 滑窗 → 防抖 → `CarClient(mock)` 全链路：指令序列逐条一致、四类映射、超时/流结束安全停车、设备侧 `stopped/last_stop_reason`；`CarClient(http)` → 本地假服务器动作与停车 |

## 2. 主机侧假服务器 Demo（真实 HTTP，无硬件）

```bash
cd workplace
PYTHONPATH=src python -m ssvep.control.carapi.demo
```

```
[demo] 已启动本地假服务器 http://127.0.0.1:39183（token=dev-token）
  health     {'mode': 'mock', 'watchdog_ms': 800, 'stopped': True}
  config     {'max_linear': 0.45, 'max_angular': 1.6, 'watchdog_ms': 800, 'chassis': 'differential'}
  drive 00 cmd=+0.000 -> applied=+0.000 motors={'left': 0.0, 'right': 0.0} seq=0
  drive 05 cmd=+0.495 -> applied=+0.207 motors={'left': 0.358, 'right': 0.358} seq=5
  drive 11 cmd=+0.000 -> applied=+0.062 motors={'left': 0.108, 'right': 0.108} seq=11
  action=forward  seq=12 data=forward
  action=left     seq=13 data=left
  action=right    seq=14 data=right
  action=stop     seq=15 data=stop
  stop ok=True data={'stopped': True, 'was_moving': False, 'reason': 'host_stop'}
  state moving=False reason=ttl_expired counters={'accepted': 19, 'rejected': 0, 'expired': 4, 'watchdog_stops': 0, 'replayed': 0}
[demo] 端到端延迟（单次请求，仅模拟环境）：1.55 ms
[demo] PASS
```

`applied` 落后于 `cmd` 是**加速度限幅**的效果（1.2 m/s²、控制周期 20 ms），属预期；
1.55 ms 是同一进程环回的数字，**不代表实机**。

## 3. SSVEP → CarClient(http) → 假服务器 端到端 Demo

```bash
cd workplace
PYTHONPATH=src python scripts/car_gateway_demo.py
```

```
[demo] 假服务器 http://127.0.0.1:37769（环回，无真实硬件）
[demo] 网关=CarClientGateway 客户端=HttpCarClient
[demo] 试次=12 窗口=48 耗时=0.46s
[demo] 指令序列（回放 -> 防抖 -> CarClient http -> 假服务器）：
  seq=0    intent=left     reason=decoder              conf=0.31 t=2.54s ok=True
  seq=1    intent=stop     reason=safety:timeout       conf=0.29 t=4.94s ok=True
  seq=2    intent=stop     reason=decoder              conf=0.28 t=11.54s ok=True
  seq=3    intent=stop     reason=decoder              conf=0.34 t=17.54s ok=True
  seq=4    intent=right    reason=decoder              conf=0.31 t=20.54s ok=True
  seq=5    intent=stop     reason=safety:timeout       conf=0.30 t=22.94s ok=True
  seq=6    intent=forward  reason=decoder              conf=0.32 t=26.54s ok=True
  seq=7    intent=stop     reason=safety:timeout       conf=0.31 t=28.94s ok=True
  seq=8    intent=forward  reason=decoder              conf=0.30 t=29.54s ok=True
  seq=9    intent=stop     reason=safety:timeout       conf=0.29 t=31.94s ok=True
  seq=10   intent=stop     reason=decoder              conf=0.33 t=35.54s ok=True
[demo] 安全事件 4 条：全部为 timeout（试次间隙 2.40 s）
[demo] 设备状态 | stopped=True reason=decoder counters={'accepted': 11, 'rejected': 0, 'expired': 7, ...}
[demo] HTTP 往返 | p_last=1.08ms max=12.14ms 请求=12
[demo] 注意：延迟为环回数字，不代表实机；未接真实硬件
[demo] PASS
```

说明：合成数据 3 试次/类、SNR −12 dB，只用于验证**链路正确性**，不是性能结论；
`reason` 为 `safety:timeout` 的 stop 由控制层 `SafetySupervisor` 在试次间隙触发，
经 `CarClient.stop()` 送达设备，设备状态机 `stopped=True` 且计数 `rejected=0`。

## 4. 固件编译

```bash
cd workplace/firmware/esp32-car
pio run -e esp32dev
```

```
Compiling .pio/build/esp32dev/FrameworkArduino/main.cpp.o
Archiving .pio/build/esp32dev/libFrameworkArduino.a
Linking .pio/build/esp32dev/firmware.elf
RAM:   [=         ]  14.3% (used 46880 bytes from 327680 bytes)
Flash: [======    ]  61.3% (used 803229 bytes from 1310720 bytes)
Building .pio/build/esp32dev/firmware.bin
======================== [SUCCESS] Took 705.49 seconds ========================
Environment    Status    Duration
-------------  --------  ------------
esp32dev       SUCCESS   00:11:45.486
========================= 1 succeeded in 00:11:45.486 =========================
```

唯一告警为预期的 `#warning 未找到 secrets.h`（占位配置）。本环境没有 ESP32 实物，
**未烧录、未上电自检**。

## 5. 固件协议核心 native 单元测试

```bash
cd workplace/firmware/esp32-car
pio test -e native
```

本环境无系统 `g++`/`clang`，未重新执行；原 car-api 环境记录为 **15 test cases 全部通过**
（drive 解析/拒绝坏版本/缺 ttl/未知类型、目标与斜坡、TTL 到期、看门狗、stop 跳过 stale seq、
stop 幂等、stale seq 拒绝、重复 seq 重放、越界钳制、左转正角速度、config 只读键、速率限制）。
合并只移动目录，未改固件源码；有可用编译器时按上面命令复跑即可。

## 6. 未验证项（必须实机确认）

| 项目 | 状态 | 说明 |
|---|---|---|
| 真机烧录 / 上电自检 | 未做 | 无 ESP32 实物与 USB |
| 实机端到端延迟 | 未测 | 局域网/AP 直连需实测；不得把环回数字写进对外结论 |
| 电机方向/死区/占空比标定 | 未做 | 需按实车调 `kInvertLeft/kInvertRight/kDeadband` |
| 轮距、最大速度换算 | 未标定 | `wheel_base_m=0.16` 为占位值 |
| WiFi 漫游/断连恢复稳定性 | 未测 | 仅实现 STA→AP→STA 状态机 |
| 看门狗在真实断网下的触发 | 未测 | 逻辑已在 native 测试覆盖 |
| 长时间运行内存/句柄泄漏 | 未测 | WebServer 每请求分配 JSON 文档，需实机长跑观察 |
| 真实串口通道 | 保持关闭 | 固件默认 `-DSERIAL_API_ENABLED=0`；主机侧无 pyserial |

## 7. 复现全部验证的命令

```bash
cd workplace
export PYTHONPATH=src                  # 未 pip install -e 时

python -m pytest                       # 全量 161 项
python -m ssvep.control.carapi.demo    # 假服务器 demo（= make car-demo）
python scripts/car_gateway_demo.py     # SSVEP → CarClient(http) → 假服务器（= make car-e2e）

cd firmware/esp32-car
pio run -e esp32dev                    # 固件编译（= make fw-build）
pio test -e native                     # native 单元测试（= make fw-test，需要有 g++）
```
