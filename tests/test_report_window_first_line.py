"""C7: the first line of a run whose autotest review the window stopped names the window, not a retry that was never spent."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_mode_b import run_generator, shared_autotest_run
from tests.test_c5_window import _pipeline, _refused_autotests, _run_fix, _with_scan_request
from tools.run_report import _tests_clause, build_report

WINDOW = "Автотесты: в проект не записаны (ревью не поместилось в окно модели). Прогон не принят."
RETRY = "Автотесты: в проект не записаны (стадия автоматизации исчерпала единственный повтор). Прогон не принят."


def _report(**stops: object) -> dict:
    return {"policy_profile": "local-pilot-v1", "counts": {"automation": False, "accepted": False}, "stops": {"reason_code": "STAGE_RETRY_EXHAUSTED", **stops}}


@pytest.mark.parametrize("code", ["STAGE_RETRY_EXHAUSTED", "REVIEW_CONTEXT_LIMIT"])  # the two closings a window stop leaves (stage_steps.WINDOW_CLOSES)
def test_the_first_line_names_the_window_when_it_closed_the_run(code: str) -> None:
    assert _tests_clause(_report(reason_code=code, window_closed=True)) == WINDOW


@pytest.mark.parametrize("code", ["STAGE_RETRY_EXHAUSTED", "REVIEW_CONTEXT_LIMIT"])
def test_the_window_is_asked_for_each_of_its_two_closings(monkeypatch: pytest.MonkeyPatch, code: str) -> None:
    from tools import stage_steps
    from tools.run_report import _window_closed

    asked: list = []
    monkeypatch.setattr(stage_steps, "window_closed", lambda root, state, attempt, reason: (asked.append(reason), True)[1])
    assert _window_closed(Path("."), {}, "attempt", code) is True and asked == [code]


def test_the_first_line_names_the_retry_when_no_window_closed_the_run() -> None:
    assert _tests_clause(_report()) == RETRY


def test_the_report_of_a_run_the_window_closed_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run, out = _refused_autotests(tmp_path, monkeypatch, capsys)
    _with_scan_request(monkeypatch)
    _run_fix(out["fix"], Path(run["root"]), capsys)
    report = build_report(Path(run["root"]).parents[1], Path(run["root"]).name)[0]
    assert report["stops"]["window_closed"] is True and _tests_clause(report) == WINDOW


def test_the_report_of_a_run_that_spent_its_retry_names_the_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_autotest_run(tmp_path)
    assert run_generator(run)[0] == 0
    _pipeline(capsys, "finish", Path(run["root"]), "--abandon", "STAGE_RETRY_EXHAUSTED")
    report = build_report(Path(run["root"]).parents[1], Path(run["root"]).name)[0]
    assert "window_closed" not in report["stops"] and _tests_clause(report) == RETRY


def test_a_window_question_that_cannot_be_answered_leaves_the_retry_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import stage_steps

    run, out = _refused_autotests(tmp_path, monkeypatch, capsys)
    _with_scan_request(monkeypatch)
    _run_fix(out["fix"], Path(run["root"]), capsys)

    def busy(*_args: object, **_kwargs: object) -> bool:
        raise OSError("the run is busy")

    monkeypatch.setattr(stage_steps, "window_closed", busy)
    report = build_report(Path(run["root"]).parents[1], Path(run["root"]).name)[0]
    assert "window_closed" not in report["stops"] and _tests_clause(report) == RETRY


def test_the_window_is_asked_for_the_closings_a_window_stop_leaves_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import stage_steps
    from tools.run_report import _window_closed

    def asked(*_args: object, **_kwargs: object) -> bool:
        raise AssertionError("the window question was asked")

    monkeypatch.setattr(stage_steps, "window_closed", asked)
    assert [_window_closed(Path("."), {}, "attempt", code) for code in ("REWORK", "AUTOMATION_REJECTED", None)] == [False, False, False]
    assert _window_closed(Path("."), {}, None, "STAGE_RETRY_EXHAUSTED") is False  # no attempt: nothing to ask
