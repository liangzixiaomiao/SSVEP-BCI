# SSVEP 脑电解码工程 · 架构设计

版本：v0.1（架构骨架 + 最小可运行闭环）
状态：数据来源待定，默认以内置合成数据跑通全链路
适用对象：全栈工程师、算法工程师、后续接手的运维/硬件同学

---

## 1. 目标与范围

### 1.1 目标

搭建一个**可复现**的 SSVEP 解码工程，形成从数据到指令的完整链路：

1. 数据加载：任意数据格式经适配器统一为 `RawRecording`；
2. 预处理：陷波、带通、分段、去趋势、归一化；
3. 基线模型：CCA、FBCCA、TRCA；
4. 深度学习：EEGNet（可选依赖），可平滑扩展其他网络；
5. 离线评估：分块交叉验证、准确率、每类准确率、混淆矩阵、ITR；
6. 在线链路：实时数据源（LSL/回放）→ 滑窗解码 → 指令防抖 → 小车控制网关；
7. 工程化：配置驱动、随机种子固定、结果落盘、单元测试、命令行入口。

### 1.2 非目标（本版不做）

- 不做多机分布式训练/推理；
- 不做 Web 可视化面板与实验管理平台；
- 刺激呈现只做最小可验证范式（`src/ssvep/stimulus/`：PsychoPy 窗口 + trigger + 时序校验），
  不做被试管理、伦理审批流程的数字化；
- 不在本版实现 ROS2 网关与具体小车协议（只留接口与占位）。

### 1.3 当前里程碑（已落地）

- 目录骨架、配置体系、命令行入口；
- 合成数据生成器（已知真值，可复现）；
- CCA/FBCCA/TRCA 三个基线 + EEGNet 代码骨架；
- 分块交叉验证与评估报告；
- 实时回放链路：环形缓冲 → 滑窗解码 → 防抖 → 安全兜底 → 指令打印（log/mock）；
- 在线指标：窗口准确率、指令正确率、试次命中率与端到端延迟（详见 [realtime.md](realtime.md)）；
- **数据层（P1）**：公开 Benchmark 适配器、下载与 SHA-256 校验、block/subject/LOSO 防泄漏划分、
  `data check` 校验命令、自采 BHB 项目导入契约 v1 与 offlinedata 导入脚本（详见 [data-layer.md](data-layer.md)）；
- **刺激层**：4 类闪烁范式、频率帧量化、并口/串口/mock trigger、帧级调度与
  `stimulus plan/check/run/verify` 命令（详见 [stimulus.md](stimulus.md)）；
- **小车层**：协议 v1、主机侧 `CarClient`（mock/http）、端到端网关与 ESP32 固件
  （详见 [car-api/README.md](car-api/README.md)）；
- 全量测试数见 §15（未安装 torch 时 EEGNet 产物测试跳过）。

合成数据上的基线结果（160 试次、4 类、2 s 窗口、单通道 SNR −18 dB，**仅用于验证链路，不代表真实数据性能**）：

| 模型 | 准确率 | ITR |
| --- | --- | --- |
| CCA | 0.956 | 50.1 bits/min |
| FBCCA | 0.931 | 45.9 bits/min |
| TRCA（需训练） | 1.000 | 60.0 bits/min |

---

## 2. 前提与约束

| 编号 | 前提/约束 | 影响 |
| --- | --- | --- |
| C1 | 数据源已定（见 [data-layer.md](data-layer.md)）：公开 Benchmark（35 被试/40 类/250 Hz/64 导联）为主，自采 BHB-EEGsuite 项目导入契约 v1 为辅 | 数据层已落地两个适配器，默认仍可用合成数据；40 类与 4 类子集共用同一套流程 |
| C2 | 首版为单机、单进程 Python 工程 | 不引入服务拆分、消息队列、容器编排 |
| C3 | 首版目标类别数 4，采样率 250 Hz 左右 | 默认配置按 4 类/250 Hz 设置，可配置 |
| C4 | 团队规模小，维护成本优先 | 选择成熟轻量依赖，避免重型框架 |
| C5 | 小车控制协议未定 | 只定义 `Command` 与 `CommandGateway`；本阶段仅 log/mock，真实下发待评审 |
| C6 | 在线解码需要与离线训练分布一致 | 预处理代码离线/在线共用，窗口长度强制对齐 |

---

## 3. 总体架构

### 3.1 分层视图

```
┌──────────────────────────────────────────────────────────────────────┐
│ 入口层        cli.py（evaluate / compare / train / realtime / synth / info / data / stimulus）│
├──────────────────────────────────────────────────────────────────────┤
│ 编排层        evaluation/（交叉验证、指标、报告）                       │
│               realtime/（数据源、环形缓冲、在线解码服务）                │
├──────────────────────────────────────────────────────────────────────┤
│ 算法层        models/（CCA、FBCCA、TRCA、EEGNet，统一 BaseDecoder）     │
│               preprocess/（滤波、分段、归一化）                         │
├──────────────────────────────────────────────────────────────────────┤
│ 契约层        data/base.py（RawRecording / StimulusSet / DatasetAdapter）│
│               control/commands.py（Command）                           │
├──────────────────────────────────────────────────────────────────────┤
│ 接入层        data/（synthetic、真实数据适配器）                        │
│               realtime/sources.py（Replay / LSL）                      │
│               control/gateway.py（log/mock；真实下发禁用）              │
├──────────────────────────────────────────────────────────────────────┤
│ 基础设施      config.py（YAML 合并与覆盖）、utils/（日志、种子、落盘）   │
└──────────────────────────────────────────────────────────────────────┘
```

依赖方向自上而下，**算法层不感知数据文件格式，接入层不感知模型细节**。

### 3.2 模块职责

| 模块 | 职责 | 关键文件 |
| --- | --- | --- |
| `data` | 定义连续信号契约；把各种原始格式转成 `RawRecording`；合成/公开/自采适配器 | `base.py`、`synthetic.py`、`benchmark.py`、`bhb.py`、`template.py`、`__init__.py` |
| `preprocess` | 滤波、分段、去趋势、归一化；离线/在线共用 | `filters.py`、`epoching.py`、`pipeline.py` |
| `models` | 解码器统一接口与注册表；基线 + 深度模型 | `base.py`、`cca.py`、`trca.py`、`deep/eegnet.py`、`registry.py` |
| `evaluation` | 切分（block/subject/LOSO）、交叉验证、指标与结果结构 | `split.py`、`metrics.py`、`evaluator.py` |
| `realtime` | 数据源、环形缓冲、滑窗解码编排 | `sources.py`、`buffer.py`、`service.py` |
| `control` | 指令防抖、指令语义、执行端网关（CarClient mock/http） | `debounce.py`、`commands.py`、`gateway.py`、`carapi/` |
| `stimulus` | 刺激范式（频率帧量化/布局/试次）、trigger 后端、帧级调度、时序统计与离线同步校验 | `paradigm.py`、`layout.py`、`triggers.py`、`display.py`、`runner.py`、`timing.py`、`verify.py` |
| `config` / `utils` | 配置合并、日志、随机种子、结果落盘 | `config.py`、`utils/__init__.py` |
| `cli` | 参数解析、流程编排、结果输出 | `cli.py` |

---

## 4. 数据流

### 4.1 离线评估流

```
原始文件/合成器
   │  DatasetAdapter.load()
   ▼
RawRecording ── data:(n_ch, n_samples) µV, srate, ch_names, events, labels, stimuli
   │  preprocess_recording(): 陷波 → 带通 → 按事件截取 → 去趋势 → z-score
   ▼
EpochSet ── X:(n_trials, n_ch, n_times), y, srate, stimuli
   │  block_folds(): 按试次顺序分块（防相邻试次泄漏）
   ▼
BaseDecoder.fit()（需训练的模型） → scores()/predict()
   ▼
metrics: accuracy / per-class / confusion / ITR
   ▼
outputs/runs/<时间戳>_<模型>/{metrics.json, config.yaml}
```

### 4.2 在线推理流

```
EEG 设备 / LSL / 回放
   │  Source.read_until()（分块拉取）
   ▼
RingBuffer（最近 30 s，绝对样点索引）
   │  按刺激 onset 对齐取窗
   ▼
preprocess_window()：陷波 → 带通 → 去趋势 → z-score（与离线同源）
   ▼
BaseDecoder.scores() → predict() → confidence
   ▼
Debouncer：N 帧中 M 票 + 冷却
   ▼
SafetySupervisor：超时停车 / 连续低置信度停车 / 数据流结束停车
   ▼
Command(intent, label, confidence, timestamp, reason)
   ▼
CommandGateway：log / mock（本阶段不写任何硬件）
```

### 4.3 解码策略（与解码器性质绑定）

| 解码器 | `phase_sensitive` | 在线策略 |
| --- | --- | --- |
| CCA / FBCCA | False（sin/cos 参考与相位无关） | 试次内按 `step_seconds` 滑窗多次解码，防抖投票 |
| TRCA / EEGNet | True（模板/权重锁定 onset 相位） | 只解 onset 对齐的单个窗口，投票跨试次累计 |

切换试次时清空投票窗（`Debouncer.reset_votes()`），但保留冷却状态，避免短时间内重复下发同一指令。

### 4.4 形状、单位与时间约定

| 对象 | 形状/类型 | 约定 |
| --- | --- | --- |
| `RawRecording.data` | `(n_channels, n_samples)` float64 | 微伏（µV），不做通道重排 |
| `RawRecording.events` | `(n_events,)` int | **样点下标**（不是秒），指向刺激起始 |
| `RawRecording.labels` | `(n_events,)` int | `0..n_classes-1`，与 `stimuli.freqs` 对齐 |
| `EpochSet.X` | `(n_trials, n_channels, n_times)` float64 | 时间在最后一维 |
| `BaseDecoder.scores` | `(n_trials, n_classes)` float | 越大越可信，不要求归一化 |
| `Command.timestamp` | float 秒 | 数据源时间轴，用于冷却与日志 |

---

## 5. 接口边界（契约）

### 5.1 数据接入：`DatasetAdapter`

```python
class DatasetAdapter(Protocol):
    name: str
    def load(self, root: str | Path | None = None, **params) -> RawRecording: ...
    # 多被试数据集（如公开 Benchmark）额外实现：
    # def iter_records(...) -> Iterator[RawRecording]
```

- 适配器**只负责读文件与事件对齐**，不做滤波、分段；
- 新增数据格式：复制 `data/template.py` → 实现 `load()` → 在 `data/registry.py` 注册 → 修改 `dataset.name`；
- 声明 `iter_records()` 的适配器按被试/会话逐条产出记录，注册表的 `iter_recordings(cfg)` 因此可流式处理
  （35 名被试 × 184 MB 不会同时驻留内存）；逐事件信息放 `RawRecording.trial_meta`（如 block、trigger 码），
  分段时随试次一起裁剪，保证划分标签不错位；
- `StimulusSet` 携带频率与相位，是 CCA/TRCA 参考信号的唯一来源。

### 5.2 解码器：`BaseDecoder`

```python
class BaseDecoder:
    name: str
    requires_fit: bool      # 免训练基线为 False
    phase_sensitive: bool   # 是否依赖 onset 相位

    def fit(self, X, y) -> "BaseDecoder": ...
    def scores(self, X) -> np.ndarray: ...      # (n_trials, n_classes)
    def predict(self, X) -> np.ndarray: ...     # 默认 scores().argmax(1)
    def confidence(self, X) -> np.ndarray: ...  # 归一化分数，供防抖
```

- 评估、实时、CLI 只依赖本接口，新增模型不需要改上层代码；
- 需训练模型（TRCA/EEGNet）由 `requires_fit` 标记，评估器按折重新拟合；
- 训练窗口必须与在线窗口一致：`realtime` 命令会按 `realtime.window_seconds` 重设 `preprocess.tmax`。

### 5.3 在线数据源：`Source`

```python
class Source(Protocol):
    srate: float
    def read_until(self, sample: int) -> bool: ...          # 推进到绝对样点
    def window(self, start: int, n_samples: int) -> np.ndarray | None: ...
    def cues(self) -> Iterator[Cue]: ...                    # Cue(onset_sample, label)
```

- `ReplaySource`：把离线记录当流回放，用于无硬件自测；`pace/speed/step/buffer` 均可配置，
  `pace=True` 时按真实时间节奏推进，模拟在线采集；
- `LSLSource`：真实设备接入点，默认流名 `BHB-EEG`（对应 BHB-EEGsuite 的 `eeg.lsl.stream_name`）；
  EEG 流末尾带 TRIG 电平列，构造时按通道名剥离（无通道名时按团队约定剥离最后一列），
  只把纯 EEG 送进环形缓冲与解码；marker 解析、断流重连待硬件联调（见待定项 D4）。

### 5.4 防抖：`Debouncer`

```python
def update(self, label: int, timestamp: float) -> int | None
```

当前策略：最近 `window` 帧中同一类别出现 ≥ `min_votes` 次才下发；同一指令在 `cooldown_seconds` 内不重复下发。
安全兜底由 `SafetySupervisor` 独立实现：指令超时、连续低置信度、数据流结束都会下发 `stop`（见 [realtime.md](realtime.md)）。
后续可扩展：置信度加权投票、空闲态检测、连续确认次数（接口不变）。

### 5.5 控制网关：`CommandGateway`

```python
class CommandGateway(Protocol):
    def send(self, command: Command) -> None: ...
```

- `LogGateway`：联调/演示与指标统计，可选 JSONL 落盘；
- `build_gateway()` 只接受 `log` / `mock`；`serial` / `ros2` 在本阶段直接报错拒绝，
  控制层代码中**不存在** `serial.Serial` 写口或 pyserial 依赖。

**安全边界**：防抖抑制偶发误判；`SafetySupervisor` 在“指令超时 / 连续低置信度 / 数据流结束”时主动下发 `stop`；
执行端仍必须具备独立超时停车与急停，控制层不承诺替代硬件安全机制。

### 5.6 配置契约

配置按以下顺序合并，后者覆盖前者：

1. `configs/default.yaml`（唯一默认值来源）；
2. `configs/models/<model.name>.yaml`（切换模型时整段替换 `model`）；
3. 命令行 `--set a.b=value`（按 YAML 语法解析）。

代码中**禁止硬编码超参**；所有实验产物同时保存最终配置快照，保证可复现。

---

## 6. 技术选型

| 领域 | 选型 | 理由 | 备选与放弃理由 |
| --- | --- | --- | --- |
| 语言 | Python ≥3.10 | 脑电/机器学习生态最完整，团队上手快 | MATLAB：闭源、部署与协作成本高；C++：开发效率低，首版不必要 |
| 数值计算 | NumPy + SciPy | 覆盖滤波、特征值分解、CCA 所需全部能力；依赖轻 | MNE：功能全但体量大、学习成本高，首版只做最小必要滤波；可后续作为可选读文件依赖 |
| 配置 | PyYAML | 简单透明、易 diff；与 CLI 覆盖机制配合足够 | Hydra/OmegaConf：能力强但引入额外概念与锁定；首版规模不需要 |
| 深度学习 | PyTorch（可选） | 动态图调试友好、EEG 社区主流 | TensorFlow/Keras：部署生态偏重；首版保持可选依赖，不装也能跑全部基线 |
| 实时协议 | LSL（可选） | 脑电设备事实标准，多设备/多机同步成熟 | BrainFlow：设备驱动强但绑定其 API；厂商 SDK：不可移植；先以 LSL 抽象 |
| 控制通信 | 本阶段 log/mock；后续串口 JSON | 下位机（Arduino/STM32）接入成本最低，协议可读；真实下发需评审与用户确认 | ROS2：依赖重、需要上位机常驻节点，待硬件方案确定后作为可选网关 |
| 实验产物 | JSON/JSONL + YAML | 无服务依赖、便于 diff 与复现 | MLflow/W&B：首版不需要平台化能力 |
| 测试 | pytest | 轻量、断言直观 | unittest：样板代码多 |
| 打包 | setuptools + `pyproject.toml` | 标准、可 `pip install -e .` | Poetry：额外工具链；首版依赖简单 |

---

## 7. 目录结构

仓库分两层：`workplace/` 是本工程（全部命令在此执行），`tools/` 是采集工具层
（BHB-EEGSuite 二进制，自带配置与导出目录，与本工程配置互不共享）。

```
SSVEP-BCI/
├── README.md                    两层分工与入口
├── .gitignore                   覆盖 workplace 数据/产物与 tools 导出目录
├── workplace/                   工程层（本工程）
│   ├── README.md                快速开始与命令速查
│   ├── pyproject.toml           依赖、可选依赖、命令行入口、pytest 配置
│   ├── Makefile                 install/test/smoke/evaluate/realtime/car-demo/stimulus 快捷命令
│   ├── configs/
│   │   ├── default.yaml         全局默认配置（唯一默认值来源）
│   │   ├── models/              各模型参数片段（cca/fbcca/trca/eegnet）
│   │   ├── datasets/            数据集配置片段（benchmark_ssvep / selfcollected）+ 校验清单
│   │   └── stimulus/            刺激范式片段（ssvep_4class：频率集合与量化约束）
│   ├── data/
│   │   ├── raw/                 原始数据（不入库）
│   │   ├── processed/           预处理缓存（不入库）
│   │   └── external/            第三方标注/补充数据（不入库）
│   ├── docs/
│   │   ├── architecture.md      本文档
│   │   ├── data-layer.md        数据层：选型、下载校验、划分方案、小样本接入
│   │   ├── model-evaluation.md  模型清单、训练口径与实测对比
│   │   ├── realtime.md          在线链路、指标口径与模拟结果
│   │   ├── stimulus.md          刺激范式、trigger 码值与时序同步方案
│   │   ├── car-api/             协议 v1、四类映射、接线烧录、验证记录、JSON Schema
│   │   └── roadmap/             路线图资料（AIGC-Map01.docx、应用说明 html/json）
│   ├── firmware/
│   │   └── esp32-car/           ESP32 差速小车固件（PlatformIO 工程，独立编译）
│   ├── outputs/
│   │   ├── runs/                每次评估/实时运行的结果目录（不入库）
│   │   ├── data_checks/         下载校验与数据校验日志（不入库）
│   │   └── stimulus/            刺激参数表、逐帧日志、trigger 日志与同步校验产物（不入库）
│   ├── scripts/
│   │   ├── smoke.sh             最小闭环自检脚本
│   │   ├── download_benchmark.py Benchmark 下载 + SHA-256 校验 + 解压
│   │   ├── import_bhb_offline.py BHB offlinedata → 项目导入契约 v1 + 对齐审计
│   │   └── car_gateway_demo.py   回放 → 滑窗 → 防抖 → CarClient(http) → 假服务器
│   ├── src/ssvep/
│   │   ├── cli.py               命令行入口（evaluate/compare/train/realtime/synth/info/data check/stimulus）
│   │   ├── config.py            配置加载、深合并、命令行覆盖
│   │   ├── data/
│   │   │   ├── base.py          RawRecording / StimulusSet / DatasetAdapter 契约
│   │   │   ├── synthetic.py     合成 SSVEP 数据（多谐波 + 1/f 噪声，可多被试）
│   │   │   ├── benchmark.py     公开 Benchmark 适配器（.mat，35 被试 / 40 类）
│   │   │   ├── bhb.py           自采数据适配器（项目导入契约 v1）
│   │   │   ├── template.py      新增数据集适配器模板
│   │   │   └── __init__.py      适配器注册表与加载入口（单条 / 逐条迭代）
│   │   ├── preprocess/
│   │   │   ├── filters.py       陷波/带通
│   │   │   ├── epoching.py      事件对齐分段 + EpochSet
│   │   │   └── pipeline.py      离线/在线共用预处理
│   │   ├── models/
│   │   │   ├── base.py          BaseDecoder 契约
│   │   │   ├── cca.py           CCA / FBCCA
│   │   │   ├── trca.py          TRCA（需训练）
│   │   │   ├── deep/eegnet.py   EEGNet（可选 torch）
│   │   │   └── registry.py      解码器注册表
│   │   ├── evaluation/
│   │   │   ├── split.py         分块交叉验证切分
│   │   │   ├── metrics.py       准确率/混淆矩阵/每类准确率/ITR
│   │   │   ├── compare.py       多模型对比表
│   │   │   └── evaluator.py     交叉验证编排与报告结构
│   │   ├── realtime/
│   │   │   ├── buffer.py        环形缓冲（绝对样点索引）
│   │   │   ├── sources.py       ReplaySource（可配节奏/倍速）/ LSLSource
│   │   │   ├── metrics.py       窗口/指令/试次指标与延迟分位数
│   │   │   └── service.py       滑窗解码 + 防抖 + 安全兜底 + 网关编排
│   │   ├── control/
│   │   │   ├── debounce.py      多数投票 + 冷却
│   │   │   ├── commands.py      Command / intent 映射
│   │   │   ├── safety.py        超时停车 / 低置信度停车
│   │   │   ├── gateway.py       log / CarClient mock / http（串口禁用）
│   │   │   └── carapi/          CarClient（HTTP/Mock）、假服务器、四类映射、协议构造
│   │   ├── stimulus/
│   │   │   ├── paradigm.py      频率帧量化、试次排程、参数表、解码频率表
│   │   │   ├── layout.py        视角 -> 像素布局
│   │   │   ├── triggers.py      并口 / 串口 / mock 后端与码值冲突校验
│   │   │   ├── display.py       PsychoPy 窗口 + 模拟窗口（同一接口）
│   │   │   ├── runner.py        按帧推进的会话调度与逐帧日志
│   │   │   ├── timing.py        刷新率/抖动/闪烁频率/trigger 延迟统计与判定
│   │   │   └── verify.py        离线同步校验 + 解码交叉验证 + 产物落盘
│   │   └── utils/               日志、随机种子、结果落盘
│   └── tests/                   配置、端到端解码、防抖、指标、刺激时序、car-api 测试
└── tools/
    └── bhb-eegsuite/            采集上位机（Windows 二进制发布包）
        ├── README.md            来源、启动、端口、offlinedata 结构、升级注意
        ├── BHB-EEGSuite.exe
        ├── _internal/           Python 运行时与依赖
        ├── web/                 前端资源
        ├── configs/             工具自身配置（config.yaml / config.local.yaml / electrodes）
        └── offlinedata/         运行时导出目录（不入库）
```

---

## 8. 运行方式

### 8.1 安装

以下命令均在 `workplace/` 下执行（仓库根的 `README.md` 说明两层分工）。

```bash
cd workplace
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"          # 核心 + 测试
pip install -e ".[deep,lsl]"     # 需要 torch / LSL 时
```

### 8.2 常用命令

```bash
python -m ssvep info                                   # 打印最终生效配置
python -m ssvep evaluate --model cca                   # 离线评估（4 折）
python -m ssvep evaluate --model trca --folds 2
python -m ssvep evaluate --model fbcca \
    --set preprocess.bandpass_hz=[8,30] --set dataset.params.snr_db=-16
python -m ssvep realtime --source replay --duration 30 # 在线回放（1x 模拟采集）
python -m ssvep realtime --source replay --no-pace     # 全速跑完，统计准确率
python -m ssvep realtime --model trca --quiet
PYTHONPATH=src python scripts/realtime_eval.py         # 在线指标对照（防抖/安全/实时节奏）
python -m ssvep stimulus plan                          # 刺激参数表（频率帧量化/时序/trigger 码）
python -m ssvep stimulus check --display mock          # 刷新率校验（psychopy 为真机实测）
python -m ssvep stimulus verify                        # 无硬件时序同步自检 + 解码交叉验证
python -m ssvep.control.carapi.demo                    # 小车假服务器全链路 demo（无硬件）
python scripts/car_gateway_demo.py                     # 回放→滑窗→防抖→CarClient(http)→假服务器
python -m ssvep synth --out data/raw/synthetic.npz     # 导出合成数据
pytest                                                 # 单元测试
bash scripts/smoke.sh                                  # 一键自检
```

### 8.3 结果产物

```
outputs/runs/<时间戳>_<模型>/
├── metrics.json        准确率、ITR、每类准确率、混淆矩阵、逐试次真值/预测
├── config.yaml         本次运行最终配置（可复现）
└── （realtime）decisions.jsonl / summary.json
```

### 8.4 接入真实数据的三步

1. 按 `data/template.py` 实现适配器，注册到 `data/registry.py`；
2. 用 `configs/datasets/` 模板描述参数，切换 `configs/default.yaml` 的 `dataset.name/params`；
3. 跑 `python -m ssvep evaluate --model cca` 验证数据读取、事件对齐与类别平衡，再训练 TRCA/EEGNet。

数据源确定前，`synthetic` 是默认适配器，所有下游流程无需改动。

---

## 9. 架构决策记录（ADR）

### ADR-1 单机分层单体，而非微服务

- 前提：首版单受试者、单机、离线为主，后续才接实时硬件。
- 决策：一个 Python 包内按 data/preprocess/models/evaluation/realtime/control 分层。
- 备选：采集服务 + 推理服务 + 控制服务拆分。
- 放弃理由：引入网络传输、序列化和运维成本，而首版没有并发/多租户需求；分层已保留未来拆分边界（接口均在包内独立模块）。

### ADR-2 以 `RawRecording` 作为唯一数据契约

- 前提：数据格式与设备均未定。
- 决策：适配器统一输出连续信号 + 事件样点 + 刺激频率/相位，下游只依赖该结构。
- 备选：各数据集直接产出 epoch 矩阵。
- 放弃理由：epoch 化会把窗口长度、滤波口径固化在适配器里，无法同时服务离线评估与在线滑窗；连续信号契约让两者共用同一套预处理。

### ADR-3 离线与在线共用预处理实现

- 前提：训练/推理分布不一致是实时系统最常见的精度崩塌原因。
- 决策：`preprocess_window()` 与 `preprocess_recording()` 共用滤波器与归一化逻辑；在线训练时强制把 `preprocess.tmax` 对齐到在线窗口长度。
- 备选：在线单独维护一份轻量预处理。
- 放弃理由：两套实现必然漂移，且难以测试；当前代价只是在线逐窗滤波的少量开销（本机实测 FBCCA 约 20 ms/窗口，CCA 约 3 ms/窗口）。

### ADR-4 解码器统一 `scores()`，用标记区分训练/相位特性

- 前提：CCA/FBCCA 免训练且相位不敏感，TRCA/EEGNet 需训练且相位敏感。
- 决策：统一 `BaseDecoder`，以 `requires_fit`、`phase_sensitive` 两个布尔标记驱动上层策略，而不是为每类模型写专用分支。
- 备选：为基线与深度模型设计两套接口。
- 放弃理由：两套接口会让评估器与在线服务出现重复分支；标记方案让新增模型只需实现 3 个方法。

### ADR-5 防抖采用“多数投票 + 冷却”作为 MVP

- 前提：首版只需抑制偶发误判，不需要复杂的状态机。
- 决策：最近 N 帧中同一类别 ≥ M 票才下发，同指令冷却期内不重复。
- 备选：隐马尔可夫/贝叶斯平滑、置信度加权。
- 放弃理由：参数可解释、易调、可测试；接口与数据结构已为后续加权/空闲态检测预留。

### ADR-6 合成数据作为一等公民

- 前提：数据来源未定，硬件未到位。
- 决策：内置可配置 SNR、频率、通道数的合成数据生成器，默认数据源；测试与实时回放均基于它。
- 备选：等待真实数据或下载公开数据集。
- 放弃理由：公开数据集下载/许可/格式未定，会阻塞骨架验证；合成数据能稳定复现实验，并可在接真实数据后继续作为回归测试基线。**注意：合成数据上的指标不能用于对外宣称模型效果。**

---

## 10. 演进路线

| 阶段 | 目标 | 关键动作 | 退出标准 |
| --- | --- | --- | --- |
| P0 | 骨架与最小闭环 | 目录、配置、合成数据、三基线、评估、回放防抖 | `pytest` 通过；`evaluate`/`realtime` 可运行 |
| P1（当前） | 真实数据接入 | 数据源已定（D1）：Benchmark 适配器 + 下载校验 + 划分防泄漏 + 自采接口（见 [data-layer.md](data-layer.md)） | 真实数据事件对齐无误（`data check` 0 错误）；CCA/FBCCA 基线可复现 |
| P2 | 实时硬件联调 | LSL 采集、marker 同步、延迟测量、串口小车联调；按被试训练 TRCA | 端到端延迟可测且满足预算；指令正确率达到约定阈值 |
| P3 | 模型与体验增强 | EEGNet/迁移学习、在线校准、置信度加权防抖、ROS2 网关 | 离线指标提升；在线误触发率下降；部署可复现 |

---

## 11. 风险与缓解

| 编号 | 风险 | 影响 | 缓解 |
| --- | --- | --- | --- |
| R1 | 数据源/范式未定导致接口返工 | 中 | 契约先行；适配器与刺激集解耦；合成数据保证链路可测 |
| R2 | 训练/推理预处理不一致 | 高 | 共用预处理函数；在线强制窗口长度对齐；预留分布检查 |
| R3 | 误触发导致小车危险动作 | 高 | 多数投票防抖 + 置信度门限 + `SafetySupervisor` 超时/低置信度停车；执行端独立超时停车/急停；先台架测试后上车 |
| R4 | 实时延迟超预算 | 中 | 环形缓冲解耦采集与解码；窗口/步长可配；记录 ms/窗口 指标 |
| R5 | TRCA/EEGNet 相位敏感，滑窗退化 | 中 | `phase_sensitive` 标记 + onset 对齐单窗口策略；文档明确适用边界 |
| R6 | 单机性能瓶颈（多类/多受试者） | 低 | 当前 4 类 160 试次评估 <10 s；后续可并行化折/受试者，接口不变 |
| R7 | 过度设计 | 中 | 不做服务化、不做平台化；所有扩展点以接口/配置形式保留 |

---

## 12. 待定项（需产品/硬件/算法共同确认）

| 编号 | 待定项 | 说明 | 影响模块 |
| --- | --- | --- | --- |
| D1 | **数据来源** | 已定：公开 Benchmark 为主 + 自采 BHB 项目导入契约 v1 为辅，详见 [data-layer.md](data-layer.md) | `data/`、`configs/datasets/` |
| D2 | 采集设备与导联 | 设备型号、通道数、采样率、参考电极、单位 | `data/`、`preprocess/` |
| D3 | 刺激范式 | 已落地初版（4 类 8/10/12/15 Hz、60 Hz 量化、并口/串口/mock trigger，见 [stimulus.md](stimulus.md)）；频率/时序变更须报备确认 | `stimulus/`、`configs/stimulus/` |
| D4 | LSL marker 协议 | marker 流名称、事件编码、时钟同步方式 | `realtime/sources.py` |
| D5 | 小车通信方案 | 串口 / WiFi / ROS2；协议字段、心跳、急停 | `control/gateway.py` |
| D6 | 受试者与伦理 | 知情同意、数据脱敏、存储期限 | 全流程 |
| D7 | 部署形态 | 笔记本本地 / 边缘盒子 / 容器化 | 运维与依赖管理 |

在上述项确定前，默认配置使用合成数据与 `log` 网关，保证工程可运行、可测试、可演示。

---

## 13. 验收标准（P0）

1. `pip install -e ".[dev]"` 后 `pytest` 全部通过；
2. `python -m ssvep evaluate --model cca|fbcca|trca` 均能产出 `metrics.json` 与配置快照；
3. `python -m ssvep realtime --source replay --duration 30` 能逐窗口输出判决，并在满足投票条件时下发指令；
4. 所有超参来自配置，命令行可覆盖；同一配置重复运行结果一致（固定种子）；
5. 新增数据格式只需实现 `DatasetAdapter`，新增模型只需实现 `BaseDecoder`，不改上层编排代码。

---

## 14. 集成版补充：模型对比与训练（v0.4）

本工程合并了数据层、模型层与在线层三份交付，额外保留以下能力：

- `python -m ssvep compare --models cca,fbcca,trca,eegnet`：同一份试次、同一套折上
  对比多个模型，输出 `comparison.md/json`；所有模型共用 `cross_validate` 的折，
  只换模型不换划分，避免对比口径漂移；
- `python -m ssvep train --model trca|eegnet --fold 0`：用指定折的训练集训练并保存产物
  （`outputs/models/`），`--all` 才用全部试次；产物只用于部署，禁止用其自评指标；
- `evaluation.training_scope`：需训练模型默认 `per_subject`（折内按被试分别训练），
  跨被试切分自动退化为 `pooled`，避免把其他被试试次喂进同一模型；
- 模型产物：TRCA 存 `npz`（空间滤波器+模板），EEGNet 存 `pt`（权重+标准化统计量+类别映射）；
- 训练/评估口径、与 CCA/FBCCA 的对比与小样本约定见 [model-evaluation.md](model-evaluation.md)。

合并前基线（v0.4）全量回归：**72 passed, 1 skipped**（EEGNet 产物测试在未安装 torch 时跳过）。

---

## 15. 三路工程合并（v0.5）

本版由同一基线的三份工程（刺激层、BHB 导入层、小车网关）合并而成，以小车网关工程为主干：

- 刺激层：`src/ssvep/stimulus/`（paradigm / layout / triggers / display / runner / timing / verify）、
  `configs/stimulus/ssvep_4class.yaml`、`python -m ssvep stimulus plan|check|run|verify`，
  详见 [stimulus.md](stimulus.md)；`stimulus verify` 用**量化后的实际频率**合成 EEG，
  走真实 `preprocess → CCA/FBCCA` 链路，证明刺激频率表与解码频率表一致；
- BHB 导入层：`scripts/import_bhb_offline.py`（ADC 计数 → µV、TRIG 上升沿 × PsychoPy 日志对齐、
  码表校验、`alignment_audit.json` 审计）、`data/bhb.py` 项目导入契约 v1、
  `LSLSource` 默认流名 `BHB-EEG` 并剥离末尾 TRIG 通道，详见 [data-layer.md](data-layer.md) 第 4 节；
- 小车层：`control/carapi/`（CarClient mock/http、假服务器、四类映射）、`gateway.py` 的
  `CarClientGateway`、`firmware/esp32-car/`（独立 PlatformIO 工程），详见 [car-api/README.md](car-api/README.md)；
- 冲突文件（cli / default.yaml / pyproject / Makefile / smoke.sh / README / 本文档）按“主干 + 叠加”
  手工合并，未改动各模块业务逻辑；
- CI：`.github/workflows/ci.yml` 在 Python 3.10/3.11/3.12 上仅安装 `.[dev]` 跑全量 pytest
  （不安装 torch / PsychoPy，EEGNet 产物测试自动跳过）；
- 全量回归：**pytest 全部通过**（具体数字见根 README 与 `workplace/README.md`）。
