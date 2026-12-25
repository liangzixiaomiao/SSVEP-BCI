"""会话调度：注视 -> 目标提示 -> 闪烁 -> 间隔，按帧推进并逐帧记录。

时间轴（单个试次，帧数由 `stimulus.timing` 换算）：

    pre(注视)      cue(提示)      stim(全部块闪烁)        iti(空屏)
    ----------    ----------    ------------------    ----------
    无 trigger     cue_onset      class_onset(100+l)    class_offset(200+l)
                   帧 0 处        闪烁第 0 帧           闪烁结束后首帧

所有 trigger 都随「该阶段第一帧」的 flip 发出；并口走 callOnFlip（帧同步），
串口在 flip 之后写并记录真实延迟。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..utils import get_logger
from .display import FrameState
from .paradigm import StimulusPlan
from .triggers import (
    BaseTrigger,
    TriggerEvent,
    class_offset_code,
    class_onset_code,
    event_codes,
)

logger = get_logger("stimulus.runner")


@dataclass
class Session:
    plan: StimulusPlan
    frames: list[dict[str, Any]]
    triggers: list[TriggerEvent]
    t0: float
    t_end: float
    aborted: bool = False
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return self.t_end - self.t0


class _SessionRunner:
    def __init__(self, plan: StimulusPlan, display: Any, trigger: BaseTrigger, cfg: Any, *, record: bool):
        self.plan = plan
        self.display = display
        self.trigger = trigger
        self.cfg = cfg
        self.record = record
        self.rows: list[dict[str, Any]] = []
        self.frame_index = 0
        self.t0: float | None = None
        self.pending_clear: int | None = None
        self.pulse_frames = int(cfg.get("stimulus.trigger.parallel.pulse_frames", 1) or 0)
        self.events = event_codes(cfg)
        self.blank = FrameState(phase="blank", blocks_on=tuple(False for _ in plan.classes))
        self.last_flip = 0.0

    def _step(
        self,
        state: FrameState,
        *,
        code: int | None = None,
        name: str = "",
        label: int | None = None,
        trial: int = -1,
        block: int = -1,
    ) -> float:
        phase = state.phase
        self.display.draw_frame(state)

        on_flip = code is not None and self.trigger.synchronous and self.display.supports_on_flip
        n_events_before = len(self.trigger.events)
        if on_flip:
            self.display.on_flip(
                self.trigger.send,
                code,
                name=name,
                label=label,
                trial=trial,
                block=block,
                phase=phase,
                frame=self.frame_index,
                mode="on_flip",
            )

        # 并口脉冲宽度：在当前帧或之后的帧把数据线复位为 0
        if self.pending_clear is not None and self.frame_index >= self.pending_clear and code is None:
            if self.trigger.synchronous and self.display.supports_on_flip:
                self.display.on_flip(self.trigger.clear)
            else:
                self.trigger.clear()
            self.pending_clear = None

        t_flip = float(self.display.flip())
        self.last_flip = t_flip
        if self.t0 is None:
            self.t0 = t_flip
        if on_flip and len(self.trigger.events) > n_events_before:
            # flip 回调内发送：发送时刻即翻页时刻，硬件同步延迟不体现在软件时间戳里
            self.trigger.events[-1].t_send = t_flip

        if code is not None and not on_flip:
            self.trigger.send(
                code,
                name=name,
                label=label,
                trial=trial,
                block=block,
                phase=phase,
                frame=self.frame_index,
                mode="after_flip",
                t_flip=t_flip,
            )
        if code is not None and self.trigger.synchronous and self.pulse_frames > 0:
            self.pending_clear = self.frame_index + self.pulse_frames

        if self.record:
            self.rows.append(
                {
                    "frame": self.frame_index,
                    "t_expected": round(self.frame_index / self.plan.refresh_hz, 9),
                    "t_abs": round(t_flip, 9),
                    "t_rel": round(t_flip - (self.t0 or t_flip), 9),
                    "phase": phase,
                    "trial": trial,
                    "block": block,
                    "label": "" if label is None else label,
                    "blocks_on": ",".join("1" if b else "0" for b in state.blocks_on),
                    "trigger_code": "" if code is None else code,
                    "trigger_name": "" if code is None else name,
                }
            )
        self.frame_index += 1
        return t_flip

    def run(self, *, max_trials: int | None = None, verbose: bool = True) -> Session:
        plan = self.plan
        timing = plan.timing
        trials = plan.trials if max_trials is None else plan.trials[: max(int(max_trials), 1)]
        n_blocks = len({t.block for t in trials})

        # 清屏一帧 + 预热，避免首帧编译/显存抖动污染时序统计；预热不计入帧号
        self.display.draw_frame(self.blank)
        self.display.flip()
        for _ in range(max(int(timing.warmup_frames), 0)):
            self.display.draw_frame(self.blank)
            self.display.flip()

        self._step(self.blank, code=self.events["experiment_start"], name="experiment_start")

        aborted = False
        for block in range(n_blocks):
            if aborted:
                break
            self._step(self.blank, code=self.events["block_start"], name="block_start", block=block)
            block_trials = [t for t in trials if t.block == block]
            for trial in block_trials:
                if self.display.should_quit():
                    self._step(self.blank, code=self.events["abort"], name="abort", trial=trial.index)
                    aborted = True
                    break

                pre_state = FrameState(phase="pre", blocks_on=tuple(False for _ in plan.classes))
                cue_state = FrameState(
                    phase="cue",
                    blocks_on=tuple(False for _ in plan.classes),
                    cue_label=trial.label,
                    trial=trial.index,
                )
                iti_state = FrameState(phase="iti", blocks_on=tuple(False for _ in plan.classes))

                for _ in range(timing.pre_frames):
                    self._step(pre_state, trial=trial.index, block=block, label=trial.label)

                self._step(
                    cue_state,
                    code=self.events["cue_onset"],
                    name="cue_onset",
                    label=trial.label,
                    trial=trial.index,
                    block=block,
                )
                for _ in range(max(timing.cue_frames - 1, 0)):
                    self._step(cue_state, trial=trial.index, block=block, label=trial.label)

                for frame_in_stim in range(timing.stim_frames):
                    on = tuple(cls.on_at(frame_in_stim) for cls in plan.classes)
                    state = FrameState(phase="stim", blocks_on=on, cue_label=trial.label, trial=trial.index)
                    if frame_in_stim == 0:
                        self._step(
                            state,
                            code=class_onset_code(self.cfg, trial.label),
                            name="class_onset",
                            label=trial.label,
                            trial=trial.index,
                            block=block,
                        )
                    else:
                        self._step(state, trial=trial.index, block=block, label=trial.label)

                self._step(
                    iti_state,
                    code=class_offset_code(self.cfg, trial.label),
                    name="class_offset",
                    label=trial.label,
                    trial=trial.index,
                    block=block,
                )
                for _ in range(max(timing.iti_frames - 1, 0)):
                    self._step(iti_state, trial=trial.index, block=block, label=trial.label)

                if verbose:
                    onset_frame = self.frame_index - timing.iti_frames - timing.stim_frames
                    logger.info(
                        "试次 %02d/%02d 块 %d 类 %d (%s) 起始码 %d 帧 %d",
                        trial.index + 1,
                        len(trials),
                        block,
                        trial.label,
                        plan.classes[trial.label].label,
                        class_onset_code(self.cfg, trial.label),
                        onset_frame,
                    )
            self._step(self.blank, code=self.events["block_end"], name="block_end", block=block)

        self._step(self.blank, code=self.events["experiment_end"], name="experiment_end")
        t_end = self.last_flip + 1.0 / plan.refresh_hz

        return Session(
            plan=plan,
            frames=self.rows,
            triggers=self.trigger.events,
            t0=float(self.t0 or 0.0),
            t_end=t_end,
            aborted=aborted,
            meta={
                "n_trials_run": len(trials),
                "trigger_backend": self.trigger.name,
                "trigger_synchronous": self.trigger.synchronous,
            },
        )


def run_session(
    plan: StimulusPlan,
    display: Any,
    trigger: BaseTrigger,
    cfg: Any,
    *,
    max_trials: int | None = None,
    verbose: bool = True,
    record: bool = True,
) -> Session:
    """执行一次完整会话。display/trigger 由调用方构造，本函数负责 open/close。"""
    display.open()
    trigger.open()
    try:
        session = _SessionRunner(plan, display, trigger, cfg, record=record).run(
            max_trials=max_trials, verbose=verbose
        )
    finally:
        trigger.close()
        display.close()
    return session
