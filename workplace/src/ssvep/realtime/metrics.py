"""在线运行指标：窗口准确率、指令正确率、试次命中率与延迟分布。

延迟口径（离线回放，均为数据源时间轴 / 本机 wall clock 实测，不含真实采集与串口）：
- 算法延迟  = 窗口结束样点 - 刺激 onset：滑窗本身决定的不可压缩延迟；
- 处理延迟  = 单窗口 预处理 + 解码 + 防抖 + 网关记录 的实测耗时；
- 端到端    = 算法延迟 + 处理延迟（本阶段对“采集->指令”的保守上界）。
"""

from __future__ import annotations

from collections import Counter
from typing import Iterable, Sequence

import numpy as np

from .service import Decision


def latency_stats(values: Iterable[float]) -> dict[str, float | int | None]:
    arr = np.asarray([v for v in values if v is not None], dtype=float)
    if arr.size == 0:
        return {"n": 0, "mean_ms": None, "p50_ms": None, "p95_ms": None, "max_ms": None}
    return {
        "n": int(arr.size),
        "mean_ms": round(float(arr.mean()), 3),
        "p50_ms": round(float(np.percentile(arr, 50)), 3),
        "p95_ms": round(float(np.percentile(arr, 95)), 3),
        "max_ms": round(float(arr.max()), 3),
    }


def _trial_commands(decisions: Sequence[Decision]) -> dict[int, list[str]]:
    """按试次收集解码指令序列（不含安全停车）。"""
    out: dict[int, list[str]] = {}
    for d in decisions:
        if d.reason == "decoder" and d.emitted and d.command is not None:
            out.setdefault(d.trial, []).append(d.command)
    return out


def summarize(
    decisions: Sequence[Decision],
    safety_events: Sequence = (),
    elapsed_seconds: float | None = None,
) -> dict:
    """把一次在线运行的决策流汇总成可落盘的指标。"""
    n_windows = len(decisions)
    labeled = [d for d in decisions if d.true_label is not None]
    window_correct = sum(1 for d in labeled if d.true_label == d.pred_label)
    window_accuracy = window_correct / len(labeled) if labeled else 0.0

    commands = [d for d in decisions if d.reason == "decoder" and d.emitted]
    command_correct = sum(1 for d in commands if d.true_label is not None and d.command == d.expected_command)
    command_accuracy = command_correct / len(commands) if commands else None
    false_command_rate = (1.0 - command_accuracy) if command_accuracy is not None else None

    trials = sorted({d.trial for d in decisions})
    per_trial = _trial_commands(decisions)
    lenient_correct = strict_correct = no_command = 0
    conflicts = 0
    for trial in trials:
        expected = next(
            (d.expected_command for d in decisions if d.trial == trial and d.expected_command), None
        )
        emitted = per_trial.get(trial, [])
        if not emitted:
            no_command += 1
            continue
        if len(set(emitted)) > 1:
            conflicts += 1
        if emitted[0] == expected:
            lenient_correct += 1
        if all(cmd == expected for cmd in emitted):
            strict_correct += 1
    n_trials = len(trials)

    safety_counts = Counter(event.reason for event in safety_events)
    n_commands_emitted = len(commands) + len(safety_events)

    # 延迟只统计“真正下发的解码指令”，安全停车不计入端到端分布
    e2e = latency_stats(d.e2e_ms for d in commands)
    algorithmic = latency_stats(d.algorithmic_ms for d in commands)
    pipeline_all = latency_stats(d.pipeline_ms for d in decisions)
    data_seconds = max((d.window_end for d in decisions), default=0.0)

    return {
        "n_trials": n_trials,
        "n_windows": n_windows,
        "window_accuracy": round(window_accuracy, 4),
        "n_decoder_commands": len(commands),
        "command_accuracy": round(command_accuracy, 4) if command_accuracy is not None else None,
        "false_command_rate": round(false_command_rate, 4) if false_command_rate is not None else None,
        "trial_first_command_accuracy": round(lenient_correct / n_trials, 4) if n_trials else None,
        "trial_all_commands_accuracy": round(strict_correct / n_trials, 4) if n_trials else None,
        "trial_coverage": round((n_trials - no_command) / n_trials, 4) if n_trials else None,
        "trials_without_command": no_command,
        "trials_with_conflicting_commands": conflicts,
        "safety_stops": {"total": len(safety_events), "by_reason": dict(sorted(safety_counts.items()))},
        "commands_total": n_commands_emitted,
        "latency_ms": {
            "end_to_end": e2e,
            "algorithmic": algorithmic,
            "pipeline_per_window": pipeline_all,
        },
        "throughput": {
            "elapsed_seconds": round(elapsed_seconds, 4) if elapsed_seconds is not None else None,
            "data_seconds": round(data_seconds, 3),
            "realtime_factor": (
                round(data_seconds / elapsed_seconds, 3)
                if elapsed_seconds and elapsed_seconds > 0
                else None
            ),
        },
    }
