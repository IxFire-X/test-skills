"""The journal of a run: the events and their transitions, the state derived from them and its cache within
a command, the append of an event, the run and its attempts, the module, the frozen inputs and the baseline; the check of the receipt
``phase1-artifact``, the terminal transition and the closure artifact it reads.  Right above the files of a run (``run_store``) and
below every other module of the journal: it imports none of them.

Either delivery carries this module.
"""
from __future__ import annotations

import copy
import functools
import hashlib
import re
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools import run_lock
from tools.clock import parse_z, utc_now_z
from tools.confined_output import OutputConfinementError, atomic_write_confined_bytes_at_root, create_confined_directory_exclusive, ensure_project_child_directory, read_confined_bytes, remove_confined_bytes_if_equal
from tools.names import PROFILE_CASES_ONLY, PROFILE_LOCAL_PILOT
from tools.project_inventory import read_inventory_receipt
from tools.run_store import (  # the files of a run, right below
    CLOSURE_CACHE as _CLOSURE_CACHE,
    DIGEST as _DIGEST, RUN_FORMAT,
    InputRefusal as _InputRefusal,
    PACK_ROOT as _PACK_ROOT,
    UNSAFE_RUN_ROOT as _UNSAFE_RUN_ROOT,
    canonical_bytes as _canonical_bytes,
    canonical_digest as _digest,
    check_sealed_value as _check_sealed,
    is_reparse as _is_reparse,
    moved_project_allowed,
    moved_recorded as _moved_recorded,
    parse_json_bytes as _parse_json_bytes,
    project_root as _project_root,
    publish_artifact_value as _publish,
    read_artifact as _read_artifact,
    read_run,
    read_run_boundary as _read_run_boundary,
    run_boundary as _run_boundary,
    run_root_is_unsafe,
    run_root_of as _run_root,
    safe_label as _safe_label,
    sealed as _sealed,
    validate_authorization as _validate_authorization,
    validate_schema as _validate_schema,
)
from tools.stack_catalog import through_link


_MODEL_EVENT_TYPES = {"MODEL_REQUESTED", "MODEL_RESPONSE_RECEIVED", "CANDIDATE_PUBLISHED", "REVIEW_REQUESTED"}
_MODEL_STAGE_INSTANCE = re.compile(
    r"^(?:context-marker:(?:baseline|requirements|batch-[0-9]{3})|tc-generator:(?:BATCH-[a-z0-9-]+|rework-1)|assembly|tc-reviewer:(?:canonical|rework-1)|tc-to-autotest:(?:r[12]|repair)|autotest-reviewer:(?:r[12]|repair))$"
)
REPAIR_GENERATOR, REPAIR_REVIEWER = "tc-to-autotest:repair", "autotest-reviewer:repair"  # the two stages of the repair circle: the only model stages after the start of the execution
REPAIR_STAGES = (REPAIR_GENERATOR, REPAIR_REVIEWER)
REWORK_KIND = "rework-round"  # its publication says that the first review sent cases back and the code waits for the rework
LEDGER_KIND = "reviewer-ledger"  # the one kind an attempt publishes again and again, a file a revision
SELF_KIND, LEFT_KIND, DECISION_KIND = "self-review-accepted", "left-before-review", "scope-decision"  # the marks of a run
# the publications that are no receipt of the attempt: the lists of the receipts of an attempt pass them by
CHECK_KIND = "check-result"  # the closing of a check run (``scan --check``): a mark, never a terminal result — a check accepts nothing
CHECK_ANSWER_KIND = "check-answer"  # the answer of the check step: a file of the run the closing needs, no receipt of an attempt
CHECK_SECOND_KIND = "check-second"  # the verdicts of the second look at it, the same kind of file
MARK_KINDS = frozenset({LEDGER_KIND, REWORK_KIND, "review-canaries", SELF_KIND, LEFT_KIND, DECISION_KIND, CHECK_KIND, CHECK_ANSWER_KIND, CHECK_SECOND_KIND})
CHECK_STAGES = {"cases": (), "doc": ("context-marker:",)}  # the model stages a check run of each kind has
_REWORK_STAGE = "tc-generator:rework-1"
CANDIDATE_STAGES = ("tc-generator:", "tc-to-autotest:")  # a stage of these is answered by two events: the response and its candidate
RUN_LEFT = "RUN_LEFT: прогон оставлен до ревью кейсов (finish --abandon LEFT_BEFORE_REVIEW); fix: простой scan того же запроса начнёт новый"
CHECK_RUN_STEP = ("CHECK_RUN_STEP: у прогона проверки (scan --check) свои шаги и свой конец, у обычного прогона — свои; "
                  "fix: следующий шаг покажет run_pipeline status (next_command)")
RUN_CHECKED = "RUN_CHECKED: проверка готова, прогон закрыт; fix: простой scan той же проверки начнёт новую"


_EVENT_TYPES = {"MODULE_SELECTED", "EXECUTION_BASELINE_FROZEN", "CONTEXT_SELECTED", "ATTEMPT_CREATED", *_MODEL_EVENT_TYPES, "ARTIFACT_PUBLISHED", "WAITING_FOR_INPUT", "WAITING_FOR_MODEL", "EXECUTION_STARTED", "EXECUTION_UNKNOWN", "ATTEMPT_TERMINAL", "COMMAND_REFUSED"}
_ACTORS = {"controller"}
_ATTEMPT_EVENTS = {"ATTEMPT_CREATED", "CONTEXT_SELECTED", "ARTIFACT_PUBLISHED", *_MODEL_EVENT_TYPES, "WAITING_FOR_INPUT", "WAITING_FOR_MODEL", "EXECUTION_STARTED", "EXECUTION_UNKNOWN", "ATTEMPT_TERMINAL"}
_CLOSURE_KINDS = {"pre_finalization_trace", "terminal"}  # the files of the closure: closure/<attempt>/<kind>.json


class _PublicationUnknown(run_lock.JournalRefusal):
    """A journal writer failed after an unclassifiable durable-state transition."""

    def __init__(self, message: str) -> None:
        super().__init__("PUBLICATION_UNKNOWN", message)


def _typed_corruption(function):
    """A check of the journal that fails says ``JOURNAL_CORRUPT``; a refusal with a code of its own and a missing journal pass as they are."""

    @functools.wraps(function)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        from tools.json_cli import error_code_prefix

        try:
            return function(*args, **kwargs)
        except ValueError as error:
            if getattr(error, "code", None) or error_code_prefix(str(error)):
                raise
            raise run_lock.JournalRefusal("JOURNAL_CORRUPT", str(error)) from error

    return wrapper


def _validate_event_transitions(events: list[dict[str, Any]]) -> None:
    """Validate the closed Phase 1 order without inferring later-phase semantics."""
    module_selected = False
    phase_two_ready = False
    created: set[str] = set()
    states: dict[str, str] = {}
    execution_started: set[str] = set()
    model_requests: set[tuple[str, str]] = set()
    model_responses: set[tuple[str, str]] = set()
    model_response_digests: dict[tuple[str, str], str] = {}
    candidates: set[tuple[str, str]] = set()
    candidate_stages: set[tuple[str, str]] = set()
    assembled: set[str] = set()
    review_requests: set[tuple[str, str]] = set()
    context_selected: set[str] = set()
    published: set[tuple[str, str]] = set()  # (attempt, kind): one fact of a kind, the revisions of the ledger aside
    for event in events:
        event_type = event["event_type"]
        attempt_id = event.get("attempt_id")
        if event_type == "MODULE_SELECTED":
            if module_selected or attempt_id is not None:
                raise ValueError("invalid event journal")
            module_selected = True
        if event_type == "EXECUTION_BASELINE_FROZEN":  # a later freeze, of the inputs of a new attempt, takes the place of the earlier
            if not module_selected or attempt_id is not None:
                raise ValueError("invalid event journal")
            phase_two_ready = True
        if event_type == "ATTEMPT_CREATED":
            if not module_selected or not phase_two_ready or attempt_id in created or any(state != "TERMINAL" for state in states.values()):
                raise ValueError("invalid event journal")
            created.add(attempt_id)
            states[attempt_id] = "ACTIVE"
            continue
        if attempt_id is not None:
            if attempt_id not in created or states.get(attempt_id) == "TERMINAL":
                raise ValueError("invalid event journal")
            if event_type == "EXECUTION_STARTED":
                if attempt_id in execution_started or any(
                    key[0] == attempt_id and key not in model_responses
                    # the rework or its second round closed by --abort has no answer; the automation of the attempt exists only after the effective canonical (the request reads it), so the result was published
                    and not (key[1] in (_REWORK_STAGE, _REWORK_REVIEW_STAGE) and (attempt_id, "tc-to-autotest:r1") in model_responses)
                    for key in model_requests
                ):
                    raise ValueError("invalid event journal")
                execution_started.add(attempt_id)
            elif event_type == "WAITING_FOR_INPUT":
                states[attempt_id] = "WAITING_FOR_INPUT"
            elif event_type == "WAITING_FOR_MODEL":
                states[attempt_id] = "WAITING_FOR_MODEL"
            elif event_type == "ATTEMPT_TERMINAL":
                states[attempt_id] = "TERMINAL"
            elif event_type in _MODEL_EVENT_TYPES:
                stage = event.get("stage_instance_id")
                # a model event is before the start of the execution, and the stages of the repair are after it, once the result is published (and the input of the repair with it)
                if not isinstance(stage, str) or (attempt_id in execution_started) != (stage in REPAIR_STAGES) or (
                        stage in REPAIR_STAGES and ((attempt_id, "execution-receipt") not in published or (stage == REPAIR_GENERATOR and event_type == "MODEL_REQUESTED" and (attempt_id, "repair-input") not in published))):
                    raise ValueError("invalid model event")
                key = (attempt_id, stage)
                if event_type == "MODEL_REQUESTED":
                    if key in model_requests:
                        raise ValueError("duplicate model request")
                    # the marker in parts — requirements, then the batches, then the merge by code.
                    if stage.startswith("context-marker:") and stage != "context-marker:baseline" and (attempt_id, "context-marker:baseline") in model_requests:
                        raise ValueError("context-marker part request after the merged request")
                    if stage.startswith("context-marker:batch-") and (attempt_id, "context-marker:requirements") not in model_responses:
                        raise ValueError("context-marker part request requires the requirements answer")
                    if stage == "context-marker:baseline" and any(
                        request_attempt == attempt_id and request_stage.startswith("context-marker:")
                        and request_stage != "context-marker:baseline" and (request_attempt, request_stage) not in model_responses
                        for request_attempt, request_stage in model_requests
                    ):
                        raise ValueError("merged context-marker request requires every part answer")
                    if stage.startswith("tc-generator:BATCH-") and attempt_id not in context_selected:
                        raise ValueError("model request requires selected context")
                    if stage.startswith("tc-generator:") and (
                        (attempt_id, "context-marker:baseline") not in model_responses
                        or attempt_id in assembled and not (stage == _REWORK_STAGE and (attempt_id, REWORK_KIND) in published)
                        or stage == _REWORK_STAGE and (attempt_id, REWORK_KIND) not in published
                    ):
                        raise ValueError("generator request is outside canonical assembly lifecycle")
                    if stage.startswith(("tc-reviewer:", "autotest-reviewer:")) and key not in review_requests:
                        raise ValueError("review model request requires review request")
                    model_requests.add(key)
                elif event_type == "MODEL_RESPONSE_RECEIVED":
                    if key not in model_requests or key in model_responses or stage.startswith("tc-generator:BATCH-") and attempt_id in assembled:
                        raise ValueError("model response requires one request")
                    model_responses.add(key)
                    model_response_digests[key] = str(event.get("artifact_digest"))
                elif event_type == "CANDIDATE_PUBLISHED":
                    if stage == "assembly":
                        if not any(
                            response_attempt == attempt_id and response_stage.startswith("tc-generator:")
                            for response_attempt, response_stage in model_responses
                        ):
                            raise ValueError("assembled candidate requires generator response")
                        if attempt_id in assembled:
                            raise ValueError("assembled candidate already published")
                        assembled.add(attempt_id)
                    elif (
                        not stage.startswith(CANDIDATE_STAGES)
                        or key not in model_responses
                        or key in candidate_stages
                        or stage.startswith("tc-generator:BATCH-") and attempt_id in assembled
                        or model_response_digests.get(key) != event.get("artifact_digest")
                    ):
                        raise ValueError("candidate publication requires model response")
                    else:
                        candidate_stages.add(key)
                    candidate = (attempt_id, str(event.get("artifact_digest")))
                    if candidate in candidates:
                        raise ValueError("candidate already published")
                    candidates.add(candidate)
                elif event_type == "REVIEW_REQUESTED":
                    if not stage.startswith(("tc-reviewer:", "autotest-reviewer:")) or key in review_requests or (attempt_id, str(event.get("artifact_digest"))) not in candidates:
                        raise ValueError("review request requires exact published candidate")
                    review_requests.add(key)
            elif event_type == "CONTEXT_SELECTED":
                context_selected.add(attempt_id)
            elif event_type == "ARTIFACT_PUBLISHED":
                kind = event.get("kind")
                if kind != LEDGER_KIND:
                    if (attempt_id, kind) in published:
                        raise ValueError("a second publication of one kind in an attempt")
                    published.add((attempt_id, kind))


_HEAD = "journal-head.json"  # the witness of the journal's length: the number and the digest of its last event


def _head_data(event: Mapping[str, Any]) -> bytes:
    return _canonical_bytes(_sealed({"schema_version": "1.0.0", "run_id": event["run_id"], "seq": event["seq"], "event_digest": event["digest"]}))


def _check_head(project: Path, root: Path, events: Sequence[Mapping[str, Any]]) -> None:
    """The head is, byte for byte, the one of the last event of the journal or of the one before it (a writer cut between the journal and
    the head: the next writer finishes it); none is accepted beside one line only.  Any other is a damaged journal."""
    try:
        data = read_confined_bytes(project, root, root / _HEAD)
    except OutputConfinementError as error:
        raise ValueError("invalid event journal") from error
    if data not in [_head_data(event) for event in events[-2:]] and (data is not None or len(events) > 1):
        raise ValueError("invalid event journal")


def head_behind(project: Path, root: Path, events: Sequence[Mapping[str, Any]]) -> bool:
    """Whether the head is not the one of the last line of the checked journal ``events``: a writer was cut there."""
    return read_confined_bytes(project, root, root / _HEAD) != _head_data(events[-1])


def _finish_head(project: Path, root: Path, events: Sequence[Mapping[str, Any]]) -> None:
    """Under the lock, before anything is written: the head a cut writer left behind is brought to the last line, so it is never two behind."""
    try:
        if head_behind(project, root, events):
            atomic_write_confined_bytes_at_root(project, root, root / _HEAD, _head_data(events[-1]))
    except (OSError, OutputConfinementError, ValueError) as error:
        raise run_lock.JournalRefusal("PUBLICATION_UNKNOWN", "journal head is not written") from error


@_typed_corruption
def _events(project: Path, root: Path) -> list[dict[str, Any]]:
    """The checked event journal; inside closure_cache() only the lines after the checked prefix are checked (the head every time)."""
    cache = _CLOSURE_CACHE.get()
    if cache is None:
        return _events_full(project, root)
    try:
        journal_bytes = read_confined_bytes(project, root, root / "events.jsonl")
    except OutputConfinementError:
        journal_bytes = None
    key = ("journal", str(root))
    entry = cache.get(key)
    if journal_bytes is None or not journal_bytes.endswith(b"\n") or entry is None or not journal_bytes.startswith(entry[0]):
        events = _events_full(project, root)
        if journal_bytes is not None and len(events) == journal_bytes.count(b"\n"):
            cache[key] = (journal_bytes, copy.deepcopy(events))
        return events
    prefix, known = entry
    manifest, _receipt = _run_boundary(project, root)
    # Only a journal checked by its prefix needs the full check on leaving the block.
    cache.setdefault("journal_roots", {})[str(root)] = (project, root)
    result = copy.deepcopy(known)
    previous = result[-1]["digest"] if result else None
    for seq, line in enumerate(journal_bytes[len(prefix):].splitlines(keepends=True), len(result) + 1):
        result.append(_checked_event_line(manifest, seq, line, previous))
        previous = result[-1]["digest"]
    if not result or result[0].get("event_type") != "RUN_CREATED" or sum(event["event_type"] == "RUN_CREATED" for event in result) != 1:
        raise ValueError("invalid event journal")
    _validate_event_transitions(result)
    _check_head(project, root, result)
    cache[key] = (journal_bytes, copy.deepcopy(result))
    return result


def _checked_event_line(manifest: Mapping[str, Any], seq: int, line: bytes, previous: str | None) -> dict[str, Any]:
    """One journal line: its canonical bytes, schema, seal, seq, run and chain link (``_events`` and ``_events_full`` read each line through it)."""
    event = _parse_json_bytes(line, "event journal")
    _check_sealed(event, "event")
    _validate_schema("event.schema.json", event)
    if event.get("schema_version") != "1.0.0" or event.get("seq") != seq or event.get("run_id") != manifest["run_id"] or event.get("prev_digest") != previous:
        raise ValueError("invalid event journal")
    stamp = event.get("observed_at")
    if not isinstance(stamp, str) or not stamp.endswith("Z"):
        raise ValueError("invalid event journal")
    try:
        parse_z(stamp)
    except ValueError as error:
        raise ValueError("invalid event journal") from error
    return event


@_typed_corruption
def _events_full(project: Path, root: Path) -> list[dict[str, Any]]:
    try:
        journal_bytes = read_confined_bytes(project, root, root / "events.jsonl")
    except OutputConfinementError as error:
        raise ValueError("invalid event journal") from error
    if journal_bytes is None:
        raise _InputRefusal("missing event journal")
    manifest, _receipt = _run_boundary(project, root)  # before the lines: a run of another format is refused as such, whatever its journal
    if not journal_bytes.endswith(b"\n") or not journal_bytes:
        raise ValueError("invalid event journal")
    previous: str | None = None
    result: list[dict[str, Any]] = []
    for seq, line in enumerate(journal_bytes.splitlines(keepends=True), 1):
        event = _checked_event_line(manifest, seq, line, previous)
        previous = event["digest"]
        result.append(event)
    if not result or result[0].get("event_type") != "RUN_CREATED" or result[0].get("seq") != 1 or result[0].get("artifact_digest") != manifest["digest"] or "attempt_id" in result[0] or "batch_id" in result[0] or sum(event["event_type"] == "RUN_CREATED" for event in result) != 1:
        raise ValueError("invalid event journal")
    _validate_event_transitions(result)
    _check_head(project, root, result)
    return result


def create_run(project: Path, policy_profile: str, authorization: Mapping[str, Any]) -> Mapping[str, Any]:
    return _create_run(project, policy_profile, authorization, None)


def create_scan_run(project: Path, policy_profile: str, authorization: Mapping[str, Any], scan_request: Mapping[str, Any],
                    skipped: Mapping[str, str] | None = None, outside: Mapping[str, str] | None = None, unread: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
    """The run of a scan — its flags as given go to the manifest (``scan_request``); lowered when ``skipped``; *outside*: of each document taken by section, the
    digest of what its sections hide (``outside_sections``); *unread*: of the files of OpenSpec of ``--docs``, the places not read (``openspec_unread``), None: there is no such file."""
    downgrade = None if skipped is None else {"requested_policy_profile": PROFILE_LOCAL_PILOT, **skipped}
    return _create_run(project, PROFILE_CASES_ONLY if skipped is not None else policy_profile, authorization, downgrade, scan_request, outside, unread)


def create_lowered_run(project: Path, authorization: Mapping[str, Any], skipped: Mapping[str, str]) -> Mapping[str, Any]:
    """A local-pilot request whose build is not ready runs as cases-only-v1; the manifest keeps both profiles."""
    return _create_run(project, PROFILE_CASES_ONLY, authorization, {"requested_policy_profile": PROFILE_LOCAL_PILOT, **skipped})


def _create_run(project: Path, policy_profile: str, authorization: Mapping[str, Any], downgrade: Mapping[str, Any] | None,
                scan_request: Mapping[str, Any] | None = None, outside: Mapping[str, str] | None = None, unread: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
    safe_auth = _validate_authorization(policy_profile, authorization)
    root_project = _project_root(project)
    runs = root_project / ".pilot-runs"
    if run_root_is_unsafe(root_project):
        raise ValueError(_UNSAFE_RUN_ROOT)
    runs_existed = runs.exists()
    run_id = uuid.uuid4().hex
    root = runs / run_id
    receipt: dict[str, Any] | None = None
    manifest: dict[str, Any] | None = None
    try:
        ensure_project_child_directory(root_project, runs)
        create_confined_directory_exclusive(root_project, runs, root)
        if _is_reparse(root):
            raise ValueError(_UNSAFE_RUN_ROOT)
        create_confined_directory_exclusive(root_project, root, root / "tmp")  # where --out writes; the code makes it, not the agent
        receipt_data = {"schema_version": "1.0.0", "run_id": run_id, "request_id": safe_auth["request_id"], "policy_profile": policy_profile, "execution_requested": safe_auth["execution_requested"]}
        if "host_id" in safe_auth:
            receipt_data["host_id"] = safe_auth["host_id"]
        if safe_auth.get("accept_self_review") is True:
            # the human's choice before any review, under the same digest; absent means the prior rules.
            receipt_data["accept_self_review"] = True
        if safe_auth.get("disposition_policy") == "cleanup":
            # decided once at scan; absent means quarantine and the receipt keeps its prior bytes.
            receipt_data["disposition_policy"] = "cleanup"
        receipt = _publish(root_project, root, root / "run-authorization-receipt.json", receipt_data, "authorization receipt")
        manifest_data = {"schema_version": "1.0.0", "run_format": RUN_FORMAT, "run_id": run_id, "project": str(root_project), "policy_profile": policy_profile, "authorization_digest": receipt["digest"]}
        if downgrade is not None:
            manifest_data["requested_policy_profile"] = str(downgrade["requested_policy_profile"])
            manifest_data["execution_skipped"] = {"reason": str(downgrade["reason"]), "fix": str(downgrade["fix"])}
        if scan_request is not None:
            # the scan's own flags as given — to compare a repeated scan and to print the next scan; absent in a run no scan made.
            manifest_data["scan_request"] = dict(scan_request)
        if outside:
            manifest_data["outside_sections"] = dict(outside)
        if unread is not None:  # {} too: the files of OpenSpec were read and no place was left
            manifest_data["openspec_unread"] = dict(unread)
        manifest = _publish(root_project, root, root / "run-manifest.json", manifest_data, "run manifest")
        _append_event(root_project, root, "RUN_CREATED", actor="controller", attempt_id=None, batch_id=None, artifact_digest=manifest["digest"])
        return {"run_root": str(root), "manifest": manifest, "authorization": receipt}
    except _PublicationUnknown:
        raise
    except Exception:
        for key in [key for key in (_CLOSURE_CACHE.get() or {}) if isinstance(key, tuple) and key[0] == "boundary" and key[2] == str(root)]:
            del _CLOSURE_CACHE.get()[key]  # the run is taken back: no read of it outlives it
        for target, artifact in ((root / "run-manifest.json", manifest), (root / "run-authorization-receipt.json", receipt)):
            if artifact is not None:
                try:
                    remove_confined_bytes_if_equal(root_project, root, target, _canonical_bytes(artifact))
                except OutputConfinementError:
                    pass
        for directory in (root / "tmp", root):
            try:
                directory.rmdir()
            except OSError:
                pass
        if not runs_existed:
            try:
                runs.rmdir()
            except OSError:
                pass
        raise


def _attempts(project: Path, root: Path, events: list[dict[str, Any]], allow_uncommitted_id: str | None = None) -> list[dict[str, Any]]:
    directory = root / "attempts"
    if not directory.exists():
        return []
    if _is_reparse(directory):
        raise ValueError("invalid attempt path")
    creation_events = [event for event in events if event["event_type"] == "ATTEMPT_CREATED"]
    created = {event.get("attempt_id"): event for event in creation_events}
    if len(created) != len(creation_events):
        raise ValueError("invalid attempt")
    paths = list(directory.glob("*.json"))
    allowed = set(created)
    if allow_uncommitted_id is not None:
        allowed.add(allow_uncommitted_id)
    if len(paths) != len(allowed) or {path.stem for path in paths} != allowed:
        raise ValueError("invalid attempt")
    manifest, _receipt = _run_boundary(project, root)
    result: list[dict[str, Any]] = []
    for event in creation_events:
        attempt_id = event.get("attempt_id")
        path = directory / f"{attempt_id}.json"
        attempt = _read_artifact(project, root, path, "attempt")
        if event.get("artifact_digest") != attempt.get("digest"):
            raise ValueError("invalid attempt")
        _validate_attempt_record(project, root, manifest, attempt, path.stem, result, [item for item in events if item["seq"] < event["seq"]])
        result.append(attempt)
    return result


def _state_for(attempt_id: str, events: list[dict[str, Any]]) -> str:
    state = "ACTIVE"
    for event in events:
        if event.get("attempt_id") != attempt_id:
            continue
        if event["event_type"] == "WAITING_FOR_INPUT":
            state = "WAITING_FOR_INPUT"
        elif event["event_type"] == "WAITING_FOR_MODEL":
            state = "WAITING_FOR_MODEL"
        elif event["event_type"] == "ATTEMPT_TERMINAL":
            state = "TERMINAL"
    return state


def _recover_single_uncommitted_attempt(project: Path, root: Path, events: list[dict[str, Any]], expected: Mapping[str, Any]) -> None:
    """Remove the one sealed attempt left before its creation event could commit."""
    directory = root / "attempts"
    if not directory.exists():
        return
    if _is_reparse(directory):
        raise ValueError("invalid attempt path")
    created = {event.get("attempt_id") for event in events if event["event_type"] == "ATTEMPT_CREATED"}
    candidates = [path for path in directory.glob("*.json") if path.stem not in created]
    if not candidates:
        return
    if len(candidates) != 1:
        raise ValueError("uncommitted attempt is ambiguous")
    candidate = candidates[0]
    attempt = _read_artifact(project, root, candidate, "attempt")
    if attempt.get("attempt_id") != candidate.stem or any(attempt.get(key) != value for key, value in expected.items()) or any(key in attempt for key in {"parent_attempt_id", "retry_reason"} - set(expected)):
        raise ValueError("uncommitted attempt is invalid")
    committed = _attempts(project, root, events, allow_uncommitted_id=candidate.stem)
    if any(_state_for(item["attempt_id"], events) != "TERMINAL" for item in committed):
        raise ValueError("uncommitted attempt is invalid")
    if not committed:
        if "parent_attempt_id" in expected or "retry_reason" in expected:
            raise ValueError("uncommitted attempt is invalid")
    else:
        previous = committed[-1]
        parent_events = [event["event_type"] for event in events if event.get("attempt_id") == previous["attempt_id"]]
        if expected.get("parent_attempt_id") != previous["attempt_id"] or expected.get("retry_reason") is None or previous["module"] != expected["module"] or "EXECUTION_UNKNOWN" in parent_events:
            raise ValueError("uncommitted attempt is invalid")
    try:
        removed = remove_confined_bytes_if_equal(project, root, candidate, _canonical_bytes(attempt))
    except OutputConfinementError as error:
        raise ValueError("uncommitted attempt is invalid") from error
    if not removed:
        raise ValueError("uncommitted attempt is invalid")


@contextmanager
def closure_cache():
    """Remember derived state and successful receipt validations for one closure."""
    if _CLOSURE_CACHE.get() is not None:
        yield
        return
    cache: dict[Any, Any] = {}
    token = _CLOSURE_CACHE.set(cache)
    try:
        yield
        # one full check of every journal the block read, so a head or a journal changed inside the block is still caught.
        for project, root in list(cache.get("journal_roots", {}).values()):
            if not (root / "events.jsonl").exists():  # a journal the block read that is gone on leaving it is refused, not skipped
                raise run_lock.JournalRefusal("JOURNAL_CORRUPT", "event journal gone inside the block")
            _events_full(project, root)
        # the manifest and the receipt every read of the block was handed: read again, they are the same bytes' meaning
        for key in [key for key in cache if isinstance(key, tuple) and key[0] == "boundary"]:
            if _read_run_boundary(Path(key[1]), Path(key[2])) != cache[key]:
                raise ValueError("invalid run boundary")
    finally:
        _CLOSURE_CACHE.reset(token)


@contextmanager
def look_aside():
    """A look at the other runs of the project, one of a moved project too: what it reads is checked on leaving it, by the permission it was read with, and is no part of the closure of the command."""
    token = _CLOSURE_CACHE.set(None)
    try:
        with moved_project_allowed(), closure_cache():
            yield
    finally:
        _CLOSURE_CACHE.reset(token)


def closure_cached(function):
    """Run a public entry point inside one closure_cache(); nested entry points reuse the outer one."""

    @functools.wraps(function)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        with closure_cache():
            return function(*args, **kwargs)

    wrapper.__closure_cached__ = True
    return wrapper


def derive_state(run_root: Path) -> Mapping[str, Any]:
    cache = _CLOSURE_CACHE.get()
    if cache is None:
        return _derive_state(run_root)
    project, root = _run_root(run_root)
    try:
        journal = read_confined_bytes(project, root, root / "events.jsonl")
    except OutputConfinementError:
        journal = None
    if journal is None:
        return _derive_state(run_root)
    key = ("state", str(root), hashlib.sha256(journal).hexdigest())
    if key not in cache:
        cache[key] = copy.deepcopy(_derive_state(run_root))
        return copy.deepcopy(cache[key])
    state = copy.deepcopy(cache[key])
    # A reused state did not reread the head, so the journal gets the full check on leaving the block.
    cache.setdefault("journal_roots", {})[str(root)] = (project, root)
    # The attempt records name a module directory of the project; that check looks at the tree, so it runs again.
    for attempt in state["attempts"]:
        module = _module(project, attempt.get("module"))
        if not _module_selection_is_bound(project, root, state["events"], module):
            raise ValueError("module selection binding is invalid")
    return state


def _derive_state(run_root: Path) -> Mapping[str, Any]:
    project, root = _run_root(run_root)
    events = _events(project, root)
    attempts = _attempts(project, root, events)
    known = {attempt["attempt_id"] for attempt in attempts}
    if any(event["event_type"] in _ATTEMPT_EVENTS and event.get("attempt_id") not in known for event in events):
        raise ValueError("unknown attempt id in event journal")
    projected = [{**attempt, "state": _state_for(attempt["attempt_id"], events)} for attempt in attempts]
    return {"events": events, "attempts": projected}


def _model_lifecycle_projection_with_state(
    state: Mapping[str, Any],
    attempt_id: str,
) -> Mapping[str, Any]:
    if not any(item.get("attempt_id") == attempt_id for item in state["attempts"]):
        raise ValueError("unknown model lifecycle attempt")
    stages: dict[str, dict[str, Mapping[str, Any]]] = {}
    for event in state["events"]:
        if event.get("attempt_id") != attempt_id or event.get("event_type") not in _MODEL_EVENT_TYPES:
            continue
        stage = str(event["stage_instance_id"])
        by_type = stages.setdefault(stage, {})
        event_type = str(event["event_type"])
        if event_type in by_type:
            raise ValueError("ambiguous model lifecycle")
        by_type[event_type] = event
    return {"attempt_id": attempt_id, "stages": stages}


def whole_answers(events: Sequence[Mapping[str, Any]], attempt_id: str) -> list[Mapping[str, Any]]:
    """The responses of the attempt that are whole answers, in the order of the journal: of a stage of ``CANDIDATE_STAGES`` only with its
    candidate published too.  A command cut between the two events leaves the stage unanswered until ``submit`` or ``prepare`` writes the
    candidate."""
    mine = [event for event in events if event.get("attempt_id") == attempt_id]
    candidates = {event.get("stage_instance_id") for event in mine if event.get("event_type") == "CANDIDATE_PUBLISHED"}
    return [event for event in mine if event.get("event_type") == "MODEL_RESPONSE_RECEIVED"
            and (event.get("stage_instance_id") in candidates or not str(event.get("stage_instance_id")).startswith(CANDIDATE_STAGES))]


def is_left(events: Sequence[Mapping[str, Any]], attempt_id: str) -> bool:
    """The run was left at the attempt: the journal holds the publication of the mark; the mark file decides nothing."""
    return any(event.get("kind") == LEFT_KIND and event.get("attempt_id") == attempt_id and event.get("event_type") == "ARTIFACT_PUBLISHED"
               for event in events)


def refuse_left(events: Sequence[Mapping[str, Any]], attempt_id: str) -> None:
    """No write on an attempt the run was left at — the plain scan of the request starts a new run."""
    if is_left(events, attempt_id):
        raise ValueError(RUN_LEFT)


def check_kind(manifest: Mapping[str, Any]) -> str | None:
    """What ``scan --check`` asked to check (``cases`` or ``doc``), None for an ordinary run — read from the manifest of the run only."""
    value = (manifest.get("scan_request") or {}).get("check")
    return str(value) if value else None


def is_checked(events: Sequence[Mapping[str, Any]], attempt_id: str) -> bool:
    """The check of the attempt is closed: the journal holds the publication of its mark."""
    return any(event.get("kind") == CHECK_KIND and event.get("attempt_id") == attempt_id and event.get("event_type") == "ARTIFACT_PUBLISHED"
               for event in events)


def is_closed(state: Mapping[str, Any]) -> bool:
    """The last attempt takes no further step: it has its terminal result, or it is a check closed by its mark.  Such a run is read as it was recorded."""
    attempt = state["attempts"][-1] if state["attempts"] else None
    return attempt is not None and (attempt.get("state") == "TERMINAL" or is_checked(state["events"], str(attempt["attempt_id"])))


def _refuse_outside_check(manifest: Mapping[str, Any], event_type: str, kind: str | None, stage: str | None) -> None:
    """One door for both sides: a check run gets no candidate, review, execution or terminal result, and an ordinary run never closes as a check."""
    check = check_kind(manifest)
    if check is None:
        if kind in (CHECK_KIND, CHECK_ANSWER_KIND, CHECK_SECOND_KIND):
            raise ValueError(CHECK_RUN_STEP)
    elif (event_type in ("ATTEMPT_TERMINAL", "CANDIDATE_PUBLISHED", "EXECUTION_STARTED", "EXECUTION_UNKNOWN") or kind in (LEDGER_KIND, REWORK_KIND)
          or stage is not None and not stage.startswith(CHECK_STAGES.get(check, ()))):
        raise ValueError(CHECK_RUN_STEP)


def model_lifecycle_projection(
    run_root: Path,
    attempt_id: str,
) -> Mapping[str, Any]:
    """Return model-stage facts only after the journal transition policy is proven."""
    return _model_lifecycle_projection_with_state(derive_state(run_root), attempt_id)


def model_transport_attempts_allowed(stage_instance_id: str, transport_attempts: Any) -> bool:
    """Every model stage may repeat its call once after a schema or validation error of the answer."""
    return type(transport_attempts) is int and transport_attempts in {1, 2} and _MODEL_STAGE_INSTANCE.fullmatch(str(stage_instance_id)) is not None


def _append_event(project: Path, root: Path, event_type: str, *, actor: str, attempt_id: str | None, batch_id: str | None, artifact_digest: str | None, stage_instance_id: str | None = None, transport_attempts: int | None = None, kind: str | None = None) -> dict[str, Any]:
    events = _events(project, root) if (root / "events.jsonl").exists() else []
    manifest, _receipt = _run_boundary(project, root)
    if events:
        _finish_head(project, root, events)
    if event_type == "MODEL_RESPONSE_RECEIVED" and transport_attempts is None:
        transport_attempts = 1
    identity = (event_type, actor, attempt_id, batch_id, stage_instance_id, transport_attempts, artifact_digest, kind)
    existing = next((event for event in events if (event["event_type"], event["actor"], event.get("attempt_id"), event.get("batch_id"), event.get("stage_instance_id"), event.get("transport_attempts"), event.get("artifact_digest"), event.get("kind")) == identity), None)
    if event_type != "RUN_CREATED" and event_type not in _EVENT_TYPES or actor not in _ACTORS or (artifact_digest is not None and not _DIGEST.fullmatch(artifact_digest)):
        raise ValueError("invalid event")
    refused = event_type == "COMMAND_REFUSED"  # of an answer of a model, it names the stage and which call of it was refused
    if refused and (artifact_digest is None or batch_id is not None
                    or (stage_instance_id, transport_attempts) != (None, None) and not model_transport_attempts_allowed(stage_instance_id, transport_attempts)):
        raise ValueError("refusal event requires the digest of its line, names no batch, and a refused answer names its model stage with its call")
    if event_type == "RUN_CREATED" and events:
        raise ValueError("invalid event")
    if event_type != "RUN_CREATED" and not events:
        raise ValueError("invalid event")
    if event_type == "MODULE_SELECTED" and existing is None and any(event["event_type"] == "MODULE_SELECTED" for event in events):
        raise ValueError("module already selected")
    if event_type in _ATTEMPT_EVENTS and attempt_id is None:
        raise ValueError("attempt event requires attempt id")
    if event_type in {"RUN_CREATED", "MODULE_SELECTED", "EXECUTION_BASELINE_FROZEN", "COMMAND_REFUSED"} and attempt_id is not None:
        raise ValueError("event must not name attempt")
    if event_type in _MODEL_EVENT_TYPES:
        if not isinstance(stage_instance_id, str) or _MODEL_STAGE_INSTANCE.fullmatch(stage_instance_id) is None:
            raise ValueError("invalid model event stage")
        if artifact_digest is None:
            raise ValueError("model event requires an artifact digest")
        if event_type == "MODEL_RESPONSE_RECEIVED":
            if not model_transport_attempts_allowed(stage_instance_id, transport_attempts):
                raise ValueError("invalid model transport attempt count")
        elif transport_attempts is not None:
            raise ValueError("transport attempt count belongs only to model response")
    elif stage_instance_id is not None and not refused:
        raise ValueError("non-model event must not name model stage")
    elif transport_attempts is not None and not refused:
        raise ValueError("non-model event must not name transport attempts")
    if batch_id is not None and not _safe_label(batch_id):
        raise ValueError("invalid event")
    if attempt_id is not None:
        if existing is None:
            _refuse_outside_check(manifest, event_type, kind, stage_instance_id)
        if event_type == "ATTEMPT_CREATED":
            if not any(event["event_type"] == "MODULE_SELECTED" for event in events) or not any(event["event_type"] == "EXECUTION_BASELINE_FROZEN" for event in events):
                raise ValueError("execution baseline must be frozen first")
            if existing is None and any(event["event_type"] == "ATTEMPT_CREATED" and event.get("attempt_id") == attempt_id for event in events):
                raise ValueError("attempt creation binding is invalid")
            _validate_attempt_creation_candidate(project, root, manifest, events, attempt_id, artifact_digest)
        else:
            known = {item["attempt_id"] for item in _attempts(project, root, events)}
            if attempt_id not in known:
                raise ValueError("unknown attempt id")
        if event_type == "EXECUTION_STARTED" and any(event["event_type"] == "EXECUTION_STARTED" and event.get("attempt_id") == attempt_id for event in events):
            raise ValueError("execution already started")
        if event_type == "ATTEMPT_TERMINAL" and existing is None:
            if artifact_digest is None:
                raise ValueError("terminal event requires a result digest")
            _validate_terminal_transition(project, root, attempt_id, artifact_digest, events)
        if existing is not None:
            return existing
        if _state_for(attempt_id, events) == "TERMINAL":
            raise ValueError("terminal attempt is immutable")
        refuse_left(events, attempt_id)  # the mark is the last event of its attempt; a refusal names no attempt and is taken
        if is_checked(events, attempt_id):  # so is the mark of a closed check
            raise ValueError(RUN_CHECKED)
    elif existing is not None:
        return existing
    value: dict[str, Any] = {"schema_version": "1.0.0", "seq": len(events) + 1, "event_type": event_type, "run_id": manifest["run_id"], "actor": actor, "observed_at": utc_now_z(), "prev_digest": events[-1]["digest"] if events else None}
    if attempt_id is not None:
        value["attempt_id"] = attempt_id
    if batch_id is not None:
        value["batch_id"] = batch_id
    if kind is not None:
        value["kind"] = kind
    if stage_instance_id is not None:
        value["stage_instance_id"] = stage_instance_id
    if transport_attempts is not None:
        value["transport_attempts"] = transport_attempts
    if artifact_digest is not None:
        value["artifact_digest"] = artifact_digest
    event = _sealed(value)
    _validate_schema("event.schema.json", event)
    _validate_event_transitions(events + [event])
    data = _canonical_bytes(event)
    journal = root / "events.jsonl"
    prior = read_confined_bytes(project, root, journal) or b""
    failure: BaseException | None = None
    try:
        atomic_write_confined_bytes_at_root(project, root, journal, prior + data)
    except (OSError, OutputConfinementError, ValueError) as error:
        failure = error
    try:
        written = read_confined_bytes(project, root, journal) or b""  # the one read after the write
    except (OSError, OutputConfinementError, ValueError) as read_error:
        raise _PublicationUnknown("event publication journal is unreadable") from read_error
    if written == prior:
        raise run_lock.JournalRefusal("PUBLICATION_UNKNOWN", "event publication failed") from failure
    if written != prior + data:
        raise _PublicationUnknown("event publication state is unknown") from failure
    try:
        atomic_write_confined_bytes_at_root(project, root, root / _HEAD, _head_data(event))
    except (OSError, OutputConfinementError, ValueError) as error:
        raise _PublicationUnknown("committed event head is not written") from error
    return event


@closure_cached
def append_event(run_root: Path, event_type: str, *, actor: str, attempt_id: str | None = None, batch_id: str | None = None, artifact_digest: str | None = None, stage_instance_id: str | None = None, transport_attempts: int | None = None, kind: str | None = None) -> Mapping[str, Any]:
    if event_type == "MODEL_REQUESTED":
        raise ValueError("MODEL_REQUESTED requires publish_model_request")
    if event_type == "EXECUTION_STARTED":
        raise ValueError("EXECUTION_STARTED requires claim_execution_start")
    if event_type == "EXECUTION_UNKNOWN":
        raise ValueError("EXECUTION_UNKNOWN requires record_execution_unknown")
    project, root = _run_root(run_root)
    return _append_event(project, root, event_type, actor=actor, attempt_id=attempt_id, batch_id=batch_id, artifact_digest=artifact_digest, stage_instance_id=stage_instance_id, transport_attempts=transport_attempts, kind=kind)


_REVIEW_STAGE = re.compile(r"^(?:tc-reviewer:(?:canonical|rework-1)|autotest-reviewer:(?:r[12]|repair))$")
_REWORK_REVIEW_STAGE = "tc-reviewer:rework-1"


@closure_cached
def request_review(run_root: Path, attempt_id: str, stage_instance_id: str, candidate_digest: str) -> Mapping[str, Any]:
    """The one REVIEW_REQUESTED of a reviewer stage, on the exact candidate it reviews.

    tc-reviewer:canonical reviews the assembled candidate; autotest-reviewer:rN reviews the candidate of
    tc-to-autotest:rN. The same digest again returns the recorded event; another digest is refused.
    """
    if not isinstance(stage_instance_id, str) or not _REVIEW_STAGE.fullmatch(stage_instance_id):
        raise ValueError("REVIEW_STAGE_INVALID: review requests are for tc-reviewer:canonical and autotest-reviewer:r1|r2|repair only")
    if not isinstance(candidate_digest, str) or not _DIGEST.fullmatch(candidate_digest):
        raise ValueError("REVIEW_DIGEST_INVALID: the candidate digest must be sha256:<64 hex>")
    project, root = _run_root(run_root)
    state = derive_state(root)
    attempt = next((item for item in state["attempts"] if item["attempt_id"] == attempt_id), None)
    if attempt is None or attempt["state"] == "TERMINAL":
        raise ValueError("REVIEW_ATTEMPT_INVALID: no open attempt " + str(attempt_id))
    if attempt["policy_profile"] == PROFILE_CASES_ONLY and stage_instance_id.startswith("autotest-reviewer:"):
        raise ValueError(f"MODEL_STAGE_NOT_IN_PROFILE: {stage_instance_id} is a stage of the automation, and this run is «Только кейсы»; fix: прогон только кейсов — "
                         "автотесты строит новый прогон «Кейсы и автотесты» (scan без --profile cases-only) в поставке с автотестами")
    events = [event for event in state["events"] if event.get("attempt_id") == attempt_id]
    recorded = [event for event in events if event["event_type"] == "REVIEW_REQUESTED" and event.get("stage_instance_id") == stage_instance_id]
    if recorded:
        if recorded[0].get("artifact_digest") == candidate_digest:
            return recorded[0]
        raise ValueError(f"REVIEW_ALREADY_REQUESTED: {stage_instance_id} already reviews {recorded[0].get('artifact_digest')}")
    source = ("assembly" if stage_instance_id == "tc-reviewer:canonical" else _REWORK_STAGE if stage_instance_id == _REWORK_REVIEW_STAGE
              else stage_instance_id.replace("autotest-reviewer:", "tc-to-autotest:", 1))
    candidates = [event for event in events if event["event_type"] == "CANDIDATE_PUBLISHED" and event.get("stage_instance_id") == source]
    if not any(event.get("artifact_digest") == candidate_digest for event in candidates):
        published = [str(event.get("artifact_digest")) for event in candidates]
        raise ValueError(f"REVIEW_CANDIDATE_NOT_PUBLISHED: {candidate_digest} is not the published {source} candidate {published}")
    return _append_event(project, root, "REVIEW_REQUESTED", actor="controller", attempt_id=attempt_id, batch_id=None,
                         artifact_digest=candidate_digest, stage_instance_id=stage_instance_id)


class ModulePathError(ValueError):
    """``module`` of an attempt is not a folder of the project; ``str`` is a reason that carries nothing of the project's text."""


_MODULE_PATH_CHARS = frozenset(":") | {chr(code) for code in range(32)}


def module_path_problem(project: Path, value: Any) -> str | None:
    """Why *value* cannot be ``module`` of an attempt — the one check of ``create_attempt``, ``ready`` and the schema's
    complement.  The schema takes any path of parts without ``:`` and control characters (a Cyrillic or spaced folder is a
    folder); a part ``.`` or ``..``, an empty part, a folder that is missing or a link out of the project are refused here."""
    if not isinstance(value, str):
        return "путь модуля не строка"
    raw = value.replace("\\", "/")
    if raw == ".":
        return None
    if not raw or raw.startswith("/") or any(char in _MODULE_PATH_CHARS for char in raw.replace("/", "")) or any(part in {"", ".", ".."} for part in raw.split("/")):
        return "путь модуля должен быть относительным путём папки проекта из частей без «.», «..», «:» и управляющих символов"
    candidate = project.joinpath(*raw.split("/"))
    if through_link(project, candidate):  # before anything follows it
        return "папка модуля — ссылка (junction или symlink)"
    if not candidate.exists() or not candidate.is_dir():
        return "папки модуля нет в проекте"
    try:
        candidate.resolve(strict=True).relative_to(project)
    except ValueError:
        return "папка модуля вне проекта"
    return None


def _module(project: Path, value: Any) -> str:
    problem = module_path_problem(project, value)
    if problem is not None:
        raise ModulePathError(f"module is invalid: {problem}")
    return "." if value == "." else str(value).replace("\\", "/")


def module_selection_digest(project: Path, module: str) -> str:
    """Return the deterministic receipt digest for one normalized project module."""
    root = _project_root(project)
    normalized = _module(root, module)
    return _digest({"schema_version": "1.0.0", "project": str(root), "module": normalized})


def _module_selection_is_bound(project: Path, root: Path, events: list[dict[str, Any]], module: str) -> bool:
    selected = [event for event in events if event["event_type"] == "MODULE_SELECTED"]
    if len(selected) != 1:
        return False
    if selected[0].get("artifact_digest") == module_selection_digest(project, module):
        return True
    recorded = _moved_recorded(project, root)  # the digest binds the path where the run was made
    return recorded is not None and selected[0].get("artifact_digest") == _digest(
        {"schema_version": "1.0.0", "project": recorded, "module": _module(_project_root(project), module)})


def _validate_attempt_record(
    project: Path,
    root: Path,
    manifest: Mapping[str, Any],
    attempt: Mapping[str, Any],
    filename: str,
    earlier: list[dict[str, Any]],
    events: list[dict[str, Any]],
) -> None:
    if attempt.get("attempt_id") != filename or attempt.get("run_id") != manifest["run_id"] or attempt.get("project") != manifest["project"] or attempt.get("policy_profile") != manifest["policy_profile"]:
        raise ValueError("invalid attempt")
    module = _module(project, attempt.get("module"))
    if not _module_selection_is_bound(project, root, events, module):
        raise ValueError("module selection binding is invalid")
    parent = attempt.get("parent_attempt_id")
    retry = attempt.get("retry_reason")
    if not earlier:
        if parent is not None or retry is not None:
            raise ValueError("invalid attempt")
        return
    previous = earlier[-1]
    if parent != previous["attempt_id"] or not _safe_label(retry) or previous["module"] != module:
        raise ValueError("invalid attempt")
    prior_events = [event["event_type"] for event in events if event.get("attempt_id") == parent]
    if _state_for(parent, events) != "TERMINAL" or "EXECUTION_UNKNOWN" in prior_events:
        raise ValueError("invalid attempt")


def _validate_attempt_creation_candidate(project: Path, root: Path, manifest: Mapping[str, Any], events: list[dict[str, Any]], attempt_id: str, artifact_digest: str | None) -> dict[str, Any]:
    attempts = _attempts(project, root, events, allow_uncommitted_id=attempt_id)
    candidate = _read_artifact(project, root, root / "attempts" / f"{attempt_id}.json", "attempt")
    if candidate.get("digest") != artifact_digest:
        raise ValueError("attempt creation binding is invalid")
    if any(event.get("attempt_id") == attempt_id for event in events):
        return candidate
    _validate_attempt_record(project, root, manifest, candidate, attempt_id, attempts, events)
    return candidate


def create_attempt(run_root: Path, identity: Mapping[str, Any], baseline: Mapping[str, Any]) -> Mapping[str, Any]:
    project, root = _run_root(run_root)
    events = _events(project, root)
    manifest, _receipt = _run_boundary(project, root)
    if not any(event["event_type"] == "MODULE_SELECTED" for event in events):
        raise ValueError("module must be selected first")
    if set(identity) - {"project", "module", "policy_profile", "parent_attempt_id", "retry_reason"}:
        raise ValueError("baseline is invalid")
    if identity.get("project") != manifest["project"] or identity.get("policy_profile") != manifest["policy_profile"]:
        raise ValueError("attempt identity mismatch")
    module = _module(project, identity.get("module"))
    if not _module_selection_is_bound(project, root, events, module):
        raise ValueError("module selection binding is invalid")
    parent = identity.get("parent_attempt_id")
    retry = identity.get("retry_reason")
    if (parent is None and retry is not None) or (parent is not None and not _safe_label(retry)):
        raise ValueError("child attempt lineage is invalid")
    baseline_digest = baseline.get("digest") if isinstance(baseline, Mapping) else None
    if not isinstance(baseline_digest, str) or not _DIGEST.fullmatch(baseline_digest):
        raise ValueError("baseline is invalid")
    expected = {"run_id": manifest["run_id"], "project": manifest["project"], "module": module, "policy_profile": manifest["policy_profile"], "baseline_digest": baseline_digest}
    if parent is not None:
        expected["parent_attempt_id"] = parent
        expected["retry_reason"] = retry
    _recover_single_uncommitted_attempt(project, root, events, expected)
    state = derive_state(root)
    events = list(state["events"])
    if any(item["state"] != "TERMINAL" for item in state["attempts"]):
        raise ValueError("active attempt exists")
    if not state["attempts"]:
        if parent is not None or retry is not None:
            raise ValueError("first attempt cannot have lineage")
    else:
        previous = state["attempts"][-1]
        if parent != previous["attempt_id"] or not _safe_label(retry):
            raise ValueError("child attempt lineage is invalid")
        if previous["project"] != manifest["project"] or previous["module"] != module or previous["policy_profile"] != manifest["policy_profile"]:
            raise ValueError("child attempt identity mismatch")
        old_types = [event["event_type"] for event in events if event.get("attempt_id") == parent]
        if "EXECUTION_UNKNOWN" in old_types:
            raise ValueError("process-stop evidence required")
    from tools.project_inventory import InventoryError, project_identity, read_execution_baseline, read_inventory_receipt, validate_execution_baseline_binding

    try:
        baseline_name = baseline_digest.removeprefix("sha256:") + ".json"
        frozen_baseline = read_execution_baseline(project, root, root / "baselines" / baseline_name)
        inventory_name = str(frozen_baseline["inventory_digest"]).removeprefix("sha256:") + ".json"
        frozen_inventory = read_inventory_receipt(project, root, root / "inventories" / inventory_name)
        module_root = project if module == "." else project.joinpath(*module.split("/"))
        validate_execution_baseline_binding(frozen_baseline, frozen_inventory, module_root, policy_profile=manifest["policy_profile"])
    except InventoryError as error:
        raise ValueError("execution baseline proof is invalid") from error
    if (
        dict(baseline) != frozen_baseline
        or frozen_baseline.get("module") != module
        or frozen_baseline.get("project_identity") != project_identity(project)
        or frozen_baseline.get("inventory_digest") != frozen_inventory.get("digest")
        or not any(event["event_type"] == "EXECUTION_BASELINE_FROZEN" and event.get("artifact_digest") == frozen_baseline["digest"] for event in events)
    ):
        raise ValueError("execution baseline proof is invalid")
    attempt_id = uuid.uuid4().hex
    value: dict[str, Any] = {"schema_version": "1.0.0", "run_id": manifest["run_id"], "attempt_id": attempt_id, "project": manifest["project"], "module": module, "policy_profile": manifest["policy_profile"], "baseline_digest": baseline["digest"]}
    if parent is not None:
        value["parent_attempt_id"] = parent
        value["retry_reason"] = retry
    target = root / "attempts" / f"{attempt_id}.json"
    attempt = _publish(project, root, target, value, "attempt")
    data = _canonical_bytes(attempt)
    try:
        _append_event(project, root, "ATTEMPT_CREATED", actor="controller", attempt_id=attempt_id, batch_id=None, artifact_digest=attempt["digest"])
    except _PublicationUnknown:
        raise
    except Exception:
        try:
            removed = remove_confined_bytes_if_equal(project, root, target, data)
        except OutputConfinementError as error:
            raise ValueError("attempt rollback failed") from error
        if not removed:
            raise ValueError("attempt rollback failed")
        raise
    return attempt


def freeze_phase_two_inputs(run_root: Path, project_root: Path, module_root: Path, baseline: Mapping[str, Any],
                              inventory: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
    """Publish and read back the inputs that an attempt may bind, before creation.  ``inventory`` — the one the baseline was made of (scan
    has it): taken as it is, the digest and the binding of the baseline are still checked against it; without it the inventory is built here."""
    from tools.project_inventory import (
        InventoryError,
        baseline_external_input_paths,
        build_exclusion_receipt,
        build_inventory,
        freeze_execution_baseline,
        freeze_exclusion_receipt,
        freeze_inventory_receipt,
        validate_execution_baseline_binding,
    )

    project, root = _run_root(run_root)
    if Path(project_root).resolve() != project:
        raise ValueError("project identity mismatch")
    events = _events(project, root)
    if not any(event["event_type"] == "MODULE_SELECTED" for event in events):
        raise ValueError("module must be selected first")
    try:
        selected_module = Path(module_root).resolve(strict=True).relative_to(project).as_posix() or "."
    except (OSError, ValueError) as error:
        raise ValueError("module identity mismatch") from error
    if not _module_selection_is_bound(project, root, events, selected_module):
        raise ValueError("module selection binding is invalid")
    state = derive_state(root)
    if any(item["state"] != "TERMINAL" for item in state["attempts"]):
        raise ValueError("phase two inputs cannot change during an active attempt")
    try:
        # The run root is pipeline-owned generated state, never a project input.
        inventory = inventory if inventory is not None else build_inventory(
            project,
            module_root,
            skill_pack_root=_PACK_ROOT,
            generated_roots=(root.parent,),
            proved_dependency_files=baseline_external_input_paths(project, baseline),
        )
        if baseline.get("inventory_digest") != inventory["digest"]:
            raise ValueError("execution baseline does not bind the current inventory")
        validate_execution_baseline_binding(baseline, inventory, module_root, policy_profile=read_run(root)["manifest"]["policy_profile"])
        inventory_target = root / "inventories" / (inventory["digest"].removeprefix("sha256:") + ".json")
        exclusion = build_exclusion_receipt(inventory)
        exclusion_target = root / "exclusions" / (exclusion["digest"].removeprefix("sha256:") + ".json")
        baseline_target = root / "baselines" / (str(baseline["digest"]).removeprefix("sha256:") + ".json")
        # A receipt that lies there already is taken only with the bytes of the fresh one (an equal file is no news, any other is refused).
        frozen_inventory = freeze_inventory_receipt(project, root, inventory_target, inventory)
        frozen_exclusions = freeze_exclusion_receipt(project, root, exclusion_target, exclusion)
        frozen_baseline = freeze_execution_baseline(project, root, baseline_target, baseline)
    except InventoryError as error:
        raise ValueError("phase two input receipt is invalid") from error
    append_event(root, "EXECUTION_BASELINE_FROZEN", actor="controller", artifact_digest=frozen_baseline["digest"])
    return {"inventory": frozen_inventory, "exclusions": frozen_exclusions, "baseline": frozen_baseline}


def _frozen_inventory(project: Path, root: Path, inventory_digest: str) -> dict[str, Any]:
    """The inventory receipt that a baseline the journal froze names (``EXECUTION_BASELINE_FROZEN``, the latest first).  Checked once for a command: the receipt is
    content-addressed and its event stays in the journal, while each portion of the code asks for it (38 of them — a third of the command).  Read only: no reader changes it."""
    from tools.project_inventory import read_execution_baseline

    if not _DIGEST.fullmatch(inventory_digest):
        raise ValueError("invalid frozen inventory digest")
    kept = _CLOSURE_CACHE.get()
    key = ("frozen-inventory", str(project), str(root), inventory_digest)
    if kept is not None and key in kept:
        return kept[key]
    receipt = read_inventory_receipt(project, root, root / "inventories" / (inventory_digest.removeprefix("sha256:") + ".json"))
    if receipt.get("digest") != inventory_digest:
        raise ValueError("unbound frozen inventory")
    for event in reversed(_events(project, root)):
        if event["event_type"] != "EXECUTION_BASELINE_FROZEN":
            continue
        digest = str(event["artifact_digest"])
        baseline = read_execution_baseline(project, root, root / "baselines" / (digest.removeprefix("sha256:") + ".json"))
        if baseline.get("digest") == digest and baseline.get("inventory_digest") == inventory_digest:
            if kept is not None:
                kept[key] = receipt
            return receipt
    raise ValueError("unbound frozen inventory")


class BaselineUnbound(ValueError):
    """The baseline file under the attempt's name is not the baseline the attempt froze."""

    code = "BASELINE_UNBOUND"


def frozen_baseline(run_root: Path, attempt: Mapping[str, Any]) -> dict[str, Any]:
    """The execution baseline of *attempt* — the file named by ``attempt.baseline_digest``, whose own self-digest is that digest
    and which the journal froze (``EXECUTION_BASELINE_FROZEN`` on that digest).  Like ``_frozen_inventory``: a file that is only
    called by the right name, a consistent forged pair of baseline and inventory among them, is BASELINE_UNBOUND, not a baseline."""
    from tools.project_inventory import read_execution_baseline

    project, root = _run_root(run_root)
    digest = str(attempt.get("baseline_digest") or "")
    fix = "fix: начни новый прогон тем же scan с --new-run (baseline этого прогона не тот, что записан в попытке)"
    if not _DIGEST.fullmatch(digest):
        raise BaselineUnbound(f"BASELINE_UNBOUND: у попытки нет digest baseline; {fix}")
    try:
        baseline = read_execution_baseline(project, root, root / "baselines" / (digest.removeprefix("sha256:") + ".json"))
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise BaselineUnbound(f"BASELINE_UNBOUND: baseline {digest} не читается ({type(error).__name__}); {fix}") from error
    frozen = any(event["event_type"] == "EXECUTION_BASELINE_FROZEN" and event.get("artifact_digest") == digest for event in derive_state(root)["events"])
    if baseline.get("digest") != digest or not frozen:
        raise BaselineUnbound(f"BASELINE_UNBOUND: файл baseline {digest} {'не заморожен журналом' if not frozen else 'не совпадает с собственным digest'}; {fix}")
    return baseline


def frozen_skillsrc_matches(project: Path, run_root: Path, attempt: Mapping[str, Any]) -> bool | None:
    """Do the bytes of the project's ``.skillsrc`` equal what the attempt's baseline froze (``skillsrc_authority``)?  The one path
    for every reader of the file after the scan.  None when the journal-bound baseline or the file cannot say (no file, no baseline, unbound)."""
    try:
        frozen = frozen_baseline(run_root, attempt)["skillsrc_authority"]["skillsrc_digest"]
        return "sha256:" + hashlib.sha256((Path(project) / ".skillsrc").read_bytes()).hexdigest() == frozen
    except (OSError, KeyError, TypeError, ValueError):
        return None


def _check_phase1_artifact(project: Path, root: Path, attempt: Mapping[str, Any], kind: str, receipt: Mapping[str, Any], state: Mapping[str, Any], common: set[str], identity_matches: bool) -> None:
    if not common <= set(receipt) or not identity_matches:
        raise ValueError("invalid factual receipt")
    if set(receipt) != common | {"module_selection_digest", "baseline_digest"} or not isinstance(receipt.get("module_selection_digest"), str) or not isinstance(receipt.get("baseline_digest"), str) or receipt["module_selection_digest"] != module_selection_digest(project, attempt["module"]) or receipt["baseline_digest"] != attempt["baseline_digest"]:
        raise ValueError("invalid phase1 artifact")


def _closure_target(root: Path, attempt_id: str, kind: str, digest: str) -> Path:
    if kind not in _CLOSURE_KINDS or not re.fullmatch(r"[0-9a-f]{32}", attempt_id) or not _DIGEST.fullmatch(digest):
        raise ValueError("invalid closure artifact identity")
    return root / "closure" / attempt_id / f"{kind}.json"


def _publications(events: Sequence[Mapping[str, Any]], attempt_id: str, digest: Any, kind: str) -> list[Mapping[str, Any]]:
    """The events that bind the file ``digest`` of the attempt as an artifact of ``kind``: none, or the one."""
    return [event for event in events if event.get("event_type") == "ARTIFACT_PUBLISHED" and event.get("attempt_id") == attempt_id
            and event.get("artifact_digest") == digest and event.get("kind") == kind]


def _validate_execution_event_branch(
    events: Sequence[Mapping[str, Any]], attempt_id: str, verification: str, execution_receipt_digest: str | None,
) -> None:
    attempt_events = [event for event in events if event.get("attempt_id") == attempt_id]
    starts = [event for event in attempt_events if event.get("event_type") == "EXECUTION_STARTED"]
    unknowns = [event for event in attempt_events if event.get("event_type") == "EXECUTION_UNKNOWN"]
    if verification in {"NOT_APPLICABLE", "NOT_RUNNABLE"}:
        if starts or unknowns:
            raise ValueError("pre-execution branch cannot follow EXECUTION_STARTED")
        return
    if verification not in {"PASS", "FAIL", "UNKNOWN"} or len(starts) != 1:
        raise ValueError("execution branch requires one EXECUTION_STARTED")
    if verification != "UNKNOWN":
        if unknowns:
            raise ValueError("non-UNKNOWN branch has execution-unknown evidence")
        return
    if (
        not isinstance(execution_receipt_digest, str)
        or len(unknowns) != 1
        or unknowns[0].get("artifact_digest") != execution_receipt_digest
    ):
        raise ValueError("UNKNOWN branch lacks exact execution-unknown evidence")
    bound = _publications(events, attempt_id, execution_receipt_digest, "execution-receipt")
    if len(bound) != 1 or events.index(bound[0]) >= events.index(unknowns[0]):
        raise ValueError("execution-unknown event order is invalid")


def read_closure_artifact(
    run_root: Path,
    attempt_id: str,
    kind: str,
    digest: str,
) -> Mapping[str, Any]:
    project, root = _run_root(run_root)
    target = _closure_target(root, attempt_id, kind, digest)
    value = _read_artifact(project, root, target, kind.replace("_", " "))
    state = derive_state(root)
    if value.get("digest") != digest or not _publications(state["events"], attempt_id, digest, kind):
        raise ValueError("closure artifact binding is invalid")
    return value


def _validate_terminal_transition(
    project: Path,
    root: Path,
    attempt_id: str,
    closure_digest: str,
    events: Sequence[Mapping[str, Any]],
) -> None:
    """Require the published closure chain before terminal state: the terminal file with its one publication, its sections bound to each
    other and to the published pre-finalization trace."""
    closure = _read_artifact(project, root, root / "closure" / attempt_id / "terminal.json", "terminal result")  # the file of the result
    if closure.get("digest") != closure_digest or len(_publications(events, attempt_id, closure_digest, "terminal")) != 1:
        raise ValueError("terminal closure has not completed durable read-back")
    finalization, result, terminal_trace = (_check_sealed(closure.get(name) or {}, name) for name in ("finalization", "result", "trace"))
    pre_digest = terminal_trace.get("pre_finalization_trace_digest")
    pre_trace = read_closure_artifact(root, attempt_id, "pre_finalization_trace", str(pre_digest))
    if (
        finalization.get("pre_finalization_trace_digest") != pre_digest
        or terminal_trace.get("finalization_receipt_digest") != finalization["digest"]
        or terminal_trace.get("terminal_result_digest") != result["digest"]
        or result.get("finalization_valid") is not bool(finalization.get("valid"))
        or any(
            item.get(key) != result.get(key)
            for item in (terminal_trace, finalization, pre_trace)
            for key in ("run_id", "attempt_id", "policy_profile")
        )
    ):
        raise ValueError("terminal closure identities do not bind")
    execution = pre_trace.get("execution")
    execution_digest = execution.get("execution_receipt_digest") if isinstance(execution, Mapping) else None
    if not isinstance(execution, Mapping) or execution.get("verification") != result.get("verification"):
        raise ValueError("terminal execution branch does not bind")
    _validate_execution_event_branch(
        events, attempt_id, str(result.get("verification")),
        execution_digest if isinstance(execution_digest, str) else None,
    )


# public names of the same objects: what the modules above read
CLOSURE_KINDS = _CLOSURE_KINDS
MODEL_STAGE_INSTANCE = _MODEL_STAGE_INSTANCE
REWORK_REVIEW_STAGE = _REWORK_REVIEW_STAGE
REWORK_STAGE = _REWORK_STAGE
append_journal_event = _append_event
check_phase1_artifact = _check_phase1_artifact
closure_target = _closure_target
frozen_inventory = _frozen_inventory
model_lifecycle_projection_with_state = _model_lifecycle_projection_with_state
publications = _publications
validate_execution_event_branch = _validate_execution_event_branch
