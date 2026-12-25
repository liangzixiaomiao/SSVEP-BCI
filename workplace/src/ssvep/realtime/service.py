"""在线推理服务：数据源 -> 滑动窗口 -> 预处理 -> 解码 -> 防抖 -> 安全兜底 -> 指令网关。

与离线评估共用 `preprocess_window` 和 `BaseDecoder`，保证线上线下一致性。
每个刺激试次内按 step 滑窗多次解码，防抖模块聚合同一试次的连续判决，
避免把“同一目标的重复确认”误当成多次选择。

网关默认 ``LogGateway``（只记录）；``mock`` / ``http`` 由 ``build_gateway()`` 构造
``CarClientGateway``（进程内设备 / HTTP，后者默认仅允许环回地址）。
串口通道保持关闭，代码中不存在真实串口发送路径。
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np

from ..control.commands import Command, intent_for
from ..control.debounce import Debouncer
from ..control.gateway import CommandGateway, LogGateway
from ..control.safety import SafetyEvent, SafetySupervisor
from ..models.base import BaseDecoder
from ..preprocess.pipeline import preprocess_window
from ..utils import get_logger
from .sources import Source

logger = get_logger("realtime.service")


@dataclass
class Decision:
    trial: int
    window: int
    timestamp: float            # 窗口起点（数据时间轴，秒）
    window_end: float           # 窗口终点 = 判决可用时刻
    true_label: int | None
    pred_label: int
    confidence: float
    votes: list[int]
    command: str | None         # 本窗口下发的解码指令（无则 None）
    command_label: int | None
    emitted: bool
    expected_command: str | None
    reason: str = "decoder"
    algorithmic_ms: float = 0.0
    pipeline_ms: float = 0.0
    e2e_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RealtimeService:
    def __init__(self, decoder: BaseDecoder, cfg: Any):
        self.decoder = decoder
        self.cfg = cfg
        rt = cfg.get("realtime", {}) or {}
        self.window_seconds = float(rt.get("window_seconds", 2.0))
        self.step_seconds = float(rt.get("step_seconds", 0.1))
        self.max_windows = int(rt.get("max_windows_per_trial", 8))
        self.trial_seconds = rt.get("trial_seconds")
        self.tmin = float(cfg.get("preprocess.tmin", 0.14))
        self.confidence_threshold = float(rt.get("confidence_threshold", 0.0))
        deb = rt.get("debounce", {}) or {}
        self.debouncer = Debouncer(
            window=int(deb.get("window", 5)),
            min_votes=int(deb.get("min_votes", 3)),
            cooldown_seconds=float(deb.get("cooldown_seconds", 1.0)),
        )
        safe = rt.get("safety", {}) or {}
        self.safety = SafetySupervisor(
            timeout_seconds=float(safe.get("timeout_seconds", 2.0)),
            low_confidence=float(safe.get("low_confidence", 0.27)),
            low_conf_patience=int(safe.get("low_conf_patience", 3)),
            stop_intent=str(safe.get("stop_intent", "stop")),
            enabled=bool(safe.get("enabled", True)),
        )
        self.mapping: list[str] = list(cfg.get("control.mapping", []) or [])
        self.window_samples = int(round(self.window_seconds * decoder.srate))
        self.step_samples = max(1, int(round(self.step_seconds * decoder.srate)))
        self.offset_samples = int(round(self.tmin * decoder.srate))
        # 相位敏感模型（TRCA/EEGNet）只解一个 onset 对齐窗口，投票跨试次累计
        self.sliding = not getattr(decoder, "phase_sensitive", False)
        self.safety_events: list[SafetyEvent] = []
        self.commands: list[Command] = []

    # ---------- 内部 ----------
    @property
    def stop_intent(self) -> str:
        return self.safety.stop_intent

    @property
    def stop_label(self) -> int:
        try:
            return self.mapping.index(self.safety.stop_intent)
        except ValueError:
            return -1

    def _decode(self, window: np.ndarray) -> tuple[int, float]:
        X = preprocess_window(window, self.decoder.srate, self.cfg)
        scores = self.decoder.scores(X)
        probs = self.decoder.probabilities(scores)[0]
        pred = int(self.decoder.predict_from_scores(scores)[0])
        return pred, float(np.max(probs))

    def _send(self, gateway: CommandGateway, command: Command) -> None:
        gateway.send(command)
        self.commands.append(command)

    def _emit_stop(
        self, gateway: CommandGateway, event: SafetyEvent, confidence: float
    ) -> None:
        command = Command(
            intent=event.intent,
            label=self.stop_label,
            confidence=round(float(confidence), 4),
            timestamp=round(event.timestamp, 3),
            reason=f"safety:{event.reason}",
        )
        self._send(gateway, command)
        self.safety.note_command(event.intent, event.timestamp)
        self.safety_events.append(event)
        logger.warning(
            "安全停车 | reason=%s t=%.2fs gap=%.2fs", event.reason, event.timestamp, event.gap_seconds
        )

    # ---------- 主循环 ----------
    def run(
        self,
        source: Source,
        gateway: CommandGateway | None = None,
        duration_seconds: float | None = None,
        verbose: bool = True,
    ) -> list[Decision]:
        gateway = gateway or LogGateway()
        self.safety.reset()
        self.debouncer.reset()
        self.safety_events = []
        self.commands = []

        decisions: list[Decision] = []
        cues = list(source.cues())
        last_time = 0.0

        for trial, cue in enumerate(cues):
            onset = cue.onset_sample
            trial_time = onset / source.srate
            if duration_seconds is not None and trial_time > duration_seconds:
                break

            expected = intent_for(self.mapping, cue.label) if cue.label is not None else None
            next_onset = cues[trial + 1].onset_sample if trial + 1 < len(cues) else None
            if self.trial_seconds:
                trial_end = onset + int(round(float(self.trial_seconds) * source.srate))
            else:
                trial_end = next_onset
            if self.sliding:
                self.debouncer.reset_votes()
            window_count = self.max_windows if self.sliding else 1

            for window_index in range(window_count):
                start = onset + self.offset_samples + window_index * self.step_samples
                end = start + self.window_samples
                if trial_end is not None and end > trial_end:
                    break
                if not source.read_until(end):
                    logger.warning("数据流提前结束，已处理 %d 个试次", trial)
                    return self._finish(gateway, decisions, last_time)

                window = source.window(start, self.window_samples)
                if window is None:
                    logger.warning("试次 %d 的窗口已被缓冲区覆盖，跳过", trial)
                    break

                window_end = end / source.srate
                last_time = window_end
                algorithmic_ms = (end - onset) / source.srate * 1000.0

                started = time.perf_counter()
                pred, confidence = self._decode(window)
                command_label = None
                if confidence >= self.confidence_threshold:
                    command_label = self.debouncer.update(pred, window_end)

                command = None
                if command_label is not None:
                    command = intent_for(self.mapping, command_label)
                    self._send(
                        gateway,
                        Command(
                            intent=command,
                            label=command_label,
                            confidence=round(confidence, 4),
                            timestamp=round(window_end, 3),
                        ),
                    )
                    self.safety.note_command(command, window_end)

                # 兜底：先查超时，再查连续低置信度
                event = self.safety.check_timeout(window_end) or self.safety.observe(
                    confidence, window_end
                )
                if event is not None:
                    self._emit_stop(gateway, event, confidence)

                pipeline_ms = (time.perf_counter() - started) * 1000.0
                decisions.append(
                    Decision(
                        trial=trial,
                        window=window_index,
                        timestamp=round(start / source.srate, 3),
                        window_end=round(window_end, 3),
                        true_label=cue.label,
                        pred_label=pred,
                        confidence=round(confidence, 4),
                        votes=self.debouncer.votes,
                        command=command,
                        command_label=command_label,
                        emitted=command is not None,
                        expected_command=expected,
                        algorithmic_ms=round(algorithmic_ms, 3),
                        pipeline_ms=round(pipeline_ms, 3),
                        e2e_ms=round(algorithmic_ms + pipeline_ms, 3),
                    )
                )
                if verbose:
                    mark = "√" if pred == cue.label else "×"
                    tail = f" -> {command}" if command else ""
                    logger.info(
                        "trial=%d win=%d t=%6.2fs true=%d pred=%d%s conf=%.2f votes=%s%s",
                        trial,
                        window_index,
                        start / source.srate,
                        cue.label,
                        pred,
                        mark,
                        confidence,
                        self.debouncer.votes,
                        tail,
                    )

        return self._finish(gateway, decisions, last_time)

    def _finish(
        self, gateway: CommandGateway, decisions: list[Decision], last_time: float
    ) -> list[Decision]:
        event = self.safety.finish(last_time)
        if event is not None:
            self._emit_stop(gateway, event, 0.0)
        return decisions
