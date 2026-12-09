"""fx26 (handoff/rnd/76, 5 B and 5 Г): when the tests of a stand fail, the report leads the human to the cause — the variable of the stand
address (the paths of the cases are counted from it) and the section «Прочее» of the questions for the analyst.  The strictness is not
touched: the verdicts and the checks are the same."""
from __future__ import annotations

import pytest

from tools.quarantine import failure_groups

pytestmark = pytest.mark.contract
ADDRESS = "проверьте адрес стенда в `PETCLINIC_URL`: пути кейсов считаются от него"
STATUS_CHECK = {"ASSERT-1": True}


def _groups(*texts: str) -> list[dict]:
    rows = [{"file": "src/test/java/ApiTest.java", "method": f"m{index}", "ref": "ASSERT-1", "kind": "assertion_failed", "message": ""} for index in range(len(texts))]
    return failure_groups(rows, {(row["file"], row["method"]): text for row, text in zip(rows, texts)}, STATUS_CHECK)


def _report(groups: list[dict], failed: int, total: int, level: str = "stand") -> dict:
    rows = [{"file": "src/test/java/ApiTest.java", "method": f"m{index}", "ref": "ASSERT-1", "kind": "assertion_failed"} for index in range(failed)]
    return {"failure_groups": groups, "quarantine": rows, "acceptance": {"generated": 2, "accepted": 2, "removed": 0, "outcome": "ACCEPTED_WHOLE"},
            "counts": {"automation": 1, "execution": "FAIL"}, "execution_stats": {"total": total, "passed": total - failed, "failed": failed, "errors": 0},
            "test_level": {"value": level, "source": "declared", "module": "api", "service_url_env": "PETCLINIC_URL"}}


def test_the_line_of_one_cause_names_the_variable_of_the_stand_address() -> None:
    from tools.run_report import _acceptance_lines

    groups = _groups(*["expected: 201 but was: 403"] * 6, "boom", "bang")
    assert any("Одна причина" in line and ADDRESS in line for line in _acceptance_lines(_report(groups, 8, 10)))


def test_all_failed_tests_of_a_stand_name_the_variable_of_the_stand_address() -> None:
    from tools.run_report import _acceptance_lines

    assert any(ADDRESS in line for line in _acceptance_lines(_report(_groups("boom", "bang", "crash", "bump"), 4, 4)))  # four causes, nothing passed


def test_a_run_in_process_says_nothing_of_the_address() -> None:
    from tools.run_report import _acceptance_lines

    groups = _groups(*["expected: 201 but was: 403"] * 6)
    assert not any("PETCLINIC_URL" in line for line in _acceptance_lines(_report(groups, 6, 6, level="in-process")))


def test_a_stand_with_passed_tests_and_no_one_cause_says_nothing_of_the_address() -> None:
    from tools.run_report import _acceptance_lines

    assert not any("PETCLINIC_URL" in line for line in _acceptance_lines(_report(_groups("boom", "bang"), 2, 10)))


def test_the_findings_point_to_the_section_other_of_the_questions() -> None:
    from tools.run_report import _other_lines

    assert any("«Прочее»" in line and "3" in line for line in _other_lines({"analyst_other": 3}))
    assert _other_lines({"analyst_other": 0}) == [] and _other_lines({}) == []


def test_the_questions_count_the_lines_of_the_section_other() -> None:
    from tools.run_report import analyst_questions, other_questions

    assert other_questions(analyst_questions(["a remark", "another remark"])) == 2 and other_questions("# Вопросы аналитику\n") == 0
