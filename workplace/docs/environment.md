# SSVEP 脑电解码工程 · 环境配置与验证

版本：v0.1（工程层 `workplace/`）
状态：Python 侧命令已在 Linux 容器（Python 3.11.16 / x86_64，2026-12-25）逐条实跑，输出见第 6 节；
Windows 侧用相同入口命令、仅差路径与解释器写法，未在 Windows 实机核对。
适用对象：需要从零搭环境跑通解码链路、刺激链路与固件编译的同学。

所有 Python 命令都在 `workplace/` 下执行（仓库根目录的 `tools/bhb-eegsuite/` 是 Windows
采集二进制，不参与 Python 安装）；固件命令在 `workplace/firmware/esp32-car/` 下执行。

---

## 1. 结论摘要

1. 解释器用 **Python 3.10 ~ 3.12，推荐 3.11**；**Python 3.13 不要用于刺激链路**——
   PsychoPy 官方 wheel 只覆盖 3.9 ~ 3.12，装不上就只有 mock 后端可用。
2. 核心依赖只有 `numpy / scipy / PyYAML` 三个（版本以 `pyproject.toml` 为准），
   其余全部是可选 extras：`dev / deep / data / stimulus / lsl`，**按需安装**。
3. **`pyserial` 不在任何 extra 里**：串口 trigger 属于实验硬件侧，需手动 `pip install pyserial`；
   控制层刻意不声明任何串口包（不存在串口下发路径）。
4. 只装 `.[dev]` 就能跑全量测试（213 passed + 1 skipped，EEGNet 产物测试自动跳过）与
   除真机刺激外的全部命令行。
5. 固件是独立 PlatformIO 工程，与 Python 环境互不影响，可单独用 `pip install platformio` 装在旁路 venv。

---

## 2. 版本矩阵

### 2.1 解释器

| 版本 | 核心解码链路 | 刺激（PsychoPy） | 说明 |
| --- | --- | --- | --- |
| 3.10 | 支持 | 支持 | CI 矩阵成员，最低支持版本（`requires-python = ">=3.10"`） |
| **3.11** | 支持 | 支持 | **推荐**：CI 矩阵成员，wheel 覆盖最全，实测环境即 3.11.16 |
| 3.12 | 支持 | 支持 | CI 矩阵成员，PsychoPy 最后一个有官方 wheel 的大版本 |
| 3.13 | 可装核心/可跑测试 | **不可用** | PsychoPy 无 cp313 wheel，`--display psychopy` 直接报错；不要用它做刺激实验 |

> 3.13 上 `python -m ssvep info`、`pytest`、mock 刺激校验都能跑，但实验机不要选它。
> 判断当前环境能不能上真机：`python -m ssvep stimulus check --display psychopy` 退出码为 0。

### 2.2 核心依赖（以 `workplace/pyproject.toml` 为准）

| 包 | 声明区间 | 实测版本 | 作用 |
| --- | --- | --- | --- |
| `numpy` | `>=1.24` | 2.4.6 | 全部数值计算与数据契约 |
| `scipy` | `>=1.10` | 1.17.1 | 滤波、重采样、CCA 相关运算 |
| `PyYAML` | `>=6.0` | 6.0.3 | 配置加载（`configs/*.yaml`） |
| `setuptools`（构建后端） | `>=68` | 79.0.1 | 可编辑安装 `pip install -e .` 所需 |
| `pytest`（dev extra） | `>=7.0` | 9.1.1 | 回归测试 |

安装后核对版本：

```bash
python -c "import numpy, scipy, yaml, sys; print(sys.version.split()[0], numpy.__version__, scipy.__version__, yaml.__version__)"
# 实测输出：3.11.16 2.4.6 1.17.1 6.0.3
```

### 2.3 可选 extras 对照表

命令统一为 `pip install -e ".[<extra>]"`（可叠加，如 `".[dev,deep]"`）。

| extra | 装什么（声明） | 解决什么问题 | 不装时的表现 |
| --- | --- | --- | --- |
| （不写） | 仅 `numpy / scipy / PyYAML` | CCA / FBCCA / TRCA、预处理、回放、防抖、小车网关 | 无 `pytest`，不能跑测试 |
| `dev` | `pytest>=7.0` | 跑 `tests/` 全量回归、CI | `pytest` 命令不存在 |
| `deep` | `torch>=2.0` | EEGNet 训练/推理（`evaluate/compare/train/realtime --deep`） | 选 `--model eegnet` 报错退出码 2；EEGNet 产物测试 skip，其余测试全绿 |
| `data` | `py7zr>=0.20` | `scripts/download_benchmark.py` 解压 Benchmark `.7z` | 基准数据集无法解压，只能跑内置合成数据 |
| `stimulus` | `psychopy>=2023.1` | 真机全屏闪烁窗口 + 并口 trigger（`--display psychopy`） | mock 后端与全部测试正常；`--display psychopy` 报错退出码 2 |
| `lsl` | `pylsl>=1.16` | 在线采集：`realtime --source lsl`（默认流名 `BHB-EEG`，自动剥离末尾 TRIG） | 只有回放源可用，LSL 源报错退出码 2 |
| —— | **`pyserial`：刻意不声明** | 串口 trigger 打标（`stimulus run --backend serial`） | 报「串口后端需要 pyserial：pip install pyserial」，退出码 2 |

`mne` 同样**不在依赖中**：本项目数据层用自有的 numpy 契约（`RawRecording`），
只有当你要读 `.edf/.fif/.set` 或拿 mne 做滤波对照时才需要自己装（见第 7 节）。

---

## 3. Linux 安装（Ubuntu 20.04+/Debian 系）

```bash
# 0) 系统包：解释器 + venv + 编译工具（PlatformIO native 测试也要 gcc/g++）
sudo apt update
sudo apt install -y python3.11 python3.11-venv build-essential
# Ubuntu 20.04 等没有 3.11 的发行版：加 deadsnakes PPA 或改用 3.10 / 3.12

# 1) 建虚拟环境（在仓库的工程层目录，venv 已在 .gitignore 中）
cd workplace
python3.11 -m venv .venv
source .venv/bin/activate

# 2) 升级 pip 并安装核心 + 测试依赖
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"

# 3) 按需叠加 extras（不要一次全装，torch 体积最大）
python -m pip install -e ".[deep]"        # 需要 EEGNet 时
python -m pip install -e ".[stimulus]"    # 需要真机 PsychoPy 窗口时
python -m pip install -e ".[lsl]"         # 需要 LSL 在线采集时
python -m pip install -e ".[data]"        # 需要下载/解压 Benchmark 数据集时
```

验证：

```bash
python --version                 # 预期：Python 3.11.x
python -m ssvep info | tail -1   # 预期：可用模型: cca, eegnet, fbcca, trca
python -m pytest                 # 预期：213 passed, 1 skipped（未装 torch 时）
```

> `pip install -e .` 会把 `ssvep` 命令装进 venv（入口 `ssvep = "ssvep.cli:main"`），
> 但文档统一用 `python -m ssvep ...`，避免 shell 里残留别的解释器导致模块找不到。

---

## 4. Windows 10/11 安装

```powershell
# 0) 确认解释器（python.org 安装器，勾选 py launcher；不要用微软商店版）
py -0p                       # 列出已安装版本，应有 -V:3.11

# 1) 建虚拟环境
cd workplace
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
# 若被策略拦截（... cannot be loaded because running scripts is disabled）：
#   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
# cmd.exe 用：.venv\Scripts\activate.bat

# 2) 安装（与 Linux 完全相同的 extras）
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
python -m pip install -e ".[stimulus]"     # 真机刺激必需；PsychoPy 在 3.11 上有 wheel

# 3) 验证
python --version
python -m ssvep info
python -m pytest
```

Windows 侧注意三点：

1. **PsychoPy 只在 3.9 ~ 3.12 有 wheel**：`py -3.13` 建的 venv 装 psychopy 会失败，
   改回 `py -3.11 -m venv .venv` 重建即可。
2. **仓库路径不要带空格/中文**，且建议在「设置 → 系统 → 开发者选项」打开长路径支持，
   否则 PsychoPy 资源与 wheel 解包容易报路径过长。
3. **并口/串口 trigger 需要驱动权限**：并口走 `psychopy.parallel`（默认地址 `0x0378`），
   串口走 `pyserial`（配置默认 `stimulus.trigger.serial.port: /dev/ttyUSB0`，
   Windows 上必须改成设备管理器里的实际端口，如 `COM3`）；公司安全策略禁用 COM 口时见第 7 节。

---

## 5. PlatformIO 固件工具链（独立一节，与 Python 解码环境隔离）

固件在 `workplace/firmware/esp32-car/`，是独立的 PlatformIO 工程（`platform = espressif32@6.9.0`），
**不要装进 `workplace/.venv`**，避免和 `torch` 等依赖抢包。

```bash
# 1) 旁路安装（任选其一）
python -m venv ~/.venvs/pio && ~/.venvs/pio/bin/pip install platformio    # Linux
# Windows: py -3.11 -m venv .pio-venv ; .pio-venv\Scripts\pip install platformio
# 或用 pipx: pipx install platformio

# 2) 验证 CLI
pio --version          # 实测：PlatformIO Core, version 6.1.18

# 3) 编译固件（首次会下载 espressif32 平台 + 工具链 + ArduinoJson，需联网）
cd workplace/firmware/esp32-car
pio run -e esp32dev
# 实测结尾：
#   RAM:   [=         ]  14.3% (used 46880 bytes from 327680 bytes)
#   Flash: [======    ]  61.3% (used 803229 bytes from 1310720 bytes)
#   ======================== [SUCCESS] Took 190.22 seconds ========================

# 4) 无硬件单元测试（协议/指令核心），需要宿主机 gcc/g++
pio test -e native     # 预期：native:test_core [PASSED]
# Linux 缺编译器：sudo apt install -y build-essential
# Windows 缺编译器：装 MSYS2/MinGW-w64 或 VS Build Tools（含 C++ 生成工具）

# 5) 烧录与串口监视（接上实物后才执行）
cp include/secrets.example.h include/secrets.h
#   Windows: copy include\secrets.example.h include\secrets.h ；填 WiFi/端口密钥，secrets.h 不入库
pio run -e esp32dev -t upload --upload-port COM5
pio device monitor -b 115200
```

> 固件默认 `-DSERIAL_API_ENABLED=0`（串口指令通道关闭）；固件的 `.pio/` 构建产物已在 `.gitignore` 中。
> `pio test -e native` 依赖宿主机 C/C++ 编译器，与 Python 环境无关：
> 本仓库验收环境（Linux 容器，无 gcc）只验证到 `pio run -e esp32dev` 成功。

---

## 6. 逐条验证清单（安装完成后按顺序执行）

| # | 命令（`workplace/` 下） | 预期关键输出 | 退出码 |
| --- | --- | --- | --- |
| 1 | `python -c "import numpy, scipy, yaml; print('ok')"` | `ok` | 0 |
| 2 | `python -m ssvep info` | 打印最终配置 YAML，末行 `可用模型: cca, eegnet, fbcca, trca` | 0 |
| 3 | `python -m pytest` | `213 passed, 1 skipped` | 0 |
| 4 | `python -m ssvep stimulus plan` | 4 类频率表（7.5/10/12/15 Hz）+ 16 个试次 | 0 |
| 5 | `python -m ssvep stimulus check --display mock` | `标称 60.00 Hz / 实测 60.0 Hz` + `结论: 通过` | 0 |
| 6 | `python -m ssvep stimulus verify` | 10 项检查全部 `[PASS]` + `结论: 通过` | 0 |
| 7 | `python -m ssvep data check --config configs/default.yaml` | `校验状态: ok` | 0 |
| 8 | `python -m ssvep evaluate --model fbcca` | `准确率: … ITR: … bits/min` + `结果已写入: outputs/runs/…` | 0 |
| 9 | `python -m ssvep realtime --source replay --no-pace` | `窗口准确率=…` + `记录已写入: outputs/runs/…_realtime_fbcca` | 0 |
| 10 | `python -m ssvep.control.carapi.demo` | 末行 `[demo] PASS` | 0 |
| 11 | `bash scripts/smoke.sh`（Windows 用 Git Bash） | 全流程无报错，末行 `结论: 通过` | 0 |

> `scripts/smoke.sh` 内部直接调用 `python`（不是 `python -m`），**必须先激活 venv**，
> 否则会用到系统解释器；非激活场景可显式指定：`PATH=.venv/bin:$PATH bash scripts/smoke.sh`。

反例校验（确认可选依赖缺失时是「明确报错」而不是堆栈）：

| # | 命令 | 预期输出 | 退出码 |
| --- | --- | --- | --- |
| A | `python -m ssvep evaluate --model eegnet` | `deep 已关闭，用 --deep 或改配置（models.deep.enabled=true）` | 2 |
| B | `python -m ssvep evaluate --model eegnet --deep`（未装 torch） | `deep 已开启，但未安装 torch：请执行 pip install -e '.[deep]'` | 2 |
| C | `python -m ssvep stimulus check --display psychopy`（未装 PsychoPy） | `未安装 PsychoPy：当前解释器无法渲染刺激窗口…` | 2 |
| D | `python -m ssvep stimulus run --display mock --backend serial --trials 1`（未装 pyserial） | `串口后端需要 pyserial：pip install pyserial` | 2 |

实测输出片段（Linux / Python 3.11.16）：

```text
$ python -m ssvep stimulus check --display mock
刷新率校验（模拟时钟（非屏幕实测））
标称 60.00 Hz / 实测 60.0 Hz / 中位周期 16.667 ms
抖动 std 0.0 ms | P95 16.667 ms | P99 16.667 ms | 最大 16.667 ms | 丢帧 0
结论: 通过（偏差 <= 1% 判定通过）

$ python -m ssvep.control.carapi.demo
[demo] TTL 过期自动停车验证：下发 drive 后不刷新，等待 0.6s
  state moving=False reason=ttl_expired ...
[demo] PASS
```

> 数字来自**模拟时钟/环回网络**，只证明链路与代码路径可跑，不代表屏幕实测或实机延迟。
> 真机验收顺序：`stimulus check --display psychopy`（屏幕刷新）→ 光电/示波器测脉冲延迟 →
> `stimulus run` 采集 → `scripts/import_bhb_offline.py` 对齐审计。

---

## 7. 常见故障排查

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| `ModuleNotFoundError: No module named 'torch'` 或 CLI 报「deep 已开启，但未安装 torch」 | 只装了核心/`.[dev]` | `python -m pip install -e ".[deep]"`；离线环境见第 8 节；内网可加 `--index-url` 到内部镜像 |
| `pip install psychopy` 报 `No matching distribution` / 源码构建失败 | Python 3.13（或 3.9 以下）没有 PsychoPy wheel | 用 3.10~3.12 重建 venv：`py -3.11 -m venv .venv` 后重装；实验机统一 3.11 |
| 真机跑刺激报「未安装 PsychoPy」，但 `pip show psychopy` 有包 | venv 与运行解释器不是同一个（如 IDE 指向系统 Python） | 用 `python -c "import sys; print(sys.executable)"` 核对路径，用 `.\.venv\Scripts\activate` 后的 `python` 重跑 |
| `ImportError: LSL 采集需要可选依赖 pylsl` | 未装 `lsl` extra | `python -m pip install -e ".[lsl]"` |
| `import pylsl` 报 `liblsl` 加载失败 / `OSError: DLL load failed` | 系统缺 liblsl 运行库或 glibc 过旧 | Linux 装 `liblsl` 系统包或升级发行版；Windows 装 VC++ 运行库后重装 `pylsl`；确认架构一致（64 位 Python） |
| `pip install mne` 失败或与现有 numpy 冲突 | mne **不是项目依赖**，版本约束独立 | 需要时单独装：`pip install "mne>=1.6"`；与 numpy 2.x 冲突就升级 mne 或降到项目要求的 numpy 区间；离线安装见第 8 节 |
| 串口 trigger 报「串口后端需要 pyserial」 | 项目刻意不声明串口包 | `python -m pip install pyserial`（仅在需要串口打标的实验机上装） |
| 串口打不开：`could not open port 'COM3'` / `Permission denied` | 端口被占用，或系统安全策略禁用 COM/未签名驱动 | Windows：设备管理器确认端口号、关闭占用程序、向 IT 申请放开串口策略；Linux：`sudo usermod -aG dialout $USER` 后重登。策略严禁串口时，改用并口 trigger 或由采集端（BHB-EEGSuite）打标，**不要**为此改造控制层 |
| 并口报「并口打开失败（地址 0x0378）」 | 无并口硬件/驱动（`inpout32`/`dlportio`）或地址不符 | 换 `stimulus run --backend mock` 验证时序；实机按扩展卡实际地址改 `stimulus.trigger.parallel.address` |
| `pip install` 卡在 `Downloading` 后超时 | 默认源/网络抖动 | `pip install --timeout 60 --retries 5 -e ".[dev]"`；或换镜像 `-i https://pypi.tuna.tsinghua.edu.cn/simple`；长期方案用 wheelhouse（第 8 节） |
| `pio test -e native` 报 `gcc: not found` | 宿主机无 C/C++ 编译器 | Linux `sudo apt install build-essential`；Windows 装 MinGW-w64 或 VS Build Tools |
| PowerShell 无法激活 venv（`running scripts is disabled`） | 执行策略限制 | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`，或用 `.venv\Scripts\python.exe -m ...` 直接指定解释器 |

---

## 8. 离线 / 内网安装（wheelhouse）

思路：在**同操作系统、同 Python 小版本**的联网机器上把 wheel 全部下好，拷进内网后 `--no-index` 安装。

```bash
# 联网机器（在 workplace/ 下，与目标机同 OS / 同 Python 版本）
mkdir wheelhouse
python -m pip download -d wheelhouse ".[dev]"            # 核心 + pytest
python -m pip download -d wheelhouse ".[deep]"           # 需要 EEGNet 时
python -m pip download -d wheelhouse ".[stimulus]"       # 需要真机刺激时
python -m pip download -d wheelhouse ".[lsl]" ".[data]"  # 可选
python -m pip download -d wheelhouse "setuptools>=68"    # 构建隔离必需，别漏
```

跨平台下载（在 Linux 上为 Windows 目标机准备 wheel）：

```bash
python -m pip download -d wheelhouse --only-binary=:all: \
    --platform win_amd64 --python-version 3.11 --implementation cp ".[dev]"
```

内网目标机：

```bash
cd workplace
python -m venv .venv && source .venv/bin/activate     # Windows: .\.venv\Scripts\Activate.ps1
python -m pip install --no-index --find-links=wheelhouse -e ".[dev]"
python -m ssvep info
```

实测：Linux + Python 3.11 的 `.[dev]` wheelhouse 约 54 MB，
`pip install --no-index --find-links=wheelhouse -e ".[dev]"` 成功，`python -m ssvep info` 正常。

补充约定：

- 若内网 pip 版本过旧导致构建隔离拉不到 setuptools，可加 `--no-build-isolation`
  （前提是当前环境已装 `setuptools>=68`）。
- 内网有代理/镜像时，可固化配置：`pip config set global.index-url <内网源>`、
  `pip config set global.timeout 60`，比每次敲参数更稳。
- 固件离线：先在联网机器执行一次 `pio run -e esp32dev`（把 espressif32 平台、工具链、
  ArduinoJson 缓存到 `~/.platformio`），再把该目录整体拷到内网机器，`pio run` 即可不再联网。
- 版本留痕：交付实验机时用 `python -m pip freeze > requirements.lock.txt` 存档，
  复现问题先比对这份清单，而不是只报「装的是最新版」。

---

## 9. 串口 trigger 与 `pyserial` 的边界（明确约定）

- `pyproject.toml` 的 `dependencies` 与全部 extras **都不包含 `pyserial`**，
  这是有意为之：控制层禁止串口下发，串口只用于刺激打标。
- 需要 `stimulus run --backend serial` 时，在**实验机**上手动安装：

  ```bash
  python -m pip install pyserial
  python -m ssvep stimulus run --display mock --backend serial --trials 4
  ```

  未安装时的行为固定为：`串口后端需要 pyserial：pip install pyserial`，退出码 2（不抛堆栈）。
- 串口 trigger 在 flip **之后**发送，真实延迟由记录里的 `latency_ms` 给出，不假设为 0；
  要求亚毫秒级同步请用并口（`on_flip` 发送）或光电二极管标定。
- 采集端 BHB-EEGSuite 的 TRIG 只有二值电平、不含事件码，事件码需靠 PsychoPy 日志对齐，
  口径见 [data-layer.md](data-layer.md) 第 4 节。

---

## 10. 复现约定

- 解释器、extras、命令三件事写进交接记录；不要只写「装好依赖了」。
- 改动依赖必须同步 `pyproject.toml` 与 CI 矩阵（`.github/workflows/ci.yml`：
  Python 3.10/3.11/3.12 + `pip install -e ".[dev]"` + `pytest`，**不装 torch 与 PsychoPy**）。
- 新增依赖前先确认能否用「可选 extra + 明确报错」的方式保持核心零负担。
- 数据与产物（`data/`、`outputs/`、`.pio/`、`secrets.h`）不入库，见仓库根 `.gitignore`。
