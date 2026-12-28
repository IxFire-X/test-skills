"""v0.10.1, package I3 (F9 of the review of 1a36e718): a repeat that took the whole set of the earlier run says what to do in Zephyr — the earlier set is the same, load nothing where it is
loaded, or this file where it is not — as a repeat that carried cases does.  Without the section the person who loaded the set of the first run loads every case a second time."""
from __future__ import annotations

import pytest

from tests.test_reuse_cases import _all, _follow
from tools import carry, run_report

ZEPHYR = "## Что делать в Zephyr"


def _calls(*rows: tuple[str, str]) -> list[dict]:
    return [{"stage": stage, "by": by, "reused_from": "a" * 32 if by == "reuse" else None} for stage, by in rows]


WHOLE = [("context-marker:baseline", "reuse"), ("tc-generator:BATCH-1", "reuse"), ("tc-generator:BATCH-2", "reuse"), ("tc-reviewer:canonical", "reuse")]


def test_a_run_whose_cases_and_review_were_all_taken_took_the_whole_set() -> None:
    assert carry.taken_whole(_calls(*WHOLE)) == "a" * 32


@pytest.mark.parametrize("rows", [
    [("context-marker:baseline", "reuse"), ("tc-generator:BATCH-1", "model"), ("tc-reviewer:canonical", "reuse")],  # a batch was written anew
    [("context-marker:baseline", "reuse"), ("tc-generator:BATCH-1", "reuse"), ("tc-reviewer:canonical", "model")],  # the review was asked again: the set may differ
    [("context-marker:baseline", "reuse"), ("tc-generator:BATCH-1", "reuse"), ("tc-generator:BATCH-2", "model"), ("tc-reviewer:canonical", "reuse")],
    [("context-marker:baseline", "reuse"), ("tc-generator:BATCH-1", "reuse")],  # no review of it
    [("context-marker:baseline", "reuse")],
    [],
])
def test_a_run_that_wrote_or_reviewed_something_anew_took_no_whole_set(rows: list[tuple[str, str]]) -> None:
    assert carry.taken_whole(_calls(*rows)) is None


def test_a_run_that_took_its_steps_from_two_runs_took_no_whole_set() -> None:
    calls = _calls(*WHOLE)
    calls[2]["reused_from"] = "b" * 32
    assert carry.taken_whole(calls) is None


def test_a_step_that_names_a_source_and_was_not_answered_by_reuse_took_no_whole_set() -> None:
    calls = _calls(*WHOLE)
    calls[1]["by"] = "model"
    assert carry.taken_whole(calls) is None


def test_a_repeat_of_the_whole_set_says_what_to_do_in_zephyr(accepted: dict) -> None:
    run = _follow(accepted)
    _all(run)
    run_report.write_report(run["project"], run["run_root"].name)
    text = (run["run_root"] / "report.md").read_text(encoding="utf-8")
    day = carry.ended_on(run["project"], accepted["run_root"])
    assert f"| А. По прогону {accepted['run_root'].name[:8]} от {day} (весь файл или только новые) | — | ничего: новых кейсов нет |" in text, text
    assert "**Загрузите** `TCDOC-pilot.r1.zephyr-scale.csv` — весь набор, 2 кейса." in text and "Файл загружайте один раз: повторная загрузка создаёт дубли." in text, text
    assert text.index(ZEPHYR) < text.index("## О прогоне")

