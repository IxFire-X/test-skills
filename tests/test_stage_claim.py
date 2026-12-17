"""v0.10, C26, step 1: a part of the marker and a batch of the generator have one owner — the label of the call that wrote the request.  A second explicit
label on a stage that is open is refused with the label of the owner and the command that goes on under it; the refused caller is given no slot."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.helpers_run import ROOT, run_command, shared_generator_run, shared_parts_run
from tests.helpers_run import stage_call as _call, step_events as _events, write_slot as _put
from tests.test_marker_parts import _marker

BASELINE = "context-marker:baseline"


def _owned(capsys: pytest.CaptureFixture[str], root: Path, label: str = "owner-a", stage: str = BASELINE) -> dict:
    code, out = _call(capsys, "prepare", root, stage, "--model-id", "model-1", "--invocation-id", label)
    assert code == 0
    return out["result"]


def test_a_second_label_on_an_open_part_is_refused_with_the_owner_and_no_slot(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, *_ = shared_parts_run(tmp_path, files=1)
    _owned(capsys, root)
    before = _events(root)
    code, out = _call(capsys, "prepare", root, BASELINE, "--model-id", "model-2", "--invocation-id", "owner-b")
    assert code == 2 and out["code"] == "STAGE_CLAIMED" and "owner-a" in out["message"] and "answer_slot" not in json.dumps(out) and _events(root) == before


def test_the_refusal_prints_the_command_that_goes_on_under_the_owner_label(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, *_ = shared_parts_run(tmp_path, files=1)
    first = _owned(capsys, root)
    _code, out = _call(capsys, "prepare", root, BASELINE, "--invocation-id", "owner-b")
    command = re.search(r"`([^`]+)`", out["fix"]).group(1)
    done = run_command(command)
    assert done.returncode == 0 and json.loads(done.stdout)["result"]["request_digest"] == first["request_digest"]


def test_the_label_of_the_owner_repeats_the_request_and_the_slot(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, *_ = shared_parts_run(tmp_path, files=1)
    first = _owned(capsys, root)
    before = _events(root)
    again = _owned(capsys, root)
    assert again["request_digest"] == first["request_digest"] and again["answer_slot"] == first["answer_slot"] and _events(root) == before


def test_a_repeat_without_a_label_is_no_claim(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, *_ = shared_parts_run(tmp_path, files=1)
    first = _owned(capsys, root)
    code, out = _call(capsys, "prepare", root, BASELINE)
    assert code == 0 and out["result"]["request_digest"] == first["request_digest"]


def test_a_first_call_without_a_label_claims_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, *_ = shared_parts_run(tmp_path, files=1)
    assert _call(capsys, "prepare", root, BASELINE)[0] == 0
    code, out = _call(capsys, "prepare", root, BASELINE, "--invocation-id", "owner-b")
    assert code == 0 and out["result"]["answer_slot"]


def test_a_stage_with_its_answer_is_no_claim(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, *_ = shared_parts_run(tmp_path, files=1)
    _owned(capsys, root)
    _put(root, BASELINE, _marker(["src/part0.py — x"]))
    assert _call(capsys, "submit", root, BASELINE)[0] == 0
    code, out = _call(capsys, "prepare", root, BASELINE, "--invocation-id", "owner-b")
    assert code == 0 and out["result"]["answered"] is True


def test_a_refused_label_leaves_the_one_retry_of_the_owner(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, *_ = shared_parts_run(tmp_path, files=1)
    _owned(capsys, root)
    assert [_call(capsys, "prepare", root, BASELINE, "--invocation-id", label)[0] for label in ("owner-b", "owner-c", "owner-d")] == [2, 2, 2]
    _put(root, BASELINE, _marker(["src/part0.py — x"]))
    assert _call(capsys, "submit", root, BASELINE)[0] == 0


def test_a_batch_of_the_generator_is_claimed_too(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    stage = run["stages"][0]
    assert _call(capsys, "prepare", run["root"], stage, "--model-id", "model-1", "--invocation-id", "writer-a")[0] == 0
    code, out = _call(capsys, "prepare", run["root"], stage, "--invocation-id", "writer-b")
    assert code == 2 and out["code"] == "STAGE_CLAIMED" and "writer-a" in out["message"] and "answer_slot" not in json.dumps(out)


def test_four_labels_at_once_leave_one_owner_and_a_whole_journal(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, *_ = shared_parts_run(tmp_path, files=1)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    calls = [subprocess.Popen([sys.executable, "-B", "-m", "tools.api", "prepare", "--run-root", str(root), "--stage", BASELINE, "--model-id", "model-1", "--invocation-id", label],
                              cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8") for label in ("owner-a", "owner-b", "owner-c", "owner-d")]
    answers = [(call.wait(timeout=120), json.loads(call.stdout.read() or "{}")) for call in calls]
    assert sorted(code for code, _ in answers) == [0, 2, 2, 2] and {out.get("code") for code, out in answers if code} == {"STAGE_CLAIMED"}
    assert [event for event in _events(root) if event == f"MODEL_REQUESTED:{BASELINE}"] == [f"MODEL_REQUESTED:{BASELINE}"]
