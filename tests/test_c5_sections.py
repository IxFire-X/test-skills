"""C5, round 3: one command says where the runs of a document stand, by the sections the runs themselves name.  The plan of a run with autotests cuts a document finer
than the cap of the cases (21 of Java, 37 of Python against 59): the sections it names are found whatever the cap says; a run without a set answers for the lines it named
and for no part of them; a section belongs to the newest run that has a CSV of it, and the one file holds no case of an older run in its place."""
from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

import pytest

from tests.test_openspec_selection import _scan
from tests.test_requirement_labels import DOC, _project
from tests.test_sections import _doc as _chapters
from tools import assemble_sections
from tools.assemble_sections import AssembleRefused, assemble, where


def _doc(*chapters: tuple[int, ...]) -> str:
    """Chapters of subsections: ``_doc((20, 20), (20, 20))`` — two chapters, each of two subsections of 20 numbered statements."""
    out = "# Требования\n\nВводный текст без номеров.\n\n"
    for chapter, subsections in enumerate(chapters, start=1):
        out += f"## {chapter}. Глава {chapter}\n\n"
        for sub, size in enumerate(subsections, start=1):
            out += f"### Раздел {chapter}.{sub}\n\n" + "".join(f"{chapter}.{sub}.{n}. Утверждение {chapter}.{sub}.{n}.\n\n" for n in range(1, size + 1))
    return out


def _run(project: Path, monkeypatch: pytest.MonkeyPatch, *docs: str) -> str:
    return Path(_scan(project, monkeypatch, list(docs))["run_root"]).name


def _outcomes(monkeypatch: pytest.MonkeyPatch, *, csv: tuple[str, ...] = (), no_set: tuple[str, ...] = ()) -> None:
    """What the journals of the runs say of their end: the runs of *csv* hold a published CSV, those of *no_set* were closed without a set; the others stay open."""
    real = assemble_sections._facts

    def facts(project: Path, run_id: str, **kwargs: Any) -> dict[str, Any]:
        fact = real(project, run_id, **kwargs)
        if run_id in csv:
            return {**fact, "csv": b"csv", "bundle": str(Path(fact["root"]) / "published" / "set.zephyr-scale.csv"), "code": None}
        return {**fact, "code": "LEFT_BEFORE_REVIEW"} if run_id in no_set else fact

    monkeypatch.setattr(assemble_sections, "_facts", facts)


def _rows(project: Path) -> list[tuple[str | None, int, str]]:
    return [(row["section"], row["numbers"], row["state"]) for row in where(project, DOC)["sections"]]


def test_the_runs_a_plan_named_by_subsections_are_found_where_the_cap_cuts_by_chapters(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _doc((20, 20), (20, 20), (20, 20)))  # 120 numbers, three chapters of 40: the cap of 59 stops at the chapters
    for chapter in (1, 2, 3):
        for sub in (1, 2):
            _run(project, monkeypatch, f"{DOC}#Раздел {chapter}.{sub}")
    assert _rows(project) == [(f"Раздел {chapter}.{sub}", 20, "no_csv") for chapter in (1, 2, 3) for sub in (1, 2)]
    assert where(project, DOC)["complete"] is False


def test_the_chapters_are_told_apart_to_the_depth_the_runs_went(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _doc((20, 20), (20, 20), (20, 20)))
    _run(project, monkeypatch, f"{DOC}#1. Глава 1")  # a chapter whole
    _run(project, monkeypatch, f"{DOC}#Раздел 2.1")  # a chapter by its subsections, one of them so far
    assert _rows(project) == [("1. Глава 1", 40, "no_csv"), ("Раздел 2.1", 20, "no_csv"), ("Раздел 2.2", 20, "not_started"), ("3. Глава 3", 40, "not_started")]


def test_a_document_one_run_holds_but_led_by_its_chapters_is_shown_by_chapters(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(20, 20))  # 40 numbers: within the cap
    _run(project, monkeypatch, f"{DOC}#1. Глава 1")
    _run(project, monkeypatch, f"{DOC}#2. Глава 2")
    assert _rows(project) == [("1. Глава 1", 20, "no_csv"), ("2. Глава 2", 20, "no_csv")]


@pytest.mark.parametrize("end", ["no_set", "open"])
def test_a_run_of_the_whole_file_without_a_set_answers_for_the_file_not_for_its_chapters(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, end: str) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))  # 128 numbers
    whole = _run(project, monkeypatch, DOC)
    chapter = _run(project, monkeypatch, f"{DOC}#1. Глава 1")
    _outcomes(monkeypatch, csv=(chapter,), no_set=(whole,) if end == "no_set" else ())
    assert _rows(project) == [("1. Глава 1", 43, "passed"), ("2. Глава 2", 43, "not_started"), ("3. Глава 3", 42, "not_started")]
    with pytest.raises(AssembleRefused) as refused:
        assemble(project, [], doc=DOC)
    assert refused.value.code == "ASSEMBLE_SECTIONS_MISSING"


def test_a_run_of_a_chapter_without_a_set_answers_for_no_part_of_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _doc((40, 40), (40, 40)))  # 160 numbers: the chapters of 80 are cut by the cap into their subsections
    _run(project, monkeypatch, f"{DOC}#1. Глава 1")
    assert _rows(project) == [("Раздел 1.1", 40, "not_started"), ("Раздел 1.2", 40, "not_started"), ("Раздел 2.1", 40, "not_started"), ("Раздел 2.2", 40, "not_started")]


def test_a_run_of_a_chapter_with_a_csv_answers_for_the_parts_of_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _doc((40, 40), (40, 40)))
    chapter = _run(project, monkeypatch, f"{DOC}#1. Глава 1")
    _outcomes(monkeypatch, csv=(chapter,))
    assert _rows(project) == [("Раздел 1.1", 40, "passed"), ("Раздел 1.2", 40, "passed"), ("Раздел 2.1", 40, "not_started"), ("Раздел 2.2", 40, "not_started")]


def test_a_section_run_again_after_the_whole_file_is_the_newer_runs_and_the_rest_the_older_ones(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    whole = _run(project, monkeypatch, DOC)
    rerun = _run(project, monkeypatch, f"{DOC}#2. Глава 2")
    _outcomes(monkeypatch, csv=(whole, rerun))
    found = where(project, DOC)
    assert [(row["section"], row["numbers"], row["state"], row["run_id"]) for row in found["sections"]] == [("2. Глава 2", 43, "passed", rerun), (None, 85, "passed", whole)] and found["complete"] is True


def test_a_run_of_the_whole_file_after_its_sections_is_the_document(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    section = _run(project, monkeypatch, f"{DOC}#2. Глава 2")
    whole = _run(project, monkeypatch, DOC)
    _outcomes(monkeypatch, csv=(whole, section))
    assert [(row["section"], row["run_id"]) for row in where(project, DOC)["sections"]] == [(None, whole)]


def _with_cases(monkeypatch: pytest.MonkeyPatch, project: Path, cases: dict[str, dict[str, list[str]]]) -> None:
    """The runs of *cases* hold an accepted set: ``{run: {the title of a case: the numbers of the statements it checks}}``, each statement a requirement on its line of the document as it is now."""
    real, lines = assemble_sections._facts, (project / DOC).read_text(encoding="utf-8").splitlines()

    def fact(run_id: str) -> dict[str, Any]:
        numbers = list(dict.fromkeys(number for of in cases[run_id].values() for number in of))
        at = {number: next(line for line, text in enumerate(lines, 1) if text.startswith(f"{number}. ")) for number in numbers}
        document = {"source_requirements": [{"source_requirement_id": f"SREQ-{number}", "text": lines[at[number] - 1], "provenance": [f"{DOC}:{at[number]}"]} for number in numbers],
                    "source_to_canonical_mappings": [{"source_requirement_id": f"SREQ-{number}", "canonical_requirement_ids": [f"CREQ-{number}"]} for number in numbers],
                    "test_cases": [{"title": title, "requirement_ids": [f"CREQ-{number}" for number in of]} for title, of in cases[run_id].items()]}
        csv = "\ufeffName,Step\r\n" + "".join(f'{title},"шаг\nещё ""строка"""\r\n,второй\r\n' for title in cases[run_id])
        return {"document": document, "csv": csv.encode("utf-8"), "code": None, "bundle": "set", "titles": [title.casefold() for title in cases[run_id]], "names": [title.casefold() for title in cases[run_id]]}

    held = {run_id: fact(run_id) for run_id in cases}
    monkeypatch.setattr(assemble_sections, "_facts", lambda root, run_id, **more: {**real(root, run_id, **more), "attempt_id": "0" * 32, **held.get(run_id, {})})
    monkeypatch.setattr(assemble_sections, "_with_fields", lambda *_args: (None, ""))


def _left_out_of_scope(monkeypatch: pytest.MonkeyPatch, project: Path, run_id: str, *numbers: str) -> None:
    """The marking of the run *run_id* holds the statements *numbers* too, and its scope does not."""
    lines = (project / DOC).read_text(encoding="utf-8").splitlines()
    rows = [{"source_requirement_id": f"OUT-{number}", "text": text, "provenance": [f"{DOC}:{at}"]} for number in numbers for at, text in enumerate(lines, 1) if text.startswith(f"{number}. ")]
    monkeypatch.setattr(assemble_sections, "_outside_scope", lambda fact: rows if fact["run_id"] == run_id else [])


def _file(said: dict[str, Any]) -> list[str]:
    """The names of the cases of the one file, each with both of its records."""
    rows = list(csv.reader(io.StringIO(Path(said["output"]).read_bytes().decode("utf-8-sig"), newline="")))[1:]
    assert [row for row in rows if not row[0]] == [["", "второй"]] * (len(rows) // 2), rows
    return [row[0] for row in rows if row[0]]


OLD = {"Первая глава": ["1.1.1"], "Обе главы": ["1.1.2", "2.1.1"], "Обе главы ещё раз": ["1.1.1", "2.1.2"], "Вторая глава": ["2.1.1"], "Третья глава": ["3.1.1"]}


def test_the_one_file_holds_no_case_of_a_section_a_newer_run_took(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    older = _run(project, monkeypatch, *(f"{DOC}#{chapter}. Глава {chapter}" for chapter in (1, 2, 3)))
    newer = _run(project, monkeypatch, f"{DOC}#1. Глава 1")
    _with_cases(monkeypatch, project, {older: OLD, newer: {"Первая глава (новый)": ["1.1.1"], "Обе главы ещё раз": ["1.1.1"]}})
    said = assemble(project, [], doc=DOC)
    assert _file(said) == ["Первая глава (новый)", "Обе главы ещё раз", "Обе главы", "Вторая глава", "Третья глава"], said  # the same check under the same name is the newer run's; the other one stays
    assert (said["cases"], said["title_repeats"]) == (5, 0) and "left_out" not in said and where(project, DOC)["complete"] is True


@pytest.mark.parametrize("whole", [False, True], ids=["a run of sections", "a run of the whole file"])
def test_a_case_on_a_changed_requirement_of_that_section_is_left_out_and_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, whole: bool) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    older = _run(project, monkeypatch, *([DOC] if whole else [f"{DOC}#{chapter}. Глава {chapter}" for chapter in (1, 2, 3)]))
    _with_cases(monkeypatch, project, {older: OLD})
    _rewrite(project, "Утверждение 1.2.", "Утверждение переписано.")
    newer = _run(project, monkeypatch, f"{DOC}#1. Глава 1")
    _with_cases(monkeypatch, project, {newer: {"Первая глава (новый)": ["1.1.1", "1.1.2"]}})
    said = assemble(project, [], doc=DOC)
    assert _file(said) == ["Первая глава (новый)", "Обе главы ещё раз", "Вторая глава", "Третья глава"], said
    assert said["complete"] is False and "не вошёл 1 кейс из 5: в разделе «1. Глава 1» изменилось: 1.1.2. Прогоните раздел «2. Глава 2», чтобы эти проверки вернулись." in said["left_out"], said
    assert list(said).index("left_out") < list(said).index("output")  # one of five is over a tenth: before the name of the file
    found = where(project, DOC)
    assert found["complete"] is False and found["left_out"] == said["left_out"] and "changed" not in found, found


def test_a_part_of_a_chapter_run_again_is_the_newer_runs_and_the_rest_the_chapters(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _doc((20, 20), (20, 20), (20, 20)))
    older = _run(project, monkeypatch, *(f"{DOC}#{chapter}. Глава {chapter}" for chapter in (1, 2, 3)))
    _with_cases(monkeypatch, project, {older: {"Старый 1.1": ["1.1.1"], "Старый 1.2": ["1.2.1"], "Вторая глава": ["2.1.1"]}})
    _rewrite(project, "Утверждение 1.1.1.", "Утверждение переписано.")
    newer = _run(project, monkeypatch, f"{DOC}#Раздел 1.1")
    _with_cases(monkeypatch, project, {newer: {"Новый 1.1": ["1.1.1"]}})
    found = where(project, DOC)
    assert [(row["section"], row["numbers"], row["state"], row["run_id"]) for row in found["sections"]] == [
        ("Раздел 1.1", 20, "passed", newer), ("1. Глава 1", 20, "passed", older), ("2. Глава 2", 40, "passed", older), ("3. Глава 3", 40, "passed", older)]
    assert found["complete"] is True and "changed" not in found, found
    assert _file(assemble(project, [], doc=DOC)) == ["Новый 1.1", "Старый 1.2", "Вторая глава"]
    _rewrite(project, "Утверждение 1.2.1.", "Утверждение другое.")
    assert "«1. Глава 1» изменён" in where(project, DOC)["changed"]  # what is left of the chapter is watched as before


def test_a_part_of_a_section_run_again_after_the_whole_file_is_the_newest_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _doc((20, 20), (20, 20)))
    whole, chapter, part = (_run(project, monkeypatch, doc) for doc in (DOC, f"{DOC}#1. Глава 1", f"{DOC}#Раздел 1.1"))
    _with_cases(monkeypatch, project, {whole: {"А1": ["1.1.1"], "А2": ["2.1.1"]}, chapter: {"Б11": ["1.1.1"], "Б12": ["1.2.1"]}, part: {"В11": ["1.1.1"]}})
    assert _file(assemble(project, [], doc=DOC)) == ["В11", "Б12", "А2"]


def test_a_case_the_person_took_out_of_the_newer_run_does_not_come_back_from_the_older_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    older, newer = _run(project, monkeypatch, DOC), _run(project, monkeypatch, f"{DOC}#1. Глава 1")
    _with_cases(monkeypatch, project, {older: OLD, newer: {"Первая глава (новый)": ["1.1.1"]}})
    held = assemble_sections._facts
    monkeypatch.setattr(assemble_sections, "_facts", lambda root, run_id, **more: {**held(root, run_id, **more), **({"taken_out": ["обе главы ещё раз"]} if run_id == newer else {})})
    said = assemble(project, [], doc=DOC)
    assert _file(said) == ["Первая глава (новый)", "Обе главы", "Вторая глава", "Третья глава"], said
    assert said["left_out"] == "Без кейсов остались: 2.1.2."  # the only case of it was the one taken out
    assert "complete" not in said and where(project, DOC)["complete"] is True  # the person left it so: no run brings it back


def test_a_requirement_that_waited_in_the_older_run_is_not_said_where_a_newer_run_took_its_section(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    older, newer = _run(project, monkeypatch, DOC), _run(project, monkeypatch, f"{DOC}#1. Глава 1")
    _with_cases(monkeypatch, project, {older: OLD, newer: {"Первая глава (новый)": ["1.1.1"]}})
    held, waits = assemble_sections._facts, [{"requirement": f"CREQ-{number}", "number": number} for number in ("1.1.1", "2.1.1")]
    waiting = {"awaiting": waits, "without_words": {row["requirement"]: row["number"] for row in waits}}  # as ``_uncovered`` gives them: the two keys together
    monkeypatch.setattr(assemble_sections, "_facts", lambda root, run_id, **more: {**held(root, run_id, **more), **(waiting if run_id == older else {})})
    said = assemble(project, [], doc=DOC)["without_case"]
    assert "2.1.1" in said and "1.1.1" not in said, said


@pytest.mark.parametrize(("edited", "kept", "said_of"), [
    (False, True, None), (True, False, "Без кейса: 1.1.2 — вне охвата нового прогона, документ с тех пор изменён.")], ids=["as it was", "edited"])
def test_a_case_of_a_requirement_the_newer_run_left_out_of_its_scope(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edited: bool, kept: bool, said_of: str | None) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    older = _run(project, monkeypatch, DOC)
    _with_cases(monkeypatch, project, {older: {"К1": ["1.1.1"], "К2": ["1.1.2"], "Вторая глава": ["2.1.1"]}})
    if edited:
        _rewrite(project, "Утверждение 1.2.", "Утверждение переписано.")
    newer = _run(project, monkeypatch, f"{DOC}#1. Глава 1")
    _with_cases(monkeypatch, project, {newer: {"К1 новый": ["1.1.1"]}})
    _left_out_of_scope(monkeypatch, project, newer, "1.1.2")
    said, found = assemble(project, [], doc=DOC), where(project, DOC)
    assert _file(said) == ["К1 новый", *(["К2"] if kept else []), "Вторая глава"], said
    assert said.get("left_out") == found.get("left_out") == said_of and found["complete"] is kept and ("complete" in said) is not kept, (said, found)


def test_a_case_that_also_checks_a_requirement_the_newer_run_took_is_the_newer_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    older, newer = _run(project, monkeypatch, DOC), _run(project, monkeypatch, f"{DOC}#1. Глава 1")
    _with_cases(monkeypatch, project, {older: {"К12": ["1.1.1", "1.1.2"], "Вторая глава": ["2.1.1"]}, newer: {"К1 новый": ["1.1.1"]}})
    _left_out_of_scope(monkeypatch, project, newer, "1.1.2")
    said = assemble(project, [], doc=DOC)
    assert _file(said) == ["К1 новый", "Вторая глава"] and said["left_out"] == "Без кейса: 1.1.2 — вне охвата нового прогона." and "complete" not in said, said


def test_a_run_no_case_of_which_is_in_the_file_is_not_asked_for_the_fields_of_zephyr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    older, newer = _run(project, monkeypatch, DOC), _run(project, monkeypatch, f"{DOC}#1. Глава 1")
    _with_cases(monkeypatch, project, {older: {"Старый": ["1.1.1"]}, newer: {"Новый": ["1.1.1"]}})
    asked: list[str] = []
    monkeypatch.setattr(assemble_sections, "_with_fields", lambda _project, facts: (asked.extend(fact["run_id"] for fact in facts), (None, ""))[1])
    assert _file(assemble(project, [], doc=DOC)) == ["Новый"] and asked == [newer]


def test_a_case_of_the_person_both_runs_gave_back_stands_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The review of both runs refused the new wording of a case of ``--cases``: the CSV of each ends with it as the person had it."""
    project = _project(tmp_path, _chapters(43, 43, 42))
    older, newer = _run(project, monkeypatch, DOC), _run(project, monkeypatch, f"{DOC}#1. Глава 1")
    _with_cases(monkeypatch, project, {older: {"Старый": ["1.1.1"], "Вторая глава": ["2.1.1"]}, newer: {"Новый": ["1.1.1"]}})
    held, back = assemble_sections._facts, {older: ["Мой кейс", "Мой другой"], newer: ["Мой кейс"]}

    def facts(root: Path, run_id: str, **more: Any) -> dict[str, Any]:
        fact = held(root, run_id, **more)
        return {**fact, "csv": fact["csv"] + "".join(f"{name},шаг\r\n,второй\r\n" for name in back[run_id]).encode("utf-8"), "names": [*fact["names"], *(name.casefold() for name in back[run_id])]}

    monkeypatch.setattr(assemble_sections, "_facts", facts)
    assert _file(assemble(project, [], doc=DOC)) == ["Новый", "Мой кейс", "Вторая глава", "Мой другой"]


def test_the_chapters_whose_runs_gave_no_set_are_named_and_the_file_is_not_whole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    first, _open, ended = (_run(project, monkeypatch, f"{DOC}#{chapter}. Глава {chapter}") for chapter in (1, 2, 3))
    _with_cases(monkeypatch, project, {first: {"Первая глава": ["1.1.1"]}})
    held = assemble_sections._facts
    monkeypatch.setattr(assemble_sections, "_facts", lambda root, run_id, **more: {**held(root, run_id, **more), **({"code": "UNREVIEWED"} if run_id == ended else {})})
    found, said = where(project, DOC), assemble(project, [], doc=DOC)
    assert found["complete"] is said["complete"] is False and list(said).index("left_out") < list(said).index("output")
    assert found["left_out"] == said["left_out"] == "Файл неполный: в нём нет раздела «2. Глава 2» — прогон не закрыт. Файл неполный: в нём нет раздела «3. Глава 3» — прогон закончился без принятых кейсов."


TWO_FORMS = "# Документ\n\n## Форма клиента\n\n1.1. Клиента создаёт менеджер.\n\n- Поле «Имя» обязательно.\n\n## Форма договора\n\n2.1. Договор создаёт юрист.\n\n- Поле «Имя» обязательно.\n\n## Отчёт\n\n3.1. Отчёт за месяц.\n"


@pytest.mark.parametrize("whole", [False, True], ids=["a run of sections", "a run of the whole file"])
def test_a_requirement_edited_in_one_section_is_not_taken_for_the_same_words_in_another(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, whole: bool) -> None:
    from tools import run_receipts
    from tools.carry import requirement_blocks

    project = _project(tmp_path, TWO_FORMS)
    (project / DOC).write_bytes(TWO_FORMS.encode("utf-8"))
    older = _run(project, monkeypatch, *([DOC] if whole else [f"{DOC}#{name}" for name in ("Форма клиента", "Форма договора", "Отчёт")]))
    lines, at = TWO_FORMS.splitlines(), {"С": 7, "Д": 13, "О": 17}
    rows = [{"source_requirement_id": f"S-{name}", "text": lines[line - 1].removeprefix("- "), "provenance": [f"{DOC}:{line}"]} for name, line in at.items()]
    document = {"source_requirements": rows, "source_to_canonical_mappings": [{"source_requirement_id": f"S-{name}", "canonical_requirement_ids": [f"C-{name}"]} for name in at],
                "test_cases": [{"title": title, "requirement_ids": [f"C-{name}"]} for title, name in (("Имя клиента", "С"), ("Имя договора", "Д"), ("Отчёт", "О"))]}
    blocks = requirement_blocks(rows, {DOC: TWO_FORMS.encode("utf-8")})
    real = run_receipts.read_attempt_receipt
    monkeypatch.setattr(run_receipts, "read_attempt_receipt", lambda root, *rest: {"record": {"blocks": blocks}} if Path(root).name == older else real(root, *rest))
    _rewrite(project, "- Поле «Имя» обязательно.\n\n## Форма договора", "- Поле «Имя» заполнять не нужно.\n\n## Форма договора")
    newer = _run(project, monkeypatch, f"{DOC}#Форма клиента")
    _with_cases(monkeypatch, project, {older: {"Имя клиента": ["1.1"], "Имя договора": ["2.1"], "Отчёт": ["3.1"]}, newer: {"Имя клиента не нужно": ["1.1"]}})
    held = assemble_sections._facts
    monkeypatch.setattr(assemble_sections, "_facts", lambda root, run_id, **more: {**held(root, run_id, **more), **({"document": document} if run_id == older else {})})
    found = where(project, DOC)
    assert _file(assemble(project, [], doc=DOC)) == ["Имя клиента не нужно", "Имя договора", "Отчёт"]
    assert found["complete"] is not whole and ("не вошёл 1 кейс из 3" in found.get("left_out", "")) is whole, found  # the text a run of the whole file read is not kept: in doubt the case is named


@pytest.mark.parametrize(("first", "second", "said"), [("", "#1. Глава 1", "раздел «1. Глава 1»"), ("#1. Глава 1", "#Раздел 1.1", "раздел «Раздел 1.1»"), ("#1. Глава 1", "#2. Глава 2", None)],
                         ids=["the file and a section", "a chapter and its part", "two chapters"])
def test_two_runs_that_overlap_are_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, first: str, second: str, said: str | None) -> None:
    project = _project(tmp_path, _doc((20, 20), (20, 20)))
    runs = [_run(project, monkeypatch, DOC + part) for part in (first, second)]
    _with_cases(monkeypatch, project, {run: {f"Кейс {number}": ["1.1.1"]} for number, run in enumerate(runs)})
    found = assemble(project, runs).get("both")
    assert (found and found.split(". Кейсы прогона")[0]) == (said and f"В файле кейсы обоих прогонов: {said} — прогоны {runs[0][:8]}, {runs[1][:8]}"), found


def test_two_runs_named_one_by_one_that_took_one_section_are_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    runs = [_run(project, monkeypatch, f"{DOC}#1. Глава 1") for _ in range(2)]
    _with_cases(monkeypatch, project, {run: {f"Кейс {number}": ["1.1.1"]} for number, run in enumerate(runs)})
    said = assemble(project, runs)
    assert _file(said) == ["Кейс 0", "Кейс 1"] and "раздел «1. Глава 1» — прогоны" in said["both"], said


def _marked(project: Path, doc: str, name: str, cased: list[tuple[str, ...]], bare: list[tuple[str, ...]], kind: str = "awaiting") -> dict[str, Any]:
    """The accepted set of one marking of *doc*: a requirement of it takes the lines of the statements of a tuple and is named its own way (*name*); a case on each of
    *cased*, no case on *bare* (*kind*: they wait for the analyst, or the set lacks them)."""
    lines = (project / doc).read_text(encoding="utf-8").splitlines()
    rows = {f"SREQ-{name}-{at}": [next(line for line, text in enumerate(lines, 1) if text.startswith(f"{number}. ")) for number in numbers] for at, numbers in enumerate([*cased, *bare])}
    titles = [f"кейс {name} {at}" for at in range(len(cased))]
    document = {"source_requirements": [{"source_requirement_id": sid, "text": lines[at[0] - 1], "provenance": [f"{doc}:{line}" for line in at]} for sid, at in rows.items()],
                "source_to_canonical_mappings": [{"source_requirement_id": sid, "canonical_requirement_ids": [f"C{sid}"]} for sid in rows],
                "test_cases": [{"title": title, "requirement_ids": [f"CSREQ-{name}-{at}"]} for at, title in enumerate(titles)]}
    waits = {sid: numbers[0] for sid, numbers in zip(list(rows)[len(cased):], bare)}
    return {"document": document, "csv": ("\ufeffName\r\n" + "".join(f"{title}\r\n" for title in titles)).encode("utf-8"), "code": None, "bundle": "set", "titles": titles, "names": titles,
            **({kind: [{"requirement": sid, "number": number} for sid, number in waits.items()], "without_words": waits} if waits else {})}


def _two_runs(monkeypatch: pytest.MonkeyPatch, project: Path, held: dict[str, dict[str, Any]]) -> str:
    """What the assembly of the runs of *held*, named one by one, says is without a case."""
    real = assemble_sections._facts
    monkeypatch.setattr(assemble_sections, "_facts", lambda root, run_id, **more: {**real(root, run_id, **more), "attempt_id": "0" * 32, **held[run_id]})
    monkeypatch.setattr(assemble_sections, "_with_fields", lambda *_args: (None, ""))
    return assemble(project, list(held)).get("without_case", "")


ONE, PAIR = [("1.1.1",)], [("1.1.1", "1.1.2")]


@pytest.mark.parametrize("kind", ["awaiting", "uncovered"])
@pytest.mark.parametrize(("bare", "beside", "said"), [
    (ONE, ONE, False), (ONE, [("2.1.1",)], True), (ONE, PAIR, False), (PAIR, [("1.1.1",), ("1.1.2",)], False), (PAIR, ONE, True),
], ids=["the-other-run-has-a-case", "no-run-has-one", "the-other-marking-takes-more-lines", "the-other-marking-takes-them-apart", "a-line-of-it-has-none"])
def test_a_requirement_is_without_a_case_only_where_no_run_of_the_file_has_one_on_its_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, bare: list, beside: list, said: bool) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    first, second = _run(project, monkeypatch, DOC), _run(project, monkeypatch, DOC)
    held = {first: _marked(project, DOC, "a", [], bare, kind), second: _marked(project, DOC, "b", beside, [])}
    assert ("1.1.1" in _two_runs(monkeypatch, project, held)) is said


def test_a_case_of_its_own_run_on_the_same_line_does_not_answer_for_a_requirement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    first, second = _run(project, monkeypatch, DOC), _run(project, monkeypatch, DOC)
    held = {first: _marked(project, DOC, "a", ONE, ONE), second: _marked(project, DOC, "b", [("2.1.1",)], [])}
    assert "1.1.1" in _two_runs(monkeypatch, project, held)


def test_a_case_on_the_same_line_of_another_document_does_not_answer_for_a_requirement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    (project / "other.md").write_bytes((project / DOC).read_bytes())
    first, second = _run(project, monkeypatch, DOC), _run(project, monkeypatch, "other.md")
    held = {first: _marked(project, DOC, "a", [], ONE), second: _marked(project, "other.md", "b", ONE, [])}
    assert "1.1.1" in _two_runs(monkeypatch, project, held)


def test_the_lines_are_those_of_the_document_as_it_is_now(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    first = _run(project, monkeypatch, DOC)
    older = _marked(project, DOC, "a", [], ONE)
    _rewrite(project, "1.1.1. ", "Строка, дописанная между прогонами.\n\n1.1.1. ")
    second = _run(project, monkeypatch, DOC)
    assert "1.1.1" not in _two_runs(monkeypatch, project, {first: older, second: _marked(project, DOC, "b", ONE, [])})


@pytest.mark.parametrize(("doubles", "expected"), [
    (1, "грузите только {file} (прогон {newer})."), (0, "что грузить из прогона {newer}, сказано в его отчёте, раздел «Что делать в Zephyr»."),
], ids=["repeats-removed", "repeats-left"])
def test_two_runs_of_one_section_say_what_to_load_after_the_older_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, doubles: int, expected: str) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    older, newer = (_run(project, monkeypatch, f"{DOC}#1. Глава 1") for _ in range(2))
    _with_cases(monkeypatch, project, {older: {"Прежний": ["1.1.1"]}, newer: {"Новый": ["1.1.1"]}})
    held = assemble_sections._facts
    monkeypatch.setattr(assemble_sections, "_facts", lambda root, run_id, **more: {**held(root, run_id, **more), **({"doubles": doubles, "doubles_of": 1} if run_id == newer else {})})
    monkeypatch.setattr(assemble_sections, "_own_file", lambda _project, fact: f"файл-{fact['run_id'][:8]}")
    for runs in ([older, newer], [newer, older]):  # the newer run is the later one, however they are named
        both = assemble(project, runs)["both"]
        assert f"Кейсы прогона {older[:8]} уже в Zephyr — общий файл не грузите, будут копии: " in both and "Ничего не грузили — грузите общий файл." in both, both
        assert expected.format(newer=newer[:8], file=f"файл-{newer[:8]}") in both and "--doc" not in both, both
        left = f"Повторы в прогоне {newer[:8]} не сняты: кейсы обоих прогонов по одним требованиям лежат в файле рядом. Снять их — скажите «сравни с прежним набором и оставь только новое»."
        assert (left in both) is (not doubles), both


def test_a_run_of_another_section_is_loaded_beside_the_newer_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    older, newer = (_run(project, monkeypatch, f"{DOC}#1. Глава 1") for _ in range(2))
    other = _run(project, monkeypatch, f"{DOC}#2. Глава 2")
    _with_cases(monkeypatch, project, {older: {"Прежний": ["1.1.1"]}, newer: {"Новый": ["1.1.1"]}, other: {"Вторая глава": ["2.1.1"]}})
    held = assemble_sections._facts
    monkeypatch.setattr(assemble_sections, "_facts", lambda root, run_id, **more: {**held(root, run_id, **more), **({"doubles": 1, "doubles_of": 1} if run_id == newer else {})})
    monkeypatch.setattr(assemble_sections, "_own_file", lambda _project, fact: f"файл-{fact['run_id'][:8]}")
    both = assemble(project, [older, newer, other])["both"]
    assert f"грузите только файл-{newer[:8]} (прогон {newer[:8]}), файл-{other[:8]} (прогон {other[:8]})." in both and f"Повторы в прогоне {other[:8]}" not in both, both


def test_the_joined_file_is_offered_to_nobody_where_its_fields_say_not_to_load_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    older, newer = (_run(project, monkeypatch, f"{DOC}#1. Глава 1") for _ in range(2))
    _with_cases(monkeypatch, project, {older: {"Прежний": ["1.1.1"]}, newer: {"Новый": ["1.1.1"]}})
    monkeypatch.setattr(assemble_sections, "_with_fields", lambda *_: (None, "Поля не попали. Общий файл не грузите — поля в нём пустые; загрузите файлы прогонов по одному."))
    both = assemble(project, [older, newer])["both"]
    assert "Кейсы прогона" in both and "грузите общий файл" not in both, both


def test_the_file_of_a_run_is_its_own_csv_where_the_settings_do_not_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import zephyr_template_export

    monkeypatch.setattr(zephyr_template_export, "zephyr_file", lambda *_: None)
    bundle = tmp_path / "published" / "set.csv"
    assert assemble_sections._own_file(tmp_path, {"root": str(tmp_path), "bundle": str(bundle)}) == str(bundle)


@pytest.mark.parametrize("edited", [False, True], ids=["as-it-was", "edited"])
def test_a_document_edited_since_a_run_named_one_by_one_is_said_by_its_requirements(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edited: bool) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    older = _run(project, monkeypatch, DOC)
    _with_cases(monkeypatch, project, {older: {"Первое": ["1.1.1"], "Второе": ["2.1.1"]}})
    if edited:
        _rewrite(project, "Утверждение 1.1.", "Утверждение переписано.")
    newer = _run(project, monkeypatch, DOC)
    _with_cases(monkeypatch, project, {newer: {"Новое": ["1.1.1"]}})
    said = assemble(project, [older, newer]).get("changed", "")
    expected = (f"Документ меняли после прогона {older[:8]}: 1.1.1 — его кейсы по изменённым требованиям могли устареть, а сборка берёт их как есть. "
                f"Набор прогона {older[:8]} уже в Zephyr — скажите «обнови кейсы из <выгрузка из Zephyr> по {DOC}».") if edited else ""
    assert said == expected, said


STATEMENTS = ["Статью меняет вошедший.", "Избранное без статьи даёт ошибку.", "Теги принимаются списком.", "Черновик хранится 30 дней."]


@pytest.mark.parametrize(("ids", "left_out", "edits", "turned"), [
    (True, 1, {3: "Черновик хранится 60 дней."}, [3]),
    (True, None, {2: "Теги принимаются строкой."}, [2]),
    (False, None, {2: "Теги принимаются строкой."}, [2]),
    (False, None, {1: STATEMENTS[1] + "\n- и пишет в журнал."}, [1]),
    (False, None, {1: STATEMENTS[1] + "\n- и пишет в журнал.", 2: "Теги принимаются строкой."}, [1, 2]),
], ids=["above-one-left-out", "above-a-numbered-one-written-anew", "above-an-unnumbered-one-written-anew", "a-line-added-below", "a-line-added-below-and-the-next-written-anew"])
def test_a_requirement_is_changed_only_where_its_own_lines_are_other(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ids: bool, left_out: int | None, edits: dict[int, str], turned: list[int]) -> None:
    from tools import run_receipts
    from tools.carry import requirement_blocks

    lines = [f"A0{at + 1} {text}" if ids else text for at, text in enumerate(STATEMENTS)]
    rows = [{"source_requirement_id": f"SREQ-{at}", "text": text, "provenance": [f"{DOC}:{at + 1}"]} for at, text in enumerate(lines)]
    project = _project(tmp_path, "\n".join(lines) + "\n")
    held = requirement_blocks(rows, {DOC: (project / DOC).read_bytes()})  # the receipt of the run: the marking whole cuts it
    monkeypatch.setattr(run_receipts, "read_attempt_receipt", lambda *_a: {"record": {"blocks": held}})
    monkeypatch.setattr(assemble_sections, "_outside_scope", lambda _fact: [rows[at] for at in [left_out] if at is not None])
    for at, text in edits.items():
        _rewrite(project, lines[at], f"A0{at + 1} {text}" if ids else text)
    fact = {"root": str(project / ".pilot-runs" / "r"), "baseline": "", "attempt_id": "0" * 32, "docs": [DOC], "document": {"source_requirements": [row for at, row in enumerate(rows) if at != left_out]}}
    assert sorted(assemble_sections._stood(project, fact)[1]) == [f"SREQ-{at}" for at in turned]


def test_the_rows_of_the_file_by_the_template_are_left_out_by_the_same_cases() -> None:
    table = [["Name", "Step"], ["А", "1"], ["", "2"], ["Б", "1"], ["А", "3"]]  # «В» is a case of the person the template leaves out
    fact = {"out": {0}, "order": ["А", "В", "Б", "А"]}
    assert assemble_sections._kept_rows(table, fact) == [["Name", "Step"], ["Б", "1"], ["А", "3"]]


def test_the_run_of_a_plan_the_human_answered_by_sections_is_closed_by_the_abandon_the_reference_names(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import json
    import subprocess
    import sys

    from tests.test_requirement_labels import _marker
    from tests.test_sections import _plan

    project = _project(tmp_path, _chapters(43, 43, 42))
    scan = _scan(project, monkeypatch, [DOC])
    assert _marker(project, scan, 128, capsys)[0] == 0 and _plan(scan, capsys)[0] == 0  # the plan with its question is published
    done = subprocess.run([sys.executable, "-B", "-m", "tools.run_pipeline", "finish", "--project", str(project), "--run", Path(scan["run_root"]).name, "--abandon", "LEFT_BEFORE_REVIEW"],
                          capture_output=True, text=True, encoding="utf-8", cwd=str(Path(__file__).resolve().parents[1]), check=False)  # the command as the reference prints it
    assert done.returncode == 0 and json.loads(done.stdout)["status"] == "ok", done.stdout
    assert "finish --project <abs> --run <id> --abandon LEFT_BEFORE_REVIEW" in (Path(__file__).resolve().parents[1] / "skills" / "orchestrate" / "references" / "sections.md").read_text(encoding="utf-8")


def _chapter_then_its_parts(project: Path, monkeypatch: pytest.MonkeyPatch, parts: tuple[int, ...]) -> tuple[str, list[str]]:
    """The way after ``STEP_OVER_WINDOW``: the run of «Глава 1» ended without a set, the runs of its *parts* and of the chapters 2 and 3 have a CSV."""
    chapter = _run(project, monkeypatch, f"{DOC}#1. Глава 1")
    done = [_run(project, monkeypatch, f"{DOC}#Раздел 1.{number}") for number in parts] + [_run(project, monkeypatch, f"{DOC}#{number}. Глава {number}") for number in (2, 3)]
    _outcomes(monkeypatch, csv=tuple(done), no_set=(chapter,))
    return chapter, done


def test_the_parts_of_a_chapter_that_passed_are_not_lost_where_the_run_of_the_chapter_ended_without_a_set(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _doc((20, 20), (20, 20), (20, 20)))
    _chapter_then_its_parts(project, monkeypatch, (1, 2))
    assert _rows(project) == [("Раздел 1.1", 20, "passed"), ("Раздел 1.2", 20, "passed"), ("2. Глава 2", 40, "passed"), ("3. Глава 3", 40, "passed")]
    assert where(project, DOC)["complete"] is True


def test_a_part_of_a_chapter_whose_run_ended_without_a_set_is_not_started_where_no_run_took_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _doc((20, 20), (20, 20), (20, 20)))
    _chapter_then_its_parts(project, monkeypatch, (1,))
    assert _rows(project) == [("Раздел 1.1", 20, "passed"), ("Раздел 1.2", 20, "not_started"), ("2. Глава 2", 40, "passed"), ("3. Глава 3", 40, "passed")]
    with pytest.raises(AssembleRefused) as refused:
        assemble(project, [], doc=DOC)
    assert refused.value.code == "ASSEMBLE_SECTIONS_MISSING"


def test_a_chapter_whose_run_ended_without_a_set_and_that_has_no_parts_is_no_csv_with_its_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _doc((20, 20), (20, 20), (20, 20)))
    chapter, _done = _chapter_then_its_parts(project, monkeypatch, ())
    first = where(project, DOC)["sections"][0]
    assert (first["section"], first["state"], first["code"], first["run_id"]) == ("1. Глава 1", "no_csv", "LEFT_BEFORE_REVIEW", chapter)


def _rewrite(project: Path, old: str, new: str) -> None:
    path = project / DOC
    data = path.read_bytes()
    assert old.encode("utf-8") in data
    path.write_bytes(data.replace(old.encode("utf-8"), new.encode("utf-8"), 1))


def test_a_section_edited_after_its_run_is_said_and_the_document_is_not_complete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(43, 43, 42))
    runs = tuple(_run(project, monkeypatch, f"{DOC}#{chapter}. Глава {chapter}") for chapter in (1, 2, 3))
    _outcomes(monkeypatch, csv=runs)
    _rewrite(project, "Утверждение 2.1.", "Утверждение переписано.")
    found = where(project, DOC)
    assert [row["state"] for row in found["sections"]] == ["passed", "changed", "passed"] and found["complete"] is False
    said = "раздел «2. Глава 2» изменён после прогона: кейсы по прежнему тексту"
    assert found["changed"] == said and assemble(project, [], doc=DOC)["changed"] == said  # a warning: the file is written


def test_a_run_of_the_whole_file_edited_since_is_said_as_changed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, _chapters(2))
    _outcomes(monkeypatch, csv=(_run(project, monkeypatch, DOC),))
    assert where(project, DOC)["complete"] is True
    _rewrite(project, "Вводный текст без номеров.", "Вводный текст переписан.")
    found = where(project, DOC)
    assert [row["state"] for row in found["sections"]] == ["changed"] and found["changed"].startswith("документ изменён после прогона")


@pytest.mark.parametrize("stays_too", [False, True], ids=["one section unchanged", "both unchanged"])
def test_the_one_file_holds_no_case_that_stays_in_zephyr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stays_too: bool) -> None:
    project = _project(tmp_path, _chapters(43, 43))
    first, second = _run(project, monkeypatch, f"{DOC}#1. Глава 1"), _run(project, monkeypatch, f"{DOC}#2. Глава 2")
    _with_cases(monkeypatch, project, {first: {"Как было": ["1.1.1"]}, second: {"Другой": ["2.1.1"]}})
    held, keys = assemble_sections._facts, {first: "ABC-T1", second: "ABC-T2"}

    def facts(root: Path, run_id: str, **more: Any) -> dict[str, Any]:
        fact = held(root, run_id, **more)
        name = "Как было" if run_id == first else "Другой"
        stays = frozenset({keys[run_id]}) if run_id == first or stays_too else frozenset()
        return {**fact, "csv": f"﻿Name,Key,Step\r\n{name},{keys[run_id]},шаг\r\n,,второй\r\n".encode("utf-8"), "stays": stays}

    monkeypatch.setattr(assemble_sections, "_facts", facts)
    said = assemble(project, [], doc=DOC)
    if stays_too:
        assert "output" not in said and "Грузить нечего: все 2 кейса без изменений." in said["fields"], said
    else:
        rows = list(csv.reader(io.StringIO(Path(said["output"]).read_bytes().decode("utf-8-sig"), newline="")))[1:]
        assert [row[0] for row in rows if row[0]] == ["Другой"] and "Без изменений — 1, в файл не положены" in said["fields"], said


def test_the_count_of_the_repeats_agrees_with_its_number_in_the_assembly_of_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "req.md").write_text("# Требования\n\n1. Вход по паролю.\n", encoding="utf-8")
    monkeypatch.setattr(assemble_sections, "_own_file", lambda _project, _fact: "set.csv")
    facts = [{"run_id": "a" * 32, "started": "1", "docs": ["req.md"]}, {"run_id": "b" * 32, "started": "2", "docs": ["req.md"], "doubles": 1, "doubles_of": 21}]
    said = assemble_sections._both(tmp_path, facts, "")
    assert "В файле прогона bbbbbbbb снято как повтор 1 из 21 кейса; все ли повторы прежнего набора сняты" in said, said
