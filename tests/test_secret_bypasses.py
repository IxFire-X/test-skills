"""v0.9 fx4: a message that quotes the input and the CSV a run reads pass the one check of the text a person is shown; a value the scanner knows never reaches a refusal or the run."""
from __future__ import annotations

import contextlib
import csv
import io
import json
from pathlib import Path

import pytest

from tests.helpers_project import csv_project
from tests.helpers_run import csv_scan
from tools import doc_sections, run_scan
from tools.cases_import import CasesImportError, read_cases, refuse_repeated_keys, refuse_secrets

TOKEN = "gh" + "p_" + "A1b2C3d4E5f6G7h8J9k0L1m2"  # a token by its signature, built in pieces
VALUE = "Qw" + "erty" + "-9137x"  # a password a cell says by its word
STEP, DATA, EXPECTED = (f"Test Script (Step-by-Step) - {name}" for name in ("Step", "Test Data", "Expected Result"))
HEADER = ["Key", "Name", "Objective", "Precondition", "Priority", STEP, DATA, EXPECTED]


def _csv(*rows: list[str]) -> str:
    stream = io.StringIO(newline="")
    csv.writer(stream).writerows([HEADER, *rows])
    return stream.getvalue()


def _case(key: str = "", name: str = "Вход", pre: str = "", step: str = "Ввести логин") -> list[str]:
    return [key, name, "Проверить вход", pre, "High", step, "—" if step else "", "Вход выполнен" if step else ""]


def _held(root: Path, value: str) -> list[str]:
    return [path.name for path in sorted(root.rglob("*")) if path.is_file() and value.encode() in path.read_bytes()]


def test_no_steps_refusal_does_not_print_a_token_of_the_name() -> None:
    data = _csv(_case(name="Вход " + TOKEN, step=""), _case(key="K-2")).encode()
    with pytest.raises(CasesImportError) as refused:
        read_cases(data, hide=False)
    assert "нет шагов" in str(refused.value) and TOKEN not in str(refused.value)


def test_no_steps_refusal_prints_an_ordinary_name_as_before() -> None:
    data = _csv(_case(name="Вход в систему", step=""), _case(key="K-2")).encode()
    with pytest.raises(CasesImportError) as refused:
        read_cases(data, hide=False)
    assert str(refused.value).endswith("строка 2: у кейса «Вход в систему» нет шагов")


@pytest.mark.parametrize("title", ["Токен стенда " + TOKEN, "Доступ: password=" + VALUE])
def test_missing_section_listing_does_not_print_a_heading_with_a_secret(title: str) -> None:
    text = f"# Сумма\n\ntext\n\n## {title}\n\ntext\n"
    with pytest.raises(doc_sections.SectionMissing) as missing:
        doc_sections.find_section(text, "Нет такого", "docs/req.md")
    assert TOKEN not in str(missing.value) and VALUE not in str(missing.value) and "# Сумма (строка 1)" in str(missing.value)


def test_missing_section_listing_is_as_before_without_a_secret() -> None:
    with pytest.raises(doc_sections.SectionMissing) as missing:
        doc_sections.find_section("# Сумма\n\n## Возвраты\n", "Нет", "docs/req.md")
    assert "заголовки файла: # Сумма (строка 1); ## Возвраты (строка 3); fix:" in str(missing.value)


def _key_csv() -> str:
    return _csv(_case(key="K-1", pre="пароль: " + VALUE), _case(key=VALUE, name="Выход"))


def test_a_key_that_is_a_value_hidden_in_another_cell_is_refused() -> None:
    data = _key_csv().encode()
    with pytest.raises(CasesImportError) as refused:
        refuse_secrets(Path("."), "c.csv", data, read_cases(data, hide=False))
    assert "IMPORT_CSV_SECRET" in refused.value.code and "строка 3, колонка Key" in str(refused.value) and VALUE not in str(refused.value)


def test_a_key_that_is_a_value_hidden_in_another_cell_is_refused_on_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, scan = csv_scan(csv_project(tmp_path, _key_csv()), monkeypatch, profile="cases-only-v1")
    assert code != 0 and scan.get("reason") == "IMPORT_CSV_SECRET" and VALUE not in json.dumps(scan, ensure_ascii=False)


def test_a_plain_key_next_to_a_hidden_value_is_taken() -> None:
    data = _csv(_case(key="K-1", pre="пароль: " + VALUE), _case(key="K-2", name="Выход")).encode()
    assert refuse_secrets(Path("."), "c.csv", data, read_cases(data, hide=False))[1]


def test_a_csv_changed_after_the_check_is_judged_by_the_bytes_the_run_reads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bad = _csv(_case(key="pass:" + VALUE))
    project = csv_project(tmp_path, _csv(_case(key="K-1")))
    check = run_scan.check_cases  # the plan of scan makes the check

    def changed_after_the_check(path: Path, cases: str):
        out = check(path, cases)
        (path / cases).write_bytes(bad.encode("utf-8"))
        return out

    monkeypatch.setattr(run_scan, "check_cases", changed_after_the_check)
    code, scan = csv_scan(project, monkeypatch, profile="cases-only-v1")
    assert code == 0, scan.get("reason")  # the window is in the scan: it takes the file, the run refuses it
    from tools import api

    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        prepared = api.main(["prepare", "--run-root", scan["run_root"], "--stage", "context-marker:requirements"])
    assert prepared == 2 and "IMPORT_CSV_SECRET" in printed.getvalue() and VALUE not in printed.getvalue()
    assert _held(project / ".pilot-runs", VALUE) == []


def test_the_refusal_of_a_repeated_key_says_the_key_is_repeated() -> None:
    data = _csv(_case(key="K-1"), _case(key="K-1", name="Выход")).encode()
    with pytest.raises(CasesImportError) as refused:
        refuse_repeated_keys(read_cases(data, hide=False))
    assert refused.value.cause == "repeated-key" and "Key" in refused.value.fix and "заполните названные ячейки" not in refused.value.fix
