"""C7: the first line of a run whose autotest review the window stopped names the window, not a retry that was never spent."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_mode_b import run_generator, shared_autotest_run
from tests.test_c5_window import _pipeline, _refused_autotests, _run_fix, _with_scan_request
from tools import run_outcome
from tools.run_report import build_report

WINDOW = "Автотесты: в проект не записаны (ревью не поместилось в окно модели). Прогон не принят."
RETRY = "Автотесты: в проект не записаны (стадия автоматизации исчерпала единственный повтор). Прогон не принят."


def _report(**stops: object) -> dict:
    return {"policy_profile": "local-pilot-v1", "counts": {"automation": False, "accepted": False}, "stops": {"reason_code": "STAGE_RETRY_EXHAUSTED", **stops}}


@pytest.mark.parametrize("code", ["STAGE_RETRY_EXHAUSTED", "REVIEW_CONTEXT_LIMIT"])  # the two closings a window stop leaves (step_size.WINDOW_CLOSES)
def test_the_first_line_names_the_window_when_it_closed_the_run(code: str) -> None:
    assert run_outcome.tests_clause(_report(reason_code=code, window_closed=True)) == WINDOW


@pytest.mark.parametrize("code", ["STAGE_RETRY_EXHAUSTED", "REVIEW_CONTEXT_LIMIT"])
def test_the_window_is_asked_for_each_of_its_two_closings(monkeypatch: pytest.MonkeyPatch, code: str) -> None:
    from tools import step_size
    from tools.run_report import _window_closed

    asked: list = []
    monkeypatch.setattr(step_size, "window_stop", lambda root, state, attempt, stage, measured=None: (asked.append(stage), "STEP_OVER_WINDOW")[1])
    assert _window_closed(Path("."), {"events": []}, "attempt", code) is True and asked == [step_size.WINDOW_CLOSES[code][0]]


def test_the_first_line_names_the_retry_when_no_window_closed_the_run() -> None:
    assert run_outcome.tests_clause(_report()) == RETRY


def test_the_report_of_a_run_the_window_closed_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run, out = _refused_autotests(tmp_path, monkeypatch, capsys)
    _with_scan_request(monkeypatch)
    _run_fix(out["fix"], Path(run["root"]), capsys)
    report = build_report(Path(run["root"]).parents[1], Path(run["root"]).name)[0]
    assert report["stops"]["window_closed"] is True and run_outcome.tests_clause(report) == WINDOW


def test_the_report_of_a_run_that_spent_its_retry_names_the_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_autotest_run(tmp_path)
    assert run_generator(run)[0] == 0
    _pipeline(capsys, "finish", Path(run["root"]), "--abandon", "STAGE_RETRY_EXHAUSTED")
    report = build_report(Path(run["root"]).parents[1], Path(run["root"]).name)[0]
    assert "window_closed" not in report["stops"] and run_outcome.tests_clause(report) == RETRY


def test_a_window_question_that_cannot_be_answered_leaves_the_retry_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import step_size

    run, out = _refused_autotests(tmp_path, monkeypatch, capsys)
    _with_scan_request(monkeypatch)
    _run_fix(out["fix"], Path(run["root"]), capsys)

    def busy(*_args: object, **_kwargs: object) -> bool:
        raise OSError("the run is busy")

    monkeypatch.setattr(step_size, "window_stop", busy)
    report = build_report(Path(run["root"]).parents[1], Path(run["root"]).name)[0]
    assert "window_closed" not in report["stops"] and run_outcome.tests_clause(report) == RETRY


def test_the_window_is_asked_for_the_closings_a_window_stop_leaves_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import step_size
    from tools.run_report import _window_closed

    def asked(*_args: object, **_kwargs: object) -> bool:
        raise AssertionError("the window question was asked")

    monkeypatch.setattr(step_size, "window_stop", asked)
    assert [_window_closed(Path("."), {"events": []}, "attempt", code) for code in ("REWORK", "AUTOMATION_REJECTED", None)] == [False, False, False]
    assert _window_closed(Path("."), {"events": []}, None, "STAGE_RETRY_EXHAUSTED") is False  # no attempt: nothing to ask


# --- round 2: a stage whose answer was taken is not asked — the window did not close it ------------------------------------------------------

def _answered(*stages: str) -> dict:
    return {"events": [{"attempt_id": "attempt", "event_type": "MODEL_RESPONSE_RECEIVED", "stage_instance_id": stage} for stage in stages]}


def _stops(monkeypatch: pytest.MonkeyPatch, *stages: str) -> list:
    from tools import step_size

    asked: list = []
    monkeypatch.setattr(step_size, "window_stop", lambda root, state, attempt, stage, measured=None: (asked.append(stage), "STEP_OVER_WINDOW" if stage in stages else None)[1])
    return asked


def test_the_review_r1_that_did_not_fit_but_was_answered_is_not_what_closed_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.run_report import _window_closed

    asked = _stops(monkeypatch, "autotest-reviewer:r1")  # r1 is larger than the window, its answer was taken; the closing is the retry r2 spent
    assert _window_closed(Path("."), _answered("autotest-reviewer:r1"), "attempt", "STAGE_RETRY_EXHAUSTED") is False
    assert asked == ["autotest-reviewer:r2"]  # r1 was not even asked


def test_the_review_r1_without_an_answer_that_does_not_fit_is_the_window(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.run_report import _window_closed

    _stops(monkeypatch, "autotest-reviewer:r1")
    assert _window_closed(Path("."), _answered(), "attempt", "STAGE_RETRY_EXHAUSTED") is True
    _stops(monkeypatch, "autotest-reviewer:r2")
    assert _window_closed(Path("."), _answered("autotest-reviewer:r1"), "attempt", "STAGE_RETRY_EXHAUSTED") is True  # r1 answered, r2 did not fit


def test_the_review_of_the_cases_answered_is_not_what_closed_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.run_report import _window_closed

    asked = _stops(monkeypatch, "tc-reviewer:canonical")
    assert _window_closed(Path("."), _answered("tc-reviewer:canonical"), "attempt", "REVIEW_CONTEXT_LIMIT") is False and asked == []
    assert _window_closed(Path("."), _answered(), "attempt", "REVIEW_CONTEXT_LIMIT") is True


def test_the_answer_of_another_attempt_does_not_count(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.run_report import _window_closed

    _stops(monkeypatch, "autotest-reviewer:r1")
    state = {"events": [{"attempt_id": "other", "event_type": "MODEL_RESPONSE_RECEIVED", "stage_instance_id": "autotest-reviewer:r1"}]}
    assert _window_closed(Path("."), state, "attempt", "STAGE_RETRY_EXHAUSTED") is True


def test_the_flag_is_in_report_json_and_not_in_the_stops_of_report_md(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools.run_report import render_markdown

    run, out = _refused_autotests(tmp_path, monkeypatch, capsys)
    _with_scan_request(monkeypatch)
    _run_fix(out["fix"], Path(run["root"]), capsys)
    report = build_report(Path(run["root"]).parents[1], Path(run["root"]).name)[0]
    markdown = render_markdown(report)
    stops = markdown.split("## Остановки и ошибки", 1)[1].split("\n## ", 1)[0]
    assert report["stops"]["window_closed"] is True and "- window_closed:" not in stops and run_outcome.tests_clause(report) == WINDOW
