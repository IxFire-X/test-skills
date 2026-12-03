"""v0.9, A2: the journal of a run is one file replaced whole and a head that names its last event — a test a class of damage of the
strictness table (rows 1–3, 5–7, 10, 12, 13), and a writer killed between its two steps."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tools import confined_output, pilot_state, run_journal, run_lock, run_store

ROOT = Path(__file__).resolve().parents[1]
HEAD = "journal-head.json"


def _note(root: Path, number: int) -> dict[str, Any]:
    """One event that any run takes at any time."""
    return pilot_state.append_event(root, "COMMAND_REFUSED", actor="controller", artifact_digest="sha256:" + str(number) * 64)


def _run(tmp_path: Path) -> Path:
    """A run of three events."""
    run = pilot_state.create_run(tmp_path, "cases-only-v1", {"request_id": "head", "execution_requested": False})
    root = Path(run["run_root"])
    _note(root, 1)
    _note(root, 2)
    return root


def _lines(root: Path) -> list[bytes]:
    return (root / "events.jsonl").read_bytes().splitlines(keepends=True)


def _sealed_again(data: bytes, **changes: Any) -> bytes:
    body = {**json.loads(data), **changes}
    del body["digest"]
    return run_store.canonical_bytes(run_store.sealed(body))


def _head(root: Path, **changes: Any) -> None:
    (root / HEAD).write_bytes(_sealed_again((root / HEAD).read_bytes(), **changes))


def _named(root: Path, seq: int) -> None:
    """The head as it stood after the event ``seq``."""
    _head(root, seq=seq, event_digest=json.loads(_lines(root)[seq - 1])["digest"])


def _damaged(root: Path) -> None:
    with pytest.raises(run_lock.JournalRefusal) as refused:
        pilot_state.derive_state(root)
    assert refused.value.code == "JOURNAL_CORRUPT"


def test_the_head_names_the_last_event(tmp_path: Path) -> None:
    root = _run(tmp_path)
    head = json.loads((root / HEAD).read_bytes())
    assert (head["seq"], head["event_digest"]) == (3, json.loads(_lines(root)[-1])["digest"])
    assert sorted(path.name for path in root.iterdir() if path.name.startswith(("events", "pending"))) == ["events.jsonl"]


def test_a_last_line_sealed_again_is_not_the_one_the_head_names(tmp_path: Path) -> None:
    root = _run(tmp_path)
    lines = _lines(root)
    (root / "events.jsonl").write_bytes(b"".join([*lines[:-1], _sealed_again(lines[-1], artifact_digest="sha256:" + "9" * 64)]))
    _damaged(root)


@pytest.mark.parametrize("kept", [(0, 2), (0, 2, 1), (0, 1, 1, 2)], ids=["dropped", "swapped", "doubled"])
def test_a_line_moved_in_the_middle_breaks_the_chain(tmp_path: Path, kept: tuple[int, ...]) -> None:
    root = _run(tmp_path)
    lines = _lines(root)
    (root / "events.jsonl").write_bytes(b"".join(lines[index] for index in kept))
    _damaged(root)


def test_a_journal_cut_alone_is_shorter_than_its_head(tmp_path: Path) -> None:
    root = _run(tmp_path)
    (root / "events.jsonl").write_bytes(b"".join(_lines(root)[:-1]))
    _damaged(root)


@pytest.mark.parametrize("damage", [
    lambda root: (root / HEAD).unlink(),
    lambda root: _named(root, 1),
    lambda root: _head(root, seq=4),
    lambda root: _head(root, seq=3.0),
    lambda root: _head(root, event_digest="sha256:" + "9" * 64),
    lambda root: _head(root, run_id="f" * 32),
    lambda root: (root / HEAD).write_bytes((root / HEAD).read_bytes() + b" "),
    lambda root: (root / HEAD).write_bytes((root / HEAD).read_bytes().replace(b"{", b'{"seq":3,', 1)),
], ids=["gone", "two behind", "ahead", "its number no integer", "not that event", "of another run", "not canonical", "a key twice"])
def test_a_head_that_does_not_witness_the_journal_is_damage(tmp_path: Path, damage: Any) -> None:
    root = _run(tmp_path)
    damage(root)
    _damaged(root)


def test_a_head_one_line_behind_is_read_and_finished_by_the_next_writer(tmp_path: Path) -> None:
    root = _run(tmp_path)
    _named(root, 2)
    behind = (root / HEAD).read_bytes()
    assert len(pilot_state.derive_state(root)["events"]) == 3 and (root / HEAD).read_bytes() == behind  # a reader writes nothing
    _note(root, 3)
    assert json.loads((root / HEAD).read_bytes())["seq"] == 4


def _failing_write(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    write = confined_output.atomic_write_confined_bytes_at_root

    def refuse(project: Path, root: Path, target: Path, data: bytes) -> None:
        if target.name == name:
            raise OSError("the disk")
        write(project, root, target, data)

    monkeypatch.setattr(run_journal, "atomic_write_confined_bytes_at_root", refuse)


def test_a_journal_that_was_not_written_leaves_the_run_as_it_was(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _run(tmp_path)
    before = (_lines(root), (root / HEAD).read_bytes())
    _failing_write(monkeypatch, "events.jsonl")
    with pytest.raises(run_lock.JournalRefusal) as refused:
        _note(root, 3)
    assert refused.value.code == "PUBLICATION_UNKNOWN" and (_lines(root), (root / HEAD).read_bytes()) == before


def test_a_head_that_was_not_written_is_said_and_finished_later(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _run(tmp_path)
    with monkeypatch.context() as patch:
        _failing_write(patch, HEAD)
        with pytest.raises(run_lock.JournalRefusal) as refused:
            _note(root, 3)
    assert refused.value.code == "PUBLICATION_UNKNOWN" and len(_lines(root)) == 4
    assert _note(root, 3)["seq"] == 4 and len(_lines(root)) == 4  # the same command again: the event is there, its head is finished
    assert json.loads((root / HEAD).read_bytes())["seq"] == 4


KILLED = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from tools import confined_output, pilot_state
replace = confined_output._replace_output
def dying(target, temporary, handle):
    if target.name == sys.argv[3]:
        os._exit(7)
    replace(target, temporary, handle)
confined_output._replace_output = dying
pilot_state.append_event(Path(sys.argv[2]), "COMMAND_REFUSED", actor="controller", artifact_digest="sha256:" + "3" * 64)
"""


@pytest.mark.parametrize("at, events", [("events.jsonl", 3), (HEAD, 4)], ids=["before the journal is replaced", "between the journal and the head"])
def test_a_writer_killed_between_its_steps_leaves_a_run_that_goes_on(tmp_path: Path, at: str, events: int) -> None:
    root = _run(tmp_path)
    done = subprocess.run([sys.executable, "-B", "-c", KILLED, str(ROOT), str(root), at], capture_output=True, text=True)
    assert done.returncode == 7, done.stderr
    assert len(pilot_state.derive_state(root)["events"]) == events
    _note(root, 4)
    state = pilot_state.derive_state(root)
    assert len(state["events"]) == events + 1 and json.loads((root / HEAD).read_bytes())["seq"] == events + 1


def test_a_head_changed_inside_a_closure_is_caught_on_leaving_it(tmp_path: Path) -> None:
    root = _run(tmp_path)
    with pytest.raises(run_lock.JournalRefusal) as refused:
        with pilot_state.closure_cache():
            pilot_state.derive_state(root)
            pilot_state.derive_state(root)  # the state of the same journal is not derived again
            _named(root, 1)
    assert refused.value.code == "JOURNAL_CORRUPT"


def test_a_head_behind_a_link_is_damage(tmp_path: Path) -> None:
    root = _run(tmp_path)
    elsewhere = tmp_path / "head-elsewhere.json"
    elsewhere.write_bytes((root / HEAD).read_bytes())
    (root / HEAD).unlink()
    try:
        (root / HEAD).symlink_to(elsewhere)
    except OSError:
        pytest.skip("this account makes no symbolic links")
    _damaged(root)
