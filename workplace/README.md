# SSVEP 脑电解码工程（workplace）

数据层、模型对比/训练、实时回放与防抖合并为一份可运行工程：
刺激呈现（PsychoPy 闪烁范式 + trigger）→ 数据加载（synthetic / benchmark / bhb）→ 预处理 →
CCA/FBCCA/TRCA/EEGNet → 离线交叉验证与多模型对比 → 模型产物保存 →
实时回放（滑窗解码 + 防抖 + 安全兜底）→ 指令网关（`log` / `CarClient` mock/http）。

本目录是仓库的**工程层**，所有命令都在 `workplace/` 下执行；采集工具在 `../tools/bhb-eegsuite/`
（Windows 二进制，自带配置与导出目录，与本目录的 `configs/` 互不共享）。
刺激模块在 `src/ssvep/stimulus/`（无屏幕时走 mock 后端），
BHB 导入脚本在 `scripts/import_bhb_offline.py`，
小车控制模块（协议 v1、主机侧 `CarClient`、ESP32 固件）在
`src/ssvep/control/carapi/`、`docs/car-api/`、`firmware/esp32-car/`。

当前只做**离线与模拟**：默认数据为内置合成数据，在线部分只回放；
指令默认只写 `log`，`mock` 为进程内设备，`http` 仅允许环回假服务器（真实下发默认关闭），
控制层不存在真实串口发送路径；刺激模块的串口 trigger 只用于给采集端打标。
不连接真实小车与真实采集设备。

## 环境

```bash
cd workplace                     # 以下命令全部在工程层根目录执行
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"          # 核心 + 测试
pip install -e ".[deep]"         # 可选：EEGNet 需要 torch
pip install -e ".[data]"         # 可选：下载/解压 Benchmark 数据集（py7zr）
pip install -e ".[stimulus]"     # 可选：真机渲染刺激需要 PsychoPy（Python 3.9~3.12）
pip install -e ".[lsl]"          # 可选：在线采集需要 pylsl
```

> PsychoPy 是**可选依赖**：未安装时 `stimulus plan/check/verify` 的 mock 后端与全部测试照常运行，
> 只有 `--display psychopy` 会给出安装提示。串口 trigger 后端需自行安装串口库（项目不在依赖中声明串口包）。

版本矩阵（Python 3.10–3.12，推荐 3.11，PsychoPy 不支持 3.13）、Windows/Linux 分步安装、
PlatformIO 固件工具链、逐条验证命令、故障排查与离线 wheelhouse 见
[docs/environment.md](docs/environment.md)。

## 快速开始

```bash
# 离线评估（合成数据）
python -m ssvep evaluate --model fbcca

# 同一套折上对比多个模型（trca 免 torch；eegnet 需 --deep 且已装 torch）
python -m ssvep compare --models cca,fbcca,trca --split block --folds 4
python -m ssvep compare --models cca,fbcca,eegnet --deep --split block --folds 4

# 深度学习模型单独评估（默认关闭，必须显式 --deep）
python -m ssvep evaluate --model eegnet --deep --folds 4

# 训练并保存模型产物（默认只用一折训练集，避免污染指标）
python -m ssvep train --model trca --fold 0
python -m ssvep train --model eegnet --deep --fold 0

# 实时回放：滑窗解码 → 防抖 → 安全兜底 → log 网关
python -m ssvep realtime --source replay --duration 30

# 实时链路用深度模型：必须给权重（train 产物），不会用离线试次重新训练
python -m ssvep realtime --model eegnet --deep --weights outputs/models/eegnet_xxx.pt --no-pace

# 全速回放（统计准确率/延迟）
python -m ssvep realtime --source replay --no-pace

# 小车链路：假服务器 demo（CarClient http，环回，无硬件）
python -m ssvep.control.carapi.demo
python scripts/car_gateway_demo.py        # 回放 → 滑窗 → 防抖 → CarClient(http) → 假服务器

# 刺激参数表 / 刷新率校验 / 无硬件时序自检
python -m ssvep stimulus plan
python -m ssvep stimulus check --display mock
python -m ssvep stimulus verify

# 数据校验
python -m ssvep data check --config configs/default.yaml

# 测试与一键自检（全量 214 项）
pytest
bash scripts/smoke.sh
```

## 深度学习开关（默认关闭）

深度学习模型由独立开关控制，和 `model.name`（当前选用的模型）互不影响：

```yaml
models:
  deep:
    enabled: false      # 默认关闭，CCA/FBCCA/TRCA 与无 torch 环境完全不受影响
    weights: null       # 可选：realtime 推理用的权重（等价于 --weights <文件>）
```

- 命令行 `--deep` 等价于把 `models.deep.enabled` 改成 `true`，只改开关、不动任何训练超参；
- `evaluate` / `compare` / `realtime`（以及 `train`）都认这个开关，三条路径的表现：

| 场景 | 行为 | 退出码 |
| --- | --- | --- |
| 关闭（默认）选 `--model eegnet` | 报错 `deep 已关闭，用 --deep 或改配置（models.deep.enabled=true）` | 2 |
| 打开但没装 torch | 报错 `deep 已开启，但未安装 torch：请执行 pip install -e '.[deep]'` | 2 |
| 打开且装了 torch | `evaluate` / `compare` 正常跑 EEGNet；`realtime` 需 `--weights` | 0 |
| 打开但 realtime 没给权重 | 报错提示加 `--weights <文件>` 或配置 `models.deep.weights` | 2 |

```bash
python -m ssvep evaluate --model eegnet --deep --folds 4
python -m ssvep compare --models cca,fbcca,eegnet --deep --folds 4
python -m ssvep realtime --model eegnet --deep --weights outputs/models/eegnet_xxx.pt --no-pace
```

`--set models.deep.enabled=true` 与 `--deep` 等价；默认的 `compare` 模型清单不含 eegnet，
要对比深度模型请显式写进 `--models` 并同时加 `--deep`。

## 常用命令

| 命令 | 作用 |
| --- | --- |
| `python -m ssvep evaluate --model cca` | 离线交叉验证 + 准确率/ITR/折间与被试间统计 |
| `python -m ssvep evaluate --split subject --folds 5` | 按被试切分（跨被试评估） |
| `python -m ssvep evaluate --scope pooled` | 需训练模型改为池化训练（默认 per_subject） |
| `python -m ssvep compare --models cca,fbcca,trca` | 同一套折上多模型对比，输出 Markdown/JSON |
| `python -m ssvep compare --models cca,fbcca,eegnet --deep` | 含 EEGNet 的对比（需 `--deep` 且装 torch） |
| `python -m ssvep train --model trca --fold 0` | 训练并保存产物到 `outputs/models/`；`--all` 才用全部试次 |
| `python -m ssvep realtime --source replay` | 按真实节奏模拟在线闭环（1x） |
| `python -m ssvep realtime --model eegnet --deep --weights <文件>` | 深度模型在线推理（必须给权重，不做在线重训） |
| `python -m ssvep realtime --source replay --no-pace` | 全速跑完，统计准确率与延迟 |
| `python scripts/realtime_eval.py` | 一键复现默认/关防抖/低置信度/关安全/实时节奏五组指标 |
| `python -m ssvep.control.carapi.demo` | 假服务器全链路 demo（health/drive/action/stop/TTL，无硬件） |
| `python -m ssvep.control.carapi.demo --mock` | 进程内 Mock 设备 demo（零网络） |
| `python -m ssvep.control.carapi.bench` | 主机→设备 HTTP 往返基准（默认本机环回，数字不代表实机） |
| `python scripts/car_gateway_demo.py` | 端到端：回放 → 滑窗 → 防抖 → 安全 → CarClient(http) → 假服务器 |
| `python -m ssvep stimulus plan` | 刺激参数表：频率帧量化、时序、布局、试次表、trigger 码 |
| `python -m ssvep stimulus check --display psychopy` | 实测屏幕刷新率与帧抖动（`mock` 为模拟时钟） |
| `python -m ssvep stimulus verify` | 无硬件时序同步自检 + 用实际频率表做解码交叉验证 |
| `python -m ssvep stimulus run --display psychopy --backend parallel` | 真机运行刺激会话（并口/串口/mock trigger） |
| `python -m ssvep data check --config ...` | 数据校验：事件对齐/类别平衡/可解码性 |
| `python -m ssvep synth --out data/raw/synthetic.npz` | 导出合成数据便于检查 |
| `python -m ssvep info` | 打印最终生效配置 |

结果产物：

- 离线评估：`outputs/runs/<时间戳>_<模型>/{metrics.json,config.yaml}`
- 多模型对比：`outputs/comparisons/<时间戳>_<tag>/{comparison.json,comparison.md,config.yaml}`
- 模型产物：`outputs/models/<模型>_<时间戳>.{npz,pt}` + 同名 `.json` 元信息
- 数据校验：`outputs/data_checks/`
- 在线评测：`outputs/realtime_eval/<case>/`
- 刺激时序：`outputs/stimulus/runs/<时间戳>_<tag>/{plan.json,freq_table.csv,frames.csv,triggers.csv,summary.json,config.yaml}`
- 合并前旧产物：`outputs/legacy/premerge-20261223/`（配置漂移，仅供对照，见该目录 README）

## 真实数据

```bash
pip install -e ".[data]"
python scripts/download_benchmark.py --subjects all        # 下载 + SHA-256 校验 + 解压
python -m ssvep data check --config configs/datasets/benchmark_ssvep.yaml
python -m ssvep evaluate --config configs/datasets/benchmark_ssvep.yaml --model cca --split block --folds 6
```

自采数据先用导入脚本把采集端真实导出转成“项目导入契约 v1”，再用 `bhb` 适配器读取：

```bash
python scripts/import_bhb_offline.py \
    --source ../tools/bhb-eegsuite/offlinedata/20261224/ses-01 \
    --psychopy-log ../psychopy_logs/ses-01_events.csv \
    --protocol protocol.json \
    --subject sub-01 --out data/raw/selfcollected
python -m ssvep data check --config configs/datasets/selfcollected.yaml
```

脚本负责 ADC 计数 → µV、TRIG 上升沿 × PsychoPy 日志对齐、码表校验，并在会话目录写出
`alignment_audit.json`（整体偏移/丢弃数/残差）。配置模板见 `configs/datasets/selfcollected.yaml`，
格式与对齐口径见 [docs/data-layer.md](docs/data-layer.md) 第 4 节。
采集端是 `../tools/bhb-eegsuite/`（BHB-EEGSuite 上位机，端口 8001/8002，导出到 `offlinedata/`），
其 TRIG 只有二值电平、不含事件码，详见 [tools/bhb-eegsuite/README.md](../tools/bhb-eegsuite/README.md)。
LSL 在线源默认流名为 `BHB-EEG`，并自动剥离末尾 TRIG 通道。

## 目录导航

```
workplace/
├── src/ssvep/
│   ├── data/          适配器（synthetic / benchmark / bhb）与统一数据契约
│   ├── preprocess/    滤波、分段、归一化（离线/在线共用）
│   ├── models/        CCA / FBCCA / TRCA / EEGNet（含 save/load）
│   ├── evaluation/    切分、交叉验证、多模型对比、指标
│   ├── realtime/      回放源、环形缓冲、滑窗服务、在线指标
│   ├── control/       防抖、指令语义、安全兜底、指令网关
│   │   └── carapi/    CarClient（HTTP/Mock）、假服务器、四类映射、协议构造
│   └── stimulus/      PsychoPy 闪烁范式、trigger 后端、帧级调度、时序校验
├── firmware/
│   └── esp32-car/     ESP32 差速小车固件（PlatformIO 工程，独立编译）
├── configs/           默认配置 + 模型片段 + 数据集片段 + 刺激范式片段
├── docs/              environment / architecture / data-layer / model-evaluation / realtime / stimulus
│   ├── environment.md 环境配置与安装验证（版本矩阵、Windows/Linux、固件工具链、离线安装）
│   ├── car-api/       协议 v1、四类映射、接线烧录、验证记录、JSON Schema
│   └── roadmap/       路线图资料（AIGC-Map01.docx、应用说明 html/json）
├── tests/             全量回归测试（刺激时序、BHB 导入对齐、car-api、端到端）
├── scripts/           下载校验、BHB 导入、在线指标复现、smoke、car_gateway_demo
├── data/              数据根目录（内容不入库）
└── outputs/           结果与模型产物（内容不入库；旧产物在 outputs/legacy/）
```

仓库根的 `README.md` 说明 `workplace/`（工程层）与 `tools/`（采集工具层）的分工。

详细设计见 [docs/architecture.md](docs/architecture.md)，
环境配置与安装验证见 [docs/environment.md](docs/environment.md)，
数据层见 [docs/data-layer.md](docs/data-layer.md)，
模型与训练口径见 [docs/model-evaluation.md](docs/model-evaluation.md)，
在线链路与指标见 [docs/realtime.md](docs/realtime.md)，
刺激范式与时序同步见 [docs/stimulus.md](docs/stimulus.md)，
小车协议与四类映射见 [docs/car-api/README.md](docs/car-api/README.md)。

## 环境变量

- `SSVEP_CONFIG`：默认配置文件路径，等价于每次传 `--config`。
- `SSVEP_LOG_LEVEL`：日志级别，默认 `INFO`。
