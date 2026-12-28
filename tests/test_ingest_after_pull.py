"""The command is printed, the developer pulls, the person runs the tests: what the run of mode B says about a project that moved under its command."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import snapshots
from tests.helpers_review import finding
from tests.helpers_run import openspec_scan
from tests.test_openspec_beside import CHANGE, _project as openspec_project
from tests.test_openspec_marker import _prepare
from tests.p4_flow import flow_args, human_run
from tests.test_automation_revision_budget import review
from tests.test_profile_flows import ROOT, _api, _automation_answer, _cases_written, _cli, _front, _put
from tools import exec_commands, run_journal, run_lock, run_pipeline
from tools.run_receipts import receipt_target

DOCUMENT, SOURCE, NEW = "docs/requirements.md", "src/sample.py", "src/throttle.py"


def _accepted(folder: Path) -> dict:
    """A run of a project with a requirements document, walked by the commands up to the accepted automation.  The reviewer sends one case back and it
    is subtracted: only such a run builds its set again from the answers of the model each time its record is read — and they stand on the context files."""
    run = _front(ROOT, folder, "local-pilot-v1", requirements=2)
    _cases_written(ROOT, run)
    run_root = run["run_root"]

    def step(command: str, stage: str, *flags: str) -> dict:
        code, out = _api(ROOT, command, "--run-root", str(run_root), "--stage", stage, *flags)
        assert code == 0, (command, stage, out)
        return out["result"]

    def answer(stage: str, value: dict, *flags: str) -> dict:
        _put(Path(step("prepare", stage, *flags)["answer_slot"]), value)
        return step("submit", stage)

    from tools.canonical_document import document_sha256
    from tools.orchestrate_test_case_revision import journal_assembly
    from tools.pilot_state import read_attempt_receipt, read_effective_canonical

    candidate = journal_assembly(run_root, run["attempt_id"])[0]
    cases = [case["case_id"] for case in candidate["test_cases"]]
    sent_back = {"verdict": "ТРЕБУЕТ ДОРАБОТКИ", "effective": None, "reviewed_case_ids": cases, "corrections": [], "findings": [finding("BLOCKING", [cases[1]])],
                 "candidate": {"document_id": candidate["document_id"], "revision": candidate["revision"], "document_sha256": document_sha256(candidate)}}
    selected = answer("tc-reviewer:canonical", {"schema_version": "5.0.0", "stage": "tc-reviewer", "artifacts": {"validation_report": sent_back}, "warnings": []},
                      "--invocation-id", "reviewer-subagent-1", "--fresh-context", "yes")
    assert selected["status"] == "REWORK_PENDING", selected
    step("prepare", "tc-generator:rework-1")
    step("submit", "tc-generator:rework-1", "--abort", "REWORK_UNUSABLE")  # the rework is given up: the set is the one without the case
    effective = dict(read_effective_canonical(run_root, run["attempt_id"]))
    document = effective["document"]
    answer("tc-to-autotest:r1", _automation_answer(document, effective), "--model-id", "model-automation")
    slot = step("prepare", "autotest-reviewer:r1", "--fresh-context", "yes", "--invocation-id", "automation-reviewer-subagent-1")["answer_slot"]
    record = dict(read_attempt_receipt(run_root, run["attempt_id"], "automation-review-boundary-r1", "ARTIFACT_PUBLISHED")["record"])
    verdict = review(document, _automation_answer(document, effective), record, "ПРИНЯТО", session_id=record["reviewer_session_id"])
    for key in ("automation_sha256", "reviewed_relations_sha256", "host_isolation_sha256"):
        del verdict["artifacts"]["autotest_review"][key]
    _put(Path(slot), verdict)
    step("submit", "autotest-reviewer:r1")
    return {"project": str(run["project"]), "run_root": str(run_root), "attempt_id": run["attempt_id"]}


def _printed(folder: Path) -> dict:
    """``_accepted``, the command printed and run as printed: what a person has before ``git pull``."""
    run = _accepted(folder)
    code, printed = _cli(ROOT, "tools.run_pipeline", "materialize", "--project", run["project"], "--run", Path(run["run_root"]).name, "--module", "python-pytest")
    assert code == 0 and printed["stage"] == "materialize", printed
    assert human_run(Path(run["project"]), printed).returncode == 0
    return run


def _taken(tmp_path: Path, builder) -> tuple[Path, Path, str]:
    run = snapshots.shared(tmp_path, builder)
    return Path(run["project"]), Path(run["run_root"]), run["attempt_id"]


def _change(project: Path, *paths: str) -> None:
    for path in paths:
        target = project / path
        target.write_bytes((target.read_bytes() if target.exists() else b"") + b"\n# one more line\n")


def _run(command, project: Path, run_root: Path, capsys: pytest.CaptureFixture[str], **extra) -> tuple[int, dict]:
    capsys.readouterr()
    code = command(flow_args(project, run_root, **extra))
    return code, json.loads(capsys.readouterr().out)


def _ingest(project: Path, run_root: Path, capsys, **extra) -> tuple[int, dict]:
    return _run(exec_commands.cmd_ingest, project, run_root, capsys, **extra)


def _materialize(project: Path, run_root: Path, capsys, **extra) -> tuple[int, dict]:
    return _run(exec_commands.cmd_materialize, project, run_root, capsys, **extra)


def _open(project: Path, run_root: Path) -> bool:
    from tools.run_journal import derive_state

    return derive_state(run_root)["attempts"][-1]["state"] != "TERMINAL"


@pytest.mark.parametrize("changed", [(DOCUMENT,), (DOCUMENT, SOURCE), (SOURCE,), (NEW,)], ids=["document", "document-and-code", "code", "new-file"])
def test_the_reports_of_a_moved_project_are_refused_with_its_files(tmp_path: Path, capsys, changed: tuple[str, ...]) -> None:
    project, run_root, _attempt = _taken(tmp_path, _printed)
    _change(project, *changed)
    code, refused = _ingest(project, run_root, capsys)
    assert (code, refused["reason"]) == (2, "INGEST_REQUEST_CHANGED"), refused
    assert all(path in refused["message"] for path in changed) and "test_generated" not in refused["message"] and "--new-run" in refused["message"], refused


def test_the_reports_are_taken_once_the_document_is_back(tmp_path: Path, capsys) -> None:
    project, run_root, _attempt = _taken(tmp_path, _printed)
    before = (project / DOCUMENT).read_bytes()
    _change(project, DOCUMENT)
    assert _ingest(project, run_root, capsys)[0] == 2
    (project / DOCUMENT).write_bytes(before)
    _code, taken = _ingest(project, run_root, capsys)  # the code is 1: the set of this run was accepted in part
    assert (taken["status"], taken.get("verdict")) == ("ok", "PASS"), taken


@pytest.mark.parametrize("changed", [DOCUMENT, SOURCE], ids=["document", "code"])
def test_the_statement_without_reports_waits_for_the_files_the_set_stands_on(tmp_path: Path, capsys, changed: str) -> None:
    project, run_root, _attempt = _taken(tmp_path, _printed)
    _change(project, changed)
    code, refused = _ingest(project, run_root, capsys, no_reports=True, reason="RESULT_UNAVAILABLE")
    assert (code, refused["reason"]) == (2, "INGEST_REQUEST_CHANGED") and changed in refused["message"], refused  # the set of this run is read live


def test_the_command_printed_over_a_moved_document_names_it_and_closes_nothing(tmp_path: Path, capsys) -> None:
    project, run_root, _attempt = _taken(tmp_path, _printed)
    _change(project, DOCUMENT)
    code, printed = _materialize(project, run_root, capsys)
    assert (code, printed.get("repeated")) == (0, True), printed
    note = printed.get("project_changed_note", "")
    assert DOCUMENT in note and "test_generated" not in note and "--new-run" in note, printed
    assert _open(project, run_root)


@pytest.mark.parametrize("builder", [_printed, _accepted], ids=["printed", "before-the-command"])
def test_the_status_of_a_moved_document_names_only_it(tmp_path: Path, builder) -> None:
    project, run_root, _attempt = _taken(tmp_path, builder)
    _change(project, DOCUMENT)
    code, status = _cli(ROOT, "tools.run_pipeline", "status", "--project", str(project), "--run", run_root.name)
    assert code == 0 and status["drift"]["changed"] == [DOCUMENT], status


def _status(project: Path, run_root: Path) -> dict:
    code, status = _cli(ROOT, "tools.run_pipeline", "status", "--project", str(project), "--run", run_root.name)
    assert code == 0, status
    return status


def test_status_still_checks_the_records_against_a_moved_document(tmp_path: Path) -> None:
    project, run_root, _attempt = _taken(tmp_path, _printed)
    _change(project, DOCUMENT)
    status = _status(project, run_root)
    assert (status["stop_reason"], status["drift"]["changed"]) == ("EVIDENCE_UNVERIFIED", [DOCUMENT]), status


def test_status_still_checks_the_openspec_sources_of_the_marking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    project = openspec_project(tmp_path, "")
    with monkeypatch.context() as then:
        scan = openspec_scan(project, then, [CHANGE])
    run_root = Path(scan["run_root"])
    _prepare(run_root, "context-marker:requirements", capsys)  # the code answers this step itself
    assert _status(project, run_root)["stop_reason"] is None
    _change(project, CHANGE + "/specs/owners/spec.md")
    assert _status(project, run_root)["stop_reason"] == "EVIDENCE_UNVERIFIED"


@pytest.mark.parametrize("command", [_ingest, _materialize], ids=["ingest", "materialize-first"])
def test_a_check_of_the_records_stops_what_the_baseline_does_not_see(tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch, command) -> None:
    project, run_root, _attempt = _taken(tmp_path, _printed if command is _ingest else _accepted)
    _change(project, DOCUMENT)
    for owner in (exec_commands, run_pipeline):  # as for a run begun without a file the baseline of this package holds: the comparison names nothing
        monkeypatch.setattr(owner, "_baseline_check", lambda *_args, **_options: {"status": "UNCHANGED", "changed": []})
    code, refused = command(project, run_root, capsys)
    assert code == 2 and refused.get("verdict") != "PASS" and _open(project, run_root), refused


def test_the_first_materialize_over_a_moved_document_names_it_and_closes_nothing(tmp_path: Path, capsys) -> None:
    project, run_root, _attempt = _taken(tmp_path, _accepted)
    _change(project, DOCUMENT)
    code, refused = _materialize(project, run_root, capsys)
    assert (code, refused["reason"]) == (2, "CONTEXT_DRIFTED"), refused
    assert DOCUMENT in refused["message"] and "--new-run" in refused["fix"], refused
    assert _open(project, run_root) and not (project / "tests" / "test_generated.py").exists()


def test_no_new_command_is_printed_over_a_moved_document(tmp_path: Path, capsys) -> None:
    project, run_root, _attempt = _taken(tmp_path, _printed)
    _change(project, DOCUMENT)
    code, refused = _materialize(project, run_root, capsys, again=True)
    assert (code, refused["reason"]) == (2, "CONTEXT_DRIFTED") and DOCUMENT in refused["message"] and _open(project, run_root), refused


def test_a_command_never_printed_is_said_to_be_not_printed(tmp_path: Path, capsys) -> None:
    project, run_root, _attempt = _taken(tmp_path, _accepted)
    _change(project, DOCUMENT)
    code, refused = _ingest(project, run_root, capsys)
    assert (code, refused["reason"]) == (2, "INGEST_WITHOUT_MATERIALIZE"), refused


@pytest.mark.parametrize("command", [_ingest, _materialize], ids=["ingest", "materialize"])
@pytest.mark.parametrize("damage", [lambda record: record.unlink(), lambda record: record.write_text("{}", encoding="utf-8")], ids=["erased", "rewritten"])
def test_a_record_of_the_command_that_does_not_read_is_not_said_to_be_missing(tmp_path: Path, capsys, command, damage) -> None:
    project, run_root, attempt_id = _taken(tmp_path, _printed)
    damage(receipt_target(run_root, attempt_id, "materialization-command"))
    code, refused = command(project, run_root, capsys)
    assert (code, refused["reason"]) == (2, "JOURNAL_CORRUPT"), refused
    assert "--new-run" in refused["fix"] and _open(project, run_root), refused


def test_a_closed_run_keeps_its_command_over_a_moved_document(tmp_path: Path, capsys) -> None:
    project, run_root, attempt_id = _taken(tmp_path, _printed)
    assert _ingest(project, run_root, capsys)[1].get("verdict") == "PASS"
    _change(project, DOCUMENT)
    assert "tests/test_generated.py::test_selected" in str(exec_commands.rerun_line(project, run_root, attempt_id))
    report = project / "test-results" / "pytest.xml"  # the reports of a later run: the same suite, another time
    report.write_text(report.read_text(encoding="utf-8").replace('time="', 'time="1', 1), encoding="utf-8")
    _code, again = _ingest(project, run_root, capsys)
    assert again.get("verdict") == "PASS" and "более позднего запуска" in again.get("closed_note", ""), again


def test_status_of_a_closed_run_still_checks_the_records(tmp_path: Path, capsys) -> None:
    project, run_root, _attempt = _taken(tmp_path, _printed)
    assert _ingest(project, run_root, capsys)[1].get("verdict") == "PASS"
    _change(project, DOCUMENT)
    status = run_pipeline.status_result(project, run_root.name)
    assert [row["code"] for row in status["evidence_errors"]] == ["EVIDENCE_UNVERIFIED"], status


def test_a_busy_journal_is_not_called_a_damaged_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def busy(_root: Path) -> dict:
        raise run_lock.JournalRefusal("CONCURRENT_WRITER", "another command writes")

    monkeypatch.setattr(run_journal, "derive_state", busy)
    with pytest.raises(run_lock.JournalRefusal):
        exec_commands._read_printed(tmp_path, "0" * 32)
