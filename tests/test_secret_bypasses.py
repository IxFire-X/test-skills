"""v0.9 fx4: a message that quotes the input and the CSV a run reads pass the one check of the text a person is shown; a value the scanner knows never reaches a refusal or the run."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest

from tests.helpers_project import csv_project
from tests.helpers_run import csv_scan
from tools import doc_sections, run_pipeline
from tools.cases_import import CasesImportError, read_cases, refuse_secrets

TOKEN = "gh" + "p_" + "A1b2C3d4E5f6G7h8J9k0L1m2"  # a token by its signature, built in pieces
VALUE = "Qw" + "erty" + "-9137x"  # a password a cell says by its word
STEP, DATA, EXPECTED = (f"Test Script (Step-by-Step) - {name}" for name in ("Step", "Test Data", "Expected Result"))
HEADER = ["Key", "Name", "Objective", "Precondition", "Priority", STEP, DATA, EXPECTED]


def _csv(*rows: list[str]) -> str:
    stream = io.StringIO(newline="")
    csv.writer(stream).writerows([HEADER, *rows])
    return stream.getvalue()


def _case(key: str = "", name: str = "Вход", pre: str = "", step: str = "Ввести логин") -> list[str]:
    return [key, name, "Проверить вход", pre, "High", step, "—" if step else "", "Вход выполнен" if step else ""]


def _held(root: Path, value: str) -> list[str]:
    return [path.name for path in sorted(root.rglob("*")) if path.is_file() and value.encode() in path.read_bytes()]


def test_no_steps_refusal_does_not_print_a_token_of_the_name() -> None:
    data = _csv(_case(name="Вход " + TOKEN, step=""), _case(key="K-2")).encode()
    with pytest.raises(CasesImportError) as refused:
        read_cases(data, hide=False)
    assert "нет шагов" in str(refused.value) and TOKEN not in str(refused.value)


def test_no_steps_refusal_prints_an_ordinary_name_as_before() -> None:
    data = _csv(_case(name="Вход в систему", step=""), _case(key="K-2")).encode()
    with pytest.raises(CasesImportError) as refused:
        read_cases(data, hide=False)
    assert str(refused.value).endswith("строка 2: у кейса «Вход в систему» нет шагов")

