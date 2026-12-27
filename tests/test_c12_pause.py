"""C12 step 2: when the run stops after the marking, and why.  Four reasons, each named: a gap, a mark of «unset» (TBD), the document does not say by which status or text
to answer (the questions of the marker), and the human's own request (``scan --pause``).  One stop a run, and not twice in a row: the nearest earlier run of the project
with other bytes of the document decides — it stopped, so this one goes on (the questions go to the file); it did not, so this one stops as usual.  A run that went on to its plan on a round and with no answer is a link of the chain: the human went on past the same questions.
The runs here go by the public commands."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.helpers_run import api_with_capsys, submit_plan, submit_scope
from tools import marker_notes, requirement_lines, requirements_file, run_pipeline, scope_pause
from tools.model_records import as_recorded
from tools.run_journal import derive_state
from tools.run_report import write_report

DOC = "docs/requirements.md"
DOC2 = "docs/second.md"
TEXT = ("# Требования\n\nFR-01. Телефон владельца — 10 цифр.\nFR-02. Поиск по фамилии.\nFR-03. Список визитов — по 5 на странице.\nFR-04. Вход по паролю.\n")
EDITED = TEXT.replace("FR-02. Поиск по фамилии.", "FR-02. Поиск по фамилии. Отказ — статус 400.")
EDITED_AGAIN = EDITED.replace("FR-04. Вход по паролю.", "FR-04. Вход по паролю, три попытки.")
TBD = TEXT.replace("FR-02. Поиск по фамилии.", "FR-02. Поиск по фамилии, TBD.")
GAP = "SREQ-0003 сценарий (docs/requirements.md:5) — нет наблюдаемого канала — блокирует проверку — как проверить?"
ASK = "SREQ-0001 вопрос (docs/requirements.md:3) — не сказано, сколько цифр в хвосте — сколько цифр нужно?"
THEME_TEXTS = {"theme": "документ не говорит, каким статусом или текстом отвечать", "request": "вы попросили сначала показать разметку"}
THEME_WORDS = {"gap": "в требованиях есть пробел", "tbd": "помечена как неясные", "theme": "документ не говорит, каким статусом или текстом отвечать",
               "request": "вы попросили сначала показать разметку"}


def _ask(n: int, said: str, ask: str, word: str = "") -> str:
    return f"SREQ-{n:04d} вопрос{' ' + word if word else ''} ({DOC}:{n + 2}) — {said} — {ask}"


STATUS_1 = _ask(1, "документ не называет статус отказа", "какой статус вернуть при отказе?")
TEXT_3 = _ask(3, "не назван текст ответа при отказе", "какой текст сообщения вернуть?")


def _rows(text: str) -> list[dict]:
    digest = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
    lines = text.splitlines()
    return [{"source_requirement_id": f"SREQ-{n:04d}", "display_order": n, "text": lines[n + 1], "provenance": [f"{DOC}:{n + 2}"], "digest": digest} for n in range(1, 5)]


def _scan(project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], text: str, *, pause: bool = False, no_pause: bool = False,
          second: str | None = None) -> Path:
    (project / "docs").mkdir(parents=True, exist_ok=True)
    (project / DOC).write_bytes(text.encode("utf-8"))
    if second is not None:
        (project / DOC2).write_bytes(second.encode("utf-8"))
    payloads: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", payloads.append)
    args = SimpleNamespace(project=str(project), module=None, target=None, docs=[DOC] if second is None else [DOC, DOC2], profile="cases-only-v1", new_run=True, cases=None,
                           pause=pause, no_pause=no_pause)
    assert run_pipeline.cmd_scan(args) == 0, payloads[-1]
    monkeypatch.undo()
    capsys.readouterr()
    return Path(payloads[-1]["run_root"])


def _mark(capsys: pytest.CaptureFixture[str], root: Path, text: str, warnings: list[str]) -> None:
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 0, out
    Path(out["result"]["answer_slot"]).write_text(json.dumps({"schema_version": "5.0.0", "stage": "context-marker", "warnings": warnings, "artifacts": {
        "analytics_documentation": {"requirements": _rows(text)}, "source_code_and_diff": {"sources": ["(none) — no authorized source files"]}}}, ensure_ascii=False), encoding="utf-8")
    code, out = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 0, out


def _run(project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], warnings: list[str], text: str = TEXT, *, pause: bool = False,
         no_pause: bool = False, second: str | None = None) -> Path:
    root = _scan(project, monkeypatch, capsys, text, pause=pause, no_pause=no_pause, second=second)
    _mark(capsys, root, text, warnings)
    return root


def _scope(root: Path) -> dict:
    return scope_pause.scope_state(root, str(derive_state(root)["attempts"][-1]["attempt_id"]))


def _codes(scope: dict) -> list[str]:
    return [row["code"] for row in scope["reasons"]]


# ---- the theme: the document does not say the status or the text of an answer -------------------------------------------------------------------

def test_questions_about_the_status_and_the_text_of_two_requirements_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3]))
    assert scope["pending"] is True and _codes(scope) == ["theme"]


def test_one_such_question_does_not_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [STATUS_1]))
    assert scope["pending"] is False and scope["reasons"] == []


def test_two_such_questions_of_one_requirement_do_not_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    assert _scope(_run(tmp_path, monkeypatch, capsys, [STATUS_1, _ask(1, "не назван текст ответа", "какой текст сообщения вернуть?")]))["pending"] is False


def test_the_word_of_the_marker_names_the_theme(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    said = [_ask(1, "не сказано", "что вернуть?", "статус"), _ask(2, "не сказано", "что показать?", "текст")]
    assert _codes(_scope(_run(tmp_path, monkeypatch, capsys, said))) == ["theme"]


def test_a_question_of_another_theme_does_not_count(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    said = [_ask(1, "не сказано", "что вернуть?", "поле"), _ask(2, "не сказано, какой статус", "что показать?", "границы")]
    assert _scope(_run(tmp_path, monkeypatch, capsys, said))["pending"] is False


def test_one_question_that_says_the_code_answers_5xx_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [_ask(2, "код отвечает 500, документ молчит", "чем нужно отвечать?")]))
    assert scope["pending"] is True and _codes(scope) == ["theme"]


def test_500_symbols_is_no_5xx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    assert _scope(_run(tmp_path, monkeypatch, capsys, [_ask(2, "лимит 500 символов или больше", "какой лимит?")]))["pending"] is False


def test_the_row_of_the_theme_names_the_requirement_and_the_marker_question(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    rows = [row for row in _scope(_run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3]))["gaps"] if row.get("theme")]
    assert [row["source_requirement_ids"] for row in rows] == [["SREQ-0001"], ["SREQ-0003"]]
    assert rows[0]["question"] == "какой статус вернуть при отказе?" and "статус или текст" in rows[0]["missing"]


def test_a_question_without_a_theme_asks_and_does_not_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    assert _scope(_run(tmp_path, monkeypatch, capsys, [ASK]))["pending"] is False


def test_the_theme_of_a_question_is_its_word_else_read_from_its_words() -> None:
    notes = marker_notes.marker_notes([STATUS_1, TEXT_3, _ask(2, "не сказано", "что вернуть?", "поле"), ASK], {"SREQ-0001", "SREQ-0002", "SREQ-0003"})
    assert [marker_notes.question_theme(note) for note in notes] == ["статус", "текст", "поле", ""]


def test_a_word_of_the_marker_wins_over_the_words_of_the_question() -> None:
    note = marker_notes.parse_note(_ask(1, "какой статус не назван", "какой статус?", "поле"), {"SREQ-0001"})
    assert marker_notes.question_theme(note) == "поле"


@pytest.mark.parametrize("text, said", [("код отвечает 500", True), ("ответ 503 на запрос", True), ("отдаёт 502 без тела", True), ("лимит 500 символов", False),
                                        ("порт 587 включён", False), ("строки 565, 574", False), ("статус 400 вместо 404", False), ("ответ не длиннее 500 символов", False), ("ответ 512 байт", False),
                                        ("возвращает 503", True)])
def test_what_says_that_the_code_answers_5xx(text: str, said: bool) -> None:
    assert marker_notes.says_5xx(text) is said


# ---- the reasons, named --------------------------------------------------------------------------------------------------------------------------

def test_a_gap_stops_and_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [GAP]))
    assert scope["pending"] is True and _codes(scope) == ["gap"] and THEME_WORDS["gap"] in scope["reasons"][0]["text"]


def test_a_mark_of_unset_stops_as_today_and_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [], TBD))
    assert scope["pending"] is True and _codes(scope) == ["tbd"] and THEME_WORDS["tbd"] in scope["reasons"][0]["text"]


def test_the_reasons_come_in_the_order_gap_tbd_theme_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    gap_4 = GAP.replace("SREQ-0003", "SREQ-0004").replace("requirements.md:5", "requirements.md:6")  # a requirement the questions below do not ask about: a gap that names asked ones is a question
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [gap_4, STATUS_1, TEXT_3], TBD, pause=True))
    assert _codes(scope) == ["gap", "tbd", "theme", "request"]
    assert [THEME_WORDS[row["code"]] in row["text"] for row in scope["reasons"]] == [True] * 4


def test_no_reason_no_pause(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [ASK, "src/a.py — нет проверки"]))
    assert scope["pending"] is False and scope["reasons"] == [] and scope["round"] is None


def test_the_refusal_of_the_plan_names_the_reason(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = submit_plan(capsys, _run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3]))
    assert code == 2 and out["code"] == "SCOPE_PENDING" and THEME_WORDS["theme"] in out["message"], out


def test_the_answer_of_the_human_ends_the_pause_of_a_theme(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3])
    code, out = submit_scope(capsys, root, {"decision": "continue"})
    assert code == 0, out
    assert _scope(root)["pending"] is False


# ---- the request of the human: scan --pause ----------------------------------------------------------------------------------------------------

def test_the_request_stops_a_run_without_a_gap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [], pause=True))
    assert scope["pending"] is True and _codes(scope) == ["request"] and scope["gaps"] == []


def test_the_answer_of_the_human_ends_the_pause_of_a_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, [], pause=True)
    code, out = submit_scope(capsys, root, {"decision": "continue"})
    assert code == 0, out
    assert _scope(root)["pending"] is False


def test_the_flag_is_in_the_scan_request_and_not_in_the_command_of_a_new_run(tmp_path: Path) -> None:
    parser = run_pipeline.build_parser()
    request = run_pipeline._scan_request(parser.parse_args(["scan", "--project", str(tmp_path), "--pause"]))
    assert request["pause"] is True and "pause" not in run_pipeline._scan_request(parser.parse_args(["scan", "--project", str(tmp_path)]))
    assert "--pause" not in run_pipeline._scan_command(tmp_path, request)  # the request is of one run: the next one is asked for again


def test_the_flag_and_no_pause_together_are_refused(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        run_pipeline.build_parser().parse_args(["scan", "--project", str(tmp_path), "--pause", "--no-pause"])


def test_the_manifest_schema_takes_pause() -> None:
    from tools.schema_validation import schema_diagnostics

    root = Path(__file__).resolve().parents[1]
    request = {"module": None, "docs": [], "target": None, "profile": "cases-only-v1", "accept_self_review": False, "disposition_policy": None}
    for extra, ok in (({}, True), ({"pause": True}, True), ({"pause": False}, False)):
        found = [row for row in schema_diagnostics({"scan_request": {**request, **extra}}, root / "schemas" / "run-manifest.schema.json", root) if "scan_request" in row["path"]]
        assert (found == []) is ok, (extra, found)


# ---- not twice in a row ------------------------------------------------------------------------------------------------------------------------

def test_the_run_after_the_edit_of_a_stopped_one_goes_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _run(tmp_path, monkeypatch, capsys, [GAP])
    assert _scope(first)["pending"] is True
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED))
    assert scope["pending"] is False and scope["round"] == first.name and scope["gaps"] and scope["reasons"]  # the reasons stay named: the report says what was left


def test_stop_then_edit_then_no_stop_then_edit_then_no_stop_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    second = _run(tmp_path, monkeypatch, capsys, [GAP], EDITED)
    assert _scope(second)["pending"] is False
    code, out = submit_plan(capsys, second)  # it went on: its record is a plan without the answer of the human
    assert code == 0, out
    third = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED_AGAIN))
    assert third["pending"] is False and third["round"] == second.name  # the human went on past the same questions: v0.10.1 asks them once (v0.10.0 asked them again here)


def test_a_run_with_a_plan_and_no_answer_did_not_stop_whatever_the_rules_say_of_it_today(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _scan(tmp_path, monkeypatch, capsys, TEXT)
    monkeypatch.setattr(scope_pause, "theme_rows", lambda _marker: [])  # the package of that run had no such reason: it went on to the plan
    _mark(capsys, root, TEXT, [STATUS_1, TEXT_3])
    code, out = submit_plan(capsys, root)
    assert code == 0, out
    monkeypatch.undo()
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3], EDITED))
    assert scope["pending"] is True and scope["round"] is None  # the record says it did not stop: the first run of this package asks


def test_an_abandoned_run_of_the_same_bytes_is_the_same_round(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _run(tmp_path, monkeypatch, capsys, [GAP])
    _run(tmp_path, monkeypatch, capsys, [GAP], EDITED)  # abandoned
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED))
    assert scope["pending"] is False and scope["round"] == first.name


def test_the_same_document_keeps_the_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [GAP]))  # an idle --new-run: nothing was answered in the document
    assert scope["pending"] is True and scope["round"] is None


def test_an_answered_stop_is_a_round_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _run(tmp_path, monkeypatch, capsys, [GAP])
    code, out = submit_scope(capsys, first, {"decision": "continue"})
    assert code == 0, out
    code, out = submit_plan(capsys, first)  # it went on to its plan: the answer of the human stays in its record
    assert code == 0, out
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED))
    assert scope["pending"] is False and scope["round"] == first.name


def test_an_earlier_run_that_did_not_stop_is_no_round(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [])
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED))
    assert scope["pending"] is True and scope["round"] is None


def test_an_earlier_run_without_a_marking_is_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _scan(tmp_path, monkeypatch, capsys, TEXT)  # no marking was made
    assert _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED))["pending"] is True


def test_an_earlier_run_that_does_not_read_keeps_the_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _run(tmp_path, monkeypatch, capsys, [GAP])
    (first / "events.jsonl").write_bytes(b"\x00 not a journal\n")
    assert _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED))["pending"] is True


def test_an_unreadable_run_ends_the_search_and_an_older_stop_does_not_decide(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    middle = _run(tmp_path, monkeypatch, capsys, [GAP], EDITED)
    (middle / "events.jsonl").write_bytes(b"\x00 not a journal\n")
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED_AGAIN))
    assert scope["pending"] is True and scope["round"] is None  # the run the human saw last cannot be read: the older stop is not asked in its place


def test_a_document_among_several_that_changed_is_another_round(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _run(tmp_path, monkeypatch, capsys, [GAP], second="# Второй документ\n")
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], second="# Второй документ, правка\n"))  # the first one is the same, the second is not
    assert scope["pending"] is False and scope["round"] == first.name


def test_a_stop_by_the_request_is_a_round_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _run(tmp_path, monkeypatch, capsys, [GAP], pause=True)  # the gap stood in the stop the human asked for: he saw it
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED))
    assert scope["pending"] is False and scope["round"] == first.name


def test_a_run_without_the_pause_is_no_round(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP], no_pause=True)
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED))
    assert scope["pending"] is True and scope["round"] is None


def test_the_request_stands_after_a_round(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    scope = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED, pause=True))
    assert scope["pending"] is True and "request" in _codes(scope)


def test_only_the_runs_of_the_limit_are_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    _run(tmp_path, monkeypatch, capsys, [GAP], EDITED)
    root = _run(tmp_path, monkeypatch, capsys, [GAP], EDITED)
    monkeypatch.setattr(scope_pause, "ROUNDS_READ", 1)  # after the runs: a scan undoes the patches of the test
    assert _scope(root)["pending"] is True  # the run of the stop is the second one back, past the limit


def test_a_round_costs_no_read_where_no_reason_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    root = _run(tmp_path, monkeypatch, capsys, [], EDITED)
    monkeypatch.setattr(scope_pause, "round_before", lambda *_args, **_kwargs: pytest.fail("no reason stops: nothing to lift"))
    assert _scope(root)["pending"] is False


def test_a_published_plan_asks_no_earlier_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    root = _run(tmp_path, monkeypatch, capsys, [GAP], EDITED)
    code, out = submit_plan(capsys, root)
    assert code == 0, out
    monkeypatch.setattr(scope_pause, "round_before", lambda *_args, **_kwargs: pytest.fail("the plan is published: every later command would pay for the read"))
    assert _scope(root)["pending"] is False


def test_the_digests_of_the_documents_are_those_of_the_receipts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first, second = _scan(tmp_path, monkeypatch, capsys, TEXT), _scan(tmp_path, monkeypatch, capsys, EDITED)
    found = [requirement_lines.document_digests(root, str(derive_state(root)["attempts"][-1]["attempt_id"]), derive_state(root)) for root in (first, second)]
    assert set(found[0]) == {DOC} == set(found[1]) and found[0][DOC] != found[1][DOC]
    assert found[0][DOC].removeprefix("sha256:") == hashlib.sha256(TEXT.encode("utf-8")).hexdigest()


def test_a_later_run_is_no_round_before_an_earlier_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _run(tmp_path, monkeypatch, capsys, [GAP])
    _run(tmp_path, monkeypatch, capsys, [GAP], EDITED, pause=True)  # a later run that stopped, by the request of the human
    with as_recorded(first):  # the document was edited since: the first run is read as it was recorded
        again = _scope(first)
    assert again["pending"] is True and again["round"] is None  # it stops: a run made after it lifts nothing before it


# ---- what the human is told ----------------------------------------------------------------------------------------------------------------------

def test_the_prepare_of_the_scope_names_the_reasons(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3], pause=True)
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "scope"])
    assert code == 0 and out["result"]["pause_reasons"] == [THEME_TEXTS["theme"], THEME_TEXTS["request"]], out


def test_the_file_of_the_requirements_waits_for_the_answer_about_the_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    text = (_run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3]) / "requirements.md").read_text(encoding="utf-8")
    assert requirements_file.NEXT_PAUSE_THEME in text and text.count(requirements_file.WAITING_THEME) == 2 and requirements_file.NEXT_PAUSE not in text


def test_the_file_of_the_requirements_after_a_request_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    text = (_run(tmp_path, monkeypatch, capsys, [], pause=True) / "requirements.md").read_text(encoding="utf-8")
    assert requirements_file.NEXT_PAUSE_REQUEST in text and requirements_file.WAITING_THEME not in text


def test_the_file_of_the_requirements_of_a_run_that_goes_on_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    text = (_run(tmp_path, monkeypatch, capsys, [GAP], EDITED) / "requirements.md").read_text(encoding="utf-8")
    assert requirements_file.NEXT_GOING in text and requirements_file.NEXT_PAUSE not in text


def test_the_report_says_where_the_round_was(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _run(tmp_path, monkeypatch, capsys, [GAP])
    root = _run(tmp_path, monkeypatch, capsys, [GAP], EDITED)
    code, out = submit_plan(capsys, root)
    assert code == 0, out
    write_report(tmp_path, root.name)
    assert f"без остановки: круг вопросов уже был в прогоне {first.name[:8]}, с тех пор правили документ или добавили файл ответов" in (root / "report.md").read_text(encoding="utf-8")


def test_the_draft_names_a_mark_the_marking_left_out_of_the_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _scan(tmp_path, monkeypatch, capsys, TBD)
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 0, out
    rows = _rows(TBD)
    rows[1]["text"] = "FR-02. Поиск по фамилии."
    Path(out["result"]["answer_slot"]).write_text(json.dumps({"schema_version": "5.0.0", "stage": "context-marker", "warnings": [], "artifacts": {
        "analytics_documentation": {"requirements": rows}, "source_code_and_diff": {"sources": ["(none) — no authorized source files"]}}}, ensure_ascii=False), encoding="utf-8")
    assert api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "context-marker:baseline"])[0] == 0
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "scope"])
    assert code == 0 and "«TBD»" in out["result"]["pause_text"], out
    assert "TBD" in Path(out["result"]["questions_draft"]).read_text(encoding="utf-8")
