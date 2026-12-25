"""可执行 Demo：完整跑一遍 health → config → drive → action → stop。

用法（在 workplace/ 下执行）：
    python -m ssvep.control.carapi.demo        # 自动起本地假服务器（模拟硬件）
    python -m ssvep.control.carapi.demo --mock # 进程内 Mock，无网络
    python -m ssvep.control.carapi.demo --url http://127.0.0.1:8080 --token dev-token  # 接已有假服务器
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from typing import Any, Dict

from .errors import CarApiError
from .fake_server import LocalFakeCarServer
from .http_client import HttpCarClient
from .mock_client import MockCarClient


def _print_step(name: str, payload: Dict[str, Any]) -> None:
    print(f"  {name:<10} {payload}")


def run(url: str = "", token: str = "dev-token", use_mock: bool = False) -> int:
    server = None
    if use_mock:
        client = MockCarClient(use_virtual_clock=False)
        print("[demo] 使用进程内 Mock 设备")
    elif url:
        client = HttpCarClient(url, token=token)
        print(f"[demo] 使用已有服务器 {url}")
    else:
        server = LocalFakeCarServer(token=token).start()
        client = HttpCarClient(server.base_url, token=token)
        print(f"[demo] 已启动本地假服务器 {server.base_url}（token={token}）")

    try:
        health = client.health()
        _print_step("health", {k: health[k] for k in ("mode", "watchdog_ms", "stopped") if k in health})

        cfg = client.config()
        _print_step("config", {k: cfg[k] for k in ("max_linear", "max_angular", "watchdog_ms", "chassis")})

        print("[demo] 梯形速度扫描（归一化 linear 0→0.5→0），每条 ttl=300ms")
        for i in range(12):
            linear = 0.5 * math.sin(math.pi * i / 11)
            resp = client.drive(linear, 0.0)
            st = client.state()
            print(
                f"  drive {i:02d} cmd={linear:+.3f} -> applied={st['linear']:+.3f} "
                f"motors={st['motors']} seq={resp.seq}"
            )
            time.sleep(0.05)

        print("[demo] 离散动作（SSVEP 四类）")
        for action in ("forward", "left", "right", "stop"):
            resp = client.action(action, duration_ms=300)
            print(f"  action={action:<8} seq={resp.seq} data={resp.data.get('action', resp.data)}")

        print("[demo] 停止（幂等）：连续两次 stop")
        for _ in range(2):
            resp = client.stop()
            print(f"  stop ok={resp.ok} data={resp.data}")

        # 演示安全语义：不刷新指令 → TTL 到期自动停车
        print("[demo] TTL 过期自动停车验证：下发 drive 后不刷新，等待 0.6s")
        client.drive(0.4, 0.0, ttl_ms=250)
        time.sleep(0.6)
        st = client.state()
        print(f"  state moving={st['moving']} reason={st['last_stop_reason']} counters={st['counters']}")

        latency = getattr(client, "stats", {}).get("last_latency_ms")
        shown = f"{latency} ms" if latency is not None else "n/a（进程内 Mock）"
        print(f"[demo] 端到端延迟（单次请求，仅模拟环境）：{shown}")
        print("[demo] PASS")
        return 0
    except CarApiError as exc:
        print(f"[demo] FAIL {exc.code}: {exc.message}", file=sys.stderr)
        return 1
    finally:
        try:
            client.stop_safe("demo_exit")
            client.close()
        finally:
            if server is not None:
                server.stop()


def main(argv: Any = None) -> int:
    parser = argparse.ArgumentParser(description="小车控制 API Demo（默认不接触真实硬件）")
    parser.add_argument("--url", default="", help="已存在的服务器地址，例如 http://127.0.0.1:8080")
    parser.add_argument("--token", default="dev-token", help="设备密钥（X-Car-Key）")
    parser.add_argument("--mock", action="store_true", help="使用进程内 Mock 设备（无网络）")
    args = parser.parse_args(argv)
    return run(url=args.url, token=args.token, use_mock=args.mock)


if __name__ == "__main__":
    raise SystemExit(main())
