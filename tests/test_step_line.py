"""В14: the person is told which step of how many the run is at, and a break longer than an hour is no working time."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path

import pytest

from tests.helpers_project import csv_project
from tests.helpers_run import answer_batch, csv_scan, shared_generator_run, stage_call as call
from tools import open_runs, run_pipeline, run_report
from tools.stages import step_line


def _status(run: dict) -> dict:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        run_pipeline.main(["status", "--project", str(run["project"]), "--run", run["root"].name])
    return json.loads(out.getvalue())


def test_status_names_the_step_and_the_part_of_the_cases(tmp_path: Path) -> None:
    said = _status(shared_generator_run(tmp_path))

    assert said["step_line"] == "Шаг 2 из 4: пишем кейсы, пачка 1 из 2.", said


def test_prepare_says_the_step_of_the_part_it_opens(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)

    code, said = call(capsys, "prepare", run["root"], run["stages"][0])

    assert code == 0 and said["result"]["step_line"] == "Шаг 2 из 4: пишем кейсы, пачка 1 из 2.", said


def test_submit_says_the_step_that_comes_next(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)

    code, said = answer_batch(capsys, run, 0)

    assert code == 0 and said["result"]["step_line"] == "Шаг 2 из 4: пишем кейсы, пачка 2 из 2.", said


@pytest.mark.parametrize(("state", "stage", "line"), [
    ("marker", "context-marker:baseline", "Шаг 1 из 7: разбираем требования."),
    ("human_run", None, "Шаг 6 из 7: запускаем тесты."),
    ("closure", None, "Шаг 7 из 7: собираем результат."),
])
def test_a_run_with_autotests_has_seven_steps(state: str, stage: str | None, line: str) -> None:
    assert step_line(True, state, stage) == line


def test_the_rework_of_the_cases_is_a_part_of_their_check() -> None:
    assert step_line(False, "generator", "tc-generator:rework-1") == "Шаг 3 из 4: проверяем кейсы."


def test_a_break_over_an_hour_is_named_and_no_working_time() -> None:
    at = ("10:00", "10:05", "12:05", "12:15")
    steps = [{"seq": seq, "event": event, "stage": stage, "at": f"2026-01-01T{moment}:00Z"} for seq, ((event, stage), moment) in enumerate(zip(
        (("CONTEXT_SELECTED", None), ("MODEL_REQUESTED", "context-marker:baseline"), ("MODEL_RESPONSE_RECEIVED", "context-marker:baseline"), ("ATTEMPT_TERMINAL", None)), at), 1)]
    events = [{"seq": row["seq"], "event_type": row["event"], "stage_instance_id": row["stage"], "observed_at": row["at"]} for row in steps]

    line = run_report._numbers_lines({"phases": run_report.phases(events), "steps": steps})[1]

    assert line == "Время, мин: разметка 0,0; ревью 0,0; остальное 15,0; всего 15,0. Перерыв 2 ч не считали.", line


def test_a_scan_says_the_first_step_and_how_long_a_run_takes_here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(open_runs, "usual_minutes", lambda _project, _full, _skip: 35)

    code, said = csv_scan(csv_project(tmp_path), monkeypatch)

    assert code == 0 and said["step_line"] == "Шаг 1 из 7: разбираем требования. Здесь весь прогон обычно около 35 минут.", said


def test_status_of_a_run_does_not_read_the_earlier_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_generator_run(tmp_path)
    monkeypatch.setattr(open_runs, "usual_minutes", lambda _project, _full, _skip: pytest.fail("read"))

    said = _status(run)

    assert said["step_line"] == "Шаг 2 из 4: пишем кейсы, пачка 1 из 2.", said


def test_continue_adds_how_long_a_run_takes_here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_generator_run(tmp_path)
    monkeypatch.setattr(open_runs, "usual_minutes", lambda _project, _full, _skip: 21)
    out = io.StringIO()

    with contextlib.redirect_stdout(out):
        run_pipeline.main(["status", "--project", str(run["project"])])

    said = json.loads(out.getvalue())
    assert said["step_line"] == "Шаг 2 из 4: пишем кейсы, пачка 1 из 2. Здесь весь прогон обычно около 21 минуты.", said


def test_the_usual_time_is_the_median_of_the_newest_finished_runs_of_the_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    timed = {"1": (False, 1800), "2": (True, 99999), "3": (False, 2100), "4": None, "5": (False, 2400), "6": (False, 60), "7": (False, 2700), "8": (False, 9000)}  # by age, newest first
    monkeypatch.setattr(open_runs, "run_roots", lambda _project: [Path(name) for name in timed])
    monkeypatch.setattr(open_runs, "_written", lambda root: -int(root.name))
    monkeypatch.setattr(open_runs, "_timed", lambda _project, root: timed[root.name])

    assert open_runs.usual_minutes(Path("."), False, "") == 35  # of 1800, 2100, 2400, 60, 2700: the finished ones of the mode, five of them


@pytest.mark.parametrize(("full", "names", "seconds"), [
    (False, ("tc-reviewer:canonical", "closed"), 120.0),
    (False, ("tc-generator:BATCH-1", "closed"), None),  # ended before the review: no whole run
    (False, ("tc-reviewer:canonical",), None),  # still open
    (True, ("tc-reviewer:canonical", "closed"), None),  # with the automation, ended before the tests
])
def test_only_a_run_that_got_to_its_end_tells_how_long_a_run_takes(full: bool, names: tuple, seconds: float | None) -> None:
    events = [{"event_type": "CONTEXT_SELECTED", "observed_at": "2026-01-01T10:00:00Z"}]
    for minute, name in enumerate(names, 1):
        kind = "ATTEMPT_TERMINAL" if name == "closed" else "MODEL_RESPONSE_RECEIVED"
        events.append({"event_type": kind, "stage_instance_id": name, "observed_at": f"2026-01-01T10:{minute:02d}:00Z"})

    assert open_runs._worked(events, full) == seconds
