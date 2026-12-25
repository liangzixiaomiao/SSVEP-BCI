"""多模型对比：同一份试次、同一套折、同一 ITR 口径，产出可横向比较的表格。

对比的前提是“只换模型，不换数据与划分”：所有模型共用 `cross_validate` 产出的折，
因此每折的训练/测试试次下标完全一致；表格里同时给出池化准确率、折间均值±标准差
与被试间均值±标准差，避免用一个数字掩盖低响应者。
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import numpy as np

from ..models.base import BaseDecoder
from ..models.registry import create_decoder
from ..preprocess.epoching import EpochSet
from ..utils import save_json
from .evaluator import cross_validate

# 对比表里的固定列顺序，方便直接贴进文档
_COLUMNS = [
    "模型",
    "需训练",
    "训练口径",
    "准确率(池化)",
    "折均值±标准差",
    "被试均值±标准差",
    "被试最低",
    "ITR(bits/min)",
    "单折准确率",
]


def _fmt_mean_std(mean: Any, std: Any) -> str:
    return f"{mean:.4f} ± {std:.4f}" if mean is not None else "-"


def _summary_row(
    name: str, params: dict[str, Any], requires_fit: bool, report: dict[str, Any]
) -> dict[str, Any]:
    scope = report.get("training_scope")
    if isinstance(scope, list):
        scope = "/".join(scope)
    row: dict[str, Any] = {
        "model": name,
        "params": params,
        "requires_fit": bool(requires_fit),
        "training_scope": scope,
        "accuracy": report["accuracy"],
        "fold_accuracy_mean": report["fold_accuracy_mean"],
        "fold_accuracy_std": report["fold_accuracy_std"],
        "fold_accuracy": [round(f["accuracy"], 4) for f in report["folds"]],
        "itr_bpm": report["itr_bpm"],
        "itr_trial_seconds": report["itr_trial_seconds"],
        "window_seconds": report["window_seconds"],
    }
    if "subject_accuracy_mean" in report:
        row.update(
            {
                "subject_accuracy_mean": report["subject_accuracy_mean"],
                "subject_accuracy_std": report["subject_accuracy_std"],
                "subject_accuracy_min": report["subject_accuracy_min"],
                "subject_accuracy_max": report["subject_accuracy_max"],
                "per_subject_accuracy": report["per_subject_accuracy"],
            }
        )
    return row


def compare_models(
    epochs: EpochSet,
    models: dict[str, dict[str, Any]],
    *,
    n_folds: int,
    split_strategy: str,
    groups: np.ndarray | None,
    subject_labels: np.ndarray | None,
    calibration: dict[str, Any] | None = None,
    training_scope: str = "per_subject",
    trial_seconds: float | None = None,
    outputs_dir: str = "outputs",
    tag: str = "compare",
    verbose: bool = True,
    decoder_factory: Callable[[str, dict[str, Any]], BaseDecoder] | None = None,
    deep: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """按给定模型清单逐个评估并落盘对比表。

    `deep` 为 `models.deep` 配置段，只用于深度模型的开关/依赖校验。
    """
    run_dir = Path(outputs_dir) / "comparisons" / (
        f"{datetime.now().strftime('%Y%m%d-%H%M%S')}_{tag}"
    )
    run_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    reports: dict[str, dict[str, Any]] = {}

    for name, params in models.items():
        if verbose:
            print(f"\n[{name}] params={params or '默认'}")
        factory_impl = decoder_factory or (
            lambda model_name, model_params: create_decoder(
                model_name, epochs.stimuli, epochs.srate, dict(model_params or {}), deep=deep
            )
        )
        factory = lambda model_name=name, model_params=params: factory_impl(  # noqa: E731
            model_name, model_params
        )
        started = time.perf_counter()
        report = cross_validate(
            epochs,
            factory,
            model_name=name,
            n_folds=n_folds,
            trial_seconds=trial_seconds,
            verbose=verbose,
            split_strategy=split_strategy,
            groups=groups,
            calibration=calibration,
            subject_labels=subject_labels,
            training_scope=training_scope,
        )
        elapsed = time.perf_counter() - started
        report["params"] = dict(params or {})
        report["elapsed_seconds"] = round(elapsed, 2)
        reports[name] = report
        save_json(run_dir / f"{name}_metrics.json", report)
        rows.append(_summary_row(name, dict(params or {}), factory().requires_fit, report))
        if verbose:
            print(
                f"[{name}] accuracy={report['accuracy']:.4f} "
                f"fold={report['fold_accuracy_mean']:.4f}±{report['fold_accuracy_std']:.4f} "
                f"itr={report['itr_bpm']:.2f} bits/min  ({elapsed:.1f}s)"
            )

    result: dict[str, Any] = {
        "dataset": None,
        "split": {
            "strategy": split_strategy,
            "n_folds": n_folds,
            "group_kind": (reports[list(reports)[0]].get("group_kind", "trial") if reports else None),
        },
        "n_trials": int(len(epochs)),
        "n_classes": int(epochs.n_classes),
        "window_seconds": round(epochs.window_seconds, 3),
        "class_names": list(epochs.stimuli.labels),
        "trial_seconds": reports[list(reports)[0]]["itr_trial_seconds"] if reports else None,
        "training_scope_requested": training_scope,
        "calibration": calibration,
        "models": rows,
        "outputs": str(run_dir),
    }

    # 每折准确率明细（所有模型共用同一折序，可直接并排）
    fold_table = []
    if reports:
        first = reports[list(reports)[0]]
        for i, fold in enumerate(first["folds"]):
            fold_table.append(
                {
                    "fold": i,
                    "n_train": fold["n_train"],
                    "n_test": fold["n_test"],
                    "test_groups": fold["test_groups"],
                    "accuracy": {
                        name: reports[name]["folds"][i]["accuracy"] for name in reports
                    },
                }
            )
    result["folds"] = fold_table

    save_json(run_dir / "comparison.json", result)
    (run_dir / "comparison.md").write_text(render_markdown(result), encoding="utf-8")
    return result


def render_markdown(result: dict[str, Any]) -> str:
    """把对比结果渲染成 Markdown 表（主表 + 逐折 + 逐被试）。"""
    models = result["models"]
    split = result["split"]
    dataset = result.get("dataset") or {}
    if isinstance(dataset, dict):
        dataset_text = f"{dataset.get('name', '-')}（{dataset.get('n_subjects', '?')} 被试）"
    else:
        dataset_text = str(dataset)
    header = (
        f"数据集: {dataset_text}  |  试次: {result['n_trials']}  |  "
        f"类别: {result['n_classes']}  |  窗口: {result['window_seconds']} s  |  "
        f"划分: {split['strategy']}/{split['group_kind']} {split['n_folds']} 折  |  "
        f"训练口径: {result['training_scope_requested']}  |  "
        f"ITR 假设耗时: {result['trial_seconds']} s"
    )
    lines = [f"# 模型对比（{split['strategy']} 切分）", "", header, ""]
    lines.append("| " + " | ".join(_COLUMNS) + " |")
    lines.append("| " + " | ".join(["---"] * len(_COLUMNS)) + " |")
    for row in models:
        lines.append(
            "| "
            + " | ".join(
                [
                    row["model"],
                    "是" if row["requires_fit"] else "否",
                    str(row["training_scope"]),
                    f"{row['accuracy']:.4f}",
                    _fmt_mean_std(row["fold_accuracy_mean"], row["fold_accuracy_std"]),
                    _fmt_mean_std(
                        row.get("subject_accuracy_mean"), row.get("subject_accuracy_std")
                    ),
                    f"{row['subject_accuracy_min']:.4f}"
                    if "subject_accuracy_min" in row
                    else "-",
                    f"{row['itr_bpm']:.2f}",
                    ", ".join(f"{v:.3f}" for v in row["fold_accuracy"]),
                ]
            )
            + " |"
        )

    if result.get("folds"):
        names = [row["model"] for row in models]
        lines += ["", "## 逐折准确率明细", ""]
        lines.append("| 折 | 训练试次 | 测试试次 | 测试分组 | " + " | ".join(names) + " |")
        lines.append("| --- | --- | --- | --- | " + " | ".join(["---"] * len(names)) + " |")
        for fold in result["folds"]:
            groups = fold["test_groups"]
            group_text = ",".join(map(str, groups[:2])) + ("…" if len(groups) > 2 else "")
            lines.append(
                f"| {fold['fold']} | {fold['n_train']} | {fold['n_test']} | {group_text} | "
                + " | ".join(f"{fold['accuracy'][n]:.4f}" for n in names)
                + " |"
            )

    subject_models = [row for row in models if "per_subject_accuracy" in row]
    if subject_models:
        subjects = sorted(subject_models[0]["per_subject_accuracy"])
        lines += ["", "## 逐被试准确率（低响应者不会被池化均值掩盖）", ""]
        lines.append("| 被试 | " + " | ".join(row["model"] for row in subject_models) + " |")
        lines.append("| --- | " + " | ".join(["---"] * len(subject_models)) + " |")
        for subject in subjects:
            lines.append(
                f"| {subject} | "
                + " | ".join(
                    f"{row['per_subject_accuracy'].get(subject, float('nan')):.4f}"
                    for row in subject_models
                )
                + " |"
            )
    lines.append("")
    return "\n".join(lines)
