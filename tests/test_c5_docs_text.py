"""C5, the words for the tester: no text says the run is stopped for the size of a document — the plan warns, and the one stop is the window at a review."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEXTS = [ROOT / "HOW-TO-USE.md", ROOT / "USAGE.md", ROOT / "skills" / "orchestrate" / "SKILL.md", *sorted((ROOT / "skills" / "orchestrate" / "references").glob("*.md"))]
STOPPED = ("остановит прогон до генерации", "не поместится в окно модели", "прогон остановлен до генерации", "ревью не состоится", "проверяло слабее", "refused with `PLAN_REVIEW_TOO_LARGE`")


def test_no_text_says_the_run_is_stopped_for_size() -> None:
    found = [(path.name, phrase) for path in TEXTS for phrase in STOPPED if phrase in path.read_text(encoding="utf-8")]
    assert not found, found


def test_the_table_of_stops_names_the_window_and_the_report_words_are_steps() -> None:
    how = (ROOT / "HOW-TO-USE.md").read_text(encoding="utf-8")
    assert "| `STEP_OVER_WINDOW` | вход ревью вместе с ролью и ожидаемым ответом больше 85 % окна модели; остановка перед ревью | " in how
    assert "| `PLAN_REVIEW_TOO_LARGE` |" not in how and "размер входа каждого шага модели против бюджета шага" in how
    assert "размер входа каждого шага модели" in (ROOT / "USAGE.md").read_text(encoding="utf-8")


def test_sections_reference_leads_by_sections_only_when_the_human_asked() -> None:
    text = (ROOT / "skills" / "orchestrate" / "references" / "sections.md").read_text(encoding="utf-8")
    assert ("When `ready` or `submit plan` printed `ВНИМАНИЕ` with runs: show the human the line; lead the runs from it one by one yourself only if the human "
            "asked for sections («веди по разделам»); otherwise the run goes on whole — the warning stops nothing.") in text


def test_the_old_phrase_of_the_plan_stop_speaks_of_the_past() -> None:
    from tools.fixes import human_for

    said = human_for("PLAN_REVIEW_TOO_LARGE")
    assert said and "до 0.10" in said and "дальше не пойдёт" not in said
