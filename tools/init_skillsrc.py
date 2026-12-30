#!/usr/bin/env python3
"""Safely compile discovery evidence into a portable .skillsrc manifest."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Iterable, Mapping

from tools.command_text import HostStop, command_token, printed_or, printed
from tools.digests import digest_bytes as _digest
from tools.names import ADDED_FOR_TESTS, PROFILE_CASES_ONLY, profile_named, profile_word

if __package__:
    from .confined_output import ConfinedOutputTarget, OutputConfinementError, acquire_confined_output, atomic_write_confined_bytes_in_project, create_confined_bytes_exclusive, is_reparse as _is_reparse, read_confined_bytes
    from .discover_project import unread_build, NOT_LOOSE_CODE, NOT_THE_CODE, SOURCE_SUFFIXES, _ok, _parts, _source_dir_has_code, _usable_dir, discover_project, own_file
    from .schema_validation import StrictJsonError, load_json_strict
    from .stack_catalog import NO_MODULE_ERRORS, is_ignored_dir, is_ignored_path, links_read, no_module_text, through_link
    from .skillsrc_manifest import SkillsrcError, load_skillsrc, normalize_skillsrc, parse_skillsrc_bytes
else:
    from confined_output import ConfinedOutputTarget, OutputConfinementError, acquire_confined_output, atomic_write_confined_bytes_in_project, create_confined_bytes_exclusive, is_reparse as _is_reparse, read_confined_bytes
    from discover_project import unread_build, NOT_LOOSE_CODE, NOT_THE_CODE, SOURCE_SUFFIXES, _ok, _parts, _source_dir_has_code, _usable_dir, discover_project, own_file
    from schema_validation import StrictJsonError, load_json_strict
    from stack_catalog import NO_MODULE_ERRORS, is_ignored_dir, is_ignored_path, links_read, no_module_text, through_link
    from skillsrc_manifest import SkillsrcError, load_skillsrc, normalize_skillsrc, parse_skillsrc_bytes


__all__ = ["OutputConfinementError"]


class InitError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class NeedsInput(InitError):
    def __init__(self, questions: list[dict[str, Any]]):
        super().__init__("needs_input", "answers are required")
        self.questions = questions


def _set_field(module: dict[str, Any], field: str, value: object) -> None:
    parts = field.split(".")
    if len(parts) < 4 or parts[0] != "modules":
        raise InitError("answer_unknown", "unknown question field")
    target: dict[str, Any] = module
    for part in parts[2:-1]:
        target = target.setdefault(part, {})
    target[parts[-1]] = value


def compile_skillsrc(discovery: Mapping[str, Any], answers: Mapping[str, str], project_dir: Path, notes: list[str] | None = None) -> dict[str, Any]:
    questions = discovery.get("questions", [])
    if not isinstance(questions, list):
        raise InitError("discovery_invalid", "discovery questions are invalid")
    unresolved: list[dict[str, Any]] = []
    known: set[str] = set()
    selected: list[tuple[str, object]] = []
    for question in questions:
        if not isinstance(question, Mapping) or not isinstance(question.get("id"), str) or not isinstance(question.get("field"), str):
            raise InitError("discovery_invalid", "discovery question is invalid")
        question_id = question["id"]
        known.add(question_id)
        raw_options = question.get("options")
        if not isinstance(raw_options, list) or not raw_options:
            raise InitError("discovery_invalid", "discovery question options are invalid")
        options = {item.get("id"): item for item in raw_options if isinstance(item, Mapping) and isinstance(item.get("id"), str) and "value" in item}
        if len(options) != len(raw_options):
            raise InitError("discovery_invalid", "discovery question option is invalid")
        answer = answers.get(question_id)
        if answer is None:
            unresolved.append(dict(question)); continue
        if answer not in options:
            raise InitError("answer_unknown", f"unknown option for {question_id}")
        selected.append((question["field"], options[answer]["value"]))
    deferred = {key for key in answers if key not in known}
    if any(not key.startswith(("replace:", "remove:", "migrate-")) for key in deferred):
        raise InitError("answer_unknown", "answer does not match a current discovery question")
    if unresolved and deferred:
        raise InitError("answer_unknown", "reconciliation answer supplied before discovery is resolved")
    if unresolved:
        raise NeedsInput(unresolved)
    modules = copy.deepcopy(discovery.get("modules", []))
    if not isinstance(modules, list) or not modules:
        raise InitError("discovery_invalid", "discovery has no modules")
    if any(not isinstance(module, dict) or not isinstance(module.get("id"), str) for module in modules):
        raise InitError("discovery_invalid", "discovery module is invalid")
    by_id = {module["id"]: module for module in modules}
    if len(by_id) != len(modules):
        raise InitError("discovery_invalid", "discovery module ids are invalid")
    for field, value in selected:
        parts = field.split(".")
        if len(parts) < 4 or parts[1] not in by_id:
            raise InitError("discovery_invalid", "question does not refer to a discovered module")
        _set_field(by_id[parts[1]], field, value)
    for module in modules:
        if isinstance(module, dict):
            module.pop("readiness", None)
            missing = _close_discovered_test(module, project_dir)
            if missing is not None and notes is not None:  # init says why the test block is not written
                notes.append(f"{missing[0]}; fix: {missing[1]}")
    return {"schema_version": "5.0.0", "version": "3.0", "project": {"name": discovery.get("project_name", "project")}, "discovery": {"on_missing": "automatic", "conflict_policy": "ask_user"}, "modules": modules}


BUILD_TOOL_NOT_FOUND = "BUILD_TOOL_NOT_FOUND"


def build_tool_missing(module: Mapping[str, Any], project_dir: Path) -> tuple[str, str] | None:
    """``(reason, fix)`` when the package cannot find the build tool of a Java module — no Maven wrapper and no
    ``mvn`` on PATH, or no Gradle wrapper (a system gradle is not supported); None otherwise.  One check for init and ready."""
    stack = module.get("stack") if isinstance(module.get("stack"), Mapping) else {}
    build_tool = stack.get("build_tool")
    if stack.get("language") != "java" or build_tool not in {"maven", "gradle"}:
        return None
    wrapper = {"maven": ("mvnw", "mvnw.cmd"), "gradle": ("gradlew", "gradlew.bat")}[build_tool][os.name == "nt"]
    if own_file(Path(project_dir).resolve() / str(module.get("root") or ".") / wrapper):
        return None
    if build_tool == "gradle":
        return (f"{BUILD_TOOL_NOT_FOUND}: у модуля нет wrapper {wrapper}, системный gradle не поддерживается — блок test не записан",
                "добавьте gradle wrapper (gradlew) в модуль и повторите init")
    from tools.project_inventory import InventoryError, system_maven_path

    try:
        system_maven_path("mvn")
    except (InventoryError, OSError):
        return (f"{BUILD_TOOL_NOT_FOUND}: mvn не найден в PATH и wrapper {wrapper} в модуле нет — блок test не записан",
                "добавьте mvn в PATH или wrapper mvnw в модуль и повторите init")
    return None


def _close_discovered_test(module: dict[str, Any], project_dir: Path) -> tuple[str, str] | None:
    """Emit only the frozen closed execution tuple, or omit execution config; a missing build tool is named."""
    test = module.get("test")
    stack = module.get("stack")
    if not isinstance(test, Mapping) or not isinstance(stack, Mapping):
        module.pop("test", None)
        return build_tool_missing(module, project_dir)
    framework = test.get("framework")
    language = stack.get("language")
    build_tool = stack.get("build_tool")
    if language == "python" and framework == "pytest":
        module["test"] = {
            "framework": "pytest",
            "adapter_id": "pytest:selected-symbols-v1",
            "interpreter": ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python",
            "build_profile": "default",
            "adapter_parameters": {},
        }
        return None
    wrapper_names = {"maven": ("mvnw", "mvnw.cmd"), "gradle": ("gradlew", "gradlew.bat")}
    names = wrapper_names.get(build_tool)
    wrapper = names[os.name == "nt"] if names else None
    root = project_dir.resolve()
    target = root / str(module.get("root", ".")) / wrapper if wrapper else None
    adapter_ids = {
        "maven": "maven-wrapper:selected-symbols-v1",
        "gradle": "gradle-wrapper:selected-symbols-v1",
    }
    if language == "java" and framework == "junit5" and build_tool in adapter_ids and target is not None and own_file(target) and _ok(root, target) and (os.name == "nt" or os.access(target, os.X_OK)):
        module["test"] = {
            "framework": "junit5",
            "adapter_id": adapter_ids[build_tool],
            "wrapper": wrapper,
            "build_profile": "default",
            "adapter_parameters": {},
        }
        return None
    if language == "java" and framework == "junit5" and build_tool == "maven":
        from tools.project_inventory import InventoryError, system_maven_path

        try:
            system_maven_path("mvn")
        except (InventoryError, OSError):
            pass
        else:  # the name, found on PATH where the tests run — the absolute path of this machine does not travel
            module["test"] = {
                "framework": "junit5", "adapter_id": "maven:selected-symbols-v1",
                "executable": "mvn", "build_profile": "default", "adapter_parameters": {},
            }
            return None
    module.pop("test", None)
    return build_tool_missing(module, project_dir)


def _keep_declared_test_keys(module: Any, declared: Mapping[str, Any], *, new_file: bool, root: Path) -> None:
    """``test.level``, the form of ``test.executable`` and a ``test.interpreter`` that is there are the person's.  A repeated init keeps what the file says (an older
    absolute path of ``mvn`` still works and is no reason for a replacement); only a new file gets the level — ``in-process`` for a
    module that has no ``paths.context`` — and a module with a context is left to the derivation and its warning.  The interpreter of a
    proposal is a guess (``.venv`` of this system), so it takes the place only of one that is not there: a path of the other system, a folder that is gone."""
    test = module.get("test") if isinstance(module, dict) else None
    if not isinstance(test, dict):
        return
    declared_test = declared.get("test") if isinstance(declared.get("test"), Mapping) else {}
    if declared_test.get("level"):
        test["level"] = declared_test["level"]
    elif new_file and not (module.get("paths") or {}).get("context"):
        test["level"] = "in-process"
    if declared_test.get("executable") and test.get("executable"):
        test["executable"] = declared_test["executable"]
    named = declared_test.get("interpreter")
    if isinstance(named, str) and named and test.get("interpreter"):
        from tools.output_guard import local_path_text  # as in stack_catalog: this module also runs as a script

        there = None if not local_path_text(named) else links_read(root / str(module.get("root") or ".") / named)
        if there is not None and there.is_file():
            test["interpreter"] = named


_DISCOVERED = {"": {"schema_version", "version", "project", "discovery", "modules"}, "/project": {"name"},
               "module": {"id", "root", "stack", "detected_from", "paths", "test"}, "paths": {"source", "tests", "resources", "context"}}


def _written(modules: Iterable[Any], module: Mapping[str, Any], proposal: Iterable[Any]) -> Mapping[str, Any]:
    """The module of the file the *module* of a proposal is: by its folder (a person may give a module an id of their own), else by its id where the folder of that row is no module
    of *proposal*; empty where there is none."""
    rows = [row for row in modules if isinstance(row, Mapping)]
    taken = {other.get("root") for other in proposal if isinstance(other, Mapping)}
    return (next((row for row in rows if row.get("root") and row.get("root") == module.get("root")), None)
            or next((row for row in rows if row.get("id") and row.get("id") == module.get("id") and row.get("root") not in taken), {}))


def _keep_human_keys(proposed: dict[str, Any], existing: Mapping[str, Any], declared_modules: list[Any]) -> list[str]:
    """What detection does not derive is the person's (limits, review, paths.exclude, the name …): it goes into the proposal as the file has it; returns the paths."""
    kept: list[str] = []

    def carry(target: dict[str, Any], source: Mapping[str, Any], derived: set[str], path: str) -> None:
        for key, value in source.items():
            if key not in derived and key not in target:
                target[key] = copy.deepcopy(value)
                kept.append(f"{path}/{key}")

    project = existing["project"] if isinstance(existing.get("project"), Mapping) else {}
    v3 = existing.get("version") == "3.0"  # a v2 file has other keys: only its service_url_env goes over, as it did
    if v3 and project.get("name") and project["name"] != proposed["project"]["name"]:
        proposed["project"]["name"] = project["name"]
        kept.append("/project/name")
    if v3:
        carry(proposed, existing, _DISCOVERED[""], "")
        carry(proposed["project"], project, _DISCOVERED["/project"], "/project")
    for index, module in enumerate(proposed["modules"]):
        declared = _written(declared_modules, module, proposed["modules"])
        if v3 and declared and all(other is module or other.get("id") != declared["id"] for other in proposed["modules"]):  # a name another folder has now stays that folder's
            module["id"] = declared["id"]
        carry(module, declared, _DISCOVERED["module"] if v3 else set(declared) - {"service_url_env"}, f"/modules/{index}")
        stack, declared_stack = module.get("stack"), declared.get("stack")
        if isinstance(stack, dict) and isinstance(declared_stack, Mapping) and "framework" not in declared_stack:
            stack.pop("framework", None)  # nothing reads stack.framework: a value the person did not write down is no drift
        paths = module.get("paths") if isinstance(module.get("paths"), dict) else {}
        carry(paths, declared.get("paths") if v3 and isinstance(declared.get("paths"), Mapping) else {}, _DISCOVERED["paths"], f"/modules/{index}/paths")
        if paths: module["paths"] = paths
    return kept


def _keep_written_modules(root: Path, proposed: dict[str, Any], existing: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    """The modules of the file the look at the project did not find: one whose folder is there stays as it is written — a person put it there, often by the word of the package — and only one
    whose folder is gone leaves the proposal.  The modules keep the order of the file.  Returns ``(the paths of the kept, the ids of the gone)``."""
    from tools.run_journal import module_path_problem  # the one rule of a module folder: inside the project, there, no link

    if existing.get("version") != "3.0":
        return [], []
    written = [module for module in existing.get("modules") or [] if isinstance(module, Mapping)]
    found = {key for module in proposed["modules"] for key in (("id", module.get("id")), ("root", module.get("root")))}
    kept: list[str] = []
    gone: list[str] = []
    for module in written:
        if ("id", module.get("id")) in found or ("root", module.get("root")) in found:
            continue
        if module_path_problem(root, module.get("root")) is None:
            proposed["modules"].append(copy.deepcopy(dict(module)))
            kept.append(str(module.get("id")))
        else:
            gone.append(str(module.get("id")))
    order = {module.get("id"): index for index, module in enumerate(written)}
    proposed["modules"].sort(key=lambda module: order.get(module.get("id"), len(order)))
    return [f"/modules/{index}" for index, module in enumerate(proposed["modules"]) if module.get("id") in kept], gone


def reconcile_skillsrc(existing: dict[str, Any] | None, proposed: dict[str, Any], answers: Mapping[str, str]) -> dict[str, Any]:
    if existing is None:
        if answers:
            raise InitError("answer_unknown", "answer does not match a current reconciliation question")
        return {"status": "created", "document": proposed, "questions": []}
    raise InitError("existing_not_reconciled", "an existing .skillsrc is not reconciled here: its proposal is made on the path before this one")


def _payload(document: Mapping[str, Any]) -> bytes:
    return (json.dumps(dict(document), ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _structural_diff(existing: Any, proposed: Any, path: str = "") -> list[dict[str, str]]:
    """Return only paths and operations; never serialise configuration values."""
    if isinstance(existing, Mapping) and isinstance(proposed, Mapping):
        changes: list[dict[str, str]] = []
        for key in sorted(set(existing) | set(proposed), key=str):
            child = f"{path}/{key}".replace("//", "/")
            if key not in existing:
                changes.append({"path": child, "operation": "add"})
            elif key not in proposed:
                changes.append({"path": child, "operation": "remove"})
            else:
                changes.extend(_structural_diff(existing[key], proposed[key], child))
        return changes
    if isinstance(existing, list) and isinstance(proposed, list):
        changes = []
        for index in range(max(len(existing), len(proposed))):
            child = f"{path}/{index}"
            if index >= len(existing):
                changes.append({"path": child, "operation": "add"})
            elif index >= len(proposed):
                changes.append({"path": child, "operation": "remove"})
            else:
                changes.extend(_structural_diff(existing[index], proposed[index], child))
        return changes
    return [] if existing == proposed else [{"path": path or "/", "operation": "replace"}]


def _proposal(existing: Mapping[str, Any], original: bytes, proposed: Mapping[str, Any]) -> dict[str, Any]:
    proposed_bytes = _payload(proposed)
    return {
        "original_digest": _digest(original),
        "proposed_digest": _digest(proposed_bytes),
        "structural_diff": _structural_diff(existing, proposed),
    }


def _replacement_is_bound(approval: Mapping[str, Any] | None, proposal: Mapping[str, Any]) -> bool:
    if not isinstance(approval, Mapping) or set(approval) != {"approval_id", "original_digest", "proposed_digest"}:
        return False
    approval_id = approval.get("approval_id")
    return (
        isinstance(approval_id, str)
        and bool(re.fullmatch(r"[A-Za-z0-9._:-]+", approval_id))
        and approval.get("original_digest") == proposal["original_digest"]
        and approval.get("proposed_digest") == proposal["proposed_digest"]
    )


def _preserve_immutable_evidence(project_root: Path, directory: Path | None, original: bytes) -> None:
    if directory is None:
        raise InitError("replacement_unbound", "immutable evidence directory is required")
    from tools.output_guard import plain_path

    try:
        plain_path(directory)  # the text first: a share, a device, NUL or .. is no directory inside the project
    except ValueError as error:
        raise InitError("evidence_write_error", "immutable evidence directory is not a plain local path: name a directory inside the project") from error
    project = Path(project_root).resolve(strict=True)
    candidate = Path(directory)
    directory = candidate if candidate.is_absolute() else project / candidate
    try:
        relative = directory.absolute().relative_to(project)
    except ValueError as error:
        raise InitError("evidence_write_error", "immutable evidence directory escapes project: the directory must lie inside the project") from error
    probe = project
    for part in relative.parts:
        probe /= part
        if not probe.exists() or _is_reparse(probe):
            raise InitError("evidence_write_error", "immutable evidence directory is missing or is a link: create a plain directory inside the project")
    directory = directory.resolve(strict=True)
    if not directory.is_dir():
        raise InitError("evidence_write_error", "immutable evidence directory is not a directory: name a directory, not a file")
    destination = directory / (hashlib.sha256(original).hexdigest() + ".skillsrc")
    try:
        create_confined_bytes_exclusive(project, directory, destination, original)
        read_back = read_confined_bytes(project, directory, destination)
    except (OSError, OutputConfinementError, ValueError) as error:
        raise InitError("evidence_write_error", "immutable evidence write failed: the evidence file exists already or the directory is not writable") from error
    if read_back != original:
        raise InitError("evidence_write_error", "immutable evidence read-back failed: the file written differs from the original")


def atomic_write_skillsrc(project_dir: Path, destination: Path, document: Mapping[str, Any], expected_fingerprint: str, expected_destination: bytes | None, *, before_replace: Any = None, look: Mapping[str, Any] | None = None) -> bytes:
    payload = _payload(document)
    parse_skillsrc_bytes(payload)  # the check the temporary file had: valid before anything is written
    fresh = discover_project(project_dir, **(look or {}))  # the look the document was made by
    if fresh.get("fingerprint") != expected_fingerprint:
        raise InitError("project_changed", "project manifests changed during initialization")
    current = destination.read_bytes() if destination.exists() else None
    if current != expected_destination:
        raise InitError("destination_changed", ".skillsrc changed during initialization")
    if before_replace is not None:
        before_replace()
    atomic_write_confined_bytes_in_project(project_dir, destination.name, payload)
    read_back = destination.read_bytes()
    load_skillsrc(destination)
    return read_back


def _receipt(status: str, root: Path, written: bool, modules: list[dict[str, Any]], questions: list[dict[str, Any]], errors: list[str], fingerprint: str, exit_code: int | None = None, *, proposal: Mapping[str, Any] | None = None, read_back: bytes | None = None) -> dict[str, Any]:
    operation = {"created": "create", "updated": "update"}.get(status)
    receipt = {
        "schema_version": "5.0.0",
        "status": status,
        "skillsrc_path": ".skillsrc",
        "written": written,
        "module_ids": [module["id"] for module in modules if isinstance(module, Mapping) and isinstance(module.get("id"), str)],
        "questions": questions,
        "changes": [] if operation is None else [{"operation": operation, "path": ".skillsrc"}],
        "warnings": [],
        "errors": errors,
        "discovery_fingerprint": fingerprint,
    }
    receipt = _sanitize(receipt)
    if proposal is not None:
        receipt["proposal"] = copy.deepcopy(dict(proposal))
    if read_back is not None:
        receipt["read_back_digest"] = _digest(read_back)
    if exit_code is not None:
        receipt["_exit_code"] = exit_code
    return receipt


def _why_not_written(error: BaseException, receipt: dict[str, Any]) -> dict[str, Any]:
    """The core refused to write ``.skillsrc``: the person is told why, beside the code — the refusal itself, and what lies in the place most often."""
    if isinstance(error, OutputConfinementError):
        receipt.update(_message=f".skillsrc не записан: ядро записи отказало ({error}); чаще всего на месте .skillsrc лежит ссылка или каталог — пакет не пишет поверх ссылок", _fix="замените .skillsrc обычным файлом и повторите init")
    elif isinstance(error, OSError):  # a read-only file, or one another program holds open
        receipt.update(_message=f".skillsrc не записан: система отказала ({type(error).__name__}: {error})", _fix="снимите у .skillsrc «только для чтения», закройте программу, которая держит файл, и повторите init")
    return receipt


def _sanitize(value: Any) -> Any:
    if isinstance(value, str):
        from tools.secret_rules import URL_USERINFO_TEXT

        return URL_USERINFO_TEXT.sub(r"\1[redacted]@", value)
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _sanitize(item) for key, item in value.items()}
    return value


def _public_report(report: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in report.items() if not key.startswith("_")}


def _input_exit_code(code: str) -> int:
    return 2 if code in {"answer_unknown", "context_root_invalid", "service_url_env_invalid", "discovery_invalid", "invalid_encoding", "invalid_json", "invalid_shape", "schema_invalid", "read_error"} else 1


def _safe_fingerprint(value: Any) -> str:
    candidate = str(value)
    return candidate if re.fullmatch(r"[0-9a-f]{64}", candidate) else hashlib.sha256(b"").hexdigest()


def _modules_on_disk(destination: Path) -> list[dict[str, Any]]:
    if not destination.exists():
        return []
    try:
        return normalize_skillsrc(load_skillsrc(destination))["modules"]
    except (OSError, SkillsrcError, ValueError):
        return []


def _on_disk(destination: Path) -> tuple[bytes | None, dict[str, Any] | None, list[dict[str, Any]], Exception | None]:
    """``.skillsrc`` read once for a command: its bytes, the document, its modules, and why it did not read (said after the look at the project, whose own error goes first)."""
    original = None
    try:
        if not destination.exists():
            return None, None, [], None
        if not destination.is_file():
            raise OSError(".skillsrc is not a regular file")
        original = destination.read_bytes()
        existing = load_skillsrc(destination)
        return original, existing, normalize_skillsrc(existing)["modules"], None
    except (SkillsrcError, OSError, TypeError, ValueError) as error:
        return original, None, [], error


def _resolve_explicit_target(root: Path, value: str | None) -> Path | None:
    if value is None:
        return None
    portable = value.replace("\\", "/")
    raw = Path(portable)
    windows = PureWindowsPath(value)
    if (
        not portable
        or raw.is_absolute()
        or windows.is_absolute()
        or windows.drive
        or any(part in {"", ".", ".."} or ":" in part for part in portable.split("/"))
        or is_ignored_path(tuple(portable.split("/")))
    ):
        return None
    candidate = root / raw
    if through_link(root, candidate):  # before anything follows it
        return None
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root)
    except (OSError, ValueError):
        return None
    return resolved


resolve_explicit_target = _resolve_explicit_target  # public name for the plan of scan


def target_in_module(project: Path, module_root: Path, code: str) -> Path:
    """The folder or file of a module that ``--target`` names, resolved; ``ValueError`` says why there is none.  It is read from the root of the module and, where nothing lies
    there, from the root of the project (as a person copies it), inside the module alone.  «.», «./» and the root of the module are the whole module.  No absolute path, no
    ``..``, no name of dots and spaces alone (Windows cuts them off: it would be the folder above), no link — on the way to the module too."""
    portable = code.replace("\\", "/").strip()
    parts = PurePosixPath(portable).parts
    if not portable or PureWindowsPath(portable).anchor or ".." in parts or ":" in portable:
        raise ValueError("target must stay inside selected module: name it from the root of the module or of the project, not by a drive or a leading slash, like src")
    if not all(part.strip(". ") for part in parts):
        raise ValueError("target is no name of a folder or a file: only dots and spaces")
    if through_link(project, module_root):  # asked before resolve(), which would follow it
        raise ValueError("selected module lies behind a reparse point")
    project, module_root = project.resolve(), module_root.resolve()
    found = module_root.joinpath(*parts)
    if not (through_link(module_root, found) or found.exists()):
        found = project.joinpath(*parts)
    if through_link(project, found) or not found.exists():
        raise ValueError("target is missing or a reparse point")
    resolved = found.resolve()
    if not resolved.is_relative_to(module_root):
        raise ValueError("target escapes selected module")
    return resolved


def _resolve_source_answer(root: Path, base: str, item: str) -> Path | None:
    """The folder an answer about the sources names: a path from the module root, or «.» — the module root itself (Go keeps its sources there)."""
    if item != ".":
        return _resolve_explicit_target(root, item if base == "." else f"{base}/{item}")
    return root if base == "." else _resolve_explicit_target(root, base)


def _existing_discovery_answers(existing: Mapping[str, Any] | None, discovery: Mapping[str, Any], answers: Mapping[str, str]) -> dict[str, str]:
    effective = dict(answers)
    if existing is None:
        return effective
    try:
        modules = {module["id"]: module for module in normalize_skillsrc(existing)["modules"]}
    except (SkillsrcError, TypeError, ValueError, KeyError):
        return effective
    for question in discovery.get("questions", []):
        if not isinstance(question, Mapping) or question.get("id") in effective:
            continue
        parts = str(question.get("field", "")).split(".")
        if len(parts) < 4 or parts[0] != "modules" or parts[1] not in modules:
            continue
        current: Any = modules[parts[1]]
        for part in parts[2:]:
            if not isinstance(current, Mapping):
                break
            current = current.get(part)
        else:
            for option in question.get("options", []):
                if isinstance(option, Mapping) and current in {option.get("id"), option.get("value")}:
                    effective[str(question["id"])] = str(option["id"])
                    break
    return effective


def _authority_question() -> dict[str, Any]:
    return {
        "id": "skillsrc:replace",
        "field": ".skillsrc",
        "impact": "Настройки по нынешнему проекту отличаются от записанных в .skillsrc; что изменится — в proposal.structural_diff. Замена — только с согласия человека",
        "operation": "replace",
        "options": [
            {"id": "keep-existing", "value": "keep-existing", "evidence": []},
            {"id": "replace-proposed", "value": "replace-proposed", "evidence": []},
        ],
    }


NOT_SELECTED_EVIDENCE = "default:not-selected-module"
CONTEXT_IMPACT = ("Модуль только с тестами: исходники приложения лежат в соседнем каталоге проекта. Назовите его (paths.context): "
                  "пакет только читает его для контекста модели, ничего там не пишет и не собирает")
NO_CODE = ("no-application-code", " Ответ no-application-code: кода приложения в этой папке нет — кейсы и автотесты пишутся по документу и тестам "
           "модуля (разметке нечего сверять с кодом)")
STAND_IMPACT = ("Тесты модуля ходят в поднятый стенд. Назовите переменную окружения, в которой лежит адрес API стенда (например, PETCLINIC_URL = "
                "https://stand.example/petclinic/api — тот адрес, с которого начинаются пути в документе требований). Пакет хранит только имя "
                "переменной и к стенду не обращается. Ответ no-stand: тесты модуля сами поднимают приложение (in-process, например "
                "SpringBootTest в сборке проекта) — стенда нет")


def _is_tests_only(question: Mapping[str, Any]) -> bool:
    """The ``paths.source`` question of a module that has tests and no sources of its own."""
    return str(question.get("field", "")).endswith(".paths.source") and any(
        str(item).endswith(":tests-only") for option in question.get("options") or [] if isinstance(option, Mapping) for item in option.get("evidence") or [])


def _context_candidates(root: Path, modules: Mapping[str, Mapping[str, Any]], module_id: str) -> list[str]:
    """The folders of the other modules a tests-only module may read the application's code from."""
    from tools.project_inventory import context_root_problem  # the inventory is above init: read where a folder of a sibling is judged

    module_root = root / str((modules.get(module_id) or {}).get("root") or ".")
    return sorted(str(other.get("root")) for other_id, other in modules.items() if other_id != module_id
                  and (other.get("paths") or {}).get("source") and context_root_problem(root, module_root, str(other.get("root"))) is None)


def _code_folder(root: Path, base: str, code: str | None) -> bool:
    """*code* (the ``--target`` of the request) names a folder of the module, read as ``scan --target`` reads it (``target_in_module``), and none the walk leaves out."""
    if code is None:
        return False
    try:
        folder = target_in_module(root, root if base == "." else root / base, code)
    except (OSError, ValueError):
        return False
    return folder.is_dir() and not is_ignored_path(folder.relative_to(root.resolve()).parts)


BESIDE_TESTS = frozenset({"helpers", "helper", "pages", "pageobjects", "page_objects", "pom", "support", "steps", "utils"})  # beside the tests of a module: the tests' own code, not the application


def _code_folders(root: Path, module: Mapping[str, Any], modules: list[Any]) -> tuple[list[str], bool]:
    """``(the folders right below the module that hold code of its language, whether code also lies loose beside them)`` — not its tests, docs or scripts, not an ignored folder, not one of another module."""
    base = root / str(module.get("root") or ".")
    suffixes = SOURCE_SUFFIXES.get((module.get("stack") or {}).get("language"), frozenset().union(*SOURCE_SUFFIXES.values()))
    others = [str(other.get("root") or ".") for other in modules if other is not module]
    try:
        entries = sorted(base.iterdir())
    except OSError:
        return [], False
    folders: list[str] = []
    for entry in entries:
        name, parents = entry.name, _parts(root, base)
        here = "/".join((*parents, name))
        # ``src`` is judged by discovery: here it can only be a folder that holds tests alone.  A link or a folder left out by its name is not opened.
        if (name.casefold() not in NOT_THE_CODE and name != "src" and not name.startswith(".") and _usable_dir(root, entry) and not is_ignored_dir(parents, name)
                and not any(other == here or other.startswith(here + "/") for other in others) and _source_dir_has_code(root, entry, suffixes)):
            folders.append(name)
    loose = any(entry.suffix in suffixes and entry.name not in NOT_LOOSE_CODE and not _is_reparse(entry) and _ok(root, entry) and entry.is_file() for entry in entries)
    return folders, loose


def with_code_folders(root: Path, discovery: Mapping[str, Any], take: bool, answered: Iterable[str] = ()) -> tuple[dict[str, Any], list[tuple[str, str]], list[tuple[str, list[str]]]]:
    """*discovery* with the folders of code of the modules whose sources it did not find (``app`` of a FastAPI backend).  *take* (a run of cases only): one folder and no code beside it is taken (``paths.source``)
    and said — ``(module, folder)``.  Else the question stays and names the folders of this module; no code at all leaves it as it was.  A module with tests beside another module with sources is a module of
    tests unless its build names a web framework: its question stays as discovery asked it (the stand, the code of the application) and its folders are offered beside — ``(module, folders)``.
    A question the person has answered (*answered*) is not answered for them."""
    modules = copy.deepcopy(list(discovery.get("modules", [])))
    by_id = {str(module.get("id")): module for module in modules if isinstance(module, dict)}
    questions: list[Any] = []
    taken: list[tuple[str, str]] = []
    offered: list[tuple[str, list[str]]] = []
    for question in discovery.get("questions", []):
        field = str(question.get("field", "")) if isinstance(question, Mapping) else ""
        module = by_id.get(field.split(".")[1]) if field.endswith(".paths.source") else None
        folders, loose = _code_folders(root, module, modules) if module is not None else ([], False)
        tested = module is not None and bool((module.get("paths") or {}).get("tests"))
        framework = (module.get("stack") or {}).get("framework") if module is not None else None
        if tested:
            folders = [name for name in folders if name.casefold() not in BESIDE_TESTS or name == "pages" and framework in {"nextjs", "nuxt"}]  # the pages of those are the application
        if tested and framework in {None, "unknown"} and any(other is not module and (other.get("paths") or {}).get("source") for other in modules):
            if folders:
                offered.append((str(module["id"]), folders))
            questions.append(question)
        elif take and len(folders) == 1 and not loose and str(question.get("id")) not in set(answered):  # an answer of the person wins
            module["paths"] = {**(module.get("paths") or {}), "source": folders}
            taken.append((str(module["id"]), folders[0]))
        elif folders or loose:
            options = [{"id": name, "value": name, "evidence": [f"{name}:code"]} for name in folders] or [{"id": "provide-source-root", "value": "provide-source-root", "evidence": ["code:module-root"]}]
            questions.append({**question, "options": options})
        else:
            questions.append(question)
    return {**discovery, "modules": modules, "questions": questions}, taken, offered


def _no_code_seen(question: Mapping[str, Any]) -> bool:
    """The question about the sources of a module in which no code of its language was found (``with_code_folders`` left it as the discovery asked it): there is no folder to answer with."""
    return not _is_tests_only(question) and all(option.get("id") == "provide-source-root" and list(option.get("evidence") or []) != ["code:module-root"]
                                                for option in question.get("options") or [] if isinstance(option, Mapping))


_ONLY_AUTOTESTS = (".stack.build_tool", ".test.framework")  # cases are written and reviewed with no build and no run: neither is asked, so neither is written


def for_cases_only(root: Path, discovery: Mapping[str, Any], selected: str | None, code: str | None, answered: Iterable[str] = ()) -> dict[str, Any]:
    """*discovery* without the questions a run of cases only has no use for, of the module of the task (*selected*; all of them when none is named): the build tool and the test
    runner; the folder of the code where the request named it (*code*) or, for a module with tests only, where there is no other folder to choose.  The address of the stand is
    asked by ``_tests_only_context`` alone, which is told the same."""
    from tools.module_ids import current_id  # read only where a module is named

    modules = {str(module.get("id")): module for module in discovery.get("modules", []) if isinstance(module, Mapping)}
    chosen = None if selected is None else current_id(list(modules.values()), selected)
    questions: list[Any] = []
    for question in discovery.get("questions", []):
        field = str(question.get("field", "")) if isinstance(question, Mapping) else ""
        parts = field.split(".")
        if len(parts) >= 4 and parts[0] == "modules" and (chosen is None or parts[1] == chosen) and str(question.get("id")) not in set(answered):  # an answered question is left for its answer
            base = str((modules.get(parts[1]) or {}).get("root") or ".")
            if field.endswith(_ONLY_AUTOTESTS):
                continue
            if field.endswith(".paths.source") and (_code_folder(root, base, code) or _no_code_seen(question) or _is_tests_only(question) and not _context_candidates(root, modules, parts[1])):
                continue
        questions.append(question)
    return {**discovery, "questions": questions}


def _of_the_task(found: list[tuple[str, str]], discovery: Mapping[str, Any], selected: str | None) -> list[tuple[str, str]]:
    """The rows of *found* that are of the module of the task (all when none is named)."""
    from tools.module_ids import current_id  # read only where a module is named

    chosen = None if selected is None else current_id([module for module in discovery.get("modules", []) if isinstance(module, Mapping)], selected)
    return [row for row in found if chosen is None or row[0] == chosen]


def _unasked_builds(discovery: Mapping[str, Any], existing: Mapping[str, Any] | None, selected: str | None) -> list[tuple[str, list[tuple[str, str]]]]:
    """``(module id, [(tool, its file)])`` of the modules of the task with two build tools and none written in ``.skillsrc``."""
    from tools.module_ids import current_id  # read only where a module is named

    written = {str(module.get("id")): module for module in (normalize_skillsrc(existing)["modules"] if existing is not None else [])}
    modules = [module for module in discovery.get("modules", []) if isinstance(module, Mapping)]
    chosen = None if selected is None else current_id(modules, selected)
    found: list[tuple[str, list[tuple[str, str]]]] = []
    for question in discovery.get("questions", []):
        parts = str(question.get("field", "")).split(".") if isinstance(question, Mapping) else []
        if parts[2:] == ["stack", "build_tool"] and (chosen is None or parts[1] == chosen) and not ((written.get(parts[1]) or {}).get("stack") or {}).get("build_tool"):
            found.append((parts[1], [(str(option.get("id")), str(evidence).removesuffix(":build-tool"))
                                     for option in question.get("options") or [] if isinstance(option, Mapping) for evidence in option.get("evidence") or []]))
    return found


def _tests_only_context(root: Path, discovery: Mapping[str, Any], answers: Mapping[str, str], declared: set[str], autotests: bool = True
                        ) -> tuple[dict[str, Any], dict[str, str], dict[str, list[str]], dict[str, str | None]]:
    """The ``paths.source`` question of a tests-only module becomes, in mode B, ``service_url_env`` (a variable name, or ``no-stand``:
    ``in-process``, nothing more to ask) and then ``paths.context``; an answer (option IDs or paths from the project root, comma-separated,
    or ``no-application-code``) closes both.  Returns (discovery, the other answers, {module: roots}, {module: variable or None})."""
    from tools.execution_gate import execution_available
    from tools.project_inventory import context_root_problem

    modules = {str(module.get("id")): module for module in discovery.get("modules", []) if isinstance(module, Mapping)}
    questions: list[Any] = []
    rest = dict(answers)
    context: dict[str, list[str]] = {}
    stand: dict[str, str | None] = {}
    for question in discovery.get("questions", []):
        field = str(question.get("field", "")) if isinstance(question, Mapping) else ""
        options = question.get("options") if isinstance(question, Mapping) else None
        if not (isinstance(question, Mapping) and _is_tests_only(question)) or str(question.get("id")) in rest:  # answered with folders of the module itself: _answered_sources takes it
            questions.append(question)
            continue
        module_id = field.split(".")[1]
        if module_id in declared:
            continue
        module_root = root / str((modules.get(module_id) or {}).get("root") or ".")
        stand_id, question_id = f"module:{module_id}:service_url_env", f"module:{module_id}:paths.context"
        if autotests and execution_available() and stand_id not in rest:  # no autotests (the cases-only delivery, a run of cases only): no stand to name
            evidence = sorted({str(item) for option in options or [] if isinstance(option, Mapping) for item in option.get("evidence") or []})
            questions.append({"id": stand_id, "field": f"modules.{module_id}.service_url_env", "impact": STAND_IMPACT,
                              "options": [{"id": "no-stand", "value": "no-stand", "evidence": evidence}]})
            continue
        if stand_id in rest:
            name = rest.pop(stand_id).strip()
            if name != "no-stand" and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                raise InitError("service_url_env_invalid", f"service_url_env: «{name}» — не имя переменной окружения: латиница, цифры и _, первый знак не цифра")
            stand[module_id] = None if name == "no-stand" else name
            if name == "no-stand":
                continue
        if question_id in rest:
            chosen = [item.strip() for item in rest.pop(question_id).split(",") if item.strip()]
            if chosen == [NO_CODE[0]]:  # a stand without the application's code in the project
                continue
            problems = [problem for item in chosen if (problem := context_root_problem(root, module_root, item))] + [
                f"{item}: пересекается с {other} — назовите один из них" for index, item in enumerate(chosen) for other in chosen[:index]
                if Path(item) == Path(other) or Path(other) in Path(item).parents or Path(item) in Path(other).parents]  # as skillsrc_context
            if not chosen or problems:
                raise InitError("context_root_invalid", "; ".join(problems) or "paths.context: пустой ответ")
            context[module_id] = chosen
            continue
        candidates = _context_candidates(root, modules, module_id)
        questions.append({"id": question_id, "field": f"modules.{module_id}.paths.context", "impact": CONTEXT_IMPACT + NO_CODE[1],
                          "options": [{"id": item, "value": item, "evidence": [f"{item}:sources"]} for item in candidates]
                          + [{"id": NO_CODE[0], "value": NO_CODE[0], "evidence": []}]})
    return {**discovery, "questions": questions}, rest, context, stand


CONTEXT_ROOT_FIX = "ответ на вопрос о коде приложения — путь папки от корня проекта вне модуля (несколько — через запятую), без пересечений между ними"
SOURCE_ROOT_FIX = ("ответ на вопрос о корне исходников — путь папки от корня модуля («.» — сам корень модуля, если исходники лежат в нём; "
                   "несколько — через запятую), в ней должны лежать исходники")


def _answered_sources(root: Path, discovery: Mapping[str, Any], answers: Mapping[str, str],
                      declared: set[str]) -> tuple[dict[str, Any], dict[str, str], dict[str, list[str]]]:
    """The ``paths.source`` question of a module with no source folder is closed by an answer: folders of the module, comma-separated.
    Each goes through ``_resolve_explicit_target`` (inside the project, no ``..``, no link) and holds source files.
    Returns (discovery without the answered questions, the other answers, {module: folders})."""
    modules = {str(module.get("id")): module for module in discovery.get("modules", []) if isinstance(module, Mapping)}
    questions: list[Any] = []
    rest = dict(answers)
    chosen: dict[str, list[str]] = {}
    for question in discovery.get("questions", []):
        field = str(question.get("field", "")) if isinstance(question, Mapping) else ""
        if not field.endswith(".paths.source") or str(question.get("id")) not in rest or field.split(".")[1] in declared:
            questions.append(question)
            continue
        module_id = field.split(".")[1]
        base = str((modules.get(module_id) or {}).get("root") or ".")
        items = [item.strip().replace("\\", "/") for item in rest.pop(str(question["id"])).split(",") if item.strip()]
        suffixes = SOURCE_SUFFIXES.get(((modules.get(module_id) or {}).get("stack") or {}).get("language"), frozenset().union(*SOURCE_SUFFIXES.values()))
        folders = [_resolve_source_answer(root, base, item) for item in items]
        if not items or any(folder is None or not folder.is_dir() or not _source_dir_has_code(root, folder, suffixes) for folder in folders):
            raise InitError("source_root_invalid", f"{question['id']}: {SOURCE_ROOT_FIX}")
        chosen[module_id] = items
    return {**discovery, "questions": questions}, rest, chosen


def request_words(autotests: bool, code: str | None) -> str:
    """The flags of the request the answers are for: init asks and writes by them, so the printed command carries them."""
    words = "" if autotests else f" --profile {command_token(profile_word(PROFILE_CASES_ONLY))}"
    if code and printed_or(code, ""):  # a folder no shell takes as it is stays out of the advice
        words += f" --target {printed_or(code, '<папка>')}"
    return words


def _module_words(module: str | None) -> str:
    from tools.module_ids import module_words  # read only when a stop prints a command

    return module_words(module)


def _whole(project: Path) -> Path:
    """The project as a printed command names it: a relative ``--project`` made whole, so that the command works from any folder and its paths are not counted twice."""
    return Path(project) if Path(project).is_absolute() else Path(os.path.abspath(project))


def answers_hint(project: Path, questions: list[Any], module: str | None = None, autotests: bool = True, code: str | None = None) -> str:
    """What a stop that waits for answers prints: the file, its format and the command (the file lies inside the project)."""
    project = _whole(project)
    first = next((item for item in questions if isinstance(item, Mapping) and item.get("options")), {"id": "<id вопроса>", "options": [{"id": "<id варианта>"}]})
    field, example = str(first.get("field", "")), first["options"][0]["id"]
    if field.endswith(".paths.source") and example == "provide-source-root":
        example = "<папка исходников от корня модуля>"
    elif field.endswith(".paths.context"):
        example = NO_CODE[0]  # an answer the module takes: never a folder of another module
    return (f'файл ответов — JSON-объект {{"<id вопроса>": "<id варианта или путь>"}}, например {{"{first["id"]}": "{example}"}}; сохраните его внутри проекта '
            f'(например .pilot-runs/init/answers.json) и повторите: {printed(sys.executable)} -m tools.init_skillsrc --project {printed(project)}'
            + _module_words(module) + request_words(autotests, code) + " --answers <файл> --write"
            + (f"; JUnit 5 в модуле нет — файл ответов не нужен, повторите ready и scan в режиме «Только кейсы» (--profile {command_token(profile_word(PROFILE_CASES_ONLY))})" if example == "junit5" else ""))


def approval_of(proposal: Mapping[str, Any]) -> dict[str, str]:
    """The consent to *proposal* as ``--replacement-approval`` takes it: bound to the file that is there and to the one proposed."""
    return {"approval_id": "ready-" + str(proposal["proposed_digest"]).removeprefix("sha256:")[:12], "original_digest": str(proposal["original_digest"]), "proposed_digest": str(proposal["proposed_digest"])}


def replacement_hint(project: Path, proposal: Mapping[str, Any], module: str | None = None, autotests: bool = True, code: str | None = None, answers: str | None = None) -> str:
    """What a stop that waits for the consent to a new ``.skillsrc`` prints: the consent is bound to both files by their digests, so its text is given whole; *answers* — the file of this command."""
    folder, project = Path(".pilot-runs") / "init", _whole(project)
    return (f"скажи человеку, что изменится в .skillsrc (proposal.structural_diff), и спроси согласия. Согласен — запиши в {folder.as_posix()}/approval.json ровно {json.dumps(approval_of(proposal))} "
            f"и повтори: {printed(sys.executable)} -m tools.init_skillsrc --project {printed(project)}" + _module_words(module) + request_words(autotests, code)
            + (f" --answers {printed(answers)}" if answers else "") + f" --write --replacement-approval {printed(project / folder / 'approval.json')} --immutable-evidence-dir {printed(project / folder)}"
            + " (прежний .skillsrc останется копией в этой папке; нет её — создай). Не согласен — .skillsrc остаётся прежним")


def not_selected_defaults(discovery: Mapping[str, Any], selected_module: str | None) -> tuple[dict[str, str], list[str]]:
    """``(answers, notes)`` for questions of modules the human did not select whose only option is the
    host's supported runner — no decision is left there.  A question with several options stays a question."""
    if selected_module is None:
        return {}, []
    from tools.module_ids import current_id

    selected_module = current_id(discovery.get("modules", []), selected_module)  # --module may be the old hex id
    answers: dict[str, str] = {}
    notes: list[str] = []
    for question in discovery.get("questions", []):
        if not isinstance(question, Mapping):
            continue
        parts = str(question.get("field", "")).split(".")
        options = question.get("options")
        if len(parts) < 4 or parts[1] == selected_module or not isinstance(options, list) or len(options) != 1:
            continue
        option = options[0]
        if not isinstance(option, Mapping) or list(option.get("evidence") or []) != ["host:supported-runner"]:
            continue
        answers[str(question["id"])] = str(option["id"])
        notes.append(f"{question['field']}={option['value']}: {NOT_SELECTED_EVIDENCE}")
    return answers, notes


def omit_foreign_open(discovery: Mapping[str, Any], selected_module: str | None, keep: set[str] = frozenset()) -> tuple[dict[str, Any], list[str]]:
    """``(discovery, omitted ids)`` without the modules outside the task that still have a real question (one that ``not_selected_defaults``
    does not answer).  Such a module is not written: its question is asked when it is named.  ``keep`` (the modules the file has and the
    ones the person answered about) stays.  No module named, or one module — nothing is left out."""
    from tools.module_ids import current_id  # read only when a module is named

    modules = [module for module in discovery.get("modules", []) if isinstance(module, Mapping)]
    selected = current_id(modules, selected_module) if selected_module is not None else None
    if selected is None or len(modules) < 2 or selected not in {str(module.get("id")) for module in modules}:
        return dict(discovery), []
    defaults, _notes = not_selected_defaults(discovery, selected)
    omitted: list[str] = []
    for question in discovery.get("questions", []):
        parts = str(question.get("field", "")).split(".") if isinstance(question, Mapping) else []
        if len(parts) < 3 or parts[1] == selected or parts[1] in keep or parts[1] in omitted or question.get("id") in defaults:
            continue
        omitted.append(parts[1])
    if not omitted:
        return dict(discovery), []
    return ({**discovery, "modules": [module for module in discovery.get("modules", []) if not (isinstance(module, Mapping) and str(module.get("id")) in omitted)],
             "questions": [question for question in discovery.get("questions", [])
                           if not (isinstance(question, Mapping) and str(question.get("field", "")).split(".")[1:2] and str(question["field"]).split(".")[1] in omitted)]}, omitted)


def _open_runs(root: Path) -> list[str]:
    """Names of the runs of ``root`` whose scan selected the context and whose last attempt is not closed."""
    from tools.run_journal import derive_state  # read only when a module is added to a file
    from tools.run_store import run_roots  # the same: only when a module is added to a file

    found: list[str] = []
    for folder in run_roots(root):
        try:
            state = derive_state(folder)
            attempt = state["attempts"][-1]
            if attempt.get("state") != "TERMINAL" and any(event["event_type"] == "CONTEXT_SELECTED" and event.get("attempt_id") == attempt["attempt_id"] for event in state["events"]):
                found.append(folder.name)
        except Exception:  # a run that cannot be read is no open run to name
            continue
    return found


def module_absent(document: Mapping[str, Any] | None, selected_module: str | None) -> bool:
    """True when ``document`` (a loaded .skillsrc) is of the v3 form and has no module ``selected_module``: the module is added, the file is not replaced."""
    from tools.module_ids import select  # read only when a module is named

    if selected_module is None or document is None:
        return False
    try:
        return document.get("version") == "3.0" and select(normalize_skillsrc(document)["modules"], selected_module) is None
    except (SkillsrcError, TypeError, ValueError, KeyError):
        return False


def _without_tests(document: Mapping[str, Any] | None, selected_module: str | None) -> Mapping[str, Any] | None:
    """The module of the task in ``document`` (a loaded .skillsrc, v3) that has no word of its tests: written for a run of cases only, or by a hand.  None when it has one, or is not told."""
    from tools.module_ids import select  # read only when a file is there

    if document is None or document.get("version") != "3.0":
        return None
    modules = [module for module in document.get("modules") or [] if isinstance(module, Mapping)]
    module = select(modules, selected_module) if selected_module is not None else modules[0] if len(modules) == 1 else None
    return module if module is not None and "test" not in module and (module.get("stack") or {}).get("language") in {"python", "java"} else None


def with_tests(root: Path, document: Mapping[str, Any] | None, discovery: Mapping[str, Any], selected_module: str | None,
               answers: Mapping[str, str]) -> dict[str, Any] | None:
    """The module of the task with the settings of its autotests added, where ``.skillsrc`` has none (``_without_tests``): what a new file would hold, asked as for a new file (``NeedsInput``),
    and nothing that is written changed.  None — there is nothing to add: the build tool is missing, the tests are of another framework, or the project does not show the module."""
    written = _without_tests(document, selected_module)
    found = next((module for module in discovery.get("modules") or [] if written is not None and module.get("root") == written.get("root")), None)
    if written is None or found is None:
        return None
    module_id = str(found["id"])
    module = copy.deepcopy(dict(found))
    module["stack"] = {**(module.get("stack") or {}), **written["stack"]}
    module["paths"] = {**(module.get("paths") or {}), **(written.get("paths") or {})}
    if build_tool_missing(module, root) is not None:
        return None
    known = {f"modules.{module_id}.stack.{key}" for key in written["stack"]} | ({f"modules.{module_id}.paths.source"} if any(module["paths"].get(key) for key in ("source", "context")) else set())
    questions = [question for question in discovery.get("questions") or [] if str(question.get("field", "")).startswith(f"modules.{module_id}.") and question["field"] not in known
                 and not _no_code_seen(question)]
    one: dict[str, Any] = {**discovery, "modules": [module], "questions": questions}
    one, rest, context, stand = _tests_only_context(root, one, answers, set())
    one, rest, source = _answered_sources(root, one, rest, set())
    [done] = compile_skillsrc(one, rest, root)["modules"]
    if "test" not in done:
        return None
    added = copy.deepcopy(dict(written))
    values = {("stack", "build_tool"): done["stack"].get("build_tool"), ("paths", "context"): context.get(module_id), ("paths", "source"): source.get(module_id), ("service_url_env",): stand.get(module_id)}
    for *holder, key in ADDED_FOR_TESTS:
        if value := values[(*holder, key)]:
            added.update({holder[0]: {**(added.get(holder[0]) or {}), key: value}} if holder else {key: value})
    has_context = bool((added.get("paths") or {}).get("context"))
    level = "stand" if stand.get(module_id) or added.get("service_url_env") else None if has_context else "in-process"
    added["test"] = {**done["test"], **({"level": level} if level else {})}
    return added


def _open_run_note(root: Path, what: str) -> list[str]:
    """The note that a write to ``.skillsrc`` is a drift of the runs that wait: the file is in their baseline."""
    open_runs = _open_runs(root)
    return [f"OPEN_RUN: в .skillsrc {what}; есть незаконченный прогон {', '.join(open_runs)} — после записи он увидит, что .skillsrc изменился: "
            "сначала закончите его или начните новый после записи"] if open_runs else []


def ensure_skillsrc(project_dir: Path, answers: Mapping[str, str], write: bool, *, replacement_approval: Mapping[str, Any] | None = None, immutable_evidence_dir: Path | None = None, selected_module: str | None = None,
                    autotests: bool = True, code: str | None = None, seen: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """*seen* — the look at the project the caller has just taken, used where this one would be the same (``_same_look``).  *autotests* False — a run of cases only: what only autotests need is not asked (``for_cases_only``); *code* — the folder of the code the request named."""
    notes: list[str] = []
    builds: list[tuple[str, list[tuple[str, str]]]] = []
    taken: list[tuple[str, str]] = []
    offered: list[tuple[str, list[str]]] = []
    receipt = _ensure_skillsrc(project_dir, answers, write, replacement_approval=replacement_approval,
                               immutable_evidence_dir=immutable_evidence_dir, selected_module=selected_module, notes=notes, autotests=autotests, code=code, builds=builds, taken=taken, offered=offered, seen=seen)
    if builds:
        receipt["_builds"] = builds
    if taken:
        receipt["_taken"] = taken
    if offered:
        receipt["_offered"] = offered
    if notes and receipt.get("status") in {"created", "updated", "preview", "unchanged"}:
        receipt["warnings"] = list(receipt.get("warnings") or []) + notes
    return receipt


def _same_look(seen: Mapping[str, Any], autotests: bool) -> bool:
    """A look at the project taken for its documents says the same as one for the module they lie in: a run of cases only (the tests of the module of the task are read for autotests
    alone), and nothing left out or unread, which is where the module and the documents are asked about."""
    return not autotests and seen.get("status") != "error" and not seen.get("warnings")


def _ensure_skillsrc(project_dir: Path, answers: Mapping[str, str], write: bool, *, replacement_approval: Mapping[str, Any] | None, immutable_evidence_dir: Path | None, selected_module: str | None, notes: list[str],
                     autotests: bool, code: str | None, builds: list[tuple[str, list[tuple[str, str]]]], taken: list[tuple[str, str]], offered: list[tuple[str, list[str]]],
                     seen: Mapping[str, Any] | None = None) -> dict[str, Any]:
    root = project_dir.resolve(); destination = root / ".skillsrc"
    original, existing, existing_modules, unreadable = _on_disk(destination)
    asked_languages = {str(key).split(":")[1]: value for key, value in answers.items() if re.fullmatch(r"module:[^:]+:stack\.language", str(key))}
    asked_frameworks = {str(key).split(":")[1]: value for key, value in answers.items() if re.fullmatch(r"module:[^:]+:test\.framework", str(key))}
    look = {"named": (selected_module,) if selected_module is not None else tuple(str(module["root"]) for module in existing_modules if module.get("root")), "cases_only": not autotests,
            "languages": {**{str(module.get("id")): str(module["stack"]["language"]) for module in existing_modules if (module.get("stack") or {}).get("language")}, **asked_languages},
            "frameworks": {**{str(module.get("id")): str(module["test"]["framework"]) for module in existing_modules if (module.get("test") or {}).get("framework")}, **asked_frameworks}}  # one look at the project: for the document and for the check before it is written
    try:
        discovery = seen if seen is not None and original is None and not answers and _same_look(seen, autotests) else discover_project(root, **look)
    except (OSError, TypeError, ValueError, KeyError):
        return _receipt("error", root, False, [], [], ["read_error"], hashlib.sha256(b"").hexdigest(), 2)
    if not isinstance(discovery, Mapping):
        return _receipt("error", root, False, [], [], ["discovery_invalid"], hashlib.sha256(b"").hexdigest(), 2)
    taken_answers = {f"module:{module.get('id')}:{block}.{key}": (module.get(block) or {}).get(key) for module in discovery.get("modules") or [] if isinstance(module, Mapping)
                     for block, key in (("stack", "language"), ("test", "framework"))}
    answers = {key: value for key, value in answers.items() if key not in taken_answers or taken_answers[key] != value}  # the look has taken it
    fingerprint = _safe_fingerprint(discovery.get("fingerprint"))
    notes.extend(str(item) for item in discovery.get("warnings") or [])
    raw_modules = discovery.get("modules", [])
    modules = list(raw_modules) if isinstance(raw_modules, list) else []
    if discovery.get("status") == "error":
        raw_errors = discovery.get("errors", [])
        errors = [str(error) for error in raw_errors] if isinstance(raw_errors, list) and raw_errors else ["discovery_invalid"]
        receipt = _receipt("error", root, False, modules, [], errors, fingerprint, 2)
        if NO_MODULE_ERRORS.issuperset(errors):  # no module of a supported stack: said with what was found, not as a bare error
            receipt["_message"], receipt["_fix"] = no_module_text(root)
        elif (unread := unread_build(root, errors)) is not None:  # which build file, what is wrong in it and where
            receipt["_message"], receipt["_fix"] = unread
            receipt["_unread"] = True
        return receipt
    if unreadable is not None:
        code = getattr(unreadable, "code", "read_error")
        receipt = _receipt("error", root, False, modules, [], [code], fingerprint, _input_exit_code(code))
        if getattr(unreadable, "fix", None):  # an older YAML .skillsrc: what to do goes beside the code (the receipt schema stays as it is)
            receipt.update(_message=str(unreadable), _fix=str(getattr(unreadable, "fix")))
        return receipt
    if autotests and (written := _without_tests(existing, selected_module)) is not None:  # cases first, then autotests: what was not asked then is asked now and added, the rest stays
        completed = {"_completed": str(written["id"])}
        try:
            added = with_tests(root, existing, with_code_folders(root, discovery, False)[0], selected_module, answers)
        except NeedsInput as error:
            return _receipt("needs_input", root, False, modules, error.questions, [], fingerprint) | completed
        except InitError as error:
            fixes = {"source_root_invalid": SOURCE_ROOT_FIX, "context_root_invalid": CONTEXT_ROOT_FIX}
            return _receipt("error", root, False, modules, [], [error.code], fingerprint, _input_exit_code(error.code)) | ({"_message": str(error), "_fix": fixes[error.code]} if error.code in fixes else {})
        if added is not None:
            document = {**existing, "modules": [added if module is written else module for module in existing["modules"]]}
            notes[:] = _open_run_note(root, f"дописываются настройки автотестов модуля {written['id']}")
            try:
                actual = normalize_skillsrc(document)["modules"]
            except (SkillsrcError, TypeError, ValueError, KeyError) as error:
                return _receipt("error", root, False, modules, [], [getattr(error, "code", "invalid_shape")], fingerprint, 2)
            if not write:
                return _receipt("preview", root, False, actual, [], [], fingerprint) | completed
            try:
                read_back = atomic_write_skillsrc(root, destination, document, fingerprint, original, look=look)
            except (OSError, ValueError) as error:
                return _why_not_written(error, _receipt("error", root, False, _modules_on_disk(destination), [], [getattr(error, "code", "write_error")], fingerprint, 1))
            return _receipt("updated", root, True, actual, [], [], fingerprint, read_back=read_back) | completed
    working_discovery = copy.deepcopy(discovery)
    if not autotests:
        builds.extend(_unasked_builds(discovery, existing, selected_module))
    stand_unasked: set[str] = set()  # modules of tests whose stand a run of cases only does not ask: no level of their tests is written
    if existing is None or module_absent(existing, selected_module):  # only what is about to be written: a file that is there is read as it is
        working_discovery, found, beside = with_code_folders(root, working_discovery, not autotests, answers)
        taken.extend(_of_the_task(found, discovery, selected_module))
        offered.extend(_of_the_task(beside, discovery, selected_module))
        if not autotests:
            stand_unasked = {str(question["field"]).split(".")[1] for question in working_discovery.get("questions", []) if isinstance(question, Mapping) and _is_tests_only(question)}
            working_discovery = for_cases_only(root, working_discovery, selected_module, code, answers)
    declared_existing = {
        str(module.get("id"))
        for module in existing_modules
        if list((module.get("paths") or {}).get("source") or [])
        or list((module.get("paths") or {}).get("context") or [])  # a tests-only module reads its sources there
        or list((module.get("feature_sources") or {}).get("source") or [])
        or module.get("service_url_env") or (module.get("test") or {}).get("level")  # a tests-only module answered without either
    }
    try:
        working_discovery, answers, context_paths, stand = _tests_only_context(root, working_discovery, answers, declared_existing, autotests)
        working_discovery, answers, source_paths = _answered_sources(root, working_discovery, answers, declared_existing)
    except InitError as error:
        receipt = _receipt("error", root, False, modules, [], [error.code], fingerprint, _input_exit_code(error.code))
        fixes = {"source_root_invalid": SOURCE_ROOT_FIX, "context_root_invalid": CONTEXT_ROOT_FIX}  # the message is printed only beside a fix
        return receipt | ({"_message": str(error), "_fix": fixes[error.code]} if error.code in fixes else {})
    working_discovery["questions"] = [
        question
        for question in working_discovery.get("questions", [])
        if not (
            isinstance(question, Mapping)
            and str(question.get("field", "")).endswith(".paths.source")
            and str(question.get("field", "")).split(".")[1] in declared_existing
        )
    ]
    appended: str | None = None
    if module_absent(existing, selected_module):  # the file has no module of the task: it is added, the written ones stay as they are
        by_id = {str(module.get("id")): module for module in working_discovery.get("modules", []) if isinstance(module, Mapping)}
        from tools.module_ids import current_id  # read only when the file lacks the named module

        appended = current_id(list(by_id.values()), selected_module)
        if appended in by_id:
            working_discovery = {**working_discovery, "modules": [by_id[appended]], "questions": [
                question for question in working_discovery.get("questions", []) if isinstance(question, Mapping) and str(question.get("field", "")).split(".")[1:2] == [appended]]}
        else:
            appended = None  # a name the project does not know: the old flow says so
    if appended is None:
        answered = {str(key).split(":")[1] for key in answers if str(key).startswith("module:") and str(key).count(":") >= 2}
        working_discovery, left_out = omit_foreign_open(working_discovery, selected_module, {str(module.get("id")) for module in existing_modules} | answered)
        if left_out:
            notes.append(f"модули вне задачи с открытым вопросом в .skillsrc не записаны: {', '.join(left_out)}; вопрос о модуле задаётся, когда его назовут в --module")
    source_questions = [question for question in working_discovery.get("questions", []) if isinstance(question, Mapping)
                        and str(question.get("field", "")).endswith((".paths.source", ".paths.context", ".service_url_env"))]
    if source_questions:
        questions = [question for question in working_discovery.get("questions", []) if isinstance(question, Mapping)]
        if not questions:
            return _receipt("error", root, False, modules, [], ["discovery_invalid"], fingerprint, 2)
        known = {question["id"] for question in questions if isinstance(question.get("id"), str)}
        extra = [key for key in answers if key not in known and not str(key).startswith(("replace:", "remove:", "migrate-"))]
        if extra:
            return _receipt("error", root, False, modules, [], ["answer_unknown"], fingerprint, _input_exit_code("answer_unknown"))
        if selected_module is not None:  # what a later step closes by itself is not asked: the one runner of a module outside the task, the value the file has
            closed = {**not_selected_defaults(working_discovery, selected_module)[0], **_existing_discovery_answers(existing, working_discovery, {})}
            questions = [question for question in questions if question.get("id") not in closed] or questions
        return _receipt("needs_input", root, False, modules, questions, [], fingerprint) | ({"_appended": appended} if appended else {})
    defaults, default_notes = not_selected_defaults(working_discovery, selected_module)
    notes.extend(note for key, note in zip(defaults, default_notes) if key not in answers)
    effective_answers = _existing_discovery_answers(existing, working_discovery, {**defaults, **answers})
    try:
        proposed = compile_skillsrc(working_discovery, effective_answers, root, notes)
        for module in proposed.get("modules") or []:  # the answered context roots of a tests-only module
            if isinstance(module, dict) and module.get("id") in stand_unasked and module.get("id") not in stand:
                module.pop("test", None)  # the next request for autotests asks for the stand: a level written now would be taken as the person's word
            if isinstance(module, dict) and module.get("id") in context_paths:
                module.setdefault("paths", {})["context"] = list(context_paths[module["id"]])
            if isinstance(module, dict) and module.get("id") in source_paths:
                module.setdefault("paths", {})["source"] = list(source_paths[module["id"]])
            # discovery cannot see what the person declared; a repeated init keeps it instead of proposing its removal
            declared = _written(existing_modules, module, proposed.get("modules") or []) if isinstance(module, dict) else {}
            if (declared.get("paths") or {}).get("context") and module.get("id") not in context_paths:
                module.setdefault("paths", {})["context"] = list(declared["paths"]["context"])
            if (declared.get("paths") or {}).get("source") and (not (module.get("paths") or {}).get("source") or (
                    (module.get("stack") or {}).get("language") == "go" and module["paths"]["source"] == ["."] and module.get("id") not in source_paths)):
                module.setdefault("paths", {})["source"] = list(declared["paths"]["source"])
            _keep_declared_test_keys(module, declared, new_file=existing is None or appended is not None, root=root)
            if isinstance(module, dict) and module.get("id") in stand:  # the answered stand of a tests-only module (after the default level)
                if stand[module["id"]]: module["service_url_env"] = stand[module["id"]]
                if isinstance(module.get("test"), dict): module["test"]["level"] = "stand" if stand[module["id"]] else "in-process"
        from tools.execution_gate import execution_available

        in_process = [str(module.get("id")) for module in proposed.get("modules") or [] if (existing is None or appended is not None) and isinstance(module, dict)  # the final level: a stand answered above is no default
                      and (module.get("test") or {}).get("level") == "in-process" and (module.get("paths") or {}).get("source")]  # the modules with code that got in-process by default
        if in_process and execution_available():  # the stand is the person's word (service_url_env), the default is not asked about
            notes.append(f"TEST_LEVEL_IN_PROCESS: у {'модуля' if len(in_process) == 1 else 'модулей'} {', '.join(in_process)} уровень автотестов in-process "
                         "(тесты сами поднимают приложение); если они ходят в поднятый стенд — впишите в .skillsrc у модуля test.level: stand и "
                         "service_url_env: <ИМЯ> — переменную окружения с адресом стенда")
    except NeedsInput as error:
        return _receipt("needs_input", root, False, modules, error.questions, [], fingerprint) | ({"_appended": appended} if appended else {})
    except InitError as error:
        return _receipt("error", root, False, modules, [], [error.code], fingerprint, _input_exit_code(error.code))
    if appended is not None and isinstance(existing, Mapping) and isinstance(existing.get("modules"), list):
        document = {**existing, "modules": [*existing["modules"], *proposed["modules"]]}  # the written modules are not touched
        notes.extend(_open_run_note(root, f"дописывается модуль {appended}"))
        try:
            actual_modules = normalize_skillsrc(document)["modules"]
        except (SkillsrcError, TypeError, ValueError, KeyError) as error:
            return _receipt("error", root, False, modules, [], [getattr(error, "code", "invalid_shape")], fingerprint, 2)
        if not write:
            return _receipt("preview", root, False, actual_modules, [], [], fingerprint) | {"_appended": appended}
        try:
            read_back = atomic_write_skillsrc(root, destination, document, fingerprint, original, look=look)
        except (OSError, ValueError) as error:
            return _why_not_written(error, _receipt("error", root, False, _modules_on_disk(destination), [], [getattr(error, "code", "write_error")], fingerprint, 1))
        return _receipt("updated", root, True, actual_modules, [], [], fingerprint, read_back=read_back) | {"_appended": appended}
    if existing is not None:
        whole, gone = _keep_written_modules(root, proposed, existing)
        kept = _keep_human_keys(proposed, existing, existing_modules) + whole
        proposal = _proposal(existing, original, proposed)
        shown = {"warnings": [f"сохранены ключи человека (только пути): {', '.join(kept)}"], "_preserved": kept} if kept else {}
        if gone:
            shown["_gone"] = gone
        if not proposal["structural_diff"]:
            return _receipt("unchanged", root, False, normalize_skillsrc(existing)["modules"], [], [], fingerprint, proposal=proposal)
        if not _replacement_is_bound(replacement_approval, proposal):
            if replacement_approval is not None:
                return _receipt("error", root, False, normalize_skillsrc(existing)["modules"], [], ["replacement_unbound"], fingerprint, proposal=proposal, exit_code=2)
            return _receipt("needs_input", root, False, normalize_skillsrc(existing)["modules"], [_authority_question()], [], fingerprint, proposal=proposal) | shown
        if not write:
            return _receipt("preview", root, False, normalize_skillsrc(existing)["modules"], [], [], fingerprint, proposal=proposal) | shown
        try:
            read_back = atomic_write_skillsrc(
                root,
                destination,
                proposed,
                fingerprint,
                original,
                before_replace=lambda: _preserve_immutable_evidence(root, immutable_evidence_dir, original),
                look=look,
            )
        except (OSError, ValueError) as error:  # OS errors and the package's refusals (InitError, OutputConfinementError)
            return _why_not_written(error, _receipt("error", root, False, normalize_skillsrc(existing)["modules"], [], [getattr(error, "code", "write_error")], fingerprint, 1, proposal=proposal))
        return _receipt("updated", root, True, normalize_skillsrc(proposed)["modules"], [], [], fingerprint, proposal=proposal, read_back=read_back) | shown
    try:
        discovery_ids = {question["id"] for question in working_discovery.get("questions", [])}
        reconciled = reconcile_skillsrc(existing, proposed, {key: value for key, value in effective_answers.items() if key not in discovery_ids})
    except (InitError, SkillsrcError, TypeError, ValueError, KeyError) as error:
        if not isinstance(error, InitError):
            return _receipt("error", root, False, modules, [], [getattr(error, "code", "invalid_shape")], fingerprint, 2)
        return _receipt("error", root, False, modules, [], [error.code], fingerprint, _input_exit_code(error.code))
    try:
        actual_modules = normalize_skillsrc(reconciled["document"])["modules"]
    except (SkillsrcError, TypeError, ValueError, KeyError) as error:
        return _receipt("error", root, False, modules, [], [getattr(error, "code", "invalid_shape")], fingerprint, 2)
    if not write: return _receipt("preview", root, False, actual_modules, [], [], fingerprint)
    try:
        read_back = atomic_write_skillsrc(root, destination, reconciled["document"], fingerprint, original, look=look)
    except (OSError, ValueError) as error:  # OS errors and the package's refusals (InitError, OutputConfinementError)
        return _why_not_written(error, _receipt("error", root, False, _modules_on_disk(destination), [], [getattr(error, "code", "write_error")], fingerprint, 1))
    return _receipt(reconciled["status"], root, True, actual_modules, [], [], fingerprint, read_back=read_back)


def _named_input(value: str, project: Path) -> tuple[Path, str]:
    """The file of ``--answers`` or ``--replacement-approval`` and the words a printed command names it by.  A relative one is read from the root of the project and, where
    nothing lies there, from the working folder (as a shell completes it), inside the project in both; read from the working folder, the command names it whole."""
    from tools.output_guard import OutputRefused  # as input_file: the run layers are read only where the command line names a file
    from tools.run_store import input_file

    try:  # by its text, then inside the project, before it is opened
        return input_file(value, project, base=project), value
    except (FileNotFoundError, NotADirectoryError):  # nothing lies there; a link or a folder that does is refused above
        pass
    try:
        found = input_file(value, project)
    except (FileNotFoundError, NotADirectoryError, OutputRefused):
        raise ValueError(f"{value}: no file of the project is named so from the root of the project or from the working folder") from None
    return found, str(found)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    from tools.json_cli import JsonArgumentParser  # the parser of the package: a path on a share is refused while it is read

    parser = JsonArgumentParser(); parser.add_argument("--project", required=True); parser.add_argument("--write", action="store_true"); parser.add_argument("--answers"); parser.add_argument("--module"); parser.add_argument("--profile", type=profile_named, metavar="{cases-only,cases-and-autotests}"); parser.add_argument("--target"); parser.add_argument("--replacement-approval"); parser.add_argument("--immutable-evidence-dir"); parser.add_argument("--output")
    args = parser.parse_args(); root = Path(args.project)
    output_target: ConfinedOutputTarget | None = None
    reading, answers, answers_named, approval = "", {}, None, None  # reading: the flag whose file is being read, said in the refusal
    try:
        if args.answers:
            reading = "--answers"
            found, answers_named = _named_input(args.answers, root)
            answers = load_json_strict(found)
        if not isinstance(answers, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in answers.items()): raise ValueError("answers must be a string mapping")
        if args.replacement_approval:
            reading = "--replacement-approval"
            approval = load_json_strict(_named_input(args.replacement_approval, root)[0])
        if approval is not None and not isinstance(approval, dict): raise ValueError("replacement approval must be an object")
        reading = ""
        if not root.is_dir(): raise ValueError("--project does not exist")
        if args.output:
            output_target = acquire_confined_output(root, args.output)
    except (OSError, StrictJsonError, ValueError) as error:
        refused = {"status": "error", "errors": [_sanitize(str(error))]}
        if reading:
            name = "answers.json" if reading == "--answers" else "approval.json"
            refused.update(message=f"файл {reading} не принят: нужен JSON-объект в обычном файле внутри проекта (путь — от корня проекта, от рабочей папки или полный)",
                           fix=f"положите файл внутри проекта (например .pilot-runs/init/{name}) и повторите с {reading} .pilot-runs/init/{name}")
        print(json.dumps(refused, ensure_ascii=False)); return 2
    try:
        report = ensure_skillsrc(root, answers, args.write, replacement_approval=approval, immutable_evidence_dir=Path(args.immutable_evidence_dir) if args.immutable_evidence_dir else None, selected_module=args.module,
                                 autotests=args.profile != PROFILE_CASES_ONLY, code=args.target)
    except (OSError, TypeError, ValueError, KeyError):
        report = _receipt("error", root.resolve(), False, [], [], ["read_error"], hashlib.sha256(b"").hexdigest(), 2)
    public_report = _public_report(report)
    if report.get("_fix"):
        public_report.update(message=report["_message"], fix=report["_fix"])
    if output_target is not None:
        try:
            output_target.write_bytes(json.dumps(public_report, ensure_ascii=False, indent=2).encode("utf-8"))
        except (OSError, ValueError) as error:
            print(json.dumps(public_report, ensure_ascii=False, indent=2))
            print(json.dumps({"receipt_error": _sanitize(str(error))}, ensure_ascii=False), file=sys.stderr)
            return 1
        finally:
            output_target.close()
    if public_report["status"] == "needs_input" and public_report.get("questions") and "fix" not in public_report:
        to_replace = [question.get("id") for question in public_report["questions"]] == ["skillsrc:replace"] and report.get("proposal")
        try:
            public_report["fix"] = (replacement_hint(root, report["proposal"], args.module, args.profile != PROFILE_CASES_ONLY, args.target, answers_named) if to_replace
                                    else answers_hint(root, public_report["questions"], args.module, args.profile != PROFILE_CASES_ONLY, args.target))
        except HostStop as stop:  # a path of the command cannot be printed: the refusal of scan, which would not take the project either
            print(json.dumps({"status": "error", "errors": [stop.code], "message": str(stop), "fix": stop.fix}, ensure_ascii=False, indent=2)); return 2
    print(json.dumps(public_report, ensure_ascii=False, indent=2))
    return 0 if public_report["status"] in {"preview", "created", "updated", "unchanged"} else 3 if public_report["status"] in {"needs_input", "conflict"} else int(report.get("_exit_code", 1))


if __name__ == "__main__": raise SystemExit(main())
