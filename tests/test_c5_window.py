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
from tests.test_review_stage import STAGE, _prepare, _run
from tools import api, run_pipeline, step_size

REVIEWER = "autotest-reviewer:r1"


def _small_window(monkeypatch: pytest.MonkeyPatch, size: int = 60_000) -> None:
    monkeypatch.setattr(step_size, "step_window", lambda *_args, **_kwargs: size)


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
    monkeypatch.setattr(step_size, "step_budget", lambda *_args, **_kwargs: 5_000)
    if review == "cases":
        code, out = _prepare(capsys, _run(tmp_path, monkeypatch))
        budget = out["result"]["budget"]
    else:
        run = shared_autotest_run(tmp_path)
        assert run_generator(run)[0] == 0
        code, out = prepare_stage(run["root"], REVIEWER, *INDEPENDENT)
        budget = out["result"]["budget"]
    assert code == 0 and budget["fits"] is False and "меньше требований за прогон — не больше" in budget["human"], budget
