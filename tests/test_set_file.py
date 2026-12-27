"""v1.0, the list of 26.12: the file of an accepted set as it lies — broken, saved again, with its choice lost, with two exports — and the words of it (78, 83, 85, 98)."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_selection_review import _command, _files, _select, closed, pack, run  # noqa: F401  (the fixtures of a closed run)
from tests.test_zephyr_template import TEMPLATE_HEADER, TEMPLATE_ROW, _template_bytes
from tests.test_zephyr_what_to_load import _settings
from tools import run_report
from tools.zephyr_template import ZephyrTemplateError, changed_files, read_template


def _status(run: dict) -> str:  # noqa: F811  # the fixture of the closed run, taken by its name
    return _command("status", "--project", str(run["project"]), "--run", run["run_root"].name)[1]["human_summary"]


def _report(run: dict) -> str:  # noqa: F811  # the fixture of the closed run, taken by its name
    run_report.write_report(run["project"], run["run_root"].name)
    return (run["run_root"] / "report.md").read_text(encoding="utf-8")


def _full(run: dict) -> Path:  # noqa: F811  # the fixture of the closed run, taken by its name
    [path] = (run["run_root"] / "published").glob("*[0-9].zephyr-scale.csv")
    return path


@pytest.mark.parametrize("part", [0, 2], ids=["empty", "half"])
def test_a_file_with_cases_missing_is_not_said_to_be_ready(run: dict, part: int) -> None:  # noqa: F811  # the fixture of the closed run, taken by its name
    data = _full(run).read_bytes()
    _full(run).write_bytes(data[:len(data) // part] if part else b"")
    said, text = _status(run), _report(run)
    for words in (said, text):
        assert "изменён после записи, кейсов в нём " in words and " из 3: не грузите его." in words, words
    assert "готов:" not in said and "Набор для импорта" not in text
    key = run_report.build_report(run["project"], run["run_root"].name)[0]["zephyr_file"]
    assert changed_files(key) == [_full(run).relative_to(run["project"]).as_posix()]


def test_a_file_cut_in_its_last_case_is_not_offered(run: dict) -> None:  # noqa: F811  # the fixture of the closed run, taken by its name
    lines = _full(run).read_bytes().splitlines(keepends=True)
    _full(run).write_bytes(_full(run).read_bytes().rpartition("Проверка 3".encode())[0] + "Проверка 3".encode())
    assert len(lines) > 1 and "шагов в нём " in _status(run)


def test_a_file_saved_again_is_offered_with_a_word(run: dict) -> None:  # noqa: F811  # the fixture of the closed run, taken by its name
    assert "изменён после записи" not in _status(run)
    _full(run).write_bytes(_full(run).read_bytes().replace(b"\r\n", b"\n"))
    for words in (_status(run), _report(run)):
        assert _full(run).name in words and "правок из него ревью не видело" in words, words
    assert changed_files(run_report.build_report(run["project"], run["run_root"].name)[0]["zephyr_file"]) == []


def test_a_lost_record_of_a_choice_is_said(run: dict) -> None:  # noqa: F811  # the fixture of the closed run, taken by its name
    _select(run, "--drop", "1", "--yes")
    (run["run_root"] / "selection.json").unlink()
    for words in (_status(run), _report(run)):
        assert "Запись выбора не найдена и не применена: в файле все кейсы." in words, words


def test_the_package_replaces_its_own_file_after_a_choice_and_a_new_template(run: dict) -> None:  # noqa: F811  # the fixture of the closed run, taken by its name
    project = run["project"]
    (project / "zephyr").mkdir()
    (project / "zephyr" / "stubs.csv").write_bytes(_template_bytes())
    _settings(project)
    _command("finish", "--project", str(project), "--run", run["run_root"].name)
    _select(run, "--keep-all", "--yes")
    _select(run, "--drop", "1", "--yes")
    (project / "zephyr" / "stubs.csv").write_bytes(_template_bytes(row=[cell.replace("4242", "4243") for cell in TEMPLATE_ROW]))
    _code, said = _select(run, "--keep-all", "--yes")
    [made] = (run["run_root"] / "published").glob("*[0-9].zephyr-import.csv")
    assert "не грузите" not in said["human_summary"].replace("ничего не грузите", "") and "4243" in made.read_text(encoding="utf-8-sig"), said


def test_a_file_of_a_stranger_is_still_not_replaced(run: dict) -> None:  # noqa: F811  # the fixture of the closed run, taken by its name
    from tools.zephyr_template_export import _held, _package_wrote

    path = run["run_root"] / "published" / "TCDOC-a.r1.zephyr-import.csv"
    path.write_bytes(b"mine")
    assert not _package_wrote(path, {"held": {path.name: "sha256:" + "0" * 64}}) and not _package_wrote(path, {"held": [path.name]})
    assert _held({"output": f"C:/x/{path.name}", "output_sha256": "sha256:1", "held": {"b.csv": "sha256:2", "c.csv": "sha256:3"}}, ["c.csv"]) == {path.name: "sha256:1", "b.csv": "sha256:2"}


def test_a_column_named_twice_in_the_template_is_refused_by_its_name(tmp_path: Path) -> None:
    (tmp_path / "stubs.csv").write_bytes(("\r\n".join([",".join([*TEMPLATE_HEADER, "Команда"]), ",".join([*TEMPLATE_ROW, "Другая"])]) + "\r\n").encode("utf-8"))
    with pytest.raises(ZephyrTemplateError) as refused:
        read_template(tmp_path, "stubs.csv")
    assert refused.value.code == "ZEPHYR_TEMPLATE_COLUMNS" and "«Команда» в шаблоне повторяется" in refused.value.hint
