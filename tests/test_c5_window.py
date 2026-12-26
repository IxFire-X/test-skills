"""C5, the one stop by a size: the input of a review, its role and the answer it is expected to write do not fit 85 % of the model window.  The generator never stops
(its answer is not known before the step), a window of 0 switches the stop off, and the way out the refusal names is run as it stands."""
from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

import pytest

from tests.helpers import prepare_stage
from tests.helpers_mode_b import INDEPENDENT, run_generator, shared_autotest_run
from tests.test_review_stage import _answer, _prepare, _run, _submit
from tests.helpers import submit_stage
from tests.helpers_mode_b import boundary_of, review
from tests.helpers_run import durable_status as _status, step_events as _events
from tools import api, run_pipeline, step_limits, step_size

REVIEWER = "autotest-reviewer:r1"


def _small_window(monkeypatch: pytest.MonkeyPatch, size: int = 60_000) -> None:
    for module in (step_limits, step_size):  # the reader of the number and the one of the stop
        monkeypatch.setattr(module, "step_window", lambda *_args, **_kwargs: size)


def _run_fix(fix: str, run_root: Path, capsys: pytest.CaptureFixture[str]) -> list[tuple[int, dict]]:
    """Every command of ``python -m tools.<name> …`` the fix names, in the order it names them, run as written (the placeholders of the run filled in)."""
    done = []
    for name, rest in re.findall(r"`python -m tools\.(api|run_pipeline) ([^`]+)`", fix):
        placed = {"<run>": str(run_root), "<проект>": str(run_root.parents[1]), "<id прогона>": run_root.name}
        marked = {key: f"@{index}@" for index, key in enumerate(placed)}  # the placeholders become one word each, the paths go in after the split: a backslash of a Windows path is no escape
        for key, mark in marked.items():
            rest = rest.replace(key, mark)
        words = [{mark: placed[key] for key, mark in marked.items()}.get(word, word) for word in shlex.split(rest)]
        main = {"api": api.main, "run_pipeline": run_pipeline.main}[name]
        code = main(words)
        done.append((code, json.loads(capsys.readouterr().out)))
    return done


def test_review_over_window_refuses_and_names_a_way_out_that_works_for_the_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _run(tmp_path, monkeypatch)
    _small_window(monkeypatch)
    code, out = _prepare(capsys, run)
    assert code == 2 and out["code"] == "STEP_OVER_WINDOW" and out["family"] == "STOP_NEW_RUN", out
    assert "ожидаемый ответ 40000 Б" in out["message"] and "85 % окна" in out["message"] and out["human"].startswith("Ревью не вместится в окно модели")
    assert "Кейсы, написанные в этом прогоне, без ревью не выйдут." in out["human"] and "ничего не потеряно" not in out["human"]
    assert _prepare(capsys, run)[1]["code"] == "STEP_OVER_WINDOW"  # the same call again: the same refusal
    done = _run_fix(out["fix"], Path(run["run_root"]), capsys)
    assert [code for code, _out in done] == [0, 1] and all(body["status"] == "ok" for _code, body in done), done  # the abort of the stage, then finish (the cases-only close is exit 1)
    assert "изменить `limits.step_window_bytes` — только для нового прогона" in out["fix"] and "0 выключает" not in out["fix"], out["fix"]  # 0 also switches the split of the batches off


def test_review_of_autotests_over_window_refuses_and_names_a_way_out_that_works(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_autotest_run(tmp_path)
    assert run_generator(run)[0] == 0
    capsys.readouterr()
    _small_window(monkeypatch)
    code, out = prepare_stage(run["root"], REVIEWER, *INDEPENDENT)
    assert code == 2 and out["code"] == "STEP_OVER_WINDOW" and "ожидаемый ответ 70000 Б" in out["message"], out
    assert out["human"].startswith("Ревью не вместится в окно модели") and "Автотесты этого прогона без ревью не выйдут." in out["human"]
    done = _run_fix(out["fix"], Path(run["root"]), capsys)
    assert len(done) == 1 and done[0][1]["status"] == "ok", done


def test_window_zero_switches_the_stop_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _run(tmp_path, monkeypatch)
    _small_window(monkeypatch, 0)
    assert _prepare(capsys, run)[0] == 0


def test_generator_over_window_goes_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_autotest_run(tmp_path)
    _small_window(monkeypatch)
    code, out = prepare_stage(run["root"], "tc-to-autotest:r1", "--model-id", "model-automation")
    assert code == 0 and out["result"]["answer_slot"], out  # the answer of a generator is not known before the step: nothing to stop by


def test_the_biggest_recorded_review_goes_on(tmp_path: Path) -> None:
    from tools.step_size import REVIEW_ANSWER_BYTES, window_refusal

    assert REVIEW_ANSWER_BYTES == {"tc-reviewer": 40_000, "autotest-reviewer": 70_000}
    assert window_refusal(tmp_path, {}, "autotest-reviewer", 627_498, 16_171) is None  # the review of the run A5: 627 498 B with its role, 82 % of what the stop allows
    assert window_refusal(tmp_path, {}, "autotest-reviewer", 800_000, 16_171) is not None  # 800 000 + 70 000 over the 850 000 of a window of 1 000 000 B
    assert window_refusal(tmp_path, {"step_window_bytes": 0}, "autotest-reviewer", 5_000_000, 16_171) is None


@pytest.mark.parametrize("review", ["cases", "autotests"])
def test_over_budget_phrase_reaches_both_reviews(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], review: str) -> None:
    for module in (step_limits, step_size):  # the reader of the number and the one of the stop
        monkeypatch.setattr(module, "step_budget", lambda *_args, **_kwargs: 5_000)
    if review == "cases":
        code, out = _prepare(capsys, _run(tmp_path, monkeypatch))
        budget = out["result"]["budget"]
    else:
        run = shared_autotest_run(tmp_path)
        assert run_generator(run)[0] == 0
        code, out = prepare_stage(run["root"], REVIEWER, *INDEPENDENT)
        budget = out["result"]["budget"]
    assert code == 0 and budget["fits"] is False and "меньше требований за прогон — не больше" in budget["human"], budget


# --- one truth: prepare, status, submit and the closing ask the same question --------------------------------------------------------

WHY = "ревью не поместилось в окно модели; новый запрос — с меньшим числом требований"


def _refused_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> tuple[dict, dict]:
    run = _run(tmp_path, monkeypatch)
    _small_window(monkeypatch)
    code, out = _prepare(capsys, run)
    assert code == 2 and out["code"] == "STEP_OVER_WINDOW", out
    return run, out


def _refused_autotests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> tuple[dict, dict]:
    run = shared_autotest_run(tmp_path)
    assert run_generator(run)[0] == 0
    capsys.readouterr()
    _small_window(monkeypatch)
    code, out = prepare_stage(run["root"], REVIEWER, *INDEPENDENT)
    assert code == 2 and out["code"] == "STEP_OVER_WINDOW", out
    return run, out


def _with_scan_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """The manifest of the fixture has no ``scan_request``: the one a scan writes is given to ``finish`` and ``status``, so that ``next_run`` could be printed."""
    real = run_pipeline._read_run_coordinate

    def read(project, run_id, **kwargs):
        root, run, state = real(project, run_id, **kwargs)
        return root, {**run, "manifest": {**run["manifest"], "scan_request": {"docs": ["docs/a.md"], "profile": "local-pilot-v1"}}}, state

    monkeypatch.setattr(run_pipeline, "_read_run_coordinate", read)


def _pipeline(capsys: pytest.CaptureFixture[str], verb: str, root: Path, *flags: str) -> tuple[int, dict]:
    capsys.readouterr()
    code = run_pipeline.main([verb, "--project", str(root.parents[1]), "--run", root.name, *flags])
    return code, json.loads(capsys.readouterr().out)


def test_status_after_the_refusal_of_the_cases_review_names_the_abort_not_submit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run, _out = _refused_cases(tmp_path, monkeypatch, capsys)
    status = _status(run["run_root"])
    assert status["next"] == {"verb": None, "stage": None} and status["waiting_for"] == "agent", status
    assert "--abort REVIEW_CONTEXT_LIMIT" in status["next_command"] and "STEP_OVER_WINDOW" in status["recovery"], status


def test_status_after_the_refusal_of_the_autotest_review_names_the_abandon_not_submit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run, _out = _refused_autotests(tmp_path, monkeypatch, capsys)
    status = _status(run["root"])
    assert status["next"] == {"verb": "finish", "stage": None} and status["abandon"] == "STAGE_RETRY_EXHAUSTED" and status["waiting_for"] == "agent", status
    assert "STEP_OVER_WINDOW" in status["recovery"], status


def test_submit_of_the_cases_review_over_the_window_is_refused_and_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run, _out = _refused_cases(tmp_path, monkeypatch, capsys)
    before = _events(run["run_root"])
    code, out = _submit(capsys, run, _answer(run))  # a good answer: the stop is not about the answer
    assert code == 2 and out["code"] == "STEP_OVER_WINDOW" and _events(run["run_root"]) == before, out


def test_submit_of_the_autotest_review_over_the_window_is_refused_and_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run, _out = _refused_autotests(tmp_path, monkeypatch, capsys)
    record = boundary_of(run, 1)
    answer = review(run["document"], run["answers"][1][0], record, "ПРИНЯТО", session_id=record["reviewer_session_id"])
    before = _events(run["root"])
    code, out = submit_stage(run["root"], REVIEWER, answer)
    assert code == 2 and out["code"] == "STEP_OVER_WINDOW" and _events(run["root"]) == before, out


def test_the_stop_holds_the_window_the_request_was_fixed_with(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run, _out = _refused_cases(tmp_path, monkeypatch, capsys)
    for module in (step_limits, step_size):  # the reader of the number and the one of the stop
        monkeypatch.setattr(module, "step_window", lambda _project, limits=None: (limits or {}).get("step_window_bytes", 1_000_000))  # the project has the default window now: the request keeps the one it was measured against
    status = _status(run["run_root"])
    assert status["next"] == {"verb": None, "stage": None} and status["waiting_for"] == "agent", status
    assert _submit(capsys, run, _answer(run))[1]["code"] == "STEP_OVER_WINDOW"


def test_the_stop_measures_the_request_by_itself_where_the_record_of_the_sizes_is_gone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run, _out = _refused_cases(tmp_path, monkeypatch, capsys)
    (Path(run["run_root"]) / step_size.RECORD).unlink()
    status = _status(run["run_root"])
    assert status["next"] == {"verb": None, "stage": None} and "STEP_OVER_WINDOW" in status["recovery"], status
    assert _submit(capsys, run, _answer(run))[1]["code"] == "STEP_OVER_WINDOW"


@pytest.mark.parametrize("review", ["cases", "autotests"])
def test_the_record_of_a_request_holds_the_bytes_prepare_tells_for_the_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], review: str) -> None:
    if review == "cases":
        run, stage = _run(tmp_path, monkeypatch), "tc-reviewer:canonical"
        root, (code, out) = Path(run["run_root"]), _prepare(capsys, run)
    else:
        run, stage = shared_autotest_run(tmp_path), REVIEWER
        assert run_generator(run)[0] == 0
        root, (code, out) = Path(run["root"]), prepare_stage(run["root"], REVIEWER, *INDEPENDENT)
    told, row = out["result"]["budget"], step_size.recorded_step(root, stage)
    assert code == 0 and row is not None and row["bytes"] == told["bytes"], (row, told)  # status and submit stop by this row: the number of prepare


def test_closing_after_the_window_stop_of_the_cases_review_offers_no_second_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run, out = _refused_cases(tmp_path, monkeypatch, capsys)
    _with_scan_request(monkeypatch)
    finish = _run_fix(out["fix"], Path(run["run_root"]), capsys)[-1][1]
    assert "next_run" not in finish and finish["next_request"].startswith(WHY), finish
    status = _pipeline(capsys, "status", Path(run["run_root"]))[1]
    assert "next_run" not in status and status["next_request"].startswith(WHY), status  # the closed run says the same


def test_closing_after_the_window_stop_of_the_autotest_review_offers_no_second_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run, out = _refused_autotests(tmp_path, monkeypatch, capsys)
    _with_scan_request(monkeypatch)
    finish = _run_fix(out["fix"], Path(run["root"]), capsys)[-1][1]
    assert finish["reason_code"] == "STAGE_RETRY_EXHAUSTED" and "next_run" not in finish and finish["next_request"].startswith(WHY), finish
    status = _pipeline(capsys, "status", Path(run["root"]))[1]
    assert "next_run" not in status and status["next_request"].startswith(WHY), status


def test_the_closing_is_not_refused_for_the_field_of_what_next(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import stage_steps

    run, out = _refused_cases(tmp_path, monkeypatch, capsys)
    _with_scan_request(monkeypatch)
    root = Path(run["run_root"])
    _run_fix(out["fix"].split("затем прогон")[0], root, capsys)  # the abort of the stage first: the closing itself comes next

    def busy(*_args: object, **_kwargs: object) -> bool:
        raise OSError("the run is busy")

    monkeypatch.setattr(stage_steps, "window_closed", busy)  # the question for the field «what next» cannot be answered now
    code, finish = _pipeline(capsys, "finish", root)
    assert code == 1 and finish["status"] == "ok" and finish["reason_code"] == "REVIEW_CONTEXT_LIMIT", finish  # the run is closed: the answer says so, the field is the old one
    assert "next_request" not in finish


def test_a_retry_that_was_spent_without_the_window_stop_still_offers_the_second_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_autotest_run(tmp_path)
    assert run_generator(run)[0] == 0
    _with_scan_request(monkeypatch)
    code, finish = _pipeline(capsys, "finish", Path(run["root"]), "--abandon", "STAGE_RETRY_EXHAUSTED")
    assert finish["reason_code"] == "STAGE_RETRY_EXHAUSTED" and finish["next_run"]["command"] and "next_request" not in finish, finish


def test_the_review_of_the_rework_is_not_stopped_by_the_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_rework_review import _open as open_rework_review
    from tests.test_rework_stage import _reviewed

    run, _done = _reviewed(tmp_path, monkeypatch, answered=capsys)
    _small_window(monkeypatch)  # the review of the cases of this run would not fit it
    code, out = open_rework_review(run, capsys)
    assert code == 0 and out["result"]["answer_slot"], out
