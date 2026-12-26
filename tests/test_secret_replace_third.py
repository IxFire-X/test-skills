"""What the second review of the replacement of a password in a cell of a CSV of cases found (``Security/security-review-test-skills-8dae5038.md``,
``handoff/v09/code-review-8dae5038.md``): the errors of the reader name a place and never a cell; a check that costs what the file holds, not what its
values multiply to; the refusal of a signature inside a hidden value names the cell; a view of cases that no longer stands for the CSV is not read."""
from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest

from tests.test_secret_replace import DATA, EXPECTED, STEP, V, _csv
from tools import cases_import
from tools.cases_import import CasesImportError, read_cases
from tools.zephyr_csv import ZephyrCsvError, require_human_csv
from tools.cases_import import parse_zephyr_csv


def _human(data: bytes) -> None:
    require_human_csv(parse_zephyr_csv(data))


def _rows(header: list[str], *rows: list[str]) -> bytes:
    stream = io.StringIO(newline="")
    csv.writer(stream).writerows([header, *rows])
    return stream.getvalue().encode("utf-8")


def _said(call, data: bytes) -> str:
    with pytest.raises((ZephyrCsvError, CasesImportError)) as refused:
        call(data)
    return str(refused.value)


@pytest.mark.parametrize("call", [parse_zephyr_csv, read_cases])
def test_a_wrong_priority_is_named_by_its_row_and_column_and_never_printed(call) -> None:
    data = _rows(["Name", "Priority", STEP, DATA, EXPECTED], ["Вход", f"password: {V}", "Открыть", "—", "Готово"])
    said = _said(call, data)
    assert V not in said and "password" not in said and "строка 2" in said and "Priority" in said, said


@pytest.mark.parametrize("call", [_human, read_cases])
def test_a_line_of_the_v4_export_is_named_by_its_row_and_never_printed(call) -> None:
    line = f"HTTP: POST /login?password={V}; базовый URL: https://stand.local"
    data = _rows(["Name", STEP, DATA, EXPECTED], ["Вход", "Открыть", line, "Готово"])
    said = _said(call, data)
    assert V not in said and "/login" not in said and "строка 2" in said and "v4" in said, said


@pytest.mark.parametrize("call", [parse_zephyr_csv, read_cases])
@pytest.mark.parametrize("token", ["hf_Qwerty123", "ghp_" + "a1B2c3D4e5" * 4, "sk-Qwerty12345678901234"])
def test_a_header_that_is_a_token_of_a_service_is_not_printed(call, token: str) -> None:
    """Red on 47282d26 (security review of de6581fb, note 3): the name of an unknown column went through the rules of «key — value» only, and a token stood in the error as it was."""
    data = _rows(["Name", STEP, DATA, EXPECTED, token], ["Вход", "Открыть", "—", "Готово", "x"])
    said = _said(call, data)
    assert token not in said and "незнакомые колонки" in said, said


@pytest.mark.parametrize("call", [parse_zephyr_csv, read_cases])
def test_a_header_that_is_a_row_of_data_is_printed_with_the_password_in_it_hidden(call) -> None:
    data = _rows(["Вход", f"password: {V}", STEP, DATA, EXPECTED], ["Вход", "x", "Открыть", "—", "Готово"])
    said = _said(call, data)
    assert V not in said and "password: <пароль>" in said and "колонк" in said, said


def test_a_wrong_priority_is_not_printed_by_a_scan_either(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers_project import HEADER, csv_project
    from tests.helpers_run import csv_scan

    text = HEADER + "\r\n" + f"Вход,Проверить,,password: {V},Открыть,—,Готово\r\n"
    code, scan = csv_scan(csv_project(tmp_path, text), monkeypatch)
    assert code != 0 and V not in str(scan), scan


def test_the_tree_of_values_reads_what_the_flat_row_of_them_reads() -> None:
    import random
    import re

    rnd = random.Random(7)
    for _ in range(300):
        values = {"".join(rnd.choice("abc1") for _ in range(rnd.randint(1, 6))) for _ in range(rnd.randint(1, 12))}
        text = "".join(rnd.choice("abc1 ") for _ in range(rnd.randint(0, 60)))
        flat = "|".join(map(re.escape, sorted(values, key=len, reverse=True)))
        for frame in ("%s", r"(?<![^\W_])(?:%s)(?![^\W_])"):  # as a value is looked for elsewhere in the file, and as it is cut out of the raw text
            assert re.sub(frame % cases_import._alternation(values), "#", text) == re.sub(frame % flat, "#", text), (values, text)


def test_the_tree_of_values_nested_in_each_other_dozens_deep_is_a_flat_row_not_a_traceback() -> None:
    import re

    values = ["a" * size for size in range(6, 600)]
    assert re.sub(cases_import._alternation(values), "#", "xx " + "a" * 599 + " yy") == "xx # yy"


def test_the_tree_of_values_with_a_deep_chain_among_others_reads_what_the_flat_row_of_them_reads() -> None:
    """Green before and after: a chain of values nested in each other (the length of a password at its edge) among many others — what the expression finds is the flat row's."""
    import random
    import re

    rnd = random.Random(11)
    for _ in range(60):
        chain = ["Qw" + "x" * size for size in range(rnd.randint(30, 120))]
        others = ["".join(rnd.choice("abQwx12") for _ in range(rnd.randint(2, 9))) for _ in range(rnd.randint(0, 40))]
        values = set(chain[rnd.randint(0, 20):] + others)
        text = " ".join(rnd.choice(chain + others + ["Qw", "xx", "zz"]) + rnd.choice(["", " ", "x", "1"]) for _ in range(80))
        flat = "|".join(map(re.escape, sorted(values, key=len, reverse=True)))
        for frame in ("%s", r"(?<![^\W_])(?:%s)(?![^\W_])"):
            assert re.sub(frame % cases_import._alternation(values), "#", text) == re.sub(frame % flat, "#", text), (sorted(values, key=len)[:3], text)


def test_a_value_that_is_the_word_of_the_placeholder_is_not_looked_for_inside_the_placeholder() -> None:
    """Red on 54e915f7 (security review of de6581fb, note 6): the value «пароль» after the word «пароль» was a value of six signs, and the second pass and the output step
    replaced the word inside the ``<пароль>`` they had just put there: ``<<пароль>>`` and, in the lines the package quotes, ``<<<пароль>>>``."""
    data = _rows(["Name", STEP, DATA, EXPECTED], ["Вход", "Открыть", "пароль: пароль", "Ввести пароль и войти"])
    hidden = cases_import.hide_passwords(read_cases(data, hide=False))[0]
    step = hidden[0]["steps"][0]
    assert step["test_data"] == "пароль: <пароль>" and step["expected"] == "Ввести пароль и войти", step
    assert b"<<" not in cases_import.hidden_bytes(data)


@pytest.mark.parametrize("secret", ["password: https://u:Secr3t9@stand.local", "password: hf_Qwerty123", "пароль: sk-Qwerty12345678901234"])
def test_the_refusal_of_a_signature_inside_a_hidden_value_names_the_row_and_the_column(tmp_path: Path, secret: str) -> None:
    data = _csv(data=secret)
    with pytest.raises(CasesImportError) as refused:
        cases_import.refuse_secrets(tmp_path, "cases.csv", data, read_cases(data, hide=False))
    assert "строка 2, колонка Test Data" in str(refused.value) and secret.split(" ", 1)[1] not in str(refused.value), str(refused.value)


def test_a_view_of_the_cases_of_a_child_attempt_is_written_again_from_its_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.helpers_project import csv_row
    from tests.test_secret_replace_review import _prepare, _requirement_files

    project, root = _requirement_files(tmp_path, monkeypatch, f"password: {V}")
    assert _prepare(root, capsys)[0] == 0
    view = cases_import.cases_view(root)
    assert view.is_file() and "password: <пароль>" in view.read_text(encoding="utf-8")
    monkeypatch.setattr(cases_import, "run_csv", lambda _root, _attempt: ("cases/zephyr.csv", csv_row(data="—").encode("utf-8")))  # a child attempt: the CSV has no password now
    cases_import.write_cases_view(project, root)
    assert view.is_file() and "password: <пароль>" not in view.read_text(encoding="utf-8") and cases_import.requirement_csv(project, root) == view  # v0.10: the view stands for the new bytes, never the file of the user


def test_the_section_of_readme_names_what_the_second_review_found() -> None:
    """A token of a service as a password is refused, not hidden (a signature outranks a key); a short value stays in its own cell too; a value of six signs and more
    stuck to a letter or a digit is not found; a plain word that stood as the value under the word of a password is hidden as well."""
    root = Path(__file__).resolve().parents[1]
    text = (root / "README.md").read_text(encoding="utf-8").split("\n## Пароли в документах и кейсах\n", 1)[1].split("\n## ", 1)[0]
    flat = " ".join(text.split())
    for words in ("`password: hf_Qwerty123`", "в той же ячейке", "склеенное с буквой или цифрой", "«password: string»"):
        assert words in flat, words


def test_the_section_of_readme_names_what_the_third_round_of_the_reviews_left_over() -> None:
    """The forms the package does not read (a key with a prefix after «is» and in a row of a table, a key with asterisks after it), a value with a delimiter in it torn across the
    border of two cells where the package does not read, the value of a list cell read up to a comma, the name of an unknown column printed in an error (reviews of de6581fb and 54e915f7)."""
    root = Path(__file__).resolve().parents[1]
    text = (root / "README.md").read_text(encoding="utf-8").split("\n## Пароли в документах и кейсах\n", 1)[1].split("\n## ", 1)[0]
    flat = " ".join(text.split())
    for words in ("после «is» и в строке таблицы", "`userPassword is Qwerty7777`", "`| userPassword | Qwerty7777 |`", "`password** Qwerty7777`",
                  "в колонках-списках", "до запятой", "имя незнакомой колонки", "голое значение без ключа"):
        assert words in flat, words
    for words in ("делит его на две ячейки", "`Qw,ab12!x`", "которую пакет цитирует"):  # v0.10: no line of the CSV is quoted, so no value of an unread column stays in a quote
        assert words not in flat, words
    assert "оно остаётся в вашем файле CSV, но в кейсы, модели и `requirements.md` из CSV, названного в `--cases`, не попадает" in flat


# ---- the rule of «key — value» judges the raw text: a value hidden in one cell must not blind it to a password under its key in a column the reader does not take ----

REAL = "Qwerty7777"  # invented: a real password written under its key where the reader takes no cell
PLAIN, BDD = "Test Script (Plain Text)", "Test Script (BDD)"


def _blocker(hidden: str, placement: str) -> bytes:
    """Row 2: a value the reader hides (``hidden``, itself a part of the key «password»); the real password under that key in a column outside the reader."""
    from tools.zephyr_csv import REQUEST_HEAD

    data = f"пароль: {hidden}"
    if placement == "curl":  # the block of a request after the head: the reader cuts it off the cell
        data += f"\n\n{REQUEST_HEAD}\ncurl -X POST https://stand.local/login -d password={REAL}"
    header = ["Name", STEP, DATA, EXPECTED, *([PLAIN] if placement == "plain" else [BDD] if placement == "bdd" else [])]
    first = ["Вход", "Открыть", data, "Готово", *([""] if placement in ("plain", "bdd") else [])]
    return _rows(header, first, *([["", "", "", "", f"password={REAL}" if placement == "plain" else f"password: {REAL}"]] if placement in ("plain", "bdd") else []))


def _findings(data: bytes) -> list[str]:
    """What the rules of «key — value» read in the raw cells of every column of the CSV, the columns the reader leaves out as well: one value for each finding."""
    from tools import secret_rules
    from tools.zephyr_csv import detect_delimiter

    text = data.decode("utf-8-sig")
    cells = [cell for record in csv.reader(io.StringIO(text, newline=""), delimiter=detect_delimiter(text)) for cell in record]
    return [cell[start:end] for cell in cells for start, end in sorted(set(secret_rules.assigned_spans(cell)))]  # the rules read one place more than once


def _leaks(data: bytes) -> list[str]:
    """The values of ``_findings`` the bytes the lines of the CSV are quoted from (``hidden_bytes``) still hold where they stood: a replacement takes out each finding
    where it stands, so the text holds as many places of a value as the raw text, less the findings that had it.  (By place and not by the string alone: a word of a
    text may be the same as a value.)"""
    from collections import Counter

    raw, taken = data.decode("utf-8-sig"), cases_import.hidden_bytes(data).decode("utf-8-sig")
    return sorted(value for value, found in Counter(_findings(data)).items() if taken.count(value) > raw.count(value) - found)


@pytest.mark.parametrize("placement", ["plain", "bdd", "curl"])
@pytest.mark.parametrize("hidden", ["password", "pass", "word", "s"])
def test_a_value_hidden_in_one_cell_does_not_hide_the_key_of_a_real_password_from_the_rule_of_the_file(tmp_path: Path, hidden: str, placement: str) -> None:
    data = _blocker(hidden, placement)
    assert REAL in _findings(data)  # the oracle sees the real password
    try:
        cases_import.refuse_secrets(tmp_path, "cases.csv", data, read_cases(data, hide=False))
    except CasesImportError as refused:
        assert refused.code == "IMPORT_CSV_SECRET" and REAL not in str(refused)
    else:
        pytest.fail(f"the CSV with a real password under a key in {placement} is taken (a value «{hidden}» hidden elsewhere); it reaches the bytes of the lines: {_leaks(data)}")


@pytest.mark.parametrize("placement", ["plain", "bdd", "curl"])
def test_the_csv_of_the_review_is_refused_on_every_path_and_the_password_reaches_no_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, placement: str) -> None:
    from tests.test_secret_replace_review import _refused_on_every_path

    _refused_on_every_path(tmp_path, monkeypatch, _blocker("password", placement).decode("utf-8"), REAL, "token-assignment-v1")


@pytest.mark.parametrize("hidden", ["password", "pass", "word", "s", "Qwerty123", "Ab1!xyzw"])
@pytest.mark.parametrize("placement", ["plain", "bdd", "curl"])
def test_a_csv_the_check_takes_carries_no_value_of_the_rule_of_the_file_into_what_goes_on(tmp_path: Path, hidden: str, placement: str) -> None:
    data = _blocker(hidden, placement)
    try:
        cases_import.refuse_secrets(tmp_path, "cases.csv", data, read_cases(data, hide=False))
    except CasesImportError:
        return
    assert _leaks(data) == []
