"""The run left before the review (``finish --abandon LEFT_BEFORE_REVIEW``) takes no further write: its journal refuses every event of the
attempt, ``prepare`` and ``submit`` refuse before their first file, and it stays left without its mark file."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_run import answer_batch, new_run, record_scope, shared_generator_run, shared_paused_run, stage_call, write_slot
from tests.journal_helpers import assert_refused_once, files_minus_journal, journal_minus_refusals
from tests.test_release_ways_out import _main
from tools import pilot_state
from tools.project_inventory import read_execution_baseline, read_inventory_receipt, select_context_batches


def _leave(capsys: pytest.CaptureFixture[str], root: Path) -> None:
    code, left = _main(capsys, ["finish", "--project", str(root.parents[1]), "--run", root.name, "--abandon", "LEFT_BEFORE_REVIEW"])
    assert code == 0, left


def _refused_as_left(capsys: pytest.CaptureFixture[str], root: Path, command: str, stage: str) -> None:
    """The command answers RUN_LEFT and writes nothing but its refusal."""
    journal, files = journal_minus_refusals(root), files_minus_journal(root)
    capsys.readouterr()
    code, answer = stage_call(capsys, command, root, stage)
    assert (code, answer["code"]) == (2, "RUN_LEFT"), answer
    assert journal_minus_refusals(root) == journal and files_minus_journal(root) == files
    assert_refused_once(root, journal, "RUN_LEFT")


def test_a_left_attempt_takes_no_further_event(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    (project / "src" / "evidence.py").write_text("value = 1\n", encoding="utf-8")
    root, attempt_id = new_run(project)
    _leave(capsys, root)
    attempt = pilot_state.derive_state(root)["attempts"][-1]
    baseline = read_execution_baseline(project, root, root / "baselines" / (attempt["baseline_digest"][7:] + ".json"))
    inventory = read_inventory_receipt(project, root, root / "inventories" / (baseline["inventory_digest"][7:] + ".json"))
    evidence = next(item["opaque_id"] for item in inventory["files"] if item["project_path"] == "src/evidence.py")
    selected = select_context_batches(inventory, project, [evidence], byte_budget=4096)[0]["receipt"]
    journal = (root / "events.jsonl").read_bytes()
    with pytest.raises(ValueError, match="^RUN_LEFT"):
        pilot_state.publish_context_selection(root, attempt_id, selected)
    assert (root / "events.jsonl").read_bytes() == journal


def test_a_second_left_mark_is_refused_as_left_and_writes_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt_id = new_run(tmp_path)
    _leave(capsys, root)
    journal = (root / "events.jsonl").read_bytes()
    with pytest.raises(ValueError, match="^RUN_LEFT"):  # before the rule of one publication of a kind
        pilot_state.append_event(root, "ARTIFACT_PUBLISHED", actor="controller", attempt_id=attempt_id,
                                 artifact_digest="sha256:" + "d" * 64, kind=pilot_state.LEFT_KIND)
    assert (root / "events.jsonl").read_bytes() == journal


def test_the_plan_of_a_left_run_is_refused_before_its_first_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt_id, _baseline, _receipts = shared_paused_run(tmp_path)
    record_scope(root, attempt_id, excluded=[], reason=None, proceed=True)
    _leave(capsys, root)
    write_slot(root, "plan", {"subject": "Оплата и возврат"})
    _refused_as_left(capsys, root, "submit", "plan")


@pytest.mark.parametrize("command", ["submit", "prepare"])
def test_the_scope_of_a_left_run_is_refused_before_its_first_file(tmp_path: Path, capsys: pytest.CaptureFixture[str], command: str) -> None:
    root, _attempt_id, _baseline, _receipts = shared_paused_run(tmp_path)
    _leave(capsys, root)
    write_slot(root, "scope", {"decision": "continue"})
    (root / "questions-for-analyst.md").unlink(missing_ok=True)  # prepare would write the draft
    _refused_as_left(capsys, root, command, "scope")


def test_the_next_batch_of_a_left_run_is_refused_before_its_first_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    assert answer_batch(capsys, run, 0)[0] == 0
    _leave(capsys, run["root"])
    _refused_as_left(capsys, run["root"], "prepare", run["stages"][1])  # it would publish what the first batch can do already


def test_a_left_run_stays_left_when_its_mark_file_is_gone(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt_id = new_run(tmp_path)
    _leave(capsys, root)
    (root / pilot_state.LEFT_MARK).unlink()
    assert pilot_state.left_attempt(root) == attempt_id
