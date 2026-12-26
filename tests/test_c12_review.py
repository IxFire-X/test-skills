"""C12 step 3, round 3: the findings of the review of steps 1–3, each with its test.  The round is told by the record of the earlier run (a run the round lifted did not stop; the
runs in the order they began), the place of a phrase is no cell of a table and no line of a block of code, the advice of a command keeps the request of the human, no secret of the
marking leaves in the JSON or in the draft, «статус» is the status of an answer."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.helpers_project import _payload, csv_project, write
from tests.helpers_run import api_with_capsys, csv_scan, submit_plan
from tests.test_c12_pause import DOC, EDITED, EDITED_AGAIN, GAP, TEXT, _ask, _mark, _run, _scope
from tools import api, marker_notes, pilot_state, run_pipeline, scope_pause, secret_rules, stage_steps, step_size
from tools.context_marker_merge import REQUIREMENTS_PLACEHOLDER
from tools.model_records import as_recorded

EDITED_THIRD = EDITED_AGAIN.replace("FR-03. Список визитов — по 5 на странице.", "FR-03. Список визитов — по 5 на странице. Ответ — 200.")  # an answer goes to the end of the line: its start stays


def _cli(capsys: pytest.CaptureFixture[str], project: Path, *argv: str) -> tuple[int, str]:
    code = run_pipeline.main([*argv, "--project", str(project)])
    return code, capsys.readouterr().out


# ---- В1: a run the round lifted did not stop ----------------------------------------------------------------------------------------------------

def test_a_run_the_round_lifted_and_that_was_left_did_not_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    a = _run(tmp_path, monkeypatch, capsys, [GAP])
    b = _run(tmp_path, monkeypatch, capsys, [GAP], EDITED)  # the round of A lifts its pause; it goes no further than the marking
    assert _scope(b)["pending"] is False and _scope(b)["round"] == a.name
    c = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED_AGAIN))
    assert c["pending"] is True and c["round"] is None  # B never stopped: its round was lifted, so this one asks


def test_the_chain_goes_on_from_a_run_that_stopped_and_was_left(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    _run(tmp_path, monkeypatch, capsys, [GAP], EDITED)  # lifted
    c = _run(tmp_path, monkeypatch, capsys, [GAP], EDITED_AGAIN)  # asks, and is left unanswered
    assert _scope(c)["pending"] is True
    d = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED_THIRD))
    assert d["pending"] is False and d["round"] == c.name


def test_a_run_that_was_left_without_an_earlier_one_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    a = _run(tmp_path, monkeypatch, capsys, [GAP])
    b = _scope(_run(tmp_path, monkeypatch, capsys, [GAP], EDITED))
    assert b["pending"] is False and b["round"] == a.name  # the nearest earlier run with other bytes, whose pause nobody answered, is a stop all the same


# ---- В2: the runs in the order they began -----------------------------------------------------------------------------------------------------

def test_closing_an_earlier_run_after_a_new_one_began_changes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    a = _run(tmp_path, monkeypatch, capsys, [GAP])
    b = _run(tmp_path, monkeypatch, capsys, [GAP], EDITED)
    assert _scope(b)["pending"] is False
    code, out = _cli(capsys, tmp_path, "finish", "--run", a.name, "--abandon", "LEFT_BEFORE_REVIEW")  # the clean-up the package itself advises
    assert code == 0, out
    after = _scope(b)
    assert after["pending"] is False and after["round"] == a.name  # the journal of A is the newer now: the order is of the start


def test_a_later_run_is_no_round_before_an_earlier_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    a = _run(tmp_path, monkeypatch, capsys, [GAP])
    b = _run(tmp_path, monkeypatch, capsys, [GAP], EDITED)
    code, out = _cli(capsys, tmp_path, "finish", "--run", b.name, "--abandon", "LEFT_BEFORE_REVIEW")  # B closes last: its journal is the newest
    assert code == 0, out
    with as_recorded(a):  # its document was edited since
        assert _scope(a)["pending"] is True and _scope(a)["round"] is None  # A began first: nothing is before it


# ---- the doubts of the review, one test each ----------------------------------------------------------------------------------------------------

def _csv_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **flags: bool) -> Path:
    """``scan --cases`` without a document, the marking of it by code (the requirements are the cases)."""
    project = csv_project(tmp_path)
    _code, scan = csv_scan(project, monkeypatch, **{"pause": False, "no_pause": False, **flags})
    root, attempt_id = Path(scan["run_root"]), scan["attempt_id"]
    assert api.main(["prepare", "--run-root", str(root), "--stage", "context-marker:requirements"]) == 0
    state = pilot_state.derive_state(root)
    answer = pilot_state.read_model_stage_artifact(root, attempt_id, "context-marker:requirements", next(e["artifact_digest"] for e in state["events"] if e["event_type"] == "MODEL_RESPONSE_RECEIVED"))["artifact"]
    assert answer["artifacts"]["source_code_and_diff"]["sources"] == [REQUIREMENTS_PLACEHOLDER]
    [part] = [row for row in step_size.plan(root)["parts"] if row["stage"] == "context-marker:batch-001"]
    pilot_state.publish_model_request(root, attempt_id, "context-marker:batch-001", model_id="model-context", invocation_id="context-part-1", input_digests=part["input_digests"])
    pilot_state.publish_model_stage_artifact(root, attempt_id, "context-marker:batch-001", {**answer, "artifacts": {**answer["artifacts"], "source_code_and_diff": {"sources": ["src/sample.py — combine"]}}})
    stage_steps.merge_parts(root)
    return root


def test_a_run_of_cases_without_a_document_has_no_reason_to_stop_but_the_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    assert _scope(_csv_run(tmp_path / "a", monkeypatch))["pending"] is False  # no document, no pair of a round to lift: the cases are the requirements, none is cut or asked about
    asked = _scope(_csv_run(tmp_path / "b", monkeypatch, pause=True))
    assert asked["pending"] is True and [row["code"] for row in asked["reasons"]] == ["request"]


def _two_modules(project: Path) -> None:
    modules = [{"id": name, "root": f"services/{name}", "stack": {"language": "python", "build_tool": "pip"}, "paths": {"source": ["src"], "tests": ["tests"]},
                "test": {"framework": "pytest", "adapter_id": "pytest:selected-symbols-v1", "interpreter": ".venv/Scripts/python.exe", "build_profile": "default", "adapter_parameters": {}},
                "detected_from": [f"services/{name}/pyproject.toml"]} for name in ("a", "b")]
    for name in ("a", "b"):
        write(project / "services" / name, "src/app.py", "X = 1\n")
        write(project / "services" / name, "pyproject.toml", "[project]\nname = 'x'\n")
    (project / ".skillsrc").write_bytes(_payload({"schema_version": "5.0.0", "version": "3.0", "project": {"name": "demo"}, "discovery": {"on_missing": "automatic", "conflict_policy": "ask_user"},
                                                  "modules": modules}))


def _module_run(project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], module: str, text: str) -> Path:
    (project / "docs").mkdir(parents=True, exist_ok=True)
    (project / DOC).write_bytes(text.encode("utf-8"))
    payloads: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", payloads.append)
    args = SimpleNamespace(project=str(project), module=module, target=None, docs=[DOC], profile="cases-only-v1", new_run=True, cases=None, pause=False, no_pause=False)
    assert run_pipeline.cmd_scan(args) == 0, payloads[-1]
    monkeypatch.undo()
    capsys.readouterr()
    root = Path(payloads[-1]["run_root"])
    _mark(capsys, root, text, [GAP])
    return root


def test_a_run_of_another_module_is_no_round(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = tmp_path / "project"
    _two_modules(project)
    a = _module_run(project, monkeypatch, capsys, "a", TEXT)
    assert _scope(a)["pending"] is True
    other = _scope(_module_run(project, monkeypatch, capsys, "b", EDITED))  # the human saw the questions about the code of the module a: the marking of the module b has its own
    assert other["pending"] is True and other["round"] is None
    again = _scope(_module_run(project, monkeypatch, capsys, "a", EDITED_AGAIN))  # the module of the run that stopped goes on
    assert again["pending"] is False and again["round"] == a.name


# ---- В4: the advice of the command keeps the request of the human ------------------------------------------------------------------------------------

def test_the_advice_of_a_busy_project_keeps_the_pause_the_human_asked_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    payloads: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", payloads.append)
    args = SimpleNamespace(project=str(tmp_path), module=None, target=None, docs=[DOC], profile="cases-only-v1", new_run=False, cases=None, pause=True, no_pause=False)
    assert run_pipeline.cmd_scan(args) == 2 and payloads[-1]["reason"] == "SCAN_RUN_IN_PROGRESS"
    assert "--new-run" in payloads[-1]["fix"] and "--pause" in payloads[-1]["fix"] and "--no-pause" not in payloads[-1]["fix"]


def test_the_advice_of_a_busy_project_keeps_no_pause_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP], no_pause=True)
    payloads: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", payloads.append)
    args = SimpleNamespace(project=str(tmp_path), module=None, target=None, docs=[DOC], profile="cases-only-v1", new_run=False, cases=None, pause=False, no_pause=True)
    assert run_pipeline.cmd_scan(args) == 2
    assert "--no-pause" in payloads[-1]["fix"] and "--pause " not in payloads[-1]["fix"].replace("--no-pause", "")


# ---- М1: no secret of the marking leaves in the JSON or the draft -------------------------------------------------------------------------------------

TOKEN = "ghp_" + "ABCDEFGHIJ" * 3 + "ABCDEF"  # made of parts: the file holds no string that a scanner of secrets would take for a token
SECRETS = ("hunter2hunter2", TOKEN, "gapsecret99", "loosesecret77", "pairsecret55")


def _secret_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Path:
    said = [_ask(1, "документ не называет статус; password: hunter2hunter2", "какой статус вернуть?"),
            _ask(3, f"не назван текст ответа token: {TOKEN}", "какой текст?"),
            "SREQ-0002 сценарий (docs/requirements.md:4) — нет канала password: gapsecret99 — блокирует — как?",
            "в конфиге password: loosesecret77 — прочая заметка",
            "SREQ-0004: пароль — по документу: password: pairsecret55; по коду: ничего (почему: тест; src/a.py:1)"]
    return _run(tmp_path, monkeypatch, capsys, said)


def test_no_secret_of_the_marking_is_in_the_json_of_prepare_and_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _secret_run(tmp_path, monkeypatch, capsys)
    _, prepared = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "scope"])
    _, status = _cli(capsys, tmp_path, "status", "--run", root.name)
    listed = json.loads(status)["scope_gaps"]  # the raw lines of the marker in «warnings» of the facts of status are of before C12: their own exit
    blob = json.dumps(prepared, ensure_ascii=False) + json.dumps(listed, ensure_ascii=False)
    assert [needle for needle in SECRETS if needle in blob] == []
    assert len(listed) == 3 and len(prepared["result"]["scope_gaps"]) == 3  # the lists are there: the words are hidden, not the rows


def test_no_secret_of_the_marking_is_in_the_draft_and_in_the_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _secret_run(tmp_path, monkeypatch, capsys)
    api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "scope"])
    draft = (root / "questions-for-analyst.md").read_text(encoding="utf-8")
    code, refused = submit_plan(capsys, root)
    assert code != 0 and [needle for needle in SECRETS if needle in draft + json.dumps(refused, ensure_ascii=False)] == []
    assert "SREQ-0002" in draft  # the requirement is still named: the gap is there, its words are not


def test_the_words_of_a_note_a_rule_reads_as_a_secret_are_hidden_the_others_stay() -> None:
    assert secret_rules.shown_words("нет канала password: gapsecret99") == "(слова не показаны: в них похоже на секрет)"
    assert secret_rules.shown_words("нет канала доступа") == "нет канала доступа"


# ---- М2: «статус» is the status of an answer ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["Список возвращает не более 500 товаров", "ожидается 500 пользователей", "сервис отвечает за 500 заказов", "в ответе до 500 записей",
                                  "лимит 500 символов", "status of the order is 500 items"])
def test_a_number_5xx_that_counts_things_is_no_status(text: str) -> None:
    assert marker_notes.says_5xx(text) is False


@pytest.mark.parametrize("text", ["код отвечает 500, документ молчит", "ответ сервера 503", "HTTP 500 вместо 400", "возвращается код 502", "the code answers with status 500", "код отвечает 5xx", "ошибка 500"])
def test_a_number_5xx_by_the_word_of_an_answer_is_a_status(text: str) -> None:
    assert marker_notes.says_5xx(text) is True


def _theme(topic: str, ask: str) -> str:
    return marker_notes.question_theme(marker_notes.parse_note(_ask(1, topic, ask), {"SREQ-0001"}))


@pytest.mark.parametrize(("topic", "ask"), [("не назван статус заказа", "какие статусы у заказа?"), ("не назван статус оплаты", "какой статус у платежа?"), ("статус пользователя не определён", "когда он активен?"), ("система отвечает при смене статуса заказа", "когда?"), ("статус 500 заказов не задан", "почему?"),
                                          ("статус заказа: не более 500 позиций", "сколько?"), ("кто отвечает за статус заказа", "кто?")])
def test_a_status_of_a_thing_is_no_theme(topic: str, ask: str) -> None:
    assert _theme(topic, ask) == ""


@pytest.mark.parametrize(("topic", "ask"), [("документ не называет статус отказа", "какой статус вернуть при отказе?"), ("не назван статус ответа", "какой статус?"), ("не назван код ответа", "какой код?"),
                                            ("нет HTTP-кода", "какой?"), ("не сказано, что вернуть", "какой статус вернуть?"),
                                            ("не назван статус", "какой статус и какой текст ошибки считать верными?"), ("не назван статус", "нужен ли именно статус 400?"),
                                            ("не назван статус", "ответ с каким статусом ожидается?")])
def test_a_status_of_an_answer_is_the_theme(topic: str, ask: str) -> None:
    assert _theme(topic, ask) == "статус"


def test_two_questions_of_a_status_of_an_order_do_not_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    said = [_ask(1, "не назван статус заказа", "какие статусы у заказа?"), _ask(3, "не назван статус оплаты", "какой статус у платежа?")]
    assert _scope(_run(tmp_path, monkeypatch, capsys, said))["pending"] is False


def test_the_word_of_the_marker_still_names_the_theme_of_a_status() -> None:
    assert marker_notes.question_theme(marker_notes.parse_note(_ask(1, "не сказано", "что вернуть?", "статус"), {"SREQ-0001"})) == "статус"


# ---- В3: the end of a line is no place for a phrase in a table and in a block of code -----------------------------------------------------------------

def _compose(text: str, line: int) -> dict:
    digest = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
    rows = [{"source_requirement_id": "SREQ-0001", "display_order": 1, "text": "требование", "provenance": [f"{DOC}:{line}"], "digest": digest}]
    marker = {"artifacts": {"analytics_documentation": {"requirements": rows}}, "warnings": [_ask(1, "документ не называет статус отказа", "какой статус вернуть?")]}
    return scope_pause.compose(marker, ["причина"], [], {DOC: text.encode("utf-8")}, [], None, ".pilot-runs/x/requirements.md")["pause_items"][0]


FENCED = "# T\n\nFR-01. Ответ сервиса такой:\n```json\n{\n  \"status\": 1\n}\n```\n\nFR-02. Следующее.\n"
TABLE = "# T\n\nFR-01. Поля:\n\n| Поле | Правило |\n|---|---|\n| phone | 10 цифр |\n| email | со знаком @ |\n\nFR-02. Следующее.\n"


def test_a_line_inside_a_block_of_code_gets_no_place_at_the_end_of_the_line() -> None:
    item = _compose(FENCED, 6)
    assert item["insert_after"] is None and item["after_block"] is True and item["last_line"] == 8 and item["phrase"] == "Статус ответа — {…}."  # after the closing fence, on a line of its own


def test_a_row_of_a_table_gets_no_place_in_the_row() -> None:
    item = _compose(TABLE, 7)
    assert item["insert_after"] is None and item["after_block"] is True and item["last_line"] == 8  # after the last row of the table


def test_a_line_of_text_keeps_the_end_of_the_line() -> None:
    item = _compose(FENCED, 3)
    assert item["insert_after"] == "FR-01. Ответ сервиса такой:" and item["after_block"] is False and item["last_line"] == 3


UNCLOSED = "# T\n\nFR-01. Пример:\n~~~\nкод\n\nещё код\nи ещё\n"


def test_a_line_under_a_block_of_code_that_is_not_closed_is_read_as_text_and_takes_the_answer() -> None:
    """Such a fence opens no block (``doc_sections.code_blocks``): the answer put at the end of the line is read with it."""
    item = _compose(UNCLOSED, 5)
    assert item["insert_after"] == "код" and item["after_block"] is False


def test_a_requirement_before_the_block_and_the_line_after_it_keep_the_end_of_the_line() -> None:
    assert [_compose(FENCED, line)["after_block"] for line in (3, 10)] == [False, False]  # the line of the text above the block, the text below it


def test_the_header_row_of_a_table_is_in_the_block_too() -> None:
    item = _compose(TABLE, 5)
    assert item["after_block"] is True and item["last_line"] == 8 and item["insert_after"] is None


def test_the_skill_names_the_line_of_its_own_after_a_block() -> None:
    skill = (Path(__file__).resolve().parents[1] / "skills" / "orchestrate" / "SKILL.md").read_text(encoding="utf-8")
    assert "`after_block`" in skill and "a line of its own after `last_line`" in skill


# ---- the chain of the rounds, the verdict of each run by its own record -----------------------------------------------------------------------------------

def _chain(monkeypatch: pytest.MonkeyPatch, fixed: dict[str, bool | None], nearest: dict[str, str], brought: tuple[str, ...] = ()) -> None:
    monkeypatch.setattr(scope_pause, "_fixed", lambda path, read: fixed[path.name])
    monkeypatch.setattr(scope_pause, "_brought", lambda path, read, found, texts: path.name in brought)  # no run of the chain showed anything its round did not
    monkeypatch.setattr(scope_pause, "_nearest", lambda root, attempt_id, state: (Path(nearest[root.name]), ({}, "a", {})) if root.name in nearest else None)


@pytest.mark.parametrize(("fixed", "nearest", "stopped"), [
    ({"n0": True}, {}, True), ({"n0": False}, {}, False),
    ({"n0": None}, {}, True),  # a reason holds and no round is before it: it stands on its pause
    ({"n0": None, "n1": True}, {"n0": "n1"}, False),  # its round stopped: it was lifted, it did not stop
    ({"n0": None, "n1": False}, {"n0": "n1"}, True),
    ({"n0": None, "n1": None}, {"n0": "n1"}, False),
    ({"n0": None, "n1": None, "n2": False}, {"n0": "n1", "n1": "n2"}, False),
    ({"n0": None, "n1": None, "n2": None, "n3": True}, {"n0": "n1", "n1": "n2", "n2": "n3"}, False),
    ({"n0": None, "n1": None, "n2": None, "n3": False}, {"n0": "n1", "n1": "n2", "n2": "n3"}, True),
    ({"n0": None, "n1": True}, {"n0": "n1"}, False),
])
def test_a_run_that_stands_on_a_reason_stopped_only_where_its_round_did_not_lift_it(monkeypatch: pytest.MonkeyPatch, fixed: dict[str, bool | None], nearest: dict[str, str], stopped: bool) -> None:
    _chain(monkeypatch, fixed, nearest)
    assert scope_pause._stopped(Path("n0"), ({}, "a", {}), dict) is stopped


@pytest.mark.parametrize(("fixed", "nearest", "brought", "stopped"), [
    ({"n0": None, "n1": True}, {"n0": "n1"}, ("n0",), True),  # it went on after a stop, and showed what that one did not: it stopped
    ({"n0": None, "n1": None, "n2": True}, {"n0": "n1", "n1": "n2"}, ("n1",), False),  # its round stopped on the new and lifted all it had
    ({"n0": None, "n1": None, "n2": True}, {"n0": "n1", "n1": "n2"}, ("n0", "n1"), True),
    ({"n0": None, "n1": None, "n2": False}, {"n0": "n1", "n1": "n2"}, ("n1",), False),
])
def test_a_run_that_showed_the_new_stopped_whatever_its_round_did(monkeypatch: pytest.MonkeyPatch, fixed: dict[str, bool | None], nearest: dict[str, str], brought: tuple[str, ...], stopped: bool) -> None:
    _chain(monkeypatch, fixed, nearest, brought)
    assert scope_pause._stopped(Path("n0"), ({}, "a", {}), dict) is stopped


def test_a_chain_longer_than_the_rounds_read_is_no_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    names = [f"n{n}" for n in range(scope_pause.ROUNDS_READ + 2)]
    _chain(monkeypatch, {**dict.fromkeys(names), names[-1]: False}, dict(zip(names, names[1:])))  # the end of it is a run of no stop: but it is too far
    assert scope_pause._stopped(Path("n0"), ({}, "a", {}), dict) is False


def test_a_run_whose_start_is_not_known_has_no_round(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    a = _run(tmp_path, monkeypatch, capsys, [GAP])
    b = _run(tmp_path, monkeypatch, capsys, [GAP], EDITED)
    attempt = str(scope_pause.derive_state(b)["attempts"][-1]["attempt_id"])
    assert scope_pause.round_before(b, attempt) == a.name
    real = scope_pause._began
    monkeypatch.setattr(scope_pause, "_began", lambda path: None if path.name == b.name else real(path))
    assert scope_pause.round_before(b, attempt) is None  # the start of this run is not known, so is not what is before it: the stop stays


def _snapshot(root: Path) -> list[tuple[str, int, int]]:
    return sorted((item.relative_to(root).as_posix(), item.stat().st_size, item.stat().st_mtime_ns) for item in root.rglob("*") if item.is_file())


def test_the_read_of_the_earlier_runs_writes_nothing_and_leaves_no_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    a = _run(tmp_path, monkeypatch, capsys, [GAP])
    b = _run(tmp_path, monkeypatch, capsys, [GAP], EDITED)
    before = _snapshot(a)
    scope = _scope(b)
    assert scope["round"] == a.name and _snapshot(a) == before  # no file of the earlier run is written, made or touched
