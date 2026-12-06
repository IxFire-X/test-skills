"""The answer of R&D № 43 to the third round of the security review: the rule of «key — value» judges what the package passes on and nothing else.

A value the package hides in one cell must not make the verdict for another secret softer (``handoff/rnd/43-zamena-ne-vliyaet-na-suzhdenie.md``): the outcomes are
ordered «refused» < «hidden» < «seen» (the value is in the cases, the lines the package quotes, any file of the run), and the outcome for a secret S in a file that
also has a hidden value H is never above the outcome for S alone.  S stands in each cell the reader takes and in each place it does not (Plain Text, BDD, the block of
a request in Test Data, a cell of a row with no Name, a cell beyond the header): a secret beyond the reader is no secret of a cell — the file is refused as at c0a608df."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest

from tools import cases_import
from tools.cases_import import CasesImportError, hide_passwords, read_cases, refuse_secrets
from tools.test_case_projections import REQUEST_HEAD
from tools.zephyr_csv import parse_zephyr_csv

S = "Qwerty12345678"  # invented; eight signs and more: refused under a key outside the cells the reader takes
STEP, DATA, EXPECTED = (f"Test Script (Step-by-Step) - {name}" for name in ("Step", "Test Data", "Expected Result"))
PLAIN, BDD = "Test Script (Plain Text)", "Test Script (BDD)"
HEADER = ["Name", "Objective", "Precondition", STEP, DATA, EXPECTED, PLAIN, BDD]
INSIDE = ["Name", "Objective", "Precondition", "Step", "Test Data", "Expected"]
OUTSIDE = ["Plain Text", "BDD", "request block", "row without Name", "cell beyond the header"]
FORMS = ["password={v}", "api_key: {v}", "token - {v}", '"secret": "{v}"', "пароль => {v}", "pwd={v}"]
HIDDEN_VALUES = {  # H, each of a kind: a whole key, a part of a key, a separator, the head of S, a parameter, a quote
    "password": "password", "pass": "pass", "word": "word", "s": "s", "a": "a", "equal": "=", "colon": ":", "head": "Qwerty1", "parameter": "{x}", "quote": '"'}


def _file(place: str, secret: str, hidden: str | None = None) -> bytes:
    """Row 2 is a case with a step, row 3 a step with no Name; ``secret`` stands in ``place``, the value ``hidden`` (after the word «пароль») in a cell the reader takes."""
    case = {"Name": "Вход", "Objective": "", "Precondition": "", STEP: "Открыть", DATA: "—", EXPECTED: "Готово", PLAIN: "", BDD: ""}
    second = {"Name": "", "Objective": "", "Precondition": "", STEP: "Второй", DATA: "—", EXPECTED: "Готово", PLAIN: "", BDD: ""}
    columns = {"Name": "Name", "Objective": "Objective", "Precondition": "Precondition", "Step": STEP, "Test Data": DATA, "Expected": EXPECTED, "Plain Text": PLAIN, "BDD": BDD}
    if hidden is not None:
        case["Precondition" if place == "Objective" else "Objective"] = f"пароль: {hidden}"
    extra: list[str] = []
    if place == "request block":
        case[DATA] = f"—\n\n{REQUEST_HEAD}\ncurl -X POST https://stand.local/login\n{secret}"
    elif place == "row without Name":
        second["Objective"] = secret
    elif place == "cell beyond the header":
        extra = [secret]
    else:
        case[columns[place]] = secret
    stream = io.StringIO(newline="")
    csv.writer(stream).writerows([HEADER, [case[name] for name in HEADER], [second[name] for name in HEADER] + extra])
    return stream.getvalue().encode("utf-8")


def _level(tmp_path: Path, data: bytes, secret: str) -> int:
    """0 refused, 1 hidden (taken, the value is nowhere), 2 seen (taken, the value is in the cases or in the bytes the lines are quoted from)."""
    try:
        cases = read_cases(data, hide=False)
        hidden, _note = refuse_secrets(tmp_path, "cases.csv", data, cases)
    except CasesImportError:
        return 0
    seen = secret in cases_import.hidden_bytes(data).decode("utf-8-sig") or secret in json.dumps(hidden, ensure_ascii=False)
    return 2 if seen else 1


@pytest.mark.parametrize("place", [*INSIDE, *OUTSIDE])
def test_a_hidden_value_never_makes_the_outcome_for_a_secret_softer(tmp_path: Path, place: str) -> None:
    softer = []
    for form in FORMS:
        secret = form.format(v=S)
        alone = _level(tmp_path, _file(place, secret), S)
        if place in OUTSIDE:
            assert alone == 0, (place, form, alone)  # the baseline: a secret beyond the reader is refused (as at c0a608df)
        softer += [(form, name, alone, level) for name, hidden in HIDDEN_VALUES.items() if (level := _level(tmp_path, _file(place, secret, hidden), S)) > alone]
    assert softer == [], softer


@pytest.mark.parametrize("place", OUTSIDE)
@pytest.mark.parametrize("form", ["password={{{v}}}", 'api_key: "{{{v}}}"', "token - {{{v}}}"])
def test_a_parameter_beyond_the_reader_is_judged_as_it_stands(tmp_path: Path, place: str, form: str) -> None:
    """The softening of ``{name}`` is the reader's, for what it takes; beyond it the braces are no placeholder (the CSV had none at c0a608df)."""
    assert _level(tmp_path, _file(place, form.format(v=S)), S) == 0


@pytest.mark.parametrize("place", INSIDE)
def test_a_parameter_in_a_cell_the_reader_takes_is_still_a_placeholder(tmp_path: Path, place: str) -> None:
    assert _level(tmp_path, _file(place, "password: {user_password}"), S) >= 1


def test_a_parameter_in_the_block_of_a_request_is_judged_as_it_stands_though_the_same_one_in_test_data_is_a_placeholder(tmp_path: Path) -> None:
    assert _level(tmp_path, _file("Test Data", "password: {pwd}"), S) == 1
    assert _level(tmp_path, _file("request block", "password: {Qwerty7777}"), "Qwerty7777") == 0


@pytest.mark.parametrize("place", OUTSIDE)
def test_a_hidden_value_that_is_the_head_of_a_secret_beyond_the_reader_does_not_leave_a_tail_to_be_judged(tmp_path: Path, place: str) -> None:
    """Refused by construction: the secret stands whole in the text the rule reads (at 8dae5038 the tail ``<пароль>2345678`` was found by a rule of a loose form, by chance)."""
    assert _level(tmp_path, _file(place, f"password={S}", "Qwerty1"), S) == 0


# ---- what goes on is the text the rule read: the cases read from it are the hidden cases ----

def _delimited(rows: list[list[str]], delimiter: str = ",", bom: bool = False, lineterminator: str = "\r\n") -> bytes:
    stream = io.StringIO(newline="")
    csv.writer(stream, delimiter=delimiter, lineterminator=lineterminator).writerows(rows)
    return (("﻿" if bom else "") + stream.getvalue()).encode("utf-8")


_NAME = "Name"
_ROWS = [
    [_NAME, "Objective", "Labels", "Component", STEP, DATA, EXPECTED],
    ["Вход", "пароль: " + S, "a, password: Zx9!Qw8vB, b", "api", "Открыть", "логин anna password: " + S, "Готово"],
    ["", "", "", "", "Второй", f"—\n\n{REQUEST_HEAD}\ncurl -d password={S}", "Готово"],
    ["Выход", "", "x", "", "Выйти", "token: Ab1!Cd2@Ef3", f"Строка 1\r\nсказал \"{S}\"\r\nСтрока 3"],
    ["Ещё", "", "", "", "Шаг", "'=1+1 secret: " + S, "Ок"],
]


@pytest.mark.parametrize("name,kwargs", [
    ("comma", {}), ("semicolon", {"delimiter": ";"}), ("BOM", {"bom": True}), ("LF", {"lineterminator": "\n"}), ("semicolon BOM LF", {"delimiter": ";", "bom": True, "lineterminator": "\n"})])
def test_the_bytes_the_lines_are_quoted_from_read_as_the_hidden_cases(name: str, kwargs: dict) -> None:
    data = _delimited(_ROWS, **kwargs)
    cases = read_cases(data, hide=False)
    taken = cases_import.hidden_bytes(data)
    assert S.encode() not in taken and parse_zephyr_csv(taken) == hide_passwords(cases)[0]


def test_a_short_record_and_a_long_one_keep_their_cells() -> None:
    rows = [[_NAME, STEP, EXPECTED, DATA], ["Вход пароль: " + S, "Открыть", "Готово"], ["Выход", "Выйти", "Ок", "x", "лишнее"]]
    data = _delimited(rows)
    cases = read_cases(data, hide=False)
    assert parse_zephyr_csv(cases_import.hidden_bytes(data)) == hide_passwords(cases)[0]
