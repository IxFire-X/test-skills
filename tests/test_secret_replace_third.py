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
from tools.zephyr_csv import ZephyrCsvError, parse_zephyr_csv, require_human_csv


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


@pytest.mark.parametrize("secret", ["password: https://u:Secr3t9@stand.local", "password: hf_Qwerty123", "пароль: sk-Qwerty12345678901234"])
def test_the_refusal_of_a_signature_inside_a_hidden_value_names_the_row_and_the_column(tmp_path: Path, secret: str) -> None:
    data = _csv(data=secret)
    with pytest.raises(CasesImportError) as refused:
        cases_import.refuse_secrets(tmp_path, "cases.csv", data, read_cases(data, hide=False))
    assert "строка 2, колонка Test Data" in str(refused.value) and secret.split(" ", 1)[1] not in str(refused.value), str(refused.value)


def test_a_view_of_cases_that_hide_nothing_any_more_is_not_left_for_the_step_to_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.helpers_project import csv_row
    from tests.test_secret_replace_review import _prepare, _requirement_files

    project, root = _requirement_files(tmp_path, monkeypatch, f"password: {V}")
    assert _prepare(root, capsys)[0] == 0
    view = cases_import.cases_view(root)
    assert view.is_file()
    monkeypatch.setattr(cases_import, "run_csv", lambda _root, _attempt: ("cases/zephyr.csv", csv_row(data="—").encode("utf-8")))  # a child attempt: the CSV has no password now
    cases_import.write_cases_view(project, root)
    assert not view.exists() and cases_import.requirement_csv(project, root) == project / "cases" / "zephyr.csv"


def test_the_section_of_readme_names_what_the_second_review_found() -> None:
    """A token of a service as a password is refused, not hidden (a signature outranks a key); a short value stays in its own cell too; a value of six signs and more
    stuck to a letter or a digit is not found; a plain word that stood as the value under the word of a password is hidden as well."""
    root = Path(__file__).resolve().parents[1]
    text = (root / "README.md").read_text(encoding="utf-8").split("\n## Пароли в документах и кейсах\n", 1)[1].split("\n## ", 1)[0]
    flat = " ".join(text.split())
    for words in ("`password: hf_Qwerty123`", "в той же ячейке", "склеенное с буквой или цифрой", "«password: string»"):
        assert words in flat, words
