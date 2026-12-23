"""C12 round 5, item 1: what the human named in ``--docs`` and the marking took nothing from — a section or a file with no requirement in its lines — is said by the code: in
``requirements.md``, in the first lines of the report, and (a section only) as a reason of the pause.  OpenSpec files are no such case: their requirements stand in ``openspec/specs``."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.helpers_run import api_with_capsys, submit_plan
from tools import requirements_file, run_pipeline, run_report, scope_pause
from tools.doc_sections import view_name
from tools.requirements_file import FILE_NAME
from tools.run_journal import derive_state

DOC = "docs/requirements.md"
TEXT = """# Требования

## Первый
FR-01. Телефон владельца — 10 цифр.
FR-02. Поиск по фамилии.

## Пустой
<div class="page">Только разметка</div>

## Третий
FR-03. Список визитов — по 5 на странице.

### Вложенный
FR-04. Заметка визита — до 255 символов.
"""
LINES = (4, 5, 11, 14)  # where the four requirements of the marking stand
EMPTY_LINE = "Из раздела «Пустой» файла docs/requirements.md не взято ни одного требования."
DO = "Добавьте требования в раздел или скажите «продолжай»."


def _rows(text: str, lines: tuple[int, ...]) -> list[dict]:
    digest = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
    rows = text.splitlines()
    return [{"source_requirement_id": f"SREQ-{n:04d}", "display_order": n, "text": rows[at - 1], "provenance": [f"{DOC}:{at}"], "digest": digest} for n, at in enumerate(lines, start=1)]


def _run(project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], docs: list[str], text: str = TEXT, lines: tuple[int, ...] = LINES, *, pause: bool = False,
         no_pause: bool = False, second: str | None = None, warnings: tuple[str, ...] = ()) -> Path:
    (project / "docs").mkdir(parents=True, exist_ok=True)
    (project / DOC).write_bytes(text.encode("utf-8"))
    if second is not None:
        (project / "docs" / "other.md").write_bytes(second.encode("utf-8"))
    payloads: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", payloads.append)
    args = SimpleNamespace(project=str(project), module=None, target=None, docs=docs, profile="cases-only-v1", new_run=True, cases=None, pause=pause, no_pause=no_pause)
    assert run_pipeline.cmd_scan(args) == 0, payloads[-1]
    monkeypatch.undo()
    capsys.readouterr()
    root = Path(payloads[-1]["run_root"])
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 0, out
    Path(out["result"]["answer_slot"]).write_text(json.dumps({"schema_version": "5.0.0", "stage": "context-marker", "warnings": list(warnings), "artifacts": {
        "analytics_documentation": {"requirements": _rows(text, lines)}, "source_code_and_diff": {"sources": ["(none) — no authorized source files"]}}}, ensure_ascii=False), encoding="utf-8")
    code, out = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 0, out
    return root


def _scope(root: Path) -> dict:
    return scope_pause.scope_state(root, str(derive_state(root)["attempts"][-1]["attempt_id"]))


def _named(scope: dict) -> list[tuple[str | None, bool]]:
    return [(row["heading"], row["section"]) for row in scope["named"]]


def _prepare(capsys: pytest.CaptureFixture[str], root: Path) -> dict:
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "scope"])
    assert code == 0, out
    return out["result"]


SECTIONS = [f"{DOC}#Первый", f"{DOC}#Пустой", f"{DOC}#Третий"]
ANSWERED = TEXT.replace("FR-03. Список визитов — по 5 на странице.", "FR-03. Список визитов — по 5 на странице. Ответ — 200.")  # an answer goes to the end of a line: the start of the line stays


# ---- the fact ---------------------------------------------------------------------------------------------------------------------------------------

def test_a_named_section_with_no_requirement_is_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    assert _named(_scope(_run(tmp_path, monkeypatch, capsys, SECTIONS))) == [("Пустой", True)]


def test_sections_that_all_gave_a_requirement_are_no_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [SECTIONS[0], SECTIONS[2]]))
    assert scope["named"] == [] and scope["pending"] is False and scope["reasons"] == []


def test_a_requirement_of_a_nested_section_counts_for_the_one_around_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    assert _scope(_run(tmp_path, monkeypatch, capsys, [f"{DOC}#Третий", f"{DOC}#Вложенный"], lines=(14,)))["named"] == []  # the one requirement stands in both


def test_a_requirement_on_the_heading_of_the_next_section_counts_for_both_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    assert _scope(_run(tmp_path, monkeypatch, capsys, [f"{DOC}#Третий", f"{DOC}#Вложенный"], lines=(13,)))["named"] == []  # its mark is the heading line of the inner one, inside the outer


def test_a_whole_file_with_no_requirement_is_a_case_that_does_not_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [DOC, "docs/other.md"], second="Это заготовка: требований здесь нет.\n"))
    assert _named(scope) == [(None, False)] and scope["named"][0]["path"] == "docs/other.md" and scope["pending"] is False and scope["reasons"] == []


def test_an_openspec_file_is_no_case() -> None:
    marker = {"artifacts": {"analytics_documentation": {"requirements": _rows(TEXT, LINES)}}}
    texts = {DOC: TEXT, "openspec/changes/x/proposal.md": "Зачем.\n"}
    assert scope_pause.named_empty(marker, texts, [DOC, "openspec/changes/x/proposal.md"], Path(".")) == []


def _marker(provenance: list[str]) -> dict:
    return {"artifacts": {"analytics_documentation": {"requirements": [{"source_requirement_id": "SREQ-0001", "display_order": 1, "text": "x", "provenance": provenance}]}}}


def test_a_mark_of_the_view_of_a_section_counts_for_its_file() -> None:
    view = view_name(DOC, ["Первый", "Пустой", "Третий"])  # one view of the file for all the sections named of it
    docs = [f"{DOC}#Первый", f"{DOC}#Пустой", f"{DOC}#Третий"]
    marker = _marker([f".pilot-runs/r/doc-sections/{view}:4", f".pilot-runs/r/doc-sections/{view}:11"])  # the lines are the source's: the view keeps them
    assert [row["heading"] for row in scope_pause.named_empty(marker, {DOC: TEXT}, docs, Path("."))] == ["Пустой"]


def test_a_mark_of_a_view_no_named_section_explains_says_nothing() -> None:
    marker = _marker([".pilot-runs/r/doc-sections/0123456789abcdef.md:4"])
    assert scope_pause.named_empty(marker, {DOC: TEXT}, [f"{DOC}#Пустой"], Path(".")) == []  # what it is taken from is not known: no word about the sections


def test_requirements_the_human_left_out_do_not_empty_the_section(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, [SECTIONS[0], SECTIONS[2]])
    slot = root / "incoming" / "scope.json"
    slot.parent.mkdir(exist_ok=True)
    slot.write_text(json.dumps({"decision": "exclude", "excluded": ["SREQ-0001", "SREQ-0002"], "reason": "не нужно"}, ensure_ascii=False), encoding="utf-8")
    code, out = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "scope"])
    assert code == 0, out
    assert "не взято" not in (root / FILE_NAME).read_text(encoding="utf-8") and _scope(root)["named"] == []  # the section «Первый» was taken from, the decision is the human's


# ---- what the human is told ---------------------------------------------------------------------------------------------------------------------------

def test_a_named_section_with_nothing_stops_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    scope = _scope(_run(tmp_path, monkeypatch, capsys, SECTIONS))
    assert scope["pending"] is True and [row["code"] for row in scope["reasons"]] == ["named"] and scope["reasons"][0]["text"] == "из названного раздела не взято ни одного требования"


def test_the_pause_says_what_to_do_in_a_line_not_in_questions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    result = _prepare(capsys, _run(tmp_path, monkeypatch, capsys, SECTIONS))
    lines = result["pause_text"].splitlines()
    assert lines[0] == "Разметка готова: посмотрите, что взято в требования." and "Остановка: из названного раздела не взято ни одного требования." in lines
    assert EMPTY_LINE in lines and DO in lines and result["pause_items"] == [] and "Вопросов к документу нет" not in result["pause_text"]


def test_requirements_md_names_a_section_and_a_file_with_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, [*SECTIONS, "docs/other.md"], second="Это заготовка.\n")
    text = (root / FILE_NAME).read_text(encoding="utf-8")
    assert EMPTY_LINE in text.splitlines() and "Из файла docs/other.md не взято ни одного требования." in text.splitlines()
    assert text.index(EMPTY_LINE) < text.index("| Код |")  # before the table, which may be long


def test_the_report_says_it_in_its_first_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, SECTIONS)
    run_report._write_report(tmp_path, root.name)
    head = (root / "report.md").read_text(encoding="utf-8").splitlines()[:14]
    assert EMPTY_LINE in head  # under «Итог» (C22 step 3), no longer a bullet of «О прогоне»


def test_the_name_of_a_section_that_looks_like_a_secret_is_not_shown() -> None:
    row = {"path": DOC, "heading": "password: Sup3rS3cretValue9", "section": True}
    assert requirements_file.named_line(row) == "Из названного раздела файла docs/requirements.md не взято ни одного требования."
    assert requirements_file.named_line({**row, "heading": "Пустой"}) == EMPTY_LINE
    assert requirements_file.named_line({"path": "docs/other.md", "heading": None, "section": False}) == "Из файла docs/other.md не взято ни одного требования."


# ---- the round and the answer -------------------------------------------------------------------------------------------------------------------------

def test_the_answer_continue_lets_the_run_go_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, SECTIONS)
    slot = root / "incoming" / "scope.json"
    slot.parent.mkdir(exist_ok=True)
    slot.write_text(json.dumps({"decision": "continue"}), encoding="utf-8")
    code, out = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "scope"])
    assert code == 0, out
    assert _scope(root)["pending"] is False


def test_a_run_after_an_edit_that_left_the_section_empty_does_not_stop_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _run(tmp_path, monkeypatch, capsys, SECTIONS)
    assert _scope(first)["pending"] is True
    again = _scope(_run(tmp_path, monkeypatch, capsys, SECTIONS, ANSWERED))
    assert again["pending"] is False and again["round"] == first.name and _named(again) == [("Пустой", True)]  # the human was shown this section empty: the line stays for the file and the report, the stop does not


def test_a_round_that_lifted_the_gap_and_the_empty_section_the_human_saw_says_so_and_names_the_section_still(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    gap = f"SREQ-0003 сценарий ({DOC}:11) — нет наблюдаемого канала — блокирует проверку — как проверить?"
    first = _run(tmp_path, monkeypatch, capsys, SECTIONS, warnings=(gap,))
    assert [row["code"] for row in _scope(first)["reasons"]] == ["gap", "named"]  # the human was shown the gap and the empty section
    root = _run(tmp_path, monkeypatch, capsys, SECTIONS, ANSWERED, warnings=(gap,))
    again = _scope(root)
    assert again["pending"] is False and again["round"] == first.name and _named(again) == [("Пустой", True)]  # nothing he did not see: the round lifted the stop, and says so
    code, out = submit_plan(capsys, root)
    assert code == 0, out
    run_report._write_report(tmp_path, root.name)
    report = (root / "report.md").read_text(encoding="utf-8")
    assert f"без остановки: круг вопросов уже был в прогоне {first.name[:8]}, с тех пор правили документ или добавили файл ответов" in report
    assert EMPTY_LINE in report.splitlines()[:6]  # the section is empty still: the report says it
    assert EMPTY_LINE in (root / FILE_NAME).read_text(encoding="utf-8").splitlines()  # and so does the file of the requirements


def test_a_round_that_lifts_a_gap_does_not_say_it_lifted_the_stop_a_named_section_keeps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    filled = TEXT.replace('<div class="page">Только разметка</div>', "FR-05. Служебное требование.")  # the section was not empty in the first run
    first = _run(tmp_path, monkeypatch, capsys, SECTIONS, filled, (4, 5, 8, 11, 14), warnings=(f"SREQ-0004 сценарий ({DOC}:11) — нет наблюдаемого канала — блокирует проверку — как проверить?",))
    assert [row["code"] for row in _scope(first)["reasons"]] == ["gap"]
    gap = f"SREQ-0003 сценарий ({DOC}:11) — нет наблюдаемого канала — блокирует проверку — как проверить?"
    again = _scope(_run(tmp_path, monkeypatch, capsys, SECTIONS, ANSWERED, warnings=(gap,)))  # the requirement left the section: the gap was seen, the empty section was not
    assert again["pending"] is True and again["round"] is None and [row["code"] for row in again["reasons"]] == ["named"]  # the report says «круг снял остановку» of a run whose round is set: here the stop stands on the section


def test_a_run_after_an_edit_that_filled_the_section_does_not_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, SECTIONS)
    filled = TEXT.replace("<div class=\"page\">Только разметка</div>", "FR-05. Страница входа показывает форму.")
    scope = _scope(_run(tmp_path, monkeypatch, capsys, SECTIONS, filled, (4, 5, 8, 11, 14)))
    assert scope["named"] == [] and scope["pending"] is False
