"""EEGNet 解码器（可选依赖 torch）。

这里刻意保持“小模型 + 固定训练循环”，作为深度学习基线的起点；
更复杂的模型（SSVEPFormer / ConvCA 等）按同样接口扩展。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from ...data.base import StimulusSet
from ..base import BaseDecoder

try:
    import torch
    import torch.nn.functional as F
    from torch import nn
except ImportError as exc:  # pragma: no cover - 取决于运行环境
    raise ImportError(
        "EEGNet 需要可选依赖 torch：pip install -e '.[deep]'"
    ) from exc


class _EEGNet(nn.Module):
    def __init__(
        self,
        n_channels: int,
        n_classes: int,
        kernel_length: int = 64,
        F1: int = 8,
        D: int = 2,
        F2: int = 16,
        dropout: float = 0.25,
    ):
        super().__init__()
        self.block1 = nn.Sequential(
            nn.Conv2d(1, F1, (1, kernel_length), padding=(0, kernel_length // 2), bias=False),
            nn.BatchNorm2d(F1),
            nn.Conv2d(F1, F1 * D, (n_channels, 1), groups=F1, bias=False),
            nn.BatchNorm2d(F1 * D),
            nn.ELU(),
            nn.AvgPool2d((1, 4)),
            nn.Dropout(dropout),
        )
        self.block2 = nn.Sequential(
            nn.Conv2d(F1 * D, F1 * D, (1, 16), padding=(0, 8), groups=F1 * D, bias=False),
            nn.Conv2d(F1 * D, F2, 1, bias=False),
            nn.BatchNorm2d(F2),
            nn.ELU(),
            nn.AvgPool2d((1, 8)),
            nn.Dropout(dropout),
        )
        self.pool = nn.AdaptiveAvgPool2d((1, 4))
        self.classifier = nn.Linear(F2 * 4, n_classes)

    def forward(self, x: "torch.Tensor") -> "torch.Tensor":
        x = self.block1(x)
        x = self.block2(x)
        x = self.pool(x)
        return self.classifier(x.flatten(1))


class EEGNetDecoder(BaseDecoder):
    name = "eegnet"
    requires_fit = True
    phase_sensitive = True  # 依赖训练时的 onset 对齐

    def __init__(self, stimuli: StimulusSet, srate: float, **params: Any):
        super().__init__(stimuli, srate, **params)
        p = {
            "F1": 8,
            "D": 2,
            "F2": 16,
            "kernel_length": 64,
            "dropout": 0.25,
            "epochs": 60,
            "batch_size": 32,
            "lr": 1e-3,
            "weight_decay": 1e-4,
            "val_ratio": 0.2,
            "patience": 25,
            "min_epochs": 30,
            "seed": None,
            "seed": None,
        }
        p.update({k: v for k, v in params.items() if v is not None})
        self.hparams = p
        self.classes_: np.ndarray | None = None
        self.model_: _EEGNet | None = None
        self.mean_: np.ndarray | None = None
        self.std_: np.ndarray | None = None
        self.history_: dict[str, list[float]] = {}

    def _normalize(self, X: np.ndarray) -> np.ndarray:
        if self.mean_ is None or self.std_ is None:
            raise RuntimeError("EEGNet 需要先 fit()")
        return (X - self.mean_) / self.std_

    def _build_network(self, n_channels: int) -> "_EEGNet":
        p = self.hparams
        if self.classes_ is None:
            raise RuntimeError("EEGNet 需要先 fit()")
        return _EEGNet(
            n_channels=n_channels,
            n_classes=len(self.classes_),
            kernel_length=int(p["kernel_length"]),
            F1=int(p["F1"]),
            D=int(p["D"]),
            F2=int(p["F2"]),
            dropout=float(p["dropout"]),
        )

    def save(self, path: str | Path) -> Path:
        """保存推理所需的全部参数：网络权重、通道标准化统计量、类别映射与超参。"""
        if self.model_ is None:
            raise RuntimeError("EEGNet 需要先 fit() 才能保存")
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        torch.save(
            {
                "model": self.name,
                "hparams": self.hparams,
                "classes": self.classes_,
                "mean": self.mean_,
                "std": self.std_,
                "srate": self.srate,
                "stimuli": {
                    "freqs": self.stimuli.freqs,
                    "phases": self.stimuli.phases,
                    "labels": list(self.stimuli.labels),
                },
                "state_dict": self.model_.state_dict(),
            },
            path,
        )
        return path

    @classmethod
    def load(cls, path: str | Path, stimuli: StimulusSet | None = None) -> "EEGNetDecoder":
        """从 `save()` 产物恢复解码器；未给 stimuli 时使用 checkpoint 内的刺激集合。"""
        payload = torch.load(Path(path), map_location="cpu", weights_only=False)
        if stimuli is None:
            meta = payload["stimuli"]
            stimuli = StimulusSet(
                freqs=np.asarray(meta["freqs"]), phases=np.asarray(meta["phases"]),
                labels=list(meta["labels"]),
            )
        decoder = cls(stimuli, float(payload["srate"]), **dict(payload["hparams"]))
        decoder.classes_ = np.asarray(payload["classes"])
        decoder.mean_ = np.asarray(payload["mean"])
        decoder.std_ = np.asarray(payload["std"])
        network = decoder._build_network(n_channels=decoder.mean_.shape[1])
        network.load_state_dict(payload["state_dict"])
        network.eval()
        decoder.model_ = network
        return decoder

    def fit(self, X: np.ndarray, y: np.ndarray) -> "EEGNetDecoder":
        p = self.hparams
        seed = p.get("seed")
        if seed is not None:
            torch.manual_seed(int(seed))
            rng = np.random.default_rng(int(seed))
        else:
            # 不给 seed 时从全局 numpy RNG 取种子：仍受 set_seed() 控制，保证整条命令可复现
            rng = np.random.default_rng(int(np.random.randint(0, 2**31 - 1)))
        self.classes_ = np.unique(y)
        y_idx = np.searchsorted(self.classes_, y)

        # 通道级标准化参数只从训练集估计，避免信息泄漏
        self.mean_ = X.mean(axis=(0, 2), keepdims=True)
        self.std_ = X.std(axis=(0, 2), keepdims=True) + 1e-6
        Xn = self._normalize(X).astype(np.float32)

        n = len(Xn)
        perm = rng.permutation(n)
        n_val = int(n * float(p["val_ratio"])) if n >= 10 else 0
        val_idx, train_idx = perm[:n_val], perm[n_val:]

        xtr = torch.from_numpy(Xn[train_idx]).unsqueeze(1)
        ytr = torch.from_numpy(y_idx[train_idx].astype(np.int64))
        if n_val:
            xva = torch.from_numpy(Xn[val_idx]).unsqueeze(1)
            yva = torch.from_numpy(y_idx[val_idx].astype(np.int64))

        model = self._build_network(n_channels=Xn.shape[1])
        optimizer = torch.optim.Adam(
            model.parameters(), lr=float(p["lr"]), weight_decay=float(p["weight_decay"])
        )

        best_loss = float("inf")
        best_acc = -float("inf")
        best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
        stale = 0
        history = {"train_loss": [], "val_loss": [], "val_acc": []}

        for epoch in range(int(p["epochs"])):
            model.train()
            order = torch.randperm(len(xtr))
            total = 0.0
            for start in range(0, len(xtr), int(p["batch_size"])):
                idx = order[start : start + int(p["batch_size"])]
                optimizer.zero_grad()
                loss = F.cross_entropy(model(xtr[idx]), ytr[idx])
                loss.backward()
                optimizer.step()
                total += float(loss.detach()) * len(idx)
            history["train_loss"].append(total / max(len(xtr), 1))

            model.eval()
            with torch.no_grad():
                if n_val:
                    logits = model(xva)
                    val_loss = float(F.cross_entropy(logits, yva))
                    val_acc = float((logits.argmax(1) == yva).float().mean())
                else:
                    logits = model(xtr)
                    val_loss = float(F.cross_entropy(logits, ytr))
                    val_acc = float((logits.argmax(1) == ytr).float().mean())
            history["val_loss"].append(val_loss)
            history["val_acc"].append(val_acc)

            if n_val:
                is_better = val_acc > best_acc + 1e-9 or (
                    abs(val_acc - best_acc) <= 1e-9 and val_loss < best_loss - 1e-6
                )
            else:
                is_better = val_loss < best_loss - 1e-6
            if is_better:
                best_acc = max(best_acc, val_acc)
                best_loss = val_loss
                best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
                stale = 0
            else:
                stale += 1
                # 小样本验证集只有几十个试次，前期波动大；先跑满 min_epochs 再允许早停
                if stale >= int(p["patience"]) and (epoch + 1) >= int(p["min_epochs"]):
                    break

        model.load_state_dict(best_state)
        model.eval()
        self.model_ = model
        self.history_ = history
        return self

    def scores(self, X: np.ndarray) -> np.ndarray:
        if self.model_ is None:
            raise RuntimeError("EEGNet 需要先 fit()")
        Xn = self._normalize(X).astype(np.float32)
        self.model_.eval()
        with torch.no_grad():
            logits = self.model_(torch.from_numpy(Xn).unsqueeze(1))
        return logits.cpu().numpy()

    def predict_from_scores(self, scores: np.ndarray) -> np.ndarray:
        if self.classes_ is None:
            raise RuntimeError("EEGNet 需要先 fit()")
        return self.classes_[scores.argmax(axis=1)]
