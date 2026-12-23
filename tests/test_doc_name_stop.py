"""fx28: a task document the inventory leaves out by the NAME of its file is refused by ``ready`` with the code and the fix ``scan`` gives, and the fix says what to rename.

The finding (campaign, N7): ``ready`` printed «docs: OK» for docs/token-decoding-requirements.md before a module was chosen, and only ``scan``
refused it (secret-filename-v1) with a fix that did not say the name was the reason.  The rules of the inventory are not touched.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_phase2_scan import _project
from tests.test_scan_exclusions import _write
from tests.test_task_docs_context import _scan
from tests.helpers_project import nested_skillsrc
from tools.fixes import envelope_human, human_for
from tools.init_skillsrc import _payload
from tools.run_scan import task_doc_fix
from tools.skillsrc_manifest import parse_skillsrc_bytes
from tools.ready import check
from tools.secret_rules import secret_rule

DOC = "docs/token-decoding-requirements.md"


def _ready_row(project: Path, doc: str, **kwargs) -> dict:
    report = check(project, [doc], profile="cases-only-v1", **kwargs)
    return next((item for item in report["checks"] if item["level"] == "STOP" and item["id"].startswith("docs")), None) or next(item for item in report["checks"] if item["id"] == f"docs:{doc}")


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


GENERATED = "services/api/docs/generated/requirements.md"


def test_ready_does_not_stop_a_document_that_paths_include_brings_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, module = _project(tmp_path)
    document = parse_skillsrc_bytes(nested_skillsrc())
    document["modules"][0]["paths"]["include"] = ["services/api/docs/generated/**"]
    (project / ".skillsrc").write_bytes(_payload(document))
    _write(module, "src/app.py", "X = 1\n")
    _write(project, GENERATED, "Требования.\n")
    assert _scan(project, monkeypatch, [GENERATED])["status"] == "ok"
    assert _ready_row(project, GENERATED, module="nested")["level"] == "OK"


def test_scan_of_a_document_outside_the_module_says_the_phrase_of_the_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(project, DOC, "Требования.\n")
    assert _scan(project, monkeypatch, [DOC], expect=2).get("cause") == "secret-filename"


@pytest.mark.parametrize("name, said", [("secrets/req.md", "«secrets»"), ("docs/prod.env", ".env"), ("docs/req.pem", ".md")])
def test_the_fix_of_each_cause_says_its_own_way_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, said: str) -> None:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(project, name, "Требования.\n")
    assert said in _scan(project, monkeypatch, [name], expect=2)["fix"]


def _no_module(tmp_path: Path, doc: str, text: str) -> Path:
    """A project whose module ready cannot choose yet (init asks which runner): the case of the campaign, before any .skillsrc."""
    project, module = _project(tmp_path)
    (project / ".skillsrc").unlink()
    _write(module, "src/app.py", "X = 1\n")
    _write(project, doc, text)
    return project


def _row(project: Path, doc: str) -> dict:
    report = check(project, [doc], profile="cases-only-v1")
    assert not any(item["id"] == "scan" for item in report["checks"]), "a module was chosen"
    return next(item for item in report["checks"] if item["level"] == "STOP" and item["id"].startswith("docs"))


def test_ready_stops_while_no_module_can_be_chosen(tmp_path: Path) -> None:
    row = _row(_no_module(tmp_path, DOC, "Требования.\n"), DOC)
    assert row["level"] == "STOP" and "TASK_DOC_OUTSIDE_CONTEXT" in row["message"], row
    assert row["message"].startswith(human_for("TASK_DOC_OUTSIDE_CONTEXT", cause="secret-filename")), row


def test_ready_judges_the_bytes_it_has_read(tmp_path: Path) -> None:
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJlLXNpZ25hdHVyZQ"
    row = _row(_no_module(tmp_path, "docs/req.md", f"Пример: {jwt}\n"), "docs/req.md")
    assert row["level"] == "STOP" and "в строке 1 значение похоже на пароль или токен" in row["message"], row


def test_the_fix_names_the_word_as_it_stands_in_the_name() -> None:
    note = "исключён правилом secret-filename-v1: docs/api_key-rotation.md"
    assert "«api_key»" in task_doc_fix("docs/api_key-rotation.md", note)


def test_an_extension_or_env_name_gets_the_phrase_about_the_extension() -> None:
    assert ".md" in human_for("TASK_DOC_OUTSIDE_CONTEXT", cause="private-extension") and "token" not in human_for("TASK_DOC_OUTSIDE_CONTEXT", cause="dotenv-name")
    assert "token" in human_for("TASK_DOC_OUTSIDE_CONTEXT", cause="secret-filename")
