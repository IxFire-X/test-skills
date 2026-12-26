"""1.0, the intake of the reports: every printed command has a number and a word of its own, and only the report of the last one is taken."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tests.helpers_accept import JAVA_TEST, cli, flow, java_answer, java_run
from tests.test_exec_prepares import _project
from tests.test_ingest_build_reports import _case, _maven
from tests.test_ingest_build_reports import _ingest as _ingest_java
from tests.test_p4_ingest import _human_run, _ingest, _junit, _materialize, _word, _write, REPORT
from tools import run_receipts
from tools.pilot_state import read_attempt_receipt

PASSED = [("tests.test_generated", "test_selected")]


def _again(project: Path, root: Path, *flags: str) -> dict:
    code, out = cli("materialize", "--project", str(project), "--run", root.name, *(flags or ("--again",)))
    assert code == 0, out
    return out


def _java_word(printed: dict) -> str:
    return next(token for token in printed["command"] if token.startswith("-Dpilot.run=")).partition("=")[2]


def _numbers(root: Path) -> list[str]:
    return sorted(path.name.split(".", 1)[1] for path in (root / "receipts").glob("*.materialization-command*.json"))


def test_a_new_command_has_a_new_word_and_only_its_report_is_taken(tmp_path: Path, capsys) -> None:
    project, root, attempt_id = _project(tmp_path)
    first = _materialize(project, root, capsys)
    second = _again(project, root)
    assert _word(second) != _word(first) and _numbers(root) == ["materialization-command-2.json", "materialization-command.json"]
    assert _human_run(project, first).returncode == 0
    code, refused = _ingest(project, root, capsys)
    assert code == 2 and refused["reason"] == "INGEST_CHALLENGE_MISMATCH" and _word(second) in refused["fix"], refused
    assert _human_run(project, second).returncode == 0
    assert _ingest(project, root, capsys)[1]["verdict"] == "PASS"
    taken = read_attempt_receipt(root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"]["execution_source"]
    printed = read_attempt_receipt(root, attempt_id, "materialization-command-2", "ARTIFACT_PUBLISHED")["record"]
    assert taken["human_command_digest"] == printed["command_digest"]


def _two_classes(tmp_path: Path) -> tuple[dict, dict]:
    run = java_run(tmp_path / "project", "maven")
    files = [(f"src/test/java/sample/{name}Test.java", JAVA_TEST.replace("ProductsTest", f"{name}Test"), f"sample.{name}Test") for name in ("First", "Second")]
    log = flow(run, java_answer(run, files))
    assert log[-1][:2] == ("materialize", 0), log[-1]
    return run, log[-1][2]


def _report_of(run: dict, name: str, word: str) -> Path:
    body = f'<properties><property name="pilot.run" value="{word}"/></properties>{_case("products", "", f"sample.{name}")}'
    return _write(run["project"] / "target" / "surefire-reports" / f"TEST-sample.{name}.xml", f'<testsuite name="sample.{name}" tests="1">{body}</testsuite>')


def test_a_class_the_jvm_did_not_reach_on_the_repeat_is_not_taken_from_the_run_before(tmp_path: Path) -> None:
    run, printed = _two_classes(tmp_path)
    for name in ("FirstTest", "SecondTest"):
        _report_of(run, name, _java_word(printed))
    word = _java_word(_again(run["project"], run["root"]))
    _report_of(run, "FirstTest", word)
    code, out = _ingest_java(run)
    assert code == 2 and out["reason"] == "INGEST_REPORT_MISMATCH", out
    _report_of(run, "SecondTest", word)
    assert _ingest_java(run)[1]["verdict"] == "PASS"


def test_the_tests_put_back_come_with_a_new_command(tmp_path: Path, capsys) -> None:
    project, root, _attempt_id = _project(tmp_path)
    first = _materialize(project, root, capsys)
    target = project / "tests" / "test_generated.py"
    target.write_bytes(target.read_bytes() + b"\n# by hand\n")
    restored = _again(project, root, "--restore")
    assert restored["files_restored"] == ["tests/test_generated.py"] and _word(restored) != _word(first)
    _write(project / REPORT, _junit(PASSED, suite=_word(first)))
    assert _ingest(project, root, capsys)[1]["reason"] == "INGEST_CHALLENGE_MISMATCH"


def test_a_new_maven_command_asks_to_remove_the_built_classes(tmp_path: Path) -> None:
    run, _word_of_first = _maven(tmp_path)
    note = _again(run["project"], run["root"])["new_command_note"]
    assert "target/classes" in note and "target/test-classes" in note and "правили и вернули" in note, note


def test_materialize_repeated_prints_the_last_command_and_writes_nothing(tmp_path: Path, capsys) -> None:
    project, root, _attempt_id = _project(tmp_path)
    assert "new_command_note" not in _materialize(project, root, capsys)
    second = _again(project, root)
    assert "target/" not in second["new_command_note"]  # pytest builds no classes
    before = (root / "events.jsonl").read_bytes()
    assert _materialize(project, root, capsys)["command"] == second["command"]
    assert (root / "events.jsonl").read_bytes() == before and len(_numbers(root)) == 2


def test_a_new_command_cut_before_its_event_is_passed_by(tmp_path: Path, capsys) -> None:
    project, root, attempt_id = _project(tmp_path)
    first = _materialize(project, root, capsys)
    run_receipts.receipt_target(root, attempt_id, "materialization-command-2").write_text("{}", encoding="utf-8")
    assert _materialize(project, root, capsys)["command"] == first["command"]
    third = _again(project, root)
    assert _word(third) != _word(first)
    _write(project / REPORT, _junit(PASSED, suite=_word(third)))
    assert _ingest(project, root, capsys)[1]["verdict"] == "PASS"


def test_a_recorded_result_takes_no_new_command(tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import exec_commands

    project, root, _attempt_id = _project(tmp_path)
    printed = _materialize(project, root, capsys)
    _write(project / REPORT, _junit(PASSED, suite=_word(printed)))
    with monkeypatch.context() as cut:
        cut.setattr(exec_commands, "_finish_ingest", lambda *_a: 2)  # cut after the result, before the closing
        assert cli("ingest", "--project", str(project), "--run", root.name)[0] == 2
    code, out = cli("materialize", "--project", str(project), "--run", root.name, "--again")
    assert code == 2 and out["reason"] == "INGEST_REASON_AFTER_RESULT" and "ingest" in out["fix"], out
    assert _again(project, root, "--restore")["command"] == printed["command"] and len(_numbers(root)) == 1
    assert _ingest(project, root, capsys)[1]["verdict"] == "PASS"


def test_a_run_of_0_11_with_its_one_command_closes_as_before(tmp_path: Path, capsys) -> None:
    project, root, attempt_id = _project(tmp_path)
    printed = _materialize(project, root, capsys)
    receipt = json.loads(run_receipts.receipt_target(root, attempt_id, "materialization-command").read_text(encoding="utf-8"))
    word = hashlib.sha256(f"{attempt_id}\n{receipt['generated_delta_digest']}\n{receipt['execution_request_digest']}".encode("utf-8")).hexdigest()[:16]
    assert _word(printed) == "PILOT-" + word and receipt["kind"] == "materialization-command" and _numbers(root) == ["materialization-command.json"]
    assert _human_run(project, printed).returncode == 0
    assert _ingest(project, root, capsys)[1]["verdict"] == "PASS"


@pytest.mark.parametrize("number", ["1", "02", "x", "2/../3", ""])
def test_a_number_that_is_none_names_no_file(tmp_path: Path, number: str) -> None:
    with pytest.raises(ValueError, match="invalid factual receipt"):
        run_receipts.receipt_target(tmp_path, "a" * 32, f"materialization-command-{number}")


def test_a_report_of_a_new_command_is_taken_after_an_ingest_that_was_cut(tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import exec_commands

    project, root, attempt_id = _project(tmp_path)
    failed = '<testcase classname="tests.test_generated" name="test_selected" time="0"><failure message="AssertionError: assert 1 == 2">E   assert 1 == 2</failure></testcase>'
    printed = _materialize(project, root, capsys)
    for _command in range(2):  # each is cut before its result is recorded
        _write(project / REPORT, f'<testsuites><testsuite name="{_word(printed)}" tests="1" failures="1">{failed}</testsuite></testsuites>')
        with monkeypatch.context() as cut, pytest.raises(RuntimeError):
            cut.setattr(exec_commands, "_publish_result_receipt", lambda *_a: (_ for _ in ()).throw(RuntimeError("cut")))
            _ingest(project, root, capsys)
        capsys.readouterr()
        printed = _again(project, root)
    _write(project / REPORT, f'<testsuites><testsuite name="{_word(printed)}" tests="1" failures="1">{failed}</testsuite></testsuites>')
    code, out = _ingest(project, root, capsys)
    assert out.get("verdict") == "FAIL", out
    copies = read_attempt_receipt(root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"]["execution"]["artifact_evidence"]
    assert _word(printed) in (root / next(row["path"] for row in copies if row["kind"] == "native_report")).read_text(encoding="utf-8")
