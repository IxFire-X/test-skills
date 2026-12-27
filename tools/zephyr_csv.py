"""The form of a Zephyr Scale step-row CSV: its columns, the custom fields, the head of the request block, the delimiter, the ``'`` before a formula, and
``ZephyrCsvError``, the refusal of a CSV by name.

Not here: the reader of the cases (``cases_import.parse_zephyr_csv``) and the writer (``case_projections``); both take the form from this module."""
from __future__ import annotations

import csv
import io
import re
from typing import Any, Collection, Iterable, Mapping

from tools.names import plural

_STEP, _DATA, _EXPECTED = (
    "Test Script (Step-by-Step) - Step", "Test Script (Step-by-Step) - Test Data", "Test Script (Step-by-Step) - Expected Result")
STEP_COLUMNS = {"Step": _STEP, "Test Data": _DATA, "Expected Result": _EXPECTED}  # the names the cases give the cells of a step, and the columns they stand in
_CUSTOM_KEYS = ("АС", "Автоматизирован", "Вид тестирования", "Команда", "Приоритет теста", "Статус")
_HEADERS = (
    "Key", "Name", "Status", "Precondition", "Objective", "Folder", "Priority",
    "Component", "Labels", "Owner", "Estimated Time", "Coverage (Issues)",
    "Coverage (Pages)", "АС", "Автоматизирован", "Вид тестирования", "Команда",
    "Приоритет теста", "Статус", "Test Script (Step-by-Step) - Step",
    "Test Script (Step-by-Step) - Test Data",
    "Test Script (Step-by-Step) - Expected Result", "Test Script (Plain Text)",
    "Test Script (BDD)",
)
CUSTOM_KEYS = _CUSTOM_KEYS
HEADERS = _HEADERS
# The company's Zephyr accepts only High/Normal/Low: CRITICAL goes out as High.
_PRIORITIES = {"CRITICAL": "High", "HIGH": "High", "MEDIUM": "Normal", "LOW": "Low"}
PRIORITIES = _PRIORITIES
# The request block of an HTTP step in the v6 CSV and preview:
# built by the code from the machine layer — `http`, or a project action of the strict form — never written by the model.
REQUEST_HEAD = "Запрос curl (Postman: Import → Raw text):"
REQUEST_BLOCK = re.compile(r"\r?\n\r?\n" + re.escape(REQUEST_HEAD) + r"(?:\r?\ncurl [^\r\n]*)?(?:\r?\n(?:\{\{|\.)[^\r\n]*)?")  # as ``case_projections.request_block`` writes it: the head, one line of curl, the names of its variables


_BOM = b"\xef\xbb\xbf"


def rejected_apart(report: Mapping[str, Any]) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    """``(those the file to load holds as the person wrote them, those that stay in Zephyr)`` — the cases of the CSV of the person the review did not accept: one with a Key lies there already and is
    not put into the file, where the run leaves such cases out of it."""
    rows = (report.get("acceptance") or {}).get("restored") or []
    there = [row for row in rows if row.get("key")] if (report.get("zephyr_file") or {}).get("stayed") else []
    return [row for row in rows if row not in there], there


STAYED = "Без изменений — {count}, в файл не положены: в Zephyr они остаются как были."  # the cases of the person the package did not rewrite
MARK_BY_HAND = "Признак «Автоматизирован» поставьте в Zephyr руками: {keys} — автотесты приняты, а кейсы без изменений и в файл не положены."


def nothing_to_load(count: int) -> str:
    """What is said where every case stays in Zephyr as it was: no file is to be loaded."""
    if count == 1:
        return "Грузить нечего: единственный кейс без изменений."
    return f"Грузить нечего: все {count} {plural(count, 'кейс', 'кейса', 'кейсов')} без изменений."


def key_of(case: Any) -> str | None:
    """The Key of Zephyr of a case of the document."""
    return (((case.get("management") or {}).get("external_keys")) or {}).get("zephyr_scale") or None


def records(data: bytes, delimiter: str = ",") -> tuple[str, list[tuple[str, str]]]:
    """``(the header, [(the Name of a case, its records as they stand)])`` of a CSV of cases: a case is the record that has a name and those of its steps after it, not a sign of them changed."""
    text, found, held = bytes(data).removeprefix(_BOM).decode("utf-8"), [], ""
    for line in io.StringIO(text, newline=""):  # a line break inside a cell stands between quotes: a record ends where they are even
        held += line
        if held.count('"') % 2 == 0:
            found.append(held)
            held = ""
    found += [held] if held else []
    column = next(csv.reader([found[0]], delimiter=delimiter)).index("Name")
    cases: list[tuple[str, str]] = []
    for record in found[1:]:
        name = next(csv.reader(io.StringIO(record, newline=""), delimiter=delimiter))[column]
        if name or not cases:
            cases.append((name, record))
        else:
            cases[-1] = (cases[-1][0], cases[-1][1] + record)
    return found[0], cases


def without_keys(data: bytes, keys: Collection[str]) -> bytes:
    """The CSV of the package without the cases whose Key is one of *keys*, their steps with them; the rest as it stands."""
    if not keys:
        return data
    head, cases = records(data)
    column = next(csv.reader([head])).index("Key")
    kept = "".join(text for _name, text in cases if next(csv.reader(io.StringIO(text, newline="")))[column] not in keys)
    return (_BOM if data.startswith(_BOM) else b"") + (head + kept).encode("utf-8")


def holds_no_case(data: bytes) -> bool:
    """The CSV of the package holds no case: the file of a set where every case stays in Zephyr — it stays for the receipt of the set, and no one is told to load it."""
    try:
        return not records(data)[1]
    except (IndexError, UnicodeDecodeError, ValueError, csv.Error):
        return False


class InZephyr(frozenset):
    """What the files for Zephyr of a run of the CSV of a person take from that CSV: the set — the Keys of the cases they do not hold, which stay in Zephyr as they were —, and
    ``blocks``, {Key: {(action, data) of a step: its block «Запрос curl», "" where it had none}} of the cases of the CSV."""

    def __new__(cls, keys: Collection[str] = (), blocks: Mapping[str, Mapping[tuple[str, str], str]] | None = None) -> "InZephyr":
        found = super().__new__(cls, keys)
        found.blocks = dict(blocks or {})
        return found


def said(text: str) -> str:
    """A cell of a step as two files compare it."""
    return text.replace("\r\n", "\n").strip() or "—"


def with_their_blocks(data: bytes, blocks: Mapping[str, Mapping[tuple[str, str], str]]) -> bytes:
    """The CSV of the package with the block «Запрос curl» of the steps of the cases of *blocks*: a step said as the CSV said it keeps the block it had, or has none; a step written
    anew has the block of its new request, and none where no step of the case had one."""
    head, cases = records(data)
    header = next(csv.reader([head]))
    key_at, action_at, data_at = header.index("Key"), header.index(_STEP), header.index(_DATA)
    out = [head]
    for _name, text in cases:
        rows = list(csv.reader(io.StringIO(text, newline="")))
        theirs = blocks.get(rows[0][key_at])
        written = theirs is not None and [list(row) for row in rows]
        for row in written or ():
            bare = REQUEST_BLOCK.sub("", row[data_at])
            block = theirs.get((said(unformula(row[action_at])), said(unformula(bare))))
            if block is not None or not any(theirs.values()):
                row[data_at] = bare + (block or "")
        if written and written != rows:
            output = io.StringIO(newline="")
            csv.writer(output, delimiter=",", quotechar='"', lineterminator="\r\n").writerows(written)
            text = output.getvalue()
        out.append(text)
    return (b"\xef\xbb\xbf" if data.startswith(b"\xef\xbb\xbf") else b"") + "".join(out).encode("utf-8")


def for_zephyr(data: bytes, stays: Collection[str]) -> bytes:
    """The CSV of the package as the file for Zephyr: without the cases that stay there, the blocks of the cases it holds as the CSV of the person has them."""
    data = without_keys(data, stays)
    return with_their_blocks(data, stays.blocks) if getattr(stays, "blocks", None) else data


class ZephyrCsvError(ValueError):
    def __init__(self, code: str, detail: str, cause: str = "") -> None:
        self.code, self.cause = code, cause
        super().__init__(f"{code}: {detail}")


def detect_delimiter(text: str) -> str:
    """``,`` or ``;`` — the one under which the header has more Zephyr columns; a tie or no CSV is a ``ValueError``."""
    first = text.splitlines()[0] if text.strip() else ""
    try:
        splits = {delimiter: next(csv.reader([first], delimiter=delimiter), []) for delimiter in (",", ";")}
    except csv.Error:  # e.g. a first line over the field limit — not a CSV (a minified JSON in --docs)
        raise ValueError("ZEPHYR_CSV_NOT_CSV") from None
    if max(len(cells) for cells in splits.values()) < 2:
        raise ValueError("ZEPHYR_CSV_NOT_CSV")
    known = {delimiter: len({cell.strip() for cell in cells} & set(_HEADERS)) for delimiter, cells in splits.items()}
    if known[","] == known[";"]:
        raise ValueError("ZEPHYR_CSV_DELIMITER")
    return max(known, key=known.__getitem__)


def unformula(value: str) -> str:
    """Undo ``_formula_safe``: the ``'`` before a formula start or before whitespace-only text with a line break."""
    if not value.startswith("'"):
        return value
    rest = value[1:]
    stripped = rest.lstrip(" \t\r\n")
    if stripped and stripped[0] in "=+-@" or not stripped and any(character in "\t\r\n" for character in rest):
        return rest
    return value


# the first line the package's v4 profile puts into Test Data (``case_projections._operation_text``)
_V4_FIRST_LINE = re.compile(r"^(?:(Операция:) не определена$|(HTTP:) [A-Z]+ \S.*; базовый URL: |(Действие проекта:) \S+; адаптер: )")


def own_v4_marker(cells: Iterable[str]) -> str | None:
    """The marker of a CSV in the package's own v4 profile — the machine part as the first line of a Test Data
    cell («Операция:», «HTTP:», «Действие проекта:»); None for a v5 or a plain Zephyr export.  One check for the reference and import readers."""
    for cell in cells:
        match = _V4_FIRST_LINE.match(str(cell).split("\n", 1)[0])
        if match:
            return next(group for group in match.groups() if group)
    return None


def require_human_csv(cases: Iterable[dict[str, Any]]) -> None:
    """Refuse a CSV of the package's v4 profile — its Test Data is the machine part, not the human data."""
    rows = [step["row"] for case in cases for step in case["steps"] if own_v4_marker([step["test_data"]]) is not None]
    if rows:
        raise ZephyrCsvError(
            "IMPORT_CSV_V4",
            "это выгрузка пакета в профиле v4 — распознано по первой строке Test Data, она машинная ("
            + "; ".join(f"строка {row}" for row in rows[:3]) + ")",
        )
