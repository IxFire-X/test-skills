"""A file of the project changed while the model worked (v0.11, V24): ``submit`` says so — put the file back and the run goes on."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests import helpers_run
from tests.helpers_review import open_review, select_verdict, verdict_file
from tests.helpers_run import shared_generator_run, stage_call, write_slot


def test_changed_file_at_submit_is_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = run["root"], run["stages"][0]
    assert stage_call(capsys, "prepare", root, stage)[0] == 0
    write_slot(root, stage, run["values"][0])
    source = root.parent.parent / "src" / "evidence.py"  # the file the model was given
    kept = source.read_bytes()
    source.write_bytes(kept + b"# changed\n")
    code, out = stage_call(capsys, "submit", root, stage)
    assert code == 2 and out["code"] == "CONTEXT_DRIFTED", out
    source.write_bytes(kept)
    assert stage_call(capsys, "submit", root, stage)[0] == 0


def test_drift_says_return_the_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = run["root"], run["stages"][0]
    assert stage_call(capsys, "prepare", root, stage)[0] == 0
    write_slot(root, stage, run["values"][0])
    source = root.parent.parent / "src" / "evidence.py"  # the file the model was given
    source.write_bytes(source.read_bytes() + b"# changed\n")
    out = stage_call(capsys, "submit", root, stage)[1]
    assert "Верните его — прогон продолжится с того же места" in out["human"], out


def test_changed_file_at_the_review_is_drift(tmp_path: Path) -> None:
    run = helpers_run.generated_run(tmp_path)
    assert open_review(run)[0] == 0
    verdict = verdict_file(run)
    source = run["run_root"].parent.parent / "src" / "evidence.py"
    kept = source.read_bytes()
    source.write_bytes(kept + b"# changed\n")
    code, out = select_verdict(run, verdict)
    assert code == 2 and out["code"] == "CONTEXT_DRIFTED", out
    source.write_bytes(kept)
    assert select_verdict(run, verdict)[0] == 0
