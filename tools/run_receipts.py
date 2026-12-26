"""The receipts of an attempt: the one folder of them (``receipts/<attempt>.<kind>.json``) and the closed
list of their kinds, the publication and the reading of a factual receipt and the dispatcher of its kind, the files bound to the
journal, the lost receipts and the written files, the execution inputs; its readers see only what the journal publishes.  Right above the
journal of events (``run_journal``) and below every other module of the journal: it imports none of them (the dispatcher
asks the owners of the kinds above it through ``execution_gate`` when it runs).

Either delivery carries this module.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Mapping

from tools import execution_gate
from tools.clock import parse_z
from tools.confined_output import OutputConfinementError, create_confined_bytes_exclusive, is_reparse, read_confined_bytes, remove_confined_bytes_if_equal
from tools.digests import json_digest
from tools.run_store import (  # the run store, below
    CLOSURE_CACHE as _CLOSURE_CACHE,
    DIGEST as _DIGEST,
    read_mode,
    canonical_bytes as _canonical_bytes,
    check_sealed_value as _check_sealed,
    parse_json_bytes as _parse_json_bytes,
    publish_artifact_value as _publish,
    read_artifact as _read_artifact,
    run_root_of as _run_root,
    safe_label as _safe_label,
    sealed as _sealed,
    terminal_result,
)
from tools.run_journal import MARK_KINDS, append_event, check_phase1_artifact as _check_phase1_artifact, derive_state


_DEDICATED_RECEIPT_TOKEN = object()


# These validations look at the project tree (module directory, runtime paths), not only at the run directory —
# directly (phase1-artifact, execution-receipt) or through a nested read of execution-receipt (resume-validation).  Nothing else
# reads one of these three, so the set is closed.
_UNCACHED_RECEIPT_KINDS = frozenset({"phase1-artifact", "execution-receipt", "resume-validation"})


# every kind of factual receipt, one file a kind and an attempt: ``receipts/<attempt>.<kind>.json``; a family adds a batch to its
# prefix.  contract_check reads these three literals.
RECEIPT_KINDS = (
    "phase1-artifact", "structured-result", "reviewer-session-boundary", "effective-canonical", "automation-review-boundary-r1",
    "automation-review-boundary-r2", "execution-inputs", "materialization-ownership", "generated-delta", "materialization-command",
    "execution-receipt", "resume-validation", "disposition-plan", "disposition-receipt", "batch-plan",
    "generator-header", "reference-cases", "style-samples", "review-canaries", "rework-round", "imported-cases", "requirement-blocks",
    "carried-cases", "repair-input",
)
_PRIOR_KIND = "prior-capabilities-"  # + batch_id — the fifth tc-generator input from batch 2
_SKELETON_KIND = "imported-cases-"  # + batch_id — the skeleton of the batch, its last tc-generator input
_COMMAND_KIND = "materialization-command-"  # + number, from 2 — a command printed after the first one, ``materialization-command``
_FAMILY_TAILS = {_PRIOR_KIND: r"BATCH-[a-z0-9-]+", _SKELETON_KIND: r"BATCH-[a-z0-9-]+", _COMMAND_KIND: r"[2-9]|[1-9][0-9]{1,5}"}


def _receipt_target(root: Path, attempt_id: str, kind: str) -> Path:
    family = next((prefix for prefix in _FAMILY_TAILS if kind.startswith(prefix)), None)
    known = re.fullmatch(_FAMILY_TAILS[family], kind[len(family):]) if family else kind in RECEIPT_KINDS
    if not known or not re.fullmatch(r"[0-9a-f]{32}", attempt_id):
        raise ValueError("invalid factual receipt")
    return root / "receipts" / f"{attempt_id}.{kind}.json"


def last_command_kind(state: Mapping[str, Any], attempt_id: str) -> str:
    """The kind of the command printed last for the attempt, by the journal: a report is held against this one alone."""
    first = _COMMAND_KIND.rstrip("-")
    return next((event["kind"] for event in reversed(state["events"]) if event["event_type"] == "ARTIFACT_PUBLISHED" and event.get("attempt_id") == attempt_id
                 and (event["kind"] == first or event["kind"].startswith(_COMMAND_KIND))), first)


def next_command_kind(root: Path, state: Mapping[str, Any], attempt_id: str) -> str:
    """The kind of the next command: the number after the last one; a file a cut command left without its event keeps its number and is passed by."""
    number = int(last_command_kind(state, attempt_id).removeprefix(_COMMAND_KIND.rstrip("-")).lstrip("-") or 1) + 1
    while os.path.lexists(_receipt_target(root, attempt_id, f"{_COMMAND_KIND}{number}")):
        number += 1
    return f"{_COMMAND_KIND}{number}"


def _phase5_generated_delta(
    project: Path,
    root: Path,
    state: Mapping[str, Any],
    attempt: Mapping[str, Any],
) -> Mapping[str, Any]:
    record = _read_attempt_receipt_with_state(
        project, root, state, str(attempt["attempt_id"]),
        "generated-delta", "ARTIFACT_PUBLISHED",
    )["record"]
    delta = record.get("delta")
    if not isinstance(delta, Mapping):
        raise ValueError("invalid generated delta receipt")
    return delta


# The checks of the kinds of factual receipts, one a kind or a family of kinds: the fields every kind has are checked by
# ``_validate_factual_receipt`` before (``common``, ``identity_matches``); the table of kinds is ``_RECEIPT_CHECKS``.
def _check_structured_result(project: Path, root: Path, attempt: Mapping[str, Any], kind: str, receipt: Mapping[str, Any], state: Mapping[str, Any], common: set[str], identity_matches: bool) -> None:
    expected = terminal_result({
        "run_id": attempt["run_id"], "attempt_id": attempt["attempt_id"],
        "attempt_state": "WAITING_FOR_MODEL", "completion": None, "verification": None, "coverage": None,
    }, attempt["policy_profile"])
    if dict(receipt) != dict(expected):
        raise ValueError("invalid structured result")


def _check_reviewer_session_boundary(project: Path, root: Path, attempt: Mapping[str, Any], kind: str, receipt: Mapping[str, Any], state: Mapping[str, Any], common: set[str], identity_matches: bool) -> None:
    expected_keys = common | {
        "session_id", "canonical_branch_digest", "package_digest", "generator_role", "reviewer_role",
        "generator_invocation_id", "reviewer_invocation_id", "host_isolation", "context_budget_bytes",
    }
    isolation = receipt.get("host_isolation")
    isolation_body = {key: value for key, value in isolation.items() if key != "evidence_digest"} if isinstance(isolation, Mapping) else {}
    isolation_digest = json_digest(isolation_body)
    if (
        set(receipt) != expected_keys
        or not identity_matches
        or not _safe_label(receipt.get("session_id"))
        or not _DIGEST.fullmatch(str(receipt.get("canonical_branch_digest", "")))
        or not _DIGEST.fullmatch(str(receipt.get("package_digest", "")))
        or type(receipt.get("context_budget_bytes")) is not int
        or receipt.get("context_budget_bytes") < 1
        or receipt.get("generator_role") != "generator"
        or receipt.get("reviewer_role") != "canonical-reviewer"
        or not _safe_label(receipt.get("generator_invocation_id"))
        or not _safe_label(receipt.get("reviewer_invocation_id"))
        or not isinstance(isolation, Mapping)
        or set(isolation) != {"fresh_context", "distinct_invocations", "role_policy", "evidence_digest"}
        or not isinstance(isolation.get("fresh_context"), bool)
        or not isinstance(isolation.get("distinct_invocations"), bool)
        or isolation.get("distinct_invocations") != (receipt.get("generator_invocation_id") != receipt.get("reviewer_invocation_id"))
        or isolation.get("role_policy") != "canonical-reviewer-v1"
        or not _DIGEST.fullmatch(str(isolation.get("evidence_digest", "")))
        or isolation.get("evidence_digest") != isolation_digest
    ):
        raise ValueError("invalid reviewer session boundary")


def _check_of(kind: str) -> Callable[..., None] | None:
    """The check of a kind: ``_RECEIPT_CHECKS``, then the ``RECEIPT_CHECKS`` of the owners above the journal (``execution_gate.RECEIPT_OWNERS``,
    loaded here, at the check itself: an owner nobody loaded would make a good receipt a bad one), then the families of cases by prefix, then
    a kind of mode B by its module through the gate; ``None``: a kind of none."""
    if kind.startswith(_COMMAND_KIND):
        kind = _COMMAND_KIND.rstrip("-")
    owners = execution_gate.receipt_owners()
    for table in (_RECEIPT_CHECKS, *(owner.RECEIPT_CHECKS for owner in owners)):
        if kind in table:
            return table[kind]
    for owner in owners:
        for prefix, check in getattr(owner, "RECEIPT_FAMILIES", ()):
            if kind.startswith(prefix):
                return check
    if kind in _MODE_B_KINDS:  # MODE_B_NOT_IN_PACKAGE in a delivery of cases
        return execution_gate.from_mode_b("execution_journal", "RECEIPT_CHECKS")[0][kind]
    return None


def _validate_factual_receipt(
    project: Path,
    root: Path,
    attempt: Mapping[str, Any],
    kind: str,
    receipt: Mapping[str, Any],
    state: Mapping[str, Any],
) -> None:
    """One factual receipt: the fields every kind has here, the rest by the check of its kind (``_check_of``); a kind of none is refused."""
    common = {"schema_version", "kind", "run_id", "attempt_id", "policy_profile", "digest"}
    identity_matches = (
        receipt.get("kind") == kind
        and receipt.get("run_id") == attempt["run_id"]
        and receipt.get("attempt_id") == attempt["attempt_id"]
        and receipt.get("policy_profile") == attempt["policy_profile"]
    )
    check = _check_of(kind)
    if check is None:
        raise ValueError("invalid factual receipt")
    check(project, root, attempt, kind, receipt, state, common, identity_matches)


def publish_attempt_receipt(
    run_root: Path,
    attempt_id: str,
    kind: str,
    facts: Mapping[str, Any],
    *,
    _controller_token: object | None = None,
) -> Mapping[str, Any]:
    """Create/read back one immutable factual receipt bound to an existing attempt."""
    if kind in {"execution-inputs", "resume-validation"} and _controller_token is not _DEDICATED_RECEIPT_TOKEN:
        raise ValueError(f"{kind} requires its dedicated publisher")
    project, root = _run_root(run_root)
    state = derive_state(root)
    attempt = next((item for item in state["attempts"] if item["attempt_id"] == attempt_id), None)
    if attempt is None or attempt["state"] == "TERMINAL" or set(facts) & {"schema_version", "kind", "run_id", "attempt_id", "policy_profile", "digest"}:
        raise ValueError("invalid factual receipt")
    target = _receipt_target(root, attempt_id, kind)
    if kind == "structured-result":
        value = terminal_result({"run_id": attempt["run_id"], "attempt_id": attempt_id, **dict(facts)}, attempt["policy_profile"])
        _validate_factual_receipt(project, root, attempt, kind, value, state)
        receipt, created, installed_identity = _publish(project, root, target, {key: value for key, value in value.items() if key != "digest"}, "terminal result", return_created=True)
    else:
        if kind == "execution-receipt":  # MODE_B_NOT_IN_PACKAGE in a delivery of cases
            facts = execution_gate.from_mode_b("execution_journal", "execution_receipt_facts")[0](project, root, state, attempt, facts)
        value = {
            "schema_version": "1.0.0", "kind": kind, "run_id": attempt["run_id"],
            "attempt_id": attempt_id, "policy_profile": attempt["policy_profile"], **dict(facts),
        }
        _validate_factual_receipt(project, root, attempt, kind, _sealed(value), state)
        receipt, created, installed_identity = _publish(project, root, target, value, kind, return_created=True)
    data = _canonical_bytes(receipt)
    return {"path": str(target.relative_to(root)).replace("\\", "/"), "bytes": data, "digest": receipt["digest"], "record": receipt, "created": created, "installed_identity": installed_identity}


def _read_attempt_receipt_with_state(
    project: Path,
    root: Path,
    state: Mapping[str, Any],
    attempt_id: str,
    kind: str,
    event_type: str,
) -> Mapping[str, Any]:
    attempt = next((item for item in state["attempts"] if item["attempt_id"] == attempt_id), None)
    if attempt is None:
        raise ValueError("unknown factual receipt attempt")
    target = _receipt_target(root, attempt_id, kind)
    receipt = _read_artifact(project, root, target, kind)
    cache = _CLOSURE_CACHE.get()
    key = None
    if cache is not None and kind not in _UNCACHED_RECEIPT_KINDS and state["events"]:
        key = ("receipt", str(target), kind, attempt_id, hashlib.sha256(_canonical_bytes(receipt)).hexdigest(), state["events"][-1]["digest"], read_mode(root))
    if key is None or key not in cache:
        _validate_factual_receipt(project, root, attempt, kind, receipt, state)
        if key is not None:
            cache[key] = True
    event = next((item for item in state["events"] if item["event_type"] == event_type and item.get("attempt_id") == attempt_id
                  and item.get("artifact_digest") == receipt["digest"] and item.get("kind") in (None, kind)), None)  # a publication names its kind
    if event is None:
        raise ValueError("unbound factual receipt")
    data = _canonical_bytes(receipt)
    if read_confined_bytes(project, root, target) != data:
        raise ValueError("factual receipt read-back mismatch")
    return {"path": str(target.relative_to(root)).replace("\\", "/"), "bytes": data, "digest": receipt["digest"], "record": receipt}


def read_attempt_receipt(
    run_root: Path,
    attempt_id: str,
    kind: str,
    event_type: str,
) -> Mapping[str, Any]:
    """Read a factual receipt only when the exact active attempt event binds its digest."""
    project, root = _run_root(run_root)
    return _read_attempt_receipt_with_state(
        project, root, derive_state(root), attempt_id, kind, event_type,
    )


def _binds_a_receipt(event: Mapping[str, Any]) -> bool:
    return event.get("event_type") == "ARTIFACT_PUBLISHED" and event.get("kind") not in MARK_KINDS


def lost_attempt_receipts(root: Path, state: Mapping[str, Any], attempt_id: str) -> list[str]:
    """The digests the journal bound as receipts of the attempt (``ARTIFACT_PUBLISHED`` of no mark kind) that no receipt file of the
    run carries any more — deleted or replaced.  Reads files, writes nothing."""
    wanted = [str(event["artifact_digest"]) for event in state["events"]
              if _binds_a_receipt(event) and event.get("attempt_id") == attempt_id and isinstance(event.get("artifact_digest"), str)]
    if not wanted:
        return []
    present: set[str] = set()
    project, run = _run_root(root)
    for pattern in (f"receipts/{attempt_id}.*.json", f"closure/{attempt_id}/*.json"):  # the files of the closure are bound as receipts too
        for path in run.glob(pattern):  # the paths of the run as the core pins it (root may be written relative or in another case)
            try:
                value = _check_sealed(json.loads(read_confined_bytes(project, run, path)), "receipt")  # through the core: a link in the place of a file is no receipt; the digest field must be the digest of the body
            except (OSError, ValueError, TypeError):
                continue
            present.add(value["digest"])
    return sorted(dict.fromkeys(digest for digest in wanted if digest not in present))


def written_files(run_root: Path) -> dict[str, set[str]]:
    """``{project path: {digests}}`` of the files the package wrote in this run: ``content_digest`` of the ownership receipt, ``quarantined_digest``
    of a quarantined row of the final dispositions.  A light read for the model input and the map, not a proof: each receipt is read through
    ``read_confined_bytes``, sealed, and counted only when the journal of the attempt bound its digest — a run another version made
    too (``_read_back_of_another_format``).  Anything unclear raises
    ``ValueError`` — the caller then treats no file of the run as written by the package.  Needs no module of mode B; only reads, and holds
    the lock of the run for this read only (``run_lock.for_one_read``: a short command of another process is waited for)."""
    from tools import run_lock

    resolved = Path(run_root).resolve(strict=True)
    with run_lock.for_one_read(resolved.parent.parent, resolved):
        return _written_files(run_root)


# the two receipts the ownership of files reads -> their folders in a run of v0.8
_V08_FOLDERS = {"materialization-ownership": "materialization-ownership", "disposition-receipt": "disposition-receipts"}


def _v08_target(root: Path, attempt_id: str, kind: str) -> Path:
    _receipt_target(root, attempt_id, kind)  # the same refusal of an attempt id the journal of that run may carry
    return root / _V08_FOLDERS[kind] / f"{attempt_id}.json"


def _read_back(project: Path, root: Path) -> tuple[dict[str, set[str]], Callable[[Path, str, str], Path]]:
    """``{attempt id: digests its journal bound as receipts}``, in the order the attempts were made, and where a run keeps a receipt:
    of a run of this format by its checked state, of another one by ``_read_back_of_another_format``."""
    from tools import run_lock

    try:
        state = derive_state(root)
    except run_lock.JournalRefusal as refusal:
        if refusal.code != "RUN_FORMAT_OLD":
            raise
        return _read_back_of_another_format(project, root), _v08_target
    return {str(attempt["attempt_id"]): {event["artifact_digest"] for event in state["events"]
                                         if _binds_a_receipt(event) and event.get("attempt_id") == attempt["attempt_id"]}
            for attempt in state["attempts"]}, _receipt_target


def _read_back_of_another_format(project: Path, root: Path) -> dict[str, set[str]]:
    """What the ownership of files needs of the journal of a run another version made — of the layout of v0.8 (no ``run_format``); the next
    raise of the format adds the layout it leaves — by no schema of this one: every line canonical and
    sealed, its copy in ``events/``, ``seq`` and chain unbroken, of this run and begun by this manifest; a receipt counts only after its
    attempt was made and before it was closed.  A journal a writer left unfinished, or any other break, raises ``ValueError``."""
    def sealed(path: Path, label: str) -> tuple[bytes, dict[str, Any]]:
        data = read_confined_bytes(project, root, path) or b""
        return data, _check_sealed(_parse_json_bytes(data, label), label)

    manifest = sealed(root / "run-manifest.json", "run manifest")[1]
    lines = (read_confined_bytes(project, root, root / "events.jsonl") or b"").splitlines(keepends=True)
    if (manifest.get("run_id"), manifest.get("project")) != (root.name, str(project)):
        raise ValueError("invalid run boundary")
    events, pending = root / "events", root / "pending-events"
    if not lines or is_reparse(events) or is_reparse(pending):  # a linked folder is not listed through
        raise ValueError("invalid event journal")
    if any(pending.glob("*.json")) or len(list(events.glob("*.json"))) != len(lines):
        raise ValueError("invalid event journal")
    bound: dict[str, set[str]] = {}
    closed: set[str] = set()
    previous = None
    for seq, line in enumerate(lines, 1):
        copy, event = sealed(root / "events" / f"{seq:010d}.json", "event")
        if copy != line or (event.get("seq"), event.get("run_id"), event.get("prev_digest")) != (seq, root.name, previous):
            raise ValueError("invalid event journal")
        kind, attempt, previous = event.get("event_type"), str(event.get("attempt_id")), event["digest"]
        if seq == 1 and (kind, event.get("artifact_digest")) != ("RUN_CREATED", manifest["digest"]):
            raise ValueError("invalid event journal")
        if kind == "ATTEMPT_CREATED":
            bound.setdefault(attempt, set())
        elif kind == "ATTEMPT_TERMINAL":
            closed.add(attempt)
        elif kind == "ARTIFACT_READ_BACK" and event.get("batch_id") is None and attempt in bound and attempt not in closed:  # a receipt of v0.8
            bound[attempt].add(str(event.get("artifact_digest")))
    return bound


def may_have_written(run_root: Path) -> bool:
    """Whether a run of ``.pilot-runs`` may hold files the package wrote, by names alone (``written_files`` then reads it strictly):
    the folder of the ownership receipt in a run of v0.8; here that receipt, or the delta of a materialize that was begun.  A folder of
    either that is a link is not looked into: the run goes to the strict read, which refuses a link."""
    old, here = run_root / "materialization-ownership", run_root / "receipts"
    return is_reparse(old) or is_reparse(here) or old.is_dir() or any(
        path for kind in ("materialization-ownership", "generated-delta") for path in here.glob(f"*.{kind}.json"))


def _written_files(run_root: Path) -> dict[str, set[str]]:
    project, root = _run_root(run_root)
    found: dict[str, set[str]] = {}
    bound_by_attempt, slot = _read_back(project, root)
    for attempt_id, bound in bound_by_attempt.items():
        payloads = {}
        for kind in ("materialization-ownership", "disposition-receipt"):
            target = slot(root, attempt_id, kind)
            if target.exists():
                receipt = _read_artifact(project, root, target, kind)
                if receipt["digest"] not in bound:
                    raise ValueError(f"unbound {kind}")
                payloads[kind] = receipt["payload"]
        if "materialization-ownership" not in payloads:
            continue
        owned, test_root = payloads["materialization-ownership"], payloads["materialization-ownership"]["test_root"].rstrip("/") + "/"
        prefix = "" if owned["module"] == "." else owned["module"].rstrip("/") + "/"
        for row in owned["files"]:
            path = row["path"].replace("\\", "/")
            if not path.startswith(test_root) or PurePosixPath(path).is_absolute() or ".." in PurePosixPath(path).parts:
                raise ValueError("written path outside the test root")
            found.setdefault(prefix + path, set()).add(row["content_digest"])
        final = payloads.get("disposition-receipt") or {}
        for row in final.get("files", []) if final.get("stage") == "dispositions" else []:
            key = prefix + row["path"].replace("\\", "/")
            if row["disposition"] == "QUARANTINED" and key in found:
                found[key].add(row["quarantined_digest"])
    return found


class ReceiptFileUnbound(ValueError):
    """The file of a receipt lies without its publication and its bytes are not the ones being published (one code for every family)."""

    code = "RECEIPT_FILE_UNBOUND"


_UNBOUND_FIX = ("fix: повтори команду с теми же входами, что дали файл (она допишет события журнала), иные входы — новый прогон "
                "(scan --new-run)")


def raise_unbound(root: Path, target: Path, error: ValueError) -> None:
    """For a file lying without its publication: ReceiptFileUnbound where ``error`` says its bytes are not the ones being published."""
    if "read-back mismatch" in str(error) or str(error).startswith("unsafe "):
        raise ReceiptFileUnbound(f"RECEIPT_FILE_UNBOUND: файл {target.relative_to(root).as_posix()} лежит без событий журнала, "
                                 f"а его байты не те, что публикуются сейчас ({error}); ничего не записано; {_UNBOUND_FIX}") from error


def _bind_events(root: Path, attempt_id: str, digest: str, *, kind: str) -> None:
    """The one place a published file is bound, once its bytes are read back: ARTIFACT_PUBLISHED with its ``kind``.  The same
    publication again writes nothing; a second one of a kind is refused by the journal (the revisions of the ledger aside)."""
    append_event(root, "ARTIFACT_PUBLISHED", actor="controller", attempt_id=attempt_id, artifact_digest=digest, kind=kind)


def _file_is_bound(root: Path, attempt_id: str, target: Path) -> bool:
    """Whether the journal has a publication for the digest the file at ``target`` names (its own ``digest`` field) — a bound file is
    a fact of the run; a file without it is what a cut command left."""
    try:
        digest = json.loads(target.read_bytes().decode("utf-8")).get("digest")
    except (OSError, ValueError, AttributeError):
        return False
    return any(event["event_type"] == "ARTIFACT_PUBLISHED" and event.get("attempt_id") == attempt_id and event.get("artifact_digest") == digest
               for event in derive_state(root)["events"])


def publish_bound(run_root: Path, attempt_id: str, kind: str, facts: Mapping[str, Any]) -> Mapping[str, Any]:
    """Publish one fixed receipt of the attempt and bind it to the journal — the single way, for every family, that a command may
    leave half done and run again.

    Contract: the bytes are the ones this call computes from ``facts`` (validated as ``publish_attempt_receipt`` does); the file at the
    receipt's slot is only compared with them, never read as their source.
      * no file                → written and read back, then ARTIFACT_PUBLISHED;
      * the file, the same bytes → the event is written if the journal lacks it;
      * the file, other bytes   → ReceiptFileUnbound (RECEIPT_FILE_UNBOUND with its fix), nothing is written.
    Returns the read-back receipt (``record``, ``digest``, ``path``, ``bytes``) with ``created`` and ``installed_identity``."""
    try:
        published = publish_attempt_receipt(
            run_root, attempt_id, kind, facts,
            _controller_token=(_DEDICATED_RECEIPT_TOKEN if kind in {"execution-inputs", "resume-validation"} else None),
        )
    except ValueError as error:
        _project, root = _run_root(run_root)
        target = _receipt_target(root, attempt_id, kind)
        if target.exists() and not _file_is_bound(root, attempt_id, target):  # a bound file of another value is a conflict, not a cut
            raise_unbound(root, target, error)
        raise
    _project, root = _run_root(run_root)
    _bind_events(root, attempt_id, published["digest"], kind=kind)
    readback = read_attempt_receipt(root, attempt_id, kind, "ARTIFACT_PUBLISHED")
    return {**readback, "created": published["created"], "installed_identity": published["installed_identity"]}


def bind_bytes(run_root: Path, attempt_id: str, target: Path, data: bytes, *, digest: str, kind: str, label: str) -> Mapping[str, Any]:
    """The same contract for a content-addressed file that is no fixed receipt (a ledger revision, a run artifact of the attempt).

    ``data`` is what the caller computed; ``digest`` the identity its publication carries (the record's own digest).  The file at ``target`` is compared with ``data`` and is never the
    source of the bytes (what is found on a disk is not a fact of the run).  No file → written; the same bytes → only a missing event
    is written; other bytes → ReceiptFileUnbound.  Returns ``{created, installed_identity, path, digest}``."""
    project, root = _run_root(run_root)
    if not isinstance(data, (bytes, bytearray)) or not _DIGEST.fullmatch(str(digest)):
        raise ValueError(f"invalid {label}: bytes and a sha256 digest are required")
    data = bytes(data)
    try:
        created, identity = create_confined_bytes_exclusive(project, root, target, data, return_identity=True)
        raw = read_confined_bytes(project, root, target)
    except OutputConfinementError as error:
        if target.exists():
            raise ReceiptFileUnbound(f"RECEIPT_FILE_UNBOUND: файл {target.relative_to(root).as_posix()} ({label}) лежит не с теми байтами, что публикуются "
                                     f"сейчас; ничего не записано; {_UNBOUND_FIX}") from error
        raise ValueError(f"unsafe {label} path") from error
    if raw != data:
        if created:
            try:
                remove_confined_bytes_if_equal(project, root, target, raw or b"", expected_identity=identity)
            except OutputConfinementError:
                pass
        raise ValueError(f"{label} read-back mismatch")
    _bind_events(root, attempt_id, digest, kind=kind)
    return {"created": created, "installed_identity": identity, "path": str(target.relative_to(root)).replace("\\", "/"), "digest": digest}


def _execution_inputs_frontier_closed(run_root: Path, attempt_id: str) -> bool:
    """Return whether any effect which requires read-back inputs already exists."""
    project, root = _run_root(run_root)
    state = derive_state(root)
    if any(
        event.get("attempt_id") == attempt_id
        and event.get("event_type") == "EXECUTION_STARTED"
        for event in state["events"]
    ):
        return True
    for kind in ("materialization-ownership", "generated-delta"):
        try:
            raw = read_confined_bytes(project, root, _receipt_target(root, attempt_id, kind))
        except OutputConfinementError as error:
            raise ValueError("unsafe execution-inputs frontier path") from error
        if raw is not None:
            return True
    return False


def receipt_installed(run_root: Path, attempt_id: str, kind: str, unsafe: str) -> bool:
    """Whether the file of a receipt lies there, bound or not; a path that leaves the run raises ``ValueError(unsafe)``."""
    project, root = _run_root(run_root)
    try:
        return read_confined_bytes(project, root, _receipt_target(root, attempt_id, kind)) is not None
    except OutputConfinementError as error:
        raise ValueError(unsafe) from error


def publication_in(state: Mapping[str, Any], attempt_id: str, kind: str) -> Mapping[str, Any] | None:
    """The first publication of ``kind`` for the attempt among the events of ``state``, or None."""
    return next((event for event in state["events"]
                 if event["event_type"] == "ARTIFACT_PUBLISHED" and event.get("attempt_id") == attempt_id and event.get("kind") == kind), None)


def _publication(run_root: Path, attempt_id: str, kind: str) -> Mapping[str, Any] | None:
    _project, root = _run_root(run_root)
    return publication_in(derive_state(root), attempt_id, kind)


def is_published(run_root: Path, attempt_id: str, kind: str) -> bool:
    """Whether the journal publishes a file of ``kind`` for the attempt.  A file without that publication is no fact of the run: no reader
    takes it, and only the command that computes the same bytes again completes it (``publish_bound``)."""
    return _publication(run_root, attempt_id, kind) is not None


def published_ns(run_root: Path, attempt_id: str, kind: str) -> int:
    """The moment of the publication of ``kind``, in nanoseconds since the epoch: a fact a repeat of a cut command reads again, as no clock is."""
    since = parse_z(str(_publication(run_root, attempt_id, kind)["observed_at"])) - datetime(1970, 1, 1, tzinfo=timezone.utc)
    return since // timedelta(microseconds=1) * 1000


def read_execution_inputs(
    run_root: Path,
    attempt_id: str,
) -> Mapping[str, Any]:
    """Read the durable reviewed carriers the journal publishes."""
    return read_attempt_receipt(run_root, attempt_id, "execution-inputs", "ARTIFACT_PUBLISHED")["record"]


def read_resume_validation_if_present(
    run_root: Path,
    attempt_id: str,
) -> Mapping[str, Any] | None:
    """The post-receipt validation the journal publishes for the attempt, or None."""
    receipt_installed(run_root, attempt_id, "resume-validation", "unsafe resume validation path")  # a path out of the run is refused first
    if not is_published(run_root, attempt_id, "resume-validation"):
        return None
    return read_attempt_receipt(run_root, attempt_id, "resume-validation", "ARTIFACT_PUBLISHED")["record"]  # published, then gone or changed: refused


# a kind -> its check (``_check_of``); the kinds of the modules above the journal are in their ``RECEIPT_CHECKS``
# (``effective_canonical``, ``run_closure``, ``model_inputs``, ``carry``; the families of cases: ``model_inputs.RECEIPT_FAMILIES``)
_RECEIPT_CHECKS = {
    "phase1-artifact": _check_phase1_artifact, "structured-result": _check_structured_result,
    "reviewer-session-boundary": _check_reviewer_session_boundary,
}
# the kinds of mode B: their checks are in its module (``execution_journal``), which a delivery of cases does not carry
_MODE_B_KINDS = frozenset({
    "automation-review-boundary-r1", "automation-review-boundary-r2", "execution-inputs", "generated-delta", "execution-receipt",
    "materialization-command", "resume-validation", "materialization-ownership", "disposition-plan",
    "disposition-receipt", "repair-input",
})


def publish_review_canaries(run_root: Path, attempt_id: str, facts: Mapping[str, Any]) -> Mapping[str, Any]:
    """Bind the digests of the canary map and of the reviewer's view to the attempt: the receipt and its publication — whether
    canaries were seeded is read from this event, not from a file.  The same facts again change nothing."""
    return publish_bound(run_root, attempt_id, "review-canaries", dict(facts))


# public names of the same objects: what the modules above read
PRIOR_KIND = _PRIOR_KIND
SKELETON_KIND = _SKELETON_KIND
bind_events = _bind_events
execution_inputs_frontier_closed = _execution_inputs_frontier_closed
phase5_generated_delta = _phase5_generated_delta
read_attempt_receipt_with_state = _read_attempt_receipt_with_state
receipt_target = _receipt_target
