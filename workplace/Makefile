# 工程层快捷命令：全部在 workplace/ 下执行（采集工具在 ../tools/bhb-eegsuite/，不在本 Makefile 管理）
# 例：cd workplace && make test
PY ?= python
PIO ?= pio
CONFIG ?= configs/default.yaml
MODEL ?= fbcca
MODELS ?= cca,fbcca,trca
DATA_CONFIG ?= configs/datasets/benchmark_ssvep.yaml
STIM_DISPLAY ?= mock
STIM_TRIGGER ?= mock

.PHONY: install test smoke evaluate compare train realtime realtime-fast realtime-eval \
	car-demo car-demo-mock car-bench car-e2e fw-build fw-test data-download data-check \
	stimulus-plan stimulus-check stimulus-verify stimulus-run clean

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

car-demo:
	$(PY) -m ssvep.control.carapi.demo

car-demo-mock:
	$(PY) -m ssvep.control.carapi.demo --mock

car-bench:
	$(PY) -m ssvep.control.carapi.bench --count 200

car-e2e:
	$(PY) scripts/car_gateway_demo.py --config $(CONFIG)

# 固件为独立 PlatformIO 工程；无 ESP32 实物时只做编译与 native 单元测试
fw-build:
	cd firmware/esp32-car && $(PIO) run -e esp32dev

fw-test:
	cd firmware/esp32-car && $(PIO) test -e native

data-download:
	$(PY) scripts/download_benchmark.py --subjects all

data-check:
	$(PY) -m ssvep data check --config $(DATA_CONFIG)

stimulus-plan:
	$(PY) -m ssvep stimulus plan --config $(CONFIG)

stimulus-check:
	$(PY) -m ssvep stimulus check --config $(CONFIG) --display $(STIM_DISPLAY)

stimulus-verify:
	$(PY) -m ssvep stimulus verify --config $(CONFIG)

stimulus-run:
	$(PY) -m ssvep stimulus run --config $(CONFIG) --display psychopy --backend $(STIM_TRIGGER)

clean:
	rm -rf outputs/runs outputs/data_checks outputs/comparisons outputs/models outputs/stimulus .pytest_cache
