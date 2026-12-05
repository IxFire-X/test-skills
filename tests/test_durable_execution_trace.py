from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.spine_helpers import finalize_phase_one_spine
from tests.test_execution_receipt import _execution_facts
from tests.helpers_mode_b import publish_execution as _publish_execution, trace_branch as _branch, execution_result_facts as _facts
from tests.helpers_mode_b import prestart_report as _prestart_report, unknown_report as _unknown_report
from tools import exec_commands, finalize_attempt, pilot_state
from tools.execution_adapters import request_digest
from tools.execution_journal import execution_trace_of
from tools.finalize_attempt import FinalizationError
from tools.project_inventory import read_execution_baseline


def _event_index(events: list[dict], event_type: str, digest: str) -> int:
    return next(index for index, event in enumerate(events) if event["event_type"] == event_type and event.get("artifact_digest") == digest)


def test_pass_trace_order(tmp_path: Path) -> None:
    root, attempt_id, report, request, durable = _execution_facts(tmp_path)
    _publish_execution(root, attempt_id, report, request=request)

    result = finalize_phase_one_spine(
        root, _branch(root, attempt_id, durable), durable["delta"], verification="PASS",
        facts=_facts(root, attempt_id, verification="PASS", retained=1, exact_target_pass=True),
    )

    projected = execution_trace_of(root, attempt_id)
    pre = pilot_state.read_closure_artifact_if_present(root, attempt_id, "pre_finalization_trace")
    assert result["result"]["accepted"] is True
    assert projected["trace"]["stage"] == "trace"
    assert projected["trace"]["lifecycle"] == {"projection": "PRE_FINALIZATION", "verification": "PASS"}
    assert projected["audit"]["stage"] == "trace-check"
    assert projected["audit"]["valid"] is True
    assert pre["execution_trace"] == {"applicability": "PRESENT", "trace_sha256": projected["trace_sha256"], "audit_valid": True}
    assert not list((root / "receipts").glob("*.execution-trace.json")) and not list((root / "receipts").glob("*.trace-audit.json"))


def test_not_runnable_closure(tmp_path: Path) -> None:
    root, attempt_id, _passed, _request, durable = _execution_facts(tmp_path)
    _publish_execution(root, attempt_id, _prestart_report(root, durable))

    result = finalize_phase_one_spine(
        root, _branch(root, attempt_id, durable), durable["delta"], verification="NOT_RUNNABLE",
        facts=_facts(root, attempt_id, verification="NOT_RUNNABLE"),
    )

    dispositions = pilot_state.read_attempt_receipt(root, attempt_id, "disposition-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"]
    assert [row["disposition"] for row in dispositions["files"]] == ["CLEANED"]
    assert not (tmp_path / "project" / "tests" / "test_generated.py").exists()
    assert not any(event["event_type"] == "EXECUTION_STARTED" for event in pilot_state.derive_state(root)["events"])
    assert (result["result"]["completion"], result["result"]["verification"], result["result"]["accepted"]) == ("COMPLETE", "NOT_RUNNABLE", False)


def test_sparse_unknown_closure(tmp_path: Path) -> None:
    root, attempt_id, _passed, request, durable = _execution_facts(tmp_path)
    execution = _publish_execution(root, attempt_id, _unknown_report(root, attempt_id, durable, request), request=request)

    result = finalize_phase_one_spine(
        root, _branch(root, attempt_id, durable), durable["delta"], verification="UNKNOWN",
        facts=_facts(
            root, attempt_id, verification="UNKNOWN", completion="PARTIAL", reason_code="EXECUTION_UNKNOWN",
            prior_stage_cause="EXECUTION_UNKNOWN",
        ),
    )

    dispositions = pilot_state.read_attempt_receipt(root, attempt_id, "disposition-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"]
    assert [row["disposition"] for row in dispositions["files"]] == ["PRESERVED_EXECUTION_UNKNOWN"]
    assert dispositions["execution_unknown_evidence_digest"] == execution["digest"]
    assert (tmp_path / "project" / "tests" / "test_generated.py").exists()
    assert (result["result"]["completion"], result["result"]["verification"], result["result"]["reason_code"], result["result"]["accepted"]) == ("PARTIAL", "UNKNOWN", "EXECUTION_UNKNOWN", False)
    events = pilot_state.derive_state(root)["events"]
    unknown = [event for event in events if event["event_type"] == "EXECUTION_UNKNOWN"]
    assert [event["artifact_digest"] for event in unknown] == [execution["digest"]]
    assert _event_index(events, "EXECUTION_STARTED", request_digest(request)) < _event_index(events, "ARTIFACT_PUBLISHED", execution["digest"])
    assert _event_index(events, "ARTIFACT_PUBLISHED", execution["digest"]) < events.index(unknown[0])

    attempt = next(row for row in pilot_state.derive_state(root)["attempts"] if row["attempt_id"] == attempt_id)

    baseline = read_execution_baseline(root.parent.parent, root, root / "baselines" / (attempt["baseline_digest"].removeprefix("sha256:") + ".json"))
    child_identity = {
        "project": attempt["project"], "module": attempt["module"], "policy_profile": attempt["policy_profile"],
        "parent_attempt_id": attempt_id, "retry_reason": "explicit-execution-retry",
    }
    with pytest.raises(ValueError, match="process-stop"):
        pilot_state.create_attempt(root, child_identity, baseline)


def test_generic_event_api_cannot_fabricate_execution_unknown(tmp_path: Path) -> None:
    root, attempt_id, _passed, request, durable = _execution_facts(tmp_path)
    execution = _publish_execution(
        root, attempt_id, _unknown_report(root, attempt_id, durable, request), request=request,
    )

    with pytest.raises(ValueError, match="record_execution_unknown"):
        pilot_state.append_event(
            root, "EXECUTION_UNKNOWN", actor="controller", attempt_id=attempt_id,
            artifact_digest=execution["digest"],
        )


def test_public_execution_receipt_records_unknown_immediately_after_its_publication(tmp_path: Path) -> None:
    root, attempt_id, _passed, request, durable = _execution_facts(tmp_path)
    state = pilot_state.derive_state(root)
    attempt = next(row for row in state["attempts"] if row["attempt_id"] == attempt_id)
    run = pilot_state.read_run(root)
    coordinates = {
        "run_root": root,
        "manifest": run["manifest"],
        "authorization": run["authorization"],
        "attempt": attempt,
        "module_root": Path(attempt["project"]),
        "module": {"root": "."},
    }
    pilot_state.claim_execution_start(root, attempt_id, request_digest(request))

    receipt = exec_commands._publish_result_receipt(
        coordinates, _unknown_report(root, attempt_id, durable, request),
    )

    events = pilot_state.derive_state(root)["events"]
    assert events[-1]["event_type"] == "EXECUTION_UNKNOWN"
    assert events[-1]["artifact_digest"] == receipt["digest"]
    assert _event_index(events, "ARTIFACT_PUBLISHED", receipt["digest"]) < len(events) - 1
    assert not (root / "receipts" / f"{attempt_id}.disposition-receipt.json").exists()
    assert not (root / "closure" / attempt_id).exists()


def _required_of_another_trace(monkeypatch: pytest.MonkeyPatch) -> None:
    """The verification of the finalization asks for artifacts the pre-trace does not name — in the computation and in its check alike."""
    real = finalize_attempt._finalization_verifier_inputs
    monkeypatch.setattr(finalize_attempt, "_finalization_verifier_inputs",
                        lambda *args: {**real(*args), "required_artifacts": {"canonical_digest": "sha256:" + "0" * 64}})


def test_invalid_finalization_closure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, attempt_id, report, request, durable = _execution_facts(tmp_path)
    _publish_execution(root, attempt_id, report, request=request)
    _required_of_another_trace(monkeypatch)
    branch = _branch(root, attempt_id, durable)

    result = finalize_phase_one_spine(
        root, branch, durable["delta"], verification="PASS",
        facts=_facts(root, attempt_id, verification="PASS", retained=1, exact_target_pass=True),
    )

    receipt = pilot_state.read_closure_artifact_if_present(root, attempt_id, "terminal")["finalization"]
    assert receipt == result["finalization_receipt"] and receipt["valid"] is False
    assert result["result"]["reason_code"] == "FINALIZATION_INVALID"
    assert (result["result"]["verification"], result["result"]["coverage"], result["result"]["accepted"]) == ("PASS", "FULL", False)
    assert result["terminal_trace"]["terminal_result_digest"] == result["result"]["digest"]


def test_late_resume_validation_closes_without_rewriting_pretrace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, attempt_id, report, request, durable = _execution_facts(tmp_path)
    _publish_execution(root, attempt_id, report, request=request)
    original_verify = finalize_attempt.verify_finalization
    monkeypatch.setattr(
        finalize_attempt,
        "verify_finalization",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("interrupt after pretrace")),
    )

    with pytest.raises(RuntimeError, match="interrupt after pretrace"):
        finalize_phase_one_spine(
            root,
            _branch(root, attempt_id, durable),
            durable["delta"],
            verification="PASS",
            facts=_facts(root, attempt_id, verification="PASS", retained=1, exact_target_pass=True),
        )

    pretrace = pilot_state.read_closure_artifact_if_present(
        root, attempt_id, "pre_finalization_trace",
    )
    assert pretrace is not None and pretrace["resume_validation_digest"] is None
    late_validation = pilot_state.publish_resume_validation(
        root, attempt_id, "BASELINE_DRIFT",
    )
    monkeypatch.setattr(finalize_attempt, "verify_finalization", original_verify)
    receipt = finalize_phase_one_spine(
        root, _branch(root, attempt_id, durable), durable["delta"], verification="PASS",
        facts=_facts(root, attempt_id, verification="PASS", retained=1, exact_target_pass=True, reason_code="BASELINE_DRIFT",
                     prior_stage_cause="BASELINE_DRIFT") | {"operational_reliable": False},  # the drift said after the pre-trace was frozen
    )["finalization_receipt"]

    assert pilot_state.derive_state(root)["attempts"][-1]["state"] == "TERMINAL"
    assert json.loads((root / "closure" / attempt_id / "pre_finalization_trace.json").read_bytes())["digest"] == pretrace["digest"]
    assert receipt["valid"] is True
    assert receipt["errors"] == []
    assert (
        receipt["checked_artifacts"]["post_pretrace_validation_digest"]
        == late_validation["digest"]
    )
    execution = pilot_state.read_attempt_receipt(
        root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED",
    )["record"]
    with pytest.raises(ValueError, match="dedicated publisher"):
        pilot_state.publish_attempt_receipt(root, attempt_id, "resume-validation", {
            "baseline_digest": execution["baseline_digest"],
            "execution_request_digest": execution["execution_request_digest"],
            "execution_receipt_digest": execution["digest"],
            "status": "DRIFTED",
            "reason_code": "BASELINE_DRIFT",
        })


def test_resume_computes_the_finalization_of_a_terminal_file_cut_before_the_end_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, attempt_id, report, request, durable = _execution_facts(tmp_path)
    _publish_execution(root, attempt_id, report, request=request)
    _required_of_another_trace(monkeypatch)  # an invalid finalization: the repeat computes the same, from the journal
    invalid_branch = _branch(root, attempt_id, durable)
    facts = _facts(root, attempt_id, verification="PASS", retained=1, exact_target_pass=True)
    original_append = pilot_state.append_event

    def interrupt_the_end(run_root, event_type, **kwargs):
        if event_type == "ATTEMPT_TERMINAL":
            raise RuntimeError("interrupt before the end of the attempt")
        return original_append(run_root, event_type, **kwargs)

    monkeypatch.setattr(pilot_state, "append_event", interrupt_the_end)
    with pytest.raises(RuntimeError, match="interrupt before the end of the attempt"):
        finalize_phase_one_spine(
            root, invalid_branch, durable["delta"], verification="PASS", facts=facts,
        )
    installed = json.loads((root / "closure" / attempt_id / "terminal.json").read_bytes())
    assert installed["finalization"]["valid"] is False
    monkeypatch.setattr(pilot_state, "append_event", original_append)

    resumed = finalize_phase_one_spine(
        root, _branch(root, attempt_id, durable), durable["delta"], verification="PASS", facts=facts,
    )

    assert resumed["finalization_receipt"] == installed["finalization"]
    assert resumed["result"]["reason_code"] == "FINALIZATION_INVALID"
    assert resumed["result"]["accepted"] is False
    assert json.loads((root / "closure" / attempt_id / "terminal.json").read_bytes()) == installed


def test_resume_binds_an_installed_terminal_file_before_its_event(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, attempt_id, report, request, durable = _execution_facts(tmp_path)
    _publish_execution(root, attempt_id, report, request=request)
    branch = _branch(root, attempt_id, durable)
    facts = _facts(root, attempt_id, verification="PASS", retained=1, exact_target_pass=True)
    original_append = pilot_state.append_event

    def interrupt_the_publication(run_root, event_type, **kwargs):
        if event_type == "ARTIFACT_PUBLISHED" and kwargs.get("kind") == "terminal":
            raise RuntimeError("interrupt before the terminal publication")
        return original_append(run_root, event_type, **kwargs)

    monkeypatch.setattr(pilot_state, "append_event", interrupt_the_publication)
    with pytest.raises(RuntimeError, match="interrupt before the terminal publication"):
        finalize_phase_one_spine(
            root, branch, durable["delta"], verification="PASS", facts=facts,
        )

    installed = json.loads((root / "closure" / attempt_id / "terminal.json").read_bytes())
    assert [event for event in pilot_state.derive_state(root)["events"] if event.get("artifact_digest") == installed["digest"]] == []

    monkeypatch.setattr(pilot_state, "append_event", original_append)
    resumed = finalize_phase_one_spine(
        root, branch, durable["delta"], verification="PASS", facts=facts,
    )

    assert resumed["finalization_receipt"] == installed["finalization"]
    assert resumed["result"]["accepted"] is True
    assert [
        event["event_type"]
        for event in pilot_state.derive_state(root)["events"]
        if event.get("artifact_digest") == installed["digest"]
    ] == ["ARTIFACT_PUBLISHED", "ATTEMPT_TERMINAL"]


def test_preexecution_closure_is_rejected_before_disposition_after_execution_started(tmp_path: Path) -> None:
    root, attempt_id, _report, request, durable = _execution_facts(tmp_path)
    pilot_state.claim_execution_start(root, attempt_id, request_digest(request))
    facts = _facts(
        root, attempt_id, verification="NOT_APPLICABLE", completion="PARTIAL", retained=0,
        reason_code="MATERIALIZATION_INCOMPLETE", prior_stage_cause="MATERIALIZATION_INCOMPLETE",
    )
    facts.update({"execution_applicability": "NOT_APPLICABLE", "exact_target_pass": False})
    generated = tmp_path / "project" / "tests" / "test_generated.py"

    with pytest.raises(FinalizationError, match="EXECUTION_STARTED"):
        finalize_phase_one_spine(
            root, _branch(root, attempt_id, durable), durable["delta"],
            verification="NOT_APPLICABLE", facts=facts,
        )

    assert generated.exists()
    for slot in ("receipts/{}.disposition-plan.json", "receipts/{}.disposition-receipt.json"):
        assert not (root / slot.format(attempt_id)).exists()
    assert not (root / "closure" / attempt_id).exists()
    assert not any(event["event_type"] == "ATTEMPT_TERMINAL" for event in pilot_state.derive_state(root)["events"])
