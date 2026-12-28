"""updfix: a case the human brought in the CSV and the review rejected stays in the Zephyr export as the CSV had it (a tail after the accepted
cases); the report and the analyst's file name it by its Key; the accepted set, the autotests and the new cases of the model are as before."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest

from tests.test_cases_import_docs import _fragment, _to_plan
from tests.test_cases_import_new import _submit
from tests.test_partial_publication import PROFILE, _partial, _real, r1_document
from tools.cases_import import imported_value
from tools.finalize_attempt import split_cases
from tools.pilot_state import read_effective_canonical
from tools.publish_test_case_bundle import build_bundle
from tools.run_report import write_report
from tools.case_projections import restored_csv
from tools.zephyr_csv import _HEADERS

HEADER = ("Key,Name,Objective,Precondition,Priority,Folder,Labels,Test Script (Step-by-Step) - Step,Test Script (Step-by-Step) - Test Data,"
          "Test Script (Step-by-Step) - Expected Result")
CSV = (HEADER + "\r\n"
       "PC-T1,Склейка двух значений,Проверить склейку,Модуль доступен,High,/Склейка,smoke,Вызвать combine с «a» и «b»,\"left = \"\"a\"\"\nright = \"\"b\"\"\",Возвращена строка «a:b»\r\n"
       ",,,,,,,Сравнить результат с ожидаемым,—,\"Строки совпадают\n\nДлина строки 3\"\r\n"
       ",Склейка с пустым значением,Проверить склейку с пустой правой частью,,Normal,/Склейка,,Вызвать combine с «a» и пустой строкой,—,Возвращена строка «a:»\r\n")
LINKS = [{"row": 2, "source_requirement_ids": ["SREQ-0001", "SREQ-0003"], "verdict": "fits"},  # PC-T1, two steps
         {"row": 4, "source_requirement_ids": [], "reason": "пустая правая часть в документах не описана", "verdict": "fits"}]  # no Key, outside the documents
STAGE = "tc-generator:rework-1"
FINDING = "Нет проверки состояния."


def _rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], number: int, rounds: int = 1, profile: str = "local-pilot-v1", passes: bool = False,
              zephyr: dict | None = None) -> dict:
    """An import run whose review rejects case ``number`` (1-based; 3 is the new one); with a round of rework its generator gives it up, without one the set is published
    at once: the set is published."""
    from tests.test_review_canaries import _answer, _boundary_and_removed, _candidate, _finding, _open, _select
    from tests.test_stage_steps import _call
    from tools import orchestrate_test_case_revision as orchestrate, review_steps

    from tests import helpers_run

    scan, make = helpers_run.csv_scan, helpers_run.csv_project

    def project_with_template(path: Path, text: str) -> Path:  # the template of the project's Zephyr export is set before the scan, as a tester sets it
        from tests.test_zephyr_template import _template_bytes

        project = make(path, text)
        (project / "zephyr").mkdir()
        (project / "zephyr" / "stubs.csv").write_bytes(_template_bytes())
        skillsrc = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
        (project / ".skillsrc").write_text(json.dumps({**skillsrc, "projection": {"zephyr": {"template": "zephyr/stubs.csv", **(zephyr or {})}}}), encoding="utf-8")
        return project

    monkeypatch.setattr(helpers_run, "csv_project", project_with_template)
    monkeypatch.setattr(helpers_run, "CSV", CSV)
    monkeypatch.setattr(helpers_run, "csv_scan", lambda project, patch, **flags: scan(project, patch, profile=profile, **flags))
    monkeypatch.setattr(orchestrate, "reject_share", lambda *_args: 50)
    monkeypatch.setattr(review_steps, "reject_share", lambda *_args: 50)
    monkeypatch.setattr(orchestrate, "rework_rounds", lambda *_args: rounds)
    monkeypatch.setattr(review_steps, "rework_rounds", lambda *_args: rounds)
    run = _to_plan(tmp_path, monkeypatch, links=LINKS)
    run["run_root"] = run["root"]
    assert _submit(run, _fragment(run))[0] == 0
    _open(run, monkeypatch)
    target = _candidate(run)["test_cases"][number - 1]
    findings = [*_boundary_and_removed(run), _finding("BLOCKING", [target["case_id"]], FINDING)]
    selected = _select(run, _answer(run, "ТРЕБУЕТ ДОРАБОТКИ", findings=findings))
    if rounds:
        assert selected["status"] == "REWORK_PENDING"
        assert _call(capsys, "prepare", run["root"], STAGE)[0] == 0
        if passes:  # the generator hands the case back as it is and the second round accepts it: every case is back
            from tests.test_rework_review import _answer as second, _open as open_second
            from tests.test_stage_steps import _put

            _put(run["root"], STAGE, {"schema_version": "1.0.0", "status": "COMPLETE", "batch_id": "rework-1", "test_cases": [target]})
            assert _call(capsys, "submit", run["root"], STAGE)[0] == 0 and open_second(run, capsys)[0] == 0
            _put(run["root"], "tc-reviewer:rework-1", second(run))
            assert _call(capsys, "submit", run["root"], "tc-reviewer:rework-1")[0] == 0
        else:
            assert _call(capsys, "submit", run["root"], STAGE, "--abort", "REWORK_UNUSABLE")[0] == 0
    else:
        assert selected["status"] == "EFFECTIVE_SELECTED"
    return {**run, "target": target["case_id"]}


def _published(run: dict, suffix: str = ".zephyr-scale.csv") -> Path:
    [path] = (run["root"] / "published").glob("*" + suffix)
    return path


def _cases(data: bytes) -> list[dict]:
    """The cases of a CSV without the row numbers (they are the place in the file, not the case)."""
    from tools.cases_import import parse_zephyr_csv

    return [{**{key: value for key, value in case.items() if key != "row"}, "steps": [{key: value for key, value in step.items() if key != "row"} for step in case["steps"]]}
            for case in parse_zephyr_csv(data)]


@pytest.mark.parametrize("number", [1, 2])
def test_a_rejected_imported_case_stays_in_the_export_cell_for_cell(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], number: int) -> None:
    run = _rejected(tmp_path, monkeypatch, capsys, number)
    original = _cases(CSV.encode("utf-8"))
    exported = _cases(_published(run).read_bytes())
    if number == 1:  # it has a Key: it lies in Zephyr as it was, and the file holds what is new there
        assert "PC-T1" not in [case["key"] for case in exported] and len(exported) == 2
        return
    assert len(exported) == 2 and exported[-1] == original[1]  # no Key: nowhere but in the file; the accepted case first, the human's last, as it was


def test_a_rejected_new_case_is_not_in_the_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _rejected(tmp_path, monkeypatch, capsys, 3)
    assert [case["title"] for case in _cases(_published(run).read_bytes())] == [_cases(CSV.encode("utf-8"))[1]["title"]]  # PC-T1 is unchanged: it stays in Zephyr


def test_the_accepted_set_and_the_autotests_do_not_see_the_restored_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _rejected(tmp_path, monkeypatch, capsys, 1)
    document = read_effective_canonical(run["root"], run["attempt_id"])["document"]
    assert run["target"] not in [case["case_id"] for case in document["test_cases"]] and len(document["test_cases"]) == 2
    assert json.loads(_published(run, ".json").read_text(encoding="utf-8")) == document
    assert run["target"] not in split_cases(document, {"artifacts": {"implementation_relations": []}})["summary"]  # the split reads this document only


def test_without_a_round_of_rework_the_first_review_publishes_the_same_tail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _rejected(tmp_path, monkeypatch, capsys, 2, rounds=0)
    assert _cases(_published(run).read_bytes())[-1] == _cases(CSV.encode("utf-8"))[1]


def _export(run: dict, capsys: pytest.CaptureFixture[str]) -> tuple[Path, dict]:
    from types import SimpleNamespace

    from tools.run_pipeline import cmd_finish
    from tools.zephyr_template_export import export_import_csv

    assert cmd_finish(SimpleNamespace(project=str(run["project"]), run=run["root"].name)) in (0, 1)  # the scan helper keeps the printing of the commands
    return _published(run), export_import_csv


def test_the_template_export_carries_the_tail_and_does_not_mark_it_automated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _rejected(tmp_path, monkeypatch, capsys, 2, profile="cases-only-v1")
    bundle, export = _export(run, capsys)
    result = export(run["project"], run["root"].name, bundle)
    text = Path(result["output"]).read_text(encoding="utf-8-sig")
    assert result["status"] == "ok" and result["rows"] == 2, text  # the new case and the one with no Key as the person wrote it; PC-T1 stays in Zephyr
    assert "Склейка с пустым значением" in text and "PC-T1" not in text


@pytest.mark.parametrize("spoil", [lambda data: data + "X-1,Допись агента,,,,,,Шаг,—,Результат\r\n", lambda data: data.replace("Склейка двух значений", "Подмена")], ids=["a row added", "the tail changed"])
def test_the_template_export_takes_nothing_of_a_file_that_is_not_the_set_and_its_tail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], spoil) -> None:
    run = _rejected(tmp_path, monkeypatch, capsys, 1, profile="cases-only-v1")
    bundle, export = _export(run, capsys)
    clean = Path(export(run["project"], run["root"].name, bundle)["output"]).read_bytes()
    bundle.write_bytes(spoil(bundle.read_text(encoding="utf-8-sig")).encode("utf-8-sig"))
    result = export(run["project"], run["root"].name, bundle)
    assert Path(result["output"]).read_bytes() == clean and "правки из этого файла в них не попали" in result["human_summary"]


@pytest.mark.parametrize(("number", "row", "name", "title"), [(1, 2, "PC-T1", "Склейка двух значений"), (2, 4, "Key нет", "Склейка с пустым значением")])
def test_the_report_and_the_analyst_name_the_rejected_case_of_the_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                                                      number: int, row: int, name: str, title: str) -> None:
    run = _rejected(tmp_path, monkeypatch, capsys, number)
    write_report(run["project"], run["root"].name)
    report, markdown = (json.loads((run["root"] / "report.json").read_text(encoding="utf-8")), (run["root"] / "report.md").read_text(encoding="utf-8"))
    questions = (run["root"] / "questions-for-analyst.md").read_text(encoding="utf-8")
    kept = {"row": row, "key": "PC-T1" if number == 1 else None, "codes": ["REVIEW_NOTE"]}
    assert report["acceptance"]["restored"] == [kept] and report["import"]["verdicts"]["restored"] == [{"row": row, "key": kept["key"]}]
    assert row not in [item["row"] for item in report["import"]["verdicts"]["unchanged"]]
    assert f"Из CSV отклонено ревью и {'осталось в Zephyr как было, в файле его нет' if number == 1 else 'вошло в выгрузку прежним'}: {name} (строка {row}); коды замечаний: REVIEW_NOTE." in markdown
    assert "(2 кейса; поля — из шаблона zephyr/stubs.csv)" in markdown and "Без изменений — 1, в файл не положены" in markdown and f"отклонены ревью, остаются как в CSV: 1 (строки {row})" in markdown
    assert FINDING not in markdown + json.dumps(report, ensure_ascii=False) and title not in json.dumps(report, ensure_ascii=False)  # the words of the review are the analyst's only, a title is not for a program
    assert f"- строка {row}" + (", Key PC-T1" if number == 1 else "") + f" — отклонён ревью, оставлен прежним (как в CSV): «{title}»" in questions
    assert f"замечание ревьюера: {FINDING}" in questions and (number == 1) == ("Key нет: Zephyr создаст дубль" not in questions)


def test_a_run_without_an_import_has_no_tail_and_its_bytes_are_the_old_ones() -> None:
    document = r1_document()
    effective, partial = _partial(document, _real(document, 1))
    assert "restored" not in partial
    assert build_bundle(effective, PROFILE, partial=partial).csv_bytes == build_bundle(effective, PROFILE).csv_bytes


def test_a_case_that_passed_the_rework_leaves_no_tail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _rejected(tmp_path, monkeypatch, capsys, 1, passes=True)
    assert "PC-T1" not in [case["key"] for case in _cases(_published(run).read_bytes())] and len(_cases(_published(run).read_bytes())) == 2  # accepted as it was: it stays in Zephyr
    assert not list((run["root"] / "published").glob("*REJECTED-CASES*"))


def test_the_tail_carries_the_label_of_an_obsolete_case() -> None:

    links = [{"row": 2, "source_requirement_ids": [], "reason": "требование удалено", "verdict": "obsolete"}, {"row": 4, "source_requirement_ids": [], "reason": "нет"}]
    [row, _other] = imported_value("cases/zephyr.csv", CSV.encode("utf-8"), links=links, requirements=[])["cases"]
    [first, *_steps] = list(csv.reader(io.StringIO(restored_csv([row]).decode("utf-8"), newline="")))
    assert first[_HEADERS.index("Labels")] == "smoke, устарел" and first[_HEADERS.index("Key")] == "PC-T1"


@pytest.mark.parametrize(("said", "kept"), [
    ("Сняты вами: ТК-16 «Вход: 409» (лишний), ТК-54 «Тег «new» статьи» (неверный).", "Сняты вами: ТК-16 (лишний), ТК-54 (неверный)."),
    ("ТК-3 «Очень длинный «заголовок…» → ТК-7", "ТК-3 → ТК-7"), ("ТК-4 (вариант 2) «Город 80»", "ТК-4 (вариант 2)"), ("Скажите «верни все кейсы».", "Скажите «верни все кейсы»."),
], ids=["a-list", "a-cut-title", "a-variant", "words-of-a-person"])
def test_the_report_for_programs_names_a_case_by_its_number(said: str, kept: str) -> None:
    from tools.run_report import without_titles

    assert without_titles({"rows": [said], "titles": {"ТК-16": "Вход: 409"}, "n": 1}) == {"rows": [kept], "n": 1}


@pytest.mark.parametrize(("number", "lost"), [("2", False), ("3", True)], ids=["a case of the CSV that stays in the file", "a case of the package"])
def test_a_case_the_choice_leaves_in_the_file_is_not_counted_as_lost(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], number: str, lost: bool) -> None:
    from tools import run_pipeline, run_report

    run = _rejected(tmp_path, monkeypatch, capsys, 1, profile="cases-only-v1")
    project, run_id = run["project"], run["root"].name
    run_pipeline.main(["finish", "--project", str(project), "--run", run_id])  # a set taken in part: the code is not 0, the run is closed
    capsys.readouterr()
    asked = run_pipeline.select(project, run_id, drop=number)["human_summary"]
    run_pipeline.select(project, run_id, drop=number, yes=True)
    run_report.write_report(project, run_id)
    report = (run["root"] / "report.md").read_text(encoding="utf-8")
    assert ("Без кейсов совсем" in asked) is lost and ("кейсов в файле нет: вы их сняли" in report) is lost, (asked, report[:1500])


def test_the_words_of_a_choice_name_its_cases_by_number_in_the_report_for_programs() -> None:
    from tools.case_selection import choice_key
    from tools.run_report import without_titles

    found = {"dropped": [["ТК-1", "лишний"]], "titles": {"ТК-1": "Вход по паролю"}, "kept": 1, "total": 2, "stayed": 0, "restored": [], "keyed_stay": False, "source": "", "new": None, "new_ids": []}
    key = choice_key(found)
    written = without_titles({"choice": key})["choice"]
    assert "ТК-1 «Вход по паролю» (лишний)" in key["words"] and "Сняты вами: ТК-1 (лишний)." in written["words"] and "Вход по паролю" not in str(written), written


@pytest.mark.parametrize(("reasons", "said"), [(("дубль", "дубль", "дубль"), "3 кейса (дубль)"), (("дубль", "неверный", None), "3 кейса (дубль — 1, неверный — 1, без причины — 1)")], ids=["one", "several"])
def test_under_the_section_the_cases_taken_out_are_counted_by_reason_not_listed(reasons: tuple, said: str) -> None:
    from tools.case_selection import choice_key
    from tools.run_report import _zephyr_lines

    found = {"dropped": [[f"ТК-{n}", why] for n, why in enumerate(reasons, 1)], "titles": {"ТК-1": "Вход по паролю"}, "kept": 1, "total": 4, "stayed": 0, "restored": [], "keyed_stay": False,
             "source": "", "new": None, "new_ids": []}
    report = {"zephyr_file": {"state": "none", "choice": choice_key(found)}, "zephyr_said": {"full": ["## Что делать в Zephyr", "", "совет"], "numbered": False}}
    assert [line for line in _zephyr_lines(report) if "Сняты вами" in line] == [f"- Сняты вами: {said}."]
