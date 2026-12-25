"""安全兜底：超时停车、低置信度停车、闩锁与数据流结束收尾。"""

from __future__ import annotations

from ssvep.control.safety import SafetySupervisor


def test_timeout_fires_once_after_gap_and_unlatches_on_new_command():
    sup = SafetySupervisor(timeout_seconds=1.0, low_confidence=0.0, low_conf_patience=3)
    sup.note_command("forward", 0.0)
    assert sup.check_timeout(0.9) is None
    event = sup.check_timeout(1.0)
    assert event is not None and event.reason == "timeout" and event.gap_seconds == 1.0
    sup.note_command("stop", 1.0)
    assert sup.check_timeout(5.0) is None  # 已处于停车态，不重复下发

    sup.note_command("left", 6.0)  # 新指令解除闩锁
    assert sup.check_timeout(6.5) is None
    assert sup.check_timeout(7.0).reason == "timeout"


def test_low_confidence_needs_consecutive_windows():
    sup = SafetySupervisor(timeout_seconds=10.0, low_confidence=0.3, low_conf_patience=3)
    sup.note_command("forward", 0.0)
    assert sup.observe(0.2, 1.0) is None
    assert sup.observe(0.2, 1.2) is None
    assert sup.observe(0.35, 1.4) is None  # 置信度回升，计数清零
    assert sup.observe(0.2, 1.6) is None
    assert sup.observe(0.2, 1.8) is None
    event = sup.observe(0.2, 2.0)
    assert event is not None and event.reason == "low_confidence"
    assert sup.observe(0.1, 2.2) is None  # 闩锁后不再重复


def test_stream_end_only_when_last_command_is_moving():
    sup = SafetySupervisor()
    sup.note_command("forward", 3.0)
    event = sup.finish(4.5)
    assert event is not None and event.reason == "stream_end"

    sup2 = SafetySupervisor()
    sup2.note_command("stop", 3.0)
    assert sup2.finish(4.5) is None

    sup3 = SafetySupervisor()
    assert sup3.finish(4.5) is None  # 从未下发过指令


def test_disabled_bypasses_everything():
    sup = SafetySupervisor(enabled=False, timeout_seconds=0.1, low_confidence=0.9)
    sup.note_command("forward", 0.0)
    assert sup.check_timeout(10.0) is None
    assert sup.observe(0.0, 10.0) is None
    assert sup.finish(10.0) is None


def test_invalid_params_rejected():
    for kwargs in ({"timeout_seconds": 0}, {"low_conf_patience": 0}):
        try:
            SafetySupervisor(**kwargs)
        except ValueError:
            continue
        raise AssertionError(f"应当拒绝非法参数: {kwargs}")
