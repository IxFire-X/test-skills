"""A file of the run that lies without its publication is never taken as the fact of a step: the command that needs the fact computes it
again, a file of other bytes is RECEIPT_FILE_UNBOUND, a reader writes nothing."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Callable

import pytest

from tests.helpers_forge import resealed, write_sealed
from tests.journal_helpers import assert_refused_once, files_minus_journal, journal_minus_refusals
from tests.helpers_mode_b import cases_only_effective, prepared_project
from tests.p4_flow import flow_args, ingest, junit, materialize, word, write_report
from tests.snapshots import restored
from tools import exec_commands, finalize_attempt, pilot_state
from tools.execution_journal import publish_resume_validation
from tools.fixes import fix_for
from tools.run_pipeline import main

REPORT = "test-results/pytest.xml"
TEST_FILE = "tests/test_generated.py"


def _files(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file() and "lock" not in path.name}


def _restore(root: Path, saved: dict[str, bytes]) -> None:
    for name in set(_files(root)) - set(saved):
        (root / name).unlink()
    for name, data in saved.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)


def _finish(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict]:
    capsys.readouterr()
    code = main(["finish", "--project", str(root.parent.parent), "--run", root.name])
    return code, json.loads(capsys.readouterr().out)


def _cut_at(monkeypatch: pytest.MonkeyPatch, wanted: str, act: Callable[[], object]) -> None:
    """Run ``act`` and stop it between the file of the kind ``wanted`` and its event."""
    real = pilot_state._bind_events

    def bind(root, attempt_id, digest, *, kind: str):
        if kind == wanted:
            raise KeyboardInterrupt("cut between the file and its event")
        return real(root, attempt_id, digest, kind=kind)

    monkeypatch.setattr(pilot_state, "_bind_events", bind)  # the facade patches every module of the journal that binds it
    monkeypatch.setattr(finalize_attempt, "_bind_events", bind)  # the publication of the closure files, above the journal
    with pytest.raises(KeyboardInterrupt):
        act()
    monkeypatch.undo()


def _prepared(tmp_path: Path) -> tuple[Path, Path, str]:
    """``prepared_project``, built once per test process and restored for each test (C4)."""
    return restored(tmp_path, "unbound-prepared", prepared_project)[1]


def _ran(tmp_path: Path, capsys: pytest.CaptureFixture[str], *, failed: bool = False) -> tuple[Path, Path, str]:
    """A prepared project whose tests were materialized and whose report lies where the printed command writes it."""
    def build(folder: Path) -> tuple[Path, Path, str]:
        project, run_root, attempt_id = prepared_project(folder)
        report = junit([("tests.test_generated", "test_selected")], suite=word(materialize(project, run_root, capsys)))
        if failed:
            report = report.replace('failures="0"', 'failures="1"').replace(
                'time="0.01"/>', 'time="0.01"><failure message="assert 1 == 2">assert 1 == 2</failure></testcase>')
        write_report(project / REPORT, report)
        return project, run_root, attempt_id

    return restored(tmp_path, f"unbound-ran-{failed}", build)[1]


def _cleanup_of_a_failed_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    """A failed run before ``ingest``, and the two cleanup receipts an honest ``ingest`` of it writes."""
    project, run_root, attempt_id = _ran(tmp_path, capsys, failed=True)
    written, saved, at = (project / TEST_FILE).read_bytes(), _files(run_root), (project / TEST_FILE).stat().st_mtime_ns
    ingest(project, run_root, capsys)
    honest = {kind: pilot_state.receipt_target(run_root, attempt_id, kind).read_bytes() for kind in ("disposition-plan", "disposition-receipt")}
    _restore(run_root, saved)
    (project / TEST_FILE).write_bytes(written)
    os.utime(project / TEST_FILE, ns=(at, at))  # as it lay when the tests ran: a file written after the report refuses the report
    return project, run_root, attempt_id, written, honest


def test_planted_cleanup_receipts_do_not_stand_for_the_cleanup(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, attempt_id, written, honest = _cleanup_of_a_failed_run(tmp_path, capsys)
    for kind, data in honest.items():
        pilot_state.receipt_target(run_root, attempt_id, kind).write_bytes(data)
    _readers_leave_the_run(run_root, capsys)
    _code, out = ingest(project, run_root, capsys)
    assert out["status"] == "ok", out
    assert (project / TEST_FILE).read_bytes() != written  # the quarantine is done, not read from the planted receipt
    final = pilot_state.read_attempt_receipt(run_root, attempt_id, "disposition-receipt", "ARTIFACT_PUBLISHED")["record"]
    assert [row["disposition"] for row in final["payload"]["files"]] == ["QUARANTINED"]


def test_a_planted_cleanup_plan_of_other_bytes_is_refused_before_any_effect(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, attempt_id, written, honest = _cleanup_of_a_failed_run(tmp_path, capsys)
    record = json.loads(honest["disposition-plan"])
    payload = record["payload"]
    payload["files"][0]["pre_effect_state"] = "DRIFT"  # "the file changed, leave it": sealed again, as a forger would
    write_sealed(pilot_state.receipt_target(run_root, attempt_id, "disposition-plan"), record, payload=resealed(payload))
    _code, out = ingest(project, run_root, capsys)
    assert out["reason"] == "RECEIPT_FILE_UNBOUND", out
    assert (project / TEST_FILE).read_bytes() == written


def _cut_before_the_close(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch):
    """A healthy run whose ``ingest`` stopped after the result receipt."""
    project, run_root, attempt_id = _ran(tmp_path, capsys)

    def stop(*_args, **_kwargs):
        raise KeyboardInterrupt("cut after the result receipt")

    monkeypatch.setattr(exec_commands, "_finish_ingest", stop)
    with pytest.raises(KeyboardInterrupt):
        ingest(project, run_root, capsys)
    monkeypatch.undo()
    return project, run_root, attempt_id


def _move_source(project: Path) -> None:
    source = next(iter(sorted((project / "src").rglob("*.py"))))
    source.write_bytes(source.read_bytes() + b"\n# moved after the run\n")


def _plant_drift(run_root: Path, attempt_id: str) -> None:
    saved = _files(run_root)
    publish_resume_validation(run_root, attempt_id, "BASELINE_DRIFT")
    target = pilot_state.receipt_target(run_root, attempt_id, "resume-validation")
    planted = target.read_bytes()
    _restore(run_root, saved)
    target.write_bytes(planted)


def test_finish_over_an_unbound_drift_file_sends_to_ingest(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project, run_root, attempt_id = _cut_before_the_close(tmp_path, capsys, monkeypatch)
    _plant_drift(run_root, attempt_id)
    _readers_leave_the_run(run_root, capsys)
    before, files = journal_minus_refusals(run_root), files_minus_journal(run_root)
    code, out = _finish(run_root, capsys)
    assert code == 2 and out["reason"] == "RECEIPT_FILE_UNBOUND", out
    assert out["message"] == f"RECEIPT_FILE_UNBOUND: файл receipts/{attempt_id}.resume-validation.json лежит без события журнала; ничего не записано"
    assert out["fix"] == "повтори ingest — он проверит файлы проекта заново"
    assert (journal_minus_refusals(run_root), files_minus_journal(run_root)) == (before, files)  # nothing but the refusal itself
    assert_refused_once(run_root, before, "RECEIPT_FILE_UNBOUND", "finish")


def test_ingest_checks_the_project_itself_and_closes_a_healthy_run(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project, run_root, attempt_id = _cut_before_the_close(tmp_path, capsys, monkeypatch)
    _plant_drift(run_root, attempt_id)
    _code, out = ingest(project, run_root, capsys)
    assert out["status"] == "ok" and out["accepted"] is True, out
    assert pilot_state.read_resume_validation_if_present(run_root, attempt_id) is None


def test_a_drift_found_after_a_cut_pre_trace_closes_as_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project, run_root, attempt_id = _ran(tmp_path, capsys)
    _cut_at(monkeypatch, "pre_finalization_trace", lambda: ingest(project, run_root, capsys))
    _move_source(project)
    capsys.readouterr()
    _code, out = ingest(project, run_root, capsys)
    result = pilot_state.read_terminal_result(run_root, attempt_id)
    assert result["reason_code"] == "BASELINE_DRIFT" and result["finalization_valid"] is True, (out, result)


@pytest.mark.parametrize("moved", [False, True], ids=["as-run", "drifted"])
def test_a_planted_pre_trace_is_refused_with_the_way_out_of_the_file(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                                     monkeypatch: pytest.MonkeyPatch, moved: bool) -> None:
    project, run_root, attempt_id = _ran(tmp_path, capsys)
    _cut_at(monkeypatch, "pre_finalization_trace", lambda: ingest(project, run_root, capsys))
    planted = run_root / "closure" / attempt_id / "pre_finalization_trace.json"
    planted.write_bytes(planted.read_bytes() + b" ")
    if moved:
        _move_source(project)
    capsys.readouterr()
    before = journal_minus_refusals(run_root)
    code, out = ingest(project, run_root, capsys)
    assert (code, out["reason"], out["fix"]) == (2, "RECEIPT_FILE_UNBOUND", fix_for("RECEIPT_FILE_UNBOUND")), out
    assert journal_minus_refusals(run_root) == before


def test_a_planted_terminal_file_is_not_the_close_of_the_run(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    run_root, attempt_id = cases_only_effective(tmp_path)
    terminal = run_root / "closure" / attempt_id / "terminal.json"
    saved = _files(run_root)
    real = finalize_attempt.finalization_verifier_inputs
    monkeypatch.setattr(finalize_attempt, "finalization_verifier_inputs", lambda *args: {**real(*args), "required_artifacts": {}})
    _finish(run_root, capsys)  # what a forger can build: a terminal file whose finalization is invalid
    monkeypatch.undo()
    planted = terminal.read_bytes()
    _restore(run_root, saved)
    terminal.write_bytes(planted)
    code, out = _finish(run_root, capsys)
    assert code == 2 and out["reason"] == "RECEIPT_FILE_UNBOUND", out
    terminal.unlink()
    _code, out = _finish(run_root, capsys)
    assert out["status"] == "ok" and pilot_state.read_terminal_result(run_root, attempt_id)["finalization_valid"] is True, out


@pytest.mark.parametrize("kind", ["execution-inputs", "resume-validation", "terminal"])
def test_a_reader_of_a_cut_file_writes_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    if kind == "terminal":
        run_root, attempt_id = cases_only_effective(tmp_path)
        _cut_at(monkeypatch, kind, lambda: _finish(run_root, capsys))
        read = lambda: pilot_state.read_closure_artifact_if_present(run_root, attempt_id, kind)
    elif kind == "resume-validation":
        _project, run_root, attempt_id = _cut_before_the_close(tmp_path, capsys, monkeypatch)
        _cut_at(monkeypatch, kind, lambda: publish_resume_validation(run_root, attempt_id, "BASELINE_DRIFT"))
        read = lambda: pilot_state.read_resume_validation_if_present(run_root, attempt_id)
    else:
        project, run_root, attempt_id = _prepared(tmp_path)
        _cut_at(monkeypatch, kind, lambda: exec_commands.cmd_materialize(flow_args(project, run_root)))

        def read():
            with pytest.raises(ValueError):
                pilot_state.read_execution_inputs(run_root, attempt_id)

    before = _files(run_root)
    assert read() is None
    assert _files(run_root) == before


# ---- the matrix of cuts: between a file and its event, at every receipt and closure file of mode B after the review ------------------

REPORTS_OF_REPORT = frozenset({"report.md", "report.json", "questions-for-analyst.md"})  # what ``report`` writes: its own pages (and the page of the acceptance beside the cases, ``.priemka.html``)


def _readers_leave_the_run(run_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """``status`` and ``report`` change not a byte of the run (``report`` writes its own pages)."""
    before = _files(run_root)
    for command in ("status", "report"):
        main([command, "--project", str(run_root.parent.parent), "--run", run_root.name])
    capsys.readouterr()
    assert {name: data for name, data in _files(run_root).items() if name not in REPORTS_OF_REPORT and not name.endswith(".priemka.html")} == before


def test_an_unbound_inputs_file_does_not_abandon_a_preparation(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project, run_root, attempt_id = _prepared(tmp_path)
    _cut_at(monkeypatch, "execution-inputs", lambda: exec_commands.cmd_materialize(flow_args(project, run_root)))
    capsys.readouterr()
    code = main(["finish", "--project", str(project), "--run", run_root.name, "--abandon", "AUTOMATION_NOT_MATERIALIZABLE"])
    out = json.loads(capsys.readouterr().out)
    assert code == 2 and out["reason"] == "FINISH_FACT_UNDETERMINED" and "materialize" in out["fix"], out
    assert not pilot_state.is_published(run_root, attempt_id, "execution-inputs")


@pytest.mark.parametrize("kind", ["execution-inputs", "materialization-ownership", "generated-delta", "materialization-command"])
def test_materialize_repeats_after_a_cut(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    project, run_root, _attempt_id = _prepared(tmp_path)
    _cut_at(monkeypatch, kind, lambda: exec_commands.cmd_materialize(flow_args(project, run_root)))
    _readers_leave_the_run(run_root, capsys)
    code = exec_commands.cmd_materialize(flow_args(project, run_root))
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["status"] == "ok", out


@pytest.mark.parametrize("kind", ["disposition-plan", "disposition-receipt", "pre_finalization_trace", "terminal"])
@pytest.mark.parametrize("failed", [False, True], ids=["pass", "fail"])
def test_ingest_repeats_after_a_cut(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, kind: str, failed: bool) -> None:
    project, run_root, attempt_id = _ran(tmp_path, capsys, failed=failed)
    _cut_at(monkeypatch, kind, lambda: ingest(project, run_root, capsys))
    _readers_leave_the_run(run_root, capsys)
    _code, out = ingest(project, run_root, capsys)
    result = pilot_state.read_terminal_result(run_root, attempt_id)
    assert out["status"] == "ok" and result["verification"] == ("FAIL" if failed else "PASS") and result["finalization_valid"] is True, (out, result)


# ---- a cut close, then a drift: the plan of the dispositions was computed without it -------------------------------------------------


@pytest.mark.parametrize("failed", [False, True], ids=["pass", "fail"])
def test_a_drift_after_a_cut_cleanup_plan_closes_as_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, failed: bool) -> None:
    project, run_root, attempt_id = _ran(tmp_path, capsys, failed=failed)
    _cut_at(monkeypatch, "disposition-plan", lambda: ingest(project, run_root, capsys))
    _move_source(project)
    capsys.readouterr()
    _code, out = ingest(project, run_root, capsys)
    assert out["status"] == "ok" and out["accepted"] is False, out
    result = pilot_state.read_terminal_result(run_root, attempt_id)
    assert result["reason_code"] == "BASELINE_DRIFT" and result["finalization_valid"] is True, result


def test_a_planted_plan_of_other_bytes_with_a_drift_is_refused_before_the_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                                                monkeypatch: pytest.MonkeyPatch) -> None:
    project, run_root, attempt_id = _ran(tmp_path, capsys)
    _cut_at(monkeypatch, "disposition-plan", lambda: ingest(project, run_root, capsys))
    plan = pilot_state.receipt_target(run_root, attempt_id, "disposition-plan")
    record = json.loads(plan.read_bytes())
    record["payload"]["files"][0]["pre_effect_state"] = "DRIFT"  # "the file changed, leave it": sealed again, as a forger would
    write_sealed(plan, record, payload=resealed(record["payload"]))
    written = (project / TEST_FILE).read_bytes()
    _move_source(project)
    capsys.readouterr()
    _code, out = ingest(project, run_root, capsys)
    assert out["reason"] == "RECEIPT_FILE_UNBOUND", out
    assert (project / TEST_FILE).read_bytes() == written and not pilot_state.receipt_target(run_root, attempt_id, "resume-validation").exists()


def test_a_planted_plan_of_the_same_bytes_with_a_drift_keeps_the_files_and_is_not_accepted(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    project, run_root, attempt_id = _cut_before_the_close(tmp_path, capsys, monkeypatch)
    saved, written = _files(run_root), (project / TEST_FILE).read_bytes()
    ingest(project, run_root, capsys)
    plan = pilot_state.receipt_target(run_root, attempt_id, "disposition-plan")
    honest = plan.read_bytes()  # what an honest close without a drift writes
    _restore(run_root, saved)
    plan.write_bytes(honest)
    _move_source(project)
    capsys.readouterr()
    _code, out = ingest(project, run_root, capsys)
    assert out["accepted"] is False and pilot_state.read_terminal_result(run_root, attempt_id)["reason_code"] == "BASELINE_DRIFT", out
    final = pilot_state.read_attempt_receipt(run_root, attempt_id, "disposition-receipt", "ARTIFACT_PUBLISHED")["record"]
    assert [row["disposition"] for row in final["payload"]["files"]] == ["RETAINED"] and (project / TEST_FILE).read_bytes() == written


def test_a_drift_after_published_dispositions_without_a_pre_trace_closes_as_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    project, run_root, attempt_id = _ran(tmp_path, capsys)
    _cut_at(monkeypatch, "pre_finalization_trace", lambda: ingest(project, run_root, capsys))
    (run_root / "closure" / attempt_id / "pre_finalization_trace.json").unlink()
    _move_source(project)
    capsys.readouterr()
    _code, out = ingest(project, run_root, capsys)
    result = pilot_state.read_terminal_result(run_root, attempt_id)
    assert result["reason_code"] == "BASELINE_DRIFT" and result["finalization_valid"] is True, (out, result)


def test_a_drift_in_a_generated_test_after_a_cut_plan_is_still_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project, run_root, attempt_id = _ran(tmp_path, capsys)
    _cut_at(monkeypatch, "disposition-plan", lambda: ingest(project, run_root, capsys))
    edited = (project / TEST_FILE).read_bytes() + b"\n# edited after the run\n"
    (project / TEST_FILE).write_bytes(edited)
    _move_source(project)  # the edit of a generated test alone is no drift of the baseline
    capsys.readouterr()
    _code, out = ingest(project, run_root, capsys)
    assert out["reason"] == "RECEIPT_FILE_UNBOUND", out
    assert (project / TEST_FILE).read_bytes() == edited and not pilot_state.receipt_target(run_root, attempt_id, "resume-validation").exists()
