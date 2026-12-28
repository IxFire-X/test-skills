"""A requirement the human left out of an earlier run is asked about again: it never comes back with a case in silence, and it is never left out without a word."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_run import api_with_capsys, submit_plan, submit_scope
from tests.test_answers_file import ANSWERS, _scan as _scan_docs
from tests.test_c12_pause import ASK, DOC, EDITED, GAP, TEXT, _mark, _rows, _run, _scope
from tools import pause_text, run_pipeline, scope_pause
from tools.run_journal import derive_state

LIST_LINE = "FR-03. Список визитов — по 5 на странице."
QUESTION = "вы исключили: FR-03 «Список визитов — по 5 на странице.» — «это не делаем». Исключить снова?"
EXCLUDE = {"decision": "exclude", "excluded": ["SREQ-0003"], "reason": "это не делаем"}


def _first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], answer: dict = EXCLUDE) -> Path:
    root = _run(tmp_path, monkeypatch, capsys, [GAP])
    code, said = submit_scope(capsys, root, answer)
    assert code == 0, said
    return root


def _asked(capsys: pytest.CaptureFixture[str], root: Path) -> dict:
    code, said = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "scope"])
    assert code == 0, said
    return said["result"]


@pytest.mark.parametrize("text", [TEXT, EDITED, TEXT.replace("Список визитов — по 5", "Список визитов клиента — по 10")],
                         ids=["the same document", "a line beside it edited", "its own words edited"])
def test_what_was_left_out_is_asked_about_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], text: str) -> None:
    first = _first(tmp_path, monkeypatch, capsys)
    root = _run(tmp_path, monkeypatch, capsys, [], text)
    assert _scope(root)["pending"] is True
    said = _asked(capsys, root)
    line = next(row for row in text.splitlines() if row.startswith("FR-03."))
    assert QUESTION.replace(LIST_LINE.removeprefix("FR-03. "), line.removeprefix("FR-03. ")) in said["pause_text"] and f"прогон {first.name[:8]}" in said["pause_text"], said["pause_text"]
    assert said["excluded_before"]["if_yes"] == EXCLUDE and said["excluded_before"]["if_no"] == {"decision": "continue"}


def test_the_file_of_answers_alone_asks_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _first(tmp_path, monkeypatch, capsys)
    root = Path(_scan_docs(tmp_path, monkeypatch, capsys, (DOC, ANSWERS), {DOC: TEXT, ANSWERS: "FR-02: 400.\n"})[1]["run_root"])
    _mark(capsys, root, TEXT, [])
    assert QUESTION in _asked(capsys, root)["pause_text"]


def test_the_plan_waits_and_leaves_it_out_when_said_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _first(tmp_path, monkeypatch, capsys)
    root = _run(tmp_path, monkeypatch, capsys, [])
    code, said = submit_plan(capsys, root)
    assert code != 0 and "SCOPE_PENDING" in str(said), said
    assert submit_scope(capsys, root, EXCLUDE)[0] == 0
    code, said = submit_plan(capsys, root)
    assert code == 0, said
    state = derive_state(root)
    plan = scope_pause.plan_of(root, str(state["attempts"][-1]["attempt_id"]), state)
    assert [row["source_requirement_id"] for row in plan["out_of_scope"]] == ["SREQ-0003"]


def test_taken_once_it_is_not_asked_about_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _first(tmp_path, monkeypatch, capsys)
    second = _run(tmp_path, monkeypatch, capsys, [], EDITED)
    assert submit_scope(capsys, second, {"decision": "continue"})[0] == 0
    assert _scope(_run(tmp_path, monkeypatch, capsys, [], EDITED))["pending"] is False


def test_a_requirement_gone_from_the_document_is_not_asked_about(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _first(tmp_path, monkeypatch, capsys)
    root = _run(tmp_path, monkeypatch, capsys, [], TEXT.replace(LIST_LINE, "FR-07. Выгрузка отчёта бухгалтеру."))
    assert _scope(root)["pending"] is False


LONG = "пока " + "это не делаем в этой версии, аналитика под рукой нет, " * 4 + "документ не правьте"  # over the 200 characters a reason is kept in
BOTH = {**EXCLUDE, "excluded": ["SREQ-0002", "SREQ-0003"]}


def test_the_words_of_two_left_out_together_are_said_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _first(tmp_path, monkeypatch, capsys, BOTH)
    said = _asked(capsys, _run(tmp_path, monkeypatch, capsys, []))["pause_text"]
    assert "вы исключили: FR-02 «Поиск по фамилии.»; FR-03 «Список визитов — по 5 на странице.». Ваши слова тогда: «это не делаем». Исключить снова?" in said, said
    assert said.count("это не делаем") == 1, said


@pytest.mark.parametrize("excluded", [["SREQ-0003"], ["SREQ-0002", "SREQ-0003"]], ids=["one", "two"])
def test_words_longer_than_the_package_keeps_end_at_a_word_with_a_mark_of_the_cut(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], excluded: list[str]) -> None:
    _first(tmp_path, monkeypatch, capsys, {**EXCLUDE, "excluded": excluded, "reason": LONG})
    said = _asked(capsys, _run(tmp_path, monkeypatch, capsys, []))
    kept = LONG[:200]
    assert kept[-1] != " " and LONG[200] != " ", "the cut of the package falls inside a word"
    assert "«" + kept.rsplit(" ", 1)[0].rstrip(" ,") + "…»" in said["pause_text"] and kept not in said["pause_text"], said["pause_text"]
    assert said["excluded_before"]["if_yes"]["reason"] == kept  # what is recorded on «да» is as before


@pytest.mark.parametrize(("left", "order"), [("SREQ-0001", ["SREQ-0003", "SREQ-0001"]), ("SREQ-0003", ["SREQ-0001", "SREQ-0003"]), (None, ["SREQ-0001", "SREQ-0003"])],
                         ids=["the first was left out", "the last was left out", "nothing was left out"])
def test_questions_of_what_stays_stand_before_those_of_what_is_asked_to_leave_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], left: str | None,
                                                                                   order: list[str]) -> None:
    if left:
        assert submit_scope(capsys, _run(tmp_path, monkeypatch, capsys, []), {**EXCLUDE, "excluded": [left]})[0] == 0  # an earlier run that did not stop: every gap is new
    said = _asked(capsys, _run(tmp_path, monkeypatch, capsys, [GAP.replace("SREQ-0003", "SREQ-0001").replace(":5)", ":3)"), GAP]))
    assert [(item["n"], item["requirement"]) for item in said["pause_items"]] == list(enumerate(order, 1)), said["pause_text"]
    assert ("Исключить снова?" in said["pause_text"]) == bool(left)


def test_two_left_out_are_one_question(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    both = {**EXCLUDE, "excluded": ["SREQ-0002", "SREQ-0003"]}
    _first(tmp_path, monkeypatch, capsys, both)
    said = _asked(capsys, _run(tmp_path, monkeypatch, capsys, []))
    assert said["pause_text"].count("Исключить снова?") == 1 and "FR-02 «Поиск по фамилии.»" in said["pause_text"] and "FR-03 «" in said["pause_text"], said["pause_text"]
    assert said["excluded_before"]["if_yes"] == both


@pytest.mark.parametrize(("answer", "no_pause"), [({"decision": "continue"}, False), (None, False), (EXCLUDE, True)],
                         ids=["went on before", "no answer before", "the run asked not to stop"])
def test_nothing_new_stops_where_nothing_was_left_out_or_the_run_may_not_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], answer: dict | None,
                                                                             no_pause: bool) -> None:
    first = _run(tmp_path, monkeypatch, capsys, [GAP])
    if answer is not None:
        assert submit_scope(capsys, first, answer)[0] == 0
    root = _run(tmp_path, monkeypatch, capsys, [], no_pause=no_pause)
    assert _scope(root)["pending"] is False


def test_a_gap_the_round_lifted_stays_lifted_and_only_the_exclusion_is_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _first(tmp_path, monkeypatch, capsys)
    said = _asked(capsys, _run(tmp_path, monkeypatch, capsys, [GAP], EDITED))
    assert said["pause_items"] == [] and QUESTION in said["pause_text"] and "«да» — исключу" in said["pause_text"], said["pause_text"]


def test_a_password_in_the_words_or_the_reason_is_not_quoted() -> None:
    said = pause_text.again_said("0123456789abcdef", [("FR-03", 'password: "Qwerty123!"', 'password: "Qwerty123!"')])
    assert "Qwerty123" not in said and "FR-03" in said, said


def test_a_plan_sent_past_the_question_is_told_which_question_and_answers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _first(tmp_path, monkeypatch, capsys)
    code, said = submit_plan(capsys, _run(tmp_path, monkeypatch, capsys, []))
    assert code != 0 and "excluded_before.if_yes" in str(said) and "if_no" in str(said) and "продолжать как есть" not in str(said.get("fix", said)), said


REWRITTEN = TEXT.replace(LIST_LINE, "FR-03. Выгрузка отчёта бухгалтеру.")
LOST = "В прошлый раз вы исключали 1 требование, в документе оно не узнано: FR-03 «Список визитов — по 5 на странице.»; проверьте, не вернулось ли оно."


def _report(tmp_path: Path, capsys: pytest.CaptureFixture[str], root: Path) -> str:
    from tools.run_report import build_report, render_markdown

    code, said = submit_plan(capsys, root)
    assert code == 0, said
    return render_markdown(build_report(tmp_path, root.name)[0])


def test_what_is_not_recognised_is_named_in_the_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _first(tmp_path, monkeypatch, capsys)
    assert LOST in _report(tmp_path, capsys, _run(tmp_path, monkeypatch, capsys, [], REWRITTEN))


def test_a_run_told_not_to_stop_says_in_the_report_what_it_did_not_ask(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _first(tmp_path, monkeypatch, capsys)
    said = _report(tmp_path, capsys, _run(tmp_path, monkeypatch, capsys, [], no_pause=True))
    assert f"(прогон {first.name[:8]}) вы исключили: FR-03 «Список визитов — по 5 на странице.»" in said and "вопрос не задан" in said, said


def test_one_recognised_is_asked_about_and_the_other_is_named_in_the_pause(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _first(tmp_path, monkeypatch, capsys, {**EXCLUDE, "excluded": ["SREQ-0002", "SREQ-0003"]})
    said = _asked(capsys, _run(tmp_path, monkeypatch, capsys, [], REWRITTEN))
    assert "FR-02 «Поиск по фамилии.»" in said["pause_text"] and LOST.replace("исключали 1", "исключали ещё 1") in said["pause_text"], said["pause_text"]
    assert said["excluded_before"]["if_yes"]["excluded"] == ["SREQ-0002"]


@pytest.mark.parametrize("answer", [{"decision": "continue"}, EXCLUDE], ids=["went on", "left out and asked again"])
def test_an_answered_run_says_nothing_of_the_time_before_in_the_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], answer: dict) -> None:
    _first(tmp_path, monkeypatch, capsys, answer)
    root = _run(tmp_path, monkeypatch, capsys, [])
    if answer == EXCLUDE:
        assert submit_scope(capsys, root, EXCLUDE)[0] == 0
    said = _report(tmp_path, capsys, root)
    assert "## Что вы исключали в прошлый раз" not in said, said


def test_a_password_in_the_lines_about_what_was_left_out_is_not_quoted() -> None:
    row = ("FR-03", 'password: "Qwerty123!"')
    for said in (pause_text.again_lost([row], asked=False), pause_text.again_unasked("0123456789abcdef", [row])):
        assert "Qwerty123" not in said and "FR-03" in said, said


def test_a_report_reads_the_earlier_decision_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _first(tmp_path, monkeypatch, capsys)
    root = _run(tmp_path, monkeypatch, capsys, [])  # stands at the question
    reads, real = [], scope_pause._decided
    monkeypatch.setattr(scope_pause, "_decided", lambda *args: reads.append(args) or real(*args))
    assert run_pipeline.main(["report", "--project", str(tmp_path), "--run", root.name]) == 0
    assert len(reads) == 1, len(reads)


def test_a_gap_named_again_on_what_was_left_out_is_said_with_the_question(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _first(tmp_path, monkeypatch, capsys)
    text = _asked(capsys, _run(tmp_path, monkeypatch, capsys, [GAP], EDITED))["pause_text"]
    assert "Пробел у FR-03 разметка называет и сейчас. Нет наблюдаемого канала. Как проверить?" in text, text
    assert "Других вопросов к документу нет. Скажите «да» — исключу" in text and "\nВопросов к документу нет" not in text, text


def test_without_a_gap_the_question_says_as_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _first(tmp_path, monkeypatch, capsys)
    text = _asked(capsys, _run(tmp_path, monkeypatch, capsys, [], EDITED))["pause_text"]
    assert "\nВопросов к документу нет. Скажите «да» — исключу" in text and "разметка называет" not in text, text


def test_a_password_in_the_gap_said_with_the_question_is_not_quoted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _first(tmp_path, monkeypatch, capsys)
    value = "Qw" + "erty" + "-9137x"
    text = _asked(capsys, _run(tmp_path, monkeypatch, capsys, [GAP.replace("как проверить?", f"пароль: {value} ещё действует?")], EDITED))["pause_text"]
    assert "Пробел у FR-03" in text and value not in text, text


ASKED_OF_THE_LEFT_OUT = "SREQ-0003 вопрос (docs/requirements.md:5) — не сказано, сколько на странице — сколько?"


@pytest.mark.parametrize("warnings", [[ASK], [ASKED_OF_THE_LEFT_OUT], [GAP, ASKED_OF_THE_LEFT_OUT]], ids=["of another requirement", "of the one left out", "with its gap"])
def test_a_question_of_the_marking_beside_what_was_left_out_reaches_the_pause(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], warnings: list[str]) -> None:
    _first(tmp_path, monkeypatch, capsys)
    text = _asked(capsys, _run(tmp_path, monkeypatch, capsys, warnings, EDITED))["pause_text"]
    assert QUESTION in text, text


@pytest.mark.parametrize(("only", "listed"), [(None, 0), ({"SREQ-0003"}, 0), (set(), 1)], ids=["every question is shown", "a round shows it", "a round that shows none"])
def test_a_gap_the_pause_shows_as_a_question_is_not_said_with_what_was_left_out(only: set[str] | None, listed: int) -> None:
    marker = {"warnings": [GAP, ASKED_OF_THE_LEFT_OUT], "artifacts": {"analytics_documentation": {"requirements": _rows(TEXT)}}}
    assert len(scope_pause._still_open(marker, [["SREQ-0003", "FR-03", "это не делаем", "вопрос"]], [], only)) == listed

