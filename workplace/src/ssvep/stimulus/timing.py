"""时序统计与校验规则。

全部指标都来自「逐帧时间戳 + trigger 事件」日志，硬件运行与模拟运行共用同一套
计算，因此模拟日志能提前暴露帧计划/码序问题；但模拟值不能当作屏幕实测性能。
"""

from __future__ import annotations

from collections import Counter
from typing import Any

import numpy as np

from .display import FrameState
from .triggers import TriggerEvent


def frame_stats(times: list[float] | np.ndarray, nominal_hz: float) -> dict[str, Any]:
    """帧间隔统计；measured_hz 用中位间隔估计，抗偶发卡顿。"""
    arr = np.asarray(times, dtype=float)
    if arr.size < 3:
        return {"n_frames": int(arr.size), "measured_hz": None, "nominal_hz": nominal_hz}
    diffs = np.diff(arr)
    period = float(np.median(diffs))
    nominal_period = 1.0 / float(nominal_hz) if nominal_hz > 0 else None
    dropped = int(np.sum(diffs > 1.5 * period))
    return {
        "n_frames": int(arr.size),
        "nominal_hz": float(nominal_hz),
        "measured_hz": round(1.0 / period, 4) if period > 0 else None,
        "period_ms": round(period * 1000.0, 3),
        "mean_ms": round(float(diffs.mean()) * 1000.0, 3),
        "std_ms": round(float(diffs.std()) * 1000.0, 3),
        "min_ms": round(float(diffs.min()) * 1000.0, 3),
        "max_ms": round(float(diffs.max()) * 1000.0, 3),
        "p95_ms": round(float(np.percentile(diffs, 95)) * 1000.0, 3),
        "p99_ms": round(float(np.percentile(diffs, 99)) * 1000.0, 3),
        "dropped_frames": dropped,
        "nominal_period_ms": round(nominal_period * 1000.0, 3) if nominal_period else None,
    }


def measure_refresh(display: Any, n_frames: int, nominal_hz: float) -> dict[str, Any]:
    """连续翻空屏 n 帧，测真实刷新率。display 必须已 open。"""
    blank = FrameState(phase="refresh")
    times = []
    for _ in range(int(n_frames)):
        display.draw_frame(blank)
        times.append(float(display.flip()))
    return frame_stats(times, nominal_hz)


def flicker_stats(rows: list[dict[str, Any]], plan: Any) -> list[dict[str, Any]]:
    """按类别统计刺激期「亮」状态：实测频率（上升沿间隔）与占空比。"""
    stim_rows = [r for r in rows if r["phase"] == "stim"]
    out: list[dict[str, Any]] = []
    for stim_class in plan.classes:
        subset = [r for r in stim_rows if r["label"] == stim_class.index]
        if not subset:
            continue
        on = np.asarray(
            [int(r["blocks_on"].split(",")[stim_class.index]) for r in subset], dtype=int
        )
        times = np.asarray([r["t_rel"] for r in subset], dtype=float)
        rising = [i for i in range(1, len(on)) if on[i] == 1 and on[i - 1] == 0]
        if len(rising) >= 2:
            periods = np.diff(times[rising])
            measured_hz = float(1.0 / np.median(periods))
        else:
            measured_hz = None
        out.append(
            {
                "label": stim_class.index,
                "actual_hz": round(stim_class.actual_hz, 4),
                "measured_hz": round(measured_hz, 4) if measured_hz else None,
                "frames_per_cycle": stim_class.frames_per_cycle,
                "duty": round(float(on.mean()), 4),
                "design_duty": round(stim_class.duty, 4),
                "n_cycles": len(rising),
                "n_frames": int(len(on)),
            }
        )
    return out


def trigger_stats(events: list[TriggerEvent]) -> dict[str, Any]:
    by_code = Counter(e.code for e in events)
    onsets = [e for e in events if e.name == "class_onset"]
    after_flip = [e.latency_ms for e in events if e.mode == "after_flip" and e.latency_ms is not None]
    on_flip = [e for e in events if e.mode == "on_flip"]
    monotonic = all(
        events[i].t_send <= events[i + 1].t_send + 1e-6 for i in range(len(events) - 1)
    )
    return {
        "n_events": len(events),
        "by_code": {str(k): v for k, v in sorted(by_code.items())},
        "onset_codes": [e.code for e in onsets],
        "onset_labels": [e.label for e in onsets],
        "n_on_flip": len(on_flip),
        "n_after_flip": len(events) - len(on_flip),
        "monotonic": bool(monotonic),
        "latency_ms": {
            "n": len(after_flip),
            "mean": round(float(np.mean(after_flip)), 3) if after_flip else None,
            "max": round(float(np.max(after_flip)), 3) if after_flip else None,
            "p95": round(float(np.percentile(after_flip, 95)), 3) if after_flip else None,
        },
    }


def summarize_session(session: Any) -> dict[str, Any]:
    plan = session.plan
    rows = session.frames
    times = [r["t_abs"] for r in rows]
    stats = frame_stats(times, plan.refresh_hz)
    drift = (
        max(abs(r["t_rel"] - r["t_expected"]) for r in rows) if rows else None
    )
    return {
        "n_frames": len(rows),
        "duration_seconds": round(session.duration, 3),
        "planned_seconds": round(plan.total_seconds, 3),
        "aborted": session.aborted,
        "refresh": stats,
        "clock_drift_ms": round(drift * 1000.0, 3) if drift is not None else None,
        "flicker": flicker_stats(rows, plan),
        "triggers": trigger_stats(session.triggers),
        "meta": dict(session.meta),
    }


def build_checks(
    summary: dict[str, Any],
    plan: Any,
    *,
    decode: dict[str, Any] | None = None,
    nominal_hz: float | None = None,
) -> list[dict[str, Any]]:
    """把统计结果变成可读的通过/失败项。level=fail 参与最终判定，info 仅报告。"""
    nominal = float(nominal_hz or plan.refresh_hz)
    checks: list[dict[str, Any]] = []

    refresh = summary["refresh"]
    measured = refresh.get("measured_hz")
    ok = measured is not None and abs(measured - nominal) / nominal <= 0.01
    checks.append(
        {
            "name": "刷新率实测偏差 <= 1%",
            "level": "fail",
            "ok": bool(ok),
            "detail": f"标称 {nominal:.2f} Hz / 实测 {measured if measured else 'n/a'} Hz"
            if measured
            else "帧数不足，无法估计刷新率",
        }
    )

    period_ms = refresh.get("nominal_period_ms") or (1000.0 / nominal)
    p99 = refresh.get("p99_ms")
    checks.append(
        {
            "name": "帧间隔 P99 <= 1.5 帧",
            "level": "fail",
            "ok": p99 is not None and p99 <= 1.5 * period_ms,
            "detail": f"P99 {p99} ms / 上限 {1.5 * period_ms:.2f} ms",
        }
    )

    checks.append(
        {
            "name": "无丢帧",
            "level": "fail",
            "ok": int(refresh.get("dropped_frames", 0)) == 0,
            "detail": f"检测到 {refresh.get('dropped_frames', 0)} 次 >1.5 帧间隔",
        }
    )

    worst_freq = 0.0
    freq_detail = []
    duty_bad = []
    for item in summary["flicker"]:
        if item["measured_hz"] is None:
            freq_detail.append(f"类{item['label']}: 无上升沿")
            continue
        rel = abs(item["measured_hz"] - item["actual_hz"]) / item["actual_hz"]
        worst_freq = max(worst_freq, rel)
        freq_detail.append(
            f"类{item['label']}: 实测 {item['measured_hz']:.3f}Hz / 设计 {item['actual_hz']:.3f}Hz"
        )
        if abs(item["duty"] - item["design_duty"]) > 0.02:
            duty_bad.append(f"类{item['label']} 占空比 {item['duty']:.2f}")
    checks.append(
        {
            "name": "闪烁频率实测偏差 <= 2%",
            "level": "fail",
            "ok": worst_freq <= 0.02 and bool(freq_detail),
            "detail": f"最大偏差 {worst_freq:.2%}；" + "，".join(freq_detail),
        }
    )
    checks.append(
        {
            "name": "占空比与设计一致（±0.02）",
            "level": "fail",
            "ok": not duty_bad,
            "detail": "，".join(duty_bad) if duty_bad else "全部一致",
        }
    )

    trig = summary["triggers"]
    expected = [t.label for t in plan.trials][: summary["meta"].get("n_trials_run", plan.n_trials)]
    checks.append(
        {
            "name": "刺激起始码数量与标签映射正确",
            "level": "fail",
            "ok": trig["onset_labels"] == expected,
            "detail": f"实际 {len(trig['onset_labels'])} 个起始码，期望 {len(expected)} 个；"
            f"标签序列{'一致' if trig['onset_labels'] == expected else '不一致'}",
        }
    )
    checks.append(
        {
            "name": "trigger 时间戳单调",
            "level": "fail",
            "ok": bool(trig["monotonic"]),
            "detail": "按发送顺序递增" if trig["monotonic"] else "存在时间戳回退",
        }
    )

    latency = trig["latency_ms"]
    if latency["n"] > 0:
        threshold = period_ms  # 1 帧
        checks.append(
            {
                "name": "串口/后置发送延迟 <= 1 帧",
                "level": "fail",
                "ok": latency["max"] is not None and latency["max"] <= threshold,
                "detail": f"最大 {latency['max']} ms / 上限 {threshold:.2f} ms",
            }
        )
    else:
        checks.append(
            {
                "name": "trigger 发送模式",
                "level": "info",
                "ok": True,
                "detail": "全部为 flip 回调内发送（并口/模拟同步模式），硬件脉冲延迟需光电/示波器测量",
            }
        )

    if decode:
        checks.append(
            {
                "name": "实际频率表解码自洽（准确率 >= 0.75）",
                "level": "fail",
                "ok": decode.get("accuracy_actual", 0.0) >= 0.75,
                "detail": f"实际频率表 {decode.get('accuracy_actual'):.3f}"
                f"（{decode.get('decoder')}，合成 SNR {decode.get('snr_db')} dB，"
                f"{decode.get('n_trials')} 试次）；仅验证链路自洽，不代表真实性能",
            }
        )
        if decode.get("accuracy_requested") is not None:
            checks.append(
                {
                    "name": "频率表对照：请求频率 vs 实际频率（仅参考）",
                    "level": "info",
                    "ok": True,
                    "detail": (
                        f"实际表 {decode['accuracy_actual']:.3f} / 请求表 "
                        f"{decode['accuracy_requested']:.3f}；低 SNR 下 CCA 对 0.5Hz 级偏差不敏感，"
                        "方向不作判定，频率一致性以帧计数校验为准"
                    ),
                }
            )
    return checks


def checks_passed(checks: list[dict[str, Any]]) -> bool:
    return all(c["ok"] for c in checks if c["level"] == "fail")
