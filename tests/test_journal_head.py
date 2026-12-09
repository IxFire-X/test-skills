"""v0.9, A2: the journal of a run is one file replaced whole and a head that names its last event — the damages of the two (a row each of
``DAMAGES``; strictness table rows 1–3, 5–7, 10, 12, 13), refused by the code and by the commands, and a writer killed between its two
steps."""
from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.helpers import prepare_stage
from tests.helpers_cli import run_cli
from tests.journal_helpers import forge_line, name_head, reseal_head
from tests.snapshots import tree
from tools import confined_output, pilot_state, run_journal, run_lock, run_store

ROOT = Path(__file__).resolve().parents[1]
HEAD = "journal-head.json"
OTHER = "sha256:" + "9" * 64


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


def _journal(root: Path, change: Callable[[list[bytes]], list[bytes]]) -> None:
    (root / "events.jsonl").write_bytes(b"".join(change(_lines(root))))


def _damaged(root: Path) -> None:
    with pytest.raises(run_lock.JournalRefusal) as refused:
        pilot_state.derive_state(root)
    assert refused.value.code == "JOURNAL_CORRUPT"


def test_the_head_names_the_last_event(tmp_path: Path) -> None:
    root = _run(tmp_path)
    head = json.loads((root / HEAD).read_bytes())
    assert (head["seq"], head["event_digest"]) == (3, json.loads(_lines(root)[-1])["digest"])
    assert sorted(path.name for path in root.iterdir() if path.name.startswith(("events", "pending"))) == ["events.jsonl"]


def _changed(path: Path, change: Callable[[bytes], bytes]) -> None:
    path.write_bytes(change(path.read_bytes()))


DAMAGES: dict[str, Callable[[Path], Any]] = {
    "the last line sealed again": lambda root: _journal(root, lambda lines: [*lines[:-1], _sealed_again(lines[-1], artifact_digest=OTHER)]),
    "a line dropped": lambda root: _journal(root, lambda lines: [lines[0], lines[2]]),
    "two lines swapped": lambda root: _journal(root, lambda lines: [lines[0], lines[2], lines[1]]),
    "a line doubled": lambda root: _journal(root, lambda lines: [lines[0], lines[1], lines[1], lines[2]]),
    "the journal cut by a line": lambda root: _journal(root, lambda lines: lines[:-1]),
    "a line in other bytes": lambda root: forge_line(root, 3),
    "a space after the journal": lambda root: _changed(root / "events.jsonl", lambda data: data + b" "),
    "a key twice in a line": lambda root: _changed(root / "events.jsonl", lambda data: data.replace(b'"seq":1', b'"seq":1,"seq":1')),
    "another journal": lambda root: (root / "events.jsonl").write_bytes(b"other\n"),
    "no head": lambda root: (root / HEAD).unlink(),
    "a head two behind": lambda root: name_head(root, 1),
    "a head ahead": lambda root: reseal_head(root, seq=4),
    "a head with a number no integer": lambda root: reseal_head(root, seq=3.0),
    "a head of another event": lambda root: reseal_head(root, event_digest=OTHER),
    "a head of another run": lambda root: reseal_head(root, run_id="f" * 32),
    "a head of another version": lambda root: reseal_head(root, schema_version="2.0.0"),
    "a head with a field more": lambda root: reseal_head(root, event_path="events/0000000009.json"),
    "a head not canonical": lambda root: _changed(root / HEAD, lambda data: data + b" "),
    "a key twice in the head": lambda root: _changed(root / HEAD, lambda data: data.replace(b"{", b'{"seq":3,', 1)),
}


@pytest.mark.parametrize("damage", DAMAGES.values(), ids=list(DAMAGES))
def test_a_damaged_journal_or_head_is_refused_and_nothing_is_written(tmp_path: Path, damage: Callable[[Path], Any]) -> None:
    root = _run(tmp_path)
    damage(root)
    before = tree(root)
    for call in (lambda: pilot_state.derive_state(root), lambda: _note(root, 3)):  # a reader and a writer
        with pytest.raises(run_lock.JournalRefusal, match="event journal") as refused:
            call()
        assert refused.value.code == "JOURNAL_CORRUPT" and tree(root) == before
    status = run_cli("tools.run_pipeline", "status", "--project", tmp_path, "--run", root.name)
    assert json.loads(status.stdout)["code"] == "JOURNAL_CORRUPT" and tree(root) == before
    assert prepare_stage(root, "tc-generator:b1")[1]["code"] == "JOURNAL_CORRUPT" and tree(root) == before


def test_a_head_one_line_behind_is_read_and_finished_by_the_next_writer(tmp_path: Path) -> None:
    root = _run(tmp_path)
    name_head(root, 2)
    before = tree(root)
    assert len(pilot_state.derive_state(root)["events"]) == 3 and tree(root) == before  # a reader writes nothing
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
            name_head(root, 1)
    assert refused.value.code == "JOURNAL_CORRUPT"


def test_a_journal_gone_inside_a_closure_is_caught_on_leaving_it(tmp_path: Path) -> None:
    root = _run(tmp_path)
    with pytest.raises(run_lock.JournalRefusal) as refused:
        with pilot_state.closure_cache():
            pilot_state.derive_state(root)
            pilot_state.derive_state(root)
            (root / "events.jsonl").unlink()
    assert refused.value.code == "JOURNAL_CORRUPT"


def test_a_closure_that_read_no_journal_leaves_quietly(tmp_path: Path) -> None:
    with pilot_state.closure_cache():
        pass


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
