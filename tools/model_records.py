"""The records of a step of the model: where the request, the answer and the selection of the context of a
stage lie and how they are read back with their checks, the parts of the context marker and the check of its sources (OpenSpec among
them), the exception of a step.

Either delivery carries this module.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from tools import execution_gate
from tools.confined_output import OutputConfinementError, read_confined_bytes
from tools.digests import digest_bytes
from tools.project_inventory import ContextFilesDrifted, ContextSelectionError, freeze_context_receipt, validate_context_receipt_binding
from tools.run_journal import REPAIR_GENERATOR, REPAIR_REVIEWER  # the two model stages after the result: their names are the journal's
from tools.run_store import AS_RECORDED as _AS_RECORDED, project_of, bound_bytes, read_mode, relative_to_project
from tools.schema_validation import StrictJsonError, loads_json_strict, schema_diagnostics
from tools.cases_import import CasesImportError, answer_links, docs_run, imported_value, run_csv
from tools.review_ledger import read_reviewer_session_ledger_with_state as _read_reviewer_session_ledger_with_state  # the names of the journal these bodies read
from tools.run_journal import (  # the names of the journal these bodies read
    CANDIDATE_STAGES,
    LEDGER_KIND,
    REWORK_KIND,
    REWORK_REVIEW_STAGE as _REWORK_REVIEW_STAGE,
    REWORK_STAGE as _REWORK_STAGE,
    append_event,
    closure_cached,
    derive_state,
    frozen_baseline,
    frozen_inventory as _frozen_inventory,
    is_left,
)
from tools.run_receipts import (  # the names of the journal these bodies read
    publication_in,
    read_attempt_receipt,
    read_attempt_receipt_with_state as _read_attempt_receipt_with_state,
    receipt_target as _receipt_target,
)
from tools.run_store import (  # the names of the journal these bodies read
    CLOSURE_CACHE as _CLOSURE_CACHE,
    DIGEST as _DIGEST,
    PACK_ROOT as _PACK_ROOT,
    SCHEMA_ROOT as _SCHEMA_ROOT,
    check_sealed_value as _check_sealed,
    parse_json_bytes as _parse_json_bytes,
    read_run,
    run_root_of as _run_root,
    validate_schema as _validate_schema,
)


class ContextDrifted(ValueError):
    """A file of the context is no longer the one the scan froze.  The words with the ready command are those of ``status``
    (``run_pipeline._drift_report``), and the refusal of a command takes them from there; these are of a reader that has no run to compare."""

    code = "CONTEXT_DRIFTED"

    def __init__(self, what: str = "файлы контекста изменились после scan") -> None:
        super().__init__(f"{self.code}: {what}; fix: верните их к состоянию на момент scan — прогон продолжится; "
                         "или начните новый прогон: повторите scan --new-run с теми же флагами")


def _context_selection_target(root: Path, attempt_id: str, receipt_digest: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", attempt_id) or not _DIGEST.fullmatch(receipt_digest):
        raise ValueError("invalid context selection identity")
    return root / "context-selections" / attempt_id / (receipt_digest.removeprefix("sha256:") + ".json")


def _model_stage_artifact_bytes(value: Mapping[str, Any]) -> bytes:
    try:
        return json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise ValueError("invalid model stage artifact") from error


def _model_stage_artifact_digest(value: Mapping[str, Any]) -> str:
    return digest_bytes(_model_stage_artifact_bytes(value))


def _model_request_target(root: Path, attempt_id: str, request_digest: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", attempt_id) or not _DIGEST.fullmatch(request_digest):
        raise ValueError("invalid model request identity")
    return root / "model-requests" / attempt_id / (
        request_digest.removeprefix("sha256:") + ".json"
    )


def _context_marker_parts(state: Mapping[str, Any], attempt_id: str) -> tuple[tuple[str, str | None] | None, list[tuple[str, str, str | None]]]:
    """``(requirements (request, response) or None, [(batch stage, request, response)…] in batch order)``."""
    requests: dict[str, str] = {}
    responses: dict[str, str] = {}
    for event in state["events"]:
        stage = str(event.get("stage_instance_id") or "")
        if event.get("attempt_id") != attempt_id or not stage.startswith("context-marker:") or stage == "context-marker:baseline":
            continue
        if event["event_type"] == "MODEL_REQUESTED":
            requests[stage] = str(event.get("artifact_digest"))
        elif event["event_type"] == "MODEL_RESPONSE_RECEIVED":
            responses[stage] = str(event.get("artifact_digest"))
    requirements = requests.get("context-marker:requirements")
    batches = [(stage, requests[stage], responses.get(stage)) for stage in sorted(requests) if stage.startswith("context-marker:batch-")]
    return (None if requirements is None else (requirements, responses.get("context-marker:requirements"))), batches


def _published_context_receipts(state: Mapping[str, Any], attempt_id: str, stage_instance_id: str) -> list[str]:
    """Every context receipt the attempt published, once each, in publication order: batch-NNN is the N-th of them.

    A recorded request binds the receipts published before it; reviewer evidence published later is not its input."""
    cutoff = next((event["seq"] for event in state["events"] if event.get("attempt_id") == attempt_id
                   and event["event_type"] == "MODEL_REQUESTED" and event.get("stage_instance_id") == stage_instance_id), None)
    return list(dict.fromkeys(str(event["artifact_digest"]) for event in state["events"]
                              if event.get("attempt_id") == attempt_id and event["event_type"] == "CONTEXT_SELECTED"
                              and (cutoff is None or event["seq"] < cutoff)))


def _part_receipts(inputs: Sequence[str], head: Sequence[str]) -> list[str]:
    """The receipts a part binds: ``[inventory, receipt…, answer]``; a run before FaT-P3 bound ``head`` — the documents and the inventory of
    the attempt — first, then its one receipt.  Anything else in a receipt's place is read as a receipt, and the check refuses it."""
    return [str(digest) for digest in (inputs[2:-1] if list(inputs[:2]) == list(head) else inputs[1:-1])]


def _context_marker_receipt_digests(
    project: Path, root: Path, state: Mapping[str, Any], attempt_id: str, stage_instance_id: str, inputs: Sequence[str],
) -> list[str]:
    """The context receipts a marker request binds after requirements and inventory.

    The requirements step binds none (documents only).  A part binds its receipts — one or more in a row, right after those of
    the parts before it — and then the requirements answer.  The merged ``context-marker:baseline`` of a marker in parts binds
    every part's receipts in part order (each receipt once, none skipped), the requirements answer and every part answer in the
    same order (an identical answer once); a single marker binds the receipts only, as before.
    """
    requirements, batches = _context_marker_parts(state, attempt_id)
    published = _published_context_receipts(state, attempt_id, stage_instance_id)
    baseline = frozen_baseline(root, next(row for row in state["attempts"] if row["attempt_id"] == attempt_id)) if batches or "batch-" in stage_instance_id else None
    head = [] if baseline is None else [baseline["requirements"]["digest"], baseline["inventory_digest"]]
    if stage_instance_id == "context-marker:requirements":
        if len(inputs) != 2:
            raise ValueError("context-marker requirements step binds the requirements and the inventory only")
        return []
    if stage_instance_id.startswith("context-marker:batch-"):
        if len(inputs) < 3 or requirements is None or requirements[1] is None or inputs[-1] != requirements[1]:
            raise ValueError("context-marker part must bind its context receipts and the requirements answer")
        number, receipts = int(stage_instance_id.rsplit("-", 1)[1]), _part_receipts(inputs, head)
        before = [_part_receipts(_read_model_request_with_state(project, root, state, attempt_id, stage, request)["input_digests"], head)
                  for stage, request, _response in batches if int(stage.rsplit("-", 1)[1]) < number]
        at = [published.index(digest) if digest in published else -1 for digest in receipts]
        start = sum(map(len, before)) if len(before) == number - 1 else number - 1  # every part before it holds one receipt at least
        if -1 in at or at != list(range(at[0], at[0] + len(at))) or at[0] < start or (len(before) == number - 1 and at[0] != start):
            raise ValueError(f"{stage_instance_id} must bind context receipts in a row after those of the parts before it, in publication order, none skipped")
        return receipts
    if not batches:
        if list(inputs[2:]) != published:
            raise ValueError("context-marker:baseline must bind every context receipt of the attempt, once, in publication order")
        return list(inputs[2:])
    if requirements is None or requirements[1] is None or any(response is None for _stage, _request, response in batches):
        raise ValueError("merged context-marker request requires every part answer")
    receipts = [digest for stage, request, _response in batches
                for digest in _part_receipts(_read_model_request_with_state(project, root, state, attempt_id, stage, request)["input_digests"], head)]
    if receipts != published:
        missing = [f"receipt {index}" for index, digest in enumerate(published, start=1) if digest not in receipts]
        raise ValueError(f"CONTEXT_MARKER_PARTS_INCOMPLETE: the parts must cover every context receipt of the attempt once, in order; missing {missing}")
    if list(inputs[2:]) != [*receipts, *dict.fromkeys([str(requirements[1]), *(str(response) for _stage, _request, response in batches)])]:
        raise ValueError("merged context-marker request must bind every part receipt, the requirements answer and every part answer in order")
    return receipts


def _context_marker_snapshots(
    project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any], stage_instance_id: str, inputs: Sequence[str],
    receipts: Sequence[str] | None = None,
) -> list[dict[str, str]]:
    """The OpenSpec sources of the receipts the request binds (or of ``receipts``), each checked against its bytes."""
    from tools.build_context import OPENSPEC_PATH as _OPENSPEC_PATH
    from tools.project_inventory import read_execution_baseline

    baseline = read_execution_baseline(project, root, root / "baselines" / (str(attempt["baseline_digest"]).removeprefix("sha256:") + ".json"))
    minimum = 2 if stage_instance_id == "context-marker:requirements" else 3
    head = [baseline["requirements"]["digest"], baseline["inventory_digest"]]
    if stage_instance_id.startswith("context-marker:batch-") and list(inputs[:1]) == head[1:]:
        head = head[1:]  # a part binds the inventory, not the documents again (the answer of the requirements step does)
    if baseline["digest"] != attempt["baseline_digest"] or list(inputs[:len(head)]) != head or len(inputs) < minimum:
        raise ValueError("context-marker inputs must bind baseline requirements, inventory, and authorized context receipts")
    snapshots: dict[str, dict[str, str]] = {}
    if receipts is None:
        receipts = _context_marker_receipt_digests(project, root, state, str(attempt["attempt_id"]), stage_instance_id, inputs)
    items: list[Mapping[str, Any]] = []
    for digest in receipts:
        receipt = read_context_selection(root, str(attempt["attempt_id"]), digest)
        if receipt["inventory_digest"] != baseline["inventory_digest"]:
            raise ValueError("context-marker receipt must bind the attempt inventory")
        items += receipt["files"]
    from tools.build_context import openspec_change_only, openspec_selected_changes, openspec_unnamed_baseline
    from tools.cases_import import cases_path

    named = _named_docs(project, root)
    base = openspec_change_only(named, [str(item["project_path"]).replace("\\", "/") for item in items], cases_path(root) is not None)
    proposals = {f"openspec/changes/{name}/proposal.md" for name in openspec_selected_changes(named)} if base else set()  # the «Impact» of a change only
    for item in items:
        path = item["project_path"].replace("\\", "/")
        if not _OPENSPEC_PATH.fullmatch(path) and not path.startswith("openspec/changes/archive/") and path not in proposals:
            continue
        raw = read_confined_bytes(project, project / "openspec", project / path)  # the project itself is no confined root
        if raw is None or "sha256:" + hashlib.sha256(raw).hexdigest() != item["content_digest"]:
            raise ValueError("context-marker OpenSpec source bytes drifted")
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("context-marker OpenSpec source is not UTF-8") from error
        snapshots[path] = {"path": path, "sha256": item["content_digest"], "content": content}
    for path, headings in _named_sections(project, root).items():
        if headings and path in snapshots:  # ``path#Section``: the composition takes the requirements that begin on these lines
            sections = run_sections(project, root, path, snapshots[path]["content"], headings)
            snapshots[path] = {**snapshots[path], "ranges": [(section.first, section.last) for section in sections]}
    if not base:
        return [row for row in snapshots.values() if not (named and openspec_unnamed_baseline(row["path"], named))]  # the areas --docs does not name are context, no requirements
    # change only: the spec.md of an area of the change is the base of the composition, the other spec.md and the
    # proposal give the neighbours — both marked, neither gives a requirement of the run; no mark at all in any other run
    return [{**row, "base": True} if row["path"] in base else
            {**row, "context": True} if row["path"] in proposals or openspec_unnamed_baseline(row["path"], named) else row for row in snapshots.values()]


def openspec_snapshots(project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The OpenSpec sources of the context receipts of ``attempt``, checked against their bytes, as the requirements step of the marker
    composes them (the view «было → стало» of the generator reads the same)."""
    baseline, stage = frozen_baseline(root, attempt), "context-marker:requirements"
    return _context_marker_snapshots(project, root, state, attempt, stage, [baseline["requirements"]["digest"], baseline["inventory_digest"]],
                                     _published_context_receipts(state, str(attempt["attempt_id"]), stage))


def _named_docs(project: Path, root: Path) -> list[str]:
    """The files ``--docs`` named, as the project's own paths (from the root, forward slashes) however they were typed."""
    from tools.doc_sections import resolve_spec

    return [relative_to_project(project.resolve(), resolve_spec(project, doc)[0]) for doc in (read_run(root)["manifest"].get("scan_request") or {}).get("docs") or []]


def _named_sections(project: Path, root: Path) -> dict[str, list[str]]:
    """path → the headings ``--docs`` names of the file (none: the whole file), the paths as ``_named_docs`` gives them."""
    from tools.doc_sections import resolve_spec  # a --docs value is split as the scan splits it

    named: dict[str, list[str]] = {}
    for doc in (read_run(root)["manifest"].get("scan_request") or {}).get("docs") or []:
        path, heading = resolve_spec(project, doc)
        headings = named.setdefault(relative_to_project(project.resolve(), path), [])
        if heading and heading not in headings:
            headings.append(heading)
    return named


def _validate_context_marker_sources(
    project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any], request: Mapping[str, Any], value: Mapping[str, Any], *, recorded: bool = False,
) -> None:
    from tools.build_context import openspec_diagnostics
    from tools.context_marker_merge import merge_marker_artifacts, requirements_of

    stage_instance_id = str(request["stage_instance_id"])
    attempt_id = str(attempt["attempt_id"])
    defect = (read_run(root)["manifest"].get("scan_request") or {}).get("defect")
    if not recorded and stage_instance_id in ("context-marker:requirements", "context-marker:baseline") and defect:
        execution_gate.from_mode_b("defect_source", "check_marker")[0](root, value)
    snapshots = [] if _read_as_recorded(root) else _context_marker_snapshots(project, root, state, attempt, stage_instance_id, request["input_digests"])  # as_recorded
    requirements, batches = _context_marker_parts(state, attempt_id)
    if stage_instance_id.startswith("context-marker:batch-"):
        answer = _read_model_stage_artifact_with_state(project, root, state, attempt_id, "context-marker:requirements", str(requirements[1]))["artifact"]
        if requirements_of(value) != requirements_of(answer):
            raise ValueError("CONTEXT_MARKER_REQUIREMENTS_CHANGED: a part may add code observations only, not change the requirements")
        return
    if stage_instance_id != "context-marker:baseline":
        return  # the requirements step: OpenSpec is reconciled on its write (_reconcile_requirements_openspec) and on the merged marker
    if batches:
        # The merged marker is a pure function of the recorded answers: it is recomputed on every write and read.
        answer = _read_model_stage_artifact_with_state(project, root, state, attempt_id, "context-marker:requirements", str(requirements[1]))["artifact"]
        parts = [_read_model_stage_artifact_with_state(project, root, state, attempt_id, stage, str(response))["artifact"]
                 for stage, _request, response in batches]
        from tools.cases_import import run_marker_requirements

        # an import with documents; False: a marker merged before the headers of HTTP were read
        if not any(dict(value) == merge_marker_artifacts(answer, parts, run_marker_requirements(root, attempt, answer, headers)) for headers in (True, False)):
            raise ValueError("merged context-marker artifact differs from the merge of its parts")
        from tools.cases_import import is_code_requirements

        if is_code_requirements(root, attempt, answer):
            return  # the requirements of an import without documents are its cases, not an OpenSpec reading
    if snapshots and not defect:  # of a defect run the one requirement is that of its description, the documents are there to compare with.  A merged marker holds the
        # requirements answer as it was written: its rules may be those of 0.10.1
        diagnostics = openspec_diagnostics(dict(value), snapshots, recorded=recorded or bool(batches))
        if diagnostics:
            raise ValueError("CONTEXT_MARKER_OPENSPEC: context-marker OpenSpec reconciliation failed: " + json.dumps(diagnostics, ensure_ascii=False))


def _validate_model_request_predecessors(
    project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any],
    stage_instance_id: str, invocation_id: str, inputs: Sequence[str],
    request_seq: int | None = None,
) -> None:
    """Bind generator/reviewer requests to their exact durable predecessors."""
    stage = stage_instance_id.split(":", 1)[0]
    if stage not in {"tc-generator", "tc-reviewer"}:
        return
    attempt_id = str(attempt["attempt_id"])
    events = [event for event in state["events"] if event.get("attempt_id") == attempt_id]
    cutoff = request_seq if request_seq is not None else state["events"][-1]["seq"] + 1
    if stage_instance_id == _REWORK_STAGE:  # the rework is asked for after the first review sent cases back (its receipt is in the journal before the request)
        if not any(event["event_type"] == "ARTIFACT_PUBLISHED" and event.get("kind") == REWORK_KIND and event["seq"] < cutoff for event in events):
            raise ValueError("tc-generator:rework-1 is requested only after the first review sent cases back")
    elif stage_instance_id == _REWORK_REVIEW_STAGE:  # the review of the rework: asked for on the answer of the generator of the rework
        if not any(event["event_type"] == "REVIEW_REQUESTED" and event.get("stage_instance_id") == stage_instance_id and event["seq"] < cutoff
                   and event.get("artifact_digest") == inputs[0] for event in events):
            raise ValueError("tc-reviewer:rework-1 is requested only on the review request of the answer of the rework")
    elif stage == "tc-generator":
        from tools.project_inventory import read_execution_baseline

        markers = [event for event in events if event.get("stage_instance_id") == "context-marker:baseline" and event["event_type"] == "MODEL_RESPONSE_RECEIVED"]
        # from batch 2 a fifth input — the capabilities of the earlier batches (its receipt)
        # the exact list (M context receipts) is checked at publish time by _expected_model_inputs
        if len(inputs) < 4 or len(markers) != 1 or markers[0]["seq"] >= cutoff or inputs[0] != markers[0].get("artifact_digest"):
            raise ValueError("tc-generator input digests must bind its prior marker, context, plan, and header")
        _read_model_stage_artifact_with_state(project, root, state, attempt_id, "context-marker:baseline", inputs[0])
        context = read_context_selection(root, attempt_id, inputs[1])
        baseline = read_execution_baseline(project, root, root / "baselines" / (str(attempt["baseline_digest"]).removeprefix("sha256:") + ".json"))
        selected = [event for event in events if event["event_type"] == "CONTEXT_SELECTED" and event.get("artifact_digest") == inputs[1] and event["seq"] < cutoff]
        if baseline["digest"] != attempt["baseline_digest"] or context["inventory_digest"] != baseline["inventory_digest"] or not selected:
            raise ValueError("tc-generator context must bind its prior attempt inventory selection")
    else:
        boundary = _read_attempt_receipt_with_state(project, root, state, attempt_id, "reviewer-session-boundary", "ARTIFACT_PUBLISHED")["record"]
        ledger = _read_reviewer_session_ledger_with_state(project, root, state, attempt_id)  # only the package binding is wanted, the same in every revision
        package = ledger["package_binding"]
        reviews = [event for event in events if event["event_type"] == "REVIEW_REQUESTED" and event.get("stage_instance_id") == stage_instance_id]
        prior_boundary = any(event["event_type"] == "ARTIFACT_PUBLISHED" and event.get("artifact_digest") == boundary["digest"] and event["seq"] < cutoff for event in events)
        prior_ledger = any(event["event_type"] == "ARTIFACT_PUBLISHED" and event.get("kind") == LEDGER_KIND and event["seq"] < cutoff for event in events)
        if (
            list(inputs) != [boundary["canonical_branch_digest"], boundary["package_digest"]]
            or invocation_id != boundary["reviewer_invocation_id"]
            or package.get("candidate_digest") != boundary["canonical_branch_digest"]
            or package.get("package_digest") != boundary["package_digest"]
            or len(reviews) != 1
            or reviews[0].get("artifact_digest") != boundary["canonical_branch_digest"]
            or reviews[0]["seq"] >= cutoff
            or not prior_boundary or not prior_ledger
        ):
            raise ValueError("tc-reviewer input digests and invocation must bind its prior candidate and reviewer boundary")


def _is_context_selection(root: Path, attempt_id: str, digest: str) -> bool:
    try:
        read_context_selection(root, attempt_id, digest)
    except ContextDrifted:
        raise  # a changed file is said so, not as a fragment that does not match its request
    except (ValueError, OSError):
        return False
    return True


def _validate_generator_artifact_binding(root: Path, attempt_id: str, request: Mapping[str, Any], value: Mapping[str, Any]) -> None:
    if request["stage"] != "tc-generator" or request.get("stage_instance_id") == _REWORK_STAGE:
        return
    inputs = request["input_digests"]
    context = read_context_selection(root, attempt_id, inputs[1])
    # plan and header follow the context receipts of the plan — one, or its list
    after = inputs.index(value.get("plan_digest"), 2) if value.get("plan_digest") in inputs[2:] else 2
    if (
        [value.get("context_receipt_digest"), value.get("plan_digest"), value.get("header_digest")] != [inputs[1], *inputs[after:after + 2]]
        or any(not _is_context_selection(root, attempt_id, digest) for digest in inputs[2:after])
        or value.get("context_receipt") != context
    ):
        raise ValueError("generator fragment must match its request and stored context receipt")


def _read_model_request_with_state(
    project: Path,
    root: Path,
    state: Mapping[str, Any],
    attempt_id: str,
    stage_instance_id: str,
    request_digest: str,
) -> Mapping[str, Any]:
    target = _model_request_target(root, attempt_id, request_digest)
    try:
        raw = read_confined_bytes(project, root, target)
        value = _parse_json_bytes(raw, "model request") if raw is not None else None
    except (OutputConfinementError, OSError, ValueError) as error:
        raise ValueError("model request is unreadable") from error
    stage = stage_instance_id.split(":", 1)[0]
    declaration = _MODEL_STAGE_REGISTRY.get(stage)
    if not isinstance(value, Mapping) or declaration is None:
        raise ValueError("model request is unbound")
    _check_sealed(value, "model request")
    _validate_schema("model-request.schema.json", value)
    attempt = next(
        (item for item in state["attempts"] if item["attempt_id"] == attempt_id), None,
    )
    run_id = attempt.get("run_id") if isinstance(attempt, Mapping) else None
    role, role_policy = declaration
    events = [
        event for event in state["events"]
        if event.get("event_type") == "MODEL_REQUESTED"
        and event.get("attempt_id") == attempt_id
        and event.get("stage_instance_id") == stage_instance_id
        and event.get("artifact_digest") == request_digest
    ]
    expected_batch = stage_instance_id.split(":", 1)[1] if stage == "tc-generator" else None
    if (
        attempt is None
        or value.get("digest") != request_digest
        or value.get("run_id") != run_id
        or value.get("attempt_id") != attempt_id
        or value.get("stage_instance_id") != stage_instance_id
        or value.get("stage") != stage
        or value.get("role") != role
        or value.get("role_policy") != role_policy
        or len(events) != 1
        or events[0].get("batch_id") != expected_batch
    ):
        raise ValueError("model request is unbound")
    _validate_model_request_predecessors(
        project, root, state, attempt, stage_instance_id, value["invocation_id"],
        value["input_digests"], events[0]["seq"],
    )
    return dict(value)


def _undeclared_capabilities(fragment: Mapping[str, Any]) -> list[str]:
    """The capabilities the steps of a fragment use and its ``operation_capabilities`` do not declare (those of an earlier batch, not copied)."""
    declared = {row.get("capability_id") for row in fragment.get("operation_capabilities") or [] if isinstance(row, Mapping)}
    used = {step["operation"]["capability_id"] for case in fragment.get("test_cases") or [] if isinstance(case, Mapping) for step in case.get("steps") or []
            if isinstance(step, Mapping) and isinstance(step.get("operation"), Mapping) and step["operation"].get("kind") == "project_action"
            and isinstance(step["operation"].get("capability_id"), str)}
    return sorted(used - declared)


def _validate_model_stage_artifact(stage_instance_id: str, value: Mapping[str, Any]) -> None:
    if stage_instance_id.startswith("context-marker:"):
        schema_name = "context-marker-output.schema.json"
    elif stage_instance_id == _REWORK_STAGE:
        return  # its form and its cases are checked against the journal (``check_rework_answer``): no schema stands for the cases alone
    elif stage_instance_id.startswith("tc-generator:"):
        schema_name = "candidate-fragment.schema.json"
        batch_id = stage_instance_id.split(":", 1)[1]
        body = {key: item for key, item in value.items() if key != "digest"}
        context = value.get("context_receipt")
        context_body = {
            key: item for key, item in context.items() if key != "digest"
        } if isinstance(context, Mapping) else {}
        if value.get("batch_id") != batch_id:
            raise ValueError(f"MODEL_STAGE_ARTIFACT_INVALID: {stage_instance_id}: в слоте лежит фрагмент пачки {value.get('batch_id')}, а ответ этой стадии — фрагмент "
                             f"пачки {batch_id}; fix: положи в слот фрагмент пачки {batch_id} (batch_id и namespace — из плана); ничего не записано, "
                             "отдай его единственным повтором стадии (--transport-attempts 2)")
        if (
            value.get("digest") != _model_stage_artifact_digest(body)
            or not isinstance(context, Mapping)
            or context.get("digest") != _model_stage_artifact_digest(context_body)
        ):
            raise ValueError("invalid generator fragment artifact")
    elif stage_instance_id in ("tc-reviewer:canonical", _REWORK_REVIEW_STAGE):
        schema_name = "tc-reviewer-output.schema.json"
    elif stage_instance_id == REPAIR_GENERATOR:
        schema_name, revision_path = "tc-to-autotest-repair-output.schema.json", None  # an answer of the repair: no revision of the automation, its own form
    elif stage_instance_id == REPAIR_REVIEWER:
        schema_name, revision_path = "autotest-reviewer-repair-output.schema.json", None
    elif stage_instance_id.startswith("tc-to-autotest:"):
        schema_name, revision_path = "tc-to-autotest-output.schema.json", ("automation_revision",)
    elif stage_instance_id.startswith("autotest-reviewer:"):
        schema_name, revision_path = "autotest-reviewer-output.schema.json", ("autotest_review", "automation_revision")
    else:
        raise ValueError("unsupported model stage artifact")
    diagnostics = schema_diagnostics(dict(value), _SCHEMA_ROOT / schema_name, _PACK_ROOT)
    if not diagnostics and stage_instance_id.startswith(("tc-to-autotest:", "autotest-reviewer:")) and revision_path is not None:  # the revision once the schema holds the path (artifacts may be null)
        revision, wanted = value["artifacts"], stage_instance_id.rsplit(":r", 1)[1]
        for key in revision_path:
            revision = revision[key]
        if str(revision) != wanted:
            diagnostics = [{"path": "/artifacts/" + "/".join(revision_path), "code": "STAGE_REVISION", "message": f"номер ревизии — из имени стадии: {wanted}"}]
    if diagnostics:  # the same retry_prompt validate_artifact gives, so the one retry needs no second command
        from tools.validate_artifact import retry_prompt

        missing = _undeclared_capabilities(value) if stage_instance_id.startswith("tc-generator:BATCH-") and any(str(row.get("path") or "").endswith("/semantic_type") for row in diagnostics) else []
        cause = (f"возможная причина semantic_type: capability {', '.join(missing[:5])}{' …' if len(missing) > 5 else ''} нет в operation_capabilities этого фрагмента, а тип берётся из неё; "
                 "скопируй её слово в слово из входа prior_capabilities (capabilities прошлых пачек) в operation_capabilities этого фрагмента; ") if missing else ""
        raise ModelStageArtifactInvalid(
            f"invalid model stage artifact: {stage_instance_id} does not pass {schema_name}: "
            + "; ".join(f"{row['path'] or '/'} {row['code']}" for row in diagnostics[:3])
            + (f" and {len(diagnostics) - 3} more" if len(diagnostics) > 3 else "")
            + "; fix: " + cause + "give the role its original input and this retry_prompt, then submit --transport-attempts 2 — "
            "nothing is written; retry_prompt:\n"
            + retry_prompt(dict(value), diagnostics, "python -m tools.validate_artifact schemas/" + schema_name + " <файл ответа>"),  # the name is one of the closed list above
            row_codes=[str(row["code"]) for row in diagnostics],
        )


def _model_stage_artifact_target(root: Path, attempt_id: str, content_digest: str) -> Path:
    if (
        not re.fullmatch(r"[0-9a-f]{32}", attempt_id)
        or not _DIGEST.fullmatch(content_digest)
    ):
        raise ValueError("invalid model stage artifact identity")
    return root / "model-stage-artifacts" / attempt_id / (
        content_digest.removeprefix("sha256:") + ".json"
    )


def _read_model_stage_artifact_with_state(
    project: Path,
    root: Path,
    state: Mapping[str, Any],
    attempt_id: str,
    stage_instance_id: str,
    content_digest: str,
) -> Mapping[str, Any]:
    """Inside one closure a stage answer is read and checked once — its bytes are content-addressed and its request and
    predecessors are earlier events of an append-only journal, so a second read of the same digest checks the same things."""
    kept = _CLOSURE_CACHE.get()
    key = ("stage-artifact", str(root), attempt_id, stage_instance_id, content_digest, read_mode(root))
    if kept is not None and key in kept:
        return copy.deepcopy(kept[key])
    result = _read_model_stage_artifact_checked(project, root, state, attempt_id, stage_instance_id, content_digest)
    if kept is not None:
        kept[key] = copy.deepcopy(result)
    return result


def _read_model_stage_artifact_checked(
    project: Path,
    root: Path,
    state: Mapping[str, Any],
    attempt_id: str,
    stage_instance_id: str,
    content_digest: str,
) -> Mapping[str, Any]:
    target = _model_stage_artifact_target(root, attempt_id, content_digest)
    try:
        raw = read_confined_bytes(project, root, target)
        value = loads_json_strict(raw.decode("utf-8")) if raw is not None else None
    except (OutputConfinementError, OSError, UnicodeDecodeError, StrictJsonError) as error:
        raise ValueError("model stage artifact is unreadable") from error
    attempt = next(
        (item for item in state["attempts"] if item["attempt_id"] == attempt_id), None,
    )
    events = [
        event for event in state["events"]
        if event.get("attempt_id") == attempt_id
        and event.get("stage_instance_id") == stage_instance_id
    ]
    requests = [event for event in events if event.get("event_type") == "MODEL_REQUESTED"]
    responses = [
        event for event in events
        if event.get("event_type") == "MODEL_RESPONSE_RECEIVED"
        and event.get("artifact_digest") == content_digest
    ]
    candidates = [
        event for event in events
        if event.get("event_type") == "CANDIDATE_PUBLISHED"
        and event.get("artifact_digest") == content_digest
    ]
    event_binding_valid = (
        len(requests) == 1
        and len(responses) == 1
        and requests[0]["seq"] < responses[0]["seq"]
        and (
            len(candidates) == 1 and responses[0]["seq"] < candidates[0]["seq"]
            if stage_instance_id.startswith(CANDIDATE_STAGES)
            else not candidates
        )
    )
    if (
        attempt is None
        or not isinstance(value, Mapping)
        or raw != _model_stage_artifact_bytes(value)
        or "sha256:" + hashlib.sha256(raw).hexdigest() != content_digest
        or not event_binding_valid
    ):
        raise ValueError("model stage artifact is unbound")
    request = _read_model_request_with_state(
        project, root, state, attempt_id, stage_instance_id,
        str(requests[0].get("artifact_digest", "")),
    )
    _validate_model_stage_artifact(stage_instance_id, value)
    if stage_instance_id.startswith("context-marker:"):
        _validate_context_marker_sources(project, root, state, attempt, request, value, recorded=True)
    _validate_generator_artifact_binding(root, attempt_id, request, value)
    return {
        "artifact": dict(value),
        "byte_count": len(raw),
        "content_digest": content_digest,
        "path": str(target.relative_to(root)).replace("\\", "/"),
    }


# the runs read as they were recorded (``as_recorded``): the sources of a carry; the mode lives in the run store, whose cache keys hold it


@contextmanager
def as_recorded(run_root: Path) -> Iterator[None]:
    """Inside this block the journal of the run *run_root* — the source of a carry, whose documents the new run holds changed — is read as it was
    recorded: its context receipts are not compared with the files of the project again (``live``), nor the OpenSpec sources its marker was reconciled
    with.  Every digest, event and chain holds as ever, and each answer was checked against the files when it was written."""
    token = _AS_RECORDED.set(_AS_RECORDED.get() | {str(Path(run_root).resolve())})
    try:
        yield
    finally:
        _AS_RECORDED.reset(token)


_read_as_recorded = read_mode


def of_run(root: Path) -> Mapping[str, Any] | None:
    """``{run_id, base_digest}`` of a run that complements another, from its manifest; None for any other run (and where the manifest does not read)."""
    try:
        found = read_run(Path(root))["manifest"].get("scan_request", {}).get("complement")
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return None
    return found if isinstance(found, Mapping) else None


def generator_receipts(receipts: Sequence[Mapping[str, Any]], named: Sequence[str] | None) -> list[dict[str, Any]]:
    """The receipts as the generator reads them: only the ``context_files`` of its plan, all the files where the plan names none."""
    return [dict(item) if named is None else {**item, "files": [row for row in item["files"] if row["project_path"] in named]} for item in receipts]


def read_context_selection(run_root: Path, attempt_id: str, receipt_digest: str, *, live: bool = True, state: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
    """Read a C-lite receipt only when immutable bytes and attempt event both bind it. Once per closure — the receipt is
    content-addressed and its event is in the journal for good.  ``live=False`` (the receipt of a reuse source, compared as it was recorded) does not
    read the files of the project again: the digest of the body, the frozen inventory and the event still bind it."""
    live = live and not _read_as_recorded(run_root)
    kept = _CLOSURE_CACHE.get()
    key = ("context-selection", str(run_root), attempt_id, receipt_digest, live)
    if kept is not None and key in kept:
        return copy.deepcopy(kept[key])
    receipt = _read_context_selection_checked(run_root, attempt_id, receipt_digest, live, state)
    if kept is not None:
        kept[key] = copy.deepcopy(receipt)
    return receipt


def _read_context_selection_checked(run_root: Path, attempt_id: str, receipt_digest: str, live: bool = True, state: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
    project, root = _run_root(run_root)
    target = _context_selection_target(root, attempt_id, receipt_digest)
    try:
        raw = read_confined_bytes(project, root, target)
        if raw is None:
            raise FileNotFoundError(str(target.name))
        receipt = loads_json_strict(raw.decode("utf-8"))
        if not isinstance(receipt, dict):
            raise ContextSelectionError("context receipt is not an object")
        inventory = _frozen_inventory(project, root, str(receipt.get("inventory_digest", "")))
        if live:
            validate_context_receipt_binding(inventory, project, receipt)
        else:
            body = json.dumps({key: value for key, value in receipt.items() if key != "digest"}, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")  # as the scan sealed it
            if receipt.get("digest") != "sha256:" + hashlib.sha256(body).hexdigest() or receipt.get("inventory_digest") != inventory.get("digest"):
                raise ContextSelectionError("context receipt digest or inventory binding is invalid")
    except ContextFilesDrifted as error:  # not a damaged receipt: the project moved under it
        raise ContextDrifted() from error
    except (OSError, UnicodeDecodeError, StrictJsonError, ContextSelectionError, OutputConfinementError) as error:
        raise ValueError("invalid context selection readback") from error
    state = state if state is not None else derive_state(root)
    attempt = next((item for item in state["attempts"] if item["attempt_id"] == attempt_id), None)
    batch_id = f"review-{receipt['batch_index']:04d}"
    event = next((item for item in state["events"] if item["event_type"] == "CONTEXT_SELECTED" and item.get("attempt_id") == attempt_id and item.get("batch_id") == batch_id and item.get("artifact_digest") == receipt_digest), None)
    if attempt is None or event is None or receipt.get("digest") != receipt_digest:
        raise ValueError("unbound context selection receipt")
    return receipt


class ModelStageArtifactInvalid(ValueError):
    """A model answer that does not pass its schema; the message carries the retry_prompt, ``row_codes`` the codes of its rows (for the
    journal of refusals only: identifiers, no text)."""

    code = "MODEL_STAGE_ARTIFACT_INVALID"

    def __init__(self, message: str = "", row_codes: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.row_codes = tuple(row_codes)


def automation_artifact(root: Path, events: Sequence[Mapping[str, Any]]) -> Any:
    """The newest ``tc-to-autotest`` answer of the run, by its journal digest."""
    response = next((event for event in reversed(events) if event["event_type"] == "MODEL_RESPONSE_RECEIVED"
                     and str(event.get("stage_instance_id")).startswith("tc-to-autotest:") and not str(event.get("stage_instance_id")).endswith(":repair")), None)  # the repair answer is no automation
    if not response:
        return None

    try:  # by the journal (the stage, the digest, the bytes checked), not the first file of that name in the run
        return read_model_stage_artifact(root, str(response["attempt_id"]), str(response["stage_instance_id"]), str(response["artifact_digest"]))["artifact"]
    except (KeyError, OSError, TypeError, ValueError):
        return None


def run_pack(root: Path, attempt_id: str) -> str | None:
    """The ``skill_pack_digest`` that the marker's request of the attempt recorded, or None: a run before the fingerprint, a run with no
    request of the marker, or a request that does not read."""
    from tools import run_journal

    try:
        asked = next((event for event in run_journal.derive_state(root)["events"] if event.get("attempt_id") == attempt_id
                      and event["event_type"] == "MODEL_REQUESTED" and str(event.get("stage_instance_id")).startswith("context-marker")), None)
        value = asked and read_model_request(root, attempt_id, str(asked["stage_instance_id"]), str(asked["artifact_digest"])).get("skill_pack_digest")
    except (KeyError, OSError, TypeError, ValueError):
        return None
    return value if isinstance(value, str) else None


# public names of the same objects: what the modules above take from here
context_marker_parts = _context_marker_parts
context_marker_receipt_digests = _context_marker_receipt_digests
part_receipts = _part_receipts
context_marker_snapshots = _context_marker_snapshots
context_selection_target = _context_selection_target
model_request_target = _model_request_target
model_stage_artifact_bytes = _model_stage_artifact_bytes
model_stage_artifact_digest = _model_stage_artifact_digest
model_stage_artifact_target = _model_stage_artifact_target
named_docs = _named_docs
named_sections = _named_sections
published_context_receipts = _published_context_receipts
read_model_request_with_state = _read_model_request_with_state
read_model_stage_artifact_with_state = _read_model_stage_artifact_with_state
validate_context_marker_sources = _validate_context_marker_sources
validate_generator_artifact_binding = _validate_generator_artifact_binding
validate_model_request_predecessors = _validate_model_request_predecessors
validate_model_stage_artifact = _validate_model_stage_artifact


def requirements_answer(root: Path, attempt_id: str) -> Mapping[str, Any]:
    """The recorded answer of ``context-marker:requirements``; refused while there is none."""
    from tools import run_journal

    answered = [event for event in run_journal.derive_state(root)["events"] if event.get("attempt_id") == attempt_id
                and event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == "context-marker:requirements"]
    if not answered:
        raise CasesImportError("IMPORT_LINKS_NOT_ANSWERED", "нет ответа context-marker:requirements")
    return read_model_stage_artifact(root, attempt_id, "context-marker:requirements", str(answered[-1]["artifact_digest"]))["artifact"]


def run_skeleton(root: Path, attempt: Mapping[str, Any]) -> dict[str, Any] | None:
    """The skeleton of an import run as its CSV (and, with documents, the links of the requirements answer) gives it.  A run that recorded it by the rules
    before the headers of HTTP goes on with what it recorded: every reader of the run gets one skeleton."""
    found = run_csv(root, attempt)
    if found is None:
        return None
    given: dict[str, Any] = {}
    if docs_run(root):
        given["requirements"], given["links"] = answer_links(requirements_answer(root, str(attempt["attempt_id"])))
    value, recorded = imported_value(*found, **given), _recorded_skeleton(root, str(attempt["attempt_id"]))
    if recorded is None or recorded == value:
        return value
    for headers in (True, False):  # code computes each: a file of the run only chooses between them
        former = imported_value(*found, **given, headers=headers, blocks=False)
        if recorded == former:
            return former
    return value


def _recorded_skeleton(root: Path, attempt_id: str) -> Any:
    """The skeleton the receipt of the attempt holds, as the file says it (the journal is not asked: its check of the receipt calls ``run_skeleton``); else None."""
    from tools.confined_output import read_confined_bytes  # both wait for the one caller of a run: reading a CSV needs neither
    from tools.run_receipts import receipt_target  # the place of the receipt, read as it stands: no check of the journal, which would come back here

    root = Path(root).resolve()
    try:
        data = read_confined_bytes(project_of(root), root, receipt_target(root, attempt_id, "imported-cases"))
        return None if data is None else json.loads(data).get("imported")
    except (AttributeError, OSError, ValueError):
        return None


def run_sections(project: Path, root: Path, path: str, text: str, names: Sequence[str]) -> list[Any]:
    """The sections *names* of the document *path* (its text: *text*) with the lines the scan of this run took: the view of them in the folder of the run says by which reading of the
    headings it was made — a run begun by an earlier package keeps its own."""
    from tools.doc_sections import SectionMissing, find_section, headings, view, view_name  # as ``_context_marker_snapshots``

    if headings(text) != headings(text, True):
        held = read_confined_bytes(project, root, root / "doc-sections" / view_name(path, names))
        with suppress(SectionMissing):
            former = [find_section(text, name, path, True) for name in names]
            if held is not None and held == view(text, former, path).encode("utf-8"):
                return former
    return [find_section(text, name, path) for name in names]


def _named_texts(project: Path, root: Path, attempt: Mapping[str, Any], receipts: Sequence[str]) -> dict[str, str]:
    """The plain documents ``--docs`` names (whole files), read where the receipts hold them, by the digest."""
    from tools.output_guard import OutputRefused

    named, texts = set(_named_docs(project, root)), {}
    for digest in receipts:
        for item in read_context_selection(root, str(attempt["attempt_id"]), digest)["files"]:
            path = item["project_path"].replace("\\", "/")
            if path in named:
                try:
                    raw = bound_bytes(project, path, item["content_digest"])
                except (OSError, OutputRefused):  # a document that is gone or is no plain file is no check here: its drift stops the plan stage (_context_documents)
                    continue
                if raw is not None:
                    texts[path] = raw.decode("utf-8", errors="replace")
    return texts


def _attempt_of(state: Mapping[str, Any], attempt_id: str) -> Mapping[str, Any]:
    """The attempt of the journal, or a refusal: an id the journal does not know is no ``StopIteration``."""
    attempt = next((item for item in state["attempts"] if item["attempt_id"] == attempt_id), None)
    if attempt is None:
        raise ValueError("unknown attempt")
    return attempt


def read_model_stage_artifact(
    run_root: Path, attempt_id: str, stage_instance_id: str, content_digest: str, state: Mapping[str, Any] | None = None,
) -> Mapping[str, Any]:
    """Read exact content-addressed model output bytes and revalidate their stage identity; ``state``: the journal the caller has derived."""
    project, root = _run_root(run_root)
    return _read_model_stage_artifact_with_state(
        project, root, state if state is not None else derive_state(root), attempt_id, stage_instance_id, content_digest,
    )


_GENERATOR_INPUT_KINDS = {"plan": "batch-plan", "header": "generator-header"}


def rework_round_bound(state: Mapping[str, Any], attempt_id: str) -> bool:  # a ``rework-round`` file the journal does not bind is no receipt and no damage
    return publication_in(state, attempt_id, REWORK_KIND) is not None


def rework_round_if_present(run_root: Path, attempt_id: str) -> Mapping[str, Any] | None:
    """The receipt ``rework-round`` read back, or None where the review did not send cases back for a rework."""
    project, root = _run_root(run_root)
    if not rework_round_bound(derive_state(root), attempt_id):
        return None  # a file the journal does not bind is no receipt (the repeat of a cut submit writes it again through publish_bound): not read, nothing written
    target = _receipt_target(root, attempt_id, "rework-round")
    try:
        raw = read_confined_bytes(project, root, target)
    except OutputConfinementError as error:
        raise ValueError("unsafe rework-round path") from error
    return None if raw is None else read_attempt_receipt(root, attempt_id, "rework-round", "ARTIFACT_PUBLISHED")["record"]


def _imported_cases(project: Path, root: Path, state: Mapping[str, Any], attempt_id: str) -> Mapping[str, Any] | None:
    """The published skeleton of an import run; None for a run without --cases; refused when not yet published."""
    from tools.cases_import import cases_path

    if cases_path(root) is None:
        return None
    try:
        return _read_attempt_receipt_with_state(project, root, state, attempt_id, "imported-cases", "ARTIFACT_PUBLISHED")["record"]["imported"]
    except (ValueError, OSError, KeyError) as error:
        raise ModelInputsMismatch("MODEL_INPUTS_MISMATCH: the cases of the import are not published; fix: prepare --stage "
                                  "context-marker:requirements") from error


def own_cases(project: Path, root: Path, state: Mapping[str, Any], attempt_id: str, *answers: Any) -> frozenset[str]:
    """The ids of the cases of *answers* that are the person's (``cases_import.own_case_ids``): by the receipt of the import, whatever Key a case has; none in a run without ``--cases``."""
    from tools.cases_import import own_case_ids  # the import is above this module: read where an answer is judged

    try:
        imported = _imported_cases(project, root, state, attempt_id)
    except ModelInputsMismatch:  # not published yet: the check of the inputs refuses the answer in its own words
        return frozenset()
    return frozenset().union(*(own_case_ids(answer, imported) for answer in answers))


class ModelInputsMismatch(ValueError):
    """A model request whose input digests are not the ones the journal fixes."""

    code = "MODEL_INPUTS_MISMATCH"


class ModelReuseMismatch(ValueError):
    """The answer to a reuse request is not the source answer byte for byte."""

    code = "MODEL_REUSE_MISMATCH"


class ReuseSourceInvalid(ValueError):
    """A file of the reuse source does not read as the journal of that run binds it (the message names the file); nothing is written to the new run."""

    code = "REUSE_SOURCE_INVALID"

    @classmethod
    def of(cls, name: str, run_id: str, error: BaseException) -> "ReuseSourceInvalid":
        """The refusal over the *error* the file gave: its words without its fix — that one is for the command that reads the run itself, and cut short it was taken for this one's."""
        return cls(f"REUSE_SOURCE_INVALID: {name} прогона {run_id}: {str(error).split('; fix: ', 1)[0][:200]}")


def context_receipts(root: Path, attempt_id: str, state: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The context receipts of the attempt in batch_index order."""
    digests = dict.fromkeys(str(event["artifact_digest"]) for event in state["events"] if event.get("attempt_id") == attempt_id and event["event_type"] == "CONTEXT_SELECTED")
    try:
        return sorted((read_context_selection(root, attempt_id, digest, state=state) for digest in digests), key=lambda receipt: int(receipt["batch_index"]))
    except ValueError as error:  # the receipts are the attempt's: one that does not read back is a changed file of the context
        raise ContextDrifted() from error


def document_texts(root: Path, attempt_id: str, state: Mapping[str, Any]) -> dict[str, str]:
    """The plain documents ``--docs`` names as the context receipts of the attempt hold them (path -> text, read by the digests of the receipts)."""
    return _named_texts(project_of(root), root, _attempt_of(state, attempt_id), [str(item["digest"]) for item in context_receipts(root, attempt_id, state)])


def _generator_input(project: Path, root: Path, state: Mapping[str, Any], attempt_id: str, kind: str) -> Mapping[str, Any]:
    try:
        return _read_attempt_receipt_with_state(project, root, state, attempt_id, _GENERATOR_INPUT_KINDS[kind], "ARTIFACT_PUBLISHED")["record"][kind]
    except (ValueError, OSError, KeyError) as error:
        raise ModelInputsMismatch(
            f"MODEL_INPUTS_MISMATCH: the {kind} of this attempt is not published; fix: submit --stage plan "
            "(prepare --stage plan names the answer)"
        ) from error


named_texts = _named_texts


def openspec_marker_by_code(run_root: Path) -> bool:
    """The requirements of the marker are the composition of OpenSpec files alone: ``--docs`` names files under ``openspec/`` (one of them a spec or a delta),
    and no ``--cases`` (an update of cases needs the links the model gives) — code answers ``context-marker:requirements``."""
    from tools.build_context import OPENSPEC_PATH
    from tools.cases_import import cases_path

    project, root = _run_root(run_root)
    if (read_run(root)["manifest"].get("scan_request") or {}).get("defect"):
        return False  # the requirements of a defect run are of the description, the documents only compare
    named = _named_docs(project, root) if cases_path(root) is None else []
    return bool(named) and all(path.startswith("openspec/") for path in named) and any(OPENSPEC_PATH.fullmatch(path) for path in named)


def left_attempt(run_root: Path) -> str | None:
    """The attempt the run was left at before the canonical review, while it is still the run's last attempt (a later attempt is never hidden by an
    old mark) — by the journal, as its writer refuses it (``is_left``)."""
    state = derive_state(_run_root(run_root)[1])
    attempts = state["attempts"]
    return str(attempts[-1]["attempt_id"]) if attempts and is_left(state["events"], attempts[-1]["attempt_id"]) else None


def read_model_request(
    run_root: Path,
    attempt_id: str,
    stage_instance_id: str,
    request_digest: str,
    state: Mapping[str, Any] | None = None,
) -> Mapping[str, Any]:
    """Read one exact request envelope and verify its journal binding; *state*: the journal the caller has derived."""
    project, root = _run_root(run_root)
    return _read_model_request_with_state(
        project, root, derive_state(root) if state is None else state, attempt_id, stage_instance_id, request_digest,
    )


@closure_cached
def publish_context_selection(run_root: Path, attempt_id: str, receipt: Mapping[str, Any]) -> Mapping[str, Any]:
    """Persist/read back one inventory-owned exact C-lite byte-set receipt."""
    project, root = _run_root(run_root)
    state = derive_state(root)
    attempt = next((item for item in state["attempts"] if item["attempt_id"] == attempt_id), None)
    value = dict(receipt)
    if attempt is None or attempt["state"] == "TERMINAL":
        raise ValueError("unknown context selection attempt")
    inventory = _frozen_inventory(project, root, str(value.get("inventory_digest", "")))
    try:
        validate_context_receipt_binding(inventory, project, value)
        target = _context_selection_target(root, attempt_id, str(value.get("digest", "")))
        raw = read_confined_bytes(project, root, target)
        if raw is not None:
            readback = loads_json_strict(raw.decode("utf-8"))
            if readback != value:
                raise ValueError("context selection readback mismatch")
        else:
            readback = freeze_context_receipt(project, root, target, value)
    except (ContextSelectionError, OutputConfinementError, OSError, UnicodeDecodeError, StrictJsonError) as error:
        raise ValueError("invalid context selection receipt") from error
    batch_id = f"review-{readback['batch_index']:04d}"
    append_event(root, "CONTEXT_SELECTED", actor="controller", attempt_id=attempt_id, batch_id=batch_id, artifact_digest=readback["digest"])
    return read_context_selection(root, attempt_id, readback["digest"])


_MODEL_STAGE_REGISTRY = {
    "context-marker": ("generator", "context-marker-v1"),
    "tc-generator": ("generator", "tc-generator-v1"),
    "tc-reviewer": ("canonical-reviewer", "canonical-reviewer-v1"),
    "tc-to-autotest": ("automation-generator", "tc-to-autotest-v1"),
    "autotest-reviewer": ("automation-reviewer", "autotest-static-reviewer-v1"),
}
MODEL_STAGE_REGISTRY = _MODEL_STAGE_REGISTRY


generator_input = _generator_input  # the published plan or header of the attempt (step_size, for the projection of the plan)
GENERATOR_INPUT_KINDS = _GENERATOR_INPUT_KINDS
attempt_of = _attempt_of
imported_cases = _imported_cases
