"""v0.11, «поля Zephyr одной просьбой»: where the template is set, ``finish`` builds the file by it itself and answers with that file; the person sees no second command.  What it does not
build — no template, a template that does not read, a file of that name that the package did not write — leaves ``finish`` as it was, command and words and exit code."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import contextlib
import io

from tests import test_profile_flows as flows
from tests.test_pack_profile import copy_profile
from tests.test_zephyr_template import _template_bytes
from tools import run_pipeline


@pytest.fixture(scope="module")
def pack(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return copy_profile(tmp_path_factory.mktemp("finish-zephyr") / "pack", "cases-only")


def _template_in(project: Path) -> None:
    (project / "zephyr").mkdir(exist_ok=True)
    (project / "zephyr" / "stubs.csv").write_bytes(_template_bytes())
    path = project / ".skillsrc"
    settings = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    path.write_bytes(json.dumps({**settings, "projection": {"zephyr": {"template": "zephyr/stubs.csv"}}}).encode("utf-8"))


def _ready_to_finish(pack: Path, tmp_path: Path, *, template: bool = True) -> tuple[Path, Path, Path]:
    """A cases-only run with its set accepted by the review and not closed; the template put in the project before ``finish`` (or none)."""
    run = flows._front(pack, tmp_path, "cases-only-v1", requirements=1)
    flows._cases_to_effective(pack, run)
    project, run_root = run["project"], run["run_root"]
    if template:
        _template_in(project)
    [bundle_csv] = sorted((run_root / "published").glob("*.zephyr-scale.csv"))
    return project, run_root, bundle_csv


def _finish(project: Path, run_root: Path) -> tuple[int, dict]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = run_pipeline.main(["finish", "--project", str(project), "--run", run_root.name])
    return code, json.loads(out.getvalue())


def _import_of(bundle_csv: Path) -> Path:
    return bundle_csv.with_name(bundle_csv.name.removesuffix(".zephyr-scale.csv") + ".zephyr-import.csv")


def test_finish_builds_the_file_by_the_template(pack: Path, tmp_path: Path) -> None:
    project, run_root, bundle_csv = _ready_to_finish(pack, tmp_path)
    _code, answer = _finish(project, run_root)
    target = _import_of(bundle_csv)
    assert answer["zephyr_file"]["state"] == "built" and "command" not in answer["zephyr_file"] and target.is_file(), answer
    assert target.name in answer["human_summary"] and (run_root / "zephyr-import.json").is_file()


def test_finish_writes_only_the_import_file_and_its_record_beside_what_it_wrote(pack: Path, tmp_path: Path) -> None:
    project, run_root, bundle_csv = _ready_to_finish(pack, tmp_path, template=False)
    _finish(project, run_root)  # no template: what ``finish`` itself writes
    before = {path: path.read_bytes() for path in project.rglob("*") if path.is_file()}
    _template_in(project)
    _finish(project, run_root)  # the closed run, now with the template
    after = {path: path.read_bytes() for path in project.rglob("*") if path.is_file()}
    changed = {path for path in after if after[path] != before.get(path)} - {project / ".skillsrc", project / "zephyr" / "stubs.csv"}
    assert changed == {_import_of(bundle_csv), run_root / "zephyr-import.json"}, changed


def test_finish_without_a_template_writes_no_file_of_import(pack: Path, tmp_path: Path) -> None:
    project, run_root, bundle_csv = _ready_to_finish(pack, tmp_path, template=False)
    _code, answer = _finish(project, run_root)
    assert answer["zephyr_file"]["state"] == "none" and not _import_of(bundle_csv).exists() and not (run_root / "zephyr-import.json").exists()


def test_a_broken_template_does_not_fail_finish(pack: Path, tmp_path: Path) -> None:
    plain, run_of_plain, _bundle = _ready_to_finish(pack, tmp_path / "plain", template=False)
    expected, _answer = _finish(plain, run_of_plain)
    project, run_root, bundle_csv = _ready_to_finish(pack, tmp_path / "broken")
    (project / "zephyr" / "stubs.csv").write_bytes(b"not;a;template\n")
    code, answer = _finish(project, run_root)
    assert code == expected and answer["status"] == "ok" and answer["zephyr_file"]["state"] == "set" and "command" in answer["zephyr_file"], answer
    assert not _import_of(bundle_csv).exists()


def test_finish_does_not_replace_a_foreign_file(pack: Path, tmp_path: Path) -> None:
    project, run_root, bundle_csv = _ready_to_finish(pack, tmp_path)
    target = _import_of(bundle_csv)
    target.write_bytes(b"mine\n")
    _code, answer = _finish(project, run_root)
    assert target.read_bytes() == b"mine\n" and answer["zephyr_file"]["state"] == "set" and answer["status"] == "ok", answer


def test_a_second_finish_does_not_rebuild(pack: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import zephyr_template_export

    project, run_root, _bundle = _ready_to_finish(pack, tmp_path)
    _finish(project, run_root)
    monkeypatch.setattr(zephyr_template_export, "export_import_csv", lambda *_: pytest.fail("built a second time"))
    _code, answer = _finish(project, run_root)
    assert answer["zephyr_file"]["state"] == "built", answer


def test_the_keys_held_back_by_the_export_are_in_the_answer_of_finish(pack: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import cases_import

    project, run_root, _bundle = _ready_to_finish(pack, tmp_path)
    monkeypatch.setattr(cases_import, "run_hidden_cases", lambda *_: {"withheld": [{"key": "QA-T1", "row": 2}], "check": []})
    _code, answer = _finish(project, run_root)
    assert answer["zephyr_export"]["withheld"] == [{"key": "QA-T1", "row": 2}], answer
