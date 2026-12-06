"""The first line of the «Итог» block: one table of the profile of a run by the state of a run, so that what was fixed once stays fixed."""
from __future__ import annotations

import pytest

from tools.run_report import _acceptance_lines

CASES_ONLY, MODE_B = "cases-only-v1", "local-pilot-v1"


def _acceptance(outcome: str, **changes) -> dict:
    base = {"verdict_given": "x", "outcome": outcome, "reason": None, "generated": 66, "accepted": 66, "removed": 0, "share": 20, "rejected_by_findings": 0, "rejected_with_group": 0,
            "coverage_gaps": [], "rejected_cases": [], "files": {"csv": "c.csv", "set": "s.md", "rejected": "r.md"}}
    return base | changes


WHOLE = _acceptance("ACCEPTED_WHOLE")
PARTIAL = _acceptance("PARTIAL", accepted=65, removed=1)
OVER = _acceptance("REWORK", reason="OVER_SHARE", accepted=46, removed=20)
ALL_SET = _acceptance("REWORK", reason="ALL_SET", accepted=0)
CLOSED = {"completion": "COMPLETE"}
NOT_WRITTEN = {"automation": False, "execution": "NOT_APPLICABLE", "accepted": False, "completion": "COMPLETE"}
GREEN = {"automation": True, "execution": "PASS", "accepted": True, "completion": "COMPLETE"}
RED = {"automation": True, "execution": "FAIL", "accepted": False, "completion": "COMPLETE"}
STATS = {"total": 5, "passed": 5, "failed": 0, "errors": 0}
FAILED = {"total": 5, "passed": 3, "failed": 2, "errors": 0}
OPEN = {"automation": False, "execution": None, "accepted": None}

ACCEPTED, NO_TESTS = "**ПРИНЯТ: 66 из 66 кейсов.**", "**Кейсы: принято 66 из 66. Автотесты: в проект не записаны"
TABLE = [  # (profile, acceptance, counts, stops, stats, first line)
    pytest.param(CASES_ONLY, WHOLE, CLOSED, None, None, ACCEPTED, id="cases-only/accepted"),
    pytest.param(MODE_B, WHOLE, GREEN, None, STATS, "**Кейсы: принято 66 из 66. Автотесты: прошли 5 из 5 методов. Прогон принят.**", id="mode-b/accepted"),
    pytest.param(CASES_ONLY, PARTIAL, CLOSED, None, None, "**ПРИНЯТ ЧАСТИЧНО: 65 из 66 кейсов.** 1 кейс не дорабатывался.", id="cases-only/partial"),
    pytest.param(MODE_B, PARTIAL, GREEN, None, STATS, "**ПРИНЯТ ЧАСТИЧНО: 65 из 66 кейсов.** 1 кейс не дорабатывался. Автотесты: прошли 5 из 5 методов. Прогон принят.", id="mode-b/partial-green"),
    pytest.param(MODE_B, PARTIAL, NOT_WRITTEN, "AUTOMATION_REJECTED", None,
                 "**ПРИНЯТ ЧАСТИЧНО: 65 из 66 кейсов.** 1 кейс не дорабатывался. Автотесты: в проект не записаны (автоматизация отклонена ревью). Прогон не принят.", id="mode-b/partial-not-written"),
    pytest.param(CASES_ONLY, OVER, CLOSED, None, None, "**ТРЕБУЕТ ДОРАБОТКИ:** отклонено 20 из 66 кейсов — больше допустимого (20 %).", id="cases-only/not-accepted-over-share"),
    pytest.param(MODE_B, OVER, NOT_WRITTEN, "REWORK", None, "**ТРЕБУЕТ ДОРАБОТКИ:** отклонено 20 из 66 кейсов — больше допустимого (20 %).", id="mode-b/not-accepted-over-share"),
    pytest.param(CASES_ONLY, ALL_SET, CLOSED, None, None, "**ТРЕБУЕТ ДОРАБОТКИ:** замечание ревьюера относится ко всему набору.", id="cases-only/not-accepted-whole-set"),
    pytest.param(MODE_B, ALL_SET, NOT_WRITTEN, "REWORK", None, "**ТРЕБУЕТ ДОРАБОТКИ:** замечание ревьюера относится ко всему набору.", id="mode-b/not-accepted-whole-set"),
    pytest.param(CASES_ONLY, WHOLE, OPEN, None, None, "**Прогон не завершён. Кейсы: принято 66 из 66.**", id="cases-only/open"),
    pytest.param(MODE_B, WHOLE, OPEN, None, None, "**Прогон не завершён. Кейсы: принято 66 из 66.**", id="mode-b/open"),
    pytest.param(CASES_ONLY, PARTIAL, OPEN, None, None, "**Прогон не завершён. Кейсы: принято 65 из 66.** 1 кейс не дорабатывался.", id="cases-only/partial-open"),
    pytest.param(MODE_B, PARTIAL, OPEN, None, None, "**Прогон не завершён. Кейсы: принято 65 из 66.** 1 кейс не дорабатывался.", id="mode-b/partial-open"),
    pytest.param(CASES_ONLY, WHOLE, NOT_WRITTEN, "STAGE_RETRY_EXHAUSTED", None, ACCEPTED, id="cases-only/tests-not-written-says-nothing"),
    pytest.param(MODE_B, WHOLE, NOT_WRITTEN, "STAGE_RETRY_EXHAUSTED", None,
                 NO_TESTS + " (стадия автоматизации исчерпала единственный повтор). Прогон не принят.**", id="mode-b/tests-not-written-with-reason"),
    pytest.param(MODE_B, WHOLE, NOT_WRITTEN, None, None, NO_TESTS + ". Прогон не принят.**", id="mode-b/tests-not-written-no-reason"),
    pytest.param(MODE_B, WHOLE, RED, None, FAILED, "**Кейсы: принято 66 из 66. Автотесты: упали 2 из 5 методов. Прогон не принят.**", id="mode-b/tests-failed"),
    pytest.param(MODE_B, WHOLE, {**RED, "execution": "NOT_RUNNABLE"}, None, None,
                 "**Кейсы: принято 66 из 66. Автотесты: тесты не запустились (сборка или окружение). Прогон не принят.**", id="mode-b/tests-not-runnable"),
    pytest.param(MODE_B, WHOLE, {**RED, "execution": "UNKNOWN"}, None, {**STATS, "total": 0, "passed": 0},
                 "**Кейсы: принято 66 из 66. Автотесты: результаты запуска не получены. Прогон не принят.**", id="mode-b/tests-no-results"),
    pytest.param(MODE_B, WHOLE, {**RED, "execution": "NOT_APPLICABLE"}, None, None,
                 "**Кейсы: принято 66 из 66. Автотесты: запуск не выполнен. Прогон не принят.**", id="mode-b/tests-written-not-run"),
]


@pytest.mark.parametrize(("profile", "acceptance", "counts", "stops", "stats", "first"), TABLE)
def test_the_first_line_of_the_report_by_the_profile_and_the_state_of_the_run(profile: str, acceptance: dict, counts: dict, stops: str | None, stats: dict | None, first: str) -> None:
    report = {"acceptance": acceptance, "review_canaries": None, "reviewer_isolation_state": "verified", "policy_profile": profile, "counts": counts,
              "stops": {"reason_code": stops}, "execution_stats": stats, "quarantine": []}
    assert _acceptance_lines(report)[2] == first


def test_the_report_without_a_review_has_no_first_line() -> None:
    assert _acceptance_lines({"acceptance": None, "policy_profile": MODE_B, "counts": CLOSED}) == []
