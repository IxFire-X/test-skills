"""C5, the words for the tester: no text says the run is stopped for the size of a document — the plan warns, and the one stop is the window at a review."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEXTS = [ROOT / "HOW-TO-USE.md", ROOT / "USAGE.md", ROOT / "skills" / "orchestrate" / "SKILL.md", *sorted((ROOT / "skills" / "orchestrate" / "references").glob("*.md"))]
STOPPED = ("остановит прогон до генерации", "прогон остановлен до генерации", "ревью не состоится", "проверяло слабее", "refused with `PLAN_REVIEW_TOO_LARGE`")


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
    assert ("When `ready` or `submit plan` printed `ВНИМАНИЕ` with runs: show the human the line; lead the runs from it one by one yourself when the human "
            "chose sections (answered «Решите сейчас» so, or asked «веди по разделам»); otherwise the run goes on whole — and where the line said the review will not "
            "fit the window, it stops at the review (`STEP_OVER_WINDOW`).") in text
    assert "the warning stops nothing" not in text


def test_the_code_of_the_old_plan_stop_has_no_phrase_of_its_own_that_says_the_run_cannot_go_on() -> None:
    from tools.fixes import HUMAN, human_for

    assert "PLAN_REVIEW_TOO_LARGE" not in HUMAN  # no tool raises it any more: a phrase of a code the package does not have is no phrase (test_human_refusals)
    said = human_for("PLAN_REVIEW_TOO_LARGE")
    assert "дальше не пойдёт" not in (said or "") and "слишком большой" not in (said or "")  # the family phrase of a run to close says what to do, not the old reason


def test_how_to_use_tells_the_three_states_of_the_plan_line() -> None:
    how = (ROOT / "HOW-TO-USE.md").read_text(encoding="utf-8")
    assert "Прогон не останавливается: оценка" not in how
    assert "«Ревью, скорее всего, не поместится в окно модели" in how and "после того, как кейсы или автотесты написаны" in how and "решите сразу" in how


def test_usage_says_which_plan_line_is_only_a_warning() -> None:
    usage = (ROOT / "USAGE.md").read_text(encoding="utf-8")
    assert "Оценка по числу требований в плане (`ВНИМАНИЕ` «документ большой») только предупреждает." not in usage
    assert "«прогон идёт дальше» — предупреждение; «Решите сейчас» — оценка, что ревью не влезет в окно: код на плане не останавливает" in usage


def test_the_field_of_the_window_says_what_zero_switches_off() -> None:
    import json

    schema = json.loads((ROOT / "schemas" / "skillsrc.schema.json").read_text(encoding="utf-8"))
    said = schema["$defs"]["limits"]["properties"]["step_window_bytes"]["description"]
    assert "0 turns off the split of the batches and the stop of the reviews" in said and "change it only for a new run" in said, said


def test_how_to_use_says_the_review_fits_by_the_estimate_where_the_run_goes_on() -> None:
    how = (ROOT / "HOW-TO-USE.md").read_text(encoding="utf-8")
    assert "прогон не остановится" not in how and "по оценке ревью помещается" in how, how  # «не остановится» promised what the real size may still deny


def test_a_window_of_0_is_said_to_switch_off_the_stop_and_the_split_alike() -> None:
    usage = (ROOT / "USAGE.md").read_text(encoding="utf-8")
    assert "0 — деление выключено" not in usage and usage.count("0 выключает остановку и деление пачек") >= 1, usage


def test_the_docstring_of_the_window_says_what_0_turns_off() -> None:
    from tools.step_size import step_window

    assert "stop of the reviews" in step_window.__doc__, step_window.__doc__
