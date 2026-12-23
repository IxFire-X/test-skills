"""C22, round 3 of the review of the page of the acceptance: what the plan left out stands on a line the plan holds in part too; the page says one number of the requirements the code
does differently (the title, the tab and the red strings are one); the tick stands only where a test passed; and the small things of the second review.  The fixtures have the shapes of
the recorded runs squeezed to what the rule needs: a line of the document shared by a requirement of the plan and one the marker left out, tests that fell with ``ref: "FAIL"``."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.test_pult_data import DOC, FOUR, SECRET, _data, _document, _facts, _pair, _phrase, _ran, _report, _requirement
from tests.test_pult_rules import FILE, FOUR_TESTS, TIED, WITH_CUT, _cut, _fail, _proof
from tools.pult_page import page

HIDDEN = "не показано"
TEMPLATE = (Path(__file__).resolve().parents[1] / "tools" / "pult_page.html").read_text(encoding="utf-8")


def _left(sid: str, line: int, **more) -> dict:
    """A requirement the marker has and the plan has not, on a line of the document that a requirement of the plan stands on too."""
    return _cut(source_requirement_id=sid, provenance=[f"{DOC}:{line} — абзац"], **more)


# rule 1: the words of what is left out stand on the shared line
def test_a_line_the_plan_holds_in_part_says_what_of_it_has_no_case() -> None:
    assert _requirement(_data(left_out=[_left("SREQ-9", 4)]), "U01")["cut_part"] == "в тексте «TBD»"


def test_a_line_the_plan_holds_in_part_is_no_line_without_a_case() -> None:
    assert "cut" not in _requirement(_data(left_out=[_left("SREQ-9", 4)]), "U01")


def test_a_line_the_marker_left_out_whole_has_no_part() -> None:
    row = _requirement(_data(sources={DOC: WITH_CUT}, left_out=[_cut()]), "T03")
    assert (row["cut"], "cut_part" in row) == ("в тексте «TBD»", False)


def test_the_requirement_left_out_before_the_one_the_plan_holds_is_a_part_too() -> None:
    row = _requirement(_data(left_out=[_left("SREQ-9", 4, display_order=0)]), "U01")
    assert (row.get("cut_part"), "cut" in row) == ("в тексте «TBD»", False)


def test_the_words_of_the_parts_of_a_line_are_all_said_once() -> None:
    left = [_left("SREQ-9", 4), _left("SREQ-10", 4), _left("SREQ-11", 4, why="в тексте помечено неясным")]
    assert _requirement(_data(left_out=left), "U01")["cut_part"] == "в тексте «TBD»; в тексте помечено неясным"


def test_the_words_of_a_part_are_under_the_rule_of_the_secrets() -> None:
    assert _requirement(_data(left_out=[_left("SREQ-9", 4, why=SECRET)]), "U01")["cut_part"] == HIDDEN


def test_a_page_with_nothing_left_out_has_no_part_anywhere() -> None:
    assert not any("cut_part" in row for row in _data()["requirements"])


def test_cases_with_a_part_left_out_are_not_to_be_trusted_as_they_were() -> None:
    says = _data(left_out=[_left("SREQ-9", 4)])["says"]
    assert (says["ok"], says["head"], says["why"]) == (False, "Кейсы можно загружать в Zephyr после просмотра", "частично без кейса — U01")


def test_the_line_of_the_cases_does_not_say_that_every_requirement_has_a_case_where_a_part_has_none() -> None:
    assert "у каждого требования есть кейс" not in _data(left_out=[_left("SREQ-9", 4)])["says"]["line"]


def test_the_parts_of_two_requirements_are_said_in_the_plural() -> None:
    assert _data(left_out=[_left("SREQ-9", 4), _left("SREQ-10", 5)])["says"]["why"] == "частично без кейса — U01, U02"


def test_a_requirement_with_no_case_and_a_part_with_none_are_both_said() -> None:
    why = _data(sources={DOC: WITH_CUT}, left_out=[_cut(), _left("SREQ-10", 4)])["says"]["why"]
    assert why == "без кейса осталось требование T03; частично без кейса — U01"


def test_a_requirement_with_no_case_and_a_part_left_out_is_said_once() -> None:
    document = _document(FOUR)
    document["test_cases"] = document["test_cases"][1:]
    assert _data(document=document, left_out=[_left("SREQ-9", 4)])["says"]["why"] == "без кейса осталось требование U01"


def test_the_parts_are_a_reason_of_the_summary_with_their_codes() -> None:
    facts = _facts(left_out=[_left("SREQ-9", 4)])
    assert ([row for row in facts["summary"]["trust"]["reasons"] if row["code"] == "PART_CUT"], facts["summary"]["numbers"]["cut_part"]) == ([{"code": "PART_CUT", "codes": ["U01"]}], 1)


# rule 2: the title, the tab and the red strings are one number
def _red(**given) -> dict:
    """Two requirements the code does differently (U01, U02), a test that fell on U02 and on T01; T02 passed."""
    notes = [_pair("SREQ-1"), _pair("SREQ-2", topic="Вход")]
    return _facts(report=_ran([_fail("test_tc_2"), _fail("test_tc_3", **given)]), tied=TIED, notes=notes, **_proof(["S1", "S4"], ["S2", "S3"], FOUR_TESTS))


def test_the_requirements_the_code_does_differently_are_those_it_was_read_in_and_those_a_test_fell_on() -> None:
    facts = _red()
    assert (facts["data"]["red"], facts["summary"]["code"]["red"]) == (["U01", "U02", "T01"], ["U01", "U02", "T01"])


def test_the_requirements_a_test_fell_on_are_a_number_of_their_own() -> None:
    assert _red()["summary"]["code"]["fell"] == ["U02", "T01"]


def test_a_test_that_fell_on_its_setup_says_nothing_of_the_code() -> None:
    facts = _red(failure_class="setup")
    assert (facts["data"]["red"], facts["summary"]["code"]["fell"]) == (["U01", "U02"], ["U02"])


def test_a_fall_of_a_setup_on_a_requirement_the_code_does_differently_leaves_it_red() -> None:
    facts = _facts(report=_ran([_fail("test_tc_1", failure_class="setup")]), tied=TIED, notes=[_pair("SREQ-1")], **_proof(["S2", "S3", "S4"], ["S1"], FOUR_TESTS))
    assert facts["data"]["red"] == ["U01"]


def test_a_fall_that_may_be_of_any_case_of_its_file_makes_none_red() -> None:
    assert _data(report=_ran([_fail("test_x")]), **_proof(["S1", "S2", "S3", "S4"], [], FOUR_TESTS))["red"] == []


def _through() -> dict:
    """Seven requirements with a case each and a through case of all of them; a requirement of its own only the through case stands on (the eighth)."""
    document = _document([(f"TC-{n}", [f"SREQ-{n}"], ["positive"], "MEDIUM") for n in range(1, 8)] + [("TC-8", [f"SREQ-{n}" for n in range(1, 9)], ["positive"], "MEDIUM")])
    return {"document": document, "sources": {}, "tied": {(FILE, "test_tc_8"): ["TC-8"]}, "report": _ran([_fail("test_tc_8")])}


def test_a_fall_of_a_through_case_is_the_fall_of_the_requirement_that_has_no_other_case_only() -> None:
    assert _data(**_through())["red"] == ["8"]


def test_a_run_with_no_tests_has_the_requirements_it_was_read_in_red() -> None:
    assert _data(notes=[_pair("SREQ-3")])["red"] == ["T01"]


def test_a_requirement_is_red_once_whatever_it_is_red_for() -> None:
    assert _red()["data"]["red"].count("U02") == 1


# rule 3: the tick is a test that passed
@pytest.mark.parametrize("report", [_report(), _ran([], stats={"total": 0, "passed": 0, "failed": 0, "errors": 0})], ids=["cases-only", "not-run"])
def test_a_run_whose_tests_did_not_run_has_no_requirement_proved_by_a_test(report: dict) -> None:
    assert [row["tested"] for row in _data(report=report)["requirements"]] == ["", "", "", ""]


def test_the_tick_of_a_requirement_is_drawn_only_where_a_test_passed() -> None:
    assert re.search(r'g\.tested === "passed"[^\n]{0,260}cls: "tick"', TEMPLATE)


def test_the_column_of_the_code_says_that_it_is_read_where_the_tests_did_not_run() -> None:
    assert "Что делает код — по чтению, тесты не запускались" in TEMPLATE


# what a person sees first (23.12): a line per point, the rest opens; the warnings stay in sight
def test_the_first_screen_keeps_the_reason_and_the_empty_fields_in_sight_and_opens_the_rest() -> None:
    lead = TEMPLATE[TEMPLATE.index("const more = (node, name, text)"):TEMPLATE.index('"Скопировать вопросы"')]
    seen = lead[lead.index("SETSAY,"):lead.index('"Как проверяли"')]
    assert ("SETWHY" in seen, "OWN" in seen, "sown" in seen) == (True, False, False)
    assert "fields.slice(0, cut)" in lead[:lead.index('"Что сделать"')]  # «файл не загрузится, если…» is a warning: it is not folded


def test_a_name_that_starts_with_an_abbreviation_keeps_its_letters_in_the_list() -> None:
    assert 'replace(/^[А-ЯЁA-Z](?![А-ЯЁA-Z])/, x => x.toLowerCase())' in TEMPLATE and "ask[0].ask[0].toLowerCase()" not in TEMPLATE


def test_the_word_of_a_quiet_requirement_does_not_share_the_class_of_the_empty_list() -> None:
    assert ('cls: "fine"}, "замечаний нет"' in TEMPLATE, len(re.findall(r"^\.none\{|\}\.none\{", TEMPLATE, re.M))) == (True, 1)


def test_the_page_does_not_say_that_every_requirement_has_a_case_where_a_part_of_a_line_has_none() -> None:
    assert all("cut_part" in line for line in TEMPLATE.splitlines() if "и у каждого есть кейс" in line)


def test_the_title_number_is_said_to_be_made_of_what_was_read_and_what_a_test_fell_on() -> None:
    assert " видно при чтении кода, ещё по " in TEMPLATE and "упал автотест." in TEMPLATE


def test_the_template_has_no_words_that_a_test_did_not_reach_its_check() -> None:
    assert [word for word in ("до проверки", "не дошёл", "не дошли") if word in TEMPLATE] == []


# the small things
def test_a_requirement_whose_line_is_gone_is_numbered_by_the_start_of_the_words_the_marker_recorded() -> None:
    texts = {f"SREQ-{n}": f"{code}. Слова про {code}." for n, code in enumerate(("U01", "U02", "T01", "T02"), 1)}
    data = _data(sources={}, document=_document(FOUR, texts=texts))
    assert ([row["code"] for row in data["requirements"]], data["requirements"][0]["lead"], "plain" in data["requirements"][0]) == (["U01", "U02", "T01", "T02"], "Слова про U01.", False)


def test_the_numbers_of_the_recorded_words_follow_the_rule_of_the_numbers_of_the_document() -> None:
    texts = {"SREQ-1": "REQ-017. Первое слово.", "SREQ-2": "REQ-018. Второе слово.", "SREQ-3": "UTF-8 кодировка тут.", "SREQ-4": "SHA-256 подпись тут."}
    assert [row["code"] for row in _data(sources={}, document=_document(FOUR, texts=texts))["requirements"]] == ["REQ-017", "REQ-018", "3", "4"]


def test_a_line_the_document_still_has_is_numbered_by_the_document_not_by_the_words_of_the_marker() -> None:
    texts = {"SREQ-1": "U01. Слова про первое."}
    data = _data(cases=FOUR[:1], document=_document(FOUR[:1], texts=texts, lines={"SREQ-1": 4}), sources={DOC: "# D\n\n## P\nТребование без номера в документе.\n".encode()})
    assert [(row["code"], row.get("plain")) for row in data["requirements"]] == [("1", True)]


def test_words_with_no_number_stay_numbered_by_their_place() -> None:
    assert [row["code"] for row in _data(sources={})["requirements"]] == ["1", "2", "3", "4"]


def test_the_place_of_a_note_is_under_the_rule_of_the_secrets() -> None:
    assert _requirement(_data(notes=[_phrase(places=[SECRET, "src/Users.java:41"])]), "U01")["note"][0]["at"] == [HIDDEN, "src/Users.java:41"]


def test_the_place_of_a_sentence_read_in_both_halves_is_under_the_rule_of_the_secrets() -> None:
    note = {"kind": "sentence", "number": "SREQ-1", "topic": "", "doc": "отказ 422", "code": "создаёт", "why": "", "places": [SECRET], "ask": "", "text": ""}
    assert _requirement(_data(notes=[note]), "U01")["div"][0]["at"] == [HIDDEN]


def test_the_place_of_a_pair_is_under_the_rule_of_the_secrets() -> None:
    assert _requirement(_data(notes=[_pair(places=[SECRET])]), "U01")["div"][0]["at"] == [HIDDEN]


def test_the_name_of_a_test_that_fell_is_under_the_rule_of_the_secrets() -> None:
    data = _data(report=_ran([_fail(f"Suite.{SECRET}")]), tied=TIED, **_proof(["S1", "S2", "S3", "S4"], [], FOUR_TESTS))
    assert data["fallen"][0]["name"] == HIDDEN


def test_a_title_of_a_case_with_a_lone_surrogate_is_a_page_not_a_refusal_to_build() -> None:
    document = _document(FOUR)
    document["test_cases"][0]["title"] = "Вход \ud800 с ошибкой"
    facts = _facts(document=document)
    assert facts["data"] is not None and b"\xed\xa0\x80" not in page(facts["data"])
