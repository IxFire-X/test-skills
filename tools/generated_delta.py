"""Confined generated-test delta transaction; this module never executes tests."""

from __future__ import annotations

import contextlib
import json
import re
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from tools.confined_output import (
    OutputConfinementError,
    atomic_write_confined_bytes_at_root,
    create_confined_bytes_exclusive,
    read_confined_bytes,
    remove_confined_bytes_if_equal,
)
from tools.automation_validation import (
    automation_sha256,
    autotest_review_sha256,
    validate_accepted_autotest_review,
    validate_automation_revision_chain,
)
from tools.canonical_document import validate_canonical_document
from tools.digests import digest_bytes, json_bytes as _bytes
from tools.names import PROFILE_LOCAL_PILOT
from tools.run_journal import closure_cached as _closure_cached
from tools.run_receipts import ReceiptFileUnbound
from tools.quarantine import method_name as _method_name
from tools.run_store import moved_recorded, project_of
from tools.schema_validation import ReceiptSchemaError


class GeneratedDeltaError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


@contextlib.contextmanager
def _or_conflict(message: str, *also: type[Exception]) -> Iterator[None]:
    """A publication that failed is MATERIALIZATION_CONFLICT with ``message``; the refusal of a file of other bytes keeps its own code."""
    try:
        yield
    except ReceiptFileUnbound:
        raise
    except ReceiptSchemaError as error:  # the record the code wrote is wrong: its own name, not an uncertain publication
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", str(error)) from error
    except (ValueError, OSError, *also) as error:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", message) from error


_SHA256 = re.compile(r"^sha256:[0-9a-f]{64}$")


def _digest(value: Any) -> str:
    return digest_bytes(value if isinstance(value, bytes) else _bytes(value))


def _seal(value: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(value)
    result.pop("digest", None)
    result["digest"] = _digest(result)
    return result


def _module_name(project: Path, module: Path) -> str:
    try:
        relative = module.resolve().relative_to(project.resolve())
    except ValueError as error:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "module is outside the selected project") from error
    return relative.as_posix() or "."


def _target(module: Path, test_root: str, path: str) -> Path:
    normalized = path.replace("\\", "/")
    raw = Path(normalized)
    prefix = test_root.rstrip("/") + "/"
    if raw.is_absolute() or ".." in raw.parts or not normalized.startswith(prefix):
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "generated path escapes selected native test root")
    return module / raw


def _checked_target(project: Path, module: Path, root: Path, test_root: str, path: str, owned: bool) -> tuple[Path, bytes | None]:
    """The target of a generated path and the bytes that lie there, or the refusal ``materialize`` gives the path: outside the test root, or a file no run of the pipeline owns."""
    target = _target(module, test_root, path)
    existing = read_confined_bytes(project, root, target)
    if existing is not None and not owned:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "existing file is not pipeline-owned")
    return target, existing


def _components_collide(left: tuple[str, ...], right: tuple[str, ...]) -> bool:
    """One path is the head of the other, the case of the letters not told apart: a file where the folder of another stands (the same path twice is its own refusal)."""
    return left[:len(right)] == right or right[:len(left)] == left


def component_collisions(paths: Sequence[str]) -> list[tuple[int, int]]:
    """The pairs (index of the path that stands where a folder is needed, index of the path whose folder it is) of the paths of a generated file set: what ``_plan_files`` refuses at
    ``materialize``, told from the paths alone (a pure function: the table of acceptance asks it at ``submit``)."""
    heads = [tuple(part.casefold() for part in str(path).replace("\\", "/").split("/")) for path in paths]
    return [(i, j) if len(heads[i]) < len(heads[j]) else (j, i) for j in range(len(heads)) for i in range(j)
            if len(heads[i]) != len(heads[j]) and _components_collide(heads[i], heads[j])]


def spelling_clashes(paths: Sequence[str]) -> list[tuple[int, int]]:
    """The pairs (the first path that writes a folder, a later path that writes the same folder otherwise): ``tests/Api/a.py`` and ``tests/api/b.py``.  A case-blind file system holds one folder, the second
    spelling is a change of the project the baseline did not hold; one pair for each later path.  A pure function over the paths (the table of acceptance asks it at ``submit``, ``materialize`` here)."""
    parts = [str(path).replace("\\", "/").split("/") for path in paths]
    folded = [[part.casefold() for part in row] for row in parts]
    clashes = []
    for later, row in enumerate(parts):
        for earlier in range(later):
            depth = min(len(row), len(parts[earlier])) - 1  # the folders: the name of a file is the check of the same path twice
            if any(row[:k] != parts[earlier][:k] and folded[later][:k] == folded[earlier][:k] for k in range(1, depth + 1)):
                clashes.append((earlier, later))
                break
    return clashes


def _written_otherwise(frozen: Mapping[str, Any], generated: Sequence[Any]) -> list[tuple[int, str]]:
    """The generated paths that run into what the project holds under its test root, from the frozen inventory: ``folder_case:<how the project writes the folder>`` (one folder, written otherwise) and
    ``under_file:<the file>`` (a path under a file: a file is no folder).  The case of the letters is not told apart, as a case-blind file system does not."""
    files, folders = {}, {}
    for path in occupied_paths(frozen):
        files[path.casefold()] = path
        parts = path.split("/")
        for depth in range(1, len(parts)):
            folders.setdefault("/".join(parts[:depth]).casefold(), "/".join(parts[:depth]))
    found = []
    for index, row in enumerate(generated):
        parts = row["path"].replace("\\", "/").split("/") if isinstance(row, Mapping) and isinstance(row.get("path"), str) else []
        for depth in range(1, len(parts)):
            head = "/".join(parts[:depth])
            if head.casefold() in files:
                found.append((index, f"under_file:{files[head.casefold()]}"))
                break
            if folders.get(head.casefold(), head) != head:
                found.append((index, f"folder_case:{folders[head.casefold()]}"))
                break
    return found


def path_refusals(project: Path, module: Path, frozen: Mapping[str, Any], generated: Sequence[Any]) -> list[tuple[int, str]]:
    """The rows of the generated files whose path ``materialize`` refuses for good before it writes, with the kind: ``held`` (the frozen inventory holds it), ``outside`` (not
    below the test root of the module), ``unwritable`` (a link, a folder or a file no run owns lies there), ``folder_case:<how the project writes it>`` (a folder of the inventory written otherwise)
    or ``under_file:<the file>`` (a path under a file of the inventory).  The path refusals of ``submit`` of the generator and of the write are these: both take them from ``held_indexes`` and ``_checked_target``.
    What the inventory names comes before ``unwritable``: a path under a file is refused by Linux with ``NotADirectoryError`` where Windows reads nothing, and the refusal that names the file is the same on both."""
    test_root = str(frozen.get("test_root") or "")
    refused = [(index, "held") for index in held_indexes(frozen, generated)]
    named = {index for index, _kind in _written_otherwise(frozen, generated)}
    for index, row in enumerate(generated):
        if any(index == known for known, _kind in refused) or not isinstance(row, Mapping) or not isinstance(row.get("path"), str):
            continue
        try:
            _target(module, test_root, row["path"])
        except GeneratedDeltaError:
            refused.append((index, "outside"))
            continue
        if index in named:
            continue  # ``under_file`` and ``folder_case`` below say more than ``unwritable``
        try:
            _checked_target(project, module, module / test_root, test_root, row["path"], False)
        except (GeneratedDeltaError, OutputConfinementError, OSError):  # a folder in the place of the file is a refusal too: ``materialize`` would stop on it
            refused.append((index, "unwritable"))
    refused += [(index, kind) for index, kind in _written_otherwise(frozen, generated) if all(index != known for known, _kind in refused)]
    return sorted(refused)


def _file_row(file_id: str, path: str, content: bytes, baseline: Mapping[str, Any], automation_digest: str, review_digest: str, materialization: str) -> dict[str, Any]:
    return {
        "file_id": file_id, "path": path,
        "content_digest": _digest(content),
        "baseline_digest": baseline.get("digest"), "automation_digest": automation_digest, "review_digest": review_digest,
        "baseline_absent": True,
        "ownership_digest": _digest(
            {"baseline": baseline.get("digest"), "automation": automation_digest, "review": review_digest, "path": path}
        ),
        "materialization": materialization,
    }


def _delta(*, project: Path, module: Path, test_root: str, baseline: Mapping[str, Any], automation_digest: str, review_digest: str, effective_canonical_digest: str, effective_bundle_receipt_digest: str, files: list[dict[str, Any]], facts: Mapping[str, Any]) -> dict[str, Any]:
    return _seal(
        {
            "schema_version": "1.0.0",
            "module": _module_name(project, module),
            "test_root": test_root,
            "baseline_digest": baseline.get("digest"),
            "automation_digest": automation_digest,
            "review_digest": review_digest,
            "effective_canonical_digest": effective_canonical_digest,
            "effective_bundle_receipt_digest": effective_bundle_receipt_digest,
            "files": files,
            "facts": dict(facts),
        }
    )


def _conflict(error: Exception) -> GeneratedDeltaError:
    return GeneratedDeltaError("MATERIALIZATION_CONFLICT", str(error))


def _reviewed_generated_files(automation: Mapping[str, Any], review: Mapping[str, Any]) -> tuple[list[Mapping[str, Any]], str, str]:
    """Return exact V5 source bytes only after a matching accepted static review."""
    artifacts = automation.get("artifacts")
    reviewed_wrapper = review.get("artifacts")
    reviewed = reviewed_wrapper.get("autotest_review") if isinstance(reviewed_wrapper, Mapping) else None
    if not isinstance(artifacts, Mapping) or not isinstance(reviewed, Mapping):
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "V5 automation and static review artifacts are required")
    generated = artifacts.get("generated_files")
    automation_digest = automation_sha256(automation)
    if (
        artifacts.get("automation_status") != "GENERATED"
        or not isinstance(generated, list)
        or not generated
        or reviewed.get("verdict") != "ПРИНЯТО"
        or reviewed.get("automation_sha256") != automation_digest
    ):
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "automation review is not accepted and exactly bound")
    expected_files = [
        {"file_id": row.get("file_id"), "content_digest": row.get("content_digest")}
        for row in generated if isinstance(row, Mapping)
    ]
    seen = reviewed.get("reviewed_files")  # the set, once each: the order guards nothing (as ``review_binding_rows``)
    taken = [(row.get("file_id"), row.get("content_digest")) for row in seen if isinstance(row, Mapping)] if isinstance(seen, list) else None
    if len(expected_files) != len(generated) or taken is None or len(taken) != len(seen) or len(taken) != len(expected_files) or set(taken) != {(row["file_id"], row["content_digest"]) for row in expected_files}:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "static review does not cover the complete generated file set")
    return generated, automation_digest, autotest_review_sha256(review)


def _baseline_test_paths(baseline: Mapping[str, Any]) -> set[str]:
    """Express frozen project paths in the selected module's test-root namespace."""
    module = baseline.get("module")
    if not isinstance(module, str):
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "baseline module is invalid")
    prefix = "" if module == "." else module.rstrip("/") + "/"
    paths: set[str] = set()
    for row in baseline.get("inputs", []):
        if not isinstance(row, Mapping) or not isinstance(row.get("project_path"), str):
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "baseline input is invalid")
        path = row["project_path"].replace("\\", "/")
        if prefix:
            if not path.startswith(prefix):
                continue
            path = path[len(prefix):]
        paths.add(path)
    return paths


def occupied_paths(baseline: Mapping[str, Any]) -> list[str]:  # what ``held_indexes`` refuses and the generator can name: the frozen paths under the test root
    root = str(baseline.get("test_root") or "").rstrip("/") + "/"
    return sorted(path for path in _baseline_test_paths(baseline) if path.startswith(root))


def held_indexes(baseline: Mapping[str, Any], generated: Sequence[Any]) -> list[int]:
    """The rows of the generated files whose path the frozen baseline already holds — the files ``materialize`` refuses (``baseline-absence``)."""
    held = {path.casefold() for path in _baseline_test_paths(baseline)}  # a case-blind file system holds Test_A.py where test_a.py lies
    return [index for index, row in enumerate(generated) if isinstance(row, Mapping) and isinstance(row.get("path"), str) and row["path"].replace("\\", "/").casefold() in held]


def _frozen_attempt(
    project: Path,
    module: Path,
    baseline: Mapping[str, Any],
    canonical_document: Mapping[str, Any],
    run_root: Path | None,
    attempt_id: str | None,
) -> tuple[dict[str, Any], Any]:
    """Fail closed unless controller-owned run, attempt and baseline all agree."""
    if not isinstance(run_root, Path) or not isinstance(attempt_id, str):
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "controller-owned run and attempt coordinates are required")
    try:
        from tools.run_journal import derive_state
        from tools.run_store import read_run  # the owner, taken where it is read
        from tools.project_inventory import (
            InventoryError,
            RuntimeUnavailableError,
            read_execution_baseline,
            read_inventory_receipt,
            validate_execution_baseline_binding,
        )

        run = read_run(run_root)
        manifest = run["manifest"]
        if Path(str(manifest["project"])).resolve() != project or manifest.get("policy_profile") != PROFILE_LOCAL_PILOT or run["authorization"].get("execution_requested") is not True:
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "local-pilot execution authorization is absent")
        state = derive_state(run_root)
        attempt = next((row for row in state["attempts"] if row["attempt_id"] == attempt_id), None)
        if attempt is None or attempt["state"] == "TERMINAL" or attempt.get("policy_profile") != PROFILE_LOCAL_PILOT:
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "attempt is not active local-pilot state")
        if attempt.get("module") != _module_name(project, module) or attempt.get("baseline_digest") != baseline.get("digest"):
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "attempt identity or baseline binding is invalid")
        baseline_name = str(attempt["baseline_digest"]).removeprefix("sha256:") + ".json"
        frozen = read_execution_baseline(project, Path(run_root), Path(run_root) / "baselines" / baseline_name)
        inventory_name = str(frozen["inventory_digest"]).removeprefix("sha256:") + ".json"
        inventory = read_inventory_receipt(project, Path(run_root), Path(run_root) / "inventories" / inventory_name)
        validate_execution_baseline_binding(frozen, inventory, module)
    except GeneratedDeltaError:
        raise
    except RuntimeUnavailableError as error:  # the tool or runtime is gone: the person brings it back, the run stays open
        raise GeneratedDeltaError("EXECUTION_RUNTIME_UNAVAILABLE", " ".join(str(error).split())[:200]) from error
    except (ValueError, OSError, InventoryError) as error:
        # the cause only of an InventoryError (fixed texts, relative paths) - never the text of an OSError or ValueError
        cause = f": {' '.join(str(error).split())[:200]}" if isinstance(error, InventoryError) else ""
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "immutable execution baseline is invalid or unreadable" + cause) from error
    if dict(baseline) != frozen or baseline.get("module") != _module_name(project, module):
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "caller baseline is not the exact frozen receipt")
    if not isinstance(canonical_document, Mapping) or validate_canonical_document(dict(canonical_document)):
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "canonical document is invalid")
    return frozen, run


def _effective_selection(run_root: Path, attempt_id: str, canonical_document: Mapping[str, Any]) -> Mapping[str, Any]:
    """Require the single durable Phase-4 selection for this exact attempt."""
    try:
        from tools.canonical_document import document_sha256
        from tools.accepted_set import read_effective_canonical

        effective = read_effective_canonical(run_root, attempt_id)
    except (ImportError, KeyError, TypeError, ValueError) as error:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "effective canonical selection is absent or unreadable") from error
    if (
        not isinstance(effective, Mapping)
        or effective.get("document") != dict(canonical_document)
        or effective.get("document_digest") != document_sha256(dict(canonical_document))
        or not isinstance(effective.get("effective_bundle_receipt_digest"), str)
    ):
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "effective canonical selection does not match caller document")
    return effective


def _durable_boundary(run_root: Path, attempt_id: str, revision: int) -> Mapping[str, Any]:
    try:
        from tools.run_receipts import read_attempt_receipt

        return read_attempt_receipt(run_root, attempt_id, f"automation-review-boundary-r{revision}", "ARTIFACT_PUBLISHED")["record"]
    except (KeyError, TypeError, ValueError) as error:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "static review boundary is not durable/read-back") from error


def _accepted_chain(
    automation: Mapping[str, Any], review: Mapping[str, Any], canonical_document: Mapping[str, Any],
    run_root: Path, attempt_id: str, automation_history: Sequence[Mapping[str, Any]], review_history: Sequence[Mapping[str, Any]],
) -> None:
    try:
        revision = automation["artifacts"]["automation_revision"]
    except (KeyError, TypeError) as error:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "automation revision is invalid") from error
    if type(revision) is not int or revision not in {1, 2} or len(automation_history) != revision - 1 or len(review_history) != revision - 1:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "automation revision history is incomplete")
    versions = [*automation_history, automation]
    reviews = [*review_history, review]
    boundaries = [_durable_boundary(run_root, attempt_id, index) for index in range(1, revision + 1)]
    effective = _effective_selection(run_root, attempt_id, canonical_document)
    source = automation.get("artifacts", {}).get("source") if isinstance(automation.get("artifacts"), Mapping) else None
    reviewed_source = review.get("artifacts", {}).get("autotest_review", {}).get("source") if isinstance(review.get("artifacts"), Mapping) and isinstance(review.get("artifacts", {}).get("autotest_review"), Mapping) else None
    expected_source = {
        "document_id": canonical_document.get("document_id"), "revision": canonical_document.get("revision"),
        "source_digest": effective.get("document_digest"), "effective_bundle_receipt_digest": effective.get("effective_bundle_receipt_digest"),
    }
    if source != expected_source or reviewed_source != expected_source:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "automation or static review source differs from effective canonical selection")
    rows = validate_automation_revision_chain(
        versions, reviews, dict(canonical_document), host_isolation_receipts=boundaries, run_root=run_root, attempt_id=attempt_id,
    )
    rows.extend(validate_accepted_autotest_review(
        review, automation, dict(canonical_document), host_isolation_receipt=boundaries[-1], run_root=run_root, attempt_id=attempt_id,
    ))
    if rows:
        cause = "; ".join(list(dict.fromkeys(f"{row['code']} {row['path']}" for row in rows))[:3])  # codes and pointers only: no file content, no path of the project
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", f"accepted reviewed automation chain is invalid: {cause}")


def _read_durable_delta(run_root: Path, attempt_id: str, delta: Mapping[str, Any] | None = None) -> dict[str, Any]:
    try:
        from tools.run_receipts import read_attempt_receipt

        record = read_attempt_receipt(run_root, attempt_id, "generated-delta", "ARTIFACT_PUBLISHED")["record"]
    except (KeyError, TypeError, ValueError) as error:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "generated delta is not durable/read-back") from error
    durable = record.get("delta")
    if not isinstance(durable, Mapping) or (delta is not None and dict(delta) != dict(durable)):
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "generated delta does not match its attempt-owned receipt")
    return dict(durable)


def _test_root(module: Path, frozen: Mapping[str, Any], generated: Any) -> tuple[str, Path]:
    test_root = frozen.get("test_root")
    if not isinstance(test_root, str) or not test_root or not isinstance(generated, list) or not generated:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "selected module test root or generated file set is invalid")
    root = module / test_root
    if not root.is_dir() or root.is_symlink():
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "selected native test root is unavailable or unsafe")
    return test_root, root


def _plan_files(
    project: Path, module: Path, root: Path, test_root: str, frozen: Mapping[str, Any], generated: Sequence[Any],
    run_root: Path, attempt_id: str,
) -> tuple[list[tuple[str, str, bytes, Path]], Any]:
    """Every check of the generated files before the first write; only reads (shared with the precheck)."""
    baseline_paths = _baseline_test_paths(frozen)
    planned: list[tuple[str, str, bytes, Path]] = []
    seen_paths: set[str] = set()
    try:
        from tools.run_receipts import read_attempt_receipt

        ownership = read_attempt_receipt(run_root, attempt_id, "materialization-ownership", "ARTIFACT_PUBLISHED")["record"]["payload"]
    except (KeyError, ValueError):
        ownership = None
    try:
        for item in generated:
            if not isinstance(item, Mapping):
                raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "generated file is invalid")
            file_id, path, source = item.get("file_id"), item.get("path"), item.get("content")
            if not isinstance(file_id, str) or not isinstance(path, str) or not isinstance(source, str) or path in baseline_paths:
                raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "generated file lacks baseline-absence proof")
            content = source.encode("utf-8")
            if item.get("content_digest") != _digest(content):
                raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "generated file content digest does not bind UTF-8 source bytes")
            if path.casefold() in seen_paths:
                raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "generated file set has a case-colliding path")
            seen_paths.add(path.casefold())
            target, existing = _checked_target(project, module, root, test_root, path, ownership is not None)
            if existing is not None and existing != content:
                raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "existing owned file content conflicts")
            planned.append((file_id, path, content, target))
        written = [row[1] for row in planned]
        if component_collisions(written) or spelling_clashes(written):  # a file where a folder is needed, a folder written two ways: the same functions ``submit`` asks
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "generated file set has component-colliding paths")
    except OutputConfinementError as error:
        raise _conflict(error) from error
    return planned, ownership


@_closure_cached
def materialization_precheck(
    project: Path, module_root: Path, baseline: Mapping[str, Any], automation: Mapping[str, Any], review: Mapping[str, Any], *,
    canonical_document: Mapping[str, Any], run_root: Path, attempt_id: str,
    automation_history: Sequence[Mapping[str, Any]] = (), review_history: Sequence[Mapping[str, Any]] = (),
) -> None:
    """Every check materialize_delta makes before its first write, in the same order, without writing.

    A GeneratedDeltaError here is materialize's own answer for this accepted automation, and no later step changes it: the
    answers of the attempt are final once the review accepted them."""
    project, module = Path(project).resolve(), Path(module_root).resolve()
    frozen, _run = _frozen_attempt(project, module, baseline, canonical_document, run_root, attempt_id)
    _effective_selection(run_root, attempt_id, canonical_document)
    _accepted_chain(automation, review, canonical_document, run_root, attempt_id, automation_history, review_history)
    generated, _automation_digest, _review_digest = _reviewed_generated_files(automation, review)
    test_root, root = _test_root(module, frozen, generated)
    from tools.run_receipts import receipt_target

    if receipt_target(Path(run_root), attempt_id, "generated-delta").exists():
        return  # an earlier materialize wrote it: reusing it is materialize's own check
    _plan_files(project, module, root, test_root, frozen, generated, run_root, attempt_id)


def journal_automation(run_root: Path, attempt_id: str) -> dict[str, Any] | None:
    """The last reviewed automation of the attempt and its earlier revisions, from the journal answers of
    tc-to-autotest:rN and autotest-reviewer:rN — what materialize writes; None while no review answers the last one."""
    from tools.model_records import read_model_stage_artifact
    from tools.run_journal import derive_state  # the owner, taken where it is read

    answers: dict[str, dict[int, Mapping[str, Any]]] = {"tc-to-autotest": {}, "autotest-reviewer": {}}
    for event in derive_state(run_root)["events"]:
        stage = str(event.get("stage_instance_id") or "")
        role, _, revision = stage.partition(":r")
        if event.get("attempt_id") != attempt_id or event["event_type"] != "MODEL_RESPONSE_RECEIVED" or role not in answers or not revision.isdigit():
            continue
        answers[role][int(revision)] = read_model_stage_artifact(run_root, attempt_id, stage, str(event["artifact_digest"]))["artifact"]
    reviews, automations = answers["autotest-reviewer"], answers["tc-to-autotest"]
    if not reviews or max(reviews) not in automations:
        return None
    last = max(reviews)
    return {
        "automation": automations[last], "review": reviews[last],
        "automation_history": [automations[index] for index in range(1, last) if index in automations],
        "review_history": [reviews[index] for index in range(1, last) if index in reviews],
    }


def materialization_refusal(run_root: Path, attempt_id: str) -> str | None:
    """Materialize's refusal to write the accepted automation of an open attempt, or None (only reads)."""
    from tools.accepted_set import read_effective_canonical
    from tools.run_journal import derive_state  # the owner, taken where it is read
    from tools.run_store import read_run  # the owner, taken where it is read
    from tools.project_inventory import read_execution_baseline

    inputs = journal_automation(run_root, attempt_id)
    if inputs is None:
        return None
    root = Path(run_root).resolve()
    if moved_recorded(project_of(root), root) is not None:  # read, never materialized, and nothing of the folder the run was made in is asked of the disk
        raise ValueError("a run made in another folder is not materialized here")  # unread, as its folder read from here: status sends to a new scan
    project = Path(str(read_run(root)["manifest"]["project"])).resolve()
    attempt = next(row for row in derive_state(root)["attempts"] if row["attempt_id"] == attempt_id)
    module = project if attempt["module"] == "." else project.joinpath(*str(attempt["module"]).split("/"))
    baseline = read_execution_baseline(project, root, root / "baselines" / (str(attempt["baseline_digest"]).removeprefix("sha256:") + ".json"))
    try:
        materialization_precheck(project, module, baseline, inputs["automation"], inputs["review"],
                                 canonical_document=read_effective_canonical(root, attempt_id)["document"], run_root=root,
                                 attempt_id=attempt_id, automation_history=inputs["automation_history"],
                                 review_history=inputs["review_history"])
    except GeneratedDeltaError as error:
        return None if error.code == "EXECUTION_RUNTIME_UNAVAILABLE" else str(error)  # fixable: not a final refusal
    return None


@_closure_cached
def materialize_delta(
    project: Path, module_root: Path, baseline: Mapping[str, Any], automation: Mapping[str, Any], review: Mapping[str, Any], *,
    canonical_document: Mapping[str, Any] | None = None, run_root: Path | None = None, attempt_id: str | None = None,
    automation_history: Sequence[Mapping[str, Any]] = (), review_history: Sequence[Mapping[str, Any]] = (),
    fail_after: int | None = None, interrupt_after: int | None = None,
) -> dict[str, Any]:
    """Materialize a complete, reviewed generated file set exactly once.

    ``fail_after`` and ``interrupt_after`` are injected test seams only.  The
    latter models a process stop after project writes but before a final delta.
    """
    project, module = Path(project).resolve(), Path(module_root).resolve()
    frozen, _run = _frozen_attempt(project, module, baseline, canonical_document or {}, run_root, attempt_id)
    effective = _effective_selection(run_root, attempt_id, canonical_document or {})
    _accepted_chain(automation, review, canonical_document or {}, run_root, attempt_id, automation_history, review_history)
    with _or_conflict("reviewed execution inputs are not durable/read-back", KeyError, TypeError):
        from tools.execution_journal import publish_execution_inputs

        durable_inputs = publish_execution_inputs(run_root, attempt_id, automation, review)["record"]
    if (
        durable_inputs.get("automation_artifact") != dict(automation)
        or durable_inputs.get("autotest_review") != dict(review)
    ):
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "durable execution inputs differ")
    generated, automation_digest, review_digest = _reviewed_generated_files(automation, review)
    test_root, root = _test_root(module, frozen, generated)
    # A retry is safe only when immutable ownership proves the exact same first
    # materialization and the bytes are still unchanged.  Any other existing path
    # remains a conflict; it is never silently reclassified as not materialized.
    from tools.run_receipts import is_published

    if is_published(run_root, attempt_id, "generated-delta"):  # a delta file a cut command left unbound is computed again below
        existing = _read_durable_delta(run_root, attempt_id)
        if (
            existing.get("module") != _module_name(project, module)
            or existing.get("test_root") != test_root
            or existing.get("baseline_digest") != frozen.get("digest")
            or existing.get("automation_digest") != automation_digest
            or existing.get("review_digest") != review_digest
            or existing.get("effective_canonical_digest") != effective.get("document_digest")
            or existing.get("effective_bundle_receipt_digest") != effective.get("effective_bundle_receipt_digest")
        ):
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "existing attempt-owned delta differs from requested materialization")
        expected = [(item.get("file_id"), item.get("path"), item.get("content_digest")) for item in generated]
        actual = [(item.get("file_id"), item.get("path"), item.get("content_digest")) for item in existing.get("files", []) if isinstance(item, Mapping)]
        if expected != actual:
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "existing attempt-owned delta cannot be safely reused")
        if existing.get("facts", {}).get("completion") == "PARTIAL":
            requested = {
                row["path"]: ("CLEANED" if row.get("materialization") == "MATERIALIZED" else "NOT_MATERIALIZED")
                for row in existing.get("files", []) if isinstance(row, Mapping) and isinstance(row.get("path"), str)
            }
            apply_dispositions(project, existing, requested, run_root=run_root, attempt_id=attempt_id, verification="NOT_APPLICABLE")
            return existing
        if existing.get("facts", {}).get("completion") != "COMPLETE" or inspect_delta(project, existing) != {"valid": True}:
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "existing attempt-owned delta cannot be safely reused")
        return existing
    planned, ownership = _plan_files(project, module, root, test_root, frozen, generated, run_root, attempt_id)

    intent = {
        "schema_version": "1.0.0", "stage": "materialization-ownership",
        "module": _module_name(project, module), "test_root": test_root,
        "baseline_digest": frozen["digest"], "automation_digest": automation_digest, "review_digest": review_digest,
        "effective_canonical_digest": effective["document_digest"], "effective_bundle_receipt_digest": effective["effective_bundle_receipt_digest"],
        "files": [
            {key: row[key] for key in ("file_id", "path", "content_digest", "baseline_absent", "ownership_digest")}
            for row in (_file_row(file_id, path, content, frozen, automation_digest, review_digest, "MATERIALIZED") for file_id, path, content, _target in planned)
        ],
    }
    ownership_created = False
    if ownership is None:
        with _or_conflict("materialization ownership publication is uncertain"):
            from tools.execution_journal import publish_phase5_receipt

            published_ownership = publish_phase5_receipt(run_root, attempt_id, "materialization-ownership", intent)
            ownership, ownership_created = published_ownership["record"]["payload"], published_ownership["created"]
    elif dict(ownership) != intent:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "existing materialization ownership differs")
    files: list[dict[str, Any]] = []
    written: list[tuple[dict[str, Any], bytes, Path, Any]] = []
    failed = False
    try:
        for index, (file_id, path, content, target) in enumerate(planned):
            if fail_after is not None and index >= fail_after:
                raise OSError("injected materialization failure")
            if read_confined_bytes(project, root, target) == content:
                if ownership_created:
                    raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "target appeared after ownership preflight")
                files.append(_file_row(file_id, path, content, frozen, automation_digest, review_digest, "MATERIALIZED"))
                continue
            created, identity = create_confined_bytes_exclusive(project, root, target, content, return_identity=True)
            if not created or identity is None or read_confined_bytes(project, root, target) != content:
                raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "exclusive materialization readback failed")
            row = _file_row(file_id, path, content, frozen, automation_digest, review_digest, "MATERIALIZED")
            files.append(row)
            written.append((row, content, target, identity))
            if interrupt_after is not None and len(written) >= interrupt_after:
                raise GeneratedDeltaError("MATERIALIZATION_INTERRUPTED", "injected interruption before generated-delta publication")
    except GeneratedDeltaError as error:
        if error.code == "MATERIALIZATION_INTERRUPTED":
            raise
        # A preflight conflict cannot have produced a pipeline delta. A later
        # create/readback race may have followed prior writes, and is therefore
        # handled below as incomplete materialization with safe cleanup.
        if not written:
            raise
        failed = True
    except (OSError, OutputConfinementError):
        failed = True
    if failed:
        for file_id, path, content, _ in planned[len(files) :]:
            row = _file_row(file_id, path, content, frozen, automation_digest, review_digest, "NOT_MATERIALIZED")
            files.append(row)
        delta = _delta(
            project=project, module=module, test_root=test_root, baseline=frozen, automation_digest=automation_digest, review_digest=review_digest, effective_canonical_digest=effective["document_digest"], effective_bundle_receipt_digest=effective["effective_bundle_receipt_digest"], files=files,
            facts={"completion": "PARTIAL", "verification": "NOT_APPLICABLE", "reason_code": "MATERIALIZATION_INCOMPLETE", "accepted": False},
        )
    else:
        delta = _delta(
        project=project, module=module, test_root=test_root, baseline=frozen, automation_digest=automation_digest, review_digest=review_digest, effective_canonical_digest=effective["document_digest"], effective_bundle_receipt_digest=effective["effective_bundle_receipt_digest"], files=files,
        facts={"completion": "COMPLETE", "verification": None, "accepted": None},
    )
    # The project write may now be uncertain.  Do not pretend it was absent;
    # preserve bytes for operator inspection and report a hard conflict.
    with _or_conflict("generated delta receipt publication is uncertain"):
        from tools.execution_journal import publish_generated_delta

        receipt = publish_generated_delta(run_root, attempt_id, delta)
    if receipt.get("record", {}).get("delta") != delta:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "generated delta receipt readback mismatch")
    if failed:
        requested = {
            row["path"]: ("CLEANED" if row.get("materialization") == "MATERIALIZED" else "NOT_MATERIALIZED")
            for row in delta["files"]
        }
        apply_dispositions(project, delta, requested, run_root=run_root, attempt_id=attempt_id, verification="NOT_APPLICABLE")
    return delta


def _verify_delta_digest(delta: Mapping[str, Any]) -> bool:
    actual = delta.get("digest")
    return isinstance(actual, str) and _seal(delta).get("digest") == actual


def _delta_root(project: Path, delta: Mapping[str, Any]) -> tuple[Path, Path]:
    module_name, test_root = delta.get("module"), delta.get("test_root")
    if not isinstance(module_name, str) or not isinstance(test_root, str):
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "delta lacks selected module/test root")
    raw_module = Path(module_name)
    if raw_module.is_absolute() or ".." in raw_module.parts:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "delta module escapes the selected project")
    module = Path(project).resolve() / raw_module
    try:
        module.resolve().relative_to(Path(project).resolve())
    except ValueError as error:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "delta module escapes the selected project") from error
    return module, module / test_root


def inspect_delta(project: Path, delta: Mapping[str, Any]) -> dict[str, Any]:
    """Re-read every materialized/retained file; no receipt carries raw content."""
    if not _verify_delta_digest(delta):
        return {"valid": False, "reason_code": "DELTA_DIGEST_MISMATCH"}
    try:
        module, root = _delta_root(project, delta)
        for row in delta.get("files", []):
            if row.get("materialization") != "MATERIALIZED":
                continue
            path, expected = row.get("path"), row.get("content_digest")
            if not isinstance(path, str) or not isinstance(expected, str):
                return {"valid": False, "reason_code": "DELTA_FILE_INVALID"}
            content = read_confined_bytes(Path(project), root, _target(module, delta["test_root"], path))
            if content is None or _digest(content) != expected:
                return {"valid": False, "reason_code": "CONTENT_DRIFT"}
    except (GeneratedDeltaError, OutputConfinementError):
        return {"valid": False, "reason_code": "DELTA_CONFINEMENT_INVALID"}
    return {"valid": True}


def inspect_attempt_delta(project: Path, delta: Mapping[str, Any], *, run_root: Path | None = None, attempt_id: str | None = None) -> dict[str, Any]:
    """Public controller seam for exact owned/drift planning from a durable delta."""
    if not isinstance(run_root, Path) or not isinstance(attempt_id, str):
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "controller-owned run and attempt coordinates are required")
    owned = _read_durable_delta(run_root, attempt_id, delta)
    if not _verify_delta_digest(owned):
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "durable delta digest does not verify")
    module, root = _delta_root(project, owned)
    files: list[dict[str, str]] = []
    for row in owned.get("files", []):
        if not isinstance(row, Mapping) or not isinstance(row.get("path"), str):
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "durable delta file is invalid")
        if row.get("materialization") == "NOT_MATERIALIZED":
            files.append({"path": row["path"], "state": "NOT_MATERIALIZED"})
            continue
        try:
            current = read_confined_bytes(Path(project), root, _target(module, owned["test_root"], row["path"]))
        except OutputConfinementError:
            files.append({"path": row["path"], "state": "OWNERSHIP_CONFLICT", "reason_code": "CONFINEMENT_INVALID"})
            continue
        if current is None:
            files.append({"path": row["path"], "state": "OWNERSHIP_CONFLICT", "reason_code": "FILE_MISSING"})
        elif _digest(current) == row.get("content_digest"):
            files.append({"path": row["path"], "state": "UNCHANGED_OWNED"})
        else:
            files.append({"path": row["path"], "state": "CONTENT_DRIFT", "reason_code": "CONTENT_CONFLICT"})
    return {"valid": True, "generated_delta_digest": owned["digest"], "files": files}


def plan_quarantine(
    files: Sequence[Mapping[str, Any]], symbols: Sequence[Mapping[str, Any]], payload: Mapping[str, Any],
) -> dict[str, dict[str, Any]] | None:
    """Per generated path, the failed methods named by the authoritative execution evidence and the marked bytes; no entry for a file whose failed method can not be marked.

    ``None`` when a failure cannot be tied to exactly one generated method.  Nothing is deleted for either: the caller leaves such a file as it lies.
    """
    from tools.code_slices import SliceError
    from tools.quarantine import failure_note, quarantine

    evidence = payload.get("execution_evidence")
    if payload.get("verdict") != "FAIL" or payload.get("evidence_authoritative") is not True or not isinstance(evidence, list):
        return None
    failed = {(row.get("file_id"), row.get("symbol_id")) for row in evidence if isinstance(row, Mapping) and row.get("status") in {"FAILED", "ERROR"}}
    # a group method is marked whole — the mark names its failed rows, the receipt also the passed rows that go with it
    group_rows = {(row.get("file_id"), row.get("symbol_id")): row["rows"] for row in evidence
                  if isinstance(row, Mapping) and isinstance(row.get("rows"), list)}
    located = {(row.get("file_id"), row.get("symbol_id")): row.get("locator") for row in symbols if isinstance(row, Mapping)}
    by_id = {row.get("file_id"): row for row in files if isinstance(row, Mapping)}
    if not failed or any(pair not in located or not isinstance(located[pair], Mapping) or pair[0] not in by_id for pair in failed):
        return None
    messages = {
        row.get("nodeid"): str(row.get("message") or "")
        for row in payload.get("failed_methods") or [] if isinstance(row, Mapping)
    }
    kinds = {row.get("nodeid"): row["kind"] for row in payload.get("failed_methods") or [] if isinstance(row, Mapping) and isinstance(row.get("kind"), str)}
    plan: dict[str, dict[str, Any]] = {}
    for file_id, row in by_id.items():
        path, content = row.get("path"), row.get("content")
        if not isinstance(path, str) or not isinstance(content, str):
            return None
        methods, rows_of, kind_of = [], {}, {}
        for symbol in symbols:
            pair = (symbol.get("file_id"), symbol.get("symbol_id"))
            if pair[0] == file_id and pair in failed:
                ref, message = failure_note(messages.get(f"{pair[0]}::{pair[1]}", ""))
                if pair in group_rows:
                    failed_rows = [str(item["case_id"]) for item in group_rows[pair] if item.get("status") in {"FAILED", "ERROR"}]
                    passed_rows = [str(item["case_id"]) for item in group_rows[pair] if item.get("status") not in {"FAILED", "ERROR"}]
                    message = f"rows {'+'.join(failed_rows)}: {message}"[:120].rstrip()
                    rows_of[_method_name(symbol["locator"])] = {"failed_rows": failed_rows, "disabled_passed_rows": passed_rows}
                methods.append((symbol["locator"], ref, message))
                if f"{pair[0]}::{pair[1]}" in kinds:
                    kind_of[_method_name(symbol["locator"])] = kinds[f"{pair[0]}::{pair[1]}"]
        if not methods:
            plan[path] = {"quarantine": [], "quarantined_digest": None, "content": None}
            continue
        try:
            marked = quarantine(path, content, methods).encode("utf-8")
        except (SliceError, KeyError, IndexError):
            continue
        if marked == content.encode("utf-8"):
            continue
        plan[path] = {
            "quarantine": [{"method": _method_name(locator), "ref": ref, "message": message,
                            **({"kind": kind_of[_method_name(locator)]} if _method_name(locator) in kind_of else {}), **rows_of.get(_method_name(locator), {})}
                           for locator, ref, message in methods],
            "quarantined_digest": _digest(marked), "content": marked,
        }
    return plan


def resolve_disposition_policy(
    verification: str,
    materialization: str,
    *,
    retain_pass: bool,
    quarantine: bool = False,
) -> tuple[str, str, Mapping[str, frozenset[tuple[str, str | None]]]]:
    """Return the only permitted plan and its legal durable outcomes.

    ``quarantine`` (the run's policy, read from its authorization receipt) turns a FAIL of a
    materialized file into QUARANTINE_IF_EXACT; RETAINED after FAIL is legal only under it.
    """
    if type(retain_pass) is not bool or type(quarantine) is not bool or verification != "PASS" and retain_pass:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "invalid disposition policy input")
    if materialization == "NOT_MATERIALIZED":
        operation, requested = "NO_FILE", "NOT_MATERIALIZED"
        return operation, requested, {"NOT_APPLICABLE": frozenset({("NOT_MATERIALIZED", None)})}
    if materialization != "MATERIALIZED":
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "invalid materialization state")
    if verification == "PASS":
        operation, requested = ("RETAIN_IF_EXACT", "RETAINED") if retain_pass else ("CLEAN_IF_EXACT", "CLEANED")
    elif verification == "FAIL" and quarantine:
        operation, requested = "QUARANTINE_IF_EXACT", "QUARANTINED"
    else:
        try:
            operation, requested = {
                "FAIL": ("CLEAN_IF_EXACT", "CLEANED"),
                "NOT_RUNNABLE": ("CLEAN_IF_EXACT", "CLEANED"),
                "NOT_APPLICABLE": ("CLEAN_IF_EXACT", "CLEANED"),
                "UNKNOWN": ("PRESERVE_UNKNOWN", "PRESERVED_EXECUTION_UNKNOWN"),
            }[verification]
        except KeyError as error:
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "unknown verification") from error
    exact = {
        "RETAIN_IF_EXACT": frozenset({("RETAINED", None), ("PRESERVED_CONTENT_CONFLICT", "CONTENT_CONFLICT")}),
        "CLEAN_IF_EXACT": frozenset({("CLEANED", None), ("PRESERVED_CONTENT_CONFLICT", "CONTENT_CONFLICT"), ("PRESERVED_CLEANUP_CONFLICT", "CLEANUP_CONFLICT")}),
        "QUARANTINE_IF_EXACT": frozenset({
            ("QUARANTINED", None), ("RETAINED", None), ("RETAINED", "QUARANTINE_UNRESOLVED"),
            ("CLEANED", "QUARANTINE_UNRESOLVED"),  # 0.11 deleted the file it could not mark
            ("PRESERVED_CONTENT_CONFLICT", "CONTENT_CONFLICT"), ("PRESERVED_CLEANUP_CONFLICT", "CLEANUP_CONFLICT"),
        }),
        "PRESERVE_UNKNOWN": frozenset({("PRESERVED_EXECUTION_UNKNOWN", "EXECUTION_UNKNOWN"), ("PRESERVED_CONTENT_CONFLICT", "CONTENT_CONFLICT")}),
    }[operation]
    conflict = frozenset({("PRESERVED_CONTENT_CONFLICT", "CONTENT_CONFLICT")})
    return operation, requested, {"EXACT": exact, "MISSING": conflict, "DRIFT": conflict, "UNSAFE": conflict}


def apply_dispositions(
    project: Path, delta: Mapping[str, Any], requested: Mapping[str, str], *,
    run_root: Path | None = None, attempt_id: str | None = None, verification: str | None = None,
    execution_unknown_evidence_digest: str | None = None, interrupt_after_effects: int | None = None, interrupt_after_plan: bool = False,
) -> dict[str, Any]:
    """Record physical dispositions from one durable receipt; impossible choices fail closed."""
    if not isinstance(run_root, Path) or not isinstance(attempt_id, str) or verification not in {"PASS", "FAIL", "UNKNOWN", "NOT_RUNNABLE", "NOT_APPLICABLE"}:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "durable attempt coordinates and verification are required")
    if verification == "UNKNOWN":
        if not isinstance(execution_unknown_evidence_digest, str) or not _SHA256.fullmatch(execution_unknown_evidence_digest):
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "UNKNOWN disposition requires execution-unknown evidence")
    elif execution_unknown_evidence_digest is not None:
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "execution-unknown evidence is only valid for UNKNOWN")
    result = _read_durable_delta(run_root, attempt_id, delta)
    if not _verify_delta_digest(result):
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "delta digest does not verify")
    if verification == "NOT_APPLICABLE" and result.get("facts") != {
        "completion": "PARTIAL", "verification": "NOT_APPLICABLE",
        "reason_code": "MATERIALIZATION_INCOMPLETE", "accepted": False,
    }:
        raise GeneratedDeltaError(
            "MATERIALIZATION_CONFLICT",
            "NOT_APPLICABLE cleanup requires partial materialization facts",
        )
    generated_delta_digest = result["digest"]
    durable_files = result.get("files")
    paths = [row.get("path") for row in durable_files if isinstance(row, Mapping)] if isinstance(durable_files, list) else []
    if not paths or not all(isinstance(path, str) for path in paths) or len({path.casefold() for path in paths}) != len(paths) or set(requested) != set(paths):
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "a disposition is required for every generated file")
    from tools.review_ledger import disposition_policy

    quarantine = verification == "FAIL" and disposition_policy(run_root) == "quarantine"
    base_plan_rows: list[dict[str, Any]] = []
    for row in durable_files:
        if not isinstance(row, Mapping):
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "durable generated file is invalid")
        path = row.get("path")
        if not isinstance(path, str):
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "durable generated file path is invalid")
        operation, expected, _outcomes = resolve_disposition_policy(
            verification,
            str(row.get("materialization")),
            retain_pass=verification == "PASS" and requested[path] == "RETAINED",
            quarantine=quarantine,
        )
        if requested[path] != expected:
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "disposition is impossible for verification outcome")
        base_plan_rows.append({
            key: row[key] for key in ("file_id", "path", "content_digest", "materialization", "ownership_digest", "baseline_absent")
        } | {"operation": operation, "requested_disposition": expected})
    from tools.execution_journal import publish_phase5_receipt
    from tools.run_receipts import is_published, read_attempt_receipt
    from tools.run_store import sealed as _seal_receipt  # the owner, taken where it is read

    execution_payload: Mapping[str, Any] = {}
    if verification in {"FAIL", "NOT_RUNNABLE"}:
        try:
            execution_record = read_attempt_receipt(
                run_root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED",
            )["record"]
            execution_payload = execution_record["payload"]
        except (KeyError, OSError, TypeError, ValueError) as error:
            raise GeneratedDeltaError(
                "MATERIALIZATION_CONFLICT",
                "execution-derived cleanup requires a read-back execution receipt",
            ) from error
        if (
            not isinstance(execution_payload, Mapping)
            or execution_payload.get("verdict") != verification
            or execution_record.get("generated_delta_digest") != generated_delta_digest
        ):
            raise GeneratedDeltaError(
                "MATERIALIZATION_CONFLICT",
                "execution receipt does not authorize this cleanup outcome",
            )

    module, root = _delta_root(project, result)

    def durable(kind: str, broken: str) -> Mapping[str, Any] | None:
        """The payload of a published disposition receipt; None without a publication — a file a cut command left is computed again."""
        if not is_published(run_root, attempt_id, kind):
            return None
        try:
            return read_attempt_receipt(run_root, attempt_id, kind, "ARTIFACT_PUBLISHED")["record"]["payload"]
        except (KeyError, TypeError, ValueError) as error:
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", broken) from error

    existing_plan = durable("disposition-plan", "disposition plan is invalid or unbound")
    marked_bytes: dict[str, bytes] = {}
    if any(row["operation"] == "QUARANTINE_IF_EXACT" for row in base_plan_rows):
        planned = _attempt_quarantine(run_root, attempt_id, result, execution_payload)
        if planned is not None and existing_plan is not None:  # what a plan already published could not mark stays unmarked: 0.11 marked no file when one did not read
            for row in existing_plan.get("files") or []:
                if isinstance(row, Mapping) and row.get("quarantine_unresolved"):
                    planned.pop(row.get("path"), None)
        for row in base_plan_rows:
            if row["operation"] != "QUARANTINE_IF_EXACT":
                continue
            if planned is None or row["path"] not in planned:
                row["quarantine_unresolved"] = True
                continue
            entry = planned[row["path"]]
            row.update(quarantine=entry["quarantine"], quarantined_digest=entry["quarantined_digest"])
            if entry["content"] is not None:
                marked_bytes[row["path"]] = entry["content"]

    if existing_plan is not None:
        plan_rows = existing_plan.get("files")
        if not isinstance(plan_rows, list) or existing_plan.get("generated_delta_digest") != generated_delta_digest or existing_plan.get("verification") != verification or existing_plan.get("execution_unknown_evidence_digest") != execution_unknown_evidence_digest or len(plan_rows) != len(base_plan_rows) or any(
            not isinstance(actual, Mapping) or any(actual.get(key) != expected.get(key) for key in ("file_id", "path", "content_digest", "materialization", "ownership_digest", "baseline_absent", "operation", "requested_disposition", "quarantine", "quarantined_digest", "quarantine_unresolved"))
            for actual, expected in zip(plan_rows, base_plan_rows)
        ):
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "disposition replay facts conflict")
        plan = existing_plan
        durable_plan = existing_plan
    else:
        plan_rows = []
        for row in base_plan_rows:
            if row["operation"] == "NO_FILE":
                pre_effect_state = "NOT_APPLICABLE"
            else:
                target = _target(module, result["test_root"], row["path"])
                try:
                    current = read_confined_bytes(Path(project), root, target)
                except OutputConfinementError:
                    pre_effect_state = "UNSAFE"
                else:
                    pre_effect_state = "MISSING" if current is None else ("EXACT" if _digest(current) == row["content_digest"] else "DRIFT")
            plan_rows.append(dict(row) | {"pre_effect_state": pre_effect_state})
        plan_body: dict[str, Any] = {
            "schema_version": "1.0.0", "stage": "disposition-plan", "generated_delta_digest": generated_delta_digest,
            "verification": verification, "files": plan_rows,
        }
        if execution_unknown_evidence_digest is not None:
            plan_body["execution_unknown_evidence_digest"] = execution_unknown_evidence_digest
        plan = _seal_receipt(plan_body)
        with _or_conflict("disposition plan publication is uncertain"):
            published_plan = publish_phase5_receipt(run_root, attempt_id, "disposition-plan", plan)
            durable_plan = published_plan["record"]["payload"]
            if durable_plan != plan:
                raise ValueError("disposition plan read-back mismatch")
    if interrupt_after_plan:
        raise GeneratedDeltaError("MATERIALIZATION_INTERRUPTED", "injected interruption after disposition plan readback")

    final = durable("disposition-receipt", "final disposition receipt is invalid or unbound")
    if final is not None:
        try:
            prior_plan = read_attempt_receipt(run_root, attempt_id, "disposition-plan", "ARTIFACT_PUBLISHED")["record"]["payload"]
        except ValueError as error:
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "final disposition receipt lacks its durable plan") from error
        if prior_plan != plan or final.get("disposition_plan_digest") != plan["digest"] or final.get("generated_delta_digest") != generated_delta_digest or final.get("verification") != verification:
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "disposition replay facts conflict")
        if final.get("execution_unknown_evidence_digest") != execution_unknown_evidence_digest:
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "disposition replay evidence conflicts")
        final_rows = final.get("files")
        if not isinstance(final_rows, list) or len(final_rows) != len(plan_rows) or any(
            not isinstance(row, Mapping) or any(row.get(key) != plan_row.get(key) for key in ("file_id", "path", "content_digest", "materialization", "ownership_digest", "baseline_absent"))
            for row, plan_row in zip(final_rows, plan_rows)
        ):
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "final disposition receipt does not cover the generated set")
        return _merged_disposition_projection(result, final_rows)
    final_rows: list[dict[str, Any]] = []
    effects = 0
    for plan_row in plan_rows:
        final_row = {key: plan_row[key] for key in ("file_id", "path", "content_digest", "materialization", "ownership_digest", "baseline_absent")}
        if plan_row["operation"] == "NO_FILE":
            final_rows.append(final_row | {"disposition": "NOT_MATERIALIZED"})
            continue
        if plan_row.get("pre_effect_state") != "EXACT":
            final_rows.append(final_row | {"disposition": "PRESERVED_CONTENT_CONFLICT", "reason_code": "CONTENT_CONFLICT"})
            continue
        target = _target(module, result["test_root"], plan_row["path"])
        try:
            current = read_confined_bytes(Path(project), root, target)
        except OutputConfinementError:
            final_rows.append(final_row | {"disposition": "PRESERVED_CONTENT_CONFLICT", "reason_code": "CONTENT_CONFLICT"})
            continue
        exact = current is not None and _digest(current) == plan_row["content_digest"]
        if plan_row["operation"] == "PRESERVE_UNKNOWN":
            if exact:
                final_rows.append(final_row | {"disposition": "PRESERVED_EXECUTION_UNKNOWN", "reason_code": "EXECUTION_UNKNOWN"})
            else:
                final_rows.append(final_row | {"disposition": "PRESERVED_CONTENT_CONFLICT", "reason_code": "CONTENT_CONFLICT"})
            continue
        if plan_row["operation"] == "RETAIN_IF_EXACT" or plan_row["operation"] == "QUARANTINE_IF_EXACT" and plan_row.get("quarantine") == []:
            final_rows.append(final_row | ({"disposition": "RETAINED"} if exact else {"disposition": "PRESERVED_CONTENT_CONFLICT", "reason_code": "CONTENT_CONFLICT"}))
            continue
        if plan_row["operation"] == "QUARANTINE_IF_EXACT" and not plan_row.get("quarantine_unresolved"):
            quarantined = final_row | {"disposition": "QUARANTINED", "quarantine": plan_row["quarantine"], "quarantined_digest": plan_row["quarantined_digest"]}
            if current is not None and _digest(current) == plan_row["quarantined_digest"]:
                final_rows.append(quarantined)
                continue
            marked = marked_bytes.get(plan_row["path"])
            if not exact or marked is None or _digest(marked) != plan_row["quarantined_digest"]:
                final_rows.append(final_row | {"disposition": "PRESERVED_CONTENT_CONFLICT", "reason_code": "CONTENT_CONFLICT"})
                continue
            try:
                atomic_write_confined_bytes_at_root(Path(project), root, target, marked)
                written = read_confined_bytes(Path(project), root, target) == marked
            except (OSError, OutputConfinementError):
                written = False
            final_rows.append(quarantined if written else final_row | {"disposition": "PRESERVED_CONTENT_CONFLICT", "reason_code": "CONTENT_CONFLICT"})
            effects += 1
            if interrupt_after_effects is not None and effects >= interrupt_after_effects:
                raise GeneratedDeltaError("MATERIALIZATION_INTERRUPTED", "injected interruption after disposition effect")
            continue
        unresolved = {"reason_code": "QUARANTINE_UNRESOLVED"} if plan_row.get("quarantine_unresolved") else {}
        if unresolved and exact:
            final_rows.append(final_row | {"disposition": "RETAINED"} | unresolved)
            continue
        if current is None:
            final_rows.append(final_row | {"disposition": "CLEANED"} | unresolved)
            continue
        if not exact:
            final_rows.append(final_row | {"disposition": "PRESERVED_CONTENT_CONFLICT", "reason_code": "CONTENT_CONFLICT"})
            continue
        try:
            removed = remove_confined_bytes_if_equal(Path(project), root, target, current)
        except (OSError, OutputConfinementError):
            removed = False
        if removed:
            final_rows.append(final_row | {"disposition": "CLEANED"} | unresolved)
            effects += 1
            if interrupt_after_effects is not None and effects >= interrupt_after_effects:
                raise GeneratedDeltaError("MATERIALIZATION_INTERRUPTED", "injected interruption after disposition effect")
        else:
            final_rows.append(final_row | {"disposition": "PRESERVED_CLEANUP_CONFLICT", "reason_code": "CLEANUP_CONFLICT"})
    final_body: dict[str, Any] = {
        "schema_version": "1.0.0", "stage": "dispositions", "disposition_plan_digest": durable_plan["digest"],
        "generated_delta_digest": generated_delta_digest, "verification": verification, "files": final_rows,
    }
    if execution_unknown_evidence_digest is not None:
        final_body["execution_unknown_evidence_digest"] = execution_unknown_evidence_digest
    final = _seal_receipt(final_body)
    with _or_conflict("disposition receipt publication is uncertain"):
        published = publish_phase5_receipt(run_root, attempt_id, "disposition-receipt", final)
        if published["record"]["payload"] != final or read_attempt_receipt(run_root, attempt_id, "disposition-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"] != final:
            raise ValueError("disposition receipt read-back mismatch")
    return _merged_disposition_projection(result, final_rows)


def _attempt_quarantine(
    run_root: Path, attempt_id: str, delta: Mapping[str, Any], execution_payload: Mapping[str, Any],
) -> dict[str, dict[str, Any]] | None:
    """The quarantine plan of this attempt from its reviewed generated files and its own execution receipt."""
    from tools.run_receipts import read_execution_inputs

    try:
        artifacts = read_execution_inputs(run_root, attempt_id)["automation_artifact"]["artifacts"]
        generated = {row["file_id"]: row for row in artifacts["generated_files"]}
        files = []
        for row in delta["files"]:
            source = generated[row["file_id"]]
            if source.get("path") != row["path"] or _digest(str(source["content"]).encode("utf-8")) != row["content_digest"]:
                return None
            files.append({"file_id": row["file_id"], "path": row["path"], "content": source["content"]})
        return plan_quarantine(files, artifacts["generated_symbols"], execution_payload)
    except (KeyError, TypeError, ValueError):
        return None


def _merged_disposition_projection(delta: Mapping[str, Any], final_rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Return the legacy delta-shaped projection without altering its durable receipt."""
    result = json.loads(json.dumps(delta))
    files = result.get("files")
    if not isinstance(files, list) or len(files) != len(final_rows):
        raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "disposition projection is incomplete")
    for row, final in zip(files, final_rows):
        if not isinstance(row, dict) or not isinstance(final, Mapping) or row.get("path") != final.get("path"):
            raise GeneratedDeltaError("MATERIALIZATION_CONFLICT", "disposition projection is mismatched")
        row["disposition"] = final["disposition"]
        for key in ("reason_code", "quarantine", "quarantined_digest"):
            if key in final:
                row[key] = final[key]
    result.pop("digest", None)
    return _seal(result)
