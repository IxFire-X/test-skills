"""v0.11 В24, step 5: the ready batches of a run left before the review of its cases are not lost — the next run of the same request takes the marker, the plan and
the accepted batches without a call of a model.  No review of the left run exists, so nothing of a review, a rework or the autotests is taken, and no word calls
its cases accepted."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.helpers_canon import batch_header
from tests.helpers_run import generated_run, put_json, shared_generator_run, stage_call, write_slot
from tests.test_batches_at_once import _go, build_run
from tests.test_reuse_cases import REVIEW, _answers, _follow, _new, _own_context, _reuse, _scanned, _source
from tools import model_inputs, pilot_state, stage_steps
from tools.canonical_document import with_digest
from tools.run_pipeline import cmd_finish
from tools.run_pipeline import main as pipeline_main

SAID = "из оставленного прогона, ревью не было"


def _leave(project: Path, run_root: Path) -> None:
    assert cmd_finish(SimpleNamespace(project=str(project), run=run_root.name, abandon="LEFT_BEFORE_REVIEW")) == 0


def _left(tmp_path: Path) -> dict:
    src = generated_run(tmp_path)
    _leave(src["project"], src["run_root"])
    return src


def _left_in_waves(tmp_path: Path, built: dict) -> dict:
    """The run of batches in waves, left before its review, as ``_follow`` takes a source."""
    project, root, attempt_id = built["project"], built["root"], built["attempt_id"]
    _leave(project, root)
    marker = next(row for row in pilot_state.derive_state(root)["events"] if row["event_type"] == "MODEL_RESPONSE_RECEIVED" and row["stage_instance_id"] == "context-marker:baseline")
    answered = pilot_state.read_model_stage_artifact(root, attempt_id, "context-marker:baseline", marker["artifact_digest"])["artifact"]
    return {"run_root": root, "attempt_id": attempt_id, "project": project, "marker": put_json(tmp_path / "marker.json", answered),
            "header": put_json(tmp_path / "header.json", batch_header()), "plan": put_json(tmp_path / "plan.json", built["plan"])}


def _batches(answers: dict[str, str]) -> dict[str, str]:
    return {stage: digest for stage, digest in answers.items() if stage.startswith("tc-generator:BATCH-")}


def test_a_left_run_gives_the_marker_and_the_batches(tmp_path: Path) -> None:
    src = _left(tmp_path)
    run = _follow(src)
    for stage in run["stages"]:
        assert _reuse(run, stage)["answered"] is True
    assert _batches(_answers(run["run_root"])) == _batches(_answers(src["run_root"]))  # byte for byte, no call of a model


def test_the_words_of_a_left_source_never_say_accepted(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    src = _left(tmp_path)
    run_root, attempt_id = _scanned(src)
    capsys.readouterr()
    assert pipeline_main(["status", "--project", str(src["project"]), "--run", run_root.name]) == 0
    status = json.loads(capsys.readouterr().out)
    assert f"--reuse-from {src['run_root'].name}" in status["next_command"] and status["reuse_note"].startswith(SAID), status
    assert "принят" not in status["reuse_note"].lower(), status
    said = model_inputs.marker_reuse_suggestion(run_root, attempt_id)
    stages = [row["stage"] for row in said["stages"]]
    assert said["run_id"] == src["run_root"].name and said["left"].startswith(SAID), said
    assert [stage for stage in stages if not stage.startswith("context-marker:")] == ["plan", *_batches(_answers(src["run_root"]))], said
    assert "принят" not in json.dumps(said, ensure_ascii=False).lower(), said


def test_the_report_of_a_run_that_took_from_a_left_one_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    src = _left(tmp_path)
    run = _follow(src)
    for stage in run["stages"]:
        _reuse(run, stage)
    capsys.readouterr()
    assert pipeline_main(["report", "--project", str(src["project"]), "--run", run["run_root"].name]) == 0
    text = (run["run_root"] / "report.md").read_text(encoding="utf-8")
    assert f"взято без вызова модели" in text and SAID in text, text[:2000]


def test_a_left_run_with_no_ready_batch_gives_its_marking_alone(tmp_path: Path) -> None:
    src = shared_generator_run(tmp_path)  # the plan, no batch answered
    _leave(src["project"], src["run_root"])
    said = model_inputs.marker_reuse_suggestion(*_scanned(src))
    assert said["run_id"] == src["run_root"].name and "разметка берётся" in said["left"] and "план" not in said["left"], said
    assert said["cases"]["reason"] == f"прогон {src['run_root'].name}: готовых пачек в нём нет", said


@pytest.mark.parametrize("stage", [REVIEW, "tc-generator:rework-1", "tc-reviewer:rework-1", "tc-to-autotest:r1"])
def test_a_left_run_is_offered_to_no_other_family(tmp_path: Path, stage: str) -> None:
    src = _left(tmp_path)
    run_root, attempt_id = _scanned(src)
    with pytest.raises(ValueError, match="MODEL_REUSE_REFUSED"):
        model_inputs.check_reuse(run_root, attempt_id, stage, src["run_root"].name)


def test_a_changed_project_takes_no_batch_from_a_left_run(tmp_path: Path) -> None:
    src = _left(tmp_path)
    (src["project"] / "src" / "evidence.py").write_text("value = 2\n", encoding="utf-8")
    run_root, attempt_id = _new(src["project"])
    _own_context(run_root, attempt_id, src["project"])
    with pytest.raises(ValueError, match="MODEL_REUSE_REFUSED"):
        model_inputs.check_reuse(run_root, attempt_id, next(iter(_batches(_answers(src["run_root"])))), src["run_root"].name)


def test_a_swapped_answer_of_a_left_run_is_refused(tmp_path: Path) -> None:
    src = _left(tmp_path)
    stage, digest = next(iter(_batches(_answers(src["run_root"])).items()))
    answer = next(src["run_root"].glob(f"model-stage-artifacts/**/{digest.removeprefix('sha256:')}*"))
    answer.write_bytes(answer.read_bytes().replace(b"TC-", b"TX-", 1))
    run = _follow(src)
    with pytest.raises(ValueError, match="REUSE_SOURCE_INVALID"):
        _reuse(run, stage)
    assert stage not in _answers(run["run_root"])


def test_a_list_of_capabilities_not_from_this_run_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    built = build_run(tmp_path, count=4, limit=2)
    _go(capsys, built, 1)
    _go(capsys, built, 3)
    src = _left_in_waves(tmp_path, built)
    run = _follow(src)
    first, second, third = run["stages"][:3]
    other = json.loads(json.dumps(built["values"][0]))
    other["test_cases"][0]["title"] += " (другой ответ)"  # this run answers the first batch itself: the list of the source was built from another answer
    other = with_digest({key: value for key, value in other.items() if key != "digest"})
    stage_steps.prepare(run["run_root"], first, model_id="model-1", invocation_id="batch-1")
    write_slot(run["run_root"], first, other)
    capsys.readouterr()
    code, said = stage_call(capsys, "submit", run["run_root"], first)
    assert code == 0, said
    with pytest.raises(ValueError, match="MODEL_REUSE_REFUSED"):
        _reuse(run, third)
    assert third not in _answers(run["run_root"])


def test_a_run_with_a_review_is_offered_before_a_newer_left_one(tmp_path: Path) -> None:
    accepted = _source(tmp_path)
    newer = _follow(accepted)
    for stage in newer["stages"]:
        _reuse(newer, stage)
    _leave(accepted["project"], newer["run_root"])
    run_root, attempt_id = _scanned(accepted)
    said = model_inputs.marker_reuse_suggestion(run_root, attempt_id)
    assert said["run_id"] == accepted["run_root"].name and "left" not in said, said


def test_in_waves_the_batch_after_the_rejected_one_is_taken_too(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    built = build_run(tmp_path, count=4, limit=2)
    _go(capsys, built, 1)
    _go(capsys, built, 3)  # the second is rejected in the source: it has no answer
    root = built["root"]
    run = _follow(_left_in_waves(tmp_path, built))
    first, second, third = run["stages"][:3]
    assert _reuse(run, first)["answered"] is True
    stage_steps.prepare(run["run_root"], second, model_id="model-1", invocation_id="batch-2")  # as ``status`` orders it: the rejected one is written anew first
    write_slot(run["run_root"], second, built["values"][1])
    capsys.readouterr()
    assert stage_call(capsys, "submit", run["run_root"], second)[0] == 0
    assert _reuse(run, third)["answered"] is True  # by the list the source's own receipt names
    assert _answers(run["run_root"])[third] == _answers(root)[third]
