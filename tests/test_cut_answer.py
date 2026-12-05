"""A command cut between the answer of a stage and its candidate leaves the stage unanswered: ``status`` leads to ``submit``, and ``submit``
or ``prepare`` writes the candidate from the recorded answer — without the slot and without a model."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import pytest

from tests.helpers import submit_stage
from tests.helpers_mode_b import next_of, run_generator, shared_autotest_run
from tests.helpers_run import answer_batch, durable_status, shared_generator_run, stage_call, step_events, write_slot
from tests.snapshots import tree
from tests.test_rework_stage import STAGE as REWORK, _prepared_rework, _reworked
from tools import pilot_state, stage_steps
from tools.orchestrate_test_case_revision import rework_round_data


def _cut(monkeypatch: pytest.MonkeyPatch, act: Callable[[], object]) -> None:
    """Run ``act`` and stop it between the answer of the model and its candidate."""
    real = pilot_state.append_event

    def append(root, event_type, **fields):
        if event_type == "CANDIDATE_PUBLISHED":
            raise KeyboardInterrupt("cut between the answer and the candidate")
        return real(root, event_type, **fields)

    with monkeypatch.context() as patch:  # only this patch is taken off again
        patch.setattr(pilot_state, "append_event", append)  # the facade patches every module of the journal that binds it
        with pytest.raises(KeyboardInterrupt):
            act()


def _cut_batch(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> tuple[dict, str]:
    """The ``submit`` of the first batch cut before its candidate, the slot gone."""
    run = shared_generator_run(tmp_path)
    stage = run["stages"][0]
    _cut(monkeypatch, lambda: answer_batch(capsys, run, 0))
    stage_steps.slot(run["root"], stage).unlink()
    capsys.readouterr()
    assert step_events(run["root"])[-1] == f"MODEL_RESPONSE_RECEIVED:{stage}"
    return run, stage


def test_status_of_a_cut_answer_leads_to_submit_and_writes_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    run, stage = _cut_batch(tmp_path, capsys, monkeypatch)
    before = tree(run["root"])
    status = durable_status(run["root"])
    assert (status["state"], status["next"], status["evidence_errors"]) == ("generator", {"verb": "submit", "stage": stage}, [])
    assert tree(run["root"]) == before


@pytest.mark.parametrize("command", ["submit", "prepare"])
def test_the_repeat_writes_the_candidate_without_the_slot(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
                                                          command: str) -> None:
    run, stage = _cut_batch(tmp_path, capsys, monkeypatch)
    before = step_events(run["root"])
    code, out = stage_call(capsys, command, run["root"], stage)
    assert code == 0 and out["result"]["answered"] is True
    assert step_events(run["root"]) == [*before, f"CANDIDATE_PUBLISHED:{stage}"]
    assert durable_status(run["root"])["next"] == {"verb": "prepare", "stage": run["stages"][1]}


def test_a_dry_run_over_a_cut_answer_writes_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    run, stage = _cut_batch(tmp_path, capsys, monkeypatch)
    before = step_events(run["root"])
    assert stage_call(capsys, "submit", run["root"], stage, "--dry-run")[0] == 0
    assert step_events(run["root"]) == before


def test_other_bytes_in_the_place_of_a_cut_answer_are_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    run, stage = _cut_batch(tmp_path, capsys, monkeypatch)
    digest = pilot_state.model_lifecycle_projection(run["root"], run["attempt_id"])["stages"][stage]["MODEL_RESPONSE_RECEIVED"]["artifact_digest"]
    (run["root"] / "model-stage-artifacts" / run["attempt_id"] / (digest.removeprefix("sha256:") + ".json")).write_bytes(b"{}")
    before = step_events(run["root"])
    code, out = stage_call(capsys, "submit", run["root"], stage)
    assert code == 2 and "model stage artifact is unbound" in out["message"]
    assert step_events(run["root"]) == before


def test_a_cut_answer_of_the_autotest_generator_waits_for_submit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run, stage = shared_autotest_run(tmp_path), "tc-to-autotest:r1"
    _cut(monkeypatch, lambda: run_generator(run))
    stage_steps.slot(run["root"], stage).unlink()
    assert next_of(run) == ("automation", "submit", stage)
    assert submit_stage(run["root"], stage)[0] == 0
    assert next_of(run) == ("automation_review", "prepare", "autotest-reviewer:r1")


def test_a_cut_answer_of_the_rework_waits_for_submit(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    run, root = _prepared_rework(tmp_path, monkeypatch, capsys)
    write_slot(root, REWORK, _reworked(run))
    _cut(monkeypatch, lambda: stage_call(capsys, "submit", root, REWORK))
    capsys.readouterr()
    assert rework_round_data(root, run["attempt_id"])["answer"] is None
    assert durable_status(root)["next"] == {"verb": "submit", "stage": REWORK}
    assert stage_call(capsys, "submit", root, REWORK)[0] == 0
    assert durable_status(root)["next"] == {"verb": "prepare", "stage": "tc-reviewer:rework-1"}
