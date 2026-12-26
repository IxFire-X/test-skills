"""C22, step 3: the first lines of ``report.md`` tell how the run ended, what to ask the analyst and which file to open — in the words and numbers of ``pult.build``, the ones the page has.
The order of the sections moves («Гарантия» and «Время» under «О прогоне»), the ids of the package are the numbers of the document and «ТК-n», a new block of the numbers of the run."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_pult_data import _facts, _pair, _ran, _report as _page_report
from tests.test_pult_rules import FOUR_TESTS, TIED, _fail, _proof
from tests.test_pult_run import _data, _finished, _markdown, _pages, _report
from tests.test_pack_profile import copy_profile
from tests import test_profile_flows as flows
from tools import run_outcome, run_report


def _acceptance_lines(report: dict, **given) -> list[str]:
    return run_report._acceptance_lines(report, **given)


def _first_lines(report: dict) -> list[str]:
    return run_report._first_lines(report)


def _numbers_lines(report: dict) -> list[str]:
    return run_report._numbers_lines(report)


def _review_line(report: dict) -> str | None:
    return run_report._review_line(report)


CASES_ONLY, MODE_B = "cases-only-v1", "local-pilot-v1"
FILE_LINE = "Страница приёмки: published/x.priemka.html — откройте в браузере. В ней тексты вашего документа: за пределы компании не отправляйте."
TEXTS = " Тексты — в начале questions-for-analyst.md."


def _acceptance(outcome: str = "ACCEPTED_WHOLE", **changes) -> dict:
    base = {"verdict_given": "x", "outcome": outcome, "reason": None, "generated": 66, "accepted": 66, "removed": 0, "share": 20, "rejected_by_findings": 0, "rejected_with_group": 0,
            "coverage_gaps": [], "rejected_cases": [], "files": {"csv": "c.csv", "set": "s.md", "rejected": "r.md"}}
    return base | changes


def _lines_of(profile: str = CASES_ONLY, acceptance: dict | None = None, counts: dict | None = None, **given) -> dict:
    return {"acceptance": acceptance or _acceptance(), "review_canaries": None, "reviewer_isolation_state": "verified", "policy_profile": profile, "counts": counts or {"completion": "COMPLETE"},
            "stops": {"reason_code": None}, "execution_stats": None, "quarantine": [], **given}


REWORKED = _acceptance(rework={"state": "reviewed", "accepted": 2, "accepted_first": 63, "sent": 3, "independent": True})
PARTIAL_REWORKED = _acceptance("PARTIAL", accepted=65, removed=1, rework={"state": "reviewed", "accepted": 2, "accepted_first": 63, "sent": 3, "independent": True})


def _page(facts: dict, **more) -> dict:
    return {"page": {"file": "published/x.priemka.html", "facts": facts}, **more}


# the lines that follow the first one
def test_the_new_lines_stand_straight_under_the_first_line() -> None:
    lines = _acceptance_lines(_lines_of(), under=["Первая.", "Вторая."])
    assert lines[:6] == ["## Итог", "", "**ПРИНЯТ: 66 из 66 кейсов.**", "Первая.", "Вторая.", ""]


def test_a_report_with_no_new_lines_has_the_first_lines_as_before() -> None:
    assert _acceptance_lines(_lines_of())[:4] == ["## Итог", "", "**ПРИНЯТ: 66 из 66 кейсов.**", ""]


def test_the_line_of_the_review_is_given_to_the_caller_who_asks_for_it() -> None:
    assert (_review_line(_lines_of(acceptance=REWORKED)), _review_line(_lines_of())) == ("Ревью: в свежем контексте (заявил агент), 2 круга: весь набор, затем только доработанный кейс.", None)


@pytest.mark.parametrize("acceptance", [REWORKED, PARTIAL_REWORKED], ids=["whole", "partial"])
def test_the_line_of_the_review_stays_where_it_was_unless_the_caller_takes_it(acceptance: dict) -> None:
    report = _lines_of(acceptance=acceptance)
    assert (any(line.startswith("Ревью: ") for line in _acceptance_lines(report)), any(line.startswith("Ревью: ") for line in _acceptance_lines(report, review=False))) == (True, False)


def test_the_partial_set_keeps_the_rest_of_its_lines_when_the_review_line_goes() -> None:
    report = _lines_of(acceptance=PARTIAL_REWORKED)
    assert [line for line in _acceptance_lines(report) if not line.startswith("Ревью: ")] == _acceptance_lines(report, review=False)


def test_a_run_with_no_review_has_the_new_lines_under_the_heading_of_its_own() -> None:
    assert _acceptance_lines({"acceptance": None, "policy_profile": MODE_B, "counts": {}}, under=["Первая."]) == ["## Итог", "", "Первая.", ""]


# the four lines under the first
def _facts_page(**given) -> dict:
    return _page(_facts(**given))


def test_the_first_lines_are_the_cases_the_code_the_questions_and_the_page() -> None:
    report = _facts_page(notes=[_pair()], asked=[{"source_requirement_id": "SREQ-1", "what": "", "ask": "Какой предел?"}])
    assert _first_lines(report) == ["Кейсы можно загружать в Zephyr: ревьюер нашёл 9 из 10 нарочно подложенных ошибок, у каждого требования есть кейс.",
                                    "Код расходится с документом в 1 требовании из 4 (U01) — по чтению кода, автотесты не запускались.",
                                    "Главные вопросы аналитику — по требованиям U01 (всего вопросов 1 по 1 требованию)." + TEXTS, FILE_LINE]


def test_the_cases_that_are_not_to_be_trusted_say_what_to_look_at() -> None:
    report = _facts_page(report=_page_report(reviewer_isolation_state=None))
    assert _first_lines(report)[0] == "Кейсы можно загружать в Zephyr после просмотра: их проверяла та же сессия, что писала."


def test_a_run_that_is_partly_accepted_keeps_the_words_the_first_line_does_not_have() -> None:
    report = _page_report(acceptance={"outcome": "PARTIAL", "generated": 6, "accepted": 4, "removed": 2, "coverage_gaps": [], "rework": None, "restored": [{"row": 5}, {"row": 6}]})
    assert "Прогон принят частично: 2 кейса из 6 не вошли в набор; все они остались в CSV прежними." in _first_lines(_facts_page(report=report, result={"state": "partial", "tests": ""}))


def test_a_run_that_is_open_with_tests_not_run_yet_says_so() -> None:
    report = _page_report(policy_profile=MODE_B, counts={"review_verdict": None, "execution": None, "automation": None, "accepted": None, "completion": None}, autotest_assertions={"x": 1})
    assert "Прогон ещё не закончен: автотесты написаны, ещё не запускались." in _first_lines(_facts_page(report=report, result={"state": "open", "tests": ""}))


def test_a_run_that_is_open_with_nothing_to_add_to_the_first_line_has_no_line_of_its_own() -> None:
    report = _page_report(counts={"review_verdict": None, "execution": None, "automation": None, "accepted": None})
    assert not [line for line in _first_lines(_facts_page(report=report, result={"state": "open", "tests": ""})) if line.startswith("Прогон ещё не закончен")]


def test_an_accepted_or_refused_run_has_no_line_of_its_state_under_the_first_line() -> None:
    for state in ("accepted", "not_accepted"):
        assert not [line for line in _first_lines(_facts_page(result={"state": state, "tests": ""})) if line.startswith("Прогон ")]


def test_a_run_with_no_questions_says_so_and_names_the_file_only_where_it_has_text() -> None:
    report = _facts_page()
    assert (_first_lines(report)[2], _first_lines({**report, "analyst_file": True})[2]) == ("Вопросов аналитику по требованиям нет.", "Вопросов аналитику по требованиям нет. Остальное — в questions-for-analyst.md.")


def test_a_run_with_no_set_says_that_there_is_nothing_to_load_and_that_there_is_no_page() -> None:
    from tools.pult import build

    rejected = _page_report(counts={**_page_report()["counts"], "review_verdict": "REJECTED"})
    report = {"page": {"none": "NO_SET", "facts": build(rejected, None, {}, {})}}
    assert _first_lines(report) == ["Набор не принят ревью: загружать в Zephyr нечего.", "Страницы приёмки нет: набор не принят."]


def test_a_run_the_review_did_not_reach_says_the_set_is_not_checked_yet_and_so_does_the_line_of_the_page() -> None:
    from tools.pult import build

    unreviewed = _page_report(counts={**_page_report()["counts"], "review_verdict": None})
    report = {"page": {"none": "NO_SET", "facts": build(unreviewed, None, {}, {})}}
    assert _first_lines(report) == ["Набор ещё не проверен ревью: загружать в Zephyr пока нечего.", "Страницы приёмки нет: набор ещё не проверен."]


def test_a_page_that_could_not_be_built_has_only_its_line() -> None:
    assert _first_lines({"page": {"error": "BUILD_ERROR"}}) == ["Страница приёмки не собрана: BUILD_ERROR."]


def test_a_report_with_no_page_has_no_new_lines() -> None:
    assert _first_lines({}) == []


def test_the_words_of_the_report_are_the_words_of_the_page() -> None:
    facts = _facts(notes=[_pair()], **{"report": _ran([_fail("test_tc_3")]), "tied": TIED, **_proof(["S1", "S2", "S4"], ["S3"], FOUR_TESTS)})
    lines = _first_lines(_page(facts))
    assert (lines[0], lines[1]) == (facts["data"]["says"]["line"], facts["summary"]["code"]["line"]) and facts["summary"]["code"]["red"] == facts["data"]["red"]


# the group of the failures
def test_the_failures_that_look_alike_are_a_group_and_not_a_cause() -> None:
    report = {"counts": {"automation": True, "execution": "FAIL", "accepted": False}, "execution_stats": {"total": 5, "passed": 3, "failed": 2, "errors": 0},
              "failure_groups": [{"rule": "assertion", "count": 1}, {"rule": "other", "count": 1}]}
    words = run_outcome.tests_said(report)[0]
    assert ("групп похожих падений: 2" in words, "причин" in words) == (True, False)


# the numbers of the run
def _numbers(**more) -> dict:
    rows = (("ATTEMPT_OPENED", None, 0), ("CONTEXT_SELECTED", None, 1), ("MODEL_REQUESTED", "context-marker:baseline", 1), ("MODEL_RESPONSE_RECEIVED", "context-marker:baseline", 217),
            ("MODEL_REQUESTED", "tc-generator:BATCH-1", 217), ("CANDIDATE_PUBLISHED", "tc-generator:BATCH-1", 750), ("MODEL_REQUESTED", "tc-generator:BATCH-2", 750),
            ("CANDIDATE_PUBLISHED", "tc-generator:BATCH-2", 1301), ("REVIEW_REQUESTED", "tc-reviewer:1", 1301), ("MODEL_RESPONSE_RECEIVED", "tc-reviewer:1", 1416), ("ATTEMPT_TERMINAL", None, 1422))
    events = [{"seq": seq, "event_type": event, "stage_instance_id": stage, "observed_at": f"2026-01-01T10:{sec // 60:02d}:{sec % 60:02d}Z"} for seq, (event, stage, sec) in enumerate(rows, 1)]
    return {"counts": {"model_calls": 5, "code_steps": 1, "reused_calls": 0}, "phases": run_report.phases(events),
            "steps": [{"seq": row["seq"], "event": row["event_type"], "stage": row["stage_instance_id"], "at": row["observed_at"]} for row in events],
            "model_totals": {"calls": 5, "input_bytes": 997091, "output_bytes": 301657, "window_bytes": 1000000, "largest_step_bytes": 328425}, "step_sizes": [{"fits": True}], **more}


def test_the_numbers_of_the_run_are_three_lines_with_no_name_and_no_path() -> None:
    assert _numbers_lines(_numbers()) == ["Шагов модели 5, шагов кодом 1.", "Время, мин: разметка 3,6; генерация 18,1; ревью 1,9; остальное 0,1; всего 23,7.",
                                          "Вход шагов модели — 997 КБ, ответы — 302 КБ; самый крупный шаг — 33 % окна."]


def test_the_numbers_of_the_run_say_what_was_taken_from_the_earlier_run_and_what_did_not_fit() -> None:
    lines = _numbers_lines(_numbers(counts={"model_calls": 2, "code_steps": 1, "reused_calls": 3}, step_sizes=[{"fits": False}, {"fits": True}]))
    assert (lines[0], lines[2].endswith("; шагов больше бюджета: 1.")) == ("Шагов модели 2, шагов кодом 1; ещё 3 взято из прошлого прогона без вызова модели.", True)


def test_a_run_with_no_window_has_no_share_of_it() -> None:
    assert "% окна" not in _numbers_lines(_numbers(model_totals={"calls": 5, "input_bytes": 997091, "output_bytes": 301657}))[2]


def test_a_run_with_no_phases_has_no_line_of_the_time() -> None:
    assert len(_numbers_lines(_numbers(phases=[]))) == 2


# the words of the ids
def test_the_report_says_the_cases_and_the_requirements_of_the_run_and_not_the_canonical_ones() -> None:
    said = {"SREQ-": {"SREQ-0008": "№ 8"}, "CREQ-": {"CREQ-B1-001": "№ 8"}, "TC-": {"TC-B1-001": "ТК-1"}, "line": {}}
    text = "Охват 1 из 2: SREQ-0008 вынесено.\n  - TC-B1-001 STEP-B1-001-01: 1\n| CREQ-B1-001 |"
    assert run_report._said_in_report(text, said) == "Охват 1 из 2: № 8 вынесено.\n  - ТК-1 STEP-B1-001-01: 1\n| CREQ-B1-001 |"


def test_a_report_with_no_words_of_the_ids_is_as_it_was() -> None:
    assert run_report._said_in_report("TC-B1-001 SREQ-0008", None) == "TC-B1-001 SREQ-0008"


def test_the_questions_have_the_main_ones_straight_under_the_title() -> None:
    facts = _facts(asked=[{"source_requirement_id": "SREQ-1", "what": "", "ask": "Какой предел?"}])
    text = run_report._with_main_questions("# Вопросы аналитику\n\n## Неясности\n\n- SREQ-1: что\n", facts)
    assert text.splitlines()[:5] == ["# Вопросы аналитику", "", "## Главные вопросы — по требованиям U01 (всего вопросов 1 по 1 требованию)", "", "### U01 — docs/api.md, строка 4"]
    assert "## Неясности" in text and text.index("## Главные вопросы") < text.index("## Неясности")


def test_the_questions_say_the_requirements_by_the_numbers_of_the_document() -> None:
    facts = _facts(asked=[{"source_requirement_id": "SREQ-1", "what": "", "ask": "Какой предел?"}])
    assert "- U01 (строка 4): что" in run_report._with_main_questions("# Вопросы аналитику\n\n## Неясности\n\n- SREQ-1: что\n", facts).splitlines()


def test_a_file_that_says_there_are_no_questions_is_left_as_it_is() -> None:
    assert run_report._with_main_questions(run_report.NO_QUESTIONS, _facts()) == run_report.NO_QUESTIONS


def test_the_questions_of_a_run_with_no_set_are_as_they_were() -> None:
    from tools.pult import build

    assert run_report._with_main_questions("# Вопросы аналитику\n\n- SREQ-1: что\n", build(_page_report(), None, {}, {})) == "# Вопросы аналитику\n\n- SREQ-1: что\n"


# the whole report of a run
@pytest.fixture(scope="module")
def finished(tmp_path_factory: pytest.TempPathFactory) -> tuple[dict, list[str], str]:
    tmp_path = tmp_path_factory.mktemp("c22-sh3")
    pack, run, coordinates = _finished(tmp_path)
    _report(pack, coordinates)
    return run, _markdown(run), (run["run_root"] / "questions-for-analyst.md").read_text(encoding="utf-8")


def test_the_report_of_a_run_has_the_new_lines_under_its_first_line(finished: tuple[dict, list[str], str]) -> None:
    _run, lines, _questions = finished
    head = next(at for at, line in enumerate(lines) if line.startswith(("**ПРИНЯТ", "**Прогон не завершён", "**Кейсы:", "**ТРЕБУЕТ")))
    assert (lines[head + 1].split(":")[0] in ("Кейсы можно загружать в Zephyr", "Кейсы можно загружать в Zephyr после просмотра"), lines[head + 3].startswith(("Главные вопросы аналитику", "Вопросов аналитику")),
            lines[head + 4].startswith("Страница приёмки: "), lines[head + 5]) == (True, True, True, "")


def test_the_report_of_a_run_says_about_the_code_in_its_third_line_of_the_four(finished: tuple[dict, list[str], str]) -> None:
    _run, lines, _questions = finished
    head = next(at for at, line in enumerate(lines) if line.startswith(("**ПРИНЯТ", "**Прогон не завершён", "**Кейсы:", "**ТРЕБУЕТ")))
    assert lines[head + 2].startswith(("Код расходится", "Расхождений кода", "По чтению кода", "О коде автотесты", "Упали автотесты"))


def test_guarantee_and_time_are_under_the_heading_of_the_run(finished: tuple[dict, list[str], str]) -> None:
    _run, lines, _questions = finished
    about = lines.index("## О прогоне")
    assert (lines.index("## Итог") < about, lines[about + 1], lines[about + 2].startswith("Гарантия: "), lines[about + 3].startswith("Время: "), lines[about + 4].startswith("- Профиль: ")) == (True, "", True, True, True)


def test_the_numbers_of_the_run_stand_after_the_facts_of_the_run_and_before_the_old_numbers(finished: tuple[dict, list[str], str]) -> None:
    _run, lines, _questions = finished
    assert lines.index("- Профиль: Только кейсы") < lines.index("## Числа прогона") < lines.index("## Числа")


def test_the_numbers_of_the_run_name_no_step_and_no_path(finished: tuple[dict, list[str], str]) -> None:
    _run, lines, _questions = finished
    block = lines[lines.index("## Числа прогона") + 2:lines.index("## Числа прогона") + 5]
    assert block[0].startswith("Шагов модели ") and "tc-" not in " ".join(block) and "/" not in " ".join(block)


def test_no_case_of_the_set_is_said_by_its_id_in_the_report_or_the_questions(finished: tuple[dict, list[str], str]) -> None:
    run, lines, questions = finished
    [page] = _pages(run)
    ids = [case["key"] for case in _data(page)["cases"]]
    text = "\n".join(lines) + questions
    assert ids and not [case for case in ids if case in text]


def test_the_report_of_a_run_with_no_set_says_so_straight_under_the_first_line(tmp_path: Path) -> None:
    pack = copy_profile(tmp_path / "pack", "cases-only")
    run = flows._front(pack, tmp_path, "cases-only-v1")
    _report(pack, ("--project", str(run["project"]), "--run", run["run_root"].name))
    lines = _markdown(run)
    assert (_pages(run), lines.index("Набор ещё не проверен ревью: загружать в Zephyr пока нечего.") + 1 == lines.index("Страницы приёмки нет: набор ещё не проверен.")) == ([], True)


def test_what_the_human_named_and_nothing_was_taken_from_stands_first_under_the_title_of_the_run() -> None:
    from tools.pult import build

    line = "Из раздела «Пустой» файла docs/requirements.md не взято ни одного требования."
    report = {"named_empty": [line], "page": {"none": "NO_SET", "facts": build(_page_report(counts={**_page_report()["counts"], "review_verdict": None}), None, {}, {})}}
    assert _first_lines(report)[:2] == [line, "Набор ещё не проверен ревью: загружать в Zephyr пока нечего."]


def test_the_lines_of_the_page_stand_straight_under_the_scope_line_where_the_run_has_no_review() -> None:
    report = {"acceptance": None, "policy_profile": MODE_B, "counts": {"requirements": 5}, "unconfirmed": {"without_case": ["REQ-1"], "cut_marks": {"REQ-1": "TBD"}}}
    assert _acceptance_lines(report, under=["Первая."]) == ["## Итог", "", "Охват 4 из 5 записей разметки: REQ-1 вынесено — в тексте «TBD».", "Первая.", ""]
