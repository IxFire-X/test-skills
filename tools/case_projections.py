"""Deterministic terminal human previews and fixed-profile Zephyr CSV projections."""

from __future__ import annotations

import csv
import html
import io
import json
import os
import re
from collections import Counter
from dataclasses import dataclass
from itertools import takewhile
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import quote, quote_plus, urlencode

from tools.canonical_document import OWN_NUMBER as _OWN, own_marked, own_number, param_groups, require_valid_canonical_document
from tools.skillsrc_manifest import NAME_FIELDS
from tools.design_hints import technique_name, with_requirement_labels, with_technique_label
from tools.doc_sections import visible
from tools.secret_rules import SECRET_HEADER_LINE, header_alone, quoted_line_rule, secret_header_name
from tools.zephyr_csv import CUSTOM_KEYS as _CUSTOM_KEYS, HEADERS as _HEADERS, PRIORITIES as _PRIORITIES, REQUEST_HEAD


_PROFILE_V1 = "zephyr-scale-step-row-24-v1"
_PROFILE_V2 = "zephyr-scale-step-row-24-v2"
_PROFILE_V3 = "zephyr-scale-step-row-24-v3"
_PROFILE_V4 = "zephyr-scale-step-row-24-v4"
_PROFILE_V5 = "zephyr-scale-step-row-24-v5"
_PROFILE_V6 = "zephyr-scale-step-row-24-v6"
_PROFILE_V7 = "zephyr-scale-step-row-24-v7"
_PROFILE = _PROFILE_V7
_PROFILES = frozenset((_PROFILE_V1, _PROFILE_V2, _PROFILE_V3, _PROFILE_V4, _PROFILE_V5, _PROFILE_V6, _PROFILE_V7))
# Profiles a new bundle may be published with: V7 is the default (V6 and the technique of a case in its Labels, the prefix of its name where the project sets one),
# V6 the one before it (V5 and the request block of an HTTP step; frozen: a receipt of it still has to verify), V5 the human-only one of the sets before,
# V4 keeps the machine-model step columns as an explicit compatibility opt-in.  Their Markdown is identical.
_PUBLISHABLE_PROFILES = frozenset((_PROFILE_V4, _PROFILE_V5, _PROFILE_V6, _PROFILE_V7))
_HUMAN_PROFILES = frozenset((_PROFILE_V5, _PROFILE_V6, _PROFILE_V7))  # the human-only step cells and the tidy folder
_REQUEST_PROFILES = frozenset((_PROFILE_V6, _PROFILE_V7))  # the request block of an HTTP step in Test Data


@dataclass(frozen=True)
class Projection:
    payload: bytes
    warnings: tuple[str, ...]


_CODE_SPAN = re.compile(r"`[^`\n]+`")


def _escape_plain(value: str) -> str:
    value = value.replace("\\", "\\\\")
    for marker in "`*_[]<>#|":
        value = value.replace(marker, "\\" + marker)
    return value


def escape_inline(value: str) -> str:
    """Escape one user-originated value for its Markdown inline position.

    A paired backtick span (`Range.of`) is code in the human text and stays a code span — only its ``|`` is
    escaped for a table cell; an unpaired backtick and the text around the spans are escaped as before."""
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    parts: list[str] = []
    last = 0
    for span in _CODE_SPAN.finditer(value):
        parts += [_escape_plain(value[last:span.start()]), span.group(0).replace("|", "\\|")]
        last = span.end()
    parts.append(_escape_plain(value[last:]))
    return "".join(parts).replace("\n", "<br>")


def _readable_table_cell(value: str) -> str:
    return escape_inline(value).replace("\\_", "_")


# What the case files escape (``escape_human``): only the signs that can turn into markup where they stand — a link, an image, an HTML tag, a heading,
# a quote, emphasis, a table cell.  ``escape_inline`` (the reports, the older profiles) keeps escaping every sign.
_TAG_START = re.compile(r"<(?=[!-~])")  # a tag, a closing tag, a comment, a processing instruction, a URL or an e-mail autolink (its address may begin with any sign)
_LOOSE_UNDERSCORE = re.compile(r"(?<![^\W_])_|_(?![^\W_])")  # an underscore not between two letters or digits can open or close emphasis
_BLOCK_START = re.compile(r"^( {0,3}(?:(?:[-+]|[0-9]{1,9}[.)])[ \t]+)*)([#>])")  # a heading, a quote — also inside a list item (every repeat takes a marker, so the match is linear)
_LINK_PARTS = re.compile(r"\]\(|\]\[|\]:")  # a link, a reference link, the definition of a link (``[label]: url`` defines it for every ``[label]`` of the file)


def _escape_human_plain(value: str, *, first: bool, linky: bool, cell: bool) -> str:
    value = value.replace("\\", "\\\\").replace("`", "\\`").replace("*", "\\*")
    if not cell:
        value = _LOOSE_UNDERSCORE.sub(r"\\_", value)
    if linky:
        value = value.replace("[", "\\[").replace("]", "\\]")
    value = _TAG_START.sub(r"\\<", value)
    if first:
        value = _BLOCK_START.sub(lambda match: match.group(1) + "\\" + match.group(2), value)
    return value.replace("|", "\\|") if cell else value


def escape_human(value: str, *, cell: bool = False) -> str:
    """Escape one value of a case file for its Markdown position, only as far as a sign can become markup there (🟢: a link, an image, a tag, a
    heading, a quote, emphasis and a table cell stay escaped; ``dump_default``, ``[1]``, ``<метка прогона>``, ``a > b`` stay as written).

    A paired backtick span stays a code span, as in ``escape_inline``.  ``cell``: the value is in a table cell (the pipe is escaped, an underscore is not)."""
    lines: list[str] = []
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    linky = _LINK_PARTS.search(value) is not None  # a way to put a link together or the definition of one, anywhere: the lines are joined by <br> into one
    for line in value.split("\n"):
        parts: list[str] = []
        last = 0
        for span in _CODE_SPAN.finditer(line):
            parts += [_escape_human_plain(line[last:span.start()], first=last == 0, linky=linky, cell=cell), span.group(0).replace("|", "\\|") if cell else span.group(0)]
            last = span.end()
        parts.append(_escape_human_plain(line[last:], first=last == 0, linky=linky, cell=cell))
        lines.append("".join(parts))
    return "<br>".join(lines)


def _fenced(body: str, language: str = "") -> str:
    fence = "`" * max(3, max(map(len, re.findall(r"`+", body)), default=0) + 1)  # longer than any run of backticks in the body, or the body closes it
    return f"{fence}{language}\n{body}\n{fence}"


def _markdown_human_blocks(value: str, *, literal: bool = False, escape: Any = escape_inline) -> list[str]:
    value = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    prose, trailing_json = _trailing_json(value)  # the reader that reads in place, tries only a line that can open JSON and does not stop on a nesting too deep to parse
    if trailing_json is not None:
        value = prose

    rendered: list[str] = []
    for paragraph in value.split("\n\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        rendered.append("\n\n".join(escape(line) if literal else line for line in paragraph.splitlines()))
    if trailing_json is not None:
        rendered.append(_fenced(trailing_json, "json"))
    return "\n\n".join(rendered).splitlines()


def _markdown_subject(subject: dict[str, Any], escape: Any = escape_inline) -> str:
    if subject["kind"] == "http_endpoint":
        return f"# Тест-кейсы метода {escape(subject['method'])} {escape(subject['path'])}"
    return f"# Тест-кейсы: {escape(subject['name'])}"


def _reject_unknown_profile(profile: str) -> None:
    if profile not in _PROFILES:
        raise ValueError(f"ZEPHYR_CSV_PROFILE: unknown Zephyr CSV profile: {profile}; known: {', '.join(sorted(_PROFILES))}")


_BLANK_TO_THE_END = re.compile(r"\s*\Z")
_CLOSER = {"{": "}", "[": "]"}
_MAY_OPEN_JSON = re.compile(r"[\[{]\s*[\]}\[{\"\-0-9tfnNI]")  # a necessary condition for a JSON container (the parser decides); it spares the parser the lines that cannot be JSON


def _trailing_json(value: str) -> tuple[str, str | None]:
    """Split a human field into its prose and a trailing JSON object or array."""
    lines = value.replace("\r\n", "\n").replace("\r", "\n").strip().splitlines()
    joined = "\n".join(lines)
    last = joined[-1:]  # the value must end the text: a line whose bracket has another closer is not tried (a failing parse costs a pass over the text)
    decoder = json.JSONDecoder()
    offset = 0  # where the line begins in `joined`: the rest of the text is read in place, not joined again for every line
    for index, line in enumerate(lines):
        start = offset + len(line) - len(line.lstrip())
        offset += len(line) + 1
        if not line.lstrip().startswith(("{", "[")) or _CLOSER[joined[start]] != last or _MAY_OPEN_JSON.match(joined, start) is None:
            continue
        try:
            parsed, end = decoder.raw_decode(joined, start)
        except (json.JSONDecodeError, RecursionError):
            continue
        if isinstance(parsed, (dict, list)) and _BLANK_TO_THE_END.match(joined, end):
            return "\n".join(lines[:index]).strip(), joined[start:].strip()
    return joined.strip(), None


# The code marks a field the example body of a response only needs to show (an ``exists`` check) with this text (answer_normalizer.BODY_PLACEHOLDER); the
# canonical check needs the mark in the body, the tester does not: the files print the example body without it.
BODY_PLACEHOLDER = "<значение присутствующего поля>"
_GONE = object()
_BODY_LABEL = re.compile(r"(?:^|\n)[^\S\n]*(?:Пример тела|Ожидаемое тело):[^\S\n]*\Z")
_BODY_LABEL_NOW = re.compile(r"(?:^|\n)[^\S\n]*(?:Пример тела|Ожидаемое тело|Часть ответа):[^\S\n]*\Z")  # of a set of ``PARTS_SHOWN``
_WHOLE_BODY, _PART_BODY = "Пример тела:", "Часть ответа:"


def _without_placeholders(value: Any) -> Any:
    """*value* without the fields that hold only the mark of the code; a container the removal empties goes too (``_GONE`` when nothing is left)."""
    if value == BODY_PLACEHOLDER:
        return _GONE
    if isinstance(value, dict):
        kept: Any = {key: item for key, own in value.items() if (item := _without_placeholders(own)) is not _GONE}
    elif isinstance(value, list):
        kept = [item for own in value if (item := _without_placeholders(own)) is not _GONE]
    else:
        return value
    return kept if kept or not value else _GONE


def readable_expectation(text: str, mark: Any = False) -> str:
    """The text of an expectation as the files print it: the example body (its last JSON block) without the fields that hold only the mark of the code, and
    with no block and no label «Пример тела:» when no field is left.  A text with no such field is returned as it is."""
    prose, body = _trailing_json(text)
    if body is None:
        return text
    label = _BODY_LABEL_NOW if (mark or 0) >= PARTS_SHOWN else _BODY_LABEL
    parsed = json.loads(body)
    cleaned = _without_placeholders(parsed)
    if cleaned == parsed:
        return text
    if cleaned is _GONE:
        return label.sub("", prose).strip()
    return (prose + ("\n" if label.search(prose) else "\n\n") if prose else "") + json.dumps(cleaned, ensure_ascii=False, indent=2)  # the body follows its label as it did


def _checked_whole(item: Mapping[str, Any]) -> bool:
    """The checks of an expectation hold the whole body of the response: a value of its root, or that it is an empty list."""
    return any(check["actual"].get("kind") == "http_body" and check["actual"].get("pointer") == "" and (check.get("expected") or {}).get("kind") == "literal"
               and (check["operator"] == "equals" or check["operator"] == "length_equals" and check["expected"].get("value") == 0) for check in item.get("assertions") or ())


def _labelled(text: str, whole: bool) -> str:
    """*text* with the label over its body saying what is under it: a body checked by some of its fields is a part of the answer, and the tester does not take the other fields for a fault."""
    lines = text.split("\n")
    for at in range(len(lines) - 2, -1, -1):  # the last label with a line under it
        if (label := lines[at].strip()) in (_WHOLE_BODY, "Ожидаемое тело:", _PART_BODY):
            if whole == (label == _PART_BODY):
                lines[at] = lines[at].replace(label, _WHOLE_BODY if whole else _PART_BODY)
            break
    return "\n".join(lines)


def labelled(text: str, item: Mapping[str, Any], case: Mapping[str, Any], mark: Any) -> str:
    """*text* of the expectation *item* with the label its set prints (the file of Postman takes its texts from here too)."""
    return text if (mark or 0) < PARTS_SHOWN or case["management"]["external_keys"].get("zephyr_scale") else _labelled(text, _checked_whole(item))


def _expected_texts(step: dict[str, Any], case: Mapping[str, Any], mark: Any) -> list[str]:
    """The expectations of a step as the files print them; in a set of ``PARTS_SHOWN`` the label over a body says whether it is the whole of it — not in a case with a Key of Zephyr, whose words are the person's."""
    return [text for item in step["expectations"] if (text := labelled(readable_expectation(item["text"], mark), item, case, mark)).strip()]


# a parameter group is shown once — the texts of its first case with a slot where the variants differ, and a
# table with a row per case; the slot becomes ``<имя параметра>``. The canonical keeps one case per variant.
SLOT = "\ue000"
EXPECTED_SLOT = "\ue001"  # the slot of an expected result in the .md: the value is the one of the table of variants, and the text says so


_TOKEN = re.compile(r"\d+(?:[.,]\d+)*|\w+|\W", re.S)


_PAIRS = ("()", "[]", "{}", "«»")


def _whole(tokens: list[str]) -> bool:
    """No bracket or quote of the tokens is left without its pair."""
    return all(tokens.count(opening) == tokens.count(closing) for opening, closing in _PAIRS) and all(tokens.count(quote) % 2 == 0 for quote in '"`')


def template_texts(texts: list[str]) -> tuple[str, list[str]]:
    """The common text of the variants with one slot, cut between whole words and numbers and never through a pair of brackets or quotes, and each variant's middle."""
    if len(set(texts)) == 1:
        return texts[0], []
    tokens = [_TOKEN.findall(text) for text in texts]
    head = len(os.path.commonprefix(tokens))
    tail = len(os.path.commonprefix([own[head:][::-1] for own in tokens]))
    while (head or tail) and not _whole(tokens[0][:head] + tokens[0][len(tokens[0]) - tail:]):  # the template as a whole keeps its pairs; the slot sits between them
        head, tail = (head, tail - 1) if tail else (head - 1, tail)
    rests = [own[head:] for own in tokens]
    middles = ["".join(rest[:len(rest) - tail]) for rest in rests]
    return "".join(tokens[0][:head]) + SLOT + "".join(tokens[0][len(tokens[0]) - tail:]), middles


def cut_places(texts: list[str], apart: bool) -> tuple[str, list[list[str]]]:
    """The common text of the variants with a slot at each place they differ, and the middles of each slot.  *apart* (a set of ``PLACES_APART``): where the texts have the
    same number of lines and more than one line differs, each line is cut on its own; else one slot."""
    if apart:
        lines = [text.split("\n") for text in texts]
        if len({len(own) for own in lines}) == 1 and sum(len(set(column)) > 1 for column in zip(*lines)) > 1:
            cut = [template_texts(list(column)) for column in zip(*lines)]
            return "\n".join(template for template, _ in cut), [middles for _, middles in cut if middles]
    template, middles = template_texts(texts)
    return template, [middles] if middles else []


def said_middle(middle: str, empty: str = '""') -> str:
    """The middle of a variant as a table says it: one with a blank at an edge is told apart by its quotes, one that puts nothing there by *empty*."""
    return empty if not middle else middle if middle == middle.strip() else json.dumps(middle, ensure_ascii=False)


def add_middles(into: list[list[str]], middles: list[str], empty: str = '""') -> None:
    """The middle of each variant of a slot, once, into the list of the variant."""
    for own, middle in zip(into, middles):
        shown = said_middle(middle, empty)
        if shown not in own:
            own.append(shown)


def place_of(found: list[tuple[str, ...]], middles: Sequence[str]) -> int:
    """The number of the place whose variants put *middles*: places that hold the same value in every variant are one."""
    if (vector := tuple(middles)) not in found:
        found.append(vector)
    return found.index(vector)


def numbered_slots(template: str, numbers: Sequence[int]) -> str:
    """*template* with its slots, in order, numbered by the places they hold."""
    first, *rest = template.split(SLOT)
    return first + "".join(f"{SLOT}{number}{SLOT}{part}" for number, part in zip(numbers, rest))


def place_names(values: list[tuple[str, ...]], expected: list[tuple[str, ...]], columns: list[tuple[str, ...]], parameter: str, word: str) -> list[str]:
    """The names of the places, of the values first, then of the expected results: one value place keeps the name of the parameter; an expected result that is a value sent is
    named as that value, another by *word* and, where there are several, by the number of its column among *columns*."""
    names = [f"значение {number}" for number in range(1, len(values) + 1)] if len(values) > 1 else [parameter] * len(values)
    return names + [names[values.index(place)] if place in values else word if len(columns) == 1 else f"{word} {columns.index(place) + 1}" for place in expected]


def named_slots(lines: list[str], names: Sequence[str], show: Any) -> list[str]:
    """Each numbered slot of *lines* said by the name of its place, *show* of it; a plain slot stays for the caller."""
    for number, name in enumerate(names):
        shown = show(name)
        lines = [line.replace(f"{SLOT}{number}{SLOT}", shown).replace(f"{EXPECTED_SLOT}{number}{EXPECTED_SLOT}", shown) for line in lines]
    return lines


def told_apart(cases: list[dict[str, Any]]) -> bool:
    """Whether each place where the texts of the variants differ stands within one line: a slot that takes in lines glues several places and loses what stands between."""
    steps = [[case["steps"][index] for case in cases] for index in range(len(cases[0]["steps"]))]
    fields = [[step[key] for step in own] for own in steps for key in ("action", "test_data")]
    fields += [[step["expectations"][at]["text"] for step in own] for own in steps for at in range(len(own[0]["expectations"]))]
    return not any("\n" in middle for texts in fields for middles in cut_places(texts, True)[1] for middle in middles)


def _group_view(group: dict[str, Any], mark: Any = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The first case of a group with slotted texts, and a row per case: its values, its expected results, its title.  Each place where the variants differ has its own cell; where
    there is more than one, ``slots`` of the view holds their names, and an expected result that is a value sent has no cell of its own.  A set built before ``PLACES_APART`` says them
    all in one cell, one built before ``PARTS_SHOWN`` without the value sent among the expected.  A set built by ``MARKS_KEPT`` says «(пусто)» where a variant puts nothing in the
    slot: «""» was typed there as it stands."""
    cases = group["cases"]
    view = json.loads(json.dumps(cases[0]))
    apart, empty = (mark or 0) >= PLACES_APART, "(пусто)" if (mark or 0) >= MARKS_KEPT else '""'
    found: dict[str, list[tuple[str, ...]]] = {"values": [], "expected": []}  # the places of the two columns, in the order they appear
    cuts: list[tuple[dict[str, Any], str, str, list[int]]] = []  # a field of the view, its column, the places of its slots

    def slot(owner: dict[str, Any], key: str, texts: list[str], column: str) -> None:
        owner[key], slots = cut_places(texts, apart)
        cuts.append((owner, key, column, [place_of(found[column], [said_middle(item, empty) for item in middles]) for middles in slots]))

    view["title"], _ = template_texts([case["title"] for case in cases])
    view["objective"], _ = template_texts([case["objective"] for case in cases])
    for step_index, step in enumerate(view["steps"]):
        steps = [case["steps"][step_index] for case in cases]
        for key in ("action", "test_data"):
            slot(step, key, [item[key] for item in steps], "values")
        for expectation_index, expectation in enumerate(step["expectations"]):
            variants = [item["expectations"][expectation_index] for item in steps]
            slot(expectation, "text", [item["text"] for item in variants], "expected")
            if len({item["text"] for item in variants}) > 1:
                continue
            for position, check in enumerate(expectation["assertions"]):  # one text for all: a pattern that differs is said in the table, or nothing tells it
                if (check.get("expected") or {}).get("kind") == "regex" and len(set(patterns := [item["assertions"][position]["expected"]["pattern"] for item in variants])) > 1:
                    place_of(found["expected"], [said_middle(f"образец: {pattern}", empty) for pattern in patterns])
    many = apart and max(len(found["values"]), len(found["expected"])) > 1
    columns = [place for place in found["expected"] if place not in found["values"]] if many else found["expected"]  # a value sent has its column already
    if many:
        view["slots"] = place_names(found["values"], found["expected"], columns, group["parameter"]["name"].replace("\n", " "), "Ожидаемый результат")
        for owner, key, column, numbers in cuts:
            owner[key] = numbered_slots(owner[key], [number + (len(found["values"]) if column == "expected" else 0) for number in numbers])
    parameter = group["parameter"]["id"]
    rows = []
    for index, case in enumerate(cases):
        values = [place[index] for place in found["values"]]
        if not values:  # no text differs: the variant as the design names it
            ref = next(ref for ref in case["design_refs"] if ref["parameter"] == parameter)
            values = [str(ref.get("value") or ref.get("bound") or ref.get("class"))]
        expected = [place[index] for place in columns]
        if not apart:  # a set built before keeps its bytes: one cell for all; before ``PARTS_SHOWN`` the value sent is not said again
            values, expected = dict.fromkeys(values), dict.fromkeys(item for item in expected if (mark or 0) >= PARTS_SHOWN or item not in values)
            values, expected = ["; ".join(values)], ["; ".join(expected)] if expected else []
        # what stands in an expected cell fills a slot of an expected result, which the step leaves to this table: the value sent stands again where it is expected back (№ 189)
        rows.append({"values": values, "expected": expected or ["—"], "title": case["title"]})
    return view, rows


def _leaves(value: Any, places: dict[tuple[int, str], int]) -> Iterable[tuple[int, str]]:
    """``(place, value)`` of the leaves of a literal: an object, an array and a string that holds one are opened.  A place is a number, the same for the
    same way down in every case (*places* hands them out); no recursion, and a way down is not copied at each level."""
    stack: list[tuple[int, Any]] = [(0, value)]
    while stack:
        place, item = stack.pop()
        if isinstance(item, str) and item.lstrip().startswith(("{", "[")):  # what parses from such a start is an object or an array
            try:
                item = json.loads(item)
            except (ValueError, RecursionError):
                pass
        if isinstance(item, (dict, list)) and item:
            pairs = item.items() if isinstance(item, dict) else enumerate(item)
            stack.extend((places.setdefault((place, str(key)), len(places) + 1), child) for key, child in pairs)
        else:
            yield place, json.dumps(item, ensure_ascii=False, sort_keys=True)


def _one_value_varies(cases: list[dict[str, Any]]) -> bool:
    """Whether at most one value of the inputs differs between *cases*, so that one slot can tell the truth.  A value is the row of what the cases give
    at a place.  The same row in places of different steps is one value (a body is sent, then asked for); in two places of one step it is two — the data
    of that step holds it twice, and one slot would take in what stands between."""
    places: dict[tuple[int, str], int] = {}
    given: dict[tuple[int, int, int], dict[int, str]] = {}  # (step or setup of the case, input, place) -> the value of each case
    for number, case in enumerate(cases):
        for holder, owner in enumerate([*case["steps"], *case.get("setup", [])]):  # the cases of a group have the same steps and setup
            for position, item in enumerate(owner["inputs"]):
                if item["source"]["kind"] == "literal":
                    for place, value in _leaves(item["source"]["value"], places):
                        given.setdefault((holder, position, place), {})[number] = value
    rows = [(holder, tuple(own.get(number) for number in range(len(cases)))) for (holder, _position, _place), own in given.items()]
    varying = [(holder, row) for holder, row in rows if len(set(row)) > 1]
    return len({row for _holder, row in varying}) <= 1 and len({holder for holder, _row in varying}) == len(varying)  # one row, once in a step


def _read_alike(cases: list[dict[str, Any]]) -> bool:
    """A section of a group prints the preconditions, the priority and the folder of its first case for all of them; an imported case (``--cases``) keeps its own."""
    return len({json.dumps([case["preconditions"], case["priority"], case["management"]["folder"]], ensure_ascii=False) for case in cases}) == 1


def _md_group(view: dict[str, Any], group: dict[str, Any], rows: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """A group for the ``.md`` alone (the ``.html`` and the CSV keep their bytes: the receipt of the set holds them): a literal of an input that differs has its slot too — the texts do not
    always tell the variants apart —, and the table gives the values they send, not the names the design calls them by (№ 155)."""
    cases = group["cases"]
    view = json.loads(json.dumps(view))
    name = "<" + group["parameter"]["name"].replace("\n", " ") + ">"
    found: list[list[str]] = [[] for _ in cases]
    for index in range(len(view["steps"])):
        for key in ("action", "test_data"):
            add_middles(found, template_texts([case["steps"][index][key] for case in cases])[1])
    told = any(found)  # the texts give the values themselves: the table of ``_group_view`` holds them, nothing is said twice
    places: dict[tuple[int, str], int] = {}
    for index, step in enumerate(view["steps"]):
        for position, item in enumerate(step["inputs"]):
            sources = [case["steps"][index]["inputs"][position]["source"] for case in cases]
            if item["target"].get("sensitive") or any(source["kind"] != "literal" for source in sources):
                continue
            given = [dict(_leaves(source["value"], places)) for source in sources]
            differing = [place for place in {place for own in given for place in own} if len({own.get(place) for own in given}) > 1]
            for place in differing:
                add_middles(found, [_leaf_shown(own.get(place)) for own in given])
            if differing and item["target"].get("location") in ("path", "query"):  # the address of the step is built from these: it takes the slot
                given_here = [_leaf_shown(own.get(differing[0])) for own in given]
                place = next((number for number in range(len(rows[0]["values"])) if [row["values"][number] for row in rows] == given_here), None)
                item["source"] = {**item["source"], "value": name if place is None or "slots" not in view else f"{SLOT}{place}{SLOT}"}
    if not told and all(found):  # else the variants would be named by the classes of the design
        rows = [{**row, "values": ["; ".join(values)]} for row, values in zip(rows, found)]
    return view, group, rows


def _leaf_shown(value: str | None) -> str:
    """A leaf of ``_leaves`` as a person reads it: a string as it is, a number or a word of JSON as JSON writes it; a place a variant has not."""
    if value is None:
        return "—"
    loaded = json.loads(value)
    return loaded if isinstance(loaded, str) else value


NUMBERS_FOLDED = 2  # ``setup_shown`` of a set built by the rule of v0.11: the own number of a case in its data is no difference of its group
MARKS_KEPT = 3  # and by the next rule: a «<метка прогона>» in a curl line stays as written, a variant that puts nothing says «(пусто)»
LINES_COUNTED = 4  # and by the next: a list of preconditions a step may name by number is whole and numbered; the legend of a curl line says what goes into a secret header
PARTS_SHOWN = 5  # and by the next, of v1.0: a request with an array in its body is put together, two records of one name are numbered in every file, a secret header has one list of names, and an expected result that is the value sent stands in the table of its group
PLACES_APART = 6  # and by the next: each place where the variants of a group differ has its own column and name, and variants that cannot be cut apart line by line are shown case by case
PRINTED_NOW = PLACES_APART  # the rule a set built today says in its receipt; the ones above are the rules of the sets already published
_ROW_NUMBER = "<номер строки>"
_OWN_NOTE = f"{_OWN} — подставьте номер из столбца „Номер строки“ своей строки: так данные кейсов не совпадут."


def _tag_marked(value: Any, number: str) -> Any:
    """*value* with the *number* of its case, where it stands right after the run mark, replaced by ``OWN_NUMBER``: «<метка прогона>-12» of the case 012; strings at any depth."""
    if isinstance(value, str):
        return re.sub(rf"(?<={re.escape(RUN_MARK)}[-_]){number}(?!\d)", _OWN, value)
    if isinstance(value, dict):
        return {key: _tag_marked(item, number) for key, item in value.items()}
    return [_tag_marked(item, number) for item in value] if isinstance(value, list) else value


def _own_numbered(group: dict[str, Any], tagged: bool = False) -> dict[str, Any] | None:
    """A copy of *group* with the own number of each case marked in what it says and sends, and the ``numbers``; None where a case has no number of its own.  *tagged*: the number as the
    model writes it after the run mark, without its zeros, and only there."""
    numbers = [own_number(case) for case in group["cases"]]
    if None in numbers or len(set(numbers)) != len(numbers):
        return None
    marking = _tag_marked if tagged else own_marked
    numbers = [str(int(number)) for number in numbers] if tagged else numbers
    cases = []
    for case, number in zip(group["cases"], numbers):
        marked = json.loads(json.dumps(case))
        for key in ("title", "objective", "preconditions"):
            marked[key] = marking(marked[key], number)
        for step in marked["steps"]:
            step.update({key: marking(step[key], number) for key in ("action", "test_data")})
            for expectation in step["expectations"]:
                expectation["text"] = marking(expectation["text"], number)
        for owner in [*marked["steps"], *marked.get("setup", [])]:
            for item in owner["inputs"]:
                if item["source"]["kind"] == "literal":
                    item["source"]["value"] = marking(item["source"]["value"], number)
        cases.append(marked)
    return {**group, "cases": cases, "numbers": numbers}


def _folds(cases: list[dict[str, Any]], mark: Any) -> bool:
    return (_one_value_varies(cases) and (not mark or _read_alike(cases))  # a set of v0.10 has no mark: its sections and their numbers are those of its files
            and ((mark or 0) < PLACES_APART or told_apart(cases)))


def shown_groups(document: dict[str, Any], mark: Any = False) -> list[dict[str, Any]]:
    """The parameter groups shown as one section: those whose cases differ in at most one value of their inputs and, in a set with a *mark*, read the same in what the section prints (``_read_alike``).  The others
    are shown case by case; the canonical keeps the group.  *mark* — ``setup_shown`` of the set: ``NUMBERS_FOLDED`` also takes a group that does so once the own number of each
    case is marked (its ``cases`` are the marked copies)."""
    groups = param_groups(document)
    text = json.dumps(document, ensure_ascii=False) if groups else ""
    if not groups or SLOT in text:  # a text of the document holds the mark of the slot: nothing is folded
        return []
    shown = []
    for group in groups:
        tagged = _own_numbered(group, tagged=True) if (mark or 0) >= PARTS_SHOWN and _OWN not in text else None
        if tagged and tagged["cases"] != group["cases"] and _folds(tagged["cases"], mark):  # else one slot takes in all that stands between a value and that number
            shown.append(tagged)
        elif _folds(group["cases"], mark):
            shown.append(group)
        elif (mark or 0) >= NUMBERS_FOLDED and _OWN not in text and (marked := _own_numbered(group)) and _folds(marked["cases"], mark):
            shown.append(marked)
    return shown


def mark_matters(document: Mapping[str, Any]) -> bool:
    """Whether the rule of a set can change what *document* or a part of it shows: it has a parameter group — the rules differ in the groups they fold and in the way they show one."""
    return bool(param_groups(dict(document)))


def _grouped_cases(document: dict[str, Any], labels: dict[str, Any] | None = None, mark: Any = False) -> list[tuple[dict[str, Any], dict[str, Any] | None, list[dict[str, str]]]]:
    """The cases as shown: a group at the place of its first case, its other cases folded into the group's table.  *labels* — the numbers of the set the
    reviewer read, in a set the code took cases out of: a group whose cases had numbers of their own there is not folded here."""
    groups = {group["cases"][0]["case_id"]: group for group in shown_groups(document, mark)
              if labels is None or len({labels[case["case_id"]] for case in group["cases"]}) == 1}
    folded = {case["case_id"] for group in groups.values() for case in group["cases"][1:]}
    shown = []
    for case in document["test_cases"]:
        if case["case_id"] in groups:
            view, rows = _group_view(groups[case["case_id"]], mark)
            rows = [{**row, "number": number} for row, number in zip(rows, groups[case["case_id"]].get("numbers", ()))] or rows
            shown.append((view, groups[case["case_id"]], rows))
        elif case["case_id"] not in folded:
            shown.append((case, None, []))
    return shown


def section_labels(document: dict[str, Any], mark: Any = False) -> dict[str, int]:
    """The number «ТК-n» of every case of a document as it is shown: the ordinal of its section (a group is one section)."""
    labels: dict[str, int] = {}
    for number, (case, group, _rows) in enumerate(_grouped_cases(document, mark=mark), 1):
        labels.update({item["case_id"]: number for item in (group["cases"] if group else [case])})
    return labels


def _number(extras: dict[str, Any] | None, number: int, case: dict[str, Any], group: dict[str, Any] | None) -> int:
    """The label of a section: its place in the shown set, or — in a set the code took cases out of — its place in the set the reviewer read."""
    labels = (extras or {}).get("labels")
    return number if labels is None else labels[(group["cases"][0] if group else case)["case_id"]]


def _notes(extras: dict[str, Any] | None, case: dict[str, Any]) -> list[tuple[str, str]]:
    return ((extras or {}).get("notes") or {}).get(case.get("case_id"), [])


def _facts(shown: list[tuple[dict[str, Any], dict[str, Any] | None, list[dict[str, str]]]], extras: dict[str, Any] | None) -> list[tuple[str, ...]]:
    """What the tester reads of every shown section in the table and under its title: ``(ТК-n, title, folder, technique, priority)``."""
    rows = []
    for number, (case, group, _rows) in enumerate(shown, 1):
        title = case["title"].replace(SLOT, "<" + group["parameter"]["name"].replace("\n", " ") + ">") if group else case["title"]
        rows.append((f"ТК-{_number(extras, number, case, group)}", title, case["management"]["folder"] or "—", _technique(case), _PRIORITIES[case["priority"]]))
    return rows


def _technique(case: dict[str, Any]) -> str:
    return technique_name(case["technique"]) if case.get("technique", "OTHER") != "OTHER" else "—"


def _overview(facts: list[tuple[str, ...]]) -> list[tuple[str, ...]]:
    """The table of the set, its head first; the folder and the technique columns only when some case has one."""
    keep = [index for index in range(5) if index not in (2, 3) or any(row[index] != "—" for row in facts)]
    return [tuple(row[index] for index in keep) for row in (("№", "Название", "Папка", "Техника", "Приоритет"), *facts)]


_WORDS = 100  # the first characters of a requirement in the table of coverage


def _coverage(document: dict[str, Any], shown: list[tuple[dict[str, Any], dict[str, Any] | None, list[dict[str, str]]]], extras: dict[str, Any] | None) -> list[tuple[str, str]]:
    """The requirements the shown cases cover, ``(source and the first words of the requirement, the cases that cover it)``; the internal IDs stay in the canon."""
    covered: dict[str, list[str]] = {}
    for number, (case, group, _rows) in enumerate(shown, 1):
        label = f"ТК-{_number(extras, number, case, group)}"
        for item in dict.fromkeys(item for own in (group["cases"] if group else [case]) for item in own["requirement_ids"]):
            covered.setdefault(item, []).append(label)
    return [(requirement_label(document, requirement["requirement_id"]), ", ".join(covered[requirement["requirement_id"]]))
            for requirement in document["requirements"] if requirement["requirement_id"] in covered]


def requirement_label(document: dict[str, Any], requirement_id: str) -> str:
    """A requirement as the tester reads it: where it stands in the sources and its first words, never its internal ID."""
    requirement = next(item for item in document["requirements"] if item["requirement_id"] == requirement_id)
    origins = {item["source_requirement_id"]: item["provenance"] for item in document["source_requirements"]}
    words = " ".join(requirement["text"].split())
    words = words if len(words) <= _WORDS else words[:_WORDS].rsplit(" ", 1)[0] + "…"
    source = "; ".join(dict.fromkeys(place for entry in requirement["provenance"] for place in origins.get(entry, [entry])))  # a source ID is no place: its own provenance is
    return f"{source} — «{words}»" if source else f"«{words}»"


def _case_count(document: dict[str, Any], shown: list[tuple[dict[str, Any], dict[str, Any] | None, list[dict[str, str]]]], extras: dict[str, Any] | None) -> str:
    """One count of the cases of the set, the one of the file for Zephyr, and — when parameter groups are folded into sections — where they are and into how many cases they unfold."""
    total, groups = len(document["test_cases"]), [(number, case, group) for number, (case, group, _rows) in enumerate(shown, 1) if group]
    if not groups:
        return str(total)
    names = ", ".join(f"ТК-{_number(extras, number, case, group)}" for number, case, group in groups)
    unfolded = sum(len(group["cases"]) for _number_, _case, group in groups)
    word = "кейс" if unfolded % 10 == 1 and unfolded % 100 != 11 else "кейса" if unfolded % 10 in (2, 3, 4) and unfolded % 100 not in (12, 13, 14) else "кейсов"
    if len(groups) == 1:
        return f"{total}. Параметрический раздел показан одним: {names} (в файле для Zephyr он развёрнут на {unfolded} {word})"
    return f"{total}. Параметрических разделов — {len(groups)}: {names} (в файле для Zephyr они развёрнуты на {unfolded} {word})"


_SETUP_TAIL = " — готовит автотест"  # the tail of a precondition line an autotest prepares (mode B)


def _prepared(extras: dict[str, Any] | None, case: dict[str, Any]) -> set[str]:
    """The precondition lines of *case* its setup prepares — only when the set is of mode B (``extras["setup_by_autotest"]``)."""
    if not (extras or {}).get("setup_by_autotest"):
        return set()
    lines = case["preconditions"]
    return {lines[item["precondition_index"]] for item in case.get("setup", []) if item["precondition_index"] < len(lines)}


# --- the data a setup holds and the words of its case do not say (В11, Ш6) ------------------------------------------------

_DATA_HEAD = "Данные подготовки"
_SERVICE_NAMES = frozenset(("import_name", "var"))  # the name of a module and of a variable: they say nothing about the data
_ANCHORS = ("name", "rule", "blueprint", "path")  # what tells whose values an item of a list holds
_NAMING_KEYS = frozenset(("name", "key", "field", "header", "param", "parameter"))  # their word may say what the value beside them is…
_VALUE_KEYS = frozenset(("value", "values", "val", "default", "content"))  # …of these
_HEADER_KEYS = frozenset(("header", "headers"))  # what stands under these is a header: its name is judged as in a step
_VALUE_LIMIT = 200  # as a literal in the view of the reviewer
_ADDED_LIMIT = 1000  # the whole addition of a precondition line
_DEPTH_LIMIT = 5
_Piece = tuple[str, int, int]  # a piece of the addition: its text, the values it holds, the brackets it opens (-1: closes)


def _joins(sign: str) -> bool:
    return sign.isalnum() or sign == "_"


def _said(value: str, words: str) -> bool:
    """*value* stands in *words* as a word of its own: not a part of a longer word, of a path or of a dotted name."""
    start = words.find(value)
    while start >= 0:
        before, after = words[max(start - 1, 0):start], words[start + len(value):start + len(value) + 2]
        if not (_joins(before) or before in ("/", ".", "-")) and not (_joins(after[:1]) or after[:1] in ("/", "-") or after[:1] == "." and _joins(after[1:])):
            return True
        start = words.find(value, start + 1)
    return False


def _one_line(text: str) -> str:
    """A word of a setup as it stands in a line: no sign that is not seen, every break a space, cut."""
    plain = " ".join(visible(text).split())
    return plain if len(plain) <= _VALUE_LIMIT else plain[:_VALUE_LIMIT] + "…"


def _scalar(value: Any) -> str:
    return ("true" if value else "false") if isinstance(value, bool) else str(value)


def _named(pairs: Iterable[tuple[str, Any]]) -> tuple[str, ...]:
    """The words a neighbour says a value is of: «password» as the name of a pair whose value is beside it (a header, a parameter, a setting)."""
    return tuple(item for key, item in pairs if str(key).lower() in _NAMING_KEYS and isinstance(item, str))


def _under(key: str, way: tuple[str, ...], named: tuple[str, ...]) -> tuple[str, ...]:
    """The keys a value under *key* is judged by: its way down and, for a value of a named pair, the name."""
    return (*way, *named) if key.lower() in _VALUE_KEYS else way


def _header_line(said: str) -> bool:
    """*said* holds a line «Authorization: …»: the name of a header and its value; the name before a comma or a bracket is a word («Печенье cookie, 200 г»)."""
    return any(":" in found[0] or "=" in found[0] for found in SECRET_HEADER_LINE.finditer(visible(said)))


def _in_secret_header(said: str, keys: Sequence[str], mark: Any) -> bool:
    """*said* is the value of a header a step hides by its name: under «headers» the rule of a step, anywhere the name of such a header, over the value or in it."""
    start = next((number for number, key in enumerate(keys, 1) if key.lower() in _HEADER_KEYS), len(keys))
    return any(_hidden_header(visible(key), mark) for key in keys[start:]) or any(SECRET_HEADER_LINE.search(visible(key) + ":") for key in keys) or _header_line(said)


def _hidden_header(name: str, mark: Any) -> bool:
    """A step hides the value of the header *name*: by the one list of names, in a set built before ``PARTS_SHOWN`` by the list of the curl line alone."""
    return secret_header_name(name) if (mark or 0) >= PARTS_SHOWN else _SECRET_HEADER.search(name) is not None


def _leaf_line(key: str, value: Any, keys: Sequence[str], mark: Any) -> str:
    """«key: value» of one leaf, the value hidden where a rule reads it as a password under any key of its way down (security, В11-У8)."""
    from tools.cases_import import hide_text  # the module reads the CSV this one writes: an import at the top would be a cycle

    said, name = _scalar(value), _one_line(key)
    if hide_text(name) != name or _header_line(name):
        return "значение скрыто"
    if _in_secret_header(said, keys, mark) or any(hide_text(line) != line for line in (f"{under}: {text}" for text in (said, visible(said)) for under in keys)):
        return f"{name}: значение скрыто"
    return f'{name}: "{_one_line(said)}"' if isinstance(value, str) else f"{name}: {_one_line(said)}"


def _joined(parts: list[list[_Piece]], separator: str) -> list[_Piece]:
    """The pieces of *parts* in a row, *separator* before every part with words but the first of them: a piece with none only counts what was not opened."""
    joined: list[_Piece] = []
    said = False
    for part in parts:
        if said and part[0][0]:
            part = [(separator + part[0][0], *part[0][1:]), *part[1:]]
        said = said or bool(part[0][0])
        joined += part
    return joined


def _leaves_at(value: Any, depth: int, way: tuple[Any, ...] = ()) -> dict[tuple[Any, ...], str]:
    """Way inside an item -> the value there, as far as ``_held`` opens it."""
    if not isinstance(value, (dict, list)) or depth > _DEPTH_LIMIT:
        return {way: repr(value)}
    pairs = value.items() if isinstance(value, dict) else enumerate(value)
    return {at: said for name, item in pairs for at, said in _leaves_at(item, depth + 1, (*way, name)).items()}


def _led(value: Sequence[Any], way: Sequence[str], mark: Any) -> list[tuple[str, ...]]:
    """For every item of a list of plain values the name it is the value of: the first word of a pair names the second; in a longer list the name of a secret header right before
    an item names it (a set of ``PARTS_SHOWN``), and what such a name hides names nothing."""
    if len(value) == 2:
        return [(), (value[0],) if isinstance(value[0], str) else ()]
    led: list[tuple[str, ...]] = [()] * len(value)
    if (mark or 0) < PARTS_SHOWN:
        return led
    in_headers = any(key.lower() in _HEADER_KEYS for key in way)
    for number, before in enumerate(value[:-1]):
        if isinstance(before, str) and not led[number]:
            name = visible(before)
            if header_alone(name) or in_headers and _HTTP_TOKEN.fullmatch(name) and secret_header_name(name):
                led[number + 1] = (before,)
    return led


def _held(key: str, value: Any, words: str, keys: tuple[str, ...], depth: int, mark: Any, at: tuple[Any, ...] = (), told: frozenset[tuple[Any, ...]] = frozenset()) -> list[list[_Piece]]:
    """The values of a literal under *key* that *words* do not say, a part each; a list of values is one part, a list of objects a group per item, led by what names it.
    Two items of a list that would read alike show the values they differ in, said or not (*told*: the ways, from the literal, *at* this one); two that are alike are one, counted."""
    if key in _SERVICE_NAMES or value is None:
        return []
    if value in ("", [], {}):  # an empty value is sent too: a field left out is another request; the words of the case may name it («пустой tagList»)
        return [] if key.lower() in words else [[(f"{_one_line(key)}: {json.dumps(value)}", 1, 0)]]
    way = keys if keys[-1:] == (key,) else (*keys, key)
    if not isinstance(value, (dict, list)):
        said = " ".join(_scalar(value).split()).lower()
        return [] if said and at not in told and _said(said, words) else [[(_leaf_line(key, value, way, mark), 1, 0)]]
    if depth > _DEPTH_LIMIT:  # the levels under the value itself
        return [[("", 1, 0)]]  # not opened: counted as one value more
    if isinstance(value, dict):
        named = _named(value.items())
        return [part for inner, item in value.items() for part in _held(str(inner), item, words, _under(str(inner), way, named), depth + 1, mark, (*at, inner), told)]
    if not any(isinstance(item, (dict, list)) for item in value):
        led = _led(value, way, mark)
        missing = [part[0] for number, item in enumerate(value) for part in _held(key, item, words, (*way, *led[number]), depth + 1, mark, (*at, number), told)]
        head = f"{_one_line(key)}: "  # said once, before the first value
        bare = [(text.removeprefix(head), held, opened) for text, held, opened in missing]
        return [[(head + bare[0][0], bare[0][1], 0), *((", " + text, held, opened) for text, held, opened in bare[1:])]] if bare else []
    def group_of(number: int, item: Any, ways: frozenset[tuple[Any, ...]]) -> tuple[list[list[_Piece]], list[_Piece]]:
        """``(parts not opened, the group)`` of one item: a group, or nothing opened and no group."""
        parts = _held(key, item, words, way, depth + 1, mark, (*at, number), ways)
        if not any(part[0][0] for part in parts):
            return parts, []
        anchor = next((name for name in _ANCHORS if isinstance(item.get(name), str) and item[name]), None) if isinstance(item, dict) else None
        if anchor:  # the item's own name leads it, said once; a name deeper in the item stays
            head = _leaf_line(anchor, item[anchor], (*way, anchor), mark)
            own = next((number for number, part in enumerate(parts) if part[0][0] == head), None)
            parts = [[(head, 1, 0)], *(part for number, part in enumerate(parts) if number != own)]
        return [], _joined(parts, ", ")

    read = [group_of(number, item, told) for number, item in enumerate(value)]
    uncounted = [part for parts, _group in read for part in parts]  # items with nothing that was opened: no group of their own, their values counted
    alike: dict[str, list[int]] = {}
    for number, (_parts, group) in enumerate(read):
        if group:
            alike.setdefault("".join(piece[0] for piece in group), []).append(number)
    if not alike:
        return uncounted
    for numbers in [numbers for numbers in alike.values() if len(numbers) > 1]:
        leaves = [_leaves_at(value[number], depth + 1) for number in numbers]
        differ = {spot for own in leaves for spot in own if any(other.get(spot) != own[spot] for other in leaves)}
        ways = told | {(*at, number, *spot) for number in numbers for spot in differ}
        for number in numbers:
            read[number] = group_of(number, value[number], ways)
    times: dict[tuple[str, str], list[int]] = {}
    for number, (_parts, group) in enumerate(read):
        if group:  # one line for two items only where they are one in fact: two that differ in a hidden value stay two
            times.setdefault(("".join(piece[0] for piece in group), repr(value[number])), []).append(number)
    pieces: list[_Piece] = []
    for position, numbers in enumerate(sorted(times.values())):
        group = read[numbers[0]][1]
        text, held, opened = group[0]
        head = f"{_one_line(key)}: " if position == 0 else ") "
        count = f"×{len(numbers)} " if len(numbers) > 1 else ""  # before the bracket: a cut of the line cannot take it from its item
        pieces += [(f"{head}{count}({text}", held, opened + (position == 0)), *group[1:]]
    return [[*pieces, (")", 0, -1)], *uncounted]


def _within(pieces: list[_Piece], words: tuple[str, str, str] = ("значение", "значения", "значений")) -> str:
    """The pieces that fit ``_ADDED_LIMIT``, the brackets closed, and the count of the values left out (*words*: what is counted)."""
    kept: list[str] = []
    size, unclosed, left, full = 0, 0, 0, False
    for text, held, opened in pieces:
        full = full or size + len(text) > _ADDED_LIMIT - 60  # once one does not fit, none after it: the line is a beginning, not a selection
        if text and not full:
            kept.append(text)
            size, unclosed = size + len(text), unclosed + opened
        else:
            left += held
    body = "".join(kept) + ")" * max(unclosed, 0)
    if not left:
        return body
    word = words[0] if left % 10 == 1 and left % 100 != 11 else words[1] if left % 10 in (2, 3, 4) and left % 100 not in (12, 13, 14) else words[2]
    return f"{body} … ещё {left} {word}".lstrip()


def _header_way(target: Mapping[str, Any]) -> tuple[str, ...]:
    """The key over an input that is a header, of the request or by the pointer into it; none over any other."""
    over = str(target.get("pointer") or "").lower().split("/")[:-1]
    return ("headers",) if target.get("location") == "header" or not _HEADER_KEYS.isdisjoint(over) else ()


def _setup_data(case: dict[str, Any], mark: Any) -> dict[str, str]:
    """Precondition line → what its setup holds and the preconditions do not say: a value a step alone says is used there, and nothing tells the tester to prepare it (№ 170).
    A line that holds such data already takes none.  *mark* — ``setup_shown`` of the set."""
    words = " ".join(" ".join(case["preconditions"]).split()).lower()
    lines = case["preconditions"]
    found: dict[str, list[list[_Piece]]] = {}
    for operation in case.get("setup", []):
        index = operation["precondition_index"]
        if index >= len(lines) or _DATA_HEAD in lines[index]:
            continue
        given = [(str(target.get("name") or str(target.get("pointer") or target.get("location")).rstrip("/").split("/")[-1]), source["value"], _header_way(target))
                 for source, target in ((item["source"], item["target"]) for item in operation["inputs"]) if source["kind"] == "literal" and not target.get("sensitive")]
        named = _named((name, value) for name, value, _way in given)
        for name, value, way in given:
            found.setdefault(lines[index], []).extend(_held(name, value, words, _under(name, way, named), 0, mark))
    return {line: _within(_joined(parts, "; ")) for line, parts in found.items() if parts}


# --- how to do what only a project action does: the words of its capability ---------------------------------------------------

_HOW_HEAD = "Как подготовить"
_STEP_HOW_HEAD = "Как выполнить"
_HOW_LIMIT = 600  # the words of one action: at 300 the recipe was cut in 353 cases of 382 of three live sets of Java by some 1–214 signs, at 600 in none; a case is not done by half of it
_QUOTED_SPAN = re.compile(r"(?<!\w)'[^']*'(?!\w)|\"[^\"]*\"")
_CODE_FILE = (r"(?:[\w.-]+/)*[\w.-]+\.(?:java|kt|py|ts|tsx|js|jsx|cs|go|rs|rb|php|scala|sql|ya?ml|json|xml|md|properties|toml|gradle|feature)\b"
              r"(?::\d+(?:-\d+)?(?:, ?\d+(?:-\d+)?)*)?")
_CODE_FILES = rf"(?<![\w/.-]){_CODE_FILE}(?:(?:, ?| и ){_CODE_FILE})*"
_REF_ASIDE = re.compile(rf" ?\( ?{_CODE_FILES} ?\)| как в {_CODE_FILES}")  # «(src/x.py:5-9)», «как в tests/conftest.py:90»
_REF_AHEAD = re.compile(rf"^{_CODE_FILES} ?(?:— ?|: |$)")  # «File.java:33-37 — words», or the whole piece
_REF_BEHIND = re.compile(rf" ?— ?{_CODE_FILES}\.?$")  # «words — File.java:33»
_NAMES_ONLY = re.compile(r"[A-Za-z_][\w.]*(?:,\s*[A-Za-z_][\w.]*)*")  # what is left of «openapi.yml: listPets, addPet»
_SAYS_REQUEST = re.compile(r"\b(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+/")


def _without_code_refs(text: str) -> str:
    """*text* (one space between words, as ``_how`` gives it: the expressions count on it) without the places of the code it was read from: a tester has
    no code.  A place inside a sentence stays, the sentence needs it."""
    kept: list[str] = []
    for piece in _REF_ASIDE.sub("", text).split("; "):
        rest = _REF_BEHIND.sub("", _REF_AHEAD.sub("", piece.strip()))
        if rest and not (rest != piece.strip() and _NAMES_ONLY.fullmatch(rest)):
            kept.append(rest)
    return "; ".join(kept)


def _cut(said: str) -> str:
    """The beginning of *said* within ``_HOW_LIMIT``: up to a part that «;» ends or else a word, never inside brackets or quotes — no address and no
    expression is left half; where neither is there in the second half, the signs alone."""
    quoted = {place for found in _QUOTED_SPAN.finditer(said) for place in range(found.start() + 1, found.end())}
    depth, parts, words = 0, [], []
    for place, sign in enumerate(said[:_HOW_LIMIT + 1]):
        if sign == " " and depth <= 0 and place not in quoted:
            (parts if said[place - 1:place] == ";" else words).append(place)
        depth += (sign in "([{«") - (sign in ")]}»")
    for places in (parts, words):
        if places and places[-1] >= _HOW_LIMIT // 2:
            return said[:places[-1]].rstrip(" ;,:—") + "…"
    return said[:words[-1] if words else _HOW_LIMIT].rstrip(" ;,:—") + "…"


def _how(capability: Mapping[str, Any]) -> str:
    """The words of one project action for a tester: the first entry of its provenance that says something — the recipe; the entries after it tell a machine how the results are
    read.  Nothing where the provenance only points at the code."""
    from tools.cases_import import hide_text  # the module reads the CSV this one writes: an import at the top would be a cycle

    said = next(filter(None, (_without_code_refs(" ".join(visible(item).split())) for item in capability["provenance"])), "")
    if not said:
        return ""
    said = hide_text(said)  # a password alone is hidden, the words around it stay; before the cut: no half of it is left
    return said.rstrip(".") if len(said) <= _HOW_LIMIT else _cut(said)


_CODED = re.compile(r"(?<![\w/.-])(?=\w*\d)(?=\w*[^\W\d_])\w{6,}(?!\w|[/(-]|\.\w)")  # a word of letters and digits that is no place, no path and no call


def _how_line(head: str, items: list[str]) -> str:
    """One line of the actions that fit, a password nowhere in it: only the words a rule reads as one are hidden (a name «…_token:» makes one of the word after it); the
    whole line where a rule still reads one, or where a word of letters and digits stands beside a hidden one: the name may have hidden the word before the value."""
    from tools.cases_import import hide_text  # the module reads the CSV this one writes: an import at the top would be a cycle

    body = _within(_joined([[(item, 1, 0)] for item in items], "; "), ("действие", "действия", "действий"))
    said = f"{head}: {body}" + ("" if body.endswith("…") else ".")
    line = hide_text(said)
    return f"{head} скрыто: похоже на пароль." if quoted_line_rule("", line) is not None or (line != said and _CODED.search(line)) else line


def _how_to(case: dict[str, Any], capabilities: Mapping[str, Mapping[str, Any]], mark: Any) -> tuple[dict[str, str], dict[str, str]]:
    """``(precondition line -> how its setups are done, step -> how it is done)`` for the project actions of *case*: a setup in the order it runs, a step
    where its own words name no request; an action is described once in a case.  Its name in the package tells a person nothing and is not said (№ 187): a
    second record points at the words by the number of the first, or of the precondition that has them.  A set built before (*mark*) keeps the name."""
    lines, described = case["preconditions"], {}  # capability -> (the precondition that says how, the record it says it of)
    numbers, named = _record_numbers(case), (mark or 0) < PARTS_SHOWN
    found: dict[str, list[str]] = {}
    for setup in sorted(case.get("setup") or [], key=lambda item: (item["precondition_index"], item["display_order"])):
        operation, index = setup["operation"], setup["precondition_index"]
        if operation["kind"] != "project_action" or index >= len(lines) or _HOW_HEAD in lines[index]:  # a case back through a CSV says it already
            continue
        capability = capabilities[operation["capability_id"]]
        which = ", ".join(f"{name} {number} из {total}" for (setup_id, name), (number, total) in numbers.items() if setup_id == setup["setup_id"])
        label = capability["action"] + (f" ({which})" if which else "") if named else which
        if operation["capability_id"] in described:
            if which:  # the record is still named, the action is not said again
                line, first = described[operation["capability_id"]]
                same = "" if named or line == index and not first else f", как {first}" if line == index else f", как в предусловии {line + 1}"
                found.setdefault(lines[index], []).append(f"{label} — так же{same}")
            continue
        words = _how(capability)
        if words:
            described[operation["capability_id"]] = (index, which)
            found.setdefault(lines[index], []).append(f"{label}: {words}" if label else words)
    steps: dict[str, str] = {}
    for step in case["steps"]:
        operation = step["operation"]
        if operation is None or operation["kind"] != "project_action" or operation["capability_id"] in described or _is_request(step) or _STEP_HOW_HEAD in step["test_data"] or _SAYS_REQUEST.search(f"{step['action']} {step['test_data']}"):
            continue
        capability = capabilities[operation["capability_id"]]
        words = _how(capability)
        if words:
            described[operation["capability_id"]] = (None, "")
            steps[step["step_id"]] = _how_line(_STEP_HOW_HEAD, [f"{capability['action']}: {words}" if named else words])
    return {line: _how_line(_HOW_HEAD, items) for line, items in found.items()}, steps


def _after(text: str, how: str) -> str:
    """*how* (an addition to a precondition) as it follows *text*, a sentence of its own."""
    return ("" if text.rstrip().endswith((".", "!", "?", ":", ";", "…")) else ".") + " " + how


def _data_tails(cases: list[dict[str, Any]], mark: Any) -> dict[str, str]:
    """What follows each precondition line of a section (one case, or the variants of a group: they read alike) — the data, numbered by variant where it differs."""
    data = [_setup_data(case, mark) for case in cases]
    tails = {}
    for line in cases[0]["preconditions"]:
        bodies = [own.get(line, "") for own in data]
        if not any(bodies):
            continue
        if len(set(bodies)) == 1:
            tail = f"{_DATA_HEAD}: {bodies[0]}."
        else:
            rows: list[str] = []
            size = 0
            for number, body in enumerate(bodies, 1):
                if body and (not rows or size + len(body) <= _ADDED_LIMIT - 120):  # the first always: a list of nothing tells nothing
                    rows.append(f"{number}: {body}")
                    size += len(rows[-1]) + 2
            left = sum(map(bool, bodies)) - len(rows)
            tail = f"{_DATA_HEAD} по вариантам — {'; '.join(rows)}" + (f"; … ещё вариантов: {left}." if left else ".")
        if quoted_line_rule("", tail) is not None:  # the whole addition once more: what no leaf showed on its own
            tail = f"{_DATA_HEAD} скрыты: похоже на пароль."
        tails[line] = tail
    return tails


_BY_NUMBER = re.compile(r"предусловию (\d{1,3})")  # the number of a precondition as the words of a step name it


def _lines_named(items: list[str], case: Mapping[str, Any], mark: Any, numbered: bool = False) -> list[str]:
    """One item of several lines — the cell of an imported case — as the list its steps number: «предусловию 3» is its third line.  *items* as they are where no step names a line of it,
    and in a set built before ``PARTS_SHOWN``.  *numbered*: the list is numbered in any case — lines that carry their numbers already (our CSV read back) then stand by them."""
    lines = [line for line in items[0].splitlines() if line.strip()] if (mark or 0) >= PARTS_SHOWN and len(items) == 1 else []
    carried = bool(lines) and all(re.match(rf"\s*{place}[.)]\s", line) for place, line in enumerate(lines, 1))
    named = [int(number) for step in case["steps"] for key in ("action", "test_data") for number in _BY_NUMBER.findall(step[key])] if len(lines) > 1 else []
    if not (named and 1 < max(named) <= len(lines)) and not (carried and numbered):
        return items
    return [re.sub(rf"^\s*{place}[.)]\s+", "", line) for place, line in enumerate(lines, 1)]  # a number the line has already is not said twice


_NUMBERED = re.compile(r"\s*\d{1,3}[.)]\s")  # a line of a cell that has a number of its own


def _numbered_cell(case: Mapping[str, Any], preconditions: list[str], records: Sequence[Sequence[Any]], prepared: bool, mark: int) -> str | None:
    """The cell of the preconditions of a CSV with their numbers, where a step of *records* — the rows of this case — names one of them, as the ``.md`` numbers the list it names
    it in (*prepared*: a setup of the set gives a value, so every list there is numbered).  ``None`` where the cell stays as it is: no step names a number of the list, a line of
    the cell has a number of its own (our CSV read back), or an item takes more than one line."""
    items = _lines_named(preconditions, case, mark, prepared)
    named = [int(number) for record in records for cell in record[19:22] for number in _BY_NUMBER.findall(str(cell))]
    if not (prepared or len(items) > len(preconditions)) or not named or not 1 <= max(named) <= len(items):
        return None
    if any("\n" in item for item in items) or any(_NUMBERED.match(line) for line in "\n".join(preconditions).split("\n")):
        return None
    return "\n".join(f"{number}. {item}" for number, item in enumerate(items, 1))


def _tailed(items: list[str], prepared: set[str]) -> list[str]:
    return [item + _SETUP_TAIL if item in prepared else item for item in items]


def _common_tailed(shown: list[tuple[dict[str, Any], dict[str, Any] | None, list[dict[str, str]]]], common: list[str], extras: dict[str, Any] | None) -> list[str]:
    """The common block: a line gets the tail only when every shown case prepares it — the block speaks for all of them."""
    prepared = set.intersection(*(_prepared(extras, case) for case, _group, _rows in shown)) if shown and common else set()
    return _tailed(common, prepared)


def _common_preconditions(shown: list[tuple[dict[str, Any], dict[str, Any] | None, list[dict[str, str]]]]) -> list[str]:
    """The preconditions word for word the same in every shown case, in a set of three cases or more."""
    cases = [case for case, _group, _rows in shown]
    return [item for item in cases[0]["preconditions"] if all(item in own["preconditions"] for own in cases)] if len(cases) >= 3 else []


def _counted(shown: list[tuple[dict[str, Any], dict[str, Any] | None, list[dict[str, str]]]], extras: dict[str, Any] | None) -> bool:
    """A step may name a precondition by its number — a setup of the set gives a value: every list is then whole, as the cell of Zephyr and the collection of Postman count it, and
    says its numbers.  Not in a set built before ``LINES_COUNTED``."""
    return ((extras or {}).get("setup_shown") or 0) >= LINES_COUNTED and any(case.get("setup") for case, _group, _rows in shown)


def _added_words(document: Mapping[str, Any], shown: list[tuple[dict[str, Any], dict[str, Any] | None, list[dict[str, str]]]], extras: Mapping[str, Any] | None) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """What the ``.md`` and the ``.html`` add to a case as its CSV does (:func:`_with_data`, «Как выполнить»), by section of *shown*: ``(precondition line -> the words after it, step -> how it is done)``."""
    mark = (extras or {}).get("setup_shown")
    if not mark:
        return [{} for _ in shown], [{} for _ in shown]
    data = [_data_tails(group["cases"] if group else [case], mark) for case, group, _rows in shown]
    capabilities = {item["capability_id"]: item for item in document["operation_capabilities"]}
    by_hand = not (extras or {}).get("setup_by_autotest")  # in mode B the autotest prepares
    how = [_how_to(case, capabilities, mark) if by_hand else ({}, {}) for case, _group, _rows in shown]
    added = [{line: " ".join(filter(None, (own.get(line), words.get(line)))) for line in {*own, *words}} for own, (words, _steps) in zip(data, how)]
    return added, [steps for _words, steps in how]


def _preconditions_said(shown: list[tuple[dict[str, Any], dict[str, Any] | None, list[dict[str, str]]]], extras: dict[str, Any] | None, added: list[dict[str, str]],
                        current: bool = True) -> tuple[list[str], list[tuple[list[str], bool]], bool]:
    """The preconditions as the ``.md`` and the ``.html`` say them: ``(the common block, by section (its own lines, whether one cell was split into them), whether the lists are numbered)``.
    *added* — of :func:`_added_words`; *current* — False for the files of an older profile."""
    counted = current and _counted(shown, extras)
    common = _common_preconditions(shown) if current and not counted else []
    common = [line for line in common if len({own.get(line, "") for own in added}) == 1]  # the block speaks for every case: its data too
    sections = []
    for (case, _group, _rows), more in zip(shown, added):
        kept = [item for item in case["preconditions"] if item not in common]
        own = [item + (_after(item, more[line]) if line in more else "") for line, item in zip(kept, _tailed(kept, _prepared(extras, case)))]
        read = _lines_named(own, case, (extras or {}).get("setup_shown") if current else None, counted)
        sections.append((read, len(read) > len(own)))
    said = [item + (_after(item, added[0][line]) if line in added[0] else "") for line, item in zip(common, _common_tailed(shown, common, extras))]
    return said, sections, counted


def _variant_columns(rows: list[dict[str, Any]]) -> tuple[bool, bool]:
    """A title column only when titles differ, an expected column only when some row expects more than its value."""
    return len({row["title"] for row in rows}) > 1, any(row["expected"] != ["—"] for row in rows)


def _variant_heads(rows: list[dict[str, Any]], name: str) -> tuple[list[str], list[str]]:
    """The heads of the columns of values and of expected results: one value under the name of the parameter, several numbered by their places."""
    values, expected = len(rows[0]["values"]), len(rows[0]["expected"])
    return ([name] if values == 1 else [f"значение {number}" for number in range(1, values + 1)],
            ["Ожидаемый результат"] if expected == 1 else [f"Ожидаемый результат {number}" for number in range(1, expected + 1)])


def _column_named(rows: list[dict[str, Any]]) -> str | None:
    """The kind of column the line on how to read a table of several places speaks of; None where no head bears a number."""
    values, expected = len(rows[0]["values"]), len(rows[0]["expected"])
    return "значение N" if values > 1 else "Ожидаемый результат N" if expected > 1 else None


def _html_variants(group: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    name = _html_text(group["parameter"]["name"])
    titled, expects = _variant_columns(rows)
    values, expected = _variant_heads(rows, name)
    head = ("<th>№</th>" + ("<th>Номер строки</th>" if "number" in rows[0] else "") + "".join(f"<th>{column}</th>" for column in [*values, *(expected if expects else [])])
            + ("<th>Вариант</th>" if titled else ""))
    body = "".join(
        f"<tr><td>{number}</td>" + (f"<td>{row['number']}</td>" if "number" in row else "") + "".join(f"<td>{_html_text(cell)}</td>" for cell in [*row["values"], *(row["expected"] if expects else [])])
        + (f"<td>{_html_text(row['title'])}</td>" if titled else "") + "</tr>"
        for number, row in enumerate(rows, 1))
    note = f"<p>{_OWN_NOTE}</p>" if "number" in rows[0] else ""
    if column := _column_named(rows):
        note = f"<p><code>&lt;{column}&gt;</code> в шагах — столбец «{column}» своей строки.</p>" + note
    return (f"<h3>Варианты данных</h3><p>Параметр «{name}»: кейс на каждую строку.</p>{note}"
            f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")


def _markdown_variants(group: dict[str, Any], rows: list[dict[str, Any]]) -> list[str]:
    name = escape_human(group["parameter"]["name"], cell=True)
    titled, expects = _variant_columns(rows)
    values, expected = _variant_heads(rows, name)
    head = ["№", *(["Номер строки"] if "number" in rows[0] else []), *values, *(expected if expects else []), *(["Вариант"] if titled else [])]
    column = _column_named(rows)
    how = [f"`<{column}>` в шагах — столбец «{column}» своей строки.", ""] if column else []
    lines = ["", "**Варианты данных**", "", f"Параметр «{name}»: кейс на каждую строку.", "", *how, *([_OWN_NOTE, ""] if "number" in rows[0] else []),
             "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for number, row in enumerate(rows, 1):
        cells = [str(number), *([row["number"]] if "number" in row else []), *row["values"], *(row["expected"] if expects else []), *([row["title"]] if titled else [])]
        lines.append("| " + " | ".join(escape_human(cell, cell=True) for cell in cells) + " |")
    return lines


def _html_text(value: str) -> str:
    return html.escape(value, quote=True).replace("\n", "<br>")


def _json_html(value: str) -> str:
    return f'<pre><code class="language-json">{html.escape(value, quote=True)}</code></pre>'


def _literal_url_value(value: Any) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    if isinstance(value, (dict, list)):
        return _compact_json(value)
    return str(value)


def _taken_outputs(value: Any) -> set[tuple[str, str]]:
    """``(setup, output)`` of every output of a setup that *value* — the steps and the setups of a case — takes."""
    taken, rest = set(), [value]  # a list, not a call in a call: a value of a document may be nested without end
    while rest:
        item = rest.pop()
        if isinstance(item, dict):
            if item.get("kind") == "setup_output":
                taken.add((item["setup_id"], item["output_id"]))
            rest.extend(item.values())
        elif isinstance(item, list):
            rest.extend(item)
    return taken


def _record_numbers(case: dict[str, Any]) -> dict[tuple[str, str], tuple[int, int]]:
    """``(setup, output) -> (number, of how many)`` where two or more setups of one precondition give an output of one name (two records booked
    for one line), numbered in the order the setups run; an output its name alone tells, or nothing in the case takes, has none."""
    given: dict[tuple[int, str], list[str]] = {}
    for item in sorted(case.get("setup") or [], key=lambda row: row["display_order"]):
        for output in item["outputs"]:
            given.setdefault((item["precondition_index"], output["output_id"]), []).append(item["setup_id"])
    taken = _taken_outputs([case["steps"], case.get("setup") or []])
    return {(setup_id, name): (number, len(ids)) for (_line, name), ids in given.items() if len(ids) > 1 and any((item, name) in taken for item in ids) for number, setup_id in enumerate(ids, 1)}


def _orders(case: dict[str, Any], *, numbered: bool = False) -> dict[Any, Any]:
    """``id -> number`` of the case for the text a tester reads: a step by its display order, a setup (canonical 1.2.0) by the number of the
    precondition line it prepares (from 1) — the ids never collide (``STEP-…``, ``SETUP-…``).  *numbered*: the records of ``_record_numbers`` too."""
    return {**{step["step_id"]: step["display_order"] for step in case["steps"]},
            **{item["setup_id"]: item["precondition_index"] + 1 for item in case.get("setup") or []},
            **(_record_numbers(case) if numbered else {})}


def _all_numbered(mark: Any) -> bool:
    """Every file of a set of this rule numbers two records of one name, not only the .md and the CSV of a set of cases only: one variable never stands for both."""
    return (mark or 0) >= PARTS_SHOWN


def _record(source: dict[str, Any], display_orders: dict[Any, Any] | None) -> str:
    """The output of a setup as a text names it: « appointment_id 1 из 2,» where the name alone does not say which record."""
    found = (display_orders or {}).get((source["setup_id"], source["output_id"]))
    return source["output_id"] if found is None else f"{source['output_id']} {found[0]} из {found[1]},"


def _setup_origin(source: dict[str, Any], display_orders: dict[str, int] | None) -> str:
    number = (display_orders or {}).get(source["setup_id"])
    return f"подготовки к предусловию {number}" if number is not None else f"подготовки {source['setup_id']}"


def _url_placeholder(source: dict[str, Any], display_orders: dict[str, int] | None) -> str:
    """Tell a manual tester where a non-literal URL value comes from; never a secret handle."""
    kind = source["kind"]
    if kind == "step_output":
        number = (display_orders or {}).get(source["step_id"])
        origin = f"шага {number}" if number is not None else f"шага {source['step_id']}"
        return f"<{source['output_id']} из {origin}>"
    if kind == "fixture":
        return f"<фикстура {source['name']}>"
    if kind == "environment":
        return f"<переменная окружения {source['name']}>"
    if kind == "setup_output":
        return f"<{_record(source, display_orders)} из {_setup_origin(source, display_orders)}>"
    return f"<{source['safe_label']}>" if kind == "secret_handle" else f"<{kind}>"  # a kind no branch knows: its name, never a KeyError


_URL_UNSAFE = frozenset("%&#?+= ")  # the signs that would break the address a tester reads; a letter of any alphabet, «:» and «<метка прогона>» stay as they are


def _readable_quote(value: str, *, slash: bool = False, marked: bool = False) -> str:
    """*value* for the address in the text of a step: a sign that breaks the address (a control or a sign no one sees included) as ``%XX``, the rest as it is.
    *marked*: a mark of the code in it stays as it is, the file says it in words afterwards (№ 194)."""
    def coded(text: str) -> str:
        return "".join("".join(f"%{byte:02X}" for byte in char.encode("utf-8")) if char in _URL_UNSAFE or char == "/" and slash or not char.isprintable() else char for char in text)

    return "".join(part if number % 2 else coded(part) for number, part in enumerate((_PLACEHOLDER_OR_MARK if marked else _PLACEHOLDER).split(value)))  # a «<метка прогона>» is the model's word for what to put there: as it is


_PLACEHOLDER = re.compile(r"(<[^<>\n]*>)")
_PLACEHOLDER_OR_MARK = re.compile(rf"(<[^<>\n]*>|[{SLOT}{EXPECTED_SLOT}{_OWN}])")


def _http_url(step: dict[str, Any], display_orders: dict[str, int] | None = None, marked: bool = False) -> str | None:
    operation = step["operation"]
    if operation is None or operation["kind"] != "http":
        return None
    path = operation["path"]
    query: list[str] = []
    for item in sorted(step["inputs"], key=lambda row: row["display_order"]):
        target, source = item["target"], item["source"]
        if target["location"] not in {"path", "query"}:
            continue
        if source["kind"] == "literal" and not target.get("sensitive"):
            value = _literal_url_value(source["value"])
            path_value, query_value = _readable_quote(value, slash=True, marked=marked), _readable_quote(target["name"]) + "=" + _readable_quote(value, marked=marked)
        else:
            # A dynamic or sensitive value cannot be printed; a readable placeholder replaces
            # the bare ``{name}`` so the tester knows what to substitute.
            path_value = _url_placeholder(source, display_orders)
            query_value = _readable_quote(target["name"]) + "=" + path_value
        if target["location"] == "path":
            path = path.replace("{" + target["name"] + "}", path_value)
        else:
            query.append(query_value)
    return path + ("?" + "&".join(query) if query else "")


# a value the model wrote in brackets or quotes is one value, whatever blanks stand inside it; round and square brackets and quotes only right after «=», so that
# the signs of the sentence around an address are not taken for them
_BRACKETED = re.compile(r"""\{(?:[^{}\n]|\{[^{}\n]{0,300}\}){0,300}\}|<(?:[^<>\n]|<[^<>\n]{0,300}>){0,300}>|«(?:[^«»\n]|«[^«»\n]{0,300}»){0,300}»"""
                        r"""|(?<==)\[[^\[\]\n]{0,300}\]|(?<==)\([^()\n]{0,300}\)|(?<==)"(?=[^\s"])[^"\n]{0,300}(?<!\s)"|(?<==)'(?=[^\s'])[^'\n]{0,300}(?<!\s)'""")


def _human_action(step: dict[str, Any], display_orders: dict[str, int] | None = None, marked: bool = False, whole: bool = False) -> str:
    """The action of *step* with its address resolved.  *whole*: a value of the query written in brackets or quotes is replaced whole (a set of ``PARTS_SHOWN``)."""
    action = step["action"]
    operation = step["operation"]
    url = _http_url(step, display_orders, marked)
    if url is None or operation is None:
        return action
    signature = f"{operation['method']} {operation['path']}"
    resolved = f"{operation['method']} {url}"
    # the token as the model may have written it, with a query of its own: when the inputs say the query, the resolved address replaces all of it
    value = rf"(?:{_BRACKETED.pattern}|[^\s<])" if whole else r"(?:<[^<>\n]*>|[^\s<])"
    token = re.compile(re.escape(signature) + (rf"(?:\?{value}*)?" if "?" in url else ""))
    found = token.search(action)
    if found:
        written = found.group(0)
        kept = len(written.rstrip(".,;:!)»\"'"))  # the sign that ends the sentence is not the end of the address
        if whole:
            kept = max([kept, *(value.end() for value in _BRACKETED.finditer(written))])  # nor is the closing sign of its last value
        end = found.start() + kept
        action = action[:found.start()] + resolved + action[max(end, found.start() + len(signature)):]
    elif resolved not in action:
        action = f"{action.rstrip('.')} — {resolved}."
    return action


def step_texts(case: dict[str, Any], mark: Any = False) -> list[tuple[str, str, str]]:
    """``(action, data, expected)`` of each step of *case* as the document of cases shows it: the action with its address resolved (``<ownerId из шага 1>``), the data the model
    wrote, the expectations as a person reads them — the same texts, one place for the document and the page of the acceptance.  *mark* — ``setup_shown`` of the set."""
    orders = _orders(case, numbered=_all_numbered(mark))
    whole = (mark or 0) >= PARTS_SHOWN
    return [(_human_action(step, orders, whole=whole), step["test_data"], "\n\n".join(_expected_texts(step, case, mark))) for step in case["steps"]]


def _html_action(step: dict[str, Any], display_orders: dict[str, int] | None = None, marked: bool = False) -> str:
    return _html_text(_human_action(step, display_orders, marked, whole=marked))


_VERBS = frozenset(("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"))
_REQUEST_ARGS = frozenset(("method", "path", "body", "params", "parameters", "query", "headers", "session"))  # session: cookies, Postman keeps them
_SECRET_HEADER = re.compile(r"authorization|cookie|token|secret|password|api[-_]?key", re.I)
_HTTP_TOKEN = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+")  # RFC 9110 token: the name of a header or a form field, never «@», «=» or a space
_TEMPLATE = re.compile(r"(?<!\{)\{[^{}]+\}(?!\})")  # a path template ``{name}`` left unfilled (not a ``{{variable}}``)


def _shell(value: str) -> str:
    """One bash argument: Postman's import reads the bash form of curl; a quote inside stays inside."""
    return "'" + value.replace("'", "'\\''") + "'"


def _variable(source: dict[str, Any], display_orders: dict[str, int], setups: dict[str, int], legend: dict[str, str], apart: bool = True) -> str:
    """The Postman variable of a value the file must not or cannot carry, with its line of the legend; never a secret.  *apart*: two values of one name in a request are
    two variables — not in a set built before ``MARKS_KEPT``, whose files are rebuilt as they were."""
    kind = source["kind"]
    tail = kind
    if kind == "step_output":
        name, line, tail = source["output_id"], f"{source['output_id']} из ответа шага {display_orders[source['step_id']]}", f"шаг{display_orders[source['step_id']]}"
    elif kind == "setup_output":
        name, line, tail = source["output_id"], f"{_record(source, display_orders)} из подготовки к предусловию {setups[source['setup_id']] + 1}", f"подготовка{setups[source['setup_id']] + 1}"
        found = display_orders.get((source["setup_id"], name))
        if found is not None:  # two records of one name are two variables
            name, tail = f"{name}_{found[0]}", f"{tail}_{found[0]}"
    elif kind == "environment":
        name, line = source["name"], f"переменная окружения {source['name']}"
    elif kind == "fixture":
        name, line = source["name"], f"фикстура {source['name']}"
    elif kind == "secret_handle":
        name, line = source["safe_label"], "секрет, в файл не попадает"
    else:  # a kind no branch knows: its name, never a KeyError
        name, line = str(kind), str(kind)
    if apart and kind != "environment" and legend.get(name, line) != line:  # an output is named once in its step alone: a name that stands for another source gets its own variable; an environment variable is one by its name
        name = f"{name}_{tail}"
    legend.setdefault(name, line)
    return "{{" + name + "}}"


class RequestWriter:
    """What the builders of a request write for each value of the machine layer — the curl line of the CSV and the collection of Postman (``collection_postman``) differ
    here alone.  This one is the curl line: every literal as it is, a variable by the name the record gives it."""

    def __init__(self, display_orders: dict[str, int], setups: dict[str, int], legend: dict[str, str], marks: bool = False, said: str | None = None, parts: bool = False) -> None:
        """*said*: the action of the step, which every file prints; None in a set built before ``LINES_COUNTED``.  *parts*: the set is built by ``PARTS_SHOWN``."""
        self.display_orders, self.setups, self.legend, self.marks, self.said, self.parts = display_orders, setups, legend, marks, said, parts

    def _around_marks(self, value: str, encode: Any) -> str:
        """*value* encoded for a URL; the run label stays as written where the set is built by ``MARKS_KEPT`` (the tester puts a word there)."""
        return RUN_MARK.join(map(encode, value.split(RUN_MARK))) if self.marks else encode(value)

    def base(self, name: str, line: str) -> str:
        """The address of a service, the first thing of a URL."""
        self.legend.setdefault(name, line)
        return "{{" + name + "}}"

    def variable(self, source: dict[str, Any], place: str) -> str:
        """The variable of a value the request cannot carry, at *place*: ``path``, ``query``, ``header``, ``body`` (a member) or ``whole`` (the whole body)."""
        return _variable(source, self.display_orders, self.setups, self.legend, self.marks)

    def secret_name(self, name: str) -> bool:
        return _hidden_header(name, PARTS_SHOWN if self.parts else None)

    def secret_header(self, name: str, source: dict[str, Any], value: Any) -> str:
        """The variable of a header that may hold a secret: its line says where the value comes from, never the value."""
        line = "секрет, в файл не попадает"
        if self.said is not None and source["kind"] in ("step_output", "setup_output"):
            scheme = "как в документе (бывает «Bearer » или «Token »)" if self.parts else "если проект его ждёт (например «Bearer »)"  # a set built earlier keeps its words
            before = f" вместе со словом перед ним, {scheme}" if name.casefold() == "authorization" else ""
            line = f"{value}{before}; значение в файл не попадает"
        elif self.said is not None and source["kind"] == "literal" and isinstance(value, str) and value.strip() and _said(value, self.said):
            line = "значение названо в шаге"
        self.legend.setdefault(name, line)
        return "{{" + name + "}}"

    def segment(self, value: Any) -> str:
        """A literal that fills a ``{name}`` of the path."""
        return self._around_marks(_literal_url_value(value), lambda part: quote(part, safe=""))

    def pair(self, name: str, value: Any) -> str:
        """``name=value`` of the query."""
        return urlencode([(name, "")]) + self._around_marks(_literal_url_value(value), quote_plus)

    def text(self, value: Any) -> str:
        """A literal where nothing can be escaped: a header, a field of a form, the path of a project action."""
        return _literal_url_value(value)

    def dumps(self, value: Any) -> str:
        """The JSON body of an ``http`` operation."""
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    def dumps_whole(self, value: Any) -> str:
        """The body a project action holds as one literal."""
        return _compact_json(value)


class _Members(dict):  # type: ignore[type-arg]
    """An object the pointers of a body make, member by member: a value the model wrote whole is a plain one, whatever its keys."""


class _NoShape(Exception):
    """The pointers of a body do not say its shape."""


_UNSAID = object()  # no body beside the step to compare with: a setup has none


def _with_arrays(made: Any, said: Any) -> Any:
    """*made* with every object whose members are numbered from 0 with none left out as an array; ``_NoShape`` where the numbers do not make one, or where *said* — the
    same place of the body the person reads — is not of that shape: a pointer names an item of an array and a member «0» of an object alike."""
    if not isinstance(made, _Members):
        return made
    if not any(name.isdigit() for name in made):
        if said is not _UNSAID and not (isinstance(said, dict) and set(said) == set(made)):
            raise _NoShape
        return {name: _with_arrays(value, _UNSAID if said is _UNSAID else said[name]) for name, value in made.items()}
    numbers = [str(number) for number in range(len(made))]
    if set(made) != set(numbers) or said is not _UNSAID and not (isinstance(said, list) and len(said) == len(made)):
        raise _NoShape
    return [_with_arrays(made[name], _UNSAID if said is _UNSAID else said[place]) for place, name in enumerate(numbers)]


def _said_body(step: Mapping[str, Any]) -> Any:
    body = _trailing_json(step.get("test_data") or "")[1]
    return _UNSAID if body is None else json.loads(body)


def _http_parts(step: dict[str, Any], writer: RequestWriter) -> tuple[str, str, list[tuple[str, str]], str | None] | None:
    """Method, URL, headers and JSON body of an ``http`` operation; None when its body cannot be put together from the pointers."""
    operation = step["operation"]
    name = operation["base_url_source"]["name"]
    base = writer.base(name, f"адрес стенда (переменная окружения {name})")
    path, query, headers, body, sentinels = operation["path"], [], [], None, {}
    numbered = False
    for item in sorted(step["inputs"], key=lambda row: row["display_order"]):
        target, source = item["target"], item["source"]
        literal = source["kind"] == "literal"
        value = source["value"] if literal else writer.variable(source, target["location"])  # a variable is named in the legend even where a secret header takes its place
        if target["location"] == "path":
            path = path.replace("{" + target["name"] + "}", writer.segment(value) if literal else value)
        elif target["location"] == "query":
            query.append(writer.pair(target["name"], value) if literal else urlencode([(target["name"], "")]) + value)
        elif target["location"] == "header":
            headers.append((target["name"], writer.secret_header(target["name"], source, value) if writer.secret_name(target["name"]) else writer.text(value) if literal else value))
        else:
            tokens = [token.replace("~1", "/").replace("~0", "~") for token in target["pointer"].split("/")[1:]]
            if not literal:  # the variable goes into the body after the dump: bare for a number, quoted for a string
                sentinels[f"{len(sentinels)}"] = value if item["semantic_type"].get("type", item["semantic_type"].get("representation")) != "string" else f'"{value}"'
                value = list(sentinels)[-1]
            if not tokens:
                body = value
                continue
            numbered = numbered or any(token.isdigit() for token in tokens)
            if numbered and not writer.parts or body is not None and not isinstance(body, dict):
                return None  # a body that is not an object, or an array in a set built before ``PARTS_SHOWN``
            body = _Members() if body is None else body
            holder = body
            for token in tokens[:-1]:
                holder = holder.setdefault(token, _Members())
                if not isinstance(holder, dict):
                    return None
            holder[tokens[-1]] = value
    if _TEMPLATE.search(path):
        return None
    text = None
    if body is not None:
        try:
            text = writer.dumps(_with_arrays(body, _said_body(step)) if numbered else body)
        except _NoShape:
            return None
        for sentinel, variable in sentinels.items():
            text = text.replace(writer.dumps(sentinel), variable)
        headers.extend(_json_type(headers, writer))
    return operation["method"], base + path + ("?" + "&".join(query) if query else ""), headers, text


def _json_type(headers: Sequence[tuple[str, str]], writer: RequestWriter) -> list[tuple[str, str]]:
    """The type of the body, where the step gives none of its own: a check of a wrong type is sent with the one type it says (a set built before ``PARTS_SHOWN`` keeps both)."""
    return [] if writer.parts and any(name.casefold() == "content-type" for name, _value in headers) else [("Content-Type", "application/json")]


def _action_parts(step: dict[str, Any], writer: RequestWriter) -> tuple[str, str, list[tuple[str, str]], str | None, list[str]] | None:
    """Method, URL, headers, body and form fields of a project action of the strict form; None for any other action (its helper builds the request)."""
    args = {item["target"].get("name"): item["source"] for item in step["inputs"]}
    if any(item["target"]["location"] != "arg" for item in step["inputs"]) or not {"method", "path"} <= set(args) or set(args) - _REQUEST_ARGS:
        return None
    method, path = args["method"], args["path"]
    if method["kind"] != "literal" or not isinstance(method["value"], str) or method["value"] not in _VERBS or path["kind"] != "literal" or not isinstance(path["value"], str):
        return None
    if not path["value"].startswith("/") or _TEMPLATE.search(path["value"]):
        return None
    base = writer.base("baseUrl", "адрес стенда")
    query, form, headers, body = [], [], [], None
    for name in ("params", "parameters", "query"):
        source = args.get(name)
        if source is None:
            continue
        if source["kind"] != "literal" or not isinstance(source["value"], dict):
            return None
        pairs = [(key, item) for key, value in source["value"].items() for item in (value if isinstance(value, list) else [value])]
        if name == "query" or method["value"] in {"GET", "HEAD"}:
            query.append("&".join(writer.pair(key, item) for key, item in pairs))
        else:
            form.extend(f"{key}={writer.text(item)}" for key, item in pairs)  # --data-urlencode encodes the value itself
    if "headers" in args:
        if args["headers"]["kind"] != "literal" or not isinstance(args["headers"]["value"], dict):
            return None
        headers = [(key, writer.secret_header(key, args["headers"], value) if writer.secret_name(key) else writer.text(value)) for key, value in args["headers"]["value"].items()]
    if "body" in args:
        source = args["body"]
        if form or source["kind"] == "literal" and not isinstance(source["value"], (dict, list)):
            return None
        body = writer.dumps_whole(source["value"]) if source["kind"] == "literal" else writer.variable(source, "whole")
        headers.extend(_json_type(headers, writer))
    address = writer.text(path["value"])
    target = address + ("&" if "?" in path["value"] else "?") + "&".join(item for item in query if item) if any(query) else address
    return method["value"], base + target, headers, body, form


def request_parts(step: dict[str, Any], writer: RequestWriter) -> tuple[str, str, list[tuple[str, str]], str | None, list[str]] | None:
    """Method, URL, headers, body and form fields of a step as *writer* writes its values; None when the machine layer does not say the whole request (no request is better than a
    wrong one) or when a part of it would become another header or argument."""
    operation = step["operation"]
    if operation is None:
        return None
    if operation["kind"] == "http":
        parts = _http_parts(step, writer)
        if parts is None:
            return None
        method, url, headers, body, form = (*parts, [])
    else:
        action = _action_parts(step, writer)
        if action is None:
            return None
        method, url, headers, body, form = action
    if not all(_HTTP_TOKEN.fullmatch(name) for name in [*(name for name, _value in headers), *(field.split("=", 1)[0] for field in form)]):
        return None  # a name from the canon of the model: «@» before «=» or at the head of -H makes curl read a local file
    said = " ".join((method, url, *(f"{name}: {value}" for name, value in headers), body or "", *form))
    if "\r" in said or "\n" in said:
        return None  # one line each: a line break in a header, the path, the query or a form value would make another header or argument
    return method, url, headers, body, form


def request_block(step: dict[str, Any], display_orders: dict[str, int], case: dict[str, Any], shown: int = 0) -> str | None:
    """The approved block «Запрос curl …» of an HTTP step: the head, one curl line and the legend of its variables; None when
    ``request_parts`` gives none.  *shown* — ``setup_shown`` of the set."""
    setups = {item["setup_id"]: item["precondition_index"] for item in case.get("setup") or []}
    legend: dict[str, str] = {}
    parts = request_parts(step, RequestWriter(display_orders, setups, legend, shown >= MARKS_KEPT, step["action"] if shown >= LINES_COUNTED else None, shown >= PARTS_SHOWN))
    if parts is None:
        return None
    method, url, headers, body, form = parts
    line = ["curl", "-X", method, _shell(url), *(word for name, value in headers for word in ("-H", _shell(f"{name}: {value}")))]
    line += ["--data-raw", _shell(body)] if body is not None else [word for field in form for word in ("--data-urlencode", _shell(field))]
    # the address of the stand first, then the variables in the order of the request
    names = sorted(legend, key=lambda name: not legend[name].startswith("адрес стенда"))
    return "\n".join((REQUEST_HEAD, " ".join(line), "; ".join("{{" + name + "}} — " + legend[name] for name in names) + "."))


def _is_request(step: dict[str, Any]) -> bool:
    """The step sends an HTTP request: an ``http`` operation, or a project action that takes a method and a path."""
    operation = step["operation"]
    if operation is None:
        return False
    return operation["kind"] == "http" or {"method", "path"} <= {item["target"].get("name") for item in step["inputs"] if item["target"]["location"] == "arg"}


def _data_label(steps: Sequence[dict[str, Any]]) -> str:
    """The head of the column or the line of the data: «Тестовые данные / запрос» where a step sends a request, «Данные» where none does."""
    return "Тестовые данные / запрос" if any(_is_request(step) for step in steps) else "Данные"


def _html_test_data(step: dict[str, Any], whole: bool = False) -> str:
    """*whole*: the words before the body are shown for a request too (a set built by ``PARTS_SHOWN``), as the other files show them."""
    if SLOT in step["test_data"]:  # a slotted request is no JSON any more; shown as it is
        data = step["test_data"]
        return f"<pre>{html.escape(data, quote=True)}</pre>" if "{" in data or "[" in data else f"<p>{_html_text(data)}</p>"
    marker = step["test_data"].strip()
    if marker in {"—", "Тело запроса отсутствует."}:
        return "—"
    prose, body = _trailing_json(step["test_data"])
    operation = step["operation"]
    if whole or operation is None or operation["kind"] != "http":
        parts = [f"<p>{_html_text(prose)}</p>"] if prose else []
        if body is not None:
            parts.append(_json_html(body))
        return "".join(parts) or "—"
    return _json_html(body) if body is not None else "—"


def _html_expected(step: dict[str, Any], case: Mapping[str, Any], mark: Any) -> str:
    parts: list[str] = []
    for text in _expected_texts(step, case, mark):
        prose, body = _trailing_json(text)
        if prose:
            parts.append(f"<p>{_html_text(prose)}</p>")
        if body is not None:
            parts.append(_json_html(body))
    return "".join(parts) or "—"


def render_html_preview(document: dict[str, Any], profile: str = _PROFILE) -> Projection:
    """Render the current standalone three-column human preview."""
    _reject_unknown_profile(profile)
    if profile not in _PUBLISHABLE_PROFILES:
        raise ValueError(f"HTML preview is only available for {_PROFILE_V7}, {_PROFILE_V6}, {_PROFILE_V5} and {_PROFILE_V4}")
    require_valid_canonical_document(document)
    return _render_html_preview_validated(document, profile)


def _render_html_preview_validated(document: dict[str, Any], profile: str = _PROFILE, extras: dict[str, Any] | None = None) -> Projection:
    """Render the current preview after the caller has validated the document."""
    if profile not in _PUBLISHABLE_PROFILES:
        raise ValueError(f"HTML preview is only available for {_PROFILE_V7}, {_PROFILE_V6}, {_PROFILE_V5} and {_PROFILE_V4}")
    metadata = document["metadata"]
    warnings: tuple[str, ...] = ()
    documentation = metadata["documentation"]
    if documentation:
        docs = "<ul>" + "".join(f"<li>{_html_text(item)}</li>" for item in documentation) + "</ul>"
    else:
        docs = "<p>Не предоставлена</p>"
        warnings = ('MISSING_DOCUMENTATION: metadata.documentation is empty; rendered as "Не предоставлена"',)
    subject = metadata["subject"]
    title = f"Тест-кейсы метода {subject['method']} {subject['path']}" if subject["kind"] == "http_endpoint" else f"Тест-кейсы: {subject['name']}"
    shown = _grouped_cases(document, (extras or {}).get("labels"), (extras or {}).get("setup_shown"))
    mark = (extras or {}).get("setup_shown") or 0
    whole = mark >= PARTS_SHOWN  # the page of an older rule keeps its bytes: the receipt of its set holds them
    added, how = _added_words(document, shown, extras) if whole else ([{} for _ in shown], [{} for _ in shown])
    common, sections, counted = _preconditions_said(shown, extras, added)
    facts, listed = _facts(shown, extras), "ol" if counted else "ul"
    table = _overview(facts)
    rows = [
        "<!doctype html><html lang=\"ru\"><head><meta charset=\"utf-8\"><title>" + html.escape(title, quote=True) + "</title>",
        "<style>body{font:16px/1.45 system-ui,sans-serif;margin:2rem;max-width:1200px}table{border-collapse:collapse;table-layout:fixed;width:100%;margin:1rem 0 2rem}th,td{border:1px solid #bbb;padding:.75rem;vertical-align:top;text-align:left;overflow-wrap:anywhere}th{background:#f3f3f3}pre{margin:.5rem 0;white-space:pre-wrap}p{margin:.5rem 0}code{font-family:ui-monospace,monospace}</style></head><body>",
        f"<h1>{html.escape(title, quote=True)}</h1><p><strong>Проект:</strong> {_html_text(metadata['project'])}<br><strong>Дата:</strong> {_html_text(metadata['date'])}<br><strong>Кейсов:</strong> {_html_text(_case_count(document, shown, extras))}</p><h2>Документация</h2>{docs}"
        + ("<h2>Общие предусловия</h2><ul>" + "".join(f"<li>{_html_text(item)}</li>" for item in common) + "</ul>" if common else "")
        + "<h2>Кейсы набора</h2><table><thead><tr>" + "".join(f"<th>{name}</th>" for name in table[0]) + "</tr></thead><tbody>"
        + "".join("<tr>" + "".join(f"<td>{_html_text(cell)}</td>" for cell in row) + "</tr>" for row in table[1:]) + "</tbody></table>",
    ]
    for case_number, (case, group, variants) in enumerate(shown, 1):
        start = len(rows)
        own, split = sections[case_number - 1]
        listed_here = "ol" if split else listed
        notes = "".join(f"<p><strong>{_html_text(label)}</strong> {_html_text(text)}</p>" for label, text in _notes(extras, case))
        rows.extend((
            f"<section><h2>ТК-{_number(extras, case_number, case, group)}. {_html_text(case['title'])}</h2><p><strong>Приоритет:</strong> {facts[case_number - 1][4]}.</p>{notes}<p><strong>Цель:</strong> {_html_text(case['objective'])}</p>"
            + (("<h3>Предусловия</h3>" + (f"<{listed_here}>" + "".join(f"<li>{_html_text(item)}</li>" for item in own) + f"</{listed_here}>" if own else "<p>Не требуются.</p>")) if own or not common else ""),
            f"<table><colgroup><col style=\"width:27%\"><col style=\"width:41%\"><col style=\"width:32%\"></colgroup><thead><tr><th>Шаг</th><th>{_data_label(case['steps'])}</th><th>Ожидаемый результат</th></tr></thead><tbody>",
        ))
        shown_by = (extras or {}).get("setup_shown")
        display_orders = _orders(case, numbered=_all_numbered(shown_by))
        for step_number, step in enumerate(case["steps"], 1):
            block = request_block(step, display_orders, case, (extras or {}).get("setup_shown") or 0) if profile in _REQUEST_PROFILES and group is None else None
            request = "" if block is None else f"<pre>{html.escape(block, quote=True)}</pre>"
            told = how[case_number - 1].get(step["step_id"])
            request += f"<p>{_html_text(told)}</p>" if told else ""
            rows.append(f"<tr><td><strong>Шаг {step_number}</strong><br>{_html_action(step, display_orders, ((extras or {}).get('setup_shown') or 0) >= PARTS_SHOWN)}</td><td>{_html_test_data(step, _all_numbered((extras or {}).get('setup_shown')))}{request}</td><td>{_html_expected(step, case, shown_by)}</td></tr>")
        rows.append("</tbody></table>" + (_html_variants(group, variants) if group else "") + "</section>")
        if group:
            rows[start:] = [row.replace(SLOT, f"<code>&lt;{_html_text(group['parameter']['name'])}&gt;</code>")
                            for row in named_slots(rows[start:], case.get("slots", ()), lambda name: f"<code>&lt;{_html_text(name)}&gt;</code>")]
    coverage = _coverage(document, shown, extras)
    if coverage:
        rows.append("<section><h2>Покрытие требований</h2><table><thead><tr><th>Требование</th><th>Кейсы</th></tr></thead><tbody>"
                    + "".join("<tr>" + "".join(f"<td>{_html_text(cell)}</td>" for cell in row) + "</tr>" for row in coverage) + "</tbody></table></section>")
    rows.append("</body></html>\n")
    page = "".join(rows)
    if any(group and "numbers" in group for _case, group, _rows in shown):
        page = page.replace(_OWN, html.escape(_ROW_NUMBER))
    return Projection(page.encode("utf-8"), warnings)


def render_markdown(document: dict[str, Any], profile: str = _PROFILE) -> Projection:
    """Render a current human-readable Markdown companion from canonical JSON."""
    _reject_unknown_profile(profile)
    if profile in _PUBLISHABLE_PROFILES:
        require_valid_canonical_document(document)
        return _render_markdown_validated(document, profile)
    raise ValueError("historical Markdown projections are verification-only through an explicit bundle receipt")


RUN_MARK = "<метка прогона>"  # what the generator writes where the tester puts a word of their own (shared-data.md)
RUN_MARK_NOTE = f"{RUN_MARK} — подставьте своё слово из 6 латинских букв, каждый раз новое: так данные разных прогонов не пересекутся."


def _render_markdown_validated(document: dict[str, Any], profile: str, extras: dict[str, Any] | None = None) -> Projection:
    """Render Markdown after the public facade has accepted the canonical document."""
    requests = profile in _REQUEST_PROFILES
    if profile in _HUMAN_PROFILES:
        profile = _PROFILE_V4  # the human Markdown companion is identical for the publishable profiles
    metadata = document["metadata"]
    documentation = metadata["documentation"]
    warnings: tuple[str, ...] = ()
    current = profile == _PROFILE_V4  # the files of an older profile keep their bytes: a receipt of theirs still has to verify
    esc = escape_human if current else escape_inline  # the current files escape a sign only where it can become markup, the older ones every sign
    cell = (lambda value: escape_human(value, cell=True)) if current else _readable_table_cell
    if documentation:
        if profile in {_PROFILE_V3, _PROFILE_V4}:
            rendered_documentation = " • ".join(esc(item) if current else cell(item) for item in documentation)
        else:
            rendered_documentation = "<br>".join(escape_inline(item) for item in documentation)
    else:
        rendered_documentation = "Не предоставлена"
        warnings = ('MISSING_DOCUMENTATION: metadata.documentation is empty; rendered as "Не предоставлена"',)

    shown = _grouped_cases(document, (extras or {}).get("labels"), (extras or {}).get("setup_shown")) if current else [(case, None, []) for case in document["test_cases"]]
    shown = [_md_group(view, group, rows) if group else (view, group, rows) for view, group, rows in shown]
    added, how = _added_words(document, shown, extras) if current else ([{} for _ in shown], [{} for _ in shown])
    mark = (extras or {}).get("setup_shown") or 0
    by_hand = current and bool((extras or {}).get("setup_shown")) and not (extras or {}).get("setup_by_autotest")  # in mode B the autotest prepares
    capabilities = {item["capability_id"]: item for item in document["operation_capabilities"]}
    common, sections, counted = _preconditions_said(shown, extras, added, current)
    facts = _facts(shown, extras)
    lines = [
        _markdown_subject(metadata["subject"], esc), "",
        f"**Документация:** {rendered_documentation}",
        f"**{'Project' if profile == _PROFILE_V1 else 'Проект'}:** {esc(metadata['project'])}",
        *([] if current else [f"**Автор:** {escape_inline(metadata['author'])}"]),
        f"**Дата:** {esc(metadata['date'])}",
        *([f"**Кейсов:** {_case_count(document, shown, extras)}"] if current else []),
        *(["", RUN_MARK_NOTE] if current and RUN_MARK in json.dumps(document["test_cases"], ensure_ascii=False) else []),  # the .md alone: the receipt of a set holds the bytes of its .html
    ]
    if common:
        lines.extend(["", "**Общие предусловия:**", *("- " + esc(item) for item in common)])
    if current:
        table = _overview(facts)
        lines.extend(["", "**Кейсы набора**", "", "| " + " | ".join(table[0]) + " |", "|" + "---|" * len(table[0]),
                      *("| " + " | ".join(cell(item) for item in row) + " |" for row in table[1:])])
    for case_number, (case, group, variants) in enumerate(shown, 1):
        start = len(lines)
        own, split = sections[case_number - 1]
        lines.extend(["", "---", "", f"## ТК-{_number(extras, case_number, case, group)}. {esc(case['title'])}", ""])
        if current:
            lines.extend([f"**Приоритет:** {facts[case_number - 1][4]}.", ""])
        for label, text in _notes(extras, case):
            lines.extend([f"**{esc(label)}** {esc(text)}", ""])
        lines.extend([f"**Цель:** {esc(case['objective'])}", ""])
        if not current and case.get("technique", "OTHER") != "OTHER":
            lines.extend([f"Техника: {technique_name(case['technique'])}", ""])
        if own or not common:
            lines.extend(["**Предусловия:**", *((f"{number}. " if (counted or split) and own else "- ") + esc(item) for number, item in enumerate(own or ["Не требуются."], 1))])
        if profile == _PROFILE_V1:
            lines.extend(["", "**Шаги:**", "", "| № | Действие | Ожидаемый результат |", "|---|---|---|"])
        elif profile == _PROFILE_V2:
            lines.extend(["", "**Шаги:**", "", "| № | Действие | Тестовые данные / запрос | Ожидаемый результат |", "|---|---|---|---|"])
        else:
            lines.extend(["", "**Шаги:**"])
        display_orders = _orders(case, numbered=by_hand or _all_numbered((extras or {}).get("setup_shown")))
        for step_number, step in enumerate(case["steps"], 1):
            if profile == _PROFILE_V1:
                expectations = "<br>".join(escape_inline(item["text"]) for item in step["expectations"])
                lines.append(f"| {step_number} | {escape_inline(step['action'])} | {expectations} |")
            else:
                if profile in {_PROFILE_V3, _PROFILE_V4}:
                    data = step["test_data"]
                    expected = "\n\n".join(_expected_texts(step, case, (extras or {}).get("setup_shown")) if current else (item["text"] for item in step["expectations"]))
                else:
                    data = _detailed_step_data(step, display_orders, capabilities)
                    expected = _detailed_expected_result(step, display_orders)
                render = escape_inline if profile == _PROFILE_V2 else _readable_table_cell
                if profile == _PROFILE_V2:
                    lines.append(f"| {step_number} | {render(step['action'])} | {render(data)} | {render(expected)} |")
                else:
                    block = request_block(step, display_orders, case, mark) if requests and not group and mark >= PARTS_SHOWN else None
                    lines.extend([
                        "", f"### Шаг {step_number}", "", esc(_human_action(step, display_orders, True, ((extras or {}).get("setup_shown") or 0) >= PARTS_SHOWN)) if current else step["action"], "",
                        f"**{_data_label([step]) if current else 'Тестовые данные / запрос'}**", "", *_markdown_human_blocks(data, literal=current, escape=esc),
                        *(["", _fenced(block)] if block else []),
                        *(["", esc(how[case_number - 1][step["step_id"]])] if step["step_id"] in how[case_number - 1] else []), "",
                        "**Ожидаемый результат**", "", *_markdown_human_blocks(expected.replace(SLOT, EXPECTED_SLOT) if current and group else expected, literal=current, escape=esc),
                    ])
        if group:
            slot = esc("<" + group["parameter"]["name"].replace("\n", " ") + ">")  # the name is the model's: no tag, no link
            lines[start:] = [line.replace(SLOT, slot).replace(EXPECTED_SLOT, esc("<значение из таблицы вариантов>"))
                             for line in named_slots(lines[start:], case.get("slots", ()), lambda name: esc("<" + name + ">"))] + _markdown_variants(group, variants)
    coverage = _coverage(document, shown, extras) if current else []
    if coverage:
        lines.extend(["", "---", "", "## Покрытие требований", "", "| Требование | Кейсы |", "|---|---|", *("| " + " | ".join(cell(item) for item in row) + " |" for row in coverage)])
    if any(group and "numbers" in group for _case, group, _rows in shown):
        lines = [line.replace(_OWN, _ROW_NUMBER) for line in lines]  # «<» before a Cyrillic letter is no tag: nothing to escape
    return Projection(("\n".join(lines) + "\n").encode("utf-8"), warnings)


def _compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _custom_value(value: Any) -> Any:
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value
    return ", ".join(str(_custom_value(item)) for item in value)


def _formula_safe(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    after_ascii_whitespace = value.lstrip(" \t\r\n")
    if after_ascii_whitespace and after_ascii_whitespace[0] in "=+-@":
        return "'" + value
    if not after_ascii_whitespace and any(character in "\t\r\n" for character in value):
        return "'" + value
    return value


def _input_target(target: dict[str, Any]) -> str:
    if target["location"] == "body":
        return "body:" + target["pointer"]
    return target["location"] + ":" + target["name"]


def _input_source(source: dict[str, Any], display_orders: dict[str, int]) -> str:
    kind = source["kind"]
    if kind == "literal":
        return _compact_json(source["value"])
    if kind == "step_output":
        return f"{source['output_id']}, полученный на шаге {display_orders[source['step_id']]}"
    if kind == "fixture":
        return "fixture:" + source["name"]
    if kind == "environment":
        return "env:" + source["name"]
    if kind == "setup_output":
        return f"{_record(source, display_orders).rstrip(',')}, полученный в {_setup_origin(source, display_orders).replace('подготовки', 'подготовке', 1)}"
    return "secret:" + source["safe_label"] if kind == "secret_handle" else str(kind)


def _operation_text(step: dict[str, Any], capabilities: dict[str, dict[str, Any]]) -> str:
    operation = step["operation"]
    if operation is None:
        return "Операция: не определена"
    if operation["kind"] == "http":
        base = operation["base_url_source"]
        return f"HTTP: {operation['method']} {operation['path']}; базовый URL: {base['kind']}:{base['name']}"
    capability = capabilities[operation["capability_id"]]
    return f"Действие проекта: {capability['capability_id']}; адаптер: {capability['adapter']}; действие: {capability['action']}"


def _output_source(source: dict[str, Any]) -> str:
    kind = source["kind"]
    if kind == "http_body":
        return "http_body:" + source["pointer"]
    if kind in {"http_header", "project_result"}:
        return kind + ":" + source["name"]
    return kind


def _assertion_value(value: dict[str, Any], display_orders: dict[str, int]) -> str:
    kind = value["kind"]
    if kind == "literal":
        return _compact_json(value["value"])
    if kind == "step_output":
        return f"{value['output_id']}, полученный на шаге {display_orders[value['step_id']]}"
    if kind == "setup_output":
        return f"{_record(value, display_orders).rstrip(',')}, полученный в {_setup_origin(value, display_orders).replace('подготовки', 'подготовке', 1)}"
    if kind in {"fixture", "environment"}:
        return kind + ":" + value["name"]
    if kind == "secret_handle":
        return "secret:" + value["safe_label"]
    if kind == "regex":
        return "regex:" + value["pattern"]
    if kind == "schema_ref":
        return "schema:" + value["uri"] + "; sha256: " + value["sha256"]
    if kind == "http_body":
        return "http_body:" + value["pointer"]
    if kind in {"http_header", "project_result"}:
        return kind + ":" + value["name"]
    return kind


def _detailed_step_data(step: dict[str, Any], display_orders: dict[str, int], capabilities: dict[str, dict[str, Any]]) -> str:
    rows = [_operation_text(step, capabilities)]
    rows.extend(f"{_input_target(item['target'])} = {_input_source(item['source'], display_orders)}" for item in step["inputs"])
    return "\n".join(rows)


def _detailed_expected_result(step: dict[str, Any], display_orders: dict[str, int]) -> str:
    rows = [item["text"] for item in step["expectations"]]
    rows.extend(f"Выход: {item['output_id']} = {_output_source(item['source'])}" for item in step["outputs"])
    rows.extend(
        f"Проверка: {_assertion_value(assertion['actual'], display_orders)} {assertion['operator']}"
        + (" " + _assertion_value(assertion["expected"], display_orders) if "expected" in assertion else "")
        for expectation in step["expectations"] for assertion in expectation["assertions"]
    )
    return "\n".join(rows)


def _step_data(step: dict[str, Any], display_orders: dict[str, int]) -> str:
    return "\n".join(
        f"{_input_target(item['target'])} = {_input_source(item['source'], display_orders)}"
        for item in step["inputs"]
    )


def _folder(value: str) -> str:
    """The folder as Zephyr writes and reads it (and as the import of this package returns it): ``/Part/Part``, a slash first and none last."""
    parts = [part.strip() for part in value.replace("\\", "/").split("/")]
    return "".join("/" + part for part in parts if part)


def _case_metadata(case: dict[str, Any], *, tidy: bool = False) -> list[Any]:
    management = case["management"]
    custom_fields = management["custom_fields"]
    return [
        management["external_keys"].get("zephyr_scale", ""), case["title"], management["status"] or "",
        "\n".join(case["preconditions"]), case["objective"], _folder(management["folder"] or "") if tidy else management["folder"] or "",
        _PRIORITIES[case["priority"]], ", ".join(management["components"]), ", ".join(management["labels"]),
        management["owner"] or "", management["estimated_time"] or "",
        ", ".join(management["external_links"]["issues"]), ", ".join(management["external_links"]["pages"]),
        *(_custom_value(custom_fields[key]) if key in custom_fields else "" for key in _CUSTOM_KEYS),
    ]


def _custom_field_warnings(case: dict[str, Any]) -> tuple[str, ...]:
    unmapped = sorted(key for key in case["management"]["custom_fields"] if key not in _CUSTOM_KEYS)
    return tuple(
        f"UNMAPPED_ZEPHYR_CUSTOM_FIELD: case_id={json.dumps(case['case_id'], ensure_ascii=False)}, key={json.dumps(key, ensure_ascii=False)}"
        for key in unmapped
    )


def render_zephyr_csv(document: dict[str, Any], profile: str = _PROFILE, naming: tuple[str, str] | None = None) -> Projection:
    """Project a new document to the human-only V7 default (or V6, V5) or the opt-in V4 step-row profile; *naming* is the setting of the name of a case (v7)."""
    _reject_unknown_profile(profile)
    if profile not in _PUBLISHABLE_PROFILES:
        raise ValueError("historical Zephyr CSV profiles are verification-only through an explicit bundle receipt")
    require_valid_canonical_document(document)
    return _render_zephyr_csv_validated(document, profile, naming)


NAME_LIMIT = 255  # the longest name of a case Zephyr takes, counted as its cell will be (a leading apostrophe too)
_CODE = "\x00"  # stands for the code where a prefix of the template is looked for in a title: no text of a title holds it


_NUMBERS_IN_LABELS = 5  # the most numbers of requirements one case puts into its Labels


def _requirement_codes(document: dict[str, Any]):
    """case → the code of its requirement in the team's document: the first of ``_requirement_numbers``; none — an empty string."""
    every, _known = _requirement_numbers(document)
    return lambda case: next(iter(every(case)), "")


def _requirement_numbers(document: dict[str, Any]):
    """``(case → the codes of its requirements, every code of the document)``.  A code is the first label at the start of the first line of the text of a source requirement,
    the requirements of the case in their order, one code once.  The package's own numbers (CREQ-, SREQ-) are never a code.  Where the document has a numbering (two labels
    or more of one kind: ``REQ-1`` ``REQ-2``, or ``1.1`` ``1.2``) a lone label of another kind (``UTF-8``, ``1.5``) is a name, not a code."""
    from tools.build_context import document_labels  # the one reader of what a label is; lazy: it takes the context of a run, which this module need not load

    def kind(label: str) -> str:
        return "".join(takewhile(str.isalpha, label))  # the letters in front of the number: REQ, FR, G; none for 1.5

    first = {row["source_requirement_id"]: (document_labels(row["text"].strip().split("\n", 1)[0]) or [""])[0] for row in document["source_requirements"]}
    kinds = Counter(kind(label) for label in {label for label in first.values() if label})
    numbered = any(count > 1 for count in kinds.values())

    def sure(label: str) -> bool:
        return not numbered or kinds[kind(label)] > 1

    sources: dict[str, list[str]] = {}
    for row in document["source_to_canonical_mappings"]:
        for requirement_id in row["canonical_requirement_ids"]:
            sources.setdefault(requirement_id, []).append(row["source_requirement_id"])

    def every(case: dict[str, Any]) -> list[str]:
        found = (first[source_id] for requirement_id in case["requirement_ids"] for source_id in sources.get(requirement_id, ()))
        return list(dict.fromkeys(label for label in found if label and sure(label)))

    return every, {label for label in first.values() if label and sure(label)}


def _fill(word: str, values: dict[str, str]) -> str:
    """The fields of a word of the template by their values, once: a value that looks like a field is a value."""
    system, requirement, _title = NAME_FIELDS
    return values[system].join(part.replace(requirement, values[requirement]) for part in word.split(system))


def _around_title(template: str, values: dict[str, str]) -> tuple[str, str]:
    """The text of the template before and after the title.  A word, or the piece of a word that touches the title, with a field that has no value drops; a side whose fields all
    dropped drops with its words of no field (no lonely «—»)."""
    system, requirement, title = NAME_FIELDS
    words = template.split(" ")
    at = next(index for index, word in enumerate(words) if title in word)
    before, _, after = words[at].partition(title)

    def side(part: list[str], edge: int) -> str:
        def names_a_field(word: str) -> bool:
            return system in word or requirement in word

        kept = [word if not any(field in word and not values[field] for field in (system, requirement)) else ("" if index == edge else None) for index, word in enumerate(part)]
        kept = [word for word in kept if word is not None]  # a word with an empty field drops; the piece that touches the title leaves its place, the blank before it stays
        return "" if any(map(names_a_field, part)) and not any(map(names_a_field, kept)) else " ".join(_fill(word, values) for word in kept)

    return side([*words[:at], before], at), side([after, *words[at + 1:]], 0)


_LABEL_ENDS = (" ", ". ", ") ", ": ")  # what may follow a label in a document: a blank, or a mark and a blank (the reader of the labels hands the label back without the mark)


def _unprefixed(title: str, template: str, system: str, code: str) -> tuple[str, bool]:
    """``(the title without a prefix of this template, whether there was one)``: the template of this system with any label in the place of the code (the same one wherever the template
    puts it), or none (the prefix made where no code was found); a word that is no label is no code (``Заказы онлайн — …``).  On a side that holds the code and blanks only nothing beside
    the code tells a prefix from a title, so only the code found now is known there: any other label is a word of the title (``UTF-8 …``, ``… 2.5``).  The system itself changed: the
    old prefix is a title as any other."""
    from tools.build_context import document_labels  # the one reader of what a label is; lazy as in ``_requirement_codes``

    def label(text: str) -> bool:
        return bool(text) and any(document_labels(text + end) == [text] for end in _LABEL_ENDS)

    def bare_code(side: str) -> bool:
        return _CODE in side and not side.replace(_CODE, "").strip()

    system_field, requirement, _title = NAME_FIELDS
    held = _around_title(template, {system_field: system, requirement: _CODE})
    bare = _around_title(template, {system_field: system, requirement: ""})

    def head() -> str:
        if bare_code(held[0]):
            return held[0].replace(_CODE, code) if code and title.startswith(held[0].replace(_CODE, code)) else ""
        pre = held[0].partition(_CODE)[0]
        if _CODE in held[0] and title.startswith(pre):
            for end in range(min(len(title) - len(pre), 24), 0, -1):  # the longest label first
                full = held[0].replace(_CODE, title[len(pre):len(pre) + end])
                if label(title[len(pre):len(pre) + end]) and title.startswith(full):
                    return full
        return bare[0] if title.startswith(bare[0]) else ""

    def tail() -> str:
        if bare_code(held[1]):
            return held[1].replace(_CODE, code) if code and title.endswith(held[1].replace(_CODE, code)) else ""
        post = held[1].rpartition(_CODE)[2]
        if _CODE in held[1] and title.endswith(post):
            core = len(title) - len(post)
            for start in range(max(core - 24, 0), core):  # the longest label first
                full = held[1].replace(_CODE, title[start:core])
                if label(title[start:core]) and title.endswith(full):
                    return full
        return bare[1] if title.endswith(bare[1]) else ""

    before, after = head(), tail()
    if len(before) + len(after) > len(title):
        before = after = ""
    return title[len(before):len(title) - len(after)], bool(before or after)


def _prefixed_title(case: dict[str, Any], naming: tuple[str, str], code: str, warnings: list[str]) -> str:
    """The name of a case by the setting: the system and the code before its title.  The title stays whole — a name over the limit of Zephyr loses the prefix, and says so.  A prefix of
    this template already there (a CSV of this package read back) is taken for the new one: the code now found stands in its place; no code found now — the name stays as it is."""
    from tools import cases_import  # the one reader of passwords: the words of the project that reach a name are passed by it, replaced, never refused (lazy: it takes this module)

    system, requirement, _title = NAME_FIELDS
    values = {system: cases_import.hide_text(naming[1]), requirement: cases_import.hide_text(code)}
    essence, seen = _unprefixed(case["title"], naming[0], values[system], values[requirement])
    if seen and not code:
        return case["title"]
    head, tail = _around_title(naming[0], values)
    name = head + essence + tail
    if len(_formula_safe(name)) > NAME_LIMIT:
        warnings.append(f"ZEPHYR_NAME_TOO_LONG: case_id={json.dumps(case['case_id'], ensure_ascii=False)}")
        return case["title"]
    return name


def _numbered(labels: list[str], case: dict[str, Any], numbers) -> list[str]:
    """*labels* with the numbers of the requirements of *case*, passed by the one reader of passwords (a number it would hide is left out; the reader of the labels yields one word, no
    space or comma in it)."""
    from tools import cases_import  # lazy: it takes this module

    every, known = numbers
    return with_requirement_labels(labels, [code for code in every(case) if cases_import.hide_text(code) == code][:_NUMBERS_IN_LABELS], known)


def _case_of_v7(case: dict[str, Any], naming: tuple[str, str] | None, codes, warnings: list[str], numbers=None) -> dict[str, Any]:
    """The case as v7 shows it in the CSV: the numbers of its requirements (*numbers*) and the word of its technique last among its labels and, by the setting, the prefix before its name — the document keeps what the model wrote.
    A case with a Key of Zephyr is the person's: its name and its labels are as they are."""
    if case["management"]["external_keys"].get("zephyr_scale"):
        return case
    labels = with_technique_label(case["management"]["labels"], case.get("technique"))
    if numbers is not None:
        labels = _numbered(labels, case, numbers)
    shown = {**case, "management": {**case["management"], "labels": labels}}
    if naming is not None:
        shown["title"] = _prefixed_title(case, naming, codes(case), warnings)
    return shown


def _with_data(case: dict[str, Any], how: Mapping[str, str], mark: Any) -> dict[str, Any]:
    """The case as its CSV shows its preconditions: each followed by the data of its setup; a case with a Key of Zephyr is the person's and keeps them."""
    if case["management"]["external_keys"].get("zephyr_scale"):
        return case
    tails = _data_tails([case], mark)
    added = {line: " ".join(filter(None, (tails.get(line), how.get(line)))) for line in case["preconditions"]}
    return {**case, "preconditions": [line + (_after(line, added[line]) if added[line] else "") for line in case["preconditions"]]}


def _render_zephyr_csv_validated(document: dict[str, Any], profile: str = _PROFILE, naming: tuple[str, str] | None = None, *, setup_shown: bool = False,
                                 mode_b: bool = False) -> Projection:
    """Render the fixed CSV profile after the public facade has validated input.  *setup_shown*: the set says in its receipt that its files show the data of a setup."""
    if naming is not None and profile != _PROFILE_V7:
        raise ValueError(f"NAME_TEMPLATE_PROFILE: the name of a case is set by profile {_PROFILE_V7}, not by {profile}")
    records: list[list[Any]] = [list(_HEADERS)]
    warnings: list[str] = []
    codes = _requirement_codes(document) if naming is not None else None
    numbers = _requirement_numbers(document) if profile == _PROFILE_V7 and setup_shown else None  # a set without the mark keeps the column it was published with
    prepared = any(case.get("setup") for case in document["test_cases"])
    for case in document["test_cases"]:
        warnings.extend(_custom_field_warnings(case))
        capabilities = {item["capability_id"]: item for item in document["operation_capabilities"]}
        ours = setup_shown and not case["management"]["external_keys"].get("zephyr_scale")  # a case with a Key is the person's
        by_hand = ours and not mode_b
        preparing, doing = _how_to(case, capabilities, setup_shown) if by_hand else ({}, {})
        display_orders = _orders(case, numbered=by_hand or ours and _all_numbered(setup_shown))
        shown = _case_of_v7(case, naming, codes, warnings, numbers) if profile == _PROFILE_V7 else case
        printed = _with_data(shown, preparing, setup_shown) if setup_shown else shown
        metadata = _case_metadata(printed, tidy=profile in _HUMAN_PROFILES)  # the older profiles keep their bytes: a receipt of theirs still has to verify
        first = len(records)
        for step_index, step in enumerate(case["steps"]):
            record = metadata if step_index == 0 else [""] * 19
            if profile in _HUMAN_PROFILES:
                # Human scenario only: the action with its resolved URL, the authored test data
                # and the expectation prose.  No operation, binding or assertion model.
                expected = "\n\n".join(_expected_texts(step, case, setup_shown))
                theirs = setup_shown >= PARTS_SHOWN and not ours  # a load updates the case of this Key in Zephyr: its action goes as the person wrote it
                block = request_block(step, display_orders, case, setup_shown) if profile in _REQUEST_PROFILES else None
                data = step["test_data"] if block is None else step["test_data"] + "\n\n" + block
                if step["step_id"] in doing:
                    data = data + "\n\n" + doing[step["step_id"]]
                record = list(record) + [step["action"] if theirs else _human_action(step, display_orders, whole=setup_shown >= PARTS_SHOWN), data, expected, "", ""]
                records.append([_formula_safe(value) for value in record])
                continue
            data = _step_data(step, display_orders) if profile == _PROFILE_V1 else _detailed_step_data(step, display_orders, capabilities)
            expected = "\n".join(item["text"] for item in step["expectations"]) if profile == _PROFILE_V1 else _detailed_expected_result(step, display_orders)
            record = list(record) + [step["action"], data, expected, "", ""]
            records.append([_formula_safe(value) for value in record])
        if ours and setup_shown >= PARTS_SHOWN and (cell := _numbered_cell(case, printed["preconditions"], records[first:], prepared, setup_shown)) is not None:
            records[first][3] = _formula_safe(cell)
    output = io.StringIO(newline="")
    writer = csv.writer(output, delimiter=",", quotechar='"', lineterminator="\r\n")
    writer.writerows(records)
    return Projection(output.getvalue().encode("utf-8-sig"), tuple(warnings))


def restored_csv(rows: Sequence[Mapping[str, Any]]) -> bytes:
    """The records of skeleton rows for the CSV of the export: the cells ``_render_zephyr_csv_validated`` writes for a human case (no header, no byte order mark)."""
    from tools.cases_import import canonical_management

    records: list[list[Any]] = []
    for row in rows:
        head = _case_metadata({"title": row["title"], "objective": row["objective"], "preconditions": row["preconditions"], "priority": row["priority"], "management": canonical_management(row)})
        records += [[_formula_safe(value) for value in [*(head if number == 0 else [""] * len(head)), step["action"], step["test_data"], "\n\n".join(step["expectations"]), "", ""]]
                    for number, step in enumerate(row["steps"])]
    output = io.StringIO(newline="")
    csv.writer(output, delimiter=",", quotechar='"', lineterminator="\r\n").writerows(records)
    return output.getvalue().encode("utf-8")


# The public names of the CSV profiles and the shared parts of the CSV for the neighbours (publish_test_case_bundle, zephyr_csv,
# zephyr_template_export): one place of the profiles; the neighbours bind them under their old private names.
DEFAULT_PROFILE = _PROFILE
PUBLISHABLE_PROFILES = _PUBLISHABLE_PROFILES
formula_safe = _formula_safe
reject_unknown_profile = _reject_unknown_profile
render_html_preview_validated = _render_html_preview_validated
render_markdown_validated = _render_markdown_validated
render_zephyr_csv_validated = _render_zephyr_csv_validated
listed_preconditions = _lines_named
