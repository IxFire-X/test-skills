"""The one structure of a run for the person (``tools.pult``): the requirements of the document, the cases as «ТК-N», the divergences, the questions and the falls of the
tests.  The report and the page of the acceptance take their numbers from it — there is no second count.  Pure: the tests give it plain dicts, no run on a disk."""
from __future__ import annotations

import copy

import pytest

from tools.names import PROFILE_CASES_ONLY, PROFILE_LOCAL_PILOT
from tools.pult import build

DOC = "docs/api.md"
TEXT = ("# Интерфейс\n\n## Пользователи\nU01. Регистрация: логин не короче трёх знаков; пароль не короче восьми.\nU02. Вход по логину и паролю.\n\n"
        "## Статьи\nT01. Создание статьи с заголовком.\nT02. Удаление своей статьи.\n").encode()
LINES = {"SREQ-1": 4, "SREQ-2": 5, "SREQ-3": 8, "SREQ-4": 9}  # the lines of TEXT


def _document(cases: list[tuple], texts: dict[str, str] | None = None, lines: dict[str, int] | None = None) -> dict:
    """``cases``: ``(case_id, [source ids], categories, priority)``; the source requirements are the ones the cases name, in order."""
    sids = list(dict.fromkeys(sid for _case, own, *_rest in cases for sid in own))
    return {
        "metadata": {"date": "2026-12-09", "subject": {"name": "Предмет"}, "documentation": [DOC]},
        "source_requirements": [{"source_requirement_id": sid, "display_order": number, "digest": "d", "provenance": [f"{DOC}:{({**LINES, **(lines or {})}).get(sid, number + 3)} — абзац"],
                                 "text": (texts or {}).get(sid, f"Слова разметки про {sid}.")} for number, sid in enumerate(sids, 1)],
        "source_to_canonical_mappings": [{"source_requirement_id": sid, "canonical_requirement_ids": [sid.replace("SREQ", "CREQ")]} for sid in sids],
        "test_cases": [{"case_id": case, "display_order": number, "title": f"Название {case}", "objective": f"Цель {case}", "preconditions": [], "priority": priority,
                        "categories": list(categories), "technique": "OTHER", "management": {"folder": ""},
                        "requirement_ids": [sid.replace("SREQ", "CREQ") for sid in own], "setup": [{"setup_id": f"SETUP-{case}", "precondition_index": 0}],
                        "steps": [{"step_id": f"STEP-{case}", "display_order": 1, "action": f"Действие {case}", "operation": None, "inputs": [], "test_data": "",
                                   "expectations": [{"expectation_id": f"EXP-{case}", "text": "Ответ 200", "assertions": [{"assertion_id": f"ASSERT-{case}"}]}]}]}
                       for number, (case, own, categories, priority) in enumerate(cases, 1)],
    }


FOUR = [("TC-1", ["SREQ-1"], ["positive"], "HIGH"), ("TC-2", ["SREQ-2"], ["positive"], "MEDIUM"), ("TC-3", ["SREQ-3"], ["negative"], "MEDIUM"), ("TC-4", ["SREQ-4"], ["boundary"], "MEDIUM")]
CODES = {"SREQ-1": "U01", "SREQ-2": "U02", "SREQ-3": "T01", "SREQ-4": "T02"}


def _report(**more) -> dict:
    return {"run_id": "abcd1234ef567890", "started_at": "2026-12-09T09:04:10Z", "policy_profile": PROFILE_CASES_ONLY,
            "counts": {"review_verdict": "ACCEPTED", "execution": "NOT_APPLICABLE", "automation": False, "accepted": False},
            "acceptance": {"outcome": "ACCEPTED_WHOLE", "generated": 4, "accepted": 4, "removed": 0, "coverage_gaps": [], "rework": None},
            "review_canaries": {"seeded": 10, "caught": 9, "status": "MOSTLY_CAUGHT"}, "reviewer_isolation_state": "verified",
            "execution_stats": None, "quarantine": [], "failure_groups": [], "failure_kinds": None, "autotest_assertions": None, **more}


def _facts(cases=FOUR, report=None, **given) -> dict:
    document = given.pop("document", None) or _document(cases)
    numbers = given.pop("numbers", {case["case_id"]: case["display_order"] for case in document["test_cases"]})
    return build(report or _report(), document, given.pop("sources", {DOC: TEXT}), numbers, **given)


def _data(**given) -> dict:
    return _facts(**given)["data"]


def _requirement(data: dict, code: str) -> dict:
    return next(row for row in data["requirements"] if row["code"] == code)


def _case(data: dict, label: str) -> dict:
    return next(row for row in data["cases"] if row["id"] == label)


# the requirements: the document's number, line, section and words
def test_the_number_the_line_and_the_section_are_the_documents() -> None:
    row = _requirement(_data(), "U01")
    assert (row["line"], row["part"], "plain" in row) == (4, "Пользователи", False)


def test_the_words_are_the_documents_not_the_markups() -> None:
    row = _requirement(_data(), "U01")
    assert (row["lead"], row["rest"]) == ("Регистрация: логин не короче трёх знаков;", "пароль не короче восьми.")


def test_a_document_changed_since_the_run_gives_the_number_by_order_and_the_markups_words() -> None:
    data = _data(sources={})
    assert ([(row["code"], row["plain"], row["line"], row["part"]) for row in data["requirements"]][:2], data["requirements"][0]["lead"]) == (
        [("1", True, None, "Требования документа"), ("2", True, None, "Требования документа")], "Слова разметки про SREQ-1.")


def test_a_requirement_without_a_number_in_the_document_gets_its_place_by_order() -> None:
    data = _data(sources={DOC: "# Документ\n\nТолько слова без номеров.\nЕщё слова.\nИ ещё.\nИ последние слова.\n".encode()})
    assert [(row["code"], row["plain"]) for row in data["requirements"]][:2] == [("1", True), ("2", True)]


def test_two_requirements_of_one_number_both_get_their_place_by_order() -> None:
    text = "# Д\n\n## Раздел\nU01. Первое слово тут.\nU01. Второе слово тут.\n".encode()
    data = _data(cases=FOUR[:2], sources={DOC: text}, document=_document(FOUR[:2], lines={"SREQ-1": 4, "SREQ-2": 5}))
    assert [row["code"] for row in data["requirements"]] == ["1", "2"]


def test_a_first_thought_ends_at_a_colon_or_a_full_stop_and_is_not_cut_inside_a_code_span() -> None:
    words = "Создание записи через `POST /ab: c` с телом. Остальной текст идёт дальше."
    document = _document(FOUR[:1], texts={"SREQ-1": words})
    data = _data(cases=FOUR[:1], document=document, sources={DOC: f"# Д\n\n## Р\nU01. {words}\n".encode()}, report=_report())
    assert _requirement(data, "U01")["lead"].endswith("с телом.")


def test_the_scenes_of_an_openspec_requirement_are_split() -> None:
    words = "### Requirement: Вход\nСистема SHALL соблюдать: вход по паролю.\n\n#### Scenario: Верный пароль\n- **WHEN** пользователь вводит пароль\n- **THEN** вход выполнен\n"
    data = _data(cases=FOUR[:1], document=_document(FOUR[:1], texts={"SREQ-1": words}), sources={})
    row = data["requirements"][0]
    assert (row["name"], row["lead"], row["scenes"]) == ("Вход", "вход по паролю.", [["Верный пароль", ["Когда пользователь вводит пароль", "Тогда вход выполнен"]]])


def _sections(parts: list[tuple[str, list[str]]]) -> tuple[bytes, dict[str, int]]:
    """A document of ``## section`` blocks with one requirement each line: its bytes and the line of the n-th requirement by the id of its source."""
    lines, found, number = ["# Д", ""], {}, 0
    for title, labels in parts:
        lines.append(f"## {title}")
        for label in labels:
            number += 1
            lines.append(f"{label}. Требование номер {number} словами.")
            found[f"SREQ-{number}"] = len(lines)
        lines.append("")
    return "\n".join(lines).encode(), found


def _parts_of(parts: list[tuple[str, list[str]]]) -> list[str]:
    text, lines = _sections(parts)
    cases = [(f"TC-{n}", [f"SREQ-{n}"], ["positive"], "MEDIUM") for n in range(1, len(lines) + 1)]
    return [row["part"] for row in _data(cases=cases, sources={DOC: text}, document=_document(cases, lines=lines))["requirements"]]


def test_a_single_requirement_of_another_section_between_two_of_one_joins_them() -> None:
    assert _parts_of([("А", ["U01", "U02"]), ("Б", ["T01"]), ("А", ["T02"])]) == ["А"] * 4


def test_the_section_is_the_one_of_the_top_headings_not_a_lower_heading_between() -> None:
    text = "# Д\n\n## Статьи\n### Подраздел\nU01. Первое требование словами.\nU02. Второе требование словами.\n".encode()
    cases = [("TC-1", ["SREQ-1"], ["positive"], "MEDIUM"), ("TC-2", ["SREQ-2"], ["positive"], "MEDIUM")]
    data = _data(cases=cases, sources={DOC: text}, document=_document(cases, lines={"SREQ-1": 5, "SREQ-2": 6}))
    assert [row["part"] for row in data["requirements"]] == ["Статьи", "Статьи"]


def test_sections_that_are_almost_all_different_are_no_sections() -> None:
    assert set(_parts_of([("А", ["U01"]), ("Б", ["U02"]), ("В", ["T01"]), ("Г", ["T02"])])) == {"Требования документа"}


# the cases: «ТК-N», the home, the kinds
def test_the_label_of_a_case_is_the_number_the_document_shows() -> None:
    data = _data(numbers={"TC-1": 7, "TC-2": 7, "TC-3": 8, "TC-4": "9 (вариант 2)"})
    assert [row["id"] for row in data["cases"]] == ["ТК-7 (вариант 1)", "ТК-7 (вариант 2)", "ТК-8", "ТК-9 (вариант 2)"]


def test_a_case_goes_under_its_narrowest_requirement() -> None:
    cases = [("TC-1", ["SREQ-1", "SREQ-2"], ["positive"], "HIGH"), ("TC-2", ["SREQ-1", "SREQ-3"], ["positive"], "HIGH"), ("TC-3", ["SREQ-1"], ["positive"], "HIGH"), ("TC-4", ["SREQ-2"], ["positive"], "HIGH")]
    data = _data(cases=cases)
    assert [row["home"] for row in data["cases"]] == ["U02", "T01", "U01", "U02"]


def test_a_case_of_six_requirements_is_through_and_its_requirements_keep_their_own_cases() -> None:
    sids = [f"SREQ-{n}" for n in range(1, 7)]
    cases = [("TC-1", sids, ["positive"], "HIGH"), *[(f"TC-{n + 1}", [sid], ["positive"], "MEDIUM") for n, sid in enumerate(sids[:5], 1)]]
    data = _data(cases=cases, sources={})
    assert (_case(data, "ТК-1")["home"], len(_case(data, "ТК-1")["reqs"]), _case(data, "ТК-2")["home"]) == ("E2E", 6, "1")


def test_the_kind_of_a_case_is_a_ready_field() -> None:
    cases = [("TC-1", ["SREQ-1"], ["positive"], "HIGH"), ("TC-2", ["SREQ-2"], ["authorization"], "MEDIUM"), ("TC-3", ["SREQ-3"], ["authorization", "positive"], "MEDIUM"),
             ("TC-4", ["SREQ-4"], ["boundary", "negative"], "MEDIUM")]
    data = _data(cases=cases)
    assert ([row["kinds"] for row in data["cases"]], data["cases"][0]["high"], data["cases"][1]["high"]) == ([["pos"], ["neg"], ["pos"], ["neg", "edge"]], True, False)


def test_the_fingerprint_of_the_set_is_four_signs_and_follows_a_step() -> None:
    first, second = _data()["set"], _data(document={**_document(FOUR), "test_cases": [{**case, "steps": [{**case["steps"][0], "action": "Другое действие"}]} for case in _document(FOUR)["test_cases"]]})["set"]
    assert (len(first), first != second, first == _data()["set"]) == (4, True, True)


def test_the_run_the_date_and_the_names_of_the_page() -> None:
    data = _data()
    assert (data["mode"], data["run"], data["date"], data["title"], data["docs"]) == ("review", "abcd1234", "09.12.2026", "Предмет", [DOC])


# the numbers of the review
def test_the_numbers_of_the_review_are_the_reports() -> None:
    data = _data()
    assert (data["written"], data["accepted"], data["left"], data["verdict"], data["gaps"], data["sown"], data["caught"]) == (4, 4, 0, True, [], 10, 9)


def test_a_partly_accepted_set_says_how_many_are_left_out() -> None:
    report = _report(acceptance={"outcome": "PARTIAL", "generated": 6, "accepted": 4, "removed": 2, "coverage_gaps": [{"requirement": "CREQ-2"}], "rework": None})
    data = _data(report=report)
    assert (data["written"], data["accepted"], data["left"], data["gaps"], len(data["cases"])) == (6, 4, 2, ["U02"], 4)


def test_no_review_numbers_leave_the_fields_empty() -> None:
    data = _data(report=_report(review_canaries=None))
    assert (data["sown"], data["caught"]) == (None, None)


def test_no_set_gives_no_page_and_says_why() -> None:
    facts = build(_report(acceptance=None), None, {}, {})
    assert (facts["data"], facts["reason"]) == (None, "NO_SET")


# the falls of the tests: five states, the kinds, the cases
def _ran(rows: list[dict], groups: list[dict] | None = None, stats: dict | None = None) -> dict:
    return _report(policy_profile=PROFILE_LOCAL_PILOT, counts={"review_verdict": "ACCEPTED", "execution": "FAIL", "automation": True, "accepted": False},
                   execution_stats=stats or {"total": 4, "passed": 4 - len(rows), "failed": len(rows), "errors": 0}, quarantine=rows, failure_groups=groups or [], autotest_assertions={"x": 1})


def _row(method: str, ref: str, **more) -> dict:
    return {"file": "src/test/ApiTest.java", "method": method, "ref": ref, "kind": "assertion_failed", **more}


def test_a_run_of_cases_has_no_tests() -> None:
    data = _data()
    assert (data["tests_state"], data["tests"], data["norun"], data["fallen"]) == ("off", None, False, [])


def test_tests_that_ran_have_their_numbers() -> None:
    data = _data(report=_ran([_row("a.m1", "ASSERT-TC-1")]))
    assert (data["tests_state"], data["tests"]) == ("ran", {"total": 4, "passed": 3, "failed": 1})


def test_tests_that_could_not_run_are_not_tests_that_were_not_written() -> None:
    report = _report(policy_profile=PROFILE_LOCAL_PILOT, counts={"review_verdict": "ACCEPTED", "execution": "NOT_RUNNABLE", "automation": True, "accepted": False}, autotest_assertions={"x": 1})
    data = _data(report=report)
    assert (data["tests_state"], data["norun"], data["tests"]) == ("norun", True, None)


def test_tests_written_and_not_run_yet_are_a_state_of_their_own() -> None:
    report = _report(policy_profile=PROFILE_LOCAL_PILOT, counts={"review_verdict": None, "execution": None, "automation": None, "accepted": None, "completion": None}, autotest_assertions={"x": 1})  # an open run has no verdict yet
    data = _data(report=report)
    assert (data["tests_state"], data["norun"], data["tests"]) == ("pending", False, None)


def test_tests_written_by_a_run_that_is_over_and_never_ran_are_tests_that_did_not_run() -> None:
    report = _report(policy_profile=PROFILE_LOCAL_PILOT, counts={"review_verdict": "ACCEPTED", "execution": None, "automation": True, "accepted": False, "completion": "COMPLETE"}, autotest_assertions={"x": 1})
    assert _data(report=report)["tests_state"] == "norun"


def test_tests_of_a_run_that_has_them_and_were_never_written_are_unwritten() -> None:
    report = _report(policy_profile=PROFILE_LOCAL_PILOT, counts={"review_verdict": "ACCEPTED", "execution": None, "automation": False, "accepted": False, "completion": "COMPLETE"})
    data = _data(report=report)
    assert (data["tests_state"], data["norun"], data["tests"]) == ("unwritten", False, None)


def test_a_fall_names_its_cases_through_the_checks_of_the_document() -> None:
    data = _data(report=_ran([_row("a.m1", "ASSERT-TC-1"), _row("a.m2", "ASSERT-TC-3, ASSERT-TC-4")]))
    assert [(row["name"], row["cases"]) for row in data["fallen"]] == [("m1", ["TC-1"]), ("m2", ["TC-3", "TC-4"])]


def test_the_rows_that_failed_add_their_cases() -> None:
    data = _data(report=_ran([_row("a.m1", "ASSERT-TC-1", failed_rows=["TC-2"])]))
    assert data["fallen"][0]["cases"] == ["TC-1", "TC-2"]


def test_a_fall_of_the_setup_is_not_a_failed_check_by_the_class_of_the_receipt() -> None:
    data = _data(report=_ran([_row("a.m1", "SETUP-TC-1", failure_class="setup"), _row("a.m2", "ASSERT-TC-2", failure_class="check")]))
    assert [row["setup"] for row in data["fallen"]] == [True, False]


def test_a_fall_of_the_setup_is_known_by_its_group_where_the_run_has_no_class() -> None:
    groups = [{"cause": "Подготовка не удалась", "count": 1, "rule": "setup", "methods": ["a.m1"]}, {"cause": "ответ 302 вместо 200 (1)", "count": 1, "rule": "status", "methods": ["a.m2"]}]
    data = _data(report=_ran([_row("a.m1", "SETUP-TC-1"), _row("a.m2", "ASSERT-TC-2")], groups))
    assert [(row["setup"], row["why"]) for row in data["fallen"]] == [(True, ""), (False, "ответ 302 вместо 200")]


def test_a_fall_that_names_no_case_has_none() -> None:
    data = _data(report=_ran([_row("a.m1", "ASSERT-NOWHERE")]))
    assert data["fallen"][0]["cases"] == []


def test_the_words_of_a_cause_are_only_those_of_a_status() -> None:
    groups = [{"cause": "Ожидалось значение «секрет» (1)", "count": 1, "rule": "text", "methods": ["a.m1"]}]
    data = _data(report=_ran([_row("a.m1", "ASSERT-TC-1")], groups))
    assert data["fallen"][0]["why"] == ""


# the requirements proved by a test: X of Y
def _proof(passed: list[str], failed: list[str], relations: list[tuple[str, str]]) -> dict:
    rows = [{"kind": "assertion", "case_id": case, "file_id": "FILE-1", "symbol_id": symbol} for case, symbol in relations]
    evidence = [{"file_id": "FILE-1", "symbol_id": symbol, "status": "PASSED"} for symbol in passed] + [{"file_id": "FILE-1", "symbol_id": symbol, "status": "FAILED"} for symbol in failed]
    return {"execution": {"execution_evidence": evidence}, "automation": {"artifacts": {"implementation_relations": rows}}}


def test_a_requirement_is_proved_when_every_test_of_its_cases_passed() -> None:
    given = _proof(["S1", "S2"], ["S3"], [("TC-1", "S1"), ("TC-2", "S2"), ("TC-3", "S3")])
    facts = _facts(report=_ran([_row("a.m3", "ASSERT-TC-3")]), **given)
    assert facts["summary"]["code"]["proven"] == {"x": 2, "y": 4}


def test_a_test_that_checks_three_cases_proves_each_of_them_once() -> None:
    given = _proof(["S1"], [], [("TC-1", "S1"), ("TC-2", "S1"), ("TC-3", "S1")])
    facts = _facts(report=_ran([]), **given)
    assert facts["summary"]["code"]["proven"] == {"x": 3, "y": 4}


def test_a_test_that_was_not_run_proves_nothing() -> None:
    given = _proof(["S1"], [], [("TC-1", "S1"), ("TC-2", "S2")])
    facts = _facts(report=_ran([]), **given)
    assert facts["summary"]["code"]["proven"] == {"x": 1, "y": 4}


def test_a_helper_of_a_test_is_not_a_test() -> None:
    given = _proof(["S1"], [], [("TC-1", "S1")])
    given["automation"]["artifacts"]["implementation_relations"].append({"kind": "setup", "case_id": "TC-1", "file_id": "FILE-1", "symbol_id": "HELPER", "setup_id": "SETUP-1"})
    facts = _facts(report=_ran([]), **given)
    assert facts["summary"]["code"]["proven"] == {"x": 1, "y": 4}


def test_no_proof_without_a_run_of_tests() -> None:
    assert _facts()["summary"]["code"]["proven"] is None


# the divergences and the questions
def _pair(number: str = "SREQ-1", **more) -> dict:
    return {"kind": "pair", "number": number, "topic": "Регистрация с коротким логином", "doc": "отказ 422", "code": "создаёт пользователя", "why": "нет проверки длины",
            "places": ["src/Users.java:41"], "ask": "", "text": "", **more}


def test_a_pair_becomes_a_divergence_of_its_requirement() -> None:
    row = _requirement(_data(notes=[_pair()]), "U01")["div"][0]
    assert row == {"topic": "Регистрация с коротким логином", "doc": "отказ 422", "code": "создаёт пользователя", "why": "нет проверки длины", "at": ["src/Users.java:41"]}


def test_an_old_phrase_with_both_halves_has_no_topic() -> None:
    note = {"kind": "sentence", "number": "SREQ-1", "topic": "", "doc": "отказ 422", "code": "создаёт пользователя", "why": "", "places": [], "ask": "", "text": "SREQ-1: код создаёт — требование ждёт отказ 422"}
    assert _requirement(_data(notes=[note]), "U01")["div"] == [{"doc": "отказ 422", "code": "создаёт пользователя", "at": []}]


def _phrase(**more) -> dict:
    return {"kind": "sentence", "number": "SREQ-1", "topic": "", "doc": "", "code": "", "why": "", "places": [], "ask": "", "text": "SREQ-1: обход тегов не проверялся", **more}


def test_an_old_phrase_that_is_read_in_no_way_is_a_note_of_the_reading_not_a_divergence() -> None:
    row = _requirement(_data(notes=[_phrase()]), "U01")
    assert (row["div"], row["note"]) == ([], [{"text": "U01: обход тегов не проверялся", "at": []}])


def test_a_phrase_read_in_no_way_is_no_divergence_of_the_count() -> None:
    assert _facts(notes=[_phrase(), _phrase(number="SREQ-3")])["summary"]["code"]["divergent"] == []


def test_a_requirement_with_a_pair_and_a_phrase_keeps_both_apart() -> None:
    row = _requirement(_data(notes=[_pair(), _phrase()]), "U01")
    assert (len(row["div"]), len(row["note"])) == (1, 1)


def test_a_note_of_no_requirement_is_counted_and_not_shown() -> None:
    note = {"kind": "sentence", "number": "", "topic": "", "doc": "", "code": "", "why": "", "places": [], "ask": "", "text": "Общее замечание"}
    facts = _facts(notes=[note])
    assert (sum(len(row["div"]) for row in facts["data"]["requirements"]), facts["summary"]["loose"]) == (0, 1)


def test_the_ids_of_the_package_in_a_note_become_the_numbers_of_the_document() -> None:
    row = _requirement(_data(notes=[_pair(code="отвечает как в SREQ-2 и CREQ-3 на TC-1", why="см. TC-4")]), "U01")["div"][0]
    assert (row["code"], row["why"]) == ("отвечает как в U02 и T01 на ТК-1", "см. ТК-4")


def test_a_question_and_a_gap_become_the_questions_of_their_requirement() -> None:
    question = {"kind": "question", "number": "SREQ-2", "topic": "Что неясно с входом", "ask": "Какой статус при неверном пароле?", "doc": "", "code": "", "why": "", "places": [], "text": ""}
    gap = {"kind": "gap", "number": "SREQ-2", "topic": "Нет срока жизни токена", "ask": "Сколько живёт токен?", "doc": "", "code": "", "why": "", "places": [], "text": ""}
    assert _requirement(_data(notes=[question, gap]), "U02")["ask"] == [{"what": "Что неясно с входом", "ask": "Какой статус при неверном пароле?"}, {"what": "Нет срока жизни токена", "ask": "Сколько живёт токен?"}]


def test_the_same_question_of_one_requirement_is_asked_once() -> None:
    first = {"kind": "question", "number": "SREQ-2", "topic": "Вход", "ask": "Какой  статус при неверном пароле?", "doc": "", "code": "", "why": "", "places": [], "text": ""}
    second = {**first, "ask": "какой статус при неверном пароле?", "topic": "Вход (ещё раз)"}
    assert len(_requirement(_data(notes=[first, second]), "U02")["ask"]) == 1


def test_the_questions_of_the_generator_name_their_requirements_by_the_canonical_ones() -> None:
    asked = [{"requirement_ids": ["CREQ-3", "CREQ-4"], "ask": "Что вернуть при пустом заголовке?"}]
    data = _data(asked=asked)
    assert [(_requirement(data, code)["ask"]) for code in ("T01", "T02")] == [[{"what": "", "ask": "Что вернуть при пустом заголовке?"}]] * 2


def test_the_unclear_places_of_the_marker_are_questions_of_their_requirement() -> None:
    asked = [{"source_requirement_id": "SREQ-1", "what": "Не сказано про пробелы", "ask": "Считать ли пробел знаком?"}]
    assert _requirement(_data(asked=asked), "U01")["ask"] == [{"what": "Не сказано про пробелы", "ask": "Считать ли пробел знаком?"}]


def test_the_main_questions_go_by_the_cases_written_for_a_requirement() -> None:
    cases = [("TC-1", ["SREQ-1"], ["positive"], "HIGH"), ("TC-2", ["SREQ-2"], ["positive"], "HIGH"), ("TC-3", ["SREQ-2"], ["positive"], "HIGH"), ("TC-4", ["SREQ-2"], ["positive"], "HIGH"), ("TC-5", ["SREQ-3"], ["positive"], "HIGH")]
    asked = [{"source_requirement_id": sid, "what": "", "ask": f"Вопрос {sid}"} for sid in ("SREQ-1", "SREQ-2", "SREQ-3")]
    questions = _facts(cases=cases, asked=asked)["summary"]["questions"]
    assert (questions["top"], questions["requirements"], questions["total"]) == (["U02", "U01", "T01"], 3, 3)


def test_at_most_five_main_questions_and_three_where_all_weigh_the_same() -> None:
    cases = [(f"TC-{n}", [f"SREQ-{n}"], ["positive"], "MEDIUM") for n in range(1, 8)]
    asked = [{"source_requirement_id": f"SREQ-{n}", "what": "", "ask": f"Вопрос {n}"} for n in range(1, 8)]
    questions = _facts(cases=cases, asked=asked, sources={})["summary"]["questions"]
    assert (len(questions["top"]), questions["requirements"]) == (3, 7)


def test_five_main_questions_where_the_weights_differ() -> None:
    cases = [(f"TC-{n}", [f"SREQ-{n}"], ["positive"], "MEDIUM") for n in range(1, 8)] + [("TC-8", ["SREQ-1"], ["positive"], "MEDIUM")]
    asked = [{"source_requirement_id": f"SREQ-{n}", "what": "", "ask": f"Вопрос {n}"} for n in range(1, 8)]
    questions = _facts(cases=cases, asked=asked, sources={})["summary"]["questions"]
    assert (len(questions["top"]), questions["top"][0]) == (5, "1")


# the first part of the summary: may the cases be trusted
def _reasons(**more) -> list[str]:
    return [row["code"] for row in _facts(**more)["summary"]["trust"]["reasons"]]


def test_the_cases_are_trusted_when_whole_independent_found_and_covered() -> None:
    trust = _facts()["summary"]["trust"]
    assert (trust["ok"], trust["reasons"]) == (True, [])


def test_a_review_of_the_same_session_is_no_trust() -> None:
    assert _reasons(report=_report(reviewer_isolation_state="independence_unverified")) == ["SELF"]


def test_a_review_that_found_few_seeded_errors_is_no_trust_and_says_how_many() -> None:
    facts = _facts(report=_report(review_canaries={"seeded": 10, "caught": 3, "status": "WEAK"}))
    assert [(row["code"], row.get("caught"), row.get("seeded")) for row in facts["summary"]["trust"]["reasons"]] == [("CANARIES", 3, 10)]


def test_a_review_without_seeded_errors_is_no_trust() -> None:
    assert _reasons(report=_report(review_canaries=None)) == ["NO_CANARIES"]


def test_a_requirement_without_a_case_is_no_trust_and_is_named_by_the_document() -> None:
    cases = [("TC-1", ["SREQ-1"], ["positive"], "HIGH")]
    document = _document(cases + [("TC-9", ["SREQ-2"], ["positive"], "HIGH")])
    document["test_cases"] = document["test_cases"][:1]
    reasons = _facts(document=document, numbers={"TC-1": 1})["summary"]["trust"]["reasons"]
    assert [(row["code"], row["codes"]) for row in reasons] == [("NO_CASE", ["U02"])]


def test_a_requirement_out_of_the_scope_with_no_row_on_the_page_is_still_no_trust() -> None:
    facts = _facts(report=_report(scope={"out_of_scope": [{"source_requirement_id": "SREQ-99"}]}))
    assert [(row["code"], row["codes"]) for row in facts["summary"]["trust"]["reasons"]] == [("NO_CASE", [])]
    assert "каких нет — в report.md" in facts["summary"]["trust"]["line"], facts["summary"]["trust"]["line"]


def test_a_set_not_accepted_whole_is_no_trust() -> None:
    report = _report(acceptance={"outcome": "PARTIAL", "generated": 6, "accepted": 4, "removed": 2, "coverage_gaps": [], "rework": None})
    assert _reasons(report=report) == ["NOT_WHOLE"]


def test_a_rework_in_the_same_session_is_no_trust_either() -> None:
    report = _report(acceptance={"outcome": "ACCEPTED_WHOLE", "generated": 4, "accepted": 4, "removed": 0, "coverage_gaps": [], "rework": {"state": "reviewed", "independent": False, "accepted": 1}})
    assert _reasons(report=report) == ["SELF"]


def test_the_reasons_come_in_one_order() -> None:
    report = _report(acceptance={"outcome": "PARTIAL", "generated": 6, "accepted": 4, "removed": 2, "coverage_gaps": [], "rework": None}, reviewer_isolation_state="x", review_canaries=None)
    assert _reasons(report=report) == ["NOT_WHOLE", "SELF", "NO_CANARIES"]


# the second part and the one count
def test_the_divergent_requirements_are_named_by_the_document_in_its_order() -> None:
    facts = _facts(notes=[_pair("SREQ-3"), _pair("SREQ-1"), _pair("SREQ-1", topic="Другое")])
    assert facts["summary"]["code"]["divergent"] == ["U01", "T01"]


def test_the_kinds_of_the_falls_are_counted_by_cases_of_the_tests_not_by_the_requirements() -> None:
    groups = [{"cause": "Подготовка не удалась", "count": 2, "rule": "setup", "methods": ["a.m1", "a.m2"]}]
    facts = _facts(report=_ran([_row("a.m1", "SETUP-TC-1"), _row("a.m2", "SETUP-TC-2"), _row("a.m3", "ASSERT-TC-3")], groups))
    assert (facts["summary"]["code"]["setup"], facts["summary"]["code"]["check"], facts["summary"]["tests_state"]) == (2, 1, "ran")


def test_the_numbers_of_the_summary_are_those_of_the_data() -> None:
    facts = _facts(report=_ran([_row("a.m1", "ASSERT-TC-1")]))
    numbers, data = facts["summary"]["numbers"], facts["data"]
    assert (numbers["requirements"], numbers["cases"], numbers["written"], numbers["accepted"], facts["summary"]["code"]["tests"]) == (len(data["requirements"]), len(data["cases"]), data["written"], data["accepted"], data["tests"])


def test_the_requirements_without_a_case_are_counted_by_the_document_not_by_the_canonical_ones() -> None:
    document = _document(FOUR)
    document["source_to_canonical_mappings"][0]["canonical_requirement_ids"] = ["CREQ-1", "CREQ-1b"]  # one number of the document, two canonical ones; the case names one
    assert _facts(document=document)["summary"]["numbers"]["without_case"] == 0


def test_the_input_is_not_changed() -> None:
    report, document, notes = _ran([_row("a.m1", "ASSERT-TC-1")]), _document(FOUR), [_pair()]
    before = copy.deepcopy((report, document, notes))
    build(report, document, {DOC: TEXT}, {"TC-1": 1}, notes)
    assert (report, document, notes) == before


def test_a_hostile_text_stays_a_text() -> None:
    words = "</script><!-- \" '   \\ --> Требование с опасным текстом."
    data = _data(cases=FOUR[:1], document=_document(FOUR[:1], texts={"SREQ-1": words}), sources={})
    assert words in (data["requirements"][0]["lead"] + data["requirements"][0]["rest"])


def test_five_hundred_cases_are_built_in_seconds() -> None:
    import time

    cases = [(f"TC-{n}", [f"SREQ-{n % 40 + 1}"], ["positive"], "MEDIUM") for n in range(500)]
    started = time.monotonic()
    _data(cases=cases, sources={})
    assert time.monotonic() - started < 5


# one line of the document is one requirement of the page
def _split_line() -> dict:
    """The marker split U01 (line 4) in two: SREQ-1 and SREQ-5 stand on the same line."""
    return _document(FOUR + [("TC-5", ["SREQ-5"], ["negative"], "MEDIUM")], lines={"SREQ-5": 4})


def test_two_requirements_of_the_markup_on_one_line_are_one_requirement_of_the_page() -> None:
    data = _data(document=_split_line(), numbers={f"TC-{n}": n for n in range(1, 6)})
    assert [row["code"] for row in data["requirements"]] == ["U01", "U02", "T01", "T02"]


def test_the_cases_and_the_notes_of_both_halves_of_a_line_are_of_its_requirement() -> None:
    facts = _facts(document=_split_line(), numbers={f"TC-{n}": n for n in range(1, 6)}, notes=[_pair("SREQ-5")])
    data = facts["data"]
    assert ([case["home"] for case in data["cases"] if case["id"] in ("ТК-1", "ТК-5")], len(_requirement(data, "U01")["div"]), facts["summary"]["numbers"]["requirements"]) == (["U01", "U01"], 1, 4)


# a number of a case is the document's: no number, no page
def test_a_case_without_a_number_of_the_document_gives_no_data() -> None:
    facts = _facts(numbers={"TC-1": 1, "TC-2": 2, "TC-3": 3})
    assert (facts["data"], facts["reason"], facts["missing"]) == (None, "NO_NUMBER", ["TC-4"])


def test_the_summary_of_a_run_without_numbers_is_still_there() -> None:
    facts = _facts(numbers={})
    assert (facts["summary"]["trust"]["ok"], facts["summary"]["numbers"]["requirements"]) == (True, 4)


# a line of somebody's text on the page goes by the rule of requirements.md
HIDDEN = "не показано"
SECRET = "password: Zxcvbnm98765"


def test_a_requirement_with_a_password_is_not_shown() -> None:
    text = TEXT.replace("Вход по логину и паролю.".encode(), f"Вход: {SECRET} для администратора.".encode())
    row = _requirement(_data(sources={DOC: text}), "U02")
    assert (row["lead"], row["rest"], row["scenes"]) == (HIDDEN, "", [])


def test_a_note_with_a_password_is_not_shown() -> None:
    row = _requirement(_data(notes=[_pair(doc=f"отказ, {SECRET}", why=SECRET)]), "U01")["div"][0]
    assert (row["doc"], row["why"], row["code"]) == (HIDDEN, HIDDEN, "создаёт пользователя")


def test_a_phrase_and_a_question_with_a_password_are_not_shown() -> None:
    note = _phrase(text=f"SREQ-1: {SECRET}")
    ask = {"kind": "question", "number": "SREQ-2", "topic": "Вход", "ask": f"Это {SECRET} верно?", "doc": "", "code": "", "why": "", "places": [], "text": ""}
    data = _data(notes=[note, ask])
    assert (_requirement(data, "U01")["note"][0]["text"], _requirement(data, "U02")["ask"][0]["ask"]) == (HIDDEN, HIDDEN)


def test_a_case_with_a_password_in_a_step_is_shown_as_the_document_of_cases_shows_it() -> None:
    document = _document(FOUR)
    step = document["test_cases"][0]["steps"][0]
    step["action"], step["test_data"], step["expectations"][0]["text"] = f"Войти, {SECRET}", SECRET, f"Ответ 200, {SECRET}"
    case = _case(_data(document=document), "ТК-1")
    assert case["steps"] == [[f"Войти, {SECRET}", SECRET, f"Ответ 200, {SECRET}"]]  # the same text stands in the file of the document: the passwords are taken out of it earlier


# the words of the first line: the same for the report and for the page
def _line(**given) -> str:
    return _facts(**given)["summary"]["trust"]["line"]


_A_FILE, _NO_FILE = {"load": {"count": 4}}, {"load": None}


@pytest.mark.parametrize(("columns", "head"), (
    (None, "Кейсы можно загружать в Zephyr: "), ([_A_FILE], "Кейсы можно загружать в Zephyr: "), ([_A_FILE, _A_FILE], "Набор проверен: "),
    ([_A_FILE, _NO_FILE], "Набор проверен: "), ([_NO_FILE], "Набор проверен: ")), ids=["no-section", "one-load", "two-loads", "one-of-two", "nothing"])
def test_the_header_says_to_load_only_where_the_section_has_one_way_to_load(columns, head) -> None:
    """A live run by the person's own CSV without a Key (28.12): the header said the cases may be loaded, the section below said not to — copies would lie in Zephyr."""
    report = _report(**({"load": {"columns": columns}} if columns else {}))
    assert _line(report=report).startswith(head)


def test_a_set_to_look_over_is_said_of_the_set_where_what_to_load_depends_on_the_person() -> None:
    report = _report(reviewer_isolation_state="x", load={"columns": [_A_FILE, _NO_FILE]})
    assert _line(report=report).startswith("Набор стоит просмотреть: их проверяла")


def test_a_set_to_trust_says_what_the_reviewer_found() -> None:
    assert _line() == "Кейсы можно загружать в Zephyr: ревьюер нашёл 9 из 10 нарочно подложенных ошибок, у каждого требования есть кейс."


def test_a_review_of_the_same_session_says_so() -> None:
    assert _line(report=_report(reviewer_isolation_state="x")) == "Кейсы можно загружать в Zephyr после просмотра: их проверяла та же сессия, что писала."


def test_a_weak_review_says_how_many_it_found() -> None:
    report = _report(review_canaries={"seeded": 10, "caught": 3, "status": "WEAK"})
    assert _line(report=report) == "Кейсы можно загружать в Zephyr после просмотра: ревьюер нашёл только 3 из 10 нарочно подложенных ошибок."


def test_a_review_with_no_seeded_errors_says_so() -> None:
    assert _line(report=_report(review_canaries=None)) == "Кейсы можно загружать в Zephyr после просмотра: ревьюер не проверялся нарочно подложенными ошибками."


def test_a_requirement_without_a_case_is_named_in_the_line() -> None:
    document = _document(FOUR + [("TC-9", ["SREQ-5"], ["positive"], "HIGH")], lines={"SREQ-5": 11})
    document["test_cases"] = document["test_cases"][:4]
    assert _line(document=document, numbers={f"TC-{n}": n for n in range(1, 5)}) == "Кейсы можно загружать в Zephyr после просмотра: без кейса осталось требование № 5."


def test_a_set_accepted_in_part_says_how_many_are_left() -> None:
    report = _report(acceptance={"outcome": "PARTIAL", "generated": 6, "accepted": 4, "removed": 2, "coverage_gaps": [], "rework": None})
    assert _line(report=report) == "Кейсы можно загружать в Zephyr после просмотра: принята только часть набора, не вошло 2 кейса."


def test_the_line_names_every_reason() -> None:
    report = _report(reviewer_isolation_state="x", review_canaries={"seeded": 10, "caught": 3, "status": "WEAK"})
    document = _document(FOUR + [("TC-9", ["SREQ-5"], ["positive"], "HIGH")], lines={"SREQ-5": 11})
    document["test_cases"] = document["test_cases"][:4]
    assert _line(report=report, document=document, numbers={f"TC-{n}": n for n in range(1, 5)}) == (
        "Кейсы можно загружать в Zephyr после просмотра: их проверяла та же сессия, что писала; ревьюер нашёл только 3 из 10 нарочно подложенных ошибок; без кейса осталось требование № 5.")


def test_the_line_has_none_of_the_inside_words() -> None:
    lines = [_line(report=_report(reviewer_isolation_state="x", review_canaries=None)), _line(report=_report(review_canaries={"seeded": 4, "caught": 0, "status": "WEAK"}))]
    assert [word for text in lines for word in ("SELF", "канарей", "контрольн", "CANARIES") if word in text] == []


def test_the_page_says_the_same_line_as_the_summary() -> None:
    facts = _facts(report=_report(reviewer_isolation_state="x"))
    assert facts["data"]["says"]["line"] == facts["summary"]["trust"]["line"]


def test_the_page_says_the_head_and_the_why_apart() -> None:
    says = _facts()["data"]["says"]
    assert (says["ok"], says["head"], says["why"]) == (True, "Кейсы можно загружать в Zephyr", "ревьюер нашёл 9 из 10 нарочно подложенных ошибок, у каждого требования есть кейс")


def test_the_head_and_the_why_of_a_set_to_look_at() -> None:
    says = _facts(report=_report(reviewer_isolation_state="x"))["data"]["says"]
    assert (says["ok"], says["head"], says["why"]) == (False, "Кейсы можно загружать в Zephyr после просмотра", "их проверяла та же сессия, что писала")


def test_no_set_says_that_it_is_not_accepted() -> None:
    assert build(_report(counts={**_report()["counts"], "review_verdict": "REJECTED"}), None, {}, {})["summary"]["trust"]["line"] == "Набор не принят ревью: загружать в Zephyr нечего."


@pytest.mark.parametrize(("left", "verb", "word"), [(1, "не вошёл", "кейс"), (2, "не вошло", "кейса"), (5, "не вошло", "кейсов"), (11, "не вошло", "кейсов"), (12, "не вошло", "кейсов"),
                                                    (14, "не вошло", "кейсов"), (21, "не вошёл", "кейс"), (24, "не вошло", "кейса")])
def test_the_number_of_the_cases_left_is_said_in_russian(left: int, verb: str, word: str) -> None:
    report = _report(acceptance={"outcome": "PARTIAL", "generated": 30, "accepted": 30 - left, "removed": left, "coverage_gaps": [], "rework": None})
    assert _line(report=report).endswith(f"{verb} {left} {word}.")


def test_many_requirements_without_a_case_are_named_five_and_counted() -> None:
    cases = [(f"TC-{n}", [f"SREQ-{n}"], ["positive"], "HIGH") for n in range(1, 9)]
    document = _document(cases, lines={f"SREQ-{n}": 20 + n for n in range(1, 9)})
    document["test_cases"] = document["test_cases"][:1]
    assert _line(document=document, numbers={"TC-1": 1}).endswith("без кейса остались требования № 2, № 3, № 4, № 5, № 6 и ещё 2.")


# the texts of the cases, the subject and the falls are as the document of cases and the report have them
def test_the_title_the_aim_and_the_preconditions_of_a_case_with_a_password_are_as_the_document_has_them() -> None:
    document = _document(FOUR)
    case = document["test_cases"][0]
    case["title"], case["objective"], case["preconditions"] = f"Вход, {SECRET}", f"Цель, {SECRET}", [f"Есть {SECRET}", "Чистое условие"]
    row = _case(_data(document=document), "ТК-1")
    assert (row["title"], row["aim"], row["pre"]) == (f"Вход, {SECRET}", f"Цель, {SECRET}", [f"Есть {SECRET}", "Чистое условие"])


def test_the_name_of_the_subject_is_as_the_document_has_it() -> None:
    document = _document(FOUR)
    document["metadata"]["subject"]["name"] = f"Сервис {SECRET}"
    assert _data(document=document)["title"] == f"Сервис {SECRET}"


def test_the_cause_of_a_fall_is_as_the_report_has_it() -> None:
    groups = [{"cause": f"ответ {SECRET} вместо ожидаемого 200 (1)", "count": 1, "rule": "status", "methods": ["a.m1"]}]
    assert _data(report=_ran([_row("a.m1", "ASSERT-TC-1")], groups))["fallen"][0]["why"] == f"ответ {SECRET} вместо ожидаемого 200"


def test_a_line_of_another_document_is_another_requirement() -> None:
    document = _document(FOUR, lines={"SREQ-2": 4})
    document["source_requirements"][1]["provenance"] = ["docs/other.md:4 — абзац"]
    other = "# Другой\n\n## Раздел\nX01. Слова другого документа.\n".encode()
    data = _data(document=document, sources={DOC: TEXT, "docs/other.md": other})
    assert [row["code"] for row in data["requirements"]] == ["U01", "T01", "T02", "X01"]  # the lines of a document stand together, the documents in the order the marking met them


# a note of several requirements (the marker writes «SREQ-0013, SREQ-0021: …»): under each of them, counted once
def _many(*numbers: str, **more) -> dict:
    return _pair(numbers[0], numbers=list(numbers), **more)


def test_a_pair_of_many_requirements_stands_under_each_of_them() -> None:
    data = _data(notes=[_many("SREQ-1", "SREQ-3")])
    assert [len(_requirement(data, code)["div"]) for code in ("U01", "U02", "T01")] == [1, 0, 1]


def test_each_requirement_of_a_pair_is_a_divergent_requirement() -> None:
    assert _facts(notes=[_many("SREQ-3", "SREQ-1")])["summary"]["code"]["divergent"] == ["U01", "T01"]


def test_a_pair_of_many_requirements_is_one_divergence() -> None:
    assert _facts(notes=[_many("SREQ-1", "SREQ-3")])["summary"]["code"]["divergences"] == 1


def test_two_pairs_of_one_requirement_are_two_divergences_of_one_requirement() -> None:
    code = _facts(notes=[_pair("SREQ-1"), _pair("SREQ-1", topic="Другое")])["summary"]["code"]
    assert (code["divergent"], code["divergences"]) == (["U01"], 2)


def test_a_pair_that_names_one_known_requirement_and_one_unknown_is_not_loose() -> None:
    facts = _facts(notes=[_many("SREQ-1", "SREQ-99")])
    assert (len(_requirement(facts["data"], "U01")["div"]), facts["summary"]["loose"]) == (1, 0)


def test_a_note_that_names_no_known_requirement_is_loose() -> None:
    assert _facts(notes=[_many("SREQ-98", "SREQ-99")])["summary"]["loose"] == 1


def test_a_question_of_many_requirements_is_asked_under_each_of_them() -> None:
    note = {"kind": "question", "number": "SREQ-2", "numbers": ["SREQ-2", "SREQ-4"], "topic": "Вход", "ask": "Какой статус при ошибке?", "doc": "", "code": "", "why": "", "places": [], "text": ""}
    data = _data(notes=[note])
    assert [len(_requirement(data, code)["ask"]) for code in ("U02", "T02")] == [1, 1]


def test_a_requirement_named_twice_by_a_note_has_it_once() -> None:
    data = _data(notes=[_many("SREQ-1", "SREQ-1")])
    assert len(_requirement(data, "U01")["div"]) == 1


QUOTED = TEXT.replace("U02. ".encode(), "> U02. ".encode())  # the second requirement stands in a line of a quote


def _on(data: dict, line: int) -> dict:
    return next(row for row in data["requirements"] if row["line"] == line)


def test_a_requirement_on_a_quoted_line_is_marked() -> None:
    data = _data(sources={DOC: QUOTED})
    assert (_on(data, 5).get("quote"), "quote" in _on(data, 4)) == (True, False)
    assert _on(data, 5)["lead"].startswith("U02."), _on(data, 5)["lead"]  # the sign of the markup is not a word of the requirement


def test_the_mark_of_a_quote_changes_no_count() -> None:
    plain, quoted = _facts(), _facts(sources={DOC: QUOTED})
    assert quoted["summary"]["numbers"] == plain["summary"]["numbers"]
    assert [row["line"] for row in quoted["data"]["requirements"]] == [row["line"] for row in plain["data"]["requirements"]]


def test_a_case_taken_out_of_the_set_is_named_by_its_number_too() -> None:  # v0.11, № 144: «TC-B1-009» in the answer, «ТК-9» in the files
    said = _facts(numbers={"TC-1": 1, "TC-2": 2, "TC-3": 3, "TC-4": 4, "TC-9": 9})["said"]
    assert said["TC-"]["TC-9"] == "ТК-9" and said["TC-"]["TC-1"] == "ТК-1"


@pytest.mark.parametrize(("named", "short", "beside"), [
    ({"TC-1": "неверный"}, "Кейсы можно загружать в Zephyr после просмотра: у требования U01 не осталось кейсов, вы сняли их как неверные.", ["Скажите «дополни набор» — напишу новые."]),
    ({"TC-1": "лишний"}, "Кейсы можно загружать в Zephyr: ревьюер нашёл 9 из 10 нарочно подложенных ошибок.", ["У требования U01 кейсов в файле нет: вы их сняли."]),
    ({"TC-1": None, "TC-2": "дубль"}, "Кейсы можно загружать в Zephyr: ревьюер нашёл 9 из 10 нарочно подложенных ошибок.", ["У требований U01, U02 кейсов в файле нет: вы их сняли."]),
    (None, "Кейсы можно загружать в Zephyr: ревьюер нашёл 9 из 10 нарочно подложенных ошибок, у каждого требования есть кейс.", []),
], ids=["wrong", "needless", "two", "no-choice"])
def test_what_is_said_of_the_file_counts_the_cases_the_person_left_in_it(named: dict | None, short: str, beside: list[str]) -> None:
    trust = _facts(chosen=None if named is None else {"named": named, "mark": "m", "removed": [], "kept": 3, "total": 4}, added_to=True)["summary"]["trust"]
    assert (trust["short"], trust["taken_out"]) == (short, beside)


def test_a_run_the_command_would_refuse_offers_no_new_cases() -> None:
    trust = _facts(chosen={"named": {"TC-1": "неверный"}, "mark": "m", "removed": [], "kept": 3, "total": 4})["summary"]["trust"]
    assert "у требования U01 не осталось кейсов, вы сняли их как неверные" in trust["short"] and trust["taken_out"] == []
