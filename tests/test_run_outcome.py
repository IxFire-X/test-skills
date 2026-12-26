"""What a closed run came to, in the last words of ``report`` and ``status`` (``run_outcome.ask``): «Готово» is said of an accepted set alone."""
from __future__ import annotations

import pytest

from tools.run_outcome import ask, no_set_lines

CASES_ONLY, MODE_B = "cases-only-v1", "local-pilot-v1"
WHOLE, PART, BACK = {"outcome": "ACCEPTED_WHOLE", "generated": 62, "accepted": 62}, {"outcome": "PARTIAL", "generated": 62, "accepted": 60}, {"outcome": "REWORK", "generated": 62, "accepted": 0}
CLOSED = {"completion": "COMPLETE", "accepted": False, "execution": "NOT_APPLICABLE", "automation": False, "review_verdict": "ПРИНЯТО"}
RAN = {**CLOSED, "automation": True, "execution": "PASS"}
STATS, FELL = {"total": 57, "passed": 57, "failed": 0, "errors": 0}, {"total": 57, "passed": 44, "failed": 12, "errors": 1}


@pytest.mark.parametrize(("profile", "acceptance", "counts", "reason", "stats", "said"), [
    (CASES_ONLY, WHOLE, CLOSED, None, None, "Готово, отчёт: R."),
    (MODE_B, WHOLE, {**RAN, "accepted": True}, None, STATS, "Готово, отчёт: R."),
    (CASES_ONLY, PART, CLOSED, "PARTIAL_ACCEPTED", None, "Набор принят частично: 60 из 62 кейсов. Отчёт: R."),
    (CASES_ONLY, BACK, CLOSED, "REWORK", None, "Набор не принят ревью. Отчёт: R."),
    (MODE_B, BACK, CLOSED, "REWORK", None, "Набор не принят ревью. Отчёт: R."),
    (CASES_ONLY, None, {**CLOSED, "review_verdict": None}, "REVIEW_UNUSABLE", None, "Прогон закрыт, набор не проверен. Отчёт: R."),
    (CASES_ONLY, None, CLOSED, "INDEPENDENCE_UNVERIFIED", None, "Набор не принят: не подтверждено ревью в свежей сессии. Отчёт: R."),
    (MODE_B, WHOLE, RAN, "AUTOMATION_PARTIAL", STATS, "Прогон принят частично: 5 кейсов без автотестов. Отчёт: R."),
    (MODE_B, PART, RAN, "PARTIAL_ACCEPTED", STATS, "Прогон принят частично: 60 из 62 кейсов. Отчёт: R."),
    (MODE_B, WHOLE, {**RAN, "execution": "FAIL"}, None, FELL, "Кейсы приняты, автотесты: упали 13 из 57. Отчёт: R."),
    (MODE_B, PART, {**RAN, "execution": "FAIL"}, None, FELL, "Кейсы приняты частично, автотесты: упали 13 из 57. Отчёт: R."),
    (MODE_B, WHOLE, CLOSED, "STAGE_RETRY_EXHAUSTED", None, "Кейсы приняты, автотесты в проект не записаны. Отчёт: R."),
    (MODE_B, WHOLE, {**RAN, "execution": "NOT_RUNNABLE"}, None, None, "Кейсы приняты, автотесты не запустились. Отчёт: R."),
    (MODE_B, WHOLE, {**RAN, "execution": "UNKNOWN"}, "EXECUTION_UNKNOWN", None, "Кейсы приняты, результат автотестов не получен. Отчёт: R."),
    (CASES_ONLY, WHOLE, {"completion": "FATAL"}, None, None, "Прогон не принят: запись о его закрытии не сходится, начните новый прогон. Отчёт: R."),
], ids=["whole", "tests-passed", "in-part", "sent-back", "sent-back-with-tests", "no-verdict", "same-session", "manual-cases", "cases-in-part-tests-passed", "fell", "in-part-fell", "not-written",
        "did-not-start", "no-result", "closing-invalid"])
def test_the_last_words_of_a_closed_run_say_what_it_came_to(profile: str, acceptance: dict | None, counts: dict, reason: str | None, stats: dict | None, said: str) -> None:
    report = {"policy_profile": profile, "acceptance": acceptance, "counts": counts, "stops": {"reason_code": reason}, "execution_stats": stats, "automation_split": {"manual": [{}] * 5}}
    assert ask(report, "R") == said


def test_a_check_accepts_nothing_and_is_done() -> None:
    assert ask({"check": True}, "R") == "Готово, отчёт: R."


NO_VERDICT = {**CLOSED, "review_verdict": None}
OPEN = {"completion": None, "review_verdict": None}
ANEW = " Загружать в Zephyr нечего. Скажите агенту начать новый прогон"


@pytest.mark.parametrize(("counts", "stops", "said", "page"), [
    (OPEN, {}, "Набор ещё не проверен ревью: загружать в Zephyr пока нечего.", "набор ещё не проверен."),
    (OPEN, {"rework": True}, "Ревью вернуло часть кейсов, идёт доработка: загружать в Zephyr пока нечего.", "идёт доработка."),
    (OPEN, {"left": "2026-12-23T10:00:00Z"}, f"**Прогон оставлен до ревью: набор не проверен.**{ANEW}.", "набор не проверен."),
    (NO_VERDICT, {"reason_code": "REVIEW_UNUSABLE"}, f"**Прогон закрыт, а ревью не закончилось: набор не проверен.**{ANEW}.", "набор не проверен."),
    (NO_VERDICT, {"reason_code": "REVIEW_CONTEXT_LIMIT", "window_closed": True},
     "**Прогон закрыт: ревью не поместилось в окно модели, набор не проверен.** Загружать в Zephyr нечего. Начните новый прогон по разделам документа.", "набор не проверен."),
    (CLOSED, {"reason_code": "INDEPENDENCE_UNVERIFIED"},
     f"**Набор не принят: ревьюер его одобрил, но не подтверждено, что он работал в свежей сессии.**{ANEW}; если согласны на ревью в той же сессии, скажите и это.", "набор не принят."),
    (CLOSED, {"reason_code": "REWORK"}, "Набор не принят ревью: загружать в Zephyr нечего.", "набор не принят."),
], ids=["open", "rework", "left", "no-verdict", "window", "same-session", "rejected"])
def test_a_run_without_a_set_says_yet_only_where_it_goes_on(counts: dict, stops: dict, said: str, page: str) -> None:
    assert no_set_lines({"counts": counts, "stops": stops}) == (said, f"Страницы приёмки нет: {page}")
