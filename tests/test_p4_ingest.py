"""P4a: a human runs the build — ``materialize`` prints the command, ``ingest`` takes the reports and holds them against the attempt.

The table of the threat model, a test per row: a report of another module, an old report that lay there before ``materialize``, a report
with extra or missing tests, a test file changed after ``materialize``, ``ingest`` without ``materialize``, ``ingest`` twice, a cut between the
receipt and its event, a link or a path outside the module, a word of the command missing or of another run — and the honest part: what a
report written by hand can pass for.  The run of the command is real (pytest of the fixture project), the reports of the refusals are written.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.test_exec_prepares import _has, _project
from tools import exec_commands
from tools.execution_adapters import GRADLE, MAVEN, ExecutionRequest, command_for
from tools.run_pipeline import build_parser

REPORT = "test-results/pytest.xml"


def _args(project: Path, run_root: Path, **extra) -> SimpleNamespace:
    return SimpleNamespace(project=str(project), run=run_root.name, module="python-pytest", language=None, target=None,
                           reports=None, no_reports=False, reason=None, **extra)


def _out(capsys: pytest.CaptureFixture[str]) -> dict:
    return json.loads(capsys.readouterr().out)


def _materialize(project: Path, run_root: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    code = exec_commands.cmd_materialize(_args(project, run_root))
    output = _out(capsys)
    assert code == 0 and output["stage"] == "materialize", output
    return output


def _junit(cases: list[tuple[str, str]], suite: str = "pytest") -> str:
    body = "".join(f'<testcase classname="{classname}" name="{name}" time="0.01"/>' for classname, name in cases)
    return (f'<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="{suite}" errors="0" failures="0" skipped="0" tests="{len(cases)}" '
            f'time="0.01" timestamp="2026-11-05T10:00:00.000000+00:00" hostname="h">{body}</testsuite></testsuites>')


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _human_run(project: Path, printed: dict, *, drop_challenge: bool = False, suite: str | None = None) -> subprocess.CompletedProcess[str]:
    """The person at the terminal: the printed command, as printed (the module runtime is in the project, so the path is the project's)."""
    command = list(printed["command"])
    if drop_challenge:
        index = command.index("-o")
        del command[index:index + 2]
    if suite is not None:
        command = [f"junit_suite_name={suite}" if token.startswith("junit_suite_name=") else token for token in command]
    cwd = (project / printed["working_directory"]).resolve()
    return subprocess.run([str(cwd / command[0]), *command[1:]], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})


def _ingest(project: Path, run_root: Path, capsys: pytest.CaptureFixture[str], **extra) -> tuple[int, dict]:
    args = _args(project, run_root)
    for key, value in extra.items():
        setattr(args, key, value)
    code = exec_commands.cmd_ingest(args)
    return code, _out(capsys)


def _terminal(run_root: Path, attempt_id: str):
    from tools.pilot_state import read_terminal_result

    try:
        return read_terminal_result(run_root, attempt_id)
    except KeyError:
        return None


@pytest.fixture()
def attempt(tmp_path: Path):
    project, run_root, attempt_id = _project(tmp_path)
    return project, run_root, attempt_id


def test_the_command_of_a_maven_module_of_a_reactor_names_the_module_and_carries_the_word(tmp_path: Path) -> None:
    (tmp_path / "pom.xml").write_text("<project><modules><module>services/api</module></modules></project>", encoding="utf-8")  # the root of the reactor
    selectors = ("org.demo.AppTest#works", "org.demo.AppTest#fails")
    reports, argv = command_for(MAVEN, str(tmp_path / "mvnw"), "default", selectors)
    request = ExecutionRequest(MAVEN, str(tmp_path / "mvnw"), argv, str(tmp_path / "services/api"), selectors, 600, reports, ("PROJECT_NATIVE_ENV",), "default", ())
    challenge = exec_commands._challenge(request, "0123456789abcdef")
    working, command = exec_commands._human_command(tmp_path, tmp_path / "services/api", "services/api", request, challenge)
    assert working == "." and command[0] == "mvnw"
    assert command[command.index("-pl") + 1] == "services/api" and "-am" in command
    assert "-Dpilot.run=0123456789abcdef" in command and command[-1] == "test"
    assert "-Dsurefire.failIfNoSpecifiedTests=false" in command
    assert challenge == {"kind": "system-property", "name": "pilot.run", "value": "0123456789abcdef"}


def test_a_module_without_a_reactor_runs_from_its_own_directory(tmp_path: Path) -> None:
    """A tests repository beside the sources of an application, the folder has no pom.xml: no -pl, no -am (the stand run, phase 3)."""
    reports, argv = command_for(MAVEN, str(tmp_path / "tests/mvnw"), "default", ("org.demo.ApiTest#works",))
    request = ExecutionRequest(MAVEN, str(tmp_path / "tests/mvnw"), argv, str(tmp_path / "tests"), ("org.demo.ApiTest#works",), 600, reports, ("PROJECT_NATIVE_ENV",), "default", ())
    working, command = exec_commands._human_command(tmp_path, tmp_path / "tests", "tests", request, {"value": "0123456789abcdef"})
    assert working == "tests" and "-pl" not in command and "-am" not in command and command[-1] == "test"


def test_gradle_has_no_word_to_carry_and_says_so() -> None:
    reports, argv = command_for(GRADLE, "/p/gradlew", "default", ("a.B#c",))
    request = ExecutionRequest(GRADLE, "/p/gradlew", argv, "/p", ("a.B#c",), 600, reports, ("PROJECT_NATIVE_ENV",), "default", ())
    assert exec_commands._challenge(request, "x") == {"kind": "not_available", "name": None, "value": None}


# --- one attempt per story: the project of an attempt takes minutes to build, the refusals change nothing, so they share it ----------------

def _word(printed: dict) -> str:
    return next(token.split("=", 1)[1] for token in printed["command"] if token.startswith("junit_suite_name="))


def _reason(code_output: tuple[int, dict]) -> str:
    code, output = code_output
    assert code == 2, output
    return output["reason"]


def _no_process(started: list):
    return lambda *a, **k: started.append(a) or (_ for _ in ()).throw(AssertionError("a process was started"))


def test_story_materialize_refusals_then_a_real_run_cut_planted_and_repeated(tmp_path: Path, capsys, monkeypatch) -> None:
    project, run_root, attempt_id = _project(tmp_path)
    started: list = []
    real_popen = subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", _no_process(started))

    # row: materialize puts the tests into the project, prints the command and the files to look at, starts nothing
    printed = _materialize(project, run_root, capsys)
    assert started == [] and _has(run_root, attempt_id, "generated-delta") and _has(run_root, attempt_id, "materialization-command")
    assert printed["files_to_review"] == ["tests/test_generated.py"] and printed["review_required"] is True and printed["repeated"] is False
    assert "не правьте и не форматируйте" in printed["note"] and "SOURCE_CHANGED" in printed["note"]
    assert printed["challenge"] == "suite-name" and any(token.startswith("junit_suite_name=PILOT-") for token in printed["command"])
    assert "tests/test_generated.py::test_selected" in printed["command"] and _terminal(run_root, attempt_id) is None and not (project / REPORT).exists()
    # row: materialize twice — the same command, nothing more written
    before = {path.name: path.read_bytes() for path in (run_root / "receipts").glob("*.materialization-command.json")}
    again = _materialize(project, run_root, capsys)
    assert again["command"] == printed["command"] and again["repeated"] is True
    assert {path.name: path.read_bytes() for path in (run_root / "receipts").glob("*.materialization-command.json")} == before

    suite = _word(printed)
    # row: no report at all — a refusal with both ways out
    code, output = _ingest(project, run_root, capsys)
    assert code == 2 and output["reason"] == "INGEST_REPORT_MISSING" and "--no-reports" in output["fix"] and "materialize" in output["fix"], output
    assert _terminal(run_root, attempt_id) is None and not list(run_root.glob("receipts/*.execution-receipt.json"))
    # row: the report of another module, extra tests, a duplicate
    _write(project / REPORT, _junit([("other.module.tests", "test_x")], suite=suite))
    assert _reason(_ingest(project, run_root, capsys)) == "INGEST_REPORT_MISMATCH"
    _write(project / REPORT, _junit([("tests.test_generated", "test_selected"), ("tests.test_extra", "test_more")], suite=suite))
    assert _reason(_ingest(project, run_root, capsys)) == "INGEST_REPORT_MISMATCH"
    _write(project / REPORT, _junit([("tests.test_generated", "test_selected")] * 2, suite=suite))
    assert _reason(_ingest(project, run_root, capsys)) == "INGEST_REPORT_MISMATCH"
    (project / REPORT).unlink()
    # row: another folder of the module — ingest reads only where the build writes (E2: from elsewhere no attempt ever closed)
    _write(project / "test-results" / "a.xml", _junit([("tests.test_generated", "test_selected")], suite=suite))
    code, output = _ingest(project, run_root, capsys, reports=str(project / "test-results"))
    assert output["reason"] == "INGEST_REPORT_OUTSIDE_MODULE", output  # the approved words (texts-approval-20261127 п. 7)
    assert output["message"].endswith(" — не место отчётов сборки " + str((project / REPORT).resolve()) + ": ingest читает отчёты только там, куда их пишет команда из materialize")
    assert output["fix"] == "перенесите отчёты туда, куда их пишет команда из materialize (report_location), и повторите ingest без --reports"
    shutil.rmtree(project / "test-results")
    # row: a path outside the module, a link
    outside = tmp_path / "elsewhere"
    _write(outside / "pytest.xml", _junit([("tests.test_generated", "test_selected")], suite=suite))
    assert _reason(_ingest(project, run_root, capsys, reports=str(outside))) == "INGEST_REPORT_OUTSIDE_MODULE"
    try:
        os.symlink(outside, project / "linked-reports", target_is_directory=True)
    except (OSError, NotImplementedError):
        pass
    else:
        # a link that came into the module after scan is a change of the project, told by its path before the reports are looked for
        code, output = _ingest(project, run_root, capsys, reports=str(project / "linked-reports"))
        assert code == 2 and output["reason"] == "INGEST_REQUEST_CHANGED" and "linked-reports" in output["message"], output
        link = project / "linked-reports"
        os.rmdir(link) if os.name == "nt" else link.unlink()  # a directory link: rmdir on Windows, unlink elsewhere
    # row: a run of the command without its word, and with the word of another run
    monkeypatch.setattr(subprocess, "Popen", real_popen)
    assert _human_run(project, printed, drop_challenge=True).returncode == 0
    assert _reason(_ingest(project, run_root, capsys)) == "INGEST_CHALLENGE_MISSING"
    assert _human_run(project, printed, suite="PILOT-ffffffffffffffff").returncode == 0
    assert _reason(_ingest(project, run_root, capsys)) == "INGEST_CHALLENGE_MISMATCH"
    # row: the real run of the printed command
    completed = _human_run(project, printed)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    # row: a result file planted before the ingest is refused, not bound (and left as it lies)
    planted = run_root / "receipts" / f"{attempt_id}.execution-receipt.json"
    _write(planted, '{"planted":true}\n')
    assert _reason(_ingest(project, run_root, capsys)) != "INGEST_REPORT_MISSING"
    assert planted.read_text(encoding="utf-8") == '{"planted":true}\n' and _terminal(run_root, attempt_id) is None
    planted.unlink()
    # row: a cut after the receipt — the same reports finish it, other bytes are refused
    real_finish = exec_commands._finish_ingest
    monkeypatch.setattr(exec_commands, "_finish_ingest", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("cut")))
    with pytest.raises(RuntimeError):
        exec_commands.cmd_ingest(_args(project, run_root))
    capsys.readouterr()
    assert planted.exists() and _terminal(run_root, attempt_id) is None
    keep = (project / REPORT).read_text(encoding="utf-8")
    (project / REPORT).write_text(keep + "<!-- touched -->", encoding="utf-8")
    assert _reason(_ingest(project, run_root, capsys)) == "INGEST_REPORT_CHANGED"
    (project / REPORT).write_text(keep, encoding="utf-8")
    monkeypatch.setattr(exec_commands, "_finish_ingest", real_finish)
    monkeypatch.setattr(subprocess, "Popen", _no_process(started))
    code, output = _ingest(project, run_root, capsys)
    assert started == [] and code == 0 and output["verdict"] == "PASS" and output["accepted"] is True, output
    # row: the result is marked as the human's
    assert output["execution_source"]["run_by"] == "human" and output["execution_source"]["statement"] == "reports"
    assert output["execution_source"]["challenge"] == "ok" and "пакет его не воспроизводил" in output["execution_source"]["note"]
    from tools.pilot_state import read_attempt_receipt

    payload = read_attempt_receipt(run_root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"]
    command_digest = json.loads(next((run_root / "receipts").glob("*.materialization-command.json")).read_text(encoding="utf-8"))["command_digest"]
    assert payload["execution_source"]["human_command_digest"] == command_digest and payload["exit_code"] is None
    # row: ingest again on the closed attempt — the same answer
    code, repeated = _ingest(project, run_root, capsys)
    assert code == 0 and repeated["verdict"] == "PASS" and repeated["finalization"] == "complete"


def _closed_by_a_report(tmp_path: Path, capsys) -> tuple[Path, Path, str]:
    project, run_root, _attempt = _project(tmp_path)
    printed = _materialize(project, run_root, capsys)
    report = _junit([("tests.test_generated", "test_selected")], suite=_word(printed))
    _write(project / REPORT, report)
    code, output = _ingest(project, run_root, capsys)
    assert code == 0 and output["verdict"] == "PASS" and "closed_note" not in output, output
    return project, run_root, report


def test_the_same_reports_on_a_closed_attempt_need_no_note(tmp_path: Path, capsys) -> None:
    project, run_root, _report = _closed_by_a_report(tmp_path, capsys)
    code, again = _ingest(project, run_root, capsys)
    assert code == 0 and again["verdict"] == "PASS" and "closed_note" not in again, again


def test_reports_of_a_later_run_on_a_closed_attempt_are_said_to_be_unread(tmp_path: Path, capsys) -> None:
    """Live run 83 (27.12): the tests were run again after the closing, and ``ingest`` gave the old numbers without a word about it."""
    project, run_root, report = _closed_by_a_report(tmp_path, capsys)
    _write(project / REPORT, report.replace('time="0.01"/>', 'time="0.01"><failure message="boom"/></testcase>').replace('failures="0"', 'failures="1"'))
    code, again = _ingest(project, run_root, capsys)
    assert code == 0 and again["verdict"] == "PASS", again  # the result of a closed attempt is not changed
    assert "не прочитаны" in again["closed_note"] and "--new-run" in again["closed_note"], again


def test_reports_of_a_launch_of_another_command_on_a_closed_attempt_are_said_to_be_unread(tmp_path: Path, capsys) -> None:
    """Found by k1 (27.12): the tests failed when run from the IDE after the closing, and ``ingest`` gave the earlier PASS without a word."""
    project, run_root, _report = _closed_by_a_report(tmp_path, capsys)
    _write(project / REPORT, _junit([("tests.test_generated", "test_selected")]).replace('time="0.01"/>', 'time="0.01"><failure message="boom"/></testcase>'))
    code, again = _ingest(project, run_root, capsys)
    assert code == 0 and "не командой пакета: они не прочитаны" in again["closed_note"], again


def test_a_statement_on_a_closed_attempt_is_said_to_be_not_recorded(tmp_path: Path, capsys) -> None:
    project, run_root, _report = _closed_by_a_report(tmp_path, capsys)
    code, again = _ingest(project, run_root, capsys, no_reports=True, reason="BUILD_FAILED")
    assert code == 0 and "не записаны" in again["closed_note"] and again["verdict"] == "PASS", again


@pytest.mark.parametrize(("reason", "noted"), [("BUILD_FAILED", False), ("TESTS_NOT_STARTED", True)], ids=["the same words again", "other words"])
def test_a_statement_said_twice_is_the_recorded_one(tmp_path: Path, capsys, reason: str, noted: bool) -> None:
    project, run_root, _attempt = _project(tmp_path)
    _materialize(project, run_root, capsys)
    _ingest(project, run_root, capsys, no_reports=True, reason="BUILD_FAILED")
    _code, again = _ingest(project, run_root, capsys, no_reports=True, reason=reason)
    assert ("не записаны" in again.get("closed_note", "")) is noted and again["verdict"] == "NOT_RUNNABLE", again


def test_a_new_command_asked_on_a_closed_attempt_is_said_to_be_not_printed(tmp_path: Path, capsys) -> None:
    project, run_root, _report = _closed_by_a_report(tmp_path, capsys)
    exec_commands.cmd_materialize(_args(project, run_root, again=True))
    output = _out(capsys)
    assert "command" not in output and "новой команды нет" in output["closed_note"] and "--new-run" in output["closed_note"], output


def test_story_an_old_report_a_stale_one_beside_a_fresh_one_the_flags_and_a_build_that_failed(tmp_path: Path, capsys) -> None:
    project, run_root, attempt_id = _project(tmp_path)
    # row: ingest without materialize — materialize is named, nothing is written
    code, output = _ingest(project, run_root, capsys)
    assert code == 2 and output["reason"] == "INGEST_WITHOUT_MATERIALIZE" and "materialize" in output["fix"], output
    assert not _has(run_root, attempt_id, "generated-delta")
    # row: an old report that lay there before materialize
    _write(project / REPORT, _junit([("tests.test_generated", "test_selected")]))
    printed = _materialize(project, run_root, capsys)
    assert _reason(_ingest(project, run_root, capsys)) == "INGEST_REPORT_STALE"
    # row: the old report had the needed test, the fresh one in its place does not
    _write(project / REPORT, _junit([("tests.test_other", "test_unrelated")], suite=_word(printed)))
    assert _reason(_ingest(project, run_root, capsys)) == "INGEST_REPORT_MISMATCH"
    # the flags of a statement
    assert _ingest(project, run_root, capsys, no_reports=True, reason="BUILD_FAILED", reports=str(project / "x"))[1]["reason"] == "INGEST_REASON_WITH_REPORTS"
    assert _ingest(project, run_root, capsys, no_reports=True)[1]["reason"] == "INGEST_REASON_UNKNOWN"
    assert _ingest(project, run_root, capsys, reason="BUILD_FAILED")[1]["reason"] == "INGEST_REASON_UNKNOWN"
    assert _terminal(run_root, attempt_id) is None
    # row: a report of the last command with a test in it says the tests ran, whatever tests they are: the statement waits for a new command
    refused = _ingest(project, run_root, capsys, no_reports=True, reason="BUILD_FAILED")[1]
    assert refused["reason"] == "INGEST_REASON_WITH_REPORTS" and "--again" in refused["fix"], refused
    args = _args(project, run_root)
    args.again = True
    assert exec_commands.cmd_materialize(args) == 0
    capsys.readouterr()
    # row: the build failed — a negative result on the human's word, the files taken out again
    code, output = _ingest(project, run_root, capsys, no_reports=True, reason="BUILD_FAILED")
    assert output["verdict"] == "NOT_RUNNABLE" and output["accepted"] is False and code != 0, output
    assert output["execution_source"]["statement"] == "BUILD_FAILED" and "пакет его не воспроизводил" in output["execution_source"]["note"]
    assert not (project / "tests" / "test_generated.py").exists() and _terminal(run_root, attempt_id)["accepted"] is False


@pytest.mark.parametrize("reason,verdict,kept", [("TESTS_NOT_STARTED", "NOT_RUNNABLE", False), ("RESULT_UNAVAILABLE", "UNKNOWN", True)])
def test_story_the_other_statements(tmp_path: Path, capsys, reason, verdict, kept) -> None:
    project, run_root, attempt_id = _project(tmp_path)
    _materialize(project, run_root, capsys)
    if reason == "RESULT_UNAVAILABLE":  # the statement does not depend on the test files, which the person may have touched
        target = project / "tests" / "test_generated.py"
        target.write_bytes(target.read_bytes() + b"\n# touched\n")
    code, output = _ingest(project, run_root, capsys, no_reports=True, reason=reason)
    assert output["verdict"] == verdict and output["accepted"] is False and code != 0, output
    assert output["execution_source"]["statement"] == reason
    assert (project / "tests" / "test_generated.py").exists() is kept and _terminal(run_root, attempt_id)["accepted"] is False


def test_story_a_test_file_changed_after_materialize_is_refused_by_name_and_restored_by_one_command(tmp_path: Path, capsys) -> None:
    project, run_root, attempt_id = _project(tmp_path)
    printed = _materialize(project, run_root, capsys)
    target = project / "tests" / "test_generated.py"
    original = target.read_bytes()
    expected = json.loads(next((run_root / "receipts").glob("*.materialization-command.json")).read_text(encoding="utf-8"))["files"][0]["content_digest"]
    target.write_bytes(original + b"\n# formatted by hand\n")
    assert _human_run(project, printed).returncode == 0
    # a report of code that is not the reviewed code is not evidence of the reviewed code: refused, nothing recorded; the file and its digest are named
    code, output = _ingest(project, run_root, capsys)
    assert code == 2 and output["reason"] == "INGEST_TESTS_CHANGED", output
    assert "tests/test_generated.py" in output["message"] and expected in output["message"] and output["files_changed"] == ["tests/test_generated.py"]
    assert "materialize" in output["fix"] and "--restore" in output["fix"] and "--no-reports --reason RESULT_UNAVAILABLE" in output["fix"]
    assert _terminal(run_root, attempt_id) is None and not list(run_root.glob("receipts/*.execution-receipt.json"))
    # the command of the fix puts the reviewed bytes back
    code = exec_commands.cmd_materialize(_with_restore(_args(project, run_root)))
    restored = _out(capsys)
    assert code == 0 and restored["files_restored"] == ["tests/test_generated.py"] and target.read_bytes() == original, restored
    # a new file in the test folder is a change of the project too: refused, and named
    extra = project / "tests" / "test_after_materialize.py"
    extra.write_text("def test_late():\n    assert True\n", encoding="utf-8")
    code, output = _ingest(project, run_root, capsys)
    assert code == 2 and output["reason"] in {"INGEST_REQUEST_CHANGED", "INGEST_TESTS_CHANGED"} and "test_after_materialize.py" in json.dumps(output, ensure_ascii=False), output
    extra.unlink()
    # the files are back, the report is still the one of the edited test
    assert _reason(_ingest(project, run_root, capsys)) == "INGEST_REPORT_STALE"
    # the person runs the command the restore printed; the ingest passes
    shutil.rmtree(project / "test-results", ignore_errors=True)
    assert _human_run(project, restored).returncode == 0
    code, output = _ingest(project, run_root, capsys)
    assert code == 0 and output["verdict"] == "PASS" and output["accepted"] is True, output


def test_a_report_made_on_other_code_is_not_taken_when_the_code_is_put_back(tmp_path: Path, capsys) -> None:
    project, run_root, _attempt_id = _project(tmp_path)
    printed = _materialize(project, run_root, capsys)
    assert _human_run(project, printed).returncode == 0
    source = next(path for path in sorted(project.rglob("*.py")) if path.parent.name not in {"tests", ".venv"} and ".venv" not in path.parts and ".pilot-runs" not in path.parts)
    source.write_bytes(source.read_bytes())  # put back: the old bytes, a new time
    code, output = _ingest(project, run_root, capsys)
    assert code == 2 and output["reason"] == "INGEST_REPORT_STALE" and source.name in output["message"], output


@pytest.mark.parametrize("ahead", [False, True], ids=["a file that is no code", "code with a time ahead of the clock"])
def test_a_time_that_tells_nothing_of_the_code_refuses_no_report(tmp_path: Path, capsys, ahead: bool) -> None:
    from tools.pilot_state import derive_state, frozen_baseline
    from tools.scan_rules import is_source

    project, run_root, _attempt_id = _project(tmp_path)
    printed = _materialize(project, run_root, capsys)
    assert _human_run(project, printed).returncode == 0
    inputs = [row["project_path"] for row in frozen_baseline(run_root, derive_state(run_root)["attempts"][-1])["inputs"]]
    named = next(path for path in inputs if is_source(path) is ahead)
    at = time.time_ns() + (3_600_000_000_000 if ahead else 0)
    os.utime(project / named, ns=(at, at))
    assert _ingest(project, run_root, capsys)[1]["verdict"] == "PASS"


def test_a_file_of_data_put_back_after_the_run_needs_no_new_run(tmp_path: Path, capsys) -> None:
    project, run_root, _attempt_id = _project(tmp_path)
    printed = _materialize(project, run_root, capsys)
    data = _write(project / "docs" / "orders.csv", "id\n")
    assert _human_run(project, printed).returncode == 0
    code, output = _ingest(project, run_root, capsys)  # a file nobody froze lies in the project: refused
    assert code == 2 and output["reason"] == "INGEST_REQUEST_CHANGED" and "без запуска" in output["fix"] and "Меняли их вы — напечатайте новую команду" in output["fix"], output
    data.unlink()
    assert _ingest(project, run_root, capsys)[1]["verdict"] == "PASS"


def test_a_source_with_a_password_in_it_is_judged_by_its_time_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import run_journal

    report, source = _write(tmp_path / "report.xml", "<r/>"), _write(tmp_path / "app" / "db.py", "x = 1\n")
    os.utime(report, ns=(1, 1))
    monkeypatch.setattr(run_journal, "frozen_baseline", lambda *_args: {"inputs": [], "secret_inputs": [{"project_path": "app/db.py"}]})
    found = exec_commands._code_written_after(tmp_path, {"run_root": tmp_path, "attempt": {}, "module_root": tmp_path}, {"files": []}, [(report, report.stat())])
    assert found == ["app/db.py"] and source.is_file()


def test_a_build_that_found_no_test_is_closed_as_one_that_ran_none(tmp_path: Path, capsys) -> None:
    project, run_root, _attempt_id = _project(tmp_path)
    printed = _materialize(project, run_root, capsys)
    _write(project / REPORT, _junit([], suite=_word(printed)))
    code, output = _ingest(project, run_root, capsys, no_reports=True, reason="TESTS_NOT_STARTED")
    assert output["verdict"] == "NOT_RUNNABLE", output


def test_a_build_that_ran_the_tests_is_not_closed_as_one_that_did_not(tmp_path: Path, capsys) -> None:
    project, run_root, attempt_id = _project(tmp_path)
    printed = _materialize(project, run_root, capsys)
    assert _human_run(project, printed).returncode == 0
    written = _write(project / "coverage.xml", "<coverage/>")  # what the tests write in the project is no sign that they did not run
    code, output = _ingest(project, run_root, capsys, no_reports=True, reason="BUILD_FAILED")
    written.unlink()
    assert code == 2 and output["reason"] == "INGEST_REASON_WITH_REPORTS" and "--no-reports" not in output["fix"].split("; ", 1)[0], output
    assert (project / "tests" / "test_generated.py").exists() and _terminal(run_root, attempt_id) is None
    assert _ingest(project, run_root, capsys)[1]["verdict"] == "PASS"


def _with_restore(args: SimpleNamespace) -> SimpleNamespace:
    args.restore = True
    return args


def test_story_the_report_written_by_hand_with_the_right_word_passes_for_a_run_and_says_whose_it_is(tmp_path: Path, capsys) -> None:
    """The honest case: a file written by hand with the right tests and the right word cannot be told from a run.  What is proved is its fit
    to this attempt; what is said is that a human supplied it (``execution_source``) and that the package did not reproduce it."""
    project, run_root, _attempt_id = _project(tmp_path)
    printed = _materialize(project, run_root, capsys)
    _write(project / REPORT, _junit([("tests.test_generated", "test_selected")], suite=_word(printed)))
    code, output = _ingest(project, run_root, capsys)
    assert code == 0 and output["execution_source"]["run_by"] == "human" and "не воспроизводил" in output["execution_source"]["note"]


def test_missing_reports_fix_says_where_they_are_looked_for_and_that_reports_is_not_needed(tmp_path: Path, capsys) -> None:
    project, run_root, _attempt_id = _project(tmp_path)
    _materialize(project, run_root, capsys)
    code, output = _ingest(project, run_root, capsys)
    assert code == 2 and output["reason"] == "INGEST_REPORT_MISSING" and "test-results" in output["message"], output
    assert "где напечатал materialize" in output["fix"] and "--reports не нужен" in output["fix"] and "абсолютный" in output["fix"], output["fix"]


def test_the_commands_are_in_the_parser_and_exec_still_parses_so_that_it_can_answer(tmp_path: Path) -> None:
    parser = build_parser()
    for command in ("materialize", "ingest", "exec"):
        assert parser.parse_args([command, "--project", str(tmp_path), "--run", "RUN-x"]).command == command
    assert parser.parse_args(["ingest", "--project", str(tmp_path), "--run", "r", "--no-reports", "--reason", "BUILD_FAILED"]).reason == "BUILD_FAILED"


def test_a_link_on_the_way_to_the_reports_is_never_read(tmp_path: Path) -> None:
    from tools.exec_commands import HostStop, _report_files

    _write(tmp_path / "elsewhere" / "pytest.xml", "<testsuite/>")
    module = tmp_path / "module"
    module.mkdir()
    try:
        os.symlink(tmp_path / "elsewhere", module / "test-results", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("no right to make a link here")
    with pytest.raises(HostStop) as refused:
        _report_files(module / "test-results", [module])
    assert refused.value.code == "INGEST_REPORT_OUTSIDE_MODULE"


def test_the_words_with_the_command_say_that_another_command_is_not_taken(tmp_path: Path, capsys) -> None:
    project, run_root, _attempt = _project(tmp_path)
    ask = _materialize(project, run_root, capsys)["ask"]
    assert ask.startswith("Запустите именно эту команду") and "отчёт другой команды пакет не примет" in ask, ask


def test_the_refusal_of_no_report_names_the_way_for_tests_that_hung(tmp_path: Path, capsys) -> None:
    project, run_root, _attempt = _project(tmp_path)
    _materialize(project, run_root, capsys)

    code, output = _ingest(project, run_root, capsys)

    assert code == 2 and output["reason"] == "INGEST_REPORT_MISSING", output
    hung = output["fix"].partition("завис")[2]
    assert "--reason RESULT_UNAVAILABLE" in hung and "тесты останутся в проекте" in hung, output["fix"]
    assert "завис" in output["human"] and "тесты останутся в проекте" in output["human"], output["human"]
    told = (Path(__file__).resolve().parents[1] / "skills" / "orchestrate" / "references" / "mode-b.md").read_text(encoding="utf-8")
    assert "--reason RESULT_UNAVAILABLE" in told.partition("hung")[2].partition(".")[0]
