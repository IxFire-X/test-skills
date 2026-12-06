"""A password in a cell of a CSV of cases is replaced by ``<пароль>`` in all the package reads and writes, and the file is taken — not refused.
The user's word of 06.12: «менять значения ок».  What is no password of a cell (a signature of a token, a key, an address with a login) stays refused."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest

from tests.helpers_project import csv_project, csv_row
from tests.helpers_run import csv_scan
from tools import cases_import, pilot_state, secret_rules
from tools.cases_import import read_cases, refuse_secrets

V = "Qwerty123"  # invented
STEP, DATA, EXPECTED = (f"Test Script (Step-by-Step) - {name}" for name in ("Step", "Test Data", "Expected Result"))
HEADER = ["Key", "Name", "Objective", "Labels", STEP, DATA, EXPECTED]


def _csv(**cells: str) -> bytes:
    row = {"Key": "", "Name": "Вход", "Objective": "", "Labels": "", STEP: "Открыть форму", DATA: "—", EXPECTED: "Форма открыта",
           **{{"data": DATA, "step": STEP, "expected": EXPECTED}.get(name, name): text for name, text in cells.items()}}
    stream = io.StringIO(newline="")
    csv.writer(stream).writerows([HEADER, [row[name] for name in HEADER]])
    return stream.getvalue().encode("utf-8")


def _case(**cells: str) -> dict:
    return read_cases(_csv(**cells))[0]


def _data(text: str) -> str:
    return _case(data=text)["steps"][0]["test_data"]


def test_a_password_value_is_replaced_in_what_the_reader_gives() -> None:
    assert _data(f"логин anna пароль: {V}") == "логин anna пароль: <пароль>"


def test_the_whole_value_goes_not_its_head() -> None:
    assert _data("password: Qwerty123,abc!") == "password: <пароль>"


def test_a_quoted_value_goes_to_its_paired_quote() -> None:
    assert _data('password = "my S3cret pass"') == 'password = "<пароль>"'
    assert _data('{"password": "Ab1!x"}') == '{"password": "<пароль>"}'


def test_two_findings_of_a_cell_are_both_replaced() -> None:
    text = _data("password: Aa1!bb22 token: Cc3!dd44")
    assert text.count("<пароль>") == 2 and "Aa1" not in text and "Cc3" not in text


def test_a_value_only_the_rule_of_the_file_reads_is_replaced_too() -> None:
    assert "12345678" not in _data("Пароль — 12345678") and "qwertyuiop" not in _data('{"userPassword": "qwertyuiop"}')


def test_the_same_value_in_another_cell_goes_but_a_longer_word_stays() -> None:
    case = _case(data=f"password: {V}", expected=f"В ответе {V}, а не {V}4", Objective=f"Ввести {V}.")
    assert case["steps"][0]["expected"] == f"В ответе <пароль>, а не {V}4" and case["objective"] == "Ввести <пароль>."


def test_the_cells_of_the_check_are_replaced_and_the_key_is_not() -> None:
    case = _case(Labels=f"password: {V}", Name=f"Вход, пароль = {V}", Key="PRJ-T1")
    assert case["management"]["labels"] == ["password: <пароль>"] and case["title"] == "Вход, пароль = <пароль>" and case["key"] == "PRJ-T1"


def test_a_placeholder_of_the_user_and_a_parameter_of_zephyr_are_no_value() -> None:
    for text in ("password: <пароль>", "password: {user_password}", 'password = "{user_password}"'):
        assert _data(text) == text
        assert cases_import.hide_passwords(read_cases(_csv(data=text), hide=False))[1] == []


def test_a_second_replacement_changes_nothing() -> None:
    once, places, _values = cases_import.hide_passwords(read_cases(_csv(data=f"password: {V}", expected=f"Вернули {V}"), hide=False))
    again, more, _ = cases_import.hide_passwords(once)
    assert again == once and len(places) == 2 and more == []


def test_a_secret_that_is_no_password_of_a_cell_is_still_refused(tmp_path: Path) -> None:
    data = _csv(data="https://tester:Secr3t9@stand.local/login")
    with pytest.raises(cases_import.CasesImportError) as refused:
        refuse_secrets(tmp_path, "cases.csv", data, read_cases(data, hide=False))
    assert "url-credentials-v1" in str(refused.value) and "строка 2, колонка Test Data" in str(refused.value)


def test_the_replaced_csv_goes_back_in_as_it_is(tmp_path: Path) -> None:
    data = _csv(data="password: <пароль>")
    assert secret_rules.secret_rule(tmp_path / "cases.csv", data, "cases.csv") is None
    assert refuse_secrets(tmp_path, "cases.csv", data, read_cases(data, hide=False))[1] == ""


def test_the_sentence_names_the_count_and_the_first_five_places() -> None:
    places = [(4, "Step"), (7, "Test Data"), (9, "Objective")]
    assert cases_import.hidden_note(places) == ("Скрыто значений, похожих на пароль: 3 (строка 4, колонка Step; строка 7, колонка Test Data; "
                                                "строка 9, колонка Objective). В прогоне и в выпущенных кейсах на их месте стоит <пароль>; ваш файл CSV не изменён.")
    note = cases_import.hidden_note([(row, "Step") for row in range(2, 9)])
    assert "7 (" in note and "строка 6, колонка Step; и ещё 2)" in note and "строка 7" not in note


def _said(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


def test_a_scan_takes_a_csv_with_a_password_and_says_where_it_hid_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, scan = csv_scan(csv_project(tmp_path, csv_row(data=f"логин anna пароль: {V}")), monkeypatch)
    assert code == 0, scan
    assert any(line.startswith("Скрыто значений, похожих на пароль: 1 (строка 2, колонка Test Data)") for line in scan["warnings"]), scan["warnings"]
    assert V not in _said(scan)


def _holders(root: Path) -> list[str]:
    return [path.relative_to(root).as_posix() for path in sorted(root.rglob("*")) if path.is_file() and V.encode() in path.read_bytes()]


def test_the_style_samples_with_a_password_are_taken_and_the_value_reaches_no_file_of_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_first_run import _python_project
    from tests.test_scan_guard import _scan
    from tests.test_style_samples import SAMPLES_PATH, _with_style

    project = _python_project(tmp_path, runtime=False)
    _with_style(project)
    (project / SAMPLES_PATH).write_bytes(csv_row(data=f"логин anna пароль: {V}").encode("utf-8"))
    code, scan = _scan(project, monkeypatch)
    assert code == 0 and any("Скрыто значений" in line for line in scan["warnings"]), scan
    assert V not in _said(scan) and _holders(project / ".pilot-runs" / scan["run_id"]) == []


def test_the_reference_with_a_password_is_taken_and_the_value_reaches_no_file_of_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_first_run import _python_project
    from tests.test_scan_guard import _scan

    project = _python_project(tmp_path, runtime=False)
    (project / "services/api/docs/reference.csv").write_bytes(csv_row(data=f"логин anna пароль: {V}").encode("utf-8"))
    code, scan = _scan(project, monkeypatch, reference="services/api/docs/reference.csv")
    assert code == 0 and any("Скрыто значений" in line for line in scan["warnings"]), scan
    root = project / ".pilot-runs" / scan["run_id"]
    assert V not in _said(scan) and _holders(root) == [] and pilot_state.read_reference_cases(root, pilot_state.derive_state(root)["attempts"][-1]["attempt_id"])
