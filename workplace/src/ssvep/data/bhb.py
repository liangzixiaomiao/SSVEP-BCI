"""自采数据适配器：项目导入契约 v1（小样本接入）。

链路定位：PsychoPy（刺激 + trigger）→ BHB-EEGsuite（采集/导出）→
`scripts/import_bhb_offline.py`（真实 offlinedata 转换 + 对齐审计）→ 本适配器 → 预处理。
自采数据量小（每类几十试次）、被试少，因此适配器只负责**读文件与对齐 trigger**，
划分、正则化与评估约定由 `evaluation/` 与配置负责（见 docs/data-layer.md 第 4 节）。

项目导入契约 v1（由导入脚本生成，目录层级固定）
----------------------------------------------
```
<root>/<subject>/<session>/
    eeg.npy          float32/64, 形状 (n_channels, n_samples)，单位 µV（必须与 meta 的 unit 一致）
    meta.json        {"srate": 250.0,
                      "ch_names": ["O1", "Oz", ...],
                      "unit": "uV",
                      "reference": "vertex",
                      "freqs": [8.0, 10.0, 12.0, 15.0],      # 类别顺序，下标即 label
                      "phases": [0, 1.57, 3.14, 4.71],       # 可选，缺省为 0
                      "event_codes": {"10": 0, "20": 1},     # PsychoPy trigger 码 -> 类别下标
                      "trial_seconds": 2.0,
                      "session": "ses-01",
                      "device": "BHB-EEGsuite",
                      "notes": "..."}
    events.csv      表头 onset_sample,label[,trigger_code]
                    onset_sample 必须是**整数样点下标**（不是秒），指向刺激起始；
                    若给了 trigger_code，则按 event_codes 校验与 label 一致，不一致直接报错。
    alignment_audit.json  （可选）导入时的整体偏移/丢弃数/残差审计，适配器不读
```

采集端原生导出（`offlinedata/YYYYMMDD/<session>/raw_float32.bin` + `meta.json`，TRIG 只有二值电平）
**不是**本契约，必须先经 `scripts/import_bhb_offline.py` 转换；该脚本负责 ADC 计数 → µV、
上升沿 + PsychoPy 日志对齐、码表校验，并写出对齐审计。

为什么强制样点下标而不是秒
--------------------------
秒 → 样点的换算一旦与记录起点或采样率有偏差，就会造成整段 trigger 错位，
且在 SSVEP 里表现为“准确率莫名下降”而非显式报错。本适配器只接受整数样点下标，
并在 `strict=True` 时校验：单调递增、落在记录范围内、可由 event_codes 反查 label。
真实导出（TRIG 二值电平）到样点下标的换算集中在 `scripts/import_bhb_offline.py`，
并输出整体偏移/丢弃数/残差审计，本适配器只消费其结果、不重复推算。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from .base import RawRecording, StimulusSet

DEFAULTS: dict[str, Any] = {
    "subjects": None,   # None = 自动发现
    "sessions": None,   # None = 自动发现
    "channels": None,   # None = 全部；或通道名列表
    "freqs": None,      # None = 全部类别；或频率子集
    "strict": True,     # 严格校验 trigger 表与事件顺序
}


class BHBAdapter:
    """读取“项目导入契约 v1”目录（真实 offlinedata 请先用 scripts/import_bhb_offline.py 转换）。"""

    name = "bhb"

    def load(self, root: str | Path | None = None, **params: Any) -> RawRecording:
        for record in self.iter_records(root, **params):
            return record
        raise FileNotFoundError("未找到任何自采记录，请检查目录结构是否符合项目导入契约 v1")

    def load_many(self, root: str | Path | None = None, **params: Any) -> list[RawRecording]:
        return list(self.iter_records(root, **params))

    def iter_records(self, root: str | Path | None = None, **params: Any):
        p = {**DEFAULTS, **{k: v for k, v in params.items() if v is not None}}
        root = Path(root or "data/raw/selfcollected")
        if not root.exists():
            raise FileNotFoundError(f"自采数据目录不存在: {root}（目录结构见 data/bhb.py 文档）")

        for subject_dir, session_dir in _discover(root, p.get("subjects"), p.get("sessions")):
            yield _load_session(
                subject_dir=subject_dir,
                session_dir=session_dir,
                channels=p.get("channels"),
                freqs=p.get("freqs"),
                strict=bool(p["strict"]),
            )


def _discover(root: Path, subjects: Any, sessions: Any) -> list[tuple[Path, Path]]:
    sub_dirs = sorted(d for d in root.iterdir() if d.is_dir())
    if subjects is not None:
        wanted = {str(s) for s in np.atleast_1d(subjects)}
        sub_dirs = [d for d in sub_dirs if d.name in wanted]
    found: list[tuple[Path, Path]] = []
    for sub in sub_dirs:
        # 兼容两种层级：<root>/<subject>/<session>/ 与 <root>/<subject>/（单会话直接放文件）
        if (sub / "meta.json").exists() or (sub / "eeg.npy").exists():
            found.append((sub, sub))
            continue
        for ses in sorted(d for d in sub.iterdir() if d.is_dir()):
            if sessions is not None and ses.name not in {str(s) for s in np.atleast_1d(sessions)}:
                continue
            found.append((sub, ses))
    return found


def _load_session(
    subject_dir: Path,
    session_dir: Path,
    channels: Any,
    freqs: Any,
    strict: bool,
) -> RawRecording:
    meta_path = session_dir / "meta.json"
    if not meta_path.exists():
        raise FileNotFoundError(f"缺少 {meta_path}（项目导入契约 v1 要求 meta.json）")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    eeg_path = session_dir / "eeg.npy"
    if not eeg_path.exists():
        raise FileNotFoundError(f"缺少 {eeg_path}")
    events_path = session_dir / "events.csv"
    if not events_path.exists():
        raise FileNotFoundError(f"缺少 {events_path}")

    data = np.load(eeg_path)
    if data.ndim != 2:
        raise ValueError(f"{eeg_path} 形状应为 (n_channels, n_samples)，实际 {data.shape}")
    unit = str(meta.get("unit", "uV"))
    if unit.lower() not in {"uv", "µv", "微伏"}:
        raise ValueError(f"单位必须为 µV（项目导入契约 v1），实际 {unit}；请在导入时换算")
    srate = float(meta["srate"])
    ch_names = list(meta.get("ch_names") or [f"CH{i + 1}" for i in range(data.shape[0])])
    if len(ch_names) != data.shape[0]:
        raise ValueError(f"ch_names 数量 {len(ch_names)} 与数据通道数 {data.shape[0]} 不一致")

    ch_pick = _resolve_channels(ch_names, channels)
    freqs_all = np.asarray(meta.get("freqs"), dtype=float)
    if freqs_all.size == 0:
        raise ValueError("meta.json 缺少 freqs（类别顺序即 label）")
    phases_all = np.asarray(meta.get("phases", np.zeros_like(freqs_all)), dtype=float)
    if phases_all.size != freqs_all.size:
        raise ValueError("meta.json 中 phases 与 freqs 长度不一致")
    keep = _resolve_classes(freqs_all, freqs)

    events, labels, triggers = _read_events(events_path, meta, strict=strict, n_samples=data.shape[1])
    bad = sorted(set(labels.tolist()) - set(range(freqs_all.size)))
    if bad:
        raise ValueError(f"events.csv 中的类别下标 {bad} 超出 meta.freqs 的范围 0-{freqs_all.size - 1}")
    remap = {int(cls): i for i, cls in enumerate(keep)}
    sel = np.isin(labels, list(remap))          # 只保留选定类别的试次
    labels = np.asarray([remap[int(v)] for v in labels[sel]], dtype=int)
    events = events[sel]
    triggers = triggers[sel]

    stimuli = StimulusSet(
        freqs=freqs_all[keep],
        phases=phases_all[keep],
        labels=[f"{f:g}Hz" for f in freqs_all[keep]],
    )
    return RawRecording(
        data=np.asarray(data[ch_pick], dtype=np.float64),
        srate=srate,
        ch_names=[ch_names[i] for i in ch_pick],
        events=events,
        labels=labels,
        stimuli=stimuli,
        meta={
            "dataset": "selfcollected_bhb",
            "subject": subject_dir.name,
            "session": str(meta.get("session") or session_dir.name),
            "device": meta.get("device", "BHB-EEGsuite"),
            "reference": meta.get("reference"),
            "trial_seconds": meta.get("trial_seconds"),
            "source_dir": str(session_dir),
            "format": "bhb-import-contract-v1",
        },
        trial_meta={"trigger_code": triggers} if np.all(triggers >= 0) else {},
    )


def _read_events(path: Path, meta: dict, strict: bool, n_samples: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    text = path.read_text(encoding="utf-8").strip().splitlines()
    if not text:
        raise ValueError(f"{path} 为空")
    header = [h.strip() for h in text[0].split(",")]
    for col in ("onset_sample", "label"):
        if col not in header:
            raise ValueError(f"{path} 表头缺少 {col}，实际 {header}")
    i_on, i_lab = header.index("onset_sample"), header.index("label")
    i_trig = header.index("trigger_code") if "trigger_code" in header else -1

    onsets: list[int] = []
    labels: list[int] = []
    triggers: list[int] = []
    for lineno, line in enumerate(text[1:], start=2):
        if not line.strip():
            continue
        cells = [c.strip() for c in line.split(",")]
        try:
            raw_onset = float(cells[i_on])
        except (ValueError, IndexError) as exc:
            raise ValueError(f"{path}:{lineno} onset_sample 非法: {line!r}") from exc
        if raw_onset != int(raw_onset):
            raise ValueError(
                f"{path}:{lineno} onset_sample={raw_onset} 不是整数样点；项目导入契约 v1 只接受样点下标，"
                "秒值会造成 trigger 错位（见 data/bhb.py 文档）"
            )
        onsets.append(int(raw_onset))
        labels.append(int(cells[i_lab]))
        triggers.append(int(cells[i_trig]) if i_trig >= 0 and cells[i_trig] else -1)

    events = np.asarray(onsets, dtype=int)
    labels_arr = np.asarray(labels, dtype=int)
    trig_arr = np.asarray(triggers, dtype=int) if i_trig >= 0 else np.full(events.size, -1, dtype=int)

    if events.size == 0:
        raise ValueError(f"{path} 没有有效事件")
    if strict:
        if np.any(np.diff(events) <= 0):
            raise ValueError(f"{path} onset_sample 必须严格递增（检测到重复或乱序）")
        if events[0] < 0 or events[-1] >= n_samples:
            raise ValueError(f"{path} onset_sample 越界: [{events[0]}, {events[-1]}] vs 记录长度 {n_samples}")
        codes = meta.get("event_codes")
        if trig_arr.size and codes:
            table = {int(k): int(v) for k, v in codes.items()}
            mapped = np.asarray([table.get(int(t), -1) for t in trig_arr], dtype=int)
            mismatch = np.where(mapped != labels_arr)[0]
            if mismatch.size:
                first = int(mismatch[0])
                raise ValueError(
                    f"{path} trigger 与 label 不一致：第 {first + 1} 个事件 "
                    f"trigger_code={trig_arr[first]} 映射为 {mapped[first]}，但 label={labels_arr[first]}。"
                    "这是典型的 trigger 错位，请先修采集/导出端再跑评估"
                )
    return events, labels_arr, trig_arr


def _resolve_channels(ch_names: list[str], spec: Any) -> np.ndarray:
    if spec is None:
        return np.arange(len(ch_names))
    lookup = {name.upper(): i for i, name in enumerate(ch_names)}
    missing = [n for n in spec if str(n).upper() not in lookup]
    if missing:
        raise KeyError(f"通道 {missing} 不存在，可用: {ch_names}")
    return np.asarray([lookup[str(n).upper()] for n in spec], dtype=int)


def _resolve_classes(freqs_all: np.ndarray, spec: Any) -> np.ndarray:
    if spec is None:
        return np.arange(freqs_all.size)
    idx = []
    for freq in np.atleast_1d(spec):
        hit = np.where(np.isclose(freqs_all, float(freq), atol=0.05))[0]
        if hit.size == 0:
            raise KeyError(f"频率 {freq} 不在 meta.freqs（{freqs_all.tolist()}）中")
        idx.append(int(hit[0]))
    return np.asarray(sorted(set(idx)), dtype=int)
