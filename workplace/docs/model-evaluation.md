# 模型与训练：入口、评估口径与 CCA/FBCCA 对比

版本：v0.1（P2 模型层，离线阶段）
适用对象：模型与训练、测试与验收、实时系统（消费模型产物的同学）

本阶段只做离线：数据 → 预处理 → 划分 → 模型 → 指标。**不接真实小车**，深度学习只保留
可运行入口与最小训练配方，不做大规模调参。数据层沿用 [data-layer.md](data-layer.md)。
文中命令均在 `workplace/` 下执行。

---

## 1. 模型清单与入口

| 模型 | 实现 | 需要训练 | 说明 |
| --- | --- | --- | --- |
| CCA | `models/cca.py` | 否 | 正弦参考信号典型相关，免训练基线 |
| FBCCA | `models/cca.py` | 否 | 多子带加权 CCA，当前最强免训练基线 |
| TRCA | `models/trca.py` | 是 | 每类一个空间滤波器 + 平均模板（最小实现，非 ensemble） |
| EEGNet | `models/deep/eegnet.py` | 是 | 轻量卷积网络，可选依赖 `torch` |

四条命令覆盖全部用法：

```bash
# 单模型评估（含混淆矩阵、每类准确率、逐折/逐被试统计）
python -m ssvep evaluate --config configs/datasets/benchmark_ssvep.yaml --model cca --split block --folds 6

# 多模型对比：同一份试次、同一套折、同一 ITR 口径（深度模型需 --deep）
python -m ssvep compare --config configs/datasets/benchmark_ssvep.yaml \
    --models cca,fbcca,trca --split block --folds 6 --tag bench40_block6
python -m ssvep compare --config configs/datasets/benchmark_ssvep.yaml \
    --models cca,fbcca,trca,eegnet --deep --split block --folds 6 --tag bench40_block6

# 训练口径对照：合并训练（跨被试数据多，但参数跨被试共享）
python -m ssvep compare --config configs/datasets/benchmark_ssvep.yaml \
    --models cca,fbcca,eegnet --deep --split block --folds 6 --scope pooled --tag bench40_pooled

# 训练并保存产物（默认只用某一折的训练集，避免污染评估）
python -m ssvep train --config configs/datasets/benchmark_ssvep.yaml --model eegnet --deep --fold 0
```

### 1.1 深度学习开关（默认关闭）

深度学习模型独立于 `model.name` 由 `models.deep` 段控制，默认关闭：

```yaml
models:
  deep:
    enabled: false      # 默认关闭
    weights: null       # 可选：realtime 推理权重，等价于 --weights <文件>
```

- `--deep`（或 `--set models.deep.enabled=true`）只把开关打开，**不改** `model.params`
  里的 dropout / weight_decay / epochs / patience 等训练配方；
- 三条路径的实际表现（`evaluate` / `compare` / `realtime` / `train` 一致）：

| 场景 | 提示 | 退出码 |
| --- | --- | --- |
| 关闭时选 eegnet | `deep 已关闭，用 --deep 或改配置（models.deep.enabled=true）` | 2 |
| 打开但没装 torch | `deep 已开启，但未安装 torch：请执行 pip install -e '.[deep]'` | 2 |
| 打开且装了 torch | `evaluate`/`compare` 正常；`realtime` 需 `--weights` | 0 |
| realtime 选 eegnet 但无权重 | 提示 `--weights <文件>` 或 `models.deep.weights` | 2 |

上述错误都只打印一行提示、不抛堆栈。未安装 torch 的 CI 跑全量测试时，
深度模型相关用例自动跳过或走替身解码器，默认行为（CCA/FBCCA/TRCA）不变。
`compare` 的默认模型清单是 `cca,fbcca,trca`，要对比深度模型必须显式写进 `--models` 并加 `--deep`。

对比结果落在 `outputs/comparisons/<时间戳>_<tag>/`：`comparison.md`、`comparison.json`、
每个模型单独的 `<model>_metrics.json`（含混淆矩阵与逐试次真值/预测）、`config.yaml` 快照。

模型产物由 `decoder.save()` 写出：EEGNet 为 `.pt`（权重 + 通道标准化统计量 + 类别映射 + 超参），
TRCA 为 `.npz`（空间滤波器 + 模板）。`train` 会同时写出同名 `.json` 模型卡，明确标注
“指标必须取 evaluate/compare 的折外结果，不能用该产物自评”。

---

## 2. 划分与防泄漏（沿用现有机制）

### 2.1 三种切分

| 策略 | 分组键 | 含义 | 命令 |
| --- | --- | --- | --- |
| `block`（默认） | block 编号 | 一折同时留出所有被试的第 k 块；训练集包含每个被试的其他块 | `--split block --folds 6` |
| `subject` | 被试 | 测试被试的所有试次不参与训练 | `--split subject --folds 5` |
| `loso` | 被试 | 留一被试（subject 的极端形式） | `--split loso` |

### 2.2 训练口径（本阶段新增）

`evaluation.training_scope` 决定**需要 fit 的模型**怎么训练，不改变划分本身：

- `per_subject`（默认）：折内为每个被试单独 `fit` 一个模型，只用该被试在本折的训练块。
  符合 SSVEP 空间模式被试相关的物理事实，也是文献里单被试结果的对比口径；
- `pooled`：折内把所有训练试次合并训练一个模型。`subject`/`loso` 切分下测试被试在训练集
  完全缺席，只能走这条路径（评估器会自动退化并如实记录 `training_scope=pooled`）。

CCA/FBCCA 是免训练基线，两种口径结果完全一致（见 4.2 节，两者数字逐位相同），
这也反过来验证了“划分只对需要训练的模型起作用”。

### 2.3 防泄漏硬约束

| 风险 | 机制 | 落点 |
| --- | --- | --- |
| 相邻试次一半训练一半测试 | block 整块留出，不做随机试次划分 | `split.block_folds` |
| 训练/测试共享 block 或被试 | `make_folds` 逐折检查分组交集，冲突直接抛 `LeakageError` | `split.make_folds` |
| 校准试次污染测试 | 小样本校准集只从**本折训练集**按类分层抽 | `split.calibration_indices` |
| 标准化统计量泄漏 | EEGNet 的通道均值/标准差只在 `fit()` 内用训练试次估计 | `deep/eegnet.py` |
| 预处理引入全量统计量 | 去趋势与 z-score 均逐试次进行，滤波器零相位逐记录 | `preprocess/pipeline.py` |
| 用测试折调超参 | 超参在配置中固定；EEGNet 早停只用训练折内部再切的验证集 | `configs/models/eegnet.yaml` |

评估器新增两个字段便于验收：`folds[i].training_scope` / `n_models`（每折训练了几个模型）
与 `folds[i].n_train_used`（实际参与 fit 的试次数，校准生效时会小于 `n_train`）。

---

## 3. 指标定义

| 指标 | 定义 | 用途 |
| --- | --- | --- |
| 准确率（池化） | 所有折的测试试次合并后 `mean(y_true == y_pred)` | 与文献/基线对齐的主指标 |
| 折均值 ± 标准差 | 每折准确率的均值与总体标准差 | 看折间稳定性，避免单次划分的点估计 |
| 被试均值 ± 标准差、最低/最高 | 逐被试准确率的分布统计 | 暴露低响应者（poor performer） |
| 每类准确率 / 混淆矩阵 | `n_classes × n_classes` 计数与对角占比 | 定位具体混淆的类别 |
| ITR (bits/min) | Wolpaw 公式，见下 | 与“选择耗时”绑定的吞吐指标 |

```
bits/selection = log2(N) + P·log2(P) + (1-P)·log2((1-P)/(N-1))
ITR = bits/selection × 60 / T
```

`N` 为类别数，`P` 为准确率，`T` 为**单次选择耗时**（`evaluation.trial_seconds`，本阶段固定 2.0 s）。
ITR 对 `T` 极敏感，因此所有模型必须用同一个 `T` 计算；`metrics.json` 里同时写入
`itr_trial_seconds`，防止跨报告比较时口径漂移。P ≤ 1/N 时 ITR 记为 0。

---

## 4. 实测结果

条件：Benchmark SSVEP（Wang et al. 2017），**S01–S06 共 6 名被试**，40 类（8.0–15.8 Hz），
occipital9 导联，2 s 解码窗口（0.14–2.14 s），250 Hz，block 6 折，`seed=42`，
ITR 假设耗时 2.0 s。共 1440 试次（6 × 240）。

### 4.1 主表（`per_subject`，40 类）

| 模型 | 需训练 | 准确率(池化) | 折均值±标准差 | 被试均值±标准差 | 被试最低 | ITR (bits/min) |
| --- | --- | --- | --- | --- | --- | --- |
| CCA | 否 | 0.8938 | 0.8938 ± 0.0223 | 0.8937 ± 0.0946 | 0.7208 | 128.16 |
| FBCCA | 否 | **0.9736** | 0.9736 ± 0.0101 | 0.9736 ± 0.0266 | 0.9167 | **150.20** |
| TRCA | 是 | 0.4743 | 0.4743 ± 0.0277 | 0.4743 ± 0.2222 | 0.1375 | 46.36 |
| EEGNet | 是 | 0.1569 | 0.1569 ± 0.0423 | 0.1570 ± 0.0805 | 0.0417 | 7.17 |

逐被试准确率（同一批折）：

| 被试 | CCA | FBCCA | TRCA | EEGNet |
| --- | --- | --- | --- | --- |
| S01 | 0.7208 | 0.9167 | 0.2292 | 0.0833 |
| S02 | 0.8542 | 0.9750 | 0.1375 | 0.0417 |
| S03 | 0.9625 | 0.9917 | 0.7417 | 0.2875 |
| S04 | 0.9750 | 0.9875 | 0.6833 | 0.2125 |
| S05 | 0.9917 | 0.9958 | 0.4958 | 0.1625 |
| S06 | 0.8583 | 0.9750 | 0.5583 | 0.1542 |

### 4.2 训练口径对照（40 类）

同一份折、同一窗口，只改 `training_scope`：

| 模型 | 口径 | 每折模型数 | 每模型训练试次 | 准确率(池化) | 折均值±标准差 | ITR |
| --- | --- | --- | --- | --- | --- | --- |
| CCA | 免训练 | 0 | 0 | 0.8938 | 0.8938 ± 0.0223 | 128.16 |
| FBCCA | 免训练 | 0 | 0 | 0.9736 | 0.9736 ± 0.0101 | 150.20 |
| EEGNet | `per_subject` | 6 | 200 | 0.1569 | 0.1569 ± 0.0423 | 7.17 |
| EEGNet | `pooled` | 1 | 1200 | 0.4542 | 0.4542 ± 0.0261 | 43.29 |
| TRCA | `per_subject` | 6 | 200 | 0.4743 | 0.4743 ± 0.0277 | 46.36 |

EEGNet 从 `per_subject` 切到 `pooled` 提升约 2.9 倍（0.157 → 0.454），说明它在本数据规模下
**瓶颈是数据量**，不是代码路径；而 CCA/FBCCA 两种口径完全一致，符合“免训练模型对划分不敏感”的预期。
注意 `pooled` 的 EEGNet 参数跨被试共享，不能当作单被试部署模型使用。

### 4.3 4 类子集（对接小车演示的类别规模）

`--set "dataset.params.freqs=[8,10,12,15]"`，6 被试 × 6 block × 4 类 = 144 试次，block 6 折：

| 模型 | 准确率(池化) | 折均值±标准差 | ITR (bits/min) |
| --- | --- | --- | --- |
| CCA | 0.9861 | 0.9861 ± 0.0196 | 56.17 |
| FBCCA | **1.0000** | 1.0000 ± 0.0000 | **60.00** |
| TRCA | 0.7708 | 0.7708 ± 0.0712 | 25.81 |
| EEGNet | 0.3958 | 0.3958 ± 0.0789 | 2.22 |

类别数降到 4 后 CCA/FBCCA 接近饱和，EEGNet 仍明显落后；说明“类别少”并不能替代“训练数据多”。

### 4.4 合成数据管道校验

`python -m ssvep compare --models cca,fbcca,eegnet --split block --folds 4`（内置合成数据，
4 类 / 160 试次 / SNR −18 dB）：

| 模型 | 准确率(池化) | 折均值±标准差 | ITR |
| --- | --- | --- | --- |
| CCA | 0.9563 | 0.9563 ± 0.0370 | 50.14 |
| FBCCA | 0.9313 | 0.9313 ± 0.0207 | 45.89 |
| EEGNet | 0.4250 | 0.4250 ± 0.1794 | 3.15 |

合成数据上 CCA 接近上限、EEGNet 仍只有 0.425，排除了“真实数据标签错位”这一类解释：
差距来自模型与训练规模，而不是数据接入。

### 4.5 结论

1. **当前基线是 FBCCA（40 类 0.974 / 150.20 bits/min），CCA 次之（0.894 / 128.16）**。
   两者免训练、对切分不敏感，可以直接作为实时链路的默认解码器。
2. **EEGNet 在本阶段不具竞争力**：40 类按被试训练 0.157（随机水平 0.025），合并训练 0.454，
   均低于 CCA/FBCCA；4 类子集也只有 0.396。这是“小数据 + 从头训练”的预期结果，
   不是训练入口不可用（`tests/test_model_io.py` 已覆盖 fit/save/load 一致性，
   同配置连续两次运行的逐折准确率逐位相同）。
3. **TRCA 明显弱于文献印象（0.474）**：本实现是单空间滤波器 + 单模板的最小版，
   且每类仅 5 个训练试次；提升方向是 ensemble TRCA（多滤波器集成）与更多校准试次，
   已列入下一步，当前数字只用于内部对照。
4. **划分口径必须随数字一起报告**：同一切分下 CCA 与被试无关，TRCA/EEGNet 则强烈依赖
   `per_subject`/`pooled`，只写“准确率 0.89”没有可比性。

---

## 5. 小样本自采场景的约定

适用于 `configs/datasets/selfcollected.yaml`（项目导入契约 v1），
每被试通常只有几十个试次、1.5 s 短窗口。

### 5.1 正则化

| 模型 | 约定 | 落点 |
| --- | --- | --- |
| CCA / FBCCA | 相关矩阵相对迹正则 `reg=1e-6`；优先用 FBCCA 的子带集成（隐式正则），不要加自适应参数 | `model.params.reg`、`n_bands` |
| TRCA | 类协方差收缩 `cov ← (1-reg)·cov + reg·trace(cov)/n_ch·I`；每类 < 10 试次时取 `reg=0.05–0.1` | `model.params.reg` |
| EEGNet | 每类 < 30 试次**不建议从头训练**；必须用时提高 `dropout`（0.5）、`weight_decay`（5e-3）、`min_epochs` 与 `patience`，优先“公开数据预训练 + 冻结底层微调” | `--set model.params.*` |
| 通用 | 所有正则强度写进配置并随结果落盘，不引入代码内隐含自适应 | `configs/`、`config.yaml` 快照 |

实测示例（40 类，TRCA 每类只给 4 个校准试次、`reg=0.05`）：

```bash
python -m ssvep compare --config configs/datasets/benchmark_ssvep.yaml --models trca \
    --split block --folds 6 --set evaluation.calibration.n_per_class=4 \
    --set model.params.reg=0.05 --tag bench40_trca_calib4
```

结果：准确率 0.4201（折均值 0.4201 ± 0.0328），实际每折只用 960 个训练试次（对比全量 1200
时为 0.4743）。收缩 + 校准抽样都生效，`metrics.json` 的 `calibration` 与 `n_train_used`
可直接核对。

### 5.2 评估约定

1. 小样本必须**按 block 折报告每折数值**（`metrics.json` 的 `folds`），不给单次划分的点估计。
2. 校准试次只能来自训练折，报告中显式写出 `calibration.n_per_class` 与 `seed`；
   当前约定每类 4 个、`seed=42`。
3. 自采数据不得与公开数据混在同一折的两侧；跨数据集评估只允许 `subject` 语义
   （公开被试训练 / 自采被试测试）且两边被试级不相交。
4. 报告要区分“窗口准确率”与“指令准确率（含防抖）”，后者由 `realtime` 链路统计，
   不要与离线窗口准确率混用。
5. 固定随机种子、保存配置快照，两次运行的 `comparison.json` 应逐位一致（EEGNet 通过
   `seed` 或全局 `set_seed` 固定初始化与批顺序）。

---

## 6. 复现与验收

```bash
# 环境
pip install -e ".[dev,deep,data]"          # deep=torch，data=py7zr（解压 Benchmark）
python scripts/download_benchmark.py --subjects 1-6

# 数据校验（事件对齐/类别平衡/可解码性）
python -m ssvep data check --config configs/datasets/benchmark_ssvep.yaml

# 主对比（表 4.1）
python -m ssvep compare --config configs/datasets/benchmark_ssvep.yaml \
    --models cca,fbcca,trca,eegnet --deep --split block --folds 6 --tag bench40_block6

# 训练口径对照（表 4.2）
python -m ssvep compare --config configs/datasets/benchmark_ssvep.yaml \
    --models cca,fbcca,eegnet --deep --split block --folds 6 --scope pooled --tag bench40_pooled

# 4 类子集（表 4.3）
python -m ssvep compare --config configs/datasets/benchmark_ssvep.yaml \
    --models cca,fbcca,trca,eegnet --deep --split block --folds 6 \
    --set "dataset.params.freqs=[8,10,12,15]" --tag bench4_block6

# 合成数据校验（表 4.4）
python -m ssvep compare --models cca,fbcca,eegnet --deep --split block --folds 4 --tag synthetic4_sanity

# 训练产物
python -m ssvep train --config configs/datasets/benchmark_ssvep.yaml --model eegnet --deep --fold 0

# 回归测试（全量 214 项，含训练口径防泄漏、对比表、模型 save/load、深度学习开关）
python -m pytest -q
```

验收口径：`pytest` 全绿；`outputs/comparisons/*/comparison.json` 中每个模型的
`folds[i].training_scope` 与预期一致；EEGNet 拟合只出现在训练折（`n_train_used` 可核对）；
`comparison.md` 的表格与本文数字一致（同一配置下可逐位复现）。

---

## 7. 已知边界与下一步

1. **只用了 6 名被试**（S01–S06），不代表 35 人全量结论；全量下载 3.7 GB，
   命令不变（`--subjects all`）。本阶段聚焦入口与口径，未跑满 35 折 LOSO。
2. **EEGNet 未做超参搜索与预训练**：当前是“能跑通、能保存、能被折外评估”的最小配方。
   下一步优先级：公开多被试预训练 + 单被试微调、频域前端（FFT/filter bank）、更长训练与
   学习率调度；在此之前不把 EEGNet 用于实时链路。
3. **TRCA 是最小实现**（单滤波器 + 单模板），下一步做 ensemble TRCA 并补足校准试次。
4. **ITR 未计入在线开销**：`T=2.0 s` 只含刺激/解码窗口，不含滑动步长、防抖等待与指令下发；
   实时链路应另行统计端到端指令速率（`realtime` 的 `summary.json`）。
5. 模型产物目前只覆盖 EEGNet/TRCA；FBCCA 无需权重，但若后续加入按被试拟合的参数，
   同样必须遵守“只在训练折 fit + 保存标准化统计量”的约定。
