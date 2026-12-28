"""The mechanics of the form of a model answer the code mends before every check: changes in memory only, and what it gives passes the same checks as an answer
written so.  Of the human texts of an HTTP step: a bare ``<…>`` of a JSON template put into quotes, a concrete value shown for a non-literal body input, the
status line, the example body of the response.  Of a check: the string of ``matches`` written as a value.  Of a context marker: the separator of a warning.  Each rule changes only what a check would refuse (the example
body of a body with fields is the code's in any case); an imported case keeps its texts."""

from __future__ import annotations

import json
import re
from http import HTTPStatus
from typing import Any, Mapping, Sequence

from tools.canonical_document import http_reasons, http_result_problem, human_placeholder, json_blocks, json_closer, line_opening_bracket, rfc6901_tokens, scalar_block, trailing_block
from tools.context_marker_merge import SEPARATOR
from tools.marker_notes import asks_a_record

BODY_PLACEHOLDER = "<значение присутствующего поля>"
_BODY_EXAMPLE_LABEL = re.compile(r"(?:^|\n)[^\S\n]*(?:Пример тела|Ожидаемое тело|Часть ответа):[^\S\n]*\n[^\S\n]*\Z")  # the two labels the role allowed, and the one the files print over a part of a body: it comes back with our CSV
_BODY_LABELS = ("Пример тела:", "Ожидаемое тело:", "Часть ответа:")
_BARE_PLACEHOLDER_MAX = 200  # a «<…>» longer than this is no placeholder
_BARE_BLOCKS_TRIED = 3  # the blocks of a text that are tried (a hostile text has thousands of bracket lines)
_SPACE = re.compile(r"\s*")
_STATUS_LINE = re.compile(r"(?m)^[^\S\n]*HTTP(?:/\d(?:\.\d)?)?[^\S\n]+([1-5]\d\d)\b([^\n]*)$")
_STATUS_NUMBER = re.compile(r"(?<![\w.,])[1-5]\d\d(?!\w|[.,]\d)")  # a number of the prose that can be read as a status
_REASON = re.compile(r"[A-Za-z' -]*")  # what a reason phrase is written with, for a status whose phrase the code does not know
_DASH = re.compile(r" (?:--|-|–) ")


def with_management(case: dict[str, Any], counts: dict[str, int]) -> None:
    """C18: a case the model wrote with ``"folder": "<папка>"`` and no ``management`` gets the block of the canon with its other fields empty (419 KB of nulls and empty arrays on
    3 050 cases, written by hand and accepted 153 of 153).  A block the model wrote stays — beside a ``folder`` too, the schema refuses the pair (a case of a CSV has its block); so
    does a case with neither, for the check to name."""
    folder = case.get("folder")
    if "management" in case or not (isinstance(folder, str) or ("folder" in case and folder is None)):
        return
    case["management"] = {"status": None, "folder": case.pop("folder"), "components": [], "labels": [], "owner": None, "estimated_time": None, "external_keys": {},
                          "external_links": {"issues": [], "pages": []}, "custom_fields": {}}
    _count(counts, "management")


def with_pattern(assertion: dict[str, Any], counts: dict[str, int]) -> None:
    """A check ``matches`` given its pattern as a literal string gets the form of the canon: ``matches`` takes no other expected value, and the pattern stays as written —
    it was looked for in the schema and written as ``contains`` of one word instead (№ 176)."""
    expected = assertion.get("expected")
    if assertion.get("operator") == "matches" and isinstance(expected, dict) and set(expected) == {"kind", "value"} and expected["kind"] == "literal" \
            and isinstance(expected["value"], str) and expected["value"]:
        assertion["expected"] = {"kind": "regex", "dialect": "portable-regex-v1", "pattern": expected["value"]}
        _count(counts, "matches_pattern")


def with_stand_name(value: Any, name: str, counts: dict[str, int]) -> None:
    """C18: the name of the variable of the stand's address (``service_url_env`` of the module) where an HTTP step takes its address from the environment and names none.  Another
    name stays: ``STAND_URL_NAME`` refuses it with the name the tester sets."""
    if isinstance(value, list):
        for item in value:
            with_stand_name(item, name, counts)
    elif isinstance(value, dict):
        source = value.get("base_url_source")
        if isinstance(source, dict) and source.get("kind") == "environment" and (not isinstance(source.get("name"), str) or not source["name"]):
            source["name"] = name
            _count(counts, "base_url_name")
        for item in value.values():
            with_stand_name(item, name, counts)


def _count(counts: dict[str, int], name: str) -> None:
    counts[name] = counts.get(name, 0) + 1


def quote_bare_placeholders(text: str) -> str | None:
    """The text with the bare ``<…>`` of its trailing JSON block put into quotes — ``"id": <id of the owner>`` → ``"id": "<id of the owner>"`` — or None
    where that does not make the block valid JSON ending the text (the text is then left as it is).  A placeholder is what ``<`` … ``>`` holds on one line
    outside the strings of the block; the quotes are what the role asks for, so the text says what it said.  A block that parses is never touched."""
    last = text.rstrip()[-1:]
    if "<" not in text or last not in "}]":
        return None
    tried = 0
    for match in line_opening_bracket.finditer(text):
        start = match.start(1)
        if json_closer[text[start]] != last:
            continue
        tried += 1
        if tried > _BARE_BLOCKS_TRIED:
            return None
        out, index, in_string, escaped = [], start, False, False
        while index < len(text):
            char = text[index]
            if in_string:
                out.append(char)
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
            elif char == '"':
                in_string = True
                out.append(char)
            elif char == "<":
                end = text.find(">", index + 1)
                inner = text[index:end + 1] if end != -1 else ""
                if not inner or "\n" in inner or "<" in inner[1:] or len(inner) > _BARE_PLACEHOLDER_MAX:
                    return None
                out.append(json.dumps(inner, ensure_ascii=False))
                index = end
            else:
                out.append(char)
            index += 1
        repaired = "".join(out)
        try:
            value, stop = json.JSONDecoder().raw_decode(repaired)
        except (json.JSONDecodeError, RecursionError):
            continue
        if isinstance(value, (dict, list)) and not repaired[stop:].strip():
            return None if repaired == text[start:] else text[:start] + repaired  # a block that parsed as it stood was no bare placeholder's
    return None


def quote_case_templates(case: dict[str, Any], counts: dict[str, int]) -> None:
    """``quote_bare_placeholders`` on the ``test_data`` and on the text of every expectation of each HTTP step of *case*; the fields changed are counted in
    ``counts["http_body_quoted"]``."""
    for step in case.get("steps") or []:
        if not (isinstance(step, dict) and isinstance(step.get("operation"), dict) and step["operation"].get("kind") == "http"):
            continue
        holders = [(step, "test_data"), *((item, "text") for item in step.get("expectations") or [] if isinstance(item, dict))]
        for holder, key in holders:
            if isinstance(holder.get(key), str) and (quoted := quote_bare_placeholders(holder[key])) is not None:
                holder[key] = quoted
                _count(counts, "http_body_quoted")


def _value_span(text: str, start: int, tokens: Sequence[str]) -> tuple[int, int] | None:
    """Begin and end, in ``text``, of the value at ``tokens`` of the JSON value that begins at ``start`` — a value the parser has read; of a repeated key
    the last, as the parser takes it.  None where there is no such value."""
    decoder = json.JSONDecoder()

    def after(position: int) -> int:
        return _SPACE.match(text, position).end()

    begin = start
    for token in tokens:
        if text[begin] not in "{[":
            return None
        position, found, index = after(begin + 1), None, 0
        while text[position] not in "}]":
            key = str(index)
            if text[begin] == "{":
                key, position = decoder.raw_decode(text, position)
                position = after(after(position) + 1)  # past «:»
            if key == token:
                found = position
            position = after(decoder.raw_decode(text, position)[1])
            if text[position] == ",":
                position = after(position + 1)
            index += 1
        if found is None:
            return None
        begin = found
    return begin, decoder.raw_decode(text, begin)[1]


def _with_dynamic_placeholders(text: str, inputs: Sequence[Any]) -> str:
    """``test_data`` with the concrete scalar its JSON shows for a non-literal body input replaced by ``"<name of the field>"``; every other byte stays.  A
    container, and an input typed as an object or an array, is not the code's to replace: the check refuses it."""
    block = trailing_block(text)
    if block is None:
        return text
    start, _value = block
    changes: dict[tuple[int, int], str] = {}
    for item in inputs:
        target, source = (item.get("target"), item.get("source")) if isinstance(item, Mapping) else (None, None)
        if not (isinstance(target, Mapping) and target.get("location") == "body" and isinstance(source, Mapping) and source.get("kind") not in (None, "literal")):
            continue
        kind, pointer = item.get("semantic_type"), target.get("pointer")
        if not (isinstance(pointer, str) and pointer.startswith("/")) or (isinstance(kind, Mapping) and kind.get("kind") == "json" and kind.get("type") in ("object", "array")):
            continue
        tokens = rfc6901_tokens(pointer)
        span = _value_span(text, start, tokens)
        if span is None:
            continue
        shown = json.loads(text[span[0]:span[1]])
        if isinstance(shown, (dict, list)) or (isinstance(shown, str) and human_placeholder.fullmatch(shown)):
            continue
        name = next((re.sub(r"[<>\s]+", " ", token).strip() for token in reversed(tokens) if not token.isdigit()), "")
        changes[span] = json.dumps(f"<{name or 'значение'}>", ensure_ascii=False)
    for (begin, end), shown in sorted(changes.items(), reverse=True):
        text = text[:begin] + shown + text[end:]
    return text


def _with_status_line(text: str, assertions: Sequence[Any]) -> str:
    """The text of an expectation with the status line the check asks for: a blank line before ``HTTP <code> <reason>`` and the exact reason, of a status with
    two names the one the model wrote; a missing line is appended after the prose only where the expectation checks the status exactly once.  Another code in the text, or words of the model on the status
    line, leave the text for the refusal."""
    codes = [item["expected"]["value"] for item in assertions
             if isinstance(item, Mapping) and isinstance(item.get("actual"), Mapping) and item["actual"].get("kind") == "http_status" and item.get("operator") == "equals"
             and isinstance(item.get("expected"), Mapping) and item["expected"].get("kind") == "literal" and type(item["expected"].get("value")) is int]
    if len(set(codes)) != 1 or http_result_problem(text, codes) is None:
        return text
    code = codes[0]
    reasons = http_reasons(code)
    lines = list(_STATUS_LINE.finditer(text))
    if len(lines) == 1:
        line = lines[0]
        tail = line[2].strip().rstrip(".")
        if reasons:  # the code writes the reason where the line has it in another case or not at all: any other words there are the model's text
            reason = next((name for name in reasons if tail.lower() in ("", name.lower())), None)
            mendable = reason is not None
        else:  # a status with no known reason keeps the words of the line, so they have to read as one
            reason = tail
            mendable = bool(tail) and _REASON.fullmatch(tail) is not None and tail.lower() not in {name.lower() for status in HTTPStatus for name in http_reasons(status)}
        if int(line[1]) != code or not mendable:
            return text
        prose, rest = text[:line.start()].rstrip(), text[line.end():]
        mended = f"{prose}\n\nHTTP {code} {reason}{rest}"
    elif not lines and len(codes) == 1 and reasons:
        first = next(iter(json_blocks(text)), None) or scalar_block(text)
        cut = len(text)
        if first is not None:
            label = _BODY_EXAMPLE_LABEL.search(text, 0, first[0])
            cut = label.start() if label else first[0]
        prose, rest = text[:cut].rstrip(), text[cut:].strip("\n")
        if any(int(number) != code for number in _STATUS_NUMBER.findall(prose)):
            return text
        mended = f"{prose}\n\nHTTP {code} {reasons[0]}" + (f"\n\n{rest}" if rest else "")
    else:
        return text
    return mended if prose and http_result_problem(mended, codes) is None else text


def body_rows(step: Mapping[str, Any], assertions: Any) -> list[tuple[Any, Any, Any]]:
    """What the example body of an HTTP expectation shows — ``(pointer, operator, expected)`` of each ``http_body`` assertion but ``not_exists`` and of each
    pointer the step takes into an output; a row its descendants imply (``exists``; ``length_equals k`` of the indexes 0..k-1 below it) is not shown."""
    rows = [(item["actual"].get("pointer"), item.get("operator"), item.get("expected")) for item in assertions if isinstance(item, dict)
            and isinstance(item.get("actual"), dict) and item["actual"].get("kind") == "http_body" and item.get("operator") != "not_exists"] if isinstance(assertions, list) else []
    taken = {row[0] for row in rows}
    rows += [(output["source"].get("pointer"), "exists", None) for output in step.get("outputs") or []
             if isinstance(output, dict) and isinstance(output.get("source"), dict) and output["source"].get("kind") == "http_body" and not {output["source"].get("pointer")} & taken]

    def implied(pointer: Any, operator: Any, expected: Any) -> bool:
        below = {row[0][len(pointer) + 1:].split("/")[0] for row in rows if isinstance(pointer, str) and isinstance(row[0], str) and row[0].startswith(pointer + "/")}
        count = (expected or {}).get("value") if isinstance(expected, dict) else None
        return bool(below) and (operator == "exists" or (operator == "length_equals" and all(token.isdigit() for token in below)
                                                         and {int(token) for token in below} == set(range(len(below))) and count == len(below)))

    return [row for row in rows if not implied(*row)]


def http_body_template(rows: Sequence[tuple[Any, Any, Any]]) -> str | None:
    """The human JSON template of a response body, laid out from ``body_rows``: ``equals`` a literal → the literal, any other operator → the
    placeholder; a field checked for presence and for a value shows the value.  A body checked as a whole has three shapes: ``equals`` a literal (not an empty string) → that literal,
    ``contains`` a string literal (not empty) → that string, ``length_equals 0`` → ``[]``.  None where
    the shape is not the only one — another check of the root, a gap in an array, a pointer that is an ancestor of another, two values for one pointer —
    and where no row needs a field: the text is then left as the model wrote it, and the check refuses it as it does."""
    if len(rows) == 1 and rows[0][0] == "":
        _pointer, operator, expected = rows[0]
        literal = expected.get("value") if isinstance(expected, dict) and expected.get("kind") == "literal" else None
        if operator == "length_equals" and type(literal) is int and literal == 0:
            return "[]"
        said = (isinstance(expected, dict) and expected.get("kind") == "literal" and "value" in expected and literal != ""
                and (operator == "equals" or (operator == "contains" and isinstance(literal, str))))
        return json.dumps(literal, ensure_ascii=False, indent=2) if said else None
    tree: dict[str, Any] = {}  # a branch is a dict, a leaf is a one-tuple (a literal may be null)
    for pointer, operator, expected in rows:
        if not isinstance(pointer, str) or not pointer.startswith("/"):
            return None
        literal = operator == "equals" and isinstance(expected, dict) and expected.get("kind") == "literal" and "value" in expected
        leaf, node, tokens = (expected["value"] if literal else BODY_PLACEHOLDER,), tree, rfc6901_tokens(pointer)
        for token in tokens[:-1]:
            node = node.setdefault(token, {})
            if isinstance(node, tuple):
                return None
        held = node.setdefault(tokens[-1], leaf)
        if held == (BODY_PLACEHOLDER,):
            node[tokens[-1]] = leaf
        elif held != leaf and (isinstance(held, dict) or leaf != (BODY_PLACEHOLDER,)):
            return None
    if not tree:
        return None

    def built(node: Any) -> Any:
        if isinstance(node, tuple):
            return node[0]
        if any(key.isdigit() for key in node):
            if not all(key == str(position) for position, key in enumerate(sorted(node, key=lambda key: int(key) if key.isdigit() else -1))):
                raise ValueError("array")
            return [built(node[str(position)]) for position in range(len(node))]
        return {key: built(value) for key, value in node.items()}

    try:
        return json.dumps(built(tree), ensure_ascii=False, indent=2)
    except ValueError:
        return None


def _root_holds(text: str, rows: Sequence[tuple[Any, Any, Any]]) -> bool:
    """The body is checked as a whole and the block the model wrote passes that check: it stays.  Under ``contains`` of a string literal that is a string that holds
    it, one line under the label too (the only block of the text); an object or an array is no body of a string."""
    if len(rows) != 1 or rows[0][0] != "":
        return False
    _pointer, operator, expected = rows[0]
    literal = expected.get("value") if isinstance(expected, dict) and expected.get("kind") == "literal" else None
    block = trailing_block(text)
    if operator == "contains" and isinstance(literal, str) and literal:
        if block is None and next(iter(json_blocks(text)), None) is None and sum(text.count(label) for label in _BODY_LABELS) == 1:
            block = scalar_block(text)
        return block is not None and isinstance(block[1], str) and literal in block[1]
    return block is not None and (operator != "equals" or not isinstance(expected, dict) or block[1] == expected.get("value"))


def _without_unread_label(text: str) -> str:
    """``text`` without a label of the example body left with no JSON block under it — ``Пример тела: X``, the label and one line of words: beside the block of
    the code it would be a second body.  A label with its value on its own line goes alone: the line after it is another expectation."""
    lines = text.rstrip().split("\n")
    for index in range(max(0, len(lines) - 2), len(lines)):
        if lines[index].strip().startswith(_BODY_LABELS) and not any(_STATUS_LINE.match(line) for line in lines[index + 1:]):
            alone = lines[index].strip().rstrip("*_") in _BODY_LABELS
            return "\n".join([*lines[:index], *([] if alone else lines[index + 1:])])
    return text


def _with_body_example(text: str, rows: Sequence[tuple[Any, Any, Any]]) -> tuple[str, str]:
    """``text`` with the example body of the checks as its last block, and the name of what was done.  The blocks the model wrote go with their label, the code's
    block is put — and a text with no row to show has none (the decision about such a text is the one ``if not rows`` below).  Left as it is: a row the code
    cannot lay out, a bracket line that is no JSON."""
    if _root_holds(text, rows):
        return text, ""
    cut, said = text, _BODY_LABELS[0]
    scalar = scalar_block(text)
    for start, end in reversed([*json_blocks(text), *([(scalar[0], len(text))] if scalar else [])]):
        label = _BODY_EXAMPLE_LABEL.search(cut, 0, start)
        said = _BODY_LABELS[2] if label and _BODY_LABELS[2] in label[0] else said  # a text of our own file keeps its label: a case with a Key is printed as it came
        cut = cut[: label.start() if label else start] + cut[end:]
    template = http_body_template(rows)
    if template is not None and len(rows) == 1 and rows[0][0] == "" and not template.startswith(("{", "[")):
        cut = _without_unread_label(cut)
    if (not rows and cut == text) or line_opening_bracket.search(cut) or (rows and template is None):
        return text, ""
    return cut.rstrip() + (f"\n\n{said}\n{template}" if rows else ""), "http_body_template" if cut == text else "http_body_replaced" if rows else "http_body_removed"


def lay_out_http_step(step: dict[str, Any], counts: dict[str, int]) -> None:
    """The human texts of an HTTP step the code lays out, once its mechanics are filled: ``test_data`` (a concrete value of a non-literal input), and of each
    expectation the status line and the example body.  What was done is counted by name."""
    operation = step.get("operation")
    if not (isinstance(operation, dict) and operation.get("kind") == "http" and step.get("manual_only") is False):
        return
    blocked = any(isinstance(item, Mapping) and item.get("field_path") == "/inputs" for item in step.get("automation_blockers") or [])
    if not blocked and isinstance(step.get("test_data"), str) and isinstance(step.get("inputs"), list):
        shown = _with_dynamic_placeholders(step["test_data"], step["inputs"])
        if shown != step["test_data"]:
            step["test_data"] = shown
            _count(counts, "http_body_placeholder")
    by_hand = {item.get("field_path") for item in step.get("automation_blockers") or [] if isinstance(item, Mapping)}
    for index, expectation in enumerate(step.get("expectations") or []):
        if not (isinstance(expectation, dict) and isinstance(expectation.get("text"), str) and expectation["text"].strip()):
            continue
        assertions = expectation.get("assertions")
        lined = _with_status_line(expectation["text"], assertions if isinstance(assertions, list) else [])
        if lined != expectation["text"]:
            _count(counts, "http_status_line")
        new, done = _with_body_example(lined, body_rows(step, assertions))
        if done != "http_body_template" and f"/expectations/{index}/assertions" in by_hand:  # no check says all of this body: the tester compares it by the text
            new = lined
        if new != lined:
            _count(counts, done)
        expectation["text"] = new


def _note_of_a_requirement(item: str) -> bool:
    pieces = [piece.strip() for piece in _DASH.split(item)]
    return item.startswith("SREQ-") and item.rstrip().endswith("?") and (len(pieces) in (3, 4) or asks_a_record(pieces))


def with_marker_separators(value: Any) -> tuple[Any, list[str]]:
    """A context marker whose warning separates the source from the observation by ``-``, ``--`` or ``–`` in place of the « — » the schema asks for: the first
    one becomes « — »; in a note of a requirement (it begins with its number, ends with «?» and has the three fields of a question or the four of a gap) every
    one does — with one mended the note would be read as neither.  A question may have dashes of its own
    (``marker_notes.asks_a_record``).  A warning that already has « — » is not touched.  Returns the value and the summary."""
    warnings = value.get("warnings") if isinstance(value, Mapping) else None
    if not isinstance(warnings, list):
        return value, []
    mended = [_DASH.sub(SEPARATOR, item, count=0 if _note_of_a_requirement(item) else 1) if isinstance(item, str) and SEPARATOR not in item else item for item in warnings]
    changed = sum(before != after for before, after in zip(warnings, mended))
    return ({**value, "warnings": mended}, [f"warning_separator ×{changed}"]) if changed else (value, [])
