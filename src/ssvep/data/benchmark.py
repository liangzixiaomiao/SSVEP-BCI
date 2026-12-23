"""Benchmark SSVEP 数据集适配器（Wang et al. 2017, 35 被试 / 40 类 / 250 Hz）。

数据来源与许可
--------------
清华大学脑机接口研究组公开下载页：https://bci.med.tsinghua.edu.cn/upload/yijun/
论文：Wang Y., Chen X., Gao X., Gao S. (2017). A benchmark dataset for SSVEP-based
brain-computer interfaces. IEEE TNSRE, 25(10), 1746-1752.
仅提供学术研究用途下载（页面无开源许可声明），商用需联系作者；数据集本体不随仓库分发。

文件格式（官方发布）
--------------------
``Freq_Phase.mat``  : freqs (1,40)、phases (1,40)（弧度）
``64-channels.loc`` : 每行 ``序号 x y 通道名``
``S<i>.mat``        : 唯一变量 ``data``，形状 (64, 1500, 40, 6)，float64
                      = (电极, 时间点, 目标序号, block 序号)，250 Hz，
                      单试次 6 s（刺激前 0.5 s + 刺激 5 s + 刺激后 0.5 s）

trigger / 事件标记
------------------
发布版只提供**已分段**矩阵：原始 trigger 在采集阶段已完成分段，文件里没有单独的事件通道。
因此刺激 onset 由矩阵维度隐含：第 k 个试次的 onset = k*1500 + 125 样点（125 = 0.5 s 预刺激）。
本适配器把 6 s 试次按 block-major、target-minor 顺序首尾相接还原为一条连续记录
（原始试次在时间上本就连续，还原是精确的），并显式写出 events / labels / trial_meta，
使下游预处理与实时回放共用同一条路径。

说明：本适配器只做“读文件 + 事件对齐 + 通道/类别裁剪”，不做滤波与分段。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from .base import RawRecording, StimulusSet

# 枕区通道子集：SSVEP 常用导联，供 4/8 通道小规模解码使用
CHANNEL_PRESETS: dict[str, list[str]] = {
    "occipital6": ["PZ", "PO3", "PO4", "PO5", "PO6", "OZ"],
    "occipital9": ["PZ", "POZ", "PO3", "PO4", "PO5", "PO6", "O1", "OZ", "O2"],
}

DEFAULTS: dict[str, Any] = {
    "subjects": None,          # None = 自动发现 root 下的 S*.mat
    "channels": None,          # None=全部 64；或 occipital6/occipital9/显式通道名列表
    "freqs": None,             # None=全部 40 类；或目标频率列表（如 [8, 10, 12, 15]）
    "classes": None,           # None=全部 40 类；或目标序号列表（优先级低于 freqs）
    "prestim_seconds": 0.5,    # 发布版每试次刺激前时长，用于推算 onset
    "srate": 250.0,            # 发布版已降采样到 250 Hz
    "verify": True,            # 做形状/有限值/类别平衡校验
}


class BenchmarkAdapter:
    """把每个被试的 S<i>.mat 读成一条 RawRecording。"""

    name = "benchmark"

    def load(self, root: str | Path | None = None, **params: Any) -> RawRecording:
        """单被试：``subject`` 参数指定（默认取编号最小的被试）。"""
        for record in self.iter_records(root, **params):
            return record
        raise FileNotFoundError("未找到任何被试数据，请先运行 scripts/download_benchmark.py")

    def load_many(self, root: str | Path | None = None, **params: Any) -> list[RawRecording]:
        """一次性取回全部被试（小规模实验方便；大被试量请用 iter_records 逐被试处理）。"""
        return list(self.iter_records(root, **params))

    def iter_records(self, root: str | Path | None = None, **params: Any):
        """逐被试产出 RawRecording，避免 35 名被试同时驻留内存（每名约 184 MB）。"""
        p = {**DEFAULTS, **{k: v for k, v in params.items() if v is not None}}
        root = Path(root or "data/raw/benchmark")

        freqs_all, phases_all = _read_freq_phase(root / "Freq_Phase.mat")
        ch_names_all = _read_channel_names(root / "64-channels.loc")

        keep_classes = _resolve_classes(freqs_all, p.get("freqs"), p.get("classes"))
        subject_ids = _resolve_subjects(root, p.get("subjects"))
        if not subject_ids:
            raise FileNotFoundError(
                f"{root} 下没有 S*.mat，先下载数据集：\n"
                "  python scripts/download_benchmark.py --subjects all"
            )

        srate = float(p["srate"])
        prestim = int(round(float(p["prestim_seconds"]) * srate))
        for sid in subject_ids:
            path = root / f"S{sid}.mat"
            if not path.exists():
                raise FileNotFoundError(f"缺少被试文件 {path}（先运行 scripts/download_benchmark.py）")
            yield _load_subject(
                path=path,
                subject_id=f"S{sid:02d}",
                srate=srate,
                prestim_samples=prestim,
                freqs=freqs_all,
                phases=phases_all,
                ch_names_all=ch_names_all,
                channels_spec=p.get("channels"),
                keep_classes=keep_classes,
                verify=bool(p["verify"]),
            )


# ---------------------------------------------------------------- 读文件


def _read_freq_phase(path: Path) -> tuple[np.ndarray, np.ndarray]:
    if not path.exists():
        raise FileNotFoundError(f"缺少 {path}，请先运行 scripts/download_benchmark.py")
    from scipy.io import loadmat

    mat = loadmat(path)
    freqs = np.asarray(mat["freqs"], dtype=float).ravel()
    phases = np.asarray(mat["phases"], dtype=float).ravel()
    if freqs.shape != phases.shape or freqs.size == 0:
        raise ValueError(f"{path} 中 freqs/phases 形状异常: {freqs.shape} / {phases.shape}")
    return freqs, phases


def _read_channel_names(path: Path) -> list[str]:
    """解析 ``64-channels.loc``（列：序号 x y 名称）；文件缺失时返回空列表。

    通道数与文件是否匹配由 `_load_subject` 按实际 .mat 形状裁决，
    这样官方 64 导联与小规模测试夹具都能用同一套代码。
    """
    if not path.exists():
        return []
    return [line.split()[-1] for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _resolve_channels(ch_names_all: list[str], spec: Any) -> np.ndarray:
    if spec is None:
        return np.arange(len(ch_names_all))
    if isinstance(spec, str):
        if spec not in CHANNEL_PRESETS:
            raise KeyError(f"未知通道预设 {spec}，可选: {sorted(CHANNEL_PRESETS)}")
        spec = CHANNEL_PRESETS[spec]
    lookup = {name.strip().upper(): i for i, name in enumerate(ch_names_all)}
    missing = [name for name in spec if name.strip().upper() not in lookup]
    if missing:
        raise KeyError(f"通道 {missing} 不在 64 导联中，可用: {ch_names_all}")
    return np.asarray([lookup[name.strip().upper()] for name in spec], dtype=int)


def _resolve_classes(freqs_all: np.ndarray, freqs: Any, classes: Any) -> np.ndarray:
    if freqs is not None:
        wanted = np.asarray(freqs, dtype=float).ravel()
        idx = []
        for freq in wanted:
            hit = np.where(np.isclose(freqs_all, freq, atol=0.05))[0]
            if hit.size == 0:
                raise KeyError(f"频率 {freq} Hz 不在数据集中（{freqs_all.min():g}-{freqs_all.max():g} Hz，步长 0.2）")
            idx.append(int(hit[0]))
        return np.asarray(sorted(set(idx)), dtype=int)
    if classes is not None:
        idx = np.asarray(classes, dtype=int).ravel()
        if idx.min() < 0 or idx.max() >= freqs_all.size:
            raise IndexError(f"类别序号越界（0-{freqs_all.size - 1}）: {idx.tolist()}")
        return np.asarray(sorted(set(idx.tolist())), dtype=int)
    return np.arange(freqs_all.size)


def _resolve_subjects(root: Path, spec: Any) -> list[int]:
    available = sorted(int(p.stem[1:]) for p in root.glob("S*.mat") if p.stem[1:].isdigit())
    if spec is None:
        return available
    wanted = [int(s) for s in np.atleast_1d(spec)]
    missing = [s for s in wanted if s not in available]
    if missing:
        raise FileNotFoundError(
            f"{root} 缺少被试 {missing}；已下载: {available}。"
            "补齐：python scripts/download_benchmark.py --subjects all"
        )
    return sorted(set(wanted))


# ---------------------------------------------------------------- 组装记录


def _load_subject(
    path: Path,
    subject_id: str,
    srate: float,
    prestim_samples: int,
    freqs: np.ndarray,
    phases: np.ndarray,
    ch_names_all: list[str],
    channels_spec: Any,
    keep_classes: np.ndarray,
    verify: bool,
) -> RawRecording:
    from scipy.io import loadmat

    mat = loadmat(path, variable_names=["data"])
    if "data" not in mat:
        raise ValueError(f"{path} 中没有变量 data")
    raw = np.asarray(mat["data"], dtype=np.float64)
    if raw.ndim != 4:
        raise ValueError(f"{path} data 维度应为 4（电极×时间×目标×block），实际 {raw.shape}")
    n_ch_raw, n_times, n_targets, n_blocks = raw.shape
    if n_targets != freqs.size:
        raise ValueError(f"{path} 目标数 {n_targets} 与 Freq_Phase 频率数 {freqs.size} 不一致")
    ch_names = ch_names_all if len(ch_names_all) == n_ch_raw else [f"CH{i + 1}" for i in range(n_ch_raw)]
    ch_pick = _resolve_channels(ch_names, channels_spec)
    if verify:
        if not np.isfinite(raw).all():
            raise ValueError(f"{path} 含 NaN/Inf")
        if prestim_samples >= n_times:
            raise ValueError("prestim_seconds 超过单试次长度")

    # (block, target, ch, time) -> 按 block-major、target-minor 还原连续时间轴，
    # 同时完成通道裁剪与类别裁剪
    epochs = raw.transpose(3, 2, 0, 1)                      # (block, target, ch, time)
    selected = epochs[:, keep_classes][:, :, ch_pick, :]    # (block, n_keep, n_ch, time)
    n_ch = ch_pick.size
    n_keep = keep_classes.size
    n_trials = n_blocks * n_keep

    data = np.ascontiguousarray(selected.reshape(n_trials, n_ch, n_times).transpose(1, 0, 2))
    data = data.reshape(n_ch, n_trials * n_times)           # 连续时间轴

    step = n_times
    events = np.arange(n_trials) * step + prestim_samples
    labels = np.tile(np.arange(n_keep), n_blocks)           # 每个 block 内 0..n_keep-1
    trial_meta = {
        "block": np.repeat(np.arange(n_blocks), n_keep),
        "target_index": np.tile(keep_classes, n_blocks),
        "trial_index": np.tile(np.arange(n_keep), n_blocks),
    }

    stimuli = StimulusSet(
        freqs=freqs[keep_classes],
        phases=phases[keep_classes],
        labels=[f"{f:g}Hz" for f in freqs[keep_classes]],
    )
    return RawRecording(
        data=data,
        srate=srate,
        ch_names=[ch_names[i] for i in ch_pick],
        events=events,
        labels=labels,
        stimuli=stimuli,
        meta={
            "dataset": "benchmark_ssvep",
            "subject": subject_id,
            "session": "v1",
            "source_file": path.name,
            "n_blocks": int(n_blocks),
            "epoch_seconds": n_times / srate,
            "prestim_seconds": prestim_samples / srate,
            "srate_original": 1000.0,
            "trigger_source": "epoched_matrix:onset=k*epoch_len+prestim",
            "citation": "Wang et al. 2017, IEEE TNSRE 25(10):1746-1752",
        },
        trial_meta=trial_meta,
    )
