"""J1: the journal of a run as the tests that compare it «before / after a refusal» see it.

Every refusal of a command that names its run appends one run-level ``COMMAND_REFUSED`` event (``tools.refusal_log.record_refusal``), so a
refusal that «writes nothing» no longer leaves the bytes of ``events.jsonl`` as they were.  A test of that kind compares the journal
WITHOUT those events (``journal_minus_refusals``) and then states the one event the refusal itself added (``assert_refused_once``) —
the check stays as strong as it was, and tests the new event besides.

A refusal that adds NO event (a broken journal, a run that does not exist yet, ``--dry-run``) is stated with ``assert_no_refusal_event``:
a missing event is a thing the test says, never a thing it skips.

Below them, the journal as the tests of its checks write and damage it: ``events.jsonl`` and the head that names its last line."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable


class Journal(bytes):
    """The journal minus its COMMAND_REFUSED lines; ``.refusals`` is the list of ``(command, code)`` the events held when it was read
    (detail from the line of ``refusals.jsonl`` the event's digest names; ``("?", "?")`` for an event whose line is gone)."""

    refusals: list[tuple[str, str]]


def _lines(run_root: Path) -> list[bytes]:
    return [line for line in (Path(run_root) / "events.jsonl").read_bytes().split(b"\n") if line]


def refusal_log(run_root: Path) -> list[tuple[str, str]]:
    """``(command, code)`` of every COMMAND_REFUSED event of the run, in the order of the journal."""
    by_digest: dict[str, dict] = {}
    path = Path(run_root) / "refusals.jsonl"
    if path.is_file():
        for line in path.read_bytes().split(b"\n"):
            if line.strip():
                try:
                    by_digest["sha256:" + hashlib.sha256(line).hexdigest()] = json.loads(line)
                except ValueError:
                    continue
    events = [json.loads(line) for line in _lines(run_root)]
    return [(str(by_digest.get(event["artifact_digest"], {}).get("command", "?")), str(by_digest.get(event["artifact_digest"], {}).get("code", "?")))
            for event in events if event["event_type"] == "COMMAND_REFUSED"]


def journal_minus_refusals(run_root: Path) -> Journal:
    kept = [line for line in _lines(run_root) if json.loads(line)["event_type"] != "COMMAND_REFUSED"]
    value = Journal(b"\n".join(kept) + (b"\n" if kept else b""))
    value.refusals = refusal_log(run_root)
    return value


def _seen(before: "Journal | list") -> int:
    return len(before.refusals if isinstance(before, Journal) else before)


def state_minus_refusals(run_root: Path) -> dict:
    """``derive_state`` without the COMMAND_REFUSED events (for the tests that compare the whole state before and after a refusal)."""
    from tools import pilot_state

    state = dict(pilot_state.derive_state(Path(run_root)))
    state["events"] = [event for event in state["events"] if event["event_type"] != "COMMAND_REFUSED"]
    return state


def files_minus_journal(run_root: Path) -> dict:
    """Every file of the run but the journal (``events.jsonl``, its head) and the line file of the refusals."""
    return {path: path.read_bytes() for path in Path(run_root).rglob("*")
            if path.is_file() and path.name not in {"refusals.jsonl", "events.jsonl", "journal-head.json"}}


def assert_refused_once(run_root: Path, before: "Journal | list", code: str, command: str | None = None) -> None:
    """Exactly one COMMAND_REFUSED event was added since ``before`` (a Journal, or the ``refusal_log`` read earlier) and it is the refusal
    ``code`` (of ``command`` when given)."""
    added = refusal_log(run_root)[_seen(before):]
    assert len(added) == 1, f"expected one COMMAND_REFUSED event since the snapshot, got {added}"
    got_command, got_code = added[0]
    assert got_code == code, f"the refusal event says {got_code}, the test expects {code}"
    assert command is None or got_command == command, f"the refusal event says command {got_command}, the test expects {command}"


def assert_refused_in_order(run_root: Path, before: "Journal | list", *expected: tuple[str, str]) -> None:
    """The refusals added since ``before`` are exactly ``expected`` — ``(command, code)`` pairs, in the order of the journal (a test whose
    snapshot spans several refusals)."""
    assert refusal_log(run_root)[_seen(before):] == list(expected)


def assert_no_refusal_event(run_root: Path, before: "Journal | list") -> None:
    """The refusal added no event: the journal could not take it (broken), the run did not exist, or the call was a dry run."""
    assert refusal_log(run_root)[_seen(before):] == []


def journal_events(run_root: Path) -> list[dict]:
    """The lines of the journal as they are written, unchecked."""
    return [json.loads(line) for line in _lines(run_root)]


def reseal_head(run_root: Path, **changes: Any) -> None:
    """The head of the journal with ``changes``, sealed again: a head that is whole by its own bytes."""
    from tools import run_store

    path = Path(run_root) / "journal-head.json"
    body = {**json.loads(path.read_bytes()), **changes}
    del body["digest"]
    path.write_bytes(run_store.canonical_bytes(run_store.sealed(body)))


def name_head(run_root: Path, seq: int) -> None:
    """The head as it stood after the event ``seq``."""
    reseal_head(run_root, seq=seq, event_digest=journal_events(run_root)[seq - 1]["digest"])


def rewrite_journal(run_root: Path, events: list[dict]) -> None:
    """``events`` written as the journal of the run — numbered, chained and sealed again, the head naming the last: a journal whole by
    its own bytes, so only what its events say is left to refuse."""
    from tools import run_store

    lines: list[bytes] = []
    previous = None
    for seq, event in enumerate(events, 1):
        sealed = run_store.sealed({**{key: value for key, value in event.items() if key != "digest"}, "seq": seq, "prev_digest": previous})
        previous = sealed["digest"]
        lines.append(run_store.canonical_bytes(sealed))
    (Path(run_root) / "events.jsonl").write_bytes(b"".join(lines))
    reseal_head(run_root, seq=len(lines), event_digest=previous)


def forge_line(run_root: Path, seq: int = 2) -> None:
    """The line ``seq`` of the journal in other bytes: the same JSON, not canonical."""
    path = Path(run_root) / "events.jsonl"
    lines = path.read_bytes().splitlines(keepends=True)
    lines[seq - 1] = lines[seq - 1].replace(b'"seq":', b'"seq": ', 1)
    path.write_bytes(b"".join(lines))


def forge_after(monkeypatch: Any, owner: Any, name: str, run_of: Callable[..., Any]) -> list[Path]:
    """``forge_line`` once, right after ``owner.name`` returns for arguments ``run_of`` names a run for.  Hooked on what a command does
    last, the damage lies behind every read of the command: only the full check on leaving its block can meet it.  The list holds the run
    once it is forged."""
    original = getattr(owner, name)
    forged: list[Path] = []

    def hooked(*args: Any, **kwargs: Any) -> Any:
        result = original(*args, **kwargs)
        run_root = run_of(*args)
        if run_root is not None and not forged:
            forged.append(Path(run_root))
            forge_line(forged[0])
        return result

    monkeypatch.setattr(owner, name, hooked)
    return forged


def unreadable_after_write(monkeypatch: Any) -> None:
    """The journal cannot be read once it has been replaced: the one read after the write of an event fails."""
    from tools import run_journal

    write, read = run_journal.atomic_write_confined_bytes_at_root, run_journal.read_confined_bytes
    replaced: list[Path] = []

    def replacing(project: Path, root: Path, target: Path, data: bytes) -> None:
        write(project, root, target, data)
        if target.name == "events.jsonl":
            replaced.append(target)

    def reading(project: Path, root: Path, target: Path) -> bytes | None:
        if target in replaced:
            raise OSError("injected read fault")
        return read(project, root, target)

    monkeypatch.setattr(run_journal, "atomic_write_confined_bytes_at_root", replacing)
    monkeypatch.setattr(run_journal, "read_confined_bytes", reading)
