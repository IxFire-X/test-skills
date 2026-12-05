"""v0.9 B4: the answer of ``prepare`` and ``submit``, and their refusal, say what comes next — the agent goes on without ``status``."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from tests.helpers_run import answer_batch, durable_status, shared_generator_run, stage_call as call, write_slot as put
from tools import next_step, run_pipeline

NEXT_KEYS = {"state", "waiting_for", "next", "next_command"}


def _command(verb: str, root: Path, stage: str) -> str:
    return f'"{sys.executable}" -m tools.api {verb} --run-root "{root}" --stage "{stage}"'


def test_a_submit_says_the_next_step_as_status_does(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    _code, out = answer_batch(capsys, run, 0)
    status = durable_status(run["root"])
    assert {key: out["result"][key] for key in NEXT_KEYS} == {key: status[key] for key in NEXT_KEYS}
    assert out["result"]["next_command"] == _command("prepare", run["root"], run["stages"][1])


def test_the_last_batch_leads_to_the_review(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    answer_batch(capsys, run, 0)
    _code, out = answer_batch(capsys, run, 1)
    assert out["result"]["next"] == {"verb": "prepare", "stage": "tc-reviewer:canonical"} and out["result"]["state"] == "review"


def test_a_prepare_that_opens_a_request_leads_to_submit_of_its_stage(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    _code, out = call(capsys, "prepare", run["root"], run["stages"][0], "--model-id", "m1")
    status = durable_status(run["root"])
    assert {key: out["result"][key] for key in NEXT_KEYS} == {key: status[key] for key in NEXT_KEYS}
    assert out["result"]["next_command"] == _command("submit", run["root"], run["stages"][0]) and "note" not in out["result"]


def test_a_prepare_without_a_model_id_says_what_the_report_misses(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    _code, out = call(capsys, "prepare", run["root"], run["stages"][0])
    assert out["result"]["note"] == next_step.NO_MODEL_NOTE


def test_a_submit_names_a_file_of_the_project_changed_after_the_scan(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    call(capsys, "prepare", run["root"], run["stages"][0])
    (run["project"] / "src" / "extra.py").write_text("extra = 3\n", encoding="utf-8")  # not a file of the context: only the comparison sees it
    put(run["root"], run["stages"][0], run["values"][0])
    code, out = call(capsys, "submit", run["root"], run["stages"][0])
    assert code == 0 and out["result"]["state"] == "drift" and out["result"]["drift"]["changed"] == ["src/extra.py"]
    assert out["result"]["waiting_for"] == "human" and "next_command" not in out["result"]


def test_a_refusal_of_another_step_names_the_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    code, out = call(capsys, "submit", run["root"], run["stages"][0])
    assert code == 2 and out["code"] == "STAGE_NOT_PREPARED" and out["next"] == _command("prepare", run["root"], run["stages"][0])


def test_a_stage_name_without_its_batch_is_refused_with_the_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    code, out = call(capsys, "prepare", run["root"], "tc-generator")
    assert code == 2 and out["code"] == "STAGE_UNKNOWN" and out["next"] == _command("prepare", run["root"], run["stages"][0])


def test_a_refused_answer_gets_no_command_and_a_spent_retry_gets_the_way_out(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    call(capsys, "prepare", run["root"], run["stages"][0])
    put(run["root"], run["stages"][0], {"status": "COMPLETE"})
    code, out = call(capsys, "submit", run["root"], run["stages"][0])
    assert code == 2 and out["next"] is None  # the way is in the fix: the answer, once more, with --transport-attempts 2
    code, out = call(capsys, "submit", run["root"], run["stages"][0], "--transport-attempts", "2")
    assert code == 2 and out["next"].endswith(f'--run "{run["root"].name}" --abandon LEFT_BEFORE_REVIEW')


def test_a_refused_answer_costs_no_comparison_of_the_project(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_generator_run(tmp_path)
    call(capsys, "prepare", run["root"], run["stages"][0])
    put(run["root"], run["stages"][0], {"status": "COMPLETE"})
    compared: list[object] = []
    monkeypatch.setattr(run_pipeline, "_status_drift", lambda *args: compared.append(args) or {})
    code, out = call(capsys, "submit", run["root"], run["stages"][0])
    assert code == 2 and out["next"] is None and not compared


def test_a_busy_run_is_not_waited_for_a_second_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(next_step, "_as_status", lambda *_args: pytest.fail("the run was read"))
    assert next_step.of_refusal(tmp_path, "submit", "tc-reviewer:canonical", "CONCURRENT_WRITER") is None


def test_a_dry_run_says_nothing_of_the_next_step(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    call(capsys, "prepare", run["root"], run["stages"][0])
    put(run["root"], run["stages"][0], run["values"][0])
    code, out = call(capsys, "submit", run["root"], run["stages"][0], "--dry-run")
    assert code == 0 and not NEXT_KEYS & set(out["result"])
    put(run["root"], run["stages"][0], {"status": "COMPLETE"})
    code, out = call(capsys, "submit", run["root"], run["stages"][0], "--dry-run")
    assert code == 2 and out["next"] is None


def test_a_next_step_that_cannot_be_read_leaves_the_recorded_answer_a_success(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_generator_run(tmp_path)
    call(capsys, "prepare", run["root"], run["stages"][0])
    put(run["root"], run["stages"][0], run["values"][0])

    def broken(*_args: object) -> dict:
        raise OSError("gone")

    monkeypatch.setattr(run_pipeline, "status_result", broken)
    code, out = call(capsys, "submit", run["root"], run["stages"][0])
    assert code == 0 and out["status"] == "ok" and not NEXT_KEYS & set(out["result"])
