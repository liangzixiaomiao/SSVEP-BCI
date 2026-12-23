# SSVEP 脑电解码工程（集成版）

数据层、模型对比/训练、实时回放与防抖合并为一份可运行工程：
数据加载（synthetic / benchmark / bhb）→ 预处理 → CCA/FBCCA/TRCA/EEGNet →
离线交叉验证与多模型对比 → 模型产物保存 → 实时回放（滑窗解码 + 防抖 + 安全兜底 + mock 网关）。

当前阶段只做**离线与模拟**：默认数据为内置合成数据，在线部分只回放，指令只写 log/mock，
代码中不存在真实串口发送路径；不连接真实小车。

## 环境

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"          # 核心 + 测试
pip install -e ".[deep]"         # 可选：EEGNet 需要 torch
pip install -e ".[data]"         # 可选：下载/解压 Benchmark 数据集（py7zr）
```

## 快速开始

```bash
# 离线评估（合成数据）
python -m ssvep evaluate --model fbcca

# 同一套折上对比多个模型（trca 免 torch；eegnet 需 torch）
python -m ssvep compare --models cca,fbcca,trca --split block --folds 4

# 训练并保存模型产物（默认只用一折训练集，避免污染指标）
python -m ssvep train --model trca --fold 0

# 实时回放：滑窗解码 → 防抖 → 安全兜底 → mock 网关
python -m ssvep realtime --source replay --duration 30

# 全速回放（统计准确率/延迟）
python -m ssvep realtime --source replay --no-pace

# 数据校验
python -m ssvep data check --config configs/default.yaml

# 测试与一键自检
pytest
bash scripts/smoke.sh
```

## 常用命令

| 命令 | 作用 |
| --- | --- |
| `python -m ssvep evaluate --model cca` | 离线交叉验证 + 准确率/ITR/折间与被试间统计 |
| `python -m ssvep evaluate --split subject --folds 5` | 按被试切分（跨被试评估） |
| `python -m ssvep evaluate --scope pooled` | 需训练模型改为池化训练（默认 per_subject） |
| `python -m ssvep compare --models cca,fbcca,trca,eegnet` | 同一套折上多模型对比，输出 Markdown/JSON |
| `python -m ssvep train --model trca --fold 0` | 训练并保存产物到 `outputs/models/`；`--all` 才用全部试次 |
| `python -m ssvep realtime --source replay` | 按真实节奏模拟在线闭环（1x） |
| `python -m ssvep realtime --source replay --no-pace` | 全速跑完，统计准确率与延迟 |
| `python scripts/realtime_eval.py` | 一键复现默认/关防抖/低置信度/关安全/实时节奏五组指标 |
| `python -m ssvep data check --config ...` | 数据校验：事件对齐/类别平衡/可解码性 |
| `python -m ssvep synth --out data/raw/synthetic.npz` | 导出合成数据便于检查 |
| `python -m ssvep info` | 打印最终生效配置 |

结果产物：

- 离线评估：`outputs/runs/<时间戳>_<模型>/{metrics.json,config.yaml}`
- 多模型对比：`outputs/comparisons/<时间戳>_<tag>/{comparison.json,comparison.md,config.yaml}`
- 模型产物：`outputs/models/<模型>_<时间戳>.{npz,pt}` + 同名 `.json` 元信息
- 数据校验：`outputs/data_checks/`
- 在线评测：`outputs/realtime_eval/<case>/`

## 真实数据

```bash
pip install -e ".[data]"
python scripts/download_benchmark.py --subjects all        # 下载 + SHA-256 校验 + 解压
python -m ssvep data check --config configs/datasets/benchmark_ssvep.yaml
python -m ssvep evaluate --config configs/datasets/benchmark_ssvep.yaml --model cca --split block --folds 6
```

自采数据使用 `bhb` 适配器，配置模板见 `configs/datasets/selfcollected.yaml`。
数据本体不入库，目录结构与单位约定见 [docs/data-layer.md](docs/data-layer.md)。

## 目录导航

```
src/ssvep/
├── data/          适配器（synthetic / benchmark / bhb）与统一数据契约
├── preprocess/    滤波、分段、归一化（离线/在线共用）
├── models/        CCA / FBCCA / TRCA / EEGNet（含 save/load）
├── evaluation/    切分、交叉验证、多模型对比、指标
├── realtime/      回放源、环形缓冲、滑窗服务、在线指标
└── control/       防抖、指令语义、安全兜底、log/mock 网关
configs/           默认配置 + 模型片段 + 数据集片段
docs/              architecture / data-layer / model-evaluation / realtime
tests/             全量回归测试
scripts/           下载校验、在线指标复现、smoke
```

详细设计见 [docs/architecture.md](docs/architecture.md)，
数据层见 [docs/data-layer.md](docs/data-layer.md)，
模型与训练口径见 [docs/model-evaluation.md](docs/model-evaluation.md)，
在线链路与指标见 [docs/realtime.md](docs/realtime.md)。

## 环境变量

- `SSVEP_CONFIG`：默认配置文件路径，等价于每次传 `--config`。
- `SSVEP_LOG_LEVEL`：日志级别，默认 `INFO`。
