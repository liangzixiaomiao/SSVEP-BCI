"""新增数据集适配器模板（复制本文件起步）。

已有实现可直接参考：
- `data/benchmark.py`：公开 Benchmark（.mat，多被试，逐被试产出）；
- `data/bhb.py`：自采数据导出契约 v1（npy + json + csv，带 trigger 严格校验）。

接入步骤：
1. 复制本文件为 `data/<dataset_name>.py`，实现 `load()`；
   多被试数据集再实现 `iter_records()`（注册表会自动优先使用，便于流式处理）；
2. 在 `data/__init__.py` 的 `ADAPTERS` 中注册；
3. 在 configs/datasets/ 下补充片段（建议 `include: ../default.yaml`），切换 `dataset.name`。

`load()` 的唯一职责：把原始文件（.mat/.edf/.bdf/.fif/自定义）读成 `RawRecording`。
不要在适配器里做滤波或分段——那属于 preprocess 层。
逐事件信息（block 编号、原始 trigger 码）放 `RawRecording.trial_meta`，不要塞进 `meta` 的标量里。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from .base import RawRecording, StimulusSet


class TemplateAdapter:
    name = "template"

    def load(self, root: str | Path | None = None, **params: Any) -> RawRecording:
        raise NotImplementedError(
            "尚未确定数据来源。请实现本适配器，或在 configs/default.yaml 中保持 dataset.name=synthetic。"
        )

        # 参考实现骨架：
        # raw = load_your_format(Path(root) / params["filename"])
        # events = detect_event_onsets(raw)            # -> 样点下标
        # labels = map_event_codes_to_class(raw)       # -> 0..n_classes-1
        # return RawRecording(
        #     data=raw.data,                            # (n_channels, n_samples), µV
        #     srate=raw.srate,
        #     ch_names=raw.ch_names,
        #     events=np.asarray(events),
        #     labels=np.asarray(labels),
        #     stimuli=StimulusSet(freqs=[8, 10, 12, 15], phases=np.zeros(4), labels=["8Hz", ...]),
        #     meta={"subject": params.get("subject"), "session": params.get("session")},
        # )
