"""v0.9, A2: a published file is bound by one event with its kind and the inputs of an attempt by one freeze — a test a row of the
strictness table (rows 8, 9, 20, 23, 25, 27)."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
from helpers import phase_two_baseline

from tests.journal_helpers import journal_events, rewrite_journal
from tools import pilot_state, run_lock

DIGEST = "sha256:" + "d" * 64


def _selected(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    root = Path(pilot_state.create_run(tmp_path, "cases-only-v1", {"request_id": "one", "execution_requested": False})["run_root"])
    pilot_state.append_event(root, "MODULE_SELECTED", actor="controller", artifact_digest=pilot_state.module_selection_digest(tmp_path, "."))
    return root, {"project": str(tmp_path.resolve()), "module": ".", "policy_profile": "cases-only-v1"}


def _attempt(tmp_path: Path) -> tuple[Path, str]:
    root, identity = _selected(tmp_path)
    return root, pilot_state.create_attempt(root, identity, phase_two_baseline(root, tmp_path, identity))["attempt_id"]


def _bind(root: Path, attempt_id: str, name: str, kind: str) -> str:
    digest = "sha256:" + hashlib.sha256(name.encode()).hexdigest()
    pilot_state.bind_bytes(root, attempt_id, root / "artifacts" / attempt_id / name, name.encode(), digest=digest, kind=kind, label="test artifact")
    return digest


def _forged(root: Path, *changes: dict[str, Any]) -> None:
    """The journal with lines added, whole by its own bytes: each the last line with ``changes`` (a ``None`` takes the field out)."""
    events = journal_events(root)
    for change in changes:
        events.append({key: value for key, value in {**events[-1], **change}.items() if value is not None})
    rewrite_journal(root, events)


def _damaged(root: Path) -> None:
    with pytest.raises(run_lock.JournalRefusal) as refused:
        pilot_state.derive_state(root)
    assert refused.value.code == "JOURNAL_CORRUPT"


def test_a_published_file_is_one_event_with_its_kind(tmp_path: Path) -> None:
    root, attempt_id = _attempt(tmp_path)
    before = len(journal_events(root))
    digest = _bind(root, attempt_id, "a", "left-before-review")
    added = journal_events(root)[before:]
    assert [(row["event_type"], row["kind"], row["artifact_digest"]) for row in added] == [("ARTIFACT_PUBLISHED", "left-before-review", digest)]


@pytest.mark.parametrize("dead", ["ARTIFACT_READ_BACK", "INVENTORY_READY", "SNAPSHOT_BOUND", "PROCESS_STOPPED", "RETAINED_NATIVE_RERUN"])
def test_a_line_of_a_removed_type_is_damage(tmp_path: Path, dead: str) -> None:
    root, attempt_id = _attempt(tmp_path)
    _bind(root, attempt_id, "a", "left-before-review")
    _forged(root, {"event_type": dead, "kind": None, **({"attempt_id": None} if dead in {"INVENTORY_READY", "SNAPSHOT_BOUND"} else {})})
    _damaged(root)


@pytest.mark.parametrize("change", [{"kind": None, "artifact_digest": DIGEST}, {"batch_id": "left-v1", "kind": "scope-decision"},
                                    {"event_type": "WAITING_FOR_MODEL"}], ids=["without its kind", "with a batch", "a kind on another event"])
def test_a_publication_of_another_shape_is_damage(tmp_path: Path, change: dict[str, Any]) -> None:
    root, attempt_id = _attempt(tmp_path)
    _bind(root, attempt_id, "a", "left-before-review")
    _forged(root, change)
    _damaged(root)


def test_a_second_fact_of_a_kind_is_refused_and_writes_nothing(tmp_path: Path) -> None:
    root, attempt_id = _attempt(tmp_path)
    _bind(root, attempt_id, "a", "left-before-review")
    before = (root / "events.jsonl").read_bytes()
    with pytest.raises(ValueError, match="second publication"):
        _bind(root, attempt_id, "b", "left-before-review")
    assert (root / "events.jsonl").read_bytes() == before


def test_a_journal_with_two_facts_of_a_kind_is_damage(tmp_path: Path) -> None:
    root, attempt_id = _attempt(tmp_path)
    _bind(root, attempt_id, "a", "left-before-review")
    _forged(root, {"artifact_digest": DIGEST})
    _damaged(root)


def test_the_revisions_of_the_ledger_are_all_facts(tmp_path: Path) -> None:
    root, attempt_id = _attempt(tmp_path)
    first, second = _bind(root, attempt_id, "a", "reviewer-ledger"), _bind(root, attempt_id, "b", "reviewer-ledger")
    assert [row["artifact_digest"] for row in pilot_state.derive_state(root)["events"] if row.get("kind") == "reviewer-ledger"] == [first, second]


def test_a_receipt_is_a_fact_only_by_a_publication_of_its_kind(tmp_path: Path) -> None:
    root, attempt_id = _attempt(tmp_path)
    facts = {"attempt_state": "WAITING_FOR_MODEL", "completion": None, "verification": None, "coverage": None}
    digest = pilot_state.publish_attempt_receipt(root, attempt_id, "structured-result", facts)["digest"]  # the file, no event
    read = lambda: pilot_state.read_attempt_receipt(root, attempt_id, "structured-result", "ARTIFACT_PUBLISHED")  # noqa: E731
    with pytest.raises(ValueError, match="unbound factual receipt"):
        read()
    pilot_state.append_event(root, "ARTIFACT_PUBLISHED", actor="controller", attempt_id=attempt_id, artifact_digest=digest, kind="effective-canonical")
    with pytest.raises(ValueError, match="unbound factual receipt"):
        read()
    pilot_state.append_event(root, "ARTIFACT_PUBLISHED", actor="controller", attempt_id=attempt_id, artifact_digest=digest, kind="structured-result")
    assert read()["digest"] == digest


def test_an_inventory_no_frozen_baseline_names_is_not_taken(tmp_path: Path) -> None:
    root, identity = _selected(tmp_path)
    first = phase_two_baseline(root, tmp_path, identity)
    (tmp_path / "added.py").write_text("x = 1\n", encoding="utf-8")
    second = phase_two_baseline(root, tmp_path, identity)
    rewrite_journal(root, journal_events(root)[:-1])  # the second pair lies whole in the run, its freeze is not in the journal
    assert pilot_state.frozen_inventory(tmp_path.resolve(), root, first["inventory_digest"])["digest"] == first["inventory_digest"]
    with pytest.raises(ValueError, match="unbound frozen inventory"):
        pilot_state.frozen_inventory(tmp_path.resolve(), root, second["inventory_digest"])
