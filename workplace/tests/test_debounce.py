"""防抖：多数投票、冷却与门限。"""

from __future__ import annotations

from ssvep.control.debounce import Debouncer


def test_majority_vote_emits_after_min_votes():
    deb = Debouncer(window=5, min_votes=3, cooldown_seconds=1.0)
    assert deb.update(2, 0.0) is None
    assert deb.update(2, 0.1) is None
    assert deb.update(1, 0.2) is None
    assert deb.update(2, 0.3) == 2


def test_cooldown_suppresses_same_command():
    deb = Debouncer(window=3, min_votes=2, cooldown_seconds=1.0)
    assert deb.update(0, 0.0) is None
    assert deb.update(0, 0.1) == 0
    assert deb.update(0, 0.5) is None
    assert deb.update(0, 1.2) == 0
    assert deb.emitted == 2


def test_unstable_votes_do_not_emit():
    deb = Debouncer(window=4, min_votes=3, cooldown_seconds=0.0)
    for label in [0, 1, 2, 3]:
        assert deb.update(label, 0.0) is None


def test_reset_votes_keeps_cooldown():
    deb = Debouncer(window=3, min_votes=2, cooldown_seconds=5.0)
    assert deb.update(1, 0.0) is None
    assert deb.update(1, 0.1) == 1
    deb.reset_votes()
    assert deb.votes == []
    assert deb.update(1, 0.2) is None
    assert deb.update(1, 0.3) is None  # 同指令仍在冷却期
