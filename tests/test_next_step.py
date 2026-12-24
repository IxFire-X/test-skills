"""v0.9 B4: the answer of ``prepare`` and ``submit``, and their refusal, say what comes next — the agent goes on without ``status``."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from tests.helpers_run import answer_batch, durable_status, shared_generator_run, shared_paused_run, stage_call as call, submit_scope, write_slot as put
from tools import next_step, run_pipeline

NEXT_KEYS = {"state", "waiting_for", "next", "next_command"}


def _command(verb: str, root: Path, stage: str) -> str:
    return f'"{sys.executable}" -m tools.api {verb} --run-root "{root}" --stage "{stage}"' + (" --follow" if verb == "submit" else "")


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
    assert (out["result"]["state"], out["result"]["waiting_for"]) == (status["state"], status["waiting_for"])
    assert out["result"]["next_command"] == _command("submit", run["root"], run["stages"][0]) and "note" not in out["result"]
    assert status["next_command"] == _command("prepare", run["root"], run["stages"][0])  # a session that holds no list of files asks ``status``


def test_a_prepare_without_a_model_id_says_what_the_report_misses(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    _code, out = call(capsys, "prepare", run["root"], run["stages"][0])
    assert out["result"]["note"] == next_step.NO_MODEL_NOTE


def test_a_prepare_of_a_model_step_comes_with_the_advice_on_the_model_id(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    _code, out = answer_batch(capsys, run, 0)
    assert out["result"]["next"]["verb"] == "prepare" and out["result"]["next_command_add"] == next_step.MODEL_ID_ADVICE
    assert durable_status(run["root"])["next_command_add"] == next_step.MODEL_ID_ADVICE
    _code, out = answer_batch(capsys, run, 1)
    assert out["result"]["state"] == "review" and out["result"]["next_command_add"] == next_step.REVIEWER_ID_ADVICE


def test_a_command_that_is_not_a_prepare_of_a_model_step_has_no_advice(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    _code, out = call(capsys, "prepare", run["root"], run["stages"][0], "--model-id", "m1")
    assert out["result"]["next"]["verb"] == "submit" and "next_command_add" not in out["result"] and "next_command_add" not in durable_status(run["root"])
    (tmp_path / "paused").mkdir()
    paused = durable_status(shared_paused_run(tmp_path / "paused")[0])
    assert paused["state"] == "scope_pause" and paused["next"]["verb"] == "prepare" and "next_command_add" not in paused


def test_a_refusal_of_another_step_names_the_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    code, out = call(capsys, "submit", run["root"], run["stages"][0])
    assert code == 2 and out["code"] == "STAGE_NOT_PREPARED" and out["next"] == _command("prepare", run["root"], run["stages"][0])


def test_a_stage_name_without_its_batch_is_refused_with_the_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    code, out = call(capsys, "prepare", run["root"], "tc-generator")
    assert code == 2 and out["code"] == "STAGE_UNKNOWN" and out["next"] == _command("prepare", run["root"], run["stages"][0])


def test_a_refused_answer_gets_its_retry_and_a_spent_retry_the_way_out(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    call(capsys, "prepare", run["root"], run["stages"][0])
    put(run["root"], run["stages"][0], {"status": "COMPLETE"})
    code, out = call(capsys, "submit", run["root"], run["stages"][0])
    assert code == 2 and out["next"] == _command("submit", run["root"], run["stages"][0]) + " --transport-attempts 2"
    put(run["root"], run["stages"][0], {"status": "COMPLETE", "again": True})  # another bad answer: the very same file spends nothing (V24)
    code, out = call(capsys, "submit", run["root"], run["stages"][0], "--transport-attempts", "2")
    assert code == 2 and out["next"].endswith(f'--run "{run["root"].name}" --abandon LEFT_BEFORE_REVIEW')


def test_a_refused_answer_costs_no_comparison_of_the_project(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_generator_run(tmp_path)
    call(capsys, "prepare", run["root"], run["stages"][0])
    put(run["root"], run["stages"][0], {"status": "COMPLETE"})
    compared: list[object] = []
    monkeypatch.setattr(run_pipeline, "_status_drift", lambda *args: compared.append(args) or {})
    code, out = call(capsys, "submit", run["root"], run["stages"][0])
    assert code == 2 and out["next"].endswith(" --transport-attempts 2") and not compared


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


def _compared(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """The comparisons of the project that are made: ``_status_drift`` is the one that builds the inventory."""
    made: list[object] = []
    real = run_pipeline._status_drift
    monkeypatch.setattr(run_pipeline, "_status_drift", lambda *args: made.append(args) or real(*args))
    return made


def _submit_after_a_change(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    run = shared_generator_run(tmp_path)
    call(capsys, "prepare", run["root"], run["stages"][0])
    (run["project"] / "src" / "extra.py").write_text("extra = 3\n", encoding="utf-8")  # not a file of the context
    put(run["root"], run["stages"][0], run["values"][0])
    return run


def test_a_cases_only_submit_builds_no_inventory_and_names_no_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    run = _submit_after_a_change(tmp_path, capsys)
    made = _compared(monkeypatch)
    code, out = call(capsys, "submit", run["root"], run["stages"][0])
    assert code == 0 and not made and out["result"]["state"] != "drift" and "drift" not in out["result"]
    assert out["result"]["next_command"] == _command("prepare", run["root"], run["stages"][1])
    assert run_pipeline.status_result(run["project"], run["root"].name)["drift"]["changed"] == ["src/extra.py"]  # status still names it


def test_a_mode_b_submit_still_stops_at_a_changed_project(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers_mode_b import autotest_run, run_generator

    run = autotest_run(tmp_path)
    (tmp_path / "late.txt").write_text("late\n", encoding="utf-8")  # not a file of the context
    made = _compared(monkeypatch)
    code, out = run_generator(run)
    assert code == 0 and len(made) == 1 and out["result"]["state"] == "drift" and out["result"]["waiting_for"] == "human"


def test_a_project_that_cannot_be_read_is_compared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert next_step.compares_project(tmp_path / "no-such-run")
    monkeypatch.setattr(next_step.output_guard, "existing_run", lambda _root: (tmp_path, tmp_path))
    for state in ({"attempts": []}, {"attempts": [{}]}):
        monkeypatch.setattr(next_step, "derive_state", lambda _root, state=state: state)
        assert next_step.compares_project(tmp_path)


def test_a_cases_only_refusal_names_the_command_without_an_inventory(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_generator_run(tmp_path)
    (run["project"] / "src" / "extra.py").write_text("extra = 3\n", encoding="utf-8")
    made, reads = _compared(monkeypatch), []
    real = run_pipeline.status_result
    monkeypatch.setattr(run_pipeline, "status_result", lambda *args: reads.append(args) or real(*args))
    code, out = call(capsys, "submit", run["root"], run["stages"][0])
    assert code == 2 and out["code"] == "STAGE_NOT_PREPARED" and out["next"] == _command("prepare", run["root"], run["stages"][0]) and not made
    assert len(reads) == 1  # the second reading, with the comparison, is only for mode B


def test_a_mode_b_refusal_still_compares_the_project(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers_mode_b import autotest_run

    run = autotest_run(tmp_path)
    (tmp_path / "late.txt").write_text("late\n", encoding="utf-8")
    made = _compared(monkeypatch)
    code, out = call(capsys, "submit", run["root"], "tc-to-autotest:r1")
    assert code == 2 and len(made) == 1 and out["next"] is None  # a changed project takes the command away


def test_a_prepare_taken_from_an_earlier_run_has_no_advice(tmp_path: Path) -> None:
    from tests.test_marker_reuse import _fresh, _source

    _source(tmp_path)
    status = durable_status(_fresh(tmp_path)[0])
    assert " --reuse-from " in status["next_command"] and "next_command_add" not in status


def test_the_plan_after_the_pause_has_no_advice(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = shared_paused_run(tmp_path)[0]
    code, out = submit_scope(capsys, root, {"decision": "continue"})
    assert code == 0 and out["result"]["next"]["stage"] == "plan" and "next_command_add" not in out["result"]


def test_a_step_of_the_code_has_no_advice(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_cases_import import _project, _scan

    _code, scanned = _scan(_project(tmp_path), monkeypatch)
    assert scanned["next"] == {"verb": "prepare", "stage": "context-marker:requirements"} and "next_command_add" not in scanned


def test_the_reviewer_of_the_autotests_is_named_in_the_advice(tmp_path: Path) -> None:
    from tests.helpers_mode_b import run_generator, shared_autotest_run

    run = shared_autotest_run(tmp_path)
    run_generator(run)
    assert durable_status(run["root"])["next_command_add"] == next_step.REVIEWER_ID_ADVICE


def test_the_advice_names_the_command_and_keeps_the_id_out_of_submit() -> None:
    for text in (next_step.MODEL_ID_ADVICE, next_step.REVIEWER_ID_ADVICE):
        assert "prepare из next_command" in text and "в submit его не давай" in text


def test_the_texts_say_not_to_repeat_the_prepare_and_the_dry_run() -> None:
    assert "не повторяй prepare ради --model-id: запрос от повторного prepare не меняется" in next_step.NO_MODEL_NOTE
    assert "этот prepare не повторяй" not in next_step.NO_MODEL_NOTE
    skill = (Path(__file__).resolve().parents[1] / "skills" / "orchestrate" / "SKILL.md").read_text(encoding="utf-8")
    assert "--stage <id> --follow` accepts" in skill


def test_prepare_of_the_plan_under_a_scope_pause_says_what_status_says(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, _attempt_id, _baseline, _receipts = shared_paused_run(tmp_path)
    code, out = call(capsys, "prepare", root, "plan", "--model-id", "m1")
    status = durable_status(root)
    assert code == 0 and status["state"] == "scope_pause"
    assert {key: out["result"][key] for key in ("state", "waiting_for", "next")} == {key: status[key] for key in ("state", "waiting_for", "next")}


def test_prepare_of_the_plan_without_a_pause_says_submit_of_the_plan(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.helpers_run import paused_run, record_scope

    root, attempt_id, *_ = paused_run(tmp_path)
    record_scope(root, attempt_id, excluded=[], reason=None, proceed=True)
    code, out = call(capsys, "prepare", root, "plan", "--model-id", "m1")
    assert code == 0 and out["result"]["next"] == {"verb": "submit", "stage": "plan"}, out["result"]["next"]
    assert out["result"]["next_command"].find(" submit ") > 0, out["result"]["next_command"]
