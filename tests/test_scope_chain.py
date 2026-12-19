"""The chain of the runs of one document: a stop is asked once, and what the human saw is not asked again while the document is edited and nothing new stands in it.  A run that the round of
an earlier one let go on to its plan is a link of the chain, not its end: the human went on past it with the same questions."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_run import submit_plan
from tests.test_c12_pause import EDITED, EDITED_AGAIN, GAP, TBD, _run, _scope
from tools import scope_pause
from tools.run_journal import derive_state

GAP_4 = GAP.replace("SREQ-0003", "SREQ-0004").replace("docs/requirements.md:5", "docs/requirements.md:6")  # the same kind of gap, of the next requirement


def _let_go(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], warnings: list[str], text: str) -> Path:
    """A run that goes on after the stop of the run before it (the round lifts the stop) and publishes its plan with no answer of the human."""
    root = _run(tmp_path, monkeypatch, capsys, warnings, text)
    assert _scope(root)["pending"] is False
    code, out = submit_plan(capsys, root)
    assert code == 0, out
    return root


def test_a_run_let_go_to_its_plan_by_a_round_does_not_end_the_chain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    second = _let_go(tmp_path, monkeypatch, capsys, [GAP], EDITED)
    third = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED_AGAIN))
    assert third["pending"] is False and third["round"] == second.name  # the same gap, seen at the first run: nothing is asked again


def test_a_gap_that_is_new_after_such_a_chain_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    _let_go(tmp_path, monkeypatch, capsys, [GAP], EDITED)
    third = _scope(_run(tmp_path, monkeypatch, capsys, [GAP, GAP_4], EDITED_AGAIN))
    assert third["pending"] is True and third["fresh"] == ["SREQ-0004"]


def test_a_mark_taken_out_and_put_back_stops_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP], TBD)  # a gap and a mark of «unset» at FR-02
    _let_go(tmp_path, monkeypatch, capsys, [GAP], EDITED)  # the mark is out of the text, the gap stands
    third = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], TBD))  # and back
    assert third["pending"] is True and third["fresh"] == ["SREQ-0002"]


def test_a_mark_that_stays_through_the_chain_is_asked_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _scope(_run(tmp_path, monkeypatch, capsys, [], TBD))
    assert first["pending"] is True and [row["code"] for row in first["reasons"]] == ["tbd"]
    _let_go(tmp_path, monkeypatch, capsys, [], TBD.replace("FR-04. Вход по паролю.", "FR-04. Вход по паролю, две попытки."))
    third = _scope(_run(tmp_path, monkeypatch, capsys, [], TBD.replace("FR-04. Вход по паролю.", "FR-04. Вход по паролю, три попытки.")))
    assert third["pending"] is False and third["reasons"]  # the mark is named in the report, it does not stop


def test_a_run_with_no_reason_ends_the_chain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    code, out = submit_plan(capsys, _run(tmp_path, monkeypatch, capsys, [], EDITED))  # nothing is unclear in it: no stop was lifted there
    assert code == 0, out
    third = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED_AGAIN))
    assert third["pending"] is True and third["round"] is None and third["fresh"] is None  # a plain stop of its own, not «after the edit something new stands»


def test_a_run_begun_with_no_pause_ends_the_chain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    unasked = _run(tmp_path, monkeypatch, capsys, [GAP], EDITED, no_pause=True)  # nobody was asked there: the human did not go on past anything
    code, out = submit_plan(capsys, unasked)
    assert code == 0, out
    third = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED_AGAIN))
    assert third["pending"] is True and third["round"] is None


# ---- the verdict of each run of a chain by its own record -------------------------------------------------------------------------------------

def _chain(monkeypatch: pytest.MonkeyPatch, fixed: dict[str, object], nearest: dict[str, str]) -> None:
    monkeypatch.setattr(scope_pause, "_fixed", lambda path, read: fixed[path.name])
    monkeypatch.setattr(scope_pause, "_brought", lambda path, read, found, texts: False)
    monkeypatch.setattr(scope_pause, "_nearest", lambda root, attempt_id, state: (Path(nearest[root.name]), ({}, "a", {})) if root.name in nearest else None)


@pytest.mark.parametrize(("fixed", "nearest", "stopped"), [
    ({"n0": "through", "n1": True}, {"n0": "n1"}, True),  # let go on after a stop that was answered: what stood then stands
    ({"n0": "through", "n1": None}, {"n0": "n1"}, True),  # after a stop that was left
    ({"n0": "through", "n1": False}, {"n0": "n1"}, False),
    ({"n0": "through"}, {}, False),  # nothing before it to carry the stop on
    ({"n0": "through", "n1": "through", "n2": None}, {"n0": "n1", "n1": "n2"}, True),
    ({"n0": "through", "n1": None, "n2": True}, {"n0": "n1", "n1": "n2"}, False),  # the run before it was itself lifted by a stop: one round, then it asks
])
def test_a_run_let_go_to_its_plan_is_a_link_of_the_chain(monkeypatch: pytest.MonkeyPatch, fixed: dict[str, object], nearest: dict[str, str], stopped: bool) -> None:
    _chain(monkeypatch, fixed, nearest)
    assert scope_pause._stopped(Path("n0"), ({}, "a", {}), dict) is stopped


def test_the_record_of_a_run_let_go_to_its_plan_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    second = _let_go(tmp_path, monkeypatch, capsys, [GAP], EDITED)
    state = derive_state(second)
    attempt_id = str(state["attempts"][-1]["attempt_id"])
    assert scope_pause._fixed(second, (state, attempt_id, scope_pause._marker(second, state, attempt_id))) == "through"
