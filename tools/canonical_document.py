"""Canonical test-document validation, JSON bytes, and revision identity."""

from __future__ import annotations

import collections
import hashlib
import json
import re
from http import HTTPStatus
from copy import deepcopy
from dataclasses import dataclass
from itertools import islice
from types import MappingProxyType
from pathlib import Path
from typing import Any, Collection, Iterable, Mapping, Sequence

from tools.digests import digest_bytes
from tools.names import one_line
from tools.schema_validation import diagnostic as _diagnostic, schema_diagnostics
from tools.secret_rules import shown_words


_ROOT = Path(__file__).resolve().parents[1]
_CANONICAL_DOCUMENT_SCHEMA = _ROOT / "schemas" / "canonical-test-document.schema.json"


class CanonicalDocumentError(ValueError):
    """Raised when a canonical document is structurally or semantically invalid."""

    def __init__(self, diagnostics: Sequence[dict[str, str]]) -> None:
        rendered = json.dumps(diagnostics, ensure_ascii=False, separators=(",", ":"))
        self.diagnostics = tuple(MappingProxyType(dict(item)) for item in diagnostics)
        super().__init__(rendered)


def _pointer(*parts: object) -> str:
    return "/" + "/".join(str(part).replace("~", "~0").replace("/", "~1") for part in parts)


def _json_type(value: Any) -> dict[str, str]:
    if value is None:
        name = "null"
    elif isinstance(value, bool):
        name = "boolean"
    elif isinstance(value, int):
        name = "integer"
    elif isinstance(value, float):
        name = "number"
    elif isinstance(value, str):
        name = "string"
    elif isinstance(value, list):
        name = "array"
    else:
        name = "object"
    return {"kind": "json", "type": name}


def _compatible(actual: dict[str, Any], expected: dict[str, Any]) -> bool:
    """Return whether an actual descriptor can be used where expected is declared."""
    if actual.get("kind") == expected.get("kind") == "named":
        return actual.get("name") == expected.get("name") and actual.get("representation") == expected.get("representation")
    if actual.get("kind") != "json" or expected.get("kind") != "json":
        return False
    return actual.get("type") == expected.get("type") or (
        actual.get("type") == "integer" and expected.get("type") == "number"
    )


def _storage_equal(actual: dict[str, Any], stored: dict[str, Any]) -> bool:
    """Stored source descriptors are exact, unlike operator numeric compatibility."""
    return actual == stored


def _compact(descriptor: Any) -> str:
    return json.dumps(descriptor, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _representation(descriptor: dict[str, Any]) -> str:
    return descriptor.get("type") if descriptor.get("kind") == "json" else descriptor.get("representation")


def _rfc6901_tokens(pointer: str) -> tuple[str, ...]:
    if pointer == "":
        return ()
    return tuple(part.replace("~1", "/").replace("~0", "~") for part in pointer[1:].split("/"))


_NO_JSON = object()
_MISSING = object()
_HUMAN_PLACEHOLDER = re.compile(r"^<[^<>]+>$")
_SERVICE_EXPECTED = re.compile(
    r"(?:проверено(?:\s+(?:автотестом|автоматически))?|(?:автотест|тест|проверка)\s+(?:успешно\s+)?(?:пройден[ао]?|прош[её]л[ао]?)|успешно|ok|pass(?:ed)?|fail(?:ed)?|—)[.!]?",
    re.I,
)
_HTTP_RESULT = re.compile(r"^(.+?)\n[ \t]*\nHTTP ([1-5]\d\d) ([^\n]+)(?:\n|$)", re.S)


def service_expected(text: str) -> bool:
    """A service mark («успешно», «ok», «—», «проверено автотестом» …) as the whole expected result — not a system result.
    One rule for the canonical validator and the import of ready cases."""
    return _SERVICE_EXPECTED.fullmatch(text.strip()) is not None


# A bracket that opens a line and can open a JSON value: what follows it is the end of the container or the start of a value.  A necessary condition only (the
# parser decides); it spares the parser the lines that cannot be JSON, because a failing parse costs a pass over the text up to its position (the message of
# JSONDecodeError counts the lines) — 300 000 lines of `{x` were 300 000 such passes.  `\s*` after the line start would run over the blank lines: n squared.
_LINE_OPENING_BRACKET = re.compile(r"(?m)^[^\S\n]*([\[{])(?=\s*[\]}\[{\"\-0-9tfnNI])")
_BLANK_TO_THE_END = re.compile(r"\s*\Z")
_CLOSER = {"{": "}", "[": "]"}


def _trailing_block(text: str) -> tuple[int, Any] | None:
    """Where a trailing JSON object/array of a human field begins, and its value; None where the field has none.  Every bracket that opens a line is tried,
    with no copy of the rest of the text; the value must end the text, so a bracket whose closer is not the last character of the text is not tried at all."""
    last = text.rstrip()[-1:]
    decoder = json.JSONDecoder()
    for match in _LINE_OPENING_BRACKET.finditer(text):
        start = match.start(1)
        if _CLOSER[text[start]] != last:
            continue
        try:
            value, end = decoder.raw_decode(text, start)
        except (json.JSONDecodeError, RecursionError):
            continue
        if isinstance(value, (dict, list)) and _BLANK_TO_THE_END.match(text, end):
            return start, value
    return None


def _trailing_json(text: str) -> Any:
    """The value of ``_trailing_block``, else ``_NO_JSON``."""
    block = _trailing_block(text)
    return _NO_JSON if block is None else block[1]


_BODY_LABELS = ("Пример тела:", "Ожидаемое тело:", "Часть ответа:")  # the last one is of our own files (``case_projections._labelled``)


def _scalar_block(text: str) -> tuple[int, Any] | None:
    """Where a response body that is one value begins — the last line, right under a label of the example body — and the value; None where there is none.  An empty
    string is none: an empty body is ``not_exists``."""
    end = len(text.rstrip())
    start = text.rfind("\n", 0, end) + 1
    if not start or text[:start - 1].rpartition("\n")[2].strip() not in _BODY_LABELS:
        return None
    try:
        value = json.loads(text[start:end])
    except (ValueError, RecursionError):
        return None
    return None if isinstance(value, (dict, list)) or value == "" else (start, value)


_BROKEN_BLOCKS_TRIED = 20  # the candidates (from the end) a broken block is looked for among


def _broken_block(text: str) -> tuple[int, int, str] | None:
    """Where the trailing block of a human text — the one ``_trailing_json`` looks for — is there and is not JSON: ``(line, column, the parser's reason)``
    in the text of the field; None where there is no such block (nothing opens a line before the end, or the block parses and something else is wrong).
    The brackets that open a line and close with the last character are tried from the end: a line of prose before the block («[1, 2 и 3] — порядок») is
    not the block, and a value that parses (a «[1]» of the prose, an object inside the block) is passed over."""
    last = text.rstrip()[-1:]
    near = collections.deque((match.start(1) for match in _LINE_OPENING_BRACKET.finditer(text) if _CLOSER[text[match.start(1)]] == last), maxlen=_BROKEN_BLOCKS_TRIED)
    for start in reversed(near):
        try:
            json.JSONDecoder().raw_decode(text, start)
        except json.JSONDecodeError as error:
            return text.count("\n", 0, error.pos) + 1, error.pos - (text.rfind("\n", 0, error.pos) + 1) + 1, error.msg
        except RecursionError:
            return None
    return None


def _broken_note(text: str) -> str:
    """«line L, column C: reason» of ``_broken_block`` for a message, else an empty string."""
    found = _broken_block(text)
    return "" if found is None else f"the trailing block is there but is not valid JSON (line {found[0]}, column {found[1]}: {found[2]}); "


def _json_blocks(text: str):
    """``(start, end)`` of each JSON container that opens a line and is not inside another one, one by one (a caller that needs two stops at two)."""
    decoder, end = json.JSONDecoder(), 0
    for match in _LINE_OPENING_BRACKET.finditer(text):
        if match.start(1) < end:
            continue
        try:
            value, stop = decoder.raw_decode(text, match.start(1))
        except (json.JSONDecodeError, RecursionError):
            continue
        if isinstance(value, (dict, list)):
            end = stop
            yield match.start(1), stop


def _json_value_at(value: Any, tokens: tuple[str, ...]) -> Any:
    current = value
    for token in tokens:
        if isinstance(current, dict) and token in current:
            current = current[token]
        elif isinstance(current, list) and token.isdigit() and int(token) < len(current):
            current = current[int(token)]
        else:
            return _MISSING
    return current


def _json_leaf_tokens(value: Any, tokens: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    if isinstance(value, dict) and value:
        return [leaf for key, item in value.items() for leaf in _json_leaf_tokens(item, (*tokens, key))]
    if isinstance(value, list) and value:
        return [leaf for index, item in enumerate(value) for leaf in _json_leaf_tokens(item, (*tokens, str(index)))]
    return [tokens]


def _rfc6901_from_tokens(tokens: tuple[str, ...]) -> str:
    return "".join("/" + token.replace("~", "~0").replace("/", "~1") for token in tokens)


# RFC 9110 renamed four statuses, and ``HTTPStatus`` took the new names in Python 3.13: every name of them is right on any version.
# The first is the one the code writes itself.
_RENAMED_REASONS = {
    413: ("Request Entity Too Large", "Content Too Large", "Payload Too Large"),
    414: ("Request-URI Too Long", "URI Too Long"),
    416: ("Requested Range Not Satisfiable", "Range Not Satisfiable"),
    422: ("Unprocessable Entity", "Unprocessable Content"),
}


def http_reasons(code: int) -> tuple[str, ...]:
    """The right names of the status *code*, the one the code writes itself first; empty for a status the code does not know."""
    return _RENAMED_REASONS.get(code) or ((HTTPStatus(code).phrase,) if code in HTTPStatus._value2member_map_ else ())


def _http_result_problem(text: str, statuses: list[Any]) -> str | None:
    """Why the text of an expectation whose status is checked does not read «system result, a blank line, HTTP <code> <reason>»; None when it does."""
    status = _HTTP_RESULT.match(text)
    if status is None or not status[1].strip() or any(status[2] != str(value) for value in statuses):
        return "describe the observable system result, then a blank line and the confirmed HTTP status/reason"
    reasons = http_reasons(int(status[2]))
    if reasons and status[3].strip() not in reasons:
        return "HTTP reason must match the confirmed status"
    return None


def _human_http_alignment(step: dict[str, Any], step_path: tuple[object, ...], diagnostics: list[dict[str, str]]) -> None:
    """Keep human request/response JSON a projection of the machine contract."""
    operation = step["operation"]
    if operation is None or operation.get("kind") != "http" or step["manual_only"]:
        return

    body_inputs = [
        (index, item, _rfc6901_tokens(item["target"]["pointer"]))
        for index, item in enumerate(step["inputs"])
        if item["target"]["location"] == "body"
    ]
    request = _trailing_json(step["test_data"])
    inputs_blocked = any(item["field_path"] == "/inputs" for item in step["automation_blockers"])
    if not inputs_blocked:
        if request is _NO_JSON and not body_inputs and step["test_data"] != "Тело запроса отсутствует.":
            diagnostics.append(_diagnostic(_pointer(*step_path, "test_data"), "SEMANTIC_HUMAN_HTTP_REQUEST_FORMAT", "HTTP request requires a full formatted JSON body or exactly «Тело запроса отсутствует.»"))
        elif request is not _NO_JSON and (not step["test_data"].lstrip().startswith(("{", "[")) or (request and not re.search(r"\n[ \t]+\S", step["test_data"]))):
            diagnostics.append(_diagnostic(_pointer(*step_path, "test_data"), "SEMANTIC_HUMAN_HTTP_REQUEST_FORMAT", "HTTP request body must be full JSON with indentation"))
    if body_inputs and request is _NO_JSON and not inputs_blocked:
        diagnostics.append(_diagnostic(
            _pointer(*step_path, "test_data"),
            "SEMANTIC_HUMAN_BODY_MISSING",
            _broken_note(step["test_data"]) + "structured body inputs require one trailing human JSON request body",
        ))
    elif request is not _NO_JSON and not inputs_blocked:
        missing = [
            _rfc6901_from_tokens(leaf)
            for leaf in _json_leaf_tokens(request)
            if not any(tokens == leaf[:len(tokens)] for _, _, tokens in body_inputs)
        ]
        if missing:
            diagnostics.append(_diagnostic(
                _pointer(*step_path, "test_data"),
                "SEMANTIC_HUMAN_BODY_UNBOUND",
                "human request JSON fields lack structured body inputs: " + ", ".join(missing),
            ))
        for input_index, binding, tokens in body_inputs:
            rendered = _json_value_at(request, tokens)
            if rendered is _MISSING:
                diagnostics.append(_diagnostic(
                    _pointer(*step_path, "inputs", input_index, "target", "pointer"),
                    "SEMANTIC_HUMAN_BODY_BINDING_MISSING",
                    "structured body input is absent from the human request JSON",
                ))
            elif binding["source"]["kind"] == "literal" and rendered != binding["source"]["value"]:
                diagnostics.append(_diagnostic(
                    _pointer(*step_path, "test_data"),
                    "SEMANTIC_HUMAN_BODY_LITERAL_MISMATCH",
                    f"human request JSON does not match literal body input at {_rfc6901_from_tokens(tokens)}",
                ))
            elif binding["source"]["kind"] != "literal":
                semantic_type = binding["semantic_type"]
                opaque_container = isinstance(rendered, (dict, list)) or (
                    semantic_type.get("kind") == "json"
                    and semantic_type.get("type") in {"object", "array"}
                )
                if opaque_container:
                    diagnostics.append(_diagnostic(
                        _pointer(*step_path, "inputs", input_index, "source"),
                        "SEMANTIC_HUMAN_BODY_OPAQUE_CONTAINER",
                        "a non-literal container cannot own concrete human JSON leaves; bind its leaves or block unresolved inputs",
                    ))
                elif not (isinstance(rendered, str) and _HUMAN_PLACEHOLDER.fullmatch(rendered)):
                    diagnostics.append(_diagnostic(
                        _pointer(*step_path, "test_data"),
                        "SEMANTIC_HUMAN_BODY_DYNAMIC_LITERAL",
                        f"non-literal body input must render a human placeholder at {_rfc6901_from_tokens(tokens)}",
                    ))

    for expectation_index, expectation in enumerate(step["expectations"]):
        known_statuses = [
            assertion["expected"]["value"] for assertion in expectation["assertions"]
            if assertion["actual"]["kind"] == "http_status" and assertion["operator"] == "equals"
            and assertion.get("expected", {}).get("kind") == "literal"
        ]
        if known_statuses and (problem := _http_result_problem(expectation["text"], known_statuses)):
            diagnostics.append(_diagnostic(_pointer(*step_path, "expectations", expectation_index, "text"), "SEMANTIC_HUMAN_HTTP_RESULT_FORMAT", problem))
        body_assertions = [
            assertion for assertion in expectation["assertions"]
            if assertion["actual"]["kind"] == "http_body"
        ]
        if not body_assertions:
            continue
        response = _trailing_json(expectation["text"])
        scalar = _scalar_block(expectation["text"]) if response is _NO_JSON else None
        if scalar is not None:
            response = scalar[1]
        if response is _NO_JSON:
            if any(assertion["operator"] != "not_exists" for assertion in body_assertions):
                diagnostics.append(_diagnostic(
                    _pointer(*step_path, "expectations", expectation_index, "text"),
                    "SEMANTIC_HUMAN_EXPECTATION_BODY_MISSING",
                    _broken_note(expectation["text"]) + "HTTP body assertions require one trailing human JSON response template",
                ))
            continue
        blocks = len(list(islice(_json_blocks(expectation["text"]), 2))) + (scalar is not None and sum(line.strip() in _BODY_LABELS for line in expectation["text"].split("\n")))
        if blocks > 1:  # the check reads the last one; the one before it would be read by nobody and could say anything
            diagnostics.append(_diagnostic(
                _pointer(*step_path, "expectations", expectation_index, "text"),
                "SEMANTIC_HUMAN_EXPECTATION_BODY_DUPLICATE",
                "an HTTP expectation holds one JSON block, the response template; the text has more",
            ))
        valued = [_rfc6901_tokens(item["actual"]["pointer"]) for item in body_assertions if item["operator"] == "equals" and item.get("expected", {}).get("kind") == "literal"]
        for assertion in body_assertions:
            tokens = _rfc6901_tokens(assertion["actual"]["pointer"])
            rendered = _json_value_at(response, tokens)
            operator = assertion["operator"]
            if operator == "not_exists":
                if rendered is not _MISSING:
                    diagnostics.append(_diagnostic(
                        _pointer(*step_path, "expectations", expectation_index, "text"),
                        "SEMANTIC_HUMAN_EXPECTATION_UNEXPECTED_FIELD",
                        f"response template includes a field asserted absent at {_rfc6901_from_tokens(tokens)}",
                    ))
                continue
            if rendered is _MISSING:
                diagnostics.append(_diagnostic(
                    _pointer(*step_path, "expectations", expectation_index, "text"),
                    "SEMANTIC_HUMAN_EXPECTATION_FIELD_MISSING",
                    f"response template omits asserted field at {_rfc6901_from_tokens(tokens)}",
                ))
            elif operator == "exists" and tokens and not isinstance(rendered, (dict, list)) and not (
                isinstance(rendered, str) and _HUMAN_PLACEHOLDER.fullmatch(rendered)
            ) and not any(tokens[:len(held)] == held for held in valued):  # «the field is there» and «it equals null»: the value is the other check's, not invented
                diagnostics.append(_diagnostic(
                    _pointer(*step_path, "expectations", expectation_index, "text"),
                    "SEMANTIC_HUMAN_EXPECTATION_PLACEHOLDER",
                    "exists assertion must render a human placeholder, not an invented concrete value",
                ))
            elif operator == "equals" and assertion.get("expected", {}).get("kind") == "literal" and rendered != assertion["expected"]["value"]:
                diagnostics.append(_diagnostic(
                    _pointer(*step_path, "expectations", expectation_index, "text"),
                    "SEMANTIC_HUMAN_EXPECTATION_LITERAL_MISMATCH",
                    f"response template does not match literal assertion at {_rfc6901_from_tokens(tokens)}",
                ))


def unheld_root_literals(cases: list[dict[str, Any]], written: Collection[str]) -> list[tuple[str, str]]:
    """``(path, message)`` of each HTTP expectation of the cases *written* whose example body does not hold the literal of a ``contains`` check of the root.
    For a new answer of the model alone, no rule of ``validate_canonical_document``: a set accepted before is read as it was."""
    rows: list[tuple[str, str]] = []
    for case_index, case in enumerate(cases):
        if case.get("case_id") not in written:
            continue
        for step_index, step in enumerate(case["steps"]):
            if step["manual_only"] or (step["operation"] or {}).get("kind") != "http":
                continue
            for index, expectation in enumerate(step["expectations"]):
                literals = [item["expected"].get("value") for item in expectation["assertions"] if item["actual"]["kind"] == "http_body" and item["actual"]["pointer"] == ""
                            and item["operator"] == "contains" and item.get("expected", {}).get("kind") == "literal"]
                response = _trailing_json(expectation["text"])
                if response is _NO_JSON:
                    scalar = _scalar_block(expectation["text"])
                    if scalar is None:  # no body at all is SEMANTIC_HUMAN_EXPECTATION_BODY_MISSING
                        continue
                    response = scalar[1]
                if any(isinstance(literal, str) and literal and not (isinstance(response, str) and literal in response) for literal in literals):
                    rows.append((_pointer("test_cases", case_index, "steps", step_index, "expectations", index, "text"),
                                 "the response example must be a string that holds the literal of every contains check of the body root"))
    return rows


def shown_setup_handles(cases: list[dict[str, Any]], written: Collection[str]) -> list[tuple[str, str]]:
    """``(path, message)`` of each text of the cases *written* that shows the handle of a secret only a setup uses (that of a step is refused by ``validate_canonical_document``).
    For a new answer of the model alone, as ``unheld_root_literals``."""
    handles = frozenset(item["source"]["handle"] for case in cases for setup in case.get("setup", []) for item in setup["inputs"] if item["source"]["kind"] == "secret_handle")
    rows: list[dict[str, str]] = []
    for case_index, case in enumerate(cases):
        if case.get("case_id") in written:
            _secret_handle_hygiene(case, case_index, handles - _secret_handles({"test_cases": cases}), rows)
    return [(row["path"], row["message"]) for row in rows]


_BLOCKER_PATHS = MappingProxyType({
    "UNRESOLVED_OPERATION": frozenset({"/operation"}),
    "UNSUPPORTED_AUTOMATION_CAPABILITY": frozenset({"/operation"}),
    "UNRESOLVED_INPUT_BINDING": frozenset({"/inputs"}),
    "UNRESOLVED_OUTPUT_BINDING": frozenset({"/outputs"}),
    "UNRESOLVED_ASSERTION": frozenset(),
    "UNSUPPORTED_ASSERTION_DIALECT": frozenset(),
    "UNCONFIRMED_TYPE": frozenset({"/inputs", "/outputs"}),
})
_VALUE_SOURCE_KINDS = frozenset({"literal", "step_output", "setup_output", "fixture", "environment", "secret_handle"})
_SETUP_POSITION = -10**6  # 1.2.0: the place of setup i among the steps of its case — before the first step, in its own order


@dataclass(frozen=True)
class _CaseIndex:
    steps: MappingProxyType
    outputs: MappingProxyType
    setups: MappingProxyType
    setup_outputs: MappingProxyType


@dataclass(frozen=True)
class _DocumentIndex:
    requirements: MappingProxyType
    capabilities: MappingProxyType
    cases: tuple[dict[str, Any], ...]
    case_indexes: tuple[_CaseIndex, ...]


def _unique_items(items: list[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    counts: dict[str, int] = {}
    for item in items:
        counts[item[key]] = counts.get(item[key], 0) + 1
    return {item[key]: item for item in items if counts[item[key]] == 1}


def _duplicate_ids(items: list[dict[str, Any]], key: str, path: tuple[object, ...], diagnostics: list[dict[str, str]]) -> None:
    seen: set[str] = set()
    for index, item in enumerate(items):
        value = item[key]
        if value in seen:
            diagnostics.append(_diagnostic(_pointer(*path, index, key), "SEMANTIC_DUPLICATE_ID", f"duplicate {key}: {value}"))
        seen.add(value)


def _build_index(document: dict[str, Any], diagnostics: list[dict[str, str]]) -> _DocumentIndex:
    capabilities, requirements, cases = document["operation_capabilities"], document["requirements"], document["test_cases"]
    _duplicate_ids(capabilities, "capability_id", ("operation_capabilities",), diagnostics)
    _duplicate_ids(requirements, "requirement_id", ("requirements",), diagnostics)
    _duplicate_ids(cases, "case_id", ("test_cases",), diagnostics)
    capability_actions: set[tuple[str, str]] = set()
    global_steps: set[str] = set()
    global_expectations: set[str] = set()
    global_assertions: set[str] = set()
    global_setups: set[str] = set()
    case_indexes: list[_CaseIndex] = []
    for cap_index, capability in enumerate(capabilities):
        pair = (capability["adapter"], capability["action"])
        if pair in capability_actions:
            diagnostics.append(_diagnostic(_pointer("operation_capabilities", cap_index), "SEMANTIC_DUPLICATE_CAPABILITY_ACTION", "adapter/action pair must be unique"))
        capability_actions.add(pair)
        for role in ("arguments", "results"):
            _duplicate_ids(capability[role], "name", ("operation_capabilities", cap_index, role), diagnostics)
    for case_index, case in enumerate(cases):
        steps = case["steps"]
        _duplicate_ids(steps, "step_id", ("test_cases", case_index, "steps"), diagnostics)
        for step_index, step in enumerate(steps):
            step_path = ("test_cases", case_index, "steps", step_index)
            if step["step_id"] in global_steps:
                diagnostics.append(_diagnostic(_pointer(*step_path, "step_id"), "SEMANTIC_DUPLICATE_ID", "step_id must be document-global"))
            global_steps.add(step["step_id"])
            _duplicate_ids(step["inputs"], "input_id", (*step_path, "inputs"), diagnostics)
            _duplicate_ids(step["outputs"], "output_id", (*step_path, "outputs"), diagnostics)
            _duplicate_ids(step["automation_blockers"], "blocker_id", (*step_path, "automation_blockers"), diagnostics)
            _duplicate_ids(step["expectations"], "expectation_id", (*step_path, "expectations"), diagnostics)
            for expectation_index, expectation in enumerate(step["expectations"]):
                expectation_path = (*step_path, "expectations", expectation_index)
                if expectation["expectation_id"] in global_expectations:
                    diagnostics.append(_diagnostic(_pointer(*expectation_path, "expectation_id"), "SEMANTIC_DUPLICATE_ID", "expectation_id must be document-global"))
                global_expectations.add(expectation["expectation_id"])
                _duplicate_ids(expectation["assertions"], "assertion_id", (*expectation_path, "assertions"), diagnostics)
                for assertion_index, assertion in enumerate(expectation["assertions"]):
                    if assertion["assertion_id"] in global_assertions:
                        diagnostics.append(_diagnostic(_pointer(*expectation_path, "assertions", assertion_index, "assertion_id"), "SEMANTIC_DUPLICATE_ID", "assertion_id must be document-global"))
                    global_assertions.add(assertion["assertion_id"])
        unique_steps = _unique_items(steps, "step_id")
        outputs = {
            step_id: MappingProxyType(_unique_items(step["outputs"], "output_id"))
            for step_id, step in unique_steps.items()
        }
        indexed_steps = {
            step["step_id"]: (step_index, step)
            for step_index, step in enumerate(steps)
            if step["step_id"] in unique_steps and unique_steps[step["step_id"]] is step
        }
        setups = case.get("setup", [])
        _duplicate_ids(setups, "setup_id", ("test_cases", case_index, "setup"), diagnostics)
        for setup_index, setup in enumerate(setups):
            setup_path = ("test_cases", case_index, "setup", setup_index)
            if setup["setup_id"] in global_setups:
                diagnostics.append(_diagnostic(_pointer(*setup_path, "setup_id"), "SEMANTIC_DUPLICATE_ID", "setup_id must be document-global"))
            global_setups.add(setup["setup_id"])
            _duplicate_ids(setup["inputs"], "input_id", (*setup_path, "inputs"), diagnostics)
            _duplicate_ids(setup["outputs"], "output_id", (*setup_path, "outputs"), diagnostics)
        unique_setups = _unique_items(setups, "setup_id")
        indexed_setups = {item["setup_id"]: (setup_index, item) for setup_index, item in enumerate(setups) if unique_setups.get(item["setup_id"]) is item}
        setup_outputs = {setup_id: MappingProxyType(_unique_items(item["outputs"], "output_id")) for setup_id, item in unique_setups.items()}
        case_indexes.append(_CaseIndex(MappingProxyType(indexed_steps), MappingProxyType(outputs), MappingProxyType(indexed_setups), MappingProxyType(setup_outputs)))
    return _DocumentIndex(MappingProxyType(_unique_items(requirements, "requirement_id")), MappingProxyType(_unique_items(capabilities, "capability_id")), tuple(cases), tuple(case_indexes))


def _requirement_coverage(index: _DocumentIndex, document: dict[str, Any], diagnostics: list[dict[str, str]]) -> None:
    for case_index, case in enumerate(index.cases):
        requirement_ids = case["requirement_ids"]
        expected = [item["requirement_id"] for item in document["requirements"] if item["requirement_id"] in requirement_ids]
        if requirement_ids != expected:
            diagnostics.append(_diagnostic(_pointer("test_cases", case_index, "requirement_ids"), "CANONICAL_REQUIREMENT_ID_ORDER", "requirement_ids must follow referenced requirement display_order"))
        for requirement_index, requirement_id in enumerate(requirement_ids):
            if requirement_id not in index.requirements:
                diagnostics.append(_diagnostic(_pointer("test_cases", case_index, "requirement_ids", requirement_index), "SEMANTIC_UNKNOWN_REQUIREMENT", f"unknown requirement_id: {requirement_id}"))
    listed = document.get(WITHOUT_CASE) or []  # asked about, so without a case; a requirement that has one, or is not of the document, is no such
    cited = {requirement_id for case in index.cases for requirement_id in case["requirement_ids"]}
    for place, requirement_id in enumerate(listed):
        if requirement_id not in index.requirements or requirement_id in cited:
            diagnostics.append(_diagnostic(_pointer(WITHOUT_CASE, place), "SEMANTIC_UNCOVERED_REQUIREMENT", "a requirement listed as without a case is one of the document that no case cites"))
    if len(listed) > without_case_limit(len(document["source_requirements"])):
        diagnostics.append(_diagnostic(_pointer(WITHOUT_CASE), "SEMANTIC_WITHOUT_CASE_SHARE", "too many requirements without a case: at most a fifth of the source requirements of the document"))
    # a subtraction successor (revision >= 2 with a parent) may leave requirements without a case: r1 was fully covered, so they are its gaps
    for requirement_index in [] if document["revision"] >= 2 and document["parent_sha256"] is not None else uncovered_requirements(document["requirements"], index.cases):
        if document["requirements"][requirement_index]["requirement_id"] in index.requirements and document["requirements"][requirement_index]["requirement_id"] not in listed:
            diagnostics.append(_diagnostic(_pointer("requirements", requirement_index, "requirement_id"), "SEMANTIC_UNCOVERED_REQUIREMENT", "every requirement must be covered by a test case"))


def uncovered_requirements(requirements: Sequence[Mapping[str, Any]], cases: Sequence[Mapping[str, Any]]) -> list[int]:
    """The indexes of requirements no case references — the one coverage rule of assemble and of one batch fragment."""
    covered = {requirement_id for case in cases for requirement_id in case.get("requirement_ids") or ()}
    return [index for index, requirement in enumerate(requirements) if requirement.get("requirement_id") not in covered]


# the field of a document the code alone writes: the requirements that have no case and wait for the analyst's answer (``asked_without_case``)
WITHOUT_CASE = "requirements_without_case"
BASE_CASES = "base_cases"  # written by the code into a complement: the cases taken whole from the accepted set of another run


def asked_without_case(requirements: Sequence[Mapping[str, Any]], cases: Sequence[Mapping[str, Any]], questions: Iterable[Any]) -> list[str]:
    """The requirements of a batch that need no case: none has one, and a question of the generator is about it alone and has three words or more (the code does not judge what
    they say: the reviewer does).  One decision for the check of a batch and for the document: in their order."""
    missing = {requirements[index].get("requirement_id") for index in uncovered_requirements(requirements, cases)}
    asked = {row["requirement_ids"][0] for row in questions or () if isinstance(row, Mapping) and len(row.get("requirement_ids") or ()) == 1 and len(str(row.get("question") or "").split()) >= 3}
    return [requirement["requirement_id"] for requirement in requirements if requirement.get("requirement_id") in missing & asked]


_SECTION_NUMBER = re.compile(r"\s*(\d+(?:\.\d+)*)")  # the number a requirement's words begin with («4.3.4»)


def section_number(text: Any) -> str | None:
    """The number of the section the words of a requirement begin with; None where they begin with no number."""
    found = _SECTION_NUMBER.match(str(text))
    return found.group(1) if found else None


_PLACE = re.compile(r"(.+?):(\d+)")  # «path:line», the first words of a provenance


def awaiting_rows(document: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The requirements of a document without a case that wait for the analyst's answer: each by its id, by the source requirement it comes from and by its number there —
    where the document numbers nothing, by its line."""
    texts = {row["source_requirement_id"]: row["text"] for row in document.get("source_requirements") or []}
    owner = {requirement_id: mapping["source_requirement_id"] for mapping in document.get("source_to_canonical_mappings") or [] for requirement_id in mapping["canonical_requirement_ids"]}
    lines = {row["requirement_id"]: next((found for item in row.get("provenance") or () if (found := _PLACE.match(str(item)))), None) for row in document.get("requirements") or [] if "requirement_id" in row}

    def row(item: str) -> dict[str, Any]:
        number, line = section_number(texts.get(owner.get(item), "")), lines.get(item)
        return {"requirement": item, "source": owner.get(item), "number": number, **({"line": int(line.group(2)), "file": line.group(1).rsplit("/", 1)[-1]} if number is None and line else {})}

    return [row(item) for item in document.get(WITHOUT_CASE) or []]


def awaiting_said(rows: Sequence[Mapping[str, Any]]) -> str:
    """The requirements of ``awaiting_rows`` as a person reads them: «п. 4.3» where the document numbers them, else the line it stands on, else the id; every one of them by its name."""
    return ", ".join(dict.fromkeys(f"п. {row['number']}" if row.get("number") else f"строка {row['line']} ({row['file']})" if row.get("line") else str(row["requirement"]) for row in rows))


DISPUTE_WORDS = 300  # the length of the words of a reviewer beside one requirement


def dispute_words(findings: Iterable[Mapping[str, Any]]) -> str:
    """The words of the reviewer about one requirement as a person reads them: a model's text, so one visible line, no word the rule of the secrets reads as one, cut at ``DISPUTE_WORDS``."""
    said = "; ".join(shown_words(one_line(finding.get("message", ""))) for finding in findings)  # the rule reads the whole line, the cut comes after it
    return said if len(said) <= DISPUTE_WORDS else said[:DISPUTE_WORDS - 1] + "…"


def without_case_limit(source_requirements: int) -> int:
    """How many requirements of a document may stand without a case: a fifth of its source requirements, rounded down."""
    return source_requirements // 5


OWN_NUMBER = "\ue002"  # stands for the own number of a case where the cases of a group are compared and where their one section is built
_WORD_BEFORE = re.compile(r"(?:[^\W\d_]\w*|>)[ _/-]?«?\Z")  # a number after a word or «<метка прогона>» is the tag of a case, after digits and signs — a value


def own_number(case: Mapping[str, Any]) -> str | None:
    """The number of a case by its ``case_id``, three digits or more; None where it has none."""
    tail = case["case_id"].rsplit("-", 1)[-1]
    return tail if tail.isdigit() and len(tail) >= 3 else None


def own_marked(value: Any, number: str) -> Any:
    """*value* with the own *number* of its case, where it is glued to a word, replaced by ``OWN_NUMBER``; strings at any depth."""
    if isinstance(value, str):
        return re.sub(rf"(?<!\d){number}(?!\d)", lambda found: OWN_NUMBER if _WORD_BEFORE.search(value[max(0, found.start() - 40):found.start()]) else number, value)
    if isinstance(value, dict):
        return {key: own_marked(item, number) for key, item in value.items()}
    return [own_marked(item, number) for item in value] if isinstance(value, list) else value


def _preconditions_without_own_number(case: Mapping[str, Any]) -> Any:
    """The preconditions of a case with its own number marked; None where it has no number of its own."""
    number = own_number(case)
    return own_marked(case.get("preconditions"), number) if number else None


_GROUP_FREE_CASE_FIELDS = frozenset({"case_id", "display_order", "title", "objective", "design_refs", "param_group"})
_GROUP_IMPORTED_CASE_FIELDS = frozenset({"management", "priority", "preconditions"})  # an imported case has its own, as its CSV row has them: the Key, the folder, the labels, the priority


def _group_value(value: dict[str, Any], positions: dict[str, int]) -> dict[str, Any]:
    """A value source or expected value as the group compares it: a literal without its value and a regex without its pattern (both are what the variant expects),
    a step by its position."""
    if value["kind"] == "literal":
        return {"kind": "literal"}
    if value["kind"] == "regex":
        return {key: item for key, item in value.items() if key != "pattern"}
    if value["kind"] == "step_output":
        return {**value, "step_id": positions.get(value["step_id"], value["step_id"])}
    if value["kind"] == "setup_output":
        return {**value, "setup_id": positions.get(value["setup_id"], value["setup_id"])}
    return value


def _group_input(item: dict[str, Any], positions: dict[str, int]) -> dict[str, Any]:
    """An input as the group compares it: its source by ``_group_value``; of a literal also without ``semantic_type`` — the type of a
    literal is the type of its value (SEMANTIC_TYPE_MISMATCH binds the two in each case), and the value is what the variants differ in:
    «null» and «""» of one parameter are one group, not a loop of two fixes that pull apart (campaign v0.8 C1)."""
    left = {"input_id", "semantic_type"} if item["source"]["kind"] == "literal" else {"input_id"}
    return {**{key: value for key, value in item.items() if key not in left}, "source": _group_value(item["source"], positions)}


def _group_shape(case: dict[str, Any], imported: bool = False) -> dict[str, Any]:
    """The case without what its variants may differ in — literal values, human texts and document-global ids; of a group with an imported case also the fields each such case has of its own."""
    positions = {step["step_id"]: index for index, step in enumerate(case["steps"])}
    positions.update({item["setup_id"]: index for index, item in enumerate(case.get("setup", []))})
    steps = []
    for step in case["steps"]:
        shape = {key: value for key, value in step.items() if key not in {"step_id", "action", "test_data"}}
        shape["inputs"] = [_group_input(item, positions) for item in step["inputs"]]
        shape["automation_blockers"] = [{key: value for key, value in item.items() if key != "blocker_id"} for item in step["automation_blockers"]]
        # step references inside a case: input sources, assertion actual and expected (exists/not_exists has no expected)
        shape["expectations"] = [{"display_order": expectation["display_order"], "assertions": [
            {**{key: value for key, value in assertion.items() if key != "assertion_id"},
             **{key: _group_value(assertion[key], positions) for key in ("actual", "expected") if key in assertion}}
            for assertion in expectation["assertions"]]} for expectation in step["expectations"]]
        steps.append(shape)
    free = _GROUP_FREE_CASE_FIELDS | _GROUP_IMPORTED_CASE_FIELDS if imported else _GROUP_FREE_CASE_FIELDS
    shape = {**{key: value for key, value in case.items() if key not in free}, "steps": steps}
    if "setup" in case:  # 1.2.0: the setup of the members is one — the same operations, its ids and literal values aside
        shape["setup"] = [{**{key: value for key, value in item.items() if key != "setup_id"},
                           "inputs": [_group_input(row, positions) for row in item["inputs"]]}
                          for item in case["setup"]]
    return shape


def _first_difference(left: Any, right: Any, path: tuple[object, ...] = ()) -> tuple[object, ...] | None:
    if isinstance(left, dict) and isinstance(right, dict):
        for key in sorted(set(left) | set(right)):
            if key not in left or key not in right:
                return (*path, key)
            found = _first_difference(left[key], right[key], (*path, key))
            if found is not None:
                return found
        return None
    if isinstance(left, list) and isinstance(right, list):
        for index, (one, other) in enumerate(zip(left, right)):
            found = _first_difference(one, other, (*path, index))
            if found is not None:
                return found
        return None if len(left) == len(right) else (*path, min(len(left), len(right)))
    return None if type(left) is type(right) and left == right else path


def _design_variants(cases: list[dict[str, Any]]) -> tuple[list[str], list[dict[str, tuple[str, ...]]]]:
    """The design parameters whose references differ between the cases, and each case's references by parameter."""
    refs = []
    for case in cases:
        own: dict[str, list[str]] = {}
        for ref in case.get("design_refs", []):
            own.setdefault(ref["parameter"], []).append(json.dumps(ref, sort_keys=True, ensure_ascii=False))
        refs.append({parameter: tuple(sorted(items)) for parameter, items in own.items()})
    parameters = sorted({parameter for own in refs for parameter in own})
    varying = [parameter for parameter in parameters if len({own.get(parameter) for own in refs}) > 1]
    return varying, refs


def _group_members(document: dict[str, Any]) -> dict[str, list[tuple[int, dict[str, Any]]]]:
    members: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for case_index, case in sorted(enumerate(document["test_cases"]), key=lambda item: item[1]["display_order"]):
        if "param_group" in case:
            members.setdefault(case["param_group"], []).append((case_index, case))
    return members


def _design_parameter(document: dict[str, Any], case: dict[str, Any], parameter_id: str) -> dict[str, Any] | None:
    for requirement in document["requirements"]:
        if requirement["requirement_id"] in case["requirement_ids"]:
            for parameter in requirement.get("design", {}).get("parameters", []):
                if parameter["id"] == parameter_id:
                    return parameter
    return None


def _param_group_diagnostics(document: dict[str, Any], diagnostics: list[dict[str, str]]) -> None:
    """Cases of one ``param_group`` are the variants of one design parameter and differ only in values.

    The generator declares the group; the code guesses nothing — it compares each case with the first one of the group
    (all but literal values, patterns, human texts, ids and the own number of a case in its preconditions) and checks through ``design_refs`` that exactly one declared design
    parameter varies, a different variant in every case. Each case still passes every other check on its own.
    """
    for group_id, members in _group_members(document).items():
        first_index, first = members[0]
        if len(members) < 2:
            diagnostics.append(_diagnostic(_pointer("test_cases", first_index, "param_group"), "SEMANTIC_PARAM_GROUP_SINGLE", f"{group_id}: a group needs at least two cases"))
            continue
        imported = any(((case.get("management") or {}).get("external_keys") or {}).get("zephyr_scale") for _, case in members)
        shape, unnumbered = _group_shape(first, imported), _preconditions_without_own_number(first)
        for case_index, case in members[1:]:
            other = _group_shape(case, imported)
            if "preconditions" in other and unnumbered is not None and _preconditions_without_own_number(case) == unnumbered:
                other["preconditions"] = shape["preconditions"]  # they differ by the own number of each case alone, which is no difference of a group
            found = _first_difference(shape, other)
            if found is not None:
                diagnostics.append(_diagnostic(_pointer("test_cases", case_index, *found), "SEMANTIC_PARAM_GROUP_MISMATCH",
                                               f"{group_id}: {case['case_id']} differs from {first['case_id']} beyond the values of its variant"))
        varying, refs = _design_variants([case for _, case in members])
        path = _pointer("test_cases", first_index, "design_refs")
        if len(varying) != 1:
            diagnostics.append(_diagnostic(path, "SEMANTIC_PARAM_GROUP_PARAMETER", f"{group_id}: exactly one design parameter must vary, not {varying or 'none'}"))
        elif any(own.get(varying[0]) is None for own in refs) or len({own[varying[0]] for own in refs}) != len(refs):
            diagnostics.append(_diagnostic(path, "SEMANTIC_PARAM_GROUP_PARAMETER", f"{group_id}: every case needs its own variant of {varying[0]}"))
        elif _design_parameter(document, first, varying[0]) is None:
            diagnostics.append(_diagnostic(path, "SEMANTIC_PARAM_GROUP_PARAMETER", f"{group_id}: {varying[0]} is not declared in the design of its requirements"))


def param_groups(document: dict[str, Any]) -> list[dict[str, Any]]:
    """The parameter groups of a valid document — id, the varying design parameter, the cases by display order."""
    groups = []
    for group_id, members in _group_members(document).items():
        cases = [case for _, case in members]
        varying, _ = _design_variants(cases)
        groups.append({"group_id": group_id, "parameter": _design_parameter(document, cases[0], varying[0]), "cases": cases})
    return sorted(groups, key=lambda group: group["cases"][0]["display_order"])


def _source_requirement_traceability(document: dict[str, Any], diagnostics: list[dict[str, str]]) -> None:
    """Validate the explicit source -> canonical -> case relation for canonical 1.0."""
    sources = document["source_requirements"]
    canonical = document["requirements"]
    mappings = document["source_to_canonical_mappings"]
    _duplicate_ids(sources, "source_requirement_id", ("source_requirements",), diagnostics)
    _duplicate_ids(mappings, "source_requirement_id", ("source_to_canonical_mappings",), diagnostics)
    for index, source in enumerate(sources, start=1):
        if source["display_order"] != index:
            diagnostics.append(_diagnostic(
                _pointer("source_requirements", index - 1, "display_order"),
                "CANONICAL_SOURCE_REQUIREMENT_ORDER",
                "source requirement display_order must be contiguous and match physical array order",
            ))
    source_ids = {item["source_requirement_id"] for item in sources}
    canonical_ids = {item["requirement_id"] for item in canonical}
    mapped_canonical: set[str] = set()
    mapping_sources: set[str] = set()
    for index, row in enumerate(mappings):
        source_id = row["source_requirement_id"]
        mapping_sources.add(source_id)
        if source_id not in source_ids:
            diagnostics.append(_diagnostic(_pointer("source_to_canonical_mappings", index, "source_requirement_id"), "SEMANTIC_UNKNOWN_SOURCE_REQUIREMENT", f"unknown source_requirement_id: {source_id}"))
        for canonical_index, canonical_id in enumerate(row["canonical_requirement_ids"]):
            if canonical_id not in canonical_ids:
                diagnostics.append(_diagnostic(_pointer("source_to_canonical_mappings", index, "canonical_requirement_ids", canonical_index), "SEMANTIC_UNKNOWN_CANONICAL_REQUIREMENT", f"unknown canonical requirement_id: {canonical_id}"))
            else:
                mapped_canonical.add(canonical_id)
    for source_index, row in enumerate(sources):
        if row["source_requirement_id"] not in mapping_sources:
            diagnostics.append(_diagnostic(_pointer("source_requirements", source_index, "source_requirement_id"), "SEMANTIC_UNMAPPED_SOURCE_REQUIREMENT", "every source requirement requires an explicit canonical mapping"))
    for canonical_index, row in enumerate(canonical):
        if row["requirement_id"] not in mapped_canonical:
            diagnostics.append(_diagnostic(_pointer("requirements", canonical_index, "requirement_id"), "SEMANTIC_UNMAPPED_CANONICAL_REQUIREMENT", "every canonical requirement requires source provenance"))


def _russian_human_corpus(document: dict[str, Any], diagnostics: list[dict[str, str]]) -> None:
    """Reject an entirely non-Russian human projection without translating technical tokens."""
    human: list[str] = []
    human.extend(row["text"] for row in document["source_requirements"])
    human.extend(row["text"] for row in document["requirements"])
    subject = document["metadata"]["subject"]
    if subject["kind"] == "generic":
        human.append(subject["name"])
    human.append(document["metadata"]["project"])
    for case in document["test_cases"]:
        human.extend([case["title"], case["objective"], *case["preconditions"]])
        for step in case["steps"]:
            human.extend([step["action"], step["test_data"]])
            if step["manual_reason"] is not None:
                human.append(step["manual_reason"])
            human.extend(blocker["reason"] for blocker in step["automation_blockers"])
            human.extend(expectation["text"] for expectation in step["expectations"])
    if not any(re.search(r"[А-Яа-яЁё]", value) for value in human):
        diagnostics.append(_diagnostic("/content_locale", "SEMANTIC_RU_RU_HUMAN_FIELDS", "ru-RU canonical document must contain Russian human-facing prose"))


def _resolve_step_output(index: _DocumentIndex, case_index: int, step_index: int, source: dict[str, Any], source_path: tuple[object, ...], diagnostics: list[dict[str, str]]) -> dict[str, Any] | None:
    case = index.case_indexes[case_index]
    referenced = source["step_id"]
    referenced_step = case.steps.get(referenced)
    output = case.outputs.get(referenced, {}).get(source["output_id"])
    if referenced_step is None or output is None:
        diagnostics.append(_diagnostic(_pointer(*source_path), "SEMANTIC_UNKNOWN_STEP_OUTPUT", "step_output must reference an existing output in this case"))
        return None
    if referenced_step[0] >= step_index:
        diagnostics.append(_diagnostic(_pointer(*source_path), "SEMANTIC_FORWARD_STEP_OUTPUT", "step_output must reference a strictly earlier step"))
        return None
    consumer = next((step for index_, step in case.steps.values() if index_ == step_index), None)
    if referenced_step[1]["manual_only"] and consumer is not None and not consumer["manual_only"]:
        diagnostics.append(_diagnostic(_pointer(*source_path), "SEMANTIC_MANUAL_STEP_OUTPUT", "automatable step cannot consume manual-only step output"))
        return None
    return output["semantic_type"]


def _resolve_setup_output(index: _DocumentIndex, case_index: int, position: int, source: dict[str, Any], source_path: tuple[object, ...], diagnostics: list[dict[str, str]]) -> dict[str, Any] | None:
    """1.2.0: the type of an output of the case's setup; a step reads any of it, a setup only an earlier one."""
    case = index.case_indexes[case_index]
    referenced = case.setups.get(source["setup_id"])
    output = case.setup_outputs.get(source["setup_id"], {}).get(source["output_id"])
    if referenced is None or output is None:
        diagnostics.append(_diagnostic(_pointer(*source_path), "SEMANTIC_UNKNOWN_SETUP_OUTPUT", "setup_output must reference an existing output of this case's setup"))
        return None
    if _SETUP_POSITION + referenced[0] >= position:
        diagnostics.append(_diagnostic(_pointer(*source_path), "SEMANTIC_FORWARD_SETUP_OUTPUT", "setup_output of a setup must reference a strictly earlier setup"))
        return None
    return output["semantic_type"]


def _source_type(index: _DocumentIndex, case_index: int, step_index: int, source: dict[str, Any], source_path: tuple[object, ...], diagnostics: list[dict[str, str]]) -> dict[str, Any] | None:
    if source["kind"] == "literal":
        return _json_type(source["value"])
    if source["kind"] == "step_output":
        return _resolve_step_output(index, case_index, step_index, source, source_path, diagnostics)
    if source["kind"] == "setup_output":
        return _resolve_setup_output(index, case_index, step_index, source, source_path, diagnostics)
    return source.get("semantic_type")


def _has_blocker_backed_http_input_omission(step: dict[str, Any], path_names: set[str] | None = None) -> bool:
    operation = step["operation"]
    if (
        operation is None
        or operation.get("kind") != "http"
        or not any(item["field_path"] == "/inputs" for item in step.get("automation_blockers", ()))  # a setup has none
    ):
        return False
    placeholders = set(re.findall(r"\{([A-Za-z_][A-Za-z0-9_.-]*)\}", operation["path"]))
    if path_names is not None:  # the bindings of the path alone are judged there
        return path_names < placeholders
    return {item["target"]["name"] for item in step["inputs"] if item["target"]["location"] == "path"} < placeholders or _unknown_body_field(step)


def _unknown_body_field(step: dict[str, Any]) -> bool:
    """The JSON of the request a person reads has fields no input gives, and each of them shows a placeholder («<код из письма>»): where the value comes from is not known.  A field with
    a value of its own is known and needs its input."""
    request = _trailing_json(step.get("test_data") or "")
    if request is _NO_JSON:
        return False
    bound = [_rfc6901_tokens(item["target"]["pointer"]) for item in step["inputs"] if item["target"]["location"] == "body"]
    missing = [_json_value_at(request, leaf) for leaf in _json_leaf_tokens(request) if not any(tokens == leaf[:len(tokens)] for tokens in bound)]
    return bool(missing) and all(isinstance(value, str) and _HUMAN_PLACEHOLDER.fullmatch(value) for value in missing)


def _blocker_and_readiness(step: dict[str, Any], step_path: tuple[object, ...], diagnostics: list[dict[str, str]]) -> None:
    blockers = step["automation_blockers"]
    if [item["blocker_id"] for item in blockers] != sorted(item["blocker_id"] for item in blockers):
        diagnostics.append(_diagnostic(_pointer(*step_path, "automation_blockers"), "CANONICAL_BLOCKER_ORDER", "blocker_id values must use ascending Unicode code-point order"))
    for blocker_index, blocker in enumerate(blockers):
        field_path, code = blocker["field_path"], blocker["code"]
        match = re.fullmatch(r"/expectations/(0|[1-9][0-9]*)/assertions", field_path)
        valid = field_path in _BLOCKER_PATHS[code]
        if match:
            valid = int(match.group(1)) < len(step["expectations"]) and code in {"UNRESOLVED_ASSERTION", "UNSUPPORTED_ASSERTION_DIALECT", "UNCONFIRMED_TYPE"}
        if not valid:
            diagnostics.append(_diagnostic(_pointer(*step_path, "automation_blockers", blocker_index, "field_path"), "SEMANTIC_BLOCKER_PATH", "blocker field_path/code pair is invalid"))
    if step["operation"] is None and not step["manual_only"] and not any(item["field_path"] == "/operation" for item in blockers):
        diagnostics.append(_diagnostic(_pointer(*step_path, "operation"), "SEMANTIC_MISSING_OPERATION_BLOCKER", "blocked null operation requires an /operation blocker"))
    if not step["manual_only"] and blockers:
        for expectation_index, expectation in enumerate(step["expectations"]):
            if not expectation["assertions"] and not any(item["field_path"] == f"/expectations/{expectation_index}/assertions" for item in blockers):
                diagnostics.append(_diagnostic(_pointer(*step_path, "expectations", expectation_index, "assertions"), "SEMANTIC_MISSING_ASSERTION_BLOCKER", "empty blocked expectation requires its exact assertion blocker"))
        blocker_paths = {item["field_path"] for item in blockers}
        input_binding_is_omitted = _has_blocker_backed_http_input_omission(step)
        output_binding_is_omitted = "/outputs" in blocker_paths
        if (
            step["operation"] is not None
            and all(item["assertions"] for item in step["expectations"])
            and not input_binding_is_omitted
            and not output_binding_is_omitted
        ):
            diagnostics.append(_diagnostic(_pointer(*step_path, "automation_blockers"), "SEMANTIC_SPURIOUS_BLOCKER", "blockers must identify an absent or unconfirmed technical element"))


def _data_flow_targets_and_contracts(index: _DocumentIndex, case_index: int, step_index: int, step: dict[str, Any], diagnostics: list[dict[str, str]],
                                     path: tuple[object, ...] | None = None) -> dict[str, Any] | None:
    """The bindings, targets and output contracts of a step — or of a setup (1.2.0: *path* is its own, *step_index* its place before the steps)."""
    step_path = path or ("test_cases", case_index, "steps", step_index)
    operation = step["operation"]
    operation_kind = operation.get("kind") if operation else None
    capability = index.capabilities.get(operation["capability_id"]) if operation_kind == "project_action" else None
    if operation_kind == "project_action" and capability is None:
        diagnostics.append(_diagnostic(_pointer(*step_path, "operation", "capability_id"), "SEMANTIC_UNKNOWN_CAPABILITY", "project_action must reference a declared capability"))
    effective_targets: set[tuple[str, str]] = set()
    body_targets: list[tuple[str, ...]] = []
    path_inputs: set[str] = set()
    arguments = _unique_items(capability["arguments"], "name") if capability else {}
    for input_index, binding in enumerate(step["inputs"]):
        input_path = (*step_path, "inputs", input_index)
        target, stored = binding["target"], binding["semantic_type"]
        resolved = _source_type(index, case_index, step_index, binding["source"], (*input_path, "source"), diagnostics)
        location = target["location"]
        argument = arguments.get(target["name"]) if operation_kind == "project_action" and location == "arg" else None
        clash = argument is not None and not _compatible(resolved or stored, argument["semantic_type"])  # the source's type decides: one diagnostic for the input, not two that pull apart
        if resolved is not None and not _storage_equal(resolved, stored) and not clash:
            diagnostics.append(_diagnostic(_pointer(*input_path, "semantic_type"), "SEMANTIC_TYPE_MISMATCH",
                                               f"input semantic_type is {_compact(stored)}, its source gives {_compact(resolved)}"))
        if operation_kind == "http":
            if location == "arg":
                diagnostics.append(_diagnostic(_pointer(*input_path, "target", "location"), "SEMANTIC_OPERATION_TARGET_KIND", "HTTP operation cannot bind capability arguments"))
            if location in {"path", "query", "header"}:
                key = (location, target["name"])
                if key in effective_targets:
                    diagnostics.append(_diagnostic(_pointer(*input_path, "target"), "SEMANTIC_DUPLICATE_TARGET", "each HTTP target has one binding"))
                effective_targets.add(key)
            if location == "path":
                path_inputs.add(target["name"])
            if location == "header" and _representation(stored) != "string":
                diagnostics.append(_diagnostic(_pointer(*input_path, "semantic_type"), "SEMANTIC_TARGET_TYPE", "header target requires string type"))
            if location == "path" and _representation(stored) not in {"boolean", "integer", "number", "string"}:  # an id from a response is an integer: its type is not changed, the URL prints it
                diagnostics.append(_diagnostic(_pointer(*input_path, "semantic_type"), "SEMANTIC_TARGET_TYPE", "path target requires a string, integer, number or boolean type"))
            if location == "query" and _representation(stored) not in {"null", "boolean", "integer", "number", "string"}:
                diagnostics.append(_diagnostic(_pointer(*input_path, "semantic_type"), "SEMANTIC_TARGET_TYPE", "query target requires a scalar type"))
            if location == "body":
                tokens = _rfc6901_tokens(target["pointer"])
                if any(tokens == prior or tokens[:len(prior)] == prior or prior[:len(tokens)] == tokens for prior in body_targets):
                    diagnostics.append(_diagnostic(_pointer(*input_path, "target", "pointer"), "SEMANTIC_BODY_TARGET_OVERLAP", "body pointers must not be equal or ancestor/descendant"))
                body_targets.append(tokens)
        elif operation_kind == "project_action":
            if location != "arg":
                diagnostics.append(_diagnostic(_pointer(*input_path, "target", "location"), "SEMANTIC_OPERATION_TARGET_KIND", "project_action can bind only capability arguments"))
            elif capability is not None:
                if argument is None:
                    diagnostics.append(_diagnostic(_pointer(*input_path, "target", "name"), "SEMANTIC_UNDECLARED_CAPABILITY_ARGUMENT", "input target is not a declared capability argument"))
                elif clash:
                    diagnostics.append(_diagnostic(_pointer(*input_path, "semantic_type"), "SEMANTIC_CAPABILITY_TYPE_MISMATCH",
                                                   f"input type is incompatible with capability argument: source gives {_compact(resolved or stored)}, argument {target['name']} takes {_compact(argument['semantic_type'])}"))
    if operation_kind == "http" and not _has_blocker_backed_http_input_omission(step, path_inputs):
        placeholders = set(re.findall(r"\{([A-Za-z_][A-Za-z0-9_.-]*)\}", operation["path"]))
        if placeholders != path_inputs:
            diagnostics.append(_diagnostic(_pointer(*step_path, "operation", "path"), "SEMANTIC_HTTP_PATH_BINDINGS", "path placeholders must exactly match path input names"))
    if operation_kind == "project_action" and capability is not None:
        bound = [item["target"]["name"] for item in step["inputs"] if item["target"]["location"] == "arg"]
        for argument in capability["arguments"]:
            if argument["required"] and bound.count(argument["name"]) != 1:
                diagnostics.append(_diagnostic(_pointer(*step_path, "inputs"), "SEMANTIC_REQUIRED_CAPABILITY_ARGUMENT", "each required capability argument needs exactly one binding"))
        if len(bound) != len(set(bound)):
            diagnostics.append(_diagnostic(_pointer(*step_path, "inputs"), "SEMANTIC_DUPLICATE_CAPABILITY_ARGUMENT", "capability argument may have at most one binding"))
    for output_index, output in enumerate(step["outputs"]):
        output_path, source, descriptor = (*step_path, "outputs", output_index), output["source"], output["semantic_type"]
        if operation_kind == "http":
            if source["kind"] == "project_result":
                diagnostics.append(_diagnostic(_pointer(*output_path, "source", "kind"), "SEMANTIC_OPERATION_OUTPUT_KIND", "HTTP operation cannot declare project_result"))
            elif source["kind"] == "http_status" and _representation(descriptor) != "integer":
                diagnostics.append(_diagnostic(_pointer(*output_path, "semantic_type"), "SEMANTIC_OUTPUT_TYPE", "http_status output requires integer type"))
            elif source["kind"] == "http_header" and _representation(descriptor) != "string":
                diagnostics.append(_diagnostic(_pointer(*output_path, "semantic_type"), "SEMANTIC_OUTPUT_TYPE", "http_header output requires string type"))
        elif operation_kind == "project_action":
            if source["kind"] != "project_result":
                diagnostics.append(_diagnostic(_pointer(*output_path, "source", "kind"), "SEMANTIC_OPERATION_OUTPUT_KIND", "project_action can declare only project_result"))
            elif capability is not None:
                result = _unique_items(capability["results"], "name").get(source["name"])
                if result is None:
                    diagnostics.append(_diagnostic(_pointer(*output_path, "source", "name"), "SEMANTIC_UNDECLARED_CAPABILITY_RESULT", "output source is not a declared capability result"))
                elif descriptor != result["semantic_type"]:
                    diagnostics.append(_diagnostic(_pointer(*output_path, "semantic_type"), "SEMANTIC_CAPABILITY_TYPE_MISMATCH",
                                                   f"output type must exactly match capability result: output is {_compact(descriptor)}, result {source['name']} is {_compact(result['semantic_type'])}"))
    return capability


def _assertion_matrix(index: _DocumentIndex, case_index: int, step_index: int, step: dict[str, Any], capability: dict[str, Any] | None, diagnostics: list[dict[str, str]]) -> None:
    step_path, operation = ("test_cases", case_index, "steps", step_index), step["operation"]
    operation_kind = operation.get("kind") if operation else None
    results = _unique_items(capability["results"], "name") if capability else {}
    for expectation_index, expectation in enumerate(step["expectations"]):
        for assertion_index, assertion in enumerate(expectation["assertions"]):
            assertion_path, actual, operator = (*step_path, "expectations", expectation_index, "assertions", assertion_index), assertion["actual"], assertion["operator"]
            kind = actual["kind"]
            if kind == "step_output":
                actual_type = _resolve_step_output(index, case_index, step_index, actual, (*assertion_path, "actual"), diagnostics)
            elif kind == "http_status":
                actual_type = _json_type(0)
            elif kind == "http_header":
                actual_type = _json_type("")
            elif kind == "http_body":
                actual_type = actual["semantic_type"]
            else:
                result = results.get(actual["name"])
                if result is None:
                    diagnostics.append(_diagnostic(_pointer(*assertion_path, "actual", "name"), "SEMANTIC_UNDECLARED_CAPABILITY_RESULT", "assertion actual is not a declared capability result"))
                    actual_type = None
                else:
                    actual_type = result["semantic_type"]
            if operation_kind == "http" and kind == "project_result":
                diagnostics.append(_diagnostic(_pointer(*assertion_path, "actual", "kind"), "SEMANTIC_OPERATION_ASSERTION_KIND", "HTTP operation cannot assert project_result"))
            if operation_kind == "project_action" and kind in {"http_status", "http_header", "http_body"}:
                diagnostics.append(_diagnostic(_pointer(*assertion_path, "actual", "kind"), "SEMANTIC_OPERATION_ASSERTION_KIND", "project_action cannot assert HTTP values"))
            expected = assertion.get("expected")
            expected_type = _source_type(index, case_index, step_index, expected, (*assertion_path, "expected"), diagnostics) if expected and expected["kind"] not in {"regex", "schema_ref"} else None
            actual_representation, expected_representation = _representation(actual_type or {}), _representation(expected_type or {})
            invalid = False
            if operator in {"equals", "not_equals"}:
                invalid = expected is None or expected["kind"] not in _VALUE_SOURCE_KINDS or not _compatible(expected_type or {}, actual_type or {})
            elif operator == "contains":
                invalid = actual_representation != "string" or expected is None or expected["kind"] not in _VALUE_SOURCE_KINDS or expected_representation != "string"
            elif operator == "matches":
                invalid = actual_representation != "string" or expected is None or expected["kind"] != "regex"
            elif operator in {"greater_than", "greater_or_equal", "less_than", "less_or_equal"}:
                invalid = actual_representation not in {"integer", "number"} or expected is None or expected["kind"] not in _VALUE_SOURCE_KINDS or expected_representation not in {"integer", "number"} or not _compatible(expected_type or {}, actual_type or {})
            elif operator == "length_equals":
                invalid = actual_representation not in {"string", "array", "object"} or expected is None or expected["kind"] != "literal" or _json_type(expected["value"]).get("type") != "integer" or expected["value"] < 0
            elif operator == "schema_matches":
                invalid = actual_representation not in {"object", "array"} or expected is None or expected["kind"] != "schema_ref"
            if invalid:
                diagnostics.append(_diagnostic(_pointer(*assertion_path), "SEMANTIC_OPERATOR_TYPE", f"operator {operator} operands are incompatible: actual {_compact(actual_type)}, "
                                               f"expected {_compact(expected_type) if expected_type else (expected or {}).get('kind', 'none')}"))


def _secret_handles(document: dict[str, Any]) -> frozenset[str]:
    return frozenset(
        source["handle"]
        for case in document["test_cases"]
        for step in case["steps"]
        for source in (
            [item["source"] for item in step["inputs"]]
            + [
                assertion["expected"]
                for expectation in step["expectations"]
                for assertion in expectation["assertions"]
                if assertion.get("expected") is not None
            ]
        )
        if source["kind"] == "secret_handle"
    )


def _metadata_secret_handle_hygiene(document: dict[str, Any], handles: frozenset[str], diagnostics: list[dict[str, str]]) -> None:
    """Keep private locator values out of metadata rendered by human projections."""
    if not handles:
        return
    metadata = document["metadata"]
    fields: list[tuple[tuple[object, ...], str]] = [
        (("metadata", "project"), metadata["project"]),
        (("metadata", "author"), metadata["author"]),
        (("metadata", "date"), metadata["date"]),
    ]
    fields.extend(
        (("metadata", "documentation", index), value)
        for index, value in enumerate(metadata["documentation"])
    )
    fields.extend(
        (("metadata", "subject", name), value)
        for name, value in metadata["subject"].items()
        if isinstance(value, str)
    )
    for path, value in fields:
        if any(handle in value for handle in handles):
            diagnostics.append(_diagnostic(
                _pointer(*path),
                "SEMANTIC_SECRET_HANDLE_IN_HUMAN_FIELD",
                "human-facing fields must use safe_label, never a secret handle",
            ))


def _secret_handle_hygiene(case: dict[str, Any], case_index: int, handles: frozenset[str], diagnostics: list[dict[str, str]]) -> None:
    """Keep private locator values out of every human-facing case field."""
    if not handles:
        return

    fields: list[tuple[tuple[object, ...], str]] = [
        (("test_cases", case_index, "title"), case["title"]),
        (("test_cases", case_index, "objective"), case["objective"]),
    ]
    fields.extend(
        (("test_cases", case_index, "preconditions", index), value)
        for index, value in enumerate(case["preconditions"])
    )
    management = case["management"]
    fields.extend(
        (("test_cases", case_index, "management", name), management[name])
        for name in ("status", "folder", "owner", "estimated_time")
        if isinstance(management[name], str)
    )
    fields.extend(
        (("test_cases", case_index, "management", name, index), value)
        for name in ("components", "labels")
        for index, value in enumerate(management[name])
    )
    fields.extend(
        (("test_cases", case_index, "management", "external_keys", name), value)
        for name, value in management["external_keys"].items()
    )
    fields.extend(
        (("test_cases", case_index, "management", "external_links", name, index), value)
        for name in ("issues", "pages")
        for index, value in enumerate(management["external_links"][name])
    )
    for name, value in management["custom_fields"].items():
        path = ("test_cases", case_index, "management", "custom_fields", name)
        if isinstance(value, str):
            fields.append((path, value))
        elif isinstance(value, list):
            fields.extend(
                ((*path, index), item)
                for index, item in enumerate(value)
                if isinstance(item, str)
            )
    for step_index, step in enumerate(case["steps"]):
        step_path = ("test_cases", case_index, "steps", step_index)
        fields.extend(((*step_path, name), step[name]) for name in ("action", "test_data"))
        if step["manual_reason"] is not None:
            fields.append(((*step_path, "manual_reason"), step["manual_reason"]))
        fields.extend(
            ((*step_path, "automation_blockers", index, "reason"), blocker["reason"])
            for index, blocker in enumerate(step["automation_blockers"])
        )
        fields.extend(
            ((*step_path, "expectations", index, "text"), expectation["text"])
            for index, expectation in enumerate(step["expectations"])
        )

    for path, value in fields:
        if any(handle in value for handle in handles):
            diagnostics.append(_diagnostic(
                _pointer(*path),
                "SEMANTIC_SECRET_HANDLE_IN_HUMAN_FIELD",
                "human-facing fields must use safe_label, never a secret handle",
            ))


def _semantic_diagnostics(document: dict[str, Any]) -> list[dict[str, str]]:
    diagnostics: list[dict[str, str]] = []
    index = _build_index(document, diagnostics)
    _source_requirement_traceability(document, diagnostics)
    _requirement_coverage(index, document, diagnostics)
    _param_group_diagnostics(document, diagnostics)
    _russian_human_corpus(document, diagnostics)
    handles = _secret_handles(document)
    _metadata_secret_handle_hygiene(document, handles, diagnostics)
    for case_index, case in enumerate(index.cases):
        _secret_handle_hygiene(case, case_index, handles, diagnostics)
        for setup_index, setup in enumerate(case.get("setup", [])):  # 1.2.0: a setup is an operation of its precondition line, checked as a step without expectations
            setup_path = ("test_cases", case_index, "setup", setup_index)
            if setup["precondition_index"] >= len(case["preconditions"]):
                diagnostics.append(_diagnostic(_pointer(*setup_path, "precondition_index"), "SETUP_PRECONDITION_UNKNOWN",
                                               f"Подготовка {setup['setup_id']} ссылается на предусловие {setup['precondition_index']}, а у кейса их {len(case['preconditions'])}"))
            _data_flow_targets_and_contracts(index, case_index, _SETUP_POSITION + setup_index, setup, diagnostics, setup_path)
        for step_index, step in enumerate(case["steps"]):
            step_path = ("test_cases", case_index, "steps", step_index)
            for expectation_index, expectation in enumerate(step["expectations"]):
                http_result = _HTTP_RESULT.match(expectation["text"]) if step["operation"] and step["operation"]["kind"] == "http" else None
                observable_text = http_result[1] if http_result else expectation["text"]
                if service_expected(observable_text):
                    diagnostics.append(_diagnostic(_pointer(*step_path, "expectations", expectation_index, "text"), "SEMANTIC_HUMAN_EXPECTED_PLACEHOLDER", f"{case['case_id']} / {step['step_id']}: describe the observable system result instead of a test execution mark"))
            _blocker_and_readiness(step, step_path, diagnostics)
            capability = _data_flow_targets_and_contracts(index, case_index, step_index, step, diagnostics)
            _assertion_matrix(index, case_index, step_index, step, capability, diagnostics)
            _human_http_alignment(step, step_path, diagnostics)
    return sorted(diagnostics, key=lambda item: (item["path"], item["code"], item["message"]))


def blocked_cases(document: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The cases with automation blockers, in canonical order, each with its blocked steps and their codes.

    The one reading of canonical blockers: ``blocker_count`` is its sum, and an automation leaves exactly these cases
    manual (``excluded_cases``)."""
    rows: list[dict[str, Any]] = []
    for case in document.get("test_cases", []) if isinstance(document.get("test_cases"), list) else []:
        if not isinstance(case, Mapping):
            continue
        steps = [{"step_id": step.get("step_id"), "codes": [blocker.get("code") if isinstance(blocker, Mapping) else None for blocker in step["automation_blockers"]]}
                 for step in case.get("steps", []) if isinstance(step, Mapping)
                 and isinstance(step.get("automation_blockers"), list) and step["automation_blockers"]]
        if steps:
            rows.append({"case_id": case.get("case_id"), "steps": steps})
    return rows


def blocker_count(document: Mapping[str, Any]) -> int:
    """The number of canonical automation blockers (terminal evidence ``blocker_count``)."""
    return sum(len(step["codes"]) for case in blocked_cases(document) for step in case["steps"])


def automatable_cases(document: Mapping[str, Any]) -> list[str]:
    """The ids of the cases an automation writes tests for, in canonical order: no blocker at any step and a step that is not ``manual_only``.  The one reading of «``BLOCKED`` only when nothing
    can be automated» and of the closing of a run that has nothing to automate."""
    blocked, cases = {row["case_id"] for row in blocked_cases(document)}, document.get("test_cases")
    return [str(case.get("case_id")) for case in (cases if isinstance(cases, list) else []) if isinstance(case, Mapping) and case.get("case_id") not in blocked
            and any(isinstance(step, Mapping) and not step.get("manual_only") for step in case.get("steps", []))]


_VALIDATED: dict[tuple[str, str], tuple[dict[str, str], ...]] = {}
_VALIDATED_LIMIT = 8


def _remembered(kind: str, document: Any, compute):
    """The diagnostics of a document are a function of its bytes — one process audits the same candidate once, not once per
    function that wants to know (publish, session start, package, decision, receipts: 13 audits of one 73-case document on the
    work machine).  The key is the digest of the canonical bytes; a document that cannot be serialized (a non-finite number) is
    audited every time, as before.  A handful of documents are kept, no more."""
    try:
        key = (kind, hashlib.sha256(canonical_bytes(document)).hexdigest())
    except (TypeError, ValueError, AttributeError):
        return compute()
    found = _VALIDATED.get(key)
    if found is None:
        found = tuple(dict(row) for row in compute())
        while len(_VALIDATED) >= _VALIDATED_LIMIT:
            _VALIDATED.pop(next(iter(_VALIDATED)))
        _VALIDATED[key] = found
    return [dict(row) for row in found]


def validate_canonical_document(document: dict[str, Any]) -> list[dict[str, str]]:
    """Return deterministic schema followed by relational diagnostics for canonical 1.0.0, 1.1.0 and 1.2.0."""

    def audit() -> list[dict[str, str]]:
        diagnostics = schema_diagnostics(document, _CANONICAL_DOCUMENT_SCHEMA, _ROOT)
        if diagnostics:
            return diagnostics
        return _semantic_diagnostics(document)

    return _remembered("first", document, audit)


_PRECONDITION_CODES = frozenset({"CANONICAL_DOCUMENT_ID", "CANONICAL_DISPLAY_ORDER", "CANONICAL_NONFINITE_NUMBER", "CANONICAL_REVISION_TYPE"})


def validate_canonical_document_all(document: dict[str, Any]) -> list[dict[str, str]]:
    """Every diagnostic of *document* in one pass — the same rules as :func:`validate_canonical_document`, which stops at the
    first layer that has any.  A schema error or a precondition (ids, display_order) leaves the structure unreadable, so those
    are the whole answer; otherwise the canonical-order rows of the schema layer and the relational rows come together."""

    def audit() -> list[dict[str, str]]:
        diagnostics = schema_diagnostics(document, _CANONICAL_DOCUMENT_SCHEMA, _ROOT)
        if any(row["code"].startswith("SCHEMA_") or row["code"] in _PRECONDITION_CODES for row in diagnostics):
            return diagnostics
        return sorted([*diagnostics, *_semantic_diagnostics(document)], key=lambda item: (item["path"], item["code"], item["message"]))

    return _remembered("all", document, audit)


def require_valid_canonical_document(document: dict[str, Any]) -> None:
    """Raise a stable diagnostic exception unless *document* is canonical and ready."""
    diagnostics = validate_canonical_document(document)
    if diagnostics:
        raise CanonicalDocumentError(diagnostics)


def canonical_bytes(document: dict[str, Any]) -> bytes:
    """Serialize a bare document with the canonical 1.0.0 JSON representation."""
    return json.dumps(
        document,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def document_sha256(document: dict[str, Any]) -> str:
    """Return the prefixed SHA-256 identity of bare canonical-document bytes."""
    return digest_bytes(canonical_bytes(document))


_OPERATORS = {
    "equals": "=", "not_equals": "≠", "exists": "есть", "not_exists": "нет", "contains": "содержит", "matches": "~",
    "greater_than": ">", "greater_or_equal": "≥", "less_than": "<", "less_or_equal": "≤", "length_equals": "длина =",
    "schema_matches": "по схеме",
}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _value(value: Mapping[str, Any]) -> str:
    kind = value.get("kind")
    if kind == "literal":
        return _json(value.get("value"))
    if kind == "step_output":
        return f"{value.get('step_id')}.{value.get('output_id')}"
    if kind == "setup_output":
        return f"{value.get('setup_id')}.{value.get('output_id')}"
    if kind == "http_status":
        return "status"
    if kind == "http_body":
        return "body" + str(value.get("pointer", ""))
    if kind in {"http_header", "project_result"}:
        return str(value.get("name"))
    return f"{kind}:{value['name']}" if "name" in value else str(kind)


def _assertion(assertion: Mapping[str, Any]) -> str:
    text = f"{_value(assertion['actual'])} {_OPERATORS.get(assertion['operator'], assertion['operator'])}"
    return text + (f" {_value(assertion['expected'])}" if isinstance(assertion.get("expected"), Mapping) else "")


def _leaves(value: Any) -> Iterable[str]:
    if isinstance(value, Mapping):
        for item in value.values():
            yield from _leaves(item)
    elif isinstance(value, list):
        for item in value:
            yield from _leaves(item)
    elif not isinstance(value, bool) and value is not None:
        yield str(value)


def with_digest(value: dict[str, Any]) -> dict[str, Any]:
    """Copy of *value* with its own canonical self-digest (batch plan, generator header)."""
    result = deepcopy(value)
    result["digest"] = document_sha256(result)
    return result


# Public name for batch_assembly and answer_normalizer: the same object under a name without an underscore; a rename of the private name is then a rename here.
json_type = _json_type
json_text = _json
value_text = _value
assertion_text = _assertion
leaves = _leaves  # every value of a JSON value as text
json_blocks = _json_blocks
json_closer = _CLOSER
line_opening_bracket = _LINE_OPENING_BRACKET
trailing_block = _trailing_block
scalar_block = _scalar_block
human_placeholder = _HUMAN_PLACEHOLDER
http_result_problem = _http_result_problem
rfc6901_tokens = _rfc6901_tokens
