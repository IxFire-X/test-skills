"""Projects on disk the tests of many files scan: .skillsrc, sources, documents, CSV, OpenSpec (moved out of tests/test_*.py, v0.9 step 0.3)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.helpers import MODULE_PYTHON
from tools.init_skillsrc import _payload


# ---- from tests/test_phase2_scan.py --------------------------------------------------------------

def nested_skillsrc() -> bytes:
    document = {
        "schema_version": "5.0.0", "version": "3.0", "project": {"name": "demo"},
        "discovery": {"on_missing": "automatic", "conflict_policy": "ask_user"},
        "modules": [{
            "id": "nested", "root": "services/api", "stack": {"language": "python", "build_tool": "pip"},
            "paths": {"source": ["src"], "tests": ["tests"]},
            "test": {"framework": "pytest", "adapter_id": "pytest:selected-symbols-v1", "interpreter": ".venv/Scripts/python.exe", "build_profile": "default", "adapter_parameters": {}},
            "detected_from": ["services/api/pyproject.toml"],
        }],
    }
    return _payload(document)


NESTED_DOC = "services/api/docs/feature.md"  # the requirements of the nested module: a scan without a document is refused (DOCS_REQUIRED)


def nested_args(project: Path, target: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(project=str(project), module="nested", target=target, docs=[NESTED_DOC])


def nested_project(tmp_path: Path) -> tuple[Path, Path]:
    project = tmp_path / "project"
    module = project / "services" / "api"
    (module / "src").mkdir(parents=True)
    (project / ".skillsrc").write_bytes(nested_skillsrc())
    (module / "pyproject.toml").write_text("[project]\nname = 'api'\n", encoding="utf-8")
    (project / NESTED_DOC).parent.mkdir(parents=True, exist_ok=True)
    (project / NESTED_DOC).write_text("Требование: пользователь видит список.\n", encoding="utf-8")
    runtime = module / ".venv" / "Scripts" / "python.exe"
    runtime.parent.mkdir(parents=True)
    runtime.write_bytes(b"fixture-runtime-v1")
    return project, module


# ---- from tests/test_first_run.py ----------------------------------------------------------------

POM = """<project><modelVersion>4.0.0</modelVersion><groupId>x</groupId><artifactId>app</artifactId><version>1</version>
<dependencies><dependency><groupId>org.junit.jupiter</groupId><artifactId>junit-jupiter</artifactId><version>5.10.0</version>
<scope>test</scope></dependency></dependencies></project>
"""


def write(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def python_project(tmp_path: Path, *, runtime: bool) -> Path:
    project = tmp_path / "project"
    module = project / "services" / "api"
    write(module, "src/app.py", "X = 1\n")
    write(module, "pyproject.toml", "[project]\nname = 'api'\n")
    write(project, "services/api/docs/feature.md", "Пользователь видит список.\n")
    (project / ".skillsrc").write_bytes(nested_skillsrc())
    if runtime:
        write(module, ".venv/Scripts/python.exe", "fixture-runtime-v1")
    return project


def java_project(tmp_path: Path) -> Path:
    project = tmp_path / "java"
    write(project, "pom.xml", POM)
    write(project, "src/main/java/x/App.java", "package x;\npublic class App {}\n")
    write(project, "src/test/java/x/AppTest.java", "package x;\nclass AppTest {}\n")
    write(project, "docs/feature.md", "Требование.\n")
    return project


def fake_mvn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    bin_dir = tmp_path / "bin"
    launcher = write(bin_dir, "mvn.cmd" if os.name == "nt" else "mvn", "@echo off\n" if os.name == "nt" else "#!/bin/sh\n")
    if os.name != "nt":
        launcher.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    return launcher


# ---- from tests/test_scan_exclusions.py ----------------------------------------------------------

JAVA = "package com.x;\n\npublic class Foo {\n}\n"


def write_source(root: Path, relative: str, text: str = JAVA) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# ---- from tests/test_openspec_selection.py -------------------------------------------------------

BASE = "openspec/specs/owners/spec.md"
ADD = "openspec/changes/add-search/specs/owners/spec.md"
DROP = "openspec/changes/drop-fax/specs/owners/spec.md"
ARCHIVE = "openspec/changes/archive/2026-10-01-init/specs/owners/spec.md"
PROPOSAL = "openspec/changes/add-search/proposal.md"
SPEC = "## Requirements\n### Requirement: Create\nCreate an owner.\n#### Scenario: Ok\n- WHEN saved\n- THEN stored\n### Requirement: Fax\nKeep a fax.\n#### Scenario: Ok\n- WHEN saved\n- THEN shown\n"
ADDED = "## ADDED Requirements\n### Requirement: Search\nFind an owner.\n#### Scenario: Ok\n- WHEN typed\n- THEN listed\n"
REMOVED = "## REMOVED Requirements\n### Requirement: Fax\n"


def openspec_project(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    for path, text in ((BASE, SPEC), (ADD, ADDED), (DROP, REMOVED), (ARCHIVE, ADDED), (PROPOSAL, "# Proposal\n\nREQ-9 SHALL search.\n"),
                       ("openspec/changes/drop-fax/proposal.md", "# Proposal\n\nDrop the fax.\n")):
        write_source(project, path, text)
    return project


def openspec_entries(project: Path, docs: list[str]) -> list[dict[str, str]]:
    data = [(doc, (project / doc).read_bytes()) for doc in docs]
    return [{"path": doc, "sha256": "sha256:" + hashlib.sha256(raw).hexdigest(), "content": raw.decode("utf-8")} for doc, raw in data]


# ---- from tests/test_project_native_pytest.py ----------------------------------------------------

def module_python(project: Path) -> Path:
    """Create a genuine module-local venv without installing test dependencies.

    The `.pth` exposes this test suite's already-installed pytest to the local
    interpreter. POSIX uses the same symlink layout as `python -m venv`.
    """
    environment = project / ".venv"
    venv.EnvBuilder(with_pip=False, symlinks=os.name != "nt").create(environment)
    local_python = environment / "Scripts" / "python.exe"
    if os.name != "nt":
        local_python = environment / "bin" / "python"
    site_packages = next(path for path in sys.path if path.endswith("site-packages"))
    target = environment / ("Lib/site-packages" if (environment / "Lib").is_dir() else "lib")
    if target.name == "lib":
        target = next((environment / "lib").glob("python*/site-packages"))
    target.mkdir(parents=True, exist_ok=True)
    (target / "fixture-test-dependencies.pth").write_text(site_packages + "\n", encoding="utf-8")
    return local_python


# ---- from tests/test_cases_import.py -------------------------------------------------------------

FIXTURE = Path(__file__).parent / "fixtures" / "projects" / "python-pytest"
HEADER = "Name,Objective,Precondition,Priority,Test Script (Step-by-Step) - Step,Test Script (Step-by-Step) - Test Data,Test Script (Step-by-Step) - Expected Result"
CSV = (HEADER + "\r\n"
       "Склейка двух значений,\"Проверить, что combine соединяет значения через двоеточие\",Модуль sample доступен,High,"
       "Вызвать combine с аргументами «a» и «b»,\"left = \"\"a\"\"\nright = \"\"b\"\"\",Возвращена строка «a:b»\r\n"
       "Склейка с пустым значением,Проверить склейку с пустой правой частью,,Normal,Вызвать combine с «a» и пустой строкой,"
       "\"left = \"\"a\"\"\nright = \"\"\"\"\",Возвращена строка «a:»\r\n"
       ",,,,Сравнить результат с ожидаемым,—,\"Строки совпадают\n\nДлина строки 2\"\r\n")


def csv_project(tmp_path: Path, csv_text: str = CSV) -> Path:
    project = tmp_path / "project"
    shutil.copytree(FIXTURE, project)
    (project / ".skillsrc").write_text(json.dumps({
        "schema_version": "5.0.0", "version": "3.0", "project": {"name": "fixture"},
        "discovery": {"on_missing": "automatic", "conflict_policy": "ask_user"},
        "modules": [{"id": "python-pytest", "root": ".", "stack": {"language": "python", "build_tool": "pip"},
                     "paths": {"source": ["src"], "tests": ["tests"]},
                     "test": {"framework": "pytest", "adapter_id": "pytest:selected-symbols-v1", "interpreter": MODULE_PYTHON,
                              "build_profile": "default", "adapter_parameters": {}},
                     "detected_from": ["pyproject.toml"]}],
    }, ensure_ascii=False), encoding="utf-8")
    module_python(project)
    (project / "cases").mkdir()
    (project / "cases" / "zephyr.csv").write_bytes(csv_text.encode("utf-8"))
    (project / "docs").mkdir()
    (project / "docs" / "req.md").write_text("# Сумма\n\nR01. combine склеивает строки через двоеточие.\n", encoding="utf-8")
    return project


ROW = "Склейка двух значений,{objective},,High,{step},{data},{expected}\r\n"


def csv_row(objective: str = "Проверить склейку через двоеточие", step: str = "Вызвать combine с «a» и «b»", data: str = "—",
            expected: str = "Возвращена строка «a:b»") -> str:
    return HEADER + "\r\n" + ROW.format(objective=objective, step=step, data=data, expected=expected)


# ---- from tests/test_stage_steps.py --------------------------------------------------------------

def junction(link: Path, target: Path) -> None:
    """``link`` leads to ``target``: a junction on Windows (no rights needed), a symbolic link elsewhere."""
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=True)
    else:
        link.symlink_to(target, target_is_directory=True)
