# 接线与烧录（ESP32 差速小车）

> 当前环境没有 ESP32 实物与烧录器，**未做真机验证**。本文给出可直接照做的接线/烧录步骤，
> 以及已经在本仓库完成的静态检查与 native 单元测试结果（见 `docs/car-api/README.md`）。

## 1. 物料清单

| 物料 | 规格 | 说明 |
|---|---|---|
| 主控 | ESP32-DevKitC（ESP32-WROOM-32） | 任意 esp32dev 板型均可 |
| 电机驱动 | L298N 或 TB6612FNG | 双路 H 桥，支持 PWM 调速 |
| 底盘 | 两轮差速 + 万向轮 | 轮距 `W`、轮径 `D` 需实测 |
| 电机 | 直流减速电机 ×2（带编码器可选） | 当前固件为开环 PWM，编码器预留 |
| 电源 | 18650 ×2 或 7.4V 锂电池组 | **电机电源与 ESP32 电源共地** |
| 降压 | 5V/2A DC-DC | 给 ESP32 供电，避免电机堵转拉垮主控 |

> 重要：L298N 的 5V 输出不要给 ESP32 供电（电流不足且噪声大），单独用 DC-DC；
> 电机地与 ESP32 地必须连在一起，否则 PWM 电平无参考。

## 2. 接线表（默认引脚，可在 `workplace/firmware/esp32-car/include/board_pins.h` 修改）

| ESP32 引脚 | 接到 | 作用 |
|---|---|---|
| GPIO25 | L298N ENA | 左电机 PWM 使能（LEDC ch0） |
| GPIO26 | L298N IN1 | 左电机方向 1 |
| GPIO27 | L298N IN2 | 左电机方向 2 |
| GPIO14 | L298N IN3 | 右电机方向 1 |
| GPIO12 | L298N IN4 | 右电机方向 2 |
| GPIO13 | L298N ENB | 右电机 PWM 使能（LEDC ch1） |
| GND | L298N GND / 电池负极 | 共地 |
| VIN(5V) | DC-DC 5V 输出 | 主控供电 |

- 左右定义：人站在车尾向前看，左手侧为**左轮**；
- 若某个轮子方向相反，改 `board_pins.h` 里的 `kInvertLeft` / `kInvertRight`，**不要**改协议里的角速度符号；
- GPIO12 是启动 strapping 引脚，若上电异常可换到 GPIO33（同步改 `kPinIn4`）；
- 20 kHz PWM 超出 L298N 推荐频率上限，若使用 L298N 请把 `kPwmHz` 降到 1000~5000；
  TB6612FNG 可直接用 20 kHz（推荐）。

## 3. 配置与密钥

```bash
cd workplace/firmware/esp32-car/include
cp secrets.example.h secrets.h   # secrets.h 已被 .gitignore 忽略，禁止入库
```

编辑 `secrets.h`：

```c
#define CAR_WIFI_SSID "your-wifi-ssid"
#define CAR_WIFI_PASSWORD "your-wifi-password"
#define CAR_AP_SSID_PREFIX "SSVEP-Car"   // 实际热点名: SSVEP-Car-XXXXXX（MAC 后 6 位）
#define CAR_AP_PASSWORD "car12345678"    // ≥8 位；留空为开放热点（不推荐）
#define CAR_API_KEY "change-me-please"   // 主机端 X-Car-Key 必须一致
#define CAR_SERIAL_TOKEN ""              // 串口通道 token；空=不需要 AUTH
```

## 4. 编译与烧录（PlatformIO）

```bash
# 一次性安装
pip install platformio

cd firmware
pio run                 # 编译
pio run -t upload       # 烧录（USB 连接 ESP32）
pio device monitor -b 115200
```

Arduino IDE 亦可：装 ESP32 core 3.x + 库 `ArduinoJson v7`，打开 `src/main.cpp`，
把 `include/` 加入 include 路径即可（工程结构保持不变更便于复现）。

## 5. 上电后会发生什么

1. 串口 115200 打印固件版本与配置来源（`NVS` / `默认`）；
2. 尝试连接 `CAR_WIFI_SSID`，**15 秒**内失败则开热点 `SSVEP-Car-XXXXXX`；
3. 启动 HTTP 服务（80 端口），`GET /api/v1/health` 无需鉴权；
4. 电机初始为刹车状态，收到 `drive`/`action` 才动；
5. AP 模式期间每 30 秒重试 STA，一旦连上会关闭 AP 并切到 STA。

查看 IP 的三种方式：串口日志、路由器 DHCP 列表、手机连热点后用 `http://192.168.4.1/api/v1/health`。

## 6. 冒烟测试（不接主机程序）

```bash
# 1) 健康检查（无需 token）
curl -s http://<车IP>/api/v1/health | python3 -m json.tool

# 2) 前进（ttl 必须给，单位 ms；seq 自己递增）
curl -s -X POST http://<车IP>/api/v1/drive \
  -H 'X-Car-Key: change-me-please' -H 'Content-Type: application/json' \
  -d '{"v":1,"seq":1,"type":"drive","ttl_ms":300,"params":{"linear":0.3,"angular":0}}'

# 3) 300ms 后不再发指令 → 车自动停（TTL 到期），用 state 确认
curl -s http://<车IP>/api/v1/state -H 'X-Car-Key: change-me-please' | python3 -m json.tool

# 4) 立即停车（幂等、最高优先级，无需 body）
curl -s -X POST http://<车IP>/api/v1/stop -H 'X-Car-Key: change-me-please'
```

注意：`seq` 必须单调递增，重复 `seq` 会被当作幂等重放（不会重复执行）；回退的 `seq` 返回 `409 stale_seq`。

## 7. 首次落地检查清单

- [ ] 抬起车轮，`linear=0.2` 时两轮同向、`angular=0.3` 时左轮慢/右轮快（左转）；
- [ ] 断开 WiFi（关热点/断电），车应在 `watchdog_ms` 内自动停；
- [ ] 连续发 `stop` 不应报错，且不会让车动；
- [ ] 修改 `max_linear` 到 0.2 后，同样 `linear=1.0` 的车速明显下降；
- [ ] 手机连 AP 后 `/health` 可访问，说明 AP 兜底生效。

## 8. 静态检查与测试（本环境已执行）

```bash
# 固件编译（会下载 espressif32 平台，首次约几分钟）
pio run -e esp32dev

# 协议核心 native 单元测试（不接硬件）
pio test -e native

# 固件配置解析
pio project config
```

结果记录在 `docs/car-api/verification.md`。
