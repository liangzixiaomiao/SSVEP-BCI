# SSVEP-BCI

可复现的 SSVEP 脑电信号解码工程。仓库分为两层，职责严格分离：

| 层级 | 目录 | 内容 | 说明 |
| --- | --- | --- | --- |
| 工程层 | `workplace/` | 刺激呈现（PsychoPy + trigger）→ 数据加载 → 预处理 → 解码（CCA/FBCCA/TRCA/EEGNet）→ 离线评估 → 实时回放 → 指令防抖与安全兜底 → 小车网关（CarClient mock/http） | Python 工程本体，全部命令在 `workplace/` 下执行 |
| 工具层 | `tools/` | `tools/bhb-eegsuite/`：BHB-EEGSuite 采集上位机（Windows 二进制发布包） | 只负责采集与导出，不在本层跑解码 |

三块能力已并入工程层，共用同一份配置与解码链路：

- **刺激层**：`workplace/src/ssvep/stimulus/`，命令 `python -m ssvep stimulus plan|check|run|verify`，
  文档在 `workplace/docs/stimulus.md`；
- **BHB 导入层**：`workplace/scripts/import_bhb_offline.py`（offlinedata → 项目导入契约 v1 + 对齐审计）、
  `workplace/src/ssvep/data/bhb.py`、LSL 在线源默认流名 `BHB-EEG` 并剥离末尾 TRIG，
  文档在 `workplace/docs/data-layer.md` 第 4 节；
- **小车层**：客户端在 `workplace/src/ssvep/control/carapi/`，协议与映射文档在 `workplace/docs/car-api/`，
  ESP32 固件在 `workplace/firmware/esp32-car/`（独立 PlatformIO 工程，不并入 Python 包）。

## 目录

```
.
├── README.md                    本文件：两层分工与入口
├── .gitignore
├── .github/workflows/ci.yml     CI：Python 3.10/3.11/3.12 装 dev 依赖跑 pytest
├── workplace/                   工程层（刺激 + 解码链路 + 小车网关）
│   ├── README.md                环境、命令、目录导航
│   ├── pyproject.toml           依赖与命令行入口
│   ├── Makefile                 install/test/smoke/car-demo/stimulus-* 快捷命令
│   ├── configs/                 项目配置（默认值 + 模型片段 + 数据集片段 + 刺激范式片段）
│   ├── src/ssvep/               包源码（stimulus/data/preprocess/models/evaluation/realtime/control）
│   │   └── control/carapi/      统一 CarClient（HTTP / Mock）+ 假服务器 + 四类映射
│   ├── firmware/
│   │   └── esp32-car/           ESP32 差速小车固件（PlatformIO 工程，独立编译）
│   ├── tests/                   回归测试（含刺激时序、BHB 导入对齐、car-api 与端到端）
│   ├── scripts/                 下载校验、BHB 导入、在线指标复现、smoke、小车网关 demo
│   ├── docs/                    设计与口径文档
│   │   ├── environment.md       环境配置：版本矩阵、Windows/Linux 安装、故障排查、离线安装
│   │   ├── car-api/             协议 v1、四类映射、接线烧录、验证记录
│   │   ├── stimulus.md          刺激范式、trigger 码值与时序同步
│   │   └── roadmap/             路线图资料（AIGC-Map01.docx、应用说明 html/json）
│   ├── data/                    数据根目录（内容不入库）
│   └── outputs/                 结果与模型产物（内容不入库；旧产物归档在 outputs/legacy/）
└── tools/
    └── bhb-eegsuite/            采集工具（二进制 + 自带配置 + 导出目录）
        └── README.md            来源、启动、端口、导出结构、升级注意事项
```

## 快速开始

```bash
cd workplace
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"                    # 核心 + 测试（torch / PsychoPy 可选，不装也能跑全量测试）
pytest                                     # 213 passed, 1 skipped（未装 torch 时 EEGNet 产物测试自动跳过）
bash scripts/smoke.sh                      # 最小闭环自检（含 stimulus plan/verify）
python -m ssvep realtime --source replay --no-pace          # 回放→解码→防抖→安全→log 网关
python -m ssvep stimulus check --display mock               # 刷新率校验（psychopy 为真机实测）
python -m ssvep stimulus verify                             # 无硬件时序同步自检 + 解码交叉验证
python -m ssvep.control.carapi.demo                         # 假服务器全链路 demo（无硬件）
python scripts/car_gateway_demo.py                          # 回放→滑窗→防抖→CarClient(http)→假服务器
```

完整环境要求（Python 3.10–3.12 推荐 3.11、extras 对照、Windows/Linux 分步安装、
PlatformIO 固件工具链、离线 wheelhouse、故障排查）见
[workplace/docs/environment.md](workplace/docs/environment.md)。

采集端（Windows，独立于 Python 环境）：双击 `tools/bhb-eegsuite/BHB-EEGSuite.exe`，
Web UI 在 `http://127.0.0.1:8001`，trigger 服务在 `127.0.0.1:8002`。
详见 [tools/bhb-eegsuite/README.md](tools/bhb-eegsuite/README.md)。

## 文档索引

工程层文档都在 `workplace/docs/`：

| 文档 | 内容 |
| --- | --- |
| [environment.md](workplace/docs/environment.md) | 环境配置：版本矩阵、extras 对照、Windows/Linux 安装、PlatformIO 固件工具链、逐条验证命令、故障排查、离线 wheelhouse |
| [architecture.md](workplace/docs/architecture.md) | 分层架构、数据/模型/在线链路设计边界 |
| [data-layer.md](workplace/docs/data-layer.md) | 数据契约、BHB 导入对齐（第 4 节）、LSL 在线源 |
| [model-evaluation.md](workplace/docs/model-evaluation.md) | 切分口径、指标与训练/评估约定 |
| [realtime.md](workplace/docs/realtime.md) | 滑窗解码、防抖、安全兜底与在线指标 |
| [stimulus.md](workplace/docs/stimulus.md) | 闪烁范式、帧量化、trigger 码值与时间同步 |
| [car-api/README.md](workplace/docs/car-api/README.md) | 小车协议 v1、四类映射、接线烧录、验证记录 |

## CI

`.github/workflows/ci.yml` 在 Ubuntu 上对 Python 3.10 / 3.11 / 3.12 执行
`cd workplace && pip install -e ".[dev]"` 后跑 `python -m pytest`；**不安装 torch 与 PsychoPy**，
EEGNet 产物测试自动跳过，其余测试必须全绿。

## 边界

- 深度学习模型默认关闭（`models.deep.enabled=false`）：选 `--model eegnet` 需显式加 `--deep`，
  未装 torch 时只给出 `pip install -e '.[deep]'` 提示并以非零码退出，不抛堆栈；
- 真实下发默认关闭：`control.gateway` 只允许 `log` / `mock` / `http`；
  `http` 仅在环回地址或显式 `allow_real_send=true`（需报备用户确认）时才允许构造，
  `serial` / `ros2` 直接抛错，固件串口通道默认关闭；
- 安全兜底由控制层 `SafetySupervisor`（超时/低置信度/流结束）与设备侧 TTL + 看门狗共同负责；
- 刺激模块的串口 trigger 只用于给采集端打标，与控制层下发通道无关；
- 采集工具的配置（`tools/bhb-eegsuite/configs/`）与项目配置（`workplace/configs/`）**互不共享**，
  不要互相拷贝或合并；
- 数据本体、模型产物、采集导出目录均不入库，目录结构由各自 README 说明。
