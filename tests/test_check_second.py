"""v0.11 В5, step 3: the page of the model sorted by the code, the second look of a fresh subagent and what the person reads of both."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_check_page import _data
from tests.test_check_run import CASES, _command, _project, _scan
from tests.helpers_run import stage_call, write_slot

HEADER = "Key,Name,Objective,Precondition,Priority,Test Script (Step-by-Step) - Step,Test Script (Step-by-Step) - Test Data,Test Script (Step-by-Step) - Expected Result"
CSV = (HEADER + "\r\nKEY-T1,Склейка двух значений,Проверить склейку,,High,Вызвать combine с двумя значениями,—,Возвращена строка через двоеточие\r\n"
       "KEY-T2,Склейка с пустой правой частью,Проверить пустую часть,,Normal,Вызвать combine с пустой правой частью,—,Возвращена строка с двоеточием на конце\r\n")
NAMES = ("Требования без кейсов", "Ветки внутри требований без кейса", "Повторы", "Кейсы, которые не следуют из требований", "Кейсы, которые противоречат требованиям",
         "Слабые проверки", "Главные вопросы аналитику")
FINDINGS = {1: ["«combine соединяет значения» — кейса на перенос строки нет"], 3: ["KEY-T1 и KEY-T2 проверяют одно и то же"], 4: ["KEY-T9 выдуман"],
            6: ["KEY-T2 не проверяет двоеточие"], 7: ["Что при пустой левой части?"]}
FIRST, SECOND, THIRD = FINDINGS[1][0], FINDINGS[3][0], FINDINGS[6][0]
VERDICTS = {"P001": {"v": "снять", "why": "такой кейс есть"}, "P002": {"v": "не уверен", "why": "пароль: Qwerty123"}, "P003": {"v": "подтверждаю"}}


def _page(findings: dict[int, list[str]], *, without: tuple[int, ...] = ()) -> str:
    out = []
    for number, name in enumerate(NAMES, 1):
        if number not in without:
            out += [f"## {number}. {name}", *([f"- {line}" for line in findings.get(number, [])] or ["- нет"])]
    return "\n".join(out)


def _checked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], page: str) -> Path:
    root = _scan(_project(tmp_path, csv_text=CSV), monkeypatch, *CASES)
    assert stage_call(capsys, "prepare", root, "check:cases")[0] == 0
    write_slot(root, "check:cases", {"page": page})
    code, told = stage_call(capsys, "submit", root, "check:cases")
    assert code == 0, told
    return root


def _second(root: Path, capsys: pytest.CaptureFixture[str], verdicts: dict) -> None:
    assert stage_call(capsys, "prepare", root, "check:second", "--fresh-context", "yes")[0] == 0
    write_slot(root, "check:second", verdicts)
    code, told = stage_call(capsys, "submit", root, "check:second")
    assert code == 0, told


def _reported(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[dict, str]:
    code, told = _command(capsys, "report", root)
    assert code == 0, told
    return _data((root / "check.html").read_bytes()), Path(told["report_md"]).read_text(encoding="utf-8")


def _next(root: Path, capsys: pytest.CaptureFixture[str]) -> str:
    code, told = _command(capsys, "status", root)
    assert code == 0, told
    return told["next_command"]


def test_the_next_step_after_the_page_is_the_second_look(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch, capsys, _page(FINDINGS))
    assert "check:second" in _next(root, capsys)
    _second(root, capsys, VERDICTS)
    assert " finish " in _next(root, capsys)


def test_a_page_with_no_remark_needs_no_second_look(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch, capsys, _page({7: FINDINGS[7]}))
    assert " finish " in _next(root, capsys)
    code, done = _command(capsys, "finish", root)
    assert code == 0 and "Замечаний не нашлось" in done["human_summary"] and "перепроверены" not in done["human_summary"], done


def test_the_second_look_is_asked_of_a_fresh_subagent_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch, capsys, _page(FINDINGS))
    for flags in ((), ("--fresh-context", "no")):
        code, told = stage_call(capsys, "prepare", root, "check:second", *flags)
        assert (code, told["code"]) == (2, "CHECK_SECOND_NOT_FRESH") and "finish" in told["fix"], told
    code, told = stage_call(capsys, "prepare", root, "check:second", "--fresh-context", "yes")
    assert code == 0 and Path(told["result"]["read"]["role_files"][0]).name == "second.md", told
    pack = json.loads(Path(told["result"]["read"]["pack"]).read_text(encoding="utf-8"))
    assert [(row["id"], sorted(row["cases"])) for row in pack["items"]] == [("P001", []), ("P002", ["KEY-T1", "KEY-T2"]), ("P003", ["KEY-T2"])]
    assert "combine соединяет значения" in pack["requirements"] and len(pack["all_case_names"]) == 2


def test_the_verdicts_reach_the_words_the_report_and_the_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch, capsys, _page(FINDINGS))
    _second(root, capsys, VERDICTS)
    code, done = _command(capsys, "finish", root)
    said = "Замечаний: 2, вопросов аналитику: 1; ещё 1 замечаний снял второй взгляд."
    assert code == 0 and said in done["human_summary"] and "перепроверены" not in done["human_summary"], done
    page, report = _reported(root, capsys)
    assert page["summary"] == said and said in report
    assert [row["text"] for row in page["main"]] == [THIRD] and [(row["text"], row["label"]) for row in page["fold"]] == [(SECOND, "повтор")]
    assert "второй взгляд не уверен" in page["fold"][0]["doubt"] and "Qwerty123" not in str(page) and FIRST not in str(page)
    assert page["questions"] == FINDINGS[7] and "Кодом выброшено замечаний с несуществующим кейсом: 1." in page["notes"]


def test_without_the_second_look_the_remarks_are_not_rechecked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch, capsys, _page(FINDINGS))
    code, done = _command(capsys, "finish", root)
    said = "Замечания не перепроверены: свежего взгляда не было — отнеситесь к ним строже."
    assert code == 0 and said in done["human_summary"], done
    page, report = _reported(root, capsys)
    assert said in page["notes"] and said in report and [row["text"] for row in page["main"]] == [THIRD, SECOND, FIRST]


def test_a_section_the_model_did_not_write_is_said_and_not_no_remarks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch, capsys, _page({}, without=(3, 6)))
    code, done = _command(capsys, "finish", root)
    assert code == 0 and "Модель не написала разделы: «Повторы», «Слабые проверки»" in done["human_summary"] and "не нашлось" not in done["human_summary"], done
    page, _report = _reported(root, capsys)
    assert any("«Повторы»" in note for note in page["notes"]) and "не нашлось" not in page["summary"]


def test_a_second_look_after_the_close_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch, capsys, _page(FINDINGS))
    assert _command(capsys, "finish", root)[0] == 0
    code, told = stage_call(capsys, "prepare", root, "check:second", "--fresh-context", "yes")
    assert (code, told["code"]) == (2, "RUN_CHECKED"), told


def test_a_changed_answer_of_the_second_look_is_no_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch, capsys, _page(FINDINGS))
    _second(root, capsys, VERDICTS)
    (root / "check-second.json").write_text('{"verdicts": {}}', encoding="utf-8")
    for command in ("finish", "report"):
        code, told = _command(capsys, command, root)
        assert (code, told["code"]) == (2, "CHECK_ANSWER_UNBOUND"), told
