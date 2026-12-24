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


def _context_cell(mode: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    run = shared_generator_run(tmp_path)
    (run["project"] / "src" / "evidence.py").write_text("x = 1\n", encoding="utf-8")  # the file of the context: ``src`` holds a second one, and the order of a folder is the file system's
    found = _status(run["project"], run["root"])
    return {**_of_status(found), "text": found["drift"]["fix"] + " | " + found.get("recovery", ""), "unchanged": None}


def _ingest_cell(mode: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    from tests.helpers_mode_b import prepared_project
    from tools import exec_commands

    project, root, _attempt = prepared_project(tmp_path)
    args = SimpleNamespace(project=str(project), run=root.name, module="python-pytest", language=None, target=None, reports=None, no_reports=False, reason=None, restore=False)
    assert exec_commands.cmd_materialize(args) == 0
    (project / "late.txt").write_text("late\n", encoding="utf-8")
    capsys.readouterr()
    exec_commands.cmd_ingest(args)
    refused = json.loads(capsys.readouterr().out)
    assert refused["code"] == "INGEST_REQUEST_CHANGED", refused
    return {**_of_status(_status(project, root)), "text": refused["message"], "unchanged": None}


PLACES = {"context": _context_cell, "ingest": _ingest_cell, "status": _status_cell, "submit": _submit_cell, "finish": _finish_cell, "left": _left_cell, "materialize": _materialize_cell}
# place, mode -> (state, waiting_for, next verb, text that must be in the answer, text that must not)
CELLS = [
    ("status", "cases-only", ("generator", "agent", "prepare"), ["по снимку"], ["продолжится"]),
    ("status", "mode-b", ("drift", "human", "scan"), ["тогда прогон продолжится; пока они изменены, первый materialize закроет прогон, а ingest после materialize откажет"], ["по снимку"]),
    ("submit", "cases-only", ("generator", "agent", "prepare"), [], ["drift"]),
    ("submit", "mode-b", ("drift", "human", "scan"), ["тогда прогон продолжится; пока они изменены, первый materialize закроет прогон, а ingest после materialize откажет"], []),
    ("finish", "cases-only", ("closed", None, None), [CLOSED], ["продолжится", "результат получен"]),
    ("finish", "mode-b", ("closed", None, None), [CLOSED], ["продолжится", "результат получен"]),
    ("left", "cases-only", ("left", "agent", "scan"), [], ["продолжится", "снимку"]),
    ("context", "cases-only", ("drift", "human", "scan"), ["верните эти файлы к состоянию на момент scan — тогда прогон продолжится", "файлы проекта изменились"], ["по снимку", "повреждены", "materialize"]),
    ("ingest", "mode-b", ("drift", "human", "scan"), ["файлы проекта изменились после scan", "первый materialize закроет прогон"], ["прогон закрыт: проект"]),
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
    (run["project"] / "src" / "evidence.py").write_text("x = 1\n", encoding="utf-8")  # the file of the context: ``src`` holds a second one, and the order of a folder is the file system's
    code, out = call(capsys, "prepare", run["root"], run["stages"][0])
    assert code == 2 and out["code"] == "CONTEXT_DRIFTED", out


def test_the_hint_of_a_check_that_failed_does_not_send_a_cases_only_run_to_materialize(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_generator_run(tmp_path)

    def broken(*_args: object, **_kwargs: object) -> dict:
        raise ValueError("unreadable")

    monkeypatch.setattr(run_pipeline, "_baseline_check", broken)
    hint = _status(run["project"], run["root"])["drift_check_error"]["fix"]
    assert "materialize" not in hint and "ingest" not in hint, hint


def test_scan_says_that_the_run_it_leaves_for_a_drift_stays_open(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_f3_scan_finish import _cut_scan, _pipeline, _runs, _scan_argv

    project, _expected, _cut = _cut_scan(tmp_path, monkeypatch, capsys, nth=2)
    [root] = _runs(project)
    (project / "services" / "api" / "src" / "part0.py").write_text("VALUE_0 = 'changed'\n" * 40, encoding="utf-8")
    _code, again = _pipeline(capsys, _scan_argv(project))
    [row] = [row for row in again["abandoned_runs"] if root.name in row]
    assert "дрейф" in row and "остаётся открытым" in row, row


def test_ready_says_what_a_changed_file_does_in_each_mode(tmp_path: Path) -> None:
    from tests.test_first_run import _python_project
    from tools.ready import check

    project = _python_project(tmp_path, runtime=True)
    cases = next(row for row in check(project, [], "cases-only-v1", "nested")["checks"] if row["id"] == "run:freeze")["message"]
    assert "по снимку" in cases and "status покажет дрейф" not in cases and "materialize" not in cases
    pilot = next(row for row in check(project, [], "local-pilot-v1", "nested")["checks"] if row["id"] == "run:freeze")["message"]
    assert "materialize закроет прогон" in pilot


def test_ready_says_the_snapshot_when_the_pilot_request_goes_as_cases_only(tmp_path: Path) -> None:
    from tests.test_first_run import _python_project
    from tools.ready import check

    rows = check(_python_project(tmp_path, runtime=False), [], "local-pilot-v1", "nested")["checks"]  # no build: the row says the run goes as cases-only
    assert any("пойдёт в режиме «Только кейсы»" in row["message"] for row in rows)
    assert "materialize" not in next(row for row in rows if row["id"] == "run:freeze")["message"]


def test_the_recovery_of_a_mode_b_drift_says_that_materialize_closes_the_run(tmp_path: Path) -> None:
    run = autotest_run(tmp_path)
    (tmp_path / "late.txt").write_text("late\n", encoding="utf-8")
    assert "первый materialize закроет прогон" in _status(tmp_path, run["root"])["recovery"]


def test_the_documents_say_that_a_cases_only_run_goes_on_by_the_snapshot() -> None:
    root = Path(__file__).resolve().parents[1]
    how = " ".join((root / "HOW-TO-USE.md").read_text(encoding="utf-8").split())
    usage = " ".join((root / "USAGE.md").read_text(encoding="utf-8").split())
    skill = " ".join((root / "skills" / "orchestrate" / "SKILL.md").read_text(encoding="utf-8").split())
    assert "прогон идёт по снимку" in how and "верните их или начните новый прогон командой из `drift.fix`" not in how
    assert "прогон идёт по снимку" in usage and "вернуть файлы или начать новый прогон." not in usage
    assert "`drift` alone is no stop" in skill and "baseline drift named by a refusal or by `state: drift`" in skill
