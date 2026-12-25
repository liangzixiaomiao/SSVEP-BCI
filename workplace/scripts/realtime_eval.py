#!/usr/bin/env python
"""可复现的在线链路评测：回放 -> 滑窗解码 -> 防抖 -> 安全兜底 -> mock 网关。

产出（全部为模拟环境，不连接任何真实硬件）：
- outputs/realtime_eval/<case>/{summary.json, decisions.jsonl, safety_events.jsonl, commands.jsonl, config.yaml}
- outputs/realtime_eval/comparison.json

用法：
    PYTHONPATH=src python scripts/realtime_eval.py
    PYTHONPATH=src python scripts/realtime_eval.py --paced-seconds 12
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ssvep.config import load_config  # noqa: E402
from ssvep.control.gateway import LogGateway  # noqa: E402
from ssvep.data import load_recording  # noqa: E402
from ssvep.models.registry import create_decoder  # noqa: E402
from ssvep.preprocess.pipeline import preprocess_recording  # noqa: E402
from ssvep.realtime.metrics import summarize  # noqa: E402
from ssvep.realtime.service import RealtimeService  # noqa: E402
from ssvep.realtime.sources import ReplaySource  # noqa: E402
from ssvep.utils import save_config_snapshot, save_json, set_seed  # noqa: E402

DEFAULT_OUT = ROOT / "outputs" / "realtime_eval"


def _prepare(cfg):
    recording = load_recording(cfg)
    window = float(cfg.get("realtime.window_seconds", 1.4))
    tmin = float(cfg.get("preprocess.tmin", 0.14))
    cfg.set("preprocess.tmax", round(tmin + window, 6))
    epochs = preprocess_recording(recording, cfg)
    decoder = create_decoder(
        str(cfg.get("model.name")), epochs.stimuli, epochs.srate, dict(cfg.get("model.params") or {})
    )
    if decoder.requires_fit:
        decoder.fit(epochs.X, epochs.y)
    return recording, decoder


def _write_jsonl(path: Path, rows) -> None:
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def run_case(
    name: str,
    cfg,
    recording,
    decoder,
    out_dir: Path,
    pace: bool = False,
    speed: float = 1.0,
    duration_seconds: float | None = None,
    overrides: dict | None = None,
) -> dict:
    cfg.set("realtime.replay.pace", pace)
    cfg.set("realtime.replay.speed", speed)
    for key, value in (overrides or {}).items():
        cfg.set(key, value)

    case_dir = out_dir / name
    if case_dir.exists():
        shutil.rmtree(case_dir)
    case_dir.mkdir(parents=True)
    save_config_snapshot(cfg, case_dir / "config.yaml")

    source = ReplaySource(
        recording,
        step_seconds=float(cfg.get("realtime.step_seconds", 0.2)),
        buffer_seconds=float(cfg.get("realtime.replay.buffer_seconds", 30.0)),
        pace=pace,
        speed=speed,
    )
    gateway = LogGateway(sink=case_dir / "commands.jsonl", echo=False)
    service = RealtimeService(decoder, cfg)

    started = time.perf_counter()
    decisions = service.run(source, gateway=gateway, duration_seconds=duration_seconds, verbose=False)
    elapsed = time.perf_counter() - started
    gateway.close()

    summary = summarize(decisions, service.safety_events, elapsed)
    summary.update(
        {
            "case": name,
            "model": str(cfg.get("model.name")),
            "source": "replay",
            "gateway": str(cfg.get("control.gateway", "log")),
            "window_seconds": float(cfg.get("realtime.window_seconds", 1.4)),
            "step_seconds": float(cfg.get("realtime.step_seconds", 0.2)),
            "pacing": {"enabled": pace, "speed": speed},
            "debounce": dict(cfg.get("realtime.debounce", {}) or {}),
            "safety": dict(cfg.get("realtime.safety", {}) or {}),
        }
    )
    save_json(case_dir / "summary.json", summary)
    _write_jsonl(case_dir / "decisions.jsonl", (d.to_dict() for d in decisions))
    _write_jsonl(case_dir / "safety_events.jsonl", (e.to_dict() for e in service.safety_events))
    return summary


def _row(summary: dict) -> dict:
    lat = summary["latency_ms"]
    return {
        "case": summary["case"],
        "trials": summary["n_trials"],
        "windows": summary["n_windows"],
        "window_acc": summary["window_accuracy"],
        "decoder_commands": summary["n_decoder_commands"],
        "command_acc": summary["command_accuracy"],
        "trial_acc": summary["trial_first_command_accuracy"],
        "coverage": summary["trial_coverage"],
        "safety_stops": summary["safety_stops"]["total"],
        "safety_reasons": summary["safety_stops"]["by_reason"],
        "algorithmic_p50_ms": lat["algorithmic"]["p50_ms"],
        "pipeline_p50_ms": lat["pipeline_per_window"]["p50_ms"],
        "pipeline_p95_ms": lat["pipeline_per_window"]["p95_ms"],
        "e2e_p50_ms": lat["end_to_end"]["p50_ms"],
        "e2e_p95_ms": lat["end_to_end"]["p95_ms"],
        "elapsed_s": summary["throughput"]["elapsed_seconds"],
        "realtime_factor": summary["throughput"]["realtime_factor"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SSVEP 在线链路离线评测")
    parser.add_argument("--config", default=str(ROOT / "configs/default.yaml"))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--paced-seconds", type=float, default=12.0, help="实时节奏对照的运行时长")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    set_seed(int(cfg.get("seed", 42)))
    recording, decoder = _prepare(cfg)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    base_debounce = dict(cfg.get("realtime.debounce", {}) or {})
    base_safety = dict(cfg.get("realtime.safety", {}) or {})

    summaries = []
    # 1) 默认配置：防抖 + 安全兜底，全速跑完（准确率不受节奏影响）
    summaries.append(run_case("default", cfg, recording, decoder, out_dir))

    # 2) 防抖关闭对照：每窗都下发，暴露误触发
    summaries.append(
        run_case(
            "debounce_off",
            cfg,
            recording,
            decoder,
            out_dir,
            overrides={
                "realtime.debounce": {"window": 1, "min_votes": 1, "cooldown_seconds": 0.0},
            },
        )
    )
    cfg.set("realtime.debounce", base_debounce)

    # 3) 低置信度停车对照：提高置信度门限并缩短连续判定，观察安全兜底触发
    summaries.append(
        run_case(
            "safety_low_conf",
            cfg,
            recording,
            decoder,
            out_dir,
            overrides={
                "realtime.safety": {**base_safety, "low_confidence": 0.35, "low_conf_patience": 1},
            },
        )
    )
    cfg.set("realtime.safety", base_safety)

    # 4) 安全兜底关闭对照：无指令期间保持上一条指令（对照组，非可上线配置）
    summaries.append(
        run_case(
            "safety_off",
            cfg,
            recording,
            decoder,
            out_dir,
            overrides={"realtime.safety": {**base_safety, "enabled": False}},
        )
    )
    cfg.set("realtime.safety", base_safety)

    # 5) 实时节奏：按 1x 真实时间推进，验证“模拟在线”与延迟
    summaries.append(
        run_case(
            "paced_realtime",
            cfg,
            recording,
            decoder,
            out_dir,
            pace=True,
            speed=1.0,
            duration_seconds=args.paced_seconds,
        )
    )

    rows = [_row(s) for s in summaries]
    save_json(out_dir / "comparison.json", {"cases": rows})

    header = (
        f"{'case':<16}{'trials':>7}{'windows':>8}{'win_acc':>9}{'cmds':>6}{'cmd_acc':>9}"
        f"{'trial_acc':>10}{'cover':>7}{'stops':>7}{'e2e_p50':>9}{'pipe_p50':>9}{'pipe_p95':>9}"
    )
    print(header)
    for row in rows:
        def fmt(value, spec=".3f"):
            return "n/a" if value is None else format(value, spec)

        print(
            f"{row['case']:<16}{row['trials']:>7}{row['windows']:>8}{fmt(row['window_acc']):>9}"
            f"{row['decoder_commands']:>6}{fmt(row['command_acc']):>9}{fmt(row['trial_acc']):>10}"
            f"{fmt(row['coverage']):>7}{row['safety_stops']:>7}{fmt(row['e2e_p50_ms'], '.1f'):>9}"
            f"{fmt(row['pipeline_p50_ms'], '.1f'):>9}{fmt(row['pipeline_p95_ms'], '.1f'):>9}"
        )
    print(f"\n结果目录: {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
