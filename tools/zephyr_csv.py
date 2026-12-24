"""One reader of a Zephyr Scale step-row CSV — the inverse of ``render_zephyr_csv`` for the human fields.

``parse_zephyr_csv(bytes)`` returns the cases of the CSV with their human text byte for byte: a row with ``Name`` opens
a case, the rows below without ``Name`` are its further steps.  The v5 profile (and a plain Zephyr export) has only
human text in the step cells; a v4 CSV of the package carries its machine model there and is read as it is.  The only
changes to a value are the ``'`` the projection put before a formula start and the request block v6 adds to Test Data
(the code builds it again on export; a tester who edited its head line made it their own text).  An unknown column, a step before the first
case or a case without steps is refused by name — never guessed.
"""

from __future__ import annotations

import csv
import io
import re
from typing import Any, Iterable

from tools.case_projections import CUSTOM_KEYS as _CUSTOM_KEYS, HEADERS as _HEADERS, PRIORITIES as _PRIORITIES, REQUEST_HEAD

_STEP, _DATA, _EXPECTED = (
    "Test Script (Step-by-Step) - Step", "Test Script (Step-by-Step) - Test Data", "Test Script (Step-by-Step) - Expected Result")
STEP_COLUMNS = {"Step": _STEP, "Test Data": _DATA, "Expected Result": _EXPECTED}  # the names the cases give the cells of a step, and the columns they stand in
_PRIORITY = {"High": "HIGH", "Normal": "MEDIUM", "Low": "LOW"}
assert set(_PRIORITY) == set(_PRIORITIES.values())
_CASE_ONLY = ("Objective", "Precondition", "Priority")  # what only a case has: on a row without Name it is not carried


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


def _split(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def parse_zephyr_csv(data: bytes, notes: list[str] | None = None) -> list[dict[str, Any]]:
    """The cases of the CSV; *notes* gets the sentence about the values of rows without ``Name`` that no case takes."""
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
            data = re.split(r"\r?\n\r?\n" + re.escape(REQUEST_HEAD) + r"\r?\n", row.get(_DATA, ""), maxsplit=1)[0]  # v6, also with the CRLF of Excel: the block «Запрос curl …» goes, the human text stays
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
