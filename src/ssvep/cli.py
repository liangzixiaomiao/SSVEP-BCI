"""命令行入口：evaluate / realtime / synth / info。

示例：
    python -m ssvep evaluate --model fbcca
    python -m ssvep evaluate --model trca --set preprocess.bandpass_hz=[8,30]
    python -m ssvep realtime --source replay --duration 30
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

from .config import Config, load_config
from .control.gateway import build_gateway
from .data import iter_recordings, load_recording
from .evaluation.compare import compare_models, render_markdown
from .evaluation.evaluator import TRAINING_SCOPES, cross_validate
from .evaluation.split import make_folds
from .models.registry import available_models, create_decoder
from .preprocess.pipeline import preprocess_recording, preprocess_recordings
from .realtime.metrics import summarize
from .realtime.service import RealtimeService
from .realtime.sources import LSLSource, ReplaySource
from .utils import get_logger, make_run_dir, save_config_snapshot, save_json, set_seed

logger = get_logger("cli")


def _common_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument(
        "--config",
        default=os.environ.get("SSVEP_CONFIG", "configs/default.yaml"),
        help="配置文件路径（默认 configs/default.yaml）",
    )
    parser.add_argument("--model", choices=available_models(), help="覆盖配置中的模型")
    parser.add_argument("--set", dest="overrides", action="append", metavar="KEY=VALUE", help="覆盖任意配置项，可重复")
    return parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ssvep", description="SSVEP 脑电解码工程")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("info", parents=[_common_parser()], help="打印最终生效配置")

    evaluate = sub.add_parser("evaluate", parents=[_common_parser()], help="离线交叉验证评估")
    evaluate.add_argument("--folds", type=int, default=None, help="覆盖 evaluation.n_folds")
    evaluate.add_argument(
        "--split",
        choices=["block", "subject", "loso"],
        default=None,
        help="切分策略：block=被试内按块；subject=按被试 k 折；loso=留一被试",
    )

    evaluate.add_argument(
        "--scope",
        choices=list(TRAINING_SCOPES),
        default=None,
        help="需要训练的模型的训练口径：per_subject（默认，按被试分别训练）| pooled（合并训练）",
    )

    compare = sub.add_parser(
        "compare", parents=[_common_parser()], help="同一套折上对比多个模型（含 EEGNet）"
    )
    compare.add_argument(
        "--models", default="cca,fbcca,eegnet", help="逗号分隔的模型名，例如 cca,fbcca,trca,eegnet"
    )
    compare.add_argument("--folds", type=int, default=None, help="覆盖 evaluation.n_folds")
    compare.add_argument(
        "--split",
        choices=["block", "subject", "loso"],
        default=None,
        help="切分策略（所有模型共用同一份折）",
    )
    compare.add_argument(
        "--scope", choices=list(TRAINING_SCOPES), default=None, help="需要训练的模型的训练口径"
    )
    compare.add_argument("--tag", default="compare", help="结果目录后缀，便于区分实验")

    train = sub.add_parser(
        "train", parents=[_common_parser()], help="训练并保存模型产物（EEGNet/TRCA）"
    )
    train.add_argument("--fold", type=int, default=0, help="用第几折的训练集训练（默认 0）")
    train.add_argument(
        "--all", action="store_true", help="用全部试次训练（仅供部署，指标必须来自 evaluate 的折）"
    )
    train.add_argument("--out", default=None, help="模型保存路径（默认 outputs/models/）")

    data = sub.add_parser("data", parents=[_common_parser()], help="数据集校验（事件对齐/类别平衡/可解码性）")
    data.add_argument(
        "action", choices=["check"], help="check：逐被试做一致性校验并落盘日志"
    )

    realtime = sub.add_parser("realtime", parents=[_common_parser()], help="实时回放/LSL 在线解码")
    realtime.add_argument("--source", choices=["replay", "lsl"], default=None)
    realtime.add_argument("--duration", type=float, default=None, help="运行时长（秒，按数据时间轴）")
    realtime.add_argument("--speed", type=float, default=None, help="回放倍速（覆盖 realtime.replay.speed）")
    realtime.add_argument("--no-pace", action="store_true", help="不做实时节奏等待，全速跑完（准确率统计用）")
    realtime.add_argument("--quiet", action="store_true", help="不逐试次打印")

    synth = sub.add_parser("synth", parents=[_common_parser()], help="导出合成数据用于检查")
    synth.add_argument("--out", default="data/raw/synthetic.npz")

    return parser


def _resolve_config(args: argparse.Namespace) -> Config:
    cfg = load_config(args.config, args.model, args.overrides)
    set_seed(int(cfg.get("seed", 42)))
    return cfg


def _model_params(cfg: Config) -> dict:
    return dict(cfg.get("model.params", {}) or {})


def _make_decoder(cfg: Config, epochs=None, srate: float | None = None, stimuli=None):
    name = str(cfg.get("model.name"))
    if epochs is not None:
        stimuli, srate = epochs.stimuli, epochs.srate
    try:
        return create_decoder(name, stimuli, float(srate), _model_params(cfg))
    except ImportError as exc:
        logger.error("%s", exc)
        raise SystemExit(2)


def _print_confusion(matrix: list[list[int]]) -> None:
    for row in matrix:
        print("  " + " ".join(f"{v:4d}" for v in row))


def cmd_info(args: argparse.Namespace) -> int:
    import yaml

    cfg = _resolve_config(args)
    print(yaml.safe_dump(cfg.as_dict(), allow_unicode=True, sort_keys=False))
    print(f"可用模型: {', '.join(available_models())}")
    return 0


def cmd_evaluate(args: argparse.Namespace) -> int:
    cfg = _resolve_config(args)
    model_name = str(cfg.get("model.name"))
    strategy = args.split or str(cfg.get("evaluation.split", "block"))
    logger.info(
        "数据集=%s 模型=%s 切分=%s 配置=%s", cfg.get("dataset.name"), model_name, strategy, cfg.path
    )

    epochs = preprocess_recordings(iter_recordings(cfg), cfg)
    logger.info(
        "试次=%d 被试=%s 通道=%d 窗口=%.2fs 类别=%d",
        len(epochs),
        _subject_summary(epochs),
        epochs.X.shape[1],
        epochs.window_seconds,
        epochs.n_classes,
    )

    params = _model_params(cfg)
    n_folds = int(args.folds or cfg.get("evaluation.n_folds", 4))
    scope = args.scope or str(cfg.get("evaluation.training_scope", "per_subject"))
    splits = _split_context(epochs, strategy)
    factory = lambda: create_decoder(model_name, epochs.stimuli, epochs.srate, params)  # noqa: E731
    try:
        report = cross_validate(
            epochs,
            factory,
            model_name=model_name,
            n_folds=n_folds,
            trial_seconds=cfg.get("evaluation.trial_seconds"),
            verbose=True,
            split_strategy=strategy,
            groups=splits["groups"],
            calibration=cfg.get("evaluation.calibration"),
            subject_labels=splits["subject_labels"],
            training_scope=scope,
        )
    except ImportError as exc:
        logger.error("%s", exc)
        return 2

    report["dataset"] = {
        "name": str(cfg.get("dataset.name")),
        "n_subjects": splits["n_subjects"],
        "subjects": splits["subjects"],
        "params": dict(cfg.get("dataset.params") or {}),
    }
    print()
    print(
        f"模型: {model_name}  试次: {report['n_trials']}  类别: {report['n_classes']}  "
        f"折数: {report['n_folds']}  切分: {report['split']['strategy']}/{report['split']['group_kind']}  "
        f"训练口径: {report['training_scope']}"
    )
    print(f"准确率: {report['accuracy']:.4f}   ITR: {report['itr_bpm']:.2f} bits/min")
    print(
        f"折间: {report['fold_accuracy_mean']:.4f} ± {report['fold_accuracy_std']:.4f}"
        + (
            f"   被试间: {report['subject_accuracy_mean']:.4f} ± {report['subject_accuracy_std']:.4f}"
            f"（最低 {report['subject_accuracy_min']:.4f} / 最高 {report['subject_accuracy_max']:.4f}）"
            if "subject_accuracy_mean" in report
            else ""
        )
    )
    print(f"每类准确率: {report['per_class_accuracy']}")
    print("混淆矩阵（行=真实，列=预测）:")
    _print_confusion(report["confusion"])

    run_dir = make_run_dir(cfg.get("paths.outputs", "outputs"), model_name)
    save_json(run_dir / "metrics.json", report)
    save_config_snapshot(cfg, run_dir / "config.yaml")
    print(f"结果已写入: {run_dir}")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    """同一份试次、同一套折上对比多个模型，输出 Markdown/JSON 对比表。"""
    cfg = _resolve_config(args)
    strategy = args.split or str(cfg.get("evaluation.split", "block"))
    models = [name.strip() for name in str(args.models).split(",") if name.strip()]
    unknown = [name for name in models if name not in available_models()]
    if unknown:
        logger.error("未知模型 %s，可用: %s", unknown, available_models())
        return 2

    epochs = preprocess_recordings(iter_recordings(cfg), cfg)
    splits = _split_context(epochs, strategy)
    logger.info(
        "对比数据集=%s 试次=%d 被试=%d 切分=%s 模型=%s",
        cfg.get("dataset.name"), len(epochs), splits["n_subjects"], strategy, models,
    )

    configured = str(cfg.get("model.name"))
    params = _model_params(cfg)
    per_model = {name: (params if name == configured else {}) for name in models}
    n_folds = int(args.folds or cfg.get("evaluation.n_folds", 4))
    scope = args.scope or str(cfg.get("evaluation.training_scope", "per_subject"))
    try:
        result = compare_models(
            epochs,
            per_model,
            n_folds=n_folds,
            split_strategy=strategy,
            groups=splits["groups"],
            subject_labels=splits["subject_labels"],
            calibration=cfg.get("evaluation.calibration"),
            training_scope=scope,
            trial_seconds=cfg.get("evaluation.trial_seconds"),
            outputs_dir=str(cfg.get("paths.outputs", "outputs")),
            tag=args.tag,
        )
    except ImportError as exc:
        logger.error("%s", exc)
        return 2

    result["dataset"] = {
        "name": str(cfg.get("dataset.name")),
        "n_subjects": splits["n_subjects"],
        "subjects": splits["subjects"],
        "params": dict(cfg.get("dataset.params") or {}),
    }
    run_dir = Path(result["outputs"])
    save_json(run_dir / "comparison.json", result)
    (run_dir / "comparison.md").write_text(render_markdown(result), encoding="utf-8")
    save_config_snapshot(cfg, run_dir / "config.yaml")
    print()
    print(render_markdown(result))
    print(f"对比结果已写入: {run_dir}")
    return 0


def cmd_train(args: argparse.Namespace) -> int:
    """训练需要 fit 的模型并保存产物；默认用一折的训练集，`--all` 才用全部试次。"""
    cfg = _resolve_config(args)
    model_name = str(cfg.get("model.name"))
    epochs = preprocess_recordings(iter_recordings(cfg), cfg)
    decoder = _make_decoder(cfg, epochs=epochs)
    if not decoder.requires_fit:
        logger.error("%s 是免训练基线，请直接用 evaluate/compare", model_name)
        return 2

    if args.all:
        fit_idx = np.arange(len(epochs))
        scope = "all_trials"
    else:
        strategy = str(cfg.get("evaluation.split", "block"))
        splits = _split_context(epochs, strategy)
        plan = make_folds(
            len(epochs), strategy, int(cfg.get("evaluation.n_folds", 4)), splits["groups"]
        )
        if not 0 <= args.fold < plan.n_folds:
            logger.error("折号 %d 越界（共 %d 折）", args.fold, plan.n_folds)
            return 2
        fit_idx = plan.folds[args.fold].train
        scope = f"fold_{args.fold}_train"

    logger.info("训练 %s：%d 个试次（%s）", model_name, len(fit_idx), scope)
    decoder.fit(epochs.X[fit_idx], epochs.y[fit_idx])

    outputs = Path(cfg.get("paths.outputs", "outputs"))
    default_name = f"{model_name}_{time.strftime('%Y%m%d-%H%M%S')}"
    out = Path(args.out) if args.out else outputs / "models" / default_name
    if not out.suffix:
        out = out.with_suffix(".npz" if model_name == "trca" else ".pt")
    decoder.save(out)

    subjects = epochs.meta.get("subject")
    meta = {
        "model": model_name,
        "fit_scope": scope,
        "n_train": int(len(fit_idx)),
        "n_classes": int(epochs.n_classes),
        "n_channels": int(epochs.X.shape[1]),
        "window_seconds": round(epochs.window_seconds, 3),
        "subjects": sorted({str(s) for s in subjects}) if subjects is not None else [],
        "params": _model_params(cfg),
        "seed": int(cfg.get("seed", 42)),
        "artifact": str(out),
        "note": "部署产物；准确率/ITR 必须取 evaluate 的折外结果，不能用本模型自评",
    }
    save_json(out.with_suffix(".json"), meta)
    print(f"模型已保存: {out}")
    print(f"训练口径: {scope}  试次: {len(fit_idx)}  窗口: {epochs.window_seconds:.2f}s")
    print("指标请用: python -m ssvep evaluate / compare（折外评估，禁止用本产物自评）")
    return 0


def _split_context(epochs, strategy: str) -> dict:
    """取出切分所需的分组标签：被试切分用 subject，块切分优先用 block。

    block 分组按“第几块”对齐：一折同时留出所有被试的第 k 块，训练集里每个被试
    只贡献自己的其他块；需要训练的模型再按被试分别 fit，因此不会跨被试共享参数。
    """
    meta = epochs.meta
    subjects = meta.get("subject")
    blocks = meta.get("block")
    if strategy in {"subject", "loso"}:
        if subjects is None:
            raise SystemExit("该数据集不含被试标签，无法按被试切分；请改用 --split block")
        groups = subjects
    else:
        groups = blocks
    unique_subjects = sorted({str(s) for s in subjects}) if subjects is not None else []
    return {
        "groups": groups,
        "subject_labels": subjects,
        "subjects": unique_subjects,
        "n_subjects": len(unique_subjects),
    }


def _subject_summary(epochs) -> str:
    subjects = epochs.meta.get("subject")
    if subjects is None:
        return "-"
    unique = sorted({str(s) for s in subjects})
    return f"{len(unique)}人({','.join(unique[:4])}{'…' if len(unique) > 4 else ''})"


def cmd_realtime(args: argparse.Namespace) -> int:
    cfg = _resolve_config(args)
    model_name = str(cfg.get("model.name"))
    recording = load_recording(cfg)

    # 训练窗口与在线解码窗口必须一致（TRCA/EEGNet 的模板和输入长度绑定）
    realtime_window = float(cfg.get("realtime.window_seconds", 2.0))
    tmin = float(cfg.get("preprocess.tmin", 0.14))
    cfg.set("preprocess.tmax", round(tmin + realtime_window, 6))
    logger.info("在线窗口 %.2fs，训练与解码窗口已对齐", realtime_window)
    epochs = preprocess_recording(recording, cfg)

    decoder = _make_decoder(cfg, epochs=epochs)
    if decoder.requires_fit:
        logger.info("训练 %s（使用全部离线试次）", model_name)
        decoder.fit(epochs.X, epochs.y)

    source_name = args.source or str(cfg.get("realtime.source", "replay"))
    speed = float(args.speed if args.speed is not None else cfg.get("realtime.replay.speed", 1.0))
    pace = bool(cfg.get("realtime.replay.pace", True)) and not args.no_pace
    if source_name == "replay":
        source = ReplaySource(
            recording,
            step_seconds=float(cfg.get("realtime.step_seconds", 0.1)),
            buffer_seconds=float(cfg.get("realtime.replay.buffer_seconds", 30.0)),
            pace=pace,
            speed=speed,
        )
    elif source_name == "lsl":
        try:
            source = LSLSource()
        except (ImportError, RuntimeError) as exc:
            logger.error("%s", exc)
            return 2
    else:
        logger.error("未知数据源: %s", source_name)
        return 2

    run_dir = make_run_dir(cfg.get("paths.outputs", "outputs"), f"realtime_{model_name}")
    save_config_snapshot(cfg, run_dir / "config.yaml")
    gateway = build_gateway(cfg, echo=not args.quiet, sink=run_dir / "commands.jsonl")
    service = RealtimeService(decoder, cfg)

    started = time.perf_counter()
    try:
        decisions = service.run(
            source,
            gateway=gateway,
            duration_seconds=args.duration,
            verbose=not args.quiet,
        )
    finally:
        gateway.close()
    elapsed = time.perf_counter() - started

    summary = summarize(decisions, service.safety_events, elapsed)
    summary.update(
        {
            "model": model_name,
            "source": source_name,
            "gateway": str(cfg.get("control.gateway", "log")),
            "window_seconds": realtime_window,
            "step_seconds": float(cfg.get("realtime.step_seconds", 0.1)),
            "pacing": {"enabled": pace, "speed": speed},
            "debounce": dict(cfg.get("realtime.debounce", {}) or {}),
            "safety": dict(cfg.get("realtime.safety", {}) or {}),
        }
    )

    with (run_dir / "decisions.jsonl").open("w", encoding="utf-8") as fh:
        for decision in decisions:
            fh.write(json.dumps(decision.to_dict(), ensure_ascii=False) + "\n")
    with (run_dir / "safety_events.jsonl").open("w", encoding="utf-8") as fh:
        for event in service.safety_events:
            fh.write(json.dumps(event.to_dict(), ensure_ascii=False) + "\n")
    save_json(run_dir / "summary.json", summary)

    lat = summary["latency_ms"]
    e2e, pipe = lat["end_to_end"], lat["pipeline_per_window"]
    fmt = lambda v: "n/a" if v is None else f"{v:.1f}"  # noqa: E731
    pacing = f"实时 x{speed:g}" if pace else "全速"
    print()
    print(f"模型={model_name}  数据源={source_name}  网关={summary['gateway']}  节奏={pacing}")
    print(
        f"试次={summary['n_trials']}  窗口={summary['n_windows']}  "
        f"窗口准确率={summary['window_accuracy']:.3f}"
    )
    print(
        f"解码指令={summary['n_decoder_commands']}  指令正确率={_num(summary['command_accuracy'])}  "
        f"误指令率={_num(summary['false_command_rate'])}  "
        f"试次首指令命中率={_num(summary['trial_first_command_accuracy'])}  "
        f"指令覆盖率={_num(summary['trial_coverage'])}"
    )
    print(
        f"安全停车={summary['safety_stops']['total']} {summary['safety_stops']['by_reason']}"
    )
    print(
        f"延迟(ms): 算法 p50={fmt(lat['algorithmic']['p50_ms'])} "
        f"/ 处理 p50={fmt(pipe['p50_ms'])} p95={fmt(pipe['p95_ms'])} max={fmt(pipe['max_ms'])} "
        f"/ 端到端 p50={fmt(e2e['p50_ms'])} p95={fmt(e2e['p95_ms'])} max={fmt(e2e['max_ms'])}"
    )
    throughput = summary["throughput"]
    print(
        f"耗时={throughput['elapsed_seconds']:.2f}s  数据时长={throughput['data_seconds']:.1f}s  "
        f"实时倍率={throughput['realtime_factor']}x"
    )
    print(f"记录已写入: {run_dir}")
    return 0


def _num(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def cmd_data(args: argparse.Namespace) -> int:
    """数据校验：形状/事件对齐/类别平衡/可解码性，并落盘 JSON 日志。"""
    if args.action != "check":
        logger.error("未知动作: %s", args.action)
        return 2
    cfg = _resolve_config(args)
    pre = cfg.get("preprocess") or {}
    tmin = float(pre.get("tmin", 0.14))
    tmax = float(pre.get("tmax", 2.14))

    records: list[dict] = []
    errors: list[str] = []
    warnings: list[str] = []
    for recording in iter_recordings(cfg):
        item, rec_errors, rec_warnings = _check_recording(recording, cfg, tmin, tmax)
        records.append(item)
        errors.extend(rec_errors)
        warnings.extend(rec_warnings)

    if not records:
        logger.error("没有加载到任何记录")
        return 1

    base = records[0]
    for item in records[1:]:
        for key in ("srate", "ch_names", "freqs"):
            if item[key] != base[key]:
                errors.append(f"{item['subject']}: {key} 与其他被试不一致")
    n_trials = {item["subject"]: item["n_trials"] for item in records}
    if len(set(n_trials.values())) > 1:
        warnings.append(f"各被试试次数不一致: {n_trials}")

    status = "error" if errors else "ok"
    report = {
        "dataset": str(cfg.get("dataset.name")),
        "dataset_params": dict(cfg.get("dataset.params") or {}),
        "n_recordings": len(records),
        "subjects": [item["subject"] for item in records],
        "preprocess_window": {"tmin": tmin, "tmax": tmax, "seconds": round(tmax - tmin, 3)},
        "summary": {
            "n_trials_total": int(sum(n_trials.values())),
            "n_classes": base["n_classes"],
            "srate": base["srate"],
            "event_interval_seconds": base["event_interval_seconds"],
            "channels": base["ch_names"],
        },
        "records": records,
        "errors": errors,
        "warnings": warnings,
        "status": status,
    }

    run_dir = Path(cfg.get("paths.outputs", "outputs")) / "data_checks" / (
        f"{time.strftime('%Y%m%d-%H%M%S')}_data_check"
    )
    run_dir.mkdir(parents=True, exist_ok=True)
    save_json(run_dir / "report.json", report)
    save_config_snapshot(cfg, run_dir / "config.yaml")

    print(
        f"数据集={report['dataset']}  被试={len(records)}  试次合计={report['summary']['n_trials_total']}  "
        f"类别={base['n_classes']}  采样率={base['srate']:g}Hz  通道={len(base['ch_names'])}  事件间隔={base['event_interval_seconds']}s"
    )
    for item in records:
        print(
            f"  {item['subject']:<6s} 事件={item['n_events']:4d} 试次={item['n_trials']:4d} "
            f"丢弃={item['dropped']:2d} block={item['n_blocks']} 类别平衡={item['label_balance']} "
            f"事件越界={item['events_out_of_range']}"
        )
    for warning in warnings:
        print(f"  [WARN] {warning}")
    for error in errors:
        print(f"  [ERROR] {error}")
    print(f"校验状态: {status}  错误={len(errors)} 警告={len(warnings)}")
    print(f"校验日志: {run_dir / 'report.json'}")
    return 0 if status == "ok" else 1


def _check_recording(recording, cfg: Config, tmin: float, tmax: float) -> tuple[dict, list[str], list[str]]:
    """单条记录的校验项：全部只读，不做任何修正。"""
    import numpy as np

    from .preprocess.pipeline import preprocess_recording

    subject = str(recording.meta.get("subject", "?"))
    errors: list[str] = []
    warnings: list[str] = []
    n_classes = recording.stimuli.n_classes
    data = recording.data

    if not np.isfinite(data).all():
        errors.append(f"{subject}: 数据含 NaN/Inf")
    if len(set(recording.ch_names)) != len(recording.ch_names):
        errors.append(f"{subject}: 通道名重复")
    if recording.srate <= 0:
        errors.append(f"{subject}: 采样率非法 {recording.srate}")
    if len(recording.events) == 0:
        errors.append(f"{subject}: 没有事件")
    if recording.labels.size and (recording.labels.min() < 0 or recording.labels.max() >= n_classes):
        errors.append(f"{subject}: 类别下标越界（0-{n_classes - 1}）")
    if recording.stimuli.freqs.size != n_classes or not np.isfinite(recording.stimuli.freqs).all():
        errors.append(f"{subject}: 刺激频率与类别数不一致或含非法值")

    events = recording.events
    out_of_range = int(np.sum((events < 0) | (events >= data.shape[1]))) if events.size else 0
    if out_of_range:
        errors.append(f"{subject}: {out_of_range} 个事件越界")
    if events.size > 1 and np.any(np.diff(events) <= 0):
        errors.append(f"{subject}: 事件未严格递增（可能 trigger 错位）")
    interval = round(float(np.median(np.diff(events)) / recording.srate), 4) if events.size > 1 else 0.0

    counts = np.bincount(recording.labels, minlength=n_classes) if recording.labels.size else np.zeros(n_classes, int)
    if counts.sum() and counts.min() == 0:
        missing = np.where(counts == 0)[0].tolist()
        warnings.append(f"{subject}: 类别 {missing[:5]} 无试次")
    balance = f"{counts.min()}/{counts.max()}" if counts.sum() else "0/0"

    # 试次提取 dry-run：确认 [-tmin, tmax] 窗口不会越过记录边界
    n_trials, dropped = 0, 0
    try:
        epochs = preprocess_recording(recording, cfg)
        n_trials = len(epochs)
        dropped = int(epochs.meta.get("dropped_trials", 0))
        if dropped:
            warnings.append(f"{subject}: {dropped} 个试次因窗口越界被丢弃")
        if not np.isfinite(epochs.X).all():
            errors.append(f"{subject}: 预处理后含 NaN/Inf")
    except Exception as exc:  # noqa: BLE001 - 校验要收集问题而不是中断
        errors.append(f"{subject}: 预处理失败 {exc}")

    blocks = recording.trial_meta.get("block")
    item = {
        "subject": subject,
        "session": recording.meta.get("session"),
        "n_channels": int(data.shape[0]),
        "n_samples": int(data.shape[1]),
        "duration_seconds": round(recording.duration, 2),
        "srate": recording.srate,
        "ch_names": list(recording.ch_names),
        "n_events": int(len(events)),
        "n_trials": int(n_trials),
        "dropped": int(dropped),
        "n_classes": int(n_classes),
        "freqs": [round(float(f), 3) for f in recording.stimuli.freqs],
        "n_blocks": int(len(np.unique(blocks))) if blocks is not None else 0,
        "event_interval_seconds": interval,
        "events_out_of_range": out_of_range,
        "label_counts": counts.tolist(),
        "label_balance": balance,
        "trigger_source": recording.meta.get("trigger_source", "explicit_events"),
    }
    if blocks is None:
        warnings.append(f"{subject}: 缺少 block 标签，block 切分将退化为按时间顺序切")
    return item, errors, warnings


def cmd_synth(args: argparse.Namespace) -> int:
    cfg = _resolve_config(args)
    recording = load_recording(cfg)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez(
        out,
        data=recording.data,
        srate=recording.srate,
        events=recording.events,
        labels=recording.labels,
        freqs=recording.stimuli.freqs,
        phases=recording.stimuli.phases,
        ch_names=np.asarray(recording.ch_names),
    )
    print(
        f"已导出 {out} | 通道={recording.n_channels} 时长={recording.duration:.1f}s "
        f"试次={len(recording.events)}"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {
        "info": cmd_info,
        "evaluate": cmd_evaluate,
        "compare": cmd_compare,
        "train": cmd_train,
        "realtime": cmd_realtime,
        "synth": cmd_synth,
        "data": cmd_data,
    }
    try:
        return handlers[args.command](args)
    except SystemExit as exc:
        return int(exc.code or 0)
    except (FileNotFoundError, KeyError, ValueError) as exc:
        logger.error("%s", exc)
        return 2


if __name__ == "__main__":
    sys.exit(main())
