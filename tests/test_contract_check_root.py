"""``contract_check --root`` of a folder that is not this package answers in words, not with a key or a type of the Python error."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tools import contract_check

ROOT = Path(__file__).resolve().parents[1]


def _answer(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, list[str]]:
    code = contract_check.main(["--root", str(root)])
    return code, json.loads(capsys.readouterr().out)["errors"]


def _foreign(tmp_path: Path, contract_text: str | None) -> Path:
    (tmp_path / "schemas").mkdir()
    shutil.copy(ROOT / "schemas" / "pipeline.schema.json", tmp_path / "schemas" / "pipeline.schema.json")
    if contract_text is not None:
        (tmp_path / "contracts").mkdir()
        (tmp_path / "contracts" / "pipeline.json").write_text(contract_text, encoding="utf-8")
    return tmp_path


def test_a_folder_without_the_contract_is_not_the_root_of_the_package(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, errors = _answer(_foreign(tmp_path, None), capsys)
    assert code == 1 and errors == ["это не корень пакета: нет contracts/pipeline.json"]


def test_a_contract_that_is_not_an_object_is_named(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, errors = _answer(_foreign(tmp_path, "[]"), capsys)
    assert code == 1 and errors == ["contracts/pipeline.json: это не объект JSON"]


def test_a_contract_of_another_package_names_the_keys_it_lacks(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, errors = _answer(_foreign(tmp_path, "{}"), capsys)
    assert code == 1 and len(errors) == 1 and errors[0].startswith("это не контракт этого пакета: нет ключей $schema, version, pipeline, core_skills, skill_files и ещё ")


def test_a_contract_that_is_not_json_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, errors = _answer(_foreign(tmp_path, "not json"), capsys)
    assert code == 1 and errors and errors[0].startswith("contracts/pipeline.json: это не JSON: ")


def test_a_contract_nested_two_hundred_thousand_brackets_deep_is_not_json_and_not_a_traceback(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, errors = _answer(_foreign(tmp_path, "[" * 200_000), capsys)
    assert code == 1 and errors and errors[0].startswith("contracts/pipeline.json: это не JSON: ")


def test_a_schema_nested_that_deep_does_not_stop_the_answer_either(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _foreign(tmp_path, "{}")
    (root / "schemas" / "pipeline.schema.json").write_text("[" * 200_000, encoding="utf-8")
    code, errors = _answer(root, capsys)
    assert code == 1 and errors[0].startswith("pipeline schema unavailable: ")  # the deeper check names the schema it cannot read
