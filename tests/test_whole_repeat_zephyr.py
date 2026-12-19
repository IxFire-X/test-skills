"""v0.10.1, package I3 (F9 of the review of 1a36e718): a repeat that took the whole set of the earlier run says what to do in Zephyr — the earlier set is the same, load nothing where it is
loaded, or this file where it is not — as a repeat that carried cases does.  Without the section the person who loaded the set of the first run loads every case a second time."""
from __future__ import annotations

import re

import pytest

from tests.test_reuse_cases import _all, _follow
from tools import carry, run_report

ZEPHYR = "## Что делать в Zephyr"


def _calls(*rows: tuple[str, str]) -> list[dict]:
    return [{"stage": stage, "by": by, "reused_from": "a" * 32 if by == "reuse" else None} for stage, by in rows]


WHOLE = [("context-marker:baseline", "reuse"), ("tc-generator:BATCH-1", "reuse"), ("tc-generator:BATCH-2", "reuse"), ("tc-reviewer:canonical", "reuse")]


def test_a_run_whose_cases_and_review_were_all_taken_took_the_whole_set() -> None:
    assert run_report._taken_whole(_calls(*WHOLE)) == "a" * 32


@pytest.mark.parametrize("rows", [
    [("context-marker:baseline", "reuse"), ("tc-generator:BATCH-1", "model"), ("tc-reviewer:canonical", "reuse")],  # a batch was written anew
    [("context-marker:baseline", "reuse"), ("tc-generator:BATCH-1", "reuse"), ("tc-reviewer:canonical", "model")],  # the review was asked again: the set may differ
    [("context-marker:baseline", "reuse"), ("tc-generator:BATCH-1", "reuse"), ("tc-generator:BATCH-2", "model"), ("tc-reviewer:canonical", "reuse")],
    [("context-marker:baseline", "reuse"), ("tc-generator:BATCH-1", "reuse")],  # no review of it
    [("context-marker:baseline", "reuse")],
    [],
])
def test_a_run_that_wrote_or_reviewed_something_anew_took_no_whole_set(rows: list[tuple[str, str]]) -> None:
    assert run_report._taken_whole(_calls(*rows)) is None


def test_a_run_that_took_its_steps_from_two_runs_took_no_whole_set() -> None:
    calls = _calls(*WHOLE)
    calls[2]["reused_from"] = "b" * 32
    assert run_report._taken_whole(calls) is None


def test_a_step_that_names_a_source_and_was_not_answered_by_reuse_took_no_whole_set() -> None:
    calls = _calls(*WHOLE)
    calls[1]["by"] = "model"
    assert run_report._taken_whole(calls) is None


def test_the_section_says_the_set_is_the_earlier_one_and_where_the_file_is() -> None:
    lines = run_report._whole_zephyr_lines({"reused_set": {"run_id": "a" * 32, "previous_day": "17.12.2026", "csv_file": "TCDOC-d.r1.zephyr-scale.csv", "csv_cases": 3}})
    assert lines == [ZEPHYR, "", "- Набор тот же, что в прошлом прогоне (aaaaaaaa, 17.12.2026): кейсы взяты целиком, без изменений. Если он уже загружен в Zephyr — загружать нечего: будут дубли.",
                     "- Не загружали — загрузите набор этого прогона: TCDOC-d.r1.zephyr-scale.csv (3 кейса).", ""]


def test_the_section_says_both_counts_where_the_document_shows_fewer_numbers() -> None:
    lines = run_report._whole_zephyr_lines({"reused_set": {"run_id": "a" * 32, "csv_file": "F.csv", "csv_cases": 5, "csv_numbers": 3}})
    assert "(5 кейсов в CSV; в документе кейсов они под 3 номерами)" in lines[3] and "(aaaaaaaa)" in lines[2]


def test_the_section_names_no_file_that_is_not_in_the_folder() -> None:
    lines = run_report._whole_zephyr_lines({"reused_set": {"run_id": "a" * 32, "csv_cases": 3}})
    assert len(lines) == 4 and not any("Не загружали" in line for line in lines)


def test_a_run_that_took_no_whole_set_has_no_such_section() -> None:
    assert run_report._whole_zephyr_lines({}) == []


def test_a_repeat_of_the_whole_set_says_what_to_do_in_zephyr(accepted: dict) -> None:
    run = _follow(accepted)
    _all(run)
    report, _warnings = run_report.build_report(run["project"], run["run_root"].name)
    text = run_report.render_markdown(report)
    day = carry.ended_on(run["project"], accepted["run_root"])
    assert f"{ZEPHYR}\n\n- Набор тот же, что в прошлом прогоне ({accepted['run_root'].name[:8]}, {day}): кейсы взяты целиком, без изменений." in text
    assert re.search(r"- Не загружали — загрузите набор этого прогона: TCDOC-pilot\.r1\.zephyr-scale\.csv \(2 кейса\)\.\n", text)
    assert text.index(ZEPHYR) < text.index("## О прогоне")
