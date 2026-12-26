"""v0.10, C16, step 2: a batch that mixes cases carried from an earlier run with cases a model writes is a generator session like any other — its request binds the
receipt ``carried-cases`` last (as the request of a batch the code answers does), and the independence of the review must not take it for the code's.  The one thing
that tells a request of the code is its model, ``controller:carry`` (``carry_records.CARRY_MODEL_ID``)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tools import carry_records, pilot_state

RECEIPT = "sha256:" + "a" * 64
RUN, ATTEMPT = Path("run"), "attempt-1"


def _event(stage: str) -> dict[str, Any]:
    return {"attempt_id": ATTEMPT, "event_type": "MODEL_REQUESTED", "stage_instance_id": stage, "artifact_digest": "sha256:" + stage[-1] * 64}


def _request(model: str, label: str, last: str) -> dict[str, Any]:
    return {"model_id": model, "invocation_id": label, "input_digests": ["sha256:" + "0" * 64, last]}


def _journal(monkeypatch: pytest.MonkeyPatch, requests: dict[str, dict[str, Any]]) -> None:
    """A run whose generator stages are *requests* (stage → request), its receipt ``carried-cases`` ``RECEIPT``, written by the session ``old-session``."""
    monkeypatch.setattr(pilot_state, "derive_state", lambda _root: {"events": [_event(stage) for stage in requests]})
    monkeypatch.setattr(pilot_state, "publication_in", lambda _state, _attempt, _kind: {"artifact_digest": RECEIPT})
    monkeypatch.setattr(pilot_state, "read_model_request", lambda _root, _attempt, stage, _digest: requests[stage])
    monkeypatch.setattr(pilot_state, "read_attempt_receipt", lambda *_args: {"record": {"carried": {"batches": [{"origin": {"labels": ["old-session"], "nonces": ["n-old"]}}]}}})


def test_the_session_of_a_mixed_batch_is_a_generator_of_the_set(monkeypatch: pytest.MonkeyPatch) -> None:
    _journal(monkeypatch, {"tc-generator:BATCH-1": _request("model-generator", "gen-1", RECEIPT)})
    assert carry_records.generator_labels(RUN, ATTEMPT) == ["gen-1", "old-session"]


def test_the_request_of_the_code_names_no_session(monkeypatch: pytest.MonkeyPatch) -> None:
    _journal(monkeypatch, {"tc-generator:BATCH-1": _request(carry_records.CARRY_MODEL_ID, "carry-abc", RECEIPT)})
    assert carry_records.generator_labels(RUN, ATTEMPT) == ["old-session"]


def test_a_run_with_a_batch_of_each_kind_names_both_sessions_and_the_source_once(monkeypatch: pytest.MonkeyPatch) -> None:
    _journal(monkeypatch, {"tc-generator:BATCH-1": _request(carry_records.CARRY_MODEL_ID, "carry-abc", RECEIPT),
                           "tc-generator:BATCH-2": _request("model-generator", "gen-2", RECEIPT),
                           "tc-generator:BATCH-3": _request("model-generator", "gen-3", "sha256:" + "b" * 64)})
    assert carry_records.generator_labels(RUN, ATTEMPT) == ["gen-2", "gen-3", "old-session"]


def test_the_control_words_of_a_mixed_batch_and_of_its_source_both_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """A guard: the word of the session that writes the mixed batch (its request holds one) and the words of the sessions that wrote what is pasted."""
    from tools import review_canaries

    _journal(monkeypatch, {"tc-generator:BATCH-1": {**_request("model-generator", "gen-1", RECEIPT), "nonce_sha256": "n-gen"}})
    monkeypatch.setattr(pilot_state, "run_root_of", lambda root: (root, root))
    assert review_canaries.generator_nonce_digests(RUN, ATTEMPT) == ["n-gen", "n-old"]
