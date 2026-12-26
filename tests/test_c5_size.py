"""C5, one measure of the size of a step: the plan only warns, the estimate by the number of requirements has no soft line, and every number in an advice
is counted from the step budget of the project."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

from tests.test_openspec_selection import _scan
from tests.test_requirement_labels import DOC, _marker, _project
from tests.test_sections import _doc, _lines_of, _plan
from tools import api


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
    assert "не состоится" not in line and "не поместится" not in line and "plan" in out["result"]  # the plan is published, and it does not promise a stop the window does not give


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
    assert any("проверьте `requirements.md`: лишние ряды можно исключить на паузе охвата" in note for note in out["result"]["notes"]), out  # the line says what to do


def test_a_marker_of_62_rows_at_35_numbers_is_no_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = _planned(tmp_path, monkeypatch, capsys, _doc(35), 62)
    assert code == 0, out
    line = " ".join(_notes(out))
    assert "разметка дала 62 требований при 35 номерах документа" in line and "документ большой" not in line  # the estimate by the numbers fits: only the marker is told of


def test_csv_import_warns_only_above_the_budget(tmp_path: Path) -> None:
    from tools.build_context import IMPORT_PER_CASE, csv_import_size
    from tools.step_limits import REVIEW_MODES
    from tools.step_size import role_files, step_budget

    project = tmp_path / "project"
    project.mkdir()
    room = step_budget(project) - sum(item.stat().st_size for item in role_files("tc-reviewer", REVIEW_MODES))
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
        assert "сузьте контекст" in said and "меньше требований" not in said and "--target" not in said


def _two_documents(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], prose_rows: int, extra_rows: int = 0) -> dict:
    """A document with 20 numbered statements and a plain one with none; the marker names every numbered statement, *prose_rows* of the plain one and *extra_rows* more lines of the numbered one."""
    notes = "docs/notes.md"
    text = _doc(20) + "".join(f"Заключение {n}.\n\n" for n in range(extra_rows))  # the lines after the numbered ones: the rows of a document go by the lines
    project = _project(tmp_path, text)
    (project / notes).write_text("# Условия работы\n\n" + "".join(f"Абзац {n} без номера.\n\n" for n in range(1, 21)), encoding="utf-8")
    scan = _scan(project, monkeypatch, [DOC, notes])
    run_root = str(scan["run_root"])
    assert api.main(["prepare", "--run-root", run_root, "--stage", "context-marker:baseline"]) == 0
    slot = Path(json.loads(capsys.readouterr().out)["result"]["answer_slot"])
    places = ([(DOC, line) for line in _lines_of(_doc(20), 1)] + [(DOC, number) for number, line in enumerate(text.splitlines(), start=1) if line.startswith("Заключение")]
              + [(notes, 3 + 2 * n) for n in range(prose_rows)])
    rows = [{"source_requirement_id": f"SREQ-{n:04d}", "display_order": n, "text": f"Требование {n}", "provenance": [f"{path}:{line}"],
             "digest": "sha256:" + hashlib.sha256((project / path).read_bytes()).hexdigest()} for n, (path, line) in enumerate(places, start=1)]
    slot.write_text(json.dumps({"schema_version": "5.0.0", "stage": "context-marker", "warnings": [],
                                "artifacts": {"analytics_documentation": {"requirements": rows}, "source_code_and_diff": {"sources": ["(none) — no authorized source files"]}}}), encoding="utf-8")
    assert api.main(["submit", "--run-root", run_root, "--stage", "context-marker:baseline"]) == 0, capsys.readouterr().out
    capsys.readouterr()
    return scan


def test_rows_of_a_document_with_no_numbers_do_not_make_the_marker_bloated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = _plan(_two_documents(tmp_path, monkeypatch, capsys, 12), capsys)  # 32 rows, 20 of them from the document that has 20 numbers
    assert code == 0, out
    assert not any("разметка дала" in note for note in out["result"]["notes"]), out


def test_extra_rows_of_the_document_with_numbers_still_make_it_bloated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = _plan(_two_documents(tmp_path, monkeypatch, capsys, 12, 6), capsys)  # 26 rows of the document that has 20 numbers: 1.3 times
    assert code == 0 and any("разметка дала 26 требований при 20 номерах документа" in note for note in out["result"]["notes"]), out


# --- the plan tells the truth in advance: three states --------------------------------------------------------------------------------

STOPS = r"Ревью, скорее всего, не поместится в окно модели \(≈ \d+ КБ из {limit} КБ\), и прогон остановится после того, как {written} уже написаны\. Решите сейчас: вести по разделам или продолжать\."


def test_the_plan_of_the_record_document_says_the_review_will_not_fit_the_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = _planned(tmp_path, monkeypatch, capsys, _doc(43, 43, 42), 128)  # the live run of 128 numbers: the review view was 967 883 B, no review came
    assert code == 0 and "plan" in out["result"], out  # the plan does not stop: the estimate is no proof
    line = " ".join(_notes(out))
    assert re.search(r"документ большой: 128 требований\. " + STOPS.format(limit=850, written="кейсы"), line), line
    assert "--docs" in line and "прогон идёт дальше" not in line, line  # the runs by sections follow


def test_the_estimate_follows_the_window_of_the_project(tmp_path: Path) -> None:
    from tools.build_context import large_document

    text = "# Т\n\n" + "".join(f"1.1.{n}. Утверждение.\n\n" for n in range(1, 41))
    project = _project(tmp_path, text)
    (project / ".skillsrc").write_text('{"project":{"name":"p","language":"python"},"limits":{"step_window_bytes":300000}}', encoding="utf-8")
    found = large_document(project, {DOC: text}, {}, False, 40)  # 40 × 8 000 B and the answer: over 85 % of 300 000, within it of 1 000 000
    assert found and re.search(STOPS.format(limit=255, written="кейсы"), found[1]), found


def test_window_zero_leaves_no_stop_to_warn_of(tmp_path: Path) -> None:
    from tools.build_context import large_document

    project = _project(tmp_path, "# Т\n")
    (project / ".skillsrc").write_text('{"project":{"name":"p","language":"python"},"limits":{"step_window_bytes":0}}', encoding="utf-8")
    found = large_document(project, {}, {}, False, 128)
    assert found and "не поместится" not in found[1] and "прогон идёт дальше" in found[1], found


@pytest.mark.parametrize("language, numbers, asks", [("java", 40, False), ("java", 70, True), ("python", 40, False), ("python", 70, False), ("python", 97, True)])
def test_the_question_of_the_plan_for_autotests_is_asked_by_the_measure_of_the_language(tmp_path: Path, language: str, numbers: int, asks: bool) -> None:
    from tools.build_context import large_document

    found = large_document(_project(tmp_path, "# Т\n"), {}, {}, True, numbers, language=language)  # Java: 13 000 B a number, Python: 8 000 (its campaign)
    assert found and bool(re.search(STOPS.format(limit=850, written="автотесты"), found[1])) is asks, found
    assert asks or ("Решите сейчас" not in found[1] and "прогон идёт дальше" in found[1]), found  # between the two measures: the warning of the level below, no question


def test_the_question_for_the_autotests_of_java_begins_where_13_000_a_number_do_not_fit_the_window(tmp_path: Path) -> None:
    from tools.build_context import AUTOTEST_PER_NUMBER, large_document
    from tools.step_limits import REVIEW_MODES
    from tools.step_size import REVIEW_ANSWER_BYTES, role_files

    room = int(1_000_000 * 0.85) - sum(item.stat().st_size for item in role_files("autotest-reviewer", REVIEW_MODES)) - REVIEW_ANSWER_BYTES["autotest-reviewer"]
    fits = room // AUTOTEST_PER_NUMBER
    project = _project(tmp_path, "# Т\n")
    for numbers, asks in ((fits, False), (fits + 1, True)):
        found = large_document(project, {}, {}, True, numbers, language="java")
        assert bool(found and "Решите сейчас" in found[1]) is asks, (numbers, found)


def _with_limits(tmp_path: Path, **limits: int) -> Path:
    project = _project(tmp_path, "# Т\n")
    (project / ".skillsrc").write_text(json.dumps({"project": {"name": "p", "language": "python"}, "limits": limits}), encoding="utf-8")
    return project


def _room(role: str, window: int, answer: int) -> int:
    from tools.step_limits import REVIEW_MODES
    from tools.step_size import role_files

    return int(window * 0.85) - sum(item.stat().st_size for item in role_files(role, REVIEW_MODES)) - answer


def test_the_cap_of_an_advice_is_the_lower_of_the_budget_and_the_window(tmp_path: Path) -> None:
    from tools.build_context import AUTOTEST_PER_NUMBER, REVIEW_PER_NUMBER, review_cap
    from tools.step_limits import REVIEW_MODES
    from tools.step_size import role_files

    big = _with_limits(tmp_path / "a", step_input_bytes=5_000_000)  # a budget the default window does not hold: 622 of the budget, 98 of the window
    assert review_cap(big) == _room("tc-reviewer", 1_000_000, 40_000) // REVIEW_PER_NUMBER
    narrow = _with_limits(tmp_path / "b", step_window_bytes=300_000)  # a window below the default budget
    assert review_cap(narrow) == _room("tc-reviewer", 300_000, 40_000) // REVIEW_PER_NUMBER
    assert review_cap(narrow, True, "java") == _room("autotest-reviewer", 300_000, 70_000) // AUTOTEST_PER_NUMBER  # the question's measure of Java
    off = _with_limits(tmp_path / "c", step_input_bytes=5_000_000, step_window_bytes=0)  # no window: the budget alone
    assert review_cap(off) == (5_000_000 - sum(item.stat().st_size for item in role_files("tc-reviewer", REVIEW_MODES))) // REVIEW_PER_NUMBER


def test_the_advice_of_the_plan_does_not_name_a_number_the_window_does_not_hold(tmp_path: Path) -> None:
    from tools.build_context import REVIEW_PER_NUMBER, large_document

    project = _with_limits(tmp_path, step_input_bytes=5_000_000)
    found = large_document(project, {}, {}, False, 700)  # a document no heading divides: the number of files' worth of requirements
    assert found and f"не больше {_room('tc-reviewer', 1_000_000, 40_000) // REVIEW_PER_NUMBER} на файл" in found[2] and "не больше 622" not in found[2], found


def test_the_advice_for_a_csv_does_not_name_more_cases_than_the_window_holds(tmp_path: Path) -> None:
    from tools.build_context import IMPORT_PER_CASE, csv_import_size

    found = csv_import_size(_with_limits(tmp_path, step_input_bytes=5_000_000), 2000)
    assert found and f"до {_room('tc-reviewer', 1_000_000, 40_000) // IMPORT_PER_CASE} на прогон" in found[2], found


def test_the_budget_and_the_window_come_from_one_read_of_the_skillsrc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import skillsrc_manifest
    from tools.build_context import csv_import_size, large_document, review_cap

    project = _with_limits(tmp_path, step_input_bytes=5_000_000, step_window_bytes=400_000)
    reads: list[int] = []
    real = skillsrc_manifest.load_skillsrc
    monkeypatch.setattr(skillsrc_manifest, "load_skillsrc", lambda *args, **kwargs: reads.append(1) or real(*args, **kwargs))
    for ask in (lambda: review_cap(project), lambda: large_document(project, {}, {}, False, 700), lambda: csv_import_size(project, 2000)):
        reads.clear()
        ask()
        assert len(reads) == 1, len(reads)


def test_a_csv_of_200_cases_says_the_review_will_not_fit_the_window(tmp_path: Path) -> None:
    from tools.build_context import csv_import_size

    project = tmp_path / "project"
    project.mkdir()
    found = csv_import_size(project, 200)  # 200 × 4 500 B and the answer
    assert found and "CSV большой: 200 кейсов. Ревью, скорее всего, не поместится в окно модели" in found[1] and "Решите сейчас" in found[1], found


def test_runs_by_the_chapters_of_a_document_within_the_cap_are_shown_by_chapters(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.assemble_sections import where

    project = _project(tmp_path, _doc(20, 20))  # 40 numbers: one run holds them, but the human led one run per chapter
    _scan(project, monkeypatch, [f"{DOC}#1. Глава 1"])
    _scan(project, monkeypatch, [f"{DOC}#2. Глава 2"])
    found = where(project, DOC)
    assert [(row["section"], row["numbers"], row["state"]) for row in found["sections"]] == [("1. Глава 1", 20, "no_csv"), ("2. Глава 2", 20, "no_csv")], found


def test_a_whole_file_run_keeps_the_document_one_section(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.assemble_sections import where

    project = _project(tmp_path, _doc(20, 20))
    _scan(project, monkeypatch, [DOC])
    found = where(project, DOC)
    assert [(row["section"], row["numbers"], row["state"]) for row in found["sections"]] == [(None, 40, "no_csv")], found


# --- the number for the human is the project's own, by the language of the run
def test_the_number_for_the_human_of_a_review_over_the_budget_is_the_projects_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_review_stage import _prepare, _run
    from tools import step_limits, step_size
    from tools.build_context import review_cap

    run = _run(tmp_path, monkeypatch)
    for module in (step_limits, step_size):  # the reader of the number and the one of the stop
        monkeypatch.setattr(module, "step_budget", lambda *_args, **_kwargs: 20_000)  # the budget of this project: less than the role of the review alone takes
    code, out = _prepare(capsys, run)
    budget = out["result"]["budget"]
    assert code == 0 and budget["fits"] is False, out
    assert f"не больше {review_cap(run['project'])}" in budget["human"] and "не больше 59" not in budget["human"], budget  # not the number of the default budget


def _over_budget_autotest_review(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, dict]:
    from tests.helpers import prepare_stage
    from tests.helpers_mode_b import INDEPENDENT, run_generator, shared_autotest_run
    from tools import step_limits, step_size

    run = shared_autotest_run(tmp_path)
    assert run_generator(run)[0] == 0
    for module in (step_limits, step_size):  # the reader of the number and the one of the stop
        monkeypatch.setattr(module, "step_budget", lambda *_args, **_kwargs: 18_000)  # less than the review of the autotests takes
    code, out = prepare_stage(run["root"], "autotest-reviewer:r1", *INDEPENDENT)
    assert code == 0 and out["result"]["budget"]["fits"] is False, out
    return Path(run["root"]).parents[1], out["result"]["budget"]


def test_the_phrase_for_the_human_of_an_autotest_step_over_the_budget_is_asked_with_the_language_of_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import step_size

    asked: list[tuple] = []
    real = step_size.over_budget_human
    monkeypatch.setattr(step_size, "over_budget_human", lambda *args: asked.append(args) or real(*args))
    project, _budget = _over_budget_autotest_review(tmp_path, monkeypatch)
    assert [(role, Path(where).resolve(), language) for role, where, language in asked] == [("autotest-reviewer", project.resolve(), "python")], asked  # the project and the adapter of its baseline


def test_the_hint_of_an_autotest_step_over_the_budget_is_asked_with_the_language_of_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import build_context

    asked: list[tuple] = []
    real = build_context.review_cap
    monkeypatch.setattr(build_context, "review_cap", lambda *args, **kwargs: asked.append(args) or real(*args, **kwargs))
    _over_budget_autotest_review(tmp_path, monkeypatch)
    assert any(args[1:] == (True, "python") for args in asked), asked  # the hint of ``measure``: automation, and the language


def test_a_big_budget_does_not_silence_the_window_state(tmp_path: Path) -> None:
    from tools.build_context import large_document

    project = _project(tmp_path, "# Т\n")
    (project / ".skillsrc").write_text('{"project":{"name":"p","language":"python"},"limits":{"step_input_bytes":5000000}}', encoding="utf-8")
    found = large_document(project, {}, {}, False, 128)  # the budget holds 128 numbers, the window of 1 000 000 B does not
    assert found and "Ревью, скорее всего, не поместится в окно модели" in found[1], found


def test_the_expected_answer_is_part_of_the_estimate_against_the_window(tmp_path: Path) -> None:
    from tools.build_context import REVIEW_PER_NUMBER, large_document
    from tools.step_limits import REVIEW_MODES
    from tools.step_size import REVIEW_ANSWER_BYTES, role_files

    project = _project(tmp_path, "# Т\n")
    role = sum(item.stat().st_size for item in role_files("tc-reviewer", REVIEW_MODES))
    fits = (850_000 - role - REVIEW_ANSWER_BYTES["tc-reviewer"]) // REVIEW_PER_NUMBER  # the last count the review holds with its role and its answer
    assert "не поместится" not in large_document(project, {}, {}, False, fits)[1]
    assert "не поместится" in large_document(project, {}, {}, False, fits + 1)[1]  # one number more, and without the answer in the sum it would still fit


def test_the_estimate_of_a_bloated_marker_takes_the_language_and_the_lines_of_the_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import build_context, model_inputs

    calls: list[tuple] = []
    real = build_context.large_document
    monkeypatch.setattr(build_context, "large_document", lambda *args, **kwargs: calls.append(args) or real(*args, **kwargs))
    monkeypatch.setattr(model_inputs, "PROFILE_LOCAL_PILOT", "cases-only-v1")  # a run of this profile is estimated as one with autotests: the language is asked
    monkeypatch.setattr(model_inputs, "_autotest_language", lambda _root, _attempt: "python")
    code, out = _planned(tmp_path, monkeypatch, capsys, _doc(30), 70)  # 70 rows at 30 numbers: bloated, and over the budget by its rows
    assert code == 0 and len(calls) == 3, (out, calls)  # the size row of the plan of scan, then the two estimates of the plan
    first, second = calls[1:]
    assert first[3] is True and second[3] is True and second[4] == 30  # the numbers of the document stand for the rows
    assert second[6] == "python" and second[7] and second[7] == first[7], second  # the language and the lines of the requirements of the plan
