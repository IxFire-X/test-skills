"""The accepted set of an attempt as the journal holds it, read only: the effective canonical document (``read_effective_canonical``) and what the closed session of
the reviewer proves (``terminal_reviewer_evidence``: it reads the answer of the reviewer, which the journal does not know).

Not here: the publication of the set, the check of its receipt and the words of why there is none — ``effective_canonical``, above this module.
``pilot_state`` serves these names to its callers (the facade of the cut)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from tools.confined_output import OutputConfinementError, read_confined_bytes
from tools.review_ledger import (
    read_reviewer_session_ledger_with_state as _read_reviewer_session_ledger_with_state, reviewer_lifecycle_projection, self_review_accepted_at as _self_review_accepted_at,
)
from tools.run_journal import closure_cached, derive_state
from tools.run_receipts import read_attempt_receipt_with_state as _read_attempt_receipt_with_state, receipt_target as _receipt_target
from tools.run_store import run_root_of as _run_root


def _terminal_reviewer_evidence_with_state(
    project: Path,
    root: Path,
    state: Mapping[str, Any],
    attempt_id: str,
) -> Mapping[str, Any]:
    ledger = _read_reviewer_session_ledger_with_state(
        project, root, state, attempt_id,
    )
    boundary = _read_attempt_receipt_with_state(
        project, root, state, attempt_id,
        "reviewer-session-boundary", "ARTIFACT_PUBLISHED",
    )["record"]
    lifecycle = reviewer_lifecycle_projection(ledger)
    if lifecycle["waiting"]:
        raise ValueError("reviewer terminal evidence is invalid")
    isolation = ledger.get("host_isolation")
    verified = bool(
        isinstance(isolation, Mapping)
        and isolation.get("fresh_context") is True
        and isolation.get("distinct_invocations") is True
        and isolation.get("role_policy") == "canonical-reviewer-v1"
    )
    if verified:  # a reviewer who names the generator's control word saw its task: SELF, the same rule as the one of ``submit`` (``codeword_state`` is the one owner)
        from tools.model_records import as_recorded
        from tools.review_canaries import codeword_state, recorded_answer

        with as_recorded(root):  # the evidence is a fact of the journal: a file of the project edited since is no part of it (the answer was checked against the files when it was written)
            verified = codeword_state(root, attempt_id, recorded_answer(root, attempt_id)) != "named"
    evidence = {
        "canonical_digest": boundary["canonical_branch_digest"],
        "digest": ledger["digest"],
        **{key: lifecycle[key] for key in (
            "session_complete", "authoritative_verdict", "authoritative_verdict_count",
            "pre_verdict_abort", "abort_reason",
        )},
        "isolation": "verified" if verified else "independence_unverified",
    }
    if not verified and _self_review_accepted_at(project, root, state):
        evidence["self_accepted"] = True
    return evidence


def terminal_reviewer_evidence(
    run_root: Path,
    attempt_id: str,
) -> Mapping[str, Any]:
    """Derive terminal reviewer cardinality and isolation from the durable ledger."""
    project, root = _run_root(run_root)
    return _terminal_reviewer_evidence_with_state(
        project, root, derive_state(root), attempt_id,
    )


def _read_effective_canonical_with_state(
    project: Path,
    root: Path,
    state: Mapping[str, Any],
    attempt_id: str,
) -> Mapping[str, Any]:
    return _read_attempt_receipt_with_state(  # bound by its one publication of this kind (the journal allows no second)
        project, root, state, attempt_id,
        "effective-canonical", "ARTIFACT_PUBLISHED",
    )["record"]


@closure_cached
def read_effective_canonical(
    run_root: Path,
    attempt_id: str,
) -> Mapping[str, Any]:
    """Return only the fixed attempt-owned effective selection after read-back."""
    project, root = _run_root(run_root)
    return _read_effective_canonical_with_state(
        project, root, derive_state(root), attempt_id,
    )


def read_effective_canonical_if_present(
    run_root: Path,
    attempt_id: str,
) -> Mapping[str, Any] | None:
    """Return the fixed selection only when its durable slot exists."""
    project, root = _run_root(run_root)
    target = _receipt_target(root, attempt_id, "effective-canonical")
    try:
        raw = read_confined_bytes(project, root, target)
    except OutputConfinementError as error:
        raise ValueError("unsafe effective-canonical path") from error
    if raw is None:
        return None
    return read_effective_canonical(root, attempt_id)


# public names of the same objects: what the modules above and ``pilot_state``'s callers take from here (П1 of the cut
# of v0.8)
read_effective_canonical_with_state = _read_effective_canonical_with_state
terminal_reviewer_evidence_with_state = _terminal_reviewer_evidence_with_state
