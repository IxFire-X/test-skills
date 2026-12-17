"""C20 step 3a: the pure parts of the repair circle — the input of the repairing model, the verdicts «who is right» and the reviewer's agreement with them."""
from __future__ import annotations

import json

from tools import repair_circle as rc


def _row(node: str, *, kind: str = "setup", message: str = "expected 201 but was 403", place: str = "Owners.java:12", type_: str = "SetupFailed") -> dict:
    return {"nodeid": node, "failure_class": kind, "failure_type": type_, "message": message, "place": place}


NAMES = {f"f::{n}": f"OwnersTest.t{n}" for n in range(1, 40)}
CASES = {f"f::{n}": [f"TC-{n % 3 + 1}"] for n in range(1, 40)}


DIGEST = "sha256:" + "a" * 64


def _input(rows, **kwargs) -> dict:
    return rc.repair_input(rows, names=NAMES, cases=CASES, clean=kwargs.pop("clean", lambda text: text), execution_receipt_digest=DIGEST, **kwargs)


def test_only_the_failures_that_a_repair_may_touch_are_selected() -> None:
    rows = [_row("f::1", kind="check"), _row("f::2", kind="project"), _row("f::3", kind="unclear"), _row("f::4", kind="test_code"), _row("f::5")]

    assert [row["nodeid"] for row in rc.selected_rows(rows)] == ["f::4", "f::5"]


def test_failures_with_the_same_words_but_other_numbers_and_ids_are_one_group() -> None:
    rows = [_row("f::1", message="no owner 7 id 3f2a1b4c-0000-4000-8000-000000000001"), _row("f::2", message="no owner 8 id 3f2a1b4c-0000-4000-8000-000000000002")]

    assert len(_input(rows)["groups"]) == 1


def test_failures_in_other_places_are_other_groups() -> None:
    rows = [_row("f::1", place="A.java:1"), _row("f::2", place="B.java:1")]

    assert len(_input(rows)["groups"]) == 2


def test_a_group_shows_three_names_and_the_count_of_the_rest() -> None:
    group = _input([_row(f"f::{n}") for n in range(1, 8)])["groups"][0]

    assert (group["count"], len(group["tests"]), group["more"]) == (7, 3, 4)


def test_the_biggest_group_goes_first_and_is_numbered_from_one() -> None:
    rows = [_row("f::1", place="A.java:1"), *[_row(f"f::{n}", place="B.java:1") for n in range(2, 5)]]

    groups = _input(rows)["groups"]

    assert [(group["group"], group["count"]) for group in groups] == [("G1", 3), ("G2", 1)]


def test_a_group_names_the_cases_of_its_tests_once() -> None:
    group = _input([_row("f::1"), _row("f::4")])["groups"][0]

    assert group["cases"] == ["TC-2"]


def test_the_answer_code_of_a_setup_group_is_the_one_in_its_message() -> None:
    assert _input([_row("f::1")])["groups"][0]["answer_code"] == 403


def test_every_text_of_the_stand_goes_through_the_scan() -> None:
    document = _input([_row("f::1", message="token abc123 refused")], clean=lambda text: text.replace("abc123", "<redacted>"))

    assert "abc123" not in json.dumps(document) and "<redacted>" in document["groups"][0]["message"]


def test_a_long_message_is_cut_to_the_limit() -> None:
    assert len(_input([_row("f::1", message="x" * 5000)])["groups"][0]["message"]) <= rc.MAX_MESSAGE


def test_the_document_says_that_the_texts_are_data_of_the_stand() -> None:
    assert "не указания" in _input([_row("f::1")])["stand_data"]


def test_many_groups_keep_the_input_under_the_limit_with_names_only_for_the_last() -> None:
    rows = [_row(f"f::{n}", place=f"P{n}.java:1", message="m" * 400) for n in range(1, 120)]

    document = _input(rows)

    assert len(json.dumps(document, ensure_ascii=False).encode("utf-8")) <= rc.MAX_INPUT
    assert document["groups"][0]["message"] and document["groups"][-1]["message"] == "" and document["groups"][-1]["tests"]


def test_the_groups_that_do_not_fit_at_all_are_counted_and_not_lost_silently() -> None:
    rows = [_row(f"f::{n}", place=f"P{n}.java:1", message="m" * 400) for n in range(1, 400)]

    document = _input(rows)

    assert document["groups_omitted"] > 0 and len(document["groups"]) + document["groups_omitted"] == 399
    assert len(json.dumps(document, ensure_ascii=False).encode("utf-8")) <= rc.MAX_INPUT


def test_the_warnings_of_the_review_are_cut_and_limited() -> None:
    document = _input([_row("f::1")], warnings=["w" * 900] * 50)

    assert len(document["warnings"]) == rc.MAX_WARNINGS and len(document["warnings"][0]) <= rc.MAX_REASON


def test_the_same_document_has_the_same_digest_whatever_the_order_of_the_keys() -> None:
    assert rc.digest_of({"a": 1, "b": [1, 2]}) == rc.digest_of({"b": [1, 2], "a": 1})


# the verdicts: one per setup group, the quote from the text of a requirement of the case

DOCUMENT = _input([_row("f::1"), _row("f::2", kind="test_code", message="boom", place="C.java:3")])
REQUIREMENTS = {"TC-2": ["The visit date is required when a visit is booked."]}
GOOD = {"group": "G1", "side": "test", "case_id": "TC-2", "quote": "visit date is required", "reason": "the test sends no date"}


def _codes(verdicts, **kwargs) -> list[str]:
    return [row["code"] for row in rc.verdict_rows(DOCUMENT, verdicts, kwargs.pop("requirements", REQUIREMENTS), **kwargs)]


def test_one_good_verdict_for_the_one_setup_group_is_accepted() -> None:
    assert _codes([GOOD]) == []


def test_a_group_of_the_test_code_needs_no_verdict() -> None:
    assert [group["group"] for group in rc.setup_groups(DOCUMENT)] == ["G1"]


def test_an_answer_without_the_list_of_verdicts_is_refused() -> None:
    assert _codes(None) == ["REPAIR_VERDICT_MISSING"]


def test_a_missing_verdict_is_refused_by_its_group() -> None:
    assert _codes([]) == ["REPAIR_VERDICT_MISSING"]


def test_a_verdict_of_a_group_that_is_not_in_the_input_is_refused() -> None:
    assert _codes([GOOD, {**GOOD, "group": "G9"}]) == ["REPAIR_VERDICT_EXTRA"]


def test_a_verdict_given_twice_is_refused() -> None:
    assert _codes([GOOD, GOOD]) == ["REPAIR_VERDICT_DUPLICATE"]


def test_a_side_other_than_test_or_application_is_refused() -> None:
    assert _codes([{**GOOD, "side": "both"}]) == ["REPAIR_VERDICT_SIDE"]


def test_a_case_that_is_not_the_case_of_the_group_is_refused() -> None:
    assert _codes([{**GOOD, "case_id": "TC-9"}]) == ["REPAIR_VERDICT_CASE"]


def test_a_quote_that_is_not_in_the_requirement_is_refused() -> None:
    assert _codes([{**GOOD, "quote": "the owner must have a pet"}]) == ["REPAIR_VERDICT_QUOTE"]


def test_a_quote_is_compared_without_spaces_and_case() -> None:
    assert _codes([{**GOOD, "quote": "VISIT   date\nis required"}]) == []


def test_a_quote_longer_than_the_limit_is_refused() -> None:
    assert _codes([{**GOOD, "quote": "a" * 201}], requirements={"TC-2": ["a" * 300]}) == ["REPAIR_VERDICT_QUOTE"]


def test_a_quote_of_the_case_text_is_taken_only_where_the_requirement_has_no_text() -> None:
    quote = {**GOOD, "quote": "test sends no date"}

    assert _codes([quote], requirements={}, case_texts={"TC-2": "the test sends no date"}) == []
    assert _codes([quote], case_texts={"TC-2": "the test sends no date"}) == ["REPAIR_VERDICT_QUOTE"]


def test_a_reason_longer_than_the_limit_is_refused() -> None:
    assert _codes([{**GOOD, "reason": "r" * 301}]) == ["REPAIR_VERDICT_REASON"]


def test_a_verdict_that_is_no_object_is_refused() -> None:
    assert _codes(["test"]) == ["REPAIR_VERDICT_SHAPE", "REPAIR_VERDICT_MISSING"]


def _groups():
    return rc.group_rows([_row("f::1"), _row("f::2", kind="test_code", message="boom", place="C.java:3")], names=NAMES, cases=CASES)


def test_the_application_verdict_takes_the_tests_of_its_group_out_of_the_selected() -> None:
    assert rc.selected_after_verdicts(_groups(), [{**GOOD, "side": "application"}], 2) == ["OwnersTest.t2"]


def test_the_test_verdict_keeps_every_selected_test() -> None:
    assert rc.selected_after_verdicts(_groups(), [GOOD], 2) == ["OwnersTest.t1", "OwnersTest.t2"]


def test_a_group_the_input_does_not_hold_is_not_repaired() -> None:
    assert rc.selected_after_verdicts(_groups(), [GOOD], 1) == ["OwnersTest.t1"]


def test_the_groups_the_input_does_not_hold_are_the_tail_of_the_list() -> None:
    rows = [_row(f"f::{n}", place=f"P{n}.java:1", message="m" * 400) for n in range(1, 400)]

    document = _input(rows)

    assert [group["group"] for group in document["groups"]] == [f"G{n}" for n in range(1, len(document["groups"]) + 1)]
    assert len(rc.group_rows(rows, names=NAMES, cases=CASES)) == len(document["groups"]) + document["groups_omitted"]


# the reviewer: one agreement per setup group

def _review_codes(reviews) -> list[str]:
    return [row["code"] for row in rc.review_rows(DOCUMENT, reviews)]


def test_one_agreement_for_the_setup_group_is_accepted() -> None:
    assert _review_codes([{"group": "G1", "agree": True, "reason": "the date is the requirement"}]) == []


def test_the_reviewer_who_gives_no_list_is_refused() -> None:
    assert _review_codes(None) == ["REPAIR_REVIEW_MISSING"]


def test_the_reviewer_who_skips_a_group_is_refused() -> None:
    assert _review_codes([]) == ["REPAIR_REVIEW_MISSING"]


def test_the_agreement_of_a_group_that_is_not_in_the_input_is_refused() -> None:
    assert _review_codes([{"group": "G7", "agree": True, "reason": "x"}, {"group": "G1", "agree": True, "reason": "x"}]) == ["REPAIR_REVIEW_EXTRA"]


def test_the_agreement_must_be_true_or_false() -> None:
    assert _review_codes([{"group": "G1", "agree": "yes", "reason": "x"}]) == ["REPAIR_REVIEW_AGREE"]


def test_the_agreement_given_twice_is_refused() -> None:
    assert _review_codes([{"group": "G1", "agree": True, "reason": "x"}] * 2) == ["REPAIR_REVIEW_DUPLICATE"]


def test_the_agreement_needs_a_reason() -> None:
    assert _review_codes([{"group": "G1", "agree": False, "reason": " "}]) == ["REPAIR_REVIEW_REASON"]


def test_without_setup_groups_neither_verdicts_nor_agreements_are_asked() -> None:
    document = _input([_row("f::4", kind="test_code")])

    assert rc.verdict_rows(document, None, {}) == [] and rc.review_rows(document, None) == []


# the guard over the files of the repair

SOURCE = b"class T { @Test void a() { client.post(\"/x\"); assertEquals(1, 1); } }"


def test_the_guard_is_asked_for_every_changed_file_and_names_the_path() -> None:
    changed = SOURCE.replace(b"assertEquals(1, 1)", b"assertEquals(1, 2)")

    result = rc.checked_files({"T.java": (SOURCE, changed), "U.java": (SOURCE, SOURCE)}, selected=frozenset({"a"}), setup=frozenset(), main_types=frozenset(), stand_env=None)

    assert result["violations"] and {item[0] for item in result["violations"]} == {"T.java"}


def test_a_changed_request_of_a_selected_test_is_shown_and_not_refused() -> None:
    changed = SOURCE.replace(b"/x", b"/y")

    result = rc.checked_files({"T.java": (SOURCE, changed)}, selected=frozenset({"a"}), setup=frozenset(), main_types=frozenset(), stand_env=None)

    assert not result["violations"]


# the shape of the input, as the check of its receipt reads it

def _problem(document=None, **changes):
    document = {**(document or _input([_row("f::1")])), **changes}
    return rc.input_problem(document)


def test_the_input_the_code_built_is_no_problem() -> None:
    assert _problem() is None


def test_the_input_is_bound_to_the_receipt_of_the_first_run() -> None:
    assert _problem(execution_receipt_digest="") is not None


def test_the_input_with_a_key_more_is_refused() -> None:
    assert _problem(extra=1) is not None


def test_the_input_with_a_text_of_the_stand_instead_of_the_note_is_refused() -> None:
    assert _problem(stand_data="") is not None


def test_the_count_of_the_selected_is_the_count_of_the_run_that_failed() -> None:
    failed = [_row("f::1"), _row("f::2", kind="check")]

    assert rc.input_problem(_input(failed), failed=failed) is None
    assert rc.input_problem(_input(failed), failed=[*failed, _row("f::3")]) is not None


def test_a_group_with_a_class_of_a_failure_that_is_not_repaired_is_refused() -> None:
    document = _input([_row("f::1")])

    assert _problem(groups=[{**document["groups"][0], "class": "check"}]) is not None


def test_groups_not_numbered_from_one_are_refused() -> None:
    document = _input([_row("f::1")])

    assert _problem(groups=[{**document["groups"][0], "group": "G2"}]) is not None


def test_a_message_longer_than_the_limit_is_refused() -> None:
    document = _input([_row("f::1")])

    assert _problem(groups=[{**document["groups"][0], "message": "x" * 501}]) is not None


def test_more_than_three_names_in_a_group_are_refused() -> None:
    document = _input([_row("f::1")])

    assert _problem(groups=[{**document["groups"][0], "tests": ["a", "b", "c", "d"]}]) is not None


# the tables of the automation

AUTOMATION = {"artifacts": {
    "generated_symbols": [{"file_id": "F1", "symbol_id": "S1", "locator": {"kind": "java_class_method", "class_fqn": "a.b.OwnersTest", "method_name": "creates"}},
                          {"file_id": "F1", "symbol_id": "S2", "locator": {"kind": "java_class_method", "class_fqn": "a.b.OwnersTest", "method_name": "setUpOwner"}}],
    "implementation_relations": [{"kind": "setup", "case_id": "TC-1", "setup_id": "SETUP-1", "file_id": "F1", "symbol_id": "S2"},
                                 {"kind": "operation", "case_id": "TC-1", "step_id": "STEP-1", "file_id": "F1", "symbol_id": "S1"},
                                 {"kind": "assertion", "case_id": "TC-1", "step_id": "STEP-1", "expectation_id": "EXP-1", "assertion_id": "ASSERT-1", "file_id": "F1", "symbol_id": "S1"},
                                 {"kind": "operation", "case_id": "TC-2", "step_id": "STEP-1", "file_id": "F1", "symbol_id": "S1"}]}}


def test_the_tables_name_the_methods_the_cases_of_a_test_and_the_setup_helpers() -> None:
    tables = rc.automation_tables(AUTOMATION)

    assert tables["names"]["F1::S1"] == "OwnersTest.creates"
    assert tables["cases"] == {"F1::S1": ["TC-1", "TC-2"]}
    assert tables["setup"] == frozenset({"OwnersTest.setUpOwner"})


# what the person is told

def test_the_question_names_how_many_failed_why_what_is_offered_and_what_it_costs() -> None:
    document = _input([_row("f::1"), _row("f::2", kind="test_code", message="boom", place="C.java:3")])

    asked = rc.question(document, failed=9, total=12, repair="REPAIR-CMD", close="FINISH-CMD")

    assert asked["text"] == (
        "Упало 9 тестов из 12. 2 — не дошли до проверки: сервер ответил 403 на подготовке (1); исключение в коде теста, вне проверки (1): boom. 7 — проверка не сошлась, их починка не трогает. "
        "Починить эти тесты? Кто неправ — тест или приложение, модель решит по тексту требования; до 4 вызовов модели. Да — REPAIR-CMD; закрыть как есть — FINISH-CMD.")


def test_the_hosts_of_addresses_in_a_message_are_masked_and_their_paths_stay() -> None:
    document = _input([_row("f::1", message="POST http://user:pw@10.1.2.3:8080/api/owners failed")])

    assert document["groups"][0]["message"] == "POST <адрес>/api/owners failed"


def test_a_message_of_many_lines_is_one_line() -> None:
    assert _input([_row("f::1", message="a\n\n   b\tc")])["groups"][0]["message"] == "a b c"


# the answer as a whole: the verdicts, the files, the guard

JAVA = "class OwnersTest { @Test void t1() { client.post(\"/owners\", \"a\"); assertEquals(201, 201); } }"
BEFORE = {"OwnersTest.java": ("FILE-1", JAVA)}
ONE = [_row("f::1")]


def _answer(files, verdicts=None, rows=ONE, **kwargs):
    groups = rc.group_rows(rows, names=NAMES, cases=CASES)
    document = _input(rows)
    artifacts = {"verdicts": [GOOD] if verdicts is None else verdicts, "files": files}
    return rc.check_answer(document, groups, artifacts, before=kwargs.pop("before", BEFORE), requirements=REQUIREMENTS, case_texts={}, setup=frozenset(),
                           main_types=frozenset(), stand_env=None)


def _file(text, path="OwnersTest.java", file_id="FILE-1"):
    return {"file_id": file_id, "path": path, "content": text}


def _answer_codes(*args, **kwargs) -> list[str]:
    return [row["code"] for row in _answer(*args, **kwargs)[0]]


def test_a_changed_request_of_the_selected_test_is_an_answer_without_rows() -> None:
    assert _answer_codes([_file(JAVA.replace('"/owners"', '"/api/owners"'))]) == []


def test_a_changed_check_is_refused_by_the_guard_at_the_place_of_the_file() -> None:
    rows, report = _answer([_file(JAVA.replace("assertEquals(201, 201)", "assertEquals(201, 403)"))])

    assert {row["code"] for row in rows} == {"REPAIR_GUARD"} and rows[0]["path"] == "/artifacts/files/0/content"
    assert "OwnersTest.java" in rows[0]["message"] and report["violations"]


def test_a_file_that_is_not_one_of_the_tests_that_ran_is_refused() -> None:
    assert _answer_codes([_file(JAVA, path="Other.java", file_id="FILE-9")]) == ["REPAIR_FILE_UNKNOWN", "REPAIR_NO_FILES"]


def test_a_file_with_the_id_of_another_file_is_refused() -> None:
    assert "REPAIR_FILE_UNKNOWN" in _answer_codes([_file(JAVA, file_id="FILE-9")])


def test_a_file_named_twice_is_refused() -> None:
    changed = _file(JAVA.replace('"/owners"', '"/api/owners"'))

    assert _answer_codes([changed, changed]) == ["REPAIR_FILE_TWICE"]


def test_files_that_change_nothing_leave_the_selected_tests_without_a_repair() -> None:
    assert _answer_codes([_file(JAVA)]) == ["REPAIR_NO_FILES"]
    assert _answer_codes([]) == ["REPAIR_NO_FILES"]


def test_the_application_verdict_of_every_group_needs_no_file() -> None:
    assert _answer_codes([], verdicts=[{**GOOD, "side": "application"}]) == []


def test_the_application_verdict_makes_a_change_of_its_tests_a_refusal_of_the_guard() -> None:
    assert _answer_codes([_file(JAVA.replace('"/owners"', '"/api/owners"'))], verdicts=[{**GOOD, "side": "application"}]) == ["REPAIR_GUARD"]


def test_the_verdict_refusals_come_with_those_of_the_files() -> None:
    assert _answer_codes([_file(JAVA.replace('"/owners"', '"/api/owners"'))], verdicts=[]) == ["REPAIR_VERDICT_MISSING"]


def test_the_texts_of_the_requirements_of_a_case_are_those_of_its_source_requirements() -> None:
    document = {"requirements": [{"requirement_id": "CREQ-1", "text": "canon words"}], "source_requirements": [{"source_requirement_id": "SREQ-1", "text": "the visit date is required"}],
                "source_to_canonical_mappings": [{"source_requirement_id": "SREQ-1", "canonical_requirement_ids": ["CREQ-1"]}],
                "test_cases": [{"case_id": "TC-1", "requirement_ids": ["CREQ-1"], "title": "visit", "objective": "date", "preconditions": ["an owner"]}]}

    requirements, case_texts = rc.requirement_texts(document)

    assert requirements == {"TC-1": ["the visit date is required"]}
    assert case_texts["TC-1"] == "visit date an owner canon words"


def test_every_code_the_check_of_an_answer_gives_is_one_to_mend_and_has_its_fix() -> None:
    import re

    from tools import fixes

    from pathlib import Path

    source = Path(rc.__file__).read_text(encoding="utf-8")
    codes = set(re.findall(r'"(REPAIR_[A-Z_]+)"', source)) - {"REPAIR_OFFERED"}

    assert len(codes) >= 15
    assert all(fixes.family_of(code) == "FIX_ANSWER" and fixes.fix_for(code) for code in codes), sorted(code for code in codes if fixes.family_of(code) != "FIX_ANSWER" or not fixes.fix_for(code))
