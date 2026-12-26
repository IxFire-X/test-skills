"""v0.9 calls: a ``scan`` builds the inventory of the module twice at most: the second build compares the bytes.  A file the inventory takes or read and left out, a task document or a parent
build file outside the module, a file of a context root — edited, added or deleted between the inventory and the freeze of the baseline stops
the scan with INVENTORY_INVALID (the second build of the inventory, by the bytes); what the inventory does not take (an IDE folder, another module,
what lies under a left-out folder) does not. """
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from tests.test_p6a_multimodule import DOC, FIXTURE
from tools import named_docs, project_inventory, run_journal, run_pipeline, run_scan, scan_plan

MODULE = "api"
SOURCE = "api/src/main/java/demo/api/Greeter.java"


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "fx-multi"
    shutil.copytree(FIXTURE, project)
    return project


def _scan(project: Path, monkeypatch: pytest.MonkeyPatch, *, expect: int = 0) -> dict:
    printed: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", printed.append)
    args = ["scan", "--project", str(project), "--profile", "cases-only-v1", "--new-run", "--module", MODULE, "--docs", DOC]
    assert run_pipeline.main(args) == expect, json.dumps(printed[-1], ensure_ascii=False)[:900]
    return json.loads(json.dumps(printed[-1], ensure_ascii=False))


def _digests(monkeypatch: pytest.MonkeyPatch, with_the_plan: bool = False) -> list[str]:
    """The digests of the builds the scan makes itself; ``with_the_plan``: also the build of the plan of scan (``tools.scan_plan``), which is the scan's first build when the scan leaves ``.skillsrc`` as it was."""
    seen: list[str] = []
    real = project_inventory._build_inventory
    planning: list[int] = []

    def counted(*args, **kwargs):
        built = real(*args, **kwargs)
        if with_the_plan or not planning:
            seen.append(built["digest"])
        return built

    def planned(*args, **kwargs):
        planning.append(1)
        try:
            return real_plan(*args, **kwargs)
        finally:
            planning.pop()

    real_plan = scan_plan.build_plan
    monkeypatch.setattr(project_inventory, "_build_inventory", counted)
    monkeypatch.setattr(scan_plan, "build_plan", planned)
    return seen


def test_a_scan_builds_the_inventory_at_most_twice_with_a_document_outside_the_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    seen = _digests(monkeypatch)
    _scan(project, monkeypatch)
    assert len(seen) <= 2, seen


def test_a_scan_without_a_change_gets_one_digest_from_both_builds_of_the_inventory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    seen = _digests(monkeypatch)
    _scan(project, monkeypatch)
    assert len(seen) == 2 and seen[0] == seen[1], seen


def test_the_plan_of_scan_is_the_first_build_when_scan_leaves_skillsrc_as_it_was(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _scan(project, monkeypatch)  # the first scan makes .skillsrc
    seen = _digests(monkeypatch, with_the_plan=True)
    _scan(project, monkeypatch)
    assert len(seen) == 2 and seen[0] == seen[1], seen  # the plan and the second build of the scan: no third walk of the project


def test_the_first_scan_of_a_project_makes_skillsrc_and_builds_what_the_plan_built_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    assert not (project / ".skillsrc").exists()
    seen = _digests(monkeypatch, with_the_plan=True)
    _scan(project, monkeypatch)
    assert len(seen) == 3 and seen[0] != seen[1] and seen[1] == seen[2], seen  # .skillsrc is a file of the inventory: the plan could not know it


def test_a_scan_builds_the_inventory_at_most_twice_with_the_package_inside_the_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    pack = project / "pack"
    (pack / "tools").mkdir(parents=True)
    (pack / "tools" / "x.py").write_text("X = 1\n", encoding="utf-8")
    for owner in (run_scan, named_docs):  # the plan and the baseline of the scan, and the root named_docs answers with
        monkeypatch.setattr(owner, "ROOT", pack)
    monkeypatch.setattr(run_journal, "_PACK_ROOT", pack)
    seen = _digests(monkeypatch)
    _scan(project, monkeypatch)
    assert len(seen) <= 2, seen


def _changed_in_the_window(project: Path, monkeypatch: pytest.MonkeyPatch, path: str, how: str) -> None:
    """``path`` is edited, added or deleted right after the baseline is made: between the inventory of the scan and the freeze of the baseline."""
    real = run_pipeline._scan_execution_baseline

    def changed(*args, **kwargs):
        baseline = real(*args, **kwargs)
        if how == "delete":
            (project / path).unlink()
        elif how == "rmtree":
            shutil.rmtree(project / path)
        elif how == "same-size":  # other bytes of the same size, the time of the change put back
            target = project / path
            before = target.stat()
            data = target.read_bytes()
            target.write_bytes(data[:-2] + (b"//" if data[-2:] != b"//" else b"/*"))
            os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
        elif how == "text":
            (project / path).write_text("now plain text\n", encoding="utf-8")
        else:
            (project / path).parent.mkdir(parents=True, exist_ok=True)
            with (project / path).open("a", encoding="utf-8") as handle:
                handle.write("\n<!-- late -->\n")
        return baseline

    monkeypatch.setattr(run_pipeline, "_scan_execution_baseline", changed)


def _big_file(project: Path) -> str:
    big = "api/src/main/resources/big.json"  # too large for the context: in the inventory, never read by the context
    (project / big).parent.mkdir(parents=True)
    (project / big).write_text("x" * 400_000, encoding="utf-8")
    return big


@pytest.mark.parametrize("how", ["edit", "delete"])
def test_a_file_outside_the_context_changed_in_the_window_stops_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, how: str) -> None:
    project = _project(tmp_path)
    _changed_in_the_window(project, monkeypatch, _big_file(project), how)
    stop = _scan(project, monkeypatch, expect=2)
    assert stop["reason"] == "INVENTORY_INVALID", stop


def test_a_same_size_rewrite_with_its_time_restored_in_the_window_stops_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _changed_in_the_window(project, monkeypatch, SOURCE, "same-size")
    stop = _scan(project, monkeypatch, expect=2)
    assert stop["reason"] == "INVENTORY_INVALID", stop


def test_a_same_size_rewrite_with_its_time_restored_of_a_file_outside_the_context_stops_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _changed_in_the_window(project, monkeypatch, _big_file(project), "same-size")
    stop = _scan(project, monkeypatch, expect=2)
    assert stop["reason"] == "INVENTORY_INVALID", stop


@pytest.mark.parametrize("how", ["edit", "rmtree"])
@pytest.mark.parametrize("folder", ["api/node_modules/pkg", "api/target/classes", "api/.idea"])
def test_a_folder_the_inventory_leaves_out_by_name_that_appears_or_goes_in_the_window_does_not_stop_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, folder: str, how: str) -> None:
    project = _project(tmp_path)
    if how == "rmtree":
        (project / folder).mkdir(parents=True)
        (project / folder / "x.txt").write_text("before\n", encoding="utf-8")
    _changed_in_the_window(project, monkeypatch, folder if how == "rmtree" else f"{folder}/x.txt", how)
    assert _scan(project, monkeypatch)["status"] == "ok"


def test_the_second_build_of_a_scan_does_not_run_the_secret_scanner_again_on_bytes_it_passed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    runs: list[str] = []
    real = project_inventory._secret_rule
    monkeypatch.setattr(project_inventory, "_secret_rule", lambda path, contents, *rest: (runs.append(str(path)) if contents else None) or real(path, contents, *rest))
    _scan(project, monkeypatch)
    here = [str(project / name) for name in (SOURCE, "pom.xml")]  # a file of the module and a parent build file: each bytes once
    assert [runs.count(path) for path in here] == [1, 1] and runs.count(str(project / DOC)) <= 2, sorted(runs)  # the task document: the check of the request, the inventory


def test_a_scan_walks_the_project_only_by_the_inventory() -> None:
    """The inventory is the one walk of a scan: no stamp of the tree and no walk of the project beside it."""
    tools = Path(run_pipeline.__file__).parent
    stamping = [path.name for path in sorted(tools.glob("*.py")) if "tree_stamp" in path.read_text(encoding="utf-8") and path.name != "project_inventory.py"]
    walking = [word for word in ("os.walk", ".rglob(", "scandir", "iterdir") if word in Path(run_pipeline.__file__).read_text(encoding="utf-8")]
    assert stamping == [] and walking == [], (stamping, walking)


def test_a_file_added_in_the_window_stops_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    added = "api/src/main/java/demo/api/Late.java"
    real = run_pipeline._scan_execution_baseline

    def adding(*args, **kwargs):
        baseline = real(*args, **kwargs)
        (project / added).write_text("package demo.api;\nclass Late {}\n", encoding="utf-8")
        return baseline

    monkeypatch.setattr(run_pipeline, "_scan_execution_baseline", adding)
    stop = _scan(project, monkeypatch, expect=2)
    assert stop["reason"] == "INVENTORY_INVALID", stop


def test_a_context_file_edited_in_the_window_stops_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _changed_in_the_window(project, monkeypatch, SOURCE, "edit")
    stop = _scan(project, monkeypatch, expect=2)
    assert stop["reason"] == "INVENTORY_INVALID", stop


def test_a_scan_without_a_change_in_the_window_still_passes_with_a_big_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    big = _big_file(project)
    scan = _scan(project, monkeypatch)
    assert scan["context_skipped"]["paths"] == [big], scan["context_skipped"]


def _rebuilt_with_the_values_of_the_drift_check(project: Path, scan: dict) -> str:
    """The inventory of the module built with what the freeze and the drift check take: the package root of the journal, the external files of the baseline."""
    run_root = Path(scan["run_root"])
    [path] = (run_root / "baselines").glob("*.json")
    baseline = project_inventory.read_execution_baseline(project, run_root, path)
    return project_inventory.build_inventory(
        project, project / MODULE, skill_pack_root=run_journal._PACK_ROOT, generated_roots=(run_root.parent,),
        proved_dependency_files=project_inventory.baseline_external_input_paths(project, baseline))["digest"]


def test_the_values_of_the_scan_and_of_the_drift_check_give_one_digest_with_a_document_outside_the_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    seen = _digests(monkeypatch)
    scan = _scan(project, monkeypatch)
    assert _rebuilt_with_the_values_of_the_drift_check(project, scan) == seen[0]


def test_the_values_of_the_scan_and_of_the_drift_check_give_one_digest_with_the_package_inside_the_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    pack = project / "pack"
    (pack / "tools").mkdir(parents=True)
    (pack / "tools" / "x.py").write_text("X = 1\n", encoding="utf-8")
    for owner in (run_scan, named_docs):  # the plan and the baseline of the scan, and the root named_docs answers with
        monkeypatch.setattr(owner, "ROOT", pack)
    monkeypatch.setattr(run_journal, "_PACK_ROOT", pack)
    seen = _digests(monkeypatch)
    scan = _scan(project, monkeypatch)
    assert _rebuilt_with_the_values_of_the_drift_check(project, scan) == seen[0]


def test_the_values_of_the_scan_and_of_the_drift_check_give_one_digest_with_the_package_outside_the_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    seen = _digests(monkeypatch)
    scan = _scan(project, monkeypatch)
    assert named_docs.scan_skill_pack_root(project) is None and _rebuilt_with_the_values_of_the_drift_check(project, scan) == seen[0]


@pytest.mark.parametrize(("path", "how"), [
    (".idea/workspace.xml", "edit"),  # the IDE of the human, outside the module
    ("core/src/main/java/demo/core/Counter.java", "edit"),  # another module
    ("core/pom.xml", "delete"),
])
def test_a_change_outside_what_the_inventory_takes_does_not_stop_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str, how: str) -> None:
    project = _project(tmp_path)
    _changed_in_the_window(project, monkeypatch, path, how)
    assert _scan(project, monkeypatch)["status"] == "ok"


@pytest.mark.parametrize(("path", "how"), [
    ("pom.xml", "edit"),  # the parent build file of the module: in the inventory as a parent file
    ("pom.xml", "delete"),
    ("settings.gradle", "edit"),  # a parent build file that was not there: the inventory would take it
])
def test_a_parent_build_file_changed_in_the_window_stops_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str, how: str) -> None:
    project = _project(tmp_path)
    _changed_in_the_window(project, monkeypatch, path, how)
    stop = _scan(project, monkeypatch, expect=2)
    assert stop["reason"] == "INVENTORY_INVALID", stop


@pytest.mark.parametrize(("path", "how"), [
    ("api/src/main/resources/blob.dat", "text"),  # read by the inventory and left out as binary, then plain text
    ("api/.env", "delete"),  # read by the inventory and left out as a suspected secret, then gone
])
def test_a_file_the_inventory_read_and_left_out_changed_in_the_window_stops_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str, how: str) -> None:
    project = _project(tmp_path)
    (project / path).parent.mkdir(parents=True, exist_ok=True)
    (project / path).write_bytes(b"PASSWORD=hunter2hunter2\n" if path.endswith(".env") else b"\x00\x01\x02 binary")
    _changed_in_the_window(project, monkeypatch, path, how)
    stop = _scan(project, monkeypatch, expect=2)
    assert stop["reason"] == "INVENTORY_INVALID", stop


@pytest.mark.parametrize("folder", ["api/node_modules/pkg", "api/target/classes", "api/.idea"])
def test_a_change_inside_a_folder_the_inventory_leaves_out_does_not_stop_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, folder: str) -> None:
    project = _project(tmp_path)
    (project / folder).mkdir(parents=True)
    (project / folder / "x.txt").write_text("before\n", encoding="utf-8")
    _changed_in_the_window(project, monkeypatch, f"{folder}/x.txt", "edit")
    assert _scan(project, monkeypatch)["status"] == "ok"


def test_a_task_document_outside_the_module_changed_in_the_window_stops_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _changed_in_the_window(project, monkeypatch, DOC, "edit")
    stop = _scan(project, monkeypatch, expect=2)
    assert stop["reason"] == "INVENTORY_INVALID", stop


def test_a_file_of_a_context_root_changed_in_the_window_stops_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    root = project / "core" / "src"
    monkeypatch.setattr(project_inventory, "skillsrc_context", lambda *_args: (root,))  # a root of paths.context: read for the context, outside the module
    _changed_in_the_window(project, monkeypatch, "core/src/main/java/demo/core/Counter.java", "edit")
    stop = _scan(project, monkeypatch, expect=2)
    assert stop["reason"] == "INVENTORY_INVALID", stop


def _left_out_file(project: Path, path: str) -> None:
    (project / path).parent.mkdir(parents=True, exist_ok=True)
    (project / path).write_bytes(b"PASSWORD=hunter2hunter2\n" if path.endswith(".env") else b"\x00\x01\x02 binary")


@pytest.mark.parametrize("path", ["api/src/main/resources/blob.dat", "api/.env"])
def test_a_left_out_file_changed_in_the_window_and_left_out_the_same_way_does_not_stop_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    project = _project(tmp_path)
    _left_out_file(project, path)  # a binary file that stays binary, a secret file that stays one: an application writes it
    _changed_in_the_window(project, monkeypatch, path, "edit")
    _digests(monkeypatch)
    assert _scan(project, monkeypatch)["status"] == "ok"


def test_a_scan_builds_the_inventory_at_most_twice_with_left_out_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _left_out_file(project, "api/src/main/resources/blob.dat")
    seen = _digests(monkeypatch)
    _scan(project, monkeypatch)
    assert len(seen) <= 2, seen
