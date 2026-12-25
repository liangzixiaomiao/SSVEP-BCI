# SSVEP 闪烁刺激与 trigger 同步方案（任务 1）

版本：v0.1（离线最小可验证闭环）
范围：PsychoPy 刺激呈现 + trigger 发送 + 时序/同步校验。
**本阶段不接真实小车、不接真实采集设备**；trigger 的硬件延迟只给出测量方法，不在代码里假设。

---

## 1. 结论摘要

1. 4 类闪烁块（1×4 横排，5° 方块，2° 间隔），请求频率 8/10/12/15 Hz。
2. 60 Hz 屏幕下实际频率为 **7.5 / 10 / 12 / 15 Hz**：8 Hz 无法用整数帧实现，量化后误差 −6.25%。
   **解码端必须使用实际频率表**（`StimulusPlan.stimulus_set()`），不能继续用 8.0 Hz。
3. trigger 支持 **并口 / 串口 / 模拟** 三种后端，配置或命令行切换；模拟后端在无设备时
   跑通完全相同的调度与发送代码路径。
4. trigger 编号以 `100 + 类别下标` 标记刺激起始，`200 + 类别下标` 标记结束，事件码 1~8、255 单列。
5. 离线同步自检（`stimulus verify`）在模拟时钟下通过全部检查：帧计划、闪烁频率、占空比、
   码序、标签映射、解码链路自洽；注入丢帧的压力场景会如实报 FAIL（检测有效）。
   真机屏幕实测与硬件触发延迟需 `stimulus check` + 光电二极管/示波器补测。

> 注意：本文所有数值来自**模拟时钟**（无屏幕、无设备的当前环境），用于验证时序逻辑与码序，
> 不能当作屏幕实测性能。真机测量方法与判据见第 5 节。

---

## 2. 范式设计

### 2.1 布局

| 参数 | 值 | 说明 |
| --- | --- | --- |
| 分辨率 | 1920×1080 | `stimulus.screen.width_px/height_px` |
| 屏幕物理宽度 | 53 cm | 用于视角换算 |
| 眼屏距离 | 60 cm | 用于视角换算 |
| 布局 | 1 行 × 4 列 | 类别 0~3 从左到右 |
| 方块视角 | 5° | 换算约 **189.8 px** |
| 块间距 | 2° | 换算约 **75.9 px** |
| 亮/暗色 | (255,255,255) / (60,60,60) | 亮度对比而非黑白反转，减少视觉疲劳 |
| 注视点 | 屏幕中心 “+” | 全程显示，稳定注视 |

方块位置按行列居中，公式：`px = 2 · d · tan(θ/2) · (width_px / width_cm)`。
试次提示阶段，目标块描边变为绿色（`stimulus.screen.cue_rgb`），其余块灰色静止。

### 2.2 频率选择与帧量化

屏幕只能在整帧边界切换，因此**一个周期必须是整数帧**：`frames_per_cycle = round(refresh / f)`，
实际频率 `f_actual = refresh / frames_per_cycle`。

默认请求集合（`configs/stimulus/ssvep_4class.yaml`）与 60 Hz 下的量化结果：

| 类别 | 请求 Hz | 帧/周期 | 实际 Hz | 占空比 | 误差 | 2.5 s 内周期数 |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 8.0 | 8 | **7.500** | 0.50 | −6.25% | 18.75 |
| 1 | 10.0 | 6 | 10.000 | 0.50 | 0% | 25 |
| 2 | 12.0 | 5 | 12.000 | **0.60** | 0% | 30 |
| 3 | 15.0 | 4 | 15.000 | 0.50 | 0% | 37.5 |

- 类别 0：60 Hz 下 `60/8 = 7.5` 帧不可实现，只能取 8 帧（7.5 Hz）。参数表与告警会显式提示，
  下游解码必须用 7.5 Hz；若要严格 8 Hz，应改用 120 Hz 屏幕（见下表）。
- 类别 2：5 帧周期的亮/暗帧数为 3/2，占空比 0.6，谐波结构与 50% 占空不同；
  若对谐波敏感，可在 120 Hz 下运行（10 帧/周期，占空比 0.5）。
- 量化后最近频率间隔 2.5 Hz（7.5↔10），远大于 `min_spacing_hz=0.8`，不会混淆。

不同刷新率下的实际频率（`stimulus plan` 会打印同一张表）：

| 刷新率 | 8 Hz 请求 | 10 Hz 请求 | 12 Hz 请求 | 15 Hz 请求 |
| --- | --- | --- | --- | --- |
| 60 | 7.500（8 帧） | 10.000（6） | 12.000（5） | 15.000（4） |
| 75 | 8.333（9） | 9.375（8） | 12.500（6） | 15.000（5） |
| 120 | 8.000（15） | 10.000（12） | 12.000（10） | 15.000（8） |
| 144 | 8.000（18） | 10.286（14） | 12.000（12） | 14.400（10） |

上表说明：**换屏幕/换刷新率必须重新生成参数表**，不能沿用旧频率。

### 2.3 相位编码

- 配置项 `stimulus.frequencies.phases_pi`（单位 π），在帧计划里换算成周期内的帧偏移。
- 默认全 0，即所有块在同一帧点亮（频率编码，非相位编码）。原因：
  - CCA/FBCCA 的参考信号是 sin/cos 对，对相位不敏感，相位编码对它们**不可分辨**；
  - 相位编码要求解码器相位敏感且 onset 严格锁定（TRCA/EEGNet 类），需要额外的
    trigger 抖动预算与更长的校准；
  - 现阶段 4 类用 4 个不同频率已足够，不引入相位维度。
- 结论：相位编码列为**预留能力**（字段、帧偏移、参考信号均已支持）。启用前需要：
  1) 项目经理确认（改变刺激时序/范式）；2) 换用相位敏感解码器；3) 用光电二极管确认
  onset 抖动 < 1 帧。

### 2.4 时序（帧级，60 Hz）

```
                pre 30 帧(0.50s)   cue 36 帧(0.60s)      stim 150 帧(2.50s)         iti 60 帧(1.00s)
试次 n   |------------------------|====================|##########################|----------------|
trigger                            cue_onset(3)          class_onset(100+label)     class_offset(200+label)
                                                         第 0 帧同时点亮所有块
```

| 阶段 | 时长 | 帧数 | 画面 | trigger |
| --- | --- | --- | --- | --- |
| 预热 | — | 60 帧（丢弃） | 空屏 | 无 |
| 实验开始 | 1 帧 | 1 | 空屏 | 1 |
| 组开始 | 1 帧 | 1 | 空屏 | 2 |
| 注视（pre） | 0.50 s | 30 | 注视点 + 灰块 | 无 |
| 提示（cue） | 0.60 s | 36 | 目标块绿色描边 | 3（首帧） |
| 闪烁（stim） | 2.50 s | 150 | 4 块按各自频率亮/暗 | 100+label（首帧） |
| 间隔（iti） | 1.00 s | 60 | 空屏 | 200+label（首帧） |
| 组结束 | 1 帧 | 1 | 空屏 | 6 |
| 实验结束 | 1 帧 | 1 | 空屏 | 7 |

- 单试次 276 帧 ≈ 4.60 s；默认 2 组 × 8 试次 = 16 试次，会话约 73.7 s。
- 闪烁 2.5 s > 解码窗口终点 2.14 s（`preprocess.tmin=0.14`、`tmax=2.14`，窗口 2.0 s），
  尾部留 0.36 s 余量，避免试次末帧不足。
- 所有阶段都**按帧计数推进**，不在闪烁循环里 `core.wait`，避免 sleep 抖动破坏频率。

---

## 3. Trigger

### 3.1 编号规则

| 码值 | 名称 | 含义 / 用途 |
| --- | --- | --- |
| 1 | `experiment_start` | 实验开始 |
| 2 | `block_start` | 组开始 |
| 3 | `cue_onset` | 目标提示开始（携带被提示类别） |
| 5 | `rest_start` | 休息（预留，本范式未用） |
| 6 | `block_end` | 组结束 |
| 7 | `experiment_end` | 实验结束 |
| 8 | `abort` | 被试按 ESC 中止 |
| **100 + label** | `class_onset` | **刺激起始，携带类别标签（离线训练主用）** |
| **200 + label** | `class_offset` | 刺激结束，携带类别标签 |
| 120 | `class_onset_unlabeled` | 刺激起始、不带标签（在线自由注视条件，预留） |
| 255 | `sync_pulse` | 同步校验脉冲（光电/示波器联调，预留） |

约束与校验：

- 三类码值区间（事件码、`100+l`、`200+l`、120）在 `build_plan()` 中做**冲突检测**，
  重叠会直接报错，避免采集端把类别码误判为事件码；
- 码值范围 0~255（并口 8 位数据线）；类别数上限 64；
- 码值可在 `stimulus.trigger.*` 配置，采集端解析请复用 `decode_code(code)`，不要自行硬编码。

采集端对齐约定：**trigger 上升沿所在样点 = 刺激起始样点**；离线分段窗口从
`刺激起始 + tmin(0.14 s)` 开始，与现有 `preprocess` 配置一致。

### 3.2 发送方式切换

配置项 `stimulus.trigger.backend` 或命令行 `--backend`：

| 后端 | 何时用 | 发送时机 | 延迟特性 |
| --- | --- | --- | --- |
| `parallel` | 并口转接盒 + 采集设备 DB25 | `win.callOnFlip()` 回调内写数据线 | 与刷新同步，软件时间戳差 ≈ 0；硬件脉冲延迟需实测 |
| `serial` | 串口打标（BHB-EEGsuite 串口事件） | `win.flip()` 返回后立即写 | 真实延迟按 `latency_ms` 记录，判据 ≤ 1 帧 |
| `mock` | 无硬件 / CI / 时序自检 | 同并口（默认）或同串口（`mock.synchronous=false`） | 只落盘不驱动硬件 |

共同约定：

- 并口脉冲宽度 `stimulus.trigger.parallel.pulse_frames`（默认 1 帧 ≈ 16.7 ms），
  发送后下一帧自动复位为 0，保证采集端能采到上升沿；
- 串口默认发送十进制 ASCII + `\n`；若采集端按单字节解析，把 `serial.binary` 设为 `true`；
- 每个 trigger 都记录 `码值 / 名称 / 类别 / 试次 / 阶段 / 帧号 / 发送模式 / 延迟`，写入 `triggers.csv`。

真机示例：

```bash
python -m ssvep stimulus run --display psychopy --backend parallel \
  --set stimulus.trigger.parallel.address=0x0378
python -m ssvep stimulus run --display psychopy --backend serial \
  --set stimulus.trigger.serial.port=/dev/ttyUSB0
```

---

## 4. 屏幕刷新率校验

`stimulus check` 连续翻空屏 N 帧（默认 600），用中位帧间隔估计刷新率并给出抖动/丢帧：

```bash
# 真机（需要 PsychoPy + 窗口）
python -m ssvep stimulus check --display psychopy --frames 600

# 无硬件（模拟时钟，仅验证测量逻辑）
python -m ssvep stimulus check --display mock --frames 600 --jitter-ms 0.8
```

判据：

| 指标 | 通过条件 | 说明 |
| --- | --- | --- |
| 刷新率偏差 | \|实测 − 标称\| / 标称 ≤ 1% | 超过则频率量化必须按实测值重算 |
| 帧间隔 P99 | ≤ 1.5 帧 | 超过说明存在卡顿/合成器干扰 |
| 丢帧数 | 0 | `>1.5 帧` 的间隔计为丢帧 |
| 抖动 std | 报告值 | 单帧抖动应远小于 1 帧 |

真机注意：独占全屏、关闭窗口合成特效与省电降频；建议每台实验机每次开机跑一次，
把实测值用 `--refresh` 传给 `plan/run/verify`（例：`--refresh 59.94`），参数表随之重算。

本次环境（Python 3.13，无 PsychoPy 可用）只能跑 mock 模式，用
`stimulus check --display mock --frames 600 [--jitter-ms 0.8]` 得到：

| 场景 | 标称 | 实测 | 抖动 std | P99 | 丢帧 | 判定 |
| --- | --- | --- | --- | --- | --- | --- |
| 理想时钟 | 60 Hz | 60.000 | 0.000 ms | 16.667 ms | 0 | 通过 |
| 注入 0.8 ms 抖动 | 60 Hz | 60.144 | 0.798 ms | 18.353 ms | 0 | 通过 |

---

## 5. 同步校验方法

### 5.1 离线自检（本阶段已做，无硬件）

```bash
python -m ssvep stimulus verify                 # 默认 mock 后端 + 标称 60 Hz
python -m ssvep stimulus verify --refresh 120   # 换屏幕后重算并复验
python -m ssvep stimulus verify --jitter-ms 0.8 --drop-rate 0.002   # 压力测试
```

校验内容（全部来自逐帧日志，不依赖硬件）：

1. **刷新率/抖动/丢帧**：由 `t_abs` 序列统计；
2. **闪烁频率与占空比**：按类统计刺激期「亮」帧的上升沿间隔，与设计值比对；
3. **trigger 码序**：起始码数量 = 试次数、码值 = `100+label`、标签序列与试次表一致、
   时间戳单调、cue 一定在 onset 之前；
4. **解码链路自洽**：用**实际频率表**合成 SSVEP（多谐波 + 1/f 噪声）→ 走真实
   `preprocess → CCA/FBCCA` 链路 → 准确率应显著高于随机；同时用请求频率表做对照。

### 5.2 真机硬件同步（待执行，需设备）

1. 并口 + 光电二极管：二极管贴在目标块边缘，接示波器/DAQ 另一个通道；
2. 同时采集 trigger 脉冲与光信号，测量 **trigger 上升沿 → 首个亮帧** 的延迟，
   判据：延迟中位数 ≤ 1 帧，抖动 P99 ≤ 1 帧；
3. 记录 30 次以上，输出延迟直方图；若触发在 flip 前发出（`callOnFlip` 缺失），
   会看到系统性提前/滞后一帧，需要回查代码路径；
4. 串口后端：用回环或逻辑分析仪测 `flip → 字节发出` 的延迟，与 `triggers.csv` 的
   `latency_ms` 对比，偏差应 < 1 ms；若超过 1 帧，需提高波特率、缩短报文（`binary: true`）
   或改用并口。

### 5.3 与采集端联调（BHB-EEGsuite）

- 确认采集端事件通道采样率 ≥ 250 Hz（1 帧 ≈ 16.7 ms 可被区分）；
- 需要固定间隔同步脉冲时，可先用并口工具手动发 0/255 序列核对时钟（码值 255 已预留，
  当前版本未自动发送；如要自动化，再评估是否加入 `stimulus.trigger.sync_pulses`）；
- 用 `python -m ssvep stimulus run --trials 4 --backend parallel` 做短会话，
  检查 `triggers.csv` 与采集端事件表逐条对齐（码值、顺序、间隔）；
- 对齐检查脚本待采集端接口确定后补充（待定项 D4：LSL marker 协议）。

---

## 6. 运行命令与产物

模块已并入 `workplace/` 工程层，以下命令全部在 `workplace/` 下执行，与
`evaluate/realtime` 共用同一份配置（`configs/default.yaml` 的 `stimulus` 段 +
`configs/stimulus/ssvep_4class.yaml`）。

```bash
# 0) 依赖：核心包已可运行；真机渲染需要 Python 3.9~3.12 + PsychoPy
pip install -e ".[dev]"
pip install -e ".[stimulus]"        # 可选：PsychoPy（真机渲染）；串口 trigger 需另装串口库（不在项目依赖中声明）

# 1) 参数表（频率、帧周期、试次、trigger 码）
python -m ssvep stimulus plan

# 2) 刷新率校验（真机）
python -m ssvep stimulus check --display psychopy

# 3) 无硬件同步自检 + 解码交叉验证
python -m ssvep stimulus verify

# 4) 真机运行（本阶段只打 trigger，不接小车）
python -m ssvep stimulus run --display psychopy --backend parallel
python -m ssvep stimulus run --display mock --backend mock --trials 4   # 无屏幕走查
```

产物目录 `outputs/stimulus/runs/<时间戳>_<tag>/`：

| 文件 | 内容 |
| --- | --- |
| `plan.json` | 完整帧计划：类别表、试次表、时序、布局、解码频率表 |
| `freq_table.csv` | 请求频率 / 实际频率 / 帧周期 / 占空比 / 相位 / 误差 |
| `frames.csv` | 逐帧：期望时刻、实际时刻、阶段、试次、亮块掩码、trigger 码 |
| `triggers.csv` | 逐条 trigger：码值、名称、类别、试次、阶段、帧号、模式、延迟 |
| `summary.json` | 刷新率/抖动/丢帧、闪烁频率、码序、检查项、解码结果 |
| `config.yaml` | 本次运行最终配置快照（可复现） |

---

## 7. 本次自检结果（模拟时钟，60 Hz）

并入 `workplace/` 后按第 7 节末尾命令重跑，结果与原型一致（下表即合并后复现值）。

| 场景 | 输出目录 | 刷新率 | P99 | 丢帧 | 起始码 | 闪烁频率偏差 | 解码（实际表 / 请求表） | 判定 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 理想时钟 + CCA | `final_ideal` | 60.000 | 16.667 ms | 0 | 16/16 | 0.00% | 0.802 / 0.844 | 通过 |
| 0.8 ms 抖动 + CCA | `final_jitter` | 60.093 | 18.520 ms | 0 | 16/16 | 0.48% | 0.802 / 0.844 | 通过 |
| 注入 0.2% 丢帧 + CCA | `final_drop_stress` | 60.000 | 16.667 ms | **11** | 16/16 | 0.00% | 0.802 / 0.844 | **未通过（预期：丢帧检查生效）** |
| 120 Hz + CCA | `final_120hz` | 120.000 | 8.333 ms | 0 | 16/16 | 0.00% | 0.948 / –（无量化误差） | 通过 |
| 60 Hz + FBCCA | `final_fbcca` | 60.000 | 16.667 ms | 0 | 16/16 | 0.00% | 0.896 / 0.802 | 通过 |
| 60 Hz + CCA，SNR −12 dB | `final_snr12` | 60.000 | 16.667 ms | 0 | 16/16 | 0.00% | 0.990 / 0.833 | 通过 |

解读（避免过度解读）：

- **时序链路本身**：帧计划、闪烁频率、占空比、码序、标签映射在 5 个场景下全部一致；
  注入丢帧后检查项如实报 FAIL，说明检测逻辑有效而不是永远通过。
- **解码数字不是性能指标**：合成数据 −18 dB 下 CCA 只有 0.802，且请求频率表反而略高
  （0.844），说明低 SNR 下 CCA 对 0.5 Hz 频率偏差不敏感，**不能靠解码精度反推频率表正确性**；
  频率表一致性以「帧计数 + 闪烁频率实测」为准。−12 dB 时两者拉开（0.990 vs 0.833），
  FBCCA 在 −18 dB 也为 0.896 vs 0.802，方向符合预期。
- **120 Hz 场景**：8 Hz 可精确实现（15 帧/周期），验证了「刷新率决定可用频率集合」的结论。

复现：

```bash
python -m ssvep stimulus verify --decoder cca --out outputs/stimulus/runs/final_ideal
python -m ssvep stimulus verify --decoder cca --jitter-ms 0.8 --out outputs/stimulus/runs/final_jitter
python -m ssvep stimulus verify --decoder cca --drop-rate 0.002 --out outputs/stimulus/runs/final_drop_stress
python -m ssvep stimulus verify --decoder cca --refresh 120 --out outputs/stimulus/runs/final_120hz
python -m ssvep stimulus verify --decoder fbcca --out outputs/stimulus/runs/final_fbcca
python -m ssvep stimulus verify --decoder cca --set dataset.params.snr_db=-12 --out outputs/stimulus/runs/final_snr12
```

---

## 8. 代码结构

```
workplace/src/ssvep/stimulus/
├── paradigm.py   频率帧量化、试次排程、参数表、解码频率表（纯数学，可单测）
├── layout.py     视角 -> 像素布局
├── triggers.py   并口/串口/模拟后端、编号规则、码值冲突校验
├── display.py    PsychoPy 窗口 + 模拟窗口（同一接口，含 callOnFlip 抽象）
├── runner.py     按帧推进的会话调度 + 逐帧日志
├── timing.py     刷新率/抖动/闪烁频率/trigger 延迟统计与判定
└── verify.py     离线同步校验、解码交叉验证、产物落盘
workplace/configs/stimulus/ssvep_4class.yaml   4 类频率与量化约束
workplace/tests/test_stimulus.py               频率量化/帧计划/码序/会话时序/同步校验回归
```

关键接口：

```python
plan = build_plan(cfg)                 # 参数表 + 帧计划（含冲突检测）
plan.stimulus_set()                    # 解码端唯一可信频率表（实际频率）
trigger = build_trigger(cfg, "serial") # parallel | serial | mock
session = run_session(plan, display, trigger, cfg)
```

---

## 9. 边界与待确认事项

1. **不接真实小车**：本阶段只到 trigger 与日志，`control` 网关仍为 `log`。
2. **刺激时序变更需报备**：任何频率集合、时长、布局、trigger 码值变更都改变实验协议，
   须经项目经理向用户确认后再改；本次 v0.1 参数表为初版方案，等确认后冻结。
3. **真机渲染未验证**：当前环境 Python 3.13 无法安装 PsychoPy（官方仅支持 3.9~3.12），
   所以 `--display psychopy` 只做了错误路径校验；真机需在 3.9~3.12 环境复跑
   `stimulus check` 与 `stimulus run`。
4. **硬件延迟未测**：并口脉冲宽度、光电延迟、采集端事件采样均需设备到位后按 5.2 执行。
5. **待确认项**：
   - 屏幕型号与刷新率（决定实际频率集合，60/120 Hz 差异大）；
   - 是否启用相位编码（需相位敏感解码器 + onset 抖动预算）；
   - 提示方式（绿色描边 vs 箭头）与试次数/组数是否满足采集时长；
   - 采集端事件通道（并口 DB25 / 串口）与打标协议（D4）。
