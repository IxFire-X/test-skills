"""One rule for the three files of a set: every line a case has in the CSV is in the .md and in the .html.  The pages are what a person reads the cases in; a step that points at
«данные подготовки» of its page must find them there."""
from __future__ import annotations

import copy
import csv
import hashlib
import html
import io
import json
import re
from pathlib import Path
from typing import Any, Callable

import pytest

from tests import test_print_rule as rules
from tests.test_setup_canon import with_setup
from tests.test_setup_how import BOOK, _capability, _counting, _document as _prepared_by_action, _prepare, _two_books
from tests.test_setup_shown import LINE, _document as _prepared_with_values
from tools.case_projections import DEFAULT_PROFILE as PROFILE, PARTS_SHOWN, PRINTED_NOW, render_html_preview_validated, render_markdown_validated, render_zephyr_csv_validated, shown_groups
from tools.publish_test_case_bundle import build_bundle

ROOT = Path(__file__).resolve().parents[1]
CELLS = ("Objective", "Precondition", "Test Script (Step-by-Step) - Step", "Test Script (Step-by-Step) - Test Data", "Test Script (Step-by-Step) - Expected Result")


def _plain_md(text: str) -> str:
    return html.unescape(re.sub(r"\\([\\`*_\[\]<>#|>+\-.()!{}~&=:\"'])", r"\1", re.sub(r"<br\s*/?>", " ", text)))


def _plain_html(text: str) -> str:
    text = re.sub(r"<style>.*?</style>", " ", text, flags=re.S)
    text = re.sub(r"</?(?:p|li|ul|ol|br|tr|td|th|pre|h\d|div|section|table|tbody|thead)\b[^>]*>", " ", text)
    return html.unescape(re.sub(r"</?(?:code|strong|em|span|a)\b[^>]*>", "", text))


def _files(document: dict[str, Any], mode_b: bool = False) -> tuple[str, str, str]:
    """``(csv, md, html)`` of a set built today, by the functions the publication renders them with."""
    extras = {"setup_shown": PRINTED_NOW, **({"setup_by_autotest": True} if mode_b else {})}
    return (render_zephyr_csv_validated(document, PROFILE, None, setup_shown=PRINTED_NOW, mode_b=mode_b).payload.decode("utf-8-sig"),
            render_markdown_validated(document, PROFILE, extras).payload.decode("utf-8"), render_html_preview_validated(document, PROFILE, extras).payload.decode("utf-8"))


def _lost(document: dict[str, Any], mode_b: bool = False) -> list[tuple[str, str]]:
    """``(file, line)`` of every line of a case in the CSV that the file does not hold.  The variants of a group are one section there, their values in its table: their rows are not compared."""
    table, md, page = _files(document, mode_b)
    pages = {name: "".join(text.replace(" — готовит автотест", "").split()) for name, text in (("md", _plain_md(md)), ("html", _plain_html(page)))}  # the tail stands in the middle of a line
    grouped = {case["case_id"] for group in shown_groups(document, PRINTED_NOW) for case in group["cases"]}
    rows = list(csv.DictReader(io.StringIO(table, newline="")))
    lost, number = [], -1
    for row in rows:
        number += bool(row["Name"])
        if document["test_cases"][number]["case_id"] in grouped:
            continue
        for column in CELLS:
            for line in row[column].removeprefix("'").split("\n"):
                line = re.sub(r"^\d{1,3}[.)]\s+", "", line.strip())  # a list numbers its lines itself
                for name, page in pages.items():
                    said = line != "Тело запроса отсутствует." or name != "html"  # the page says it with a dash in the cell of the data
                    if line and line != "—" and said and "".join(line.split()) not in page:
                        lost.append((name, line))
    return lost


def _petclinic() -> dict[str, Any]:
    return json.loads((ROOT / "docs" / "examples" / "petclinic-owner-lifecycle" / "cases.json").read_text(encoding="utf-8"))


def _common_data() -> dict[str, Any]:
    """Three cases or more with one precondition: its data stand in the common block."""
    document = _prepared_with_values(("username", "alice-7"))
    for case in document["test_cases"]:
        case["preconditions"] = ["Стенд поднят.", *case["preconditions"]]
    for item in document["test_cases"][1]["setup"]:
        item["precondition_index"] = 1
    return document


SETS: list[tuple[str, Callable[[], dict[str, Any]], bool]] = [
    ("the example", with_setup, False),
    ("the petclinic example", _petclinic, False),
    ("a value of the setup", lambda: _prepared_with_values(("username", "alice-7"), ("city", "Tver")), False),
    ("how to prepare", lambda: _prepared_by_action([_prepare(1, "book", "appointment_id")], _capability("book", BOOK)), False),
    ("how to do a step", lambda: _counting("Подсчитать записи"), False),
    ("two records of one name", _two_books, False),
    ("common lines", rules._with_a_common_line, False),
    ("data of a common line", _common_data, False),
    ("a request without a setup of its own", rules._document, False),
    ("a case of a person's CSV", rules._with_an_imported_variant, False),
    ("values where an autotest prepares", lambda: _prepared_with_values(("username", "alice-7")), True),
    ("an action where an autotest prepares", lambda: _prepared_by_action([_prepare(1, "book", "appointment_id")], _capability("book", BOOK)), True),
]


@pytest.mark.parametrize(("make", "mode_b"), [(make, mode_b) for _name, make, mode_b in SETS], ids=[name for name, _make, _mode_b in SETS])
def test_every_line_of_a_case_in_the_csv_is_in_the_md_and_the_html(make: Callable[[], dict[str, Any]], mode_b: bool) -> None:
    assert _lost(make(), mode_b=mode_b) == []


def test_the_data_of_the_variants_of_a_group_are_on_the_page() -> None:
    _table, md, page = _files(_group_with_data())
    [line] = [line for line in md.splitlines() if "Данные подготовки по вариантам" in line]
    assert "".join(_plain_md(re.sub(r"^(?:- |\d+\. )", "", line)).split()) in "".join(_plain_html(page).split())


def _group_with_data() -> dict[str, Any]:
    document = rules.grouped(("Anna", "Boris", "Olga"), version="1.2.0")
    for case, login in zip(document["test_cases"], ("Anna", "Boris", "Olga")):  # the one value that varies: the variants stay one section
        [item] = _prepared_with_values(("username", login))["test_cases"][1]["setup"]
        own = case["case_id"].removeprefix("TC-")
        case["preconditions"] = [LINE]
        case["setup"] = [{**copy.deepcopy(item), "setup_id": f"SETUP-{own}-01", "operation": copy.deepcopy(case["steps"][0]["operation"]),
                          "inputs": [{**given, "input_id": f"INPUT-{own}-01"} for given in copy.deepcopy(item["inputs"])]}]
    return document


@pytest.mark.parametrize(("make", "shown", "mode_b", "expected"), [
    (rules._document, False, False, "e458c3249498"), (rules._document, 3, False, "895778857c05"), (rules._document, 3, True, "c3e4d5ddbc69"),
    (rules._document, 4, False, "e0b3eb16ed1f"), (rules._document, 4, True, "21e2d7ee01fb"),
    (rules._with_an_imported_variant, False, False, "ad03c9e27424"), (rules._with_an_imported_variant, 4, False, "6eea30e30a82"), (rules._with_an_imported_variant, 4, True, "93726173dea9"),
    (rules._with_a_common_line, False, False, "e06f187b6d29"), (rules._with_a_common_line, 3, False, "1f2f454cbbc9"), (rules._with_a_common_line, 4, False, "4c216ea4aaee"),
    (rules._with_a_common_line, 4, True, "c97893895560"),
])
def test_the_md_of_a_set_of_an_older_rule_keeps_its_bytes(make: Callable[[], dict[str, Any]], shown: Any, mode_b: bool, expected: str) -> None:
    """The .csv and the .html of these sets are held by ``test_print_rule``."""
    assert shown is False or shown < PARTS_SHOWN
    assert hashlib.sha256(build_bundle(make(), PROFILE, mode_b=mode_b, setup_shown=shown).markdown_bytes).hexdigest()[:12] == expected
