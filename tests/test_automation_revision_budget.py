from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tests.helpers import build_phase_two_baseline
from tests.spine_helpers import run_phase_one_spine
from tests.test_generated_delta import _effective_bundle, _effective_bundle_digest, _published_reviewer_ledger
from tests.helpers_canon import automated_document
from tests.helpers_mode_b import automation, host_evidence, durable_boundary, review, codes
from tests.helpers_run import json_digest as _digest
from tools.automation_validation import automation_sha256, autotest_review_sha256, validate_accepted_autotest_review
from tools.automation_validation import validate_automation_artifact, validate_automation_revision_chain
from tools.pilot_state import append_event, open_automation_review_boundary, publish_effective_canonical
from tools.pilot_state import publish_model_request, publish_model_stage_artifact
from tools.schema_validation import schema_diagnostics

PACK_ROOT = Path(__file__).resolve().parents[1]  # V0 (A6-3): the package, not the directory the run started in


def test_accepts_initial_and_one_complete_controller_bound_correction(tmp_path: Path) -> None:
    document = automated_document()
    bundle_digest = _effective_bundle_digest(document)
    first = automation(document, effective_bundle_receipt_digest=bundle_digest)
    first_evidence = host_evidence("session-1")
    run_root, attempt_id, first_boundary = durable_boundary(tmp_path, first, "session-1", first_evidence, policy_profile="local-pilot-v1", document=document)
    first_review = review(document, first, first_boundary, "AUTO_FIX_APPLIED", session_id="session-1")
    # FaT-RQ: r2 is the next stage only after the r1 review is in the journal

    append_event(run_root, "REVIEW_REQUESTED", actor="controller", attempt_id=attempt_id, stage_instance_id="autotest-reviewer:r1",
                 artifact_digest=automation_sha256(first))
    publish_model_request(run_root, attempt_id, "autotest-reviewer:r1", model_id="model-review", invocation_id="reviewer-1",
                          input_digests=[first_boundary["automation_digest"], first_boundary["digest"]])
    publish_model_stage_artifact(run_root, attempt_id, "autotest-reviewer:r1", first_review)
    second_evidence = host_evidence("session-2")
    second = automation(document, 2, predecessor=automation_sha256(first), correction_review=autotest_review_sha256(first_review), effective_bundle_receipt_digest=bundle_digest)
    _run_root, _attempt_id, second_boundary = durable_boundary(tmp_path, second, "session-2", second_evidence, run_root=run_root, attempt_id=attempt_id, reviewer="reviewer-2", document=document)
    second_review = review(document, second, second_boundary, "ПРИНЯТО", session_id="session-2")

    assert validate_automation_revision_chain([first, second], [first_review, second_review], document, host_isolation_receipts=[first_boundary, second_boundary], run_root=run_root, attempt_id=attempt_id) == []
    assert validate_accepted_autotest_review(second_review, second, document, host_isolation_receipt=second_boundary, run_root=run_root, attempt_id=attempt_id) == []


def test_rejects_third_review_but_allows_completed_pre_execution_correction_after_later_fail() -> None:
    document = automated_document()
    first = automation(document)
    first_evidence = host_evidence("session-1")
    first_review = review(document, first, first_evidence, "AUTO_FIX_APPLIED", session_id="session-1")
    second_evidence = host_evidence("session-2", reviewer="reviewer-2")
    second = automation(document, 2, predecessor=automation_sha256(first), correction_review=autotest_review_sha256(first_review))
    second_review = review(document, second, second_evidence, "AUTO_FIX_APPLIED", session_id="session-2")
    third = automation(document, 3, predecessor=automation_sha256(second), correction_review=autotest_review_sha256(second_review))
    third_evidence = host_evidence("session-3", reviewer="reviewer-3")
    third_review = review(document, third, third_evidence, "ПРИНЯТО", session_id="session-3")

    assert "AUTOMATION_REVISION_BUDGET" in codes(validate_automation_revision_chain([first, second, third], [first_review, second_review, third_review], document, host_isolation_receipts=[first_evidence, second_evidence, third_evidence]))
    assert "AUTOMATION_RUNTIME_FAIL_REGENERATION" not in codes(validate_automation_revision_chain([first, second], [first_review, second_review], document, host_isolation_receipts=[first_evidence, second_evidence], runtime_verdict="FAIL"))


def test_rejects_partial_or_unbound_correction_and_missing_review_coverage() -> None:
    document = automated_document()
    first = automation(document)
    first_evidence = host_evidence("session-1")
    first_review = review(document, first, first_evidence, "AUTO_FIX_APPLIED", session_id="session-1")
    second_evidence = host_evidence("session-2", reviewer="reviewer-2")
    second = automation(document, 2, predecessor="sha256:" + "0" * 64, correction_review=autotest_review_sha256(first_review))
    second["artifacts"]["implementation_relations"].pop()
    second_review = review(document, second, second_evidence, "ПРИНЯТО", session_id="session-2")
    chain_codes = codes(validate_automation_revision_chain([first, second], [first_review, second_review], document, host_isolation_receipts=[first_evidence, second_evidence]))
    assert {"AUTOMATION_CORRECTION_PREDECESSOR", "AUTOMATION_MISSING_ASSERTION_COVERAGE"} <= chain_codes

    accepted = review(document, first, first_evidence, "ПРИНЯТО", session_id="session-1")
    accepted["artifacts"]["autotest_review"]["reviewed_files"] = []
    accepted["artifacts"]["autotest_review"]["reviewed_symbol_pairs"] = []
    accepted["artifacts"]["autotest_review"]["reviewed_relations_sha256"] = "sha256:" + "f" * 64
    coverage_codes = codes(validate_accepted_autotest_review(accepted, first, document, host_isolation_receipt=first_evidence))
    assert {"AUTOTEST_REVIEW_FILE_COVERAGE", "AUTOTEST_REVIEW_COVERAGE", "AUTOTEST_REVIEW_RELATION_COVERAGE"} <= coverage_codes


def test_rejects_self_attested_isolation_and_v5_schema_requires_bound_revision_fields() -> None:
    document = automated_document()
    artifact = automation(document)
    evidence = host_evidence("session-1")
    accepted = review(document, artifact, evidence, "ПРИНЯТО", session_id="session-1")
    assert "AUTOTEST_REVIEW_ISOLATION" in codes(validate_accepted_autotest_review(accepted, artifact, document))
    assert schema_diagnostics(artifact, (PACK_ROOT / "schemas/tc-to-autotest-output.schema.json"), PACK_ROOT) == []
    assert schema_diagnostics(accepted, (PACK_ROOT / "schemas/autotest-reviewer-output.schema.json"), PACK_ROOT) == []


def test_rejects_tampered_attempt_owned_static_review_boundary(tmp_path: Path) -> None:
    document = automated_document()
    artifact = automation(document, effective_bundle_receipt_digest=_effective_bundle_digest(document))
    run_root, attempt_id, boundary = durable_boundary(tmp_path, artifact, "session-1", host_evidence("session-1"), policy_profile="local-pilot-v1", document=document)
    accepted = review(document, artifact, boundary, "ПРИНЯТО", session_id="session-1")
    boundary["reviewer_invocation_id"] = "forged-reviewer"

    assert "AUTOTEST_REVIEW_ISOLATION" in codes(
        validate_accepted_autotest_review(accepted, artifact, document, host_isolation_receipt=boundary, run_root=run_root, attempt_id=attempt_id)
    )


def test_static_review_boundary_rejects_wrong_effective_selection_before_publication(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    document = automated_document()
    identity = {"project": str(tmp_path.resolve()), "module": ".", "policy_profile": "local-pilot-v1"}
    baseline = build_phase_two_baseline(tmp_path, identity, skill_pack_root=tmp_path / ".pilot-runs")
    run = run_phase_one_spine(tmp_path, "local-pilot-v1", {"request_id": "wrong-effective-boundary", "execution_requested": True}, identity, baseline, {})
    run_root = Path(run["run"]["run_root"])
    attempt_id = run["state"]["attempts"][0]["attempt_id"]
    publish_effective_canonical(run_root, attempt_id, document, _effective_bundle(document), _published_reviewer_ledger(run_root, attempt_id, document))
    artifact = automation(document, effective_bundle_receipt_digest=_effective_bundle_digest(document))
    isolation = {"fresh_context": True, "distinct_invocations": True}
    isolation["evidence_digest"] = _digest(isolation)

    with pytest.raises(ValueError, match="invalid automation review boundary"):
        open_automation_review_boundary(run_root, attempt_id, {
            "automation_digest": automation_sha256(artifact), "automation_revision": 1,
            "effective_canonical_digest": "sha256:" + "f" * 64,
            "effective_bundle_receipt_digest": artifact["artifacts"]["source"]["effective_bundle_receipt_digest"],
            "reviewer_session_id": "wrong-effective", "generator_invocation_id": "generator-1",
            "reviewer_invocation_id": "reviewer-1", "role_policy": "autotest-static-reviewer-v1",
            "host_isolation": isolation,
        })
    assert not (run_root / "receipts" / f"{attempt_id}.automation-review-boundary-r1.json").exists()


def test_generated_file_binds_exact_utf8_content_bytes() -> None:
    """The reviewed artifact, not a later caller, owns materialized bytes."""
    document = automated_document()
    artifact = automation(document)
    row = artifact["artifacts"]["generated_files"][0]
    row["content"] = "def test_products():\n    assert True\n"

    assert validate_automation_artifact(artifact, document) == []

    row["content"] = "def test_products():\n    assert False\n"
    assert "AUTOMATION_CONTENT_DIGEST" in codes(validate_automation_artifact(artifact, document))


def test_a_wrong_content_digest_names_the_file_and_the_digest_to_put() -> None:
    """FaT-CD: no command of the package gives content_digest, so the refusal names the exact value and where it goes."""
    document = automated_document()
    artifact = automation(document)
    row = artifact["artifacts"]["generated_files"][0]
    row["content"] = "def test_products():\n    assert False\n"
    expected = "sha256:" + hashlib.sha256(row["content"].encode("utf-8")).hexdigest()
    [diagnostic] = [item for item in validate_automation_artifact(artifact, document) if item["code"] == "AUTOMATION_CONTENT_DIGEST"]
    assert row["path"] in diagnostic["message"] and expected in diagnostic["message"], diagnostic
    assert "поставьте это значение в content_digest" in diagnostic["message"], diagnostic
