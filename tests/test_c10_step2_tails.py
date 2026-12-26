"""c10, step 2, the rest: the split advice that divides evenly, the intro of a document named by a section, the window named as the reason only when it was, a project with no module of a stack.

Each test is red on the tip of the stack."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_project import write
from tests.test_scan_plan_table import _scan, _stops, agree
from tests.test_sections import _doc, _size_row
from tests.test_requirement_labels import DOC, _project
from tools import build_context, fixes, ready, run_pipeline, run_report, step_size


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


# ---- what a document named by a section leaves out ----------------------------------------------------------------------------------------------

INTRO = "# Требования\n\nВ документе описан платёж.\nСроки — по договору.\n\n"
TERMS = "## Термины и определения\n\nЗаказчик — владелец карты.\n\n"
PAY = "## 1. Платёж\n\n1.1.1. Платёж принимается.\n\n1.1.2. Платёж отклоняется.\n"
ADVICE = "если в них есть нужные требования, назовите их тоже: "
READ_ANYWAY = ". Общие правила и данные оттуда модель прочтёт и так, когда будет писать кейсы."
WHOLE_FILE = f"если там определения или общие условия, перенесите их в названный раздел или назовите файл целиком: --docs {DOC}"


def _section_row(tmp_path: Path, text: str, *specs: str) -> dict | None:
    return next((row for row in ready.check(_project(tmp_path, text), list(specs), "cases-only-v1")["checks"] if row["id"] == "docs:section"), None)


def _chapters(count: int, title: str = "Раздел") -> str:
    return "# Требования\n\n" + "".join(f"## {title} {number}\n\nREQ-{number} Условие {number}.\n\n" for number in range(1, count + 1))


def test_the_intro_and_the_sections_the_named_one_leaves_out_are_a_warning(tmp_path: Path) -> None:
    row = _section_row(tmp_path, INTRO + TERMS + PAY, f"{DOC}#1. Платёж")
    assert row and row["level"] == "WARN", row
    assert row["message"] == f"из {DOC} требования возьмутся только из названных разделов; не вошли: вступление (строки 3–4), «Термины и определения»"
    assert row["fix"] == ADVICE + f'--docs "{DOC}#1. Платёж" --docs "{DOC}#Термины и определения"' + READ_ANYWAY


def test_the_intro_alone_is_a_warning_with_the_way_to_name_the_file_whole(tmp_path: Path) -> None:
    row = _section_row(tmp_path, INTRO + PAY, f"{DOC}#1. Платёж")
    assert row and row["message"] == f"из {DOC} требования возьмутся только из названных разделов; не вошли: вступление (строки 3–4)", row
    assert row["fix"] == WHOLE_FILE, row


def test_a_section_after_the_named_one_is_a_warning_too(tmp_path: Path) -> None:
    row = _section_row(tmp_path, "# Требования\n\n" + PAY + "\n## Сокращения\n\nФЛ — физическое лицо.\n", f"{DOC}#1. Платёж")
    assert row and row["message"] == f"из {DOC} требования возьмутся только из названных разделов; не вошли: «Сокращения»", row
    assert row["fix"] == ADVICE + f'--docs "{DOC}#1. Платёж" --docs "{DOC}#Сокращения"' + READ_ANYWAY, row


def test_any_other_section_of_the_second_level_is_left_out_not_only_the_one_of_terms(tmp_path: Path) -> None:
    row = _section_row(tmp_path, "# Требования\n\n" + PAY + "\n## 2. Возврат\n\n2.1.1. Возврат принимается.\n", f"{DOC}#1. Платёж")
    assert row and row["message"] == f"из {DOC} требования возьмутся только из названных разделов; не вошли: «2. Возврат»", row


def test_a_document_that_leaves_nothing_out_says_nothing(tmp_path: Path) -> None:
    assert _section_row(tmp_path, "# Требования\n\n" + PAY, f"{DOC}#1. Платёж") is None
    (tmp_path / "second").mkdir()
    assert _section_row(tmp_path / "second", _chapters(2), f"{DOC}#Раздел 1", f"{DOC}#Раздел 2") is None


def test_the_whole_file_or_the_title_of_the_document_says_nothing(tmp_path: Path) -> None:
    assert _section_row(tmp_path, INTRO + TERMS + PAY, DOC) is None
    (tmp_path / "second").mkdir()
    project = _project(tmp_path / "second", INTRO + TERMS + PAY)
    rows = [row["id"] for row in ready.check(project, [f"{DOC}#1. Платёж", f"{DOC}#Термины и определения", f"{DOC}#Требования"], "cases-only-v1")["checks"]]
    assert "docs:section" not in rows


def test_up_to_eight_names_are_said_and_the_rest_is_counted(tmp_path: Path) -> None:
    row = _section_row(tmp_path, _chapters(10), f"{DOC}#Раздел 1")
    names = ", ".join(f"«Раздел {number}»" for number in range(2, 10))
    assert row and row["message"] == f"из {DOC} требования возьмутся только из названных разделов; не вошли: {names} и ещё 1", row
    (tmp_path / "second").mkdir()
    row = _section_row(tmp_path / "second", _chapters(9), f"{DOC}#Раздел 1")
    assert row and row["message"].endswith("«Раздел 9»") and "и ещё" not in row["message"], row


def test_the_general_rules_that_hold_requirements_of_their_own_are_named(tmp_path: Path) -> None:
    text = "# Сервис\n\n## Общие правила\n\nA01. Ошибка приходит в формате ProblemDetail.\n\n## Статьи\n\nREQ-1 Статью можно создать.\n"
    row = _section_row(tmp_path, text, f"{DOC}#Статьи")
    assert row and row["message"] == f"из {DOC} требования возьмутся только из названных разделов; не вошли: «Общие правила»", row
    assert row["fix"] == ADVICE + f'--docs "{DOC}#Статьи" --docs "{DOC}#Общие правила"' + READ_ANYWAY, row


def test_the_chapters_of_a_document_without_a_second_level_are_the_sections_of_the_third(tmp_path: Path) -> None:
    row = _section_row(tmp_path, "# Требования\n\n### Платёж\n\nREQ-1 Платёж.\n\n### Возврат\n\nREQ-2 Возврат.\n", f"{DOC}#Платёж")
    assert row and row["message"] == f"из {DOC} требования возьмутся только из названных разделов; не вошли: «Возврат»", row
    assert row["fix"] == ADVICE + f'--docs "{DOC}#Платёж" --docs "{DOC}#Возврат"' + READ_ANYWAY, row


def test_a_document_without_a_title_has_its_first_level_as_the_chapters(tmp_path: Path) -> None:
    row = _section_row(tmp_path, "# Платёж\n\nREQ-1 Платёж.\n\n# Возврат\n\nREQ-2 Возврат.\n", f"{DOC}#Платёж")
    assert row and row["message"] == f"из {DOC} требования возьмутся только из названных разделов; не вошли: «Возврат»", row


def test_a_heading_with_a_quote_is_named_in_the_message_and_not_put_in_the_command(tmp_path: Path) -> None:
    row = _section_row(tmp_path, '# Требования\n\n## Формат "ошибок"\n\nA01. Ошибка.\n\n## Сумма\n\nREQ-1 Сумма.\n', f"{DOC}#Сумма")
    assert row and row["message"] == f'из {DOC} требования возьмутся только из названных разделов; не вошли: «Формат "ошибок"»', row
    assert row["fix"] == ADVICE + f'--docs "{DOC}#Сумма" --docs "{DOC}#…" (заголовок «Формат "ошибок"» с символом, который оболочка читает иначе: набери аргумент сам)' + READ_ANYWAY, row


def test_a_left_out_title_that_the_name_of_an_entered_section_repeats_is_no_advice(tmp_path: Path) -> None:
    text = "# Требования\n\n## Данные\n\nREQ-1 Данные.\n\n## Данные\n\nREQ-2 Данные.\n\n## Сумма\n\nREQ-3 Сумма.\n"
    row = _section_row(tmp_path, text, f"{DOC}#Данные")  # --docs …#Данные is the first one, the one that is named already: the second is left out and cannot be asked for by its name
    assert row and row["message"] == f"из {DOC} требования возьмутся только из названных разделов; не вошли: «Данные», «Сумма»", row
    assert row["fix"] == ADVICE + f'--docs "{DOC}#Данные" --docs "{DOC}#Сумма"' + READ_ANYWAY, row


def test_scan_says_the_same_warning_in_its_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, INTRO + TERMS + PAY)
    exit_code, answer = _scan(project, monkeypatch, docs=[f"{DOC}#1. Платёж"])
    said = [line for line in answer.get("warnings") or [] if "требования возьмутся только из названных разделов" in line]
    assert exit_code == 0 and len(said) == 1 and said[0].endswith(ADVICE + f'--docs "{DOC}#1. Платёж" --docs "{DOC}#Термины и определения"' + READ_ANYWAY), answer


# ---- the window is the reason only when it was ---------------------------------------------------------------------------------------------

def _answered(*stages: str) -> dict:
    return {"events": [{"attempt_id": "a1", "event_type": "MODEL_RESPONSE_RECEIVED", "stage_instance_id": stage} for stage in stages]}


def test_a_review_the_journal_answered_is_not_the_stage_the_window_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(step_size, "window_stop", lambda root, state, attempt, stage, measured=None: "STEP_OVER_WINDOW")
    ask = lambda state, attempt, reason: step_size.window_closed(Path("."), state, attempt, reason)
    assert ask(_answered(), "a1", "STAGE_RETRY_EXHAUSTED") is True
    assert ask(_answered("autotest-reviewer:r1"), "a1", "STAGE_RETRY_EXHAUSTED") is True  # the second review was not answered
    assert ask(_answered("autotest-reviewer:r1", "autotest-reviewer:r2"), "a1", "STAGE_RETRY_EXHAUSTED") is False
    assert ask(_answered("tc-reviewer:canonical"), "a1", "REVIEW_CONTEXT_LIMIT") is False
    assert ask(_answered(), "", "STAGE_RETRY_EXHAUSTED") is False  # no attempt, no question


def test_the_report_and_the_pipeline_ask_the_owner_of_the_question(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[object] = []
    monkeypatch.setattr(step_size, "window_closed", lambda root, state, attempt, reason: (asked.append(reason), True)[1])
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
    agree(project, monkeypatch, "NO_SUPPORTED_MODULE", docs=["docs/req.md"], profile="local-pilot-v1")
    row = _stops(ready.check(project, ["docs/req.md"], "local-pilot-v1"))[0]
    assert "модулей поддерживаемых стеков не найдено" in row["message"] and not (project / ".skillsrc").exists(), row
    assert fixes.FAMILY["NO_SUPPORTED_MODULE"] == "ASK_HUMAN" and fixes.fix_for("NO_SUPPORTED_MODULE")


# ---- the chapter a subsection is named from: its other subsections are named too -------------------------------------------------------------------

ORDERS = ("# Заказы и платежи\n\nВ документе описан сервис.\n\n## Заказы\n\n### Создание\n\nORD-1. Заказ создаётся.\n\n### Отмена\n\nORD-2. Заказ отменяется.\n\n"
          "### Возврат\n\nORD-3. Деньги возвращаются.\n\n## Общие правила\n\nОшибки — в формате JSON.\n\n## Данные\n\nСумма — число.\n")


def test_a_subsection_named_leaves_its_neighbours_in_the_chapter_named_beside_the_other_chapters(tmp_path: Path) -> None:
    row = _section_row(tmp_path, ORDERS, f"{DOC}#Создание")
    assert row is not None
    assert row["message"] == (f"из {DOC} требования возьмутся только из названных разделов; не вошли: вступление (строка 3), "
                              "«Отмена» (внутри «Заказы»), «Возврат» (внутри «Заказы»), «Общие правила», «Данные»")
    assert row["fix"] == ADVICE + f'--docs "{DOC}#Создание" --docs "{DOC}#Отмена"' + READ_ANYWAY


def test_a_chapter_named_whole_hides_no_subsection(tmp_path: Path) -> None:
    row = _section_row(tmp_path, ORDERS, f"{DOC}#Заказы")
    assert row is not None and "внутри" not in row["message"] and row["message"].endswith("«Общие правила», «Данные»")


def test_the_neighbours_of_a_subsection_count_against_the_same_ceiling_of_eight_names(tmp_path: Path) -> None:
    subs = "".join(f"### Подраздел {number}\n\nORD-{number}. Текст.\n\n" for number in range(1, 12))
    row = _section_row(tmp_path, f"# Документ\n\nВведение.\n\n## Заказы\n\n{subs}", f"{DOC}#Подраздел 1")
    assert row is not None and row["message"].count("(внутри «Заказы»)") == 8 and row["message"].endswith(" и ещё 2"), row


def test_a_neighbour_with_a_title_that_reads_as_a_secret_is_never_said(tmp_path: Path) -> None:
    text = "# Док\n\nВведение.\n\n## Заказы\n\n### Создание\n\nORD-1. Заказ.\n\n### token=abcdef1234567890abcdef\n\nORD-2. Заказ.\n"
    row = _section_row(tmp_path, text, f"{DOC}#Создание")
    assert row is not None and "abcdef1234567890abcdef" not in row["message"] + row["fix"] and "заголовок в строке 11 (внутри «Заказы»)" in row["message"], row


def test_a_chapter_that_reads_as_a_secret_is_not_named_beside_its_subsection(tmp_path: Path) -> None:
    text = "# Док\n\nВведение.\n\n## token=abcdef1234567890abcdef\n\n### Создание\n\nORD-1. Заказ.\n\n### Отмена\n\nORD-2. Заказ.\n"
    row = _section_row(tmp_path, text, f"{DOC}#Создание")
    assert row is not None and "abcdef1234567890abcdef" not in row["message"] + row["fix"] and "«Отмена»" in row["message"] and "(внутри" not in row["message"], row
