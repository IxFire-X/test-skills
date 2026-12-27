"""The rule of the remainder (R&D № 258, № 281): whoever reads a free text returns what it took and what it did not, and the words «nothing found», «none», «0» are printed only
where nothing is left over.  A line with a mark is put into the input of each reader, written almost by the form: the mark is taken or the person is told something was not read —
never «nothing» in silence.  The honest inputs of each reader stand beside, read as before."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests import test_change_check as change
from tests.test_case_audit import CASES, DOCUMENT, NAMES, _page
from tests.test_pult_data import _facts
from tools import case_audit, defect_source, doc_check
from tools.marker_notes import parse_note

MARK = "МЕТКА258"


# ---- a check of cases: the page of the seven sections -------------------------------------------------------------------------------------------------------------------

def _audited(page: str) -> tuple[dict, dict]:
    found = case_audit.sort_out(page, CASES, [DOCUMENT])
    return found, case_audit.person(found, None)


def _first(said: str) -> str:
    """A page whose first section is *said* instead of «1. <name>\\n- нет», the others say «нет»."""
    return _page({}).replace(f"## 1. {NAMES[0]}\n- нет", said)


@pytest.mark.parametrize("written", [
    f"## 1. {NAMES[0]}\n- R3 {MARK} не покрыт",
    f"## 1. {NAMES[0]}\n1. R3 {MARK} не покрыт",
    f"## 1. {NAMES[0]}\nR3 {MARK} не покрыт",
    f"## 1. {NAMES[0]}\n### R3 {MARK} не покрыт",
    f"## 1. {NAMES[0]}\n| R3 | {MARK} не покрыт |",
    f"## 1. {NAMES[0]}: R3 {MARK} не покрыт\n- нет",
    f"## 1. {NAMES[0]} — R3 {MARK} не покрыт",
    f"## 1. R3 {MARK} не покрыт",
    f"## 1. {NAMES[0]}\n**R3** {MARK} не покрыт",
    f"## 1. {NAMES[0]}\n- нет\nR3 {MARK} не покрыт",
], ids=["an item", "a numbered item", "a paragraph", "a subheading", "a table", "after a colon in the heading", "after a dash in the heading", "instead of the name", "bold", "after «нет»"])
def test_a_remark_of_a_check_of_cases_is_an_item_or_said_to_be_unread(written: str) -> None:
    found, said = _audited(_first(written))
    taken = any(MARK in item["text"] for item in found["items"])
    assert taken or "Замечаний не нашлось" not in said["summary"] and found["other"] + len(found["missing"]), (found, said)


@pytest.mark.parametrize("heading", [
    f"## 1. {NAMES[0]}", f"## {NAMES[0]}", f"## 1. {NAMES[0]}:", f"## 1. {NAMES[0]} (0)", f"## 1. {NAMES[0]}: нет", f"## 1. {NAMES[0]} — замечаний нет",
    "## 1. Требования",
], ids=["as asked", "no number", "a colon", "a count", "«нет» in the heading", "no remarks in the heading", "a shorter name"])
def test_an_ordinary_heading_of_a_section_is_no_unread_line(heading: str) -> None:
    found, said = _audited(_first(f"{heading}\n- нет"))
    assert found["other"] == 0 and found["missing"] == [] and said["summary"].startswith("Замечаний не нашлось"), (found, said)


def test_a_page_of_headings_alone_is_not_called_no_remarks() -> None:
    found, said = _audited("\n".join(f"## {number}. {name}" for number, name in enumerate(NAMES, 1)))
    assert "не нашлось" not in said["summary"] and "Замечаний 0" not in said["summary"] and "не проверен" in said["summary"] and said["counted"], (found, said)


# ---- a check of a document: the warnings of the marking ---------------------------------------------------------------------------------------------------------------------

LINES = "# Требования\n\nR1 На странице 5 владельцев.\nR2 На странице 10 владельцев.\n"
ROWS = [{"source_requirement_id": f"SREQ-000{number}", "display_order": number, "text": text, "provenance": [f"docs/a.md:{number + 2}"], "digest": "sha256:" + "0" * 64}
        for number, text in enumerate(LINES.splitlines()[2:], 1)]


def _viewed(warnings: list[str], own: frozenset[str] = frozenset()) -> dict:
    marker = {"schema_version": "5.0.0", "stage": "context-marker", "warnings": warnings,
              "artifacts": {"analytics_documentation": {"requirements": ROWS}, "source_code_and_diff": {"sources": ["x"]}}}
    return doc_check.view(marker, {"docs/a.md": LINES.encode("utf-8")}, {}, "", own=own)


@pytest.mark.parametrize("warning", [
    f"SREQ-0001 вопрос (docs/a.md:3) — противоречит SREQ-0002: {MARK} — какое число верно?",
    f"SREQ-0001 вопрос (docs/a.md:3) — противоречит SREQ-0002: {MARK} — какое число верно?.",
    f"SREQ-0001 противоречит SREQ-0002: {MARK}",
    f"SREQ-0001 вопрос (docs/a.md:3) - противоречит SREQ-0002: {MARK} - какое число верно?",
    f"SREQ-0001 (docs/a.md:3) — противоречит SREQ-0002: {MARK} — какое число верно?",
    f"В документе противоречие двух чисел: {MARK}",
], ids=["by the form", "a point after «?»", "a statement", "hyphens", "without «вопрос»", "without a number"])
def test_a_note_of_the_marking_is_a_question_or_said_to_be_left(warning: str) -> None:
    shown = _viewed([warning])
    taken = any(MARK in row["text"] for group in shown["groups"] if group["title"] != doc_check.REMARKS for row in group.get("items", []))
    [kept] = [group for group in shown["groups"] if any(MARK in str(row["text"]) for row in group.get("items", []))]
    assert taken or shown["summary"].startswith("Готовых вопросов нет, но 1 пометку") and not kept["fold"] and not shown["counted"], shown


def test_a_document_with_nothing_said_of_it_still_has_no_question() -> None:
    shown = _viewed([])
    assert shown["summary"] == doc_check.NOTHING and not shown["counted"] and shown["groups"] == []


def test_the_lines_the_code_wrote_about_the_scope_are_no_unread_notes() -> None:
    line = "openspec/changes/add-search/proposal.md — OpenSpec контекст (proposal/design/tasks), не требования: строк требований из него нет"
    assert _viewed([line], own=frozenset({line}))["summary"] == doc_check.NOTHING


# ---- a run of a defect: what happens now ------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("warning", [
    f"сейчас — {MARK} (defect.md:3)", f"Сейчас: {MARK} (defect.md:3)", f"сейчас - {MARK} (defect.md:3)", f"сейчас – {MARK} (defect.md:3)", f"сейчас {MARK} (defect.md:3)",
    f"**Сейчас:** {MARK} (defect.md:3)", f"SREQ-0001: сейчас — {MARK} (defect.md:3)", f"Фактически: {MARK} (defect.md:3)",
], ids=["as asked", "a colon", "a hyphen", "a short dash", "no sign", "bold", "after the number", "«фактически»"])
def test_what_happens_now_is_read_however_it_is_signed(warning: str) -> None:
    assert defect_source._now_of({"warnings": [warning]}) == MARK


@pytest.mark.parametrize("warning", [
    "SREQ-0001 (defect.md:3) — требованием не подтверждено",
    "SREQ-0001 вопрос (defect.md:3) — в описании не сказано, как должно быть — что должно происходить?",
    "Сейчасный порядок не описан — defect.md:3",
    "что сейчас происходит, не сказано — defect.md:3",
], ids=["not confirmed", "a question", "another word", "«сейчас» inside"])
def test_another_warning_is_not_taken_for_what_happens_now(warning: str) -> None:
    assert defect_source._now_of({"warnings": [warning]}) is None


# ---- a check of a change of OpenSpec: the points of the delta -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("heading", ["### Requirement: Email", "### requirement: Email", "### Требование: Email", "### Requirement Email"],
                         ids=["by the form", "small letters", "in Russian", "no colon"])
def test_a_point_of_a_change_is_asked_of_the_model_or_said_to_be_unread(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], heading: str) -> None:
    delta = change.ADDED + f"{heading}\nThe system SHALL {MARK}.\n#### Scenario: Ok\n- WHEN saved\n- THEN stored\n"
    root = change._started(change._change_project(tmp_path, delta), monkeypatch)
    asked = change._read(root, capsys)[1]
    items = asked.count("### Пункт ")
    said, page = change._finished(root, capsys, {"items": [change._item(number) for number in range(1, items + 1)]})
    if MARK in asked:
        assert items == 2 and "не всё прочитано" not in said and "противоречий действующим требованиям 0, не сказано 0" in said, (asked, said)
    else:
        assert "не всё прочитано" in said and "spec.md:7" in said and "не всё прочитано" in page["summary"], (said, page["summary"])
        assert any(heading.lstrip("# ") in row["text"] for group in page["groups"] for row in group.get("items", [])), page["groups"]


# ---- the differences of the code and the document ------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("warning", [
    f"SREQ-3: {MARK} — по документу: 400; по коду: 201", f"SREQ-3: {MARK} — по документу: 400, по коду: 201", f"SREQ-3: {MARK} - по документу: 400; по коду: 201",
    f"SREQ-3 (docs/a.md:5): {MARK} — по документу: 400; по коду: 201", f"SREQ-3: {MARK} — По документу: 400; По коду: 201",
    pytest.param(f"SREQ-3: {MARK} — в документе 400, а код отвечает 201", marks=pytest.mark.xfail(reason="№ 265: a difference in words of its own is a remark like any other: no label to know it by", strict=True)),
], ids=["by the form", "a comma", "a hyphen", "a place before the colon", "capitals", "own words"])
def test_a_difference_with_the_code_is_read_or_said_to_be_unread(warning: str) -> None:
    line = _facts(notes=[parse_note(warning, {"SREQ-3"})])["summary"]["code"]["line"]
    assert "не найдено" not in line and ("расходится" in line or "не разобрал" in line), line
