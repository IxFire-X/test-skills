"""FaT-9b: inside closure_cache() a write checks only the new journal lines; the rest stays checked once."""
from __future__ import annotations

import collections
import functools
from pathlib import Path

import pytest

from tests.journal_helpers import forge_after, forge_line

ENTRY_POINTS = [
    ("tools.pilot_state", "append_event"),
    ("tools.pilot_state", "publish_model_request"),
    ("tools.pilot_state", "publish_model_stage_artifact"),
    ("tools.pilot_state", "publish_context_selection"),
    ("tools.pilot_state", "publish_prior_capabilities"),
    ("tools.pilot_state", "read_effective_canonical"),
    ("tools.pilot_state", "open_automation_review_boundary"),
    ("tools.batch_assembly", "assemble_candidate"),
    ("tools.orchestrate_test_case_revision", "publish_unreviewed_candidate"),
    ("tools.orchestrate_test_case_revision", "open_reviewer_session"),
    ("tools.orchestrate_test_case_revision", "orchestrate_revision"),
    ("tools.generated_delta", "materialize_delta"),
    ("tools.finalize_attempt", "finalize_attempt"),
    ("tools.exec_commands", "cmd_materialize"),
    ("tools.exec_commands", "cmd_ingest"),
    ("tools.run_pipeline", "cmd_scan"),
    ("tools.run_pipeline", "cmd_finish"),
    ("tools.run_pipeline", "cmd_report"),
]


def _facts(tmp_path: Path):
    from tests import test_durable_execution_trace as trace

    return trace._execution_facts(tmp_path)


def _count_line_checks(monkeypatch: pytest.MonkeyPatch, counts: collections.Counter) -> None:
    from tools import pilot_state

    original = pilot_state._checked_event_line

    @functools.wraps(original)
    def wrapper(*args, **kwargs):
        counts["lines"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(pilot_state, "_checked_event_line", wrapper)


def test_a_write_inside_the_block_checks_only_the_new_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests import test_durable_execution_trace as trace
    from tools import pilot_state

    root, attempt_id, report, request, _durable = _facts(tmp_path)
    counts: collections.Counter = collections.Counter()
    _count_line_checks(monkeypatch, counts)
    with pilot_state.closure_cache():
        before = len(pilot_state.derive_state(root)["events"])
        counts.clear()
        trace._publish_execution(root, attempt_id, report, request=request)
        added = len(pilot_state.derive_state(root)["events"]) - before
        inside = counts["lines"]
    assert added > 0
    # each new event is checked once; never the lines already checked
    assert 0 < inside <= added, (inside, added, before)


def test_a_forged_early_line_inside_the_block_fails_on_exit(tmp_path: Path) -> None:
    from tools import pilot_state

    root, *_rest = _facts(tmp_path)
    with pytest.raises(ValueError, match="invalid event journal"):
        with pilot_state.closure_cache():
            pilot_state.derive_state(root)
            pilot_state.derive_state(root)  # the state of the same journal is not derived again
            forge_line(root, 2)  # no read follows: only the full check on leaving the block


def test_a_truncated_journal_takes_the_full_path_with_the_same_error(tmp_path: Path) -> None:
    from tools import pilot_state

    root, *_rest = _facts(tmp_path)
    journal = root / "events.jsonl"
    data = journal.read_bytes()
    with pilot_state.closure_cache():
        pilot_state.derive_state(root)
        journal.write_bytes(data[: data.rstrip(b"\n").rfind(b"\n") + 1])
        with pytest.raises(ValueError) as cached:
            pilot_state.derive_state(root)
        journal.write_bytes(data)
    journal.write_bytes(data[: data.rstrip(b"\n").rfind(b"\n") + 1])
    with pytest.raises(ValueError) as plain:
        pilot_state.derive_state(root)
    assert str(cached.value) == str(plain.value)


def test_a_lost_head_is_met_by_the_next_read_inside_the_block(tmp_path: Path) -> None:
    from tools import pilot_state

    root, *_rest = _facts(tmp_path)
    head = root / "journal-head.json"
    kept = head.read_bytes()
    with pilot_state.closure_cache():
        pilot_state._events(root.parents[1], root)
        pilot_state._events(root.parents[1], root)  # by the checked prefix
        head.unlink()
        with pytest.raises(ValueError, match="invalid event journal"):
            pilot_state._events(root.parents[1], root)
        head.write_bytes(kept)


def test_outside_the_block_every_read_checks_the_whole_journal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import pilot_state

    root, *_rest = _facts(tmp_path)
    counts: collections.Counter = collections.Counter()
    _count_line_checks(monkeypatch, counts)
    total = len(pilot_state.derive_state(root)["events"])
    counts.clear()
    pilot_state.derive_state(root)
    assert counts["lines"] == total


@pytest.mark.parametrize(("module", "name"), ENTRY_POINTS)
def test_public_entry_points_open_a_closure_cache(module: str, name: str) -> None:
    import importlib

    function = getattr(importlib.import_module(module), name)
    assert getattr(function, "__closure_cached__", False) is True, f"{module}.{name}"


@pytest.mark.parametrize("module", ["tools.run_pipeline", "tools.zephyr_template_export"])
def test_a_cli_main_is_not_one_block(module: str) -> None:
    """The final full check must run before a command prints its answer, so main() opens no block of its own."""
    import importlib

    assert not getattr(importlib.import_module(module).main, "__closure_cached__", False)


def test_a_line_forged_during_finish_gives_one_error_json_and_code_2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    """``finish`` prints inside its body: its answer is held until the final full check, so the success is never printed before the error."""
    import json

    from tests import test_durable_execution_trace as trace
    from tools import run_pipeline

    root, attempt_id, report, request, _durable = trace._execution_facts(tmp_path)
    trace._publish_execution(root, attempt_id, report, request=request)
    forged = forge_after(monkeypatch, run_pipeline, "_print", lambda payload: root if payload["status"] == "ok" else None)
    capsys.readouterr()
    code = run_pipeline.main(["finish", "--project", str(tmp_path / "project"), "--run", root.name])
    out = capsys.readouterr()
    assert forged and code == 2
    assert "Traceback" not in out.out + out.err
    lines = [line for line in out.out.splitlines() if line.strip()]
    answer = json.loads(out.out)
    assert answer["status"] == "error" and out.out.count('"status"') == 1, lines


def test_a_line_forged_during_ingest_gives_the_error_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """The same for ``ingest``: it prints inside its body, so its answer is held until the final full check; the success is never printed before the error."""
    import json

    from tests.test_exec_prepares import _project
    from tests.test_p4_ingest import _human_run, _materialize
    from tools import exec_commands
    from tools.run_pipeline import main

    project, run_root, _attempt_id = _project(tmp_path)
    assert _human_run(project, _materialize(project, run_root, capsys)).returncode == 0
    forged = forge_after(monkeypatch, exec_commands, "_print", lambda payload: run_root if payload["status"] == "ok" else None)
    capsys.readouterr()
    code = main(["ingest", "--project", str(project), "--run", run_root.name, "--module", "python-pytest"])
    out = capsys.readouterr()
    assert forged and code == 2 and "Traceback" not in out.out + out.err
    assert json.loads(out.out)["status"] == "error" and out.out.count('"status"') == 1, out.out
