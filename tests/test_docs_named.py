"""A typo, a folder or a trailing separator in ``--docs`` is said as it is: not «the document is outside the project», not «rename the folder»."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tools import ready, run_pipeline

REQ = "# Оплата\n\n1. Система должна принимать платеж и отвечать 201.\n"


def _project(tmp_path: Path) -> Path:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "req.md").write_text(REQ, encoding="utf-8")
    return tmp_path


def _scan(capsys: pytest.CaptureFixture[str], project: Path, docs: str) -> tuple[int, dict]:
    code = run_pipeline.main(["scan", "--project", str(project), "--profile", "cases-only-v1", "--docs", docs])
    return code, json.JSONDecoder().raw_decode(capsys.readouterr().out.lstrip())[0]  # a scan that went on prints more after its answer


@pytest.mark.parametrize(("docs", "said", "named"), [("docs/reqq.md", "Такого файла в проекте нет", "docs/req.md"), ("docs", "Названа папка, а нужен файл", "файлами")],
                         ids=["a typo", "a folder"])
def test_a_wrong_name_of_a_document_is_said_as_it_is(tmp_path: Path, capsys: pytest.CaptureFixture[str], docs: str, said: str, named: str) -> None:
    code, answer = _scan(capsys, _project(tmp_path), docs)
    assert code != 0 and answer["reason"] == "SNAPSHOT_DOCS" and said in answer["human"] and named in answer["fix"], answer
    assert "Положите его в проект" not in answer["human"], answer


def test_a_document_outside_the_project_is_still_said_to_be_outside(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "p").mkdir()
    (tmp_path / "out.md").write_text(REQ, encoding="utf-8")
    code, answer = _scan(capsys, _project(tmp_path / "p"), str(tmp_path / "out.md"))
    assert code != 0 and "Положите его в проект" in answer["human"], answer


@pytest.mark.parametrize("tail", ["/", "\\"], ids=["slash", "backslash"])
def test_a_separator_at_the_end_of_a_path_is_taken_off(tmp_path: Path, capsys: pytest.CaptureFixture[str], tail: str) -> None:
    code, answer = _scan(capsys, _project(tmp_path), "docs/req.md" + tail)
    assert code == 0, answer


def test_ready_takes_the_separator_off_too(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    ready.main(["--project", str(project), "--profile", "cases-only-v1", "--docs", "docs/req.md\\"])
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert [row for row in report["checks"] if row["level"] == "STOP" and row["id"].startswith("docs")] == [], report


def test_a_folder_of_a_change_named_with_a_separator_is_the_change(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    spec = project / "openspec" / "changes" / "add-x" / "specs" / "a"
    spec.mkdir(parents=True)
    (spec / "spec.md").write_text("## ADDED Requirements\n\n### Requirement: E\nThe system SHALL answer 201.\n\n#### Scenario: ok\n- **WHEN** a\n- **THEN** b\n", encoding="utf-8")
    code, answer = _scan(capsys, project, os.sep.join(("openspec", "changes", "add-x", "")))
    assert code == 0, answer
