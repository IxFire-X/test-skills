"""Ready test cases from a Zephyr CSV (``scan --cases``) become the source of a run.

The CSV is the requirement document of the run.  ``prepare --stage context-marker:requirements`` answers that marker step
by code, not by a model: one source requirement per case, its text the case objective
(else its name) as written, provenance ``<csv>#строка N``, digest the sha256 of the CSV bytes; the journal records the
step with the model id ``controller:cases-import``.  A CSV exported by the package in profile v4 carries the machine
model in Test Data and is refused: machine text never becomes a human field.

With ``--docs`` the model answers ``context-marker:requirements`` from the documents as in any run
and links every case of the CSV to the source requirements it checks (``analytics_documentation.case_links``), checked
before the write.  The merged marker keeps every requirement of the answer and adds one code-made requirement per case linked
to none («вне документов»); a document requirement no case links is a gap: the generator writes new cases for it
beside the imported ones (the skeleton of its batch lists it in ``write``, the new cases have no Key), the report names it.

``parse_zephyr_csv(bytes)`` returns the cases of the CSV with their human text byte for byte: a row with ``Name`` opens
a case, the rows below without ``Name`` are its further steps.  The v5 profile (and a plain Zephyr export) has only
human text in the step cells; a v4 CSV of the package carries its machine model there and is read as it is.  The only
changes to a value are the ``'`` the projection put before a formula start and the request block v6 adds to Test Data
(the code builds it again on export; a tester who edited its head line made it their own text).  An unknown column, a step before the first
case or a case without steps is refused by name — never guessed.
"""

from __future__ import annotations

import bisect
import copy
import csv
import hashlib
import io
import json
import os
import re
from pathlib import Path
from typing import Any, Callable, Collection, Iterable, Mapping, Sequence

from tools.canonical_document import service_expected, with_digest
from tools.context_marker_merge import REQUIREMENTS_PLACEHOLDER
from tools.fixes import FIXES, fix_for
from tools.zephyr_csv import CUSTOM_KEYS as _CUSTOM_KEYS, HEADERS as _HEADERS, PRIORITIES as _PRIORITIES, REQUEST_HEAD, STEP_COLUMNS, ZephyrCsvError, detect_delimiter, records as _case_records, require_human_csv, unformula
from tools.run_store import bound_bytes, project_of
from tools.secret_rules import SECRET_WORDS, TITLE_WORD, assigned_spans, quoted_line_rule, secret_rule, secret_value, text_word, signature_rule

_FIXES = {code: FIXES[code] for code in (
    "IMPORT_CASE_LINKS",
    "IMPORT_LINKS_NOT_ANSWERED",
    "IMPORT_CSV_V4",
    "ZEPHYR_CSV_COLUMNS",
    "ZEPHYR_CSV_ROWS",
    "IMPORT_CSV_SECRET",
    "ZEPHYR_CSV_ENCODING",
    "ZEPHYR_CSV_NOT_CSV",
    "ZEPHYR_CSV_DELIMITER",
    "IMPORT_NOT_CASES_RUN",
    "IMPORT_CSV_CHANGED",
    "IMPORT_REQUIREMENTS_INVALID",
)}  # the texts live in tools.fixes


class CasesImportError(ValueError):
    def __init__(self, code: str, detail: str, cause: str = "") -> None:
        self.code, self.cause, self.fix = code, cause, fix_for(code, cause) or _FIXES[code]  # the fix of the cause, when it is named (fixes.CSV_REASONS)
        super().__init__(f"{code}: {detail}")


_HTTP_LINE = re.compile(r"HTTP [1-5]\d\d ")
# v5 joins the expectations of a step with one blank line; a cell of a CSV saved on Windows keeps its CRLF (zephyr_csv reads cells byte for byte)
_BLANKS = re.compile(r"(\r?\n\r?\n)")


def split_expected(text: str) -> list[str]:
    """The expectations of a v5 Expected Result cell: v5 joins them with a blank line (``\\r\\n`` too); an ``HTTP <code> <reason>`` part
    belongs to the expectation before it (the canonical HTTP form «result, blank line, status»), joined by the blank line of the cell."""
    parts: list[str] = []
    pieces = _BLANKS.split(text)
    for part, blank in zip(pieces[::2], ["", *pieces[1::2]]):
        if parts and _HTTP_LINE.match(part):
            parts[-1] += blank + part
        elif part.strip():
            parts.append(part)
    return parts


# a password as plain text in a cell of an import — key, «:» or «=», a value; only for the CSV of --cases
_CELL_PASSWORD = re.compile(r"(?i)(?<![\w-])(?P<key>пароль|password|passwd|pwd|secret|token|api[_-]?key)\s*[:=]\s*(?P<value>[^\s,;]+)")
_NOT_A_VALUE = re.compile(r"^(?:—|-|\*+|<[\w./:|-]*>?)$")  # a name in angles holds no other sign: «<P@ss…>» is a value
_CELL_KEY = r"(?:пароль|password|passwd|pwd|secret|token|api[_-]?key)"
_CELL_VALUE = r"""["'“”«»„`*]{0,3}(?P<value>[^\s,;"'“”«»„`|]+)"""
# a key with a prefix or a tail (userPassword, db_password) and a key in quotes: a value of any length.  The word is read once, whole and from
# its start, after a look ahead for a key in it: a lazy prefix tried from every letter of a long word was n squared
_CELL_WIDE = re.compile(r"(?i)(?<![\w-])(?=[\w-]*?" + _CELL_KEY + r""")(?P<word>[\w-]++)(?P<quote>["'”»`]?)\s*[:=]\s*""" + _CELL_VALUE)
_CELL_KEY_INSIDE = re.compile("(?i)" + _CELL_KEY)
# what stands for «:» in prose (a dash, an arrow, a pipe of a table, «is», words between) and the keys «pass», «passphrase», «passwort»
_CELL_PROSE = re.compile(r"(?i)(?<![\w-])(?:(?P<key>" + _CELL_KEY + r")(?:[*_`]{0,3}[ \t]*(?:—|–|=>|->|→|\|)\s*|\s+-\s+|\s+(?:is|равен)\s+)"
                         r"|(?P<phrase>пароль|password)(?:[ \t]+[\w-]+){1,3}[ \t]*:(?!//)\s*|(?P<other>pass|passphrase|passwort)\s*[:=]\s*)"
                         + _CELL_VALUE)


def _other_forms(text: str, titled: bool) -> list[tuple[str, int, int]]:
    """(key, start, end of the value) of the cell by the two forms above.  A value of letters alone under a key with a prefix or a tail, or after a form
    of prose, is a word; one of digits alone under a tail (``maxTokens: 4096``) or after a form of prose is a count."""
    found = []
    for match in _CELL_WIDE.finditer(text):
        value, word = match.group("value"), match.group("word")
        key = _CELL_KEY_INSIDE.search(word)  # the first key of the word: what stands before it is the prefix, after it the tail
        head, tail = word[:key.start()], word[key.end():]
        if head or tail:
            passed = text_word(value) or bool(tail) and value.strip(".)").isdigit()
        else:  # the key itself, read only in quotes: judged as the key with no quotes
            passed = not match.group("quote") or titled and bool(TITLE_WORD.match(value))
        if not passed:
            found.append((key.group(), *match.span("value")))
    for match in _CELL_PROSE.finditer(text):
        value = match.group("value")
        if not (text_word(value) or value.strip("().%").isdigit() or "://" in value):  # the last: an address, not a value
            found.append((match.group("key") or match.group("phrase") or match.group("other"), *match.span("value")))
    return found


HIDDEN = "<пароль>"  # what stands in the place of a value: the rules of the cells and of the files read it as no value (tests/test_secret_replace.py)
_STRUCTURE = re.compile(r"""[\[{]\s*(?:["'\[{]|[\]}](?![^\s,;\]}]))""")  # a JSON array or object opens here: the messages of a field's check (``{"password": ["Unknown field."]}``), no password
_ARRAY_STRING = re.compile(r"""\[\s*(?P<quote>["'])(?P<value>(?:\\.|(?!(?P=quote))[^\s\\])+)(?P=quote)""")  # the first string of an array, read whole to its own closing quote (an escaped sign is of the string): without a blank it is the value, with one a message
_CODE = re.compile(r"[^\W\d]+(?:[_.-][^\W\d]+)*")  # a code of an error («required», «too_short»): letters joined by ``_ . -``
_ARRAY_OPEN = re.compile(r"""\[\s*["']\Z""")  # what stands before the first string of an array
_PARAMETER = re.compile(r"\{\w+\}")  # a parameter of Zephyr ({name}): a substitution of the case, in a cell no value and no refusal
_PAIR = {'"': '"', "'": "'", "“": "”", "”": "”", "„": "“", "«": "»", "»": "»", "`": "`", "*": "*"}  # an opening quote and its closing one
MIN_ELSEWHERE = 6  # the shortest value the second pass looks for in the other cells of the file (measured on the corpus: see the delivery note)


def _alternation(values: Collection[str]) -> str:
    """One expression for any of ``values``, the longest first, as a tree of their signs: a place of the text costs a step for each sign it shares with a
    value and not one for each value (a file holds thousands of different ones).  A run of signs the values of a branch share is one literal.  The rest of
    a branch of values nested in each other dozens of levels deep is a flat row; the other branches stay a tree."""
    def tree(words: list[str], depth: int = 0) -> str:  # distinct strings, "" among them: the value may end here
        if depth > 40:  # the compiler of expressions takes groups nested a few dozen deep
            row = "|".join(map(re.escape, sorted(filter(None, words), key=len, reverse=True)))
            return f"(?:{row})?" if row and "" in words else f"(?:{row})" if row else ""
        groups: dict[str, list[str]] = {}
        for word in words:
            if word:
                groups.setdefault(word[0], []).append(word)
        branches = []
        for group in groups.values():
            shared = group[0] if len(group) == 1 else os.path.commonprefix(group)
            branches.append(re.escape(shared) + tree([word[len(shared):] for word in group], depth + 1))
        body = branches[0] if len(branches) == 1 else "(?:" + "|".join(branches) + ")" if branches else ""
        return f"(?:{body})?" if "" in words and body else body  # a value that goes on is tried first

    return tree(sorted(set(filter(None, values)))) or "(?!)"


def _cell_values(text: str, titled: bool) -> list[tuple[str, int, int]]:
    """(key, start, end of the value) of each value of the forms of the cells: a plain password and ``_other_forms``.  A placeholder, a mention, a
    parameter ``{name}`` and a value already hidden are none."""
    plain = [(match.group("key"), *match.span("value")) for match in _CELL_PASSWORD.finditer(text)
             if not (titled and TITLE_WORD.match(match.group("value")))]
    found = []
    for key, start, end in plain + _other_forms(text, titled):
        array = _ARRAY_STRING.match(text, start)
        found.append((key, *array.span("value")) if array else (key, start, end))  # ["abc"] is the value abc; ["Unknown field."] stays a structure below
    return [(key, start, end) for key, start, end in found if not _NOT_A_VALUE.match(text[start:end])
            and (text[start - 1:start] in _PAIR or not _STRUCTURE.match(text, start)) and not _PARAMETER.fullmatch(text[start:end].strip("\"'“”„«»`*")) and secret_value(text[start:end].encode("utf-8"))]


def password_cells(cases: list[dict[str, Any]]) -> list[str]:
    """«строка N, колонка X: похоже на пароль (ключ …)» for each cell with an explicit secret value — never the value.
    A placeholder (``${VAR}``, ``<…>``, asterisks, «—») or a mention without a value («ввести пароль») is no secret; the
    value rule is ``secret_rules.secret_value``. Every cell with a text is read; outside the script a value in no quotes
    made of Cyrillic letters alone is a word of a title («Вход без password: отказ»): ``TITLE_WORD``.
    ``_other_forms`` reads the wider keys and the forms of prose.  ``hide_passwords`` replaces what this finds, and more."""
    cells = [(*cell, False) for cell in _cells(cases, ("Precondition",))] + [(*cell, True) for cell in _beside_the_script(cases)]
    found: list[str] = []
    for row, column, text, titled in sorted(cells, key=lambda cell: cell[0]):
        keys = [key for key, _start, _end in _cell_values(text or "", titled)]
        if keys:
            found.append(f"строка {row}, колонка {column}: похоже на пароль (ключ «{keys[0]}»)")
    return found


def _after(text: str, marks: dict[str, list[int]], pattern: str, end: int) -> int | None:
    """The first place of ``pattern`` at or after ``end``; the places in a cell are found once (a cell is up to a megabyte and has a finding per word)."""
    if pattern not in marks:
        marks[pattern] = [match.start() for match in re.finditer(pattern, text)]
    places = marks[pattern]
    index = bisect.bisect_left(places, end)
    return places[index] if index < len(places) else None


def _whole(text: str, marks: dict[str, list[int]], start: int, end: int) -> tuple[int, int]:
    """The span of the whole value a rule found at ``start:end``: without the quotes and marks around it, to the quote that pairs the one before it
    (in the cell), else to the next blank — the rules read a value up to a ``,`` or a ``;`` and leave the tail (``Qwerty123,abc!``)."""
    while start < end and text[start] in _PAIR:
        start += 1
    while end > start and text[end - 1] in _PAIR:
        end -= 1
    stop = _after(text, marks, re.escape(_PAIR[text[start - 1]]), end) if start and text[start - 1] in _PAIR else None
    stop = _after(text, marks, r"\s", end) if stop is None else stop
    return start, len(text) if stop is None else stop


def _hide_cell(text: str, titled: bool, headers: bool = True) -> tuple[str, list[str], list[str]]:
    """``text`` with each value the rules of the cells or of documents read as a password replaced by ``HIDDEN`` (two findings, or a pair that
    overlap, are one), the values it replaced, and of them the values to look for in the other cells: not a code of an error in an array
    (``["required"]``), replaced in its own cell and a word of the others."""
    merged = _merged(_value_spans(text, titled, headers))
    values = [text[start:end] for start, end in merged]
    searched = [text[start:end] for start, end in merged if not (_CODE.fullmatch(text, start, end) and _ARRAY_OPEN.search(text, max(0, start - 32), start))]
    return _replaced(text, merged), values, searched


def _value_spans(text: str, titled: bool, headers: bool) -> list[tuple[int, int]]:
    """The spans of the whole values the rules of the cells or of documents read as a password in ``text``."""
    spans = [(start, end) for _key, start, end in _cell_values(text, titled)] + assigned_spans(text, headers)
    marks: dict[str, list[int]] = {}
    return [_whole(text, marks, start, end) for start, end in spans if not _PARAMETER.fullmatch(text[start:end].strip("\"'“”„«»`*"))]


def _merged(spans: Iterable[tuple[int, int]]) -> list[list[int]]:
    merged: list[list[int]] = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            merged[-1][1] = max(end, merged[-1][1])
        else:
            merged.append([start, end])
    return merged


def _replaced(text: str, merged: list[list[int]]) -> str:
    pieces, cursor = [], 0  # one join: a cell of a megabyte has a finding per word, and a slice of the whole text for each of them is quadratic
    for start, end in merged:
        pieces += [text[cursor:start], HIDDEN]
        cursor = end
    return "".join(pieces) + text[cursor:]


# a private key: its BEGIN mark, the lines of a key after it (base64, the headers of the armor, blank ones between them) and the END mark where there is one — a document that only names
# the mark loses nothing after it
_KEY_BLOCK = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----"
                        r"(?:(?:[ \t\r]*\n)+[ \t]*(?:[A-Za-z0-9+/=]{4,}|(?:Proc-Type|DEK-Info|Comment|Version|Charset|Hash|MessageID):[^\n]*)[ \t\r]*(?=\n|\Z))*"
                        r"(?:(?:[ \t\r]*\n)*[ \t]*-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----)?")
# the same key with a mark before or after its lines («> », «- », a quote, «<br>»): from BEGIN to END whatever stands between, unless another key begins there
_KEY_SPAN = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----(?:(?!-----BEGIN )[\s\S]){0,20000}?-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")
# a key cut before its END, with marks beside its lines: the lines after BEGIN that hold a long run of its signs
_KEY_CUT = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----(?:(?!-----BEGIN )[^\n])*(?:\n[^\n]*[A-Za-z0-9+/=]{40,}[^\n]*)+")
_SWALLOWS = 2  # a value may stand over so many line breaks; a longer one is read line by line — most likely a quote nobody closed, which takes the document with it
_ONE_TOKEN = re.compile(r"^[ \t]*(\S+)[ \t\r]*$", re.M)  # a line of one word: what a value of many lines is made of, and a line of a requirement is not


def hide_document(text: str) -> tuple[str, int]:
    """``(text, lines)``: a document or an answer of a model with what reads as a password hidden, and how many of its lines that touched.  The rules are those of ``hide_text``,
    asked of the whole text (a value may stand on the line after its key) and of each line alone: a finding over more than ``_SWALLOWS`` line breaks ends with its first line, a
    private key is hidden to its END line and a line a signature reads is hidden whole — never the document.  Of a longer value the lines of one word are hidden too."""
    spans = [match.span() for rule in (_KEY_BLOCK, _KEY_SPAN, _KEY_CUT) for match in rule.finditer(text)]
    for start, end in _value_spans(text, True, True):
        if text.count("\n", start, end) <= _SWALLOWS:
            spans.append((start, end))
            continue
        cut, last = text.find("\n", start), text.find("\n", end)
        spans.append((start, cut))
        spans += [match.span(1) for match in _ONE_TOKEN.finditer(text, cut + 1, len(text) if last < 0 else last)]
    offset, starts = 0, []
    for line in text.split("\n"):
        starts.append(offset)
        if signature_rule(Path("cell.csv"), line.encode("utf-8", "replace")):
            spans.append((offset, offset + len(line)))
        else:
            spans += [(offset + start, offset + end) for start, end in _value_spans(line, True, True)]
        offset += len(line) + 1
    merged = _merged(spans)
    lines = {number for start, end in merged for number in range(bisect.bisect_right(starts, start), bisect.bisect_right(starts, max(start, end - 1)) + 1)}
    return _replaced(text, merged), len(lines)


_FIELD_LIST = re.compile(r"(?<![\w`-])`?[a-z]+(?:_[a-z]+)+`?(?:(?:[ \t]*[,/][ \t]*|[ \t]+и[ \t]+)`?[a-z]+(?:_[a-z]+)+`?)+(?![\w-])")  # names in a row: ``access_token, refresh_token``
_SECRET_PARTS = {"token", "password", "passwd", "secret", "key"}


def _as_names(found: re.Match[str]) -> str:
    """Words in place of a list of fields named for what they keep: two names or more, each with a part «token», «password», «secret» or «key» — no value of a secret is such a row."""
    return "имена полей" if all(_SECRET_PARTS & set(name.split("_")) for name in re.findall(r"[a-z]+(?:_[a-z]+)+", found.group())) else found.group()


def shown_text(text: str) -> str:
    """A finished text a person reads with the passwords in it hidden: only where the rule of the documents (``quoted_line_rule``) itself reads a secret, in a line or in a key and the line of
    its value below.  ``hide_document`` alone is stricter: of «login/access-token`: 400» it hides the code of the answer, of «`password` | endpoints.md:28» the place."""
    if "PRIVATE KEY-----" in text:  # of many lines, the rule reads its first alone
        return hide_document(text)[0]
    lines: list[str | None] = list(text.split("\n"))
    for at, line in enumerate(lines):
        if line is None:
            continue
        end = at + 1
        if line.rstrip(" *_`\r").endswith((":", "=")):  # the value may stand on the next line that has words
            end = next((number + 1 for number, below in enumerate(lines[end:end + 3], start=end) if (below or "").strip()), end)
        part = "\n".join(below or "" for below in lines[at:end])
        if quoted_line_rule(".md", _FIELD_LIST.sub(_as_names, part)) is not None:  # after «token:» a list of the names of fields is no value
            hidden = hide_document(part)[0]
            lines[at:end] = [hidden if hidden != part else SECRET_WORDS, *[None] * (end - at - 1)]
    return "\n".join(line for line in lines if line is not None)


def hide_values(value: Any) -> Any:
    """The words of an answer (its ``warnings``) with ``shown_text`` asked of every text in it, whatever its field: a field added later is under the rule too.  The names of the fields stay."""
    if isinstance(value, str):
        return shown_text(value)
    if isinstance(value, Mapping):
        return {key: hide_values(item) for key, item in value.items()}
    return [hide_values(item) for item in value] if isinstance(value, (list, tuple)) else value


def hide_text(text: str) -> str:
    """One text — a cell of the CSV outside a script — with the passwords the rules read in it replaced by HIDDEN, a token a signature reads replaced whole (what an error prints
    of a cell it names)."""
    return HIDDEN if signature_rule(Path("cell.csv"), text.encode("utf-8", "replace")) else _hide_cell(text, True)[0]


def _each(cases: list[dict[str, Any]], fn: Callable[[int, str, str, bool], str], own: bool = False) -> list[dict[str, Any]]:
    """A copy of the cases with each cell ``password_cells`` reads, but the Key, passed through ``fn(row, column, text, titled)``: the cells of the check
    and of the replacement are the same.  A cell of a list (labels, components, …) is passed element by element: the check reads it joined, and a value ends where its element does.
    ``own``: the cases are the caller's own copy, or ``fn`` changes nothing — they are walked, not copied (a copy of a megabyte of cases is most of a pass)."""
    out = cases if own else copy.deepcopy(cases)
    for case in out:
        row, management = case["row"], case["management"]
        case["title"], case["objective"] = fn(row, "Name", case["title"], True), fn(row, "Objective", case["objective"], True)
        case["preconditions"] = fn(row, "Precondition", case["preconditions"], False)
        for field, value in list(management.items()):
            column = _MANAGED_COLUMNS.get(field, field)
            if field == "custom_fields":
                management[field] = {name: fn(row, name, text, True) for name, text in value.items()}
            elif isinstance(value, list) and value:  # an element on its own: a value ends where the element does, and takes no neighbour with it
                pieces = [fn(row, column, item, True) for item in value]
                management[field] = value if pieces == value else [piece.strip() for piece in pieces if piece.strip()]
            elif isinstance(value, str):
                management[field] = fn(row, column, value, True)
        for step in case["steps"]:
            for column, field in (("Step", "action"), ("Test Data", "test_data"), ("Expected Result", "expected")):
                step[field] = fn(step["row"], column, step[field], False)
    return out


def _elsewhere(values: Collection[str]) -> set[str]:
    """The values looked for in the other cells: ``MIN_ELSEWHERE`` signs or more, and no piece of the placeholder (the word «пароль» as a value is not looked for inside ``<пароль>``)."""
    return {value for value in values if len(value) >= MIN_ELSEWHERE and value not in HIDDEN}


def hide_passwords(cases: list[dict[str, Any]], headers: bool = True) -> tuple[list[dict[str, Any]], list[tuple[int, str]], list[str]]:
    """``(the cases with every password of a cell replaced by HIDDEN, one place (row, column) per replacement, the values replaced)``.  A first pass
    takes what the rules of the cells and of documents read in each cell; a second the same values in the other cells of the file, where no word
    «пароль» stands (a value of ``MIN_ELSEWHERE`` signs or more, by one expression, its borders neither a letter nor a digit).  Done twice it
    changes nothing: a replaced value is no value."""
    places: list[tuple[int, str]] = []
    values: list[str] = []

    def first(row: int, column: str, text: str, titled: bool) -> str:
        hidden, found, searched = _hide_cell(text, titled, headers)
        places.extend([(row, column)] * len(found))
        values.extend(searched)
        return hidden

    hidden = _each(cases, first)
    wide = sorted(_elsewhere(values), key=len, reverse=True)
    if wide:
        again = re.compile(r"(?<![^\W_])(?:" + _alternation(wide) + r")(?![^\W_])")

        def second(row: int, column: str, text: str, titled: bool) -> str:
            text, count = again.subn(HIDDEN, text)
            places.extend([(row, column)] * count)
            return text

        hidden = _each(hidden, second, own=True)  # the copy of the first pass is ours
    return hidden, sorted(places, key=lambda place: place[0]), values


def hidden_note(places: list[tuple[int, str]]) -> str:
    """The sentence of scan and ready about the values the package hid — the count, the first five cells by row and column, never a value; empty when none."""
    cells = list(dict.fromkeys(places))
    shown = "; ".join(f"строка {row}, колонка {column}" for row, column in cells[:5]) + (f"; и ещё {len(cells) - 5}" if len(cells) > 5 else "")
    return (f"Скрыто значений, похожих на пароль: {len(places)} ({shown}). В прогоне и в выпущенных кейсах на их месте стоит {HIDDEN}; "
            "ваш файл CSV не изменён.") if places else ""


def hidden_cases(imported: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """The cases of the skeleton a value is hidden in, by what a load of the import into Zephyr (it updates an old case by its Key) would do to them: ``withheld`` —
    unchanged, so the CSV of the import leaves them out (in Zephyr they stay as they were); ``check`` — rewritten, or with no Key to match: for the human to look at before the load."""
    cells = {place["row"] for place in imported.get("hidden") or []}
    groups: dict[str, list[dict[str, Any]]] = {"withheld": [], "check": []}
    for case in imported.get("cases") or []:
        if cells & {case["row"], *(step["row"] for step in case["steps"])}:
            groups["check" if case.get("verdict") == "rewrite" or not case["key"] else "withheld"].append(
                {"key": case["key"], "row": case["row"], **({"obsolete": True} if case.get("verdict") == "obsolete" else {})})  # the label code puts on it is no change a CSV without it carries
    return groups


def not_loaded(imported: Mapping[str, Any]) -> frozenset[str]:
    """The Keys of the cases of the CSV the file for Zephyr does not hold: a case the package did not rewrite stays in Zephyr as it was — there is nothing to update, and a load would only put the
    placeholder over a hidden value.  A case that gets the label «устарел» is updated, unless a value of it is hidden."""
    hidden = {case["key"] for case in hidden_cases(imported)["withheld"]}
    return frozenset(case["key"] for case in imported.get("cases") or [] if case["key"] and case.get("verdict") != "rewrite"
                     and (case.get("verdict") != "obsolete" or case["key"] in hidden))


def run_hidden_cases(root: Path, attempt_id: str) -> dict[str, list[dict[str, Any]]]:
    """``hidden_cases`` of the skeleton the attempt published; both groups empty for a run that is no import or hid nothing."""
    from tools import run_receipts

    try:
        return hidden_cases(run_receipts.read_attempt_receipt(root, attempt_id, "imported-cases", "ARTIFACT_PUBLISHED")["record"]["imported"])
    except (KeyError, OSError, ValueError):
        return hidden_cases({})


def _named(cases: list[dict[str, Any]]) -> str:
    from tools.reference_match import reference_label

    return ", ".join(f"{label} (строка {case['row']})" if (label := reference_label(case)) == case["key"] else label for case in cases)


def report_lines(imported: Mapping[str, Any], before: bool = False) -> list[str]:
    """The lines of the report about the values hidden in the CSV of the run (the skeleton's ``hidden``): ``hidden_note`` and what to do on a load into Zephyr, the cases
    the CSV of the import leaves out and those to check before the load, by Key and row (a Key not of the form of Zephyr is named by its row); empty when nothing was hidden.
    *before*: the set was published when the file without a template held the unchanged cases too."""
    note = hidden_note([(item["row"], item["column"]) for item in imported.get("hidden") or []])
    groups = hidden_cases(imported)
    return [f"{note} Если загружаете выпуск в Zephyr поверх старых кейсов, верните эти значения — иначе на их месте останется {HIDDEN}.",
            *([(f"Неизменённые кейсы со скрытым значением (в Zephyr они остаются как были): {_named(same)}. В файле без шаблона на месте значения стоит {HIDDEN} — эти кейсы из него не загружайте; в файле по шаблону их нет."
                 if before else f"В CSV для импорта не положены неизменённые кейсы со скрытым значением (в Zephyr они остаются как были): {_named(same)}.")] if (same := [case for case in groups["withheld"] if not case.get("obsolete")]) else []),
            *([f"Устаревшим кейсам со скрытым значением метка «{OBSOLETE_LABEL}» в CSV для импорта не положена (загрузка записала бы {HIDDEN} поверх настоящего значения): {_named(old)} — поставьте метку в Zephyr вручную."] if (old := [case for case in groups["withheld"] if case.get("obsolete")]) else []),
            *([f"Проверьте перед загрузкой: переписанные кейсы и кейсы без Key со скрытым значением — {_named(groups['check'])}."] if groups["check"] else [])] if note else []


_MANAGED_COLUMNS = {"status": "Status", "folder": "Folder", "owner": "Owner", "estimated_time": "Estimated Time",
                    "components": "Component", "labels": "Labels", "issues": "Coverage (Issues)", "pages": "Coverage (Pages)"}


def _beside_the_script(cases: list[dict[str, Any]]) -> list[tuple[int, str, str]]:
    """The cells outside the Precondition and the steps: Name, Objective, the columns of management, the custom fields, Key."""
    cells: list[tuple[int, str, str]] = []
    for case in cases:  # a custom field is already named by its column
        management = case["management"]  # listed, not merged: a custom field named like another column would replace its cell
        fields = [("Name", case["title"]), ("Objective", case["objective"])]
        fields += [(_MANAGED_COLUMNS.get(field, field), value) for field, value in management.items() if field != "custom_fields"]
        fields += [*management["custom_fields"].items(), ("Key", case["key"])]
        cells += [(case["row"], column, ", ".join(value) if isinstance(value, list) else value) for column, value in fields]
    return cells


def _raw_cells(data: bytes) -> list[tuple[int, str, str]]:
    """(row, column, text) of every cell of the CSV as it stands, the ones beyond the header named by their number; only to name a place."""
    text = data.decode("utf-8-sig", "replace")
    try:
        records = list(csv.reader(io.StringIO(text, newline=""), delimiter=detect_delimiter(text)))
    except (ValueError, csv.Error):
        return []
    header = [cell.strip() for cell in records[0]] if records else []
    return [(row, header[number] if number < len(header) else f"№{number + 1}", cell) for row, record in enumerate(records, start=1) for number, cell in enumerate(record)]


def secret_cell(cases: list[dict[str, Any]], rule_id: str, signature: bool = False, data: bytes = b"") -> str | None:
    """«строка N, колонка X» of the first cell the content rule ``rule_id`` of ``secret_rules`` finds (``signature``: the rule of a signature, judged as
    ``signature_rule`` judges the file), its quotes doubled as in the CSV — never the value.  The cells the reader takes first; then, of the ``data`` of the
    CSV, any cell, the ones the reader leaves out (Plain Text, BDD, the block of a request, a row with no Name, a cell beyond the header) too."""
    cells = _cells(cases, ("Name", "Objective", "Precondition")) + _beside_the_script(cases)
    for row, column, text in sorted(cells, key=lambda cell: cell[0]) + (_raw_cells(data) if data else []):
        line = (text or "").replace('"', '""')
        if (signature_rule(Path("cell.csv"), line.encode("utf-8", "replace")) if signature else quoted_line_rule(".csv", line)) == rule_id:
            return f"строка {row}, колонка {column}"
    return None


# a cell as csv.reader (the dialect of Excel) cuts it: a quoted part (a quote inside is doubled; an open quote runs to the end of the text), then what stands to
# the next delimiter or line break as it is.  No nested quantifier over what its inner part may also match: one pass, no backtracking
_FIELDS = {delimiter: re.compile(r'(?:"[^"]*(?:""[^"]*)*(?:"|\Z))?[^' + delimiter + r'\r\n]*') for delimiter in ",;"}
_QUOTED = re.compile(r'"([^"]*(?:""[^"]*)*)(?:"|\Z)(.*)', re.S)
_LISTS = frozenset(_MANAGED_COLUMNS[field] for field in ("components", "labels", "issues", "pages"))  # the cells ``_each`` passes element by element


def _spans(text: str, delimiter: str) -> list[list[tuple[int, int]]]:
    """The place (start, end) of each cell of each record of ``text``, a blank line a record of none — as ``csv.reader`` reads it (``_masked`` checks)."""
    field, records, at, end = _FIELDS[delimiter], [], 0, len(text)
    while at < end:
        record, first = [], at
        while True:
            stop = field.match(text, at).end()
            record.append((at, stop))
            at = stop
            if at < end and text[at] == delimiter:
                at += 1
            else:
                break
        records.append([] if record == [(first, first)] else record)
        at += 2 if text.startswith("\r\n", at) else 1
    return records


def _decode(raw: str) -> str:
    """The text of a cell from its place in the file: the quoted part without its quotes, the quote inside undoubled, then the rest as it stands."""
    match = _QUOTED.match(raw) if raw.startswith('"') else None
    return raw if match is None else match.group(1).replace('""', '"') + match.group(2)


def _table(cases: list[dict[str, Any]]) -> dict[tuple[int, str], list[str]]:
    """What ``_each`` passes: the texts of each cell (row, column) — a cell of a list, its elements."""
    table: dict[tuple[int, str], list[str]] = {}

    def note(row: int, column: str, text: str, _titled: bool) -> str:
        table.setdefault((row, column), []).append(text)
        return text

    _each(cases, note, own=True)
    return table


def _rebuilt(whole: str, old: list[str], items: list[str], listed: bool) -> str:
    """The text of a cell (``whole``) with its texts ``old`` (the elements of a list, or the text around the block of a request) put as ``items``: the rest as it stands."""
    if listed:
        parts = whole.split(",")
        pieces = iter(items)
        if len(items) != sum(1 for part in parts if part.strip()):
            raise _unreadable()
        return ",".join(part.replace(part.strip(), next(pieces), 1) if part.strip() else part for part in parts)
    if whole.startswith(old[0]):
        return items[0] + whole[len(old[0]):]
    if _REQUEST_BLOCK.sub("", whole) != old[0]:
        raise _unreadable()
    lines = items[0].split("\n")  # text below the block too: each block goes back to the end of the line it stood after, a hidden value changes no count of lines
    for block in _REQUEST_BLOCK.finditer(whole):
        number = min(_REQUEST_BLOCK.sub("", whole[:block.start()]).count("\n"), len(lines) - 1)
        line = lines[number].removesuffix("\r")
        lines[number] = line + block.group() + lines[number][len(line):]
    return "\n".join(lines)


def _unreadable() -> CasesImportError:
    return CasesImportError("ZEPHYR_CSV_NOT_CSV", "CSV режется на ячейки двумя способами по-разному — файл не принят")


def _masked(data: bytes, cases: list[dict[str, Any]], hidden: list[dict[str, Any]]) -> tuple[str, str]:
    """``(cleaned, judged)``: the text of the CSV with each cell the reader takes put as the package passes it on (``hidden``, the cases ``hide_passwords`` made of ``cases``),
    and the same with the parameters ``{name}`` of those cells read as placeholders.  A cell of a replacement is replaced whole, by its place in the file — not by its value over
    the file; all else (Key, Priority, Plain Text, BDD, the block of a request in Test Data, a cell of a row with no Name or beyond the header) stands as written.
    ``judged`` is what the rule of «key — value» reads; ``cleaned`` is what goes on."""
    text = data.decode("utf-8-sig")
    try:
        delimiter = detect_delimiter(text)
        records = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    except (ValueError, csv.Error):
        raise _unreadable() from None
    spans = _spans(text, delimiter)  # the one cut of the file: it must give the cells ``csv.reader`` gives, or the file is not taken
    if len(spans) != len(records) or any(len(cut) != len(record) or any(_decode(text[start:end]) != cell for (start, end), cell in zip(cut, record))
                                         for cut, record in zip(spans, records)):
        raise _unreadable()
    index = {name.strip(): number for number, name in enumerate(records[0])}  # the last of two equal names, as the reader
    after = _table(hidden)
    edits: tuple[list[tuple[int, int, str]], list[tuple[int, int, str]]] = ([], [])
    for (row, column), old in _table(cases).items():
        new = after[(row, column)]
        soft = [_PARAMETER.sub("<имя>", item) for item in new]
        if new == old and soft == old:
            continue
        place = index.get(STEP_COLUMNS.get(column, column))
        if place is None:
            raise _unreadable()
        start, end = spans[row - 1][place]
        value = records[row - 1][place]
        whole = unformula(value)
        for found, items in zip(edits, (new, soft)):
            if items != old:
                body = value[:len(value) - len(whole)] + _rebuilt(whole, old, items, column in _LISTS)
                found.append((start, end, '"' + body.replace('"', '""') + '"' if text[start] == '"' else body))
    return tuple(_apply(text, found) for found in edits)  # type: ignore[return-value]


def _apply(text: str, edits: list[tuple[int, int, str]]) -> str:
    pieces, at = [], 0
    for start, end, raw in sorted(edits):
        pieces += [text[at:start], raw]
        at = end
    return "".join(pieces) + text[at:]


def _quoted(cleaned: str, values: list[str]) -> str:
    """``cleaned`` for the output only: in each cell of it — of the reader or beyond it, the header and the column Priority (the reader checks it) left out — each place a value
    the first pass hid (``MIN_ELSEWHERE`` signs or more, the borders neither a letter nor a digit) stands in is ``HIDDEN``, one expression.  The value is looked for in the text
    of a cell and put back in its record (a quote doubled as in the file): never across the border of two cells, so the cells, the records and the quotes of the file stay.
    Taken after the judgment: the rule never reads it."""
    wide = _elsewhere(values)
    if not wide:
        return cleaned
    word = re.compile(r"(?<![^\W_])(?:" + _alternation(wide) + r")(?![^\W_])")
    records = _spans(cleaned, detect_delimiter(cleaned))
    checked = {number for number, (start, end) in enumerate(records[0] if records else []) if _decode(cleaned[start:end]).strip() == "Priority"}
    edits = []
    for record in records[1:]:
        for number, (start, end) in enumerate(record):
            text = _decode(cleaned[start:end])
            found = word.sub(HIDDEN, text) if number not in checked else text
            if found != text:
                edits.append((start, end, '"' + found.replace('"', '""') + '"' if cleaned[start] == '"' else found))
    return _apply(cleaned, edits)


def hidden_bytes(data: bytes) -> bytes:
    """The CSV of cases as the package may quote its lines: each cell the reader takes as it passes it on (a password of it replaced by HIDDEN), the rest as written,
    and the values hidden in a cell hidden where they stand elsewhere as a word (``_quoted``); the same bytes where there is nothing to replace."""
    cases = read_cases(data, hide=False)
    hidden, _places, values = hide_passwords(cases)
    quoted = _quoted(_masked(data, cases, hidden)[0], values)
    return data if quoted == data.decode("utf-8-sig") else quoted.encode("utf-8")


def refuse_repeated_keys(cases: list[dict[str, Any]]) -> None:
    """One Key — one case: a case a generator rewrote must not pass for a human one by a doubled Key.  Called after ``refuse_secrets``: a Key
    that is a secret by any rule is refused there, without its value, and never quoted here.  An empty Key is no repeat."""
    first_row: dict[str, int] = {}
    errors: list[str] = []
    for case in cases:
        if key := (case["key"] or "").strip():
            if key in first_row:
                errors.append(f"строки {first_row[key]} и {case['row']}: один Key «{key}» у двух кейсов")
            first_row.setdefault(key, case["row"])
    if errors:
        raise CasesImportError("ZEPHYR_CSV_ROWS", "; ".join(errors), "repeated-key")


def refuse_secrets(project: Path, rel: str, data: bytes, cases: list[dict[str, Any]], name: str = "") -> tuple[list[dict[str, Any]], str]:
    """A CSV the model would read (``--cases``, ``--reference``, ``style.samples``, said by ``name``): ``(the cases with the passwords of their cells replaced
    by HIDDEN, the sentence ``hidden_note`` says of it)``.  Refused, ``IMPORT_CSV_SECRET`` by row and column and never the value, is what no replacement takes:
    a Key that reads as a password, a signature of a token, a private key or an address with a login and a password (judged on the raw text), and a
    secret the rule of «key — value» finds in the text the package passes on — the cells it takes with their passwords replaced, the rest of the file as written:
    a password beyond the cells the reader takes (Plain Text, BDD, the block of a request) is no cell's, the file is refused with it."""
    hidden, places, values = hide_passwords(cases)
    wide = _elsewhere(values)
    word = re.compile(r"(?<![^\W_])(?:" + _alternation(wide) + r")(?![^\W_])") if wide else None  # a Key is never replaced: one that says a value hidden in another cell is refused
    keys = [case["row"] for case in hidden if _cell_values(case["key"] or "", True) or assigned_spans(case["key"] or "") or word and word.search(case["key"] or "")]
    if keys:
        raise CasesImportError("IMPORT_CSV_SECRET", f"{name}{rel}: строка {keys[0]}, колонка Key: похоже на пароль")
    found = signature_rule(project / rel, data)  # a signature is judged on the raw text, before any replacement or parameter: neither a value hidden elsewhere nor {…} breaks it
    secret = (found, "token-signature") if found else secret_rule(project / rel, _masked(data, cases, hidden)[1].encode("utf-8"), rel)  # else the rule the inventory would leave the CSV out by
    if secret is not None:
        cell = secret_cell(cases if found else hidden, secret[0], bool(found), data)  # a signature is looked for in the cells as they are: a value hidden in one is no signature any more
        raise CasesImportError("IMPORT_CSV_SECRET", f"{name}{rel}: " + (f"{cell}: " if cell else "")
                               + f"правило секретов {secret[0]} ({secret[1]}) — файл не войдёт в опись")
    return hidden, hidden_note(places)


def _cells(cases: list[dict[str, Any]], case_columns: tuple[str, ...]) -> list[tuple[int, str, str]]:
    fields = {"Name": "title", "Objective": "objective", "Precondition": "preconditions"}
    cells = [(case["row"], column, case[fields[column]]) for case in cases for column in case_columns]
    cells += [(step["row"], column, step[field]) for case in cases for step in case["steps"]
              for column, field in (("Step", "action"), ("Test Data", "test_data"), ("Expected Result", "expected"))]
    return sorted(cells, key=lambda cell: cell[0])


def read_cases(data: bytes, hide: bool = True, headers: bool = True, notes: list[str] | None = None, blocks: bool = False) -> list[dict[str, Any]]:
    """The cases of the CSV with the passwords of their cells replaced (``hide_passwords``): the one reader of everything the package passes on;
    ``hide=False`` is for the check of the file alone (``refuse_secrets``).  A v4 export of the package is refused by the one check of the reference
    and import readers (``require_human_csv``).

    A cell no faithful answer could keep is refused by row — an empty Step or Expected Result, a service mark
    as the expected result (the canonical rule ``service_expected``); a CSV with no case at all (only the header, or no row with a Name) is
    refused whole — with no case the run has no requirement, and scan and ready say so before a run, with ``--docs`` or without."""
    try:
        cases = parse_zephyr_csv(data, notes, blocks)
        require_human_csv(cases)
    except ZephyrCsvError as error:
        raise CasesImportError(error.code, str(error).split(": ", 1)[1]) from None
    errors: list[str] = [] if cases else ["в CSV нет ни одного кейса: нет строки с заполненным Name"]  # no case, no requirement of the run: refused here, before any run
    for case in cases:
        for step in case["steps"]:
            if not step["action"].strip():
                errors.append(f"строка {step['row']}: пустой Step")
            expectations = split_expected(step["expected"])
            if not expectations:
                errors.append(f"строка {step['row']}: пустой Expected Result")
            errors += [f"строка {step['row']}: служебный ожидаемый результат «{_BLANKS.split(text)[0].strip()}»"
                       for text in expectations if service_expected(_BLANKS.split(text)[0])]
    if errors:
        raise CasesImportError("ZEPHYR_CSV_ROWS", "; ".join(errors), "" if cases else "no-cases")
    return hide_passwords(cases, headers)[0] if hide else cases


def source_requirements(path: str, data: bytes, cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    digest = "sha256:" + hashlib.sha256(data).hexdigest()
    return [{"source_requirement_id": f"SREQ-{number:04d}", "display_order": number,
             "text": case["objective"] if case["objective"].strip() else case["title"],
             "provenance": [f"{path}#строка {case['row']}"], "digest": digest}
            for number, case in enumerate(cases, start=1)]


OUTSIDE = "SREQ-CSV-"  # the requirement code makes for a case linked to no document requirement («вне документов»)
OBSOLETE_LABEL = "устарел"  # the one label code puts on a case of the CSV: its requirement was removed (verdict ``obsolete``)


def case_sources(case: Mapping[str, Any]) -> list[str]:
    """The source requirements a skeleton case traces to — its links (stage 2) or its own row's one (stage 1)."""
    return list(case["source_requirement_ids"]) if "source_requirement_ids" in case else [str(case["source_requirement_id"])]


def is_new_case(case: Mapping[str, Any], mappings: list[Mapping[str, Any]], write: set[str]) -> bool:
    """A case of a candidate is new — written by the generator, not the human — when every source requirement it traces to
    (its canonical requirements through ``mappings``) is one no case of the CSV links (``write``).  The one rule the batch
    check and the review of an import use."""
    ids = set(case.get("requirement_ids") or [])
    found = {mapping.get("source_requirement_id") for mapping in mappings if ids & set(mapping.get("canonical_requirement_ids") or [])}
    return bool(found) and found <= write


def own_case_ids(answer: Any, imported: Mapping[str, Any] | None) -> frozenset[str]:
    """The ids of the cases of *answer* (a fragment, a candidate) that are the person's: by the receipt of the import, with a Key or without one.  Nobody changes their texts."""
    if imported is None or not isinstance(answer, Mapping):
        return frozenset()
    write = set(imported.get("write") or [row["source_requirement_id"] for row in imported.get("gaps") or []])  # the skeleton of a batch names them, the whole one has the gaps
    mappings = [row for row in _list(answer.get("source_to_canonical_mappings")) if isinstance(row, Mapping)]
    return frozenset(case["case_id"] for case in _list(answer.get("test_cases"))
                     if isinstance(case, Mapping) and isinstance(case.get("case_id"), str) and not is_new_case(case, mappings, write))


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def planned_gaps(root: Path, attempt_id: str, imported: Mapping[str, Any]) -> list[str]:
    """The gaps the generator writes new cases for: those the published plan owns — the human may exclude one on the pause
    (``SCOPE_PENDING``); before the plan every gap."""

    owned = _planned(root, attempt_id)
    return [row["source_requirement_id"] for row in imported.get("gaps") or [] if owned is None or row["source_requirement_id"] in owned]


def _planned(root: Path, attempt_id: str) -> set[str] | None:
    """The source requirements the published plan owns; None before it."""
    from tools.run_receipts import read_attempt_receipt

    try:
        plan = read_attempt_receipt(Path(root), attempt_id, "batch-plan", "ARTIFACT_PUBLISHED")["record"]["plan"]
    except (KeyError, OSError, ValueError):
        return None
    return {item for batch in plan["batches"] for item in batch["owned_source_requirement_ids"]}


def left_out_rows(root: Path, attempt_id: str, imported: Mapping[str, Any]) -> list[int]:
    """The CSV rows of the cases in no batch of the plan: the person left every requirement they check out of the run, so nobody answers for them and the set has none of them."""
    owned = _planned(root, attempt_id)
    return [] if owned is None else [int(case["row"]) for case in imported["cases"] if not owned.intersection(case_sources(case))]


def canonical_management(case: Mapping[str, Any]) -> dict[str, Any]:
    """The canonical management of an imported case — Key, folder, labels, custom fields as the skeleton has them (the CSV's, and the label of an obsolete case)."""
    management = case["management"]
    return {"status": management["status"], "folder": management["folder"], "components": management["components"],
            "labels": management["labels"], "owner": management["owner"], "estimated_time": management["estimated_time"],
            "external_keys": {"zephyr_scale": case["key"]} if case["key"] else {},
            "external_links": {"issues": management["issues"], "pages": management["pages"]},
            "custom_fields": management["custom_fields"]}


def tracker_fields(management: Mapping[str, Any] | None) -> dict[str, Any]:
    """The Key of Zephyr and the links to a task or a page a case names (``external_keys``, ``external_links``), empty ones left out: what only the CSV of the human
    holds — the generator makes none up.  Of two cases the same ones name the same.  A field of the wrong type names nothing: the validator of the document refuses it."""
    management = management if isinstance(management, Mapping) else {}
    keys, links = management.get("external_keys"), management.get("external_links")
    keys, links = keys if isinstance(keys, Mapping) else {}, links if isinstance(links, Mapping) else {}
    return {"keys": {name: value for name, value in keys.items() if value}, **{kind: list(links[kind]) if isinstance(links.get(kind), list) else [] for kind in ("issues", "pages")}}


def _verdict_errors(links: list[Mapping[str, Any]], requirements: list[Mapping[str, Any]], found: Any) -> list[str]:
    """The verdict rules of an answer: a row the scope judges has one, ``rewrite`` and ``obsolete`` only inside the scope, ``obsolete`` only for a requirement the delta removes."""
    from tools.cases_scope import identities, judged_rows, unmatched

    missing = unmatched(requirements, found)
    if found.affected and len(missing) == len(found.affected):
        return ["имена дельты не найдены среди требований: " + ", ".join(f"{cap}/{name}" for cap, name in missing[:5]) + " — повторите scan: он назовёт причину"]  # the scan stops on it before the model; no advice the model cannot do
    judged, errors = set(judged_rows(links, requirements, found)), []
    added = {str(item["source_requirement_id"]) for item in requirements if identities(item) & found.added}
    for link in links:
        row, verdict, ids = link["row"], link.get("verdict"), link["source_requirement_ids"]
        removed = link.get("removed") or {}
        errors += [f"строка {row}: {', '.join(item for item in ids if item in added)} добавлено изменением, у добавленного требования старых кейсов нет — убери его из связей строки (так только для ещё не внесённого изменения)"] * bool(added & set(ids))
        if verdict is None:
            errors += [f"строка {row}: нет verdict"] * (row in judged)
        elif verdict != "fits" and row not in judged:
            errors.append(f"строка {row}: verdict {verdict} вне области")
        elif verdict == "rewrite":
            errors += [f"строка {row}: rewrite без требований"] * (not ids) + [f"строка {row}: rewrite без reason"] * (not str(link.get("reason") or "").strip())
        elif verdict == "obsolete":
            errors += ([f"строка {row}: obsolete со связями"] * bool(ids) + [f"строка {row}: obsolete без reason"] * (not str(link.get("reason") or "").strip())
                       + [f"строка {row}: removed не среди удалённых дельтой"] * ((removed.get("capability"), removed.get("name")) not in found.gone))
        if removed and verdict != "obsolete":
            errors.append(f"строка {row}: removed без obsolete")
    return errors


def require_case_links(cases: list[dict[str, Any]], requirements: list[Mapping[str, Any]], links: Any, found: Any = None) -> None:
    """One link per case row of the CSV, to source requirements of the answer; no requirements only with a reason.  With the
    scope of the run (``found``, ``tools.cases_scope``) the verdicts too."""
    known = {str(item["source_requirement_id"]) for item in requirements}
    rows = [case["row"] for case in cases]
    if not isinstance(links, list) or not all(isinstance(link, Mapping) for link in links):
        raise CasesImportError("IMPORT_CASE_LINKS", "нет analytics_documentation.case_links")
    given = [link.get("row") for link in links]
    errors = [f"строка {row}: нет связи" for row in rows if row not in given]
    errors += [f"строка {row}: связей {given.count(row)}" for row in dict.fromkeys(given) if given.count(row) > 1]
    errors += [f"строка {row}: не строка кейса CSV" for row in dict.fromkeys(given) if row not in rows]
    for link in links:
        ids = link.get("source_requirement_ids")
        if not isinstance(ids, list):
            errors.append(f"строка {link.get('row')}: нет source_requirement_ids")
            continue
        errors += [f"строка {link.get('row')}: {item} не SREQ ответа" for item in ids if item not in known]
        if not ids and not str(link.get("reason") or "").strip():
            errors.append(f"строка {link.get('row')}: пусто без reason")
    if found is not None and all(isinstance(link.get("source_requirement_ids"), list) and "row" in link for link in links):
        errors += _verdict_errors(links, requirements, found)  # with the links: the one retry of the stage has to name everything
    if errors:
        by_cause: dict[str, list[str]] = {}  # the rows of one cause in one entry, none cut off: «строки 2, 3: нет verdict»
        for error in errors:
            head, _, cause = error.partition(": ")
            by_cause.setdefault(cause if head.startswith("строка ") else error, []).append(head.removeprefix("строка ") if head.startswith("строка ") else "")
        raise CasesImportError("IMPORT_CASE_LINKS", "; ".join((f"строк{'и' if len(rows) > 1 else 'а'} {', '.join(rows)}: {cause}" if rows[0] else cause)
                                                              for cause, rows in list(by_cause.items())[:12]))


def marker_requirements(path: str, data: bytes, requirements: list[Mapping[str, Any]], links: list[Mapping[str, Any]], headers: bool = True) -> list[dict[str, Any]]:
    """The requirements of the merged marker of an import with documents — every requirement of the answer in its
    order (one no case links stays: new cases are written for it), then one per case linked to none (text the objective,
    else the name, provenance ``<csv>#строка N``); ``display_order`` 1..N again, as the plan requires."""
    kept = sorted((dict(item) for item in requirements), key=lambda item: item["display_order"])
    by_row = {link["row"]: link for link in links}
    digest = "sha256:" + hashlib.sha256(data).hexdigest()
    outside = [{"source_requirement_id": f"{OUTSIDE}{case['row']}", "text": case["objective"] if case["objective"].strip() else case["title"],
                "provenance": [f"{path}#строка {case['row']}"], "digest": digest}
               for case in read_cases(data, headers=headers) if not by_row[case["row"]]["source_requirement_ids"]]
    return [{**item, "display_order": number} for number, item in enumerate([*kept, *outside], start=1)]


def gaps(requirements: list[Mapping[str, Any]], links: list[Mapping[str, Any]]) -> list[dict[str, str]]:
    """The document requirements no case of the CSV links — the gaps of the import: the generator writes new cases for them,
    the report and the analyst name them."""
    linked = {item for link in links for item in link["source_requirement_ids"]}
    return [{"source_requirement_id": str(item["source_requirement_id"]), "text": str(item["text"])}
            for item in requirements if item["source_requirement_id"] not in linked]


def outside_rows(imported: Mapping[str, Any]) -> list[int]:
    """The CSV rows of the cases linked to no document requirement («вне документов»)."""
    return [int(case["row"]) for case in imported["cases"] if any(source.startswith(OUTSIDE) for source in case_sources(case))]


def _cut(value: Any) -> Any:
    """A text of the model in the skeleton, which the generator reads, is not longer than 2000 signs (shorter ones stay as they are)."""
    return value[:2000] if isinstance(value, str) else {key: _cut(item) for key, item in value.items()} if isinstance(value, Mapping) else value


def _verdict_keys(link: Mapping[str, Any]) -> dict[str, Any]:
    """What the skeleton keeps of a verdict — only when the answer gave one, so a run without verdicts has the bytes it always had."""
    if not link.get("verdict"):
        return {}
    return {"verdict": link["verdict"], **{key: _cut(link[source]) for key, source in (("verdict_reason", "reason"), ("removed", "removed")) if link.get(source)}}


def verdict_groups(imported: Mapping[str, Any], left_out: Collection[int] = ()) -> dict[str, list[int]]:
    """The rows of the CSV by what the update makes of their case: ``rewritten``, ``obsolete``, ``manual`` (a linked case that fits, with a
    doubt in its reason), ``outside`` (linked to no document requirement), ``unchanged``; those *left_out* of the set (``left_out_rows``) are in no group."""
    groups: dict[str, list[int]] = {name: [] for name in ("rewritten", "obsolete", "manual", "outside", "unchanged")}
    outside = set(outside_rows(imported))
    for case in imported["cases"]:
        if case["row"] in left_out:
            continue
        verdict = case.get("verdict")
        name = ("rewritten" if verdict == "rewrite" else "obsolete" if verdict == "obsolete" else "outside" if case["row"] in outside
                else "manual" if case.get("verdict_reason") else "unchanged")
        groups[name].append(int(case["row"]))
    return groups


def _found(case: Mapping[str, Any], mappings: list[Mapping[str, Any]]) -> set[Any]:
    ids = set(case.get("requirement_ids") or [])
    return {mapping.get("source_requirement_id") for mapping in mappings if ids & set(mapping.get("canonical_requirement_ids") or [])}


def is_rewritten(case: Mapping[str, Any], mappings: list[Mapping[str, Any]], imported: Mapping[str, Any], peers: Sequence[Mapping[str, Any]] = ()) -> bool:
    """A case of a candidate is the rewrite of an old one when it has the Key of the one imported case with the verdict ``rewrite`` (the Key
    a rewrite keeps), else traces to exactly the source requirements of that case — its text is the generator's, its ``priority`` and
    ``management`` stay the human's.  Without a Key and with several imported cases of the same sources (a positive and a negative case of one
    requirement) the k-th such case of the candidate by ``display_order`` is the k-th by row (``peers``: the cases of the candidate)."""
    same = rows_of(case, mappings, imported, peers)
    return len(same) == 1 and same[0].get("verdict") == "rewrite"


def rows_of(case: Mapping[str, Any], mappings: list[Mapping[str, Any]], imported: Mapping[str, Any], peers: Sequence[Mapping[str, Any]] = ()) -> list[Mapping[str, Any]]:
    """The skeleton rows an imported case may be: by its Key, else by exactly its sources, of several the k-th by row for the k-th such case (``peers``); several when that cannot tell."""
    found = _found(case, mappings)
    key = ((case.get("management") or {}).get("external_keys") or {}).get("zephyr_scale")
    same = [item for item in imported["cases"] if key and item["key"] == key] or [item for item in imported["cases"] if set(case_sources(item)) == found]
    if len(same) > 1 and not key:
        mates = sorted((peer for peer in peers if _found(peer, mappings) == found), key=lambda peer: peer.get("display_order", 0))
        same = [sorted(same, key=lambda item: item["row"])[mates.index(case)]] if len(mates) == len(same) and case in mates else same
    return same


def restored_rows(candidate: Mapping[str, Any], out: Sequence[str], imported: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    """``(case_id, skeleton row)`` of the imported cases the set left out (``out``), by row — the human's cases the export keeps; a new case is not among them; rows that
    cannot be told apart are all kept (a duplicate in Zephyr is better than a lost case)."""
    mappings, gaps = candidate.get("source_to_canonical_mappings") or [], {row["source_requirement_id"] for row in imported.get("gaps") or []}
    cases = candidate["test_cases"]
    found = {row["row"]: (case["case_id"], row) for case in cases if case["case_id"] in out and not is_new_case(case, mappings, gaps) for row in rows_of(case, mappings, imported, cases)}
    return [found[number] for number in sorted(found)]


def _labelled(management: Mapping[str, Any], link: Mapping[str, Any]) -> Mapping[str, Any]:  # the label of an obsolete case last, unless an element is that label already
    labels = management["labels"]
    obsolete = link.get("verdict") == "obsolete" and not any(item.casefold() == OBSOLETE_LABEL for item in labels)
    return {**management, "labels": [*labels, OBSOLETE_LABEL]} if obsolete else management


def imported_value(path: str, data: bytes, links: list[Mapping[str, Any]] | None = None,
                   requirements: list[Mapping[str, Any]] | None = None, headers: bool = True, blocks: bool = True) -> dict[str, Any]:
    """The skeleton of the import: the human fields of every case as the CSV has them (one exception: the label ``OBSOLETE_LABEL`` that code
    puts on a case with the verdict ``obsolete``), one source requirement per case.

    Preconditions are one element (the cell), the expected result of a step is cut at blank lines (v5 joins the
    expectations with one), an empty priority is MEDIUM.  The model completes only the machine part around it.

    With the links of an import with documents a case traces to ``source_requirement_ids`` (its links, else its
    «вне документов» requirement) and the skeleton names the ``gaps``; without links it is the skeleton of stage 1."""
    cases, places, _values = hide_passwords(read_cases(data, hide=False), headers)  # what the model and the files of the run get is hidden
    by_row = {link["row"]: link for link in links or []}
    rows = []
    normalized: list[dict[str, Any]] = []  # the cells code fills in one way only; the check compares with them
    for requirement, case in zip(source_requirements(path, data, cases), cases):
        if not case["objective"].strip():
            normalized.append({"row": case["row"], "field": "objective"})
        normalized += [{"row": step["row"], "field": "test_data"} for step in case["steps"] if not step["test_data"].strip()]
        sources = ({"source_requirement_ids": list(by_row[case["row"]]["source_requirement_ids"]) or [f"{OUTSIDE}{case['row']}"]}
                   if links is not None else {"source_requirement_id": requirement["source_requirement_id"]})
        link = by_row.get(case["row"]) or {}
        rows.append({
            **sources, **_verdict_keys(link), "row": case["row"], "key": case["key"],
            "title": case["title"], "objective": case["objective"] if case["objective"].strip() else case["title"],
            "preconditions": [case["preconditions"]] if case["preconditions"].strip() else [],
            "priority": case["priority"] or "MEDIUM", "management": _labelled(case["management"], link),
            "steps": [{"row": step["row"], "action": step["action"], "test_data": step["test_data"] if step["test_data"].strip() else "—",
                       "expectations": split_expected(step["expected"])}
                      for step in case["steps"]],
        })
    return with_digest({"schema_version": "1.0.0", "csv": path, "csv_digest": "sha256:" + hashlib.sha256(data).hexdigest(), "cases": rows,
                        **({"normalized": normalized} if normalized else {}),
                        **({"hidden": [{"row": row, "column": column} for row, column in places]} if places else {}),  # where, never what: for the report
                        **({"gaps": gaps(requirements or [], links)} if links is not None else {}),
                        **({"blocks": _kept_blocks(data, headers)} if blocks and any(case["key"] for case in cases) else {})})


def _kept_blocks(data: bytes, headers: bool) -> list[dict[str, Any]]:
    """``[{row, block}]`` of the steps of the cases with a Key whose CSV holds a block «Запрос curl»: the block as the CSV has it, its passwords hidden as those of the text."""
    cases = hide_passwords(read_cases(data, hide=False, blocks=True), headers)[0]
    found = ((step["row"], "".join(match.group() for match in _REQUEST_BLOCK.finditer(step["test_data"]))) for case in cases if case["key"] for step in case["steps"])
    return [{"row": row, "block": block.replace("\r\n", "\n")} for row, block in found if block]


def _said(text: str) -> str:
    return text.replace("\r\n", "\n").strip() or "—"


def their_blocks(imported: Mapping[str, Any]) -> dict[str, dict[tuple[str, str], str]]:
    """{Key: {(action, data) of a step: its block, "" where the CSV had none}} of the skeleton; ``{}`` for one that did not record the blocks."""
    if "blocks" not in imported:
        return {}
    by_row = {entry["row"]: entry["block"] for entry in imported["blocks"]}
    return {case["key"]: {(_said(step["action"]), _said(step["test_data"])): by_row.get(step["row"], "") for step in case["steps"]} for case in imported["cases"] if case["key"]}


def with_their_blocks(data: bytes, blocks: Mapping[str, Mapping[tuple[str, str], str]]) -> bytes:
    """The CSV of the package with the block «Запрос curl» of the steps of the cases of *blocks*: a step said as the CSV said it keeps the block it had, or has none; a step written
    anew has the block of its new request, and none where no step of the case had one."""
    head, cases = _case_records(data)
    header = next(csv.reader([head]))
    key_at, action_at, data_at = header.index("Key"), header.index(_STEP), header.index(_DATA)
    out = [head]
    for _name, text in cases:
        rows = list(csv.reader(io.StringIO(text, newline="")))
        theirs = blocks.get(rows[0][key_at])
        written = theirs is not None and [list(row) for row in rows]
        for row in written or ():
            bare = _REQUEST_BLOCK.sub("", row[data_at])
            block = theirs.get((_said(unformula(row[action_at])), _said(unformula(bare))))
            if block is not None or not any(theirs.values()):
                row[data_at] = bare + (block or "")
        if written and written != rows:
            output = io.StringIO(newline="")
            csv.writer(output, delimiter=",", quotechar='"', lineterminator="\r\n").writerows(written)
            text = output.getvalue()
        out.append(text)
    return (b"\xef\xbb\xbf" if data.startswith(b"\xef\xbb\xbf") else b"") + "".join(out).encode("utf-8")


def slice_value(imported: Mapping[str, Any], plan: Mapping[str, Any], batch_id: str) -> dict[str, Any]:
    """The skeleton of one batch — the imported cases it owns, in the order of the plan, and the normalized cells
    of their rows only.  The last tc-generator input of that batch; the whole skeleton is no batch's input."""
    batch = next((row for row in plan.get("batches") or [] if row.get("batch_id") == batch_id), None)
    if batch is None:
        raise ValueError(f"{batch_id} is not a batch of the plan {plan.get('digest')}")
    owned = batch["owned_source_requirement_ids"]
    order = {source: index for index, source in enumerate(owned)}
    cases = sorted((case for case in imported["cases"] if set(case_sources(case)) & set(owned)),  # by its first source
                   key=lambda case: (min(order.get(source, len(order)) for source in case_sources(case)), case["row"]))
    rows = {case["row"] for case in cases} | {step["row"] for case in cases for step in case["steps"]}
    normalized = [cell for cell in imported.get("normalized") or [] if cell["row"] in rows]
    write = write_sources(imported, owned)
    return with_digest({"schema_version": "1.0.0", "csv": imported["csv"], "csv_digest": imported["csv_digest"], "plan_digest": plan["digest"],
                        "batch_id": batch_id, "cases": cases, **({"normalized": normalized} if normalized else {}),
                        **({"write": write} if write else {})})


def write_sources(imported: Mapping[str, Any], owned: list[str]) -> list[str]:
    """The owned source requirements no case of the CSV links — the batch writes new cases for them."""
    gaps = {row["source_requirement_id"] for row in imported.get("gaps") or []}
    return [source for source in owned if source in gaps]


def run_csv(root: Path, attempt: Mapping[str, Any]) -> tuple[str, bytes] | None:
    """``(path, bytes)`` of the CSV of an import run, the bytes as the inventory of the attempt binds them — or, for a CSV the inventory leaves out by a rule
    of «key — value», as the manifest pins them (``scan_request.cases_sha256``); None for a run without ``--cases``."""
    from tools import run_journal
    from tools.project_inventory import read_inventory_receipt

    root = Path(root).resolve()
    path = cases_path(root)
    if path is None:
        return None
    baseline = run_journal.frozen_baseline(root, attempt)
    inventory = read_inventory_receipt(project_of(root), root, root / "inventories" / (str(baseline["inventory_digest"]).removeprefix("sha256:") + ".json"))
    row = next((item for item in inventory["files"] if item["project_path"] == path), None)  # bytes bound by the inventory
    secret = next((item for item in inventory.get("exclusions") or [] if item.get("project_path") == path and item.get("reason_code") == "SECRET_SUSPECTED"), None)
    left_out = row is None and secret is not None  # no row: left out by a rule of the family «key — value» (the manifest pins its bytes) or a changed file
    if row is None and not left_out:
        raise CasesImportError("IMPORT_CSV_CHANGED", path)
    expected = _pinned(root, path, secret) if left_out else row["content_digest"]
    try:
        data = bound_bytes(project_of(root), path, expected)  # read once in a command: the digest and the parse are of these bytes
    except OSError:  # deleted or unreadable is changed: the same refusal and the same way out
        data = None
    if data is None:
        raise CasesImportError("IMPORT_CSV_CHANGED", path)
    scanned_cases(project_of(root), path, data)  # the one reader of the CSV of a run judges the bytes it reads: the text after the replacement passes the rule of the file whole, else the file stays refused
    return path, data


def scanned_cases(project: Path, rel: str, data: bytes) -> None:
    """``refuse_secrets`` on the file whole, once for the bytes in one command: the verdict is kept in the closure by their sha256, a refusal never."""
    from tools.run_store import CLOSURE_CACHE

    cache = CLOSURE_CACHE.get()
    key = ("csv-secrets", str(project), rel, hashlib.sha256(data).hexdigest())
    if cache is not None and key in cache:
        return
    cases = read_cases(data, hide=False)
    refuse_secrets(project, rel, data, cases)
    refuse_repeated_keys(cases)
    if cache is not None:
        cache[key] = True


KEY_VALUE_RULES = {"password-assignment-v1", "token-assignment-v1"}  # the rules of «key — value»: a CSV they leave out is read by its pinned bytes


def pinned_digest(project: Path, rel: str, data: bytes) -> str | None:
    """What ``scan_request.cases_sha256`` pins: the sha256 of the bytes of a CSV the inventory leaves out by a rule of «key — value»; None for any other CSV."""
    found = secret_rule(project / rel, data, rel)
    return "sha256:" + hashlib.sha256(data).hexdigest() if found is not None and found[0] in KEY_VALUE_RULES else None


def _pinned(root: Path, path: str, secret: Mapping[str, Any]) -> str:
    """The digest of the bytes of a CSV left out of the inventory.  Trusted when the manifest has it and the first event of the journal binds that manifest
    (event ``RUN_CREATED``: its artifact is the manifest's own digest) — not a file the agent can rewrite; refused for a rule outside the family or no pin."""
    from tools import run_journal

    manifest = _manifest(root)
    pinned = (manifest.get("scan_request") or {}).get("cases_sha256")
    if secret.get("scanner_rule_id") not in KEY_VALUE_RULES or not pinned or run_journal.derive_state(root)["events"][0].get("artifact_digest") != manifest.get("digest"):
        raise CasesImportError("IMPORT_CSV_SECRET", f"{path}: правило секретов {secret.get('scanner_rule_id')} — файл не вошёл в опись")
    return str(pinned)


def _manifest(root: Path) -> dict[str, Any]:
    """The manifest of the run the strict way (sealed, with its schema, the boundary of the run) — not a second raw read of the file."""
    from tools import run_store

    return dict(run_store.read_run(Path(root))["manifest"])


def cases_path(root: Path) -> str | None:
    manifest = _manifest(root)
    value = (manifest.get("scan_request") or {}).get("cases")
    return str(value) if value else None


def requirements_artifact(path: str, data: bytes, headers: bool = True) -> dict[str, Any]:
    """The answer of ``context-marker:requirements`` code builds from the CSV of an import: one requirement per case."""
    return {
        "schema_version": "5.0.0", "stage": "context-marker",
        "artifacts": {"analytics_documentation": {"requirements": source_requirements(path, data, read_cases(data, headers=headers))},
                      "source_code_and_diff": {"sources": [REQUIREMENTS_PLACEHOLDER]}},
        "warnings": [],
    }


def is_code_requirements(root: Path, attempt: Mapping[str, Any], value: Mapping[str, Any]) -> bool:
    """A fact of the journal, not a label — an import without documents whose requirements answer is byte for
    byte the one code builds from the CSV the inventory binds.  Such requirements are the cases, not an OpenSpec reading."""
    root = Path(root).resolve()
    if cases_path(root) is None:
        return False
    manifest = _manifest(root)
    if (manifest.get("scan_request") or {}).get("docs"):
        return False
    try:
        found = run_csv(root, attempt)
    except (CasesImportError, OSError, ValueError):
        return False
    return found is not None and any(dict(value) == requirements_artifact(*found, headers=headers) for headers in (True, False))  # False: a run made before the headers


def cases_view(root: Path) -> Path:
    """Where the view of the cases of an import with documents stands: ``<run>/doc-sections/<name>``."""
    from tools.doc_sections import view_name

    return Path(root) / "doc-sections" / view_name(str(cases_path(root)), "cases")


def requirement_csv(project: Path, root: Path) -> Path:
    """The file the requirements step of an import with documents reads for its CSV, as it is listed: the view ``write_cases_view`` made, else the CSV itself.
    A listing — a measurement, the report of a closed run — never reads the CSV and never writes."""
    path = str(cases_path(root))
    return cases_view(root) if cases_view(root).is_file() else Path(path) if Path(path).is_absolute() else project / path


def write_cases_view(project: Path, root: Path) -> None:
    """At the request of the requirements step of an import with documents: the view of the parsed cases of the CSV (``row`` is the row of the CSV, a value that reads as a
    password is ``HIDDEN``) is written in ``<run>/doc-sections`` from the bytes ``run_csv`` binds (the inventory, or the pin of the manifest) — always, hiding something or not:
    the role reads the view and never opens the CSV of the user.  Written again when its bytes differ (the file of the user is no file of the step, and a view an agent
    changed, or one an earlier attempt wrote of an old CSV, is not trusted).  A CSV changed since the scan is refused here, before the step is asked."""
    from tools.confined_output import atomic_write_confined_bytes_at_root
    from tools.run_journal import derive_state

    if not docs_run(root):
        return
    try:
        path, data = run_csv(root, derive_state(root)["attempts"][-1])  # type: ignore[misc]  # a docs run has its CSV
    except OSError:
        raise CasesImportError("IMPORT_CSV_CHANGED", str(cases_path(root))) from None
    cases, _places, _values = hide_passwords(read_cases(data, hide=False))
    target = cases_view(root)
    view = json.dumps({"csv": path, "view": "cases", "note": f"a value that reads as a password is replaced by {HIDDEN}", "cases": cases}, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if not target.is_file() or target.read_bytes() != view:
        atomic_write_confined_bytes_at_root(project, root, target, view)


def docs_run(root: Path) -> bool:
    """An import with documents (``scan --cases`` with ``--docs``) — the model answers the requirements step."""
    if cases_path(root) is None:
        return False
    manifest = _manifest(root)
    return bool((manifest.get("scan_request") or {}).get("docs"))


def answer_links(answer: Mapping[str, Any]) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    documentation = answer["artifacts"]["analytics_documentation"]
    return list(documentation["requirements"]), list(documentation.get("case_links") or [])


def run_marker_requirements(root: Path, attempt: Mapping[str, Any], answer: Mapping[str, Any], headers: bool = True) -> list[dict[str, Any]] | None:
    """The requirements of the merged marker of an import with documents; None for any other run (the answer's own)."""
    if not docs_run(root):
        return None
    found = run_csv(root, attempt)
    requirements, links = answer_links(answer)
    return marker_requirements(*found, requirements, links, headers)


def check_requirements_answer(root: Path, attempt: Mapping[str, Any], value: Mapping[str, Any], scope: Any = None) -> None:
    """The links of a model answer of the requirements step of an import with documents, before the write; ``scope`` gives
    the ``tools.cases_scope.Scope`` of the run (called only for such a run) the verdicts are checked against."""
    from tools.cases_scope import ScopeSourceError

    if not docs_run(root):
        return
    path, data = run_csv(root, attempt)
    requirements = value["artifacts"]["analytics_documentation"]["requirements"]
    try:
        found = scope() if scope else None
    except ScopeSourceError as error:  # the file went out of the snapshots after the scan: the scan refuses it first
        raise CasesImportError("IMPORT_CASE_LINKS", str(error)) from None
    require_case_links(read_cases(data), requirements, value["artifacts"]["analytics_documentation"].get("case_links"), found)


_STEP, _DATA, _EXPECTED = STEP_COLUMNS.values()
_CASE_ONLY = ("Objective", "Precondition", "Priority")  # what only a case has: on a row without Name it is not carried
_PRIORITY = {"High": "HIGH", "Normal": "MEDIUM", "Low": "LOW"}
assert set(_PRIORITY) == set(_PRIORITIES.values())


def _split(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


_REQUEST_BLOCK = re.compile(r"\r?\n\r?\n" + re.escape(REQUEST_HEAD) + r"(?:\r?\ncurl [^\r\n]*)?(?:\r?\n(?:\{\{|\.)[^\r\n]*)?")  # as ``case_projections.request_block`` writes it: the head, one line of curl, the names of its variables


def parse_zephyr_csv(data: bytes, notes: list[str] | None = None, blocks: bool = False) -> list[dict[str, Any]]:
    """The cases of the CSV; *notes* gets the sentence about the values of rows without ``Name`` that no case takes.  *blocks*: a block «Запрос curl» stays in the data of its step."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ZephyrCsvError("ZEPHYR_CSV_ENCODING", "сохраните CSV в UTF-8 (Excel: Файл → Сохранить как → CSV UTF-8)") from None
    try:
        delimiter = detect_delimiter(text)
    except ValueError as error:
        raise ZephyrCsvError(str(error), "нужен экспорт тест-кейсов Zephyr Scale в CSV с разделителем «,» или «;»") from None
    try:
        records = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    except csv.Error as error:  # a field over the csv limit is a refusal, not a traceback
        raise ZephyrCsvError("ZEPHYR_CSV_NOT_CSV", f"CSV не читается: {error}") from None
    header = [cell.strip() for cell in records[0]]
    blank = {index for index, cell in enumerate(header) if not cell}
    if blank:
        blank -= {index for record in records[1:] for index, cell in enumerate(record) if cell.strip()}  # one pass over the cells, however many columns have no name
    if blank:  # a separator left at the end of a line by a spreadsheet: a column with no name and no value holds nothing to refuse
        records = [[cell for index, cell in enumerate(record) if index not in blank] for record in records]
        header = [cell.strip() for cell in records[0]]
    unknown = [cell or f"без названия (колонка {index})" for index, cell in enumerate(header, start=1) if cell not in _HEADERS]
    if unknown or "Name" not in header or _STEP not in header:
        missing = [name for name in ("Name", _STEP) if name not in header]
        if unknown:
            from tools.cases_import import hide_text  # a header can be a row of data: a name is printed with a password in it hidden

            raise ZephyrCsvError("ZEPHYR_CSV_COLUMNS", "незнакомые колонки: " + ", ".join(hide_text(cell) for cell in unknown))
        raise ZephyrCsvError("ZEPHYR_CSV_COLUMNS", "нет колонок: " + ", ".join(missing))
    cases: list[dict[str, Any]] = []
    errors: list[str] = []
    skipped: list[tuple[int, list[str]]] = []
    opened: dict[str, str] = {}  # the row that opened the case: a value a spreadsheet copied down is not another case
    for number, record in enumerate(records[1:], start=2):
        if not any(cell.strip() for cell in record):
            continue
        row = {column: unformula(record[index]) if index < len(record) else "" for index, column in enumerate(header)}
        if row["Name"].strip():
            opened = row
            priority = row.get("Priority", "")
            if priority and priority not in _PRIORITY:
                errors.append(f"строка {number}, колонка Priority: значение не из High/Normal/Low")
            cases.append({
                "row": number, "key": row.get("Key", ""), "title": row["Name"], "objective": row.get("Objective", ""),
                "preconditions": row.get("Precondition", ""), "priority": _PRIORITY.get(priority),
                "management": {
                    "status": row.get("Status") or None, "folder": row.get("Folder") or None, "owner": row.get("Owner") or None,
                    "estimated_time": row.get("Estimated Time") or None, "components": _split(row.get("Component", "")),
                    "labels": _split(row.get("Labels", "")), "issues": _split(row.get("Coverage (Issues)", "")),
                    "pages": _split(row.get("Coverage (Pages)", "")),
                    "custom_fields": {key: row[key] for key in _CUSTOM_KEYS if row.get(key)},
                },
                "steps": [],
            })
        elif row.get("Key", "").strip() and row["Key"] != opened.get("Key", ""):  # another key is another case, its name is missing
            errors.append(f"строка {number}: колонка Key заполнена, а Name пуст — впишите название кейса или очистите эту ячейку")
        elif lost := [column for column in _CASE_ONLY if row.get(column, "").strip() and row[column] != opened.get(column, "")]:
            skipped.append((number, lost))
        if any(row.get(column, "") for column in (_STEP, _DATA, _EXPECTED)):
            if not cases:
                errors.append(f"строка {number}: шаг до первого кейса (строки с Name)")
                continue
            data = row.get(_DATA, "") if blocks else _REQUEST_BLOCK.sub("", row.get(_DATA, ""))  # v6: the block «Запрос curl …» goes, the human text above and below it stays
            cases[-1]["steps"].append({"row": number, "action": row[_STEP], "test_data": data, "expected": row.get(_EXPECTED, "")})
    if any(not case["steps"] for case in cases):
        from tools.cases_import import hide_passwords, hide_text  # a title is printed as every other thing the package passes on: a password of the CSV hidden, a token by its signature too

        titles = {case["row"]: hide_text(case["title"]) for case in hide_passwords(cases)[0]}
        errors += [f"строка {case['row']}: у кейса «{titles[case['row']]}» нет шагов" for case in cases if not case["steps"]]
    if errors:
        raise ZephyrCsvError("ZEPHYR_CSV_ROWS", "; ".join(errors))
    if skipped and notes is not None:
        rows = ", ".join(str(number) for number, _ in skipped[:5]) + (f" и ещё {len(skipped) - 5}" if len(skipped) > 5 else "")
        columns = ", ".join(dict.fromkeys(column for _, lost in skipped for column in lost))
        notes.append(f"ВНИМАНИЕ: в строках без Name заполнено: {columns} (строки: {rows}) — эти значения не перенесены; если там другой кейс, впишите ему Name.")
    return cases
