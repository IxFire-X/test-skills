"""c4: the baseline binds what the tests and the build TAKE (a jar, a native library, the pin of versions) and compares the secret files whatever the scan found.

Not bound: what the build and the tests PRODUCE (``.class``, ``.pyc``, ``.o``, ``.a``, ``.exe``), pictures, archives, the lock a running program leaves."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.helpers import MODULE_PYTHON, build_phase_two_baseline
from tests.helpers_mode_b import autotest_run, module_python, reviewed_inputs
from tests.test_c4_links import Watch, _link
from tests.test_own_files_secret_baseline import GENERATED
from tools import exec_commands, project_inventory, run_pipeline
from tools.names import PROFILE_CASES_ONLY
from tools.project_inventory import InventoryError, baseline_blockers, build_inventory, validate_execution_baseline
from tools.run_scan import HostStop

JAR, JAR_TWO = b"PK\x03\x04\x00 jar-bytes-7731", b"PK\x03\x04\x00 jar-bytes-7732!"  # a binary has a zero byte: the inventory leaves it out by its content as well
PASSWORD = b'def test_x():\n    password = "Other-Pass-1a2b3c"\n'
PINS = ["poetry.lock", "uv.lock", "Pipfile.lock", "pdm.lock", "yarn.lock", "bun.lock", "Cargo.lock", "Gemfile.lock", "composer.lock", "flake.lock",
        "requirements.lock", "requirements-dev.lock", "pixi.lock"]
LOADED = ["lib/dep.jar", "libs/native.so", "libs/native.dll", "libs/native.dylib", "libs/ext.pyd", "libs/libfoo.so.1", "libs/libfoo.so.1.2.3"]
PRODUCTS = ["bin/Main.class", "lib/m.pyc", "native/a.o", "native/liba.a", "tools/run.exe", "img/logo.png", "docs/a.zip", "data/x.bin", "deploy/app.war",
            "data/blob.dat", "libs/libfoo.so.old", "libs/libfoo.so1", "libs/liba.so.1.bak"]  # the last four: left out by their content, no library by their name
MADE_BY_THE_BUILD = [*PINS, ".mvn/wrapper/maven-wrapper.jar", "gradle/wrapper/gradle-wrapper.jar"]


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _project(tmp_path: Path, files: dict[str, bytes] | None = None, profile: str = "local-pilot-v1") -> tuple[Path, dict]:
    project = tmp_path / "project"
    project.mkdir()
    _write(project, files or {})
    identity = {"project": str(project.resolve()), "module": ".", "policy_profile": profile}
    return project.resolve(), build_phase_two_baseline(project, identity, skill_pack_root=project / ".pilot-runs")


def _write(project: Path, files: dict[str, bytes]) -> None:
    for name, data in files.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_bytes(data)


def _verdict(project: Path, baseline: dict) -> dict:
    inventory = build_inventory(project, project, generated_roots=(project / ".pilot-runs",))
    return validate_execution_baseline(baseline, inventory, runtime_identity_value=baseline["interpreter_identity"], project_root=project)


def _without(baseline: dict, *keys: str) -> dict:
    """The baseline of 0.9.2: without the new keys, sealed again."""
    body = {key: value for key, value in baseline.items() if key not in keys and key != "digest"}
    return {**body, "digest": project_inventory._digest(body)}


@pytest.mark.parametrize("name", LOADED)
def test_the_baseline_binds_what_the_tests_load_by_fingerprint_only(tmp_path: Path, name: str) -> None:
    _project_root, baseline = _project(tmp_path, {name: JAR})
    assert baseline["binary_inputs"] == [{"project_path": name, "content_digest": _digest(JAR), "byte_count": len(JAR)}]
    assert "jar-bytes-7731" not in json.dumps(baseline)


@pytest.mark.parametrize("name", PINS)
def test_the_baseline_binds_a_pin_of_versions_by_its_name(tmp_path: Path, name: str) -> None:
    _project_root, baseline = _project(tmp_path, {name: b"a = 1\n"})
    assert [row["project_path"] for row in baseline["binary_inputs"]] == [name]


@pytest.mark.parametrize("name", PRODUCTS)
def test_the_baseline_binds_no_product_of_the_build_nor_a_picture(tmp_path: Path, name: str) -> None:
    _project_root, baseline = _project(tmp_path, {name: JAR})
    assert baseline["binary_inputs"] == []


def test_the_lock_of_a_running_program_is_no_pin(tmp_path: Path) -> None:
    _project_root, baseline = _project(tmp_path, {"data/app.mv.db.lock": b"x", "other.lock": b"y"})
    assert baseline["binary_inputs"] == []


def test_a_pin_the_inventory_reads_already_stays_an_input_of_the_inventory(tmp_path: Path) -> None:
    project, baseline = _project(tmp_path, {"pnpm-lock.yaml": b"lockfileVersion: 9\n", "gradle.lockfile": b"a:b:1=x\n", "package-lock.json": b"{}\n"})
    assert {"pnpm-lock.yaml", "gradle.lockfile", "package-lock.json"} <= {row["project_path"] for row in baseline["inputs"]}
    assert baseline["binary_inputs"] == []


def test_a_jar_of_a_context_root_outside_the_module_is_not_bound(tmp_path: Path) -> None:
    project = tmp_path / "project"
    _write(project, {"mod/src/a.py": b"x = 1\n", "shared/lib/x.jar": JAR})
    (project / ".skillsrc").write_text(json.dumps({
        "schema_version": "5.0.0", "version": "3.0", "project": {"name": "p"}, "discovery": {"on_missing": "automatic", "conflict_policy": "ask_user"},
        "modules": [{"id": "mod", "root": "mod", "stack": {"language": "python", "build_tool": "pip"}, "paths": {"source": ["src"], "tests": ["tests"], "context": ["shared"]},
                     "detected_from": ["pyproject.toml"]}],
    }), encoding="utf-8")
    inventory = build_inventory(project, project / "mod")
    assert "shared/lib/x.jar" in {row["project_path"] for row in inventory["exclusions"]}
    assert project_inventory._execution_inputs(project, inventory, project_inventory._binary_exclusion_is_execution_significant) == ([], [])


@pytest.mark.parametrize("change", ["edit", "add", "remove"])
def test_a_jar_that_moved_after_scan_is_a_drift_naming_it(tmp_path: Path, change: str) -> None:
    project, baseline = _project(tmp_path, {"lib/dep.jar": JAR} if change != "add" else {})
    assert _verdict(project, baseline)["status"] == "UNCHANGED"
    if change == "remove":
        (project / "lib" / "dep.jar").unlink()
    else:
        _write(project, {"lib/dep.jar": JAR_TWO})
    assert _verdict(project, baseline) == {"status": "DECLARED_INPUT_DRIFT", "requires_child_attempt": True, "changed": ["lib/dep.jar"]}


def test_a_changed_pin_is_a_drift_naming_it(tmp_path: Path) -> None:
    project, baseline = _project(tmp_path, {"poetry.lock": b"a = 1\n"})
    _write(project, {"poetry.lock": b"a = 2\n"})
    assert _verdict(project, baseline)["changed"] == ["poetry.lock"]


@pytest.mark.parametrize("name", [*PRODUCTS, "data/app.mv.db.lock"])
def test_a_product_a_picture_or_a_running_lock_that_moved_is_no_drift(tmp_path: Path, name: str) -> None:
    project, baseline = _project(tmp_path, {"keep/x.txt": b"x"})
    _write(project, {name: JAR})
    assert _verdict(project, baseline)["status"] == "UNCHANGED"


@pytest.mark.parametrize("name", ["logs/app.log", "app.log.1", "orders/logs/app.log.2026-12-25.0", "tests/logs/run.log", "src/logs/debug.log"])
def test_a_log_the_application_writes_is_no_drift(tmp_path: Path, name: str) -> None:
    project, baseline = _project(tmp_path, {name: b"started\n"})
    _write(project, {name: b"started\nserved\n", "logs/new.log": b"started\n"})
    assert _verdict(project, baseline)["status"] == "UNCHANGED"


@pytest.mark.parametrize("name", ["app/app.log", "data/app.log", "src/main/a.log"])
def test_a_log_beside_the_code_is_no_drift_while_it_only_grows(tmp_path: Path, name: str) -> None:
    project, baseline = _project(tmp_path, {name: b"started\nready\n"})
    _write(project, {name: b"started\nready\nserved\n", "app/new.log": b"started\n"})
    assert _verdict(project, baseline)["status"] == "UNCHANGED"
    _write(project, {name: b"started\n"})
    assert _verdict(project, baseline)["changed"] == [name]


def test_the_results_of_allure_are_no_drift(tmp_path: Path) -> None:
    project, baseline = _project(tmp_path, {"allure-results/a-result.json": b"{}"})
    _write(project, {"allure-results/b-result.json": b"{}"})
    assert _verdict(project, baseline)["status"] == "UNCHANGED"
    _write(project, {"src/main/resources/allure-report/page.ftl": b"x"})  # among the sources the name is a folder of the project
    assert _verdict(project, baseline)["changed"] == ["src/main/resources/allure-report/page.ftl"]


@pytest.mark.parametrize("name", ["src/main/resources/a.log", "tests/data/a.log", "data/sample.log", "examples/logs/access.log", "logs/audit.log.py"])
def test_a_log_the_tests_read_is_an_input(tmp_path: Path, name: str) -> None:
    project, baseline = _project(tmp_path, {name: b"one\n"})
    _write(project, {name: b"two\n"})
    assert _verdict(project, baseline)["changed"] == [name]


def test_a_cases_only_baseline_binds_and_reads_nothing_of_them(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    read: list[str] = []
    real = project_inventory._content_digest
    monkeypatch.setattr(project_inventory, "_content_digest", lambda path: read.append(Path(path).name) or real(path))
    _project_root, baseline = _project(tmp_path, {"lib/dep.jar": JAR, "poetry.lock": b"a\n"}, profile=PROFILE_CASES_ONLY)
    assert "binary_inputs" not in baseline and "secret_inputs" not in baseline and "reparse_paths" not in baseline
    assert "dep.jar" not in read and "poetry.lock" not in read


def test_a_baseline_without_the_new_keys_reads_as_before(tmp_path: Path) -> None:
    project, baseline = _project(tmp_path, {"lib/dep.jar": JAR})
    old = _without(baseline, "binary_inputs", "secret_inputs", "reparse_paths")
    _write(project, {"lib/dep.jar": JAR_TWO, "tests/test_other.py": PASSWORD})
    assert _verdict(project, old)["status"] == "UNCHANGED"


def test_an_unreadable_jar_is_a_blocker_and_refuses_the_baseline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, _baseline = _project(tmp_path, {"lib/dep.jar": JAR})
    real = project_inventory._content_digest

    def busy(path: Path) -> str:
        if Path(path).suffix == ".jar":
            raise OSError("in use")
        return real(path)

    monkeypatch.setattr(project_inventory, "_content_digest", busy)
    inventory = build_inventory(project, project, generated_roots=(project / ".pilot-runs",))
    rows = baseline_blockers(project, inventory, {"paths": {"tests": ["tests"]}}, "local-pilot-v1")
    assert [row["file"] for row in rows] == ["lib/dep.jar"]
    assert rows[0]["reason"] == "файл, от которого зависит запуск тестов (.jar, .so, файл закрепления версий), не читается"
    assert rows[0]["fix"] == "дайте файлу право на чтение или уберите его из модуля и повторите ready"
    (tmp_path / "again").mkdir()
    with pytest.raises(InventoryError, match="BASELINE_INCOMPLETE"):
        _project(tmp_path / "again", {"lib/dep.jar": JAR})


def test_the_baseline_keeps_an_empty_list_of_secret_inputs(tmp_path: Path) -> None:
    _project_root, baseline = _project(tmp_path, {"lib/dep.jar": JAR})
    assert baseline["secret_inputs"] == [] and baseline["reparse_paths"] == []


def test_a_new_foreign_password_file_is_a_drift_when_the_scan_found_none(tmp_path: Path) -> None:
    project, baseline = _project(tmp_path, {"tests/test_one.py": b"def test_a():\n    assert True\n"})
    _write(project, {"tests/test_other.py": PASSWORD})
    assert _verdict(project, baseline) == {"status": "DECLARED_INPUT_DRIFT", "requires_child_attempt": True, "changed": ["tests/test_other.py"]}


# ---- the commands: status and materialize ---------------------------------------------------------

def _changed(project: Path, root: Path) -> list[str]:
    found = run_pipeline.status_result(project, root.name)
    return sorted((found.get("drift") or {}).get("changed") or [])


@pytest.mark.parametrize("name,first,second", [("lib/dep.jar", b"PK\x03\x04 one", b"PK\x03\x04 two!"), ("poetry.lock", b"a = 1\n", b"a = 2\n"),
                                               ("libs/native.so", b"\x7fELF1", b"\x7fELF22")])
def test_status_names_a_changed_input_the_inventory_leaves_out(tmp_path: Path, name: str, first: bytes, second: bytes) -> None:
    _write(tmp_path, {name: first})
    run = autotest_run(tmp_path)
    assert _changed(tmp_path, run["root"]) == []
    _write(tmp_path, {name: second})
    assert _changed(tmp_path, run["root"]) == [name]


def test_status_names_a_new_foreign_file_with_a_password(tmp_path: Path) -> None:
    run = autotest_run(tmp_path)
    (tmp_path / "tests" / "test_other.py").write_bytes(PASSWORD)
    assert _changed(tmp_path, run["root"]) == ["tests/test_other.py"]


def _prepared(tmp_path: Path, files: dict[str, bytes]) -> tuple[Path, SimpleNamespace]:
    fixture = Path(__file__).parent / "fixtures" / "projects" / "python-pytest"
    project = tmp_path / "project"
    shutil.copytree(fixture, project)
    _write(project, files)
    (project / ".skillsrc").write_text(json.dumps({
        "schema_version": "5.0.0", "version": "3.0", "project": {"name": "fixture"},
        "discovery": {"on_missing": "automatic", "conflict_policy": "ask_user"},
        "modules": [{
            "id": "python-pytest", "root": ".", "stack": {"language": "python", "build_tool": "pip"},
            "paths": {"source": ["src"], "tests": ["tests"]},
            "test": {"framework": "pytest", "adapter_id": "pytest:selected-symbols-v1", "interpreter": MODULE_PYTHON, "build_profile": "default", "adapter_parameters": {}},
            "detected_from": ["pyproject.toml"],
        }],
    }, ensure_ascii=False), encoding="utf-8")
    module_python(project)
    *_rest, run_root, _attempt, _auth, _delta = reviewed_inputs(project, materialize=False, generated_content=GENERATED)
    return project, SimpleNamespace(project=str(project), run=run_root.name, module="python-pytest", language=None, target=None, reports=None, no_reports=False, reason=None, restore=False)


def _materialize(args: SimpleNamespace, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict]:
    capsys.readouterr()
    code = exec_commands.cmd_materialize(args)
    return code, json.loads(capsys.readouterr().out)


def test_a_changed_pin_stops_materialize(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, args = _prepared(tmp_path, {"poetry.lock": b"a = 1\n"})
    (project / "poetry.lock").write_bytes(b"a = 2\n")
    code, out = _materialize(args, capsys)
    assert code != 0 and "BASELINE_DRIFT" in json.dumps(out), out
    assert "poetry.lock" in json.dumps(out, ensure_ascii=False), out


def test_a_new_foreign_password_file_stops_materialize_when_the_scan_found_none(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, args = _prepared(tmp_path, {})
    (project / "tests" / "test_other.py").write_bytes(PASSWORD)
    code, out = _materialize(args, capsys)
    assert code != 0 and "BASELINE_DRIFT" in json.dumps(out), out
    assert "tests/test_other.py" in json.dumps(out, ensure_ascii=False), out


def test_a_test_of_the_package_with_a_password_passes_when_the_scan_found_no_secret(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The correction of 0.9.2 (fx40) stays: the own file is subtracted before the comparison, with the list empty as with it filled."""
    project, args = _prepared(tmp_path, {})
    code, out = _materialize(args, capsys)
    assert code == 0, out
    assert (project / "tests" / "test_generated.py").is_file()
    assert _changed(project, Path(project / ".pilot-runs" / args.run)) == []


# ---- round 2 of the review: what the build makes itself, a link that came into the module, one rule at ingest ------------

@pytest.mark.parametrize("name", MADE_BY_THE_BUILD)
def test_a_pin_or_a_wrapper_jar_the_build_makes_is_no_drift_when_it_was_not_there_at_scan(tmp_path: Path, name: str) -> None:
    project, baseline = _project(tmp_path, {"keep/x.txt": b"x"})
    _write(project, {name: JAR})
    assert _verdict(project, baseline)["status"] == "UNCHANGED"


@pytest.mark.parametrize("name", ["lib/dep.jar", "libs/native.so", "libs/native.dll", "libs/native.dylib", "libs/ext.pyd", "libs/libfoo.so.1",
                                  "sub/gradle/wrapper/gradle-wrapper.jar", ".mvn/wrapper/gradle-wrapper.jar", "gradle-wrapper.jar", "gradle/wrapper/maven-wrapper.jar"])
def test_any_other_library_that_came_after_scan_is_a_drift_naming_it(tmp_path: Path, name: str) -> None:
    project, baseline = _project(tmp_path, {"keep/x.txt": b"x"})
    _write(project, {name: JAR})
    assert _verdict(project, baseline) == {"status": "DECLARED_INPUT_DRIFT", "requires_child_attempt": True, "changed": [name]}


@pytest.mark.parametrize("change", ["edit", "remove"])
@pytest.mark.parametrize("name", ["poetry.lock", "pixi.lock", ".mvn/wrapper/maven-wrapper.jar", "gradle/wrapper/gradle-wrapper.jar"])
def test_what_the_build_makes_is_a_drift_when_it_was_there_at_scan_and_moved(tmp_path: Path, name: str, change: str) -> None:
    project, baseline = _project(tmp_path, {name: JAR})
    if change == "edit":
        _write(project, {name: JAR_TWO})
    else:
        (project / name).unlink()
    assert _verdict(project, baseline)["changed"] == [name]


def test_a_pin_made_by_the_build_does_not_hide_the_jar_that_moved_with_it(tmp_path: Path) -> None:
    project, baseline = _project(tmp_path, {"lib/dep.jar": JAR})
    _write(project, {"uv.lock": b"a = 1\n", "lib/dep.jar": JAR_TWO})
    assert _verdict(project, baseline)["changed"] == ["lib/dep.jar"]


def test_status_does_not_name_a_pin_or_a_wrapper_jar_the_build_made(tmp_path: Path) -> None:
    run = autotest_run(tmp_path)
    _write(tmp_path, {"uv.lock": b"a = 1\n", "gradle/wrapper/gradle-wrapper.jar": JAR})
    assert _changed(tmp_path, run["root"]) == []


def test_materialize_goes_on_when_the_build_made_a_pin_before_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, args = _prepared(tmp_path, {})
    _write(project, {"uv.lock": b"a = 1\n", ".mvn/wrapper/maven-wrapper.jar": JAR})
    code, out = _materialize(args, capsys)
    assert code == 0, out


def _revalidation(project: Path, args: SimpleNamespace) -> HostStop | None:
    """What ingest asks twice (before the start and after the tests ran) and materialize once: the one revalidation of the baseline."""
    coordinates = exec_commands._validated_execution_coordinates(project, args.run)
    request = SimpleNamespace(adapter_id="pytest:selected-symbols-v1", build_profile="default", typed_parameters={}, executable="")
    try:
        exec_commands._revalidate_execution_baseline(coordinates, request)
    except HostStop as stop:
        return stop
    return None


def test_the_revalidation_of_ingest_lets_a_pin_made_by_the_build_pass_and_stops_another_jar(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, args = _prepared(tmp_path, {})
    assert _materialize(args, capsys)[0] == 0  # the delta of the generated tests is on the receipt from here, as at ingest
    assert _revalidation(project, args) is None
    _write(project, {"uv.lock": b"a = 1\n"})
    assert _revalidation(project, args) is None
    _write(project, {"libs/dep.jar": JAR})
    stop = _revalidation(project, args)
    assert stop is not None and stop.code == "BASELINE_DRIFT" and "libs/dep.jar" in str(stop)


@pytest.mark.parametrize("name", ["tests/tmp/out.txt", "tests/tmp/server.pem"])
def test_a_new_file_where_the_tests_write_stops_the_revalidation_whether_it_is_a_secret_or_not(tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str) -> None:
    """One rule: the new ordinary file was a drift at ingest in 0.9.2 already; the key a test writes is not let through and not stopped otherwise."""
    project, args = _prepared(tmp_path, {})
    assert _materialize(args, capsys)[0] == 0
    _write(project, {name: b"-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n" if name.endswith(".pem") else b"out\n"})
    stop = _revalidation(project, args)
    assert stop is not None and stop.code == "BASELINE_DRIFT" and name in str(stop)


# a link that came into the module after scan: pytest runs the ``conftest.py`` behind it

def _outside(tmp_path: Path) -> Path:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "conftest.py").write_text("X = 1\n", encoding="utf-8")
    return outside


@pytest.mark.parametrize("kind", ["junction", "symlink"])
def test_a_link_that_came_into_the_module_after_scan_is_a_drift_naming_its_path(tmp_path: Path, kind: str) -> None:
    outside = _outside(tmp_path)
    project, baseline = _project(tmp_path, {"tests/test_a.py": b"def test_a():\n    assert True\n"})
    _link(project / "tests" / "shared", outside, kind)
    assert _verdict(project, baseline) == {"status": "DECLARED_INPUT_DRIFT", "requires_child_attempt": True, "changed": ["tests/shared"]}


def test_a_link_to_a_file_that_came_into_the_module_after_scan_is_a_drift_naming_its_path(tmp_path: Path) -> None:
    outside = _outside(tmp_path)
    project, baseline = _project(tmp_path, {"tests/test_a.py": b"def test_a():\n    assert True\n"})
    _link(project / "tests" / "conftest.py", outside / "conftest.py", "symlink")
    assert _verdict(project, baseline)["changed"] == ["tests/conftest.py"]


@pytest.mark.parametrize("kind", ["junction", "symlink"])
def test_a_link_that_was_there_at_scan_is_no_drift_while_it_stays_and_a_drift_when_it_goes(tmp_path: Path, kind: str) -> None:
    outside = _outside(tmp_path)
    project = tmp_path / "project"
    (project / "tests").mkdir(parents=True)
    _link(project / "tests" / "shared", outside, kind)
    project = project.resolve()
    baseline = build_phase_two_baseline(project, {"project": str(project), "module": ".", "policy_profile": "local-pilot-v1"}, skill_pack_root=project / ".pilot-runs")
    assert baseline["reparse_paths"] == ["tests/shared"]
    assert _verdict(project, baseline)["status"] == "UNCHANGED"
    (os.rmdir if os.name == "nt" else os.unlink)(project / "tests" / "shared")  # a link to a folder goes by rmdir on Windows
    assert _verdict(project, baseline)["changed"] == ["tests/shared"]


def test_the_list_of_links_holds_paths_and_the_target_of_a_link_is_not_touched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    outside = _outside(tmp_path)
    project, baseline = _project(tmp_path, {"tests/test_a.py": b"def test_a():\n    assert True\n"})
    _link(project / "tests" / "shared", outside, "symlink")
    watch = Watch(monkeypatch).on(project / "tests" / "shared", outside)
    assert _verdict(project, baseline)["changed"] == ["tests/shared"]
    assert watch.hits == []
    assert "outside" not in json.dumps(baseline)


def test_a_baseline_without_the_list_of_links_reads_as_before(tmp_path: Path) -> None:
    outside = _outside(tmp_path)
    project, baseline = _project(tmp_path, {"tests/test_a.py": b"def test_a():\n    assert True\n"})
    _link(project / "tests" / "shared", outside, "symlink")
    assert _verdict(project, _without(baseline, "reparse_paths"))["status"] == "UNCHANGED"


def test_only_the_links_inside_the_module_are_listed() -> None:
    rows = [{"project_path": path, "reason_code": "REPARSE_ESCAPE"} for path in ("mod/tests/shared", "other/x", "mod")] + [{"project_path": "mod/a.pyc", "reason_code": "BINARY_OR_GENERATED"}]
    assert project_inventory._reparse_paths({"module": "mod", "exclusions": rows}) == ["mod", "mod/tests/shared"]
    assert project_inventory._reparse_paths({"module": ".", "exclusions": rows}) == ["mod", "mod/tests/shared", "other/x"]


def test_status_names_a_link_that_came_into_the_module_after_scan(tmp_path: Path) -> None:
    run = autotest_run(tmp_path)
    outside = tmp_path.parent / (tmp_path.name + "-outside")
    outside.mkdir()
    _link(tmp_path / "tests" / "shared", outside, "symlink")
    assert _changed(tmp_path, run["root"]) == ["tests/shared"]


def test_a_new_link_in_the_module_stops_materialize(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, args = _prepared(tmp_path, {})
    outside = tmp_path.parent / (tmp_path.name + "-outside")
    outside.mkdir()
    _link(project / "tests" / "shared", outside, "symlink")
    code, out = _materialize(args, capsys)
    assert code != 0 and "BASELINE_DRIFT" in json.dumps(out) and "tests/shared" in json.dumps(out, ensure_ascii=False), out
