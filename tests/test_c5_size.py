"""C5, one measure of the size of a step: the plan only warns, the estimate by the number of requirements has no soft line, and every number in an advice
is counted from the step budget of the project."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_openspec_selection import _scan
from tests.test_requirement_labels import DOC, _marker, _project
from tests.test_sections import _doc, _plan


def _planned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], text: str, rows: int) -> tuple[int, dict]:
    project = _project(tmp_path, text)
    scan = _scan(project, monkeypatch, [DOC])
    assert _marker(project, scan, rows, capsys)[0] == 0
    return _plan(scan, capsys)


def _notes(out: dict) -> list[str]:
    return [note for note in out["result"]["notes"] if note.startswith("ВНИМАНИЕ")]


def test_plan_over_estimate_warns_and_goes_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = _planned(tmp_path, monkeypatch, capsys, _doc(25, 25, 20), 70)
    assert code == 0, out
    line = " ".join(_notes(out))
    assert "документ большой: 70 требований" in line and "Это оценка по числу требований; прогон идёт дальше" in line and f'--docs "{DOC}#' in line
    assert "не состоится" not in line and "plan" in out["result"]  # the plan is published


def test_plan_without_headings_warns_with_the_number_of_the_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools.build_context import review_cap

    text = "# Требования\n\n" + "".join(f"Система делает действие {n}.\n\n" for n in range(1, 71))
    code, out = _planned(tmp_path, monkeypatch, capsys, text, 70)
    assert code == 0, out
    line = " ".join(_notes(out))
    assert "разделить нечем" in line and f"не больше {review_cap(tmp_path / 'project')} на файл" in line and "прогон идёт как есть" in line


def test_a_set_of_38_numbers_without_autotests_has_no_soft_estimate(tmp_path: Path) -> None:
    from tools.build_context import large_document

    project = _project(tmp_path, _doc(38))
    assert large_document(project, {DOC: (project / DOC).read_text(encoding="utf-8")}, {}, False) is None  # 38 × 8 000 B: over the old soft line, within the step


def test_the_plan_of_40_numbers_has_no_warning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = _planned(tmp_path, monkeypatch, capsys, _doc(20, 20), 40)
    assert code == 0 and not _notes(out), out


def test_a_bloated_marker_is_a_warning_whatever_the_size(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = _planned(tmp_path, monkeypatch, capsys, _doc(20), 25)  # 25 rows at 20 numbers: 1.25 times, and 25 × 8 000 B is far within the step
    assert code == 0, out
    assert any("ВНИМАНИЕ: разметка дала 25 требований при 20 номерах документа" in note for note in out["result"]["notes"]), out


def test_a_marker_of_62_rows_at_35_numbers_is_no_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = _planned(tmp_path, monkeypatch, capsys, _doc(35), 62)
    assert code == 0, out
    line = " ".join(_notes(out))
    assert "разметка дала 62 требований при 35 номерах документа" in line and "документ большой" not in line  # the estimate by the numbers fits: only the marker is told of


def test_csv_import_warns_only_above_the_budget(tmp_path: Path) -> None:
    from tools.build_context import IMPORT_PER_CASE, csv_import_size
    from tools.step_size import MODES, role_files, step_budget

    project = tmp_path / "project"
    project.mkdir()
    room = step_budget(project) - sum(item.stat().st_size for item in role_files("tc-reviewer", MODES))
    assert csv_import_size(project, room // IMPORT_PER_CASE) is None
    found = csv_import_size(project, room // IMPORT_PER_CASE + 1)
    assert found and found[0] is False and f"до {room // IMPORT_PER_CASE} на прогон" in found[2] and "прогон идёт дальше" in found[1]


def test_sections_leaves_follow_the_budget(tmp_path: Path) -> None:
    from tools.assemble_sections import _leaves

    project = _project(tmp_path, _doc(20, 20))  # 40 numbers: over the old line of 37, within the room of the review
    _rel, leaves = _leaves(project, DOC)
    assert len(leaves) == 1


def test_advice_number_follows_the_budget(tmp_path: Path) -> None:
    from tools.build_context import large_document, review_cap

    text = "# Т\n\n" + "".join(f"1.1.{n}. Утверждение.\n\n" for n in range(1, 41))
    default = _project(tmp_path / "a", text)
    small = _project(tmp_path / "b", text)
    (small / ".skillsrc").write_text('{"project":{"name":"p","language":"python"},"limits":{"step_input_bytes":300000}}', encoding="utf-8")
    first = large_document(default, {DOC: text}, {}, False, 80)
    second = large_document(small, {DOC: text}, {}, False, 80)
    assert review_cap(default) != review_cap(small)
    assert f"не больше {review_cap(default)} на файл" in first[2] and f"не больше {review_cap(small)} на файл" in second[2]


@pytest.mark.parametrize("role, fewer", [("context-marker", False), ("tc-generator", False), ("tc-reviewer", True), ("tc-to-autotest", True), ("autotest-reviewer", True)])
def test_human_phrase_has_its_own_row_per_role(tmp_path: Path, role: str, fewer: bool) -> None:
    from tools.build_context import review_cap
    from tools.step_size import over_budget_human

    project = tmp_path / "project"
    project.mkdir()
    said = over_budget_human(role, project)
    assert said.startswith("Вход этого шага больше бюджета модели, но шаг идёт дальше. Делать ничего не нужно; ")
    if fewer:
        assert f"не больше {review_cap(project, role in ('tc-to-autotest', 'autotest-reviewer'))}" in said and "--target" not in said
    else:
        assert "--target" in said and "меньше требований" not in said
