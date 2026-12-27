"""1.0, the intake of the reports: one choice by the word of the last command — a report without it, unreadable or not, lies aside and stops nothing."""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from tests.test_ingest_build_reports import _case, _ingest, _maven, _surefire
from tests.test_new_command import _again, _java_word, _report_of, _two_classes
from tests.test_p4_ingest import _write
from tools import run_tests

REPORTS = "target/surefire-reports"
CUT = '<testsuite name="sample.OwnTest"><testcase name="own"'


@pytest.mark.parametrize("content", [CUT, "", "x" * 2048], ids=["cut", "empty", "over the limit"])
def test_a_foreign_report_that_does_not_read_lies_aside(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: str) -> None:
    run, word = _maven(tmp_path)
    monkeypatch.setattr(run_tests, "NATIVE_REPORT_MAX_BYTES", 1024)
    _write(run["project"] / REPORTS / "TEST-sample.OwnTest.xml", content)
    _surefire(run, word, _case("products", "", "sample.ProductsTest"))
    assert _ingest(run)[1].get("verdict") == "PASS"


def test_a_report_of_an_earlier_command_written_again_lies_aside(tmp_path: Path) -> None:
    run, printed = _two_classes(tmp_path)
    word = _java_word(_again(run["project"], run["root"]))
    _report_of(run, "FirstTest", word)
    _report_of(run, "SecondTest", _java_word(printed))  # the first command, run after the second was printed
    _code, out = _ingest(run)
    assert out["reason"] == "INGEST_REPORT_MISMATCH" and "SecondTest.products" in out["message"] and "FirstTest" not in out["message"], out
    assert "--again" in out["fix"], out


def test_our_own_report_cut_in_the_middle_is_named_and_never_a_pass(tmp_path: Path) -> None:
    run, printed = _two_classes(tmp_path)
    word = _java_word(printed)
    _report_of(run, "FirstTest", word)
    broken = _report_of(run, "SecondTest", word)
    broken.write_text(broken.read_text(encoding="utf-8")[:-20], encoding="utf-8")
    _code, out = _ingest(run)
    assert out["reason"] == "INGEST_REPORT_MISMATCH" and out["reports"] == [f"{REPORTS}/TEST-sample.SecondTest.xml"], out
    broken.unlink()  # the advice, done literally
    assert "SecondTest.products" in _ingest(run)[1]["message"]


def test_a_gradle_report_that_does_not_read_is_named_with_the_way_out(tmp_path: Path) -> None:
    from tests.helpers_accept import flow, java_answer, java_run

    run = java_run(tmp_path / "project", "gradle")
    log = flow(run, java_answer(run))
    assert log[-1][:2] == ("materialize", 0), log[-1]
    folder = run["project"] / log[-1][2]["report_location"]
    _write(folder / "TEST-sample.ProductsTest.xml", f'<testsuite name="s" tests="1">{_case("products", "", "sample.ProductsTest")}</testsuite>')
    foreign = _write(folder / "TEST-sample.OwnTest.xml", CUT)
    _code, out = _ingest(run)
    assert out["reason"] == "INGEST_REPORT_MISMATCH" and "TEST-sample.OwnTest.xml" in out["message"] and "удалите" in out["fix"], out
    foreign.unlink()
    assert _ingest(run)[1].get("verdict") == "PASS"


@pytest.mark.parametrize("tool", ["maven", "gradle"])
def test_a_build_that_broke_after_a_good_run_is_told_by_a_new_command(tmp_path: Path, tool: str) -> None:
    from tests.helpers_accept import flow, java_answer, java_run

    run = java_run(tmp_path / "project", tool)
    printed = flow(run, java_answer(run))[-1][2]
    word = _java_word(printed) if tool == "maven" else ""
    report = f'<testsuite name="s" tests="1"><properties><property name="pilot.run" value="{word}"/></properties>{_case("products", "", "sample.ProductsTest")}</testsuite>'
    _write(run["project"] / printed["report_location"] / "TEST-sample.ProductsTest.xml", report)
    said = _ingest(run, "--no-reports", "--reason", "BUILD_FAILED")[1]
    assert said["reason"] == "INGEST_REASON_WITH_REPORTS", said
    assert "--again" in said["fix"] and "RESULT_UNAVAILABLE" in said["fix"] and "упали сами тесты" in said["fix"], said["fix"]
    _again(run["project"], run["root"])  # the build breaks before the tests: the old report stays where it lay
    assert _ingest(run)[1]["reason"] == "INGEST_REPORT_STALE"
    assert _ingest(run, "--no-reports", "--reason", "BUILD_FAILED")[1]["verdict"] == "NOT_RUNNABLE"


def test_a_part_of_the_tests_that_ran_is_no_build_that_did_not_reach_them(tmp_path: Path) -> None:
    run, printed = _two_classes(tmp_path)
    _report_of(run, "FirstTest", _java_word(printed))
    assert _ingest(run, "--no-reports", "--reason", "TESTS_NOT_STARTED")[1]["reason"] == "INGEST_REASON_WITH_REPORTS"
    assert _ingest(run, "--no-reports", "--reason", "RESULT_UNAVAILABLE")[1]["verdict"] == "UNKNOWN"


def test_a_maven_report_without_the_word_names_the_setting_that_drops_it(tmp_path: Path) -> None:
    run, _word = _maven(tmp_path)
    _write(run["project"] / REPORTS / "TEST-sample.ProductsTest.xml", f'<testsuite name="s" tests="1">{_case("products", "", "sample.ProductsTest")}</testsuite>')
    _code, out = _ingest(run)
    assert out["reason"] == "INGEST_CHALLENGE_MISSING" and "enablePropertiesElement=false" in out["fix"] and "RESULT_UNAVAILABLE" in out["fix"], out


# --- one report says one thing ------------------------------------------------------------------------------------------------------------------

def _gradle(tmp_path: Path) -> tuple[dict, Path]:
    from tests.helpers_accept import flow, java_answer, java_run

    run = java_run(tmp_path / "project", "gradle")
    printed = flow(run, java_answer(run))[-1][2]
    return run, _write(run["project"] / printed["report_location"] / "TEST-sample.ProductsTest.xml", f'<testsuite name="s" tests="1">{_case("products", "", "sample.ProductsTest")}</testsuite>')


def test_a_report_that_lay_there_is_old_whatever_its_time_says(tmp_path: Path) -> None:
    run, report = _gradle(tmp_path)
    _again(run["project"], run["root"])
    later = time.time_ns() + 1_000_000_000
    os.utime(report, ns=(later, later))  # a copy, a checkout: the same bytes, a new time
    assert _ingest(run)[1]["reason"] == "INGEST_REPORT_STALE"


def test_a_report_with_a_time_before_the_command_is_old(tmp_path: Path) -> None:
    run, report = _gradle(tmp_path)
    os.utime(report, ns=(1_700_000_000_000_000_000,) * 2)  # an archive that kept the time of another run
    assert _ingest(run)[1]["reason"] == "INGEST_REPORT_STALE"


def _joined(word: str, other: str) -> str:
    """One file of two runs: the suite of *word* holds no test, the one of *other* holds the test we look for."""
    return "".join(f'<testsuite name="s" tests="{count}"><properties><property name="pilot.run" value="{value}"/></properties>{body}</testsuite>'
                   for value, count, body in ((word, 0, ""), (other, 1, _case("products", "", "sample.ProductsTest"))))


def test_a_test_of_another_run_in_a_file_with_our_word_is_not_taken(tmp_path: Path) -> None:
    run, word = _maven(tmp_path)
    path = _write(run["project"] / REPORTS / "TEST-sample.ProductsTest.xml", f"<testsuites>{_joined(word, '0' * 16)}</testsuites>")
    assert _ingest(run)[1]["reason"] == "INGEST_CHALLENGE_MISMATCH"
    path.write_text(f"<testsuites>{_joined(word, word)}</testsuites>", encoding="utf-8")  # both suites of ours
    assert _ingest(run)[1].get("verdict") == "PASS"


@pytest.mark.parametrize("numbers", ['tests="0"', 'tests="1" failures="1"', 'tests="1" errors="1"'])
def test_a_report_whose_numbers_deny_its_rows_is_refused(tmp_path: Path, numbers: str) -> None:
    run, word = _maven(tmp_path)
    _write(run["project"] / REPORTS / "TEST-sample.ProductsTest.xml",
           f'<testsuite name="s" {numbers}><properties><property name="pilot.run" value="{word}"/></properties>{_case("products", "", "sample.ProductsTest")}</testsuite>')
    _code, out = _ingest(run)
    assert out["reason"] == "INGEST_REPORT_MISMATCH" and "спорит сам с собой" in out["message"], out


@pytest.mark.parametrize("path, judged", [("src/test/resources/application-test.yml", True), ("src/main/resources/application.properties", True), ("pytest.ini", True),
                                          ("Pytest.ini", True), ("tox.ini", True), ("src/test/resources/junit-platform.properties", True), ("src/test/resources/Application.yml", True),
                                          ("src/test/resources/data.ini", False), ("src/test/resources/messages.properties", False),
                                          ("src/test/resources/data.sql", False), ("src/test/resources/orders.yml", False)])
def test_a_setting_of_the_tests_put_back_is_seen_by_its_time_and_their_data_is_not(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str, judged: bool) -> None:
    from tools import exec_commands, run_journal

    report = _write(tmp_path / "report.xml", "<r/>")
    os.utime(report, ns=(1, 1))
    _write(tmp_path / path, "a: 1\n")
    monkeypatch.setattr(run_journal, "frozen_baseline", lambda *_args: {"inputs": [{"project_path": path}], "secret_inputs": []})
    found = exec_commands._code_written_after(tmp_path, {"run_root": tmp_path, "attempt": {}, "module_root": tmp_path}, {"files": []}, [(report, report.stat())])
    assert found == ([path] if judged else [])


def _row(name: str, *marks: str) -> str:
    return f'<testcase classname="a" name="{name}">{"".join(f"<{mark}/>" for mark in marks)}</testcase>'


@pytest.mark.parametrize(("numbers", "rows"), [
    ('tests="1"', _row("t") + _row("u")),
    ('tests="2" failures="2"', _row("t", "failure") + _row("u")),
    ('tests="1" failures="1" errors="1"', _row("t", "failure")),
], ids=["two tests of one declared", "two failures of one found", "a failure and an error of one found"])
def test_a_suite_that_declares_less_than_it_holds_or_more_failures_is_refused(numbers: str, rows: str) -> None:
    from tools.exec_runner import _denies_itself

    assert _denies_itself(f"<testsuite {numbers}>{rows}</testsuite>".encode()) is not None


@pytest.mark.parametrize(("numbers", "rows"), [
    ('tests="4" failures="3"', _row("t", "failure", "failure", "failure")),
    ('tests="1" failures="1" errors="1"', _row("t", "failure") + _row("t", "error")),
    ('tests="1" failures="1"', _row("t", "failure", "rerunFailure")),
    ('tests="1"', _row("t", "flakyFailure")),
    ('tests="3" failures="0" errors="0" skipped="1"', _row("t") + _row("u", "skipped")),
], ids=["subtests of pytest", "a check and a tear-down of pytest", "a rerun that fails", "a flaky test", "more declared than written"])
def test_the_numbers_a_build_writes_are_taken(numbers: str, rows: str) -> None:
    from tools.exec_runner import _denies_itself

    assert _denies_itself(f"<testsuite {numbers}>{rows}</testsuite>".encode()) is None
