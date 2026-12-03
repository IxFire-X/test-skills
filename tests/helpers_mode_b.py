"""Mode B: the automation and its review, execution reports and facts, finished runs (moved out of tests/test_*.py, v0.9 step 0.3)."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.helpers import MODULE_PYTHON, prepare_stage, put_in_slot, submit_stage
from tests.helpers_canon import automated_document
from tests.helpers_cli import ROOT
from tests.helpers_project import module_python
from tests.helpers_review import effective_bundle, effective_bundle_digest, published_reviewer_ledger
from tests.helpers_run import durable_status, json_digest
from tests.snapshots import restored, shared
from tools import pilot_state
from tools.automation_validation import automation_sha256, autotest_review_sha256
from tools.execution_adapters import ExecutionRequest, PYTEST, request_digest
from tools.pilot_state import closure_cached, derive_state, publish_run_artifact_bytes
from tools.schema_validation import schema_diagnostics


# ---- from tests/test_automation_revision_budget.py -----------------------------------------------

def automation(document: dict, revision: int = 1, *, predecessor: str | None = None, correction_review: str | None = None, effective_bundle_receipt_digest: str | None = None) -> dict:
    from tools.canonical_document import document_sha256

    source = {"document_id": document["document_id"], "revision": document["revision"], "source_digest": document_sha256(document), "effective_bundle_receipt_digest": effective_bundle_receipt_digest or "sha256:" + "0" * 64}
    content = b"def test_products():\n    assert True\n"
    file_digest = "sha256:" + hashlib.sha256(content).hexdigest()
    artifacts = {
        "automation_status": "GENERATED", "source": source,
        "automation_revision": revision,
        "predecessor_automation_sha256": predecessor,
        "correction_review_sha256": correction_review,
        "generated_files": [{"file_id": "FILE-products", "path": "tests/test_products.py", "language": "python", "framework": "pytest", "content": content.decode("utf-8"), "content_digest": file_digest}],
        "generated_symbols": [{"file_id": "FILE-products", "symbol_id": "SYMBOL-products", "locator": {"kind": "python_module_function", "function_name": "test_products"}}],
        "implementation_relations": [
            {"kind": "operation", "case_id": "TC-batch-a-001", "step_id": "STEP-batch-a-001", "file_id": "FILE-products", "symbol_id": "SYMBOL-products"},
            {"kind": "assertion", "case_id": "TC-batch-a-001", "step_id": "STEP-batch-a-001", "expectation_id": "EXP-batch-a-001", "assertion_id": "ASSERT-batch-a-001", "file_id": "FILE-products", "symbol_id": "SYMBOL-products"},
        ],
        "manual_dispositions": [], "diagnostics": [],
    }
    return {"schema_version": "5.0.0", "stage": "tc-to-autotest", "artifacts": artifacts, "warnings": []}


def host_evidence(session_id: str, *, generator: str = "generator-1", reviewer: str = "reviewer-1") -> dict:
    return {
        "generator_invocation_id": generator, "reviewer_invocation_id": reviewer,
        "fresh_context": True, "distinct_invocations": True,
    }


@closure_cached  # W4.1: built in one closure_cache, as a command builds it
def durable_boundary(tmp_path, artifact: dict, session_id: str, evidence: dict, *, run_root: Path | None = None, attempt_id: str | None = None, generator: str = "generator-1", reviewer: str = "reviewer-1", policy_profile: str = "cases-only-v1", document: dict | None = None) -> tuple[Path, str, dict]:
    from tests.helpers_run import new_run
    from tools.automation_validation import automation_sha256
    from tools.pilot_state import open_automation_review_boundary, publish_model_request, publish_model_stage_artifact

    if run_root is None or attempt_id is None:
        if policy_profile == "cases-only-v1":
            run_root, attempt_id = new_run(tmp_path)
        else:
            from tests.helpers import build_phase_two_baseline
            from tests.spine_helpers import run_phase_one_spine

            (tmp_path / "tests").mkdir(exist_ok=True)
            identity = {"project": str(tmp_path.resolve()), "module": ".", "policy_profile": "local-pilot-v1"}
            baseline = build_phase_two_baseline(tmp_path, identity, skill_pack_root=tmp_path / ".pilot-runs")
            run = run_phase_one_spine(tmp_path, "local-pilot-v1", {"request_id": "auto-r2", "execution_requested": True}, identity, baseline, {})
            run_root = Path(run["run"]["run_root"])
            attempt_id = run["state"]["attempts"][0]["attempt_id"]
    if document is not None:
        from tests.helpers_review import effective_bundle, published_reviewer_ledger
        from tools.pilot_state import publish_effective_canonical, read_effective_canonical

        try:
            selected = read_effective_canonical(run_root, attempt_id)
        except (KeyError, TypeError, ValueError):
            publish_effective_canonical(run_root, attempt_id, document, effective_bundle(document), published_reviewer_ledger(run_root, attempt_id, document))
        else:
            if selected.get("document") != document:
                raise ValueError("test fixture effective selection mismatch")
    body = {key: evidence[key] for key in ("fresh_context", "distinct_invocations")}
    body["evidence_digest"] = json_digest(body)
    revision = artifact["artifacts"]["automation_revision"]
    generator_stage = f"tc-to-autotest:r{revision}"
    publish_model_request(
        run_root, attempt_id, generator_stage,
        model_id="model-automation", invocation_id=generator,
        input_digests=[
            artifact["artifacts"]["source"]["source_digest"],
            artifact["artifacts"]["source"]["effective_bundle_receipt_digest"],
        ],
    )
    publish_model_stage_artifact(run_root, attempt_id, generator_stage, artifact)
    receipt = open_automation_review_boundary(run_root, attempt_id, {
        "automation_digest": automation_sha256(artifact), "automation_revision": artifact["artifacts"]["automation_revision"],
        "effective_canonical_digest": artifact["artifacts"]["source"]["source_digest"],
        "effective_bundle_receipt_digest": artifact["artifacts"]["source"]["effective_bundle_receipt_digest"],
        "reviewer_session_id": session_id, "generator_invocation_id": generator, "reviewer_invocation_id": reviewer,
        "role_policy": "autotest-static-reviewer-v1", "host_isolation": body,
    })
    return run_root, attempt_id, dict(receipt["record"])


def review(document: dict, artifact: dict, evidence: dict, verdict: str, *, session_id: str) -> dict:
    from tools.automation_validation import (
        automation_sha256,
        implementation_relations_sha256,
    )

    generated = artifact["artifacts"]
    return {
        "schema_version": "5.0.0", "stage": "autotest-reviewer", "warnings": [],
        "artifacts": {"autotest_review": {
            "source": generated["source"], "automation_revision": generated["automation_revision"],
            "automation_sha256": automation_sha256(artifact),
            "reviewer_session_id": session_id,
            "generator_invocation_id": evidence["generator_invocation_id"],
            "reviewer_invocation_id": evidence["reviewer_invocation_id"],
            "role_policy": "autotest-static-reviewer-v1",
            "host_isolation_sha256": evidence.get("digest", json_digest(evidence)),
            "reviewed_files": [{"file_id": row["file_id"], "content_digest": row["content_digest"]} for row in generated["generated_files"]],
            "reviewed_symbol_pairs": [{"file_id": row["file_id"], "symbol_id": row["symbol_id"]} for row in generated["generated_symbols"]],
            "reviewed_relations_sha256": implementation_relations_sha256(generated["implementation_relations"]),
            "verdict": verdict, "findings": [],
            "corrections": [] if verdict == "ПРИНЯТО" else [{"id": "FIX-products", "related_ids": ["FILE-products"], "description": "Перегенерировать полный набор.", "evidence": ["relation"]}],
        }},
    }


def codes(rows: list[dict[str, str]]) -> set[str]:
    return {row["code"] for row in rows}


# ---- from tests/test_project_native_pytest.py ----------------------------------------------------

def local_attempt(project: Path, *, module: str = ".") -> tuple[Path, str, dict, dict]:
    from tests.helpers import build_phase_two_baseline
    from tools.pilot_state import read_run
    from tests.spine_helpers import run_phase_one_spine

    # The copied fixture names a Windows interpreter; bind the host path before freezing.
    skillsrc = project / ".skillsrc"
    if skillsrc.is_file():
        config = json.loads(skillsrc.read_text(encoding="utf-8"))
        for entry in config["modules"]:
            if entry["root"] == module:
                entry["test"]["interpreter"] = MODULE_PYTHON
        skillsrc.write_text(json.dumps(config, ensure_ascii=False) + "\n", encoding="utf-8")
    identity = {"project": str(project.resolve()), "module": module, "policy_profile": "local-pilot-v1"}
    baseline = build_phase_two_baseline(project, identity, skill_pack_root=project / ".pilot-runs")
    result = run_phase_one_spine(
        project, "local-pilot-v1", {"request_id": "local-execution", "execution_requested": True}, identity, baseline, {}
    )
    run_root = Path(result["run"]["run_root"])
    return run_root, result["state"]["attempts"][0]["attempt_id"], dict(read_run(run_root)["authorization"]), baseline


@closure_cached  # W4.1: built in one closure_cache, as a command builds it
def reviewed_inputs(
    project: Path, *, module: str = ".", generated_content: str | None = None,
    wait_for_input: bool = False, materialize: bool = True, publish_static_review: bool = True, static_verdict: str = "ПРИНЯТО",
) -> tuple[dict, dict, dict, dict, Path, str, dict, dict | None]:
    document = automated_document()
    artifact = automation(document, effective_bundle_receipt_digest=effective_bundle_digest(document))
    generated_content = generated_content or """import pytest

from sample import combine


@pytest.mark.native
def test_selected(plugin_value: str, conftest_value: str) -> None:
    assert combine(plugin_value, conftest_value) == \"from-project-plugin:from-conftest\"
"""
    artifact["artifacts"]["generated_files"][0].update({
        "path": "tests/test_generated.py",
        "content": generated_content,
        "content_digest": "sha256:" + hashlib.sha256(generated_content.encode("utf-8")).hexdigest(),
    })
    artifact["artifacts"]["generated_symbols"][0]["locator"] = {
        "kind": "python_module_function", "function_name": "test_selected",
    }
    module_root = project if module == "." else project.joinpath(*module.split("/"))
    run_root, attempt_id, authorization, baseline = local_attempt(project, module=module)
    if wait_for_input:
        from tools.pilot_state import append_event, read_attempt_receipt

        waiting = read_attempt_receipt(
            run_root, attempt_id, "structured-result", "WAITING_FOR_MODEL",
        )
        append_event(
            run_root, "WAITING_FOR_INPUT", actor="controller", attempt_id=attempt_id,
            artifact_digest=waiting["digest"],
        )
    suffix = attempt_id[:12]
    evidence = host_evidence(
        "static-session",
        generator=f"automation-generator-{suffix}",
        reviewer=f"automation-reviewer-{suffix}",
    )
    _run_root, _attempt_id, boundary = durable_boundary(
        project, artifact, "static-session", evidence,
        run_root=run_root, attempt_id=attempt_id, document=document,
        generator=evidence["generator_invocation_id"], reviewer=evidence["reviewer_invocation_id"],
    )
    static_review = review(document, artifact, boundary, static_verdict, session_id="static-session")
    if static_verdict == "ТРЕБУЕТ ДОРАБОТКИ":  # a rework verdict carries a blocking finding and no corrections
        body = static_review["artifacts"]["autotest_review"]
        body["corrections"] = []
        body["findings"] = [{"severity": "BLOCKING", "code": "WEAK_ORACLE", "message": "Проверка не доказывает результат.",
                             "evidence": ["relation"], "related_ids": [artifact["artifacts"]["generated_files"][0]["file_id"]]}]
    from tools.automation_validation import automation_sha256
    from tools.pilot_state import append_event, publish_model_request, publish_model_stage_artifact, read_attempt_receipt

    if publish_static_review:
        reviewer_stage = "autotest-reviewer:r1"
        append_event(
            run_root, "REVIEW_REQUESTED", actor="controller", attempt_id=attempt_id,
            stage_instance_id=reviewer_stage, artifact_digest=automation_sha256(artifact),
        )
        boundary_receipt = read_attempt_receipt(
            run_root, attempt_id, "automation-review-boundary-r1", "ARTIFACT_PUBLISHED",
        )
        publish_model_request(
            run_root, attempt_id, reviewer_stage,
            model_id="model-automation-reviewer",
            invocation_id=evidence["reviewer_invocation_id"],
            input_digests=[automation_sha256(artifact), boundary_receipt["digest"]],
        )
        publish_model_stage_artifact(run_root, attempt_id, reviewer_stage, static_review)
    if not materialize:  # FaT-E: the agent stops after the static review; exec prepares its inputs itself
        return document, artifact, static_review, boundary, run_root, attempt_id, authorization, None
    from tools.generated_delta import materialize_delta
    from tools.pilot_state import read_attempt_receipt

    materialize_delta(
        project, module_root, baseline, artifact, static_review,
        canonical_document=document, run_root=run_root, attempt_id=attempt_id,
    )
    durable_delta = read_attempt_receipt(run_root, attempt_id, "generated-delta", "ARTIFACT_PUBLISHED")
    return document, artifact, static_review, boundary, run_root, attempt_id, authorization, dict(durable_delta["record"])


def native_request(project: Path, document: dict, artifact: dict):
    from tools.run_tests import build_closed_execution_request, resolve_execution_context

    execution_root, language, module = resolve_execution_context(project, project / ".skillsrc", "python-pytest", None)
    request, _ = build_closed_execution_request(execution_root, language, module, document, artifact)
    return request


# ---- from tests/test_generated_delta.py ----------------------------------------------------------

def bytes_digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def delta_inputs(
    tmp_path: Path,
    mutate=None,
    *,
    effective: bool = True,
    automation_lifecycle: bool = True,
):
    from tests.helpers import build_phase_two_baseline
    from tests.spine_helpers import run_phase_one_spine
    from tests.helpers_canon import automated_document
    from tests.helpers_mode_b import automation as automation_artifact, review as review_artifact

    (tmp_path / "tests").mkdir(exist_ok=True)
    document = automated_document()
    identity = {"project": str(tmp_path.resolve()), "module": ".", "policy_profile": "local-pilot-v1"}
    baseline = build_phase_two_baseline(tmp_path, identity, skill_pack_root=tmp_path / ".pilot-runs")
    run = run_phase_one_spine(tmp_path, "local-pilot-v1", {"request_id": "delta-local", "execution_requested": True}, identity, baseline, {})
    run_root = Path(run["run"]["run_root"])
    attempt_id = run["state"]["attempts"][0]["attempt_id"]
    from tools.pilot_state import publish_effective_canonical

    bundle = effective_bundle(document)
    bundle_digest = effective_bundle_digest(document)
    if effective:
        selection = publish_effective_canonical(run_root, attempt_id, document, bundle, published_reviewer_ledger(run_root, attempt_id, document))
        bundle_digest = selection["record"]["effective_bundle_receipt_digest"]
    automation = automation_artifact(document, effective_bundle_receipt_digest=bundle_digest)
    if mutate is not None:
        mutate(automation)
    evidence = host_evidence("delta-review")
    boundary = evidence
    if effective and automation_lifecycle:
        _run_root, _attempt_id, boundary = durable_boundary(tmp_path, automation, "delta-review", evidence, run_root=run_root, attempt_id=attempt_id)
    elif effective:
        from tools.automation_validation import automation_sha256
        from tools.pilot_state import open_automation_review_boundary

        isolation = {
            "fresh_context": True,
            "distinct_invocations": True,
        }
        isolation["evidence_digest"] = bytes_digest(
            json.dumps(isolation, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        )
        boundary = open_automation_review_boundary(run_root, attempt_id, {
            "automation_digest": automation_sha256(automation),
            "automation_revision": automation["artifacts"]["automation_revision"],
            "effective_canonical_digest": automation["artifacts"]["source"]["source_digest"],
            "effective_bundle_receipt_digest": automation["artifacts"]["source"]["effective_bundle_receipt_digest"],
            "reviewer_session_id": "delta-review",
            "generator_invocation_id": evidence["generator_invocation_id"],
            "reviewer_invocation_id": evidence["reviewer_invocation_id"],
            "role_policy": "autotest-static-reviewer-v1",
            "host_isolation": isolation,
        })["record"]
    review = review_artifact(document, automation, boundary, "ПРИНЯТО", session_id="delta-review")
    if effective and automation_lifecycle:
        publish_automation_review_lifecycle(
            run_root, attempt_id, automation, boundary, review,
        )
    return baseline, automation, review, document, run_root, attempt_id


def publish_automation_review_lifecycle(
    run_root: Path,
    attempt_id: str,
    automation: dict,
    boundary: dict,
    review: dict,
) -> None:
    from tools.automation_validation import automation_sha256
    from tools.pilot_state import (
        append_event, publish_model_request, publish_model_stage_artifact,
        read_attempt_receipt,
    )

    revision = automation["artifacts"]["automation_revision"]
    reviewer_stage = f"autotest-reviewer:r{revision}"
    automation_digest = automation_sha256(automation)
    append_event(
        run_root, "REVIEW_REQUESTED", actor="controller", attempt_id=attempt_id,
        stage_instance_id=reviewer_stage, artifact_digest=automation_digest,
    )
    boundary_receipt = read_attempt_receipt(
        run_root, attempt_id, f"automation-review-boundary-r{revision}",
        "ARTIFACT_PUBLISHED",
    )
    publish_model_request(
        run_root, attempt_id, reviewer_stage,
        model_id="model-automation-reviewer",
        invocation_id=boundary["reviewer_invocation_id"],
        input_digests=[automation_digest, boundary_receipt["digest"]],
    )
    publish_model_stage_artifact(run_root, attempt_id, reviewer_stage, review)


def add_second_file(automation: dict) -> None:
    content = "def test_second(): pass\n"
    artifacts = automation["artifacts"]
    artifacts["generated_files"].append({
        "file_id": "FILE-second", "path": "tests/test_second.py", "language": "python", "framework": "pytest",
        "content": content, "content_digest": bytes_digest(content.encode("utf-8")),
    })
    artifacts["generated_symbols"].append({
        "file_id": "FILE-second", "symbol_id": "SYMBOL-second",
        "locator": {"kind": "python_module_function", "function_name": "test_second"},
    })
    operation, assertion = artifacts["implementation_relations"]
    artifacts["implementation_relations"] = [
        operation, {**operation, "file_id": "FILE-second", "symbol_id": "SYMBOL-second"},
        assertion, {**assertion, "file_id": "FILE-second", "symbol_id": "SYMBOL-second"},
    ]


# ---- from tests/test_autotest_cycle.py -----------------------------------------------------------

INDEPENDENT = ("--invocation-id", "autotest-reviewer-subagent-1", "--fresh-context", "yes")


def autotest_run(tmp_path: Path, *, self_review: bool = False, profile: str = "local-pilot-v1") -> dict:
    """A run whose cases are accepted: the effective canonical is published, the automation is next."""
    from tests.helpers import build_phase_two_baseline
    from tests.spine_helpers import run_phase_one_spine
    from tests.helpers_canon import automated_document
    from tests.helpers_review import effective_bundle, published_reviewer_ledger
    from tools.pilot_state import publish_effective_canonical

    (tmp_path / "tests").mkdir(exist_ok=True)
    document = automated_document()
    identity = {"project": str(tmp_path.resolve()), "module": ".", "policy_profile": profile}
    baseline = build_phase_two_baseline(tmp_path, identity, skill_pack_root=tmp_path / ".pilot-runs")
    authorization = {"request_id": "cycle", "execution_requested": profile == "local-pilot-v1", **({"accept_self_review": True} if self_review else {})}
    started = run_phase_one_spine(tmp_path, profile, authorization, identity, baseline, {})
    root, attempt = Path(started["run"]["run_root"]), started["state"]["attempts"][0]["attempt_id"]
    effective = publish_effective_canonical(root, attempt, document, effective_bundle(document), published_reviewer_ledger(root, attempt, document))["record"]
    return {"root": root, "attempt": attempt, "document": document, "bundle": effective["effective_bundle_receipt_digest"], "answers": {}}


def shared_autotest_run(tmp_path: Path, **options) -> dict:
    """``autotest_run`` built once per test process (tests/snapshots.shared)."""
    return shared(tmp_path, autotest_run, **options)


def run_generator(run: dict, revision: int = 1) -> tuple[int, dict]:
    """``prepare`` the generator of ``revision``, its answer into the slot, ``submit``."""
    from tools.automation_validation import automation_sha256, autotest_review_sha256

    stage, answers = f"tc-to-autotest:r{revision}", run["answers"]
    assert prepare_stage(run["root"], stage, "--model-id", "model-automation")[0] == 0
    before = answers.get(revision - 1)
    artifact = automation(run["document"], revision, effective_bundle_receipt_digest=run["bundle"], **(
        {"predecessor": automation_sha256(before[0]), "correction_review": autotest_review_sha256(before[1])} if before else {}))
    answers[revision] = [artifact]
    put_in_slot(run["root"], stage, artifact)
    return submit_stage(run["root"], stage, None)


def boundary_of(run: dict, revision: int = 1) -> dict:
    return dict(pilot_state.read_attempt_receipt(run["root"], run["attempt"], f"automation-review-boundary-r{revision}", "ARTIFACT_PUBLISHED")["record"])


def run_reviewer(run: dict, verdict: str = "ПРИНЯТО", revision: int = 1, *flags: str) -> tuple[int, dict]:
    """``prepare`` the reviewer of ``revision`` (by default an independent one), its answer into the slot, ``submit``."""
    stage = f"autotest-reviewer:r{revision}"
    assert prepare_stage(run["root"], stage, *(flags or INDEPENDENT))[0] == 0
    record = boundary_of(run, revision)
    answer = review(run["document"], run["answers"][revision][0], record, verdict, session_id=record["reviewer_session_id"])
    if verdict not in ("ПРИНЯТО", "AUTO_FIX_APPLIED"):
        answer["artifacts"]["autotest_review"].update(corrections=[], findings=[{"severity": "BLOCKING", "code": "ASSERTION_MISSING", "message": "Проверка шага не реализована.",
                                                                                "evidence": ["relation"], "related_ids": ["FILE-products"]}])
    run["answers"][revision].append(answer)
    put_in_slot(run["root"], stage, answer)
    return submit_stage(run["root"], stage, None)


def next_of(run: dict) -> tuple[str, str, str]:
    status = durable_status(run["root"])
    return status["state"], status["next"]["verb"], status["next"]["stage"]


# ---- from tests/test_durable_execution_trace.py --------------------------------------------------

def publish_execution(root: Path, attempt_id: str, report: dict, *, request=None) -> dict:
    from tools import pilot_state
    from tools.execution_adapters import request_digest

    if request is not None:
        pilot_state.claim_execution_start(root, attempt_id, request_digest(request))
    published = pilot_state.publish_attempt_receipt(root, attempt_id, "execution-receipt", {"payload": report})
    pilot_state.append_event(root, "ARTIFACT_PUBLISHED", actor="controller", attempt_id=attempt_id, artifact_digest=published["digest"], kind="execution-receipt")
    return published


def trace_branch(root: Path, attempt_id: str, durable: dict, **extra: object) -> dict:
    from tools import pilot_state

    return {
        "policy_profile": "local-pilot-v1",
        "run_id": pilot_state.read_run(root)["manifest"]["run_id"],
        "attempt_id": attempt_id,
        # The controller must derive the V5 trace from these exact reviewed
        # artifacts.  It must not accept caller-provided trace relations.
        **durable["trace_inputs"],
        **extra,
    }


def execution_result_facts(root: Path, attempt_id: str, *, verification: str, completion: str = "COMPLETE", retained: int = 0, exact_target_pass: bool = False, reason_code: str | None = None, prior_stage_cause: str = "EXECUTION_COMPLETE") -> dict:
    from tools import pilot_state

    return local_facts(
        run_id=pilot_state.read_run(root)["manifest"]["run_id"],
        attempt_id=attempt_id,
        verification=verification,
        completion=completion,
        coverage="FULL",
        generated_required_count=1,
        generated_materialized_count=1,
        generated_retained_count=retained,
        exact_target_pass=exact_target_pass,
        reason_code=reason_code,
        prior_stage_cause=prior_stage_cause,
    ) | {"policy_profile": "local-pilot-v1"}


def prestart_report(root: Path, durable: dict) -> dict:
    from tools.automation_validation import automation_sha256, autotest_review_sha256
    from tools.run_tests import _report

    inputs = durable["trace_inputs"]
    return _report(
        "NOT_RUNNABLE", root.parent.parent, "python", inputs["automation_artifact"]["artifacts"]["source"],
        automation_sha256(inputs["automation_artifact"]), autotest_review_sha256(inputs["autotest_review"]),
        diagnostics=[{"path": "/execution", "code": "RUNNER_PRESTART", "message": "Execution cannot start."}],
    )


def unknown_report(root: Path, attempt_id: str, durable: dict, request) -> dict:
    from tools.automation_validation import automation_sha256, autotest_review_sha256
    from tools.execution_adapters import PYTEST
    from tools.run_tests import ProcessOutcome, _process_row, _report

    inputs = durable["trace_inputs"]
    source = inputs["automation_artifact"]["artifacts"]["source"]
    timeout = ProcessOutcome(124, "", "", "TIMEOUT")
    return _report(
        "UNKNOWN", Path(request.cwd), "python", source,
        automation_sha256(inputs["automation_artifact"]), autotest_review_sha256(inputs["autotest_review"]),
        run_id="RUN-timeout",
        process_evidence=[_process_row("TIMEOUT", timeout, "RUN-timeout", source, PYTEST, 1.0)],
        authoritative=False,
        exit_code=124,
        request=request,
        duration_sec=1.0,
        run_root=root,
        attempt_id=attempt_id,
    )


# ---- from tests/test_execution_receipt.py --------------------------------------------------------

def execution_facts(
    tmp_path: Path, *, project: Path | None = None, failed: bool = False,
    wait_for_input: bool = False, generated_content: str | None = None,
) -> tuple[Path, str, dict, ExecutionRequest, dict]:
    project = project or tmp_path / "project"
    project.mkdir(exist_ok=True)
    (project / "tests").mkdir(exist_ok=True)
    document, automation, review, _boundary, run_root, attempt_id, _authorization, durable = reviewed_inputs(
        project, wait_for_input=wait_for_input, generated_content=generated_content,
    )
    attempt = next(row for row in derive_state(run_root)["attempts"] if row["attempt_id"] == attempt_id)
    delta = durable["delta"]
    executable = project / MODULE_PYTHON
    selector = "tests/test_generated.py::test_selected"
    request = ExecutionRequest(
        adapter_id=PYTEST,
        executable=str(executable),
        argv=(str(executable), "-m", "pytest", "--junitxml", "test-results/pytest.xml", selector),
        cwd=str(project.resolve()),
        selectors=(selector,),
        timeout_seconds=600,
        report_paths=("test-results/pytest.xml",),
        environment_labels=("PROJECT_NATIVE_ENV",),
        build_profile="default",
        typed_parameters=(),
    )
    execution_digest = request_digest(request)
    report_bytes = (
        b"<testsuite tests='1' failures='1'><testcase classname='tests.test_generated' "
        b"name='test_selected'><failure message='synthetic failure'/></testcase></testsuite>"
        if failed else
        b"<testsuite tests='1'><testcase classname='tests.test_generated' name='test_selected'/></testsuite>"
    )
    report_digest = "sha256:" + hashlib.sha256(report_bytes).hexdigest()
    from tools.run_tests import (
        DURABLE_NATIVE_REPORT_NORMALIZATION,
        _normalize_durable_junit_report,
    )

    retained_report = publish_run_artifact_bytes(
        run_root, attempt_id, "reports/pytest.xml",
        _normalize_durable_junit_report(report_bytes),
    )
    generated_bytes = (project / "tests" / "test_generated.py").read_bytes()
    retained_generated = publish_run_artifact_bytes(
        run_root, attempt_id, "generated/tests/test_generated.py", generated_bytes,
    )
    artifact_evidence = [
        {
            "kind": "native_report", "source_path": "test-results/pytest.xml",
            "source_digest": report_digest,
            "normalization": DURABLE_NATIVE_REPORT_NORMALIZATION,
            "path": retained_report["path"], "digest": retained_report["digest"],
        },
        {
            "kind": "generated_test", "source_path": "tests/test_generated.py",
            "path": retained_generated["path"], "digest": retained_generated["digest"],
        },
    ]
    if failed:
        runner_output = publish_run_artifact_bytes(
            run_root, attempt_id, "runner-output.txt", b"synthetic failure\n",
        )
        artifact_evidence.append({
            "kind": "runner_output",
            "path": runner_output["path"],
            "digest": runner_output["digest"],
        })
    report = {
        "schema_version": "5.0.0",
        "stage": "run-tests",
        "source": dict(automation["artifacts"]["source"]),
        "automation_sha256": automation_sha256(automation),
        "autotest_review_sha256": autotest_review_sha256(review),
        "verdict": "FAIL" if failed else "PASS",
        "target": {
            "language": "python",
            "framework": "pytest",
            "runner": "pytest",
            "command": PYTEST,
        },
        "environment": {
            "status": "ready",
            "interpreter": str(executable),
            "interpreter_path": str(executable),
            "working_dir": str(project.resolve()),
            "missing": None,
            "safe_key_labels": ["PROJECT_NATIVE_ENV"],
        },
        "execution": {
            "adapter_id": PYTEST,
            "executable_path": str(executable),
            "cwd": str(project.resolve()),
            "run_id": attempt["run_id"],
            "attempt_id": attempt_id,
            "baseline_digest": attempt["baseline_digest"],
            "generated_delta_digest": delta["digest"],
            "build_profile": "default",
            "typed_parameters": {},
            "argv": list(request.argv),
            "selectors": list(request.selectors),
            "timeout_seconds": 600,
            "report_paths": ["test-results/pytest.xml"],
            "request_digest": execution_digest,
            "report_evidence": [{"path": "test-results/pytest.xml", "digest": report_digest}],
            "artifact_evidence": artifact_evidence,
        },
        "stats": {
            "total": 1, "passed": 0 if failed else 1, "failed": 1 if failed else 0,
            "errors": 0, "skipped": 0, "duration_sec": 0.1,
        },
        "failed_methods": None,
        "root_cause": None,
        "raw_output_excerpt": None,
        "ran_at": "2026-08-28T00:00:00Z",
        "exit_code": 1 if failed else 0,
        "run_id": "RUN-framework-1",
        "execution_evidence": [{
            "run_id": "RUN-framework-1",
            "source_digest": automation["artifacts"]["source"]["source_digest"],
            "file_id": "FILE-products",
            "symbol_id": "SYMBOL-products",
            "file_digest": automation["artifacts"]["generated_files"][0]["content_digest"],
            "status": "FAILED" if failed else "PASSED",
        }],
        "process_evidence": [],
        "evidence_authoritative": True,
        "diagnostics": [],
    }
    assert schema_diagnostics(report, (ROOT / "schemas/run-tests-output.schema.json"), ROOT) == []
    durable["trace_inputs"] = {
        "automation_artifact": automation,
        "autotest_review": review,
        "canonical_document": document,
    }
    return run_root, attempt_id, report, request, durable


# ---- from tests/test_exit_policy.py --------------------------------------------------------------

RUN = "a" * 32
ATTEMPT = "b" * 32


def result_facts(**changes: object) -> dict:
    facts = {
        "run_id": RUN, "attempt_id": ATTEMPT, "attempt_state": "TERMINAL", "completion": "COMPLETE",
        "verification": "NOT_APPLICABLE", "coverage": "MANUAL_ONLY", "reason_code": None,
        "canonical_schema_valid": True, "canonical_semantics_valid": True, "canonical_provenance_valid": True,
        "reviewer_session_complete": True, "authoritative_verdict": "ACCEPTED", "authoritative_verdict_count": 1,
        "reviewer_pre_verdict_abort": False,
        "reviewer_isolation_state": "verified", "blocker_count": 0, "trace_valid": True,
        "finalization_completed": True, "finalization_read_back": True, "finalization_valid": True,
        "materialization_applicability": "NOT_APPLICABLE", "execution_applicability": "NOT_APPLICABLE",
        "automation_accepted": False, "generated_required_count": 0, "generated_materialized_count": 0,
        "generated_retained_count": 0, "exact_target_pass": False, "mixed_manual_traceable": False,
        "operational_reliable": True, "prior_stage_cause": "CANONICAL_COMPLETE",
    }
    facts.update(changes)
    return facts


def local_facts(**changes: object) -> dict:
    values = {
        "verification": "PASS", "coverage": "FULL", "materialization_applicability": "REQUIRED",
        "execution_applicability": "REQUIRED", "automation_accepted": True, "generated_required_count": 2,
        "generated_materialized_count": 2, "generated_retained_count": 2, "exact_target_pass": True,
    }
    values.update(changes)
    return result_facts(**values)


# ---- from tests/test_finish.py -------------------------------------------------------------------

@closure_cached  # W4.1: built in one closure_cache, as a command builds it
def finish_project(tmp_path: Path) -> tuple[Path, Path, str, dict]:
    fixture = Path(__file__).parent / "fixtures" / "projects" / "python-pytest"
    project = tmp_path / "project"
    shutil.copytree(fixture, project)
    (project / ".skillsrc").write_text(json.dumps({
        "schema_version": "5.0.0", "version": "3.0", "project": {"name": "fixture"},
        "discovery": {"on_missing": "automatic", "conflict_policy": "ask_user"},
        "modules": [{
            "id": "python-pytest", "root": ".", "stack": {"language": "python", "build_tool": "pip"},
            "paths": {"source": ["src"], "tests": ["tests"]},
            "test": {"framework": "pytest", "adapter_id": "pytest:selected-symbols-v1", "interpreter": MODULE_PYTHON, "build_profile": "default", "adapter_parameters": {}},
            "detected_from": ["pyproject.toml"],
        }],
    }, ensure_ascii=False), encoding="utf-8")
    module_python(project)
    document, artifact, static_review, evidence, run_root, attempt_id, authorization, delta = reviewed_inputs(project)
    values = {"canonical_document": document, "automation_artifact": artifact, "autotest_review": static_review,
              "authorization_receipt": authorization, "host_isolation_receipt": evidence, "generated_delta_receipt": delta}
    return project, run_root, attempt_id, values


def finish_run(project: Path, run_root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict]:
    from tools.run_pipeline import cmd_finish

    code = cmd_finish(SimpleNamespace(project=str(project), run=run_root.name))
    return code, json.loads(capsys.readouterr().out)


def cases_only_effective(tmp_path: Path, *, lowered: bool = False) -> tuple[Path, str]:
    from tests.helpers_canon import automated_document
    from tests.helpers_review import effective_bundle, published_reviewer_ledger
    from tests.helpers_run import new_run
    from tools import pilot_state

    if lowered:
        real = pilot_state.create_run
        pilot_state.create_run = lambda project, profile, authorization: pilot_state.create_lowered_run(
            project, authorization, {"reason": "интерпретатор модуля не найден", "fix": "создайте окружение модуля"})
        try:
            run_root, attempt_id = new_run(tmp_path)
        finally:
            pilot_state.create_run = real
    else:
        run_root, attempt_id = new_run(tmp_path)
    document = automated_document()
    pilot_state.publish_effective_canonical(run_root, attempt_id, document, effective_bundle(document),
                                            published_reviewer_ledger(run_root, attempt_id, document))
    return run_root, attempt_id


def blocked_document() -> dict:
    from tests.helpers_canon import automated_document

    document = automated_document()
    document["test_cases"][0]["steps"][0]["operation"] = None
    document["test_cases"][0]["steps"][0]["automation_blockers"] = [{
        "blocker_id": "BLOCK-products", "code": "UNRESOLVED_OPERATION", "field_path": "/operation",
        "reason": "Адрес сервиса не подтверждён.", "provenance": ["test"]}]
    return document


@closure_cached  # W4.1: built in one closure_cache, as a command builds it
def automation_chain(tmp_path: Path, verdicts: list[str], *, blocked: bool = False, document: dict | None = None,
                     edit_review=None) -> tuple[Path, str]:
    from tests.helpers_canon import automated_document
    from tools.automation_validation import automation_sha256, autotest_review_sha256
    from tools.pilot_state import append_event, publish_model_request, publish_model_stage_artifact, read_attempt_receipt

    from tests.helpers_review import effective_bundle_digest

    tmp_path.mkdir(parents=True, exist_ok=True)
    document = document or automated_document()
    bundle_digest = effective_bundle_digest(document)
    run_root = attempt_id = None
    previous = previous_review = None
    for index, verdict in enumerate(verdicts, start=1):
        artifact = automation(document, index, predecessor=automation_sha256(previous) if previous else None,
                              correction_review=autotest_review_sha256(previous_review) if previous_review else None,
                              effective_bundle_receipt_digest=bundle_digest)
        if blocked:
            artifact["artifacts"].update(automation_status="BLOCKED", generated_files=[], generated_symbols=[],
                                         implementation_relations=[], manual_dispositions=[],
                                         diagnostics=[{"path": "/artifacts", "code": "AUTOMATION_BLOCKED", "message": "Шаг заблокирован."}])
        evidence = host_evidence(f"session-{index}", generator=f"generator-{index}", reviewer=f"reviewer-{index}")
        run_root, attempt_id, boundary = durable_boundary(
            tmp_path, artifact, f"session-{index}", evidence, run_root=run_root, attempt_id=attempt_id,
            generator=evidence["generator_invocation_id"], reviewer=evidence["reviewer_invocation_id"],
            policy_profile="local-pilot-v1", document=document)
        if verdict is None:
            return run_root, attempt_id
        reviewed = review(document, artifact, boundary, verdict, session_id=f"session-{index}")
        if verdict == "ТРЕБУЕТ ДОРАБОТКИ":
            reviewed["artifacts"]["autotest_review"].update(corrections=[], findings=[{
                "severity": "BLOCKING", "code": "ASSERTION_MISSING", "message": "Проверка шага не реализована.",
                "evidence": ["relation"], "related_ids": ["FILE-products"]}])
        if edit_review is not None:
            edit_review(reviewed)
        stage = f"autotest-reviewer:r{index}"
        append_event(run_root, "REVIEW_REQUESTED", actor="controller", attempt_id=attempt_id, stage_instance_id=stage,
                     artifact_digest=automation_sha256(artifact))
        receipt = read_attempt_receipt(run_root, attempt_id, f"automation-review-boundary-r{index}", "ARTIFACT_PUBLISHED")
        publish_model_request(run_root, attempt_id, stage, model_id="model-automation-reviewer",
                              invocation_id=evidence["reviewer_invocation_id"], input_digests=[automation_sha256(artifact), receipt["digest"]])
        publish_model_stage_artifact(run_root, attempt_id, stage, reviewed)
        previous, previous_review = artifact, reviewed
    return run_root, attempt_id


# ---- from tests/test_exec_prepares.py ------------------------------------------------------------

@closure_cached  # W4.1: built in one closure_cache, as a command builds it
def prepared_project(tmp_path: Path, **options) -> tuple[Path, Path, str]:
    fixture = Path(__file__).parent / "fixtures" / "projects" / "python-pytest"
    project = tmp_path / "project"
    shutil.copytree(fixture, project)
    (project / ".skillsrc").write_text(json.dumps({
        "schema_version": "5.0.0", "version": "3.0", "project": {"name": "fixture"},
        "discovery": {"on_missing": "automatic", "conflict_policy": "ask_user"},
        "modules": [{
            "id": "python-pytest", "root": ".", "stack": {"language": "python", "build_tool": "pip"},
            "paths": {"source": ["src"], "tests": ["tests"]},
            "test": {"framework": "pytest", "adapter_id": "pytest:selected-symbols-v1", "interpreter": MODULE_PYTHON, "build_profile": "default", "adapter_parameters": {}},
            "detected_from": ["pyproject.toml"],
        }],
    }, ensure_ascii=False), encoding="utf-8")
    module_python(project)
    _document, _artifact, _review, _boundary, run_root, attempt_id, _authorization, delta = reviewed_inputs(project, materialize=False, **options)
    assert delta is None
    return project, run_root, attempt_id


def has_receipt(run_root: Path, attempt_id: str, kind: str) -> bool:
    from tools.pilot_state import read_attempt_receipt

    try:
        read_attempt_receipt(run_root, attempt_id, kind, "ARTIFACT_PUBLISHED")
    except (KeyError, ValueError, OSError):
        return False
    return True


# ---- from tests/test_quarantine.py ---------------------------------------------------------------

THREE_FUNCTIONS = '''import pytest

from sample import combine


@pytest.mark.native
def test_selected(plugin_value: str, conftest_value: str) -> None:
    assert combine(plugin_value, conftest_value) == "from-project-plugin:from-conftest"


def test_other_one() -> None:
    assert 1 == 1


def test_other_two() -> None:
    assert True
'''


FAILURE = "ASSERT-batch-a-001 expected: <2> but was: <3>\n\tat org.example.OwnerTest.findsOwner"


@closure_cached  # W4.1: built in one closure_cache, as a command builds it
def fail_execution(tmp_path: Path, *, content: str | None = None, message: str | None = FAILURE, kind: str = "assertion_failed"):
    run_root, attempt_id, report, request, durable = execution_facts(
        tmp_path, project=tmp_path, failed=True, generated_content=content,
    )
    if message is not None:
        report["failed_methods"] = [{"nodeid": "FILE-products::SYMBOL-products", "kind": kind, "message": message}]
    publish_execution(run_root, attempt_id, report, request=request)
    return run_root, attempt_id, durable["delta"]


# ---- from tests/test_run_report.py ---------------------------------------------------------------

@closure_cached  # W4.1: built in one closure_cache, as a command builds it
def build_finished_run(project: Path) -> Path:
    """A failed execution of the three-function file with its dispositions decided, built in *project*; its run root."""
    from tools.finalize_attempt import decide_dispositions

    run_root, attempt_id, delta = fail_execution(project, content=THREE_FUNCTIONS)
    decide_dispositions(project, delta, "FAIL", pre_trace_valid=True, run_root=run_root, attempt_id=attempt_id)
    return run_root


def finished_run(tmp_path: Path) -> Path:
    """The run of build_finished_run, built once per test process and restored in its own project folder (tests/snapshots.py);
    the project is ``run_root.parents[1]``, not *tmp_path*."""
    return restored(tmp_path, "finished-run", build_finished_run)[1]
