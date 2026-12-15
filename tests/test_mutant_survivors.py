"""One short test for each mutant of the mutation run of 15.12 that no test of the repository killed (green on the code, red on the mutant).

Each docstring names the place and the mutation.  Not here: ``run_lock.py`` ``_take`` ``>=`` -> ``>`` on the deadline (the difference is one
poll of 50 ms at the exact moment of the deadline, and a test of it holds to the clock and the sleep inside) and ``confined_output.py``
``resolve(strict=True)`` -> ``strict=False`` (a missing root is refused by the next step with the same error: no user sees a difference)."""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import quarantine, review_canaries, run_lock


@pytest.fixture
def lock(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """A lock that takes the descriptor 7 and counts what is given back; ``_HELD`` is cleaned after the test."""
    given_back: list[int] = []
    monkeypatch.setattr(run_lock, "_ENABLED", True)
    monkeypatch.setattr(run_lock, "_take", lambda project, path, wait=None: 7)
    monkeypatch.setattr(run_lock, "_unlock", given_back.append)
    root = tmp_path / "run"
    yield root, given_back
    run_lock._HELD.pop(str(root), None)


def test_hold_keeps_the_descriptor_for_the_process(lock, tmp_path: Path) -> None:
    """``run_lock.py:59`` ``descriptor is not None`` -> ``is None``: the lock is not remembered, the next call takes it again and waits for itself."""
    root, _given_back = lock
    run_lock.hold(tmp_path, root)
    assert run_lock._HELD.get(str(root)) == 7


def test_for_one_read_gives_the_lock_back_after_the_read(lock, tmp_path: Path) -> None:
    """``run_lock.py:108`` ``self._descriptor is not None`` -> ``is None`` in ``__exit__``: the lock of the run stays held after the look."""
    root, given_back = lock
    with run_lock.for_one_read(tmp_path, root):
        assert str(root) in run_lock._HELD
    assert given_back == [7] and str(root) not in run_lock._HELD


def test_one_cause_holds_when_the_group_is_exactly_half_of_the_failed() -> None:
    """``quarantine.py:243`` ``2 * count >= failed`` -> ``>``: with exactly half of the failed the summary line loses its one cause."""
    group = {"rule": "status", "cause": "ответ 403 вместо ожидаемого 200 (5)", "count": 5, "methods": ["m1", "m2", "m3", "m4", "m5"]}
    assert quarantine.one_cause([group], 10) is group


def test_no_twin_is_made_when_none_are_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    """``review_canaries.py:348`` ``len(rows) >= count`` -> ``>``: one twin more than the count that was asked."""
    monkeypatch.setattr(review_canaries, "_base", lambda *args, **kwargs: {"class": review_canaries.TWIN})
    order = [{"case_id": "TC-1", "steps": [{"step_id": "STEP-1", "expectations": [
        {"expectation_id": "EXP-1", "assertions": [], "text": "First long clause here; Second long clause here"}]}]}]
    assert review_canaries._twins(order, set(), 0, "sha256:" + "0" * 64) == []
