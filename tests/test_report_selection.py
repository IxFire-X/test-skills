"""1.0, the intake of the reports: one choice by the word of the last command — a report without it, unreadable or not, lies aside and stops nothing."""
from __future__ import annotations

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
