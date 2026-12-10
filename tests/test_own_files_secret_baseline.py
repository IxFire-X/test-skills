"""fx40: a test the package wrote with a password is not a new secret input of the project: only the other secret files are compared."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools import exec_commands, run_pipeline

OLD = "db:\n  password: s3cr3t-OLD-not-real\n"
GENERATED = """import pytest

from sample import combine


@pytest.mark.native
def test_selected(plugin_value: str, conftest_value: str) -> None:
    password = "Tmp-Pass-9z8y7x"
    assert combine(plugin_value, conftest_value) == "from-project-plugin:from-conftest"
"""


def _prepared(tmp_path: Path) -> tuple[Path, Path, SimpleNamespace]:
    import shutil

    from tests.helpers_mode_b import MODULE_PYTHON, module_python, reviewed_inputs

    fixture = Path(__file__).parent / "fixtures" / "projects" / "python-pytest"
    project = tmp_path / "project"
    shutil.copytree(fixture, project)
    (project / "config").mkdir()
    (project / "config" / "app.yml").write_text(OLD, encoding="utf-8")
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
    *_rest, run_root, attempt_id, _auth, _delta = reviewed_inputs(project, materialize=False, generated_content=GENERATED)
    args = SimpleNamespace(project=str(project), run=run_root.name, module="python-pytest", language=None, target=None, reports=None, no_reports=False, reason=None, restore=False)
    return project, run_root, args


def _materialize(args: SimpleNamespace, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict]:
    capsys.readouterr()
    code = exec_commands.cmd_materialize(args)
    return code, json.loads(capsys.readouterr().out)


def test_a_test_with_a_password_of_the_package_passes_the_baseline(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, _root, args = _prepared(tmp_path)
    code, out = _materialize(args, capsys)
    assert code == 0, out
    assert (project / "tests" / "test_generated.py").is_file()


def test_a_changed_foreign_secret_file_stays_a_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, _root, args = _prepared(tmp_path)
    (project / "config" / "app.yml").write_text(OLD.replace("OLD", "NEW"), encoding="utf-8")
    code, out = _materialize(args, capsys)
    assert code != 0 and "BASELINE_DRIFT" in json.dumps(out), out
    assert "config/app.yml" in json.dumps(out, ensure_ascii=False)


def test_a_new_foreign_file_with_a_password_stays_a_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, _root, args = _prepared(tmp_path)
    (project / "tests" / "test_other.py").write_text('def test_x():\n    password = "Other-Pass-1a2b3c"\n', encoding="utf-8")
    code, out = _materialize(args, capsys)
    assert code != 0 and "BASELINE_DRIFT" in json.dumps(out), out
    assert "tests/test_other.py" in json.dumps(out, ensure_ascii=False), out


def test_status_after_materialize_does_not_name_the_test_of_the_package(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, root, args = _prepared(tmp_path)
    code, out = _materialize(args, capsys)
    assert code == 0, out
    found = run_pipeline.status_result(project, root.name)
    assert (found.get("drift") or {}).get("changed", []) == [], found.get("drift")
