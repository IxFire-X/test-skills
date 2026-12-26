"""FaT-10b: the runs with the generator answers published (``generated_run``, ``tests/helpers_run.py``), the review of the automation on the cycle (r2 before r1),
and the cycle of the review (``prepare`` / ``submit`` of ``tc-reviewer:canonical``): the session, the evidence and the budget."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.journal_helpers import assert_refused_once
from tests.helpers_run import put_json as _put, journal_bytes as _journal, generated_run as _generated_run, build_is_patched as _build_is_patched
from tests.helpers_run import build_generated_run, document_digest_of as _digest_of, write_review_answer as _review_answer
from tests.helpers_cli import run_cli
from tests.helpers_mode_b import shared_autotest_run


def _cmd(*args: str) -> tuple[int, dict]:
    done = run_cli(*args)
    return done.returncode, json.loads(done.stdout.strip().splitlines()[-1])


def _api(command: str, *args: str) -> tuple[int, dict]:
    return _cmd("tools.api", command, *args)


def test_the_reviewer_of_r2_before_r1_is_refused_and_r1_is_recorded_once(tmp_path: Path) -> None:
    from tests.test_autotest_cycle import REVIEWER, next_of, run_generator
    from tests.test_stage_steps import _events
    from tests.helpers import prepare_stage

    run = shared_autotest_run(tmp_path)
    assert run_generator(run)[0] == 0
    before = _journal(run["root"])
    code, refused = prepare_stage(run["root"], "autotest-reviewer:r2", "--invocation-id", "reviewer-1", "--fresh-context", "yes")
    assert code == 2 and refused["code"] == "STAGE_UNKNOWN" and _journal(run["root"]) == before, refused  # r2 is no stage before r1 is answered
    assert_refused_once(run["root"], before, refused["code"], refused.get("command"))  # J1: the one event the refusal itself added
    assert prepare_stage(run["root"], REVIEWER, "--invocation-id", "reviewer-1", "--fresh-context", "yes")[0] == 0
    recorded = _events(run["root"])
    assert prepare_stage(run["root"], REVIEWER, "--invocation-id", "reviewer-1", "--fresh-context", "yes")[0] == 0  # the repeat writes nothing
    assert _events(run["root"]) == recorded and next_of(run) == ("automation_review", "submit", REVIEWER)


# --------------------------------------------------------------------------------------
# the review on the cycle of the agent: the session, the verdict, the evidence, the budget
# --------------------------------------------------------------------------------------

def _opened_reviewed(tmp_path: Path, verdict: str = "ПРИНЯТО") -> dict:
    from tests.test_review_two_commands import _open, _select_verdict, _verdict

    run = _generated_run(tmp_path)
    assert _open(run)[0] == 0
    code, selected = _select_verdict(run, _verdict(run, verdict))
    assert code == 0, selected
    return run


def test_prepare_and_submit_complete_the_session_and_the_effective_canonical_is_the_set(tmp_path: Path) -> None:
    from tests.test_review_two_commands import _ledger

    run = _opened_reviewed(tmp_path)
    ledger = _ledger(run)
    assert ledger["status"] == "COMPLETED" and [event["event_type"] for event in ledger["events"]] == [
        "REVIEW_SESSION_STARTED", "AUTHORITATIVE_VERDICT", "REVIEW_SESSION_COMPLETED"], ledger
    from tools import pilot_state

    effective = pilot_state.read_effective_canonical(run["run_root"], run["attempt_id"])
    assert effective["document_digest"].startswith("sha256:"), effective


def test_a_rejection_is_completed_the_same_way_and_has_no_effective_set(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_review_two_commands import _ledger
    from tools import orchestrate_test_case_revision as orchestrate, review_steps

    monkeypatch.setattr(orchestrate, "rework_rounds", lambda *_args: 0)  # with the rework on, one case of two sent back goes to the rework
    monkeypatch.setattr(review_steps, "rework_rounds", lambda *_args: 0)
    run = _opened_reviewed(tmp_path, "ТРЕБУЕТ ДОРАБОТКИ")
    assert _ledger(run)["events"][1]["verdict"] == "REJECTED"
    from tools import pilot_state

    effective = pilot_state.effective_canonical_or_reason(run["run_root"], run["attempt_id"])
    assert effective["effective"] is None, effective


def test_evidence_beyond_the_budget_is_refused_as_context_limit_and_the_abort_closes_the_branch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_cut_review import _evidence_verdict
    from tests.test_review_two_commands import _cycle, _open, _select_verdict
    from tools import step_limits

    run = _generated_run(tmp_path)
    from tools import orchestrate_test_case_revision as review

    monkeypatch.setattr(step_limits, "scan_context_budget", lambda _inventory, project: 0)  # the budget is exactly the package: no room for evidence,
    monkeypatch.setattr(review, "_nameable_bytes", lambda _inventory: 0)  # as a session an earlier version of the package opened
    assert _open(run)[0] == 0
    code, refused = _select_verdict(run, _evidence_verdict(run, "src/extra.py"))
    assert code == 2 and refused["code"] == "REVIEW_CONTEXT_LIMIT", refused
    code, aborted = _cycle("submit", run, "--abort", "REVIEW_CONTEXT_LIMIT")
    assert code == 0 and aborted["result"]["outcome"] == "ABORTED" and aborted["result"]["status"] == "REVIEW_CONTEXT_LIMIT", aborted
    code, closed = _select_verdict(run, _evidence_verdict(run, "src/extra.py"))  # the session is closed now: no more evidence
    assert code == 2 and closed["code"] == "REVIEW_CLOSED", closed


def test_a_budget_below_the_package_is_refused_at_prepare(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_review_two_commands import _open
    from tools import step_limits

    run = _generated_run(tmp_path)
    from tools import orchestrate_test_case_revision as review

    monkeypatch.setattr(step_limits, "scan_context_budget", lambda _inventory, project: -1)
    monkeypatch.setattr(review, "_nameable_bytes", lambda _inventory: -1)  # nor any file to hold
    before = _journal(run["run_root"])
    code, refused = _open(run)
    assert code == 2 and refused["code"] == "REVIEW_CONTEXT_LIMIT" and "smaller than the review package" in refused["message"] and refused["fix"], refused
    assert_refused_once(run["run_root"], before, refused["code"], "prepare")  # J1: the one event the refusal itself added


def test_the_reserve_of_the_budget_is_the_projects_context_batch_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_review_two_commands import _ledger, _open
    from tools import step_limits

    budgets = []
    for index, reserve in enumerate((4096, 8192)):
        run = _generated_run(tmp_path / str(index))
        asked = []
        monkeypatch.setattr(step_limits, "scan_context_budget", lambda _inventory, project, asked=asked, reserve=reserve: asked.append(project) or reserve)
        assert _open(run)[0] == 0
        assert asked == [run["project"].resolve()], asked  # .skillsrc limits.context_batch_bytes of this project
        budgets.append(_ledger(run)["context_budget_bytes"])
    assert budgets[1] - budgets[0] == 4096, budgets
