"""C12 round 5, after the live runs: a pause that has no questions does not say it has, and a call that asks nothing says there is no stop (items 2 and 3 of ``c12-round5``)."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_c12_pause import ASK, EDITED, GAP, _run
from tests.test_c12_pause_text import _prepare
from tools import pause_text

READY = "Разметка готова: посмотрите, что взято в требования."
NO_STOP = "Остановки нет: дальше — план."


# ---- 2: a pause without questions --------------------------------------------------------------------------------------------------------------------

def test_a_pause_without_questions_does_not_open_with_questions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _prepare(capsys, _run(tmp_path, monkeypatch, capsys, [], pause=True))["pause_text"].splitlines()
    assert lines[0] == READY and "есть вопросы к документу" not in "\n".join(lines)
    assert lines[1] == "Остановка: вы попросили сначала показать разметку." and lines[-1].startswith("Вопросов к документу нет")


def test_a_pause_with_questions_keeps_its_first_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    text = _prepare(capsys, _run(tmp_path, monkeypatch, capsys, [ASK], pause=True))["pause_text"]
    assert text.splitlines()[0] == "Прежде чем писать кейсы, есть вопросы к документу." and "Вопросов к документу нет" not in text


# ---- 3: a call that asks nothing -----------------------------------------------------------------------------------------------------------------------

def test_the_text_has_no_empty_stop_line() -> None:
    item = {"n": 1, "kind": "question", "group": "другое", "requirement": "SREQ-0001", "path": None, "line": None, "last_line": None, "quote": None, "unclear": "", "ask": "что?",
            "insert_after": None, "after_block": False, "phrase": ""}
    assert "Остановка" not in pause_text.render([item], [], None, 0)


def test_prepare_scope_with_no_reason_says_there_is_no_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, [ASK])  # a question that stops nothing
    result = _prepare(capsys, root)
    assert result["stop"] is False and result["pause_reasons"] == [] and result["pause_text"] == NO_STOP
    assert "Остановка" not in result["pause_text"] and "pause_items" not in result  # nothing to answer
    assert "answer_slot" in result and result.get("waiting_for") != "human" and result.get("state") != "scope_pause"  # the slot stays: the human may still exclude requirements
    assert result["next"] == {"verb": "prepare", "stage": "plan"} and not (root / "questions-for-analyst.md").exists()  # the next step is the plan; no draft is written for a call that asks nothing


def test_prepare_scope_of_a_run_that_goes_on_without_a_stop_says_so_and_names_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, [GAP], no_pause=True)  # a gap, and the human began without a stop
    result = _prepare(capsys, root)
    assert result["stop"] is False and result["pause_text"] == NO_STOP + " Вопросы к документу — в questions-for-analyst.md."
    assert result["pause_reasons"] and result.get("waiting_for") != "human" and result.get("state") != "scope_pause" and (root / "questions-for-analyst.md").is_file()


def test_prepare_scope_of_a_run_the_round_lifted_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    result = _prepare(capsys, _run(tmp_path, monkeypatch, capsys, [GAP], EDITED))
    assert result["stop"] is False and result["pause_text"].startswith(NO_STOP) and result.get("waiting_for") != "human" and result.get("state") != "scope_pause"


def test_prepare_scope_of_a_stopped_run_still_asks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    result = _prepare(capsys, _run(tmp_path, monkeypatch, capsys, [GAP]))
    assert "stop" not in result and result["pause_text"].splitlines()[1].startswith("Остановка: ") and result["waiting_for"] == "human" and "answer_slot" in result
