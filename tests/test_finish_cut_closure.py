"""A ``finish`` cut between a closure file and its event: the published closure decides the outcome, a file without its publication is no damage."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_cut_review import _crash_event
from tests.test_finish import _automation_chain, _cases_only_effective
from tools import pilot_state
from tools.run_pipeline import _status_result, main
from tools.run_report import build_report

ABANDON = "STAGE_RETRY_EXHAUSTED"


def _cli(capsys: pytest.CaptureFixture[str], tmp_path: Path, root: Path, *argv: str) -> tuple[int, dict]:
    capsys.readouterr()
    code = main(["finish", "--project", str(tmp_path), "--run", root.name, *argv])
    return code, json.loads(capsys.readouterr().out)


def _cut_abandon(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> Path:
    """An automation chain whose ``finish --abandon`` published the terminal file and was cut before ``ATTEMPT_TERMINAL``."""
    root, _attempt_id = _automation_chain(tmp_path, [None])
    with monkeypatch.context() as patch:
        _crash_event(patch, "ATTEMPT_TERMINAL", None)
        _cli(capsys, tmp_path, root, "--abandon", ABANDON)
    assert pilot_state.is_published(root, _attempt_id, "terminal")
    return root


@pytest.mark.slow
def test_a_plain_finish_closes_what_a_cut_abandon_published(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    root = _cut_abandon(tmp_path, capsys, monkeypatch)
    code, closed = _cli(capsys, tmp_path, root)
    assert code != 2 and closed["status"] == "ok" and closed["reason_code"] == ABANDON, closed


@pytest.mark.slow
def test_another_abandon_code_is_refused_by_the_published_one(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    root = _cut_abandon(tmp_path, capsys, monkeypatch)
    code, refused = _cli(capsys, tmp_path, root, "--abandon", "ASSEMBLY_INVALID")
    assert code == 2 and refused["reason"] == "ABANDON_NOT_NEEDED" and ABANDON in refused["message"], refused
    assert not any(row["event_type"] == "ATTEMPT_TERMINAL" for row in pilot_state.derive_state(root)["events"])


@pytest.mark.slow
def test_a_changed_published_terminal_file_is_not_closed_by_finish(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    root = _cut_abandon(tmp_path, capsys, monkeypatch)
    terminal = next(root.glob("closure/*/terminal.json"))
    terminal.write_bytes(terminal.read_bytes() + b" ")
    code, refused = _cli(capsys, tmp_path, root)
    assert code == 2 and refused["status"] == "error", refused
    assert not any(row["event_type"] == "ATTEMPT_TERMINAL" for row in pilot_state.derive_state(root)["events"])


def _cut_finish(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, kind: str) -> tuple[Path, str]:
    """A cases-only ``finish`` cut before the publication of the closure file of ``kind``."""
    root, attempt_id = _cases_only_effective(tmp_path)
    with monkeypatch.context() as patch:
        _crash_event(patch, "ARTIFACT_PUBLISHED", kind)
        _cli(capsys, tmp_path, root)
    assert not pilot_state.is_published(root, attempt_id, kind) and (root / "closure" / attempt_id / f"{kind}.json").is_file()
    return root, attempt_id


@pytest.mark.parametrize("kind", ["pre_finalization_trace", "terminal"])
def test_status_after_a_cut_finish_names_finish_not_a_new_run(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    root, _attempt_id = _cut_finish(tmp_path, capsys, monkeypatch, kind)
    status = _status_result(tmp_path, root.name)
    assert status["state"] == "closure" and status["next"]["verb"] == "finish" and not status.get("evidence_errors"), status
    code, closed = _cli(capsys, tmp_path, root)  # and the repeat closes it
    assert closed["status"] == "ok" and closed["completion"] == "COMPLETE", closed


def test_a_published_closure_file_that_was_changed_is_still_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    root, attempt_id = _cut_finish(tmp_path, capsys, monkeypatch, "terminal")
    trace = root / "closure" / attempt_id / "pre_finalization_trace.json"
    assert pilot_state.is_published(root, attempt_id, "pre_finalization_trace")
    trace.write_bytes(trace.read_bytes() + b" ")
    assert _status_result(tmp_path, root.name)["next"]["verb"] == "scan"


def test_another_terminal_file_where_the_cut_left_one_is_refused_by_finish(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    root, attempt_id = _cut_finish(tmp_path, capsys, monkeypatch, "terminal")
    terminal = root / "closure" / attempt_id / "terminal.json"
    terminal.write_bytes(terminal.read_bytes() + b" ")
    code, refused = _cli(capsys, tmp_path, root)
    assert code == 2 and refused["reason"] == "RECEIPT_FILE_UNBOUND", refused


def test_a_lost_receipt_of_a_closed_run_is_named_by_status_and_the_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt_id = _cases_only_effective(tmp_path)
    _cli(capsys, tmp_path, root)
    pilot_state.receipt_target(root, attempt_id, "effective-canonical").unlink()
    assert any(line.startswith("RECEIPTS_UNREADABLE") for line in _status_result(tmp_path, root.name)["warnings"])
    assert any("RECEIPTS_UNREADABLE" in str(warning) for warning in build_report(tmp_path, root.name)[0]["warnings"])


@pytest.mark.slow
def test_status_after_a_cut_materialize_names_materialize_not_a_new_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers_mode_b import prepared_project
    from tests.p4_flow import flow_args
    from tools import exec_commands

    project, root, attempt_id = prepared_project(tmp_path)
    with monkeypatch.context() as patch:
        _crash_event(patch, "ARTIFACT_PUBLISHED", "execution-inputs")
        exec_commands.cmd_materialize(flow_args(project, root))  # the cut ends the command, with an answer or a raise
    assert pilot_state.receipt_target(root, attempt_id, "execution-inputs").is_file() and not pilot_state.is_published(root, attempt_id, "execution-inputs")
    status = _status_result(project, root.name)
    assert status["next"]["verb"] == "materialize" and not status.get("evidence_errors"), status
