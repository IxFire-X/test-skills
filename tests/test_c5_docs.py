"""C5, ``build_context --docs`` takes what ``scan`` takes and nothing else: a secret file or a document with a password line is refused without its value,
a ``--source`` that leads out of the project or to nothing is refused, and a broken ``.skillsrc`` is refused as ``scan`` refuses it."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tools import build_context

VALUE = "Zq7-hunter2-value"


def _call(project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, *flags: str) -> tuple[int, str]:
    monkeypatch.setattr(sys, "argv", ["build_context", "--project", str(project), *flags])
    code = build_context.main()
    return code, capsys.readouterr().out


SPEC = "# Вход\n\nСистема SHALL пускать пользователя.\n"


def _project(tmp_path: Path, files: dict[str, str]) -> Path:
    project = tmp_path / "project"
    for name, text in files.items():
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return project


def test_env_file_is_refused_without_value(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, {".env": f"DB_PASSWORD={VALUE}\n"})
    code, out = _call(project, capsys, monkeypatch, "--docs", ".env")
    assert code == 2 and VALUE not in out and "TASK_DOC_OUTSIDE_CONTEXT" in out, out


def test_password_line_document_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, {"docs/pw.md": f"# Доступ\n\nСистема SHALL пускать по паролю.\n\nПароль: {VALUE}\n"})
    code, out = _call(project, capsys, monkeypatch, "--docs", "docs/pw.md")
    assert code == 2 and VALUE not in out and "TASK_DOC_OUTSIDE_CONTEXT" in out, out


def test_source_outside_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, {"docs/spec.md": SPEC})
    (tmp_path / "outside.py").write_text("x = 1\n", encoding="utf-8")
    for source in ("../outside.py", "src/typo.py"):
        code, out = _call(project, capsys, monkeypatch, "--docs", "docs/spec.md", "--source", source)
        assert code == 2 and "--source" in out and source in out and "INVALID_ARGUMENT" in out, (source, out)


def test_broken_skillsrc_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, {"docs/spec.md": SPEC})
    (project / ".skillsrc").write_bytes(b"[1]\n")
    code, out = _call(project, capsys, monkeypatch, "--docs", "docs/spec.md")
    assert code == 2 and json.loads(out)["status"] == "error", out


def test_plain_document_still_builds(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, {"docs/spec.md": SPEC})
    code, out = _call(project, capsys, monkeypatch, "--docs", "docs/spec.md")
    assert code == 0 and json.loads(out)["status"] == "ok"


def test_openspec_doc_still_builds(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, {"openspec/specs/a/spec.md": "## Requirements\n### Requirement: R\nText.\n#### Scenario: S\n- WHEN a\n- THEN b\n"})
    code, out = _call(project, capsys, monkeypatch, "--docs", "openspec/specs/a")
    assert code == 0 and json.loads(out)["status"] == "ok", out


def test_id_pattern_doc_still_builds(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, {"docs/spec.md": "# Вход\n\nREQ-1. Система пускает пользователя.\n"})
    (project / ".skillsrc").write_text('{"project":{"name":"p","language":"python"},"requirements":{"id_pattern":"REQ-\\\\d+"}}', encoding="utf-8")
    code, out = _call(project, capsys, monkeypatch, "--docs", "docs/spec.md")
    assert code == 0 and json.loads(out)["status"] == "ok", out


def test_a_typo_in_docs_is_no_such_file(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, {"docs/spec.md": SPEC})
    code, out = _call(project, capsys, monkeypatch, "--docs", "docs/spek.md")
    message = json.loads(out)["errors"][0]["message"]
    assert code == 2 and "нет такого файла" in message and "spek.md" in message and "must stay inside" not in message, message


def test_a_docs_path_outside_the_project_still_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, {"docs/spec.md": SPEC})
    (tmp_path / "outside.md").write_text(SPEC, encoding="utf-8")
    code, out = _call(project, capsys, monkeypatch, "--docs", "../outside.md")
    assert code == 2 and "must stay inside the project" in json.loads(out)["errors"][0]["message"], out
