# 数据层说明：数据集选型、下载校验、划分方案与小样本接入

版本：v0.2（P1 数据层落地）
适用对象：数据与信号处理、模型与训练、实时系统与硬件、测试与验收

本文只回答四件事：**用什么数据、怎么拿到并确认没坏、怎么划分保证不泄漏、自采小样本怎么接进来**。
架构与接口总览见 [architecture.md](architecture.md)。文中命令均在 `workplace/` 下执行，
采集工具（BHB-EEGSuite 二进制、8001/8002 端口、`offlinedata/` 导出）见
[tools/bhb-eegsuite/README.md](../../tools/bhb-eegsuite/README.md)。

---

## 1. 公开数据集选型

### 1.1 结论

主数据集：**Benchmark SSVEP Dataset（Wang, Chen, Gao & Gao, 2017，清华大学脑机接口研究组）**。
它作为“大样本公开数据”路线的基座；自采数据走第 4 节的 `bhb` 适配器，两条路线共用同一套预处理、解码与评估代码。

### 1.2 关键事实（来自官方 Readme.txt 与 `Freq_Phase.mat`，已逐项核对）

| 维度 | 事实 |
| --- | --- |
| 被试 | 35 名健康被试（17 女），17–34 岁，均值 22；S01–S08 为有经验组，S09–S35 为新手组 |
| 类别与频率 | 40 个字符目标，8.0–15.8 Hz，步长 0.2 Hz（40 个频率各对应一个目标） |
| 相位 | 由 `Freq_Phase.mat` 给出，按 0 / 90 / 180 / 270° 循环（首个 5 个为 0, π/2, π, 3π/2, 0） |
| 采样率 | 采集 1000 Hz（0.15–200 Hz 通带，录制时已做 50 Hz 陷波），发布版降采样到 **250 Hz** |
| 导联 | 64 导联，10-20 系统；参考 vertex，地极在 Fz 与 FPz 中点；阻抗 < 10 kΩ |
| 单试次长度 | 6 s = 0.5 s 提示（红方块）+ 5 s 刺激 + 0.5 s 空白；发布版分段为 -0.5 s 至 5.5 s，1500 点 |
| 试次结构 | 每被试 6 block × 40 试次 = **240 试次**，每个频率每被试 6 次 |
| 数据文件 | `S1.mat … S35.mat`，唯一变量 `data`，形状 **(64, 1500, 40, 6)** = (电极, 时间点, 目标序号, block) |
| 事件/trigger | 采集时由计算机生成 trigger 并记录在同步的 event 通道上；**发布版不再提供独立 trigger 通道**，发布文件是已按 trigger 分段的 4-D 矩阵，刺激 onset 由维度隐含：第 k 个试次 onset = `k*1500 + 125` 样点（125 = 0.5 s × 250 Hz） |
| 许可 | 官方下载页只提供下载入口，**未附开源许可条款**；学术惯例为非商业研究使用，发表需引用原文，商用/再分发需联系作者 |
| 引用 | Wang Y., Chen X., Gao X., Gao S. A benchmark dataset for SSVEP-based brain-computer interfaces. *IEEE Trans. Neural Syst. Rehabil. Eng.*, 2017, 25(10): 1746–1752 |
| 体积 | 每被试 `.7z` 约 105 MB，35 名合计约 3.7 GB（解压后每名被试约 200 MB 的 `float64` 矩阵，全量约 7 GB） |

### 1.3 选择理由

1. **被试量足够做被试级划分**：35 名被试是 SSVEP 公开数据里少数能支撑 LOSO（留一被试）与跨被试评估的规模，正好满足“大样本公开数据”路线。
2. **类别数贴合真实任务**：40 类对应拼写器/目标选择的实际规模；同时可用频率子集裁成 4 类，直接对接小车控制演示，不必换数据集。
3. **采样率与团队在线链路一致**：250 Hz 与团队约定的在线采样率同量级，预处理参数（陷波 50 Hz、带通 6–90 Hz）无需为数据集单独开分支。
4. **事件结构确定、可校验**：发布版试次边界严格等间隔 6 s，`data check` 能直接把“事件间隔 6.000 s、每类 6 试次、无越界”作为硬校验项，trigger 错位会立刻暴露。
5. **可按被试增量下载**（每名一个独立 `.7z`），便于只取子集做快速试验，也便于逐文件 SHA-256 校验。
6. **社区复现度高**：CCA/FBCCA/TRCA 在该数据集上的公开结果多，便于横向对照，避免“自研指标没人能复核”。

### 1.4 备选与放弃理由

| 备选 | 情况 | 不选为主数据集的原因 |
| --- | --- | --- |
| BETA（同组，70 被试 / 40 类 / 64 导联） | 规模更大，含中文受试者 | 单被试文件更大、说明依赖 note.pdf；先作为第二阶段扩展集，接口已兼容（同一 `.mat` 语义只需换适配器参数） |
| Wearable SSVEP（102 被试 / 8 类 / 4 通道 / 250 Hz） | 便携设备、被试极多 | 类别只有 8 个，且通道少，不适合作为 40 类主基准；更适合做“小样本/便携”方向的对照 |
| 自采数据（BHB-EEGsuite） | 完全可控、贴合小车场景 | 量小、被试少，只能作为校准/迁移与在线验证，不能支撑统计结论 |

数据本体**不进仓库**：`data/raw/*` 已被 `.gitignore` 忽略，仓库只保留校验清单与下载脚本。

---

## 2. 下载与校验（可复现）

### 2.1 命令

```bash
pip install -e ".[dev,data]"                      # data 额外装 py7zr，用于解压 .7z

# 全量（35 名被试，约 3.7 GB）
python scripts/download_benchmark.py --subjects all

# 只取前 5 名被试做快速验证
python scripts/download_benchmark.py --subjects 1-5

# 只下载校验、不解压；或强制重下
python scripts/download_benchmark.py --no-extract
python scripts/download_benchmark.py --force
```

脚本行为：下载到 `.part` 临时文件 → 校验字节数与 SHA-256 → 原子改名 → 解压 `.7z` 到 `data/raw/benchmark/`，
并把每个文件的状态写入 `outputs/data_checks/<时间戳>_download_benchmark.json`。

### 2.2 校验清单

`configs/datasets/benchmark_ssvep_manifest.json` 记录 39 个文件（4 个元数据 + 35 个被试包）的 `size` 与 `sha256`，
由首次下载实测生成。任何机器重新下载都会强制比对：字节数或哈希不符即报错退出（退出码 1），
不会“拿到半截文件继续跑”。清单本身随仓库版本管理，是“数据版本”的唯一事实来源。

### 2.3 目录

```
data/raw/benchmark/                 # 不入库
├── Readme.txt  Sub_info.txt  64-channels.loc  Freq_Phase.mat
├── S1.mat.7z … S35.mat.7z          # 原始压缩包（保留，用于复核哈希）
└── S1.mat   … S35.mat              # 解压后的 (64,1500,40,6) 矩阵
```

### 2.4 数据校验日志

```bash
python -m ssvep data check --config configs/datasets/benchmark_ssvep.yaml
```

逐被试检查：形状/有限值、通道名唯一性、采样率、事件数、事件严格递增、事件越界、
事件间隔、类别平衡、block 数、预处理 dry-run 的试次数与丢弃数，并做跨被试一致性比对。
结果写入 `outputs/data_checks/<时间戳>_data_check/report.json`（含配置快照 `config.yaml`），
有 ERROR 时命令返回非 0，可直接接进 CI。

实测（全量 35 被试，occipital9 通道子集）：

```
数据集=benchmark  被试=35  试次合计=8400  类别=40  采样率=250Hz  通道=9  事件间隔=6.0s
S01 … S35          事件=240 试次=240 丢弃=0 block=6 类别平衡=6/6 事件越界=0
校验状态: ok  错误=0 警告=0
```

解读：8400 = 35 × 240；每类每被试恰好 6 试次；事件间隔恒为 6.000 s；无越界、无丢弃。

---

## 3. trial / subject 划分方案（防测试集泄漏）

### 3.1 策略与配置

配置文件里由 `evaluation.split` 选择，命令行可覆盖：

| 策略 | 含义 | 适用 | 命令 |
| --- | --- | --- | --- |
| `block`（默认） | 被试内按 **block 整块**留出，训练/测试不含同一 block | 同一被试、同一会话内的解码性能 | `--split block --folds 6` |
| `subject` | 按**被试** k 折，测试被试所有试次都不参与训练 | 跨被试泛化、公开数据→新用户 | `--split subject --folds 5` |
| `loso` | 留一被试（subject 的极端形式，35 折） | 报告跨被试泛化的主指标 | `--split loso` |

实现：`src/ssvep/evaluation/split.py`（`block_folds` / `subject_folds` / `make_folds`）。

### 3.2 关键约定

1. **不做随机试次划分**。同一 block 内的相邻试次共享注意状态、阻抗漂移与疲劳趋势，
   随机打散会让“几乎相同的样本”同时出现在训练和测试，虚高准确率。
2. **block 是最小切分单位**，不是单个试次。`block_folds` 传入每个试次的 block 编号后，
   整块要么进训练、要么进测试，不会出现“同块一半训练一半测试”。
3. **subject 划分时被试标签是唯一分组键**：训练集与测试集的被试集合必须不相交；
   这也是“公开数据训练 → 自采数据测试”的唯一合法形态。
4. **泄漏有一等公民异常**：`make_folds()` 在构造完每折后检查分组交集，一旦训练/测试共享
   同一 block 或被试，直接抛 `LeakageError`，不会静默产出偏乐观的指标。
5. **预处理不引入全局统计量**：当前归一化是逐试次 z-score、去趋势逐试次，滤波是零相位逐记录，
   没有在全量数据上估计任何参数，因此“先预处理再划分”不构成泄漏。
   若后续加入全局 PCA、跨试次模板、通道标准化等**依赖全量统计量**的步骤，
   必须只在训练折上 fit、再应用到测试折——这一点评测脚本里已有 `calibration_indices()` 的落点。
6. **校准集只能来自训练折**：小样本场景的 `evaluation.calibration.n_per_class` 只在训练折内部
   按类分层抽样（见 `calibration_indices()`），测试折不参与任何 fit。
7. **ITR 口径固定**：`evaluation.trial_seconds` 显式给出实际选择耗时（本例 2.0 s），
   不随 fold 变化，保证不同模型的 ITR 可比。

### 3.3 推荐组合

- 公开数据上的模型报告：`block` 6 折（与 6 个 block 对齐）+ `loso` 35 折，两者都报；
  前者代表“同一用户校准后”的性能，后者代表“零校准新用户”的性能，两者的差距就是跨被试迁移的代价。
  第 5 节实测显示 LOSO 的被试级准确率分布是 0.30–0.996，**必须同时给出分布（均值/中位数/最低）**，
  只给池化平均值会掩盖低响应者。
- 自采数据上的验证：`block` 折（每折留一块），并明确声明校准试次数；
  若要评估“公开数据预训练 + 自采微调”，则训练集只用公开被试、测试集只用自采被试（`subject` 语义）。

---

## 4. 小样本自采数据接入（项目导入契约 v1）

### 4.1 链路与职责边界

```
PsychoPy（刺激 + trigger 日志）              BHB-EEGsuite（raw_float32.bin + meta.json）
                 └──────────────────┬──────────────────┘
                     scripts/import_bhb_offline.py
              （ADC 计数→µV、上升沿 × 日志对齐、码表校验、对齐审计）
                                    ▼
         <subject>/<session>/{eeg.npy, meta.json, events.csv}   ← 项目导入契约 v1
                                    ▼
                      ssvep.data.bhb 适配器 → 预处理 → 解码/评估
```

- 采集端只保证连续记录 + 二值 TRIG（`offlinedata/`），TRIG **不含事件码**（见
  [tools/bhb-eegsuite/README.md](../../tools/bhb-eegsuite/README.md) 第 5 节）；
- “秒 → 样点”的换算只允许出现在导入脚本里，并由脚本写出对齐审计；
- 适配器只接受整数样点、不再做时间换算——任何对齐误差都在导入阶段暴露，而不是变成“准确率莫名下降”。

### 4.2 采集端真实导出长什么样

```
offlinedata/YYYYMMDD/<session>/
├── raw_float32.bin   无文件头 little-endian float32，(n_samples, n_channels)
│                     前 n_channels-1 列是 EEG（ADC 计数），最后一列是 TRIG（0/1 电平）
├── meta.json         采样率（sampling_rate_hz/srate）、通道名（channel_names/n_channels）、
│                     换算系数（units_per_count，或回退 count_divisor）、n_samples 等
└── eeg.csv / eeg.edf 可选；导入脚本不读（raw 才是全精度源）
```

换算约定：`µV = 计数 × units_per_count`；只有 `count_divisor` 时 `µV = 计数 / count_divisor`
（两者互为倒数）。两个键同时存在但相对差 > 0.1% 时导入直接报错——幅值口径错了比报错更难查。

`meta.json` **没有事件码与 onset**：事件类别只能靠 PsychoPy 日志的时间与采集端上升沿配对还原。

### 4.3 转换命令与协议文件

```bash
cd workplace
python scripts/import_bhb_offline.py \
    --source ../tools/bhb-eegsuite/offlinedata/20261224/ses-01 \
    --psychopy-log ../psychopy_logs/ses-01_events.csv \
    --protocol protocol.json \
    --subject sub-01 --out data/raw/selfcollected
```

协议文件（JSON/YAML）是类别口径的唯一来源，应与数据一起归档：

```json
{"freqs": [8.0, 10.0, 12.0, 15.0],
 "phases": [0.0, 1.5708, 3.1416, 4.7124],
 "event_codes": {"10": 0, "20": 1, "30": 2, "40": 3},
 "trial_seconds": 2.0, "reference": "Pz", "device": "BHB-EEGsuite"}
```

关键参数：

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--onset-field` / `--code-field` | `onset` / `code` | PsychoPy 日志字段名（可配置） |
| `--time-unit` | `s` | 日志时间单位：`s` 或 `ms` |
| `--tolerance-ms` | `50` | 配对容差；超过容差的配对计入丢弃 |
| `--max-drop-ratio` | `0.05` | 丢弃比例上限（日志、电平分别计算），超限即失败 |
| `--source-session` | 无 | `--source` 指到 `offlinedata/YYYYMMDD/` 时指定会话子目录 |
| `--n-channels` | 无 | `meta.json` 缺通道数时显式指定（含 TRIG） |

日志里只保留同时有 onset 与事件码的行，其它行（空字段）自动跳过；日志时间必须严格递增。

### 4.4 对齐算法与审计（`alignment_audit.json`）

1. TRIG 上升沿 = `prev<=0 & cur>0` 的样点；记录起始即为高电平会在样点 0 记一次并写入告警；
2. 日志时间以整数秒为原点（`psychopy.time_origin`），换算成相对样点，避免大数相减丢精度；
3. 全局偏移 = `(边沿 − 日志样点)` 按容差分箱取票数最多的箱，再用箱内中位数细化；
4. 容差内按最小残差一对一配对；输出 `onset_sample` 一律取 **EEG 上升沿样点**（整数），不用日志换算值；
5. 未配对的电平沿、未配对的日志事件都记入审计并丢弃；丢弃比例超过 `--max-drop-ratio` 时
   直接失败、不产出契约目录（避免半成品数据流入训练）。

审计字段（与数据同目录，随数据归档）：

| 字段 | 含义 |
| --- | --- |
| `alignment.offset_samples` / `offset_seconds` | `time_origin` 对应的 EEG 样点/秒，即两套时间轴的整体偏移 |
| `alignment.residual_samples` / `residual_ms` | 配对残差的中位 / P90 / 最大 |
| `alignment.n_matched` | 成功配对的试次数 |
| `alignment.n_dropped_edges` / `n_dropped_log_events` | 丢弃的电平沿 / 日志事件数 |
| `alignment.offset_votes` | 全局偏移的票数；票数过低会告警（偏移缺少交叉验证） |
| `dropped.edges` / `dropped.log_events` | 丢弃明细（样点 / 日志行号 / 最近残差，最多 50 条） |
| `units.source` | 换算系数来自 `units_per_count` 还是 `count_divisor` |
| `psychopy.code_counts` | 各事件码实际出现次数，用于核对协议覆盖是否完整 |

**能力边界**：若两份日志的事件间隔完全相同，任何常量偏移都能“对上”，残差会接近 0，
仅靠时间无法发现张冠李戴。因此协议文件与日志必须来自同一场次，审计必须随数据归档并人工核对码表计数。

### 4.5 项目导入契约 v1（适配器消费的格式）

目录与字段固定如下，适配器实现见 `src/ssvep/data/bhb.py`：

```
data/raw/selfcollected/<subject>/<session>/
├── eeg.npy      float32/64, (n_channels, n_samples)，单位 µV
├── meta.json    {srate, ch_names[], unit:"uV", reference,
│                 freqs[]（类别顺序即 label）, phases[]（可选）,
│                 event_codes{"PsychoPy 码": 类别下标},
│                 trial_seconds, session, device}
├── events.csv   onset_sample,label[,trigger_code]
└── alignment_audit.json   导入审计（可选，适配器不读）
```

**为什么 `onset_sample` 必须是整数样点而不是秒**：秒→样点的换算一旦与记录起点或采样率有偏差，
整段 trigger 就会系统性错位，在 SSVEP 里表现为“准确率莫名下降”而不是显式报错。
适配器因此只接受整数样点，并在 `strict=true`（默认）下强制校验：

- `onset_sample` 严格递增、落在 `[0, n_samples)`；
- 若提供 `trigger_code`，按 `event_codes` 反查的类别必须与 `label` 完全一致，否则报错；
- `unit` 必须是 µV（避免 V/µV 混用导致归一化前的幅值口径错乱）；
- `ch_names` 数量必须与 `eeg.npy` 通道数一致。

任何一条不满足都**直接抛错并指出第几个事件**，不进入评估。这是“trigger 错位”这一历史高风险项的第一道闸门。

### 4.6 用法

```bash
python -m ssvep data check --config configs/datasets/selfcollected.yaml
python -m ssvep evaluate  --config configs/datasets/selfcollected.yaml --model fbcca --split block --folds 2
python -m ssvep evaluate  --config configs/datasets/selfcollected.yaml --model trca \
    --split block --folds 2 --set model.params.reg=0.1
```

`configs/datasets/selfcollected.yaml` 已预置小样本友好的默认值：1.5 s 解码窗口、2 折留块、
`calibration.n_per_class=4`。

### 4.7 正则化约定

| 场景 | 约定 | 落点 |
| --- | --- | --- |
| CCA / FBCCA | 相关矩阵做相对迹正则 `reg`（默认 1e-6）；FBCCA 的多子带加权本身就是隐式正则，小样本优先用它 | `model.params.reg`、`n_bands` |
| TRCA | 类协方差收缩 `cov ← (1-reg)·cov + reg·trace(cov)/n_ch·I`；每类试次 < 10 时建议 `reg=0.05–0.1`，`reg=0` 保持公开大数据上的原行为 | `model.params.reg`（`models/trca.py`） |
| 深度学习 | 每类试次 < 30 时不建议从头训 EEGNet；若必须用，先公开数据预训练再冻结底层微调，并显著提高 `weight_decay`/`dropout` | `configs/models/eegnet.yaml` |
| 通用 | 不为小样本新增“自适应”隐含参数；所有正则强度必须写进配置并随结果落盘 | `configs/` |

### 4.8 评估约定

1. 小样本指标必须**按 block 折报告并给出每折数值**，不报单次划分的点估计；
   每折的 `n_train`/`n_train_used`/`n_test` 已写进 `metrics.json`。
2. 校准试次与测试试次**必须来自不同 block**，且报告中显式写出 `calibration.n_per_class`。
3. 需要训练的模型（TRCA/EEGNet）在 `calibration` 生效时只用每类 n 个试次拟合；
   `n_train_used` 字段可直接核对实际使用了多少试次。
4. 自采数据不得与公开数据混在同一折的两侧：跨数据集评估时，训练集与测试集必须是
   被试级不相交（公开被试 vs 自采被试），`subject` 策略天然满足。
5. 报告里区分“窗口准确率”与“指令准确率”（后者在 `realtime` 链路里统计，含防抖），不要混用。

---

## 5. 真实数据上的基线（2 s 窗口，9 枕区导联，35 被试）

运行方式：

```bash
# 40 类，被试内按 block 留出
python -m ssvep evaluate --config configs/datasets/benchmark_ssvep.yaml --model cca   --split block --folds 6
python -m ssvep evaluate --config configs/datasets/benchmark_ssvep.yaml --model fbcca --split block --folds 6
# 40 类，留一被试
python -m ssvep evaluate --config configs/datasets/benchmark_ssvep.yaml --model cca   --split loso
# 4 类子集（对接小车演示），被试内按 block 留出
python -m ssvep evaluate --config configs/datasets/benchmark_ssvep.yaml --model cca --split block --folds 6 \
    --set "dataset.params.freqs=[8,10,12,15]"
```

实测（本机 5 核 / 9 GB，`trial_seconds=2.0` 计算 ITR）：

| 模型 | 切分 | 折数 | 试次 | 类别 | 准确率 | ITR (bits/min) | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CCA | block | 6 | 8400 | 40 | 0.794 | 104.99 | 免训练基线 |
| CCA | loso | 35 | 8400 | 40 | 0.794 | 104.99 | 免训练模型对切分不敏感，与 block 完全一致 |
| FBCCA | block | 6 | 8400 | 40 | 0.900 | 129.61 | 多子带加权，当前最强免训练基线 |
| TRCA（池化训练） | block | 6 | 8400 | 40 | 0.550 | 58.44 | 见下方说明，**不可与文献单被试结果对比** |
| TRCA（池化训练） | subject | 5 | 8400 | 40 | 0.534 | 55.84 | 同上 |
| CCA | block | 6 | 840 | 4 | 0.939 | 47.20 | 4 类（8/10/12/15 Hz）子集 |

单折数值、混淆矩阵、逐试次真值/预测见各自 `outputs/runs/<时间戳>_<模型>/metrics.json`：
block 折的准确率在 CCA 上是 0.779–0.812，FBCCA 上是 0.886–0.906，没有“某一折异常高”的迹象。

**LOSO 暴露的被试间差异（重要）**：CCA 的 35 折等价于 35 名被试各自的准确率，
分布为 均值 0.794 / 中位数 0.875 / 标准差 0.207，最低 S16 = 0.300，最高 S32 = 0.996；
其中 8 人低于 0.60，15 人高于 0.90。也就是说“池化均值 0.794”掩盖了真实的两极分化，
正是 SSVEP 里典型的低响应者（poor performer）现象。对外报告与小车演示选人时应给出
**被试级分布**，而不是只给一个总平均。

**关于 TRCA 的数字**：本版评估器把所有被试的试次合并后统一训练，而 TRCA 的空间滤波器与模板
本质上是**被试相关**的，跨被试池化会把不同头模型的空间模式平均掉，因此 0.55 反映的是
“池化训练”的代价，而不是 TRCA 的真实能力。正确的做法是按被试单独训练（`epochs.meta["subject"]`
已就绪，按被试分组调用 `cross_validate` 即可），这是 P2 的明确落点，归模型与训练同学。
CCA/FBCCA 不含被试相关参数，因此上表它们的数字在任何切分下都成立，可直接作为当前基线结论。

**关于切分**：CCA 的 block 与 LOSO 结果完全相同，正好说明“划分只对需要训练的模型有影响”；
因此对外报告模型性能时，必须同时写明切分方式，否则数字没有可比性。

---

## 6. 交付清单

| 内容 | 位置 |
| --- | --- |
| 下载与校验脚本 | `scripts/download_benchmark.py` |
| 采集工具说明（端口、导出结构、升级注意） | `../tools/bhb-eegsuite/README.md` |
| 校验清单（size + SHA-256） | `configs/datasets/benchmark_ssvep_manifest.json` |
| 数据集配置片段 | `configs/datasets/benchmark_ssvep.yaml`、`configs/datasets/selfcollected.yaml` |
| Benchmark 适配器 | `src/ssvep/data/benchmark.py` |
| 自采导入脚本（offlinedata → 契约 v1 + 对齐审计） | `scripts/import_bhb_offline.py` |
| 自采适配器（项目导入契约 v1） | `src/ssvep/data/bhb.py` |
| 多被试加载与注册表 | `src/ssvep/data/__init__.py` |
| 划分与防泄漏 | `src/ssvep/evaluation/split.py` |
| 数据校验命令 | `python -m ssvep data check` |
| 下载校验日志 | `outputs/data_checks/<时间戳>_download_benchmark.json` |
| 数据校验日志 | `outputs/data_checks/<时间戳>_data_check/report.json` |
| 导入对齐审计 | `data/raw/selfcollected/<subject>/<session>/alignment_audit.json` |
| 测试 | `tests/test_benchmark_adapter.py`、`tests/test_bhb_adapter.py`、`tests/test_import_bhb_offline.py`、`tests/test_split.py`、`tests/test_data_layer.py` |

---

## 7. 已知边界

1. 发布版无独立 trigger 通道，事件由分段结构推导；因此“事件对齐”的校验强度取决于
   官方分段是否与本适配器假设一致（脚本已用 6.000 s 等间隔、每类 6 试次、240 试次三项交叉验证）。
2. 当前评估器把多被试合并后统一评估（`block` 策略下训练集含其他被试的试次）。
   TRCA/EEGNet 的标准做法是**按被试单独训练**，这属于模型层的下一阶段工作；
   在合并评估下 TRCA 的数字应视为“池化训练”结果，不宜直接与文献的单被试结果对比。
3. BETA 等更大数据集尚未接入，但适配器接口（`iter_records` + 参数化 root/通道/类别）已可复用。
4. 自采真实导出已由 `scripts/import_bhb_offline.py` 接入，但 `meta.json` 的字段目前按
   `srate/sampling_rate_hz`、`channel_names/ch_names/n_channels`、`units_per_count/count_divisor` 做了兼容解析；
   若采集端改字段名，导入会显式报错而不是静默取默认值，需要同步更新脚本与本节。
5. 对齐只依赖“时间 + 顺序 + 码表”，事件间隔完全相同的两份日志无法区分（见 4.4 能力边界）；
   因此审计必须随数据归档，不能只看残差接近 0 就认为对齐正确。

