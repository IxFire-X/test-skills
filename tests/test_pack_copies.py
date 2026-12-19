"""0.10.1 I6: another copy of the package inside the project is no module of the project and no file of its inventory, and ``ready`` names it in one line.

The sign is exact — ``skills/orchestrate/SKILL.md`` and a ``release/manifest.json`` with the fields of the manifest of the package — so a project that develops skills of its own is not touched."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

FIELDS = {"package_version": "0.10.0", "skill_pack_digest": "sha256:" + "0" * 64, "delivery_profiles": {}, "stage_registry": {}}


def _copy(folder: Path, *, skill: bool = True, manifest: dict | None = FIELDS) -> Path:
    """A folder that looks like a copy of the package, with a build file of its own (what made it a module of the project)."""
    if skill:
        (folder / "skills" / "orchestrate").mkdir(parents=True, exist_ok=True)
        (folder / "skills" / "orchestrate" / "SKILL.md").write_text("# skill\n", encoding="utf-8")
    if manifest is not None:
        (folder / "release").mkdir(parents=True, exist_ok=True)
        (folder / "release" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "requirements.txt").write_text("pytest\n", encoding="utf-8")
    (folder / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (folder / "tests").mkdir(exist_ok=True)
    (folder / "tests" / "test_x.py").write_text("def test_x():\n    assert True\n", encoding="utf-8")
    return folder


def _project(tmp_path: Path) -> Path:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "feature.md").write_text("# Feature\n\nREQ-1. The service SHALL answer.\n", encoding="utf-8")
    return tmp_path


def test_a_folder_with_the_skill_and_the_manifest_of_the_package_is_a_copy(tmp_path: Path) -> None:
    from tools.stack_catalog import is_pack_copy

    assert is_pack_copy(_copy(tmp_path / "skills" / "test-skills"))


@pytest.mark.parametrize("kwargs", [{"manifest": None}, {"skill": False}, {"manifest": {"name": "other", "version": "1"}}])
def test_a_project_that_develops_skills_of_its_own_is_no_copy(tmp_path: Path, kwargs: dict) -> None:
    from tools.stack_catalog import is_pack_copy

    assert not is_pack_copy(_copy(tmp_path / "mine", **kwargs))


def test_a_manifest_that_is_no_json_is_no_copy(tmp_path: Path) -> None:
    from tools.stack_catalog import is_pack_copy

    folder = _copy(tmp_path / "mine")
    (folder / "release" / "manifest.json").write_text("{not json", encoding="utf-8")
    assert not is_pack_copy(folder)


def test_the_copies_are_the_others_below_the_project_never_the_running_one_or_the_project_itself(tmp_path: Path) -> None:
    from tools.stack_catalog import pack_copies

    project = _project(tmp_path)
    running, other = _copy(project / "skills" / "new"), _copy(project / "skills" / "old")
    assert pack_copies(project, running) == [other.resolve()]
    assert pack_copies(project, None) == sorted([running.resolve(), other.resolve()])
    assert pack_copies(running, running) == []  # the project that is a copy itself: it is no copy inside the project
    _copy(project)
    assert project.resolve() not in pack_copies(project, running)


def test_the_folders_left_out_in_their_place_hold_no_copy(tmp_path: Path) -> None:
    from tools.stack_catalog import pack_copies

    project = _project(tmp_path)
    _copy(project / ".tools" / "test-skills")
    assert pack_copies(project, None) == []


def test_a_copy_is_no_module_of_the_project(tmp_path: Path) -> None:
    from tools.discover_project import discover_project

    project = _project(tmp_path)
    _copy(project / "skills" / "test-skills")
    found = discover_project(project)
    assert [module["root"] for module in found["modules"]] == ["."] and found["modules"][0]["stack"]["language"] == "documents"


def test_a_folder_with_a_skill_and_no_manifest_of_the_package_is_still_a_module(tmp_path: Path) -> None:
    from tools.discover_project import discover_project

    project = _project(tmp_path)
    _copy(project / "skills" / "mine", manifest=None)
    assert "skills/mine" in [module["root"] for module in discover_project(project)["modules"]]


def _inventory(project: Path, running: Path | None = None) -> dict:
    from tools.project_inventory import build_inventory

    return build_inventory(project, project, skill_pack_root=running, generated_roots=(project / ".pilot-runs",))


def test_a_copy_is_left_out_of_the_inventory_by_its_own_rule_and_named(tmp_path: Path) -> None:
    project = _project(tmp_path)
    _copy(project / "skills" / "test-skills")
    inventory = _inventory(project)
    assert not [row for row in inventory["files"] if row["project_path"].startswith("skills/")]
    assert [row for row in inventory["exclusions"] if row["project_path"] == "skills/test-skills"] == [
        {"project_path": "skills/test-skills", "reason_code": "SKILL_PACK", "scanner_rule_id": "skill-pack-copy-v1", "safe_label": "skill-pack-copy"}]


def test_the_inventory_of_a_project_with_the_running_copy_only_is_what_it_was(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import tools.project_inventory as inventory_module

    project = _project(tmp_path)
    running = _copy(project / "skills" / "test-skills")
    now = _inventory(project, running)
    monkeypatch.setattr(inventory_module, "is_pack_copy", lambda _folder: False)  # the sign of a copy does not exist: the inventory before the change
    assert now == _inventory(project, running) and [row["scanner_rule_id"] for row in now["exclusions"] if row["project_path"] == "skills/test-skills"] == ["skill-pack-root-v1"]


def test_ready_names_the_other_copy_in_one_line_with_where_it_lies_and_which_runs(tmp_path: Path) -> None:
    project = _project(tmp_path)
    running, _other = _copy(project / "skills" / "new"), _copy(project / "skills" / "old")
    assert _rows_for(project, running) == [{"id": "copies", "block": "cases", "level": "WARN", "message": "в проекте две копии пакета: skills/old; эта — skills/new.",
                     "fix": "оставьте одну — ту, из которой работаете. На прогон вторая не влияет, но при обновлении их легко перепутать."}]


def _rows_for(project: Path, running: Path) -> list[dict]:
    from tools import ready

    saved, ready.PACK = ready.PACK, running.resolve()
    try:
        return ready.copies_rows(project)
    finally:
        ready.PACK = saved


def test_the_walk_of_the_folders_finds_the_copies_the_walk_of_the_files_finds(tmp_path: Path) -> None:
    from tools.stack_catalog import confined_files, pack_copies

    (tmp_path / "project").mkdir()
    project = _project(tmp_path / "project")
    running = _copy(project / "skills" / "new")
    _copy(project / "skills" / "old")
    _copy(project / "modules" / "deep" / "er" / "old2")
    _copy(project / ".tools" / "left-out")  # a folder confined_files leaves out: no copy of the project
    _copy(project / "mine", manifest=None)  # the skill without the manifest of the package: no copy
    _copy(project)  # the project itself looks like a copy: it never is one
    assert pack_copies(project, running) == pack_copies(project, running, confined_files(project.resolve())) and len(pack_copies(project, running)) == 2
    assert pack_copies(project / "skills" / "old") == [] and pack_copies(project) == pack_copies(project, files=confined_files(project.resolve()))


def test_the_row_of_ready_looks_at_folders_and_walks_no_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import stack_catalog

    (tmp_path / "project").mkdir()
    project = _project(tmp_path / "project")
    running = _copy(project / "skills" / "new")
    _copy(project / "skills" / "old")

    def walked(*_args: object, **_kwargs: object) -> list:
        raise AssertionError("the row of the copy walked the files of the project")

    monkeypatch.setattr(stack_catalog, "confined_files", walked)
    assert _rows_for(project, running)[0]["message"] == "в проекте две копии пакета: skills/old; эта — skills/new."


def test_ready_walks_the_files_of_the_project_no_more_times_for_the_row_of_the_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    from tools import ready, stack_catalog

    (tmp_path / "project").mkdir()
    project = _project(tmp_path / "project")
    _copy(project / "skills" / "old")
    real, calls = stack_catalog.confined_files, []

    def counted(root: Path) -> list[Path]:
        calls.append(root)
        return real(root)

    for module in list(sys.modules.values()):  # every module that took the name on import
        if getattr(module, "__name__", "").startswith("tools") and getattr(module, "confined_files", None) is real:
            monkeypatch.setattr(module, "confined_files", counted)
    with monkeypatch.context() as patched:
        patched.setattr(ready, "copies_rows", lambda _project: [])
        ready.check(project, ["docs/feature.md"], "cases-only-v1")
    without = len(calls)
    calls.clear()
    rows = ready.check(project, ["docs/feature.md"], "cases-only-v1")["checks"]
    assert any(row["id"] == "copies" for row in rows) and len(calls) == without > 0


def test_the_check_of_ready_carries_the_row_of_the_copy(tmp_path: Path) -> None:
    from tools import ready

    (tmp_path / "project").mkdir()
    project = _project(tmp_path / "project")
    _copy(project / "skills" / "old")
    rows = {row["id"]: row for row in ready.check(project, ["docs/feature.md"], "cases-only-v1")["checks"]}
    assert rows["copies"]["level"] == "WARN" and rows["copies"]["message"] == "в проекте лежит копия пакета: skills/old; работает пакет вне проекта.", rows


def test_ready_names_every_other_copy_and_says_the_number(tmp_path: Path) -> None:
    project = _project(tmp_path)
    running = _copy(project / "a" / "new")
    _copy(project / "b" / "old")
    _copy(project / "c" / "older")
    message = _rows_for(project, running)[0]["message"]
    assert message == "в проекте 3 копии пакета: b/old; c/older; эта — a/new."


def test_a_copy_beside_a_package_outside_the_project_is_named_too(tmp_path: Path) -> None:
    (tmp_path / "project").mkdir()
    project = _project(tmp_path / "project")
    _copy(project / "skills" / "old")
    outside = _copy(tmp_path / "elsewhere" / "pack")
    assert _rows_for(project, outside)[0]["message"] == "в проекте лежит копия пакета: skills/old; работает пакет вне проекта."


def test_one_copy_in_the_project_says_nothing(tmp_path: Path) -> None:
    project = _project(tmp_path)
    assert _rows_for(project, _copy(project / "skills" / "test-skills")) == []


def test_a_copy_beside_the_running_one_in_the_folder_the_package_asks_for_is_found(tmp_path: Path) -> None:
    from tools.stack_catalog import pack_copies

    project = _project(tmp_path)
    running = _copy(project / ".tools" / "a")
    other = _copy(project / ".tools" / "b")
    _copy(project / ".tools" / "c", manifest=None)  # not a copy: no manifest of the package
    _copy(project / ".tools" / "d" / "deeper")  # not a neighbour of the folder of the package
    assert pack_copies(project, running) == [other.resolve()]


def test_the_neighbours_are_looked_at_by_the_check_of_ready_too(tmp_path: Path) -> None:
    project = _project(tmp_path)
    running = _copy(project / ".tools" / "a")
    _copy(project / ".tools" / "b")
    _copy(project / "libs" / "c")
    [row] = _rows_for(project, running)
    assert row["id"] == "copies" and "libs/c" in row["message"] and ".tools/b" in row["message"], row


def test_a_neighbour_that_is_a_link_or_lies_outside_the_project_is_not_a_copy(tmp_path: Path) -> None:
    from tools.stack_catalog import pack_copies

    (tmp_path / "project").mkdir()
    project = _project(tmp_path / "project")
    outside = _copy(tmp_path / "elsewhere" / "pack")
    running = _copy(tmp_path / "elsewhere" / "running")  # the package runs outside the project: its neighbours are not the project's
    assert pack_copies(project, running) == [] and outside.is_dir()
    inside = _copy(project / ".tools" / "a")
    assert pack_copies(project, inside) == []


def test_the_folder_beside_a_package_that_runs_outside_the_project_is_never_listed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A package outside the project has neighbours that are no part of it: nothing outside the project is read to find a copy."""
    from tools.stack_catalog import pack_copies

    (tmp_path / "project").mkdir()
    project = _project(tmp_path / "project")
    running = _copy(tmp_path / "elsewhere" / "running")
    listed: list[Path] = []
    original = Path.iterdir
    monkeypatch.setattr(Path, "iterdir", lambda self: (listed.append(self), original(self))[1])
    assert pack_copies(project, running) == []
    assert running.parent not in listed
