#!/usr/bin/env python
"""把 BHB-EEGsuite 真实离线导出转换成“项目导入契约 v1”。

链路：PsychoPy（刺激 + trigger）→ BHB-EEGsuite（采集/导出）→ **本脚本** →
`data/raw/selfcollected/<subject>/<session>/{eeg.npy, meta.json, events.csv}`
→ `ssvep.data.bhb` 适配器 → 预处理/解码。

采集端真实导出（只读，不改）
----------------------------
```
offlinedata/YYYYMMDD/<session>/
├── raw_float32.bin   无文件头的 little-endian float32，形状 (n_samples, n_channels)
│                     前 n_channels-1 列是 EEG，单位为 ADC 计数；最后一列是 TRIG 二值电平
├── meta.json         采样率、通道名、换算系数（units_per_count，或回退 count_divisor）等
└── eeg.csv / eeg.edf 可选，本脚本不读（raw_float32.bin 才是全精度源）
```
换算：µV = 计数 × units_per_count；未给 units_per_count 时用 计数 / count_divisor。
两个键同时存在且互相矛盾时直接报错——幅值口径错了比报错更难查。

为什么必须做对齐
----------------
设备 TRIG 只有高/低电平，**不携带事件码**（见 tools/bhb-eegsuite/README.md 第 5 节）。
事件类别只能靠 PsychoPy 日志的时间与采集端上升沿配对还原：
1. 从 TRIG 列提取上升沿（`prev<=0 & cur>0`）得到候选 onset 样点；
2. 读 PsychoPy 事件日志（字段可配置），得到事件时间与事件码；
3. 用“全局偏移 + 中位残差”估计两套时间轴的整体偏移（日志首个事件为 0 点）；
4. 在容差内按最小残差一对一配对，多出的电平沿/日志事件作为丢弃项记入审计；
5. 输出的 onset_sample 一律取**EEG 上升沿样点**（整数），而不是日志时间换算值。

严格校验（任一不满足即失败，不产出契约目录）
--------------------------------------------
- onset_sample 必须是整数、严格递增、落在 `[0, n_samples)`；
- 日志事件码必须全部出现在协议码表中，码表类别下标必须落在 `freqs` 范围内；
- TRIG 列必须是 0/1 二值电平；raw 字节数必须能被 `n_channels × 4` 整除；
- 丢弃比例超过 `--max-drop-ratio` 时失败（可用参数放宽，仍会写审计）。

输出
----
- `<out>/<subject>/<session>/{eeg.npy, meta.json, events.csv}`：项目导入契约 v1；
- `<out>/<subject>/<session>/alignment_audit.json`：整体偏移、丢弃数、残差等对齐审计。

用法
----
```bash
python scripts/import_bhb_offline.py \
    --source ../tools/bhb-eegsuite/offlinedata/20261224/ses-01 \
    --psychopy-log ../psychopy_logs/ses-01_events.csv \
    --protocol protocol.json \
    --subject sub-01 --out data/raw/selfcollected
```

协议文件（JSON/YAML）示例：
```json
{"freqs": [8.0, 10.0, 12.0, 15.0],
 "phases": [0.0, 1.5708, 3.1416, 4.7124],
 "event_codes": {"10": 0, "20": 1, "30": 2, "40": 3},
 "trial_seconds": 2.0, "reference": "Pz", "device": "BHB-EEGsuite"}
```
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import yaml

RAW_NAME = "raw_float32.bin"
TRIGGER_LABEL = "TRIG"
AUDIT_NAME = "alignment_audit.json"
AUDIT_SCHEMA = "bhb-offline-import-audit/v1"
_DROP_LIST_LIMIT = 50


def _first_present(mapping: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if mapping.get(key) is not None:
            return mapping[key]
    return None


def _read_meta(path: Path) -> dict[str, Any]:
    try:
        meta = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} 不是合法 JSON: {exc}") from exc
    if not isinstance(meta, dict):
        raise ValueError(f"{path} 顶层必须是 JSON 对象")
    return meta


def _resolve_session_dir(source: Path, source_session: str | None, raw_name: str) -> Path:
    """--source 可以指会话目录，也可以指上层的日期目录（此时要求唯一会话或显式指定）。"""
    source = Path(source)
    if not source.exists():
        raise FileNotFoundError(f"--source 不存在: {source}")
    if (source / raw_name).is_file():
        return source
    if source_session:
        candidate = source / source_session
        if (candidate / raw_name).is_file():
            return candidate
        raise FileNotFoundError(f"{candidate} 下没有 {raw_name}")
    hits = sorted({p.parent for p in source.glob(f"*/{raw_name}") if p.is_file()})
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise FileNotFoundError(
            f"{source} 及其一级子目录都没有 {raw_name}；请把 --source 指到 "
            "offlinedata/YYYYMMDD/<session>/ 会话目录"
        )
    names = ", ".join(sorted(p.name for p in hits))
    raise ValueError(f"{source} 下有多个会话（{names}），请用 --source-session 指定")


def _resolve_channels(
    meta: dict[str, Any], n_channels_arg: int | None
) -> tuple[list[str] | None, int]:
    names = _first_present(meta, ("channel_names", "ch_names", "channels"))
    declared = _first_present(meta, ("n_channels", "channel_count", "num_channels", "n_ch"))
    if names is not None:
        names = [str(name) for name in names]
        if not names:
            raise ValueError("meta.json 的 channel_names 为空")
        if declared is not None and int(declared) != len(names):
            raise ValueError(
                f"meta.n_channels={declared} 与 channel_names 长度 {len(names)} 不一致"
            )
        n_channels = len(names)
    elif declared is not None:
        n_channels = int(declared)
        names = None
    else:
        if n_channels_arg is None:
            raise ValueError(
                "meta.json 缺少通道数（n_channels / channel_names），请用 --n-channels 显式指定"
            )
        n_channels = int(n_channels_arg)
        names = None
    if n_channels_arg is not None and int(n_channels_arg) != n_channels:
        raise ValueError(f"--n-channels={n_channels_arg} 与 meta 的通道数 {n_channels} 不一致")
    if n_channels < 2:
        raise ValueError(f"至少需要 1 路 EEG + 1 路 TRIG，实际 n_channels={n_channels}")
    return names, n_channels


def _resolve_srate(meta: dict[str, Any]) -> float:
    value = _first_present(
        meta, ("srate", "sampling_rate_hz", "sample_rate_hz", "sample_rate", "fs")
    )
    if value is None:
        raise ValueError("meta.json 缺少采样率（srate / sampling_rate_hz）")
    srate = float(value)
    if not np.isfinite(srate) or srate <= 0:
        raise ValueError(f"meta.json 采样率必须为正数，实际 {value}")
    return srate


def _resolve_units(meta: dict[str, Any]) -> tuple[float, str]:
    """返回 (µV/计数, 来源字段)。约定 µV = count × units_per_count = count / count_divisor。"""
    upc = meta.get("units_per_count")
    divisor = meta.get("count_divisor")
    if upc is None and divisor is None:
        raise ValueError(
            "meta.json 缺少 units_per_count 与 count_divisor，无法把 ADC 计数换成 µV；"
            "不要跳过换算——直接把计数当 µV 会让幅值口径错几个数量级"
        )
    upc_value = None if upc is None else float(upc)
    div_value = None if divisor is None else float(divisor)
    for name, value in (("units_per_count", upc_value), ("count_divisor", div_value)):
        if value is not None and (not np.isfinite(value) or value <= 0):
            raise ValueError(f"meta.{name} 必须为正数，实际 {value}")
    if upc_value is not None and div_value is not None:
        if not np.isclose(upc_value, 1.0 / div_value, rtol=1e-3):
            raise ValueError(
                f"meta.units_per_count={upc_value} 与 count_divisor={div_value} 相互矛盾"
                "（约定 µV = count × units_per_count = count / count_divisor）；"
                "幅值口径冲突会导致整段数据不可用，请先修采集端 meta"
            )
        return upc_value, "units_per_count"
    if upc_value is not None:
        return upc_value, "units_per_count"
    return 1.0 / div_value, "count_divisor"


def _load_raw(path: Path, n_channels: int) -> tuple[np.ndarray, int]:
    size = path.stat().st_size
    frame = n_channels * 4
    if size == 0:
        raise ValueError(f"{path} 为空")
    if size % frame:
        raise ValueError(
            f"{path} 字节数 {size} 不是 n_channels({n_channels}) × 4 的整数倍；"
            "raw 是无文件头 little-endian float32，请核对 meta 通道数或文件是否被截断"
        )
    n_samples = size // frame
    raw = np.fromfile(path, dtype="<f4")
    if raw.size != n_samples * n_channels:
        raise ValueError(
            f"{path} 期望 {n_samples * n_channels} 个 float32，实际读到 {raw.size}"
        )
    raw = raw.reshape(n_samples, n_channels)
    if not np.all(np.isfinite(raw)):
        raise ValueError(f"{path} 含 NaN/Inf，请先修采集端再导入")
    return raw, n_samples


def _trigger_edges(trig: np.ndarray, trigger_label: str) -> tuple[np.ndarray, list[str]]:
    warnings: list[str] = []
    bad = np.flatnonzero((trig != 0.0) & (trig != 1.0))
    if bad.size:
        values = np.unique(trig[bad])[:5].tolist()
        raise ValueError(
            f"{trigger_label} 列必须是二值电平 0/1；第 {int(bad[0])} 个样点出现 {values}。"
            "事件码不能写在电平通道里（见 tools/bhb-eegsuite/README.md 第 5 节）"
        )
    if trig.size and trig[0] > 0:
        warnings.append("记录起始处 TRIG 已为高电平，已在样点 0 记一次上升沿；请确认是否截断在刺激中段")
    prev = np.concatenate((np.zeros(1, dtype=trig.dtype), trig[:-1]))
    edges = np.flatnonzero((trig > 0) & (prev <= 0)).astype(np.int64)
    return edges, warnings


def _sniff_delimiter(text: str, path: Path) -> str:
    header = text.splitlines()[0] if text else ""
    for delimiter in (",", "\t", ";"):
        if delimiter in header:
            return delimiter
    raise ValueError(f"{path} 表头没有可识别的分隔符（支持逗号、制表符、分号）")


def _parse_int_code(cell: str, where: str) -> int:
    try:
        value = float(cell)
    except ValueError as exc:
        raise ValueError(
            f"{where} 事件码 {cell!r} 不是整数；项目导入契约 v1 的 event_codes 只接受整数码"
        ) from exc
    if not np.isfinite(value) or value != int(value):
        raise ValueError(f"{where} 事件码 {cell!r} 不是整数")
    return int(value)


def _read_psychopy_log(
    path: Path, onset_field: str, code_field: str, time_unit: str
) -> tuple[np.ndarray, list[int], list[int]]:
    if time_unit not in {"s", "ms"}:
        raise ValueError(f"--time-unit 只支持 s 或 ms，实际 {time_unit!r}")
    text = path.read_text(encoding="utf-8-sig")
    if not text.strip():
        raise ValueError(f"{path} 为空")
    delimiter = _sniff_delimiter(text, path)
    rows = list(csv.reader(text.splitlines(), delimiter=delimiter))
    header = [cell.strip() for cell in rows[0]]
    for field in (onset_field, code_field):
        if field not in header:
            raise ValueError(f"{path} 表头缺少字段 {field!r}，实际表头 {header}")
    i_onset, i_code = header.index(onset_field), header.index(code_field)

    times: list[float] = []
    codes: list[int] = []
    line_numbers: list[int] = []
    for lineno, row in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue
        if i_onset >= len(row) or i_code >= len(row):
            continue
        onset_cell, code_cell = row[i_onset].strip(), row[i_code].strip()
        if not onset_cell or not code_cell:
            continue  # 非刺激事件行（PsychoPy 日志常混有其它事件）
        try:
            onset = float(onset_cell)
        except ValueError as exc:
            raise ValueError(f"{path}:{lineno} onset 字段 {onset_cell!r} 不是数字") from exc
        if not np.isfinite(onset):
            raise ValueError(f"{path}:{lineno} onset 字段不是有限数值")
        times.append(onset / 1000.0 if time_unit == "ms" else onset)
        codes.append(_parse_int_code(code_cell, f"{path}:{lineno}"))
        line_numbers.append(lineno)

    if not times:
        raise ValueError(
            f"{path} 中没有同时具备 {onset_field!r} 与 {code_field!r} 的事件行；"
            "请用 --onset-field / --code-field 指到真正的刺激事件列"
        )
    times_arr = np.asarray(times, dtype=float)
    violation = np.flatnonzero(np.diff(times_arr) <= 0)
    if violation.size:
        index = int(violation[0]) + 1
        raise ValueError(
            f"{path} 事件时间必须严格递增；第 {line_numbers[index]} 行 "
            f"{times_arr[index]:.6f}s 未大于前一事件 {times_arr[index - 1]:.6f}s"
        )
    return times_arr, codes, line_numbers


def _load_protocol(path: Path) -> tuple[np.ndarray, np.ndarray, dict[int, int], dict[str, Any]]:
    text = path.read_text(encoding="utf-8-sig")
    try:
        if path.suffix.lower() in {".yaml", ".yml"}:
            data = yaml.safe_load(text)
        else:
            data = json.loads(text)
    except (yaml.YAMLError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path} 解析失败: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path} 顶层必须是对象")

    freqs = data.get("freqs")
    if freqs is None:
        raise ValueError(f"{path} 缺少 freqs（类别顺序即 label）")
    freqs_arr = np.asarray(freqs, dtype=float)
    if freqs_arr.ndim != 1 or freqs_arr.size == 0:
        raise ValueError(f"{path} 的 freqs 必须是非空一维数组")
    if not np.all(np.isfinite(freqs_arr)) or np.any(freqs_arr <= 0):
        raise ValueError(f"{path} 的 freqs 必须全为正数，实际 {freqs_arr.tolist()}")

    phases = data.get("phases")
    phases_arr = (
        np.zeros_like(freqs_arr) if phases is None else np.asarray(phases, dtype=float)
    )
    if phases_arr.shape != freqs_arr.shape:
        raise ValueError(f"{path} 的 phases 长度 {phases_arr.size} 与 freqs {freqs_arr.size} 不一致")
    if not np.all(np.isfinite(phases_arr)):
        raise ValueError(f"{path} 的 phases 含 NaN/Inf")

    event_codes = data.get("event_codes")
    if not isinstance(event_codes, dict) or not event_codes:
        raise ValueError(f"{path} 缺少 event_codes（PsychoPy 事件码 → 类别下标）")
    table: dict[int, int] = {}
    for key, value in event_codes.items():
        code = _parse_int_code(str(key), f"{path} event_codes 键")
        try:
            label_value = float(str(value).strip())
        except ValueError as exc:
            raise ValueError(f"{path} event_codes[{key!r}]={value!r} 不是整数类别下标") from exc
        if not np.isfinite(label_value) or label_value != int(label_value):
            raise ValueError(f"{path} event_codes[{key!r}]={value!r} 不是整数类别下标")
        label = int(label_value)
        if not 0 <= label < freqs_arr.size:
            raise ValueError(
                f"{path} event_codes[{key}]={label} 超出类别范围 0..{freqs_arr.size - 1}"
            )
        if code in table:
            raise ValueError(f"{path} event_codes 中事件码 {code} 重复")
        table[code] = label
    return freqs_arr, phases_arr, table, data


def _estimate_offset(edges: np.ndarray, log_samples: np.ndarray, tolerance: int) -> tuple[float, int]:
    """全局偏移：把 (边沿 − 日志样点) 按容差分箱，取票数最多的箱，再用箱内中位数细化。"""
    diffs = edges[:, None].astype(float) - log_samples[None, :].astype(float)
    bins = np.rint(diffs / float(tolerance)).astype(np.int64)
    values, counts = np.unique(bins, return_counts=True)
    # 票数降序 → |偏移| 升序 → 偏移升序，保证任何输入下结果唯一
    order = np.lexsort((values, np.abs(values), -counts))
    best = values[order[0]]
    offset = float(np.median(diffs[bins == best]))
    return offset, int(counts[order[0]])


def _match_events(
    edges: np.ndarray, log_samples: np.ndarray, offset: float, tolerance: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """容差内按最小残差一对一配对；剩余边沿/日志事件即丢弃项。"""
    n_edges, n_logs = edges.size, log_samples.size
    residual = np.abs(edges[:, None].astype(float) - (log_samples[None, :].astype(float) + offset))
    order = np.argsort(residual, axis=None, kind="stable")
    used_edges = np.zeros(n_edges, dtype=bool)
    used_logs = np.zeros(n_logs, dtype=bool)
    pairs: list[tuple[int, int, float]] = []
    for flat in order:
        i, j = divmod(int(flat), n_logs)
        if residual[i, j] > tolerance:
            break
        if used_edges[i] or used_logs[j]:
            continue
        used_edges[i] = used_logs[j] = True
        pairs.append((i, j, float(residual[i, j])))
    pairs.sort()
    edge_idx = np.asarray([p[0] for p in pairs], dtype=np.int64)
    log_idx = np.asarray([p[1] for p in pairs], dtype=np.int64)
    residuals = np.asarray([p[2] for p in pairs], dtype=float)
    return edge_idx, log_idx, residuals


def _validate_contract_events(
    onsets: np.ndarray, labels: np.ndarray, n_samples: int, n_classes: int
) -> None:
    if onsets.size == 0:
        raise ValueError("没有对齐成功的事件，不能写出 events.csv")
    if not np.issubdtype(onsets.dtype, np.integer):
        raise ValueError(f"onset_sample 必须是整数样点，实际 dtype={onsets.dtype}")
    if labels.size != onsets.size:
        raise ValueError("onset 与 label 数量不一致")
    if np.any(np.diff(onsets) <= 0):
        first = int(np.flatnonzero(np.diff(onsets) <= 0)[0])
        raise ValueError(
            f"onset_sample 必须严格递增；第 {first + 2} 个事件 {int(onsets[first + 1])} "
            f"未大于前一个 {int(onsets[first])}"
        )
    if onsets[0] < 0 or onsets[-1] >= n_samples:
        raise ValueError(
            f"onset_sample 越界: [{int(onsets[0])}, {int(onsets[-1])}] vs 记录长度 {n_samples}"
        )
    if np.any((labels < 0) | (labels >= n_classes)):
        raise ValueError(f"类别下标越界（应在 0..{n_classes - 1}）: {np.unique(labels).tolist()}")


def _stats(values: np.ndarray) -> dict[str, float | None]:
    if values.size == 0:
        return {"median": None, "p90": None, "max": None}
    return {
        "median": float(np.median(values)),
        "p90": float(np.percentile(values, 90)),
        "max": float(np.max(values)),
    }


def _scale_stats(stats: dict[str, float | None], factor: float) -> dict[str, float | None]:
    return {key: (None if value is None else value * factor) for key, value in stats.items()}


def _limited(values: list[Any]) -> dict[str, Any]:
    return {"items": values[:_DROP_LIST_LIMIT], "total": len(values), "truncated": len(values) > _DROP_LIST_LIMIT}


def import_session(
    source: str | Path,
    psychopy_log: str | Path,
    protocol: str | Path,
    subject: str,
    out_root: str | Path = "data/raw/selfcollected",
    *,
    session: str | None = None,
    source_session: str | None = None,
    onset_field: str = "onset",
    code_field: str = "code",
    time_unit: str = "s",
    tolerance_ms: float = 50.0,
    max_drop_ratio: float = 0.05,
    n_channels: int | None = None,
    raw_name: str = RAW_NAME,
    trigger_label: str = TRIGGER_LABEL,
) -> dict[str, Any]:
    """转换一个会话，返回对齐审计字典（同时写出契约目录与审计 JSON）。"""
    source_path = Path(source)
    session_path = _resolve_session_dir(source_path, source_session, raw_name)
    session_name = session or session_path.name

    meta_path = session_path / "meta.json"
    if not meta_path.is_file():
        raise FileNotFoundError(f"{meta_path} 不存在；真实导出必须带 meta.json（采样率/通道/换算系数）")
    meta = _read_meta(meta_path)

    names, n_channels_resolved = _resolve_channels(meta, n_channels)
    srate = _resolve_srate(meta)
    units_per_count, units_source = _resolve_units(meta)

    raw_path = session_path / raw_name
    if not raw_path.is_file():
        raise FileNotFoundError(f"{raw_path} 不存在")
    raw, n_samples = _load_raw(raw_path, n_channels_resolved)
    declared_samples = _first_present(meta, ("n_samples", "samples", "total_samples"))
    if declared_samples is not None and int(declared_samples) != n_samples:
        raise ValueError(
            f"meta.n_samples={declared_samples} 与 raw 实际样点 {n_samples} 不一致"
            "（文件被截断或通道数配错）"
        )

    warnings: list[str] = []
    if names is None:
        eeg_names = [f"CH{i + 1}" for i in range(n_channels_resolved - 1)]
        trigger_name_seen = None
        warnings.append("meta.json 缺少通道名，已生成 CH1..CHn；建议采集端写入 channel_names")
    else:
        eeg_names = names[:-1]
        trigger_name_seen = names[-1]
        if trigger_name_seen.upper() != trigger_label.upper():
            warnings.append(
                f"meta 通道名末位是 {trigger_name_seen!r} 而非 {trigger_label!r}；"
                "仍按团队约定把最后一列当 TRIG"
            )
    if len(set(name.upper() for name in eeg_names)) != len(eeg_names):
        raise ValueError(f"EEG 通道名存在重复: {eeg_names}；重复名会让通道选择静默错位")

    trigger = raw[:, -1]
    edges, trigger_warnings = _trigger_edges(trigger, trigger_label)
    warnings.extend(trigger_warnings)
    if edges.size == 0:
        raise ValueError(
            "TRIG 没有任何上升沿：检查电平通道是否接反、常高/常低，或采集端根本没收到 trigger"
        )

    # 契约要求 (n_channels, n_samples)：raw 是 (n_samples, n_channels)，去 TRIG 后转置
    eeg_uv = (raw[:, :-1].astype(np.float64) * units_per_count).T.astype(np.float32)

    times, codes, log_lines = _read_psychopy_log(
        Path(psychopy_log), onset_field, code_field, time_unit
    )
    freqs, phases, code_table, protocol_data = _load_protocol(Path(protocol))

    unknown = sorted({code for code in codes if code not in code_table})
    if unknown:
        raise ValueError(
            f"PsychoPy 日志中的事件码 {unknown} 不在协议 event_codes 中"
            f"（已知 {sorted(code_table)}）；码表不一致会静默错标类别，已拒绝导入"
        )

    tolerance = int(round(float(tolerance_ms) / 1000.0 * srate))
    if tolerance < 1:
        raise ValueError(f"--tolerance-ms={tolerance_ms} 换算后不足 1 个样点（srate={srate:g}）")
    # 日志时间可能从 0 起（相对），也可能是 epoch 绝对秒；取整数秒为原点，
    # 既避免大数相减的精度损失，又让 offset 的含义固定为“日志原点的 EEG 样点”。
    time_origin = float(np.floor(times[0]))
    log_samples = np.rint((times - time_origin) * srate).astype(np.int64)
    if log_samples.size > 1:
        min_gap = int(np.min(np.diff(log_samples)))
        if tolerance * 2 >= min_gap:
            warnings.append(
                f"容差 {tolerance} 样点 ≥ 相邻事件最小间隔的一半（{min_gap} 样点），可能错配相邻试次"
            )

    offset, votes = _estimate_offset(edges, log_samples, tolerance)
    edge_idx, log_idx, residuals = _match_events(edges, log_samples, offset, tolerance)
    if votes < 2 and len(codes) > 1:
        warnings.append(
            f"全局偏移只得到 {votes} 票（事件 {len(codes)} 个），偏移缺少交叉验证；"
            "请核对日志与采集是否同一场次"
        )
    if np.any(np.diff(log_idx) <= 0):
        raise ValueError(
            "对齐结果出现交叉（边沿顺序与日志顺序不一致），说明 offset/容差可疑；"
            "请先看审计里的残差与丢弃项，不要强行导入"
        )

    onsets = edges[edge_idx].astype(np.int64)
    labels = np.asarray([code_table[codes[j]] for j in log_idx], dtype=np.int64)
    trigger_codes = np.asarray([codes[j] for j in log_idx], dtype=np.int64)
    _validate_contract_events(onsets, labels, n_samples, freqs.size)

    used_edges = np.zeros(edges.size, dtype=bool)
    used_edges[edge_idx] = True
    used_logs = np.zeros(len(codes), dtype=bool)
    used_logs[log_idx] = True
    dropped_edges = np.flatnonzero(~used_edges)
    dropped_logs = np.flatnonzero(~used_logs)

    ratio_log = dropped_logs.size / max(1, len(codes))
    ratio_edges = dropped_edges.size / max(1, edges.size)
    if ratio_log > max_drop_ratio or ratio_edges > max_drop_ratio:
        raise ValueError(
            f"对齐丢弃比例超限：日志 {dropped_logs.size}/{len(codes)}（{ratio_log:.1%}）、"
            f"电平沿 {dropped_edges.size}/{edges.size}（{ratio_edges:.1%}），"
            f"阈值 {max_drop_ratio:.1%}。先核查原始数据；确认可接受时用 --max-drop-ratio 放宽后重跑"
        )

    residual_stats = _stats(residuals)
    trial_seconds = protocol_data.get("trial_seconds")
    if trial_seconds is not None and onsets.size:
        tail = float(onsets[-1]) + float(trial_seconds) * srate
        if tail > n_samples:
            warnings.append(
                f"最后一个事件 + trial_seconds={trial_seconds}s 超出记录末尾 "
                f"（{tail:.0f} > {n_samples}），该试次会在分段时被丢弃"
            )

    code_counts: dict[str, int] = {}
    for code in trigger_codes:
        code_counts[str(int(code))] = code_counts.get(str(int(code)), 0) + 1

    audit: dict[str, Any] = {
        "schema": AUDIT_SCHEMA,
        "inputs": {
            "source": str(source_path),
            "session_dir": str(session_path),
            "raw": str(raw_path),
            "meta": str(meta_path),
            "psychopy_log": str(psychopy_log),
            "protocol": str(protocol),
        },
        "session": {
            "subject": subject,
            "session": session_name,
            "srate": srate,
            "n_samples": int(n_samples),
            "duration_seconds": float(n_samples / srate),
        },
        "channels": {
            "trigger_label": trigger_label,
            "trigger_label_in_meta": trigger_name_seen,
            "n_channels_in_file": int(n_channels_resolved),
            "n_eeg_channels": int(n_channels_resolved - 1),
            "eeg_names": eeg_names,
        },
        "units": {
            "units_per_count": float(units_per_count),
            "count_divisor": float(1.0 / units_per_count),
            "source": units_source,
            "output_unit": "uV",
        },
        "trigger": {
            "n_rising_edges": int(edges.size),
            "high_sample_ratio": float(np.mean(trigger > 0)),
            "first_edge_sample": int(edges[0]),
            "starts_high": bool(trigger.size and trigger[0] > 0),
        },
        "psychopy": {
            "onset_field": onset_field,
            "code_field": code_field,
            "time_unit": time_unit,
            "n_events": len(codes),
            "time_origin": time_origin,
            "first_time": float(times[0]),
            "last_time": float(times[-1]),
            "code_counts": code_counts,
        },
        "alignment": {
            "method": "global_offset_mode+median",
            "mapping": "onset_sample = offset_samples + round((t - time_origin) * srate)",
            "offset_samples": float(offset),
            "offset_seconds": float(offset / srate),
            "offset_votes": votes,
            "tolerance_samples": int(tolerance),
            "tolerance_ms": float(tolerance / srate * 1000.0),
            "first_edge_sample": int(edges[0]),
            "first_log_sample": int(log_samples[0]),
            "n_matched": int(onsets.size),
            "n_dropped_edges": int(dropped_edges.size),
            "n_dropped_log_events": int(dropped_logs.size),
            "drop_ratio_edges": float(ratio_edges),
            "drop_ratio_log_events": float(ratio_log),
            "max_drop_ratio": float(max_drop_ratio),
            "residual_samples": residual_stats,
            "residual_ms": _scale_stats(residual_stats, 1000.0 / srate),
        },
        "dropped": {
            "edges": _limited(
                [{"sample": int(edges[i])} for i in dropped_edges.tolist()]
            ),
            "log_events": _limited(
                [
                    {
                        "line": int(log_lines[i]),
                        "time": float(times[i]),
                        "code": int(codes[i]),
                        "nearest_edge_residual_samples": float(
                            np.min(np.abs(edges.astype(float) - (log_samples[i] + offset)))
                        ),
                    }
                    for i in dropped_logs.tolist()
                ]
            ),
        },
        "warnings": warnings,
        "outputs": {},
    }

    out_dir = Path(out_root) / subject / session_name
    out_dir.mkdir(parents=True, exist_ok=True)
    np.save(out_dir / "eeg.npy", eeg_uv)
    meta_out = {
        "srate": srate,
        "ch_names": eeg_names,
        "unit": "uV",
        "reference": protocol_data.get("reference"),
        "freqs": freqs.tolist(),
        "phases": phases.tolist(),
        "event_codes": {str(code): int(label) for code, label in sorted(code_table.items())},
        "trial_seconds": trial_seconds,
        "session": session_name,
        "subject": subject,
        "device": protocol_data.get("device", meta.get("device", "BHB-EEGsuite")),
        "notes": (
            "由 scripts/import_bhb_offline.py 从 BHB-EEGsuite offlinedata 转换；"
            f"对齐偏移={offset / srate:.6f}s，残差见 {AUDIT_NAME}"
        ),
        "import": {
            "schema": AUDIT_SCHEMA,
            "source_session": str(session_path),
            "audit": AUDIT_NAME,
        },
    }
    (out_dir / "meta.json").write_text(
        json.dumps(meta_out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = ["onset_sample,label,trigger_code"]
    lines += [
        f"{int(onset)},{int(label)},{int(code)}"
        for onset, label, code in zip(onsets, labels, trigger_codes)
    ]
    (out_dir / "events.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")

    audit["outputs"] = {
        "dir": str(out_dir),
        "eeg": str(out_dir / "eeg.npy"),
        "meta": str(out_dir / "meta.json"),
        "events": str(out_dir / "events.csv"),
        "audit": str(out_dir / AUDIT_NAME),
    }
    (out_dir / AUDIT_NAME).write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    return audit


def format_summary(audit: dict[str, Any]) -> str:
    session = audit["session"]
    align = audit["alignment"]
    residual = align["residual_samples"]
    lines = [
        f"会话: {session['subject']}/{session['session']}  "
        f"采样率={session['srate']:g}Hz  样点={session['n_samples']} "
        f"({session['duration_seconds']:.1f}s)  EEG={audit['channels']['n_eeg_channels']} 通道",
        f"TRIG 上升沿={audit['trigger']['n_rising_edges']}  "
        f"PsychoPy 事件={audit['psychopy']['n_events']}  "
        f"换算来源={audit['units']['source']}",
        f"整体偏移={align['offset_samples']:.1f} 样点 ({align['offset_seconds']:.4f}s)  "
        f"容差={align['tolerance_samples']} 样点 ({align['tolerance_ms']:.1f}ms)",
        f"匹配={align['n_matched']}  丢弃(电平)={align['n_dropped_edges']}  "
        f"丢弃(日志)={align['n_dropped_log_events']}  "
        f"残差 中位={residual['median']} / P90={residual['p90']} / 最大={residual['max']} 样点",
    ]
    for warning in audit.get("warnings", []):
        lines.append(f"警告: {warning}")
    outputs = audit.get("outputs") or {}
    if outputs:
        lines.append(f"输出: {outputs['dir']}")
        lines.append(f"审计: {outputs['audit']}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="import_bhb_offline.py",
        description="BHB-EEGsuite offlinedata → 项目导入契约 v1（eeg.npy + meta.json + events.csv）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  python scripts/import_bhb_offline.py \\\n"
            "      --source ../tools/bhb-eegsuite/offlinedata/20261224/ses-01 \\\n"
            "      --psychopy-log logs/ses-01_events.csv \\\n"
            "      --protocol protocol.json \\\n"
            "      --subject sub-01 --out data/raw/selfcollected\n"
        ),
    )
    parser.add_argument("--source", required=True, help="会话目录，或上层日期目录")
    parser.add_argument("--source-session", default=None, help="--source 为日期/根目录时指定会话子目录")
    parser.add_argument("--psychopy-log", required=True, help="PsychoPy 事件日志（csv/tsv）")
    parser.add_argument("--protocol", required=True, help="协议文件（JSON/YAML）：freqs/phases/event_codes 等")
    parser.add_argument("--subject", required=True, help="被试标识（输出目录 <out>/<subject>/<session>/）")
    parser.add_argument("--session", default=None, help="输出会话名，默认取源会话目录名")
    parser.add_argument("--out", default="data/raw/selfcollected", help="契约数据根目录")
    parser.add_argument("--onset-field", default="onset", help="日志中的 onset 字段名")
    parser.add_argument("--code-field", default="code", help="日志中的事件码字段名")
    parser.add_argument("--time-unit", choices=["s", "ms"], default="s", help="日志时间单位")
    parser.add_argument("--tolerance-ms", type=float, default=50.0, help="配对容差（毫秒）")
    parser.add_argument(
        "--max-drop-ratio",
        type=float,
        default=0.05,
        help="允许的丢弃比例上限（日志与电平分别计算），默认 0.05",
    )
    parser.add_argument("--n-channels", type=int, default=None, help="meta 缺少通道数时显式指定（含 TRIG）")
    parser.add_argument("--raw-name", default=RAW_NAME, help="原始二进制文件名")
    parser.add_argument("--trigger-label", default=TRIGGER_LABEL, help="TRIG 通道名（用于核对 meta）")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        audit = import_session(
            source=args.source,
            psychopy_log=args.psychopy_log,
            protocol=args.protocol,
            subject=args.subject,
            out_root=args.out,
            session=args.session,
            source_session=args.source_session,
            onset_field=args.onset_field,
            code_field=args.code_field,
            time_unit=args.time_unit,
            tolerance_ms=args.tolerance_ms,
            max_drop_ratio=args.max_drop_ratio,
            n_channels=args.n_channels,
            raw_name=args.raw_name,
            trigger_label=args.trigger_label,
        )
    except (OSError, ValueError) as exc:
        print(f"导入失败：{exc}", file=sys.stderr)
        return 2
    print(format_summary(audit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
