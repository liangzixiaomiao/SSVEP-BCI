"""命令行入口：evaluate / compare / train / realtime / synth / data / info / stimulus。

示例：
    python -m ssvep evaluate --model fbcca
    python -m ssvep evaluate --model trca --set preprocess.bandpass_hz=[8,30]
    python -m ssvep realtime --source replay --duration 30
    python -m ssvep stimulus plan
    python -m ssvep stimulus verify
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
from .models.deep import DeepUnavailableError, ensure_available, weights_path
from .models.registry import DEEP_MODELS, available_models, create_decoder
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
    parser.add_argument(
        "--deep",
        action="store_true",
        help="打开深度学习模型开关（覆盖 models.deep.enabled，默认关闭）",
    )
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
        "--models",
        default="cca,fbcca,trca",
        help="逗号分隔的模型名，例如 cca,fbcca,trca,eegnet（深度模型需同时加 --deep）",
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
    realtime.add_argument(
        "--weights",
        default=None,
        help="深度模型权重文件（train 产物，如 outputs/models/eegnet_*.pt）；也可用 models.deep.weights",
    )
    realtime.add_argument("--duration", type=float, default=None, help="运行时长（秒，按数据时间轴）")
    realtime.add_argument("--speed", type=float, default=None, help="回放倍速（覆盖 realtime.replay.speed）")
    realtime.add_argument("--no-pace", action="store_true", help="不做实时节奏等待，全速跑完（准确率统计用）")
    realtime.add_argument("--quiet", action="store_true", help="不逐试次打印")

    synth = sub.add_parser("synth", parents=[_common_parser()], help="导出合成数据用于检查")
    synth.add_argument("--out", default="data/raw/synthetic.npz")

    stimulus = sub.add_parser("stimulus", help="SSVEP 闪烁刺激：参数表 / 刷新校验 / 运行 / 同步自检")
    stim_sub = stimulus.add_subparsers(dest="action", required=True)

    stim_plan = stim_sub.add_parser("plan", parents=[_common_parser()], help="打印刺激参数表与帧计划")
    stim_plan.add_argument("--refresh", type=float, default=None, help="覆盖 screen.nominal_refresh_hz")
    stim_plan.add_argument("--json", action="store_true", help="输出完整 JSON")

    stim_check = stim_sub.add_parser("check", parents=[_common_parser()], help="屏幕刷新率校验")
    stim_check.add_argument("--display", choices=["mock", "psychopy"], default="mock")
    stim_check.add_argument("--frames", type=int, default=None, help="测量帧数")
    stim_check.add_argument("--refresh", type=float, default=None)
    stim_check.add_argument("--jitter-ms", type=float, default=0.0, help="模拟帧抖动（仅 mock）")
    stim_check.add_argument("--json", action="store_true")

    stim_run = stim_sub.add_parser("run", parents=[_common_parser()], help="运行刺激会话")
    stim_run.add_argument("--display", choices=["psychopy", "mock"], default="psychopy")
    stim_run.add_argument("--backend", choices=["parallel", "serial", "mock"], default=None)
    stim_run.add_argument("--refresh", type=float, default=None)
    stim_run.add_argument("--trials", type=int, default=None, help="只跑前 N 个试次")
    stim_run.add_argument("--quiet", action="store_true", help="不逐试次打印")

    stim_verify = stim_sub.add_parser("verify", parents=[_common_parser()], help="无硬件时序同步校验")
    stim_verify.add_argument("--jitter-ms", type=float, default=0.0, help="模拟帧抖动")
    stim_verify.add_argument("--drop-rate", type=float, default=0.0, help="模拟丢帧概率")
    stim_verify.add_argument("--seed", type=int, default=0)
    stim_verify.add_argument("--refresh", type=float, default=None, help="实测刷新率（默认用标称值）")
    stim_verify.add_argument("--trials", type=int, default=None)
    stim_verify.add_argument("--decoder", choices=available_models(), default=None)
    stim_verify.add_argument("--skip-decode", action="store_true")
    stim_verify.add_argument("--out", default=None, help="产物目录，默认 outputs/stimulus/runs/<时间戳>_verify")

    return parser


def _resolve_config(args: argparse.Namespace) -> Config:
    cfg = load_config(args.config, args.model, args.overrides)
    # --deep 只覆盖开关，不改任何模型超参（正则化/训练逻辑保持配置原样）
    if getattr(args, "deep", False):
        cfg.set("models.deep.enabled", True)
    set_seed(int(cfg.get("seed", 42)))
    return cfg


def _deep_section(cfg: Config) -> dict:
    return dict(cfg.get("models.deep") or {})


def _print_deep_error(exc: DeepUnavailableError) -> int:
    logger.error("%s", exc)
    return 2


def _model_params(cfg: Config) -> dict:
    return dict(cfg.get("model.params", {}) or {})


def _make_decoder(cfg: Config, epochs=None, srate: float | None = None, stimuli=None):
    name = str(cfg.get("model.name"))
    if epochs is not None:
        stimuli, srate = epochs.stimuli, epochs.srate
    try:
        return create_decoder(
            name, stimuli, float(srate), _model_params(cfg), deep=_deep_section(cfg)
        )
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
    deep = _deep_section(cfg)
    if model_name in DEEP_MODELS:
        try:
            ensure_available(deep)
        except DeepUnavailableError as exc:
            return _print_deep_error(exc)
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
    factory = lambda: create_decoder(  # noqa: E731
        model_name, epochs.stimuli, epochs.srate, params, deep=deep
    )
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
    deep = _deep_section(cfg)
    if any(name in DEEP_MODELS for name in models):
        try:
            ensure_available(deep)
        except DeepUnavailableError as exc:
            return _print_deep_error(exc)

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
            deep=deep,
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


def _load_deep_weights(path: str, epochs, model_name: str):
    """加载 train 产出的权重；失败时打印明确提示并返回 None（不抛堆栈）。"""
    try:
        from .models.deep.eegnet import EEGNetDecoder
    except (ImportError, OSError) as exc:
        logger.error("%s", exc)
        return None

    try:
        decoder = EEGNetDecoder.load(path, stimuli=epochs.stimuli)
    except FileNotFoundError:
        logger.error("权重文件不存在: %s", path)
        return None
    except (ImportError, OSError, RuntimeError, KeyError) as exc:
        logger.error("加载 %s 权重失败（%s）: %s", model_name, path, exc)
        return None
    if len(decoder.classes_) != epochs.n_classes:
        logger.error(
            "权重类别数 %d 与当前数据类别数 %d 不一致，请用同一数据集重新 train",
            len(decoder.classes_),
            epochs.n_classes,
        )
        return None
    return decoder


def cmd_realtime(args: argparse.Namespace) -> int:
    cfg = _resolve_config(args)
    model_name = str(cfg.get("model.name"))
    deep = _deep_section(cfg)
    if args.weights and model_name not in DEEP_MODELS:
        logger.error("--weights 只用于深度模型，当前 --model %s", model_name)
        return 2
    weights = None
    if model_name in DEEP_MODELS:
        try:
            ensure_available(deep)
        except DeepUnavailableError as exc:
            return _print_deep_error(exc)
        weights = args.weights or weights_path(deep)
        if not weights:
            logger.error(
                "realtime 使用 %s 需要已训练权重：请加 --weights <文件>（train 产物）"
                "或配置 models.deep.weights",
                model_name,
            )
            return 2
    recording = load_recording(cfg)

    # 训练窗口与在线解码窗口必须一致（TRCA/EEGNet 的模板和输入长度绑定）
    realtime_window = float(cfg.get("realtime.window_seconds", 2.0))
    tmin = float(cfg.get("preprocess.tmin", 0.14))
    cfg.set("preprocess.tmax", round(tmin + realtime_window, 6))
    logger.info("在线窗口 %.2fs，训练与解码窗口已对齐", realtime_window)
    epochs = preprocess_recording(recording, cfg)

    decoder = None
    if weights:
        decoder = _load_deep_weights(weights, epochs, model_name)
        if decoder is None:
            return 2
        logger.info("载入权重 %s（不再用离线试次训练）", weights)
    else:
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


def _stimulus_config(args: argparse.Namespace) -> Config:
    """加载配置并合并 configs/stimulus/<paradigm>.yaml 片段。"""
    cfg = _resolve_config(args)
    paradigm = str(cfg.get("stimulus.paradigm", "") or "")
    if paradigm:
        fragment = Path(args.config).parent / "stimulus" / f"{paradigm}.yaml"
        if fragment.exists():
            cfg.merge_file(fragment)
        else:
            logger.warning("找不到范式片段 %s，使用默认 stimulus 配置", fragment)
    return cfg


def _print_freq_table(plan) -> None:
    print(f"{'类':<4}{'请求Hz':>9}{'实际Hz':>9}{'帧/周期':>9}{'占空比':>8}{'相位π':>7}{'频率误差':>10}")
    for stim_class in plan.classes:
        print(
            f"{stim_class.index:<4}{stim_class.requested_hz:>9.2f}{stim_class.actual_hz:>9.3f}"
            f"{stim_class.frames_per_cycle:>9d}{stim_class.duty:>8.2f}"
            f"{stim_class.phase_pi:>7.2f}{stim_class.freq_error:>9.1%}"
        )


def _print_quantization_matrix(plan) -> None:
    from .stimulus.paradigm import quantize_frequency

    rates = [60.0, 75.0, 120.0, 144.0]
    print("刷新率量化对照（实际频率 Hz / 帧周期）：")
    header = "  " + f"{'刷新率':<8}" + "".join(f"{c.requested_hz:>16.1f}" for c in plan.classes)
    print(header)
    for rate in rates:
        cells = []
        for stim_class in plan.classes:
            frames, actual, _ = quantize_frequency(stim_class.requested_hz, rate)
            cells.append(f"{actual:>9.3f}/{frames:<6d}")
        print("  " + f"{rate:<9.0f}" + "".join(f"{c:>16}" for c in cells))


def _print_plan_summary(plan, cfg: Config) -> None:
    screen = cfg.get("stimulus.screen") or {}
    layout = plan.layout
    timing = plan.timing
    print(
        f"范式 {cfg.get('stimulus.paradigm')} | 屏幕 {screen.get('width_px')}x{screen.get('height_px')} "
        f"@ {plan.refresh_hz:.2f} Hz | 块 {layout['block_px']} px / 间距 {layout['gap_px']} px "
        f"| 布局 {layout['rows']}x{layout['cols']}"
    )
    _print_freq_table(plan)
    print(
        f"时序（帧）：注视 {timing.pre_frames} / 提示 {timing.cue_frames} / 闪烁 {timing.stim_frames}"
        f"（{timing.stim_frames / plan.refresh_hz:.2f}s）/ 间隔 {timing.iti_frames}"
        f" | 单试次 {timing.trial_frames} 帧（{timing.trial_frames / plan.refresh_hz:.2f}s）"
    )
    print(
        f"试次 {plan.n_trials}（{plan.n_blocks} 块） | 会话有效帧 {plan.total_frames}"
        f"（{plan.total_seconds:.1f}s） | trigger 后端 {cfg.get('stimulus.trigger.backend')}"
    )
    if plan.decode_window:
        tmin, tmax = plan.decode_window
        print(f"解码窗口 {tmin:.2f}~{tmax:.2f}s（{tmax - tmin:.2f}s），需落在闪烁期内")
    for warning in plan.warnings:
        print(f"告警: {warning}")


def cmd_stimulus_plan(args: argparse.Namespace) -> int:
    from .stimulus.paradigm import build_plan
    from .stimulus.triggers import class_onset_code

    cfg = _stimulus_config(args)
    plan = build_plan(cfg, refresh_hz=args.refresh)
    if args.json:
        print(json.dumps(plan.to_dict(), ensure_ascii=False, indent=2))
        return 0
    _print_plan_summary(plan, cfg)
    print()
    _print_quantization_matrix(plan)
    print()
    print("试次表（块, 序号, 类别, 起始码）：")
    for trial in plan.trials:
        print(
            f"  块{trial.block} 试次{trial.index + 1:02d} 类{trial.label} "
            f"({plan.classes[trial.label].label}) 码 {class_onset_code(cfg, trial.label)}"
        )
    return 0


def cmd_stimulus_check(args: argparse.Namespace) -> int:
    from .stimulus.display import MockDisplay, PsychoPyDisplay
    from .stimulus.paradigm import build_plan
    from .stimulus.timing import measure_refresh

    cfg = _stimulus_config(args)
    plan = build_plan(cfg, refresh_hz=args.refresh)
    frames = int(args.frames or cfg.get("stimulus.screen.refresh_check_frames", 600))

    if args.display == "psychopy":
        try:
            display = PsychoPyDisplay(plan, cfg)
            display.open()          # PsychoPy 缺失/窗口打不开时在此抛错
        except RuntimeError as exc:
            logger.error("%s", exc)
            return 2
        mode = "PsychoPy 窗口实测"
    else:
        display = MockDisplay(plan.refresh_hz, jitter_ms=args.jitter_ms, seed=args.seed if hasattr(args, "seed") else 0)
        display.open()
        mode = "模拟时钟（非屏幕实测）"

    try:
        stats = measure_refresh(display, frames, plan.refresh_hz)
    finally:
        display.close()

    measured = stats.get("measured_hz")
    ok = measured is not None and abs(measured - plan.refresh_hz) / plan.refresh_hz <= 0.01
    payload = {
        "mode": mode,
        "display": args.display,
        "nominal_hz": plan.refresh_hz,
        "frames": frames,
        "stats": stats,
        "passed": bool(ok),
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"刷新率校验（{mode}）")
        print(f"标称 {plan.refresh_hz:.2f} Hz / 实测 {measured} Hz / 中位周期 {stats.get('period_ms')} ms")
        print(
            f"抖动 std {stats.get('std_ms')} ms | P95 {stats.get('p95_ms')} ms | "
            f"P99 {stats.get('p99_ms')} ms | 最大 {stats.get('max_ms')} ms | 丢帧 {stats.get('dropped_frames')}"
        )
        print(f"结论: {'通过' if ok else '未通过'}（偏差 <= 1% 判定通过）")
        if args.display == "psychopy":
            print("真机还需确认：无撕裂、窗口独占全屏、关闭垂直同步以外的合成器特效")

    out = make_run_dir(cfg.get("stimulus.outputs", "outputs/stimulus"), f"refresh_{args.display}")
    save_json(out / "refresh_check.json", payload)
    save_config_snapshot(cfg, out / "config.yaml")
    print(f"记录已写入: {out}")
    return 0 if ok else 1


def cmd_stimulus_run(args: argparse.Namespace) -> int:
    from .stimulus.display import MockDisplay, PsychoPyDisplay
    from .stimulus.paradigm import build_plan
    from .stimulus.runner import run_session
    from .stimulus.timing import summarize_session
    from .stimulus.triggers import class_onset_code, build_trigger
    from .stimulus.verify import write_artifacts

    cfg = _stimulus_config(args)
    plan = build_plan(cfg, refresh_hz=args.refresh)
    backend = args.backend or str(cfg.get("stimulus.trigger.backend", "mock"))

    if args.display == "psychopy":
        try:
            display = PsychoPyDisplay(plan, cfg)
        except RuntimeError as exc:
            logger.error("%s", exc)
            return 2
    else:
        display = MockDisplay(plan.refresh_hz)

    try:
        trigger = build_trigger(cfg, backend=backend)
    except RuntimeError as exc:
        logger.error("%s", exc)
        return 2

    try:
        session = run_session(
            plan, display, trigger, cfg, max_trials=args.trials, verbose=not args.quiet
        )
    except RuntimeError as exc:
        logger.error("%s", exc)
        return 2

    summary = summarize_session(session)
    summary["simulated"] = args.display == "mock"
    run_dir = make_run_dir(cfg.get("stimulus.outputs", "outputs/stimulus"), f"run_{backend}")
    write_artifacts(run_dir, plan, session, summary, cfg)

    print()
    print(
        f"运行完成：试次 {summary['meta'].get('n_trials_run')} / 帧 {summary['n_frames']} / "
        f"时长 {summary['duration_seconds']}s / trigger {len(session.triggers)} 个 / "
        f"{'已中止' if session.aborted else '正常结束'}"
    )
    print(f"实测刷新 {summary['refresh'].get('measured_hz')} Hz | 首试次起始码 "
          f"{class_onset_code(cfg, plan.trials[0].label)}")
    print(f"记录已写入: {run_dir}")
    return 0


def cmd_stimulus_verify(args: argparse.Namespace) -> int:
    from .stimulus.paradigm import build_plan
    from .stimulus.verify import run_verification

    cfg = _stimulus_config(args)
    plan = build_plan(cfg, refresh_hz=args.refresh)
    try:
        result = run_verification(
            cfg,
            plan,
            jitter_ms=args.jitter_ms,
            drop_rate=args.drop_rate,
            seed=args.seed,
            decoder=args.decoder,
            max_trials=args.trials,
            out_dir=args.out,
            skip_decode=args.skip_decode,
        )
    except DeepUnavailableError as exc:
        return _print_deep_error(exc)
    summary = result["summary"]
    refresh = summary["refresh"]

    print()
    print(f"同步校验（{summary['simulation']['clock']}，非屏幕实测）")
    print(
        f"帧 {summary['n_frames']} / 会话 {summary['duration_seconds']}s / "
        f"刷新 {refresh.get('measured_hz')} Hz（标称 {refresh.get('nominal_hz')}）/ "
        f"P99 {refresh.get('p99_ms')} ms / 丢帧 {refresh.get('dropped_frames')} / "
        f"时钟漂移 {summary['clock_drift_ms']} ms"
    )
    print(f"{'类别':<6}{'设计Hz':>9}{'实测Hz':>9}{'占空比':>9}{'周期数':>7}")
    for item in summary["flicker"]:
        print(
            f"{item['label']:<6}{item['actual_hz']:>9.3f}"
            f"{(item['measured_hz'] if item['measured_hz'] is not None else float('nan')):>9.3f}"
            f"{item['duty']:>9.2f}{item['n_cycles']:>7d}"
        )
    trig = summary["triggers"]
    print(
        f"trigger {trig['n_events']} 个 / 起始码 {len(trig['onset_codes'])} 个 / "
        f"on_flip {trig['n_on_flip']} / after_flip {trig['n_after_flip']} / 单调 {trig['monotonic']}"
    )
    if summary.get("decode"):
        decode = summary["decode"]
        print(
            f"解码自检（{decode['decoder']}，合成 SNR {decode['snr_db']} dB，{decode['n_trials']} 试次，"
            f"{decode['window_seconds']}s 窗口）：实际频率表 {decode['accuracy_actual']:.3f} / "
            f"请求频率表 {decode['accuracy_requested']}"
        )
    print("检查项：")
    for check in summary["checks"]:
        mark = "PASS" if check["ok"] else ("FAIL" if check["level"] == "fail" else "INFO")
        print(f"  [{mark}] {check['name']}：{check['detail']}")
    print(f"结论: {'通过' if summary['passed'] else '未通过'}")
    print(f"产物: {result['run_dir']}")
    return 0 if summary["passed"] else 1


def cmd_stimulus(args: argparse.Namespace) -> int:
    actions = {
        "plan": cmd_stimulus_plan,
        "check": cmd_stimulus_check,
        "run": cmd_stimulus_run,
        "verify": cmd_stimulus_verify,
    }
    return actions[args.action](args)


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
        "stimulus": cmd_stimulus,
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
