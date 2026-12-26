"""Deterministic Phase 7 terminal-closure primitives.

The controller owns durable storage and event publication.  This module owns the
facts which must be established *before* that terminal transition: a complete
generated-file disposition, a pre-finalization trace, and a finalization receipt,
and publishes the two closure files that hold them (``publish_closure_artifact``).
It deliberately does not run an executor or mutate prior receipts.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Mapping

from tools import accepted_set, execution_gate, model_records, review_ledger, run_closure, run_journal, run_receipts, run_store
from tools.canonical_document import automatable_cases, blocker_count as canonical_blocker_count
from tools.confined_output import read_confined_bytes
from tools.digests import digest_bytes
from tools.names import PROFILE_CASES_ONLY, PROFILE_LOCAL_PILOT
from tools.names import VERDICT_ACCEPTED, VERDICT_REJECTED
from tools.run_journal import closure_cached as _closure_cached
from tools.run_closure import (
    TERMINAL_SECTIONS as _SECTIONS, check_derived_trace as _check_derived_trace, check_own as _check_own, check_pre_finalization as _check_pre_finalization, check_result as _check_result,
    closure_file_lies,
)
from tools.run_journal import CLOSURE_KINDS as _CLOSURE_KINDS, closure_target as _closure_target, derive_state, read_closure_artifact
from tools.run_receipts import bind_events as _bind_events, is_published, raise_unbound, read_resume_validation_if_present
from tools.run_store import canonical_bytes as _canonical_bytes, publish_artifact_value as _publish, run_root_of as _run_root, validate_schema as _validate_schema


class FinalizationError(ValueError):
    """A closure input is incomplete, contradictory, or not safely readable; ``fix`` names the way out."""

    def __init__(self, message: str = "", fix: str | None = None):
        super().__init__(message)
        self.fix = fix


_VERIFICATIONS = {"PASS", "FAIL", "UNKNOWN", "NOT_RUNNABLE", "NOT_APPLICABLE"}
_DISPOSITIONS = {
    "RETAINED", "QUARANTINED", "CLEANED", "NOT_MATERIALIZED", "PRESERVED_EXECUTION_UNKNOWN",
    "PRESERVED_CONTENT_CONFLICT", "PRESERVED_CLEANUP_CONFLICT",
}


def _canonical(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8") + b"\n"


def _digest(value: Mapping[str, Any]) -> str:
    data = value if isinstance(value, bytes) else _canonical(value)
    return digest_bytes(data)


def _seal(value: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(value)
    result.pop("digest", None)
    result["digest"] = _digest(result)
    return result


def _valid_digest(value: Mapping[str, Any]) -> bool:
    digest = value.get("digest")
    return isinstance(digest, str) and _seal(value).get("digest") == digest


def _files(delta: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    rows = delta.get("files")
    if not isinstance(rows, list) or not rows or any(not isinstance(row, Mapping) for row in rows):
        raise FinalizationError("generated delta lacks a complete file set")
    paths = [row.get("path") for row in rows]
    if any(not isinstance(path, str) or not path for path in paths) or len(set(paths)) != len(paths):
        raise FinalizationError("generated delta has invalid file identities")
    return rows


def decide_dispositions(
    project: Path,
    delta: Mapping[str, Any],
    verification: str,
    *,
    pre_trace_valid: bool,
    run_root: Path,
    attempt_id: str,
    execution_unknown_evidence_digest: str | None = None,
) -> Mapping[str, Any]:
    """Apply the frozen complete-file disposition matrix without executing code.

    The returned delta is resealed.  For UNKNOWN the current bytes are inspected
    solely to distinguish preservation with no drift from content conflict; no
    removal function is called on that path.
    """
    if verification not in _VERIFICATIONS:
        raise FinalizationError("unknown verification")
    delta_module = execution_gate.load_mode_b("generated_delta")  # mode B, absent from a delivery of cases
    inspection = delta_module.inspect_attempt_delta(project, delta, run_root=run_root, attempt_id=attempt_id)
    if not inspection.get("valid"):
        raise FinalizationError("generated delta digest does not verify")
    states = {row.get("path"): row.get("state") for row in inspection.get("files", []) if isinstance(row, Mapping)}
    rows = _files(delta)
    partial = delta.get("facts", {}).get("completion") == "PARTIAL"
    if verification == "UNKNOWN" and not (
        isinstance(execution_unknown_evidence_digest, str)
        and execution_unknown_evidence_digest.startswith("sha256:")
        and len(execution_unknown_evidence_digest) == 71
    ):
        raise FinalizationError("UNKNOWN disposition requires execution-unknown evidence")
    if verification != "UNKNOWN" and execution_unknown_evidence_digest is not None:
        raise FinalizationError("execution-unknown evidence is only valid for UNKNOWN")
    requested: dict[str, str] = {}
    quarantine = verification == "FAIL" and review_ledger.disposition_policy(run_root) == "quarantine"
    for row in rows:
        path = str(row["path"])
        materialization = str(row.get("materialization"))
        if verification == "UNKNOWN" and materialization == "MATERIALIZED":
            state = states.get(path)
            if state not in {"UNCHANGED_OWNED", "CONTENT_DRIFT", "OWNERSHIP_CONFLICT"}:
                raise FinalizationError("UNKNOWN closure requires Phase5 per-file public state")
        if verification == "NOT_APPLICABLE" and materialization == "MATERIALIZED" and not partial:
            raise FinalizationError("unsupported generated-delta disposition branch")
        try:
            _operation, requested[path], _outcomes = delta_module.resolve_disposition_policy(
                verification,
                materialization,
                retain_pass=verification == "PASS" and pre_trace_valid,
                quarantine=quarantine,
            )
        except delta_module.GeneratedDeltaError as error:
            raise FinalizationError(str(error)) from error
    try:
        result = dict(
            delta_module.apply_dispositions(
                Path(project),
                delta,
                requested,
                run_root=run_root,
                attempt_id=attempt_id,
                verification=verification,
                execution_unknown_evidence_digest=execution_unknown_evidence_digest,
            )
        )
    except delta_module.GeneratedDeltaError as error:
        raise FinalizationError(str(error)) from error
    # `apply_dispositions` returns a resealed Phase5 artifact.  Phase7 never
    # reseals or enriches it; the authoritative reason is Phase5-owned.
    return result


def disposition_receipt(delta: Mapping[str, Any] | None, *, verification: str) -> Mapping[str, Any]:
    """Return a sealed trace projection of one complete generated-file disposition.

    Durable local-pilot closure uses the exact Phase 5 receipt published by
    ``apply_dispositions``.  The compact projection remains useful for pure
    validation and cases-only branches, but is never published as a second
    disposition authority.
    """
    if delta is None:
        return _seal({"schema_version": "1.0.0", "stage": "dispositions", "generated_delta_digest": None, "verification": "NOT_APPLICABLE", "files": []})
    if delta.get("stage") == "dispositions":
        if not _valid_digest(delta) or delta.get("verification") != verification:
            raise FinalizationError("durable disposition receipt does not verify")
        rows = delta.get("files")
        if not isinstance(rows, list) or not rows or any(
            not isinstance(row, Mapping) or row.get("disposition") not in _DISPOSITIONS
            for row in rows
        ):
            raise FinalizationError("disposition is incomplete")
        return dict(delta)
    rows = _files(delta)
    if any(row.get("disposition") not in _DISPOSITIONS for row in rows):
        raise FinalizationError("disposition is incomplete")
    return _seal({
        "schema_version": "1.0.0", "stage": "dispositions", "generated_delta_digest": delta.get("digest"),
        "verification": verification,
        "files": [{key: row[key] for key in ("file_id", "path", "content_digest", "ownership_digest", "baseline_absent", "materialization", "disposition", "reason_code", "quarantine", "quarantined_digest") if key in row} for row in rows],
    })


def _partial_acceptance(run_root: Path, attempt_id: str, effective: Mapping[str, Any] | None) -> bool:
    """The effective canonical of a ``ТРЕБУЕТ ДОРАБОТКИ`` answer is a later revision with fewer cases than r1: cases were sent back and stayed out (derived, nothing stored).
    A set whose reworked cases all passed has every case of r1: it is accepted."""
    from tools.orchestrate_test_case_revision import journal_assembly
    from tools.review_canaries import recorded_answer

    report = ((recorded_answer(run_root, attempt_id) or {}).get("artifacts") or {}).get("validation_report") or {}
    return (effective is not None and report.get("verdict") == "ТРЕБУЕТ ДОРАБОТКИ" and effective["document"]["revision"] >= 2
            and len(effective["document"]["test_cases"]) < len(journal_assembly(run_root, attempt_id)[0]["test_cases"]))


def effective_canonical_required(reviewer: Mapping[str, Any]) -> bool:
    """A completed ACCEPTED review selects an effective canonical when it is isolated or self-accepted."""
    return (
        reviewer.get("session_complete") is True
        and reviewer.get("authoritative_verdict") == VERDICT_ACCEPTED
        and reviewer.get("authoritative_verdict_count") == 1
        and reviewer.get("pre_verdict_abort") in {False, None}
        and (reviewer.get("isolation") == "verified" or reviewer.get("self_accepted") is True)
    )


def _review_independence(reviewer: Mapping[str, Any]) -> dict[str, str]:
    return {"review_independence": "SELF"} if reviewer.get("self_accepted") is True else {}


def build_pre_finalization_trace(branch: Mapping[str, Any], dispositions: Mapping[str, Any]) -> Mapping[str, Any]:
    """Build the immutable trace consumed by finalization (never its result)."""
    if not _valid_digest(dispositions) or dispositions.get("stage") != "dispositions":
        raise FinalizationError("disposition receipt does not verify")
    profile = branch.get("policy_profile")
    if profile not in {PROFILE_CASES_ONLY, PROFILE_LOCAL_PILOT}:
        raise FinalizationError("unknown policy profile")
    canonical = branch.get("canonical_digest")
    effective = branch.get("effective_canonical_digest")
    reviewer = branch.get("reviewer")
    if not isinstance(canonical, str) or not canonical.startswith("sha256:") or (
        effective is not None
        and (not isinstance(effective, str) or not effective.startswith("sha256:"))
    ):
        raise FinalizationError("canonical/effective lineage is invalid")
    reviewer_keys = {
        "digest", "session_complete", "authoritative_verdict",
        "authoritative_verdict_count", "isolation",
    }
    if not isinstance(reviewer, Mapping) or frozenset(set(reviewer) - {"self_accepted"}) not in {
        frozenset(reviewer_keys), frozenset(reviewer_keys | {"pre_verdict_abort"}),
    } or reviewer.get("self_accepted", True) is not True:
        raise FinalizationError("reviewer session evidence is incomplete")
    normalized_reviewer = dict(reviewer)
    normalized_reviewer.setdefault("pre_verdict_abort", False)
    complete_reviewer = (
        normalized_reviewer.get("session_complete") is True
        and normalized_reviewer.get("authoritative_verdict") in {VERDICT_ACCEPTED, VERDICT_REJECTED}
        and normalized_reviewer.get("authoritative_verdict_count") == 1
        and normalized_reviewer.get("pre_verdict_abort") is False
    )
    aborted_reviewer = (
        normalized_reviewer.get("session_complete") is False
        and normalized_reviewer.get("authoritative_verdict") is None
        and normalized_reviewer.get("authoritative_verdict_count") == 0
        and normalized_reviewer.get("pre_verdict_abort") is True
    )
    if not isinstance(normalized_reviewer.get("digest"), str) or not (complete_reviewer or aborted_reviewer) or normalized_reviewer.get("isolation") not in {"verified", "independence_unverified"}:
        raise FinalizationError("reviewer session evidence is invalid")
    effective_required = complete_reviewer and effective_canonical_required(normalized_reviewer)
    if (effective is not None) != effective_required:
        raise FinalizationError("effective canonical does not match reviewer branch")
    execution = dict(branch.get("execution", {}))
    rows = dispositions.get("files")
    if not isinstance(rows, list):
        raise FinalizationError("disposition receipt file set is invalid")
    evidence = dict(branch.get("evidence", {}))
    if profile == PROFILE_CASES_ONLY:
        evidence.setdefault("materialization", "NOT_APPLICABLE")
        evidence.setdefault("execution", "NOT_APPLICABLE")
        evidence.setdefault("dispositions", "NOT_APPLICABLE")
    elif not rows:
        evidence.setdefault("materialization", "NOT_APPLICABLE")
        evidence.setdefault("execution", "NOT_APPLICABLE")
        evidence.setdefault("dispositions", "NOT_APPLICABLE")
    else:
        evidence.setdefault("materialization", "PRESENT")
        evidence.setdefault(
            "execution",
            "NOT_APPLICABLE" if execution.get("verification") == "NOT_APPLICABLE" else "PRESENT",
        )
        evidence.setdefault("dispositions", "PRESENT")
    if any(evidence.get(key) not in {"REQUIRED", "NOT_APPLICABLE", "PRESENT"} for key in ("materialization", "execution", "dispositions")):
        raise FinalizationError("invalid applicability evidence")
    supplied_trace = branch.get("execution_trace")
    resume_validation_digest = branch.get("resume_validation_digest")
    if resume_validation_digest is not None and (
        not isinstance(resume_validation_digest, str)
        or not resume_validation_digest.startswith("sha256:")
    ):
        raise FinalizationError("resume validation binding is invalid")
    if profile == PROFILE_CASES_ONLY or not rows or execution.get("verification") == "NOT_APPLICABLE":
        execution_trace = dict(run_closure.NO_EXECUTION_TRACE)
    else:
        required_trace_keys = set(run_closure.NO_EXECUTION_TRACE)
        if (
            not isinstance(supplied_trace, Mapping)
            or set(supplied_trace) != required_trace_keys
            or supplied_trace.get("applicability") != "PRESENT"
            or not str(supplied_trace.get("trace_sha256")).startswith("sha256:")
            or not isinstance(supplied_trace.get("audit_valid"), bool)
        ):
            raise FinalizationError("execution trace receipt pair is incomplete")
        execution_trace = dict(supplied_trace)
    return _seal({
        "schema_version": "1.0.0", "stage": "pre_finalization_trace", "policy_profile": profile,
        "run_id": branch.get("run_id"), "attempt_id": branch.get("attempt_id"),
        "canonical_digest": canonical, "effective_canonical_digest": effective,
        "reviewer": normalized_reviewer, "execution_trace": execution_trace,
        "execution": execution, "evidence": evidence,
        "resume_validation_digest": resume_validation_digest,
        "generated_delta_digest": dispositions.get("generated_delta_digest"),
        "disposition_receipt_digest": dispositions["digest"] if rows else None,
        "disposition_verification": dispositions.get("verification") if rows else None,
        "dispositions": rows,
        "stage_causes": list(branch.get("stage_causes", [])),
    })


def _required_trace_artifacts(pre_trace: Mapping[str, Any]) -> dict[str, str]:
    bindings: dict[str, str] = {}
    candidates = {
        "canonical_digest": pre_trace.get("canonical_digest"),
        "effective_canonical_digest": pre_trace.get("effective_canonical_digest"),
        "reviewer_session_digest": pre_trace.get("reviewer", {}).get("digest") if isinstance(pre_trace.get("reviewer"), Mapping) else None,
        "generated_delta_digest": pre_trace.get("generated_delta_digest"),
        "disposition_receipt_digest": pre_trace.get("disposition_receipt_digest"),
        "resume_validation_digest": pre_trace.get("resume_validation_digest"),
    }
    execution_trace = pre_trace.get("execution_trace")
    if isinstance(execution_trace, Mapping):
        candidates["execution_trace_sha256"] = execution_trace.get("trace_sha256")
    execution = pre_trace.get("execution")
    if isinstance(execution, Mapping):
        candidates.update({
            key: execution.get(key)
            for key in (
                "execution_receipt_digest", "framework_evidence_digest",
                "environment_receipt_digest",
            )
        })
    for key, value in candidates.items():
        if isinstance(value, str):
            bindings[key] = value
    return bindings


def finalization_verifier_inputs(
    pre_trace: Mapping[str, Any],
    current_resume_validation: object,
) -> dict[str, Any]:
    required = _required_trace_artifacts(pre_trace)
    inputs: dict[str, Any] = {
        "run_id": pre_trace["run_id"],
        "attempt_id": pre_trace["attempt_id"],
        "policy_profile": pre_trace["policy_profile"],
        "pre_finalization_trace_digest": pre_trace["digest"],
        "required_artifacts": required,
    }
    if (
        isinstance(current_resume_validation, str)
        and current_resume_validation != pre_trace.get("resume_validation_digest")
    ):
        inputs["post_pretrace_validation_digest"] = current_resume_validation
        required["post_pretrace_validation_digest"] = current_resume_validation
    return inputs


def verify_finalization(inputs: Mapping[str, Any], pre_trace: Mapping[str, Any]) -> Mapping[str, Any]:
    """Verify pre-finalization evidence and return a complete, sealed receipt.

    A false validity is a factual receipt, not an exception: the caller must still
    read it back and terminalize with FINALIZATION_INVALID.
    """
    errors: list[str] = []
    if not _valid_digest(pre_trace) or pre_trace.get("stage") != "pre_finalization_trace":
        errors.append("PRE_TRACE_INVALID")
    expected = inputs.get("pre_finalization_trace_digest")
    if expected != pre_trace.get("digest"):
        errors.append("PRE_TRACE_DIGEST_MISMATCH")
    for key in ("run_id", "attempt_id", "policy_profile"):
        if inputs.get(key) != pre_trace.get(key):
            errors.append(f"IDENTITY_MISMATCH:{key}")
    required = inputs.get("required_artifacts")
    expected_required = _required_trace_artifacts(pre_trace)
    post_pretrace_validation = inputs.get("post_pretrace_validation_digest")
    if isinstance(post_pretrace_validation, str):
        expected_required["post_pretrace_validation_digest"] = post_pretrace_validation
    elif post_pretrace_validation is not None:
        errors.append("POST_PRETRACE_VALIDATION_INVALID")
    if not isinstance(required, Mapping):
        errors.append("REQUIRED_ARTIFACTS_INVALID")
    elif dict(required) != expected_required:
        errors.append("REQUIRED_ARTIFACTS_MISMATCH")
    rows = pre_trace.get("dispositions")
    if not isinstance(rows, list):
        errors.append("DISPOSITIONS_MISSING")
    elif any(not isinstance(row, Mapping) or row.get("disposition") not in _DISPOSITIONS for row in rows):
        errors.append("DISPOSITIONS_INCOMPLETE")
    else:
        profile = pre_trace.get("policy_profile")
        evidence = pre_trace.get("evidence")
        reviewer = pre_trace.get("reviewer")
        complete_reviewer = isinstance(reviewer, Mapping) and reviewer.get("session_complete") is True and reviewer.get("authoritative_verdict_count") == 1 and reviewer.get("authoritative_verdict") in {VERDICT_ACCEPTED, VERDICT_REJECTED} and reviewer.get("pre_verdict_abort") is False
        aborted_reviewer = isinstance(reviewer, Mapping) and reviewer.get("session_complete") is False and reviewer.get("authoritative_verdict_count") == 0 and reviewer.get("authoritative_verdict") is None and reviewer.get("pre_verdict_abort") is True
        if not (complete_reviewer or aborted_reviewer) or reviewer.get("isolation") not in {"verified", "independence_unverified"}:
            errors.append("REVIEWER_SESSION_INVALID")
        else:
            effective_required = complete_reviewer and effective_canonical_required(reviewer)
            if not isinstance(pre_trace.get("canonical_digest"), str) or (
                (pre_trace.get("effective_canonical_digest") is not None) != effective_required
            ):
                errors.append("CANONICAL_LINEAGE_INVALID")
        execution_trace = pre_trace.get("execution_trace")
        if not isinstance(execution_trace, Mapping):
            errors.append("EXECUTION_TRACE_BINDING_MISSING")
        if not isinstance(evidence, Mapping):
            errors.append("APPLICABILITY_MISSING")
        elif profile == PROFILE_CASES_ONLY:
            if any(evidence.get(key) != "NOT_APPLICABLE" for key in ("materialization", "execution", "dispositions")) or rows or pre_trace.get("generated_delta_digest") is not None or pre_trace.get("disposition_receipt_digest") is not None or pre_trace.get("disposition_verification") is not None:
                errors.append("CASES_ONLY_APPLICABILITY_INVALID")
            if execution_trace != run_closure.NO_EXECUTION_TRACE:
                errors.append("CASES_ONLY_TRACE_APPLICABILITY_INVALID")
        elif profile == PROFILE_LOCAL_PILOT:
            applicability = tuple(evidence.get(key) for key in ("materialization", "execution", "dispositions"))
            if applicability == ("NOT_APPLICABLE", "NOT_APPLICABLE", "NOT_APPLICABLE"):
                if rows or pre_trace.get("generated_delta_digest") is not None or pre_trace.get("disposition_receipt_digest") is not None or pre_trace.get("disposition_verification") is not None:
                    errors.append("LOCAL_PREEXECUTION_APPLICABILITY_INVALID")
                if execution_trace != run_closure.NO_EXECUTION_TRACE:
                    errors.append("LOCAL_PREEXECUTION_TRACE_INVALID")
            elif applicability[0] in {"REQUIRED", "PRESENT"} and applicability[2] in {"REQUIRED", "PRESENT"} and applicability[1] in {"NOT_APPLICABLE", "REQUIRED", "PRESENT"}:
                if not rows or not isinstance(pre_trace.get("generated_delta_digest"), str) or not isinstance(pre_trace.get("disposition_receipt_digest"), str):
                    errors.append("LOCAL_APPLICABILITY_INVALID")
                execution = pre_trace.get("execution")
                disposition_verification = pre_trace.get("disposition_verification")
                if applicability[1] == "NOT_APPLICABLE":
                    if not isinstance(execution, Mapping) or execution.get("verification") != "NOT_APPLICABLE" or disposition_verification != "NOT_APPLICABLE":
                        errors.append("LOCAL_EXECUTION_APPLICABILITY_INVALID")
                elif not isinstance(execution, Mapping) or execution.get("verification") not in {"PASS", "FAIL", "UNKNOWN", "NOT_RUNNABLE"} or not isinstance(execution.get("execution_receipt_digest"), str) or disposition_verification != execution.get("verification"):
                    errors.append("LOCAL_EXECUTION_EVIDENCE_INVALID")
                if applicability[1] != "NOT_APPLICABLE":
                    if (
                        not isinstance(execution_trace, Mapping)
                        or execution_trace.get("applicability") != "PRESENT"
                        or not isinstance(execution_trace.get("trace_sha256"), str)
                    ):
                        errors.append("LOCAL_EXECUTION_TRACE_INVALID")
                    elif execution_trace.get("audit_valid") is not True:
                        errors.append("TRACE_AUDIT_INVALID")
                for row in rows:
                    if not row.get("baseline_absent") or not isinstance(row.get("ownership_digest"), str) or not isinstance(row.get("content_digest"), str):
                        errors.append("GENERATED_OWNERSHIP_INCOMPLETE")
                        break
            else:
                errors.append("LOCAL_APPLICABILITY_INVALID")
        else:
            errors.append("PROFILE_INVALID")
    return _seal({
        "schema_version": "1.0.0", "stage": "finalization",
        "run_id": pre_trace.get("run_id"), "attempt_id": pre_trace.get("attempt_id"),
        "policy_profile": pre_trace.get("policy_profile"),
        "pre_finalization_trace_digest": pre_trace.get("digest"),
        "valid": not errors, "errors": errors, "checked_artifacts": dict(required) if isinstance(required, Mapping) else {},
    })


def publish_terminal_result(finalization_receipt: Mapping[str, Any], facts: Mapping[str, Any]) -> Mapping[str, Any]:
    """Project terminal facts via the single policy-derived pilot-state projection."""
    if not _valid_digest(finalization_receipt) or finalization_receipt.get("stage") != "finalization":
        raise FinalizationError("finalization receipt does not verify")
    if "accepted" in facts:
        raise FinalizationError("accepted is policy-derived and cannot be supplied")
    profile = facts.get("policy_profile")
    if profile not in {PROFILE_CASES_ONLY, PROFILE_LOCAL_PILOT}:
        raise FinalizationError("terminal facts lack policy profile")
    if any(
        finalization_receipt.get(key) != facts.get(key)
        for key in ("run_id", "attempt_id", "policy_profile")
    ):
        raise FinalizationError("finalization receipt identity does not match terminal facts")
    result = {key: value for key, value in facts.items() if key != "policy_profile"}
    result["attempt_state"] = "TERMINAL"
    result["finalization_completed"] = True
    result["finalization_read_back"] = True
    result["finalization_valid"] = bool(finalization_receipt.get("valid"))
    try:
        return dict(run_store.terminal_result(result, profile))
    except ValueError as error:
        raise FinalizationError("terminal facts violate policy projection") from error


def derive_terminal_trace(pre_trace: Mapping[str, Any], finalization_receipt: Mapping[str, Any], result: Mapping[str, Any]) -> Mapping[str, Any]:
    """Publish a derived revision after finalization, avoiding a trace/receipt cycle."""
    if not _valid_digest(pre_trace) or not _valid_digest(finalization_receipt) or not _valid_digest(result):
        raise FinalizationError("terminal trace input does not verify")
    if any(
        pre_trace.get(key) != finalization_receipt.get(key) or pre_trace.get(key) != result.get(key)
        for key in ("run_id", "attempt_id", "policy_profile")
    ) or finalization_receipt.get("pre_finalization_trace_digest") != pre_trace.get("digest"):
        raise FinalizationError("terminal trace identities do not bind")
    return _seal({
        "schema_version": "1.0.0", "stage": "terminal_trace", "pre_finalization_trace_digest": pre_trace["digest"],
        "finalization_receipt_digest": finalization_receipt["digest"], "terminal_result_digest": result["digest"],
        "run_id": result.get("run_id"), "attempt_id": result.get("attempt_id"),
        "policy_profile": result.get("policy_profile"),
    })


def terminal_file(pre_trace: Mapping[str, Any], finalization_receipt: Mapping[str, Any], result: Mapping[str, Any]) -> Mapping[str, Any]:
    """The one file of the closure after the pre-finalization trace: the finalization, the result and the trace derived of them."""
    return _seal({
        "schema_version": "1.0.0", "run_id": result.get("run_id"), "attempt_id": result.get("attempt_id"),
        "policy_profile": result.get("policy_profile"), "finalization": dict(finalization_receipt), "result": dict(result),
        "trace": dict(derive_terminal_trace(pre_trace, finalization_receipt, result)),
    })


def _durable_branch(
    run_root: Path,
    attempt_id: str,
    supplied: Mapping[str, Any],
    delta: Mapping[str, Any] | None,
    verification: str,
    facts: Mapping[str, Any],
) -> tuple[dict[str, Any], str | None]:
    """Reconstruct authoritative branch facts from immutable attempt artifacts."""
    try:
        state = run_journal.derive_state(run_root)
        attempt = next(row for row in state["attempts"] if row["attempt_id"] == attempt_id)
        reviewer = accepted_set.terminal_reviewer_evidence(
            run_root, attempt_id,
        )
        effective = accepted_set.read_effective_canonical_if_present(
            run_root, attempt_id,
        )
    except (KeyError, StopIteration, TypeError, ValueError) as error:
        raise FinalizationError("durable canonical/reviewer lineage is unavailable") from error
    if (
        attempt.get("run_id") != facts.get("run_id")
        or attempt.get("policy_profile") != facts.get("policy_profile")
        or facts.get("attempt_id") != attempt_id
    ):
        raise FinalizationError("terminal facts do not bind the durable attempt")
    reviewer_fact_bindings = {
        "reviewer_session_complete": reviewer["session_complete"],
        "authoritative_verdict": reviewer["authoritative_verdict"],
        "authoritative_verdict_count": reviewer["authoritative_verdict_count"],
        "reviewer_pre_verdict_abort": reviewer["pre_verdict_abort"],
        "reviewer_isolation_state": reviewer["isolation"],
    }
    if any(facts.get(key) != value for key, value in reviewer_fact_bindings.items()):
        raise FinalizationError("terminal reviewer facts do not bind the durable ledger")
    verdict = reviewer["authoritative_verdict"]
    if effective is not None:
        if verdict != VERDICT_ACCEPTED or effective.get("reviewer_session_digest") != reviewer["digest"]:
            raise FinalizationError("effective canonical does not bind the reviewer verdict")
    elif effective_canonical_required(reviewer):
        raise FinalizationError("accepted verified reviewer branch lacks effective canonical")
    if facts.get("review_independence") != _review_independence(reviewer).get("review_independence"):
        raise FinalizationError("terminal review independence does not bind the durable ledger")
    branch_cause = "REWORK" if verdict == VERDICT_REJECTED else reviewer.get("abort_reason")
    if branch_cause is not None and (
        facts.get("prior_stage_cause") != branch_cause
        or facts.get("reason_code") not in {None, branch_cause}
    ):
        raise FinalizationError("terminal cause does not bind reviewer evidence")
    profile = str(attempt["policy_profile"])
    execution: dict[str, Any] = {"verification": "NOT_APPLICABLE"}
    execution_trace: dict[str, Any] = dict(run_closure.NO_EXECUTION_TRACE)
    unknown_evidence: str | None = None
    resume_validation: Mapping[str, Any] | None = None
    if facts.get("execution_applicability") == "NOT_APPLICABLE":
        try:
            run_journal.validate_execution_event_branch(
                state["events"], attempt_id, verification, None,
            )
        except ValueError as error:
            raise FinalizationError(str(error)) from error
    if facts.get("execution_applicability") == "REQUIRED":
        if effective is None or verdict != VERDICT_ACCEPTED:
            raise FinalizationError("execution requires an accepted effective canonical")
        try:
            execution_record = run_receipts.read_attempt_receipt(
                run_root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED",
            )["record"]
            report = execution_record["payload"]
            resume_validation = run_receipts.read_resume_validation_if_present(
                run_root, attempt_id,
            )
        except (KeyError, TypeError, ValueError) as error:
            raise FinalizationError("authoritative execution receipt is unavailable") from error
        operational_reason = (
            resume_validation.get("reason_code")
            if isinstance(resume_validation, Mapping)
            and resume_validation.get("status") == "DRIFTED"
            else None
        )
        if (
            not isinstance(report, Mapping)
            or report.get("verdict") != verification
            or delta is None
            or execution_record.get("generated_delta_digest") != delta.get("digest")
        ):
            raise FinalizationError("execution result does not bind the generated delta")
        try:
            if verification == "UNKNOWN":
                execution_gate.from_mode_b("execution_journal", "record_execution_unknown")[0](run_root, attempt_id, str(execution_record["digest"]))
            run_journal.validate_execution_event_branch(
                run_journal.derive_state(run_root)["events"], attempt_id, verification,
                str(execution_record["digest"]),
            )
        except ValueError as error:
            raise FinalizationError(str(error)) from error
        execution = {
            "verification": verification,
            "execution_receipt_digest": execution_record["digest"],
        }
        automation = supplied.get("automation_artifact")
        autotest_review = supplied.get("autotest_review")
        if not isinstance(automation, Mapping) or not isinstance(autotest_review, Mapping):
            raise FinalizationError("durable execution trace sources are unavailable")
        try:
            projected = execution_gate.from_mode_b("execution_journal", "execution_trace_of")[0](run_root, attempt_id, (automation, autotest_review))
        except (KeyError, TypeError, ValueError) as error:
            raise FinalizationError("durable execution trace pair is unavailable") from error
        audit_payload = projected["audit"]
        execution_trace = {"applicability": "PRESENT", "trace_sha256": projected["trace_sha256"], "audit_valid": audit_payload.get("valid")}
        if verification == "UNKNOWN":
            unknown_evidence = str(execution_record["digest"])
        steps = [
            step
            for case in effective["document"].get("test_cases", [])
            if isinstance(case, Mapping)
            for step in case.get("steps", [])
            if isinstance(step, Mapping)
        ]
        manual_count = sum(step.get("manual_only") is True for step in steps)
        coverage = "MANUAL_ONLY" if steps and manual_count == len(steps) else "MIXED" if manual_count else "FULL"
        blocker_count = canonical_blocker_count(effective["document"])
        derived_acceptance_facts = {
            "canonical_schema_valid": True,
            "canonical_semantics_valid": True,
            "canonical_provenance_valid": True,
            "blocker_count": blocker_count,
            "trace_valid": audit_payload.get("valid") is True,
            "automation_accepted": True,
            "exact_target_pass": verification == "PASS" and report.get("evidence_authoritative") is True,
            "mixed_manual_traceable": coverage == "MIXED" and audit_payload.get("valid") is True,
            "operational_reliable": operational_reason is None,
        }
        if (
            facts.get("coverage") != coverage
            or (operational_reason is not None and facts.get("prior_stage_cause") != operational_reason)
            or any(
            facts.get(key) != value for key, value in derived_acceptance_facts.items()
            )
        ):
            raise FinalizationError("terminal acceptance facts do not bind durable trace evidence")
    elif facts.get("execution_applicability") != "NOT_APPLICABLE":
        raise FinalizationError("execution applicability is invalid")
    elif verification != "NOT_APPLICABLE":
        raise FinalizationError("pre-execution branch has an execution verdict")
    if effective is None and (
        delta is not None
        or facts.get("materialization_applicability") != "NOT_APPLICABLE"
        or facts.get("execution_applicability") != "NOT_APPLICABLE"
    ):
        raise FinalizationError("pre-effective branch cannot claim generated or execution evidence")
    stage_causes = list(supplied.get("stage_causes", []))
    prior_cause = facts.get("prior_stage_cause")
    if isinstance(prior_cause, str) and prior_cause not in stage_causes:
        stage_causes.append(prior_cause)
    if branch_cause is not None:
        stage_causes = [str(branch_cause)]
    branch = {
        "policy_profile": profile,
        "run_id": attempt["run_id"],
        "attempt_id": attempt_id,
        "canonical_digest": reviewer["canonical_digest"],
        "effective_canonical_digest": effective["document_digest"] if effective is not None else None,
        "reviewer": {
            key: reviewer[key]
            for key in (
                "digest", "session_complete", "authoritative_verdict",
                "authoritative_verdict_count", "pre_verdict_abort", "isolation", "self_accepted",
            )
            if key in reviewer
        },
        "execution_trace": execution_trace,
        "execution": execution,
        "resume_validation_digest": (
            resume_validation.get("digest") if isinstance(resume_validation, Mapping) else None
        ),
        "evidence": dict(supplied.get("evidence", {})),
        "stage_causes": stage_causes,
    }
    if isinstance(supplied.get("finalization_inputs"), Mapping):
        branch["finalization_inputs"] = dict(supplied["finalization_inputs"])
    return branch, unknown_evidence


def _check_finalization(root: Path, attempt_id: str, value: Mapping[str, Any]) -> None:
    """The section ``finalization``: the verification of the published pre-finalization trace, computed again."""
    pre_digest = value.get("pre_finalization_trace_digest")
    if not isinstance(pre_digest, str):
        raise ValueError("finalization receipt pre-trace binding is invalid")
    pre_trace = read_closure_artifact(
        root, attempt_id, "pre_finalization_trace", pre_digest,
    )
    try:
        resume_validation = read_resume_validation_if_present(
            root, attempt_id,
        )
        post_pretrace_digest = (
            resume_validation.get("digest")
            if isinstance(resume_validation, Mapping)
            and resume_validation.get("pre_finalization_trace_digest") == pre_digest
            else None
        )
        # what is checked comes from the published pre-trace, never from the value being checked
        expected = verify_finalization(finalization_verifier_inputs(pre_trace, post_pretrace_digest), pre_trace)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("finalization receipt verification is invalid") from error
    if expected != value:
        raise ValueError("finalization receipt verification is invalid")


def publish_closure_artifact(
    run_root: Path,
    attempt_id: str,
    kind: str,
    artifact: Mapping[str, Any],
) -> Mapping[str, Any]:
    """Publish, read back and bind one immutable pre-terminal closure file: the frozen pre-finalization trace, or the terminal file —
    the finalization, the result and the derived trace, each section sealed and checked by its own function, written in one."""
    project, root = _run_root(run_root)
    state = derive_state(root)
    attempt = next((item for item in state["attempts"] if item["attempt_id"] == attempt_id), None)
    if attempt is None or attempt["state"] == "TERMINAL" or kind not in _CLOSURE_KINDS:
        raise ValueError("invalid closure artifact attempt")
    value = dict(artifact)
    _check_own(attempt, value)
    digest = value["digest"]
    if kind == "pre_finalization_trace":
        _validate_schema("pre-finalization-trace.schema.json", value)
        _check_pre_finalization(root, state, attempt_id, value)
    else:
        _validate_schema("closure-terminal.schema.json", value)
        for name, schema in _SECTIONS.items():
            _check_own(attempt, value[name])
            _validate_schema(schema, value[name])
        _check_finalization(root, attempt_id, value["finalization"])
        _check_result(root, state, value["finalization"], value["result"])
        _check_derived_trace(root, attempt_id, value)
    target = _closure_target(root, attempt_id, kind, digest)
    try:
        record, created, identity = _publish(project, root, target, {key: item for key, item in value.items() if key != "digest"}, kind.replace("_", " "), return_created=True)
    except ValueError as error:
        if closure_file_lies(root, attempt_id, kind) and not is_published(root, attempt_id, kind):
            raise_unbound(root, target, error)
        raise
    if record != value:
        raise ValueError("closure artifact read-back mismatch")
    if read_confined_bytes(project, root, target) != _canonical_bytes(record):  # read back before its one event
        raise ValueError("closure artifact lost before publication binding")
    _bind_events(root, attempt_id, digest, kind=kind)
    if read_confined_bytes(project, root, target) != _canonical_bytes(record):
        raise ValueError("closure artifact lost after publication binding")
    return {"path": str(target.relative_to(root)).replace("\\", "/"), "bytes": _canonical_bytes(record), "record": record, "created": created, "installed_identity": identity}


@_closure_cached
def finalize_attempt(
    branch: Mapping[str, Any], delta: Mapping[str, Any] | None, *, project: Path, verification: str,
    facts: Mapping[str, Any], publish: Callable[[str, Mapping[str, Any]], Mapping[str, Any]] | None = None,
    read: Callable[[str, str], Mapping[str, Any]] | None = None,
    run_root: Path | None = None, until_pre_trace: bool = False,
) -> Mapping[str, Any]:
    """Close an attempt through injected durable callbacks, without executing tests; ``until_pre_trace``: stop once the
    pre-finalization trace of the run is published.

    `publish` and `read` are controller seams.  A durable terminal retry returns the same result and writes nothing; it reads the
    closure whole, and a damaged one refuses.
    """
    if run_root is not None:
        try:
            existing = run_closure.read_terminal_result(run_root, str(branch.get("attempt_id")))
        except KeyError:
            existing = None
        if existing is not None:
            closure = [run_closure.read_closure_artifact_if_present(run_root, str(branch.get("attempt_id")), kind)
                       for kind in ("pre_finalization_trace", "terminal")]
            if any(not isinstance(row, Mapping) for row in closure):
                raise FinalizationError("terminal retry closure is incomplete")
            return {"result": existing, "idempotent": True}
    elif read is not None:
        try:
            existing = read("terminal_result", str(branch.get("attempt_id")))
        except (KeyError, FileNotFoundError):
            existing = None
        if isinstance(existing, Mapping):
            return {"result": existing, "idempotent": True}
    unknown_evidence: str | None = None
    if run_root is not None:
        branch, unknown_evidence = _durable_branch(
            run_root, str(branch.get("attempt_id")), branch, delta, verification, facts
        )
    if delta is not None and run_root is None:
        raise FinalizationError("generated-delta closure requires a durable attempt")
    if delta is None and branch.get("policy_profile") == PROFILE_LOCAL_PILOT and not (
        verification == "NOT_APPLICABLE"
        and facts.get("materialization_applicability") == "NOT_APPLICABLE"
        and facts.get("execution_applicability") == "NOT_APPLICABLE"
        and facts.get("generated_required_count") == 0
    ):
        raise FinalizationError("local-pilot generated delta is missing outside a pre-execution branch")
    trace_binding = branch.get("execution_trace")
    trace_audit_valid = (
        verification != "PASS"
        or isinstance(trace_binding, Mapping) and trace_binding.get("audit_valid") is True
    )
    durable_dispositions = None
    if delta is not None and run_root is not None:
        if run_receipts.is_published(run_root, str(branch["attempt_id"]), "disposition-receipt"):
            try:
                durable_dispositions = run_receipts.read_attempt_receipt(
                    run_root, str(branch["attempt_id"]), "disposition-receipt", "ARTIFACT_PUBLISHED"
                )["record"]["payload"]
            except (KeyError, TypeError, ValueError) as error:
                raise FinalizationError("authoritative disposition receipt is unavailable") from error
    provisional = durable_dispositions
    if delta is not None and provisional is None:
        provisional = decide_dispositions(
            project,
            delta,
            verification,
            pre_trace_valid=trace_audit_valid,
            run_root=run_root,
            attempt_id=str(branch["attempt_id"]),
            execution_unknown_evidence_digest=unknown_evidence,
        )
    if run_root is not None and provisional is not None:
        if durable_dispositions is None:
            try:
                durable_dispositions = run_receipts.read_attempt_receipt(
                    run_root, str(branch["attempt_id"]), "disposition-receipt", "ARTIFACT_PUBLISHED"
                )["record"]["payload"]
            except (KeyError, TypeError, ValueError) as error:
                raise FinalizationError("authoritative disposition receipt is unavailable") from error
        dispositions = disposition_receipt(durable_dispositions, verification=verification)
    else:
        dispositions = disposition_receipt(provisional, verification=verification)
    proposed_pre_trace = build_pre_finalization_trace(branch, dispositions)
    if run_root is not None:
        pre_trace = run_closure.read_closure_artifact_if_present(
            run_root, str(branch["attempt_id"]), "pre_finalization_trace",
        )
        if pre_trace is None:
            pre_trace = publish_closure_artifact(
                run_root, str(branch["attempt_id"]), "pre_finalization_trace", proposed_pre_trace,
            )["record"]
    else:
        pre_trace = proposed_pre_trace
    if until_pre_trace:
        return {"pre_finalization_trace": pre_trace}
    verifier_inputs = finalization_verifier_inputs(
        pre_trace, branch.get("resume_validation_digest"),
    )
    if isinstance(branch.get("finalization_inputs"), Mapping):
        verifier_inputs.update(dict(branch["finalization_inputs"]))
    receipt = verify_finalization(verifier_inputs, pre_trace)
    if run_root is None and publish is not None:
        receipt = publish("finalization_receipt", receipt)
        if read is not None:
            receipt = read("finalization_receipt", str(receipt["digest"]))
    if facts.get("policy_profile") == PROFILE_LOCAL_PILOT and provisional is not None:
        rows = _files(provisional)
        materialized = sum(row.get("materialization") == "MATERIALIZED" for row in rows)
        retained = sum(row.get("disposition") == "RETAINED" for row in rows)
        if (facts.get("generated_required_count"), facts.get("generated_materialized_count"), facts.get("generated_retained_count")) != (len(rows), materialized, retained):
            raise FinalizationError("terminal generated-file counts do not bind dispositions")
    terminal_facts = dict(facts)
    if receipt.get("valid") is not True and terminal_facts.get("reason_code") not in {None, "FINALIZATION_INVALID"}:
        terminal_facts["reason_code"] = None
    result = publish_terminal_result(receipt, terminal_facts)
    closure = terminal_file(pre_trace, receipt, result)
    terminal_trace = closure["trace"]
    if run_root is not None:
        publish_closure_artifact(run_root, str(branch["attempt_id"]), "terminal", closure)  # published as these bytes or not at all
        run_journal.append_event(run_root, "ATTEMPT_TERMINAL", actor="controller", attempt_id=str(branch["attempt_id"]), artifact_digest=closure["digest"])
    elif publish is not None:
        result = publish("terminal_result", result)
        terminal_trace = publish("terminal_trace", terminal_trace)
        publish("terminal_event", _seal({"schema_version": "1.0.0", "attempt_id": result.get("attempt_id"), "terminal_result_digest": result["digest"]}))
    return {"dispositions": dispositions, "pre_finalization_trace": pre_trace, "finalization_receipt": receipt, "result": result, "terminal_trace": terminal_trace, "idempotent": False}


def finalize_durable_execution_attempt(
    run_root: Path,
    attempt_id: str,
) -> Mapping[str, Any]:
    """Close the public local-execution branch from durable evidence only."""
    with run_journal.closure_cache():  # one closure reads and validates each unchanged artifact once
        return _finalize_durable_execution_attempt(run_root, attempt_id)


def freeze_drift(run_root: Path, attempt_id: str, reason_code: str) -> None:
    """Record the drift an ``ingest`` found after the result was recorded.  A close cut after it wrote the disposition plan is completed
    first, up to the pre-finalization trace: the plan was computed without the drift, and a late drift follows it."""
    if run_receipts.receipt_target(run_root, attempt_id, "disposition-plan").exists() and not run_receipts.is_published(run_root, attempt_id, "pre_finalization_trace"):
        with run_journal.closure_cache():
            _finalize_durable_execution_attempt(run_root, attempt_id, until_pre_trace=True)
    execution_gate.from_mode_b("execution_journal", "publish_resume_validation")[0](run_root, attempt_id, reason_code)


def partial_delta(run_root: Path, attempt_id: str) -> Mapping[str, Any] | None:
    """The generated-delta of an attempt whose tests were written only in part (``materialize`` cleaned the files it wrote), else None."""
    try:
        delta = run_receipts.read_attempt_receipt(run_root, attempt_id, "generated-delta", "ARTIFACT_PUBLISHED")["record"]["delta"]
    except (KeyError, OSError, TypeError, ValueError):
        return None
    return delta if (delta.get("facts") or {}).get("reason_code") == "MATERIALIZATION_INCOMPLETE" else None


def _finalize_durable_execution_attempt(run_root: Path, attempt_id: str, until_pre_trace: bool = False) -> Mapping[str, Any]:
    try:
        existing = run_closure.read_terminal_result(run_root, attempt_id)
    except KeyError:
        existing = None
    if existing is not None:
        closed = finalize_attempt(
            {"attempt_id": attempt_id}, None,
            project=Path(run_root), verification=str(existing.get("verification")),
            facts={}, run_root=run_root,
        )
        return {**closed, "exit_code": run_store.exit_code(existing)}
    try:
        state = run_journal.derive_state(run_root)
        attempt = next(row for row in state["attempts"] if row["attempt_id"] == attempt_id)
        if attempt.get("policy_profile") != PROFILE_LOCAL_PILOT:
            raise ValueError("public execution closure requires local-pilot-v1")
        reviewer = accepted_set.terminal_reviewer_evidence(
            run_root, attempt_id,
        )
        effective = accepted_set.read_effective_canonical(
            run_root, attempt_id,
        )
        delta = run_receipts.read_attempt_receipt(
            run_root, attempt_id, "generated-delta", "ARTIFACT_PUBLISHED",
        )["record"]["delta"]
        execution_record = run_receipts.read_attempt_receipt(
            run_root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED",
        )["record"]
        execution_inputs = run_receipts.read_execution_inputs(
            run_root, attempt_id,
        )
        automation_artifact = execution_inputs["automation_artifact"]
        autotest_review = execution_inputs["autotest_review"]
        resume_validation = run_receipts.read_resume_validation_if_present(
            run_root, attempt_id,
        )
        operational_reason_code = (
            resume_validation.get("reason_code")
            if isinstance(resume_validation, Mapping)
            and resume_validation.get("status") == "DRIFTED"
            else None
        )
        report = execution_record["payload"]
        verification = report["verdict"]
        if verification not in {"PASS", "FAIL", "UNKNOWN", "NOT_RUNNABLE"}:
            raise ValueError("execution receipt has no terminal verification")
        if verification == "UNKNOWN":
            execution_gate.from_mode_b("execution_journal", "record_execution_unknown")[0](run_root, attempt_id, str(execution_record["digest"]))
        run_journal.validate_execution_event_branch(run_journal.derive_state(run_root)["events"], attempt_id, verification, str(execution_record["digest"]))
        audit = execution_gate.from_mode_b("execution_journal", "execution_trace_of")[0](run_root, attempt_id, (automation_artifact, autotest_review))["audit"]
        trace_valid = audit.get("valid") is True
        unknown_digest = str(execution_record["digest"]) if verification == "UNKNOWN" else None
        existing_plan = None
        if run_receipts.is_published(run_root, attempt_id, "disposition-plan"):
            existing_plan = run_receipts.read_attempt_receipt(run_root, attempt_id, "disposition-plan", "ARTIFACT_PUBLISHED")["record"]["payload"]
        if isinstance(existing_plan, Mapping):
            plan_rows = existing_plan.get("files")
            if not isinstance(plan_rows, list) or any(
                not isinstance(row, Mapping)
                or not isinstance(row.get("path"), str)
                or row.get("requested_disposition") not in _DISPOSITIONS
                for row in plan_rows
            ):
                raise ValueError("durable disposition plan is invalid")
            disposed = execution_gate.load_mode_b("generated_delta").apply_dispositions(
                Path(attempt["project"]), delta,
                {str(row["path"]): str(row["requested_disposition"]) for row in plan_rows},
                run_root=run_root, attempt_id=attempt_id, verification=verification,
                execution_unknown_evidence_digest=unknown_digest,
            )
        else:
            disposed = decide_dispositions(
                Path(attempt["project"]), delta, verification,
                pre_trace_valid=trace_valid and operational_reason_code is None,
                run_root=run_root, attempt_id=attempt_id,
                execution_unknown_evidence_digest=unknown_digest,
            )
    except (FinalizationError, run_receipts.ReceiptFileUnbound): raise  # noqa: E701 — their own words and way out (a conflict of the dispositions, a trace that cannot be built, a file of other bytes)
    except (KeyError, StopIteration, TypeError, ValueError, OSError) as error:  # a GeneratedDeltaError keeps «<code>: <message>», as in decide_dispositions
        raise FinalizationError(str(error) if isinstance(error, execution_gate.load_mode_b("generated_delta").GeneratedDeltaError) else "durable execution closure evidence is unavailable") from error

    steps = [
        step
        for case in effective["document"].get("test_cases", [])
        if isinstance(case, Mapping)
        for step in case.get("steps", [])
        if isinstance(step, Mapping)
    ]
    manual_count = sum(step.get("manual_only") is True for step in steps)
    coverage = "MANUAL_ONLY" if steps and manual_count == len(steps) else "MIXED" if manual_count else "FULL"
    blocker_count = canonical_blocker_count(effective["document"])
    files = _files(disposed)
    materialized_count = sum(row.get("materialization") == "MATERIALIZED" for row in files)
    retained_count = sum(row.get("disposition") == "RETAINED" for row in files)
    diagnostic_codes = [
        str(row["code"])
        for row in report.get("diagnostics", [])
        if isinstance(row, Mapping) and isinstance(row.get("code"), str)
    ]
    execution_stage_cause = {
        "PASS": "EXECUTION_COMPLETE",
        "FAIL": "EXECUTION_FAIL",
        "UNKNOWN": "EXECUTION_UNKNOWN",
        "NOT_RUNNABLE": diagnostic_codes[0] if diagnostic_codes else "EXECUTION_NOT_RUNNABLE",
    }[verification]
    prior_stage_cause = operational_reason_code or execution_stage_cause
    zero_collect = any(
        isinstance(row, Mapping) and row.get("kind") == "NO_TESTS_COLLECTED"
        for row in report.get("process_evidence", ())
    )
    reason_code = (
        "EXECUTION_UNKNOWN" if verification == "UNKNOWN"
        else "NO_TESTS_COLLECTED" if verification == "FAIL" and zero_collect
        else "BASELINE_INCOMPLETE" if "BASELINE_INCOMPLETE" in diagnostic_codes
        else operational_reason_code
    )
    # the cases with blockers stayed manual — a PASS of the rest is partial and never accepted as the whole
    partial_automation = (verification == "PASS" and reason_code is None
                          and bool(automation_artifact.get("artifacts", {}).get("excluded_cases")))
    if partial_automation:
        reason_code = "AUTOMATION_PARTIAL"
    partial_cases = verification == "PASS" and reason_code is None and _partial_acceptance(run_root, attempt_id, effective)  # the rest of the cases was accepted, not all
    if partial_cases:
        reason_code = "PARTIAL_ACCEPTED"
    facts = {
        "run_id": attempt["run_id"], "attempt_id": attempt_id, "attempt_state": "TERMINAL",
        "completion": "PARTIAL" if verification == "UNKNOWN" or partial_automation or partial_cases else "COMPLETE",
        "verification": verification, "coverage": coverage, "reason_code": reason_code,
        "canonical_schema_valid": True, "canonical_semantics_valid": True,
        "canonical_provenance_valid": True,
        "reviewer_session_complete": reviewer["session_complete"],
        "authoritative_verdict": reviewer["authoritative_verdict"],
        "authoritative_verdict_count": reviewer["authoritative_verdict_count"],
        "reviewer_pre_verdict_abort": reviewer["pre_verdict_abort"],
        "reviewer_isolation_state": reviewer["isolation"], "blocker_count": blocker_count, **_review_independence(reviewer),
        "trace_valid": trace_valid, "finalization_completed": True,
        "finalization_read_back": True, "finalization_valid": True,
        "materialization_applicability": "REQUIRED", "execution_applicability": "REQUIRED",
        "automation_accepted": True, "generated_required_count": len(files),
        "generated_materialized_count": materialized_count,
        "generated_retained_count": retained_count,
        "exact_target_pass": verification == "PASS" and report.get("evidence_authoritative") is True,
        "mixed_manual_traceable": coverage == "MIXED" and trace_valid,
        "operational_reliable": operational_reason_code is None,
        "prior_stage_cause": prior_stage_cause,
        "policy_profile": attempt["policy_profile"],
    }
    branch = {
        "run_id": attempt["run_id"], "attempt_id": attempt_id,
        "policy_profile": attempt["policy_profile"],
        "automation_artifact": dict(automation_artifact),
        "autotest_review": dict(autotest_review),
        "canonical_document": dict(effective["document"]),
        "stage_causes": [execution_stage_cause] + (
            [operational_reason_code]
            if operational_reason_code is not None and operational_reason_code != execution_stage_cause
            else []
        ),
        "evidence": {},
    }
    closed = finalize_attempt(
        branch, delta, project=Path(attempt["project"]), verification=verification,
        facts=facts, run_root=run_root, until_pre_trace=until_pre_trace,
    )
    return closed if until_pre_trace else {**closed, "exit_code": run_store.exit_code(closed["result"])}


def _coverage_and_blockers(document: Mapping[str, Any]) -> tuple[str, int]:
    steps = [
        step
        for case in document.get("test_cases", [])
        if isinstance(case, Mapping)
        for step in case.get("steps", [])
        if isinstance(step, Mapping)
    ]
    manual_count = sum(step.get("manual_only") is True for step in steps)
    coverage = "MANUAL_ONLY" if steps and manual_count == len(steps) else "MIXED" if manual_count else "FULL"
    return coverage, canonical_blocker_count(document)


def nothing_to_automate(effective: Mapping[str, Any] | None, answered: bool) -> bool:
    """No case has a step to automate and the generator has not answered — a reading of the document alone, with no chain and no precheck of ``materialize`` (the run of an older version that
    answered goes the way it went)."""
    return effective is not None and not answered and not automatable_cases(effective["document"])


def automation_outcome(run_root: Path, attempt_id: str, effective: Mapping[str, Any] | None) -> tuple[str, str | None]:
    """The automation outcome of a local-pilot attempt, read from the r1/r2 model stages (only reads); *effective* is its effective canonical, None where it is not there.

    ``("AUTOMATION_BLOCKED" | "AUTOMATION_REJECTED", None)`` — final, finish closes the attempt;
    ``("AUTOMATION_NOT_MATERIALIZABLE", "<materialize's refusal>")`` — final: the review accepted an automation materialize cannot write
    (the same checks materialize_delta makes before its first write);
    ``("ACCEPTED", None)`` — ingest closes it; ``("PENDING", "<stage>:rN")`` — the next model stage of the chain;
    ``("NOTHING_TO_AUTOMATE", None)`` — final: no case has a step to automate (every step manual, a blocker at the rest), the generator is not asked.
    BLOCKED is final only with blockers in the canonical (every revision must then be BLOCKED); without them it is an
    invalid answer that the review may still send to a correction.
    """
    stages = run_journal.model_lifecycle_projection(run_root, attempt_id)["stages"]
    canonical_blockers = _coverage_and_blockers(effective["document"])[1] if effective is not None else 0
    if nothing_to_automate(effective, "MODEL_RESPONSE_RECEIVED" in stages.get("tc-to-autotest:r1", {})):
        return "NOTHING_TO_AUTOMATE", None
    for revision in (1, 2):
        generator = stages.get(f"tc-to-autotest:r{revision}", {})
        if "CANDIDATE_PUBLISHED" not in generator:  # a response alone is a cut submit: its repeat writes the candidate
            return "PENDING", f"tc-to-autotest:r{revision}"
        generated = model_records.read_model_stage_artifact(
            run_root, attempt_id, f"tc-to-autotest:r{revision}", str(generator["MODEL_RESPONSE_RECEIVED"]["artifact_digest"]))["artifact"]
        status_blocked = generated["artifacts"].get("automation_status") == "BLOCKED"
        if status_blocked and canonical_blockers:
            return "AUTOMATION_BLOCKED", None
        reviewer = stages.get(f"autotest-reviewer:r{revision}", {})
        if "MODEL_RESPONSE_RECEIVED" not in reviewer:
            return "PENDING", f"autotest-reviewer:r{revision}"
        reviewed = model_records.read_model_stage_artifact(
            run_root, attempt_id, f"autotest-reviewer:r{revision}", str(reviewer["MODEL_RESPONSE_RECEIVED"]["artifact_digest"]))["artifact"]
        verdict = reviewed["artifacts"]["autotest_review"]["verdict"]
        if verdict == "ПРИНЯТО":
            # GENERATED over canonical blockers is valid only with the blocked cases excluded (the validator
            # checked the list against the canon before the answer was written)
            partial = generated["artifacts"].get("excluded_cases") is not None
            if status_blocked or (canonical_blockers and not partial):
                # materialize does not write it: BLOCKED is not directly runnable, GENERATED over canonical blockers is invalid.
                return "AUTOMATION_BLOCKED", None
            refusal = execution_gate.load_mode_b("generated_delta").materialization_refusal(run_root, attempt_id)
            return ("AUTOMATION_NOT_MATERIALIZABLE", refusal) if refusal is not None else (VERDICT_ACCEPTED, None)
        taken = revision == 1 and verdict == "ТРЕБУЕТ ДОРАБОТКИ" and "MODEL_REQUESTED" in stages.get("tc-to-autotest:r2", {})  # V7e: the one correction was taken
        if verdict != "AUTO_FIX_APPLIED" and not taken:
            return "AUTOMATION_REJECTED", None
    return "AUTOMATION_REJECTED", None


def correction_offered(run_root: Path, attempt_id: str) -> bool:
    """The review of r1 said ``ТРЕБУЕТ ДОРАБОТКИ`` and r2 is not requested: the agent may take the one correction or ``finish`` (the outcome stays REJECTED until it does)."""
    stages = run_journal.model_lifecycle_projection(run_root, attempt_id)["stages"]
    answered = stages.get("autotest-reviewer:r1", {}).get("MODEL_RESPONSE_RECEIVED")
    if answered is None or "MODEL_REQUESTED" in stages.get("tc-to-autotest:r2", {}):
        return False
    reviewed = model_records.read_model_stage_artifact(run_root, attempt_id, "autotest-reviewer:r1", str(answered["artifact_digest"]))["artifact"]
    return reviewed["artifacts"]["autotest_review"]["verdict"] == "ТРЕБУЕТ ДОРАБОТКИ"


def repair_offered(run_root: Path, attempt_id: str) -> bool:
    """The two stages of the repair may be asked (step 3a): the circle is on, the attempt is open with the result of its first run recorded, and the input of the repair is published
    — all read from the journal.  The one place that reads the switch (``repair_circle.REPAIR_OFFERED``): a test flips that one name."""
    if not execution_gate.execution_available() or not execution_gate.from_mode_b("repair_circle", "REPAIR_OFFERED")[0]:
        return False
    from tools.run_journal import derive_state  # read from the file that owns it (the refs of the facade only fall)
    from tools.run_receipts import publication_in  # the same: the publication of a receipt in the journal

    state = derive_state(run_root)
    attempt = next((row for row in state["attempts"] if row["attempt_id"] == attempt_id), None)
    return (attempt is not None and attempt["state"] != "TERMINAL" and publication_in(state, attempt_id, "repair-input") is not None
            and any(event["event_type"] == "EXECUTION_STARTED" and event.get("attempt_id") == attempt_id for event in state["events"]))


# the closed list of `finish --abandon` codes and the state each one closes
ABANDON_CODES = ("STAGE_RETRY_EXHAUSTED", "ASSEMBLY_INVALID", "AUTOMATION_NOT_MATERIALIZABLE")
_PENDING_ABANDON = ("STAGE_RETRY_EXHAUSTED", "ASSEMBLY_INVALID")


def _abandon_command(code: str) -> str:
    return f"python -m tools.run_pipeline finish --project <project> --run <run_id> --abandon {code}"


def _accepted_unprepared(run_root: Path, attempt_id: str) -> bool:
    """Materialize began to prepare the accepted automation (inputs published) and wrote nothing into the project."""
    root = Path(run_root)
    written = any(run_receipts.receipt_target(root, attempt_id, kind).exists()  # a file of what went into the project closes this way out, published or not
                  for kind in ("materialization-ownership", "generated-delta"))
    return run_receipts.is_published(root, attempt_id, "execution-inputs") and not written


def _automation_refusal(run_root: Path, attempt_id: str, effective: Mapping[str, Any] | None, abandon: str | None = None) -> str:
    """AUTOMATION_BLOCKED or AUTOMATION_REJECTED; any unfinished or runnable chain is not a no-execution closing point.

    ``abandon`` is the agent's decision that the chain cannot go on; the code closes with it only where no
    other command closes the attempt — an unfinished chain, or an accepted one materialize failed to prepare."""
    outcome, stage = automation_outcome(run_root, attempt_id, effective)
    if outcome == VERDICT_ACCEPTED:
        if abandon == "AUTOMATION_NOT_MATERIALIZABLE" and _accepted_unprepared(run_root, attempt_id):
            return abandon
        if is_published(run_root, attempt_id, "generated-delta"):  # materialize is done (a part of it closes by the delta, above): saying it again was a circle
            raise FinalizationError("FINISH_FACT_UNDETERMINED: тесты уже разложены в проект, а отчётов сборки ещё нет — попытку закрывает ingest",
                                    fix="покажи человеку обе формы команды из ответа materialize (command_text и command_text_powershell; повторный materialize напечатает их снова) — тесты запускает он, не агент; "
                                        "когда скажет, что запустил, прими отчёты: python -m tools.run_pipeline ingest --project <project> --run <run_id>; finish — только после ingest")
        raise FinalizationError("FINISH_FACT_UNDETERMINED: автоматизация принята — тесты кладёт materialize, попытку закрывает ingest",
                                fix="python -m tools.run_pipeline materialize --project <project> --run <run_id>; если materialize отказал из-за среды запуска, человек возвращает её (агент ничего не ставит); если не может — "
                                    "новый прогон: scan с теми же --module, --docs, --profile и флагом --new-run")
    if outcome == "PENDING":
        if abandon in _PENDING_ABANDON:
            return str(abandon)
        name, revision = str(stage).split(":")
        what = "следующая ревизия" if name == "tc-to-autotest" else "ревью ревизии"
        raise FinalizationError(f"FINISH_FACT_UNDETERMINED: автоматизация не закончена: {what} {revision} ({name})",
                                fix=f"следующий шаг — {stage}; после принятого ревью попытку закрывает ingest (после materialize), после отказа — finish; "
                                    f"единственный повтор стадии {stage} исчерпан — {_abandon_command('STAGE_RETRY_EXHAUSTED')}; "
                                    f"сборка или публикация ревизии падает после записанных ответов — {_abandon_command('ASSEMBLY_INVALID')}")
    if abandon is not None:
        raise FinalizationError(f"ABANDON_NOT_NEEDED: автоматизация уже закончена ({outcome}) — попытку закрывает finish без --abandon",
                                fix="python -m tools.run_pipeline finish --project <project> --run <run_id>")
    return outcome


def automation_split(run_root: Path, attempt_id: str) -> dict[str, Any] | None:
    """The automated and the manual cases of a partial automation (only reads); None when nothing is excluded."""
    if not execution_gate.mode_b_available():
        return None  # a delivery of cases has no automation to split
    inputs = execution_gate.load_mode_b("generated_delta").journal_automation(run_root, attempt_id)
    if inputs is None or not inputs["automation"]["artifacts"].get("excluded_cases"):
        return None
    return split_cases(accepted_set.read_effective_canonical(run_root, attempt_id)["document"], inputs["automation"])


def split_cases(document: Mapping[str, Any], automation: Mapping[str, Any]) -> dict[str, Any]:
    """The automated cases are those the automation relates code to; every other case is manual (N + K = M), with its
    reason: the codes of its canonical blockers (``blocked_cases`` — the same reading as ``blocker_count`` and the
    validator's check of ``excluded_cases``), or ``manual_only`` for a case of manual-only steps."""
    from tools.canonical_document import blocked_cases

    related = {str(row["case_id"]) for row in automation["artifacts"]["implementation_relations"]}
    order = [str(case["case_id"]) for case in document["test_cases"]]
    blocked = {str(row["case_id"]): row for row in blocked_cases(document)}
    automated = [case_id for case_id in order if case_id in related]
    manual = [blocked.get(case_id) or {"case_id": case_id, "steps": [{"step_id": str(step["step_id"]), "codes": ["manual_only"]}
                                                                      for step in case["steps"] if step.get("manual_only")]}
              for case_id, case in zip(order, document["test_cases"]) if case_id not in related]
    reasons = "; ".join(f"{row['case_id']} — {', '.join(dict.fromkeys(code for step in row['steps'] for code in step['codes']))}" for row in manual)
    return {"automated": automated, "manual": manual, "total": len(order),
            "summary": f"автоматизировано {len(automated)} из {len(order)} кейсов, вручную {len(manual)}: {reasons}"}


def automation_next(run_root: Path, attempt_id: str) -> tuple[str, str | None]:
    """The automation outcome of the attempt with the blockers of its effective canonical (only reads)."""
    return automation_outcome(run_root, attempt_id, accepted_set.read_effective_canonical_if_present(run_root, attempt_id))


NEW_RUN_FIX = "новый прогон: scan с теми же --module, --docs, --profile и флагом --new-run"
_REWORK_FIX = ("доработка кейсов ждёт своих шагов, а автоматизация ещё не начиналась — finish сейчас не закроет прогон и ничего не публикует: следующий шаг назовёт run_pipeline status "
               "(prepare tc-generator:rework-1 или ревью доработки); отменить доработку — python -m tools.api submit --run-root <run> --stage tc-generator:rework-1 --abort REWORK_UNUSABLE "
               "(у ревью доработки — --stage tc-reviewer:rework-1 --abort REVIEW_UNUSABLE); после отмены следующий шаг назовёт status")


def _rework_waits(run_root: Path, attempt_id: str) -> bool:
    return model_records.rework_round_if_present(run_root, attempt_id) is not None and accepted_set.read_effective_canonical_if_present(run_root, attempt_id) is None


def finish_refusal(run_root: Path, attempt_id: str, abandon: str | None = None) -> None:
    """Raises where ``finish`` cannot close this open attempt, decided by the journal and before anything is written (only reads).

    A receipt the journal bound that no file carries is not a basis for a closing result (``EVIDENCE_UNVERIFIED``).  A rework that waits for its
    steps is published and closed by finish, so what the attempt closes with is judged first: a cases-only run closes (``--abandon`` is not needed), a run
    with an automation still to come does not."""
    state = run_journal.derive_state(run_root)
    if run_receipts.lost_attempt_receipts(run_root, state, attempt_id):
        raise FinalizationError("EVIDENCE_UNVERIFIED: журнал связывает квитанцию попытки, а файла нет — решение по файлам прогона не принимается", fix=NEW_RUN_FIX)
    if not _rework_waits(run_root, attempt_id):
        return
    if next(row for row in state["attempts"] if row["attempt_id"] == attempt_id)["policy_profile"] == PROFILE_CASES_ONLY:
        if abandon is not None:
            raise FinalizationError("ABANDON_NOT_NEEDED: попытку закрывает finish без --abandon (доработка будет закрыта как незавершённая)",
                                    fix="python -m tools.run_pipeline finish --project <project> --run <run_id>")
        return
    try:
        _automation_refusal(run_root, attempt_id, None, abandon)
    except FinalizationError as error:
        raise FinalizationError("FINISH_FACT_UNDETERMINED: доработка кейсов не закончена, автоматизация не начиналась", fix=_REWORK_FIX) from error


def _result_recorded(run_root: Path, attempt_id: str) -> bool:
    """The attempt is open, and the journal binds the receipt of its result: ``finish`` closes it by that result (it does not read the state of the automation then)."""
    from tools.run_journal import derive_state  # read from the file that owns it (the refs of the facade only fall)
    from tools.run_receipts import read_attempt_receipt  # the same: the receipt of the result is read from its owner

    try:
        row = next(row for row in derive_state(run_root)["attempts"] if row["attempt_id"] == attempt_id)
        read_attempt_receipt(run_root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED")
    except (KeyError, StopIteration, TypeError, ValueError, OSError):
        return False
    return row["state"] != "TERMINAL"


def finish_closes(run_root: Path, attempt_id: str) -> bool:
    """Would ``finish`` close this attempt now — the same reading as finish (``finish_refusal``), without writing.  An attempt whose result is recorded and not closed (an
    ``ingest`` that was cut, or that left the attempt open for the repair) is closed by ``finish`` by the result."""
    if _result_recorded(run_root, attempt_id):
        return True
    try:
        finish_refusal(run_root, attempt_id)
        if not _rework_waits(run_root, attempt_id):
            _durable_branch_facts(run_root, attempt_id)
    except (FinalizationError, KeyError, StopIteration, TypeError, ValueError, OSError):
        return False
    return True


# the ways out of an attempt finish cannot close yet; each names its exact abort code
# ``finish`` puts the command of ``status`` in place of it (``run_pipeline._review_step_fix``); these words stand where status names none: no abort to take as written
_OPEN_REVIEW_FIX = ("ревью кейсов ещё не закончено — ничего не отменяй, отмена выбрасывает проверку: выполни next_command из run_pipeline status и после него снова finish; "
                    "отмена (submit --abort) — только когда эту команду называет status")
# select checks the decision before it closes the ledger, so a closed session without an effective document is
# an interrupted select — the same session and answer again is safe
_UNSELECTED_FIX = ("ревью кейсов приняло документ, но effective canonical не выбран: повтори python -m tools.api submit "
                   "--run-root <run> --stage tc-reviewer:canonical (слот ответа тот же) — "
                   "сессия закрыта с тем же ответом, повтор безопасен затем finish; "
                   "submit отказывает и после повтора — прогон оставь, scan с --new-run начнёт новый")


def finalize_durable_branch_attempt(run_root: Path, attempt_id: str, abandon: str | None = None) -> Mapping[str, Any]:
    """Close an attempt that ran no tests, from durable evidence only — the facts the agent used to assemble.

    Branches: an accepted cases-only canonical, and an early negative outcome of the canonical review (rework or a
    reviewer abort).  Any other state is not a closing point yet, and the error names the missing fact instead of a guess.
    """
    with run_journal.closure_cache():
        return _finalize_durable_branch_attempt(run_root, attempt_id, abandon)


def _abandon_not_needed(reason_code: str | None) -> FinalizationError:
    """The refusal of ``--abandon`` where the attempt closes with another outcome (the closing the facts or the published file give) — one text."""
    return FinalizationError(f"ABANDON_NOT_NEEDED: попытку закрывает finish без --abandon ({reason_code or 'COMPLETE'})",
                             fix="python -m tools.run_pipeline finish --project <project> --run <run_id>")


def _finalize_durable_branch_attempt(run_root: Path, attempt_id: str, abandon: str | None = None) -> Mapping[str, Any]:
    try:
        existing = run_closure.read_terminal_result(run_root, attempt_id)
    except KeyError:
        existing = None
    if existing is None and (published := run_closure.read_closure_artifact_if_present(run_root, attempt_id, "terminal")) is not None:
        # a finish cut after the terminal file was published: the published closure decides the outcome, not the flag of this command
        code = published["result"].get("reason_code")
        if abandon is not None and code != abandon:
            raise _abandon_not_needed(code)
        run_journal.append_event(run_root, "ATTEMPT_TERMINAL", actor="controller", attempt_id=attempt_id, artifact_digest=published["digest"])
        existing = run_closure.read_terminal_result(run_root, attempt_id)
    if existing is not None:
        closed = finalize_attempt({"attempt_id": attempt_id}, None, project=Path(run_root), verification=str(existing.get("verification")),
                                  facts={}, run_root=run_root)
        return {**closed, "exit_code": run_store.exit_code(existing)}
    attempt, branch, facts = _durable_branch_facts(run_root, attempt_id, abandon)
    closed = finalize_attempt(branch, partial_delta(run_root, attempt_id), project=Path(attempt["project"]), verification="NOT_APPLICABLE", facts=facts, run_root=run_root)
    return {**closed, "exit_code": run_store.exit_code(closed["result"])}


_SELECT_FIX = ("сначала закрой ревью выбором: python -m tools.api submit --run-root <run> --stage tc-reviewer:canonical "
               "(ответ ревьюера лежит в слоте, сессию и входы пакета он берёт из журнала); "
               "затем снова finish")


def _reviewer_answer(run_root: Path, attempt_id: str) -> str | None:
    """The stored answer of tc-reviewer:canonical when the reviewer has answered (its file, for --review), else None."""
    try:
        events = [event for event in run_journal.derive_state(run_root)["events"] if event.get("attempt_id") == attempt_id
                  and event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == "tc-reviewer:canonical"]
    except (KeyError, OSError, TypeError, ValueError):
        return None
    if not events:
        return None
    return str(Path(run_root).resolve() / "model-stage-artifacts" / attempt_id / (str(events[-1]["artifact_digest"]).removeprefix("sha256:") + ".json"))


def _durable_branch_facts(run_root: Path, attempt_id: str, abandon: str | None = None) -> tuple[Mapping[str, Any], dict[str, Any], dict[str, Any]]:
    """``(attempt, branch, facts)`` of a closing point without tests, or FinalizationError naming the missing fact; only reads.

    ``abandon`` (one of ABANDON_CODES) closes an automation chain that cannot go on — the same branch as a refused
    automation; everywhere else it is refused with the command that closes or continues the attempt."""
    if abandon is not None and abandon not in ABANDON_CODES:
        raise FinalizationError(f"ABANDON_CODE_INVALID: one of {list(ABANDON_CODES)}")
    try:
        state = run_journal.derive_state(run_root)
        attempt = next(row for row in state["attempts"] if row["attempt_id"] == attempt_id)
        reviewer = accepted_set.terminal_reviewer_evidence(run_root, attempt_id)
        effective = accepted_set.read_effective_canonical_if_present(run_root, attempt_id)
    except (KeyError, StopIteration, TypeError, ValueError) as error:
        answered = _reviewer_answer(run_root, attempt_id)
        if answered is not None:  # the reviewer answered, the selection is the missing step — say so, with its command
            raise FinalizationError(f"FINISH_FACT_UNDETERMINED: ревью кейсов ответило, но выбор (submit) не выполнен ({error})",
                                    fix=_SELECT_FIX.format(review=answered)) from error
        raise FinalizationError(f"FINISH_FACT_UNDETERMINED: the canonical review of the attempt is not closed yet ({error})",
                                fix=_OPEN_REVIEW_FIX) from error
    profile = str(attempt["policy_profile"])
    verdict = reviewer["authoritative_verdict"]
    base = {
        "run_id": attempt["run_id"], "attempt_id": attempt_id, "attempt_state": "TERMINAL", "policy_profile": profile,
        "canonical_schema_valid": True, "canonical_semantics_valid": True, "canonical_provenance_valid": True,
        "reviewer_session_complete": reviewer["session_complete"], "authoritative_verdict": verdict,
        "authoritative_verdict_count": reviewer["authoritative_verdict_count"],
        "reviewer_pre_verdict_abort": reviewer["pre_verdict_abort"], "reviewer_isolation_state": reviewer["isolation"],
        **_review_independence(reviewer),
        "trace_valid": True, "finalization_completed": True, "finalization_read_back": True, "finalization_valid": True,
        "materialization_applicability": "NOT_APPLICABLE", "execution_applicability": "NOT_APPLICABLE",
        "automation_accepted": False, "generated_required_count": 0, "generated_materialized_count": 0,
        "generated_retained_count": 0, "exact_target_pass": False, "operational_reliable": True,
    }
    if effective is not None:
        coverage, blockers = _coverage_and_blockers(effective["document"])
        if profile == PROFILE_CASES_ONLY:
            partial = _partial_acceptance(run_root, attempt_id, effective)
            cause = "PARTIAL_ACCEPTED" if partial else "CANONICAL_COMPLETE"
            facts = {**base, "completion": "PARTIAL" if partial else "COMPLETE", "verification": "NOT_APPLICABLE", "coverage": coverage,
                     "reason_code": cause if partial else None, "blocker_count": blockers, "mixed_manual_traceable": coverage == "MIXED", "prior_stage_cause": cause}
            causes = [cause]
        else:
            delta = partial_delta(run_root, attempt_id)  # the tests were written in part: the attempt is closed by the plan that cleaned them
            refusal = "MATERIALIZATION_INCOMPLETE" if delta else _automation_refusal(run_root, attempt_id, effective, abandon)
            facts = {**base, "completion": "PARTIAL", "verification": "NOT_APPLICABLE", "coverage": coverage, "reason_code": refusal,
                     "blocker_count": blockers, "mixed_manual_traceable": False, "prior_stage_cause": refusal}
            if delta:
                facts.update(materialization_applicability="REQUIRED", automation_accepted=True, generated_required_count=len(_files(delta)),
                             generated_materialized_count=sum(row.get("materialization") == "MATERIALIZED" for row in _files(delta)))
            causes = [refusal]
        branch = {"run_id": attempt["run_id"], "attempt_id": attempt_id, "policy_profile": profile,
                  "canonical_document": dict(effective["document"]), "stage_causes": causes, "evidence": {}}
    else:
        cause = "REWORK" if verdict == VERDICT_REJECTED else reviewer.get("abort_reason")
        if cause is None and verdict == VERDICT_ACCEPTED and not effective_canonical_required(reviewer):
            # selection refused an unisolated review and the run did not admit SELF.
            cause = "INDEPENDENCE_UNVERIFIED"
        if cause is None:
            raise FinalizationError("FINISH_FACT_UNDETERMINED: the review neither selected an effective canonical nor ended in rework "
                                    f"or an abort (verdict {verdict}, isolation {reviewer['isolation']})", fix=_UNSELECTED_FIX)
        facts = {**base, "completion": "PARTIAL", "verification": "NOT_APPLICABLE", "coverage": None, "reason_code": cause,
                 "blocker_count": 0, "mixed_manual_traceable": False, "prior_stage_cause": cause}
        branch = {"attempt_id": attempt_id, "evidence": {}, "stage_causes": [cause]}
    if abandon is not None and facts["reason_code"] != abandon:
        raise _abandon_not_needed(facts["reason_code"])
    return attempt, branch, facts


# Public names for the execution files: the same objects under names without an underscore; a rename of the private name is then
# a rename here, in one place.
accepted_unprepared = _accepted_unprepared
