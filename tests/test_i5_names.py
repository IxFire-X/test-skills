"""I5 (F10): one name of a requirement in the report of a repeat, the page and the questions — the number of the page — and a requirement left out stands on its own line of the document."""
from __future__ import annotations

from tests.test_c16_step3 import _facts as carried
from tests.test_pult_data import DOC, _data
from tests.test_pult_rules import _cut
from tools import run_report

PAGE = {"page": {"facts": {"said": {"SREQ-": {"SREQ-0013": "№ 7", "SREQ-0002": "№ 2"}}}}}


def test_a_requirement_the_plan_left_out_stands_on_the_line_of_the_document_it_was_taken_from() -> None:
    left = _cut(provenance=[f"{DOC}:6 — абзац"], text="Слова разметки.")  # between U02 (line 5) and T01 (line 8) in the document, last by the order of the marking
    assert [row["code"] for row in _data(left_out=[left])["requirements"]] == ["U01", "U02", "3", "T01", "T02"]


def test_a_repeat_names_the_requirements_that_changed_by_the_number_of_the_page() -> None:
    lines = "\n".join(run_report._repeat_lines({"carried_cases": carried(changed=["T01"], changed_ids=["SREQ-0013"]), **PAGE}))
    assert "Изменены требования: № 7." in lines


def test_a_repeat_names_the_requirements_with_fewer_cases_by_the_number_of_the_page() -> None:
    row = {"requirement": "A02", "id": "SREQ-0002", "was": 11, "now": 10}
    lines = "\n".join(run_report._repeat_lines({"carried_cases": carried(fewer=[row], fewer_count=1), **PAGE}))
    assert "- Кейсов стало меньше у требований: № 2 (было 11, стало 10)" in lines


def test_a_repeat_names_what_the_generator_was_not_able_to_write_by_the_number_of_the_page() -> None:
    unmet = [{"requirement": "A02", "id": "SREQ-0002", "kind": "негативный"}, {"creq": "пункт требования T01", "id": "SREQ-0013"}]
    lines = "\n".join(run_report._repeat_lines({"carried_cases": carried(unmet=unmet, unmet_count=2), **PAGE}))
    assert "№ 2 (нет кейса вида негативный), пункт требования № 7 (нет ни одного кейса)" in lines


def test_a_repeat_without_a_page_keeps_the_names_of_the_document() -> None:
    lines = "\n".join(run_report._repeat_lines({"carried_cases": carried(changed=["T01"], changed_ids=["SREQ-0013"])}))
    assert "Изменены требования: T01." in lines
