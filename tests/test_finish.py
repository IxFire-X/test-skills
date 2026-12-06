"""FaT-4a, P4b: the commands without the six carrier paths (they come from the attempt), and one closing command — run_pipeline finish."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import test_durable_execution_trace as trace
from tests.helpers import MODULE_PYTHON
from tests.test_project_native_pytest import _module_python
from tests.helpers_mode_b import finish_project as _project, finish_run as _finish, cases_only_effective as _cases_only_effective
from tests.helpers_mode_b import blocked_document as _blocked_document, automation_chain as _automation_chain
from tools import pilot_state
from tools.exec_commands import cmd_exec
from tools.finalize_attempt import finalize_attempt
from tools.orchestrate_test_case_revision import validate_reviewer_session
from tools.pilot_state import derive_state, read_attempt_receipt, read_terminal_result
from tools.run_pipeline import HostStop, build_parser, cmd_finish

CARRIERS = ("canonical_document", "automation_artifact", "autotest_review", "authorization_receipt", "host_isolation_receipt", "generated_delta_receipt")


def _args(project: Path, run_root: Path, **paths: str) -> SimpleNamespace:
    return SimpleNamespace(project=str(project), run=run_root.name, module="python-pytest", language=None, target=None, executor="local",
                           **{name: paths.get(name) for name in CARRIERS})


def test_materialize_and_ingest_take_the_carriers_from_the_attempt(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.p4_flow import run_the_build

    project, run_root, attempt_id, _values = _project(tmp_path)
    code, output = run_the_build(project, run_root, capsys)
    assert code == 0 and output["verdict"] == "PASS" and output["finalization"] == "complete", output
    assert read_terminal_result(run_root, attempt_id)["accepted"] is True


def _report_command(project: Path, run_root: Path) -> str:
    from tools.run_scan import next_command

    return str(next_command(project, run_root, {"verb": "report"}))


def test_finish_of_a_closed_attempt_names_the_report_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, _attempt_id = _cases_only_effective(tmp_path)
    _code, output = _finish(tmp_path, root, capsys)
    assert output["next_command"] == _report_command(tmp_path, root), output


def test_finish_of_a_closed_attempt_answers_without_the_command_when_it_cannot_be_printed(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import run_pipeline
    from tools.run_scan import HostStop

    def refused(*_args: object) -> str:
        raise HostStop("COMMAND_NOT_PRINTABLE", "the path of the project cannot be printed as a command")

    monkeypatch.setattr(run_pipeline, "next_command", refused)
    root, _attempt_id = _cases_only_effective(tmp_path)
    _code, output = _finish(tmp_path, root, capsys)
    assert output["status"] == "ok" and "next_command" not in output, output


def test_ingest_names_the_report_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.p4_flow import run_the_build

    project, run_root, _attempt_id, _values = _project(tmp_path)
    _code, output = run_the_build(project, run_root, capsys)
    assert output["next_command"] == _report_command(project, run_root), output


def test_the_commands_take_no_carrier_path_so_there_is_nothing_to_forge(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Formerly an explicit carrier of ``exec`` was checked against the attempt (and a forged one refused); materialize and ingest have no such
    argument: the six carriers come from the journal only, and the old flags of ``exec`` are read by nothing (it answers EXEC_REPLACED)."""
    project, run_root, _attempt_id, values = _project(tmp_path)
    forged = dict(values["automation_artifact"])
    forged["schema_version"] = "9.9.9"
    path = tmp_path / "automation.json"
    path.write_text(json.dumps(forged, ensure_ascii=False), encoding="utf-8")
    parser = build_parser()
    for command in ("materialize", "ingest"):
        with pytest.raises(SystemExit):
            parser.parse_args([command, "--project", str(project), "--run", run_root.name, "--automation-artifact", str(path)])
        capsys.readouterr()
    before = derive_state(run_root)
    code = cmd_exec(_args(project, run_root, automation_artifact=str(path)))
    output = json.loads(capsys.readouterr().out)
    assert code == 2 and output["reason"] == "EXEC_REPLACED", output
    assert derive_state(run_root) == before


# --------------------------------------------------------------------------------------
# finish
# --------------------------------------------------------------------------------------

AXES = ("completion", "verification", "coverage", "accepted", "reason_code")


def _axes(result: dict) -> dict:
    return {key: result.get(key) for key in AXES}


@pytest.mark.parametrize("verdict", ["PASS", "NOT_RUNNABLE", "UNKNOWN"])
def test_finish_closes_an_executed_attempt_like_the_manual_sequence(tmp_path: Path, capsys: pytest.CaptureFixture[str], verdict: str) -> None:
    from tests.spine_helpers import finalize_phase_one_spine

    outcomes = []
    for name in ("manual", "finish"):
        (tmp_path / name).mkdir()
        root, attempt_id, report, request, durable = trace._execution_facts(tmp_path / name)
        if verdict == "PASS":
            trace._publish_execution(root, attempt_id, report, request=request)
            facts = trace._facts(root, attempt_id, verification="PASS", retained=1, exact_target_pass=True)
        elif verdict == "NOT_RUNNABLE":
            trace._publish_execution(root, attempt_id, trace._prestart_report(root, durable))
            facts = trace._facts(root, attempt_id, verification="NOT_RUNNABLE")
        else:
            trace._publish_execution(root, attempt_id, trace._unknown_report(root, attempt_id, durable, request), request=request)
            facts = trace._facts(root, attempt_id, verification="UNKNOWN", completion="PARTIAL", reason_code="EXECUTION_UNKNOWN",
                                 prior_stage_cause="EXECUTION_UNKNOWN")
        if name == "manual":
            result = finalize_phase_one_spine(root, trace._branch(root, attempt_id, durable), durable["delta"], verification=verdict, facts=facts)["result"]
        else:
            code, output = _finish(tmp_path / name / "project", root, capsys)
            assert output["branch"] == "execution" and output["verification"] == verdict, output
            result = {key: output[key] for key in AXES}
        dispositions = read_attempt_receipt(root, attempt_id, "disposition-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"]
        outcomes.append((_axes(result), [row["disposition"] for row in dispositions["files"]]))
    assert outcomes[0] == outcomes[1]


def test_finish_closes_an_accepted_cases_only_attempt_like_the_manual_sequence(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_exit_policy import _facts

    root, attempt_id = _cases_only_effective(tmp_path / "manual")
    effective = pilot_state.read_effective_canonical(root, attempt_id)
    run_id = pilot_state.read_run(root)["manifest"]["run_id"]
    manual = finalize_attempt(
        {"run_id": run_id, "attempt_id": attempt_id, "policy_profile": "cases-only-v1", "canonical_document": effective["document"],
         "stage_causes": ["CANONICAL_COMPLETE"], "evidence": {}},
        None, project=tmp_path / "manual", verification="NOT_APPLICABLE",
        facts=_facts(run_id=run_id, attempt_id=attempt_id, coverage="FULL") | {"policy_profile": "cases-only-v1"}, run_root=root,
    )["result"]
    root, attempt_id = _cases_only_effective(tmp_path / "finish")
    code, output = _finish(tmp_path / "finish", root, capsys)
    assert output["branch"] == "no-execution" and _axes(output) == _axes(manual), output
    assert output["accepted"] is False and output["verification"] == "NOT_APPLICABLE"
    again_code, again = _finish(tmp_path / "finish", root, capsys)
    assert again["idempotent"] is True and _axes(again) == _axes(output) and again_code == code


def test_finish_names_a_file_of_the_project_changed_after_the_scan_and_closes_as_before(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Before ``submit`` named the drift in its answer, ``status`` between the last ``submit`` and ``finish`` did; ``finish`` closed the run either way."""
    root, _attempt_id = _cases_only_effective(tmp_path)
    (tmp_path / "late.txt").write_text("late\n", encoding="utf-8")
    code, output = _finish(tmp_path, root, capsys)
    assert output["status"] == "ok" and output["completion"] == "COMPLETE" and code == 1, output  # as on c0a608df: closed
    assert output["drift"]["changed"] == ["late.txt"], output


def test_finish_does_not_promise_that_a_closed_run_goes_on(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, _attempt_id = _cases_only_effective(tmp_path)
    (tmp_path / "late.txt").write_text("late\n", encoding="utf-8")
    _code, output = _finish(tmp_path, root, capsys)
    fix = output["drift"]["fix"]
    assert "продолжится" not in fix and "прогон закрыт" in fix and "новый прогон" in fix, fix


def test_a_refused_finish_does_not_compare_the_project(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import run_pipeline

    calls: list[int] = []
    real = run_pipeline._status_drift
    monkeypatch.setattr(run_pipeline, "_status_drift", lambda *args: calls.append(1) or real(*args))
    root, _attempt_id = _cases_only_effective(tmp_path)
    with pytest.raises(HostStop) as refused:
        cmd_finish(SimpleNamespace(project=str(tmp_path), run=root.name, abandon="LEFT_BEFORE_REVIEW"))
    assert refused.value.code == "ABANDON_NOT_NEEDED" and calls == []


def test_finish_of_an_unchanged_project_names_no_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, _attempt_id = _cases_only_effective(tmp_path)
    _code, output = _finish(tmp_path, root, capsys)
    assert "drift" not in output and "drift_check_error" not in output, output


def test_finish_closes_a_rework_branch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_reviewer_protocol import _bind_session, _completed, _session, _started, _verdict

    session, binding, review = _session(_started(), _verdict(), _completed(), review_verdict="ТРЕБУЕТ ДОРАБОТКИ")
    run_root, attempt_id = _bind_session(tmp_path, session, binding, "cases-only-v1")
    validate_reviewer_session(session, binding, review, run_root=run_root, attempt_id=attempt_id)
    code, output = _finish(tmp_path, run_root, capsys)
    assert output["reason_code"] == "REWORK" and output["accepted"] is False and output["completion"] == "PARTIAL", output


def test_finish_on_a_lowered_run_closes_cases_only_and_names_both_profiles(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt_id = _cases_only_effective(tmp_path, lowered=True)
    code, output = _finish(tmp_path, root, capsys)
    assert output["policy_profile"] == "cases-only-v1" and output["requested_policy_profile"] == "local-pilot-v1"
    assert output["execution_skipped"]["reason"] and output["verification"] == "NOT_APPLICABLE"


def test_finish_before_the_review_names_what_is_missing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_reviewer_protocol import _new_run

    run_root, _attempt_id = _new_run(tmp_path)
    capsys.readouterr()
    # FaT-AB tier C: the refusal is printed with its next run (a HostStop could not carry next_run)
    assert cmd_finish(SimpleNamespace(project=str(tmp_path), run=run_root.name)) == 2
    printed = json.loads(capsys.readouterr().out)
    assert printed["reason"] == "FINISH_FACT_UNDETERMINED" and "--new-run" in printed["next_run"]["command"], printed


def test_finish_closes_a_reviewer_abort_branch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_reviewer_protocol import _bind_session, _package, _session, _started

    aborted = {"ordinal": 2, "event_type": "REVIEW_SESSION_ABORTED", "reason_code": "REVIEW_CONTEXT_LIMIT"}
    session, binding, _review = _session(_started(), aborted, status="ABORTED", package=_package(1000))  # FaT-10d: over the budget open-session refuses
    run_root, attempt_id = _bind_session(tmp_path, session, binding, "cases-only-v1")
    validate_reviewer_session(session, binding, run_root=run_root, attempt_id=attempt_id)
    code, output = _finish(tmp_path, run_root, capsys)
    assert output["reason_code"] == "REVIEW_CONTEXT_LIMIT" and output["completion"] == "PARTIAL" and output["accepted"] is False, output


# --------------------------------------------------------------------------------------
# local-pilot: automation ended in a refusal
# --------------------------------------------------------------------------------------


def _manual_refusal(run_root: Path, attempt_id: str, cause: str, *, blockers: int = 0) -> dict:
    from tools import pilot_state
    from tools.finalize_attempt import finalize_attempt

    reviewer = pilot_state.terminal_reviewer_evidence(run_root, attempt_id)
    effective = pilot_state.read_effective_canonical(run_root, attempt_id)
    run_id = pilot_state.read_run(run_root)["manifest"]["run_id"]
    facts = {
        "run_id": run_id, "attempt_id": attempt_id, "attempt_state": "TERMINAL", "policy_profile": "local-pilot-v1",
        "canonical_schema_valid": True, "canonical_semantics_valid": True, "canonical_provenance_valid": True,
        "reviewer_session_complete": reviewer["session_complete"], "authoritative_verdict": reviewer["authoritative_verdict"],
        "authoritative_verdict_count": reviewer["authoritative_verdict_count"],
        "reviewer_pre_verdict_abort": reviewer["pre_verdict_abort"], "reviewer_isolation_state": reviewer["isolation"],
        "trace_valid": True, "finalization_completed": True, "finalization_read_back": True, "finalization_valid": True,
        "materialization_applicability": "NOT_APPLICABLE", "execution_applicability": "NOT_APPLICABLE",
        "automation_accepted": False, "generated_required_count": 0, "generated_materialized_count": 0,
        "generated_retained_count": 0, "exact_target_pass": False, "operational_reliable": True,
        "completion": "PARTIAL", "verification": "NOT_APPLICABLE", "coverage": "FULL", "reason_code": cause,
        "blocker_count": blockers, "mixed_manual_traceable": False, "prior_stage_cause": cause,
    }
    branch = {"run_id": run_id, "attempt_id": attempt_id, "policy_profile": "local-pilot-v1",
              "canonical_document": dict(effective["document"]), "stage_causes": [cause], "evidence": {}}
    return dict(finalize_attempt(branch, None, project=run_root, verification="NOT_APPLICABLE", facts=facts, run_root=run_root)["result"])


@pytest.mark.parametrize(("verdicts", "blocked", "canonical_blocker", "cause"), [
    (["AUTO_FIX_APPLIED", "ТРЕБУЕТ ДОРАБОТКИ"], False, False, "AUTOMATION_REJECTED"),
    ([None], True, True, "AUTOMATION_BLOCKED"),
    (["ПРИНЯТО"], True, False, "AUTOMATION_BLOCKED"),
])
def test_finish_closes_a_refused_automation_like_the_manual_sequence(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], verdicts: list, blocked: bool, canonical_blocker: bool, cause: str,
) -> None:
    document = _blocked_document if canonical_blocker else (lambda: None)
    root, attempt_id = _automation_chain(tmp_path / "manual", verdicts, blocked=blocked, document=document())
    manual = _manual_refusal(root, attempt_id, cause, blockers=int(canonical_blocker))
    root, attempt_id = _automation_chain(tmp_path / "finish", verdicts, blocked=blocked, document=document())
    code, output = _finish(tmp_path / "finish", root, capsys)
    assert output["branch"] == "no-execution" and output["reason_code"] == cause and _axes(output) == _axes(manual), output
    assert output["accepted"] is False and code != 0


@pytest.mark.parametrize(("verdicts", "blocked", "revision"), [
    (["AUTO_FIX_APPLIED"], False, "r2"),
    ([None], True, "r1"),
    (["AUTO_FIX_APPLIED"], True, "r2"),
])
def test_finish_with_a_correction_still_possible_names_the_next_revision(
    tmp_path: Path, verdicts: list, blocked: bool, revision: str,
) -> None:
    root, _attempt_id = _automation_chain(tmp_path, verdicts, blocked=blocked)
    with pytest.raises(HostStop) as stop:
        cmd_finish(SimpleNamespace(project=str(tmp_path), run=root.name))
    assert stop.value.code == "FINISH_FACT_UNDETERMINED" and revision in str(stop.value)


def test_a_second_finish_in_a_cases_only_delivery_does_not_open_a_schema_the_delivery_lacks(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_pack_profile import copy_profile

    pack = copy_profile(tmp_path / "pack", "cases-only")
    monkeypatch.setattr(pilot_state, "_SCHEMA_ROOT", pack / "schemas")
    monkeypatch.setattr(pilot_state, "_PACK_ROOT", pack)
    root, _attempt = _cases_only_effective(tmp_path / "finish")
    _finish(tmp_path / "finish", root, capsys)
    _code, again = _finish(tmp_path / "finish", root, capsys)
    assert again.get("idempotent") is True, again
