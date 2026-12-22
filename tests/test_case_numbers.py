"""v0.11 (№ 144, 4 testers of 11): a case has one number for a person — «ТК-n», as its files show it. ``TC-…`` is an id the machine reads: the report and the questions of a run with no accepted set
(the review aborted or not reached) name the cases by the numbers of the UNREVIEWED file."""
from __future__ import annotations

import pytest

from tests.test_f1 import _opened
from tests.test_review_two_commands import _cycle
from tools import orchestrate_test_case_revision as otcr, run_report
from tools.run_pipeline import main


def _numbered(monkeypatch: pytest.MonkeyPatch) -> str:
    """The first case of the assembled set under an id as the package writes them (they end on a digit; the fixture's own ends on a word)."""
    real = otcr.journal_assembly

    def assembled(*args, **kwargs):
        document, *rest = real(*args, **kwargs)
        document = {**document, "test_cases": [{**document["test_cases"][0], "case_id": "TC-B1-001"}, *document["test_cases"][1:]]}
        return (document, *rest)

    monkeypatch.setattr(otcr, "journal_assembly", assembled)
    return "TC-B1-001"


def test_a_run_closed_without_a_verdict_names_its_cases_by_their_numbers(tmp_path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _opened(tmp_path)
    assert _cycle("submit", run, "--abort", "REVIEW_UNUSABLE")[0] == 0
    project = run["run_root"].parents[1]
    assert main(["finish", "--project", str(project), "--run", run["run_root"].name]) in (0, 1)
    case_id = _numbered(monkeypatch)
    monkeypatch.setattr(run_report, "analyst_questions", lambda *_a, **_k: f"# Вопросы аналитику\n\n- {case_id}: кейс без проверки состояния\n")
    capsys.readouterr()
    assert main(["report", "--project", str(project), "--run", run["run_root"].name]) == 0
    questions = (run["run_root"] / "questions-for-analyst.md").read_text(encoding="utf-8")
    assert "ТК-1" in questions and case_id not in questions, questions


def test_the_report_of_a_run_without_a_verdict_has_the_numbers_of_the_cases(tmp_path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _opened(tmp_path)
    assert _cycle("submit", run, "--abort", "REVIEW_UNUSABLE")[0] == 0
    project = run["run_root"].parents[1]
    assert main(["finish", "--project", str(project), "--run", run["run_root"].name]) in (0, 1)
    case_id = _numbered(monkeypatch)
    given: list[dict] = []
    real = run_report.render_markdown
    monkeypatch.setattr(run_report, "render_markdown", lambda report: (given.append(report), real(report))[1])
    capsys.readouterr()
    assert main(["report", "--project", str(project), "--run", run["run_root"].name]) == 0
    assert given[-1]["said"]["TC-"][case_id] == "ТК-1", given[-1].get("said")
