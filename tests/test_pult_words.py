"""C22, step 3: the words of the first lines of the report come from ``pult.build`` — the same for the report and the page.  A number of the document is said as it is, a number by order
as «№ n»; one line about the code, one about the main questions; the ids of the package in a text of the analyst are said as the numbers of the document and «ТК-n»."""
from __future__ import annotations

import pytest

from tests.test_pult_data import DOC, FOUR, _document, _facts, _pair, _ran, _report
from tests.test_pult_rules import FOUR_TESTS, TIED, _fail, _proof
from tools import pult
from tools.pult import build


def _ask(sid: str = "SREQ-1", what: str = "", ask: str = "Какой предел?") -> dict:
    return {"source_requirement_id": sid, "what": what, "ask": ask}


def _fell(*methods: str, **more) -> dict:
    """A run of the tests of the four cases in which the tests named fell (each is tied to its case)."""
    failed = [f"S{method.rsplit('_', 1)[1]}" for method in methods]
    return {"report": _ran([_fail(method, **more) for method in methods]), "tied": TIED, **_proof([f"S{n}" for n in range(1, 5) if f"S{n}" not in failed], failed, FOUR_TESTS)}


def _line(**given) -> str:
    return _facts(**given)["summary"]["code"]["line"]


def _many(count: int) -> dict:
    """``count`` requirements the document gives no numbers to, a case of its own each."""
    cases = [(f"TC-{n}", [f"SREQ-{n}"], ["positive"], "HIGH") for n in range(1, count + 1)]
    return {"document": _document(cases, lines={f"SREQ-{n}": 20 + n for n in range(1, count + 1)}), "sources": {}}


# the sign of a number by order
def test_a_requirement_without_a_number_in_the_document_is_said_in_the_reason_with_the_sign() -> None:
    document = _document(FOUR + [("TC-9", ["SREQ-5"], ["positive"], "HIGH")], lines={"SREQ-5": 11})
    document["test_cases"] = document["test_cases"][:4]
    facts = _facts(document=document, numbers={f"TC-{n}": n for n in range(1, 5)})
    assert facts["summary"]["trust"]["line"] == "Кейсы можно загружать в Zephyr после просмотра: без кейса осталось требование № 5."
    assert facts["summary"]["trust"]["reasons"][-1]["codes"] == ["5"]  # the summary keeps the code as it is


def test_many_requirements_without_a_number_are_said_each_with_the_sign() -> None:
    given = _many(8)
    given["document"]["test_cases"] = given["document"]["test_cases"][:1]
    assert _facts(numbers={"TC-1": 1}, **given)["summary"]["trust"]["line"].endswith("без кейса остались требования № 2, № 3, № 4, № 5, № 6 и ещё 2.")


def test_a_number_the_document_gives_has_no_sign_in_the_reason() -> None:
    document = _document(FOUR)
    document["test_cases"] = document["test_cases"][1:]
    assert _facts(document=document, numbers={f"TC-{n}": n for n in range(2, 5)})["summary"]["trust"]["line"].endswith("без кейса осталось требование U01.")


def test_the_page_says_the_same_words_as_the_report() -> None:
    document = _document(FOUR + [("TC-9", ["SREQ-5"], ["positive"], "HIGH")], lines={"SREQ-5": 11})
    document["test_cases"] = document["test_cases"][:4]
    facts = _facts(document=document, numbers={f"TC-{n}": n for n in range(1, 5)})
    assert facts["data"]["says"]["line"] == facts["summary"]["trust"]["line"]


def test_an_id_in_the_words_of_a_question_is_said_as_a_number_by_order_with_the_sign() -> None:
    facts = _facts(asked=[_ask(ask="Согласуется ли это с SREQ-2?")], sources={})
    assert facts["data"]["requirements"][0]["ask"][0]["ask"] == "Согласуется ли это с № 2?"


def test_the_ids_the_report_swaps_are_the_numbers_of_the_requirements_and_the_labels_of_the_cases() -> None:
    said = _facts(sources={})["said"]
    assert (said["SREQ-"]["SREQ-1"], said["CREQ-"]["CREQ-1"], said["TC-"]["TC-1"]) == ("№ 1", "№ 1", "ТК-1")
    said = _facts()["said"]
    assert (said["SREQ-"]["SREQ-2"], said["line"]["SREQ-1"]) == ("U02", 4)


# the words of an id in a text for the analyst
SAID = {"SREQ-": {"SREQ-0003": "№ 3", "SREQ-0009": "№ 9", "SREQ-0010": "U10"}, "CREQ-": {"CREQ-B1-003": "№ 3, U10"}, "TC-": {"TC-B1-001": "ТК-7 (вариант 1)"}, "line": {"SREQ-0003": 43, "SREQ-0009": 105}}


def test_a_requirement_with_its_source_after_it_is_said_by_the_number_only() -> None:
    assert pult.say_ids("Требование и источник: SREQ-0003 (docs/a.md:43)", SAID) == "Требование и источник: № 3 (docs/a.md:43)"


def test_a_requirement_with_no_source_after_it_is_said_with_its_line() -> None:
    assert pult.say_ids("- SREQ-0009: в тексте отмечена неясность", SAID) == "- № 9 (строка 105): в тексте отмечена неясность"


def test_a_requirement_with_no_line_is_said_by_its_number() -> None:
    assert pult.say_ids("SREQ-0010 не названо", SAID) == "U10 не названо"


def test_a_canonical_requirement_is_said_by_the_numbers_of_the_requirements_it_stands_for() -> None:
    assert pult.say_ids("CREQ-B1-003: какой исход?", SAID) == "№ 3, U10: какой исход?"


def test_a_case_is_said_by_its_label() -> None:
    assert pult.say_ids("TC-B1-001 и ещё", SAID) == "ТК-7 (вариант 1) и ещё"


def test_two_ids_that_are_said_the_same_straight_after_each_other_are_said_once() -> None:
    said = {"SREQ-": {"SREQ-1": "№ 9", "SREQ-2": "№ 9", "SREQ-3": "U03"}, "line": {}}
    assert pult.say_ids("Охват: SREQ-1, SREQ-2, SREQ-3, SREQ-2 вынесено", said) == "Охват: № 9, U03, № 9 вынесено"


def test_an_id_the_run_does_not_know_stays_as_it_is() -> None:
    assert pult.say_ids("SREQ-0077, CREQ-X-1, TC-X-9", SAID) == "SREQ-0077, CREQ-X-1, TC-X-9"


def test_the_kinds_of_ids_to_say_are_chosen() -> None:
    assert pult.say_ids("SREQ-0003 TC-B1-001", SAID, kinds=("TC-",)) == "SREQ-0003 ТК-7 (вариант 1)"


def test_no_line_is_given_where_the_caller_asks_for_none() -> None:
    assert pult.say_ids("- SREQ-0009: x", SAID, place=False) == "- № 9: x"


# the main questions
def test_the_main_questions_are_the_requirements_with_the_number_of_all_the_questions() -> None:
    questions = _facts(asked=[_ask("SREQ-1"), _ask("SREQ-1", ask="Ещё?"), _ask("SREQ-2")])["summary"]["questions"]
    assert questions["line"] == "Главные вопросы аналитику — по требованиям U01, U02 (всего вопросов 3 по 2 требованиям)."


def test_the_requirements_beyond_the_main_ones_are_counted() -> None:
    given = _many(8)
    asked = [_ask(f"SREQ-{n}") for n in range(1, 9)]
    assert _facts(asked=asked, numbers={f"TC-{n}": n for n in range(1, 9)}, **given)["summary"]["questions"]["line"] == "Главные вопросы аналитику — по требованиям № 1, № 2, № 3 и ещё 5 (всего вопросов 8 по 8 требованиям)."


def test_a_run_with_no_questions_says_so() -> None:
    assert _facts()["summary"]["questions"]["line"] == "Вопросов аналитику по требованиям нет."


def test_the_main_questions_are_texts_with_the_requirement_and_its_line() -> None:
    facts = _facts(asked=[_ask("SREQ-1", what="предел не назван", ask="Какой предел?"), _ask("SREQ-2", ask="Какой ответ?")])
    assert pult.questions_top(facts).splitlines() == [
        "## Главные вопросы — по требованиям U01, U02 (всего вопросов 2 по 2 требованиям)", "",
        f"### U01 — {DOC}, строка 4", "- Что неясно: предел не назван", "  - Вопрос: Какой предел?",
        f"  - Ответ к U01 ({DOC}, строка 4, «Регистрация: логин не короче трёх»): ", "",
        f"### U02 — {DOC}, строка 5", "- Вопрос: Какой ответ?", f"  - Ответ к U02 ({DOC}, строка 5, «Вход по логину и паролю.»): "]


def test_a_run_with_no_questions_has_no_main_ones() -> None:
    assert pult.questions_top(_facts()) == ""


def test_a_run_with_no_set_has_no_main_questions() -> None:
    assert pult.questions_top(build(_report(), None, {}, {})) == ""


def test_the_main_questions_of_a_number_by_order_have_the_sign_in_the_heading() -> None:
    unnumbered = "# Документ\n\nТолько слова без номеров.\nЕщё слова.\nИ ещё.\nИ последние слова.\n".encode()
    assert f"### № 1 — {DOC}, строка " in pult.questions_top(_facts(asked=[_ask()], sources={DOC: unnumbered}))


# the line about the code
def test_the_code_that_differs_by_the_reading_and_by_a_test_is_counted_as_the_page_counts_it() -> None:
    facts = _facts(notes=[_pair()], **_fell("test_tc_3", "test_tc_4"))
    assert facts["summary"]["code"]["line"] == "Код расходится с документом в 3 требованиях из 4 (U01, T01, T02): 1 видно при чтении кода, ещё по 2 упал автотест."
    assert facts["data"]["red"] == ["U01", "T01", "T02"]  # the number of the page: the same red requirements


def test_a_divergence_read_in_the_code_of_a_run_of_cases_says_that_the_tests_did_not_run() -> None:
    assert _line(notes=[_pair()]) == "Код расходится с документом в 1 требовании из 4 (U01) — по чтению кода, автотесты не запускались."


def test_a_divergence_read_in_the_code_where_the_tests_ran_and_did_not_fall_on_it() -> None:
    assert _line(notes=[_pair()], report=_ran([])) == "Код расходится с документом в 1 требовании из 4 (U01): названо при чтении кода; автотесты не упали."


def test_a_divergence_read_in_the_code_where_a_test_fell_on_it_too() -> None:
    assert _line(notes=[_pair()], **_fell("test_tc_1")) == "Код расходится с документом в 1 требовании из 4 (U01): названо при чтении кода; на 1 из них упал и автотест."


def test_a_fall_with_no_divergence_read_is_said_by_the_fall() -> None:
    assert _line(**_fell("test_tc_3")) == "Код расходится с документом в 1 требовании из 4 (T01): упал автотест."


def test_no_divergence_where_all_the_tests_passed() -> None:
    assert _line(report=_ran([]), result={"state": "accepted"}) == "Расхождений кода с документом не найдено: прочитан код, прошли все автотесты."


BY_HAND = "Проверьте вручную 1: ТК-4 — без автотеста или с ручными шагами."


@pytest.mark.parametrize("fell", [[], ["S3"]], ids=["accepted", "a test fell"])
def test_the_cases_no_autotest_makes_whole_are_named(fell: list[str]) -> None:
    proof = _proof([name for name in ("S1", "S2", "S3") if name not in fell], fell, FOUR_TESTS[:3])
    code = _facts(report=_ran([_fail("test_tc_3")] if fell else []), tied=TIED, result={"state": "not_accepted" if fell else "accepted"}, **proof)["summary"]["code"]
    assert code["by_hand"] == BY_HAND and "вручную" not in code["line"], code


def test_a_case_with_a_step_of_the_person_is_named_though_it_has_an_autotest() -> None:
    document = {"test_cases": [{"case_id": "TC-3", "steps": [{"manual_only": False}]}, {"case_id": "TC-4", "steps": [{"manual_only": False}, {"manual_only": True}]}]}
    assert pult._by_hand_line(document, [{"key": f"TC-{n}", "id": f"ТК-{n}", "tested": "passed"} for n in (3, 4)]) == BY_HAND


def test_no_test_fell_but_the_run_is_not_accepted_says_so() -> None:  # release code review 1a36e718: a flaky or skipped test, verdict UNKNOWN; the words of the page
    report = _ran([], stats={"total": 4, "passed": 3, "failed": 0, "errors": 0})
    assert _line(report=report, result={"state": "not_accepted"}) == "По чтению кода расхождений с документом не найдено; результат запуска автотестов не принят."


def test_no_divergence_where_the_tests_did_not_run_is_not_proved_by_the_run() -> None:
    assert _line() == "По чтению кода расхождений с документом не найдено; запуском это не проверено."


def test_no_divergence_where_the_tests_could_not_run_is_not_proved_by_the_run() -> None:
    from tools.names import PROFILE_LOCAL_PILOT

    report = _report(policy_profile=PROFILE_LOCAL_PILOT, counts={"review_verdict": "ACCEPTED", "execution": "NOT_RUNNABLE", "automation": True, "accepted": False}, autotest_assertions={"x": 1})
    assert _line(report=report) == "По чтению кода расхождений с документом не найдено; запуском это не проверено."


def test_tests_that_fell_on_their_set_up_say_nothing_of_the_code() -> None:
    assert _line(**_fell("test_tc_3", "test_tc_4", failure_class="setup")) == "О коде автотесты ничего не сказали: упали на подготовке, проверка кейса не выполнялась."


def test_a_fall_that_belongs_to_no_requirement_is_said_so() -> None:
    assert _line(report=_ran([_fail("test_x")])) == "Упали автотесты (1), но к требованиям их отнести не удалось: какой кейс, не определить."


# an open attempt: the receipt counts the failed tests, the falls are read into requirements only by the closing
_OPEN = {"total": 4, "passed": 2, "failed": 2, "errors": 0}


def test_falls_of_an_open_attempt_are_not_denied_of_a_divergence_read_in_the_code() -> None:
    line = _line(notes=[_pair()], report=_ran([], stats=_OPEN))
    assert line == "Код расходится с документом в 1 требовании из 4 (U01): названо при чтении кода; упали автотесты (2), разбор по требованиям появится после завершения прогона."


def test_falls_of_an_open_attempt_are_said_by_their_number() -> None:
    assert _line(report=_ran([], stats=_OPEN)) == "Упали автотесты (2), разбор по требованиям появится после завершения прогона."


def test_a_run_with_no_set_has_no_line_about_the_code() -> None:
    assert "code" not in build(_report(), None, {}, {})["summary"]


def test_a_run_with_no_set_says_there_is_nothing_to_load() -> None:
    assert build(_report(counts={**_report()["counts"], "review_verdict": "REJECTED"}), None, {}, {})["summary"]["trust"]["line"] == "Набор не принят ревью: загружать в Zephyr нечего."


# the falls that say nothing of the code: the stand did not answer, the code of the test threw, the class is not clear (the review of wave 5)
ALL_FOUR = ("test_tc_1", "test_tc_2", "test_tc_3", "test_tc_4")


@pytest.mark.parametrize(("kind", "words"), [("stand", "стенд не ответил"), ("test_code", "исключение в коде теста"), ("unclear", "неясно, почему упали")])
def test_tests_that_fell_for_a_reason_that_is_not_the_code_leave_no_requirement_red(kind: str, words: str) -> None:
    facts = _facts(**_fell(*ALL_FOUR, failure_class=kind))
    assert (facts["summary"]["code"]["red"], facts["summary"]["code"]["fell"], facts["data"]["red"]) == ([], [], [])
    assert facts["summary"]["code"]["line"] == f"О коде автотесты ничего не сказали: {words}."


@pytest.mark.parametrize("kind", ["check", "project"])
def test_tests_that_fell_on_a_check_or_in_the_project_say_the_code_does_it_differently(kind: str) -> None:
    facts = _facts(**_fell("test_tc_3", failure_class=kind))
    rows = len(facts["data"]["requirements"])
    assert len(facts["summary"]["code"]["fell"]) == 1 and facts["summary"]["code"]["red"] == facts["summary"]["code"]["fell"]
    assert facts["summary"]["code"]["line"] == f"Код расходится с документом в 1 требовании из {rows} (T01): упал автотест."


def test_a_silent_stand_beside_a_check_that_fell_counts_only_the_check() -> None:
    given = _fell("test_tc_1", "test_tc_2", "test_tc_3", failure_class="stand")
    given["report"] = _ran([_fail("test_tc_1", failure_class="stand"), _fail("test_tc_2", failure_class="stand"), _fail("test_tc_3", failure_class="check")])
    facts = _facts(**given)
    assert facts["summary"]["code"]["fell"] == _facts(**_fell("test_tc_3", failure_class="check"))["summary"]["code"]["fell"] != []
    assert facts["summary"]["code"]["line"].startswith("Код расходится с документом в 1 требовании из ") and facts["summary"]["code"]["line"].endswith(": упал автотест.")


def test_falls_of_two_kinds_that_say_nothing_of_the_code_are_said_each() -> None:
    given = _fell("test_tc_1", "test_tc_2", "test_tc_3", "test_tc_4", failure_class="stand")
    given["report"] = _ran([_fail("test_tc_1", failure_class="setup"), _fail("test_tc_2", failure_class="stand"), _fail("test_tc_3", failure_class="stand"), _fail("test_tc_4", failure_class="unclear")])
    assert _facts(**given)["summary"]["code"]["line"] == "О коде автотесты ничего не сказали: упали на подготовке, проверка кейса не выполнялась; стенд не ответил; неясно, почему упали."


def test_the_page_gets_the_kind_and_the_words_of_a_fall_that_says_nothing_of_the_code() -> None:
    rows = _facts(**_fell("test_tc_1", "test_tc_2", "test_tc_3", failure_class="stand"))["data"]["fallen"]
    assert [(row["kind"], row["word"], row["setup"]) for row in rows] == [("stand", "Стенд не ответил", False)] * 3
    check = _facts(**_fell("test_tc_1", failure_class="check"))["data"]["fallen"]
    assert [(row["kind"], row["word"]) for row in check] == [("", "")]


def test_the_title_of_the_page_says_the_stand_did_not_answer_not_a_code_that_differs() -> None:
    given = _fell(*ALL_FOUR, failure_class="stand")
    line = _facts(result={"state": "not_accepted", "tests": ""}, **given)["data"]["result"]["line"]
    assert "из них 4 — стенд не ответил" in line and "расходится" not in line


def test_the_page_splits_the_falls_by_the_kind_of_the_row_and_says_its_words() -> None:
    from pathlib import Path

    html = (Path(pult.__file__).parent / "pult_page.html").read_text(encoding="utf-8")
    assert "const to = t.kind ? STUCK : FELL;" in html and "STUCK_WORD" in html and "t.setup ?" not in html  # a stand that was silent is no check that fell


# a run the review did not reach has no set that was not accepted: the set is not checked yet (the review of wave 5)
def test_a_run_the_review_did_not_reach_says_the_set_is_not_checked_yet() -> None:
    report = _report(counts={**_report()["counts"], "review_verdict": None})
    trust = build(report, None, {}, {})["summary"]["trust"]
    assert (trust["line"], trust["reasons"]) == ("Набор ещё не проверен ревью: загружать в Zephyr пока нечего.", [{"code": "NOT_REVIEWED"}])


def test_a_run_whose_review_did_not_accept_the_set_says_so() -> None:
    report = _report(counts={**_report()["counts"], "review_verdict": "REJECTED"})
    trust = build(report, None, {}, {})["summary"]["trust"]
    assert (trust["line"], trust["reasons"]) == ("Набор не принят ревью: загружать в Zephyr нечего.", [{"code": "NOT_ACCEPTED"}])


def test_a_question_with_a_password_is_not_shown_at_the_top_of_the_questions_of_the_analyst() -> None:
    from tests.test_pult_data import SECRET

    top = pult.questions_top(_facts(asked=[_ask(ask=f"Это {SECRET} верно?")]))
    assert "не показано" in top and SECRET not in top


# the night review of 18.12: the canaries that were not seeded say nothing of how many the reviewer found; the page takes the words of the class of a fall under a requirement too
@pytest.mark.parametrize("canaries", [{"seeded": 0, "caught": 0, "status": "NONE"}, {"seeded": None, "caught": None, "status": "NOT_SEEDED"}], ids=["none-to-mutate", "not-seeded"])
def test_a_review_that_was_given_no_seeded_error_is_not_said_to_have_found_none(canaries: dict) -> None:
    facts = _facts(report=_report(review_canaries=canaries))
    assert facts["summary"]["trust"]["reasons"] == [{"code": "NO_CANARIES"}]
    assert facts["summary"]["trust"]["line"] == "Кейсы можно загружать в Zephyr после просмотра: ревьюер не проверялся нарочно подложенными ошибками."
    assert not facts["data"]["sown"] and "0 из 0" not in facts["data"]["says"]["line"]


def test_the_page_says_nothing_of_the_errors_found_where_none_was_seeded() -> None:
    from pathlib import Path

    html = (Path(pult.__file__).parent / "pult_page.html").read_text(encoding="utf-8")
    assert "if (D.sown && !D.says.why.includes(" in html  # a count of the found errors only where some were seeded


def test_the_line_under_a_requirement_and_its_weight_take_the_words_of_the_class_of_the_fall() -> None:
    from pathlib import Path

    html = (Path(pult.__file__).parent / "pult_page.html").read_text(encoding="utf-8")
    assert "SETUP_WHY.toLowerCase()" not in html and "text !== SETUP" not in html  # a silent stand is not «упал на подготовке» under the requirement


def test_one_case_the_review_left_out_and_the_csv_kept_is_said_in_the_singular() -> None:
    report = _report(acceptance={"outcome": "PARTIAL", "generated": 6, "accepted": 5, "removed": 1, "coverage_gaps": [], "rework": None, "restored": [{"row": 5}]})
    line = _facts(report=report, result={"state": "partial", "tests": ""})["data"]["result"]["line"]
    assert line == "Прогон принят частично: 1 кейс из 6 не вошёл в набор; он остался в CSV прежним"


def test_a_review_whose_check_by_seeded_errors_broke_down_is_not_said_to_have_been_given_none() -> None:
    canaries = {"seeded": None, "caught": None, "status": "MISMATCH", "warning": "REVIEW_CANARY_MISMATCH"}
    facts = _facts(report=_report(review_canaries=canaries))
    assert facts["summary"]["trust"]["reasons"] == [{"code": "CANARY_MISMATCH"}]
    assert facts["summary"]["trust"]["line"] == "Кейсы можно загружать в Zephyr после просмотра: проверка ревьюера подложенными ошибками сорвалась."
    assert not facts["data"]["sown"] and facts["data"]["says"]["line"] == facts["summary"]["trust"]["line"]


def test_a_part_of_the_cases_the_review_left_out_is_said_by_its_count_where_the_rest_is_not_in_the_csv() -> None:
    report = _report(acceptance={"outcome": "PARTIAL", "generated": 6, "accepted": 3, "removed": 3, "coverage_gaps": [], "rework": None, "restored": [{"row": 5}]})
    line = _facts(report=report, result={"state": "partial", "tests": ""})["data"]["result"]["line"]
    assert line == "Прогон принят частично: 3 кейса из 6 не вошли в набор; 1 из них в CSV остался прежним"


@pytest.mark.parametrize("canaries", [{"seeded": 3, "caught": 0, "status": "MISMATCH", "warning": "REVIEW_CANARY_MISMATCH"}, {"seeded": 3, "caught": 3, "status": "MISMATCH", "warning": "REVIEW_CANARY_MISMATCH"}], ids=["none-caught", "all-caught"])
def test_a_broken_check_by_seeded_errors_is_not_said_by_the_count_it_carries(canaries: dict) -> None:
    facts = _facts(report=_report(review_canaries=canaries))
    assert facts["summary"]["trust"]["reasons"] == [{"code": "CANARY_MISMATCH"}]
    assert "из 3" not in facts["summary"]["trust"]["line"] and "сорвалась" in facts["summary"]["trust"]["line"]


def test_beside_a_divergence_of_the_code_tests_that_all_were_skipped_are_not_said_to_have_not_fallen() -> None:
    line = pult._code_line(4, ["U01"], ["U01"], [], "ran", {"total": 4, "passed": 0, "failed": 0}, {}, 0, False)
    assert line == "Код расходится с документом в 1 требовании из 4: названо при чтении кода; результат запуска автотестов не принят."


# «the autotests did not fall» is said only where none did (No. 81)
@pytest.mark.parametrize(("silent", "check", "failed", "said"), [
    ({"setup": 1}, 0, 1, "автотесты о коде ничего не сказали: упали на подготовке, проверка кейса не выполнялась."),
    ({}, 1, 1, "упали автотесты (1), но к требованиям их отнести не удалось."),
    ({}, 0, 0, "автотесты не упали."),
], ids=["on-setup", "of-no-case", "none"])
def test_beside_a_divergence_of_the_code_a_fallen_test_is_not_denied(silent: dict, check: int, failed: int, said: str) -> None:
    line = pult._code_line(4, ["U01"], ["U01"], [], "ran", {"total": 4, "passed": 4 - failed, "failed": failed}, silent, check, False)
    assert line == f"Код расходится с документом в 1 требовании из 4: названо при чтении кода; {said}"


def test_a_run_with_no_code_says_the_document_was_not_compared_with_it() -> None:
    facts = _facts(report=_report(no_code=True))
    assert (facts["summary"]["code"]["line"], facts["data"]["nocode"]) == ("Кода в прогоне не было: с кодом документ не сверялся.", True)
    assert "nocode" not in _facts()["data"]


UNREAD_PAIRS = "Записей разметки о расхождении кода с документом, которые пакет не разобрал: 1 — см. «Прочее» в questions-for-analyst.md."


def _free(text: str) -> dict:
    from tools.marker_notes import parse_note

    return parse_note(text)


def test_a_disagreement_the_package_did_not_read_is_not_said_to_be_none() -> None:
    facts = _facts(notes=[_free("U01: по документу список из десяти, а по коду выводятся все")])
    assert (facts["summary"]["code"]["line"], facts["data"]["unread_pairs"]) == (UNREAD_PAIRS, UNREAD_PAIRS)


def test_a_disagreement_the_package_did_not_read_stands_beside_the_ones_it_read() -> None:
    line = _line(notes=[_pair(), _free("U01: по документу список из десяти, а по коду выводятся все")])
    assert line == f"Код расходится с документом в 1 требовании из 4 (U01) — по чтению кода, автотесты не запускались. {UNREAD_PAIRS}"


def test_a_question_that_speaks_of_both_is_no_disagreement() -> None:
    facts = _facts(notes=[_free("SREQ-1 вопрос (docs/r.md:3) — по документу код не появится, а по коду его нет — что считать ожидаемым?")])
    assert "не разобрал" not in facts["summary"]["code"]["line"] and "unread_pairs" not in facts["data"]


def test_a_run_with_no_document_says_the_code_was_not_compared_with_one() -> None:
    """History walk (27.12): a run of the export alone said «no divergence with the document», and there was none."""
    facts = _facts(report=_report(no_document=True))
    assert (facts["summary"]["code"]["line"], facts["data"]["nodoc"]) == ("Документа в прогоне не было: код с документом не сверялся.", True)
    assert "nodoc" not in _facts()["data"]


def test_an_empty_file_is_not_said_to_be_ready_to_load() -> None:
    """History walk (27.12): every case of the export unchanged, the file for Zephyr its header alone, and the report said the cases may be loaded."""
    facts = _facts(report=_report(zephyr_file={"state": "none", "in_file": 0, "stayed": 4}))
    assert facts["summary"]["trust"]["line"] == "Загружать в Zephyr нечего: все кейсы без изменений." and facts["data"]["says"]["head"] == "Загружать в Zephyr нечего"


TRIAGE_NOTE = " Но разбор упавших тестов винит не код, а {}: прежде чем заводить дефект, проверьте это по разбору."


@pytest.mark.parametrize("sides, who", [(["test"], "сам тест"), (["stand"], "стенд"), (["test", "stand", "test"], "сам тест и стенд")], ids=["test", "stand", "both"])
def test_a_fallen_test_the_triage_blames_is_not_left_as_a_divergence_alone(sides: list[str], who: str) -> None:
    """History walk, story 9 (9.5): the triage said «the test is at fault», the same «Итог» said «the code diverges from the document: a test fell»."""
    given = _fell("test_tc_3")
    given["report"]["triage_sides"] = sides
    facts = _facts(**given)
    assert facts["summary"]["code"]["line"] == "Код расходится с документом в 1 требовании из 4 (T01): упал автотест." + TRIAGE_NOTE.format(who)
    assert facts["data"]["blamed"] == TRIAGE_NOTE.format(who).strip()


@pytest.mark.parametrize("sides", [[], ["application"], ["application", "test"], ["unclear", "test"]], ids=["no triage", "application", "mixed", "unclear"])
def test_a_triage_that_does_not_clear_the_code_adds_nothing(sides: list[str]) -> None:
    given = _fell("test_tc_3")
    given["report"]["triage_sides"] = sides
    facts = _facts(**given)
    assert facts["summary"]["code"]["line"] == "Код расходится с документом в 1 требовании из 4 (T01): упал автотест." and "blamed" not in facts["data"]
