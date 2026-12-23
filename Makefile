PY ?= python
CONFIG ?= configs/default.yaml
MODEL ?= fbcca
MODELS ?= cca,fbcca,trca
DATA_CONFIG ?= configs/datasets/benchmark_ssvep.yaml

.PHONY: install test smoke evaluate compare train realtime realtime-fast realtime-eval data-download data-check clean

install:
	$(PY) -m pip install -e ".[dev]"

test:
	$(PY) -m pytest

smoke:
	$(PY) -m ssvep evaluate --config $(CONFIG) --model $(MODEL)

evaluate:
	$(PY) -m ssvep evaluate --config $(CONFIG) --model $(MODEL)

compare:
	$(PY) -m ssvep compare --models $(MODELS) --split block --folds 2 --tag smoke

train:
	$(PY) -m ssvep train --model $(MODEL) --fold 0

realtime:
	$(PY) -m ssvep realtime --config $(CONFIG) --source replay --duration 30

realtime-fast:
	$(PY) -m ssvep realtime --config $(CONFIG) --source replay --no-pace --quiet

realtime-eval:
	$(PY) scripts/realtime_eval.py --config $(CONFIG)

data-download:
	$(PY) scripts/download_benchmark.py --subjects all

data-check:
	$(PY) -m ssvep data check --config $(DATA_CONFIG)

clean:
	rm -rf outputs/runs outputs/data_checks outputs/comparisons outputs/models .pytest_cache
