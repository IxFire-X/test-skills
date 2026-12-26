"""The form of a Zephyr Scale step-row CSV: its columns, the custom fields, the head of the request block, the delimiter, the ``'`` before a formula, and
``ZephyrCsvError``, the refusal of a CSV by name.

Not here: the reader of the cases (``cases_import.parse_zephyr_csv``) and the writer (``case_projections``); both take the form from this module."""
from __future__ import annotations

import csv
import re
from typing import Any, Iterable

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
# The request block of an HTTP step in the v6 CSV and preview (texts approved by the user on 26.11, v09/postman-curl-plan.md §1):
# built by the code from the machine layer — `http`, or a project action of the strict form — never written by the model.
REQUEST_HEAD = "Запрос curl (Postman: Import → Raw text):"


class ZephyrCsvError(ValueError):
    def __init__(self, code: str, detail: str) -> None:
        self.code = code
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
