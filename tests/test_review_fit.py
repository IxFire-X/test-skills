"""B33: before the answer that completes the set is written, a dry run says that its review will not fit the window of the model —
never a refusal: the answer is checked and written as before."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_run import answer_batch, generator_run, stage_call as _call, step_events as _events, write_slot as _put
from tools import review_view, stage_steps, step_size
from tools.batch_assembly import WINDOW_SHARE

pytestmark = pytest.mark.contract

CODE = "REVIEW_OVER_WINDOW"


def _window(monkeypatch: pytest.MonkeyPatch, size: int) -> None:
    monkeypatch.setattr(step_size, "step_window", lambda *_args, **_kwargs: size)


def _completing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    """The first batch answered; the second prepared and its answer in the slot, not written."""
    run = generator_run(tmp_path)
    assert answer_batch(capsys, run, 0)[0] == 0
    assert _call(capsys, "prepare", run["root"], run["stages"][1])[0] == 0
    _put(run["root"], run["stages"][1], run["values"][1])
    return run


def _dry(capsys: pytest.CaptureFixture[str], run: dict, index: int = 1) -> dict:
    code, out = _call(capsys, "submit", run["root"], run["stages"][index], "--dry-run")
    assert code == 0, out.get("message") or out
    return out["result"]


def _note(result: dict) -> dict | None:
    return next((row for row in result.get("quality", []) if row["code"] == CODE), None)


def test_a_dry_run_of_the_completing_answer_says_the_review_will_not_fit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _completing(tmp_path, capsys)
    _window(monkeypatch, 20_000)
    slot = stage_steps.slot(run["root"], run["stages"][1])
    before = (slot.read_bytes(), _events(run["root"]))
    result = _dry(capsys, run)
    note = _note(result)
    assert note["rule"] == "W" and note["bytes"] > note["limit_bytes"] == int(20_000 * WINDOW_SHARE), note
    assert result["candidate"]["cases"] and (slot.read_bytes(), _events(run["root"])) == before  # no refusal: nothing written, the slot as it was
    assert "param_group" in note["fix"] and "по всем записям `quality` сразу" in note["fix"] and "`human`" in note["fix"], note["fix"]
    assert "по разделам документа" in note["human"] and f"помещается {note['limit_bytes'] // 1000} КБ" in note["human"], note["human"]
    assert _call(capsys, "submit", run["root"], run["stages"][1])[0] == 0  # the answer is written as before


def test_the_note_stands_first_among_the_entries_of_quality(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    other = {"rule": "S", "code": "TD_NEGATIVE_NO_STATE_CHECK", "cases": [], "fix": "f", "human": "h"}
    monkeypatch.setattr(stage_steps, "quality_pass", lambda _value: [other])
    run = _completing(tmp_path, capsys)
    _window(monkeypatch, 20_000)
    assert [row["rule"] for row in _dry(capsys, run)["quality"]] == ["W", "S"]


@pytest.mark.parametrize("size", [1_000_000, 0], ids=["the-default-window", "the-stop-is-off"])
def test_a_set_that_fits_or_a_window_of_zero_adds_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], size: int) -> None:
    run = _completing(tmp_path, capsys)
    _window(monkeypatch, size)
    assert "quality" not in _dry(capsys, run)


def test_the_note_starts_at_the_first_byte_over_the_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _completing(tmp_path, capsys)
    _window(monkeypatch, 1)
    total = _note(_dry(capsys, run))["bytes"]
    fits = next(size for size in range(int(total / WINDOW_SHARE) - 3, int(total / WINDOW_SHARE) + 4) if int(size * WINDOW_SHARE) >= total)
    _window(monkeypatch, fits)
    assert _note(_dry(capsys, run)) is None
    _window(monkeypatch, fits - 1)
    assert _note(_dry(capsys, run))["bytes"] == total


def test_a_batch_that_does_not_complete_the_set_says_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = generator_run(tmp_path)
    assert _call(capsys, "prepare", run["root"], run["stages"][0])[0] == 0
    _put(run["root"], run["stages"][0], run["values"][0])
    _window(monkeypatch, 1_000)
    assert "quality" not in _dry(capsys, run, 0)


def test_a_view_that_cannot_be_built_is_no_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _completing(tmp_path, capsys)
    _window(monkeypatch, 20_000)

    def broken(*_args: object) -> bytes:
        raise ValueError("the view is not built")

    monkeypatch.setattr(review_view, "candidate_view", broken)
    assert "quality" not in _dry(capsys, run)


def test_the_window_is_the_one_the_run_froze(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _completing(tmp_path, capsys)
    monkeypatch.setattr(step_size, "run_limits", lambda *_args: ({"step_window_bytes": 20_000}, None))  # the file of the project says nothing: only the run's limits can give this window
    assert _note(_dry(capsys, run))["limit_bytes"] == int(20_000 * WINDOW_SHARE)


def test_the_estimate_is_not_under_the_input_prepare_measures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _completing(tmp_path, capsys)
    _window(monkeypatch, 1)
    estimate = _note(_dry(capsys, run))["bytes"] - step_size.REVIEW_ANSWER_BYTES["tc-reviewer"]
    monkeypatch.undo()
    assert _call(capsys, "submit", run["root"], run["stages"][1])[0] == 0
    code, out = _call(capsys, "prepare", run["root"], "tc-reviewer:canonical", "--model-id", "reviewer:other", "--invocation-id", "review-1", "--fresh-context", "yes")
    assert code == 0, out
    real = step_size.recorded_step(run["root"], "tc-reviewer:canonical")["bytes"]
    assert real <= estimate <= real + real // 100 + 4096, (estimate, real)
