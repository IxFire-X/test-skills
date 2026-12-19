"""I5: the place of a requirement is said once — not «№ 11 (строка 20), строка 20» and not «docs/a.md:26, 26»."""
from __future__ import annotations

from tools import pult, run_report

SAID = {"SREQ-": {"SREQ-0012": "№ 11"}, "line": {"SREQ-0012": 20}}


def test_a_line_the_text_gives_right_after_the_id_is_not_given_again() -> None:
    assert pult.say_ids("из письма аналитика (SREQ-0012, строка 20); приложение", SAID) == "из письма аналитика (№ 11, строка 20); приложение"


def test_a_requirement_without_its_line_in_the_text_still_gets_its_line() -> None:
    assert pult.say_ids("противоречит SREQ-0012 по смыслу", SAID) == "противоречит № 11 (строка 20) по смыслу"


def test_the_same_line_of_two_doubts_of_one_requirement_is_said_once() -> None:
    row = {"source_requirement_id": "SREQ-0013", "source": "SREQ-0013 (docs/a.md:26)", "unclear": "документ не говорит о сегодняшней дате", "question": "принимается ли сегодняшняя дата?"}
    merged = run_report._merged_doubts([row, {**row, "unclear": "документ не говорит о сегодняшней дате рождения"}])
    assert [item["source"] for item in merged] == ["SREQ-0013 (docs/a.md:26)"]


def test_two_lines_of_two_doubts_of_one_requirement_are_both_said() -> None:
    row = {"source_requirement_id": "SREQ-0013", "source": "SREQ-0013 (docs/a.md:26)", "unclear": "документ не говорит о сегодняшней дате", "question": "принимается ли сегодняшняя дата?"}
    merged = run_report._merged_doubts([row, {**row, "source": "SREQ-0013 (docs/a.md:27)"}])
    assert [item["source"] for item in merged] == ["SREQ-0013 (docs/a.md:26, 27)"]
