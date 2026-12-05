"""The run left before the review (``finish --abandon LEFT_BEFORE_REVIEW``) takes no further write: its journal refuses every event of the
attempt, and ``plan`` and ``scope`` refuse before their first file."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_run import new_run, record_scope, shared_paused_run
from tests.journal_helpers import assert_refused_once, files_minus_journal, journal_minus_refusals
from tests.test_release_ways_out import _main
from tools import api, pilot_state
from tools.project_inventory import read_execution_baseline, read_inventory_receipt, select_context_batches


def _leave(capsys: pytest.CaptureFixture[str], root: Path) -> None:
    code, left = _main(capsys, ["finish", "--project", str(root.parents[1]), "--run", root.name, "--abandon", "LEFT_BEFORE_REVIEW"])
    assert code == 0, left


def _refused_as_left(capsys: pytest.CaptureFixture[str], root: Path, argv: list[str]) -> None:
    """The command answers RUN_LEFT and writes nothing but its refusal."""
    journal, files = journal_minus_refusals(root), files_minus_journal(root)
    capsys.readouterr()
    code = api.main([*argv, "--run-root", str(root)])
    answer = json.loads(capsys.readouterr().out)
    assert (code, answer["code"]) == (2, "RUN_LEFT"), answer
    assert journal_minus_refusals(root) == journal and files_minus_journal(root) == files
    assert_refused_once(root, journal, "RUN_LEFT")


def _slot(root: Path, stage: str, answer: dict) -> None:
    path = root / "incoming" / f"{stage}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")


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


def test_the_plan_of_a_left_run_is_refused_before_its_first_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt_id, _baseline, _receipts = shared_paused_run(tmp_path)
    record_scope(root, attempt_id, excluded=[], reason=None, proceed=True)
    _leave(capsys, root)
    _slot(root, "plan", {"subject": "Оплата и возврат"})
    _refused_as_left(capsys, root, ["submit", "--stage", "plan"])


@pytest.mark.parametrize("command", ["submit", "prepare"])
def test_the_scope_of_a_left_run_is_refused_before_its_first_file(tmp_path: Path, capsys: pytest.CaptureFixture[str], command: str) -> None:
    root, _attempt_id, _baseline, _receipts = shared_paused_run(tmp_path)
    _leave(capsys, root)
    _slot(root, "scope", {"decision": "continue"})
    (root / "questions-for-analyst.md").unlink(missing_ok=True)  # prepare would write the draft
    _refused_as_left(capsys, root, [command, "--stage", "scope"])
