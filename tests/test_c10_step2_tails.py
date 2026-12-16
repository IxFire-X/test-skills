"""c10, step 2, the rest: the split advice that divides evenly, the intro of a document named by a section, the window named as the reason only when it was, a project with no module of a stack.

Each test is red on the tip of the stack."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_project import write
from tests.test_scan_plan_table import _scan, _stops, agree
from tests.test_sections import _doc, _size_row
from tests.test_requirement_labels import DOC, _project
from tools import build_context, fixes, ready, run_pipeline, run_report, stage_steps


# ---- 7. the split advice divides evenly --------------------------------------------------------------------------------------------------------

def _sums(leaves: list[int], cap: int) -> list[int]:
    return [sum(item[2] for item in run) for run in build_context.even_runs([("d.md", f"s{n}", size) for n, size in enumerate(leaves)], cap)]


def test_a_document_over_the_cap_by_a_few_is_split_in_two_halves_not_a_full_run_and_a_remnant() -> None:
    assert _sums([1] * 39, 36) == [20, 19]


def test_a_section_over_the_share_stays_whole_and_the_rest_is_shared_evenly() -> None:
    assert _sums([30, 5, 5], 36) == [30, 10]
    assert _sums([25, 25, 20], 50) == [25, 45]  # 50 + 20 is the greedy one; no section is cut, and the runs are as even as they can be
    assert _sums([12, 6, 6, 4], 12) == [12, 6, 10]  # the section of 12 is a run of its own, the other three are not left as 12 + 4


def test_a_run_is_over_the_cap_only_for_a_section_that_is_over_it() -> None:
    assert max(_sums([20, 9, 9, 9, 9, 9], 36)) <= 36
    assert _sums([40, 3], 36) == [40, 3]


def test_the_number_of_the_runs_stays_what_the_greedy_split_gave() -> None:
    assert _sums([10] * 7, 50) == [40, 30]
    assert len(_sums([12, 12, 12, 3], 36)) == 2


def test_ready_names_the_even_runs(tmp_path: Path) -> None:
    row = _size_row(_project(tmp_path, _doc(10, 10, 10, 10, 10, 10, 10)), [DOC])
    assert row and "прогон 1 (40 ном.)" in row["message"] and "прогон 2 (30 ном.)" in row["message"], row


# ---- the intro of a document named by a section --------------------------------------------------------------------------------------------

INTRO = "# Требования\n\nВ документе описан платёж.\nСроки — по договору.\n\n"
TERMS = "## Термины и определения\n\nЗаказчик — владелец карты.\n\n"
PAY = "## 1. Платёж\n\n1.1.1. Платёж принимается.\n\n1.1.2. Платёж отклоняется.\n"


def _section_row(tmp_path: Path, text: str, spec: str) -> dict | None:
    return next((row for row in ready.check(_project(tmp_path, text), [spec], "cases-only-v1")["checks"] if row["id"] == "docs:section"), None)


def test_the_intro_and_a_glossary_the_section_leaves_out_are_a_warning(tmp_path: Path) -> None:
    row = _section_row(tmp_path, INTRO + TERMS + PAY, f"{DOC}#1. Платёж")
    assert row and row["level"] == "WARN", row
    assert row["message"] == f"из {DOC} модель увидит только названные разделы; вступление (строки 3–4) и «Термины и определения» — нет"
    assert row["fix"] == f'если там определения или общие условия, добавьте раздел: --docs "{DOC}#Термины и определения"'


def test_the_intro_alone_is_a_warning(tmp_path: Path) -> None:
    row = _section_row(tmp_path, INTRO + PAY, f"{DOC}#1. Платёж")
    assert row and row["message"] == f"из {DOC} модель увидит только названные разделы; вступление (строки 3–4) — нет", row


def test_a_glossary_after_a_section_is_a_warning_too(tmp_path: Path) -> None:
    row = _section_row(tmp_path, "# Требования\n\n" + PAY + "\n## Сокращения\n\nФЛ — физическое лицо.\n", f"{DOC}#1. Платёж")
    assert row and row["message"] == f"из {DOC} модель увидит только названные разделы; «Сокращения» — нет", row


def test_a_document_without_an_intro_or_a_glossary_beside_the_section_says_nothing(tmp_path: Path) -> None:
    assert _section_row(tmp_path, "# Требования\n\n" + PAY + "\n## 2. Возврат\n\n2.1.1. Возврат принимается.\n", f"{DOC}#1. Платёж") is None


def test_the_whole_file_or_the_named_glossary_says_nothing(tmp_path: Path) -> None:
    assert _section_row(tmp_path, INTRO + TERMS + PAY, DOC) is None
    (tmp_path / "second").mkdir()
    project = _project(tmp_path / "second", INTRO + TERMS + PAY)
    rows = [row["id"] for row in ready.check(project, [f"{DOC}#1. Платёж", f"{DOC}#Термины и определения", f"{DOC}#Требования"], "cases-only-v1")["checks"]]
    assert "docs:section" not in rows


def test_scan_says_the_same_warning_in_its_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, INTRO + TERMS + PAY)
    exit_code, answer = _scan(project, monkeypatch, docs=[f"{DOC}#1. Платёж"])
    said = [line for line in answer.get("warnings") or [] if "модель увидит только названные разделы" in line]
    assert exit_code == 0 and len(said) == 1 and said[0].endswith(f'добавьте раздел: --docs "{DOC}#Термины и определения"'), answer


# ---- the window is the reason only when it was ---------------------------------------------------------------------------------------------

def _answered(*stages: str) -> dict:
    return {"events": [{"attempt_id": "a1", "event_type": "MODEL_RESPONSE_RECEIVED", "stage_instance_id": stage} for stage in stages]}


def test_a_review_the_journal_answered_is_not_the_stage_the_window_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stage_steps, "window_stop", lambda root, state, attempt, stage, measured=None: "STEP_OVER_WINDOW")
    ask = lambda state, attempt, reason: stage_steps.window_closed(Path("."), state, attempt, reason)
    assert ask(_answered(), "a1", "STAGE_RETRY_EXHAUSTED") is True
    assert ask(_answered("autotest-reviewer:r1"), "a1", "STAGE_RETRY_EXHAUSTED") is True  # the second review was not answered
    assert ask(_answered("autotest-reviewer:r1", "autotest-reviewer:r2"), "a1", "STAGE_RETRY_EXHAUSTED") is False
    assert ask(_answered("tc-reviewer:canonical"), "a1", "REVIEW_CONTEXT_LIMIT") is False
    assert ask(_answered(), "", "STAGE_RETRY_EXHAUSTED") is False  # no attempt, no question


def test_the_report_and_the_pipeline_ask_the_owner_of_the_question(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[object] = []
    monkeypatch.setattr(stage_steps, "window_closed", lambda root, state, attempt, reason: (asked.append(reason), True)[1])
    assert run_pipeline._window_closed(Path("."), {"events": []}, "a1", "STAGE_RETRY_EXHAUSTED") is True
    assert run_report._window_closed(Path("."), {"events": []}, "a1", "STAGE_RETRY_EXHAUSTED") is True
    assert asked == ["STAGE_RETRY_EXHAUSTED"] * 2
    assert run_report._window_closed(Path("."), {"events": []}, "a1", "OTHER") is False and run_pipeline._window_closed(Path("."), {"events": []}, "a1", "OTHER") is False
    assert asked == ["STAGE_RETRY_EXHAUSTED"] * 2  # a closing no window stop leaves is not asked


# ---- a project with no module of a supported stack ---------------------------------------------------------------------------------------------

def test_a_project_with_no_module_is_a_stop_of_the_plan_and_leaves_no_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "bare"
    write(project, "src.py", "x = 1\n")
    write(project, "docs/req.md", "# Требования\n\nПлатёж принимается.\n")
    agree(project, monkeypatch, "NO_SUPPORTED_MODULE", docs=["docs/req.md"])
    row = _stops(ready.check(project, ["docs/req.md"], "cases-only-v1"))[0]
    assert "модулей поддерживаемых стеков не найдено" in row["message"] and not (project / ".skillsrc").exists(), row
    assert fixes.FAMILY["NO_SUPPORTED_MODULE"] == "ASK_HUMAN" and fixes.fix_for("NO_SUPPORTED_MODULE")
