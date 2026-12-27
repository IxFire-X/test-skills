"""A load of the CSV of a run into Zephyr updates an old case by its Key, so a case the package hid a value in must not go into the CSV for the import as it
is: an unchanged one stays out (in Zephyr it stays as it was), a rewritten one is named for the human to look at before the load; the report names both by Key and row."""
from __future__ import annotations

import csv
import io
from pathlib import Path

from tests.test_zephyr_template import _rows, _template_bytes
from tools import cases_import
from tools.zephyr_csv import without_keys
from tools.zephyr_template_export import build_import_csv, read_template


def _imported(**verdicts: str) -> dict:
    """A skeleton of an import of three cases (rows 2, 4, 6; the first has a step of its own at row 3) with a value hidden at the places named below."""
    cases = [{"row": 2, "key": "PRJ-T1", "steps": [{"row": 2}, {"row": 3}]}, {"row": 4, "key": "PRJ-T2", "steps": [{"row": 4}]},
             {"row": 6, "key": "", "steps": [{"row": 6}]}, {"row": 8, "key": "PRJ-T4", "steps": [{"row": 8}]}]
    return {"cases": [{**case, **({"verdict": verdicts[case["key"]]} if case["key"] in verdicts else {})} for case in cases],
            "hidden": [{"row": 3, "column": "Test Data"}, {"row": 4, "column": "Objective"}, {"row": 6, "column": "Step"}]}


def test_the_cases_with_a_hidden_value_are_told_apart_by_what_the_import_would_do_to_them() -> None:
    found = cases_import.hidden_cases(_imported(**{"PRJ-T2": "rewrite"}))
    assert found == {"withheld": [{"key": "PRJ-T1", "row": 2}], "check": [{"key": "PRJ-T2", "row": 4}, {"key": "", "row": 6}]}  # a step row names its case; no Key: nothing to match
    assert cases_import.hidden_cases({"cases": _imported()["cases"]}) == {"withheld": [], "check": []} and cases_import.hidden_cases({}) == {"withheld": [], "check": []}


def test_the_report_names_the_withheld_and_the_rewritten_cases_by_key_and_row() -> None:
    lines = cases_import.report_lines(_imported(**{"PRJ-T2": "rewrite"}))
    text = "\n".join(lines)
    assert lines[0].startswith("Скрыто значений, похожих на пароль: 3 (") and "верните эти значения" in lines[0]
    assert "не положены" in lines[1] and "PRJ-T1 (строка 2)" in lines[1] and "PRJ-T4" not in text
    assert lines[2].startswith("Проверьте перед загрузкой") and "PRJ-T2 (строка 4), строка 6" in lines[2]
    assert cases_import.report_lines({"cases": _imported()["cases"]}) == []


def test_a_key_that_is_no_key_of_zephyr_is_named_by_its_row() -> None:
    imported = _imported()
    imported["cases"][0]["key"] = "my secret text"
    assert "my secret" not in "\n".join(cases_import.report_lines(imported)) and "строка 2" in "\n".join(cases_import.report_lines(imported))


STEP = "Test Script (Step-by-Step) - Step"


def _two_cases() -> tuple[dict, bytes]:
    """A bundle of two cases, the first with two steps (rows of the CSV: case, step, case), as the template export reads it."""
    out = io.StringIO(newline="")
    csv.writer(out, lineterminator=chr(13) + chr(10)).writerows([["Key", "Name", STEP], ["PRJ-T1", "Первый", "шаг 1"], ["", "", "шаг 2"], ["PRJ-T2", "Второй", "шаг 1"]])
    return {"test_cases": [{"case_id": "TC-1"}, {"case_id": "TC-2"}]}, out.getvalue().encode("utf-8-sig")


def test_a_withheld_case_is_not_in_the_csv_of_the_import_and_the_others_are(tmp_path: Path) -> None:
    document, bundle = _two_cases()
    (tmp_path / "stubs.csv").write_bytes(_template_bytes())
    template = read_template(tmp_path, "stubs.csv")
    whole = _rows(build_import_csv(bundle, document, template, automated_case_ids=set()))[1]
    kept = _rows(build_import_csv(bundle, document, template, automated_case_ids=set(), withheld={"PRJ-T1"}))[1]
    assert [row[0] for row in whole[1:]] == ["PRJ-T1", "", "PRJ-T2"] and [(row[0], row[2]) for row in kept[1:]] == [("PRJ-T2", "шаг 1")]  # its step row goes with it
    assert kept[0] == whole[0] and kept[1][1] == "Второй"
    assert build_import_csv(bundle, document, template, automated_case_ids=set(), withheld=set()) == build_import_csv(bundle, document, template, automated_case_ids=set())  # nothing withheld: the bytes of before


def test_an_obsolete_case_with_a_hidden_value_is_kept_out_of_the_import_but_not_called_unchanged() -> None:
    imported = _imported(**{"PRJ-T1": "obsolete"})
    assert [case for case in cases_import.hidden_cases(imported)["withheld"] if case.get("obsolete")] == [{"key": "PRJ-T1", "row": 2, "obsolete": True}]  # out of the CSV: a load would write the hidden value over the real one
    lines = cases_import.report_lines(imported)
    text = "\n".join(lines)
    assert not any("неизменённые" in line and "PRJ-T1" in line for line in lines)  # its label «устарел» is the change that does not reach Zephyr
    assert any("устарел" in line and "PRJ-T1 (строка 2)" in line and "вручную" in line for line in lines), text


def test_a_case_that_stays_in_zephyr_has_no_rows_and_the_next_keeps_its_own_fields(tmp_path: Path) -> None:  # № 198
    document, bundle = _two_cases()
    document["test_cases"] = [{**case, "management": {"external_keys": {"zephyr_scale": key}}} for case, key in zip(document["test_cases"], ["PRJ-T1", "PRJ-T2"])]
    (tmp_path / "stubs.csv").write_bytes(_template_bytes())
    template = read_template(tmp_path, "stubs.csv")
    whole = _rows(build_import_csv(bundle, document, template, automated_case_ids={"TC-2"}))[1]
    made = _rows(build_import_csv(without_keys(bundle, {"PRJ-T1"}), document, template, automated_case_ids={"TC-2"}))[1]
    assert made == [whole[0], whole[3]]  # the header and the row of the second case, its «Автоматизирован» its own
