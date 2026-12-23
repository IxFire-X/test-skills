"""v0.11 В24, step 4: the cause of a refusal is not lost — a file the system did not let be written is named with the system's words and what to do,
and a late answer to a closed run says the run is closed."""
from __future__ import annotations

import errno
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import helpers_run
from tests.helpers_review import open_review, select_verdict, verdict_file
from tests.helpers_run import shared_generator_run, stage_call, write_slot
from tests.test_review_two_commands import _cycle
from tools.run_pipeline import cmd_finish
from tools.run_pipeline import main as pipeline_main


def _disk_full_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """The disk is full at the next file the command writes; what follows (the line of the refusal) finds room again."""
    real, left = os.fsync, [1]

    def fsync(descriptor: int) -> None:
        if left:
            left.pop()
            raise OSError(errno.ENOSPC, "No space left on device")
        real(descriptor)

    monkeypatch.setattr(os, "fsync", fsync)


@pytest.mark.parametrize("command", ["prepare", "submit"])
def test_a_full_disk_names_the_file_and_the_same_command_is_taken_after(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
                                                                      command: str) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = run["root"], run["stages"][0]
    if command == "submit":
        assert stage_call(capsys, "prepare", root, stage)[0] == 0
        write_slot(root, stage, run["values"][0])
    _disk_full_once(monkeypatch)
    code, out = stage_call(capsys, command, root, stage)
    assert code == 2 and out["code"] == "RUN_WRITE_FAILED" and out["family"] == "ASK_HUMAN", out
    assert "No space left on device" in out["message"] and ".json" in out["message"], out
    assert "диск полон" in out["human"], out
    assert stage_call(capsys, command, root, stage)[0] == 0


@pytest.mark.skipif(os.name != "nt", reason="an open file stops its replacement on Windows only")
def test_a_report_open_in_another_program_is_named(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = helpers_run.generated_run(tmp_path)
    arguments = ["report", "--project", str(run["run_root"].parents[1]), "--run", run["run_root"].name]
    assert pipeline_main(arguments) == 0
    report = run["run_root"] / "report.md"
    report.write_bytes(b"an older text\n")  # so the command has to replace it
    capsys.readouterr()
    with report.open("rb"):
        code = pipeline_main(arguments)
    out = json.loads(capsys.readouterr().out)
    assert code == 2 and out["code"] == "RUN_WRITE_FAILED" and "report.md" in out["message"], out
    assert "открыт в другой программе" in out["human"] and "попроси человека" in out["fix"] and "сам ничего не удаляй и программ не закрывай" in out["fix"], out
    assert pipeline_main(arguments) == 0


def test_a_late_answer_to_a_closed_run_says_it_is_closed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = helpers_run.generated_run(tmp_path)
    assert open_review(run)[0] == 0
    answer = verdict_file(run)
    assert _cycle("submit", run, "--abort", "REVIEW_UNUSABLE")[0] == 0
    cmd_finish(SimpleNamespace(project=str(run["run_root"].parents[1]), run=run["run_root"].name))
    capsys.readouterr()
    code, out = select_verdict(run, answer)
    assert code == 2 and out["code"] == "ATTEMPT_TERMINAL", out
    assert out["family"] == "FOLLOW_NEXT" and "уже закрыт" in out["human"] and "Делать ничего не нужно" in out["human"], out
    assert out["next"] and " report " in f" {out['next']} ", out
