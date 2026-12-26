"""C20 step 3a, round 3 (the review of d68153ad): the circle touches only what was chosen, what was decided is what is written, a failure is named by the one who read it."""
from __future__ import annotations

import pytest

from tools import repair_circle as rc
from tools import model_records, run_journal
from tools.run_report import _repair_lines

DIGEST = "sha256:" + "a" * 64


def _journal(monkeypatch: pytest.MonkeyPatch, answers: dict[str, dict], asked: tuple[str, ...] = (), refused: tuple[str, ...] = ()) -> None:
    """A journal that holds the answers of the stages of the repair as ``MODEL_RESPONSE_RECEIVED`` (the way the code writes them), the requests of the stages in *asked* and a
    ``COMMAND_REFUSED`` (it names its stage, no attempt) for each stage in *refused*."""
    events = [{"attempt_id": "A", "stage_instance_id": stage, "event_type": "MODEL_RESPONSE_RECEIVED", "artifact_digest": "sha256:" + stage[:3] * 21 + "a"} for stage in answers]
    events += [{"attempt_id": "A", "stage_instance_id": stage, "event_type": "MODEL_REQUESTED", "artifact_digest": "sha256:" + "b" * 64} for stage in asked]
    events += [{"stage_instance_id": stage, "event_type": "COMMAND_REFUSED", "artifact_digest": "sha256:" + "c" * 64} for stage in refused]
    monkeypatch.setattr(run_journal, "derive_state", lambda root: {"events": events})
    monkeypatch.setattr(model_records, "read_model_stage_artifact", lambda root, attempt, stage, digest: {"artifact": {"artifacts": answers[stage]}})


REVIEW = {"repair_review": {"verdict": "ПРИНЯТЬ", "group_reviews": [{"group": "G1", "agree": False, "reason": "the quotation is about something else"},
                                                                  {"group": "G2", "agree": True, "reason": "fine"}]}}
REPAIR = {"verdicts": [{"group": "G1", "side": "application", "case_id": "TC-1", "quote": "q", "reason": "r"}], "files": [{"path": "A.java", "content": "x"}]}


# ---- 2. what was decided is what is written ----------------------------------------------------------------------------------------------------

def test_the_answer_of_the_reviewer_is_read_where_the_code_wrote_it_and_the_state_says_what_it_decided(monkeypatch: pytest.MonkeyPatch) -> None:
    _journal(monkeypatch, {rc.GENERATOR_STAGE: REPAIR, rc.REVIEWER_STAGE: REVIEW}, asked=(rc.REVIEWER_STAGE,))

    state = rc.repair_state("root", "A")

    assert state["verdict"] == "ПРИНЯТЬ" and state["reviewer"] == "ответил" and state["disagree"] == ["G1"] and state["files"] == 1


def test_the_state_of_a_repair_whose_reviewer_was_not_asked_has_no_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    _journal(monkeypatch, {rc.GENERATOR_STAGE: REPAIR})

    state = rc.repair_state("root", "A")

    assert state["verdict"] is None and state["reviewer"] == "не просили" and state["disagree"] == []


def test_the_text_of_the_state_names_the_groups_the_reviewer_does_not_agree_with() -> None:
    state = {"generator": "ответил", "reviewer": "ответил", "files": 1, "verdict": "ОТКЛОНИТЬ", "disagree": ["G1", "G3"]}

    assert "ревьюер ответил: ОТКЛОНИТЬ; не согласен с группами G1, G3" in rc.state_text(state)


DOCUMENT = {"groups": [{"group": "G1", "class": "setup", "count": 3, "answer_code": 403}, {"group": "G2", "class": "test_code", "count": 2}, {"group": "G3", "class": "test_code", "count": 1}]}


def test_the_reviewer_reads_every_group_the_repairer_gave_a_verdict_on_the_code_of_a_test_too() -> None:
    verdicts = {"G1": {"side": "test", "case_id": "TC-1", "quote": "q1", "reason": "r1"}, "G2": {"side": "application", "case_id": "TC-2", "quote": "q2", "reason": "r2"}}

    text = "\n".join(rc.verdict_lines(DOCUMENT, verdicts))

    assert "G1 (" in text and "G2 (" in text and "G3 (" not in text and "правщик — приложение; кейс TC-2; цитата «q2»" in text


def test_the_reviewer_is_asked_for_a_decision_on_every_group_the_repairer_gave_a_verdict_on() -> None:
    def codes(reviews, required):
        return [row["code"] for row in rc.review_rows(DOCUMENT, reviews, required)]

    one = [{"group": "G1", "agree": True, "reason": "r"}]
    assert codes(one, None) == []  # the set-up groups only, as before
    assert codes(one, {"G1", "G2"}) == ["REPAIR_REVIEW_MISSING"]
    assert codes([*one, {"group": "G2", "agree": False, "reason": "r"}], {"G1", "G2"}) == []


def _found(**over) -> dict:
    verdict = {"group": "G1", "side": "application", "case_id": "TC-1", "quote": "a quotation of the requirement", "count": 3, "class": "setup", "answer_code": 403, "of": "requirement",
               "unchanged": True, "reviewer": None, **over}
    return {"state": {"generator": "ответил", "reviewer": "не просили", "files": 0, "verdict": None, "disagree": []}, "verdicts": [verdict], "files": [], "shared": [], "self": None}


def _text(found: dict) -> str:
    return "\n".join(_repair_lines({"repair": found}))


def test_the_report_says_the_second_model_did_not_check_a_group_only_where_it_did_not() -> None:
    assert "Вторая модель: не проверяла" in _text(_found())

    asked = _found()
    asked["state"] = {**asked["state"], "reviewer": "спросили"}
    assert "Вторая модель: ответа нет" in _text(asked) and "не проверяла" not in _text(asked)

    heard = _found(reviewer={"agree": True, "reason": "ok"})
    heard["state"] = {**heard["state"], "reviewer": "ответил", "verdict": "ПРИНЯТЬ"}
    assert "Вторая модель: согласна" in _text(heard) and "не проверяла" not in _text(heard)


def test_the_disagreement_of_the_reviewer_with_the_application_is_in_the_report_with_its_reason() -> None:
    found = _found(reviewer={"agree": False, "reason": "the requirement says another thing"})
    found["state"] = {**found["state"], "reviewer": "ответил", "verdict": "ОТКЛОНИТЬ", "disagree": ["G1"]}

    assert "Вторая модель: не согласна: the requirement says another thing" in _text(found)


def test_the_disagreement_of_the_reviewer_with_a_group_called_the_tests_is_in_the_report_too() -> None:
    found = _found(side="test", reviewer={"agree": False, "reason": "the set-up now swallows the answer"})
    found["state"] = {**found["state"], "reviewer": "ответил", "verdict": "ОТКЛОНИТЬ"}

    assert "G1 — 3 теста (ответ сервера 403), кейс TC-1: виноват тест" in _text(found) and "Вторая модель: не согласна: the set-up now swallows the answer" in _text(found)


def test_a_changed_file_of_a_group_not_the_tests_is_said_only_where_the_bytes_say_so() -> None:
    assert "изменён" not in _text(_found()) and "изменён" not in _text(_found(side="test", unchanged=False))

    touched = _text(_found(unchanged=False))
    assert "Файл с тестами этой группы в правке изменён" in touched


def test_the_review_of_a_repair_with_files_says_what_it_decided_or_that_there_was_none() -> None:
    with_files = _found()
    with_files["files"] = ["A.java"]
    assert "ревью не запрашивали" in _text(with_files) and "ревью нет" not in _text(with_files)

    with_files["state"] = {**with_files["state"], "reviewer": "ответил", "verdict": "ПРИНЯТЬ"}
    assert "ревью: ПРИНЯТЬ" in _text(with_files)


def test_a_helper_that_other_cases_need_too_is_said_in_the_report() -> None:
    found = _found()
    found["shared"] = [{"path": "A.java", "helper": "setupBase", "cases": ["TC-3", "TC-4"]}]

    assert "изменённый помощник подготовки setupBase готовит данные и кейсам, которые чинить не просили (TC-3, TC-4)" in _text(found)


# ---- 1. what was chosen is what is touched --------------------------------------------------------------------------------------------------

def test_the_cases_the_repair_may_touch_are_those_of_the_groups_not_called_the_applications() -> None:
    groups = [{"cases": ["TC-1", "TC-2"]}, {"cases": ["TC-3"]}, {"cases": ["TC-4"]}]
    verdicts = [{"group": "G2", "side": "application"}, {"group": "G1", "side": "test"}]

    assert rc.chosen_cases(groups, verdicts, 3) == {"TC-1", "TC-2", "TC-4"} and rc.chosen_cases(groups, verdicts, 2) == {"TC-1", "TC-2"}


def test_a_set_up_of_the_automation_is_the_repairs_only_where_it_prepares_a_chosen_case() -> None:
    groups = [{"cases": ["TC-1"]}, {"cases": ["TC-2"]}]
    setup = frozenset({"A.one", "A.two", "A.other"})
    cases = {"A.one": {"TC-1"}, "A.two": {"TC-2"}, "A.other": {"TC-9"}}
    application = [{"group": "G2", "side": "application"}]

    assert rc.allowed_setup(setup, cases, groups, [], 2) == {"A.one", "A.two"}
    assert rc.allowed_setup(setup, cases, groups, application, 2) == {"A.one"}
    assert rc.allowed_setup(setup, None, groups, application, 2) == setup  # no table of the cases: all of them, as it was


def test_the_tables_of_the_automation_hold_the_cases_each_set_up_prepares() -> None:
    files = [{"file_id": "F1", "symbol_id": "S1", "locator": {"kind": "java_class_method", "class_fqn": "a.A", "method_name": "one"}},
             {"file_id": "F1", "symbol_id": "S2", "locator": {"kind": "java_class_method", "class_fqn": "a.A", "method_name": "test"}}]
    relations = [{"kind": "setup", "file_id": "F1", "symbol_id": "S1", "case_id": "TC-1"}, {"kind": "setup", "file_id": "F1", "symbol_id": "S1", "case_id": "TC-2"},
                 {"kind": "operation", "file_id": "F1", "symbol_id": "S2", "case_id": "TC-1"}]

    tables = rc.automation_tables({"artifacts": {"generated_symbols": files, "implementation_relations": relations}})

    assert tables["setup_cases"] == {"A.one": {"TC-1", "TC-2"}} and tables["setup"] == {"A.one"} and tables["cases"] == {"F1::S2": ["TC-1"]}


def test_the_files_that_hold_the_tests_of_a_group_are_untouched_only_where_they_are_byte_for_byte_the_files_that_ran() -> None:
    context = {"groups": [{"tests": ["A.t1"]}, {"tests": ["B.t2"]}], "tables": {"names": {"F1::S1": "A.t1", "F2::S1": "B.t2"}},
               "before": {"A.java": ("F1", "class A {}"), "B.java": ("F2", "class B {}")}}

    assert rc._group_untouched(context, 0, {"B.java": "class B { }"}) is True  # another file changed
    assert rc._group_untouched(context, 0, {"A.java": "class A { }"}) is False
    assert rc._group_untouched(context, 0, {"A.java": "class A {}"}) is True
    assert rc._group_untouched(context, 5, {}) is False  # a group the input does not have: nothing is said


# ---- 3. a failure is named by the one who read it -------------------------------------------------------------------------------------------

def _failure(kind: str, type_: str = "AssertionError", message: str = "x") -> dict:
    return {"nodeid": f"f::{type_}-{kind}-{message}", "failure_class": kind, "failure_type": type_, "message": message, "place": "A.java:1"}


@pytest.mark.parametrize("type_", ["java.net.ConnectException", "java.net.http.HttpTimeoutException", "java.net.SocketTimeoutException", "java.net.SocketException",
                                   "javax.net.ssl.SSLHandshakeException", "org.apache.http.conn.HttpHostConnectException", "org.apache.http.conn.ConnectTimeoutException",
                                   "org.apache.http.NoHttpResponseException", "org.springframework.web.reactive.function.client.WebClientRequestException",
                                   "org.springframework.web.client.ResourceAccessException", "com.x.Gen$SocketTimeoutException"])
def test_a_failure_of_a_type_that_says_the_stand_was_silent_is_one(type_: str) -> None:
    from tools import quarantine

    assert quarantine.stand_is_silent(type_) and quarantine.stand_key(type_, "Read timed out") == "нет соединения"


@pytest.mark.parametrize("type_", ["AssertionError", "com.x.SetupFailed", "java.lang.NullPointerException", "SocketTimeoutExceptionHandler", ""])
def test_a_failure_of_another_type_is_not_a_silent_stand(type_: str) -> None:
    from tools import quarantine

    assert not quarantine.stand_is_silent(type_)


def test_the_failures_a_repair_does_not_touch_are_counted_by_what_each_is() -> None:
    rows = [_failure("setup", message="SETUP failed: HTTP 403"), _failure("check"), _failure("check"), _failure("project", "java.lang.NullPointerException"),
            _failure("unclear"), _failure("check", "java.net.SocketTimeoutException", "Read timed out"), _failure("test_code", "java.net.ConnectException", "refused"),
            _failure("setup", "java.net.ConnectException", "refused"), _failure("mystery")]

    assert rc.rest_kinds(rows) == {"check": 2, "project": 1, "unclear": 1, "stand": 3, "other": 1}


def test_the_question_names_each_kind_of_the_rest_in_its_own_words_and_a_stand_that_did_not_answer_is_no_check() -> None:
    document = {"groups": [{"class": "setup", "count": 3, "message": "", "answer_code": 403}], "groups_omitted": 0, "selected_count": 3}

    asked = rc.question(document, failed=9, total=9, repair="R", close="F", rest={"check": 2, "stand": 3, "project": 1})["text"]

    assert "2 — проверка не сошлась, их починка не трогает. " in asked
    assert "3 — стенд не ответил (нет соединения или таймаут), их починка не трогает. " in asked
    assert "1 — исключение в коде проекта, их починка не трогает. " in asked
    only_stand = rc.question(document, failed=6, total=6, repair="R", close="F", rest={"stand": 3})["text"]
    assert "проверка не сошлась" not in only_stand and "3 — стенд не ответил" in only_stand


def test_the_kinds_of_the_rest_are_said_as_told() -> None:
    document = {"groups": [{"class": "setup", "count": 3, "message": "", "answer_code": 403}], "groups_omitted": 0, "selected_count": 3}

    assert "6 — проверка не сошлась, их починка не трогает. " in rc.question(document, failed=9, total=9, repair="R", close="F", rest={"check": 6})["text"]


def test_the_report_counts_a_failure_of_a_silent_stand_as_the_stand_and_not_as_what_the_class_says() -> None:
    from tools import run_report

    rows = [{"file": "A.java", "method": f"m{n}", "ref": "TC-1"} for n in range(3)]
    execution = {"failed_methods": [{"nodeid": f"F::S{n}", "failure_class": "setup", "failure_type": "java.net.SocketTimeoutException" if n else "com.x.SetupFailed",
                                     "message": "Read timed out"} for n in range(3)]}

    _classed, kinds = run_report._failure_kinds(rows, execution, None)

    assert kinds == {"failure_kinds": {"setup": 1, "stand": 2}}  # counted over the receipt, by the type of each failure


def test_the_words_of_the_first_line_and_of_the_findings_for_a_stand_that_did_not_answer() -> None:
    from tools.run_outcome import kinds_clause
    from tools.run_report import _FINDING_KINDS

    assert "3 — стенд не ответил (нет соединения или таймаут)" in kinds_clause({"stand": 3, "check": 2})
    assert _FINDING_KINDS["stand"] == "стенд не ответил" and "стенд" not in kinds_clause({"check": 2})


def test_ingest_counts_a_failure_of_a_silent_stand_as_the_stand() -> None:
    from tools import exec_commands

    methods = [_failure("setup", "com.x.SetupFailed"), _failure("setup", "java.net.SocketTimeoutException"), _failure("test_code", "java.net.ConnectException")]

    assert exec_commands._failure_classes({"failed_methods": methods}) == {"failure_classes": {"setup": 1, "stand": 2}}


# ---- the rest of the table (N8-N14) -----------------------------------------------------------------------------------------------------------

def test_the_question_counts_the_tests_of_the_groups_that_did_not_go_into_the_input() -> None:
    document = {"groups": [{"class": "setup", "count": 53, "message": "", "answer_code": 403}], "groups_omitted": 10, "selected_count": 93}  # ten groups hold the other 40 tests

    asked = rc.question(document, failed=93, total=93, repair="R", close="F")

    assert asked["causes"] == ["сервер ответил 403 на подготовке (53)", "и ещё 40 тестов в группах, которые не вошли во вход починки"]


def test_a_single_group_that_did_not_go_into_the_input_is_said_too() -> None:
    document = {"groups": [{"class": "setup", "count": 7, "message": "", "answer_code": 403}], "groups_omitted": 1, "selected_count": 10}

    assert rc.question(document, failed=10, total=10, repair="R", close="F")["causes"][-1] == "и ещё 3 теста в группах, которые не вошли во вход починки"


def test_nothing_is_said_of_the_input_where_every_group_went_into_it() -> None:
    document = {"groups": [{"class": "setup", "count": 7, "message": "", "answer_code": 403}], "groups_omitted": 0, "selected_count": 7}

    assert rc.question(document, failed=7, total=7, repair="R", close="F")["causes"] == ["сервер ответил 403 на подготовке (7)"]


def test_the_state_counts_the_refusals_of_each_stage_and_says_it(monkeypatch: pytest.MonkeyPatch) -> None:
    _journal(monkeypatch, {}, asked=(rc.GENERATOR_STAGE,), refused=(rc.GENERATOR_STAGE, rc.GENERATOR_STAGE))

    state = rc.repair_state("root", "A")

    assert state["generator"] == "спросили" and state["refused"] == {"generator": 2, "reviewer": 0}
    assert "правщик запрошен, ответа нет (ответов отклонено: 2)" in rc.state_text(state)


def test_the_report_says_that_the_repairer_was_asked_and_gave_no_answer_that_was_taken() -> None:
    found = {"state": {"generator": "спросили", "reviewer": "не просили", "files": 0, "verdict": None, "disagree": [], "refused": {"generator": 2, "reviewer": 0}}, "verdicts": [],
             "files": [], "shared": [], "self": None}

    text = _text(found)

    assert "правщик запрошен, ответа, который можно принять, нет (отклонено ответов: 2)" in text and "правка не предложена" in text


def test_a_repair_that_was_never_asked_for_says_nothing_in_the_report() -> None:
    found = {"state": {"generator": "не просили", "reviewer": "не просили", "files": 0, "verdict": None, "disagree": [], "refused": {"generator": 0, "reviewer": 0}}, "verdicts": [],
             "files": [], "shared": [], "self": None}

    assert _text(found) == ""


def test_the_refusal_of_a_short_quotation_says_how_short_a_quotation_may_not_be() -> None:
    from tools import fixes

    assert f"не короче {rc.MIN_QUOTE}" in fixes.FIXES["REPAIR_VERDICT_QUOTE"]


def test_a_name_of_a_test_longer_than_the_limit_is_cut_and_the_input_is_still_an_input() -> None:
    name = "OwnersTest." + "t" * 400
    rows = [{"nodeid": "f::1", "failure_class": "setup", "failure_type": "SetupFailed", "message": "x", "place": "A.java:1"}]

    document = rc.repair_input(rows, names={"f::1": name}, cases={"f::1": ["TC-1"]}, clean=lambda text: text, execution_receipt_digest=DIGEST)

    assert rc.input_problem(document) is None and all(len(item) <= 200 for item in document["selected"]) and len(document["groups"][0]["tests"][0]) <= 300


def test_the_tests_of_nested_classes_are_counted_by_their_names() -> None:
    names = {"f::1": "A$Create.ok", "f::2": "A.plain", "f::3": "B$C$D.deep"}
    rows = [{"nodeid": key, "failure_class": "setup", "failure_type": "SetupFailed", "message": "x", "place": "A.java:1"} for key in names]

    assert rc.nested_tests(rows, names) == 2


def test_the_question_says_in_words_that_a_test_of_a_nested_class_is_not_mended() -> None:
    document = {"groups": [{"class": "setup", "count": 3, "message": "", "answer_code": 403}], "groups_omitted": 0, "selected_count": 3}

    asked = rc.question(document, failed=3, total=3, repair="R", close="F", nested=2)["text"]

    assert "2 из них — во вложенных классах (@Nested)" in asked and "охранник" in asked
    assert "@Nested" not in rc.question(document, failed=3, total=3, repair="R", close="F")["text"]


def test_the_answer_of_the_reviewer_is_refused_where_it_gives_no_decision_on_a_group_of_the_code_of_a_test_that_has_a_verdict(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from pathlib import Path

    from tools import run_receipts

    monkeypatch.setattr(run_receipts, "read_attempt_receipt", lambda *_args: {"record": {"payload": DOCUMENT}})
    monkeypatch.setattr(rc, "answer_of", lambda root, attempt: {"verdicts": [{"group": "G1", "side": "test"}, {"group": "G2", "side": "application"}]})
    value = {"artifacts": {"repair_review": {"verdict": "ПРИНЯТЬ", "group_reviews": [{"group": "G1", "agree": True, "reason": "r"}]}}}

    rows = rc.review_answer_rows(Path(tmp_path), Path(tmp_path), "A", value)

    assert [(row["code"], row["path"]) for row in rows if row["code"] == "REPAIR_REVIEW_MISSING"] != [] and "G2" in " ".join(row["message"] for row in rows)
