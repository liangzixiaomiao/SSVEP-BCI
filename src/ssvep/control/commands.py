"""控制指令的数据契约：解码结果 -> 语义指令。"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class Command:
    intent: str          # 语义指令，如 forward / left / right / stop
    label: int           # 触发的类别下标（安全停车为 stop 类下标，缺失时为 -1）
    confidence: float    # 触发时的解码置信度
    timestamp: float     # 生效时刻（秒，数据源时间轴，取窗口结束时刻）
    source: str = "ssvep"
    reason: str = "decoder"  # decoder | safety:timeout | safety:low_confidence | safety:stream_end

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def intent_for(mapping: list[str], label: int) -> str:
    if 0 <= int(label) < len(mapping):
        return str(mapping[int(label)])
    return f"class_{int(label)}"
