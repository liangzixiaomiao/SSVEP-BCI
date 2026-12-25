# BHB-EEGSuite（采集上位机）

本目录是团队 SSVEP 链路中的**采集/导出端**：PsychoPy（刺激 + trigger）→ **BHB-EEGSuite**（采集/导出）→
`workplace`（预处理与解码）。这里只放工具本体，不含任何 Python 解码代码。

## 1. 来源

- 发布方：BUAA BHB（`https://github.com/BUAA-BHB/BHB-EEGSuite-release`）；
- 本目录是官方 Windows 发布包的**原样副本**，未修改任何文件：
  `BHB-EEGSuite.exe` + `_internal/`（Python 运行时与依赖）+ `web/`（前端资源）+ `configs/`（工具配置）；
- 目录原名为 `BHB-EEGSuite/`，迁移时整体移动到 `tools/bhb-eegsuite/`，二进制内容未改动（`git mv` 保留历史）。

## 2. 启动方式

Windows 10/11，双击 `BHB-EEGSuite.exe`（或在 PowerShell 中执行 `.\BHB-EEGSuite.exe`）。

- 程序是**单目录发布**：`_internal/`、`web/` 必须与 exe 同级，单独拷走 exe 无法启动；
- 启动后浏览器打开 Web UI；工作目录即 exe 所在目录，`offlinedata/` 会相对该目录创建；
- 蓝牙采集：先按 `bluetooth.device_names` 扫描设备，再在 EEG 页开始采集；
- 模块（如额外算法模块）由 `modules.catalog_url` 指向的远端 `modules.json` 拉取，离线机器需先准备模块。

## 3. 端口

| 端口 | 用途 | 配置项 |
| --- | --- | --- |
| `8001` | Web UI + HTTP API + WebSocket（`ws://127.0.0.1:8001/ws/eeg`、`/ws/debug`） | `server.host` / `server.port` |
| `8002` | trigger TCP 服务（刺激程序侧连接，默认只监听回环地址） | `trigger.host` / `trigger.port` / `trigger.timeout_sec` |

两个端口都只绑定 `127.0.0.1`。跨机联调时必须显式改 `host` 并确认防火墙，否则会对端“连不上”而不是报错。

## 4. offlinedata 导出结构

离线导出根目录由 `offline.root_dir` 指定，默认 `offlinedata/`（相对 exe 目录，已在根 `.gitignore` 中忽略）：

```
offlinedata/
└── <session_id>/                     每次采集一个会话目录（后端生成，UI 显示完整路径）
    ├── eeg.csv                       原始导出（offline.export.physical_unit=uV）
    ├── eeg.edf                       原始导出（可选，按 UI 勾选）
    ├── eeg_filtered.csv              带通滤波后另存（可选，offline.filter 的默认 0.5–80 Hz）
    ├── eeg_filtered.edf              同上
    └── ...                           会话元信息（采样率、通道名含 TRIG、总样点数）
```

- 导出文件名取 UI 的 base name，默认 `eeg` / `eeg_filtered`；扩展名随目标格式（csv/edf）；
- 通道顺序为 `eeg.channel_names` + 末尾 TRIG 通道（8 通道设备导出 9 列，16 通道导出 17 列）；
- 采样率 `eeg.sampling_rate_hz`（默认 500 Hz），幅值单位 µV；
- **这不是项目契约 v1**：`workplace` 的自采适配器要求 `<subject>/<session>/{eeg.npy, meta.json, events.csv}`，
  其中 `onset_sample` 必须是整数样点。工具导出的是连续记录 + TRIG 电平，需要先转换成契约 v1 再进评估。

## 5. TRIG 是二值电平，不能传事件码

- 设备的 trigger 通道只有**高/低两个电平**，写入指令是 `trigger_set`(`0xFF,0x01`) / `trigger_clear`(`0xFF,0x02`)；
- 它**不携带事件码**：无法用“发送 1、2、3、4”区分刺激类别，TRIG 列只能看出“某一时刻起电平抬高/回落”；
- 因此事件类别必须靠**时间对齐**还原：PsychoPy 侧记录每次刺激的 onset 与类别，采集侧记录电平跳变样点，
  导出后再按 onset 配对成 `events.csv` 的 `onset_sample,label`；
- 严禁把类别号当 trigger 值下发或读取，也不要把电平跳变间隔当作类别编码——这是“trigger 错位”的高发原因。

## 6. 两套配置互不共享

| 配置 | 位置 | 管什么 | 谁维护 |
| --- | --- | --- | --- |
| 工具配置 | `tools/bhb-eegsuite/configs/config.yaml` + `config.local.yaml` | 蓝牙设备、通道/参考电极、协议换算、LSL 名称、8001/8002、离线导出与滤波 | 采集端 / 硬件 |
| 项目配置 | `workplace/configs/*.yaml` | 数据集适配器、预处理、模型、评估切分、实时与安全参数 | 解码工程 |

两者**没有任何 include/覆盖关系**，字段同名也不代表同义（例如工具里的 `signal.bandpass` 只影响显示与离线另存，
项目里的 `preprocess.bandpass_hz` 才影响解码输入）。不要把工具配置拷进 `workplace/configs/`，反之亦然。

## 7. 升级不要覆盖 config.local.yaml

- `config.yaml` 是发布方默认值，升级时随包替换；
- `config.local.yaml` 是**本机覆盖层**（MAC 地址、通道组合、界面预设等），升级时必须保留；
- 升级流程：退出程序 → 备份 `config.local.yaml` → 用新包替换 `BHB-EEGSuite.exe` / `_internal/` / `web/` /
  `configs/config.yaml`（保留 `configs/electrodes/` 与 `config.local.yaml`）→ 启动核对端口与通道；
- `offlinedata/` 属采集数据，升级不删除、不覆盖；如需清理请先归档。
