"""The generated tests stay in the project: a method that failed is marked, a file where it can not be marked is left as it lies — nothing is deleted for want of a mark."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_accept import JAVA_TEST, cli, flow, java_answer, java_run
from tests.helpers_mode_b import fail_execution
from tests.test_ingest_build_reports import _case, _ingest
from tests.test_new_command import _java_word
from tests.test_p4_ingest import _write
from tools.code_slices import java_file

FAILED = '<failure message="expected: 1 but was: 2" type="org.opentest4j.AssertionFailedError">org.opentest4j.AssertionFailedError: expected: 1 but was: 2</failure>'


def _failed_run(tmp_path: Path, inside: str) -> tuple[dict, dict]:
    """Two files of tests; ``products`` of the first one, which holds *inside*, fails, the test of the second passes."""
    run = java_run(tmp_path / "project", "maven")
    first = JAVA_TEST.replace("ProductsTest", "FirstTest").replace("{\n  @Test", "{\n" + inside + "\n  @Test", 1)
    files = [("src/test/java/sample/FirstTest.java", first, "sample.FirstTest"), ("src/test/java/sample/SecondTest.java", JAVA_TEST.replace("ProductsTest", "SecondTest"), "sample.SecondTest")]
    log = flow(run, java_answer(run, files))
    assert log[-1][:2] == ("materialize", 0), log[-1]
    for name, body in (("FirstTest", FAILED), ("SecondTest", "")):
        word = f'<properties><property name="pilot.run" value="{_java_word(log[-1][2])}"/></properties>'
        _write(run["project"] / "target/surefire-reports" / f"TEST-sample.{name}.xml", f'<testsuite name="s" tests="1">{word}{_case("products", body, f"sample.{name}")}</testsuite>')
    return run, _ingest(run)[1]


def _texts(run: dict) -> list[str]:
    return [(run["project"] / "src/test/java/sample" / f"{name}.java").read_text(encoding="utf-8") for name in ("FirstTest", "SecondTest")]


def test_a_failed_method_beside_a_plain_enum_is_marked_and_the_other_file_stays(tmp_path: Path) -> None:
    run, out = _failed_run(tmp_path, "  enum Status { NEW, PAID }")
    first, second = _texts(run)
    assert out["verdict"] == "FAIL" and "quarantine_unresolved" not in out, out
    assert "test-skills finding" in first and "test-skills finding" not in second


def test_a_file_that_can_not_be_marked_stays_as_it_lies(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import code_slices, quarantine

    def refuse(*_args: object) -> str:
        raise code_slices.SliceError("not read")

    monkeypatch.setattr(quarantine, "quarantine", refuse)
    run, out = _failed_run(tmp_path, "")
    assert out["verdict"] == "FAIL" and not any("test-skills finding" in text for text in _texts(run))
    said = out["quarantine_unresolved"]
    assert "FirstTest.java" in said and "SecondTest.java" not in said and "оставлены" in said, said
    report = cli("report", "--project", str(run["project"]), "--run", run["root"].name)[1]
    text = Path(report["report_md"]).read_text(encoding="utf-8")
    assert any("FirstTest.java" in line and "оставлены в проекте как есть" in line for line in text.splitlines()), text


@pytest.mark.parametrize("body", ["NEW, PAID", "NEW, PAID,", 'NEW("n"), PAID("p")', "NEW { int v() { return 1; } }, PAID", "@Deprecated NEW, PAID", ""])
def test_an_enum_needs_no_semicolon_after_its_constants(body: str) -> None:
    source = f"package x;\nclass ATest {{\n  enum Status {{ {body} }}\n  @Test void a() {{ }}\n}}\n"
    members, _header = java_file("F", "ATest.java", source)
    assert [(row.name, row.owner) for row in members if row.kind in ("type", "method") and row.owner == "ATest"] == [("Status", "ATest"), ("a", "ATest")]


def test_a_plan_an_earlier_version_published_before_the_cut_is_finished(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """0.11.0 found no plan of the marks, published «unresolved» for every file and was cut before the files: the same attempt is closed here, and the tests stay."""
    from tools import generated_delta
    from tools.finalize_attempt import decide_dispositions

    run_root, attempt_id, delta = fail_execution(tmp_path)
    path = delta["files"][0]["path"]
    with monkeypatch.context() as earlier:
        earlier.setattr(generated_delta, "_attempt_quarantine", lambda *_args: None)
        with pytest.raises(generated_delta.GeneratedDeltaError, match="INTERRUPTED"):
            generated_delta.apply_dispositions(tmp_path, delta, {path: "QUARANTINED"}, run_root=run_root, attempt_id=attempt_id, verification="FAIL", interrupt_after_plan=True)
    done = decide_dispositions(tmp_path, delta, "FAIL", pre_trace_valid=True, run_root=run_root, attempt_id=attempt_id)
    assert [(row["disposition"], row["reason_code"]) for row in done["files"]] == [("RETAINED", "QUARANTINE_UNRESOLVED")] and (tmp_path / path).is_file()
