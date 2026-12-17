"""C20 step 3a, round 2 (the review of 55404583): the pure parts of the circle where a recorded run showed a hole — what a refusal tells the repairer, how failures are told apart,
what is never offered for a repair, how long a quotation and a document may be, what the person is asked."""
from __future__ import annotations

import json

import pytest

from tools import repair_circle as rc
from tools.stage_steps import _refuse_rows
from tools.model_records import ModelStageArtifactInvalid

DIGEST = "sha256:" + "a" * 64
NAMES = {f"f::{n}": f"OwnersTest.t{n}" for n in range(1, 400)}
CASES = {key: ["TC-1"] for key in NAMES}


def row(n: int, message: str, *, kind: str = "setup", type_: str = "SetupFailed", place: str = "OwnersTest.java:12") -> dict:
    return {"nodeid": f"f::{n}", "failure_class": kind, "failure_type": type_, "message": message, "place": place}


def build(rows, names=NAMES, **kwargs) -> dict:
    return rc.repair_input(rows, names=names, cases=CASES, clean=kwargs.pop("clean", lambda text: text), execution_receipt_digest=DIGEST, **kwargs)


# ---- 3. the refusal says what is refused -------------------------------------------------------------------------------------------------

GUARDED = "class OwnersTest { @Test void t1() { client.post(\"/x\"); assertEquals(201, 201); } }"
BEFORE = {"OwnersTest.java": ("F1", GUARDED)}


def _guarded_rows() -> list[dict]:
    rows = [row(1, "x")]
    groups = rc.group_rows(rows, names=NAMES, cases=CASES)
    verdict = {"group": "G1", "side": "test", "case_id": "TC-1", "quote": "An owner is created with a city.", "reason": "r"}
    files = [{"file_id": "F1", "path": "OwnersTest.java", "content": GUARDED.replace("assertEquals(201, 201)", "assertEquals(201, 403)")}]
    return rc.check_answer(build(rows), groups, {"verdicts": [verdict], "files": files}, before=BEFORE, requirements={"TC-1": ["An owner is created with a city."]}, case_texts={},
                           setup=frozenset(), main_types=frozenset(), stand_env=None)[0]


def test_a_refusal_of_the_guard_carries_the_method_the_line_and_the_words_of_the_rule_to_the_repairer() -> None:
    with pytest.raises(ModelStageArtifactInvalid) as caught:
        _refuse_rows(rc.GENERATOR_STAGE, _guarded_rows())
    text = str(caught.value)

    assert "t1" in text and "строка" in text and "assertEquals" in text, text
    assert "проверка удалена, изменена, обёрнута или прибавлена" in text, text


# ---- 4. the answer of the server tells groups apart --------------------------------------------------------------------------------------

@pytest.mark.parametrize("template", ["SETUP-{n}-1 failed: HTTP {code}, body: {{}}", "expected 201 but was {code}", "SETUP-{n}: status 201 expected, got {code}",
                                      "Status expected:<201> but was:<{code}>", "expected status 201, got {code}"])
def test_other_answers_of_the_server_are_other_groups_with_their_own_code(template: str) -> None:
    rows = [row(n, template.format(n=n, code=code)) for n, code in ((1, 404), (2, 403), (3, 500))]
    groups = build(rows)["groups"]

    assert sorted(group["answer_code"] for group in groups) == [403, 404, 500], groups
    assert [group["count"] for group in groups] == [1, 1, 1]


def test_the_same_answer_with_other_numbers_is_one_group_and_the_question_names_the_code_whole() -> None:
    document = build([row(n, f"SETUP-{n}-1 failed: HTTP 403, body: {{\"id\": {n}}}") for n in range(1, 8)])

    assert [(group["count"], group["answer_code"]) for group in document["groups"]] == [(7, 403)]
    assert "403" in rc.question(document, failed=7, total=7, repair="R", close="F")["text"]


# ---- 5. a silent stand is not the test's ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("type_", ["java.net.ConnectException", "ConnectException", "java.net.http.HttpConnectTimeoutException", "org.springframework.web.client.ResourceAccessException",
                                   "java.net.UnknownHostException"])
def test_a_failure_of_the_network_is_not_selected_for_a_repair(type_: str) -> None:
    rows = [row(1, "Connection refused", kind="test_code", type_=type_), row(2, "expected 201 but was 403")]

    assert [item["nodeid"] for item in rc.selected_rows(rows)] == ["f::2"]


def test_a_group_of_the_code_of_a_test_may_be_called_the_applications_and_needs_no_word_of_the_set_up() -> None:
    document = build([row(1, "x"), row(2, "NullPointerException", kind="test_code", type_="NullPointerException", place="Other.java:3")])
    good = {"group": "G1", "side": "test", "case_id": "TC-1", "quote": "An owner is created with a city.", "reason": "r"}
    requirements = {"TC-1": ["An owner is created with a city."]}

    assert rc.verdict_rows(document, [good], requirements) == []
    assert rc.verdict_rows(document, [good, {**good, "group": "G2", "side": "application"}], requirements) == []
    assert [item["code"] for item in rc.verdict_rows(document, [good, {**good, "group": "G3"}], requirements)] == ["REPAIR_VERDICT_EXTRA"]


# ---- 7. a quotation proves something -----------------------------------------------------------------------------------------------------

REQUIREMENT = ["The owner is created with a city and a phone number."]


@pytest.mark.parametrize("quote", ["a", "The", "created", "city and"])
def test_a_short_piece_of_a_requirement_is_no_quotation(quote: str) -> None:
    verdict = {"group": "G1", "side": "application", "case_id": "TC-1", "quote": quote, "reason": "r"}

    assert [item["code"] for item in rc.verdict_rows(build([row(1, "x")]), [verdict], {"TC-1": REQUIREMENT})] == ["REPAIR_VERDICT_QUOTE"]


def test_a_quotation_of_fifteen_signs_or_the_whole_short_requirement_is_a_quotation() -> None:
    document = build([row(1, "x")])
    verdict = {"group": "G1", "side": "application", "case_id": "TC-1", "quote": "with a city and a phone", "reason": "r"}

    assert rc.verdict_rows(document, [verdict], {"TC-1": REQUIREMENT}) == []
    assert rc.verdict_rows(document, [{**verdict, "quote": "No city."}], {"TC-1": ["No city."]}) == []


# ---- 11. the limits of the input ----------------------------------------------------------------------------------------------------------

def test_two_hundred_long_names_and_twenty_warnings_leave_the_room_for_the_groups_and_the_input_is_a_good_one() -> None:
    names = {f"f::{n}": ("OwnersTest.tc_" + str(n).rjust(3, "0") + "_" + "x" * 400)[:110] for n in range(1, 201)}
    document = build([row(n, "SETUP failed: HTTP 403", place="A.java:1") for n in range(1, 201)], names=names, warnings=["ж" * 300] * 20)

    assert len(json.dumps(document, ensure_ascii=False).encode("utf-8")) <= rc.MAX_INPUT
    assert len(document["groups"]) == 1 and document["selected_count"] == 200
    assert rc.input_problem(document) is None
    head = len(json.dumps({**document, "groups": []}, ensure_ascii=False).encode("utf-8"))
    assert head <= rc.HEAD_BUDGET + 200 and len(document["selected"]) < 200  # the names of the selected tests gave room: the head of the input is no more than its share


def test_a_group_the_input_holds_keeps_its_cases_whatever_it_is_squeezed_to() -> None:
    document = build([row(n, f"SETUP failed: HTTP 403 {chr(97 + n % 26)}{chr(97 + n // 26)} {'x' * 400}", place=f"A{n}.java:1") for n in range(1, 121)])  # 120 answers that differ: a group each

    assert document["groups"] and document["groups_omitted"] > 0
    assert all(group["cases"] for group in document["groups"])


# ---- 13. what the person is asked ---------------------------------------------------------------------------------------------------------

def test_the_question_says_how_many_did_not_reach_a_check_who_may_be_wrong_and_that_the_rest_is_checks() -> None:
    document = build([row(n, f"SETUP-{n}-1 failed: HTTP 403, body: {{}}") for n in range(1, 78)])
    asked = rc.question(document, failed=93, total=93, repair="REPAIR", close="FINISH", rest={"check": 16})["text"]

    assert asked == ("Упало 93 теста из 93. 77 — проверка кейса не выполнялась: сервер ответил 403 на подготовке (77). "
                     "Это один и тот же ответ на все эти тесты: так отвечают приложение или стенд (адрес, доступ, версия), когда тесты ни при чём — сначала проверьте их. "
                     "16 — проверка не сошлась, их починка не трогает. "
                     "Если приложение и стенд в порядке — починить эти тесты? Кто неправ — тест или приложение, модель решит по тексту требования; до 4 вызовов модели. Да — REPAIR; закрыть как есть — FINISH."), asked


def test_the_same_answer_from_other_places_is_one_group_and_one_cause_in_the_question_with_their_tests_added() -> None:
    document = build([row(n, "SETUP failed: HTTP 403", place=f"{'AB'[n % 2]}.java:1") for n in range(1, 8)])
    asked = rc.question(document, failed=7, total=7, repair="R", close="F")

    assert len(document["groups"]) == 1 and asked["causes"] == ["сервер ответил 403 на подготовке (7)"]


def test_the_question_names_three_causes_at_most_and_counts_the_rest() -> None:
    document = build([row(n, f"SETUP failed: HTTP {code}", place=f"P{n}.java:1") for n, code in enumerate((403, 404, 500, 502, 503), 1)])
    asked = rc.question(document, failed=5, total=5, repair="R", close="F")

    assert len(asked["causes"]) == 4 and asked["causes"][-1] == "и ещё 2"
    assert len(asked["text"]) < 900


# ---- 14. what a text of the stand may hold --------------------------------------------------------------------------------------------------

def test_signs_that_are_not_seen_and_signs_that_turn_a_text_over_are_cut_from_every_text_of_the_input() -> None:
    nasty = "pay​load ‮evil⁦ ﻿end"
    document = build([row(1, nasty, type_="Setup​Failed", place="A‮.java:1")], warnings=[nasty])
    text = json.dumps(document, ensure_ascii=False)

    assert not any(sign in text for sign in "​‮⁦﻿"), text
    assert rc.visible("a\x01b\x1bc") == "a b c" and rc.visible("a\nb\tc") == "a\nb\tc"  # the other control signs are a space, a line and a tab stay


# ---- 14. what the repairer reads -----------------------------------------------------------------------------------------------------------

def test_the_repairer_reads_the_files_of_code_that_hold_a_failed_test_and_the_tables() -> None:
    from tools.step_size import files_with_tests

    stem = "ab" * 32
    rows = [{"path": f"/run/review-views/{stem}.FILE-1.java.txt", "basis": "код", "bytes": 10}, {"path": f"/run/review-views/{stem}.FILE-10.java.txt", "basis": "код", "bytes": 10},
            {"path": f"/run/review-views/{stem}.FILE-2.java.txt", "basis": "код", "bytes": 10}, {"path": f"/run/review-views/{stem}.tables.txt", "basis": "таблицы", "bytes": 5}]

    kept = files_with_tests(rows, "sha256:" + stem, {"FILE-1", "FILE-2"})

    assert [row["path"].rpartition("/")[2].removeprefix(stem + ".") for row in kept] == ["FILE-1.java.txt", "FILE-2.java.txt", "tables.txt"]


def test_the_files_of_code_of_a_tagged_view_are_found_by_their_tagged_names() -> None:
    from tools.step_size import REPAIR_VIEW_TAG, files_with_tests

    stem = "cd" * 32
    rows = [{"path": f"/run/review-views/{stem}{REPAIR_VIEW_TAG}.FILE-1.java.txt", "basis": "код", "bytes": 10}, {"path": f"/run/review-views/{stem}{REPAIR_VIEW_TAG}.FILE-2.java.txt", "basis": "код", "bytes": 10},
            {"path": f"/run/review-views/{stem}{REPAIR_VIEW_TAG}.tables.txt", "basis": "таблицы", "bytes": 5}]

    kept = files_with_tests(rows, "sha256:" + stem, {"FILE-2"}, REPAIR_VIEW_TAG)

    assert [row["path"].rpartition("/")[2].removeprefix(stem + REPAIR_VIEW_TAG + ".") for row in kept] == ["FILE-2.java.txt", "tables.txt"]


def test_the_cases_the_repairer_reads_are_the_cases_of_the_groups_of_the_input(monkeypatch) -> None:
    from tools import run_receipts

    document = build([row(1, "SETUP failed: HTTP 403", place="A.java:1"), row(2, "SETUP failed: HTTP 404", place="B.java:1")])
    monkeypatch.setattr(run_receipts, "read_attempt_receipt", lambda root, attempt, kind, event: {"record": {"payload": document}})

    assert rc.cases_of_input("run", "attempt") == {case for group in document["groups"] for case in group["cases"]} and rc.cases_of_input("run", "attempt")

    def broken(*args):
        raise KeyError("repair-input")

    monkeypatch.setattr(run_receipts, "read_attempt_receipt", broken)
    assert rc.cases_of_input("run", "attempt") is None
