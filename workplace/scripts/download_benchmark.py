#!/usr/bin/env python
"""下载并校验 Benchmark SSVEP 数据集（35 被试 / 40 类 / 250 Hz）。

数据来源：清华大学脑机接口研究组（Tsinghua BCI Lab）公开下载页
    https://bci.med.tsinghua.edu.cn/upload/yijun/
对应论文：Wang Y., Chen X., Gao X., Gao S. (2017). A benchmark dataset for
SSVEP-based brain-computer interfaces. IEEE TNSRE, 25(10), 1746-1752.

数据集本体不进仓库：本脚本把文件下载到 `data/raw/benchmark/`（已被 .gitignore 忽略），
仓库里只保留清单（configs/datasets/benchmark_ssvep_manifest.json），其中记录
每个文件的字节数与 SHA-256，供任何机器复现“下载 → 校验 → 解压”并得到逐字节一致的数据。

用法：
    python scripts/download_benchmark.py                       # 全部 35 被试
    python scripts/download_benchmark.py --subjects 1-5          # 只取前 5 名被试
    python scripts/download_benchmark.py --dest data/raw/benchmark --no-extract
    python scripts/download_benchmark.py --update-manifest      # 首次生成清单（需作者授权后执行）

退出码：0 全部通过；1 有文件校验失败；2 清单缺失且未要求生成。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE_URL = "https://bci.med.tsinghua.edu.cn/upload/yijun/"
METADATA_FILES = ["Readme.txt", "Sub_info.txt", "64-channels.loc", "Freq_Phase.mat"]
N_SUBJECTS = 35
REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = REPO_ROOT / "configs" / "datasets" / "benchmark_ssvep_manifest.json"
DEFAULT_DEST = REPO_ROOT / "data" / "raw" / "benchmark"
CHUNK = 1 << 20


def parse_subjects(spec: str | None) -> list[int]:
    """解析 `all` / `1-5` / `1,3,7` / `1-3,9`。"""
    if spec is None or spec.strip().lower() in {"", "all"}:
        return list(range(1, N_SUBJECTS + 1))
    out: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            lo, hi = part.split("-", 1)
            out.extend(range(int(lo), int(hi) + 1))
        else:
            out.append(int(part))
    bad = [i for i in out if not 1 <= i <= N_SUBJECTS]
    if bad:
        raise ValueError(f"被试编号越界（合法范围 1-{N_SUBJECTS}）: {bad}")
    return sorted(set(out))


def _fmt_size(n_bytes: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n_bytes < 1024 or unit == "GB":
            return f"{n_bytes:7.1f} {unit}"
        n_bytes /= 1024.0
    return f"{n_bytes:7.1f} GB"


def sha256sum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def download(url: str, dest: Path, expect_size: int | None, retries: int = 3) -> None:
    """流式下载到 .part 再原子改名，避免中断留下半截文件。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(1, retries + 1):
        done = 0
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ssvep-baseline/0.2"})
            with urllib.request.urlopen(req, timeout=60) as resp, tmp.open("wb") as fh:
                total = int(resp.headers.get("Content-Length") or 0)
                while True:
                    chunk = resp.read(CHUNK)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
            if expect_size is not None and tmp.stat().st_size != expect_size:
                raise IOError(f"字节数不符：期望 {expect_size}，实际 {tmp.stat().st_size}")
            tmp.replace(dest)
            return
        except Exception as exc:  # noqa: BLE001 - 下载失败要重试并回报原因
            tmp.unlink(missing_ok=True)
            if attempt == retries:
                raise RuntimeError(f"下载失败 {url}: {exc}") from exc
            time.sleep(2 * attempt)


def extract_7z(archive: Path, out_dir: Path) -> str:
    """解压 .7z（py7zr 为可选依赖：pip install -e '.[data]'）。"""
    try:
        import py7zr
    except ImportError:
        return "skipped: 未安装 py7zr（pip install -e '.[data]'）"
    with py7zr.SevenZipFile(archive, mode="r") as zf:
        zf.extractall(path=out_dir)
    return "ok"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="下载并校验 Benchmark SSVEP 数据集")
    parser.add_argument("--dest", default=str(DEFAULT_DEST), help="下载目录（默认 data/raw/benchmark）")
    parser.add_argument("--subjects", default="all", help="被试范围，如 all / 1-5 / 1,3,7")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST), help="校验清单 JSON 路径")
    parser.add_argument("--no-extract", action="store_true", help="只下载校验，不解压 .7z")
    parser.add_argument("--update-manifest", action="store_true", help="下载后把实测字节数与 SHA-256 写回清单")
    parser.add_argument("--log", default=None, help="校验日志输出路径（默认 outputs/data_checks/）")
    parser.add_argument("--force", action="store_true", help="已存在也重新下载")
    args = parser.parse_args(argv)

    dest = Path(args.dest)
    manifest_path = Path(args.manifest)
    subjects = parse_subjects(args.subjects)

    names = METADATA_FILES + [f"S{i}.mat.7z" for i in subjects]
    manifest: dict = {"dataset": "benchmark_ssvep", "base_url": BASE_URL, "files": {}}
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.setdefault("files", {})

    if not args.update_manifest:
        missing = [n for n in names if n not in manifest["files"] or "sha256" not in manifest["files"][n]]
        if missing:
            print(f"清单缺少 {len(missing)} 个文件的校验值（示例: {missing[:3]}）。")
            print("首次建库请加 --update-manifest 生成清单；清单一旦入库，后续下载将强制校验。")
            return 2

    started = time.time()
    records: list[dict] = []
    failures = 0
    for idx, name in enumerate(names, 1):
        entry = dict(manifest["files"].get(name, {}))
        target = dest / name
        expect_size = entry.get("size")
        status = "cached"

        need_download = args.force or not target.exists()
        if target.exists() and expect_size is not None and target.stat().st_size != expect_size:
            status = "size_mismatch_redownload"
            need_download = True
        if need_download:
            print(f"[{idx}/{len(names)}] 下载 {name} ...", flush=True)
            download(BASE_URL + name, target, expect_size)
            status = "downloaded"

        size = target.stat().st_size
        digest = sha256sum(target)
        ok = True
        if expect_size is not None and size != expect_size:
            ok = False
            status = "size_mismatch"
        if entry.get("sha256") and digest != entry["sha256"]:
            ok = False
            status = "sha256_mismatch"
        if args.update_manifest or not entry.get("sha256") or not entry.get("size"):
            manifest["files"][name] = {"size": size, "sha256": digest, **(
                {"note": entry["note"]} if "note" in entry else {}
            )}
            status = "manifest_updated" if ok else status
        if not ok:
            failures += 1

        extracted = "not_attempted"
        if name.endswith(".7z") and not args.no_extract and ok:
            extracted = extract_7z(target, dest)

        print(f"    {status:24s} {_fmt_size(size)}  sha256={digest[:16]}…  解压={extracted}", flush=True)
        records.append(
            {"file": name, "status": status, "size": size, "sha256": digest,
             "extract": extracted, "verified": ok}
        )

    if args.update_manifest:
        manifest["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        manifest["n_subjects"] = N_SUBJECTS
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"清单已写入 {manifest_path}")

    log_path = Path(args.log) if args.log else (
        REPO_ROOT / "outputs" / "data_checks"
        / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}_download_benchmark.json"
    )
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(
        json.dumps(
            {
                "dataset": "benchmark_ssvep",
                "dest": str(dest),
                "subjects": subjects,
                "manifest": str(manifest_path),
                "elapsed_seconds": round(time.time() - started, 2),
                "failures": failures,
                "files": records,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"校验日志: {log_path}")
    print(f"完成：{len(names)} 个文件，失败 {failures} 个，用时 {time.time()-started:.1f}s")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
