"""端到端延迟基准（仅模拟环境；实机数据必须现场实测，不可外推）。

用法（在 workplace/ 下执行）：
    python -m ssvep.control.carapi.bench                    # 本地假服务器，200 次 drive
    python -m ssvep.control.carapi.bench --count 500 --ttl 300
    python -m ssvep.control.carapi.bench --url http://<车IP> --token <key>   # 实机（需报备确认）
"""

from __future__ import annotations

import argparse
import statistics
import time
from typing import Any, List

from .fake_server import LocalFakeCarServer
from .http_client import HttpCarClient


def run(url: str = "", token: str = "dev-token", count: int = 200, ttl_ms: int = 300,
        hz: float = 40.0) -> int:
    server = None
    if url:
        client = HttpCarClient(url, token=token, timeout_s=1.0, retries=0)
        print(f"[bench] 目标 {url}（实机数据请自行标注网络环境）")
    else:
        server = LocalFakeCarServer(token=token).start()
        client = HttpCarClient(server.base_url, token=token, timeout_s=1.0, retries=0)
        print(f"[bench] 本地假服务器 {server.base_url}（环回，数字不代表实机）")

    samples: List[float] = []
    error_codes: dict = {}
    interval = 1.0 / max(1.0, hz)  # 按设备速率上限（50 条/秒）内节流，避免触发 rate_limited
    try:
        client.health()
        for _ in range(count):
            started = time.perf_counter()
            try:
                client.drive(0.2, 0.0, ttl_ms=ttl_ms)
            except Exception as exc:  # noqa: BLE001 - 统计各类失败原因
                code = getattr(exc, "code", type(exc).__name__)
                error_codes[code] = error_codes.get(code, 0) + 1
                continue
            samples.append((time.perf_counter() - started) * 1000.0)
            remain = interval - (time.perf_counter() - started)
            if remain > 0:
                time.sleep(remain)
        client.stop()
    finally:
        if server is not None:
            server.stop()

    if not samples:
        print("[bench] 无成功样本")
        return 1

    samples.sort()
    p50 = statistics.median(samples)
    p95 = samples[int(len(samples) * 0.95) - 1]
    print(
        f"[bench] count={len(samples)} errors={sum(error_codes.values())} {error_codes or ''} "
        f"p50={p50:.2f}ms p95={p95:.2f}ms max={samples[-1]:.2f}ms "
        f"mean={statistics.fmean(samples):.2f}ms"
    )
    print("[bench] 说明：这是「一次 HTTP 请求往返」的时延，不含 SSVEP 推理与刺激延迟")
    return 0


def main(argv: Any = None) -> int:
    parser = argparse.ArgumentParser(description="小车控制链路延迟基准（默认仅本机模拟）")
    parser.add_argument("--url", default="", help="设备地址；省略则自动起本地假服务器")
    parser.add_argument("--token", default="dev-token")
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--ttl", type=int, default=300)
    parser.add_argument("--hz", type=float, default=40.0, help="发送速率上限（设备限制 50 条/秒）")
    args = parser.parse_args(argv)
    return run(args.url, args.token, args.count, args.ttl, args.hz)


if __name__ == "__main__":
    raise SystemExit(main())
