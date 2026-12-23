"""В14: a refusal that waits for a person or ends the run says what happened in words of its own, and report.md puts no bare code and no name the model made before what it says."""

from __future__ import annotations

from pathlib import Path

import pytest

from tools import fixes, run_report

_TOOLS = Path(__file__).resolve().parents[1] / "tools"
_RAISED = "\n".join(path.read_text(encoding="utf-8") for path in _TOOLS.glob("*.py") if path.name != "fixes.py")  # a code no tool raises needs no words
OF_A_PERSON = sorted(code for code, family in fixes.FAMILY.items() if family in ("ASK_HUMAN", "STOP_NEW_RUN") and code in _RAISED
                     and code != "ZEPHYR_CSV_ROWS")  # its words are of its cause; without one the message names the rows, which a phrase would hide


@pytest.mark.parametrize("code", OF_A_PERSON)
def test_a_refusal_for_a_person_says_more_than_its_family(code: str) -> None:
    assert fixes.envelope_human(code) not in fixes.FAMILY_HUMAN.values()


def test_new_words_end_with_the_code() -> None:
    assert fixes.human_for("JOURNAL_CORRUPT").endswith(". (JOURNAL_CORRUPT)")


def test_a_note_of_the_report_has_its_weight_and_not_the_name_the_model_made() -> None:
    row = {"severity": "WARNING", "code": "ORACLE_WEAK", "related_ids": ["TC-001"], "dropped_ids": 0}

    assert run_report._note_line(row) == "- замечание: TC-001"


def test_the_report_says_the_control_errors_in_words() -> None:
    text = "\n".join(run_report._canary_lines({"review_canaries": {"status": "ALL_CAUGHT", "seeded": 3, "caught": 3, "note": "поймано 3 из 3 контрольных ошибок"}}))

    assert "проверяющий нашёл все подложенные ошибки" in text and "ALL_CAUGHT" not in text, text


def test_the_report_says_a_design_hint_in_words() -> None:
    gap = {"code": "TD_NEGATIVE_NO_STATE_CHECK", "case_id": "TC-001", "step_id": "S2", "detail": ""}

    text = run_report.render_expectations({"hints": {"TD_NEGATIVE_NO_STATE_CHECK": 1}, "gaps": [gap]})

    assert "после отказа не проверено, что данные не изменились" in text and "TD_" not in text, text


def test_the_report_says_a_very_large_answer_in_words() -> None:
    line = run_report._warning_line("STEP_OUTPUT_LARGE", {})

    assert line.startswith("- Один ответ модели") and "STEP_OUTPUT_LARGE" not in line, line
