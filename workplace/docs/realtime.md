# 在线链路（模拟回放）说明与结果

版本：v0.2（阶段 6：模拟实时回放 + 滑动窗口 + 指令防抖）
范围：**只做离线模拟**，不连接真实采集设备与小车；代码中不存在真实串口发送路径。

---

## 1. 链路与边界

```
合成/离线记录
   │  ReplaySource（step/buffer/pace/speed 可配）
   ▼
RingBuffer（30 s，绝对样点索引）
   │  按刺激 onset + 视觉潜伏期取窗，窗口按 step 滑动
   ▼
preprocess_window()（与离线评估同一套滤波/归一化）
   ▼
FBCCA / CCA / TRCA → 类别 + 置信度
   ▼
Debouncer（N 帧中 M 票 + 冷却）
   ▼
SafetySupervisor（超时 / 连续低置信度 / 数据流结束 → stop）
   ▼
指令网关（log 仅记录 / CarClient-mock 进程内设备 / CarClient-http 环回假服务器）
```

明确禁止 / 未实现：
- `SerialGateway`、`Ros2Gateway`、pyserial 依赖均不在工程内；
  `build_gateway()` 对 `serial` / `ros2` 直接抛错，固件串口通道默认 `SERIAL_API_ENABLED=0`；
- 没有真实采集、真实串口、真实小车：`log` 只写 JSONL，`mock` 是进程内设备，
  `http` 仅允许环回地址（本地假服务器），真实地址必须显式 `control.car.allow_real_send=true`；
- 没有概率平滑（EMA/贝叶斯），当前只做多数投票防抖；该扩展点保留在 `Debouncer`。

## 2. 可复现命令

```bash
cd workplace                       # 仓库根下进入工程层，所有命令都在此执行
PY=python                          # 或 .venv/bin/python

# 依赖已装好；如自建环境：pip install -e ".[dev]"
PYTHONPATH=src $PY -m pytest -q

# 一键复现五组在线指标（约 1 分钟，含 12 s 实时节奏对照）
PYTHONPATH=src $PY scripts/realtime_eval.py

# 交互式：1x 实时节奏跑 30 s（约 30 s 回放 + 约 15 s 启动/预处理）
PYTHONPATH=src $PY -m ssvep realtime --source replay --duration 30

# 交互式：全速跑完全部 160 试次（约 7 s 回放 + 约 15 s 启动/预处理）
PYTHONPATH=src $PY -m ssvep realtime --source replay --no-pace

# 深度模型在线推理：必须给权重（train 产物），不会用离线试次重新训练
PYTHONPATH=src $PY -m ssvep realtime --model eegnet --deep \
    --weights outputs/models/eegnet_xxx.pt --source replay --no-pace
```

结果目录：`outputs/realtime_eval/<case>/`，每个 case 含
`summary.json`、`decisions.jsonl`、`safety_events.jsonl`、`commands.jsonl`、`config.yaml`；
汇总表在 `outputs/realtime_eval/comparison.json`。

**环境**：Linux，Python 3.13.5，numpy 2.5.3，scipy 1.18.0；合成数据 4 类 / 8 通道 / 250 Hz /
160 试次 / 单通道 SNR −18 dB。**合成数据只用于验证链路，不代表真实被试性能。**

## 3. 配置项（`configs/default.yaml`）

| 键 | 默认值 | 含义 |
| --- | --- | --- |
| `realtime.window_seconds` | 1.4 | 解码窗口长度 |
| `realtime.step_seconds` | 0.2 | 采集块长 / 窗口滑动步长 |
| `realtime.max_windows_per_trial` | 8 | 单试次最多解码窗口数（受试次时长约束，实际 4 个） |
| `realtime.confidence_threshold` | 0.0 | 低于该置信度的窗口不参与投票 |
| `realtime.replay.buffer_seconds` | 30.0 | 环形缓冲容量 |
| `realtime.replay.pace` | true | 是否按真实时间节奏回放 |
| `realtime.replay.speed` | 1.0 | 回放倍速 |
| `realtime.debounce.window / min_votes / cooldown_seconds` | 5 / 4 / 1.5 | 投票窗、触发票数、同指令冷却 |
| `realtime.safety.timeout_seconds` | 2.0 | 距上一条指令超时 → `stop` |
| `realtime.safety.low_confidence` | 0.27 | 低置信度门限（4 类随机水平 0.25） |
| `realtime.safety.low_conf_patience` | 3 | 连续低置信窗口数 → `stop` |
| `control.gateway` | log | log（仅记录）/ mock（CarClient 进程内设备）/ http（CarClient HTTP） |
| `control.car.ttl_ms` / `action_duration_ms` | 300 / 400 | 运动指令租约、离散动作时长 |
| `control.car.base_url` / `token` | http://127.0.0.1:8099 / dev-token | http 网关目标（环回可直接联调假服务器） |
| `control.car.allow_real_send` | false | 真实硬件下发开关，默认关闭 |
| `models.deep.enabled` | false | 深度学习开关；打开后 `--model eegnet` 才可用（CLI 用 `--deep` 等价） |
| `models.deep.weights` | null | 深度模型推理权重路径（等价于 `--weights <文件>`） |

所有项都可用 `--set realtime.debounce.min_votes=3` 覆盖，运行目录会保存最终配置快照。

## 4. 指标口径

- **窗口准确率**：每个滑窗的预测与真实类别一致的比例。窗口相互重叠，不是独立样本。
- **指令正确率**：已下发解码指令中 `intent == 期望指令(真实类别)` 的比例；误指令率 = 1 − 指令正确率。
- **试次首指令命中率**：每个刺激试次的第一条解码指令是否正确；未出指令的试次记为未命中（偏严格）。
- **指令覆盖率**：至少产生一条解码指令的试次占比。
- **算法延迟**：窗口结束时刻 − 刺激 onset，由窗口长度 / 潜伏期偏移 / 滑窗序号决定，不可用算力压缩。
- **处理延迟**：单窗口 预处理 + 解码 + 防抖 + 网关记录 的本机实测耗时。
- **端到端延迟**：算法延迟 + 处理延迟（本阶段对“刺激→指令”的保守上界）。
- 安全停车单独统计，不计入指令正确率（它不是被试选择）。

## 5. 结果（`outputs/realtime_eval/comparison.json`）

| case | 试次 | 窗口 | 窗口准确率 | 解码指令 | 指令正确率 | 试次首指令命中 | 覆盖率 | 安全停车 | 端到端 p50 (ms) | 处理 p50/p95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| default（防抖开 + 安全开） | 160 | 640 | 0.772 | 92 | 0.935 | 0.537 | 0.575 | 68 | 2150.3 | 10.3 / 12.6 |
| debounce_off（每窗都发） | 160 | 640 | 0.772 | 640 | 0.772 | 0.781 | 1.000 | 0 | 1857.6 | 10.3 / 16.2 |
| safety_low_conf（门限 0.35，连续 1 窗） | 160 | 640 | 0.772 | 92 | 0.935 | 0.537 | 0.575 | 69（低置信 66 + 超时 3） | 2150.3 | 10.1 / 10.9 |
| safety_off（安全兜底关闭） | 160 | 640 | 0.772 | 92 | 0.935 | 0.537 | 0.575 | 0 | 2150.3 | 10.1 / 11.8 |
| paced_realtime（1x 实时，前 12 s） | 4 | 16 | 0.938 | 3 | 1.000 | 0.750 | 0.750 | 2（超时） | 2151.8 | 11.7 / 17.8 |

**解读**

1. **防抖是有代价的**：默认 5 中 4 票把误指令率从 22.8%（每窗都发）压到 6.5%，
   代价是指令覆盖率降到 57.5%（160 试次里 92 个试次能确认），试次首指令命中率 53.8%。
   想提高覆盖率可降低 `min_votes` 或放宽窗口，指标表可直接复现该权衡。
2. **单条指令的可靠性**：默认配置下 92 条指令中 86 条正确（0.935），且每个被覆盖试次只出 1 条指令，
   没有同一试次内自相矛盾的指令。
3. **延迟构成**：端到端 p50 2150 ms = 窗口 1400 ms + 潜伏期偏移 140 ms + 第 4 个滑窗 600 ms + 处理约 10 ms。
   算力不是瓶颈（p95 约 13 ms，全速回放约 70× 实时）；主导项是“等窗口 + 等票数”。
   若把 `min_votes` 降到 2、窗口缩到 1.0 s，延迟可显著下降，但误指令率会上升——需与产品侧定预算。
4. **安全兜底确实动作**：默认配置在试次间隙（无指令超过 2 s）共下发 68 次 `stop`；
   关闭兜底（`safety_off`）后不再有停车保护，小车会保持上一条指令。
   把低置信度门限提到 0.35 时，66 次停车由连续低置信度触发，说明该分支可用且不会刷屏（有闩锁）。
5. **实时节奏可信**：`paced_realtime` 的实时倍率为 0.994（wall clock 与数据时间轴同步），
   处理延迟仍在 12–18 ms，说明 1.4 s 窗口的 4 类 FBCCA 在单进程 Python 下算力充裕。

## 6. 模拟与实机差异（不可直接外推）

| 维度 | 本阶段（模拟） | 实机（待做） |
| --- | --- | --- |
| 数据 | 合成 SSVEP + 1/f 噪声，SNR 已知且平稳 | 真实被试、眼电/肌电伪迹、阻抗漂移 |
| 时间轴 | 回放数据时间轴，无抖动 | LSL 时钟漂移、丢包、采样抖动 |
| trigger | 记录内的理想 onset | 刺激程序与采集的 trigger 对齐误差 |
| 下发 | 写日志（微秒级） | 串口/无线传输、下位机解析与执行延迟 |
| 调度 | 单进程、无抢占 | OS 调度、GUI/渲染竞争、CPU 降频 |
| 安全 | 软件层 stop 语义 | 需下位机独立看门狗与硬件急停 |

因此当前数字只能回答“链路是否正确、算力是否够、防抖与兜底是否按预期工作”，
**不能**作为真实被试准确率、真实端到端延迟或稳定性承诺。

## 7. 已知限制与下一步

1. 概率平滑未实现：现为多数投票；后续可加置信度加权 / EMA，接口不变。
2. 低置信度门限是分数占比（未校准概率），换模型/类别数必须重新标定；建议改为验证集校准。
3. 试次内投票窗在切换试次时清空，因此确认慢；可评估“跨试次累计 + 空闲态检测”。
4. 真实硬件接入顺序：LSL 采集与 marker 同步 → 协议评审（`docs/car-api/`）→ 用户确认后才允许真实下发
   （`control.car.allow_real_send=true`）；串口通道继续保持关闭。
