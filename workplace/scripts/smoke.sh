#!/usr/bin/env bash
# 集成版最小闭环自检：数据加载 -> 离线评估 -> 多模型对比 -> 模型产物 -> 实时回放（防抖+安全）
set -euo pipefail
cd "$(dirname "$0")/.."

python -m ssvep info >/dev/null
python -m ssvep evaluate --model cca
python -m ssvep evaluate --model fbcca
python -m ssvep compare --models cca,fbcca,trca --split block --folds 2 --tag smoke
python -m ssvep train --model trca --fold 0
python -m ssvep realtime --source replay --duration 10 --no-pace
python -m ssvep stimulus plan >/dev/null
python -m ssvep stimulus verify --trials 4 --skip-decode
