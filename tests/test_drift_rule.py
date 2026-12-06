"""v0.9: one rule for a project that changed after ``scan``: the mode decides whether it stops the run, and every answer says what the run does."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.helpers_mode_b import autotest_run, cases_only_effective, finish_project, run_generator
from tests.helpers_run import shared_generator_run, stage_call as call, write_slot as put
from tools import run_pipeline
from tools.run_pipeline import cmd_finish

CLOSED = "прогон закрыт: он шёл по снимку проекта на момент scan; чтобы учесть изменения, начните новый прогон: "


def _status(project: Path, root: Path) -> dict:
    return run_pipeline.status_result(project, root.name)


def _finish(project: Path, root: Path, capsys: pytest.CaptureFixture[str], abandon: str | None = None) -> dict:
    capsys.readouterr()
    cmd_finish(SimpleNamespace(project=str(project), run=root.name, abandon=abandon))
    return json.loads(capsys.readouterr().out)


def _of_status(found: dict) -> dict:
    return {"state": found["state"], "waiting_for": found["waiting_for"], "verb": found["next"]["verb"], "text": (found.get("drift") or {}).get("fix", "")}


def _status_cell(mode: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    if mode == "cases-only":
        run = shared_generator_run(tmp_path)
        project, root, late = run["project"], run["root"], run["project"] / "src" / "extra.py"
    else:
        run = autotest_run(tmp_path)
        project, root, late = tmp_path, run["root"], tmp_path / "late.txt"
    before = _of_status(_status(project, root))
    late.write_text("late = 1\n", encoding="utf-8")
    return {**_of_status(_status(project, root)), "unchanged": (before["state"], before["waiting_for"], before["verb"])}


def _submit_cell(mode: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    if mode == "cases-only":
        run = shared_generator_run(tmp_path)
        call(capsys, "prepare", run["root"], run["stages"][0])
        (run["project"] / "src" / "extra.py").write_text("extra = 3\n", encoding="utf-8")
        put(run["root"], run["stages"][0], run["values"][0])
        _code, out = call(capsys, "submit", run["root"], run["stages"][0])
    else:
        run = autotest_run(tmp_path)
        (tmp_path / "late.txt").write_text("late\n", encoding="utf-8")
        _code, out = run_generator(run)
    return {**_of_status(out["result"]), "unchanged": None}


def _finish_cell(mode: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    if mode == "cases-only":
        root, _attempt = cases_only_effective(tmp_path)
        abandon = None
    else:
        root, abandon = autotest_run(tmp_path)["root"], "STAGE_RETRY_EXHAUSTED"
    (tmp_path / "late.txt").write_text("late\n", encoding="utf-8")
    out = _finish(tmp_path, root, capsys, abandon)
    return {"state": "closed", "waiting_for": None, "verb": None, "text": out["drift"]["fix"], "unchanged": None}


def _left_cell(mode: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    run = shared_generator_run(tmp_path)
    _finish(run["project"], run["root"], capsys, "LEFT_BEFORE_REVIEW")
    (run["project"] / "src" / "extra.py").write_text("extra = 3\n", encoding="utf-8")
    return {**_of_status(_status(run["project"], run["root"])), "unchanged": None}


def _materialize_cell(mode: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    project, root, _attempt, _values = finish_project(tmp_path)
    next(path for path in (project / "src").rglob("*.py")).write_text("x = 1\n", encoding="utf-8")
    capsys.readouterr()
    run_pipeline.main(["materialize", "--project", str(project), "--run", root.name])
    refused = json.loads(capsys.readouterr().out)
    return {**_of_status(_status(project, root)), "text": json.dumps(refused, ensure_ascii=False), "unchanged": None}


PLACES = {"status": _status_cell, "submit": _submit_cell, "finish": _finish_cell, "left": _left_cell, "materialize": _materialize_cell}
# place, mode -> (state, waiting_for, next verb, text that must be in the answer, text that must not)
CELLS = [
    ("status", "cases-only", ("generator", "agent", "prepare"), ["по снимку"], ["продолжится"]),
    ("status", "mode-b", ("drift", "human", "scan"), ["продолжится", "materialize закроет"], ["по снимку"]),
    ("submit", "cases-only", ("generator", "agent", "prepare"), [], ["drift"]),
    ("submit", "mode-b", ("drift", "human", "scan"), ["продолжится", "materialize закроет"], []),
    ("finish", "cases-only", ("closed", None, None), [CLOSED], ["продолжится", "результат получен"]),
    ("finish", "mode-b", ("closed", None, None), [CLOSED], ["продолжится", "результат получен"]),
    ("left", "cases-only", ("left", "agent", "scan"), [], ["продолжится", "снимку"]),
    ("materialize", "mode-b", ("done", "agent", "report"), ["прогон закрыт: проект изменился после scan", "начните новый прогон"], ["продолжится"]),
]


@pytest.mark.parametrize(("place", "mode", "shape", "has", "hasnt"), CELLS, ids=[f"{cell[0]}-{cell[1]}" for cell in CELLS])
def test_the_answer_says_what_the_run_does_by_its_mode(tmp_path: Path, capsys: pytest.CaptureFixture[str], place, mode, shape, has, hasnt) -> None:
    seen = PLACES[place](mode, tmp_path, capsys)
    assert (seen["state"], seen["waiting_for"], seen["verb"]) == shape, seen
    if seen["unchanged"] and mode == "cases-only":
        assert seen["unchanged"] == shape, seen  # a file outside the context does not move the way on
    assert all(word in seen["text"] for word in has) and not any(word in seen["text"] for word in hasnt), seen["text"]


def test_a_changed_file_of_the_context_stops_a_cases_only_step_at_once(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    next(path for path in (run["project"] / "src").rglob("*.py")).write_text("x = 1\n", encoding="utf-8")
    code, out = call(capsys, "prepare", run["root"], run["stages"][0])
    assert code == 2 and out["code"] == "CONTEXT_DRIFTED", out


def test_the_hint_of_a_check_that_failed_does_not_send_a_cases_only_run_to_materialize(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_generator_run(tmp_path)

    def broken(*_args: object, **_kwargs: object) -> dict:
        raise ValueError("unreadable")

    monkeypatch.setattr(run_pipeline, "_baseline_check", broken)
    hint = _status(run["project"], run["root"])["drift_check_error"]["fix"]
    assert "materialize" not in hint and "ingest" not in hint, hint
