"""v0.10, C3: what goes on from the cases — to the model, to the folder of the run, to a CSV — is read by one reader of passwords."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_secret_replace import V
from tests.test_zephyr_template import TEMPLATE_ROW, _cases_only_run, _published, _rows, _template_bytes

SAID = f"password: {V}"
HIDDEN = "password: <пароль>"  # the value is replaced, the key stays: what the package does with a cell of a CSV


def test_a_password_in_a_template_value_is_hidden_in_the_import_csv(tmp_path: Path) -> None:
    from tools.zephyr_template_export import build_import_csv, read_template

    document, bundle_csv = _published(tmp_path)
    (tmp_path / "stubs.csv").write_bytes(_template_bytes(row=[*TEMPLATE_ROW[:-1], SAID]))
    data = build_import_csv(bundle_csv.read_bytes(), document, read_template(tmp_path, "stubs.csv"), automated_case_ids=set())
    _delimiter, rows = _rows(data)
    assert V.encode() not in data and dict(zip(rows[0], rows[1]))["Story Points"] == HIDDEN


def test_a_password_in_a_template_column_name_is_hidden_in_the_import_csv(tmp_path: Path) -> None:
    from tools.zephyr_template_export import build_import_csv, read_template

    document, bundle_csv = _published(tmp_path)
    (tmp_path / "stubs.csv").write_bytes(_template_bytes().replace(b"Story Points", SAID.encode()))
    data = build_import_csv(bundle_csv.read_bytes(), document, read_template(tmp_path, "stubs.csv"), automated_case_ids=set())
    _delimiter, rows = _rows(data)
    assert V.encode() not in data and rows[0][-1] == HIDDEN


def test_a_password_in_a_template_column_name_is_not_printed_or_recorded(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools.zephyr_template_export import export_import_csv

    project, run_root, bundle_csv = _cases_only_run(tmp_path, capsys)
    (project / "zephyr" / "stubs.csv").write_bytes(_template_bytes().replace(b"Story Points", SAID.encode()))
    result = export_import_csv(project, run_root.name, bundle_csv)
    assert V not in json.dumps(result, ensure_ascii=False) and V not in (run_root / "zephyr-import.json").read_text(encoding="utf-8")
    assert result["columns_added"] == [HIDDEN]
