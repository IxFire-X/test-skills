"""A module with code is not lost: beside a declaration of a workspace, and under the id a person gave it; the tests of a module the run is not about are not read."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import discover_project as discovery
from tools import ready
from tools.init_skillsrc import ensure_skillsrc

POM = "<project><modelVersion>4.0.0</modelVersion><groupId>g</groupId><artifactId>{}</artifactId><version>1</version>{}</project>"
JUNIT4 = "package a;\nimport org.junit.Test;\npublic class ATest {\n    @Test public void x() {}\n}\n"


def _files(root: Path, **files: str) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


PYTHON = {"pyproject.toml": '[project]\nname = "a"\nversion = "1"\ndependencies = ["fastapi", "pytest"]\n', "app/main.py": "x = 1\n", "tests/test_a.py": "def test_a(): pass\n",
          "package.json": '{"workspaces": ["frontend"]}', "frontend/package.json": '{"name": "f"}', "frontend/src/a.ts": "let a = 1\n"}
GO = {"go.work": "go 1.22\nuse .\nuse ./tools/gen\n", "go.mod": "module a\n", "main.go": "package main\n", "tools/gen/go.mod": "module gen\n", "tools/gen/main.go": "package main\n"}


@pytest.mark.parametrize(("files", "roots"), [(PYTHON, [".", "frontend"]), (GO, [".", "tools/gen"])], ids=["package.json", "go.work"])
def test_the_main_module_beside_a_workspace_is_found(tmp_path: Path, files: dict[str, str], roots: list[str]) -> None:
    assert [module["root"] for module in discovery.discover_project(_files(tmp_path, **files))["modules"]] == roots


def test_a_pyproject_of_tools_beside_a_workspace_is_no_module(tmp_path: Path) -> None:
    """``full-stack-fastapi-template``: the pyproject of the root names the members of uv, the scripts beside it prepare a release."""
    files = {"pyproject.toml": '[dependency-groups]\ndev = ["typer"]\n\n[tool.uv.workspace]\nmembers = ["backend"]\n', "scripts/release.py": "x = 1\n",
             "backend/pyproject.toml": PYTHON["pyproject.toml"], "backend/app/main.py": "x = 1\n"}
    web = {name: text for name, text in PYTHON.items() if name.startswith(("package", "frontend"))}
    assert [module["root"] for module in discovery.discover_project(_files(tmp_path, **web, **files))["modules"]] == ["backend", "frontend"]


def test_a_pyproject_of_settings_alone_beside_a_workspace_is_the_module_of_its_code(tmp_path: Path) -> None:
    files = {**PYTHON, "pyproject.toml": "[tool.ruff]\nline-length = 100\n"}
    assert [module["root"] for module in discovery.discover_project(_files(tmp_path, **files))["modules"]] == [".", "frontend"]


def test_the_code_of_the_language_of_the_workspace_is_said_to_be_left_out_and_is_taken_by_name(tmp_path: Path) -> None:
    project = _files(tmp_path, **{"package.json": '{"workspaces": ["web"]}', "server/a.ts": "let a = 1\n", "web/package.json": '{"name": "w"}', "web/src/a.ts": "let a = 1\n"})
    found = discovery.discover_project(project)
    assert [module["root"] for module in found["modules"]] == ["web"] and any("--module" in line and "package.json" in line for line in found["warnings"]), found["warnings"]
    assert [module["root"] for module in discovery.discover_project(project, named=("root",))["modules"]] == [".", "web"]


def test_a_workspace_with_no_code_of_its_own_is_no_module(tmp_path: Path) -> None:
    project = _files(tmp_path, **{"package.json": '{"workspaces": ["web"]}', "jest.config.js": "x\n", "web/package.json": '{"name": "w"}', "web/src/a.ts": "let a = 1\n"})
    found = discovery.discover_project(project)
    assert [module["root"] for module in found["modules"]] == ["web"] and found["warnings"] == []


@pytest.mark.parametrize("module_id", ["backend", "back.end"])
def test_a_module_under_the_id_of_a_person_keeps_its_settings(tmp_path: Path, module_id: str) -> None:
    project = _files(tmp_path, **{"services/api/pyproject.toml": PYTHON["pyproject.toml"], "services/api/src/a.py": "x = 1\n", "services/api/tests/test_a.py": "def test_a(): pass\n"})
    assert ensure_skillsrc(project, {}, True)["status"] == "created"
    path = project / ".skillsrc"
    document = json.loads(path.read_text(encoding="utf-8"))
    [module] = document["modules"]
    module.update(id=module_id, service_url_env="STAND_URL")
    module["paths"]["exclude"] = ["**/gen/**"]
    module["test"]["level"] = "stand"
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    assert ensure_skillsrc(project, {}, False)["status"] == "unchanged"


@pytest.mark.parametrize(("change", "modules"), [
    ("a folder of that name appears", [("api", "api", None), ("backend", "backend", ["docs/**"])]),  # one id of two modules would not be written
    ("the folder is renamed to the id", [("api", "api", ["docs/**"])]),  # as before: the id finds the settings of a folder that moved
    ("nothing", [("api", "backend", ["docs/**"])]),
], ids=["a second folder of that name", "a moved folder", "as it was"])
def test_the_id_of_a_person_goes_to_one_folder(tmp_path: Path, change: str, modules: list[tuple[str, str, list[str] | None]]) -> None:
    jupiter = "<dependencies><dependency><groupId>org.junit.jupiter</groupId><artifactId>junit-jupiter</artifactId></dependency></dependencies>"
    maven = {"pom.xml": POM.format("a", jupiter), "src/main/java/A.java": "class A {}\n", "mvnw": "", "mvnw.cmd": ""}
    project = _files(tmp_path, **{f"backend/{name}": text for name, text in maven.items()}, **{"docs/a.md": "# a\n"})
    assert ensure_skillsrc(project, {}, True)["status"] == "created"
    path = project / ".skillsrc"
    document = json.loads(path.read_text(encoding="utf-8"))
    [module] = document["modules"]
    module["id"] = "api"
    module["paths"]["exclude"] = ["docs/**"]
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    if change == "a folder of that name appears":
        _files(project, **{f"api/{name}": text for name, text in maven.items()})
    elif change == "the folder is renamed to the id":
        (project / "backend").rename(project / "api")
    found = ensure_skillsrc(project, {}, False)
    if found["status"] != "unchanged":
        proposal = found["proposal"]
        approval = {"approval_id": "a1", "original_digest": proposal["original_digest"], "proposed_digest": proposal["proposed_digest"]}
        (project / "evidence").mkdir()
        done = ensure_skillsrc(project, {}, True, replacement_approval=approval, immutable_evidence_dir=project / "evidence")
        assert done["status"] == "updated", (done.get("errors"), done.get("_message"))
    written = json.loads(path.read_text(encoding="utf-8"))["modules"]
    assert sorted((module["id"], module["root"], module["paths"].get("exclude")) for module in written) == modules


def _reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    real = discovery.other_java_tests
    monkeypatch.setattr(discovery, "other_java_tests", lambda module, project: (seen.append(Path(module).name), real(module, project))[1])
    return seen


def _two_java(root: Path) -> Path:
    return _files(root, **{f"{name}/{path}": text for name in ("core", "old") for path, text in
                           {"pom.xml": POM.format(name, "<dependencies><dependency><groupId>junit</groupId><artifactId>junit</artifactId></dependency></dependencies>"), "src/main/java/a/A.java": "package a;\nclass A {}\n", "src/test/java/a/ATest.java": JUNIT4, "docs/req.md": "Поле обязательно.\n"}.items()})


def test_the_tests_are_not_read_for_junit_4_in_a_run_of_cases_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _reads(monkeypatch)
    ready.check(_two_java(tmp_path), ["core/docs/req.md"], "cases-only-v1")
    assert seen == []


def test_the_tests_are_read_for_junit_4_only_in_the_module_of_the_task(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _reads(monkeypatch)
    report = ready.check(_two_java(tmp_path), ["core/docs/req.md"], "local-pilot-v1")
    assert set(seen) == {"core"} and any("JUnit 4" in row["message"] for row in report["checks"]), report["checks"]


def test_a_module_outside_the_task_is_not_written_down_as_junit_5(tmp_path: Path) -> None:
    project = _two_java(tmp_path)
    assert ensure_skillsrc(project, {}, True, selected_module="core", autotests=False)["status"] == "created"
    assert all("test" not in module for module in json.loads((project / ".skillsrc").read_text(encoding="utf-8"))["modules"])


def test_a_run_of_cases_only_looks_at_the_project_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    looks: list[object] = []
    real = discovery.discover_project

    def counted(*args: object, **kwargs: object) -> object:
        looks.append(args)
        return real(*args, **kwargs)

    for module in ("tools.scan_plan.discover_project", "tools.init_skillsrc"):
        monkeypatch.setattr(f"{module}.discover_project", counted)
    ready.check(_two_java(tmp_path), ["core/docs/req.md"], "cases-only-v1")
    assert len(looks) == 1, len(looks)


JAVA = "class A {}\n"
TOOLS_OF_THE_ROOT = {"package.json": '{"devDependencies": {"husky": "1"}}', "deploy/k6/load.js": "export default 1\n"}
AGGREGATOR = {"pom.xml": POM.format("a", "<packaging>pom</packaging><modules><module>api</module></modules>"), "api/pom.xml": POM.format("api", ""), "api/src/main/java/A.java": JAVA}
GRADLE = {"settings.gradle": "include 'api', 'core'", "build.gradle": "", "api/build.gradle": "", "api/src/main/java/A.java": JAVA, "core/build.gradle": "", "core/src/main/java/A.java": JAVA}


@pytest.mark.parametrize(("files", "modules"), [
    ({**AGGREGATOR, **TOOLS_OF_THE_ROOT}, [("api", "java")]),
    ({**GRADLE, **TOOLS_OF_THE_ROOT}, [("api", "java"), ("core", "java")]),
    (AGGREGATOR, [("api", "java")]),
    (GRADLE, [("api", "java"), ("core", "java")]),
    ({**GRADLE, "src/main/java/A.java": JAVA}, [(".", "java"), ("api", "java"), ("core", "java")]),
    ({"pom.xml": POM.format("a", ""), "src/main/java/A.java": JAVA, "package.json": TOOLS_OF_THE_ROOT["package.json"]}, [(".", "java")]),
    ({"package.json": '{"name": "a"}', "src/index.js": "1\n"}, [(".", "typescript")]),
    ({"package.json": '{"workspaces": ["packages/*"]}', "packages/a/package.json": "{}", "packages/a/src/i.js": "1\n"}, [("packages/a", "typescript")]),
], ids=["Maven of modules with tools in the root", "Gradle of modules with tools in the root", "Maven of modules", "Gradle of modules", "Gradle with code in the root",
        "one Maven module with tools", "one Node package", "a workspace of Node"])
def test_a_build_that_lists_modules_is_no_module_for_the_tools_beside_it(tmp_path: Path, files: dict[str, str], modules: list[tuple[str, str]]) -> None:
    found = discovery.discover_project(_files(tmp_path, **files))["modules"]
    assert [(module["root"], module["stack"].get("language")) for module in found] == modules

