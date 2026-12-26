"""Validation of V5 automation artifacts and bounded static reviews."""

from __future__ import annotations

import copy
import json
import hashlib
import keyword
import re
import unicodedata
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping, Sequence

from tools.canonical_document import automatable_cases, blocked_cases, document_sha256, validate_canonical_document
from tools.digests import json_digest
from tools.schema_validation import classify_version, diagnostic as _diagnostic_row, schema_diagnostics  # validate_automation_artifact has a local diagnostic


_ROOT = Path(__file__).resolve().parents[1]
_SCHEMA = _ROOT / "schemas" / "tc-to-autotest-output.schema.json"
_AUTOTEST_REVIEW_SCHEMA = _ROOT / "schemas" / "autotest-reviewer-output.schema.json"
_JAVA_IDENTIFIER = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
_JAVA_KEYWORDS = frozenset("""
abstract assert boolean break byte case catch char class const continue default do double else enum extends final finally float for goto if implements import instanceof int interface long native new package private protected public return short static strictfp super switch synchronized this throw throws transient try void volatile while _ true false null
""".split())

_MESSAGES = {
    "AUTOMATION_SOURCE_DOCUMENT": "source document_id must match the canonical document",
    "AUTOMATION_SOURCE_REVISION": "source revision must match the canonical document",
    "AUTOMATION_SOURCE_DIGEST": "source_digest must identify bare canonical document bytes",
    "AUTOMATION_DUPLICATE_FILE": "file_id must be document-global",
    "AUTOMATION_DUPLICATE_PATH": "generated file path must be document-unique",
    "AUTOMATION_MIXED_LANGUAGE": "generated files must use one language",
    "AUTOMATION_PORTABLE_PATH": "path must be a portable relative slash path",
    "AUTOMATION_CONTENT_DIGEST": "content_digest must identify exact UTF-8 generated file bytes",
    "AUTOMATION_UNKNOWN_FILE": "file_id is not declared by generated_files",
    "AUTOMATION_DUPLICATE_SYMBOL": "symbol_id must be unique within its file",
    "AUTOMATION_DUPLICATE_LOCATOR": "a file may not declare the same locator twice",
    "AUTOMATION_INVALID_PYTHON_IDENTIFIER": "Python locator segments must be non-keyword identifiers",
    "AUTOMATION_INVALID_JAVA_IDENTIFIER": "Java locator segments must be non-keyword identifiers",
    "AUTOMATION_LOCATOR_LANGUAGE": "locator kind must match its generated file language",
    "AUTOMATION_UNKNOWN_SYMBOL": "symbol_id is not declared for file_id",
    "AUTOMATION_DUPLICATE_RELATION": "implementation relation key must be unique",
    "AUTOMATION_RELATION_ORDER": "implementation relations must use canonical physical order",
    "AUTOMATION_UNKNOWN_CASE": "case_id is not declared by the canonical document",
    "AUTOMATION_UNKNOWN_STEP": "step_id does not belong to case_id",
    "AUTOMATION_UNKNOWN_EXPECTATION": "expectation_id does not belong to step_id",
    "AUTOMATION_UNKNOWN_ASSERTION": "assertion_id does not belong to expectation_id",
    "AUTOMATION_NONREADY_TARGET": "relations may target only ready steps",
    "AUTOMATION_MISSING_OPERATION_COVERAGE": "ready step requires an operation relation",
    "AUTOMATION_MISSING_ASSERTION_COVERAGE": "ready assertion requires an assertion relation",
    "AUTOMATION_UNKNOWN_SETUP": "setup_id does not belong to case_id",
    "AUTOMATION_MISSING_SETUP_COVERAGE": "the setup of a ready case requires a setup relation",
    "AUTOMATION_SETUP_ASSERTED": "the symbol of a setup helper must not be the symbol of an assertion relation",
    "AUTOMATION_ORPHAN_SYMBOL": "generated symbol must occur in a relation",
    "AUTOMATION_ORPHAN_FILE": "generated file must own a related symbol: no row of implementation_relations names its file_id (an orphan file has no symbol linked to a case step or assertion)",
    "AUTOMATION_DUPLICATE_MANUAL_DISPOSITION": "manual disposition must be unique",
    "AUTOMATION_UNKNOWN_MANUAL_STEP": "manual disposition step_id does not belong to case_id",
    "AUTOMATION_MANUAL_DISPOSITION_READY": "manual disposition may target only manual-only steps",
    "AUTOMATION_MANUAL_DISPOSITION_BLOCKED": "manual disposition may not target blocked steps",
    "AUTOMATION_MISSING_MANUAL_DISPOSITION": "manual-only step requires one manual disposition",
    "AUTOMATION_MANUAL_ORDER": "manual dispositions must use canonical case and step order",
    "AUTOMATION_BLOCKER_REQUIRES_BLOCKED": "canonical blockers require BLOCKED automation status",
    "AUTOMATION_EXCLUSION_MISSING": "a case with canonical blockers must be listed in excluded_cases",
    "AUTOMATION_EXCLUSION_WITHOUT_BLOCKER": "excluded_cases may list only cases with canonical blockers",
    "AUTOMATION_EXCLUSION_ORDER": "excluded_cases must use canonical case order without repeats",
    "AUTOMATION_EXCLUDED_CASE_TARGET": "an excluded case may have no relations or manual dispositions",
    "AUTOMATION_NOTHING_TO_AUTOMATE": "every case is excluded: the automation is BLOCKED",
    "AUTOMATION_BLOCKED_WITHOUT_BLOCKER": "BLOCKED status requires a canonical blocker",
    "AUTOMATION_BLOCKED_CONTENT": "BLOCKED artifacts require diagnostics and four empty coverage arrays",
    "AUTOMATION_GENERATED_DIAGNOSTICS": "GENERATED artifacts require empty diagnostics",
    "AUTOMATION_REVISION_BUDGET": "automation permits an initial version and at most one complete correction",
    "AUTOMATION_REVIEW_BUDGET": "automation permits one static review per version and at most two reviews",
    "AUTOMATION_REVIEW_CADENCE": "each automation version requires exactly one static review",
    "AUTOMATION_CORRECTION_PREDECESSOR": "corrected automation must bind the exact prior automation digest",
    "AUTOMATION_CORRECTION_REVIEW": "corrected automation must bind the exact prior review digest",
    "AUTOMATION_CORRECTION_VERDICT": "only AUTO_FIX_APPLIED or ТРЕБУЕТ ДОРАБОТКИ may authorize one corrected automation version",
    "AUTOMATION_PLACEHOLDER_LITERAL": "the run-label token must not stand in the content of a generated file",
    "AUTOMATION_RUNTIME_FAIL_REGENERATION": "runtime FAIL never authorizes automation regeneration",
    "AUTOTEST_REVIEW_SOURCE": "Review source must match the selected effective document.",
    "AUTOTEST_REVIEW_AUTOMATION_DIGEST": "Review must bind the complete automation artifact.",
    "AUTOTEST_REVIEW_REVISION": "Review revision must match the reviewed automation version.",
    "AUTOTEST_REVIEW_FILE_COVERAGE": "Review must cover each declared generated file once.",
    "AUTOTEST_REVIEW_COVERAGE": "Review must cover each required symbol pair once.",
    "AUTOTEST_REVIEW_RELATION_COVERAGE": "Review must bind the complete implementation relation array.",
    "AUTOTEST_REVIEW_VERDICT": "Only an accepted automation review authorizes execution.",
    "AUTOTEST_REVIEW_ISOLATION": "Accepted review requires verified controller isolation evidence.",
    "AUTOTEST_REVIEW_EFFECTIVE_SELECTION": "Review must bind the same attempt-owned effective canonical selection.",
    "AUTOTEST_REVIEW_SESSION": "Review session and invocation identity must be unique and host-bound.",
}


class AutomationArtifactError(ValueError):
    """Raised by ``required_symbol_pairs`` for an invalid automation artifact."""

    def __init__(self, diagnostics: Sequence[Mapping[str, str]]) -> None:
        self._diagnostics = tuple(MappingProxyType(dict(item)) for item in diagnostics)
        super().__init__(json.dumps(diagnostics, ensure_ascii=False, separators=(",", ":")))

    @property
    def diagnostics(self) -> tuple[Mapping[str, str], ...]:
        return self._diagnostics


def automation_sha256(artifact: Mapping[str, Any]) -> str:
    """Return the deterministic identity of the complete automation artifact."""
    return json_digest(artifact)


def implementation_relations_sha256(relations: Sequence[Mapping[str, Any]]) -> str:
    """Return the immutable physical-array identity for implementation relations."""
    return json_digest(list(relations))


def autotest_review_sha256(review: Mapping[str, Any]) -> str:
    """Return the immutable identity used by a complete corrected automation version."""
    return json_digest(review)


def host_isolation_sha256(receipt: Mapping[str, Any]) -> str:
    """Return the controller receipt identity bound into an automation review."""
    return json_digest(receipt)


def portable_path_key(path: str) -> str:
    """Return one cross-platform identity for an already slash-normalized path."""
    return unicodedata.normalize("NFC", path).casefold()


def _pointer(*parts: object) -> str:
    return "/" + "/".join(str(part).replace("~", "~0").replace("/", "~1") for part in parts)


def _diagnostic(code: str, path: str) -> dict[str, str]:
    return _diagnostic_row(path, code, _MESSAGES[code])


_WINDOWS_RESERVED = re.compile(r"(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?", re.IGNORECASE)  # the device names: a file of that name cannot be made on Windows, with or without an extension


def _portable(path: str) -> bool:
    if not path or path.startswith("/") or "\\" in path or ":" in path:
        return False
    if any(ord(character) <= 0x1F or ord(character) == 0x7F for character in path):
        return False
    return len(path.rsplit("/", 1)[-1]) <= 200 and all(  # the temporary name of the write is 38 signs longer than the name, and a name holds 255
        segment and segment not in {".", ".."} and not segment.endswith((".", " ")) and not _WINDOWS_RESERVED.fullmatch(segment) for segment in path.split("/"))


def _python_name(name: str) -> bool:
    return name.isidentifier() and not keyword.iskeyword(name)


def _java_name(name: str) -> bool:
    return bool(_JAVA_IDENTIFIER.fullmatch(name)) and name not in _JAVA_KEYWORDS


def _document_index(document: Mapping[str, Any]) -> tuple[dict[str, tuple[int, Mapping[str, Any]]], dict[tuple[str, str], tuple[int, Mapping[str, Any]]]]:
    cases: dict[str, tuple[int, Mapping[str, Any]]] = {}
    steps: dict[tuple[str, str], tuple[int, Mapping[str, Any]]] = {}
    for case_index, case in enumerate(document["test_cases"]):
        cases[case["case_id"]] = (case_index, case)
        for step_index, step in enumerate(case["steps"]):
            steps[(case["case_id"], step["step_id"])] = (step_index, step)
    return cases, steps


def validate_automation_artifact(artifact: Any, document: dict[str, Any]) -> list[dict[str, str]]:
    """Return deterministic V5 schema and atomic-relation diagnostics."""
    canonical = validate_canonical_document(document)
    if canonical:
        return canonical
    version = classify_version(artifact)
    if version["code"] == "V2_1_BREAKING_CHANGE":
        return [_diagnostic_row("/schema_version", version["code"], version["message"])]
    structural = schema_diagnostics(artifact, _SCHEMA, _ROOT)
    if structural:
        return structural

    artifacts = artifact["artifacts"]
    diagnostics: list[dict[str, str]] = []
    source = artifacts["source"]
    if source["document_id"] != document["document_id"]:
        diagnostics.append(_diagnostic("AUTOMATION_SOURCE_DOCUMENT", "/artifacts/source/document_id"))
    if source["revision"] != document["revision"]:
        diagnostics.append(_diagnostic("AUTOMATION_SOURCE_REVISION", "/artifacts/source/revision"))
    if source["source_digest"] != document_sha256(document):
        diagnostics.append(_diagnostic("AUTOMATION_SOURCE_DIGEST", "/artifacts/source/source_digest"))

    files = artifacts["generated_files"]
    file_map: dict[str, Mapping[str, Any]] = {}
    path_seen: set[str] = set()
    languages: set[str] = set()
    for index, row in enumerate(files):
        file_id, path = row["file_id"], row["path"]
        if file_id in file_map:
            diagnostics.append(_diagnostic("AUTOMATION_DUPLICATE_FILE", _pointer("artifacts", "generated_files", index, "file_id")))
        else:
            file_map[file_id] = row
        path_key = portable_path_key(path)
        if path_key in path_seen:
            diagnostics.append(_diagnostic("AUTOMATION_DUPLICATE_PATH", _pointer("artifacts", "generated_files", index, "path")))
        path_seen.add(path_key)
        if not _portable(path):
            diagnostics.append(_diagnostic("AUTOMATION_PORTABLE_PATH", _pointer("artifacts", "generated_files", index, "path")))
            diagnostics[-1]["message"] += "".join(f": сегмент {segment} — имя устройства Windows" for segment in path.split("/") if _WINDOWS_RESERVED.fullmatch(segment))
        content_digest = "sha256:" + hashlib.sha256(row["content"].encode("utf-8")).hexdigest()
        if row["content_digest"] != content_digest:
            # no command gives this digest, so the refusal names the exact value (as MODEL_INPUTS_MISMATCH does)
            diagnostic = _diagnostic("AUTOMATION_CONTENT_DIGEST", _pointer("artifacts", "generated_files", index, "content_digest"))
            diagnostic["message"] += f": {path} — {content_digest} (SHA-256 UTF-8 байтов content); поставьте это значение в content_digest"
            diagnostics.append(diagnostic)
        if languages and row["language"] not in languages:
            diagnostics.append(_diagnostic("AUTOMATION_MIXED_LANGUAGE", _pointer("artifacts", "generated_files", index, "language")))
        languages.add(row["language"])

    pair_map: dict[tuple[str, str], Mapping[str, Any]] = {}
    locators: dict[str, set[str]] = {}
    for index, row in enumerate(artifacts["generated_symbols"]):
        file_id, symbol_id = row["file_id"], row["symbol_id"]
        base = _pointer("artifacts", "generated_symbols", index)
        if file_id not in file_map:
            diagnostics.append(_diagnostic("AUTOMATION_UNKNOWN_FILE", base + "/file_id"))
        pair = (file_id, symbol_id)
        if pair in pair_map:
            diagnostics.append(_diagnostic("AUTOMATION_DUPLICATE_SYMBOL", base + "/symbol_id"))
        else:
            pair_map[pair] = row
        locator = row["locator"]
        locator_key = json.dumps(locator, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if locator_key in locators.setdefault(file_id, set()):
            diagnostics.append(_diagnostic("AUTOMATION_DUPLICATE_LOCATOR", base + "/locator"))
        locators[file_id].add(locator_key)
        kind = locator["kind"]
        language = file_map.get(file_id, {}).get("language")
        if (kind.startswith("python_") and language != "python") or (kind == "java_class_method" and language != "java"):
            diagnostics.append(_diagnostic("AUTOMATION_LOCATOR_LANGUAGE", base + "/locator/kind"))
        if kind == "python_module_function" and not _python_name(locator["function_name"]):
            diagnostics.append(_diagnostic("AUTOMATION_INVALID_PYTHON_IDENTIFIER", base + "/locator/function_name"))
        elif kind == "python_class_method":
            if not all(_python_name(part) for part in locator["qualified_class_name"].split(".")):
                diagnostics.append(_diagnostic("AUTOMATION_INVALID_PYTHON_IDENTIFIER", base + "/locator/qualified_class_name"))
            if not _python_name(locator["method_name"]):
                diagnostics.append(_diagnostic("AUTOMATION_INVALID_PYTHON_IDENTIFIER", base + "/locator/method_name"))
        elif kind == "java_class_method":
            if not all(_java_name(part) for part in locator["class_fqn"].split(".")):
                diagnostics.append(_diagnostic("AUTOMATION_INVALID_JAVA_IDENTIFIER", base + "/locator/class_fqn"))
            if not _java_name(locator["method_name"]):
                diagnostics.append(_diagnostic("AUTOMATION_INVALID_JAVA_IDENTIFIER", base + "/locator/method_name"))

    cases, steps = _document_index(document)
    # a case with canonical blockers stays manual as a whole; the list is the canon's, the generator repeats it
    blocked_ids = [str(row["case_id"]) for row in blocked_cases(document)]
    excluded_rows = artifacts.get("excluded_cases")
    excluded = {str(row["case_id"]) for row in excluded_rows or []}
    relations = artifacts["implementation_relations"]
    relation_keys: set[tuple[Any, ...]] = set()
    valid_relation_rows: list[tuple[tuple[Any, ...], Mapping[str, Any]]] = []
    target_operations: set[tuple[str, str]] = set()
    target_assertions: set[tuple[str, str, str, str]] = set()
    related_pairs: set[tuple[str, str]] = set()
    setups = {(case["case_id"], item["setup_id"]): (setup_index, item) for case in document["test_cases"] for setup_index, item in enumerate(case.get("setup", []))}
    target_setups: dict[tuple[str, str], int] = {}  # canonical 1.2.0: (case, setup) → the index of its relation
    for index, row in enumerate(relations):
        base = _pointer("artifacts", "implementation_relations", index)
        pair = (row["file_id"], row["symbol_id"])
        row_valid = row["file_id"] in file_map and pair in pair_map
        if row["file_id"] not in file_map:
            diagnostics.append(_diagnostic("AUTOMATION_UNKNOWN_FILE", base + "/file_id"))
        if pair not in pair_map:
            diagnostics.append(_diagnostic("AUTOMATION_UNKNOWN_SYMBOL", base + "/symbol_id"))
        case = cases.get(row["case_id"])
        if case is None:
            diagnostics.append(_diagnostic("AUTOMATION_UNKNOWN_CASE", base + "/case_id"))
            continue
        if row["kind"] == "setup":  # the setup helper of a case: before its steps, in the order of its setup
            setup = setups.get((row["case_id"], row["setup_id"]))
            if setup is None:
                diagnostics.append(_diagnostic("AUTOMATION_UNKNOWN_SETUP", base + "/setup_id"))
                continue
            key = ("setup", row["case_id"], row["setup_id"], None, None, row["file_id"], row["symbol_id"])
            if key in relation_keys:
                diagnostics.append(_diagnostic("AUTOMATION_DUPLICATE_RELATION", base))
                row_valid = False
            relation_keys.add(key)
            if row["case_id"] in excluded:
                diagnostics.append(_diagnostic("AUTOMATION_EXCLUDED_CASE_TARGET", base + "/case_id"))
                row_valid = False
            if row_valid:
                target_setups[(row["case_id"], row["setup_id"])] = index
                related_pairs.add(pair)
                valid_relation_rows.append(((case[0], -1, setup[0], -1, -1, row["file_id"], row["symbol_id"]), row))
            continue
        step_data = steps.get((row["case_id"], row["step_id"]))
        if step_data is None:
            diagnostics.append(_diagnostic("AUTOMATION_UNKNOWN_STEP", base + "/step_id"))
            continue
        step_index, step = step_data
        if step["manual_only"] or step["automation_blockers"]:
            diagnostics.append(_diagnostic("AUTOMATION_NONREADY_TARGET", base + "/step_id"))
            row_valid = False
        elif row["case_id"] in excluded:
            diagnostics.append(_diagnostic("AUTOMATION_EXCLUDED_CASE_TARGET", base + "/case_id"))
            row_valid = False
        expectation_index = assertion_index = -1
        expectation_id = assertion_id = None
        if row["kind"] == "assertion":
            expectation_id, assertion_id = row["expectation_id"], row["assertion_id"]
            expectation = next(((i, item) for i, item in enumerate(step["expectations"]) if item["expectation_id"] == expectation_id), None)
            if expectation is None:
                diagnostics.append(_diagnostic("AUTOMATION_UNKNOWN_EXPECTATION", base + "/expectation_id"))
                continue
            expectation_index, expectation_row = expectation
            assertion = next(((i, item) for i, item in enumerate(expectation_row["assertions"]) if item["assertion_id"] == assertion_id), None)
            if assertion is None:
                diagnostics.append(_diagnostic("AUTOMATION_UNKNOWN_ASSERTION", base + "/assertion_id"))
                continue
            assertion_index = assertion[0]
        key = (row["kind"], row["case_id"], row["step_id"], expectation_id, assertion_id, row["file_id"], row["symbol_id"])
        if key in relation_keys:
            diagnostics.append(_diagnostic("AUTOMATION_DUPLICATE_RELATION", base))
            row_valid = False
        relation_keys.add(key)
        if not row_valid:
            continue
        if row["kind"] == "assertion":
            target_assertions.add((row["case_id"], row["step_id"], expectation_id, assertion_id))
        else:
            target_operations.add((row["case_id"], row["step_id"]))
        related_pairs.add(pair)
        valid_relation_rows.append(((case[0], step_index, 0 if row["kind"] == "operation" else 1, expectation_index, assertion_index, row["file_id"], row["symbol_id"]), row))
    if [row for _, row in valid_relation_rows] != [row for _, row in sorted(valid_relation_rows, key=lambda item: item[0])]:
        diagnostics.append(_diagnostic("AUTOMATION_RELATION_ORDER", "/artifacts/implementation_relations"))
    asserting = {(row["file_id"], row["symbol_id"]) for row in relations if row["kind"] == "assertion"}
    for key, index in sorted(target_setups.items(), key=lambda item: item[1]):  # a setup helper checks nothing: it throws SetupFailed itself
        if (relations[index]["file_id"], relations[index]["symbol_id"]) in asserting:
            diagnostics.append(_diagnostic("AUTOMATION_SETUP_ASSERTED", _pointer("artifacts", "implementation_relations", index)))

    for index, row in enumerate(artifacts["generated_symbols"]):
        if (row["file_id"], row["symbol_id"]) not in related_pairs:
            diagnostics.append(_diagnostic("AUTOMATION_ORPHAN_SYMBOL", _pointer("artifacts", "generated_symbols", index)))
    for index, row in enumerate(files):
        if not any(pair[0] == row["file_id"] for pair in related_pairs):
            diagnostics.append(_diagnostic("AUTOMATION_ORPHAN_FILE", _pointer("artifacts", "generated_files", index)))

    manual_rows = artifacts["manual_dispositions"]
    manual_keys: set[tuple[str, str]] = set()
    manual_order: list[tuple[int, int]] = []
    for index, row in enumerate(manual_rows):
        base = _pointer("artifacts", "manual_dispositions", index)
        key = (row["case_id"], row["step_id"])
        if key in manual_keys:
            diagnostics.append(_diagnostic("AUTOMATION_DUPLICATE_MANUAL_DISPOSITION", base))
        manual_keys.add(key)
        case, step_data = cases.get(row["case_id"]), steps.get(key)
        if case is None or step_data is None:
            diagnostics.append(_diagnostic("AUTOMATION_UNKNOWN_MANUAL_STEP", base + "/step_id"))
            continue
        step_index, step = step_data
        manual_order.append((case[0], step_index))
        if row["case_id"] in excluded:
            diagnostics.append(_diagnostic("AUTOMATION_EXCLUDED_CASE_TARGET", base + "/case_id"))
        elif step["automation_blockers"]:
            diagnostics.append(_diagnostic("AUTOMATION_MANUAL_DISPOSITION_BLOCKED", base))
        elif not step["manual_only"]:
            diagnostics.append(_diagnostic("AUTOMATION_MANUAL_DISPOSITION_READY", base))
    if manual_order != sorted(manual_order):
        diagnostics.append(_diagnostic("AUTOMATION_MANUAL_ORDER", "/artifacts/manual_dispositions"))

    blocked = any(step["automation_blockers"] for _, step in steps.values())
    status = artifacts["automation_status"]
    arrays = ("generated_files", "generated_symbols", "implementation_relations", "manual_dispositions")
    partial = status == "GENERATED" and excluded_rows is not None and bool(blocked_ids)
    blocked_is_the_answer = status == "BLOCKED" and not automatable_cases(document)  # BLOCKED beside a case to automate is the one refusal of ``automation_acceptance`` (BLOCKED_PARTIAL): no second, other advice here
    if excluded_rows is not None:
        listed = [str(row["case_id"]) for row in excluded_rows]
        for index, case_id in enumerate(listed):
            if case_id not in blocked_ids:
                diagnostics.append(_diagnostic("AUTOMATION_EXCLUSION_WITHOUT_BLOCKER", _pointer("artifacts", "excluded_cases", index, "case_id")))
        if [case_id for case_id in listed if case_id in blocked_ids] != [case_id for case_id in blocked_ids if case_id in listed]:
            diagnostics.append(_diagnostic("AUTOMATION_EXCLUSION_ORDER", "/artifacts/excluded_cases"))
        elif len(set(listed)) != len(listed):
            diagnostics.append(_diagnostic("AUTOMATION_EXCLUSION_ORDER", "/artifacts/excluded_cases"))
        if blocked_is_the_answer and listed and blocked_ids:
            diagnostics.append(_diagnostic("AUTOMATION_BLOCKED_CONTENT", "/artifacts/excluded_cases"))
    if partial:
        if set(blocked_ids) == set(cases):  # nothing to exclude from: BLOCKED is the answer, not a list
            diagnostics.append(_diagnostic("AUTOMATION_NOTHING_TO_AUTOMATE", "/artifacts/excluded_cases"))
        else:
            for case_id in blocked_ids:
                if case_id not in excluded:
                    diagnostics.append(_diagnostic("AUTOMATION_EXCLUSION_MISSING", _pointer("test_cases", cases[case_id][0])))
        if artifacts["diagnostics"]:
            diagnostics.append(_diagnostic("AUTOMATION_GENERATED_DIAGNOSTICS", "/artifacts/diagnostics"))
    elif blocked:
        if status != "BLOCKED":
            diagnostics.append({**_diagnostic("AUTOMATION_BLOCKER_REQUIRES_BLOCKED", "/artifacts/automation_status"), "fix": _requires_blocked_fix(document)})
        if blocked_is_the_answer and (not artifacts["diagnostics"] or any(artifacts[name] for name in arrays)):
            diagnostics.append(_diagnostic("AUTOMATION_BLOCKED_CONTENT", "/artifacts"))
    elif status == "BLOCKED":
        diagnostics.append(_diagnostic("AUTOMATION_BLOCKED_WITHOUT_BLOCKER", "/artifacts/automation_status"))
    elif artifacts["diagnostics"]:
        diagnostics.append(_diagnostic("AUTOMATION_GENERATED_DIAGNOSTICS", "/artifacts/diagnostics"))

    if status == "GENERATED" and (not blocked or partial):
        for (case_id, setup_id), (setup_index, _setup) in setups.items():
            if case_id not in excluded and (case_id, setup_id) not in target_setups:
                diagnostics.append(_diagnostic("AUTOMATION_MISSING_SETUP_COVERAGE", _pointer("test_cases", cases[case_id][0], "setup", setup_index)))
        for (case_id, step_id), (step_index, step) in steps.items():
            if case_id in excluded:
                continue
            case_index = cases[case_id][0]
            step_path = _pointer("test_cases", case_index, "steps", step_index)
            if step["manual_only"]:
                if (case_id, step_id) not in manual_keys:
                    diagnostics.append(_diagnostic("AUTOMATION_MISSING_MANUAL_DISPOSITION", step_path))
                continue
            if step["automation_blockers"]:
                continue
            if (case_id, step_id) not in target_operations:
                diagnostics.append(_diagnostic("AUTOMATION_MISSING_OPERATION_COVERAGE", step_path))
            for expectation_index, expectation in enumerate(step["expectations"]):
                for assertion_index, assertion in enumerate(expectation["assertions"]):
                    if (case_id, step_id, expectation["expectation_id"], assertion["assertion_id"]) not in target_assertions:
                        diagnostics.append(_diagnostic("AUTOMATION_MISSING_ASSERTION_COVERAGE", _pointer("test_cases", case_index, "steps", step_index, "expectations", expectation_index, "assertions", assertion_index)))
    return sorted(diagnostics, key=lambda item: (item["path"], item["code"], item["message"]))


def required_symbol_pairs(artifact: Any, document: dict[str, Any]) -> set[tuple[str, str]]:
    """Return required runtime pairs (the tests to run and to find in the reports) or raise an immutable diagnostic error.  A setup helper
    (a ``setup`` relation, canonical 1.2.0) is no test: it is called by the tests, never selected (``-Dtest``) nor awaited in a report."""
    diagnostics = validate_automation_artifact(artifact, document)
    if diagnostics:
        raise AutomationArtifactError(diagnostics)
    return {(row["file_id"], row["symbol_id"]) for row in artifact["artifacts"]["implementation_relations"] if row["kind"] != "setup"}


def review_binding_rows(review: Any, artifact: Any, document: dict[str, Any], host_isolation_receipt: Mapping[str, Any] | None, *, run_root: Path | None = None, attempt_id: str | None = None) -> list[dict[str, str]]:
    """Validate one static review against immutable automation and host evidence (the one check of ``submit`` and of ``materialize``)."""
    version = classify_version(review)
    if version["code"] == "V2_1_BREAKING_CHANGE":
        return [_diagnostic_row("/schema_version", version["code"], version["message"])]
    structural = schema_diagnostics(review, _AUTOTEST_REVIEW_SCHEMA, _ROOT)
    if structural:
        return structural
    automation_rows = validate_automation_artifact(artifact, document)
    if automation_rows:
        return automation_rows
    expected_source = dict(artifact["artifacts"]["source"])
    reviewed = review["artifacts"]["autotest_review"]
    expected_files = [
        {"file_id": row["file_id"], "content_digest": row["content_digest"]}
        for row in artifact["artifacts"]["generated_files"]
    ]
    required_pairs = {(row["file_id"], row["symbol_id"]) for row in artifact["artifacts"]["implementation_relations"]}
    expected_pairs = [
        {"file_id": row["file_id"], "symbol_id": row["symbol_id"]}
        for row in artifact["artifacts"]["generated_symbols"]
        if (row["file_id"], row["symbol_id"]) in required_pairs
    ]
    rows: list[dict[str, str]] = []
    if reviewed["source"] != expected_source:
        rows.append(_diagnostic("AUTOTEST_REVIEW_SOURCE", "/artifacts/autotest_review/source"))
    if reviewed["automation_revision"] != artifact["artifacts"]["automation_revision"]:
        rows.append(_diagnostic("AUTOTEST_REVIEW_REVISION", "/artifacts/autotest_review/automation_revision"))
    if reviewed["automation_sha256"] != automation_sha256(artifact):
        rows.append(_diagnostic("AUTOTEST_REVIEW_AUTOMATION_DIGEST", "/artifacts/autotest_review/automation_sha256"))
    files = [(row["file_id"], row["content_digest"]) for row in reviewed["reviewed_files"]]  # as the pairs: the set, once each; the order guards nothing
    if len(files) != len(expected_files) or set(files) != {(row["file_id"], row["content_digest"]) for row in expected_files}:
        rows.append(_diagnostic("AUTOTEST_REVIEW_FILE_COVERAGE", "/artifacts/autotest_review/reviewed_files"))
    pairs = [(row["file_id"], row["symbol_id"]) for row in reviewed["reviewed_symbol_pairs"]]  # the order guards nothing: the set is the guarantee
    wanted = {(row["file_id"], row["symbol_id"]) for row in expected_pairs}
    if len(pairs) != len(expected_pairs) or set(pairs) != wanted:  # the expected pairs are distinct (the artifact is checked above): the same length and the same set leave no repeat
        rows.append(_diagnostic("AUTOTEST_REVIEW_COVERAGE", "/artifacts/autotest_review/reviewed_symbol_pairs"))
    if reviewed["reviewed_relations_sha256"] != implementation_relations_sha256(artifact["artifacts"]["implementation_relations"]):
        rows.append(_diagnostic("AUTOTEST_REVIEW_RELATION_COVERAGE", "/artifacts/autotest_review/reviewed_relations_sha256"))
    receipt = host_isolation_receipt
    boundary = None
    state = None
    if run_root is not None and isinstance(attempt_id, str):
        try:
            from tools.run_journal import derive_state
            from tools.run_receipts import read_attempt_receipt_with_state as _read_attempt_receipt_with_state  # the owner, taken where it is read
            from tools.run_store import run_root_of as _run_root  # the owner, taken where it is read

            project, root = _run_root(run_root)
            state = derive_state(root)
            kind = f"automation-review-boundary-r{reviewed['automation_revision']}"
            boundary = _read_attempt_receipt_with_state(
                project, root, state, attempt_id, kind, "ARTIFACT_PUBLISHED",
            )["record"]
        except (ValueError, KeyError, TypeError):
            boundary = None
    expected = {
        "automation_digest": automation_sha256(artifact), "automation_revision": reviewed["automation_revision"],
        "reviewer_session_id": reviewed["reviewer_session_id"], "generator_invocation_id": reviewed["generator_invocation_id"],
        "reviewer_invocation_id": reviewed["reviewer_invocation_id"], "role_policy": "autotest-static-reviewer-v1",
    }
    if (
        not isinstance(boundary, Mapping)
        or not isinstance(receipt, Mapping)
        or dict(receipt) != dict(boundary)
        or any(boundary.get(key) != value for key, value in expected.items())
        or not (
            boundary.get("host_isolation", {}).get("fresh_context") is True
            and boundary.get("host_isolation", {}).get("distinct_invocations") is True
            or run_root is not None and _self_review_accepted(run_root)
        )
        or reviewed["host_isolation_sha256"] != boundary.get("digest")
        or boundary.get("effective_canonical_digest") != document_sha256(document)
        or boundary.get("effective_bundle_receipt_digest") != expected_source.get("effective_bundle_receipt_digest")
    ):
        rows.append(_diagnostic("AUTOTEST_REVIEW_ISOLATION", "/artifacts/autotest_review/host_isolation_sha256"))
    if run_root is not None and isinstance(attempt_id, str):
        try:
            from tools.accepted_set import read_effective_canonical_with_state as _read_effective_canonical_with_state

            if state is None:
                raise ValueError("durable review state is unavailable")
            effective = _read_effective_canonical_with_state(project, root, state, attempt_id)
        except (KeyError, TypeError, ValueError):
            effective = None
        if (
            not isinstance(effective, Mapping)
            or effective.get("document") != document
            or effective.get("document_digest") != document_sha256(document)
            or effective.get("effective_bundle_receipt_digest") != expected_source.get("effective_bundle_receipt_digest")
        ):
            rows.append(_diagnostic("AUTOTEST_REVIEW_EFFECTIVE_SELECTION", "/artifacts/autotest_review/source/effective_bundle_receipt_digest"))
    return sorted(rows, key=lambda row: (row["path"], row["code"], row["message"]))


def validate_accepted_autotest_review(review: Any, artifact: Any, document: dict[str, Any], *, host_isolation_receipt: Mapping[str, Any] | None = None, run_root: Path | None = None, attempt_id: str | None = None) -> list[dict[str, str]]:
    """Prove that one accepted static review covers exact automation and host evidence."""
    rows = review_binding_rows(review, artifact, document, host_isolation_receipt, run_root=run_root, attempt_id=attempt_id)
    if rows:
        return rows
    if review["artifacts"]["autotest_review"]["verdict"] != "ПРИНЯТО":
        return [_diagnostic("AUTOTEST_REVIEW_VERDICT", "/artifacts/autotest_review/verdict")]
    return []


def validate_automation_revision_chain(versions: Sequence[Any], reviews: Sequence[Any], document: dict[str, Any], *, host_isolation_receipts: Sequence[Mapping[str, Any]] = (), run_root: Path | None = None, attempt_id: str | None = None, runtime_verdict: str | None = None) -> list[dict[str, str]]:
    """Validate the initial automation and its single, fully bound correction budget."""
    rows: list[dict[str, str]] = []
    if len(versions) > 2:
        rows.append(_diagnostic("AUTOMATION_REVISION_BUDGET", "/versions"))
    if len(reviews) > 2:
        rows.append(_diagnostic("AUTOMATION_REVIEW_BUDGET", "/reviews"))
    if len(versions) != len(reviews) or len(reviews) != len(host_isolation_receipts):
        rows.append(_diagnostic("AUTOMATION_REVIEW_CADENCE", "/reviews"))
    usable = min(len(versions), len(reviews), len(host_isolation_receipts), 2)
    session_ids: set[str] = set()
    reviewer_invocations: set[str] = set()
    for index in range(usable):
        artifact, review, receipt = versions[index], reviews[index], host_isolation_receipts[index]
        artifact_rows = validate_automation_artifact(artifact, document)
        rows.extend(artifact_rows)
        review_rows = review_binding_rows(review, artifact, document, receipt, run_root=run_root, attempt_id=attempt_id)
        rows.extend(review_rows)
        if not isinstance(artifact, Mapping) or not isinstance(review, Mapping) or not isinstance(artifact.get("artifacts"), Mapping) or not isinstance(review.get("artifacts"), Mapping) or not isinstance(review["artifacts"].get("autotest_review"), Mapping):
            continue
        generated = artifact["artifacts"]
        reviewed = review["artifacts"]["autotest_review"]
        if "automation_revision" not in generated or "reviewer_session_id" not in reviewed or "reviewer_invocation_id" not in reviewed:
            continue
        if generated["automation_revision"] != index + 1:
            rows.append(_diagnostic("AUTOMATION_REVISION_BUDGET", _pointer("versions", index, "artifacts", "automation_revision")))
        if reviewed["reviewer_session_id"] in session_ids or reviewed["reviewer_invocation_id"] in reviewer_invocations:
            rows.append(_diagnostic("AUTOTEST_REVIEW_SESSION", _pointer("reviews", index, "artifacts", "autotest_review", "reviewer_session_id")))
        session_ids.add(reviewed["reviewer_session_id"])
        reviewer_invocations.add(reviewed["reviewer_invocation_id"])
        if index == 1:
            previous, previous_review = versions[0], reviews[0]
            if not isinstance(previous, Mapping) or not isinstance(previous_review, Mapping) or not isinstance(previous_review.get("artifacts"), Mapping) or not isinstance(previous_review["artifacts"].get("autotest_review"), Mapping) or "predecessor_automation_sha256" not in generated or "correction_review_sha256" not in generated:
                continue
            if generated["predecessor_automation_sha256"] != automation_sha256(previous):
                rows.append(_diagnostic("AUTOMATION_CORRECTION_PREDECESSOR", _pointer("versions", index, "artifacts", "predecessor_automation_sha256")))
            if generated["correction_review_sha256"] != autotest_review_sha256(previous_review):
                rows.append(_diagnostic("AUTOMATION_CORRECTION_REVIEW", _pointer("versions", index, "artifacts", "correction_review_sha256")))
            if previous_review["artifacts"]["autotest_review"]["verdict"] not in ("AUTO_FIX_APPLIED", "ТРЕБУЕТ ДОРАБОТКИ"):
                rows.append(_diagnostic("AUTOMATION_CORRECTION_VERDICT", _pointer("reviews", 0, "artifacts", "autotest_review", "verdict")))
    return sorted(rows, key=lambda row: (row["path"], row["code"], row["message"]))


def _self_review_accepted(run_root: Path) -> bool:
    from tools.review_ledger import self_review_accepted

    try:
        return self_review_accepted(Path(run_root))
    except (KeyError, TypeError, ValueError):
        return False


# ---- the short form of an answer: what the code knows it lays out itself (C18) -----------------------------------------------------------------
#
# The model writes one row ``case → (file, symbol)`` where the full answer has an operation row and an assertion row for every ready step of the case, and in
# the second revision only the files that changed and the rows of the cases whose method changed; the code gives the full artifact — the one the journal keeps,
# the review binds and every check reads.  An answer in the old form (none of the keys, a row of a step in the second revision) is not touched.

SHORT_KEYS = ("case_symbols", "removed_files")  # the keys of the slot that the artifact does not have
_LISTED = 12  # the cases a refusal names; the rest by their number


def named_cases(ids: Sequence[str]) -> str:
    """The cases a phrase for the model names: the first ``_LISTED`` of them, then how many more."""
    return ", ".join(ids[:_LISTED]) + (f" и ещё {len(ids) - _LISTED}" if len(ids) > _LISTED else "")


def _requires_blocked_fix(document: Mapping[str, Any]) -> str:
    """What to answer instead of GENERATED over a blocker: ``BLOCKED`` only when no case has a step to automate, else GENERATED with the blocked cases excluded (the answer ``BLOCKED_PARTIAL`` refuses)."""
    ready = automatable_cases(document)
    if not ready:
        return "автоматизировать нечего: статус BLOCKED, diagnostics не пуст, четыре массива пусты, excluded_cases не нужен"
    return (f"блокер есть у кейсов {named_cases([str(row['case_id']) for row in blocked_cases(document)])}, а у кейсов {named_cases(ready)} блокера нет и есть шаги, которые можно автоматизировать: "
            "статус GENERATED, кейсы с блокером внеси в artifacts.excluded_cases (в порядке документа), этим кейсам напиши автотесты; BLOCKED — только когда автоматизировать нечего")


class ShortFormError(ValueError):
    """A short form the code cannot lay out: *detail* says what is wrong, *fix* how to say it again."""

    def __init__(self, detail: str, fix: str) -> None:
        super().__init__(detail)
        self.detail, self.fix = detail, fix


_CASE_ROW = '{"case_id": "TC-…", "file_id": "FILE-…", "symbol_id": "SYMBOL-…"}'


def case_symbols_of(relations: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    """The rows ``case → (file, symbol)`` of a full table, in the order the cases and their pairs first stand: what ``expand_short`` builds the table back from."""
    rows: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for row in relations:
        key = (row["case_id"], row["file_id"], row["symbol_id"])
        if row["kind"] != "setup" and key not in seen:
            seen.add(key)
            rows.append({"case_id": key[0], "file_id": key[1], "symbol_id": key[2]})
    return rows


_ROW_IDS = ("setup_id", "step_id", "expectation_id", "assertion_id", "file_id", "symbol_id")  # the ids of a row of ``implementation_relations``: strings where they stand


def _objects(value: Any, name: str, *strings: str, optional: Sequence[str] = ()) -> list[Mapping[str, Any]]:
    """The rows of a table of the answer — objects whose *strings* are strings (and the *optional* ones, where they stand); the place of a row that is not (``name[index]``) is the refusal."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ShortFormError(f"{name}: нужен массив объектов", f"{name} — массив объектов, как в полном ответе")
    for index, row in enumerate(value):
        if not isinstance(row, Mapping):
            raise ShortFormError(f"{name}[{index}]: нужен объект", f"{name}[{index}] — объект, как в полном ответе")
        for key in (*strings, *(key for key in optional if key in row)):
            if not isinstance(row.get(key), str):
                raise ShortFormError(f"{name}[{index}].{key}: нужна строка, дано {json.dumps(row.get(key), ensure_ascii=False)[:60]}", f"{name}[{index}].{key} — id строкой, как в полном ответе")
    return value


def _case_rows(value: Any, cases: Mapping[str, Any]) -> list[Mapping[str, str]]:
    if not isinstance(value, list):
        raise ShortFormError("case_symbols: нужен массив строк", f"по строке на кейс: {_CASE_ROW}")
    rows = []
    for index, row in enumerate(value):
        if not isinstance(row, Mapping) or set(row) != {"case_id", "file_id", "symbol_id"} or not all(isinstance(item, str) for item in row.values()):
            raise ShortFormError(f"case_symbols[{index}]: строка — ровно три строковых поля case_id, file_id, symbol_id, дано {json.dumps(row, ensure_ascii=False)[:120]}",
                                 f"по строке на кейс: {_CASE_ROW}")
        if row["case_id"] not in cases:
            raise ShortFormError(f"case_symbols[{index}]: кейса {row['case_id']} нет в документе", f"case_id — из вида документа, целиком: {_CASE_ROW}")
        rows.append(row)
    return rows


def _built_rows(rows: Sequence[Mapping[str, str]], cases: Mapping[str, Any]) -> list[dict[str, Any]]:
    """For every ready step of the case of a row — its operation and a row for every assertion, all on the (file, symbol) of the row."""
    built = []
    for row in rows:
        pair = {"file_id": row["file_id"], "symbol_id": row["symbol_id"]}
        for step in cases[row["case_id"]]["steps"]:
            if step["manual_only"] or step["automation_blockers"]:
                continue
            built.append({"kind": "operation", "case_id": row["case_id"], "step_id": step["step_id"], **pair})
            built += [{"kind": "assertion", "case_id": row["case_id"], "step_id": step["step_id"], "expectation_id": expectation["expectation_id"],
                       "assertion_id": assertion["assertion_id"], **pair} for expectation in step["expectations"] for assertion in expectation["assertions"]]
    return built


def _relation_key(document: Mapping[str, Any]):
    """The order the check wants the rows in (``validate_automation_artifact``): by case, setups first, then by step, the operation before its assertions."""
    order = {case["case_id"]: (index, {item["setup_id"]: position for position, item in enumerate(case.get("setup", []))},
                               {step["step_id"]: (position, {expectation["expectation_id"]: (at, {assertion["assertion_id"]: place for place, assertion in enumerate(expectation["assertions"])})
                                                              for at, expectation in enumerate(step["expectations"])}) for position, step in enumerate(case["steps"])})
             for index, case in enumerate(document["test_cases"])}
    unknown = (len(order), 0, 0, 0, 0)

    def key(row: Any) -> tuple[Any, ...]:
        found = order.get(row.get("case_id")) if isinstance(row, Mapping) else None
        if found is None:
            return (*unknown, "", "")
        index, setups, steps = found
        where = (str(row.get("file_id")), str(row.get("symbol_id")))
        if row.get("kind") == "setup":
            return (index, -1, setups.get(row.get("setup_id"), len(setups)), -1, -1, *where)
        position, expectations = steps.get(row.get("step_id"), (len(steps), {}))
        if row.get("kind") == "operation":
            return (index, position, 0, -1, -1, *where)
        at, assertions = expectations.get(row.get("expectation_id"), (len(expectations), {}))
        return (index, position, 1, at, assertions.get(row.get("assertion_id"), len(assertions)), *where)

    return key


def _unnamed_cases(document: Mapping[str, Any], named: set[str], excluded: set[str]) -> list[str]:
    """The cases with a ready step that the answer neither names nor excludes (a blocked case outside the exclusions is the check's)."""
    return [case["case_id"] for case in document["test_cases"] if case["case_id"] not in named | excluded
            and any(not step["manual_only"] and not step["automation_blockers"] for step in case["steps"]) and not any(step["automation_blockers"] for step in case["steps"])]


def _blocked(answer: Mapping[str, Any]) -> tuple[Any, list[str]]:
    """A blocked answer has nothing to relate: an empty ``case_symbols`` or ``removed_files`` is no error (the code takes the key out), a row in it is."""
    out = copy.deepcopy(dict(answer))
    for key in SHORT_KEYS:
        if key in out["artifacts"]:
            if out["artifacts"][key] not in ([], None):
                raise ShortFormError(f"{key}: при BLOCKED пуст", f"BLOCKED — без {key}: нечего связывать")
            del out["artifacts"][key]
    return out, []


def _pair_problem(place: str, file_id: str, symbol_id: str, files: set[str], symbols: set[tuple[str, str]], removed: Sequence[str]) -> str | None:
    """What is wrong with the pair a row names, in the words of the row's place: no such file (removed or not there), no such symbol of that file (and where the symbol stands)."""
    if file_id not in files:
        return f"{place}: файл {file_id} " + ("убран в removed_files" if file_id in removed else "не прислан и его нет в r1") + ", выбери файл из generated_files"
    if (file_id, symbol_id) not in symbols:
        elsewhere = sorted(file for file, symbol in symbols if symbol == symbol_id)
        return f"{place}: у файла {file_id} нет символа {symbol_id} в generated_symbols" + (f" (он есть у {', '.join(elsewhere)})" if elsewhere else "")
    return None


def expand_short(answer: Any, document: Mapping[str, Any], predecessor: Any = None, revision: int = 1) -> tuple[Any, list[str]]:
    """The full answer of the short one, and what the code did (the lines ``submit`` prints in ``filled``).

    The short form is ``artifacts.case_symbols`` (a row per case: its operation and assertion rows are built for every ready step), ``artifacts.removed_files`` (second
    revision) and, in the second revision, an answer with no row of a step at all: what the answer leaves out is the first revision's — a file it does not send (with its
    symbols, unless the answer names symbols of that file), a case it does not name (its steps; its setups unless the answer has a setup row of it), a field it does not
    have, an empty ``manual_dispositions`` or ``excluded_cases``.  Anything else — the old form — comes back as it is.

    Raises only ``ShortFormError``, with the place in what the model wrote (``case_symbols[3]``, ``generated_files[0].file_id``, ``removed_files[0]``) — never in the table built here."""
    artifacts = answer.get("artifacts") if isinstance(answer, Mapping) else None
    if not isinstance(artifacts, Mapping):
        return answer, []
    if artifacts.get("automation_status") == "BLOCKED":
        return _blocked(answer)
    short_keys = any(key in artifacts for key in SHORT_KEYS)
    try:
        given = _objects(artifacts.get("implementation_relations"), "implementation_relations")
    except ShortFormError:
        if short_keys:
            raise
        return answer, []  # the old form that the schema refuses in its own words
    bare = not any(row.get("kind") in ("operation", "assertion") for row in given)  # no row of a step: the answer leaves them to the code
    delta = isinstance(predecessor, Mapping) and revision > 1 and bare
    if not delta and not short_keys and not (bare and revision == 1 and artifacts.get("automation_status") == "GENERATED"):
        return answer, []
    prior = predecessor["artifacts"] if isinstance(predecessor, Mapping) and revision > 1 else None
    out = copy.deepcopy(dict(answer))
    art, notes = out["artifacts"], []
    cases = {case["case_id"]: case for case in document["test_cases"]}
    given = _objects(art.get("implementation_relations"), "implementation_relations", "kind", "case_id", optional=_ROW_IDS)
    rows = _case_rows(art.pop("case_symbols"), cases) if "case_symbols" in art else []
    removed = art.pop("removed_files", None) or []
    if not isinstance(removed, list) or not all(isinstance(item, str) for item in removed) or (removed and prior is None):
        raise ShortFormError("removed_files: " + ("в первой ревизии убирать нечего" if prior is None else "нужен массив file_id"), "removed_files — только во второй ревизии, массив file_id файлов первой")
    sent = _objects(art.get("generated_files"), "generated_files", "file_id")
    symbols = _objects(art.get("generated_symbols"), "generated_symbols", "file_id", "symbol_id")
    _objects(art.get("excluded_cases"), "excluded_cases", "case_id")
    if prior is not None:
        taken = {row["file_id"] for row in prior["generated_files"]}
        sent_ids = {row["file_id"] for row in sent}
        for index, file_id in enumerate(removed):
            if file_id not in taken:
                raise ShortFormError(f"removed_files[{index}]: файла {file_id} нет в первой ревизии", "removed_files — file_id файлов первой ревизии")
            if file_id in sent_ids:
                raise ShortFormError(f"removed_files[{index}]: {file_id} назван в removed_files и прислан в generated_files", f"файл либо убран (removed_files), либо прислан (generated_files): оставь {file_id} в одном")
        by_id = {row["file_id"]: row for row in sent}
        art["generated_files"] = [by_id.get(row["file_id"], row) for row in prior["generated_files"] if row["file_id"] not in removed] + [row for row in sent if row["file_id"] not in taken]
        same = [row["file_id"] for row in art["generated_files"] if row["file_id"] in taken and row == next(old for old in prior["generated_files"] if old["file_id"] == row["file_id"])]
        named = {row["file_id"] for row in symbols}
        art["generated_symbols"] = [row for row in prior["generated_symbols"] if row["file_id"] not in named and row["file_id"] not in removed] + symbols
        steps_named = {row["case_id"] for row in rows} | {row["case_id"] for row in given if row["kind"] in ("operation", "assertion")}
        setups_named = {row["case_id"] for row in given if row["kind"] == "setup"}
        carried = [row for row in prior["implementation_relations"] if row["case_id"] not in (setups_named if row["kind"] == "setup" else steps_named)]
        art.setdefault("automation_revision", revision)  # the number is the stage's, never the first revision's
        restored = []
        for key in ("manual_dispositions", "excluded_cases"):  # an empty one is the sample's habit, not a decision: r1's stays
            if not art.get(key) and prior.get(key):
                art[key] = copy.deepcopy(prior[key])
                restored.append(key)
        for key, value in prior.items():  # a field the answer leaves out is the first revision's
            art.setdefault(key, copy.deepcopy(value))
        for key in ("schema_version", "stage"):
            out.setdefault(key, predecessor[key])
        if same:
            notes.append("из r1 без изменений: " + ", ".join(same))
        if restored:
            notes.append("из r1: " + ", ".join(restored))
    else:
        carried = []
        # the first revision: every ready case needs its row (a case the answer does not name is listed, with the row to write)
        missing = _unnamed_cases(document, {row["case_id"] for row in rows} | {row["case_id"] for row in given if row["kind"] in ("operation", "assertion")},
                                 {item["case_id"] for item in _objects(art.get("excluded_cases"), "excluded_cases", "case_id")})
        if missing:
            named = ", ".join(missing[:_LISTED]) + (f" и ещё {len(missing) - _LISTED}" if len(missing) > _LISTED else "")
            raise ShortFormError(f"кейсы без строки в case_symbols: {named}",
                                 f"допиши в artifacts.case_symbols по строке на кейс, например {_CASE_ROW.replace('TC-…', missing[0])}; кейс с блокером внеси в excluded_cases, кейс из одних ручных шагов — в manual_dispositions")
    _check_rows(art, rows, given, carried, removed)
    built = _built_rows(rows, cases)
    table = [*carried, *given, *built]
    art["implementation_relations"] = sorted(table, key=_relation_key(document)) if rows or prior is not None else table
    if built:
        notes.append(f"/artifacts/implementation_relations (из case_symbols: {len(built)} строк)")
    return out, notes


def _check_rows(art: Mapping[str, Any], rows: Sequence[Mapping[str, str]], given: Sequence[Mapping[str, Any]], carried: Sequence[Mapping[str, Any]], removed: Sequence[str]) -> None:
    """The rows the model wrote (``case_symbols``, the rows of ``implementation_relations``) against the files and the symbols the answer has after the merge, and the rows that stay from r1 the
    same: every refusal names the row of the model — the check of the artifact would name the row of the table the code built."""
    files = {row["file_id"] for row in art.get("generated_files") or ()}
    symbols = {(row["file_id"], row["symbol_id"]) for row in art.get("generated_symbols") or ()}
    problems: list[str] = []
    setup_pairs = {(row.get("file_id"), row.get("symbol_id")) for row in (*given, *carried) if row["kind"] == "setup"}
    excluded = {item["case_id"] for item in art.get("excluded_cases") or ()}
    seen: dict[tuple[str, str, str], int] = {}
    for index, row in enumerate(rows):
        place = f"case_symbols[{index}] ({row['case_id']})"
        if problem := _pair_problem(place, row["file_id"], row["symbol_id"], files, symbols, removed):
            problems.append(problem)
        key = (row["case_id"], row["file_id"], row["symbol_id"])
        if key in seen:
            problems.append(f"case_symbols[{index}] повторяет case_symbols[{seen[key]}] ({row['case_id']}): одна строка на кейс и метод")
        seen.setdefault(key, index)
        if row["case_id"] in excluded:
            problems.append(f"{place}: кейс назван в excluded_cases — у него нет строк; убери строку или кейс из excluded_cases (пустой excluded_cases — это r1)")
        if (row["file_id"], row["symbol_id"]) in setup_pairs:
            problems.append(f"{place}: {row['symbol_id']} — помощник подготовки (строка setup), а не тест")
    for index, row in enumerate(given):
        if isinstance(row.get("file_id"), str) and isinstance(row.get("symbol_id"), str) and (problem := _pair_problem(f"implementation_relations[{index}] ({row['case_id']})", row["file_id"], row["symbol_id"], files, symbols, removed)):
            problems.append(problem)
    for file_id in removed:  # the cases r1 keeps on a file that goes: they name no row, so they are told
        left = sorted({row["case_id"] for row in carried if row.get("file_id") == file_id})
        if left:
            problems.append(f"removed_files[{removed.index(file_id)}] {file_id}: на него указывают кейсы {', '.join(left[:_LISTED])} (их строки остались из r1)")
    for case_id in sorted({row["case_id"] for row in carried}):
        for row in carried:
            if row["case_id"] == case_id and row.get("file_id") in files and (row["file_id"], row["symbol_id"]) not in symbols and row["file_id"] not in removed:
                problems.append(f"кейс {case_id} (строки r1) указывает на {row['symbol_id']} файла {row['file_id']}, а присланные generated_symbols этого файла его не называют")
                break
    if problems:
        shown = "; ".join(problems[:6]) + (f"; и ещё {len(problems) - 6}" if len(problems) > 6 else "")
        raise ShortFormError(shown, f"file_id и symbol_id строки case_symbols — из generated_files и generated_symbols ответа (после removed_files); кейс, чьи строки остались из r1, допиши в case_symbols: {_CASE_ROW}; в generated_symbols файла — все его символы")
