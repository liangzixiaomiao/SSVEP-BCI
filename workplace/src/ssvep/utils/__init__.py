"""通用工具：日志、随机种子、结果落盘、运行时目录。"""

from __future__ import annotations

import json
import logging
import os
import random
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

_LOGGER_NAME = "ssvep"


def get_logger(module: str = "") -> logging.Logger:
    logger = logging.getLogger(_LOGGER_NAME)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s", "%H:%M:%S")
        )
        logger.addHandler(handler)
        logger.propagate = False
    logger.setLevel(os.environ.get("SSVEP_LOG_LEVEL", "INFO").upper())
    return logger.getChild(module) if module else logger


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    try:  # torch 为可选依赖
        import torch

        torch.manual_seed(seed)
    except (ImportError, OSError):
        # 未安装或安装不完整（缺 .so）时跳过，核心基线不依赖 torch
        pass


def make_run_dir(outputs: str | Path, tag: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = Path(outputs) / "runs" / f"{stamp}_{tag}"
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


def save_json(path: str | Path, payload: dict[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def save_config_snapshot(cfg: Any, path: str | Path) -> None:
    """保存最终生效配置，保证实验可复现。"""
    import yaml

    Path(path).write_text(
        yaml.safe_dump(cfg.as_dict(), allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
