"""v0.11, the words of the live runs of 24.12: the code side — the report of a check counts its steps and points to its questions, a part of the marking may have no
observation, the review of a rework shows the operations of a setup, the reviewer is told the view of the inventory, a dry run names the question lines the code cannot read."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_run import marker_answer, stage_call, write_slot
from tests.test_check_run import _checked, _command
from tests.test_partial_acceptance import r1_document
from tests.test_parts_at_once import _answered_requirements
from tests.test_review_stage import _prepare, _run
from tools import step_limits
from tools.revision_selection import rework_review_request

PAGE = "## Главные вопросы аналитику\n- Что отвечает склейка на пустое значение?\n- Нужен ли пробел после двоеточия?\n"

BATCH = "context-marker:batch-001"


def _reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], page: str) -> tuple[Path, dict, str]:
    root = _checked(tmp_path, monkeypatch)
    assert stage_call(capsys, "prepare", root, "check:cases")[0] == 0
    write_slot(root, "check:cases", {"page": page})
    assert stage_call(capsys, "submit", root, "check:cases")[0] == 0
    assert _command(capsys, "finish", root)[0] == 0
    code, told = _command(capsys, "report", root)
    assert code == 0, told
    return root, json.loads((root / "report.json").read_text(encoding="utf-8")), Path(told["report_md"]).read_text(encoding="utf-8")


def test_the_report_of_a_check_counts_its_steps_with_bytes_and_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _root, report, text = _reported(tmp_path, monkeypatch, capsys, PAGE)
    [call] = report["model_calls"]
    assert (call["stage"], call["by"]) == ("check:cases", "model") and call["input_bytes"] > 0 and call["output_bytes"] > 0 and call["step_sec"] is not None
    assert report["counts"]["model_calls"] == 1 and "Шагов модели 1," in text and "проверка " in text


def test_the_questions_file_of_a_check_points_to_the_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, _report, _text = _reported(tmp_path, monkeypatch, capsys, PAGE)
    said = (root / "questions-for-analyst.md").read_text(encoding="utf-8")
    assert f".pilot-runs/{root.name}/check.html" in said and "вопросов нет" not in said


def test_a_check_with_no_question_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, _report, _text = _reported(tmp_path, monkeypatch, capsys, "## Повторы\n- нет\n")
    assert (root / "questions-for-analyst.md").read_text(encoding="utf-8") == "вопросов нет\n"


def _part(sources: list[str], warnings: list[str]) -> dict:
    return {"schema_version": "5.0.0", "stage": "context-marker", "warnings": warnings, "artifacts": {"source_code_and_diff": {"sources": sources}}}


def _part_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Path:
    """A run whose code is marked in parts: its requirements are answered, the first part is asked."""
    monkeypatch.setattr(step_limits, "DEFAULT_WINDOW", 0)  # a part holds one receipt
    root = _answered_requirements(tmp_path)
    assert stage_call(capsys, "prepare", root, BATCH)[0] == 0
    return root


def test_a_part_with_no_observation_is_taken(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _part_asked(tmp_path, monkeypatch, capsys)
    write_slot(root, BATCH, _part([], []))
    code, told = stage_call(capsys, "submit", root, BATCH)
    assert code == 0, told


def test_a_dry_run_names_the_question_lines_the_code_cannot_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _part_asked(tmp_path, monkeypatch, capsys)
    known = marker_answer([], [])["artifacts"]["analytics_documentation"]["requirements"][0]["source_requirement_id"]
    lost = f"{known} вопрос (docs/a.md:1) — что отвечать на пустое имя?"
    write_slot(root, BATCH, _part(["src — наблюдение"], [lost, f"{known} вопрос (docs/a.md:1) — что неясно — какой ответ?", "src/a.py — кэш не чистится"]))
    code, told = stage_call(capsys, "submit", root, BATCH, "--dry-run")
    assert code == 0 and told["result"]["unread_questions"] == [lost], told


def test_the_review_of_a_rework_shows_the_operation_of_a_setup() -> None:
    document = r1_document()
    case = document["test_cases"][0]
    document["operation_capabilities"].append({**document["operation_capabilities"][0], "capability_id": "CAP-owner"})
    case["setup"] = [{"setup_id": "SETUP-1", "operation": {"kind": "project_action", "capability_id": "CAP-owner"}}]
    outcome = {"rejected": [case["case_id"]], "said": {}}
    view = rework_review_request(document, outcome, {"test_cases": [case]}, document)
    assert "CAP-owner" in [row["capability_id"] for row in view["capabilities"]]


def test_the_review_names_the_view_of_the_inventory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _run(tmp_path, monkeypatch)
    code, out = _prepare(capsys, run)
    assert code == 0, out
    assert json.loads(Path(out["result"]["inventory_view"]).read_text(encoding="utf-8"))["view"] == "inventory-view-v1"
