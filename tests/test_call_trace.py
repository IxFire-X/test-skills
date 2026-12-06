"""The trace of the calls of a run (TRASSA_TRACE=1, for the campaign): off — nothing; on — a line a command, a summary in report.json."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from tools import call_trace, pack_registry, pilot_state, project_inventory, run_journal

RUN = "a" * 32
COUNTERS = {"inventory": 0, "journal_full": 0, "scan_disk": 0}


@pytest.fixture(autouse=True)
def _restore(monkeypatch: pytest.MonkeyPatch) -> None:
    """The counters wrap functions of their modules for the command: put the originals back after the test."""
    for module, name in ((project_inventory, "_build_inventory"), (run_journal, "_events_full"), (pack_registry, "scan_disk")):
        monkeypatch.setattr(module, name, getattr(module, name))
    monkeypatch.setattr(call_trace, "_SCANNED", [])


def _command(monkeypatch: pytest.MonkeyPatch, project: Path, *argv: str, main=lambda: 0, flag: str | None = "1") -> int:
    if flag is None:
        monkeypatch.delenv(call_trace.FLAG, raising=False)
    else:
        monkeypatch.setenv(call_trace.FLAG, flag)
        (project / ".pilot-runs").mkdir(parents=True, exist_ok=True)  # the folder of the runs is there once a run is
    monkeypatch.setattr(sys, "argv", ["x", *argv, "--project", str(project), "--run", RUN])
    return call_trace.run("api", main)


def _lines(project: Path) -> list[dict]:
    path = project / ".pilot-runs" / ".trace" / f"{RUN}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []


def test_without_the_flag_nothing_is_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".pilot-runs").mkdir()
    assert _command(monkeypatch, tmp_path, "submit", main=lambda: 3, flag=None) == 3
    assert list((tmp_path / ".pilot-runs").iterdir()) == []


HOST = "no-such-host"
SHARED_RUN = "\\\\" + HOST + "\\share\\p\\.pilot-runs\\" + RUN


@pytest.mark.parametrize("argv", [
    ("--run-root", SHARED_RUN),
    ("--run-root=" + SHARED_RUN.replace("\\", "/"),),
    ("--project", "\\\\?\\UNC\\" + HOST + "\\share\\p", "--run", RUN),
    ("--run-root", ".pilot-runs/" + RUN, "--project", "\\\\" + HOST + "\\share\\p"),  # a local run beside a share
])
def test_a_share_in_the_arguments_gets_no_trace_and_no_look(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, argv: tuple[str, ...]) -> None:
    looked: list[str] = []

    def watched(look):
        def seen(path, *args, **kwargs):
            if HOST in str(path):
                looked.append(str(path))
                raise OSError("a look at the share")  # the test itself never reaches the network
            return look(path, *args, **kwargs)
        return seen

    def refused() -> int:
        raise SystemExit(2)  # the parser's refusal of the share

    (tmp_path / ".pilot-runs").mkdir()
    monkeypatch.chdir(tmp_path)
    for owner, name in ((Path, "resolve"), (os, "stat"), (os, "lstat")):
        monkeypatch.setattr(owner, name, watched(getattr(owner, name)))
    monkeypatch.setenv(call_trace.FLAG, "1")
    monkeypatch.setattr(sys, "argv", ["x", "status", *argv])
    assert call_trace.run("api", refused) == 2 and looked == []
    assert list((tmp_path / ".pilot-runs").iterdir()) == []


def test_with_the_flag_a_command_leaves_one_line_of_ids_and_numbers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _command(monkeypatch, tmp_path, "submit", "--stage", "tc-generator:BATCH-1", "--dry-run", main=lambda: 2) == 2
    [line] = _lines(tmp_path)
    assert {key: line[key] for key in line if key != "at"} == {"command": "api submit --dry-run", "stage": "tc-generator:BATCH-1", "dry_run": True, "rc": 2,
                                                                 "ms": line["ms"], **COUNTERS, "seq_before": None, "seq_after": None, "answer": None, "next_given": None, "journals": 0}
    assert str(tmp_path) not in json.dumps(line)


def test_the_counters_grow_on_real_calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_pilot_state import AUTHORIZATION

    root = Path(pilot_state.create_run(tmp_path, "cases-only-v1", AUTHORIZATION)["run_root"])
    (tmp_path / "app.py").write_text("X = 1", encoding="utf-8")

    def status() -> int:
        project_inventory.build_inventory(tmp_path, tmp_path)
        pilot_state.derive_state(root)
        return 0

    _command(monkeypatch, tmp_path, "status", main=status)
    [line] = _lines(tmp_path)
    assert line["inventory"] >= 1 and line["journal_full"] >= 1


def test_the_summary_counts_commands_and_the_status_right_after_a_submit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for module, argv in (("api", ("submit", "--dry-run")), ("run_pipeline", ("status",)), ("api", ("submit",)), ("run_pipeline", ("status",))):
        monkeypatch.setenv(call_trace.FLAG, "1")
        (tmp_path / ".pilot-runs").mkdir(exist_ok=True)
        monkeypatch.setattr(sys, "argv", ["x", *argv, "--project", str(tmp_path), "--run", RUN])
        call_trace.run(module, lambda: 0)
    calls = call_trace.summary(tmp_path, RUN)
    assert calls["commands"]["run_pipeline status"]["count"] == 2 and calls["idle_status"] == 1 and calls["inventory"] == 0


@pytest.mark.parametrize("line", ['[1]', '{"command": "x", "ms": "slow"}', '{"command": "x", "ms": 1e999}', '{"command": "x", "inventory": "many"}'],
                         ids=["no-object", "ms", "endless-ms", "counter"])
def test_a_line_that_is_no_row_of_the_trace_gives_no_summary(tmp_path: Path, line: str) -> None:
    trace = tmp_path / ".pilot-runs" / ".trace" / f"{RUN}.jsonl"
    trace.parent.mkdir(parents=True)
    trace.write_text(line + "\n", encoding="utf-8")
    assert call_trace.summary(tmp_path, RUN) is None


def test_a_link_in_the_place_of_the_trace_writes_nothing_and_the_command_answers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (tmp_path / "project" / ".pilot-runs").mkdir(parents=True)
    try:
        (tmp_path / "project" / ".pilot-runs" / ".trace").symlink_to(elsewhere, target_is_directory=True)
    except OSError:
        pytest.skip("no symbolic links here")
    assert _command(monkeypatch, tmp_path / "project", "status", main=lambda: 0) == 0
    assert list(elsewhere.iterdir()) == []


def test_the_trace_folder_is_no_run_for_the_readers_of_the_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.assemble_sections import where

    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "f.md").write_text("# A\nx\n", encoding="utf-8")
    (tmp_path / ".pilot-runs").mkdir()
    before = where(tmp_path, "docs/f.md")
    _command(monkeypatch, tmp_path, "status")
    assert (tmp_path / ".pilot-runs" / ".trace").is_dir() and where(tmp_path, "docs/f.md") == before


def test_the_report_sums_the_trace_and_without_it_has_no_calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_run_report import _finished_run
    from tools.run_report import write_report

    run_root = _finished_run(tmp_path)
    project, run_id = run_root.parents[1], run_root.name
    write_report(project, run_id)
    assert "calls" not in json.loads((run_root / "report.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(sys, "argv", ["x", "status", "--project", str(project), "--run", run_id])
    monkeypatch.setenv(call_trace.FLAG, "1")
    call_trace.run("run_pipeline", lambda: 0)
    write_report(project, run_id)
    assert json.loads((run_root / "report.json").read_text(encoding="utf-8"))["calls"]["commands"] == {"run_pipeline status": {"count": 1, "ms": 0}}


@pytest.mark.parametrize("stop, code", [(None, 0), (3, 3), ("сообщение", 1)])
def test_an_exit_keeps_the_code_python_gives_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stop, code: int) -> None:
    def main() -> int:
        raise SystemExit(stop)

    assert _command(monkeypatch, tmp_path, "status", main=main) == code and _lines(tmp_path)[0]["rc"] == code


def test_a_stage_that_is_no_label_is_not_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _command(monkeypatch, tmp_path, "submit", "--stage", "текст агента с пробелами")
    assert _lines(tmp_path)[0]["stage"] is None


def _real_run(tmp_path: Path) -> Path:
    from tests.test_pilot_state import AUTHORIZATION

    (tmp_path / ".pilot-runs").mkdir(exist_ok=True)
    return Path(pilot_state.create_run(tmp_path, "cases-only-v1", AUTHORIZATION)["run_root"])


def _answering(root: Path, payload: dict):
    from tools import api

    def main() -> int:
        pilot_state.derive_state(root)
        api._print(payload)
        return 0
    return main


def _trace_of(root: Path) -> list[dict]:
    path = root.parents[1] / ".pilot-runs" / ".trace" / f"{root.name}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_the_line_names_the_journal_before_and_after_the_answer_and_the_journals_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _real_run(tmp_path)
    monkeypatch.setenv(call_trace.FLAG, "1")
    monkeypatch.setattr(sys, "argv", ["x", "status", "--project", str(tmp_path), "--run", root.name])
    call_trace.run("api", _answering(root, {"status": "ok", "command": "status", "result": {"next_command": "python -m tools.api status"}}))
    [line] = _trace_of(root)
    assert (line["seq_before"], line["seq_after"], line["journals"], line["next_given"]) == (1, 1, 1, True)
    assert isinstance(line["answer"], str) and len(line["answer"]) == 12


def test_a_command_that_does_not_name_what_comes_next_says_so_and_the_same_answer_has_the_same_digest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, rows = _real_run(tmp_path), []
    monkeypatch.setenv(call_trace.FLAG, "1")
    for _ in range(2):
        monkeypatch.setattr(sys, "argv", ["x", "submit", "--dry-run", "--project", str(tmp_path), "--run", root.name])
        call_trace.run("api", _answering(root, {"status": "ok", "command": "submit", "result": {"checked": True}}))
    rows = _trace_of(root)
    assert [row["next_given"] for row in rows] == [False, False] and rows[0]["answer"] == rows[1]["answer"]


def test_the_trace_keeps_no_text_of_the_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _real_run(tmp_path)
    monkeypatch.setenv(call_trace.FLAG, "1")
    monkeypatch.setattr(sys, "argv", ["x", "status", "--project", str(tmp_path), "--run", root.name])
    call_trace.run("api", _answering(root, {"status": "ok", "command": "status", "result": {"note": "SECRET-TEXT-OF-THE-ANSWER", "next_command": "NEXT-TEXT"}}))
    text = (root.parents[1] / ".pilot-runs" / ".trace" / f"{root.name}.jsonl").read_text(encoding="utf-8")
    assert "SECRET-TEXT-OF-THE-ANSWER" not in text and "NEXT-TEXT" not in text and str(tmp_path) not in text


def test_the_flag_changes_neither_the_output_nor_the_files_of_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]) -> None:
    root, payload, outputs = _real_run(tmp_path), {"status": "ok", "command": "status", "result": {"next_command": "x", "n": 1}}, []

    def files() -> dict[str, bytes]:
        return {str(path.relative_to(root)): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}

    start = files()
    for flag in (None, "1"):
        monkeypatch.delenv(call_trace.FLAG, raising=False) if flag is None else monkeypatch.setenv(call_trace.FLAG, flag)
        monkeypatch.setattr(sys, "argv", ["x", "status", "--project", str(tmp_path), "--run", root.name])
        call_trace.run("api", _answering(root, payload))
        outputs.append(capfd.readouterr().out.encode("utf-8"))
        assert files() == start
    assert outputs[0] == outputs[1] and outputs[0].startswith(b'{"command":"status"')


@pytest.mark.parametrize("command", ["status", "scan"])
def test_the_line_of_a_pipeline_command_has_the_digest_and_whether_it_named_the_next_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str) -> None:
    from tools import run_pipeline

    root = _real_run(tmp_path)
    monkeypatch.setenv(call_trace.FLAG, "1")
    monkeypatch.setattr(sys, "argv", ["x", command, "--project", str(tmp_path), "--run", root.name])

    def main() -> int:
        run_pipeline._print({"status": "ok", "next_command": "SECRET-NEXT-TEXT"})
        return 0

    call_trace.run("run_pipeline", main)
    [line] = _trace_of(root)
    assert isinstance(line["answer"], str) and len(line["answer"]) == 12 and line["next_given"] is True
    assert "SECRET-NEXT-TEXT" not in json.dumps(line)


def test_the_digest_of_the_answer_is_twelve_hex_signs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import re

    root = _real_run(tmp_path)
    monkeypatch.setenv(call_trace.FLAG, "1")
    monkeypatch.setattr(sys, "argv", ["x", "status", "--project", str(tmp_path), "--run", root.name])
    call_trace.run("api", _answering(root, {"status": "ok", "command": "status", "result": {"n": 1}}))
    assert re.fullmatch("[0-9a-f]{12}", _trace_of(root)[0]["answer"])


def test_a_refusal_that_names_the_next_command_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _real_run(tmp_path)
    monkeypatch.setenv(call_trace.FLAG, "1")
    monkeypatch.setattr(sys, "argv", ["x", "prepare", "--project", str(tmp_path), "--run", root.name])
    call_trace.run("api", _answering(root, {"status": "error", "code": "STAGE_UNKNOWN", "next": {"verb": "status"}}))
    assert _trace_of(root)[0]["next_given"] is True


def test_the_journals_are_the_different_ones_not_the_reads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _real_run(tmp_path)
    monkeypatch.setenv(call_trace.FLAG, "1")
    monkeypatch.setattr(sys, "argv", ["x", "status", "--project", str(tmp_path), "--run", root.name])

    def main() -> int:
        pilot_state.derive_state(root)
        pilot_state.derive_state(root)
        return 0

    call_trace.run("api", main)
    assert (_trace_of(root)[0]["journal_full"], _trace_of(root)[0]["journals"]) == (2, 1)
