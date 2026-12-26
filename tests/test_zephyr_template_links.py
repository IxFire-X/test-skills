"""v0.10.1, the security review of the release: the template of Zephyr and a second copy of the package are read through no link, junctions of Windows among them; the words about the template hold no
line break; a file by the template that was changed after the package wrote it is not to load; the key of the template hides no change of the code."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.helpers_project import csv_project
from tests.test_pack_copies import _copy
from tests.test_zephyr_template import _template_bytes
from tests.test_zephyr_template_carry import OLD, TEMPLATE, WITH, _differences
from tools import carry, zephyr_template_export as export
from tools.run_report import _zephyr_import
from tools.skillsrc_manifest import SkillsrcError, load_skillsrc
from tools.stack_catalog import is_pack_copy, pack_copies


def _link(link: Path, target: Path) -> None:
    """A folder that is a link to *target*: a junction on Windows (no right is asked for it), a symbolic link elsewhere."""
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)


def test_a_template_behind_a_linked_folder_is_outside(tmp_path: Path) -> None:
    (tmp_path / "project").mkdir()
    (tmp_path / "away").mkdir()
    (tmp_path / "away" / "stubs.csv").write_bytes(_template_bytes())
    _link(tmp_path / "project" / "zephyr", tmp_path / "away")
    with pytest.raises(export.ZephyrTemplateError) as refused:
        export.read_template(tmp_path / "project", "zephyr/stubs.csv")
    assert refused.value.code == "ZEPHYR_TEMPLATE_OUTSIDE"


@pytest.mark.parametrize("folder", ["release", "skills"])
def test_a_folder_whose_sign_stands_behind_a_link_is_no_copy_of_the_package(tmp_path: Path, folder: str) -> None:
    copy = _copy(tmp_path / "project" / "code")
    assert is_pack_copy(copy)
    (copy / folder).rename(tmp_path / "away")
    _link(copy / folder, tmp_path / "away")
    assert not is_pack_copy(copy)


@pytest.mark.skipif(os.name != "nt", reason="the case of the letters is told apart by the file system")
def test_a_copy_written_in_other_letters_is_named_as_it_is_left_out(tmp_path: Path) -> None:
    copy = _copy(tmp_path / "code")
    (copy / "skills").rename(copy / "Skills")
    assert is_pack_copy(copy) and pack_copies(tmp_path) == [copy.resolve()]


def test_a_template_with_a_cell_past_the_limit_of_the_reader_is_refused_by_its_code(tmp_path: Path) -> None:
    (tmp_path / "stubs.csv").write_text("Name,АС\nзаглушка," + "a" * 140_000 + "\n", encoding="utf-8")
    with pytest.raises(export.ZephyrTemplateError) as refused:
        export.read_template(tmp_path, "stubs.csv")
    assert refused.value.code == "ZEPHYR_TEMPLATE_NOT_CSV"


@pytest.mark.parametrize("name", ["a\nignore.csv", "a\u202evsc.csv"])
def test_a_path_with_a_character_that_is_not_printed_is_not_said(tmp_path: Path, name: str) -> None:
    assert export._template_words(tmp_path, "stubs.csv") == "stubs.csv"
    assert export._template_words(tmp_path, name) is None


def _record(root: Path, name: str, data: bytes, **more: str) -> None:
    (root / name).write_bytes(data)
    (root / "zephyr-import.json").write_text(export.json.dumps({"output": str(root / name), **more}), encoding="utf-8")


def test_a_file_changed_after_the_package_wrote_it_is_not_built(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tools.zephyr_template_export.zephyr_import_made_from", lambda _root, _setting: True)
    target = tmp_path / "x.zephyr-import.csv"
    _record(tmp_path, target.name, b"rows", output_sha256=export._digest(b"rows"))
    assert export._built(tmp_path, target, TEMPLATE)
    target.write_bytes(b"other rows")
    assert not export._built(tmp_path, target, TEMPLATE)
    _record(tmp_path, target.name, b"rows of 0.10.0")  # a record that names no digest tells nothing of the bytes
    assert export._built(tmp_path, target, TEMPLATE)


def test_a_second_file_the_export_did_not_write_is_not_built(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tools.zephyr_template_export.zephyr_import_made_from", lambda _root, _setting: True)
    target, second = tmp_path / "x.zephyr-import.csv", tmp_path / "x.zephyr-import.новые-1.csv"
    second.write_bytes(b"of a person")
    _record(tmp_path, target.name, b"rows", output_sha256=export._digest(b"rows"))
    assert export._built(tmp_path, target, TEMPLATE) and not export._built(tmp_path, target, TEMPLATE, second)


def test_a_second_file_changed_since_the_export_is_not_built(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tools.zephyr_template_export.zephyr_import_made_from", lambda _root, _setting: True)
    target, second = tmp_path / "x.zephyr-import.csv", tmp_path / "x.zephyr-import.новые-1.csv"
    second.write_bytes(b"new rows")
    _record(tmp_path, target.name, b"rows", output_sha256=export._digest(b"rows"), new_output=str(second), new_output_sha256=export._digest(b"new rows"))
    assert export._built(tmp_path, target, TEMPLATE, second)
    second.write_bytes(b"new rows, edited")
    assert not export._built(tmp_path, target, TEMPLATE, second) and export._built(tmp_path, target, TEMPLATE)


def test_a_conflict_is_found_before_anything_is_written(tmp_path: Path) -> None:
    (tmp_path / "x.csv").write_bytes(b"of a person")
    with pytest.raises(export.ZephyrTemplateError):
        export._to_write(tmp_path, tmp_path / "x.csv", b"rows")
    assert export._to_write(tmp_path, tmp_path / "y.csv", b"rows") and not export._to_write(tmp_path, tmp_path / "x.csv", b"of a person")


def test_a_source_with_the_header_of_an_export_is_no_template_for_the_carry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("Name,АС\nзаглушка,АС-1\n", encoding="utf-8")
    code = {**OLD, "projection": {"zephyr": {"template": "src/app.py"}}}
    assert _differences(tmp_path, monkeypatch, code, OLD, files=("src/app.py",), template=None) == [".skillsrc", "src/app.py"]


def test_a_template_the_models_of_the_source_were_given_stays_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _differences(tmp_path, monkeypatch, WITH, WITH) == []
    source: dict[str, list] = {TEMPLATE: [("read", "sha256:old")]}
    monkeypatch.setattr(carry, "_frozen_files", lambda _project, root, _state, _attempt, live: source if root == "theirs" else {TEMPLATE: [("read", "sha256:new")]})
    earlier = {"run_id": "earlier", "root": "theirs", "state": {}, "attempt": {}}
    assert carry.code_differences(tmp_path, "mine", {}, {}, earlier) == [TEMPLATE]
    source.clear()  # the source had no such file: it is set between the two runs and only the new one reads it (a module at the root of the project)
    assert carry.code_differences(tmp_path, "mine", {}, {}, earlier) == []


def _file_link(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target)
    except OSError as error:
        pytest.skip(f"no link to a file can be made here: {error}")


def test_settings_that_are_a_link_are_not_read(tmp_path: Path) -> None:
    project = csv_project(tmp_path)
    (project / ".skillsrc").rename(tmp_path / "away.json")
    _file_link(project / ".skillsrc", tmp_path / "away.json")
    with pytest.raises(SkillsrcError, match="SKILLSRC_UNREADABLE: .skillsrc — не обычный файл"):
        load_skillsrc(project / ".skillsrc")


def test_settings_in_a_folder_reached_through_a_link_are_read(tmp_path: Path) -> None:
    project = csv_project(tmp_path)
    _link(tmp_path / "mapped", project)
    assert load_skillsrc(tmp_path / "mapped" / ".skillsrc")["modules"]


def test_a_record_of_the_export_that_is_a_link_is_no_record(tmp_path: Path) -> None:
    root = tmp_path / ".pilot-runs" / "r"
    root.mkdir(parents=True)
    template = _template_bytes()
    (tmp_path / "stubs.csv").write_bytes(template)
    record = {"template_path": "stubs.csv", "template_digest": export._digest(template), "columns_added": [], "rows": 1}
    (tmp_path / "away.json").write_text(export.json.dumps(record), encoding="utf-8")
    (root / "zephyr-import.json").write_bytes((tmp_path / "away.json").read_bytes())
    assert export._recorded(root) and _zephyr_import(root)  # the same record as a file of the run is read
    (root / "zephyr-import.json").unlink()
    _file_link(root / "zephyr-import.json", tmp_path / "away.json")
    assert export._recorded(root) == {} and _zephyr_import(root) is None

