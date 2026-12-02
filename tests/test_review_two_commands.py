"""P2 on the cycle of the agent: the review of the cases is ``prepare --stage tc-reviewer:canonical`` then the answer in its slot and ``submit``.

- ``prepare`` publishes an unpublished candidate itself and leaves the events of the review (candidate, request, model request), the boundary, the ledger;
- ``submit`` records the answer, completes the session and selects; the stage keeps its one retry (``--transport-attempts 2``);
- a ``submit`` without a slot, after the attempt is closed, a wrong answer: refused with its code, nothing written;
- ``submit --dry-run`` runs every check of the verdict and writes nothing, byte for byte, refusals included.

The cycle the tests of other files use too — ``open_review``, ``select_verdict`` — is in ``tests/helpers_review.py``."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.test_review_requested import build_generated_run, _generated_run, _journal, _put, _review_answer
from tests.journal_helpers import assert_refused_once
from tests import helpers_canon
from tests.helpers_review import bundles_root as _bundles, review_cycle as _cycle, open_review as _open, candidate_file as _candidate_file
from tests.helpers_review import verdict_file as _verdict, verdict_to_slot as _slot, select_verdict as _select_verdict, review_events as _events
from tests.helpers_review import event_shape as _shape, review_ledger_of as _ledger, autofix_file as _autofix


def _flags(run: dict) -> list[str]:
    return ["--run-root", str(run["run_root"]), "--attempt", run["attempt_id"]]


def _tree(root: Path) -> dict[str, bytes]:
    return {str(path.relative_to(root)): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


def _boundary(run: dict) -> dict:
    from tools import pilot_state

    return pilot_state.read_attempt_receipt(run["run_root"], run["attempt_id"], "reviewer-session-boundary", "ARTIFACT_READ_BACK")["record"]


# --------------------------------------------------------------------------------------
# prepare: the events of the review, the unpublished candidate
# --------------------------------------------------------------------------------------

def test_prepare_and_submit_leave_the_events_of_the_review(tmp_path: Path) -> None:
    run = _generated_run(tmp_path)
    assert not any(row[1] == "assembly" for row in _shape(run["run_root"]))
    code, opened = _open(run)
    assert code == 0, opened
    code, selected = _select_verdict(run, _verdict(run))
    assert code == 0 and selected["result"]["status"] == "EFFECTIVE_SELECTED", selected
    stages = [row for row in _shape(run["run_root"]) if row[1] in {"assembly", "tc-reviewer:canonical"}]
    assert [row[0] for row in stages] == ["CANDIDATE_PUBLISHED", "REVIEW_REQUESTED", "MODEL_REQUESTED", "MODEL_RESPONSE_RECEIVED"], stages
    assert _ledger(run)["status"] == "COMPLETED" and _boundary(run)["host_isolation"]["fresh_context"] is True


def test_prepare_without_the_fresh_context_statement_is_refused_before_it_writes(tmp_path: Path) -> None:
    run = _generated_run(tmp_path)
    before = _journal(run["run_root"])
    code, refused = _open(run, fresh=None)
    assert code == 2 and refused["code"] == "FRESH_CONTEXT_REQUIRED", refused
    assert "--fresh-context yes" in refused["fix"] and "accept-self-review" in refused["fix"], refused
    assert _journal(run["run_root"]) == before
    assert_refused_once(run["run_root"], before, refused["code"], refused.get("command"))  # J1: the one event the refusal itself added


def test_a_run_that_admitted_self_review_opens_with_fresh_context_no(tmp_path: Path) -> None:
    run = build_generated_run(tmp_path, self_review=True)
    code, opened = _open(run, fresh="no")
    assert code == 0, opened
    assert _boundary(run)["host_isolation"]["fresh_context"] is False
    code, selected = _select_verdict(run, _verdict(run))
    assert code == 0 and selected["result"]["status"] == "EFFECTIVE_SELECTED", selected
    # the host that does say yes keeps its word
    other = build_generated_run(tmp_path / "other", self_review=True)
    assert _open(other, fresh="yes")[0] == 0
    assert _boundary(other)["host_isolation"]["fresh_context"] is True
    assert _boundary(other)["host_isolation"]["evidence_digest"] != _boundary(run)["host_isolation"]["evidence_digest"]  # the statement is part of the evidence


# --------------------------------------------------------------------------------------
# submit
# --------------------------------------------------------------------------------------

def test_submit_with_no_answer_in_the_slot_says_so_and_writes_nothing(tmp_path: Path) -> None:
    run = _generated_run(tmp_path)
    assert _open(run)[0] == 0
    before = _journal(run["run_root"])
    code, refused = _cycle("submit", run)
    assert code == 2 and refused["code"] == "ANSWER_FILE_UNREADABLE", refused
    assert _journal(run["run_root"]) == before
    assert_refused_once(run["run_root"], before, refused["code"], refused.get("command"))  # J1: the one event the refusal itself added


def _wrong_verdict(run: dict) -> str:
    _candidate_file(run)
    candidate = json.loads((run["tmp"] / "candidate.json").read_bytes())
    wrong = json.loads(Path(_review_answer(run)).read_bytes())
    wrong["artifacts"]["validation_report"]["reviewed_case_ids"] = [candidate["test_cases"][0]["case_id"]]  # not every case
    return _put(run["tmp"] / "bad.json", wrong)


def test_a_bad_verdict_keeps_the_one_retry(tmp_path: Path) -> None:
    run = _generated_run(tmp_path)
    assert _open(run)[0] == 0
    bad = _wrong_verdict(run)
    before = _journal(run["run_root"])
    code, refused = _select_verdict(run, bad)
    assert code == 2 and "REVIEW_DECISION_INVALID" in refused["message"] and "--transport-attempts 2" in refused["fix"], refused
    assert _journal(run["run_root"]) == before and _ledger(run)["status"] == "WAITING"
    assert_refused_once(run["run_root"], before, refused["code"], refused.get("command"))  # J1: the one event the refusal itself added
    code, retried = _select_verdict(run, _review_answer(run), "--transport-attempts", "2")
    assert code == 0 and retried["result"]["status"] == "EFFECTIVE_SELECTED", retried
    response = next(row for row in _events(run["run_root"]) if row["event_type"] == "MODEL_RESPONSE_RECEIVED" and row["stage_instance_id"] == "tc-reviewer:canonical")
    assert response["transport_attempts"] == 2


# --------------------------------------------------------------------------------------
# --dry-run
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize("verdict", ["ПРИНЯТО", "ТРЕБУЕТ ДОРАБОТКИ", "AUTO_FIX_APPLIED"])
def test_dry_run_changes_nothing_byte_for_byte(tmp_path: Path, verdict: str) -> None:
    run = _generated_run(tmp_path)
    assert _open(run)[0] == 0
    answer = _autofix(run) if verdict == "AUTO_FIX_APPLIED" else _verdict(run, verdict)
    _slot(run, answer)
    before = _tree(run["run_root"]), _tree(run["project"])
    code, dry = _select_verdict(run, answer, "--dry-run")
    assert code == 0 and dry["dry_run"] is True and dry["status"] == "ok", dry
    assert _tree(run["run_root"]) == before[0] and _tree(run["project"]) == before[1]  # the journal, the ledger, the bundles, tmp: all
    expected = {"ПРИНЯТО": "EFFECTIVE_SELECTED", "ТРЕБУЕТ ДОРАБОТКИ": "REWORK_PENDING", "AUTO_FIX_APPLIED": "EFFECTIVE_SELECTED"}[verdict]
    assert dry["result"]["status"] == expected, dry
    would = dry["result"]["would_publish"]
    assert would["reviewer_ledger"]["status"] == "COMPLETED"
    if verdict == "AUTO_FIX_APPLIED":
        assert would["effective_source"]["revision"] == 2
    # the real call afterwards gives the very result the dry run announced
    code, real = _select_verdict(run, answer)
    assert code == 0 and real["result"]["status"] == expected, real
    assert real["result"]["effective_source"] == dry["result"]["effective_source"]


def test_dry_run_of_a_wrong_verdict_refuses_and_still_writes_nothing(tmp_path: Path) -> None:
    """Nothing of the run changes — no journal, no refusals.jsonl, no answer; the refusal of the check is a line of dry-run-refusals.jsonl
    (campaign v0.8 C1, finding 5), the one file the dry run adds."""
    run = _generated_run(tmp_path)
    assert _open(run)[0] == 0
    bad = _wrong_verdict(run)
    _slot(run, bad)
    before = _tree(run["run_root"]), _tree(run["project"])
    code, refused = _select_verdict(run, bad, "--dry-run")
    assert code == 2 and "REVIEW_DECISION_INVALID" in refused["message"], refused
    line = "dry-run-refusals.jsonl"
    after = _tree(run["run_root"]), _tree(run["project"])
    assert {key: value for key, value in after[0].items() if key != line} == before[0] and line in after[0]
    assert {key: value for key, value in after[1].items() if not key.endswith(line)} == before[1]


def test_dry_run_after_the_selection_writes_nothing_either(tmp_path: Path) -> None:
    run = _generated_run(tmp_path)
    assert _open(run)[0] == 0
    answer = _verdict(run)
    code, real = _select_verdict(run, answer)
    assert code == 0, real
    _slot(run, answer)
    before = _tree(run["run_root"]), _tree(run["project"])
    code, dry = _select_verdict(run, answer, "--dry-run")
    assert code == 0 and dry["dry_run"] is True, dry
    assert _tree(run["run_root"]) == before[0] and _tree(run["project"]) == before[1]


# --------------------------------------------------------------------------------------
# the normalization of P1-fix2 on the path of prepare (hunt 6.1)
# --------------------------------------------------------------------------------------

def test_prepare_publishes_the_candidate_of_an_answer_with_a_mixed_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The answer of a batch that lists requirement ids and categories out of order is stored in order (submit) and assembled
    in order (assemble_candidate); prepare, which assembles from the journal, publishes it and opens the review — the one
    assembly per process does not go round the normalization."""

    real = helpers_canon.batch_fragment

    def mixed(plan, context, index):
        fragment = real(plan, context, index)
        if index != 0:
            return fragment
        first = fragment["requirements"][0]
        second = dict(first, requirement_id=first["requirement_id"] + "-B", display_order=100)
        fragment["requirements"].append(second)
        fragment["source_to_canonical_mappings"][0]["canonical_requirement_ids"].append(second["requirement_id"])
        fragment["test_cases"][0]["requirement_ids"] = [second["requirement_id"], first["requirement_id"]]
        fragment["test_cases"][0]["categories"] = ["functional", "positive"]
        fragment = copy.deepcopy(fragment)
        fragment["digest"] = ""  # empty: the code puts it
        return fragment

    monkeypatch.setattr(helpers_canon, "batch_fragment", mixed)
    run = build_generated_run(tmp_path)
    code, opened = _open(run)
    assert code == 0 and opened["status"] == "ok", opened
    assert _shape(run["run_root"])[-1][0] == "MODEL_REQUESTED"
    from tools.orchestrate_test_case_revision import journal_assembly

    candidate = journal_assembly(run["run_root"], run["attempt_id"])[0]
    case = candidate["test_cases"][0]
    assert case["categories"] == ["positive", "functional"] or case["categories"] != ["functional", "positive"], case["categories"]
    assert case["requirement_ids"] == sorted(case["requirement_ids"], key=[row["requirement_id"] for row in candidate["requirements"]].index)
    assert _select_verdict(run, _verdict(run))[0] == 0
