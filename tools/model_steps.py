"""A step of the model: the request (``publish_model_request``), the answer (``publish_model_stage_artifact``),
the selection of the context, the code step of the OpenSpec marker, a run left before the review.

Either delivery carries this module.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from tools.confined_output import OutputConfinementError, create_confined_bytes_exclusive, read_confined_bytes
from tools import execution_gate
from tools.command_text import abort_command, printed
from tools.fixes import ABORT_LEAD, CODE_ANSWER_FIX, REPAIR_SPENT, RETRY_SPENT, REVIEW_CHAIN, delete_field_fix, human_for, refused_answer, reviewer_stage, spent_abandon
from tools.names import PROFILE_CASES_ONLY, new_session, shown
from tools.schema_validation import StrictJsonError, loads_json_strict
from tools.review_ledger import self_review_accepted_at as _self_review_accepted_at  # the names of the journal these bodies read
from tools.run_journal import (  # the names of the journal these bodies read
    CANDIDATE_STAGES,
    MODEL_STAGE_INSTANCE as _MODEL_STAGE_INSTANCE,
    REWORK_REVIEW_STAGE as _REWORK_REVIEW_STAGE,
    REWORK_STAGE as _REWORK_STAGE,
    append_event,
    append_journal_event as _append_event,
    closure_cached,
    derive_state,
    frozen_baseline,
    refuse_left,
)
from tools.run_store import (  # the names of the journal these bodies read
    DIGEST as _DIGEST,
    canonical_bytes as _canonical_bytes,
    parse_json_bytes as _parse_json_bytes,
    read_run,
    run_root_of as _run_root,
    safe_model_label as _safe_model_label,
    sealed as _sealed,
    validate_schema as _validate_schema,
)
from tools.model_records import (  # the names of the records of a step these bodies read
    own_cases,
    MODEL_STAGE_REGISTRY as _MODEL_STAGE_REGISTRY,
    ModelReuseMismatch,
    ModelStageArtifactInvalid,
    context_marker_parts as _context_marker_parts,
    context_marker_receipt_digests as _context_marker_receipt_digests,
    context_marker_snapshots as _context_marker_snapshots,
    model_request_target as _model_request_target,
    model_stage_artifact_bytes as _model_stage_artifact_bytes,
    model_stage_artifact_target as _model_stage_artifact_target,
    named_docs as _named_docs,
    named_texts as _named_texts,
    openspec_marker_by_code,
    published_context_receipts as _published_context_receipts,
    read_context_selection,
    read_model_request,
    read_model_stage_artifact,
    validate_context_marker_sources as _validate_context_marker_sources,
    validate_generator_artifact_binding as _validate_generator_artifact_binding,
    validate_model_request_predecessors as _validate_model_request_predecessors,
    validate_model_stage_artifact as _validate_model_stage_artifact,
)
from tools.model_records import generator_input as _generator_input
from tools.model_inputs import (  # the names of the inputs of a step these bodies read
    ModelRequestDuplicate,
    ModelRequestInvalid,
    ModelResponseDigestMismatch,
    ModelReuseRefused,
    OPENSPEC_MODEL_ID,
    REUSED_AUTOMATION as _REUSED_AUTOMATION,
    STAGE_EXAMPLES as _STAGE_EXAMPLES,
    accepted_earlier_fragments as _accepted_earlier_fragments,
    attempt_of as _attempt_of,
    automation_inputs as _automation_inputs,
    codeword_lost_note as _codeword_lost_note,
    expected_model_inputs as _expected_model_inputs,
    fill_response_bindings as _fill_response_bindings,
    expand_short_answer as _expand_short_answer,
    imported_for_answer as _imported_for_answer,
    inputs_mismatch as _inputs_mismatch,
    is_source_answer as _is_source_answer,
    label_found as _label_found,
    labelled_texts as _label_texts,
    named_sections as _named_sections,
    new_run_fix as _new_run_fix,
    published_generator_inputs as _published_generator_inputs,
    rebound as _rebound,
    require_next_automation_stage as _require_next_automation_stage,
    requirement_order_rows as _requirement_order_rows,
    response_digest_rows as _response_digest_rows,
    reuse_family,
    reuse_source as _reuse_source,
    run_sections,
    skill_pack_digest,
)
from tools.run_store import credential_like as _credential_like, project_of, safe_session_label
from tools.cases_import import CasesImportError, cases_path, docs_run, requirements_artifact, run_csv


def _outside_sections(project: Path, root: Path, attempt: Mapping[str, Any], receipts: Sequence[str], rows: Sequence[Any]) -> list[str]:
    """The ids of the requirements whose provenance ``path:line`` is a line outside the sections ``--docs`` names of that file (the rest of the file is context)."""
    named = {path: headings for path, headings in _named_sections(project, root).items() if headings}
    texts = _named_texts(project, root, attempt, receipts) if named else {}
    ranges = {path: [(item.first, item.last) for item in run_sections(project, root, path, texts[path], headings)] for path, headings in named.items() if path in texts}
    outside = []
    for row in rows:
        for reference in (row.get("provenance") or []) if isinstance(row, Mapping) else []:
            found = re.match(r"(.+?):(\d+)", str(reference))  # provenance is a free string: the path and the first line stand, the tail (a range, a note) is ignored
            if found and found.group(1) in ranges and not any(first <= int(found.group(2)) <= last for first, last in ranges[found.group(1)]):
                outside.append(str(row.get("source_requirement_id")))
                break
    return outside


def _check_requirement_labels(project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any], receipts: Sequence[str], value: Mapping[str, Any]) -> str | None:
    """tails13: the requirements of a plain document are its numbered statements — an answer of fewer than half as many rows as the labels is refused, of fewer rows than labels
    (with those of a table or bold, which refuse nothing) gives the warning (returned).  Not for a project with ``requirements.id_pattern``, not for OpenSpec."""
    from tools.build_context import label_refusal, label_warning

    rows = (((value.get("artifacts") or {}).get("analytics_documentation") or {}).get("requirements"))
    if not isinstance(rows, list):
        return None
    outside = _outside_sections(project, root, attempt, receipts, rows)
    if outside:
        raise ValueError(f"CONTEXT_MARKER_REQUIREMENT_OUTSIDE_SECTION: требования {', '.join(outside[:5])} взяты со строк вне разделов, которые назвал --docs; fix: требования прогона — только "
                         "из названных разделов (остальной документ — контекст); отдай исправленный ответ единственным повтором стадии (--transport-attempts 2), ничего не записано")
    plain, every = _label_found(project, root, attempt, receipts)
    why = label_refusal(len(rows), plain)
    if why:
        raise ValueError(f"CONTEXT_MARKER_REQUIREMENT_LABELS: {why}; отдай исправленный ответ единственным повтором стадии (--transport-attempts 2), ничего не записано")
    if not every:
        return None
    from tools.requirement_lines import missing_said  # up the layers only inside a function

    return label_warning(len(rows), every, missing_said(_missing_numbers(project, root, attempt, receipts, rows), len(every)))


def _missing_numbers(project: Path, root: Path, attempt: Mapping[str, Any], receipts: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """``requirement_lines.missing_numbers`` of *rows* against the documents the labels are counted in."""
    from tools.build_context import label_places  # up the layers only inside a function
    from tools.requirement_lines import missing_numbers, run_views  # up the layers only inside a function

    texts = _label_texts(project, root, attempt, receipts)
    return missing_numbers([row for row in rows if isinstance(row, Mapping)], label_places(texts, project), texts, run_views(root))


def requirement_label_counts(run_root: Path, attempt_id: str, requirements: int, rows: Sequence[Mapping[str, Any]] = (), state: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """For the report: ``{"documents": [{"path", "labels"}], "requirements": n}`` where the marker has fewer requirements than its documents have labels, or took none for a label (the warning of the submit), else
    None; ``missing`` beside them where *rows* of the marker tell which numbers it did not take."""
    project, root = _run_root(run_root)
    state = state if state is not None else derive_state(root)
    attempt, receipts = _attempt_of(state, attempt_id), _published_context_receipts(state, attempt_id, "context-marker:baseline")
    found = _label_found(project, root, attempt, receipts)[1]
    missing = _missing_numbers(project, root, attempt, receipts, rows) if rows and found else []
    if sum(len(labels) for labels in found.values()) <= requirements and not missing:
        return None
    return {"documents": [{"path": path, "labels": len(labels)} for path, labels in sorted(found.items())], "requirements": requirements, **({"missing": missing} if missing else {})}



def openspec_marker_requirements(run_root: Path, attempt_id: str) -> Mapping[str, Any]:
    """Answer ``context-marker:requirements`` of such a run by code: the rows ``build_context`` composes from the receipts, no model call; again on an answered step changes nothing."""
    from tools.build_context import build_context
    from tools.context_marker_merge import REQUIREMENTS_PLACEHOLDER

    project, root = _run_root(run_root)
    state, stage = derive_state(root), "context-marker:requirements"
    answered = [event for event in state["events"] if event.get("attempt_id") == attempt_id and event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == stage]
    if answered:
        return read_model_stage_artifact(root, attempt_id, stage, str(answered[-1]["artifact_digest"]))
    attempt = _attempt_of(state, attempt_id)
    baseline = frozen_baseline(root, attempt)
    head = [baseline["requirements"]["digest"], baseline["inventory_digest"]]
    built = build_context(project, docs_snapshot=_context_marker_snapshots(project, root, state, attempt, stage, head, _published_context_receipts(state, attempt_id, stage)))
    artifact = {"schema_version": built["schema_version"], "stage": "context-marker", "warnings": built["warnings"],
                "artifacts": {"analytics_documentation": built["artifacts"]["analytics_documentation"], "source_code_and_diff": {"sources": [REQUIREMENTS_PLACEHOLDER]}}}
    try:  # before the request is written: a refusal leaves no orphan request behind
        check_model_stage_artifact(stage, artifact)
    except ModelStageArtifactInvalid as error:  # the code wrote this answer: no answer of a model mends it
        raise ModelStageArtifactInvalid(str(error).split("; fix: ", 1)[0] + "; fix: " + CODE_ANSWER_FIX, error.row_codes) from None
    publish_code_step_request(run_root, attempt_id, stage, model_id=OPENSPEC_MODEL_ID, invocation_id=f"openspec-{attempt_id[:12]}", input_digests=head)
    return publish_model_stage_artifact(run_root, attempt_id, stage, artifact)


def openspec_code_lines(run_root: Path, attempt_id: str, state: Mapping[str, Any] | None = None) -> list[str]:
    """The warnings of ``context-marker:requirements`` in a run whose requirements the code answers — the one source of the lines about the scope
    of a change; none in any other run, and none while the answer does not read.  ``state``: the journal the caller has derived."""
    stage = "context-marker:requirements"
    try:
        if not openspec_marker_by_code(run_root):
            return []
        state = state if state is not None else derive_state(_run_root(run_root)[1])
        digest = next(event["artifact_digest"] for event in state["events"]
                      if event.get("attempt_id") == attempt_id and event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == stage)
        return [str(line) for line in read_model_stage_artifact(run_root, attempt_id, stage, str(digest), state)["artifact"].get("warnings") or []]
    except (KeyError, OSError, StopIteration, TypeError, ValueError):
        return []


def openspec_unread_places(run_root: Path, attempt_id: str, state: Mapping[str, Any] | None = None) -> Mapping[str, Sequence[Mapping[str, Any]]] | str:
    """What the run recorded at scan of the places of its files of OpenSpec that look like a requirement and were not read: path → ``{"line", "kind"}`` of each and, of a file that is as the run
    read it, the ``"words"`` of its line; {} for none.  ``"unknown"``: the run has such a file and no record of it (a run without ``--docs``, one of a package before), or the record cannot be
    read — never a count of the files as they are now.  A run of a CSV alone, and one of ``--defect``, takes no requirement from them."""
    from tools.named_docs import OPENSPEC_PATH  # up the layers only inside a function
    from tools.requirement_lines import document_digests  # up the layers only inside a function

    try:
        project, root = _run_root(run_root)
        manifest = read_run(root)["manifest"]
        record = manifest.get("openspec_unread")
        request = manifest.get("scan_request") or {}
        if record is None and (request.get("defect") or request.get("cases") and not request.get("docs")):
            return {}
        if record is None:
            paths = _named_docs(project, root) or document_digests(root, attempt_id, state if state is not None else derive_state(root))  # --docs says which files the run is of
            return "unknown" if any(OPENSPEC_PATH.fullmatch(path) for path in paths) else {}
    except (KeyError, OSError, StopIteration, TypeError, ValueError):
        return "unknown"
    return _with_words(root, attempt_id, record, state) if record else {}


def _with_words(root: Path, attempt_id: str, record: Mapping[str, Sequence[Mapping[str, Any]]], state: Mapping[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    """The places of the record with the words of their lines, of the files that are as the run read them; a changed, gone or unread one keeps the numbers alone."""
    from tools.openspec_headings import BOM, shown_heading  # up the layers only inside a function
    from tools.requirement_lines import receipt_documents  # up the layers only inside a function

    try:
        documents = receipt_documents(root, attempt_id, state if state is not None else derive_state(root))
    except (KeyError, OSError, StopIteration, TypeError, ValueError):
        documents = {}
    found = {}
    for path, rows in record.items():
        lines = documents.get(path, b"").decode("utf-8", errors="replace").removeprefix(BOM).split("\n") if path in documents else []
        found[path] = [{**row, **({"words": shown_heading(lines[row["line"] - 1].strip())} if row["line"] <= len(lines) else {})} for row in rows]
    return found


def _reconcile_requirements_openspec(
    project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any], request: Mapping[str, Any], value: Mapping[str, Any],
) -> None:
    """The merged marker keeps the requirements of this answer and adds the part warnings, so its OpenSpec
    reconciliation is decided here, against every receipt of the attempt — before the write, while the stage keeps its retry.
    Write time only: a journal written before reads as before; the merge keeps its own check."""
    from tools.build_context import openspec_diagnostics

    from tools.cases_import import is_code_requirements

    stage_instance_id = str(request["stage_instance_id"])
    if is_code_requirements(root, attempt, value):  # the requirements of an import are its cases, by the CSV bytes
        return
    if (read_run(root)["manifest"].get("scan_request") or {}).get("defect"):  # its one requirement is that of the description, the documents are there to compare with
        return
    receipts = _published_context_receipts(state, str(attempt["attempt_id"]), stage_instance_id)
    snapshots = _context_marker_snapshots(project, root, state, attempt, stage_instance_id, request["input_digests"], receipts)
    diagnostics = openspec_diagnostics(dict(value), snapshots) if snapshots else []
    if diagnostics:
        raise ValueError(f"CONTEXT_MARKER_OPENSPEC: context-marker OpenSpec reconciliation failed: {stage_instance_id}: "  # a code
                         + json.dumps(diagnostics, ensure_ascii=False)
                         + "; fix: требования ответа — по OpenSpec из квитанций контекста; отдай исправленный ответ единственным "
                         "повтором стадии (--transport-attempts 2), ничего не записано")




# the label of a session is held to the rule of the boundary of the review (``safe_session_label``): one the boundary does not take leaves written cases that no review can be opened for
BAD_INVOCATION = ("--invocation-id is not a safe label (letters, digits, . _ -, up to 64, no secret-like value)",
                  "--invocation-id — метка из букв, цифр и . _ - (до 64 знаков), например gen-1 или rev-1; без ключей, токенов и паролей")


def _model_label_fix(model_id: str) -> str:
    if len(model_id) <= 64 and not model_id.lower().startswith("sk-") and _credential_like(model_id):  # said without the value
        return "--model-id — имя похоже на токен (длинное из больших, малых букв и цифр или с двумя точками): напиши имя короче, например qwen3-coder"
    return "--model-id — метка из букв, цифр и . _ : / - (до 256 знаков), например model-v4; без ключей, токенов и паролей"


@closure_cached
def publish_model_request(
    run_root: Path,
    attempt_id: str,
    stage_instance_id: str,
    *,
    model_id: str | None,
    invocation_id: str,
    input_digests: Sequence[str],
    reuse_from: str | None = None,
) -> Mapping[str, Any]:
    """Persist and read back the complete model invocation envelope before its event.

    A context-marker request records the skill_pack_digest of the package; ``reuse_from`` names an earlier run of the
    project whose answer for the same stage and the very same inputs is reused — checked here, recorded as ``reuse``.
    """
    project, root = _run_root(run_root)
    state = derive_state(root)
    refuse_left(state["events"], attempt_id)  # before the files of the step are written
    attempt = next(
        (item for item in state["attempts"] if item["attempt_id"] == attempt_id), None,
    )
    stage = stage_instance_id.split(":", 1)[0]
    if attempt is not None and attempt["policy_profile"] == PROFILE_CASES_ONLY and stage in {"tc-to-autotest", "autotest-reviewer"}:
        raise ValueError(f"MODEL_STAGE_NOT_IN_PROFILE: {stage_instance_id} is a stage of the automation, and this run is «Только кейсы»; fix: прогон только кейсов — "
                         "автотесты строит новый прогон «Кейсы и автотесты» (scan без --profile cases-only) в поставке с автотестами")
    declaration = _MODEL_STAGE_REGISTRY.get(stage)
    inputs = list(input_digests) if not isinstance(input_digests, (str, bytes)) else []
    journal_inputs = (not inputs and attempt is not None and attempt["state"] != "TERMINAL" and declaration is not None
                      and _MODEL_STAGE_INSTANCE.fullmatch(stage_instance_id) is not None)
    if journal_inputs:
        # without --input-digest the inputs the journal fixes; its refusals about an unpublished
        # predecessor stay as they are
        known = _expected_model_inputs(project, root, state, attempt, stage_instance_id)
        if known is None and stage in {"tc-to-autotest", "autotest-reviewer"}:
            known = _automation_inputs(project, root, state, attempt_id, stage_instance_id)
        inputs = [digest for digest, _source in known or ()]
    broken = next(((reason, fix) for failed, reason, fix in (
        (attempt is None, f"no attempt {attempt_id} in this run", "attempt_id этого прогона называет run_pipeline status"),
        (attempt is not None and attempt["state"] == "TERMINAL", "the attempt is closed (TERMINAL); a new request needs a new run",
         lambda: _new_run_fix(root)),  # only on this refusal: it reads the run manifest
        (_MODEL_STAGE_INSTANCE.fullmatch(stage_instance_id) is None, f"stage {stage_instance_id!r} is not <stage>:<instance>",
         "--stage <stage>:<instance>, например " + _STAGE_EXAMPLES),
        (declaration is None, f"unknown stage {stage!r}; known: {', '.join(sorted(_MODEL_STAGE_REGISTRY))}",
         "--stage одной из стадий " + ", ".join(sorted(_MODEL_STAGE_REGISTRY)) + ", например " + _STAGE_EXAMPLES),
        (model_id is not None and not _safe_model_label(model_id), "--model-id is not a safe label (letters, digits, . _ -, no secret-like value)",
         lambda: _model_label_fix(str(model_id))),  # only on this refusal: a host need not name its model
        (not (safe_session_label if reuse_from is None else _safe_model_label)(invocation_id), *BAD_INVOCATION),  # a repeat takes the label the earlier run recorded
        (not inputs, f"MODEL_INPUTS_REQUIRED: the journal does not fix the inputs of {stage_instance_id}, and none were given",
         "входы этой стадии берутся из журнала: сначала пройди стадии до неё (следующую называет run_pipeline status); "
         "вход context-marker строит `prepare`"),
        (len(inputs) != len(set(inputs)), "an input digest is repeated", "каждый вход один раз, в порядке стадии"),
        (any(not isinstance(item, str) or _DIGEST.fullmatch(item) is None for item in inputs), "an input digest is not sha256:<64 hex>",
         "digest целиком, как его отдала команда публикации входа (sha256:<64 hex>, поле digest или content_digest её result)"),
    ) if failed), None)
    if broken is not None:  # the condition, not only «invalid model request»; and the way out
        fix = broken[1]() if callable(broken[1]) else broken[1]
        raise ModelRequestInvalid(f"invalid model request: {broken[0]}; fix: {fix}")
    if any(event["event_type"] == "MODEL_REQUESTED" and event.get("attempt_id") == attempt_id and event.get("stage_instance_id") == stage_instance_id
           for event in state["events"]):
        raise ModelRequestDuplicate(
            f"duplicate model request: {stage_instance_id} already has its request;{_codeword_lost_note(root, state, attempt_id, stage_instance_id)} "
            "fix: a repeated prepare gives the same request — the answer goes to submit, its one retry is submit --transport-attempts 2"
        )
    if reuse_from is not None and reuse_family(stage_instance_id) in (None, "plan"):
        raise ModelReuseRefused(f"MODEL_REUSE_REFUSED: {stage_instance_id} не переиспользуется; fix: prepare без --reuse-from")
    if stage == "context-marker":
        _context_marker_snapshots(project, root, state, attempt, stage_instance_id, inputs)
    # the inputs the journal fixes, each wrong position named with its right digest and source; publish time only,
    # so a journal written before the generator inputs were published still replays
    expected = _expected_model_inputs(project, root, state, attempt, stage_instance_id)
    if expected is not None and inputs != [digest for digest, _source in expected]:
        raise _inputs_mismatch(stage_instance_id, inputs, expected)
    _validate_model_request_predecessors(project, root, state, attempt, stage_instance_id, invocation_id, inputs)
    if stage in {"tc-to-autotest", "autotest-reviewer"}:
        _require_next_automation_stage(run_root, attempt_id, stage_instance_id)  # publish time only
        if expected is None:  # the inputs mismatch above is named when the expected inputs are known; a predecessor it could not read is refused by that read
            pairs = _automation_inputs(project, root, state, attempt_id, stage_instance_id)
            if inputs != [digest for digest, _source in pairs]:
                raise _inputs_mismatch(stage_instance_id, inputs, pairs)
    run_id = read_run(root)["manifest"]["run_id"]
    role, role_policy = declaration
    extra: dict[str, Any] = {}
    if stage == "context-marker" or reuse_from is not None:  # the package the answer is made with, so a reuse can require the same package
        pack = skill_pack_digest()
        if pack is not None:
            extra["skill_pack_digest"] = pack
        if reuse_from is not None:
            extra["reuse"] = _reuse_source(project, root, state, attempt, stage_instance_id, inputs, role_policy, reuse_from)
    nonce = None
    if stage_instance_id.startswith("tc-generator:BATCH-"):  # the control word of the generator's task — the run keeps its sha256 only
        from tools.carry_records import CARRY_MODEL_ID  # above the core: the model of the request of a batch the code answers is carry's
        from tools.review_canaries import nonce_digest

        if model_id != CARRY_MODEL_ID:  # the code answers a carried batch: no task of a generator, no word; a batch that mixes carried cases with a model's binds the same receipt and has both
            nonce = secrets.token_hex(6)
            extra["nonce_sha256"] = nonce_digest(nonce)
    receipt = _sealed({
        "schema_version": "1.1.0" if extra else "1.0.0",
        "run_id": run_id,
        "attempt_id": attempt_id,
        "stage_instance_id": stage_instance_id,
        "stage": stage,
        "role": role,
        "role_policy": role_policy,
        "model_id": model_id,
        "invocation_id": invocation_id,
        "input_digests": inputs,
        **extra,
    })
    _validate_schema("model-request.schema.json", receipt)
    data = _canonical_bytes(receipt)
    target = _model_request_target(root, attempt_id, receipt["digest"])
    try:
        create_confined_bytes_exclusive(project, root, target, data)
        raw = read_confined_bytes(project, root, target)
        readback = _parse_json_bytes(raw, "model request") if raw is not None else None
    except (OutputConfinementError, OSError, ValueError) as error:
        if getattr(error, "code", None) == "RUN_WRITE_FAILED":
            raise  # the writer named the file and the words of the system
        raise ValueError("model request readback failed") from error
    if raw != data or readback != receipt:
        raise ValueError("model request readback mismatch")
    batch_id = stage_instance_id.split(":", 1)[1] if stage == "tc-generator" else None
    _append_event(
        project, root, "MODEL_REQUESTED", actor="controller", attempt_id=attempt_id,
        batch_id=batch_id, stage_instance_id=stage_instance_id,
        artifact_digest=receipt["digest"],
    )
    published = dict(read_model_request(root, attempt_id, stage_instance_id, receipt["digest"]))
    if nonce is not None:  # only in this output, never in a file: the agent puts it at the head of the generator's task
        published["nonce"] = nonce
        published["nonce_note"] = (f"вставь строку «Контрольное слово: {nonce}» в начало задачи генератору; если кейсы пишешь ты сам, вставлять некуда — слово просто не используй; "
                                   "в ответ генератора и в файлы прогона слово не копируй — прогон хранит только его sha256; вывод этой команды слово показывает один раз")
    if not str(model_id or "").startswith("controller:"):  # the merge by the code is no model step
        warning, measure_error = _record_step_size(project, root, run_id, stage_instance_id)
        if warning is not None:  # a warning, never a refusal
            published["step_warning"] = warning
        if measure_error is not None:  # nor is a measurement that failed silent
            published["step_measure_error"] = measure_error
    return published


def publish_code_step_request(run_root: Path, attempt_id: str, stage_instance_id: str, *, model_id: str, invocation_id: str,
                              input_digests: Sequence[str]) -> Mapping[str, Any]:
    """The request of a step the code answers itself (the merge of the marker parts, the import of cases).  A command cut
    between this request and the answer is run again and goes on from the request it wrote — the same model, invocation and inputs,
    no answer yet; any other request of the stage (or an answered stage) is what ``publish_model_request`` makes of it,
    MODEL_REQUEST_DUPLICATE."""
    project, root = _run_root(run_root)
    events = [event for event in derive_state(root)["events"] if event.get("attempt_id") == attempt_id and event.get("stage_instance_id") == stage_instance_id]
    requests = [event for event in events if event["event_type"] == "MODEL_REQUESTED"]
    if len(requests) == 1 and not any(event["event_type"] == "MODEL_RESPONSE_RECEIVED" for event in events):
        request = read_model_request(root, attempt_id, stage_instance_id, str(requests[0]["artifact_digest"]))
        if (request.get("model_id") == model_id and request.get("invocation_id") == invocation_id
                and list(request.get("input_digests") or []) == list(input_digests)):
            return request
    return publish_model_request(run_root, attempt_id, stage_instance_id, model_id=model_id, invocation_id=invocation_id,
                                 input_digests=input_digests)


def _own_of_candidate(project: Path, root: Path, state: Mapping[str, Any], attempt_id: str) -> frozenset[str]:
    """The cases of the person's CSV in the candidate the review read: an answer of the rework has no mappings to tell them by."""
    from tools.cases_import import cases_path  # as in ``own_cases``
    from tools.orchestrate_test_case_revision import journal_assembly  # the review is above this module: read for the rework of an import only

    return frozenset() if cases_path(root) is None else own_cases(project, root, state, attempt_id, journal_assembly(root, attempt_id)[0])


def _stand_option(project: Path, root: Path, state: Mapping[str, Any]) -> dict[str, str]:
    """The variable of the stand's address of the module (``tools.stand.module_stand``) for the mechanics of a generator's answer — empty where the module has no stand."""
    from tools import stand as stand_rules  # at the call, as ``stage_steps`` reads it for ``STAND_URL_NAME``: the file the run froze is read only for an answer of the generator

    found = stand_rules.module_stand(project, root, state["attempts"][-1])
    return {"stand_name": found["service_url_env"]} if found else {}


def _record_step_size(project: Path, root: Path, run_id: str, stage_instance_id: str) -> tuple[dict[str, Any] | None, dict[str, str] | None]:
    """The measurement of the step the request has just fixed, appended to ``step-sizes.jsonl`` (the report's section) —
    the same measure ``tools.step_size --run --stage`` makes, by the code at the one place every request passes, for every
    stage whose inputs the journal resolves.  Returns ``(warning, error)``: STEP_OVER_BUDGET is a warning and a measurement
    that cannot be taken or written is named (class of the error), neither stops the request."""
    from tools import step_size

    stage = stage_instance_id.split(":", 1)[0]
    try:
        found = step_size.request_files(root, stage_instance_id) if stage in step_size._REQUEST_STAGES else step_size.stage_inputs(root, stage_instance_id)
        state = derive_state(root)
        limits, _note = step_size.run_limits(project, root, state, str(state["attempts"][-1]["attempt_id"]))  # the limits the run froze
        files, modes = [Path(row["path"]) for row in found["files"]], step_size.step_modes(root, stage_instance_id, None, state)
        report = step_size.measure(project, files, stage, budget=step_size.step_budget(project, limits),
                                   extra_bytes=sum(row["bytes"] for row in found["bindings"]), modes=modes,
                                 language_of=lambda: step_size.run_language(root, state), limits=limits)
        step_size.record(project, run_id, stage_instance_id, {**report, **step_size.own_bytes(root, stage_instance_id, found, report["bytes"], state), "window_bytes": step_size.step_window(project, limits),
                                                                 "read": step_size.read_sizes(files, stage, modes)})
    except (OSError, ValueError, KeyError, TypeError, StopIteration) as error:
        return None, {"code": "STEP_MEASURE_FAILED", "error": type(error).__name__}
    if report["fits"]:
        return None, None
    return {"code": step_size.OVER_BUDGET, "bytes": report["bytes"], "budget_bytes": report["budget_bytes"], "hint": report["hint"]}, None


def check_merged_marker(run_root: Path, attempt_id: str, input_digests: Sequence[str], value: Mapping[str, Any]) -> None:
    """Every check the write of the merged ``context-marker:baseline`` makes that needs no write — the schema and
    order, the inputs, the merge of the parts and OpenSpec — run by ``merge`` before it writes the request."""
    project, root = _run_root(run_root)
    state = derive_state(root)
    attempt = _attempt_of(state, attempt_id)
    check_model_stage_artifact("context-marker:baseline", value)
    _validate_context_marker_sources(project, root, state, attempt, {"stage_instance_id": "context-marker:baseline",
                                                                     "input_digests": list(input_digests)}, value)


def _fragment_fix(own: str | None, retry: str) -> str:
    """The fix of a refused fragment at submit: the check's own fix and the way to the one retry — named once.  A fix that names the
    retry already gets only its flag and the tail (campaign v0.8 C1, finding 3: «…единственным повтором стадии; отдай … единственным повтором стадии»)."""
    once = "единственным повтором стадии"
    if not own or once not in own:
        return (own + "; " if own else "исправь фрагмент и ") + retry
    fix = own if "--transport-attempts 2" in own else own.replace(once, once + " (--transport-attempts 2)", 1)
    return fix if "ничего не записано" in fix else fix + ", ничего не записано"


def check_model_stage_artifact(stage_instance_id: str, value: Mapping[str, Any]) -> None:
    """The checks of an answer that need no journal — the requirement order and the schema of the stage — for code
    that builds an answer itself (the import of cases), before it writes the request."""
    misplaced = _requirement_order_rows(stage_instance_id, value)
    if misplaced:
        raise ValueError(f"SOURCE_REQUIREMENT_ORDER: {stage_instance_id}: {misplaced}")
    _validate_model_stage_artifact(stage_instance_id, value)


_RETRY_EXHAUSTED_FIX = ("fix: python -m tools.run_pipeline finish --project <project> --run <run_id> назовёт выход — "
                        "для стадии автоматизации finish --abandon STAGE_RETRY_EXHAUSTED, до ревью кейсов — scan --new-run")


def _validate_review_decision(root: Path, state: Mapping[str, Any], attempt_id: str, value: Mapping[str, Any], transport_attempts: int = 1) -> None:
    """The reviewer's decision against the requested candidate before the answer is written — select would refuse
    it after the ledger is closed, with no way out; here the stage keeps its one retry.  A run whose candidate the journal
    cannot assemble (in a run of an earlier version) is left to select as before.  A blocking finding that names no case beside ones that do is asked about once, at
    the first answer of the stage: the same answer again (the retry, or after any refusal of the stage) is taken as it is, the last word is the reviewer's."""
    from tools.canonical_document import document_sha256
    from tools.orchestrate_test_case_revision import OrchestrationError, _run_imported, journal_assembly, review_decision

    requested = next((str(event["artifact_digest"]) for event in state["events"] if event.get("attempt_id") == attempt_id
                      and event["event_type"] == "REVIEW_REQUESTED" and event.get("stage_instance_id") == "tc-reviewer:canonical"), None)
    try:
        candidate = journal_assembly(root, attempt_id)[0]
    except (KeyError, OSError, TypeError, ValueError):
        return
    if requested is None or document_sha256(candidate) != requested:
        return
    from tools import review_canaries

    canaries = review_canaries.verify(root, attempt_id)  # a map that does not match is a refusal, before anything is written
    if review_canaries.codeword_state(root, attempt_id, value) == "named" and not _self_review_accepted_at(_run_root(root)[0], root):
        raise ValueError("REVIEW_CODEWORD_NAMED: ревьюер назвал контрольное слово генератора — он видел задачу генератора, это ревью в той же "
                         "сессии; fix: проведи ревью в новой сессии (/clear или новое окно: " + new_session("Проведи ревью прогона <run_id>") + ") и подай её "
                         "ответ как есть; ничего не записано. Ревью в той же сессии допустимо, только если человек согласен: prepare с --fresh-context no --accept-self-review")
    from tools.refusal_log import stage_refused  # the journal of the refusals: read here only, as the check that spends the retry

    first = transport_attempts != 2 and not stage_refused(root, "tc-reviewer:canonical", attempt_id, events=state["events"])  # the one question: before the retry and before any refusal of the stage
    if first and (edit := next(iter(review_canaries.edits_left(canaries or (), value)), None)):  # not dropped in silence; the same edit again is left out and told to the person
        raise ValueError(f"REVIEW_DECISION_INVALID: правка {edit.get('correction_id')}: в кейсе {edit['case_id']} этот текст другой, old не совпадает, правка не ляжет; fix: возьми old из файла "
                         f"кандидата — «{edit['original']}», исправь в нём ошибку, проверь правки командой python -m tools.review_edits и отдай ответ единственным повтором стадии "
                         "(--transport-attempts 2), ничего не записано")
    try:
        from tools.orchestrate_test_case_revision import reject_share

        review_decision(candidate, value, imported=_run_imported(root, attempt_id), canaries=canaries, share=reject_share(root, attempt_id))
    except OrchestrationError as error:
        rows = "; ".join(f"{row.get('path') or '/'} {row.get('code')}" + (f" ({row['message']})" if row.get("code") == "SUCCESSOR_FIELD_NOT_EDITABLE" else "")  # what to do instead: one retry is left
                         for row in error.diagnostics[:8])
        raise ValueError(f"REVIEW_DECISION_INVALID: {rows}; fix: это ошибка ответа ревьюера — исправь решение и отдай его "
                         "единственным повтором стадии (--transport-attempts 2), ничего не записано") from None
    from tools.revision_selection import blocking_unknown_case, blocking_without_case  # the selection is above this module: up the layers only inside a function

    report = value["artifacts"]["validation_report"]
    if first and report.get("verdict") == "ТРЕБУЕТ ДОРАБОТКИ" and (slip := blocking_unknown_case(candidate, report, canaries)):
        raise ValueError(f"REVIEW_BLOCKING_NO_CASE: замечание {slip[0].get('code')} называет {shown(slip[1])}, а в наборе такого номера нет — кейс не нашёлся; fix: проверь номер по виду кейсов "
                         "(регистр, дефисы, лишняя буква), поправь related_ids и подай ответ единственным повтором стадии (--transport-attempts 2), ничего не записано")
    if first and report.get("verdict") == "ТРЕБУЕТ ДОРАБОТКИ" and (lone := blocking_without_case(candidate, report, canaries)):
        raise ValueError(f"REVIEW_BLOCKING_NO_CASE: замечание {lone[0].get('code')}{f' (и ещё {len(lone) - 1})' if len(lone) > 1 else ''} не называет кейсов — так пакет отклонит "
                         f"весь набор (кейсов: {len(candidate['test_cases'])}); fix: о части кейсов — назови их в related_ids; общее пожелание — severity WARNING; негоден весь набор — "
                         "подай тот же ответ ещё раз единственным повтором стадии (--transport-attempts 2), ничего не записано")
    if first and report.get("verdict") == "ТРЕБУЕТ ДОРАБОТКИ" and (vague := review_canaries.unsaid_findings(canaries or (), report.get("findings") or [])):
        said = "; ".join(f"{row.get('code')} ({shown(', '.join(str(item) for item in row.get('related_ids') or []))})" for row in vague)
        raise ValueError(f"REVIEW_DECISION_INVALID: замечание {said}: по словам не видно, что именно неверно в этом ожидании; fix: допиши это в message: проверки у ожидания нет — так "
                         "и напиши («нет проверки …») и назови дословно значение или поле, которое не проверяется; неверно или потеряно значение или условие — назови его дословно; дело в другом — напиши, в чём. Подай ответ единственным "
                         "повтором стадии (--transport-attempts 2), ничего не записано")


def _spent_fix(run_root: Path, stage_instance_id: str) -> str:
    """The fix of a stage whose one retry is spent: one command that leaves the run (it prints the next one), or the general words where no command is promised."""
    if command := abort_command(run_root, stage_instance_id):  # the review and the rework end by their own abort, the run goes on
        return RETRY_SPENT + ABORT_LEAD + command + " — выполни её; дальше следующий шаг назовёт status"
    cause = spent_abandon(stage_instance_id)
    if stage_instance_id.endswith(":repair"):  # the result of the first run stands: finish closes by it, there is no abandon of an attempt that ran
        return REPAIR_SPENT
    if cause is None:
        return RETRY_SPENT + _RETRY_EXHAUSTED_FIX.removeprefix("fix: ")
    root = Path(run_root).resolve()
    return (RETRY_SPENT + f"закрой прогон одной командой: {printed(sys.executable)} -m tools.run_pipeline finish --project {printed(project_of(root))} "
            f"--run {printed(root.name)} --abandon {cause} — она напечатает next_run.command; выполни его")


@closure_cached
def publish_model_stage_artifact(
    run_root: Path,
    attempt_id: str,
    stage_instance_id: str,
    artifact: Mapping[str, Any],
    *,
    transport_attempts: int = 1,
    raw_bytes: int | None = None,
    dry_run: bool = False,
    before_write: Callable[[Mapping[str, Any]], None] | None = None,
) -> Mapping[str, Any]:
    """Persist a requested model output, then bind its response/candidate events.

    ``before_write(answer)`` runs after every check, with the answer as it would be stored, and before the write: a refusal of
    it leaves the stage as it was (the last batch of the generator is assembled there).

    Audit 2: a refused answer given as the one retry (--transport-attempts 2) never advises that retry again — its
    fix is the way out of the stage (``say_retry_spent``).

    ``dry_run`` runs every check that precedes the write and returns ``{"dry_run": True, "artifact": <the answer as it would
    be stored>, "content_digest", "filled", "normalized"}`` — nothing is written, no event is appended."""
    try:
        return _publish_model_stage_artifact(run_root, attempt_id, stage_instance_id, artifact, transport_attempts=transport_attempts,
                                             raw_bytes=raw_bytes, dry_run=dry_run, before_write=before_write)
    except Exception as error:
        from tools.refusal_log import spent_stages

        # the journal spends the retry: a check says it is spent when a record did, with the flag and without; an answer given with the flag is the retry
        if stage_instance_id in spent_stages(run_root, attempt_id) if dry_run else transport_attempts == 2:
            say_retry_spent(run_root, attempt_id, stage_instance_id, error, transport_attempts)
        raise


def say_retry_spent(run_root: Path, attempt_id: str, stage_instance_id: str, error: BaseException, transport_attempts: object) -> None:
    """The refusal of an answer that follows a refusal of the stage spends its one retry: its fix becomes the way out.  What refuses an answer,
    ``fixes.refused_answer`` says, as for the event of the refusal.  The first answer given with the flag (R4 of the campaign) is a first one; a
    refused check counts before an answer given with it only."""
    from tools.json_cli import error_fields
    from tools.refusal_log import stage_refused  # as in the check that spends the retry

    fields = error_fields(error)
    if not refused_answer(fields["code"], fields.get("fix")) or not stage_refused(run_root, stage_instance_id, attempt_id, checks=transport_attempts == 2):
        return  # no refusal of an answer, or the first of the stage
    spent = _spent_fix(run_root, stage_instance_id)
    error.args = tuple(_retry_spent(arg, spent) if isinstance(arg, str) and ("; fix: " in arg or "--transport-attempts 2" in arg) else arg for arg in error.args)
    error.fix = spent


def refuse_unchanged(run_root: Path, attempt_id: str, stage_instance_id: str, error: BaseException) -> None:
    """The very bytes refused last, refused again (the checks ran anew: an answer refused for a reason outside it is taken once the reason is gone): the answer was not mended,
    so it spends nothing of the stage — ``ANSWER_UNCHANGED``, no event of the stage.  *error* carries the sha256 of the bytes it judged (``answer_sha256``); without one, or
    of other bytes, the refusal stands as it is."""
    # the lines of the refusals are read here only, as the check that spends the retry
    from tools.json_cli import error_fields
    from tools.refusal_log import last_answer_refusal  # as in the check that spends the retry

    digest = getattr(error, "answer_sha256", None)
    fields = error_fields(error)
    if not digest or not refused_answer(fields["code"], fields.get("fix")):
        return
    last = last_answer_refusal(run_root, stage_instance_id, attempt_id, derive_state(Path(run_root))["events"], printed=True)
    if last is None or last.get("answer_sha256") != digest:
        return
    who = "замечания смотрит и ответ исправляет сессия ревьюера" if reviewer_stage(stage_instance_id) else "исправь ответ по замечаниям того отказа"
    raise ValueError(f"ANSWER_UNCHANGED: {stage_instance_id}: этот же файл уже отклонён ({last.get('code')}); повтор стадии не потрачен, ничего не записано; "
                     f"fix: {who} (эта же команда с --dry-run покажет замечания заново) и подай исправленный файл тем же submit с --transport-attempts 2") from error


def refuse_third_answer(run_root: Path, attempt_id: str, stage_instance_id: str) -> None:
    """A stage whose retry is spent takes no further answer: refused before it is read."""
    from tools.refusal_log import spent_stages

    if stage_instance_id in spent_stages(run_root, attempt_id):
        raise ValueError(f"MODEL_STAGE_RETRY_EXHAUSTED: {stage_instance_id}: повтор стадии уже отклонён, третий ответ не принимается; "
                         f"ничего не записано; fix: {_spent_fix(run_root, stage_instance_id)}")


def _retry_spent(text: str, spent: str) -> str:
    return text.split("; fix: ", 1)[0] + "; fix: " + spent


def _publish_model_stage_artifact(
    run_root: Path,
    attempt_id: str,
    stage_instance_id: str,
    artifact: Mapping[str, Any],
    *,
    transport_attempts: int = 1,
    raw_bytes: int | None = None,
    dry_run: bool = False,
    before_write: Callable[[Mapping[str, Any]], None] | None = None,
) -> Mapping[str, Any]:
    """Persist a requested model output, then bind its response/candidate events.

    ``raw_bytes`` — the size of the answer as the model gave it (the ``--artifact`` file); the stored artifact is
    compact JSON, so without it the measurement falls back to the stored bytes.
    """
    project, root = _run_root(run_root)
    state = derive_state(root)
    refuse_left(state["events"], attempt_id)  # before the files of the step are written
    attempt = next(
        (item for item in state["attempts"] if item["attempt_id"] == attempt_id), None,
    )
    value = dict(artifact)
    if attempt is None or attempt["state"] == "TERMINAL":
        raise ValueError("unknown model stage artifact attempt")
    # one answer per stage, at most the one retry — --transport-attempts above 2 is refused before anything is
    # written (and so is replacing a recorded answer); the refused answers are counted by the journal (``refuse_third_answer``)
    if type(transport_attempts) is int and transport_attempts > 2:
        raise ValueError(f"MODEL_STAGE_RETRY_EXHAUSTED: {stage_instance_id}: у стадии один ответ и единственный повтор "
                         f"(--transport-attempts 1 или 2): --transport-attempts больше 2 отказан; ничего не записано; " + _RETRY_EXHAUSTED_FIX)
    requests = [
        event for event in state["events"]
        if event.get("attempt_id") == attempt_id
        and event.get("stage_instance_id") == stage_instance_id
        and event.get("event_type") == "MODEL_REQUESTED"
    ]
    filled: list[str] = []
    normalized: list[str] = []
    mechanics: list[str] = []
    if stage_instance_id.startswith("tc-generator:BATCH-"):  # the order of requirement_ids and categories is the code's work, as in the check of a fragment
        from tools.batch_assembly import fill_fragment_mechanics, normalize_fragment
        from tools.carry import paste_checked  # above the core: the receipt of a carry is its business

        answered_cases = value.get("test_cases") if isinstance(value, dict) else None  # before the paste: what the code carried is read as it was accepted
        own = own_cases(project, root, state, attempt_id, value)
        written = [case.get("case_id") for case in (answered_cases if isinstance(answered_cases, list) else []) if isinstance(case, dict) and case.get("case_id") not in own]
        carried = paste_checked(root, attempt_id, state, stage_instance_id.partition(":")[2], value)  # a mixed batch: what the code carried stands in the answer before any check
        value, pasted = carried.value, carried.filled
        value, normalized = normalize_fragment(value)
        value, mechanics = fill_fragment_mechanics(value, own=own, **_stand_option(project, root, state))  # ids, display_order, defaults, the types the code can take
        mechanics = [*pasted, *mechanics]
    if stage_instance_id.startswith("tc-to-autotest:"):  # C18: the full table of relations and the whole second revision are the code's, before the digests and the schema
        value, mechanics = _expand_short_answer(project, root, state, attempt_id, stage_instance_id, value)
    if stage_instance_id == _REWORK_STAGE:  # a case of the rework is written like a case of a batch: the ids and orders of its steps are the code's
        from tools.batch_assembly import fill_rework_mechanics

        value, mechanics = fill_rework_mechanics(value, own=_own_of_candidate(project, root, state, attempt_id), **_stand_option(project, root, state))
    if stage_instance_id.startswith("context-marker:"):
        from tools.answer_normalizer import with_marker_separators

        value, mechanics = with_marker_separators(value)
    if stage_instance_id in ("tc-reviewer:canonical", _REWORK_REVIEW_STAGE):  # the control word the reviewer names is kept as its sha256 only
        from tools.review_canaries import hash_codeword

        value = hash_codeword(value)
    responses = [
        event for event in state["events"]
        if event.get("attempt_id") == attempt_id
        and event.get("stage_instance_id") == stage_instance_id
        and event.get("event_type") == "MODEL_RESPONSE_RECEIVED"
    ]
    # the marker answered in one piece — the requirements, or the whole baseline of one context batch; a part carries the requirements of the recorded answer and the merge of the parts is code's
    marker_whole = stage_instance_id == "context-marker:requirements" or (stage_instance_id == "context-marker:baseline" and not _context_marker_parts(state, attempt_id)[1])
    if len(requests) == 1:  # the digest fields the journal fixes and the answer leaves out — put by the code
        prior = read_model_request(root, attempt_id, stage_instance_id, str(requests[0].get("artifact_digest", "")))
        reused = prior.get("reuse")
        if isinstance(reused, Mapping) and stage_instance_id == _REUSED_AUTOMATION:  # but for the one field that holds the path of the run, which is put again like any binding
            value, reused = _rebound(value, None), None
        if not isinstance(reused, Mapping):  # a reused answer is passed as it is
            if marker_whole and not responses:  # a new answer only: a recorded one read once more stays as it was recorded — by an earlier version with the cites of the view
                from tools.requirement_lines import placed_answer  # up the layers (the requirements of the subject): only inside a function

                by_code = str(prior.get("model_id")).startswith("controller:")  # the code names its lines right: the documents are not read for them
                given, value = value, placed_answer(root, value, attempt_id, None if by_code else state)  # a mark of the view of a section is recorded as the mark of its file, a wrong number of a line as the right one
                if _requirement_order_rows(stage_instance_id, value):  # the order is asked of the model by the numbers it wrote, not by those the code put right
                    value = placed_answer(root, given, attempt_id, None)
            if (stage_instance_id.startswith("tc-generator:BATCH-") and isinstance(value, dict) and value.get("status") == "COMPLETE"
                    and value.get("context_receipt") in (None, "")):
                # the context receipt of the batch — by the digest the published plan binds to this batch (never the digest the answer
                # names: a different one is the refusal of the digest binding)
                try:
                    batch = next(row for row in _generator_input(project, root, state, attempt_id, "plan")["batches"]
                                 if row.get("batch_id") == stage_instance_id.partition(":")[2])
                    receipt = read_context_selection(root, attempt_id, str(batch["context_receipt_digest"]))
                    value, mechanics = {**value, "context_receipt": dict(receipt)}, [*mechanics, "/context_receipt"]
                except (KeyError, StopIteration, OSError, TypeError, ValueError):
                    pass  # no plan, no such batch or no receipt: the checks name it
            value, filled = _fill_response_bindings(project, root, state, attempt_id, stage_instance_id, prior, value)
    data = _model_stage_artifact_bytes(value)
    content_digest = "sha256:" + hashlib.sha256(data).hexdigest()
    if (
        len(requests) != 1
        or len(responses) > 1
        or responses and (
            responses[0].get("artifact_digest") != content_digest
            or responses[0].get("transport_attempts") != transport_attempts
        )
    ):
        if len(requests) == 1 and len(responses) == 1:
            raise ValueError(f"MODEL_STAGE_ANSWERED: {stage_instance_id}: ответ стадии уже записан, другой ответ его не заменит; "
                             "ничего не записано; " + _RETRY_EXHAUSTED_FIX)
        if not requests:
            if stage_instance_id == "tc-reviewer:canonical":  # the request of the reviewer is the work of prepare
                raise ValueError(f"MODEL_STAGE_NOT_REQUESTED: {stage_instance_id}: model stage artifact requires its exact prior request — "
                                 "the stage has none; fix: запрос ревьюера пишет `prepare --stage tc-reviewer:canonical` (повтори его с тем же --invocation-id, если он уже был), "
                                 "руками запрос не нужен — " + REVIEW_CHAIN)
            raise ValueError(f"MODEL_STAGE_NOT_REQUESTED: {stage_instance_id}: model stage artifact requires its exact prior request — "
                             "the stage has none; fix: prepare for this stage first, then submit")
        raise ValueError("model stage artifact requires its exact prior request")
    request = read_model_request(
        root, attempt_id, stage_instance_id, str(requests[0].get("artifact_digest", "")),
    )
    reuse = request.get("reuse")
    if isinstance(reuse, Mapping) and not _is_source_answer(root, reuse, stage_instance_id, value, content_digest):  # a reused answer is not changed
        _model_stage_artifact_target(_run_root(Path(root).parent / str(reuse["run_id"]))[1], str(reuse["attempt_id"]), str(reuse["response_digest"]))  # the source run must still be there: a removed one is refused here (invalid run root), before the mismatch
        raise ModelReuseMismatch(
            f"MODEL_REUSE_MISMATCH: {stage_instance_id}: ответ {content_digest}, а запрос переиспользует ответ {reuse['response_digest']} "
            f"прогона {reuse['run_id']}; fix: ответ этой стадии берёт код из источника — повтори prepare --stage <стадия> --reuse-from <run_id>, "
            "а не ответ из слота; ничего не записано")
    # digest fields of the answer against the journal before anything is written; the stage keeps its one retry
    mismatches = _response_digest_rows(project, root, state, attempt_id, stage_instance_id, request, value)
    if mismatches:
        raise ModelResponseDigestMismatch(
            f"MODEL_RESPONSE_DIGEST_MISMATCH: {stage_instance_id}: "
            + "; ".join(f"{pointer}: дан {given}, ожидается {expected} — {source}" for pointer, given, expected, source in mismatches)
            + "; fix: " + delete_field_fix(", ".join(pointer for pointer, *_rest in mismatches))
            + "; это ошибка ответа — отдай его единственным повтором стадии (--transport-attempts 2), ничего не записано"
        )
    # source requirements follow their documents; only a new answer is checked, journals already written read as before
    misplaced = _requirement_order_rows(stage_instance_id, value)
    if misplaced:
        raise ValueError(
            f"SOURCE_REQUIREMENT_ORDER: {stage_instance_id}: {misplaced}; fix: display_order и номера SREQ — требования одного "
            "документа подряд, внутри документа по номеру строки как числу (…md:4 раньше …md:12); отдай исправленный ответ единственным повтором стадии (--transport-attempts 2), "
            "ничего не записано")
    _validate_model_stage_artifact(stage_instance_id, value)
    if stage_instance_id == _REWORK_STAGE:
        from tools.orchestrate_test_case_revision import check_rework_answer

        check_rework_answer(root, attempt_id, value)  # the cases are exactly the rejected ones, r3 is valid: a refusal leaves the answer unwritten and the one retry
    if stage_instance_id.startswith("tc-generator:BATCH-"):
        from tools.batch_assembly import BatchAssemblyError, require_batch_coverage, validate_fragment

        if isinstance(value, dict) and value.get("status") == "COMPLETE" and (read_run(root)["manifest"].get("scan_request") or {}).get("defect"):
            execution_gate.from_mode_b("defect_source", "check_cases")[0](root, attempt_id, state, value)
        try:
            published = _published_generator_inputs(project, root, state, attempt_id)
            if published is None:
                # reachable only for a request published by an earlier version: a new request without the published plan and
                # header is refused by _expected_model_inputs (audit 1, 5g); such a run keeps the coverage rule
                require_batch_coverage(value)
            else:  # the whole fragment check (coverage inside) against the journal, before the write
                try:
                    validate_fragment(value, dict(published[0]), dict(published[1]), dict(read_context_selection(root, attempt_id, str(request["input_digests"][1]))),
                                      _accepted_earlier_fragments(project, root, state, attempt_id, published[0], stage_instance_id.split(":", 1)[1]),
                                      written=() if responses or isinstance(reuse, Mapping) else written,  # a recorded or reused answer is not judged anew
                                      imported=_imported_for_answer(project, root, state, attempt_id, stage_instance_id.split(":", 1)[1], request),
                                      **carried.checks)  # what the code pastes into the other batches: the operations and the cases (their groups, their setups)
                    if isinstance(value, dict) and value.get("status") == "COMPLETE":
                        from tools.carry import check_needs  # above the core, as paste_checked

                        check_needs(root, attempt_id, state, stage_instance_id.partition(":")[2], value, transport_attempts)  # what was named to the generator of a mixed batch
                except BatchAssemblyError as error:
                    if carried.occupied:  # what is taken is named with the rest, in one refusal
                        from tools.carry import refused_with  # above the core, as paste_checked

                        raise refused_with(carried.occupied, error) from error
                    raise
                if carried.occupied:
                    from tools.carry import refused_with  # above the core, as paste_checked

                    raise refused_with(carried.occupied)
        except BatchAssemblyError as error:
            retry = "отдай исправленный фрагмент единственным повтором стадии (--transport-attempts 2), ничего не записано"
            rows = getattr(error, "diagnostics", ())  # the whole list, each row with its fix
            raise BatchAssemblyError(error.code, error.detail + "; fix: исправь фрагмент и " + retry, rows, _fragment_fix(getattr(error, "fix", None), retry)) from error
    if stage_instance_id.startswith("context-marker:"):
        _validate_context_marker_sources(project, root, state, attempt, request, value)
    labels_note = None
    from tools.cases_import import is_code_requirements

    if marker_whole:  # at its write only, never at the read of a written one
        if not is_code_requirements(root, attempt, value):  # the requirements of an import are its cases, no numbers of a document
            labels_note = _check_requirement_labels(project, root, state, attempt, _published_context_receipts(state, attempt_id, stage_instance_id) if stage_instance_id.endswith("requirements")
                                                    else _context_marker_receipt_digests(project, root, state, attempt_id, stage_instance_id, request["input_digests"]), value)
    if stage_instance_id == "context-marker:requirements":
        _reconcile_requirements_openspec(project, root, state, attempt, request, value)
        from tools.cases_import import check_requirements_answer

        from tools.cases_scope import scope

        check_requirements_answer(root, attempt, value, lambda: scope(  # the links of an import with documents (by the run, not a label), judged by the delta
            _context_marker_snapshots(project, root, state, attempt, stage_instance_id, request["input_digests"],
                                      _published_context_receipts(state, attempt_id, stage_instance_id)), _named_docs(project, root)))
    if stage_instance_id == "tc-reviewer:canonical":
        _validate_review_decision(root, state, attempt_id, value, transport_attempts)
    if stage_instance_id == _REWORK_REVIEW_STAGE:
        from tools.orchestrate_test_case_revision import check_rework_review

        check_rework_review(root, attempt_id, value)  # the review of the reworked cases only: its form and the set it gives, before the answer is written
    _validate_generator_artifact_binding(root, attempt_id, request, value)
    if before_write is not None:
        before_write(value)
    if dry_run:  # every check above ran; nothing below is written
        return {"dry_run": True, "artifact": value, "content_digest": content_digest, "filled": [*mechanics, *filled], "normalized": normalized}
    target = _model_stage_artifact_target(root, attempt_id, content_digest)
    try:
        create_confined_bytes_exclusive(project, root, target, data)
        raw = read_confined_bytes(project, root, target)
        readback = loads_json_strict(raw.decode("utf-8")) if raw is not None else None
    except (OutputConfinementError, OSError, UnicodeDecodeError, StrictJsonError) as error:
        if getattr(error, "code", None) == "RUN_WRITE_FAILED":
            raise  # the writer named the file and the words of the system
        raise ValueError("model stage artifact readback failed") from error
    if raw != data or readback != value:
        raise ValueError("model stage artifact readback mismatch")
    batch_id = value.get("batch_id") if stage_instance_id.startswith("tc-generator:") else None
    append_event(
        root, "MODEL_RESPONSE_RECEIVED", actor="controller", attempt_id=attempt_id,
        batch_id=batch_id, stage_instance_id=stage_instance_id,
        artifact_digest=content_digest, transport_attempts=transport_attempts,
    )
    if stage_instance_id.startswith(CANDIDATE_STAGES):
        append_event(
            root, "CANDIDATE_PUBLISHED", actor="controller", attempt_id=attempt_id,
            batch_id=str(batch_id) if batch_id is not None else None,
            stage_instance_id=stage_instance_id,
            artifact_digest=content_digest,
        )
    published = dict(read_model_stage_artifact(root, attempt_id, stage_instance_id, content_digest))
    # the answer size of every call, and a warning (never a stop) when it is large
    from tools.step_size import output_warning, record_output, run_limits

    limits, _limits_note = run_limits(project, root, state, attempt_id)  # the output limit of the .skillsrc the run froze
    measured = int(raw_bytes) if raw_bytes is not None else published["byte_count"]
    if raw_bytes is not None:
        record_output(project, root, stage_instance_id, content_digest, measured, [*mechanics, *filled])
    published.update(output_bytes=measured, output_basis="raw" if raw_bytes is not None else "compact",
                     warning=output_warning(project, measured, limits))
    if human := human_for(published["warning"]):  # the warning in the words of the tester
        published["human"] = human
    if mechanics or filled:  # what the code put into the answer — the mechanics by name and count, then the digest fields
        published["filled"] = [*mechanics, *filled]
    if normalized:  # what the code put in order
        published["normalized"] = normalized
    if labels_note:  # fewer requirements than numbers in the documents: the agent shows it to the person
        published["requirement_labels"] = labels_note
    return published


def publish_recorded_answer(run_root: Path, attempt_id: str, response: Mapping[str, Any], *, dry_run: bool = False,
                            before_write: Callable[[Mapping[str, Any]], None] | None = None) -> Mapping[str, Any]:
    """The candidate of a response whose command was cut before it: the recorded answer, read by the digest of its event (the file is
    addressed by its content), goes through ``publish_model_stage_artifact`` once more — every check again; the one event it adds is the
    candidate."""
    project, root = _run_root(run_root)
    digest = str(response["artifact_digest"])
    raw = read_confined_bytes(project, root, _model_stage_artifact_target(root, attempt_id, digest))
    if raw is None or "sha256:" + hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("model stage artifact is unbound")
    return publish_model_stage_artifact(root, attempt_id, str(response["stage_instance_id"]), loads_json_strict(raw.decode("utf-8")),
                                        transport_attempts=response["transport_attempts"], dry_run=dry_run, before_write=before_write)


IMPORT_MODEL_ID = "controller:cases-import"


def import_requirements(run_root: Path, attempt_id: str) -> Mapping[str, Any]:
    """Answer ``context-marker:requirements`` by code from the CSV of the run; again on an answered step changes nothing."""
    from tools import model_inputs, model_records, run_journal

    root = Path(run_root).resolve()
    path = cases_path(root)
    if path is None:
        raise CasesImportError("IMPORT_NOT_CASES_RUN", "у прогона нет --cases")
    state = run_journal.derive_state(root)
    attempt = next(item for item in state["attempts"] if item["attempt_id"] == attempt_id)
    stage = "context-marker:requirements"
    if docs_run(root):  # with documents the model answers the requirements and the links, never the code
        raise CasesImportError("IMPORT_LINKS_NOT_ANSWERED", "с --docs требования и связи отвечает модель")
    answered = [event for event in state["events"] if event.get("attempt_id") == attempt_id
                and event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == stage]
    if answered:
        result = dict(model_records.read_model_stage_artifact(root, attempt_id, stage, str(answered[-1]["artifact_digest"])))
        return {**result, "imported": model_inputs.publish_imported_cases(root, attempt_id)}
    baseline = run_journal.frozen_baseline(root, attempt)
    path, data = run_csv(root, attempt)
    model_inputs.publish_imported_cases(root, attempt_id)  # the skeleton: the last tc-generator input
    artifact = requirements_artifact(path, data)
    try:  # the answer is checked before its request is written — a refusal leaves no orphan request behind
        check_model_stage_artifact("context-marker:requirements", artifact)
    except ValueError as error:
        raise CasesImportError("IMPORT_REQUIREMENTS_INVALID", str(error)) from None
    publish_code_step_request(root, attempt_id, stage, model_id=IMPORT_MODEL_ID, invocation_id=f"cases-import-{attempt_id[:12]}",
                                          input_digests=[baseline["requirements"]["digest"], baseline["inventory_digest"]])  # an import cut here goes on
    published = dict(publish_model_stage_artifact(root, attempt_id, stage, artifact))
    published["warning"] = None  # the import is code, not a model answer
    published["imported"] = model_inputs.publish_imported_cases(root, attempt_id)
    return published
