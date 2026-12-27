"""c10, step 2: what stops a run late and is seen early is a row of the plan — one test for each: the CSV of the cases the inventory leaves out, an OpenSpec archive without its CSV,
a requirement the code cuts (the same pause as one the model cuts), the JDK of the build against ``JAVA_HOME``, ``-n`` without pytest-xdist, an even split, the one clock.

Each test is red on the tip of the stack and says the behaviour in the words of the person who reads the row."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from tests.helpers_project import ADD, ARCHIVE, BASE, CSV, SPEC, ADDED, NESTED_DOC, csv_project, csv_row, python_project, write, write_source
from tests.test_scan_plan_table import FIXTURE_MULTI, _scan, _stops, agree
from tests.test_unclear_questions import FIRST, _marked_run
from tools import clock, discover_project, fixes, project_inventory, ready, requirements_file, run_scan, scope_pause

CSV_BUILD = "build/cases.csv"
CAUSE = "исключён правилом"


# ---- 1. the CSV of --cases the inventory leaves out ------------------------------------------------------------------------------------------

def _csv_in(project: Path, where: str) -> None:
    write(project, where, CSV)


def test_a_csv_in_an_excluded_folder_of_the_module_is_a_stop_of_the_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = csv_project(tmp_path)
    _csv_in(project, CSV_BUILD)
    agree(project, monkeypatch, "CASES_CSV_NOT_IN_INVENTORY", docs=[], cases=CSV_BUILD)


def test_a_csv_in_an_excluded_folder_outside_the_module_is_a_stop_of_the_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = python_project(tmp_path, runtime=False)
    _csv_in(project, CSV_BUILD)
    agree(project, monkeypatch, "CASES_CSV_NOT_IN_INVENTORY", docs=[NESTED_DOC], cases=CSV_BUILD, module="nested")


def test_a_csv_in_an_excluded_folder_of_a_module_below_the_root_is_a_stop_of_the_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = python_project(tmp_path, runtime=False)
    _csv_in(project, "services/api/build/cases.csv")
    agree(project, monkeypatch, "CASES_CSV_NOT_IN_INVENTORY", docs=[NESTED_DOC], cases="services/api/build/cases.csv", module="nested")


def test_a_csv_in_a_folder_the_inventory_holds_is_no_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = csv_project(tmp_path)
    exit_code, answer = _scan(project, monkeypatch, docs=[], cases="cases/zephyr.csv")
    assert exit_code == 0 and answer["status"] == "ok", answer


def test_a_csv_with_a_cell_like_a_password_is_taken_as_it_always_was(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pinned (green on the tip): the inventory leaves such a CSV out by what it holds, and ``scan`` hides the value and takes the file — no stop of the CSV."""
    project = csv_project(tmp_path, CSV.replace('right = ""b""', "password=Qwerty123", 1))
    exit_code, answer = _scan(project, monkeypatch, docs=[], cases="cases/zephyr.csv")
    assert exit_code == 0 and answer["status"] == "ok", answer


def test_a_csv_in_a_folder_the_rules_leave_out_is_said_before_the_module_is_chosen(tmp_path: Path) -> None:
    project = tmp_path / "multi"
    shutil.copytree(FIXTURE_MULTI, project)
    _csv_in(project, ".idea/cases.csv")
    messages = " | ".join(row["message"] for row in _stops(ready.check(project, [], "cases-only-v1", None, None, ".idea/cases.csv", None)))
    assert "MODULE_REQUIRED" in messages and "CSV кейсов .idea/cases.csv не войдёт в опись прогона" in messages, messages


def test_the_stop_of_the_csv_says_the_reason_the_document_stop_says_and_what_to_do(tmp_path: Path) -> None:
    project = csv_project(tmp_path)
    _csv_in(project, CSV_BUILD)
    row = _stops(ready.check(project, [], "cases-only-v1", None, None, CSV_BUILD, None))[0]
    reason = project_inventory.task_document_problem(project, CSV_BUILD)
    assert reason and CAUSE in reason
    assert f"CSV кейсов {CSV_BUILD} не войдёт в опись прогона: {reason}; такой прогон не сможет проверить, что CSV не менялся после scan" in row["message"], row["message"]
    assert row["fix"] == ("положите CSV в папку проекта, которую пакет не исключает (не .git, build, node_modules и т. п.), "
                          "или уберите названную причину и повторите команду")
    assert "Файл с кейсами лежит там, куда пакет не заглядывает" in row["message"] and "Переложите его в другую папку проекта и скажите агенту новый путь." in row["message"]
    assert fixes.FAMILY["CASES_CSV_NOT_IN_INVENTORY"] == "ASK_HUMAN"


CSV_OF_A_RUN = ".pilot-runs/0f1e2d3c/published/TCDOC-req.zephyr-scale.csv"


def _csv_rows(report: dict) -> list[tuple[str, str]]:
    return [(row["id"], row["level"]) for row in report["checks"] if row["id"] in ("cases", "cases:inventory")]


@pytest.mark.parametrize("where", [CSV_OF_A_RUN, CSV_BUILD])
def test_ready_says_one_thing_of_a_csv_the_inventory_leaves_out(tmp_path: Path, where: str) -> None:
    project = csv_project(tmp_path)
    _csv_in(project, where)
    assert _csv_rows(ready.check(project, [], "cases-only-v1", None, None, where, None)) == [("cases:inventory", "STOP")]


def test_ready_promises_nothing_of_such_a_csv_before_the_module_is_chosen(tmp_path: Path) -> None:
    project = tmp_path / "multi"
    shutil.copytree(FIXTURE_MULTI, project)
    _csv_in(project, CSV_BUILD)
    assert ("cases", "OK") not in _csv_rows(ready.check(project, [], "cases-only-v1", None, None, CSV_BUILD, None))


def test_a_csv_beside_the_document_is_promised_to_scan(tmp_path: Path) -> None:
    project = csv_project(tmp_path)
    _csv_in(project, "docs/cases.csv")
    report = ready.check(project, ["docs/req.md"], "cases-only-v1", None, None, "docs/cases.csv", None)
    [row] = [row for row in report["checks"] if row["id"] in ("cases", "cases:inventory")]
    assert row["level"] == "OK" and "scan --cases возьмёт их" in row["message"], row


@pytest.mark.parametrize("keyed", [False, True])
def test_a_csv_without_one_key_is_said_to_be_no_export_before_the_run(tmp_path: Path, keyed: bool) -> None:
    project = csv_project(tmp_path)
    head, row = csv_row().split("\r\n", 1)
    (project / "docs" / "cases.csv").write_text(f"Key,{head}\r\n{'T-1' if keyed else ''},{row}", encoding="utf-8")
    _rel, count, said, _pinned = run_scan.check_cases(project, "docs/cases.csv")
    assert count == 1 and ("это не выгрузка из Zephyr" in said) is not keyed, said


def test_a_csv_of_the_runs_folder_is_told_to_be_copied(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = csv_project(tmp_path)
    _csv_in(project, CSV_OF_A_RUN)
    agree(project, monkeypatch, "CASES_CSV_NOT_IN_INVENTORY", docs=["docs/req.md"], cases=CSV_OF_A_RUN, runs_left=True)
    row = _stops(ready.check(project, ["docs/req.md"], "cases-only-v1", None, None, CSV_OF_A_RUN, None))[0]
    assert "лежит в служебной папке прогонов .pilot-runs" in row["message"] and "Скопируйте его, например рядом с документом" in row["message"], row["message"]
    assert row["fix"].startswith("скопируйте этот CSV из .pilot-runs") and "новым путём в --cases" in row["fix"], row["fix"]


# ---- 2. an OpenSpec archive without the CSV of its cases -------------------------------------------------------------------------------------

def _openspec_in(project: Path) -> None:
    for path, text in ((BASE, SPEC), (ADD, ADDED), (ARCHIVE, ADDED)):
        write_source(project, path, text)


def test_an_archive_named_without_cases_is_a_stop_of_the_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = csv_project(tmp_path)
    _openspec_in(project)
    agree(project, monkeypatch, "OPENSPEC_SOURCE_CONFLICT", docs=[BASE, ARCHIVE])


def test_a_live_change_and_an_archive_named_without_cases_are_the_same_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = csv_project(tmp_path)
    _openspec_in(project)
    agree(project, monkeypatch, "OPENSPEC_SOURCE_CONFLICT", docs=[BASE, ADD, ARCHIVE])


def test_the_stop_of_the_archive_says_the_archive_and_asks_for_the_csv(tmp_path: Path) -> None:
    project = csv_project(tmp_path)
    _openspec_in(project)
    row = _stops(ready.check(project, [BASE, ARCHIVE], "cases-only-v1"))[0]
    assert f"в --docs назван архив OpenSpec ({ARCHIVE}), а CSV кейсов не указан: архив идёт только вместе с CSV" in row["message"], row["message"]
    assert row["fix"] == "добавьте --cases <CSV кейсов этого изменения>, остальные --docs оставьте, или уберите архив из --docs"
    assert "по архиву пакет обновляет готовые кейсы. Дайте файл с кейсами (CSV) и повторите." in row["message"]


def test_an_archive_named_without_cases_is_said_before_the_module_is_chosen(tmp_path: Path) -> None:
    project = tmp_path / "multi"
    shutil.copytree(FIXTURE_MULTI, project)
    _openspec_in(project)
    messages = " | ".join(row["message"] for row in _stops(ready.check(project, [BASE, ARCHIVE], "cases-only-v1")))
    assert "MODULE_REQUIRED" in messages and "архив идёт только вместе с CSV" in messages, messages


def test_an_archive_named_with_its_cases_is_no_stop_of_the_archive_rule(tmp_path: Path) -> None:
    project = csv_project(tmp_path)
    _openspec_in(project)
    report = ready.check(project, [BASE, ARCHIVE], "cases-only-v1", None, None, "cases/zephyr.csv", None)
    assert "архив идёт только вместе с CSV" not in " | ".join(row["message"] for row in report["checks"]), report["checks"]


# ---- 3. a requirement the code cuts takes the pause of one the model cuts ----------------------------------------------------------------------

TBD = "REQ-1 Размер страницы — TBD."
ASKED = (f"{FIRST}: в записи разметки «TBD» (строка документа не прочитана) — похоже, результат не задан, кейса не будет. "
         "Так и оставить, уточнить в документе или это слово продукта и кейс нужен?")


def test_a_requirement_the_code_cuts_for_its_tbd_holds_the_run_at_the_pause(tmp_path: Path) -> None:
    root, attempt_id = _marked_run(tmp_path, TBD)
    state = scope_pause.scope_state(root, attempt_id)
    assert state["pending"] is True and [row["warning"] for row in state["gaps"]] == [ASKED], state


@pytest.mark.parametrize("mark", ["требует уточнения", "открытый вопрос"])
def test_the_question_names_the_mark_the_code_cut_by(tmp_path: Path, mark: str) -> None:
    root, attempt_id = _marked_run(tmp_path, f"REQ-1 Размер страницы — {mark}.")
    state = scope_pause.scope_state(root, attempt_id)
    assert [row["missing"] for row in state["gaps"]] == [f"в записи разметки «{mark}» (строка документа не прочитана) — похоже, результат не задан"], state


def test_the_pause_of_a_cut_requirement_is_lifted_by_the_flag_as_any_other(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, attempt_id = _marked_run(tmp_path, TBD)
    monkeypatch.setattr(scope_pause, "_request", lambda _root: {"no_pause": True})
    state = scope_pause.scope_state(root, attempt_id)
    assert state["pending"] is False and len(state["gaps"]) == 1, state


def test_a_requirement_with_a_mark_of_a_detail_does_not_hold_the_run(tmp_path: Path) -> None:
    root, attempt_id = _marked_run(tmp_path, "REQ-1 Отказ даёт 400. Неподтверждённое условие: код отказа не описан.")
    assert scope_pause.scope_state(root, attempt_id)["pending"] is False


def test_the_pause_names_the_cut_requirement_and_the_human_answer_keeps_it_cut(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.helpers_run import published_plan_of, record_scope, submit_plan

    root, attempt_id = _marked_run(tmp_path, TBD)
    code, refusal = submit_plan(capsys, root)
    assert code != 0 and refusal["code"] == "SCOPE_PENDING" and FIRST in refusal["message"], refusal
    record_scope(root, attempt_id, excluded=[], reason=None, proceed=True)
    assert submit_plan(capsys, root)[0] == 0
    assert [row["source_requirement_id"] for row in published_plan_of(root, attempt_id)["out_of_scope"]] == [FIRST]


def test_the_draft_of_the_questions_is_written_for_a_pause_a_cut_requirement_holds(tmp_path: Path) -> None:
    root, attempt_id = _marked_run(tmp_path, TBD)
    draft = requirements_file.write_draft(root, attempt_id)
    assert draft is not None and "TBD" in draft.read_text(encoding="utf-8")


def test_the_first_line_of_the_report_says_which_requirements_the_code_left_out_and_why(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.helpers_run import record_scope, submit_plan
    from tools.run_report import write_report

    root, attempt_id = _marked_run(tmp_path, TBD)
    record_scope(root, attempt_id, excluded=[], reason=None, proceed=True)
    assert submit_plan(capsys, root)[0] == 0
    write_report(root.parent.parent, root.name)
    report = (root / "report.md").read_text(encoding="utf-8").splitlines()
    assert f"Охват 1 из 2 записей разметки: {FIRST} вынесено — в записи разметки «TBD» (строки документа не прочитаны)." in report[:6], report[:12]  # before «Гарантия», with or without the block of the review


# ---- 9. one clock -----------------------------------------------------------------------------------------------------------------------------

def test_the_discovery_stamps_its_report_in_the_one_form_of_a_moment_of_the_pack() -> None:
    report = discover_project.build_report("ok", "p", [], [], [], [])
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z", report["scanned_at"]), report["scanned_at"]
    assert clock.parse_z(report["scanned_at"]).utcoffset().total_seconds() == 0
