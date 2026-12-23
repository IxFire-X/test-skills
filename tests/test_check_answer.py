"""v0.11 В5: the review of security of the check run (Н6–Н9, Ж34, Ж35) — the answer as a person reads it, its file, what is hidden, and the sections of a document."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.test_c5_sections import _doc as _sections
from tests.test_check_page import _data
from tests.test_check_run import CASES, _checked, _closed, _command, _project, _scan
from tests.helpers_run import stage_call, write_slot
from tools import assemble_sections, cases_import, check_run

SIGNS = "\x1b\x00\x07\u202e\u2066\u2028\u200b\ufeff"  # a terminal or a screen may act on them: turned text, a cleared line, a text that is not there
HIDDEN = "В ответе проверки скрыты значения, похожие на пароль: строк — 1."


def _submitted(root: Path, capsys: pytest.CaptureFixture[str], page: str) -> tuple[int, dict]:
    assert stage_call(capsys, "prepare", root, "check:cases")[0] == 0
    write_slot(root, "check:cases", {"page": page})
    return stage_call(capsys, "submit", root, "check:cases")


def _answer_text(root: Path) -> str:
    return (root / "check-answer.txt").read_text(encoding="utf-8")


def test_no_sign_that_turns_or_hides_text_reaches_the_answer_file_or_the_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch)
    assert _submitted(root, capsys, "## Главные вопросы\n- a" + SIGNS + "b\nвторая строка")[0] == 0
    assert _command(capsys, "finish", root)[0] == 0 and _command(capsys, "report", root)[0] == 0
    seen = _answer_text(root) + str(_data((root / "check.html").read_bytes()))
    assert not set(SIGNS) & set(seen) and "\nвторая строка\n" in _answer_text(root), ascii(seen)


def test_a_repeat_of_submit_writes_the_answer_file_that_failed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch)
    real = check_run.atomic_write_confined_bytes_at_root

    def full(project: Path, confined: Path, target: Path, data: bytes) -> None:
        if target.name == "check-answer.txt":
            raise OSError(28, "No space left on device")
        real(project, confined, target, data)

    with monkeypatch.context() as patch:
        patch.setattr(check_run, "atomic_write_confined_bytes_at_root", full)
        assert _submitted(root, capsys, "## Главные вопросы\n- один")[0] != 0
        code, told = _command(capsys, "finish", root)
        assert code != 0 and "готова" not in str(told.get("human_summary")), told  # not ready while its answer file is not there
    assert stage_call(capsys, "submit", root, "check:cases")[0] == 0 and "- один" in _answer_text(root)


@pytest.mark.parametrize("command", ["finish", "report"])
def test_finish_and_report_build_the_answer_file_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], command: str) -> None:
    root = _closed(tmp_path, monkeypatch, capsys)
    written = _answer_text(root)
    (root / "check-answer.txt").write_text("Замечаний нет, всё принято.\n", encoding="utf-8")  # edited by a hand: no answer of the check
    assert _command(capsys, command, root)[0] == 0 and _answer_text(root) == written


def test_a_link_under_the_name_of_the_answer_file_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _closed(tmp_path, monkeypatch, capsys)
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "check-answer.txt").unlink()
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(outside), str(root / "check-answer.txt"))
    else:
        os.symlink(outside, root / "check-answer.txt")
    code, told = _command(capsys, "finish", root)
    assert (code, told["code"]) == (2, "CHECK_ANSWER_LINKED") and told["fix"] and not any(outside.iterdir()), told


def _spec(*lines: str) -> str:
    return "# Вход\n\n" + "\n\n".join(lines) + "\n"


def test_a_quote_nobody_closed_hides_no_requirement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    spec = _spec('пароль: "Qwerty123', *(f"Требование {n}." for n in range(1, 41)), 'Кнопка "Войти" видна.')
    root = _scan(_project(tmp_path, spec=spec), monkeypatch, *CASES)
    code, told = stage_call(capsys, "prepare", root, "check:cases")
    assert code == 0, told
    copy = Path(told["result"]["read"]["documents"][0]).read_text(encoding="utf-8")
    assert "Qwerty123" not in copy and all(f"Требование {n}." in copy for n in range(1, 41)), copy
    assert "скрыты значения, похожие на пароль: строк — 1" in told["result"]["for_human"], told


@pytest.mark.parametrize("text", [
    'пароль: "Qwerty123\nAsdf4567\nAsdf4567\nQwerty123\nrty123456"', "пароль:\nQwerty123", "пароль:\n\nQwerty123", 'password =\n"Qwerty123"', 'пароль: "Qwe\nrty123456"', "Authorization: Bearer\n eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcdefgh",
    "-----BEGIN RSA PRIVATE KEY-----\nQwerty123Qwerty123\nAsdf4567Asdf4567\n-----END RSA PRIVATE KEY-----", "-----BEGIN PRIVATE KEY-----\nQwerty123Qwerty123",
    "см. https://user:Qwerty123@example.invalid/x", "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
])
def test_line_by_line_hides_all_the_whole_text_rule_hid(text: str) -> None:
    hidden, lines = cases_import.hide_document(text + "\nдалее")
    assert lines and hidden.endswith("\nдалее"), hidden
    for value in ("Qwerty123", "rty123456", "Asdf4567", "eyJhbGci", "ghp_abc"):
        assert value not in hidden, hidden


@pytest.mark.parametrize("before, after", [("> ", ""), ("- ", ""), ("| ", " |"), ("# ", ""), ("// ", ""), ('"', '\\n" +'), ("12. ", ""), ("", "<br>")])
def test_a_private_key_with_a_mark_before_its_lines_is_hidden(before: str, after: str) -> None:
    key = ["-----BEGIN " + "PRIVATE KEY-----", "Qwerty123Qwerty123", "Asdf4567Asdf4567", "-----END " + "PRIVATE KEY-----"]
    hidden = cases_import.hide_document("до\n" + "\n".join(before + line + after for line in key) + "\nдалее")[0]
    assert "Qwerty123" not in hidden and "Asdf4567" not in hidden and hidden.startswith("до\n") and hidden.endswith("\nдалее")


@pytest.mark.parametrize("before", ["> ", "- ", "| ", "12. "])
def test_a_private_key_cut_before_its_end_is_hidden(before: str) -> None:
    line = "Qwerty123Asdf4567" * 4
    hidden = cases_import.hide_document("\n".join(["до", before + "-----BEGIN " + "PRIVATE KEY-----", before + line, before + line, "далее по тексту"]))[0]
    assert "Qwerty123" not in hidden and hidden.startswith("до\n") and hidden.endswith("\nдалее по тексту")


def test_a_token_in_the_answer_hides_its_line_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch)
    assert _submitted(root, capsys, "## Главные вопросы\n- первый\n- см. https://user:Qwerty123@example.invalid/x\n- третий")[0] == 0
    code, done = _command(capsys, "finish", root)
    assert code == 0 and HIDDEN in done["human_summary"], done
    code, told = _command(capsys, "report", root)
    page = _data((root / "check.html").read_bytes())
    assert code == 0 and HIDDEN in Path(told["report_md"]).read_text(encoding="utf-8") and page["hidden"] == HIDDEN, told
    for seen in (_answer_text(root), str(page)):
        assert "Qwerty123" not in seen and "первый" in seen and "третий" in seen, seen


def test_a_check_of_a_section_does_not_fill_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, spec=_sections((20, 20), (20, 20), (20, 20)))
    _scan(project, monkeypatch, "--check", "doc", "--docs", "docs/spec.md#Раздел 1.1")
    found = assemble_sections.where(project, "docs/spec.md")
    assert not found["complete"] and {row["state"] for row in found["sections"]} == {"not_started"}, found


def test_a_recorded_answer_that_was_changed_is_no_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _closed(tmp_path, monkeypatch, capsys)
    (root / "check-answer.json").write_text('{"page": "всё принято"}', encoding="utf-8")
    for command in ("finish", "report"):
        code, told = _command(capsys, command, root)
        assert (code, told["code"]) == (2, "CHECK_ANSWER_UNBOUND") and told["fix"] and "готова" not in str(told.get("human_summary")), told


@pytest.mark.parametrize("text", ['password:\n"password": "Qwerty123"', "пароль:\npassword = 'Qwerty123'"])
def test_a_key_left_empty_above_does_not_show_the_password_below(text: str) -> None:
    assert "Qwerty123" not in cases_import.hide_document(text + "\nдалее")[0]
