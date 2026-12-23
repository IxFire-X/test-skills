"""v0.8 failure groups (handoff/v08/failure-groups-design.md): the failed methods of the findings grouped by cause.

The text of a failure keeps the lines of its first check («expected: 201 but was: 403»); the causes are the code of the answer, the
class of an error, a text without the literals of the test data (the report leaves the company) or «no text»; the line «one cause» of
«Итог» stands on a code or a class only.  The lines for the tester (4.1–4.5 of the design) are approved by the user (26.11) and pinned
at the end; the mark of 4.4 is pinned in test_quarantine."""
from __future__ import annotations

import difflib
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tests.test_quarantine import THREE_FUNCTIONS, _fail
from tests.test_run_report import _finished_run
from tools.automation_validation import automation_sha256
from tools.finalize_attempt import decide_dispositions
from tools.pilot_state import closure_cache
from tools.quarantine import failure_cause, failure_groups, failure_line, failure_texts, one_cause, status_checks
from tools.run_report import _acceptance_lines, _cause_lines, build_report, render_markdown
from tools.run_tests import _failure_message

pytestmark = pytest.mark.contract
STATUS_CHECK = {"ASSERT-1": True}  # the check ASSERT-1 of the canon reads the code of the answer
R6 = "[ASSERT-1] expected: 201 but was: 403"  # AssertJ as(…) leaves the label only, no word of the status


def _row(method: str, text: str, kind: str = "assertion_failed") -> dict:
    return {"file": "src/test/java/ApiTest.java", "method": method, "ref": "ASSERT-1", "kind": kind, "message": text}


def _grouped(*texts: str, kind: str = "assertion_failed", checks: dict | None = None) -> list[dict]:
    """Groups of methods m0, m1, … whose texts before the note are *texts*."""
    rows = [_row(f"m{index}", "", kind) for index in range(len(texts))]
    return failure_groups(rows, {(row["file"], row["method"]): text for row, text in zip(rows, texts)}, checks)


def test_status_groups_by_actual_code() -> None:
    groups = _grouped("[ASSERT-1] expected: 200 but was: 403", "[ASSERT-2] expected: 201 but was: 403", "[ASSERT-3] expected: 404 but was: 500",
                      checks=STATUS_CHECK)
    assert [(group["rule"], group["count"], group["methods"]) for group in groups] == [("status", 2, ["m0", "m1"]), ("status", 1, ["m2"])]
    assert "403" in groups[0]["cause"] and "500" in groups[1]["cause"]


def test_status_of_mockmvc_restassured_and_pytest() -> None:
    for text in ("Status expected:<201> but was:<403>", "1 expectation failed. Expected status code <201> but was <403>.",
                 "ASSERT-1 assert 403 == 201 +  where 403 = <Response [403]>.status_code"):
        assert failure_cause("assertion_failed", text, True) == ("status", "403", "201"), text


def test_without_canon_three_digits_without_a_word_of_the_status_are_no_status() -> None:
    assert failure_cause("assertion_failed", R6, True)[0] == "text"


def _canon(actual: dict) -> dict:
    assertion = {"assertion_id": "ASSERT-1", "actual": actual}
    return {"test_cases": [{"steps": [{"expectations": [{"assertions": [assertion]}]}]}]}


def _cause_by_canon(actual: dict) -> str:
    return failure_groups([_row("m0", "")], {(_row("m0", "")["file"], "m0"): R6}, status_checks(_canon(actual)))[0]["rule"]


def test_an_http_status_check_of_the_canon_is_a_status() -> None:
    assert _cause_by_canon({"kind": "http_status"}) == "status"


def test_a_project_result_named_status_is_a_status() -> None:  # R5–R8 read the code so: {"kind": "project_result", "name": "status"}
    assert _cause_by_canon({"kind": "project_result", "name": "status"}) == "status"


def test_the_same_numbers_of_another_check_are_no_status() -> None:
    assert _cause_by_canon({"kind": "project_result", "name": "ownerCount"}) == "text"


def test_error_groups_by_exception_class() -> None:
    [group] = _grouped("Request processing failed: org.springframework.dao.DataIntegrityViolationException: could not execute", kind="error")
    assert group["rule"] == "exception" and "DataIntegrityViolationException" in group["cause"]


def test_a_label_alone_joins_the_lines_of_its_check() -> None:
    item = ET.fromstring('<testcase name="t"><failure message="[ASSERT-1] &#10;expected: 201&#10; but was: 403"/></testcase>')
    assert failure_groups([_row("m0", "")], {(_row("m0", "")["file"], "m0"): _failure_message(item)}, STATUS_CHECK)[0]["rule"] == "status"


def test_text_drops_literals() -> None:
    [group] = _grouped('[ASSERT-1] expected: "jake_1" but was: null', '[ASSERT-2] expected: "anna_2" but was: null')
    assert group["rule"] == "text" and group["count"] == 2 and "jake" not in group["cause"]


def test_junit_and_pytest_literals_are_dropped_too() -> None:
    assert "jake" not in failure_cause("assertion_failed", "expected: <jake> but was: <null>", True)[1]
    assert "jake" not in failure_cause("assertion_failed", "assert 'jake' == 'anna'", True)[1]


def test_a_date_literal_stays_a_date() -> None:
    [group] = _grouped('expected: "2019-03-04" but was: "2019-03-03"', 'expected: "2021-02-03" but was: "2021-02-02"')
    assert group["count"] == 2 and "<дата>" in group["cause"] and "2019" not in group["cause"]


def test_the_place_of_the_check_is_cut() -> None:
    [group] = _grouped("json can not be null at ApiTest.a(ApiTest.java:10)", "json can not be null at ApiTest.b(ApiTest.java:20)")
    assert group["count"] == 2 and " at " not in group["cause"]


def test_a_text_of_many_lines_gives_its_first_line() -> None:
    text = "expected: <2> but was: <3>\n\tat org.example.OwnerTest.findsOwner"
    assert failure_cause("assertion_failed", text, True) == ("text", "expected: <…> but was: <…>", None)


# the body of an answer with «[]» inside the label: «[ASSERT-1: 500 {"errors":[]}]» — the label ends at the matching bracket, not the first one
BRACKET_BODY = '[ASSERT-B1-018-01-1-1: 500 {"title":"x","errors":[]}] \nexpected: 400\n but was: 500'


def test_a_label_with_brackets_in_its_body_joins_the_lines_of_its_check() -> None:
    assert failure_line(BRACKET_BODY).endswith("expected: 400 but was: 500")


def test_a_label_with_brackets_in_its_body_gives_the_code() -> None:
    assert failure_cause("failure", failure_line(BRACKET_BODY), True, True) == ("status", "500", "400")


def test_a_label_with_brackets_in_its_body_is_cut_from_the_text_of_a_cause() -> None:
    text = '[ASSERT-1: {"errors":[]}] expected: "a" but was: "b"'
    assert failure_cause("assertion_failed", text, True) == ("text", 'expected: "…" but was: "…"', None)


def test_a_label_with_unbalanced_brackets_keeps_the_old_reading() -> None:
    assert failure_line('[ASSERT-1: {"a":[}] \nexpected: 400\n but was: 500').endswith("expected: 400 but was: 500")


def test_old_head_is_unknown() -> None:
    assert failure_cause("assertion_failed", "Multiple Failures (2 failures)", True)[0] == "unknown"
    assert failure_cause("assertion_failed", "Multiple Failures _2 failures_", False)[0] == "unknown"


def test_a_note_without_its_text_gives_no_text() -> None:
    [group] = failure_groups([_row("m0", "expected: _jake_1_ but was: null")])
    assert group["rule"] == "unknown" and "jake" not in group["cause"]


def test_a_note_without_its_text_still_gives_the_code() -> None:
    [group] = failure_groups([_row("m0", "expected: 201 but was: 403")], checks=STATUS_CHECK)
    assert group["rule"] == "status"


def test_six_of_eight_by_code_is_one_cause() -> None:
    groups = _grouped(*["expected: 201 but was: 403"] * 6, "boom", "bang", checks=STATUS_CHECK)
    assert one_cause(groups, 8)["count"] == 6


def test_a_text_or_no_text_is_never_one_cause() -> None:
    assert one_cause(_grouped(*['expected: "a" but was: "b"'] * 6, "boom", "bang"), 8) is None
    assert one_cause(_grouped(*["Multiple Failures (2 failures)"] * 6, "boom", "bang"), 8) is None


def test_four_by_code_is_not_one_cause() -> None:
    assert one_cause(_grouped(*["expected: 201 but was: 403"] * 4, checks=STATUS_CHECK), 4) is None


def test_the_frame_after_a_check_is_not_in_the_line() -> None:
    text = "Multiple Failures (2 failures)\n-- failure 1 --\n[ASSERT-1] \nexpected: 1\n but was: 2\nat ApiTest.a(ApiTest.java:10)\n-- failure 2 --"
    assert failure_line(text) == "[ASSERT-1] expected: 1 but was: 2"


def _automation() -> dict:
    return {"artifacts": {"generated_files": [{"file_id": "FILE-1", "path": "src/test/java/ApiTest.java"}],
                          "generated_symbols": [{"file_id": "FILE-1", "symbol_id": "SYMBOL-1",
                                                 "locator": {"kind": "java_class_method", "class_fqn": "p.ApiTest", "method_name": "a"}}]}}


def test_failure_texts_ties_the_text_to_the_method() -> None:
    execution = {"automation_sha256": automation_sha256(_automation()), "failed_methods": [{"nodeid": "FILE-1::SYMBOL-1", "message": 'expected: "x" but was: "y"'}]}
    assert failure_texts(execution, _automation()) == {("src/test/java/ApiTest.java", "ApiTest.a"): 'expected: "x" but was: "y"'}


def test_failure_texts_of_another_automation_are_none() -> None:
    execution = {"automation_sha256": "sha256:" + "0" * 64, "failed_methods": [{"nodeid": "FILE-1::SYMBOL-1", "message": "boom"}]}
    assert failure_texts(execution, _automation()) == {}


# --- the lines for the tester, approved by the user on 26.11 (4.1–4.3, 4.5 of handoff/v08/failure-groups-design.md) ----------------

def _report(groups: list[dict], failed: int) -> dict:
    """The fields of a report that the lines of the causes read; the rest as an empty report has them."""
    rows = [{"file": "src/test/java/ApiTest.java", "method": f"m{index}", "ref": "ASSERT-1", "kind": "assertion_failed"} for index in range(failed)]
    return {"failure_groups": groups, "quarantine": rows}


def test_the_words_of_a_status_and_of_an_exception() -> None:
    groups = _grouped(*["expected: 200 but was: 403"] * 2, "expected: 201 but was: 403", checks=STATUS_CHECK)
    groups += _grouped("boom: java.lang.IllegalStateException: x", kind="error")
    assert [group["cause"] for group in groups] == ["ответ 403 вместо ожидаемого 200 (2), 201 (1)", "исключение IllegalStateException"]


def test_the_words_of_no_text() -> None:
    cause = failure_groups([_row("m0", "Multiple Failures _2 failures_")])[0]["cause"]
    assert cause == "текст падения не сохранён (прогон старой версии пакета или проверка без текста)"


def test_the_block_of_the_causes() -> None:
    groups = _grouped(*["expected: 201 but was: 403"] * 5, checks=STATUS_CHECK)
    assert _cause_lines(_report(groups, 5)) == ["Причины:", "- 5 — ответ 403 вместо ожидаемого 201 (5); тесты: m0, m1, m2 и ещё 2", ""]


def test_the_summary_tells_the_causes() -> None:
    groups = _grouped(*["expected: 201 but was: 403"] * 6, "boom", "bang", checks=STATUS_CHECK)
    report = {**_report(groups, 8), "acceptance": {"generated": 2, "accepted": 2, "removed": 0, "outcome": "ACCEPTED_WHOLE"},
              "counts": {"automation": 1, "execution": "FAIL"}, "execution_stats": {"total": 10, "passed": 2, "failed": 8, "errors": 0}}
    summary = _acceptance_lines(report)
    assert ("**Одна причина у 6 из 8 упавших автотестов: ответ 403 вместо ожидаемого 201 (6).** Похоже, это одно расхождение, а не 6 дефектов — "
            "разберите её первой: сверьте, что отвечает приложение, что написано в документе и что проверяет тест.") in summary  # approved 02.12, texts-approval-20261202 p. 9
    assert "упали 8 из 10 методов, групп похожих падений: 3" in summary[2]


@pytest.mark.slow
def test_report_keeps_the_method_lines(tmp_path: Path) -> None:

    run_root = _finished_run(tmp_path)
    with closure_cache():  # W4.1: one closure_cache, as write_report
        report = build_report(run_root.parents[1], run_root.name)[0]
    before = render_markdown({key: value for key, value in report.items() if key != "failure_groups"}).splitlines()
    after = render_markdown({**report, "failure_groups": failure_groups(report["quarantine"])}).splitlines()
    method = after.index(next(line for line in before if " :: " in line))
    changes = [op for op in difflib.SequenceMatcher(a=before, b=after, autojunk=False).get_opcodes() if op[0] != "equal"]
    assert changes and all(tag == "insert" and end <= method for tag, _i1, _i2, _start, end in changes)


@pytest.mark.slow
def test_the_report_groups_a_failure_by_its_text_and_the_check_of_the_canon(tmp_path: Path) -> None:
    # the label is the check ASSERT-batch-a-001 of the canon of the fixture, an http_status; the text has no word of the status
    run_root, attempt_id, delta = _fail(tmp_path, content=THREE_FUNCTIONS, message="ASSERT-batch-a-001 expected: <200> but was: <403>")
    with closure_cache():  # W4.1: one closure_cache, as write_report
        decide_dispositions(tmp_path, delta, "FAIL", pre_trace_valid=True, run_root=run_root, attempt_id=attempt_id)
        [group] = build_report(tmp_path, run_root.name)[0]["failure_groups"]
    assert (group["rule"], group["methods"]) == ("status", ["test_selected"]) and "403" in group["cause"]


# --- fx26 (handoff/rnd/76, 5 B, В and Г): when the tests of a stand fail, the report and the manual lead the human to the cause -------
# the variable of the stand address (the paths of the cases are counted from it), what its value is, the section «Прочее» of the questions

ADDRESS = "проверьте адрес стенда в `PETCLINIC_URL`: пути кейсов считаются от него"


def _stand_groups(*texts: str) -> list[dict]:
    rows = [{"file": "src/test/java/ApiTest.java", "method": f"m{index}", "ref": "ASSERT-1", "kind": "assertion_failed", "message": ""} for index in range(len(texts))]
    return failure_groups(rows, {(row["file"], row["method"]): text for row, text in zip(rows, texts)}, STATUS_CHECK)


def _stand_report(groups: list[dict], failed: int, total: int, level: str = "stand") -> dict:
    rows = [{"file": "src/test/java/ApiTest.java", "method": f"m{index}", "ref": "ASSERT-1", "kind": "assertion_failed"} for index in range(failed)]
    return {"failure_groups": groups, "quarantine": rows, "acceptance": {"generated": 2, "accepted": 2, "removed": 0, "outcome": "ACCEPTED_WHOLE"},
            "counts": {"automation": 1, "execution": "FAIL"}, "execution_stats": {"total": total, "passed": total - failed, "failed": failed, "errors": 0},
            "test_level": {"value": level, "source": "declared", "module": "api", "service_url_env": "PETCLINIC_URL"}}


def test_the_line_of_one_cause_names_the_variable_of_the_stand_address() -> None:
    from tools.run_report import _acceptance_lines

    groups = _stand_groups(*["expected: 201 but was: 403"] * 6, "boom", "bang")
    assert any("Одна причина" in line and ADDRESS in line for line in _acceptance_lines(_stand_report(groups, 8, 8)))


def test_all_failed_tests_of_a_stand_name_the_variable_of_the_stand_address() -> None:
    from tools.run_report import _acceptance_lines

    assert any(ADDRESS in line for line in _acceptance_lines(_stand_report(_stand_groups("boom", "bang", "crash", "bump"), 4, 4)))  # four causes, nothing passed


NOTE = "Если адрес и доступ верны, дело может быть в подготовке тестов."


def _all_failed(kinds: dict, *messages: str) -> list[str]:
    from tools.run_report import _acceptance_lines

    return _acceptance_lines({**_stand_report(_stand_groups(*messages), len(messages), len(messages)), "failure_kinds": kinds})


def test_all_failed_tests_with_one_cause_on_the_set_up_say_that_the_set_up_of_the_tests_may_be_the_cause() -> None:
    lines = _all_failed({"setup": 6}, *["expected: 201 but was: 403"] * 6)  # the shape of a run whose whole set-up answered 403

    assert [line for line in lines if "Одна причина" in line and NOTE in line and ADDRESS in line]


def test_all_failed_tests_with_many_causes_mostly_on_the_set_up_say_it_too() -> None:
    lines = _all_failed({"setup": 3, "check": 1}, "boom", "bang", "crash", "bump")

    assert [line for line in lines if "Упали все автотесты" in line and NOTE in line]


def test_all_failed_checks_do_not_say_that_the_set_up_may_be_the_cause() -> None:
    for kinds, messages in (({"check": 4}, ("boom", "bang", "crash", "bump")), ({"check": 6}, ("expected: 201 but was: 403",) * 6), ({"setup": 1, "check": 3}, ("boom", "bang", "crash", "bump")), ({}, ("boom", "bang"))):
        assert not [line for line in _all_failed(kinds, *messages) if NOTE in line], (kinds, messages)


def test_a_run_with_passed_tests_does_not_say_that_the_set_up_may_be_the_cause() -> None:
    from tools.run_report import _acceptance_lines

    groups = _stand_groups(*["expected: 201 but was: 403"] * 6)

    assert not [line for line in _acceptance_lines({**_stand_report(groups, 6, 10), "failure_kinds": {"setup": 6}}) if NOTE in line]


def test_a_run_in_process_says_nothing_of_the_address() -> None:
    from tools.run_report import _acceptance_lines

    groups = _stand_groups(*["expected: 201 but was: 403"] * 6)
    assert not any("PETCLINIC_URL" in line for line in _acceptance_lines(_stand_report(groups, 6, 6, level="in-process")))


def test_a_stand_with_passed_tests_and_no_one_cause_says_nothing_of_the_address() -> None:
    from tools.run_report import _acceptance_lines

    assert not any("PETCLINIC_URL" in line for line in _acceptance_lines(_stand_report(_stand_groups("boom", "bang"), 2, 10)))


def test_the_findings_point_to_the_section_other_of_the_questions() -> None:
    from tools.run_report import _other_lines

    assert any("«Прочее»" in line and "3" in line for line in _other_lines({"analyst_other": 3}))
    assert _other_lines({"analyst_other": 0}) == [] and _other_lines({}) == []


def test_the_questions_count_the_lines_of_the_section_other() -> None:
    from tools.run_report import analyst_questions, other_questions

    assert other_questions(analyst_questions(["a remark", "another remark"])) == 2 and other_questions("# Вопросы аналитику\n") == 0


VALUE = "базовый адрес, от которого в документе даны пути, с префиксом, если он есть"
ROOT = Path(__file__).resolve().parents[1]


def test_the_manual_says_what_the_value_of_the_address_variable_is() -> None:
    assert VALUE in (ROOT / "HOW-TO-USE-MODE-B.md").read_text(encoding="utf-8")


def test_the_note_beside_the_command_says_what_the_value_of_the_address_variable_is() -> None:
    assert VALUE in (ROOT / "tools" / "exec_commands.py").read_text(encoding="utf-8")


def test_the_line_of_one_cause_does_not_blame_the_address_when_most_tests_passed() -> None:
    groups = _stand_groups(*["expected: 201 but was: 403"] * 8, *[f"boom {n}" for n in range(7)])
    lines = _acceptance_lines(_stand_report(groups, 15, 96))
    assert any("Одна причина у 8 из 15" in line for line in lines) and not any("PETCLINIC_URL" in line for line in lines)


def test_the_questions_count_only_the_section_other() -> None:
    from tools.run_report import analyst_questions, other_questions

    notes = [{"severity": "WARNING", "code": "C", "related_ids": ["R1"], "message": "a note of the review"}]
    assert other_questions(analyst_questions(["a remark", "another remark"], notes)) == 2


def test_a_label_with_a_text_after_it_does_not_join_the_next_lines() -> None:
    text = '[ASSERT-1: {"e":[]}] boom\nexpected: 400\n but was: 500'
    assert failure_line(text) == '[ASSERT-1: {"e":[]}] boom'


def test_the_report_carries_the_section_other_and_the_stand_variable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import run_report

    run_root, attempt_id, delta = _fail(tmp_path, content=THREE_FUNCTIONS, message="ASSERT-batch-a-001 expected: <200> but was: <403>")
    monkeypatch.setattr(run_report, "analyst_questions", lambda *args, **kwargs: "# Вопросы аналитику" + chr(10) * 2 + "## Прочее" + chr(10) * 2 + "- a" + chr(10) + "- b" + chr(10))
    with closure_cache():
        decide_dispositions(tmp_path, delta, "FAIL", pre_trace_valid=True, run_root=run_root, attempt_id=attempt_id)
    run_report.write_report(tmp_path, run_root.name)
    assert "пунктов там 2" in (run_root / "report.md").read_text(encoding="utf-8")



def test_a_failed_pytest_run_says_that_no_repair_is_offered_when_the_circle_is_on_and_says_nothing_when_it_is_off(monkeypatch) -> None:
    from tools import repair_circle
    from tools.execution_adapters import MAVEN, PYTEST
    from tools.run_report import _no_repair_lines

    failed = {"counts": {"execution": "FAIL"}, "environment": {"adapter": PYTEST}}
    monkeypatch.setattr(repair_circle, "REPAIR_OFFERED", False)
    assert _no_repair_lines(failed) == []  # the circle is off: the report is as it was
    monkeypatch.setattr(repair_circle, "REPAIR_OFFERED", True)
    assert _no_repair_lines(failed) == ["> Починка упавших тестов для pytest не предлагается: её охранник проверяет только Java.", ""]
    assert _no_repair_lines({**failed, "environment": {"adapter": MAVEN}}) == [] and _no_repair_lines({**failed, "counts": {"execution": "PASS"}}) == []
