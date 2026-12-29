"""I5: one unit of count for the person — the requirement of the document, its number on the page; a requirement with a part of it left out is said so once, and a list of requirements is said once."""
from __future__ import annotations

from pathlib import Path

from tests.test_pult_data import _data, _facts
from tests.test_pult_round3 import _left
from tests.test_pult_rules import WITH_CUT, _cut
from tests.test_pult_data import DOC
from tools import fixes, run_report

TEMPLATE = (Path(__file__).resolve().parents[1] / "tools" / "pult_page.html").read_text(encoding="utf-8")
NAMES = {"SREQ-0002": "№ 1", "SREQ-0005": "№ 5", "SREQ-0009": "№ 9", "SREQ-0012": "№ 11", "SREQ-0020": "№ 15", "SREQ-0003": "№ 3"}
MARKS = {"SREQ-0002": "требует уточнения", "SREQ-0005": "требует уточнения", "SREQ-0009": "требует уточнения", "SREQ-0012": "требует уточнения", "SREQ-0020": "TBD"}


def _report(**more) -> dict:
    """A report of 20 records of the marker, 15 requirements of the document: four without a case and a part of № 1."""
    scope = {"requirements": 15, "without": ["№ 5", "№ 9", "№ 11", "№ 15"], "part": ["№ 1"]}
    unconfirmed = {"without_case": list(MARKS), "cut_marks": MARKS, "cut_origin": {sid: "marker" for sid in MARKS if sid != "SREQ-0020"}}
    return {"counts": {"requirements": 20}, "unconfirmed": unconfirmed, "page": {"facts": {"summary": {"scope": scope}, "said": {"SREQ-": NAMES}}}, **more}


def test_a_part_of_a_line_left_out_is_said_partly_without_a_case_in_the_words_of_the_page() -> None:
    assert _data(left_out=[_left("SREQ-9", 4), _left("SREQ-10", 5)])["says"]["why"] == "частично без кейса — U01, U02"


def test_a_requirement_with_no_case_and_a_part_with_none_are_both_said_in_one_word_each() -> None:
    assert _data(sources={DOC: WITH_CUT}, left_out=[_cut(), _left("SREQ-10", 4)])["says"]["why"] == "без кейса осталось требование T03; частично без кейса — U01"


def test_the_summary_counts_the_requirements_of_the_document_and_names_those_without_a_case_and_in_part() -> None:
    scope = _facts(sources={DOC: WITH_CUT}, left_out=[_cut(), _left("SREQ-10", 4)])["summary"]["scope"]
    assert (scope["requirements"], scope["without"], scope["part"]) == (len(_data(sources={DOC: WITH_CUT}, left_out=[_cut(), _left("SREQ-10", 4)])["requirements"]), ["T03"], ["U01"])


def test_the_trust_line_of_the_report_has_no_list_of_requirements_where_the_scope_line_has_it() -> None:
    trust = _facts(sources={DOC: WITH_CUT}, left_out=[_cut(), _left("SREQ-10", 4)])["summary"]["trust"]
    assert (trust["line"].endswith("частично без кейса — U01."), trust["short"]) == (True, "Кейсы можно загружать в Zephyr после просмотра.")


def test_the_scope_line_counts_requirements_of_the_document_and_names_the_words_once_for_a_group() -> None:
    assert run_report._scope_headline(_report()) == [
        "Кейсы есть у 11 из 15 требований документа. Без кейса: № 5, № 9, № 11 и часть № 1 — разметка пометила неясным («требует уточнения»; в строках документа этих слов нет); "
        "№ 15 — в тексте «TBD».", ""]


def test_the_scope_line_says_a_requirement_the_human_left_out_with_the_words_of_the_human() -> None:
    report = _report(scope={"out_of_scope": [{"source_requirement_id": "SREQ-0003", "reason": "не наше"}]})
    report["page"]["facts"]["summary"]["scope"]["without"].append("№ 3")
    assert "№ 3 — исключено по решению человека: не наше." in run_report._scope_headline(report)[0]


def test_the_requirements_whose_cases_the_review_took_are_named_apart_from_the_ones_asked_about() -> None:
    scope = {"requirements": 24, "without": ["E03", "E04", "E05"], "part": []}
    report = {"acceptance": {"awaiting": [{"source": "SREQ-2"}], "coverage_gaps": [{"requirement": "CREQ-4"}, {"requirement": "CREQ-5"}]},
              "page": {"facts": {"summary": {"scope": scope}, "said": {"SREQ-": {"SREQ-2": "E03"}, "CREQ-": {"CREQ-4": "E04", "CREQ-5": "E05"}}}}}
    assert run_report._scope_headline(report) == ["Кейсы есть у 21 из 24 требований документа. Без кейса: E03 — ждёт ответа аналитика; E04, E05 — кейсы не прошли ревью.", ""]


def test_a_report_without_a_page_counts_the_records_of_the_marker_and_says_so() -> None:
    report = {"counts": {"requirements": 20}, "unconfirmed": {"without_case": ["SREQ-0020"], "cut_marks": {"SREQ-0020": "TBD"}}}
    assert run_report._scope_headline(report) == ["Охват 19 из 20 записей разметки: SREQ-0020 вынесено — в тексте «TBD».", ""]


def test_the_line_of_the_unclear_requirements_counts_the_requirements_of_the_document_and_says_whose_the_marks_are() -> None:
    assert run_report._unclear_line(_report()) == ("- без кейса: 4 требования (№ 5, № 9, № 11, № 15); частично без кейса: № 1 — ожидаемый результат не задан; "
                                                  "метку поставила разметка у № 1, № 5, № 9, № 11; метка есть в строке документа у № 15; вопросы аналитику — questions-for-analyst.md")


def test_the_first_lines_of_the_report_take_the_trust_line_without_the_list_the_scope_line_has() -> None:
    trust = {"line": "Кейсы можно загружать в Zephyr после просмотра: без кейса остались требования № 5.", "short": "Кейсы можно загружать в Zephyr после просмотра."}
    assert run_report._first_lines({"page": {"facts": {"summary": {"trust": trust}}}})[0] == trust["short"]


def test_the_numbers_say_what_they_count() -> None:
    lines = {key: run_report._count_line(key, value) for key, value in (("requirements", 20), ("source_requirements", 15), ("canonical_requirements", 19), ("coverage", "FULL"), ("cases", 26))}
    assert lines == {"requirements": "- requirements: 20 — записей разметки: одно требование документа может дать две",
                     "source_requirements": "- source_requirements: 15 — записей разметки, по которым написаны кейсы: без вынесенных",
                     "canonical_requirements": "- canonical_requirements: 19 — записей канона, по ним пишутся кейсы",
                     "coverage": "- coverage: FULL — ручных шагов нет; это не охват требований кейсами", "cases": "- cases: 26"}


def test_a_mixed_and_a_manual_set_say_their_own_words_of_the_coverage() -> None:
    assert [run_report._count_line("coverage", value) for value in ("MIXED", "MANUAL_ONLY")] == [
        "- coverage: MIXED — часть шагов ручная; это не охват требований кейсами", "- coverage: MANUAL_ONLY — все шаги ручные; это не охват требований кейсами"]


def test_the_page_says_partly_without_a_case_in_its_three_places_and_not_the_old_words() -> None:
    assert TEMPLATE.count('"Частично без кейса: "') == 2 and "частично без кейса: " in TEMPLATE and "По части этой строки кейса нет" not in TEMPLATE


def test_the_page_names_the_requirement_partly_without_a_case_beside_the_count_of_those_without_one() -> None:
    assert 't: "требований без кейса" + (PARTED.length ?' in TEMPLATE and "const PARTED = GROUPS.filter(g => g.cut_part && !g.cut);" in TEMPLATE  # the page is pinned by its source: the mutation `PARTED = []` was open


def test_the_page_says_under_the_table_why_the_sum_of_its_column_may_differ_from_the_cases_accepted() -> None:
    assert '"Кейсов принято " + D.accepted + ". Сумма в колонке может отличаться: один кейс бывает у нескольких требований, сквозной считается отдельно."' in TEMPLATE


def test_the_stop_names_a_mark_of_the_marker_beside_a_mark_of_the_document() -> None:
    assert "поставила модель" in fixes.scope_pending_human("tbd")
