"""The review of the candidate: the cycle, verdicts, canaries, the ledger and the effective bundle (moved out of tests/test_*.py, v0.9 step 0.3)."""
from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
from pathlib import Path

import pytest

from tests.helpers_run import generated_run, journal_bytes, put_json, self_review_run, write_review_answer


# ---- from tests/test_self_review.py --------------------------------------------------------------

def self_reviewed(tmp_path: Path, profile: str = "local-pilot-v1", *, flag: bool, fresh_context: bool = False):
    """A canonical review in the same session (fresh_context false), then the selection."""
    from tests.helpers_canon import automated_document
    from tools.review_steps import orchestrate_revision

    run_root, attempt_id = self_review_run(tmp_path, profile, flag=flag)
    document = automated_document()
    bundle_root = run_root / "bundle"
    session, package, review, receipt = reviewer_protocol_inputs(
        document, run_root, attempt_id, bundle_root=bundle_root, fresh_context=fresh_context)
    selected = orchestrate_revision(document, receipt, package, session, review, bundle_root, run_root=run_root, attempt_id=attempt_id)
    return run_root, attempt_id, document, selected


# ---- from tests/test_review_two_commands.py ------------------------------------------------------

STAGE = "tc-reviewer:canonical"


def bundles_root(run: dict) -> str:
    return str(run["run_root"] / "published")


def review_cycle(command: str, run: dict, *args: str) -> tuple[int, dict]:
    from tools import api

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = api.main([command, "--run-root", str(run["run_root"]), "--stage", STAGE, *args])
    return code, json.loads(out.getvalue().strip().splitlines()[-1])


def open_review(run: dict, *extra: str, fresh: str | None = "yes", invocation: str = "reviewer-subagent-1") -> tuple[int, dict]:
    fresh_flags = ["--fresh-context", fresh] if fresh is not None else []
    return review_cycle("prepare", run, "--invocation-id", invocation, *fresh_flags, *extra)


def candidate_file(run: dict) -> None:
    """The file ``write_review_answer`` reads the candidate from (the cycle writes none itself)."""
    from tools.orchestrate_test_case_revision import journal_assembly

    put_json(run["tmp"] / "candidate.json", journal_assembly(run["run_root"], run["attempt_id"])[0])


def verdict_file(run: dict, verdict: str = "ПРИНЯТО") -> str:
    candidate_file(run)
    return write_review_answer(run, verdict)


def verdict_to_slot(run: dict, verdict: str) -> None:
    from tools import stage_steps

    slot = stage_steps.slot(run["run_root"], STAGE)
    slot.parent.mkdir(exist_ok=True)
    slot.write_bytes(Path(verdict).read_bytes())


def select_verdict(run: dict, verdict: str, *extra: str) -> tuple[int, dict]:
    """The answer file into the slot, then ``submit``."""
    verdict_to_slot(run, verdict)
    return review_cycle("submit", run, *extra)


def review_events(run_root: Path) -> list[dict]:
    return [json.loads(line) for line in journal_bytes(run_root).decode("utf-8").splitlines()]


def event_shape(run_root: Path, without: str | None = None) -> list[tuple]:
    """Event type, stage and batch (of a publication: its kind) of every event; the batch ids of two runs differ, so they are numbered in
    order of appearance.  ``without`` — the digest of a receipt whose event is left out (P7: ``prepare`` binds the canary receipt)."""
    batches: dict[str, int] = {}

    def name(value):
        if value is None:
            return value
        return f"batch-{batches.setdefault(str(value).removeprefix('tc-generator:'), len(batches) + 1)}"

    def kind(value):  # a kind of a family names its batch: numbered as the batch is
        head, found, batch = value.partition("BATCH-")
        return head + name(found + batch) if found else value

    return [(row["event_type"], name(row.get("stage_instance_id")) if str(row.get("stage_instance_id")).startswith("tc-generator:") else row.get("stage_instance_id"),
             kind(row["kind"]) if "kind" in row else name(row.get("batch_id"))) for row in review_events(run_root)
            if row["event_type"] != "COMMAND_REFUSED" and (without is None or row.get("artifact_digest") != without)]  # J1: a refusal is a run-level event of its own, stated by the tests that cause one


def review_ledger_of(run: dict) -> dict:
    from tools import pilot_state

    return pilot_state.read_reviewer_session_ledger(run["run_root"], run["attempt_id"])


def autofix_file(run: dict) -> str:
    candidate_file(run)
    candidate = json.loads((run["tmp"] / "candidate.json").read_bytes())
    case = candidate["test_cases"][0]
    from tools.canonical_document import document_sha256
    from tools.review_edits import reviewer_successor

    value = json.loads(Path(write_review_answer(run)).read_bytes())
    report = value["artifacts"]["validation_report"]
    report["verdict"] = "AUTO_FIX_APPLIED"
    report["corrections"] = [{"id": "FIX-1", "correction_kind": "MECHANICAL", "related_ids": [case["case_id"]], "description": "опечатка в названии", "evidence": ["REQ"]}]
    value["artifacts"]["successor_edits"] = [{"correction_id": "FIX-1", "case_id": case["case_id"], "field": "title", "old": case["title"], "new": case["title"] + "."}]
    successor = reviewer_successor(candidate, value["artifacts"])
    report["effective"] = {"document_id": successor["document_id"], "revision": successor["revision"], "document_sha256": document_sha256(successor)}
    return put_json(run["tmp"] / "autofix.json", value)


# ---- from tests/test_review_canaries.py ----------------------------------------------------------

def fake_seed(document, human=()):
    """Two canaries on the fixture candidate: a boundary in the expectation text of case 1, a removed assertion of case 2."""
    work = copy.deepcopy(dict(document))
    first, second = work["test_cases"][0], work["test_cases"][1]
    step, exp = first["steps"][0], first["steps"][0]["expectations"][0]
    original = exp["text"]
    exp["text"] = original + " 6"
    other_step, other_exp = second["steps"][0], second["steps"][0]["expectations"][0]
    rows = [
        {"canary_id": "CAN-1", "class": "boundary", "case_id": first["case_id"], "step_id": step["step_id"], "expectation_id": exp["expectation_id"],
         "assertion_id": None, "field": "expectation", "original": original, "mutated": exp["text"], "markers": ["6"]},
        {"canary_id": "CAN-2", "class": "assertion_removed", "case_id": second["case_id"], "step_id": other_step["step_id"],
         "expectation_id": other_exp["expectation_id"], "assertion_id": None, "field": "assertions", "original": "delta = 1", "mutated": "",
         "markers": ["delta = 1", "delta"]},
    ]
    return work, rows


def run_flags(run: dict) -> tuple[Path, str]:
    return run["run_root"], run["attempt_id"]


def open_with_canaries(run: dict, monkeypatch: pytest.MonkeyPatch, seed: bool = True, invocation: str = "reviewer-subagent-1", fresh: bool = True) -> dict:
    from tools import review_canaries, stage_steps

    if seed:
        monkeypatch.setattr(review_canaries, "seed", fake_seed)
    return stage_steps.prepare(run["run_root"], "tc-reviewer:canonical", invocation_id=invocation, fresh_context=fresh)


def assembled_candidate(run: dict) -> dict:
    from tools.orchestrate_test_case_revision import journal_assembly

    return journal_assembly(*run_flags(run))[0]


def canary_answer(run: dict, verdict: str = "ПРИНЯТО", findings=(), edits=None, corrections=(), effective="candidate", codeword=None) -> dict:
    from tools.canonical_document import document_sha256

    candidate = assembled_candidate(run)
    ref = {"document_id": candidate["document_id"], "revision": candidate["revision"], "document_sha256": document_sha256(candidate)}
    rejected = verdict == "ТРЕБУЕТ ДОРАБОТКИ"
    report = {"verdict": verdict, "candidate": ref, "effective": None if rejected else ref if effective == "candidate" else effective,
              "reviewed_case_ids": [case["case_id"] for case in candidate["test_cases"]], "findings": list(findings), "corrections": list(corrections)}
    artifacts = {"validation_report": report, **({"successor_edits": edits} if edits else {})}
    answer = {"schema_version": "5.0.0", "stage": "tc-reviewer", "artifacts": artifacts, "warnings": []}
    if codeword is not False:
        answer["codeword_seen"] = codeword
    return answer


def finding(severity: str, related: list[str], message: str = "Контрольная ошибка в ожидании.", code: str = "REVIEW_NOTE") -> dict:
    return {"severity": severity, "code": code, "message": message, "evidence": ["REQ"], "related_ids": related}


def submit_review(run: dict, answer: dict, **extra) -> dict:
    from tools import api, stage_steps

    slot = stage_steps.slot(run["run_root"], "tc-reviewer:canonical")
    slot.parent.mkdir(exist_ok=True)
    slot.write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
    return stage_steps.submit(run["run_root"], "tc-reviewer:canonical", api._load_answer, **extra)


def first_two_cases(run: dict) -> tuple[dict, dict]:
    candidate = assembled_candidate(run)
    return candidate["test_cases"][0], candidate["test_cases"][1]


def boundary_and_removed(run: dict) -> tuple[dict, dict]:
    one, two = first_two_cases(run)
    return (finding("BLOCKING", [one["steps"][0]["expectations"][0]["expectation_id"]], "Ожидание называет 6, а требование — 5.", code="BOUNDARY"),
            finding("BLOCKING", [two["steps"][0]["expectations"][0]["expectation_id"]], "Нет проверки delta = 1."))


def report_acceptance(run: dict):
    from tools.run_report import build_report

    return build_report(run["run_root"].parent.parent, run["run_root"].name)[0]["acceptance"]


# ---- from tests/test_generated_delta.py ----------------------------------------------------------

def effective_bundle(document: dict) -> dict:
    from tools.canonical_document import document_sha256

    return {
        "document_id": document["document_id"], "revision": document["revision"], "csv_profile": "zephyr-scale-step-row-24-v4",
        "json_path": "test-output/effective.json", "preview_path": "test-output/effective.html", "csv_path": "test-output/effective.zephyr-scale.csv",
        "document_sha256": document_sha256(document), "preview_sha256": "sha256:" + "1" * 64, "csv_sha256": "sha256:" + "2" * 64,
    }


def effective_bundle_digest(document: dict) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(effective_bundle(document), ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8") + b"\n").hexdigest()


def reviewer_protocol_inputs(
    document: dict,
    run_root: Path,
    attempt_id: str,
    *,
    bind_boundary: bool = True,
    bundle_root: Path | None = None,
    fresh_context: bool = True,
    edits: list | None = None,
    findings: list | None = None,
):
    from tools.canonical_document import document_sha256
    from tools.publish_test_case_bundle import PRINTED_NOW, publish_bundle
    from tools.orchestrate_test_case_revision import (
        open_reviewer_session,
        publish_unreviewed_candidate,
    )
    from tools.pilot_state import (
        append_event,
        derive_state,
        publish_context_selection,
        publish_model_request,
        publish_model_stage_artifact,
    )
    from tools.project_inventory import (
        read_execution_baseline,
        read_inventory_receipt,
        select_context_batches,
    )

    attempt = next(row for row in derive_state(run_root)["attempts"] if row["attempt_id"] == attempt_id)
    baseline = read_execution_baseline(
        run_root.parent.parent, run_root, run_root / "baselines" / (attempt["baseline_digest"].removeprefix("sha256:") + ".json")
    )
    inventory = read_inventory_receipt(
        run_root.parent.parent, run_root, run_root / "inventories" / (baseline["inventory_digest"].removeprefix("sha256:") + ".json")
    )
    scanned = [row["artifact_digest"] for row in derive_state(run_root)["events"]
               if row["event_type"] == "CONTEXT_SELECTED" and row.get("attempt_id") == attempt_id]
    if len(scanned) == 1:  # FaT-G: an attempt made by a real scan already selected its one context batch
        from tools.pilot_state import read_context_selection

        context = read_context_selection(run_root, attempt_id, scanned[0])
    else:
        context = publish_context_selection(
            run_root,
            attempt_id,
            select_context_batches(inventory, Path(attempt["project"]), [], byte_budget=64 * 1024)[0]["receipt"],
        )

    marker = {
        "schema_version": "5.0.0", "stage": "context-marker",
        "artifacts": {
            "analytics_documentation": {"requirements": document["source_requirements"]},
            "source_code_and_diff": {"sources": ["fixture — durable model input"]},
        },
        "warnings": [],
    }
    invocation_suffix = attempt_id[:12]
    generator_invocation_id = f"phase5-generator-{invocation_suffix}"
    reviewer_invocation_id = f"phase5-reviewer-{invocation_suffix}"
    publish_model_request(
        run_root, attempt_id, "context-marker:baseline",
        model_id="model-context", invocation_id=f"context-{attempt_id}",
        input_digests=[baseline["requirements"]["digest"], baseline["inventory_digest"], context["digest"]],
    )
    marker_publication = publish_model_stage_artifact(
        run_root, attempt_id, "context-marker:baseline", marker,
    )
    fragments = []
    from tests.helpers import generator_requests_before_dg

    plan_digest, header_digest = "sha256:" + "1" * 64, "sha256:" + "2" * 64  # FaT-DG: no real plan — pre-DG requests below
    for index, source in enumerate(document["source_requirements"], start=1):
        batch_id = f"BATCH-fixture-{'ab'[index - 1] if index < 3 else index}"
        fragment = {
            "schema_version": "1.0.0", "status": "COMPLETE",
            "batch_id": batch_id, "namespace": f"B{index}",
            "plan_digest": plan_digest,
            "header_digest": header_digest,
            "context_receipt_digest": context["digest"], "context_receipt": context,
            "owned_source_requirement_ids": [source["source_requirement_id"]],
            "requirements": [], "source_to_canonical_mappings": [],
            "operation_capabilities": [], "test_cases": [], "diagnostics": [],
        }
        fragment["digest"] = "sha256:" + hashlib.sha256(json.dumps(fragment, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        with generator_requests_before_dg():
            publish_model_request(
                run_root, attempt_id, f"tc-generator:{batch_id}",
                model_id="model-generator",
                invocation_id=(generator_invocation_id if index == 1 else f"{generator_invocation_id}-{index}"),
                input_digests=[
                    marker_publication["content_digest"], context["digest"],
                    fragment["plan_digest"], fragment["header_digest"],
                ],
            )
        fragments.append(publish_model_stage_artifact(
            run_root, attempt_id, f"tc-generator:{batch_id}", fragment,
        ))

    package = {
        "candidate_digest": document_sha256(document), "candidate_receipt_digest": "sha256:" + "b" * 64,
        "assembly_digest": "sha256:" + "c" * 64,
        "context_marker_output_digest": marker_publication["content_digest"],
        "generator_batches": [
            {"batch_id": item["artifact"]["batch_id"], "digest": item["content_digest"], "context_receipt_digest": context["digest"]}
            for item in fragments
        ],
        "inventory_digest": inventory["digest"],
        "context_receipt_digests": [context["digest"]],
        "base_package_byte_count": context["byte_count"] + marker_publication["byte_count"] + sum(item["byte_count"] for item in fragments),
    }
    package["package_digest"] = "sha256:" + hashlib.sha256(json.dumps(package, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    candidate_receipt = publish_unreviewed_candidate(
        document, bundle_root or run_root / "candidate-bundle",
        run_root=run_root, attempt_id=attempt_id,
    )
    publish_bundle(document, bundle_root or run_root / "candidate-bundle", setup_shown=PRINTED_NOW)  # the fixture's review accepts: the set is on disk, as select leaves it
    isolation = {"fresh_context": fresh_context, "distinct_invocations": True, "role_policy": "canonical-reviewer-v1"}
    isolation["evidence_digest"] = "sha256:" + hashlib.sha256(json.dumps(isolation, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    start = {
        "session_id": "phase5-effective", "generator_role": "generator", "reviewer_role": "canonical-reviewer",
        "generator_invocation_id": generator_invocation_id, "reviewer_invocation_id": reviewer_invocation_id,
        "host_isolation": isolation,
        "context_budget_bytes": package["base_package_byte_count"],
    }
    boundary_digest = open_reviewer_session(run_root, attempt_id, package, start)["digest"] if bind_boundary else "sha256:" + "f" * 64
    selected = {"document_id": document["document_id"], "revision": document["revision"], "document_sha256": document_sha256(document)}
    report = {
        "verdict": "ПРИНЯТО", "candidate": selected, "effective": selected,
        "reviewed_case_ids": [case["case_id"] for case in document["test_cases"]], "findings": [], "corrections": [],
    }
    review = {"schema_version": "5.0.0", "stage": "tc-reviewer", "artifacts": {"validation_report": report}, "warnings": []}
    if edits is not None:  # FaT-CV: AUTO_FIX as exact edits; the effective reference comes from code, not from the model
        from tools.review_edits import apply_edits

        successor, _rows = apply_edits(document, edits)
        report.update(verdict="AUTO_FIX_APPLIED", effective={
            "document_id": successor["document_id"], "revision": successor["revision"], "document_sha256": document_sha256(successor)},
            corrections=[{"id": "FIX-cv", "correction_kind": "MECHANICAL", "related_ids": [edits[0]["case_id"]],
                          "description": "Уточнить текст.", "evidence": ["CREQ"]}])
        review["artifacts"]["successor_edits"] = edits
    if findings is not None:  # FaT-RN: WARNING/INFO notes of an accepted (or auto-fixed) review
        report["findings"] = findings
    session = {
        "schema_version": "1.0.0", "session_id": "phase5-effective", "boundary_digest": boundary_digest,
        "package_binding": package,
        "context_budget_bytes": package["base_package_byte_count"],
        "generator_role": "generator", "reviewer_role": "canonical-reviewer",
        "generator_invocation_id": start["generator_invocation_id"], "reviewer_invocation_id": start["reviewer_invocation_id"], "host_isolation": isolation,
        "events": [
            {"ordinal": 1, "event_type": "REVIEW_SESSION_STARTED"},
            {"ordinal": 2, "event_type": "AUTHORITATIVE_VERDICT", "verdict": "ACCEPTED", "report_digest": "sha256:" + hashlib.sha256(json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest(), "verdict_digest": "sha256:" + hashlib.sha256(json.dumps({"verdict": report["verdict"], "effective": report["effective"]}, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()},
            {"ordinal": 3, "event_type": "REVIEW_SESSION_COMPLETED"},
        ],
        "status": "COMPLETED",
    }
    session["digest"] = "sha256:" + hashlib.sha256(json.dumps(session, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    append_event(
        run_root, "REVIEW_REQUESTED", actor="controller", attempt_id=attempt_id,
        stage_instance_id="tc-reviewer:canonical",
        artifact_digest=package["candidate_digest"],
    )
    publish_model_request(
        run_root, attempt_id, "tc-reviewer:canonical",
        model_id="model-reviewer", invocation_id=reviewer_invocation_id,
        input_digests=[package["candidate_digest"], package["package_digest"]],
    )
    publish_model_stage_artifact(run_root, attempt_id, "tc-reviewer:canonical", review)
    return session, package, review, candidate_receipt


def published_reviewer_ledger(run_root: Path, attempt_id: str, document: dict, *, bind_boundary: bool = True) -> str:
    from tools.pilot_state import publish_reviewer_session_ledger

    session, _package, _review, _receipt = reviewer_protocol_inputs(
        document, run_root, attempt_id, bind_boundary=bind_boundary,
    )
    return publish_reviewer_session_ledger(run_root, attempt_id, session)["digest"]


# ---- from tests/test_f1.py -----------------------------------------------------------------------

def api_main(capsys, argv: list[str]) -> tuple[int, dict]:
    from tools import api

    code = api.main(argv)
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def pipeline_main(capsys, argv: list[str]) -> tuple[int, dict]:
    from tools import run_pipeline

    code = run_pipeline.main(argv)
    out = capsys.readouterr().out
    body = out.rsplit("\nrun_id: ", 1)[0] if "\nrun_id: " in out else out
    return code, json.loads(body.strip())


def run_report_of(run: dict) -> dict:
    from tools.run_report import build_report

    return build_report(run["project"], Path(run["run_root"]).name)[0]


def opened_review(tmp_path: Path) -> dict:
    """A run with the candidate published and the review open (no verdict yet) — the shape of the report before a verdict."""
    run = generated_run(tmp_path)
    code, opened = open_review(run)
    assert code == 0, opened
    return run


def batch_request(run: dict, index: int) -> tuple[str, Path]:
    from tools.pilot_state import publish_generator_input, publish_model_request

    header = json.loads(Path(run["header"]).read_bytes())
    plan = json.loads(Path(run["plan"]).read_bytes())
    context = json.loads(Path(run["context"]).read_bytes())
    fragment = json.loads(Path(run["fragments"][index]).read_bytes())
    if index == 0:
        publish_generator_input(run["run_root"], run["attempt_id"], "header", header)
        publish_generator_input(run["run_root"], run["attempt_id"], "plan", plan)
    stage = f"tc-generator:{fragment['batch_id']}"
    publish_model_request(run["run_root"], run["attempt_id"], stage, model_id="model-generator", invocation_id=f"invoke-{index + 1}",
                          input_digests=[run["marker_digest"], context["digest"], fragment["plan_digest"], fragment["header_digest"]])
    return stage, Path(run["fragments"][index])
