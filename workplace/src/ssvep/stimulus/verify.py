"""离线同步校验：无屏幕、无采集设备时验证刺激时序链路。

做四件事：
1. 用模拟显示器按标称刷新率跑完整会话，逐帧记录时间戳与 trigger；
2. 统计实测刷新率、帧抖动、丢帧、每类闪烁频率与占空比；
3. 校验 trigger 码序、数量、标签映射与发送延迟；
4. 用「量化后的实际频率」合成 EEG 并走一遍真实解码链（CCA/FBCCA），
   同时用「请求频率表」做对照，证明解码必须使用实际频率。

所有数值来自模拟时钟，只能说明帧计划与码序自洽，**不能**当作屏幕实测性能；
真机需用 photodiode / 示波器或 `stimulus check` 复测。
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import numpy as np

from ..data.base import RawRecording, StimulusSet
from ..models.registry import create_decoder
from ..preprocess.pipeline import preprocess_recording
from ..utils import get_logger, make_run_dir, save_config_snapshot, save_json
from .display import MockDisplay
from .paradigm import StimulusPlan
from .runner import run_session
from .timing import build_checks, checks_passed, summarize_session
from .triggers import build_trigger

logger = get_logger("stimulus.verify")


def _write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fields})


def _pink_noise(shape: tuple[int, int], rng: np.random.Generator, srate: float) -> np.ndarray:
    white = rng.standard_normal(shape)
    freqs = np.fft.rfftfreq(shape[1], d=1.0 / srate)
    freqs[0] = freqs[1] if len(freqs) > 1 else 1.0
    spectrum = np.fft.rfft(white, axis=1) / np.sqrt(freqs)[None, :]
    noise = np.fft.irfft(spectrum, n=shape[1], axis=1)
    return noise / (noise.std(axis=1, keepdims=True) + 1e-12)


def synth_from_plan(
    plan: StimulusPlan,
    *,
    srate: float,
    snr_db: float,
    repeats: int = 6,
    n_channels: int = 8,
    seed: int = 1,
) -> RawRecording:
    """按计划的**实际频率**合成 SSVEP：多谐波正弦 + 1/f 噪声。

    仅用于校验「频率表-标签-解码链」是否自洽，不代表真实数据性能。
    """
    rng = np.random.default_rng(seed)
    stim_seconds = plan.timing.stim_frames / plan.refresh_hz
    window_end = float(plan.decode_window[1]) if plan.decode_window else stim_seconds
    gen_seconds = max(stim_seconds, window_end + 0.1)
    stim_len = int(round(gen_seconds * srate))
    rest_len = int(round(0.4 * srate))

    trials = [t for t in plan.trials for _ in range(max(repeats, 1))]
    total = rest_len + len(trials) * (stim_len + rest_len)
    data = _pink_noise((n_channels, total), rng, srate)
    ch_pos = np.linspace(-1.0, 1.0, n_channels)
    spatial = np.exp(-(ch_pos**2) / (2 * 0.55**2))

    t = np.arange(stim_len) / srate
    events: list[int] = []
    labels: list[int] = []
    cursor = rest_len // 2
    for trial in trials:
        stim_class = plan.classes[trial.label]
        src = np.zeros(stim_len)
        for harmonic in range(1, 4):
            if stim_class.actual_hz * harmonic < srate / 2.0:
                src += np.sin(
                    2.0 * np.pi * stim_class.actual_hz * harmonic * t + harmonic * stim_class.phase_rad
                ) / harmonic
        gain = np.sqrt(10.0 ** (snr_db / 10.0) / (np.mean(src**2) + 1e-12))
        data[:, cursor : cursor + stim_len] += gain * np.outer(spatial, src)
        events.append(cursor)
        labels.append(int(trial.label))
        cursor += stim_len + rest_len

    return RawRecording(
        data=data,
        srate=srate,
        ch_names=[f"O{i + 1}" for i in range(n_channels)],
        events=np.asarray(events),
        labels=np.asarray(labels),
        stimuli=plan.stimulus_set(),
        meta={"source": "stimulus_plan_synth", "snr_db": snr_db},
    )


def decode_cross_check(
    cfg: Any,
    plan: StimulusPlan,
    *,
    decoder: str | None = None,
    repeats: int = 6,
    seed: int = 1,
) -> dict[str, Any]:
    """合成 EEG -> 预处理 -> 解码，分别用「实际频率表」与「请求频率表」。"""
    srate = float(cfg.get("dataset.params.srate", 250.0))
    snr_db = float(cfg.get("dataset.params.snr_db", -18.0))
    recording = synth_from_plan(plan, srate=srate, snr_db=snr_db, repeats=repeats, seed=seed)
    epochs = preprocess_recording(recording, cfg)

    name = str(decoder or cfg.get("model.name", "cca"))
    params = dict(cfg.get("model.params", {}) or {})

    def _accuracy(stimuli: StimulusSet) -> float:
        model = create_decoder(
            name, stimuli, epochs.srate, params, deep=dict(cfg.get("models.deep") or {})
        )
        if getattr(model, "requires_fit", False):
            model.fit(epochs.X, epochs.y)
        prediction = model.predict(epochs.X)
        return float(np.mean(prediction == epochs.y))

    accuracy_actual = _accuracy(plan.stimulus_set())
    quantized = any(abs(c.freq_error) > 1e-9 for c in plan.classes)
    accuracy_requested = _accuracy(plan.requested_stimulus_set()) if quantized else None

    return {
        "decoder": name,
        "n_trials": int(len(epochs)),
        "window_seconds": round(epochs.window_seconds, 3),
        "srate": srate,
        "snr_db": snr_db,
        "attention": "合成数据仅验证链路自洽，不代表真实被试性能",
        "accuracy_actual": round(accuracy_actual, 4),
        "accuracy_requested": round(accuracy_requested, 4) if accuracy_requested is not None else None,
    }


def write_artifacts(
    run_dir: str | Path,
    plan: StimulusPlan,
    session: Any,
    summary: dict[str, Any],
    cfg: Any,
) -> Path:
    """统一落盘：参数表、逐帧日志、trigger 日志、统计结果、配置快照。"""
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    save_json(run_dir / "plan.json", plan.to_dict())
    _write_csv(
        run_dir / "freq_table.csv",
        [
            {
                "label": c.index,
                "requested_hz": c.requested_hz,
                "actual_hz": round(c.actual_hz, 4),
                "frames_per_cycle": c.frames_per_cycle,
                "duty": round(c.duty, 4),
                "phase_pi": c.phase_pi,
                "freq_error": round(c.freq_error, 5),
            }
            for c in plan.classes
        ],
        ["label", "requested_hz", "actual_hz", "frames_per_cycle", "duty", "phase_pi", "freq_error"],
    )
    _write_csv(
        run_dir / "frames.csv",
        session.frames,
        [
            "frame",
            "t_expected",
            "t_abs",
            "t_rel",
            "phase",
            "trial",
            "block",
            "label",
            "blocks_on",
            "trigger_code",
            "trigger_name",
        ],
    )
    _write_csv(
        run_dir / "triggers.csv",
        [event.to_row() for event in session.triggers],
        [
            "index",
            "code",
            "name",
            "label",
            "trial",
            "block",
            "phase",
            "frame",
            "mode",
            "t_send",
            "latency_ms",
        ],
    )
    save_json(run_dir / "summary.json", summary)
    save_config_snapshot(cfg, run_dir / "config.yaml")
    return run_dir


def run_verification(
    cfg: Any,
    plan: StimulusPlan,
    *,
    jitter_ms: float = 0.0,
    drop_rate: float = 0.0,
    seed: int = 0,
    decoder: str | None = None,
    max_trials: int | None = None,
    out_dir: str | Path | None = None,
    skip_decode: bool = False,
    verbose: bool = False,
) -> dict[str, Any]:
    display = MockDisplay(
        plan.refresh_hz, jitter_ms=jitter_ms, drop_rate=drop_rate, seed=seed
    )
    trigger = build_trigger(cfg, backend=str(cfg.get("stimulus.trigger.backend", "mock")))

    session = run_session(plan, display, trigger, cfg, max_trials=max_trials, verbose=verbose)
    summary = summarize_session(session)

    decode = None
    if not skip_decode:
        decode = decode_cross_check(cfg, plan, decoder=decoder)

    checks = build_checks(summary, plan, decode=decode)
    summary["checks"] = checks
    summary["passed"] = checks_passed(checks)
    summary["decode"] = decode
    summary["simulated"] = True
    summary["simulation"] = {
        "clock": "MockDisplay 标称刷新率推进",
        "jitter_ms": jitter_ms,
        "drop_rate": drop_rate,
        "note": "模拟时间不代表屏幕实测，真机需 photodiode/示波器复测",
    }

    run_dir = Path(out_dir) if out_dir else make_run_dir(
        cfg.get("stimulus.outputs", "outputs/stimulus"), "verify"
    )
    write_artifacts(run_dir, plan, session, summary, cfg)

    logger.info("同步校验产物已写入 %s", run_dir)
    return {"summary": summary, "checks": checks, "decode": decode, "run_dir": str(run_dir)}
