#!/usr/bin/env python
"""假服务器端到端 demo：回放 -> 滑窗解码 -> 防抖 -> 安全兜底 -> CarClient(http) -> 本地假服务器。

全部在本机环回地址（127.0.0.1）完成：不连接真实小车、不下发真实串口指令。
用途：验证“网关 -> CarClient HTTP -> 设备状态机”的协议与停车语义是否接通。

用法：
    python scripts/car_gateway_demo.py
    python scripts/car_gateway_demo.py --trials-per-class 4 --duration 20
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ssvep.config import load_config  # noqa: E402
from ssvep.control.carapi.fake_server import LocalFakeCarServer  # noqa: E402
from ssvep.control.gateway import build_gateway  # noqa: E402
from ssvep.data import load_recording  # noqa: E402
from ssvep.models.registry import create_decoder  # noqa: E402
from ssvep.preprocess.pipeline import preprocess_recording  # noqa: E402
from ssvep.realtime.service import RealtimeService  # noqa: E402
from ssvep.realtime.sources import ReplaySource  # noqa: E402
from ssvep.utils import set_seed  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SSVEP -> CarClient(http) -> 本地假服务器 demo")
    parser.add_argument("--config", default=str(ROOT / "configs" / "default.yaml"))
    parser.add_argument("--trials-per-class", type=int, default=3, help="每类合成试次数（保持 demo 快速）")
    parser.add_argument("--duration", type=float, default=0.0, help="按数据时间轴限制运行时长，0 表示跑完")
    args = parser.parse_args(argv)

    cfg = load_config(
        args.config,
        overrides=[
            f"dataset.params.n_trials_per_class={args.trials_per_class}",
            "control.gateway=http",
        ],
    )
    set_seed(int(cfg.get("seed", 42)))

    # 训练/解码窗口对齐（与 CLI realtime 一致）
    window = float(cfg.get("realtime.window_seconds", 1.4))
    cfg.set("preprocess.tmax", round(float(cfg.get("preprocess.tmin", 0.14)) + window, 6))
    recording = load_recording(cfg)
    epochs = preprocess_recording(recording, cfg)
    decoder = create_decoder(
        str(cfg.get("model.name")), epochs.stimuli, epochs.srate, dict(cfg.get("model.params") or {})
    )
    if decoder.requires_fit:
        decoder.fit(epochs.X, epochs.y)

    server = LocalFakeCarServer(token="demo-token").start()
    cfg.set("control.car.base_url", server.base_url)
    cfg.set("control.car.token", "demo-token")
    cfg.set("control.car.retries", 0)

    gateway = build_gateway(cfg, echo=False)
    print(f"[demo] 假服务器 {server.base_url}（环回，无真实硬件）")
    print(f"[demo] 网关={type(gateway).__name__} 客户端={type(gateway.client).__name__}")

    source = ReplaySource(
        recording,
        step_seconds=float(cfg.get("realtime.step_seconds", 0.2)),
        buffer_seconds=float(cfg.get("realtime.replay.buffer_seconds", 30.0)),
        pace=False,
    )
    service = RealtimeService(decoder, cfg)
    duration = args.duration or None

    try:
        started = time.perf_counter()
        decisions = service.run(source, gateway=gateway, duration_seconds=duration, verbose=False)
        elapsed = time.perf_counter() - started

        print(f"[demo] 试次={len({d.trial for d in decisions})} 窗口={len(decisions)} 耗时={elapsed:.2f}s")
        print("[demo] 指令序列（回放 -> 防抖 -> CarClient http -> 假服务器）：")
        for command, result in zip(gateway.sent, gateway.results):
            print(
                f"  seq={result['seq']:<4} intent={command.intent:<8} reason={command.reason:<20} "
                f"conf={command.confidence:.2f} t={command.timestamp:.2f}s ok={result['ok']}"
            )
        print(f"[demo] 安全事件 {len(service.safety_events)} 条：")
        for event in service.safety_events:
            print(f"  reason={event.reason:<14} t={event.timestamp:.2f}s gap={event.gap_seconds:.2f}s")

        state = gateway.client.state()
        print(
            "[demo] 设备状态 | stopped=%s reason=%s counters=%s"
            % (state["stopped"], state["last_stop_reason"], state["counters"])
        )
        stats = getattr(gateway.client, "stats", {})
        print(
            "[demo] HTTP 往返 | p_last=%.2fms max=%.2fms 请求=%s"
            % (stats.get("last_latency_ms", 0.0), stats.get("max_latency_ms", 0.0), stats.get("requests", 0))
        )
        print("[demo] 注意：延迟为环回数字，不代表实机；未接真实硬件")

        ok = bool(gateway.sent) and state["stopped"] and gateway.sent[-1].intent == "stop"
        print("[demo] PASS" if ok else "[demo] FAIL：未产生指令或最终未停车")
        return 0 if ok else 1
    finally:
        gateway.client.stop_safe("demo_exit")
        gateway.close()
        server.stop()


if __name__ == "__main__":
    raise SystemExit(main())
