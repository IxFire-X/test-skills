"""c10, step 2: the rows of ``ready`` about the machine of the module — the JDK the Gradle build asks for against ``JAVA_HOME``, and ``-n`` in the pytest settings without pytest-xdist.

Both are a warning (ВНИМАНИЕ), never a stop and never a lowering: Gradle finds a JDK beside ``JAVA_HOME`` and the settings may be met by an environment the row cannot see.  Nothing is started to say them."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests.helpers import MODULE_PYTHON
from tests.helpers_project import csv_project, write
from tools import project_inventory, ready

GRADLE = {"id": "app", "root": ".", "stack": {"language": "java", "build_tool": "gradle"}}
PYTEST = {"id": "app", "root": ".", "stack": {"language": "python", "build_tool": "pip"}, "test": {"framework": "pytest", "interpreter": ".venv/Scripts/python.exe"}}


@pytest.fixture(autouse=True)
def _nothing_is_started(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a row of ready about the machine starts no process")

    monkeypatch.setattr(subprocess, "run", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)


def _rows(project: Path, module: dict, name: str) -> list[dict]:
    return getattr(ready, name)(project, module)


# ---- the JDK of the build ---------------------------------------------------------------------------------------------------------------------

def test_a_build_that_asks_for_another_jdk_than_java_home_has_is_a_warning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, "build.gradle.kts", "kotlin {\n    jvmToolchain(17)\n}\n")
    monkeypatch.setenv("JAVA_HOME", str(tmp_path / "jdk-24.0.1"))
    [row] = _rows(tmp_path, GRADLE, "jdk_rows")
    assert row["level"] == "WARN" and row["block"] == "execution", row
    assert row["message"] == ("сборка просит JDK 17 (build.gradle.kts: jvmToolchain(17)), а в JAVA_HOME — JDK 24 (по имени папки JAVA_HOME); "
                              "Gradle возьмёт JDK 17, только если он установлен на машине")
    assert row["fix"] == "проверьте: gradlew -q javaToolchains; если JDK 17 там нет — установите его"


def test_the_toolchain_of_a_groovy_build_is_read_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, "build.gradle", "java {\n    toolchain {\n        languageVersion = JavaLanguageVersion.of(21)\n    }\n}\n")
    monkeypatch.setenv("JAVA_HOME", str(tmp_path / "jdk1.8.0_202"))
    [row] = _rows(tmp_path, GRADLE, "jdk_rows")
    assert row["message"].startswith("сборка просит JDK 21 (build.gradle: ") and "а в JAVA_HOME — JDK 8 (по имени папки JAVA_HOME)" in row["message"], row


@pytest.mark.parametrize("folder, major", [("jdk-17.0.9", 17), ("openjdk-24.0.1", 24), ("temurin-21", 21), ("jdk1.8.0_202", 8), ("java-17-openjdk-amd64", 17)])
def test_the_jdk_of_java_home_is_read_from_the_name_of_its_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, folder: str, major: int) -> None:
    write(tmp_path, "build.gradle.kts", "kotlin { jvmToolchain(11) }\n")
    monkeypatch.setenv("JAVA_HOME", str(tmp_path / folder))
    assert f"а в JAVA_HOME — JDK {major} (" in _rows(tmp_path, GRADLE, "jdk_rows")[0]["message"]


@pytest.mark.parametrize("home", ["jdk", "my-java", "current", None])
def test_a_folder_without_a_version_in_its_name_says_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, home: str | None) -> None:
    write(tmp_path, "build.gradle.kts", "kotlin { jvmToolchain(17) }\n")
    monkeypatch.delenv("JAVA_HOME", raising=False) if home is None else monkeypatch.setenv("JAVA_HOME", str(tmp_path / home))
    assert _rows(tmp_path, GRADLE, "jdk_rows") == []


def test_the_same_jdk_says_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, "build.gradle.kts", "kotlin { jvmToolchain(17) }\n")
    monkeypatch.setenv("JAVA_HOME", str(tmp_path / "jdk-17.0.9"))
    assert _rows(tmp_path, GRADLE, "jdk_rows") == []


def test_the_release_file_of_the_jdk_is_not_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, "build.gradle.kts", "kotlin { jvmToolchain(17) }\n")
    write(tmp_path / "jdk-24", "release", 'JAVA_VERSION="17.0.1"\n')
    monkeypatch.setenv("JAVA_HOME", str(tmp_path / "jdk-24"))
    assert "а в JAVA_HOME — JDK 24" in _rows(tmp_path, GRADLE, "jdk_rows")[0]["message"]


def test_a_build_without_a_toolchain_and_a_module_that_is_not_gradle_say_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JAVA_HOME", str(tmp_path / "jdk-24"))
    write(tmp_path, "build.gradle.kts", "plugins { java }\n")
    assert _rows(tmp_path, GRADLE, "jdk_rows") == []
    write(tmp_path, "build.gradle.kts", "kotlin { jvmToolchain(17) }\n")
    assert _rows(tmp_path, {**GRADLE, "stack": {"language": "java", "build_tool": "maven"}}, "jdk_rows") == []


# ---- -n without pytest-xdist ------------------------------------------------------------------------------------------------------------------

def _env(project: Path, *packages: str) -> None:
    write(project, ".venv/pyvenv.cfg", "home = elsewhere\ninclude-system-site-packages = false\n")
    write(project, ".venv/Lib/site-packages/pytest/__init__.py", "")
    for name in packages:
        write(project, f".venv/Lib/site-packages/{name}/__init__.py", "")


def test_n_in_the_settings_without_xdist_in_the_environment_is_a_warning(tmp_path: Path) -> None:
    write(tmp_path, "pyproject.toml", '[tool.pytest.ini_options]\naddopts = "-n auto --strict-markers"\n')
    _env(tmp_path)
    [row] = _rows(tmp_path, PYTEST, "xdist_rows")
    assert row["level"] == "WARN" and row["block"] == "execution", row
    assert row["message"] == "настройки pytest (pyproject.toml: addopts) требуют -n, а pytest-xdist в окружении модуля нет: запуск тестов упадёт с кодом 4"
    assert row["fix"] == "до запуска тестов установите pytest-xdist в окружение модуля или уберите -n из addopts"


@pytest.mark.parametrize("name, text", [("pytest.ini", "[pytest]\naddopts = -ra -n 4\n"), ("tox.ini", "[pytest]\naddopts =\n    -q\n    -nauto\n"),
                                        ("setup.cfg", "[tool:pytest]\naddopts = --numprocesses=2\n"),
                                        ("pyproject.toml", '[tool.pytest.ini_options]\naddopts = ["-q", "-n", "auto"]\n')])
def test_every_file_of_the_pytest_settings_and_every_form_of_the_option_is_read(tmp_path: Path, name: str, text: str) -> None:
    write(tmp_path, name, text)
    _env(tmp_path)
    assert f"({name}: addopts)" in _rows(tmp_path, PYTEST, "xdist_rows")[0]["message"]


def test_xdist_in_the_environment_says_nothing(tmp_path: Path) -> None:
    write(tmp_path, "pyproject.toml", '[tool.pytest.ini_options]\naddopts = "-n auto"\n')
    _env(tmp_path, "xdist")
    assert _rows(tmp_path, PYTEST, "xdist_rows") == []


@pytest.mark.parametrize("text", ['addopts = "--strict-markers"', 'addopts = "-p no:cacheprovider"', 'addopts = "--maxfail=1 -rA"'])
def test_settings_without_n_say_nothing(tmp_path: Path, text: str) -> None:
    write(tmp_path, "pyproject.toml", f"[tool.pytest.ini_options]\n{text}\n")
    _env(tmp_path)
    assert _rows(tmp_path, PYTEST, "xdist_rows") == []


def test_an_environment_the_row_cannot_see_says_nothing(tmp_path: Path) -> None:
    write(tmp_path, "pyproject.toml", '[tool.pytest.ini_options]\naddopts = "-n auto"\n')
    assert _rows(tmp_path, PYTEST, "xdist_rows") == []  # no environment of the module in the project
    _env(tmp_path)
    write(tmp_path, ".venv/Lib/site-packages/outside.pth", str(tmp_path.parent) + "\n")  # a path of the environment that lies outside the project
    assert _rows(tmp_path, PYTEST, "xdist_rows") == []
    (tmp_path / ".venv/Lib/site-packages/outside.pth").unlink()
    write(tmp_path, ".venv/pyvenv.cfg", "include-system-site-packages = true\n")  # the packages of the system may hold it
    assert _rows(tmp_path, PYTEST, "xdist_rows") == []


def test_an_environment_with_xdist_put_in_after_the_scan_changes_neither_the_runtime_nor_the_inventory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The row says «install pytest-xdist before the tests»: that install between ``materialize`` and ``ingest`` must break nothing the run binds (pinned: green on the tip)."""
    monkeypatch.undo()  # the inventory of a project may ask git: the guard of the rows is no part of this pin
    project = csv_project(tmp_path)
    runtime, inventory = project_inventory.runtime_identity(project, MODULE_PYTHON), json.dumps(project_inventory.build_inventory(project, project), sort_keys=True, default=str)
    write(project, ".venv/Lib/site-packages/xdist/__init__.py", "")
    write(project, ".venv/Lib/site-packages/pytest_xdist-3.5.0.dist-info/METADATA", "Name: pytest-xdist\n")
    assert project_inventory.runtime_identity(project, MODULE_PYTHON) == runtime
    assert json.dumps(project_inventory.build_inventory(project, project), sort_keys=True, default=str) == inventory


def test_ready_prints_both_rows_beside_the_build_of_a_module_that_runs_tests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = csv_project(tmp_path)
    for name in ("jdk_rows", "xdist_rows"):
        monkeypatch.setattr(ready, name, lambda _project, _module, name=name: [{"id": f"execution:{name}", "block": "execution", "level": "WARN", "message": name}])
    report = ready.check(project, [], "local-pilot-v1", None, None, "cases/zephyr.csv", None)
    assert {"execution:jdk_rows", "execution:xdist_rows"} <= {row["id"] for row in report["checks"]}, [row["id"] for row in report["checks"]]
