"""fx28: a task document the inventory leaves out by the NAME of its file is refused by ``ready`` with the code and the fix ``scan`` gives, and the fix says what to rename.

The finding (campaign, N7): ``ready`` printed «docs: OK» for docs/token-decoding-requirements.md before a module was chosen, and only ``scan``
refused it (secret-filename-v1) with a fix that did not say the name was the reason.  The rules of the inventory are not touched.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_phase2_scan import _project
from tests.test_scan_exclusions import _write
from tests.test_task_docs_context import _scan
from tools.fixes import envelope_human
from tools.ready import check
from tools.secret_rules import secret_rule

DOC = "docs/token-decoding-requirements.md"


def _ready_row(project: Path, doc: str, **kwargs) -> dict:
    report = check(project, [doc], profile="cases-only-v1", **kwargs)
    return next(item for item in report["checks"] if item["id"] == f"docs:{doc}")


def test_ready_stops_on_a_document_named_like_a_secret_before_a_module_is_chosen(tmp_path: Path) -> None:
    _write(tmp_path, DOC, "Требования.\n")
    row = _ready_row(tmp_path, DOC)
    assert row["level"] == "STOP" and "TASK_DOC_OUTSIDE_CONTEXT" in row["message"], row


def test_ready_and_scan_give_one_fix_for_the_document(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(module, DOC, "Требования.\n")
    rel = "services/api/" + DOC
    scan = _scan(project, monkeypatch, [rel], expect=2)
    row = _ready_row(project, rel, module="nested")
    assert scan["reason"] == "TASK_DOC_OUTSIDE_CONTEXT" and row["level"] == "STOP" and row["fix"] == scan["fix"], (row, scan)


def test_the_fix_names_the_word_of_the_name_and_says_rename(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(module, DOC, "Требования.\n")
    scan = _scan(project, monkeypatch, ["services/api/" + DOC], expect=2)
    assert "token" in scan["fix"] and "переименуйте документ" in scan["fix"], scan["fix"]
    human = envelope_human("TASK_DOC_OUTSIDE_CONTEXT", scan["fix"], scan["cause"])  # the phrase the refusal envelope of the printed answer carries
    assert "переименуйте документ" in human.casefold() and "secret-filename" not in human and "inventory" not in human, human


@pytest.mark.parametrize("name, rule", [
    ("docs/token-decoding-requirements.md", "secret-filename-v1"),
    ("docs/password-reset-requirements.md", "secret-filename-v1"),
    ("docs/api-key-rotation.md", "secret-filename-v1"),
    ("docs/auth-token-requirements.md", "secret-filename-v1"),
    ("secrets/requirements.md", "secret-directory-v1"),
    ("docs/prod.env", "filename-dotenv-v1"),
    ("docs/requirements.pem", "private-extension-v1"),
])
def test_the_rules_of_the_inventory_are_not_weakened(name: str, rule: str) -> None:
    found = secret_rule(Path(name), b"", name)
    assert found is not None and found[0] == rule


def test_a_document_without_a_secret_word_is_not_a_secret() -> None:
    assert secret_rule(Path("docs/decoding-requirements.md"), b"", "docs/decoding-requirements.md") is None
    assert secret_rule(Path("docs/tokens.md"), b"", "docs/tokens.md") is None
