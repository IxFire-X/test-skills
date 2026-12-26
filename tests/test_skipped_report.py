"""v0.10.1, package I3 (F13 of the review of 1a36e718): a run whose tests were skipped (no address of the stand, a disabled test) has its reports read and no result: the first line says how many
were skipped and what to do — not «результаты запуска не получены», which is the line of a run that read no report.  The result of an attempt is written once (``ingest`` of other reports
answers ``INGEST_REPORT_CHANGED``), so the way on is a new run, as for a flaky test.  The page of the acceptance takes the same words (``_tests_said``)."""
from __future__ import annotations

import pytest

from tests.test_report_first_line import MODE_B, WHOLE
from tools import run_outcome
from tools.run_report import _acceptance_lines

UNKNOWN = {"automation": True, "execution": "UNKNOWN", "accepted": False, "completion": "COMPLETE"}
SKIPPED = ("пропущено {skipped} из {unit}, результат не определён: пропущенный тест не считается прошедшим (чаще всего не задан адрес стенда); "
           "задайте его и начните новый прогон")


def _report(**stats: int) -> dict:
    return {"acceptance": WHOLE, "review_canaries": None, "reviewer_isolation_state": "verified", "policy_profile": MODE_B, "counts": UNKNOWN, "stops": {"reason_code": None},
            "execution_stats": {"failed": 0, "errors": 0, **stats}, "quarantine": [], "failure_groups": []}


def _words(report: dict) -> str:
    return run_outcome.tests_said(report)[0]


def test_skipped_tests_are_counted_in_the_words_of_the_run() -> None:
    assert _words(_report(total=5, passed=3, skipped=2)) == SKIPPED.format(skipped=2, unit="5 методов")


def test_skipped_tests_are_said_in_the_first_line_with_the_way_on() -> None:
    first = _acceptance_lines(_report(total=5, passed=3, skipped=2))[2]
    assert first == f"**Кейсы: принято 66 из 66. Автотесты: {SKIPPED.format(skipped=2, unit='5 методов')}. Прогон не принят.**"


def test_a_run_with_flaky_and_skipped_tests_says_both() -> None:
    assert _words(_report(total=5, passed=2, skipped=2, flaky=1)).startswith("нестабильных 1 и пропущено 2 из 5 методов, результат не определён: ")


def test_a_run_with_only_flaky_tests_has_the_words_it_had() -> None:
    assert _words(_report(total=5, passed=3, flaky=2)) == "нестабильных 2 из 5 методов (упали, на повторе прошли), результат не определён"


@pytest.mark.parametrize("stats", [{}, {"total": 0, "passed": 0, "skipped": 0}, {"total": 5, "passed": 5, "skipped": 0}])
def test_an_unknown_run_that_skipped_nothing_is_still_a_run_with_no_result(stats: dict) -> None:
    assert _words(_report(**stats)) == "результаты запуска не получены"


def test_a_run_with_failures_and_skipped_tests_keeps_its_failures_in_the_words() -> None:
    report = _report(total=5, passed=1, skipped=2) | {"counts": {**UNKNOWN, "execution": "FAIL"}, "execution_stats": {"total": 5, "passed": 1, "skipped": 2, "failed": 2, "errors": 0}}
    assert _words(report).startswith("упали 2 из 5 методов")
