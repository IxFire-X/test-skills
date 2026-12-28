"""What the reports that lie there say is one question, asked of ``ingest``, of a statement without reports and of a closed run: the cases a person meets, a row per case."""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from tests.test_exec_prepares import _project
from tests.test_p4_ingest import REPORT, _args, _ingest, _junit, _materialize, _word, _write
from tools import exec_commands, run_tests

SELECTED = ("tests.test_generated", "test_selected")
STATEMENT = ("BUILD_FAILED", "TESTS_NOT_STARTED")
FAILED = ('time="0.01"/>', 'time="0.01"><failure message="boom"/></testcase>'), ('failures="0"', 'failures="1"')


def _good(printed: dict, suite: str | None = None, case: tuple[str, str] = SELECTED) -> str:
    return _junit([case], suite=suite or _word(printed))


def _step(step: str, project: Path, run_root: Path, capsys, printed: dict) -> None:
    report = project / REPORT
    if step == "again":  # a new command: what lies there is of an earlier launch
        args = _args(project, run_root)
        args.again = True
        assert exec_commands.cmd_materialize(args) == 0
        capsys.readouterr()
    elif step == "older":  # copied with its old time, or the clock of the machine that ran them is behind
        at = report.stat().st_mtime - 3600
        os.utime(report, (at, at))
    elif step == "save":  # a source saved after the run: the old bytes, a new time
        source = next(path for path in sorted(project.rglob("*.py")) if path.parent.name not in {"tests", ".venv"} and ".venv" not in path.parts and ".pilot-runs" not in path.parts)
        time.sleep(0.05)
        source.write_bytes(source.read_bytes())
    elif step == "edit":
        target = project / "tests" / "test_generated.py"
        target.write_bytes(target.read_bytes() + b"\n# touched\n")
    elif step == "ingest":
        _ingest(project, run_root, capsys)
    else:
        whole = _good(printed)
        texts = {"ran": whole, "no word": _good(printed, "pytest"), "another word": _good(printed, "PILOT-0000000000000000"), "cut": whole[: whole.index("</testsuite>")],
                 "empty": "", "no tests": _junit([], suite=_word(printed)), "another test": _good(printed, case=("tests.test_other", "test_unrelated")),
                 "skipped": whole.replace('time="0.01"/>', 'time="0.01"><skipped message="no stand"/></testcase>').replace('skipped="0"', 'skipped="1"'),
                 "failed": whole.replace(*FAILED[0]).replace(*FAILED[1])}
        _write(report, texts[step])


# steps after materialize; what the person then says (None: ``ingest``); the reason or the verdict; said; not said; the tests stay in the project
ROWS = [
    pytest.param(("ran",), None, "PASS", (), (), True, id="ran as printed"),
    pytest.param(("no word",), None, "INGEST_CHALLENGE_MISSING", ("запускали не ею",), (), True, id="ran by another command"),
    pytest.param(("another word",), None, "INGEST_CHALLENGE_MISMATCH", ("прежней команды",), (), True, id="the reports of an earlier command"),
    pytest.param(("ran", "again"), None, "INGEST_REPORT_STALE", ("лежали здесь до",), (), True, id="ingest before the new command was run"),
    pytest.param((), None, "INGEST_REPORT_MISSING", ("нет XML-отчётов",), (), True, id="not run"),
    pytest.param((), "BUILD_FAILED", "NOT_RUNNABLE", (), (), False, id="the build broke, no report"),
    pytest.param(("ran",), "BUILD_FAILED", "INGEST_REASON_WITH_REPORTS", ("--again", "упали сами тесты"), (), True, id="the build broke, the report of an earlier launch"),
    pytest.param(("ran",), None, "PASS", (), (), True, id="a second launch wrote no report"),
    pytest.param((), None, "INGEST_REPORT_MISSING", ("RESULT_UNAVAILABLE",), (), True, id="a test hung"),
    pytest.param(("cut",), None, "INGEST_REPORT_MISMATCH", ("не читается",), (), True, id="a report cut short"),
    pytest.param(("cut",), "BUILD_FAILED", "INGEST_REASON_WITH_REPORTS", ("не читается", "--again", "RESULT_UNAVAILABLE"), ("упали сами тесты",), True, id="a report cut short, the build said broken"),
    pytest.param(("empty",), None, "INGEST_REPORT_MISMATCH", ("не читается",), ("запускали не ею",), True, id="an empty report"),
    pytest.param(("ran", "save"), None, "INGEST_REPORT_STALE", ("записывали файлы",), (), True, id="a source saved after the run"),
    pytest.param(("ran", "save"), "BUILD_FAILED", "INGEST_REASON_WITH_REPORTS", ("записывали файлы", "--again"), ("примите отчёт",), True, id="a source saved, the build said broken"),
    pytest.param(("no tests",), None, "INGEST_TESTS_NOT_RUN", ("ни один тест не запускался",), (), True, id="every test filtered out"),
    pytest.param(("no tests", "ingest", "ran"), None, "PASS", (), (), True, id="filtered out, then run in full"),
    pytest.param(("another test",), None, "INGEST_REPORT_MISMATCH", ("0 из 1",), (), True, id="not the tests that were reviewed"),
    pytest.param(("skipped",), None, "UNKNOWN", (), (), True, id="every test skipped"),
    pytest.param(("skipped",), "TESTS_NOT_STARTED", "INGEST_REASON_WITH_REPORTS", ("пропущены", "--again"), ("упали сами тесты",), True, id="every test skipped, said not started"),
    pytest.param(("ran", "older"), None, "INGEST_REPORT_STALE", ("слово последней команды", "там, где лежит проект"), ("лежали здесь до", "без сохранения времени"), True, id="the report of this run with an older time"),
    pytest.param(("edit",), None, "INGEST_TESTS_CHANGED", ("--restore",), (), True, id="the tests edited"),
    pytest.param(("ran", "again"), "BUILD_FAILED", "NOT_RUNNABLE", (), (), False, id="a new command, then the build broke"),
]


@pytest.mark.parametrize("steps, statement, answer, said, unsaid, kept", ROWS)
def test_the_answer_of_each_case(tmp_path: Path, capsys, steps, statement, answer, said, unsaid, kept) -> None:
    project, run_root, _attempt = _project(tmp_path)
    printed = _materialize(project, run_root, capsys)
    for step in steps:
        _step(step, project, run_root, capsys, printed)
    out = _ingest(project, run_root, capsys, **({"no_reports": True, "reason": statement} if statement else {}))[1]
    words = f"{out.get('message', '')} {out.get('fix', '')}"
    assert (out.get("reason") or out.get("verdict")) == answer, out
    assert all(part in words for part in said) and not any(part in words for part in unsaid), words
    assert (project / "tests" / "test_generated.py").exists() is kept, out


def test_reports_that_lay_there_before_the_run_are_old(tmp_path: Path, capsys) -> None:
    project, run_root, _attempt = _project(tmp_path)
    _write(project / REPORT, _junit([SELECTED]))
    _materialize(project, run_root, capsys)
    out = _ingest(project, run_root, capsys)[1]
    assert out["reason"] == "INGEST_REPORT_STALE" and "лежали здесь до" in out["message"], out


def test_a_closed_run_says_that_later_reports_were_not_read(tmp_path: Path, capsys) -> None:
    project, run_root, _attempt = _project(tmp_path)
    printed = _materialize(project, run_root, capsys)
    for step in ("ran", "ingest", "failed"):
        _step(step, project, run_root, capsys, printed)
    out = _ingest(project, run_root, capsys)[1]
    assert out["verdict"] == "PASS" and "не прочитаны" in out["closed_note"], out


@pytest.mark.parametrize("cut, statement, answer", [
    pytest.param(False, None, "PASS", id="no word to carry: taken"),
    pytest.param(True, "BUILD_FAILED", "INGEST_REASON_WITH_REPORTS", id="a report cut short, the build said broken"),
])
def test_the_answer_for_gradle(tmp_path: Path, cut: bool, statement: str | None, answer: str) -> None:
    from tests.test_report_selection import _case, _gradle, _ingest as ingest

    run, report = _gradle(tmp_path)  # a good report of this run lies there
    if cut:
        whole = f'<testsuite name="s" tests="1">{_case("products", "", "sample.ProductsTest")}</testsuite>'
        _write(report, whole[: whole.index("</testsuite>")])
    out = ingest(run, *(("--no-reports", "--reason", statement) if statement else ()))[1]
    assert (out.get("reason") or out.get("verdict")) == answer, out


@pytest.mark.parametrize("sizes, ours, statement, answer, said, unsaid", [
    pytest.param((1500,) * 4, False, None, "INGEST_CHALLENGE_MISSING", ("запускали не ею",), ("не читается", "удалите"), id="all the tests of the project: together over the limit"),
    pytest.param((3000,), False, None, "INGEST_CHALLENGE_MISSING", ("запускали не ею", "больше предела"), ("не читается", "удалите"), id="all the tests of the project: one over the limit"),
    pytest.param((3000,), True, None, "INGEST_REPORT_MISMATCH", ("больше предела", "RESULT_UNAVAILABLE"), ("обрезан", "удалите этот"), id="the report of this command over the limit"),
    pytest.param((3000,), True, "BUILD_FAILED", "INGEST_REASON_WITH_REPORTS", ("больше предела",), ("обрезан",), id="over the limit, the build said broken"),
    pytest.param((1500,) * 4, True, None, "INGEST_REPORT_MISMATCH", ("больше предела",), ("обрезан", "удалите этот"), id="the reports of this command together over the limit"),
])
def test_the_answer_for_a_report_over_the_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sizes, ours: bool, statement: str | None, answer: str, said, unsaid) -> None:
    from tests.test_ingest_build_reports import _case, _ingest as ingest, _maven

    run, word = _maven(tmp_path)
    monkeypatch.setattr(run_tests, "NATIVE_REPORT_MAX_BYTES", 2000)
    monkeypatch.setattr(run_tests, "NATIVE_REPORT_SET_MAX_BYTES", 5000)
    head = f'<properties><property name="pilot.run" value="{word}"/></properties>' if ours else ""
    for number, size in enumerate(sizes):
        _write(run["project"] / "target" / "surefire-reports" / f"TEST-sample.Report{number}.xml",
               f'<testsuite name="s" tests="1">{head}{_case("products", "", "sample.ProductsTest")}<system-out>{"x" * size}</system-out></testsuite>')
    out = ingest(run, *(("--no-reports", "--reason", statement) if statement else ()))[1]
    words = f"{out.get('message', '')} {out.get('fix', '')}"
    assert out.get("reason") == answer, out
    assert all(part in words for part in said) and not any(part in words for part in unsaid), words

