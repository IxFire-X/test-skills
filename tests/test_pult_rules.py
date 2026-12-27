"""C22, round 2 of the review of the page of the acceptance: the four rules (the run says its state as the report does; what the plan left out is seen; a fall belongs to the
cases of its test by the relation test → case; a card is a case by its id, not by its label) and what hangs on them.  The fixtures have the shapes of recorded runs, squeezed
to what the rule needs: a test that falls with ``ref: "FAIL"``, a run that is open, a requirement the marker left out for the words of its text, the variants of a group."""
from __future__ import annotations

import pytest

from tests.test_pult_data import DOC, FOUR, SECRET, TEXT, _case, _data, _document, _facts, _ran, _report, _requirement
from tools.names import PROFILE_LOCAL_PILOT

HIDDEN = "не показано"
FILE = "tests/test_autotest_r1_cases.py"


def _proof(passed: list[str], failed: list[str], relations: list[tuple[str, str]], other: dict[str, str] | None = None) -> dict:
    """The receipt of the run and the automation it ran: a test (symbol) per case, its status by the receipt."""
    rows = [{"kind": "assertion", "case_id": case, "file_id": "FILE-1", "symbol_id": symbol} for case, symbol in relations]
    evidence = [{"file_id": "FILE-1", "symbol_id": symbol, "status": status} for status, symbols in (("PASSED", passed), ("FAILED", failed)) for symbol in symbols]
    evidence += [{"file_id": "FILE-1", "symbol_id": symbol, "status": status} for symbol, status in (other or {}).items()]
    return {"execution": {"execution_evidence": evidence}, "automation": {"artifacts": {"implementation_relations": rows}}}


FOUR_TESTS = [("TC-1", "S1"), ("TC-2", "S2"), ("TC-3", "S3"), ("TC-4", "S4")]
TIED = {(FILE, f"test_tc_{n}"): [f"TC-{n}"] for n in range(1, 5)}
LOUD = {"file": FILE, "kind": "assertion_failed", "ref": "FAIL"}  # the quarantine of a recorded run names no check: the ref is the word of the status


def _fail(method: str, **more) -> dict:
    return {**LOUD, "method": method, **more}


# rule 1: the state of the run is the word of the report
@pytest.mark.parametrize(("state", "words"), [("accepted", "Прогон принят"), ("partial", "Прогон принят частично"), ("not_accepted", "Прогон не принят"), ("open", "Прогон ещё не закончен")])
def test_the_line_of_the_run_begins_with_the_state_the_report_gave(state: str, words: str) -> None:
    assert _data(result={"state": state, "tests": ""})["result"]["line"].startswith(words)


def test_the_state_of_the_run_is_in_the_data_as_it_was_given() -> None:
    assert _data(result={"state": "not_accepted", "tests": ""})["result"]["state"] == "not_accepted"


def test_tests_that_all_passed_of_a_run_the_report_did_not_accept_are_not_a_run_that_passed_all() -> None:
    report = _ran([], stats={"total": 4, "passed": 4, "failed": 0, "errors": 0})
    line = _data(report=report, result={"state": "not_accepted", "tests": "нестабильных 2 из 4 методов (упали, на повторе прошли), результат не определён"})["result"]["line"]
    assert line.startswith("Прогон не принят") and "прошли все" not in line and "нестабильных 2 из 4" in line


def test_tests_that_passed_in_a_run_the_report_accepted_are_said_so() -> None:
    report = _ran([], stats={"total": 4, "passed": 4, "failed": 0, "errors": 0})
    report["counts"]["execution"] = "PASS"
    assert _data(report=report, result={"state": "accepted", "tests": ""})["result"]["line"] == "Прогон принят: прошли все автотесты, их 4"


def test_a_run_of_cases_the_report_accepted_says_that_its_divergences_are_read_from_the_code() -> None:
    note = {"kind": "pair", "number": "SREQ-1", "topic": "Тема", "doc": "отказ", "code": "создаёт", "why": "", "places": [], "ask": "", "text": ""}
    line = _data(notes=[note], result={"state": "accepted", "tests": ""})["result"]["line"]
    assert line == "Прогон принят. Расхождения найдены при чтении кода, автотесты не запускались"


def test_a_run_of_cases_without_divergences_says_that_it_has_no_tests() -> None:
    assert _data(result={"state": "accepted", "tests": ""})["result"]["line"] == "Прогон принят. Автотестов в нём нет"


def test_failed_tests_of_a_run_that_is_not_accepted_are_counted_as_before() -> None:
    line = _data(report=_ran([_fail("test_tc_3"), _fail("test_tc_4")]), tied=TIED, result={"state": "not_accepted", "tests": "упали 2 из 4 методов"},
                 **_proof(["S1", "S2"], ["S3", "S4"], FOUR_TESTS))["result"]["line"]
    assert line == "Прогон не принят: упали 2 автотеста из 4"


def test_a_test_that_fell_before_its_check_is_said_so() -> None:
    rows = [_fail("test_tc_3", failure_class="setup"), _fail("test_tc_4", failure_class="check")]
    line = _data(report=_ran(rows), tied=TIED, result={"state": "not_accepted", "tests": ""}, **_proof(["S1", "S2"], ["S3", "S4"], FOUR_TESTS))["result"]["line"]
    assert line == "Прогон не принят: упали 2 автотеста из 4, из них 1 — на подготовке: проверка кейса не выполнялась"


def test_failed_tests_that_name_no_case_are_said_so() -> None:
    line = _data(report=_ran([_fail("test_x")]), result={"state": "not_accepted", "tests": ""})["result"]["line"]
    assert line == "Прогон не принят: упал 1 автотест из 4; у 1 не определить, какой кейс"


def test_a_run_that_is_open_says_so_whatever_its_tests_did() -> None:
    report = _report(policy_profile=PROFILE_LOCAL_PILOT, counts={"review_verdict": None, "execution": None, "automation": None, "accepted": None}, autotest_assertions={"x": 1})
    assert _data(report=report, result={"state": "open", "tests": ""})["result"]["line"] == "Прогон ещё не закончен: автотесты написаны, ещё не запускались"


def test_a_run_that_is_not_accepted_for_tests_that_were_not_written_gives_the_reason_of_the_report() -> None:
    report = _report(policy_profile=PROFILE_LOCAL_PILOT, counts={"review_verdict": "ACCEPTED", "execution": "NOT_APPLICABLE", "automation": False, "accepted": False, "completion": "COMPLETE"})
    data = _data(report=report, result={"state": "not_accepted", "tests": "в проект не записаны (стадия автоматизации исчерпала единственный повтор)"})
    assert (data["tests_state"], data["result"]["line"]) == ("unwritten", "Прогон не принят. Автотесты: в проект не записаны (стадия автоматизации исчерпала единственный повтор)")


def test_a_partly_accepted_set_says_that_the_cases_that_were_left_are_in_the_csv_as_they_were() -> None:
    report = _report(acceptance={"outcome": "PARTIAL", "generated": 6, "accepted": 4, "removed": 2, "coverage_gaps": [], "rework": None, "restored": [{"row": 5}, {"row": 6}]})
    assert _data(report=report, result={"state": "partial", "tests": ""})["result"]["line"] == "Прогон принят частично: 2 кейса из 6 не вошли в набор; все они остались в CSV прежними"


def test_a_run_that_is_open_has_no_refusal_of_the_review_in_its_trust() -> None:
    report = _report(counts={"review_verdict": None, "execution": None, "automation": None, "accepted": None})
    facts = _facts(report=report)
    assert ([row["code"] for row in facts["summary"]["trust"]["reasons"]], facts["data"]["verdict"]) == ([], True)


def test_a_review_that_sent_the_set_back_is_a_refusal_whatever_the_closing_says() -> None:
    report = _report(acceptance={"outcome": "REWORK", "generated": 4, "accepted": 0, "removed": 4, "coverage_gaps": [], "rework": None})
    assert [row["code"] for row in _facts(report=report)["summary"]["trust"]["reasons"]][:1] == ["NOT_ACCEPTED"]


def test_a_run_with_tests_whose_automation_was_not_accepted_has_tests_that_were_not_written() -> None:
    report = _report(policy_profile=PROFILE_LOCAL_PILOT, counts={"review_verdict": "ACCEPTED", "execution": "NOT_APPLICABLE", "automation": False, "accepted": False, "completion": "COMPLETE"})
    assert _data(report=report)["tests_state"] == "unwritten"


# rule 2: what the plan left out is seen
def _cut(**more) -> dict:
    return {"source_requirement_id": "SREQ-9", "display_order": 9, "digest": "d", "provenance": [f"{DOC}:12 — абзац"], "text": "T03. Обновление статьи: способ TBD.", "why": "в тексте «TBD»", **more}


WITH_CUT = TEXT + "\n## Прочее\nT03. Обновление статьи: способ TBD.\n".encode()


def _with_cut(**given) -> dict:
    return _data(sources={DOC: WITH_CUT}, left_out=[_cut()], **given)


def test_a_requirement_the_plan_left_out_is_a_row_of_the_page_with_the_words_why() -> None:
    row = _requirement(_with_cut(), "T03")
    assert (row["cut"], row["line"], row["lead"], row["rest"]) == ("в тексте «TBD»", 12, "Обновление статьи:", "способ TBD.")


def test_a_requirement_the_plan_left_out_has_no_case_and_the_cases_trust_says_it() -> None:
    facts = _facts(sources={DOC: WITH_CUT}, left_out=[_cut()])
    assert (facts["data"]["says"]["ok"], facts["summary"]["numbers"]["without_case"], facts["summary"]["numbers"]["requirements"]) == (False, 1, 5)
    assert facts["data"]["says"]["why"] == "без кейса осталось требование T03" and "у каждого требования есть кейс" not in facts["data"]["says"]["line"]


def test_a_question_about_a_requirement_the_plan_left_out_stands_by_it() -> None:
    asked = [{"source_requirement_id": "SREQ-9", "what": "способ не назван", "ask": "Каким способом обновляют статью?"}]
    assert [row["ask"] for row in _requirement(_with_cut(asked=asked), "T03")["ask"]] == ["Каким способом обновляют статью?"]


def test_a_pair_about_a_requirement_the_plan_left_out_stands_by_it() -> None:
    note = {"kind": "pair", "number": "SREQ-9", "topic": "Обновление", "doc": "способ не назван", "code": "обновляет любым", "why": "", "places": [], "ask": "", "text": ""}
    assert len(_requirement(_with_cut(notes=[note]), "T03")["div"]) == 1


def test_a_requirement_the_human_left_out_says_it() -> None:
    row = _requirement(_data(sources={DOC: WITH_CUT}, left_out=[_cut(why="исключено по решению человека")]), "T03")
    assert row["cut"] == "исключено по решению человека"


def test_the_words_why_a_requirement_was_left_out_are_under_the_rule_of_the_secrets() -> None:
    assert _requirement(_data(sources={DOC: WITH_CUT}, left_out=[_cut(why=SECRET)]), "T03")["cut"] == HIDDEN


def test_a_requirement_the_plan_left_out_stands_on_its_line_whatever_number_the_marker_gave_it() -> None:
    assert [row["code"] for row in _data(sources={DOC: WITH_CUT}, left_out=[_cut(display_order=0)])["requirements"]][-1] == "T03"


def test_a_requirement_the_plan_left_out_stands_after_the_ones_before_it_in_the_document() -> None:
    assert [row["code"] for row in _data(sources={DOC: WITH_CUT}, left_out=[_cut()])["requirements"]] == ["U01", "U02", "T01", "T02", "T03"]


def test_the_page_without_requirements_left_out_has_none_with_cut() -> None:
    assert not any("cut" in row for row in _data()["requirements"])


# rule 3: a fall belongs to the cases of its test
def test_a_fall_that_names_no_check_belongs_to_the_cases_of_its_test() -> None:
    data = _data(report=_ran([_fail("test_tc_3"), _fail("test_tc_4")]), tied=TIED, **_proof(["S1", "S2"], ["S3", "S4"], FOUR_TESTS))
    assert [row["cases"] for row in data["fallen"]] == [["TC-3"], ["TC-4"]] and data["unsure"] == []


def test_the_check_a_fall_names_is_narrower_than_its_test() -> None:
    tied = {(FILE, "test_all"): ["TC-1", "TC-2"]}
    data = _data(report=_ran([{**_fail("test_all"), "ref": "ASSERT-TC-2"}]), tied=tied, **_proof(["S1"], ["S2"], [("TC-1", "S1"), ("TC-2", "S2")]))
    assert data["fallen"][0]["cases"] == ["TC-2"]


def test_a_test_of_two_cases_that_fell_without_a_check_is_the_fall_of_both() -> None:
    tied = {(FILE, "test_all"): ["TC-1", "TC-2"]}
    data = _data(report=_ran([_fail("test_all")]), tied=tied, **_proof([], ["S1"], [("TC-1", "S1"), ("TC-2", "S1")]))
    assert data["fallen"][0]["cases"] == ["TC-1", "TC-2"]


def test_a_case_is_tested_when_every_test_of_it_passed_and_bad_when_one_did_not() -> None:
    data = _data(report=_ran([_fail("test_tc_3")]), tied=TIED, **_proof(["S1", "S2", "S4"], ["S3"], FOUR_TESTS))
    assert [row["tested"] for row in data["cases"]] == ["passed", "passed", "bad", "passed"]


def test_a_test_that_was_skipped_or_is_not_in_the_receipt_is_no_test_that_passed() -> None:
    data = _data(report=_ran([]), **_proof(["S1"], [], FOUR_TESTS, other={"S2": "SKIPPED"}))
    assert [row["tested"] for row in data["cases"]] == ["passed", "bad", "bad", "bad"]


def test_a_case_that_has_no_test_is_the_humans() -> None:
    data = _data(report=_ran([]), **_proof(["S1"], [], [("TC-1", "S1")]))
    assert [row["tested"] for row in data["cases"]] == ["passed", "", "", ""]


def test_a_fall_of_a_test_that_is_tied_to_no_case_makes_the_cases_of_its_file_unsure() -> None:
    tied = {("a.py", "test_1"): ["TC-1"], ("a.py", "test_2"): ["TC-2"], ("b.py", "test_3"): ["TC-3"]}
    data = _data(report=_ran([{**LOUD, "file": "a.py", "method": "test_x"}]), tied=tied, **_proof(["S1", "S2", "S3"], [], FOUR_TESTS))
    assert (data["fallen"][0]["cases"], data["unsure"]) == ([], ["TC-1", "TC-2"])


def test_a_fall_that_cannot_be_tied_at_all_makes_every_case_unsure() -> None:
    data = _data(report=_ran([_fail("test_x")]))
    assert (data["fallen"][0]["cases"], data["unsure"]) == ([], ["TC-1", "TC-2", "TC-3", "TC-4"])


def test_a_run_whose_falls_are_all_tied_has_no_unsure_case() -> None:
    assert _data(report=_ran([_fail("test_tc_3")]), tied=TIED, **_proof(["S1", "S2", "S4"], ["S3"], FOUR_TESTS))["unsure"] == []


def test_a_requirement_whose_case_fell_is_bad_even_where_another_fall_is_unsure() -> None:
    data = _data(report=_ran([_fail("test_tc_1"), _fail("test_x")]), tied=TIED, **_proof(["S2", "S3", "S4"], ["S1"], FOUR_TESTS))
    assert [_requirement(data, code)["tested"] for code in ("U01", "U02")] == ["bad", "unsure"]


def test_a_requirement_the_unsure_fall_may_belong_to_has_no_tick() -> None:
    facts = _facts(report=_ran([_fail("test_x")]), **_proof(["S1", "S2", "S3", "S4"], [], FOUR_TESTS))
    assert ([row["tested"] for row in facts["data"]["requirements"]], facts["summary"]["code"]["proven"]) == (["unsure"] * 4, {"x": 0, "y": 4})


def test_the_requirement_of_a_case_that_fell_is_not_proved_and_the_others_are() -> None:
    facts = _facts(report=_ran([_fail("test_tc_3"), _fail("test_tc_4")]), tied=TIED, **_proof(["S1", "S2"], ["S3", "S4"], FOUR_TESTS))
    assert facts["summary"]["code"]["proven"] == {"x": 2, "y": 4}


def test_the_fall_has_no_file_and_the_case_no_technique_and_the_data_no_trust_of_the_canaries() -> None:
    data = _data(report=_ran([_fail("test_tc_3")]), tied=TIED, **_proof(["S1", "S2", "S4"], ["S3"], FOUR_TESTS))
    assert ("file" in data["fallen"][0], "tech" in data["cases"][0], "trust" in data) == (False, False, False)


# rule 4: a card is a case by its id
def test_the_cases_of_one_section_are_each_a_variant_with_a_card_of_its_own() -> None:
    data = _data(numbers={"TC-1": 7, "TC-2": 7, "TC-3": 7, "TC-4": 8})
    assert [(row["key"], row["id"]) for row in data["cases"]] == [("TC-1", "ТК-7 (вариант 1)"), ("TC-2", "ТК-7 (вариант 2)"), ("TC-3", "ТК-7 (вариант 3)"), ("TC-4", "ТК-8")]


def test_a_card_has_the_id_of_its_case_as_its_key_and_no_two_cards_have_one_key() -> None:
    data = _data(numbers={"TC-1": 7, "TC-2": 7, "TC-3": 7, "TC-4": 7})
    assert [row["key"] for row in data["cases"]] == ["TC-1", "TC-2", "TC-3", "TC-4"] and len({row["id"] for row in data["cases"]}) == 4


def test_a_label_the_document_already_gave_is_left_as_it_is() -> None:
    data = _data(numbers={"TC-1": 1, "TC-2": 2, "TC-3": "3 (вариант 2)", "TC-4": "3 (вариант 3)"})
    assert [row["id"] for row in data["cases"]] == ["ТК-1", "ТК-2", "ТК-3 (вариант 2)", "ТК-3 (вариант 3)"]


def test_a_fall_of_one_variant_is_the_fall_of_that_card_only() -> None:
    data = _data(report=_ran([_fail("test_tc_2")]), numbers={"TC-1": 7, "TC-2": 7, "TC-3": 7, "TC-4": 7}, tied=TIED, **_proof(["S1", "S3", "S4"], ["S2"], FOUR_TESTS))
    assert (data["fallen"][0]["cases"], [row["tested"] for row in data["cases"]]) == (["TC-2"], ["passed", "bad", "passed", "passed"])


def test_a_note_that_names_a_case_by_its_id_says_the_label_of_its_variant() -> None:
    note = {"kind": "pair", "number": "SREQ-1", "topic": "Тема", "doc": "ждёт TC-2", "code": "делает иначе", "why": "", "places": [], "ask": "", "text": ""}
    assert _requirement(_data(notes=[note], numbers={"TC-1": 7, "TC-2": 7, "TC-3": 8, "TC-4": 9}), "U01")["div"][0]["doc"] == "ждёт ТК-7 (вариант 2)"


# what hangs on them: the documents of a requirement, the words of the page
def test_a_requirement_names_the_document_of_its_line_and_the_page_all_of_them() -> None:
    document = _document(FOUR)
    document["source_requirements"][2]["provenance"] = ["docs/other.md:2 — абзац"]
    data = _data(document=document, sources={DOC: TEXT, "docs/other.md": "# Д\nT01. Создание статьи с заголовком.\n".encode()})
    assert ([row["doc"] for row in data["requirements"]], data["docs"]) == ([DOC, DOC, DOC, "docs/other.md"], [DOC, "docs/other.md"])


def test_the_section_of_a_requirement_is_under_the_rule_of_the_secrets() -> None:
    text = f"# Д\n\n## {SECRET}\nU01. Первое требование словами.\nU02. Второе требование словами.\n".encode()
    cases = FOUR[:2]
    data = _data(cases=cases, sources={DOC: text}, document=_document(cases, lines={"SREQ-1": 4, "SREQ-2": 5}))
    assert {row["part"] for row in data["requirements"]} == {HIDDEN}


def test_the_requirements_the_review_found_a_gap_in_are_named() -> None:
    report = _report(acceptance={"outcome": "ACCEPTED_WHOLE", "generated": 4, "accepted": 4, "removed": 0, "coverage_gaps": [{"requirement": "CREQ-2"}], "rework": None})
    data = _data(report=report)
    assert (_requirement(data, "U02")["gap"], data["gaps"]) == (True, ["U02"])


def test_a_question_with_no_words_is_not_a_question() -> None:
    asked = [{"source_requirement_id": "SREQ-1", "what": "", "ask": ""}, {"source_requirement_id": "SREQ-1", "what": "", "ask": "Какой предел?"}]
    assert [row["ask"] for row in _requirement(_data(asked=asked), "U01")["ask"]] == ["Какой предел?"]


def test_a_question_about_a_number_the_document_does_not_have_is_counted_and_not_lost() -> None:
    facts = _facts(asked=[{"source_requirement_id": "SREQ-99", "what": "", "ask": "Откуда это?"}])
    assert facts["summary"]["loose"] == 1


def test_the_steps_are_as_the_document_of_cases_gives_them() -> None:
    document = _document(FOUR)
    step = document["test_cases"][0]["steps"][0]
    step.update({"action": "Получить владельца: GET /owners/{ownerId}.", "operation": {"kind": "http", "method": "GET", "path": "/owners/{ownerId}"},
                 "inputs": [{"display_order": 1, "target": {"location": "path", "name": "ownerId"}, "source": {"kind": "step_output", "step_id": "STEP-0", "output_id": "ownerId"}}],
                 "display_order": 2})
    document["test_cases"][0]["steps"].insert(0, {**step, "step_id": "STEP-0", "display_order": 1, "action": "Создать владельца", "operation": None, "inputs": []})
    data = _data(document=document)
    assert _case(data, "ТК-1")["steps"][1][0] == "Получить владельца: GET /owners/<ownerId из шага 1>."


# the run was made and no result of it is shown (the files here are not the ones it ran on, or its record does not read back): never «not run»

NOT_SHOWN = "запуск тестов был, но его результат здесь не показан"
NOT_SHOWN_RUNS = [pytest.param({"run_record_unread": True}, id="unread record"), pytest.param({"moved_run": {"changed": 1, "ran": True}}, id="other files"),
                  pytest.param({"moved_run": {"changed": None, "ran": True}}, id="files not read back")]
NOTE = {"kind": "pair", "number": "SREQ-1", "topic": "Тема", "doc": "отказ", "code": "создаёт", "why": "", "places": [], "ask": "", "text": ""}


def _not_shown(cause: dict, **counts) -> dict:
    said = {"review_verdict": "ACCEPTED", "execution": None, "automation": True, "accepted": True, "completion": "COMPLETE", **counts}
    return _report(policy_profile=PROFILE_LOCAL_PILOT, counts=said, autotest_assertions={"x": 1}, **cause)


@pytest.mark.parametrize("cause", NOT_SHOWN_RUNS)
def test_a_result_that_is_not_shown_is_a_state_of_its_own(cause: dict) -> None:
    data = _data(report=_not_shown(cause))
    assert (data["tests_state"], data["norun"], data["tests"]) == ("hidden", False, None)


def test_a_moved_run_that_was_never_run_is_still_not_run_yet() -> None:
    report = _not_shown({"moved_run": {"changed": 1, "ran": False}}, review_verdict=None, automation=None, accepted=None, completion=None)
    assert _data(report=report)["tests_state"] == "pending"


@pytest.mark.parametrize("state", ["accepted", "not_accepted"])
@pytest.mark.parametrize("cause", NOT_SHOWN_RUNS)
def test_the_code_line_of_a_result_that_is_not_shown_does_not_call_the_tests_not_run(cause: dict, state: str) -> None:
    line = _facts(report=_not_shown(cause), notes=[NOTE], result={"state": state, "tests": ""})["summary"]["code"]["line"]
    assert line == f"Код расходится с документом в 1 требовании из 4 (U01) — по чтению кода; {NOT_SHOWN}."


def test_a_result_that_is_not_shown_and_no_divergence_say_the_code_was_read() -> None:
    line = _facts(report=_not_shown({"run_record_unread": True}))["summary"]["code"]["line"]
    assert line == f"По чтению кода расхождений с документом не найдено; {NOT_SHOWN}."


@pytest.mark.parametrize("notes", [[], [NOTE]], ids=["no divergence", "a divergence"])
def test_an_accepted_run_whose_result_is_not_shown_does_not_say_it_has_no_tests(notes: list) -> None:
    line = _data(report=_not_shown({"run_record_unread": True}), notes=notes, result={"state": "accepted", "tests": ""})["result"]["line"]
    assert line == "Прогон принят. Запуск тестов был, но его результат здесь не показан"


def test_an_open_run_whose_result_is_not_shown_does_not_say_not_run_yet() -> None:
    report = _not_shown({"run_record_unread": True}, accepted=None, completion=None)
    assert _data(report=report, result={"state": "open", "tests": ""})["result"]["line"] == f"Прогон ещё не закончен: {NOT_SHOWN}"


def test_failed_tests_of_an_accepted_set_say_on_the_page_what_the_report_says() -> None:
    from tools.run_outcome import fell_words

    report = _ran([_fail("test_tc_3"), _fail("test_tc_4")])
    because = fell_words({**report, "acceptance": {"outcome": "ACCEPTED_WHOLE"}})
    line = _data(report=report, tied=TIED, result={"state": "not_accepted", "tests": "", "because": because}, **_proof(["S1", "S2"], ["S3", "S4"], FOUR_TESTS))["result"]["line"]
    assert line == "Прогон не принят из-за упавших автотестов; на принятые кейсы это не влияет. Упали 2 автотеста из 4"
