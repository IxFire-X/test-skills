"""The files the reviewer has read do not cost the review (v0.11): the room of the evidence, fixed when the review opens, holds every file of the inventory."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import helpers_run
from tests.helpers_review import open_review as _open, select_verdict as _select_verdict, verdict_file
from tests.test_cut_review import _evidence_verdict, _ledger_events
from tools import pilot_state, step_limits
from tools.run_report import build_report

WORDS = "файлов проекта"


def _big_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    """A generated run whose inventory holds a file of 300 000 bytes: more than the 256 KiB of room."""
    started = helpers_run.new_run

    def with_a_big_file(project: Path, *args: object, **kwargs: object):
        (project / "src" / "big.py").write_bytes(b"value = 1\n" * 30_000)
        return started(project, *args, **kwargs)

    monkeypatch.setattr(helpers_run, "new_run", with_a_big_file)
    return helpers_run.generated_run(tmp_path)


def _inventory(run: dict) -> list[dict]:
    path = next((run["run_root"] / "inventories").glob("*.json"))
    return json.loads(path.read_text(encoding="utf-8"))["files"]


def _given(run: dict) -> int:
    """The bytes of the evidence the ledger of the reviewer holds."""
    events = pilot_state.read_reviewer_session_ledger(run["run_root"], run["attempt_id"])["events"]
    return sum(event["byte_count"] for event in events if event["event_type"] == "EVIDENCE_PROVIDED")


def test_a_list_past_the_room_is_taken_and_the_csv_is_there(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _big_run(tmp_path, monkeypatch)
    assert _open(run)[0] == 0
    answer = _evidence_verdict(run, "src/big.py", "src/extra.py")
    code, checked = _select_verdict(run, answer, "--dry-run")  # the trial and the record answer the same
    assert code == 0, checked
    code, taken = _select_verdict(run, answer)
    assert code == 0 and _given(run) > 256 * 1024, taken
    assert list((run["run_root"] / "published").glob("*.csv"))


def test_every_file_of_the_inventory_at_once_is_taken(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The exact edge: no other room than the inventory itself, and the list is the whole of it."""
    monkeypatch.setattr(step_limits, "scan_context_budget", lambda _inventory, project: 0)
    run = helpers_run.generated_run(tmp_path)
    assert _open(run)[0] == 0
    rows = _inventory(run)
    code, taken = _select_verdict(run, _evidence_verdict(run, *[row["project_path"] for row in rows]))
    assert code == 0 and _given(run) == sum(row["size"] for row in rows), taken


def test_the_room_of_a_small_project_is_the_batch_as_before(tmp_path: Path) -> None:
    run = helpers_run.generated_run(tmp_path)
    assert _open(run)[0] == 0
    session = pilot_state.read_reviewer_session_ledger(run["run_root"], run["attempt_id"])
    assert session["context_budget_bytes"] - session["package_binding"]["base_package_byte_count"] == 256 * 1024


def test_a_second_list_past_the_rest_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A session an earlier version of the package opened: its room is the batch alone, and two lists share it."""
    from tools import orchestrate_test_case_revision as review

    monkeypatch.setattr(review, "_nameable_bytes", lambda _inventory: 0, raising=False)
    monkeypatch.setattr(step_limits, "scan_context_budget", lambda _inventory, project: 300_000)  # the big file alone
    run = _big_run(tmp_path, monkeypatch)
    assert _open(run)[0] == 0
    review.provide_reviewer_evidence(run["run_root"], run["attempt_id"], ["src/big.py"])
    with pytest.raises(ValueError, match="REVIEW_CONTEXT_LIMIT"):
        review.provide_reviewer_evidence(run["run_root"], run["attempt_id"], ["src/extra.py"])
    assert _ledger_events(run).count("EVIDENCE_PROVIDED") == 1


def test_a_small_context_batch_bytes_does_not_lose_the_review(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(step_limits, "scan_context_budget", lambda _inventory, project: 1)  # what ``limits.context_batch_bytes: 1`` gives
    run = helpers_run.generated_run(tmp_path)
    assert _open(run)[0] == 0
    code, taken = _select_verdict(run, _evidence_verdict(run, "src/extra.py"))
    assert code == 0, taken


def test_a_file_outside_the_inventory_is_refused_as_before(tmp_path: Path) -> None:
    run = helpers_run.generated_run(tmp_path)
    assert _open(run)[0] == 0
    code, refused = _select_verdict(run, _evidence_verdict(run, "src/nothing.py"))
    assert code == 2 and refused["code"] == "REVIEWER_EVIDENCE_PATH_UNKNOWN", refused


def test_the_same_list_again_adds_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.orchestrate_test_case_revision import provide_reviewer_evidence

    run = _big_run(tmp_path, monkeypatch)
    assert _open(run)[0] == 0
    for _ in range(2):  # as a submit cut after the evidence and repeated
        provide_reviewer_evidence(run["run_root"], run["attempt_id"], ["src/big.py"])
    assert _ledger_events(run).count("EVIDENCE_PROVIDED") == 1
    code, taken = _select_verdict(run, _evidence_verdict(run, "src/big.py"))
    assert code == 0 and _ledger_events(run).count("EVIDENCE_PROVIDED") == 1, taken


def test_the_report_says_how_much_was_read_past_the_room(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _big_run(tmp_path, monkeypatch)
    assert _open(run)[0] == 0
    assert _select_verdict(run, _evidence_verdict(run, "src/big.py"))[0] == 0
    review = build_report(run["run_root"].parent.parent, run["run_root"].name)[0]["review"]
    assert f"ревьюер прочёл 293 КБ {WORDS}" in review, review


def test_the_report_says_nothing_of_a_list_the_room_holds(tmp_path: Path) -> None:
    run = helpers_run.generated_run(tmp_path)
    assert _open(run)[0] == 0
    assert _select_verdict(run, _evidence_verdict(run, "src/extra.py"))[0] == 0
    assert WORDS not in str(build_report(run["run_root"].parent.parent, run["run_root"].name)[0]["review"])


def _extra(run: dict) -> Path:
    return run["run_root"].parent.parent / "src" / "extra.py"


@pytest.mark.parametrize("gone", [False, True])
def test_a_file_changed_while_the_reviewer_worked_is_named_and_the_same_answer_is_taken_once_it_is_back(tmp_path: Path, gone: bool) -> None:
    run = helpers_run.generated_run(tmp_path)
    assert _open(run)[0] == 0
    answer = _evidence_verdict(run, "src/extra.py")
    kept = _extra(run).read_bytes()
    _extra(run).unlink() if gone else _extra(run).write_bytes(kept + b"# changed\n")
    for flags in (("--dry-run",), ()):
        code, refused = _select_verdict(run, answer, *flags)
        assert code == 2 and refused["code"] == "REVIEWER_EVIDENCE_CHANGED" and "src/extra.py" in refused["message"], refused
        assert refused["family"] == "ASK_HUMAN" and "--abort" not in refused["fix"], refused  # no retry is spent, the review is not thrown away
    assert "EVIDENCE_PROVIDED" not in _ledger_events(run)
    _extra(run).write_bytes(kept)
    code, taken = _select_verdict(run, answer)
    assert code == 0, taken


def test_the_changed_file_taken_out_of_evidence_lets_the_review_pass(tmp_path: Path) -> None:
    run = helpers_run.generated_run(tmp_path)
    assert _open(run)[0] == 0
    _extra(run).write_bytes(_extra(run).read_bytes() + b"# changed\n")
    assert _select_verdict(run, _evidence_verdict(run, "src/extra.py"))[1]["code"] == "REVIEWER_EVIDENCE_CHANGED"
    code, taken = _select_verdict(run, verdict_file(run))  # its one path gone, the key goes too: an empty list is refused
    assert code == 0, taken
