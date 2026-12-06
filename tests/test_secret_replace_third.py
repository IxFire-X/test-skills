"""What the second review of the replacement of a password in a cell of a CSV of cases found (``Security/security-review-test-skills-8dae5038.md``,
``handoff/v09/code-review-8dae5038.md``): the errors of the reader name a place and never a cell; a check that costs what the file holds, not what its
values multiply to; the refusal of a signature inside a hidden value names the cell; a view of cases that no longer stands for the CSV is not read."""
from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest

from tests.test_secret_replace import DATA, EXPECTED, STEP, V, _csv
from tools import cases_import
from tools.cases_import import CasesImportError, read_cases
from tools.zephyr_csv import ZephyrCsvError, parse_zephyr_csv, require_human_csv


def _human(data: bytes) -> None:
    require_human_csv(parse_zephyr_csv(data))


def _rows(header: list[str], *rows: list[str]) -> bytes:
    stream = io.StringIO(newline="")
    csv.writer(stream).writerows([header, *rows])
    return stream.getvalue().encode("utf-8")


def _said(call, data: bytes) -> str:
    with pytest.raises((ZephyrCsvError, CasesImportError)) as refused:
        call(data)
    return str(refused.value)


@pytest.mark.parametrize("call", [parse_zephyr_csv, read_cases])
def test_a_wrong_priority_is_named_by_its_row_and_column_and_never_printed(call) -> None:
    data = _rows(["Name", "Priority", STEP, DATA, EXPECTED], ["Вход", f"password: {V}", "Открыть", "—", "Готово"])
    said = _said(call, data)
    assert V not in said and "password" not in said and "строка 2" in said and "Priority" in said, said


@pytest.mark.parametrize("call", [_human, read_cases])
def test_a_line_of_the_v4_export_is_named_by_its_row_and_never_printed(call) -> None:
    line = f"HTTP: POST /login?password={V}; базовый URL: https://stand.local"
    data = _rows(["Name", STEP, DATA, EXPECTED], ["Вход", "Открыть", line, "Готово"])
    said = _said(call, data)
    assert V not in said and "/login" not in said and "строка 2" in said and "v4" in said, said


@pytest.mark.parametrize("call", [parse_zephyr_csv, read_cases])
def test_a_header_that_is_a_row_of_data_is_printed_with_the_password_in_it_hidden(call) -> None:
    data = _rows(["Вход", f"password: {V}", STEP, DATA, EXPECTED], ["Вход", "x", "Открыть", "—", "Готово"])
    said = _said(call, data)
    assert V not in said and "password: <пароль>" in said and "колонк" in said, said


def test_a_wrong_priority_is_not_printed_by_a_scan_either(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers_project import HEADER, csv_project
    from tests.helpers_run import csv_scan

    text = HEADER + "\r\n" + f"Вход,Проверить,,password: {V},Открыть,—,Готово\r\n"
    code, scan = csv_scan(csv_project(tmp_path, text), monkeypatch)
    assert code != 0 and V not in str(scan), scan
