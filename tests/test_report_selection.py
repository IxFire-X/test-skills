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
