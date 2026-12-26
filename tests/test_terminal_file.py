"""v0.9 A2-г: the closure of an attempt in two files — the frozen pre-finalization trace and ``closure/<attempt>/terminal.json`` with the
finalization, the result and the derived trace.  A repeated finish on a damaged closure: ``test_finalization_lifecycle``."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import pytest

from tests.helpers_mode_b import cases_only_effective
from tools import finalize_attempt, pilot_state
from tools.finalize_attempt import finalize_durable_branch_attempt
from tools.run_facts import _durable_status_facts


class _Cut(RuntimeError):
    pass


@pytest.fixture
def cut(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str, dict]:
    """A run of cases whose finish stopped before it wrote the terminal file: ``(run root, attempt id, the file it was about to write)``."""
    root, attempt_id = cases_only_effective(tmp_path)
    original, built = finalize_attempt.publish_closure_artifact, []

    def stop(run_root: Path, attempt: str, kind: str, artifact: Any) -> Any:
        if kind == "terminal":
            built.append(json.loads(json.dumps(artifact)))
            raise _Cut
        return original(run_root, attempt, kind, artifact)

    monkeypatch.setattr(finalize_attempt, "publish_closure_artifact", stop)
    with pytest.raises(_Cut):
        finalize_durable_branch_attempt(root, attempt_id)
    monkeypatch.setattr(finalize_attempt, "publish_closure_artifact", original)
    return root, attempt_id, built[0]


def _sealed_again(value: dict, change: Callable[[dict], Any]) -> dict:
    body = json.loads(json.dumps(value))
    body.pop("digest")
    change(body)
    return pilot_state.sealed(body)


def _forged(record: dict, section: str, change: Callable[[dict], Any]) -> dict:
    return _sealed_again(record, lambda body: body.__setitem__(section, _sealed_again(body[section], change)))


def _file(root: Path, attempt_id: str) -> Path:
    return root / "closure" / attempt_id / "terminal.json"


@pytest.mark.parametrize(("section", "change", "refusal"), [
    ("finalization", lambda part: part.update(checked_artifacts={}), "finalization receipt verification is invalid"),
    ("result", lambda part: part.update(accepted=not part["accepted"]), "terminal result is invalid|terminal-result"),
    ("trace", lambda part: part.update(terminal_result_digest="sha256:" + "0" * 64), "terminal trace result binding is invalid"),
    ("trace", lambda part: part.update(run_id="0" * 32), "closure artifact identity is invalid"),
])
def test_a_changed_section_sealed_again_is_refused_and_nothing_is_written(cut: tuple, section: str, change: Callable, refusal: str) -> None:
    root, attempt_id, record = cut
    events = pilot_state.derive_state(root)["events"]
    with pytest.raises(ValueError, match=refusal):
        finalize_attempt.publish_closure_artifact(root, attempt_id, "terminal", _forged(record, section, change))
    assert not _file(root, attempt_id).exists() and pilot_state.derive_state(root)["events"] == events


def test_a_section_changed_without_its_seal_is_refused(cut: tuple) -> None:
    root, attempt_id, record = cut
    forged = _sealed_again(record, lambda body: body["result"].__setitem__("completion", "PARTIAL"))
    with pytest.raises(ValueError, match="invalid closure artifact digest"):
        finalize_attempt.publish_closure_artifact(root, attempt_id, "terminal", forged)


def test_the_attempt_does_not_end_on_a_terminal_file_the_journal_did_not_publish(cut: tuple) -> None:
    root, attempt_id, record = cut
    _file(root, attempt_id).write_bytes(pilot_state.canonical_bytes(record))
    with pytest.raises(ValueError, match="durable read-back"):
        pilot_state.append_event(root, "ATTEMPT_TERMINAL", actor="controller", attempt_id=attempt_id, artifact_digest=record["digest"])


def test_a_terminal_file_installed_before_its_event_is_finished_with_its_own_bytes(cut: tuple) -> None:
    root, attempt_id, record = cut
    _file(root, attempt_id).write_bytes(pilot_state.canonical_bytes(record))
    assert finalize_durable_branch_attempt(root, attempt_id)["result"] == record["result"]
    assert _file(root, attempt_id).read_bytes() == pilot_state.canonical_bytes(record)
    events = pilot_state.derive_state(root)["events"]
    assert [(event["event_type"], event.get("kind"), event["artifact_digest"]) for event in events[-2:]] == [
        ("ARTIFACT_PUBLISHED", "terminal", record["digest"]), ("ATTEMPT_TERMINAL", None, record["digest"])]


def test_a_terminal_file_of_other_bytes_installed_before_its_event_stops_the_finish(cut: tuple) -> None:
    root, attempt_id, record = cut
    _file(root, attempt_id).write_bytes(pilot_state.canonical_bytes(_forged(record, "trace", lambda part: part.update(terminal_result_digest="sha256:" + "0" * 64))))
    events = pilot_state.derive_state(root)["events"]
    with pytest.raises(ValueError):
        finalize_durable_branch_attempt(root, attempt_id)
    assert not any(event["event_type"] == "ATTEMPT_TERMINAL" or event.get("kind") == "terminal" for event in pilot_state.derive_state(root)["events"][len(events):])


def test_status_names_a_published_terminal_file_of_an_attempt_that_has_not_ended(cut: tuple) -> None:
    root, attempt_id, record = cut
    finalize_attempt.publish_closure_artifact(root, attempt_id, "terminal", record)
    status = _durable_status_facts(root.parents[1], root, stage="status")
    assert status["last_confirmed_stage"] == "terminal_file" and status["next_step"] and status["evidence_errors"] == []


def test_the_terminal_result_is_read_only_from_the_file_the_end_of_the_attempt_names(cut: tuple) -> None:
    root, attempt_id, record = cut
    finalize_durable_branch_attempt(root, attempt_id)
    assert pilot_state.read_terminal_result(root, attempt_id) == record["result"]
    _file(root, attempt_id).write_bytes(pilot_state.canonical_bytes(_forged(record, "result", lambda part: part.update(reason_code="BASELINE_DRIFT"))))
    with pytest.raises(ValueError, match="terminal result binding"):
        pilot_state.read_terminal_result(root, attempt_id)
