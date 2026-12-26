"""Review of the campaign (R10): a reused review that read files of the project is taken when those very files are in the new run's inventory."""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import model_inputs, reuse_evidence
from tools.model_records import ReuseSourceInvalid

FILE = {"project_path": "doc/swagger.json", "content_digest": "sha256:" + "a" * 64}
OLD = "ревью источника запрашивало файлы (evidence) — такой набор не берётся"


def _said(monkeypatch: pytest.MonkeyPatch, here: list[dict], receipt: dict | Exception, events: list[dict] | None = None, aside: set[str] | None = None) -> tuple[str | None, dict]:
    from tools import pilot_state

    def read(*_args, **_kwargs):
        if isinstance(receipt, Exception):
            raise receipt
        return receipt

    monkeypatch.setattr(pilot_state, "frozen_inventory", lambda *_args: {"files": here})
    monkeypatch.setattr(pilot_state, "frozen_baseline", lambda *_args: {"inventory_digest": "sha256:" + "1" * 64})
    monkeypatch.setattr(pilot_state, "read_context_selection", read)
    source = {"run_id": "b" * 32, "root": Path("."), "attempt": {"attempt_id": "y" * 32}, **({"aside": aside} if aside else {})}
    events = [{"event_type": "EVIDENCE_PROVIDED", "provided_digest": "sha256:" + "c" * 64}] if events is None else events
    return reuse_evidence.said(Path("."), Path("."), {"attempts": [{"attempt_id": "x" * 32}]}, "x" * 32, source, events), source


def test_the_files_the_review_read_are_the_new_runs_too(monkeypatch: pytest.MonkeyPatch) -> None:
    answer, source = _said(monkeypatch, [FILE], {"files": [FILE]})
    assert answer is None and source["evidence_receipts"] == ["sha256:" + "c" * 64]
    assert _said(monkeypatch, [FILE, {"project_path": "other.py", "content_digest": "sha256:" + "b" * 64}], {"files": [FILE]})[0] is None


def test_a_file_with_another_fingerprint_is_named(monkeypatch: pytest.MonkeyPatch) -> None:  # the refusal as the user approved it, word for word (approved 02.12, texts-approval-20261202 p. 1)
    here = [{**FILE, "content_digest": "sha256:" + "d" * 64}]
    assert _said(monkeypatch, here, {"files": [FILE]})[0] == "ревью источника читало файл «doc/swagger.json», а в новом прогоне его нет или он иной — такой набор не берётся"


def test_a_file_the_new_run_lacks_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "«doc/swagger.json»" in _said(monkeypatch, [], {"files": [FILE]})[0]


def test_a_file_without_a_fingerprint_is_not_the_same(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "«doc/swagger.json»" in _said(monkeypatch, [{"project_path": "doc/swagger.json"}], {"files": [{"project_path": "doc/swagger.json"}]})[0]


def test_a_request_of_files_with_none_given_keeps_the_old_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _said(monkeypatch, [FILE], {"files": [FILE]}, events=[{"event_type": "EVIDENCE_REQUESTED"}])[0] == OLD


def test_a_receipt_that_does_not_read_is_the_source_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ReuseSourceInvalid):
        _said(monkeypatch, [FILE], ValueError("damaged"))


def test_the_request_of_a_reused_review_names_the_receipts_it_read(monkeypatch: pytest.MonkeyPatch) -> None:
    source = {"stages": {"tc-reviewer:canonical": ({"role_policy": "p", "input_digests": ["sha256:" + "1" * 64], "digest": "sha256:" + "2" * 64}, "sha256:" + "3" * 64)},
              "attempt": {"attempt_id": "y" * 32}, "evidence_receipts": ["sha256:" + "4" * 64]}
    monkeypatch.setattr(model_inputs, "_checked_source", lambda *_args: (source, "review"))
    record = model_inputs._reuse_source(Path("."), Path("."), {}, {}, "tc-reviewer:canonical", ["sha256:" + "1" * 64, "sha256:" + "9" * 64], "p", "b" * 32)
    assert record["evidence_receipts"] == ["sha256:" + "4" * 64]


def test_a_document_of_the_task_apart_is_not_compared(monkeypatch: pytest.MonkeyPatch) -> None:  # the blocks of the requirements are proved by the receipt of the carry
    here = [{**FILE, "content_digest": "sha256:" + "d" * 64}]
    answer, source = _said(monkeypatch, here, {"files": [FILE]}, aside={FILE["project_path"]})
    assert answer is None and source["evidence_receipts"] == ["sha256:" + "c" * 64]


def test_another_file_beside_the_document_apart_is_named_as_before(monkeypatch: pytest.MonkeyPatch) -> None:
    other = {"project_path": "src/extra.py", "content_digest": "sha256:" + "e" * 64}
    here = [{**FILE, "content_digest": "sha256:" + "d" * 64}, {**other, "content_digest": "sha256:" + "f" * 64}]
    assert _said(monkeypatch, here, {"files": [FILE, other]}, aside={FILE["project_path"]})[0] == "ревью источника читало файл «src/extra.py», а в новом прогоне его нет или он иной — такой набор не берётся"


def test_a_request_of_files_with_none_given_keeps_the_old_refusal_whatever_is_apart(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _said(monkeypatch, [FILE], {"files": [FILE]}, events=[{"event_type": "EVIDENCE_REQUESTED"}], aside={FILE["project_path"]})[0] == OLD


def test_a_receipt_that_does_not_read_is_the_source_invalid_whatever_is_apart(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ReuseSourceInvalid):
        _said(monkeypatch, [FILE], ValueError("damaged"), aside={FILE["project_path"]})
