"""fx35: on a Go project the hints of the package lead to an answer the package takes.

d2b-19: Go keeps its sources in the module root — the package takes the root itself, takes the answer «.», and a human's own
``paths.source: ["."]`` is no drift.  d2b-20: a request for autotests in a language the package writes none in (Go, TypeScript) is said in words
with the command that works, never lowered silently and never sent round through ``init_skillsrc``."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

DOC = "docs/requirements.md"
GO_MOD = "module example.com/m\n\ngo 1.21\n"
GO_SOURCE = "package m\n\nfunc Add(a, b int) int { return a + b }\n"
GO_TEST = 'package m\n\nimport "testing"\n\nfunc TestAdd(t *testing.T) { if Add(1, 2) != 3 { t.Fatal() } }\n'
PYTHON = Path(__file__).parent / "fixtures" / "projects" / "python-pytest"
REFUSAL = "автотесты на {} пакет не пишет"


def _go(tmp_path: Path, layout: str = "root") -> Path:
    project = tmp_path / "go-project"
    (project / "docs").mkdir(parents=True)
    (project / DOC).write_text("# Требования\n\nAdd складывает два целых числа.\n", encoding="utf-8")
    (project / "go.mod").write_text(GO_MOD, encoding="utf-8")
    if layout == "root":
        (project / "m.go").write_text(GO_SOURCE, encoding="utf-8")
        (project / "m_test.go").write_text(GO_TEST, encoding="utf-8")
    else:  # the sources lie in a folder, nothing in the root
        (project / "cmd" / "app").mkdir(parents=True)
        (project / "cmd" / "app" / "main.go").write_text("package main\n\nfunc main() {}\n", encoding="utf-8")
    return project


def _typescript(tmp_path: Path) -> Path:
    project = tmp_path / "ts-project"
    (project / "src").mkdir(parents=True)
    (project / "docs").mkdir()
    (project / DOC).write_text("# Требования\n\nadd складывает два числа.\n", encoding="utf-8")
    (project / "package.json").write_text('{"name": "t", "version": "1.0.0", "devDependencies": {"jest": "^29"}}', encoding="utf-8")
    (project / "src" / "index.ts").write_text("export const add = (a: number, b: number) => a + b;\n", encoding="utf-8")
    return project


def _python(tmp_path: Path) -> Path:
    project = tmp_path / "py-project"
    shutil.copytree(PYTHON, project)
    (project / "docs").mkdir()
    (project / DOC).write_text("# Требования\n\nf возвращает 1.\n", encoding="utf-8")
    return project


def _skillsrc(project: Path, module: dict) -> None:
    document = {"schema_version": "5.0.0", "version": "3.0", "project": {"name": project.name},
                "discovery": {"on_missing": "automatic", "conflict_policy": "ask_user"}, "modules": [module]}
    (project / ".skillsrc").write_text(json.dumps(document, indent=2), encoding="utf-8")


def _human_go_module(**extra) -> dict:
    """What a person writes by the example: the id, the stack without a framework, ``paths.source`` — and nothing the package derives."""
    return {"id": "root", "root": ".", "stack": {"language": "go", "build_tool": "go-mod"}, "paths": {"source": ["."]},
            "detected_from": ["go.mod"], **extra}


def _questions(report: dict) -> list[str]:
    return [question["id"] for question in report.get("questions") or []]


def _run(module, capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict]:
    capsys.readouterr()
    code = module.main(list(argv))
    out = capsys.readouterr().out
    return code, json.loads(out[out.index("{"):out.rindex("}") + 1])


# (a) the first run on Go: no question about the folder of the sources

def test_a_go_module_with_sources_in_its_root_asks_nothing_about_them(tmp_path: Path) -> None:
    from tools.init_skillsrc import ensure_skillsrc
    from tools.skillsrc_manifest import load_skillsrc, normalize_skillsrc

    project = _go(tmp_path)
    report = ensure_skillsrc(project, {}, True)
    assert report["status"] == "created" and not _questions(report), report
    [module] = normalize_skillsrc(load_skillsrc(project / ".skillsrc"))["modules"]
    assert module["paths"]["source"] == ["."]


def test_a_go_first_run_has_no_more_decisions_than_a_python_one(tmp_path: Path) -> None:
    from tools.init_skillsrc import ensure_skillsrc

    (python := _python(tmp_path)).joinpath(".skillsrc").unlink()
    assert len(_questions(ensure_skillsrc(_go(tmp_path), {}, False))) <= len(_questions(ensure_skillsrc(python, {}, False))) == 0


def test_ready_for_cases_on_go_has_no_stop(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import ready

    code, report = _run(ready, capsys, "--project", str(_go(tmp_path)), "--profile", "cases-only-v1", "--docs", DOC)
    assert code == 0 and report["status"] == "READY", [row for row in report["checks"] if row["level"] != "OK"]


def test_a_go_module_below_another_has_its_root_too(tmp_path: Path) -> None:
    from tools.init_skillsrc import ensure_skillsrc

    project = _go(tmp_path)
    (project / "_examples" / "fn").mkdir(parents=True)
    (project / "_examples" / "fn" / "go.mod").write_text("module example.com/fn\n\ngo 1.21\n", encoding="utf-8")
    (project / "_examples" / "fn" / "main.go").write_text("package main\n\nfunc main() {}\n", encoding="utf-8")
    assert not _questions(ensure_skillsrc(project, {}, False))


def test_the_answer_dot_is_taken_where_the_package_did_not_take_the_root(tmp_path: Path) -> None:
    from tools.init_skillsrc import ensure_skillsrc
    from tools.skillsrc_manifest import load_skillsrc, normalize_skillsrc

    project = _go(tmp_path, "cmd")
    assert _questions(ensure_skillsrc(project, {}, False)) == ["module:root:paths.source"]
    report = ensure_skillsrc(project, {"module:root:paths.source": "."}, True)
    assert report["status"] == "created", report
    [module] = normalize_skillsrc(load_skillsrc(project / ".skillsrc"))["modules"]
    assert module["paths"]["source"] == ["."]


# (b) the person's own entry is no drift

@pytest.mark.parametrize("layout", ["root", "cmd"])
def test_a_hand_written_source_dot_is_no_drift(tmp_path: Path, layout: str) -> None:
    from tools.init_skillsrc import ensure_skillsrc

    project = _go(tmp_path, layout)
    _skillsrc(project, _human_go_module())
    report = ensure_skillsrc(project, {}, False)
    assert report["status"] == "unchanged" and not _questions(report) and "proposal" in report and not report["proposal"]["structural_diff"], report


def test_ready_calls_a_hand_written_source_dot_valid(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import ready

    project = _go(tmp_path)
    _skillsrc(project, _human_go_module())
    code, report = _run(ready, capsys, "--project", str(project), "--profile", "cases-only-v1", "--docs", DOC)
    row = next(row for row in report["checks"] if row["id"] == "skillsrc")
    assert code == 0 and row["level"] == "OK" and "расходится" not in row["message"], row


def test_a_real_drift_of_a_hand_written_module_is_still_a_replacement(tmp_path: Path) -> None:
    """The omitted «unknown» framework is no drift; a changed language or a missing build tool still is."""
    from tools.init_skillsrc import ensure_skillsrc

    project = _go(tmp_path)
    module = _human_go_module()
    module["stack"] = {"language": "go"}
    _skillsrc(project, module)
    assert _questions(ensure_skillsrc(project, {}, False)) == ["skillsrc:replace"]


# (c) the dot stays refused where it is dangerous

@pytest.mark.parametrize("answer", ["..", "../outside", "./", "./.", "sub/..", "/abs", r"C:\abs", "linked", "empty", "missing"])
def test_the_answers_that_are_not_a_folder_with_sources_are_refused(tmp_path: Path, answer: str) -> None:
    from tools.init_skillsrc import ensure_skillsrc

    project = _go(tmp_path, "cmd")
    (project / "empty").mkdir()
    (project / "sub").mkdir()
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "x.go").write_text("package x\n", encoding="utf-8")
    if answer == "linked":
        link, target = project / "linked", project / "cmd"
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=True)
        else:
            link.symlink_to(target, target_is_directory=True)
    report = ensure_skillsrc(project, {"module:root:paths.source": answer}, True)
    assert report["status"] == "error" and report["errors"] == ["source_root_invalid"] and not (project / ".skillsrc").exists(), report


def test_the_dot_is_refused_for_a_module_whose_root_has_no_sources(tmp_path: Path) -> None:
    from tools.init_skillsrc import ensure_skillsrc

    project = _go(tmp_path, "cmd")
    (project / "cmd" / "app" / "main.go").unlink()
    (project / "tool").mkdir()
    (project / "tool" / "README.md").write_text("x\n", encoding="utf-8")
    report = ensure_skillsrc(project, {"module:root:paths.source": "."}, True)
    assert report["status"] == "error" and report["errors"] == ["source_root_invalid"], report


def test_the_refusal_of_a_source_answer_does_not_send_the_person_to_write_the_file(tmp_path: Path) -> None:
    from tools.init_skillsrc import ensure_skillsrc

    report = ensure_skillsrc(_go(tmp_path, "cmd"), {"module:root:paths.source": "missing"}, True)
    assert "вручную" not in report["_fix"] and "«.»" in report["_fix"], report


# (d) a request for autotests in a language without an adapter

@pytest.mark.parametrize(("fixture", "language"), [("go", "Go"), ("typescript", "JavaScript/TypeScript")])
def test_scan_refuses_local_pilot_on_a_language_without_an_adapter_in_words(tmp_path: Path, capsys: pytest.CaptureFixture[str], fixture: str, language: str) -> None:
    from tools import run_pipeline

    project = _go(tmp_path) if fixture == "go" else _typescript(tmp_path)
    code, scanned = _run(run_pipeline, capsys, "scan", "--project", str(project), "--profile", "local-pilot-v1", "--docs", DOC)
    assert code == 2 and scanned["reason"] == "NO_AUTOTEST_LANGUAGE", scanned
    assert REFUSAL.format(language) in scanned["message"] and "--profile cases-only —" in scanned["fix"], scanned
    assert "init_skillsrc" not in scanned["fix"] and "execution_skipped" not in scanned
    assert not (project / ".pilot-runs").exists()


@pytest.mark.parametrize(("fixture", "language"), [("go", "Go"), ("typescript", "JavaScript/TypeScript")])
def test_ready_refuses_local_pilot_on_a_language_without_an_adapter_in_words(tmp_path: Path, capsys: pytest.CaptureFixture[str], fixture: str, language: str) -> None:
    from tools import ready

    project = _go(tmp_path) if fixture == "go" else _typescript(tmp_path)
    code, report = _run(ready, capsys, "--project", str(project), "--profile", "local-pilot-v1", "--docs", DOC)
    stops = [row for row in report["checks"] if row["level"] == "STOP"]
    assert report["status"] == "BLOCKED" and [row["id"] for row in stops] == ["execution:build"], report
    assert REFUSAL.format(language) in stops[0]["message"] and "--profile cases-only —" in stops[0]["fix"], stops
    assert not any("init_skillsrc" in str(row.get("fix")) for row in report["checks"])
    assert not any("«Только кейсы»" in row["message"] and row["level"] == "WARN" for row in report["checks"])  # no «прогон пойдёт в режиме «Только кейсы»»


def test_the_command_of_the_refusal_works(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import ready, run_pipeline

    project = _go(tmp_path)
    code, report = _run(ready, capsys, "--project", str(project), "--profile", "cases-only-v1", "--docs", DOC)
    assert code == 0 and report["status"] == "READY"
    code, scanned = _run(run_pipeline, capsys, "scan", "--project", str(project), "--profile", "cases-only-v1", "--docs", DOC)
    assert code == 0 and scanned["status"] == "ok" and scanned["policy_profile"] == "cases-only-v1", scanned


# (e) the downgrade stays where the module can have an adapter or the stand is not named

def test_a_python_module_without_its_environment_is_still_lowered_with_the_way_out(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import run_pipeline

    project = _python(tmp_path)
    code, scanned = _run(run_pipeline, capsys, "scan", "--project", str(project), "--profile", "local-pilot-v1", "--docs", DOC)
    assert code == 0 and scanned["policy_profile"] == "cases-only-v1" and scanned["requested_policy_profile"] == "local-pilot-v1", scanned
    skipped = scanned["execution_skipped"]
    assert "интерпретатор" in skipped["reason"] and "python -m venv" in skipped["fix"], skipped


def test_the_advice_of_a_missing_environment_says_who_makes_it_and_what_is_left_without_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import run_pipeline
    from tools.run_scan import printed_or

    project = _python(tmp_path)
    code, scanned = _run(run_pipeline, capsys, "scan", "--project", str(project), "--profile", "local-pilot-v1", "--docs", DOC)
    venv = printed_or(project / ".venv", "<папка модуля>/.venv")
    assert code == 0 and scanned["execution_skipped"]["fix"] == (
        f"окружение модуля готовит человек: python -m venv {venv}, затем библиотеки для тестов. Агент окружение не создаёт и библиотеки не ставит. "
        "Без окружения доступны только кейсы."), scanned


def test_a_python_module_without_a_test_block_is_still_lowered_towards_init(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import run_pipeline

    project = _python(tmp_path)
    (project / ".skillsrc").unlink()
    code, scanned = _run(run_pipeline, capsys, "scan", "--project", str(project), "--profile", "local-pilot-v1", "--docs", DOC)
    assert code == 0 and scanned["policy_profile"] == "cases-only-v1", scanned
    assert "NO_AUTOTEST_LANGUAGE" not in json.dumps(scanned) and "пакет не пишет" not in json.dumps(scanned, ensure_ascii=False)


def test_a_module_without_the_address_of_the_stand_is_still_lowered_with_the_way_out(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import run_pipeline

    project = tmp_path / "stand"
    (project / "app" / "src").mkdir(parents=True)
    (project / "app" / "src" / "app.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (project / "app" / "pyproject.toml").write_text('[project]\nname = "app"\nversion = "1"\n', encoding="utf-8")
    (project / "api" / "tests").mkdir(parents=True)
    (project / "api" / "tests" / "test_api.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    (project / "api" / "pyproject.toml").write_text('[project]\nname = "api"\nversion = "1"\ndependencies = ["pytest"]\n', encoding="utf-8")
    (project / "docs").mkdir()
    (project / DOC).write_text("# Требования\n\nf возвращает 1.\n", encoding="utf-8")
    module = {"id": "api", "root": "api", "stack": {"language": "python", "framework": "unknown"}, "detected_from": ["api/pyproject.toml"],
              "paths": {"tests": ["tests"], "context": ["app"]},
              "test": {"framework": "pytest", "adapter_id": "pytest:selected-symbols-v1", "interpreter": ".venv/Scripts/python.exe", "build_profile": "default",
                       "adapter_parameters": {}}}
    _skillsrc(project, module)
    code, scanned = _run(run_pipeline, capsys, "scan", "--project", str(project), "--profile", "local-pilot-v1", "--docs", DOC, "--module", "api")
    assert code == 0 and scanned["policy_profile"] == "cases-only-v1", scanned
    assert "service_url_env" in scanned["execution_skipped"]["fix"] and "NO_AUTOTEST_LANGUAGE" not in json.dumps(scanned)


# round 1 of the review

def _go_with_internal(tmp_path: Path, mod: str = GO_MOD) -> Path:
    project = _go(tmp_path)
    (project / "go.mod").write_text(mod, encoding="utf-8")
    (project / "internal").mkdir()
    (project / "internal" / "x.go").write_text("package internal\n", encoding="utf-8")
    return project


def test_a_source_folder_the_package_wrote_on_an_answer_is_no_drift(tmp_path: Path) -> None:
    """The file init wrote before (the dot was refused, the answer was «internal») stays unchanged, though discovery now offers the root."""
    from tools.init_skillsrc import ensure_skillsrc

    project = _go_with_internal(tmp_path)
    _skillsrc(project, {"id": "root", "root": ".", "stack": {"language": "go", "build_tool": "go-mod", "framework": "unknown"},
                        "paths": {"source": ["internal"]}, "detected_from": ["go.mod"]})
    report = ensure_skillsrc(project, {}, False)
    assert report["status"] == "unchanged", (report.get("proposal") or {}).get("structural_diff")


def test_a_hand_written_dot_on_a_gin_module_is_no_drift(tmp_path: Path) -> None:
    """A framework the person did not write (nothing reads it) is no drift, whatever value discovery gives."""
    from tools.init_skillsrc import ensure_skillsrc

    project = _go_with_internal(tmp_path, GO_MOD + "\nrequire github.com/gin-gonic/gin v1.10.0\n")
    _skillsrc(project, {"id": "root", "root": ".", "stack": {"language": "go", "build_tool": "go-mod"}, "paths": {"source": ["."]},
                        "detected_from": ["go.mod"]})
    report = ensure_skillsrc(project, {}, False)
    assert report["status"] == "unchanged", (report.get("proposal") or {}).get("structural_diff")


def test_a_go_helper_beside_a_python_project_asks_no_module(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import ready

    project = _python(tmp_path)
    (project / ".skillsrc").unlink()
    (project / "tools" / "gen").mkdir(parents=True)
    (project / "tools" / "gen" / "go.mod").write_text(GO_MOD, encoding="utf-8")
    (project / "tools" / "gen" / "main.go").write_text("package main\n\nfunc main() {}\n", encoding="utf-8")
    code, report = _run(ready, capsys, "--project", str(project), "--profile", "cases-only-v1", "--docs", DOC)
    assert not [row for row in report["checks"] if row["id"] == "module" and row["level"] == "STOP"], report["checks"]


def test_a_go_project_with_nested_go_modules_keeps_all_of_them(tmp_path: Path) -> None:
    from tools.discover_project import discover_project

    project = _go(tmp_path)
    (project / "_examples" / "fn").mkdir(parents=True)
    (project / "_examples" / "fn" / "go.mod").write_text(GO_MOD, encoding="utf-8")
    (project / "_examples" / "fn" / "main.go").write_text("package main\n\nfunc main() {}\n", encoding="utf-8")
    assert sorted(module["id"] for module in discover_project(project)["modules"]) == ["_examples/fn", "root"]


def test_the_refusal_of_autotests_says_no_run_is_made(tmp_path: Path) -> None:
    from tools.stack_catalog import no_autotest_message

    said = no_autotest_message("go")
    assert said == "автотесты на Go пакет не пишет: режим «Кейсы и автотесты» недоступен, на Go — только кейсы", said
    assert "прогон идёт" not in said


def test_a_project_of_javascript_is_named_javascript_or_typescript() -> None:
    from tools.stack_catalog import no_autotest_message

    assert "JavaScript/TypeScript" in no_autotest_message("typescript")
