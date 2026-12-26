"""fx32: the human answers the questions of .skillsrc only about the module named for the work.

A module outside the task with a real question is not written into .skillsrc; its question is asked when somebody names it.  No stub
stands in for the answer (a stub would be read by the next run as the person's word)."""
from __future__ import annotations

import json
from pathlib import Path

from tests.helpers_cli import run_cli
from tools.init_skillsrc import answers_hint, ensure_skillsrc
from tools.ready import check, check_skillsrc
from tools.skillsrc_manifest import load_skillsrc, normalize_skillsrc

PYPROJECT = '[project]\nname = "{}"\nversion = "1"\ndependencies = ["pytest"]\n'
POM = "<project><modelVersion>4.0.0</modelVersion><groupId>g</groupId><artifactId>{}</artifactId><version>1</version></project>"


def _module(root: Path, name: str, *, sources: bool = True) -> None:
    """A Python module; without ``sources`` its source folder is a question (code lies in ``run/`` and ``tool/``, not in ``src/``: one folder of code would be taken without a question)."""
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "pyproject.toml").write_text(PYPROJECT.format(name.replace("/", "-")), encoding="utf-8")
    place = folder / ("src" if sources else "run")
    place.mkdir(exist_ok=True)
    (place / "mod.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    if not sources:
        (folder / "tool").mkdir(exist_ok=True)
        (folder / "tool" / "mod.py").write_text("def g():\n    return 2\n", encoding="utf-8")


def _click_like(tmp_path: Path) -> Path:
    """The module of the task and two example modules, each with a question about its source folder (N8)."""
    _module(tmp_path, "app")
    (tmp_path / "app" / "docs").mkdir()
    (tmp_path / "app" / "docs" / "req.md").write_text("Приложение считает.\n", encoding="utf-8")
    _module(tmp_path, "examples/one", sources=False)
    _module(tmp_path, "examples/two", sources=False)
    return tmp_path


def _ids(project: Path) -> dict[str, str]:
    from tools.discover_project import discover_project

    return {module["root"]: module["id"] for module in discover_project(project)["modules"]}


def _written(project: Path) -> dict[str, dict]:
    return {module["root"]: module for module in normalize_skillsrc(load_skillsrc(project / ".skillsrc"))["modules"]}


def _fields(report: dict) -> list[str]:
    return [question["field"] for question in report["questions"]]


def test_init_with_a_named_module_asks_nothing_about_the_others(tmp_path: Path) -> None:
    project = _click_like(tmp_path)
    ids = _ids(project)
    assert len(_fields(ensure_skillsrc(project, {}, False))) == 2  # without a module: as before
    report = ensure_skillsrc(project, {}, True, selected_module=ids["app"])
    assert report["status"] == "created" and report["questions"] == [], report
    assert list(_written(project)) == ["app"]
    assert any("examples/one" in note or ids["examples/one"] in note for note in report["warnings"]), report["warnings"]


def test_the_question_of_the_named_module_is_asked_as_before(tmp_path: Path) -> None:
    project = _click_like(tmp_path)
    ids = _ids(project)
    report = ensure_skillsrc(project, {}, False, selected_module=ids["examples/one"])
    assert _fields(report) == [f"modules.{ids['examples/one']}.paths.source"], report


def test_ready_with_a_named_module_asks_nothing_about_the_others(tmp_path: Path) -> None:
    project = _click_like(tmp_path)
    ids = _ids(project)
    report = check(project, ["app/docs/req.md"], "cases-only-v1", ids["app"])
    assert not [row for row in report["checks"] if row["id"] in {"skillsrc", "module"} and row["level"] == "STOP"], report["checks"]


def test_ready_without_a_module_still_asks_to_name_one(tmp_path: Path) -> None:
    project = _click_like(tmp_path)
    (project / "docs").mkdir()
    (project / "docs" / "req.md").write_text("Приложение считает.\n", encoding="utf-8")  # outside every module: a document inside one names it
    report = check(project, ["docs/req.md"], "cases-only-v1", None)
    [row] = [row for row in report["checks"] if row["id"] == "module"]
    assert row["level"] == "STOP" and "назовите модуль" in row["message"], row


def test_a_project_of_one_module_is_asked_as_before(tmp_path: Path) -> None:
    _module(tmp_path, "scripts", sources=False)
    assert _fields(ensure_skillsrc(tmp_path, {}, False)) == ["modules.scripts.paths.source"]
    assert _fields(ensure_skillsrc(tmp_path, {}, False, selected_module="scripts")) == ["modules.scripts.paths.source"]


def test_the_foreign_module_with_a_stand_question_is_not_asked(tmp_path: Path) -> None:
    """N9: the named module is clean, the foreign one is a module of tests with the stand and the application code to name."""
    for name, folder, java in (("app", "main", "Owner"), ("api-tests", "test", "OwnerApiTest")):
        package = tmp_path / name / "src" / folder / "java" / "org" / "example"
        package.mkdir(parents=True)
        (tmp_path / name / "pom.xml").write_text(POM.format(name), encoding="utf-8")
        (package / f"{java}.java").write_text(f"package org.example;\npublic class {java} {{}}\n", encoding="utf-8")
    assert [item for item in _fields(ensure_skillsrc(tmp_path, {}, False)) if "api-tests" in item]  # the question is real
    report = ensure_skillsrc(tmp_path, {}, False, selected_module="app")
    assert not [item for item in report["questions"] if "api-tests" in item["field"]], report


def test_a_foreign_module_named_later_is_asked_and_the_written_module_stays(tmp_path: Path) -> None:
    project = _click_like(tmp_path)
    ids = _ids(project)
    ensure_skillsrc(project, {}, True, selected_module=ids["app"])
    first = (project / ".skillsrc").read_bytes()
    app_before = _written(project)["app"]
    asked = ensure_skillsrc(project, {}, True, selected_module=ids["examples/one"])
    assert asked["status"] == "needs_input" and _fields(asked) == [f"modules.{ids['examples/one']}.paths.source"], asked
    assert (project / ".skillsrc").read_bytes() == first  # nothing taken silently
    done = ensure_skillsrc(project, {asked["questions"][0]["id"]: "run"}, True, selected_module=ids["examples/one"])
    assert done["status"] == "updated", done
    written = _written(project)
    assert sorted(written) == ["app", "examples/one"] and written["app"] == app_before
    assert written["examples/one"]["paths"]["source"] == ["run"]


def test_ready_for_a_module_missing_from_the_file_asks_its_question_with_the_module_in_the_command(tmp_path: Path) -> None:
    project = _click_like(tmp_path)
    ids = _ids(project)
    ensure_skillsrc(project, {}, True, selected_module=ids["app"])
    [row] = check_skillsrc(project, ids["examples/one"])
    assert row["level"] == "STOP" and f"--module {ids['examples/one']}" in row["fix"].replace('"', ""), row


def test_the_hint_of_init_names_the_module(tmp_path: Path) -> None:
    project = _click_like(tmp_path)
    ids = _ids(project)
    questions = ensure_skillsrc(project, {}, False, selected_module=ids["examples/one"])["questions"]
    assert f"--module {ids['examples/one']}" in answers_hint(project, questions, ids["examples/one"]).replace('"', "")
    assert "--module" not in answers_hint(project, questions)


def test_the_init_command_takes_the_module(tmp_path: Path) -> None:
    project = _click_like(tmp_path)
    ids = _ids(project)
    done = run_cli("tools.init_skillsrc", "--project", project, "--module", ids["app"], "--write")
    assert done.returncode == 0, done.stdout + done.stderr
    assert json.loads(done.stdout)["status"] == "created" and list(_written(project)) == ["app"]


def test_scan_appends_the_named_module_missing_from_the_file(tmp_path: Path) -> None:
    from tools.run_status import init_skillsrc_run
    from types import SimpleNamespace

    project = _click_like(tmp_path)
    ids = _ids(project)
    ensure_skillsrc(project, {}, True, selected_module=ids["app"])
    _, receipt = init_skillsrc_run(project, SimpleNamespace(module=ids["examples/one"], profile="cases-only-v1"))
    assert receipt["status"] == "needs_input", receipt  # the question about the module, not MODULE_UNKNOWN later
    assert list(_written(project)) == ["app"]


# --- the first round of the review ---

def _rows(project: Path, module: str) -> dict[str, dict]:
    return {row["id"]: row for row in check(project, ["app/docs/req.md"], "cases-only-v1", module)["checks"]}


def test_the_module_row_names_the_module_in_its_command(tmp_path: Path) -> None:
    project = _click_like(tmp_path)
    ids = _ids(project)
    row = _rows(project, ids["examples/one"])["module"]
    assert row["level"] == "STOP" and f"--module {ids['examples/one']}" in row["fix"].replace('"', ""), row


def test_ready_says_an_unknown_module_is_unknown_after_the_first_run(tmp_path: Path) -> None:
    project = _click_like(tmp_path)
    ensure_skillsrc(project, {}, True, selected_module=_ids(project)["app"])
    row = _rows(project, "typo")["module"]
    assert row["level"] == "STOP" and "модуля typo нет" in row["message"], row


def test_appending_a_module_names_the_open_run_it_would_stop(tmp_path: Path) -> None:
    project = _click_like(tmp_path)
    ids = _ids(project)
    done = run_cli("tools.run_pipeline", "scan", "--project", project, "--docs", "app/docs/req.md", "--profile", "cases-only-v1", "--module", ids["app"])
    assert done.returncode == 0, done.stdout + done.stderr
    run_id = json.loads(done.stdout[: done.stdout.rindex("}") + 1])["run_id"]
    asked = ensure_skillsrc(project, {}, False, selected_module=ids["examples/one"])
    added = ensure_skillsrc(project, {asked["questions"][0]["id"]: "run"}, True, selected_module=ids["examples/one"])
    assert run_id in json.dumps(added, ensure_ascii=False), added  # a warning or a refusal that names the run the write would stop


def test_ready_and_scan_agree_on_a_clean_module_the_file_lacks(tmp_path: Path) -> None:
    project = _click_like(tmp_path)
    ids = _ids(project)
    ensure_skillsrc(project, {}, True, selected_module=ids["app"])
    _module(project, "examples/one")  # its sources now lie in src/: no question is left
    rows = _rows(project, ids["examples/one"])
    assert rows["skillsrc"]["level"] == "OK" and rows["module"]["level"] == "OK", (rows["skillsrc"], rows["module"])


def test_a_foreign_runner_question_is_not_asked_beside_a_question_of_the_named_module(tmp_path: Path) -> None:
    _module(tmp_path, "app", sources=False)  # the module of the task has its own question (paths.source)
    _module(tmp_path, "examples/celery")
    (tmp_path / "examples" / "celery" / "pyproject.toml").write_text('[project]\nname = "celery"\nversion = "1"\n', encoding="utf-8")  # no runner named: one option
    ids = _ids(tmp_path)
    fields = [question["field"] for question in ensure_skillsrc(tmp_path, {}, False)["questions"]]
    assert f"modules.{ids['examples/celery']}.test.framework" in fields, fields  # the question is there without a module
    report = ensure_skillsrc(tmp_path, {}, False, selected_module=ids["app"])
    assert [question["field"] for question in report["questions"]] == [f"modules.{ids['app']}.paths.source"], report["questions"]


def test_a_skillsrc_written_while_the_scan_creates_its_run_is_no_crash(tmp_path: Path, monkeypatch) -> None:
    from types import SimpleNamespace

    import tools.pilot_state as pilot_state
    from tools.run_status import init_skillsrc_run

    project = _click_like(tmp_path)
    ids = _ids(project)
    original = pilot_state.create_run

    def create_run(*args, **kwargs):
        run = original(*args, **kwargs)
        ensure_skillsrc(project, {}, True, selected_module=ids["app"])  # another command writes the file meanwhile
        return run

    monkeypatch.setattr(pilot_state, "create_run", create_run)
    init_skillsrc_run(project, SimpleNamespace(module=ids["app"], profile="cases-only-v1"))


def test_the_answer_no_code_of_an_added_module_is_kept(tmp_path: Path, monkeypatch) -> None:
    import tools.execution_gate as gate

    monkeypatch.setattr(gate, "execution_available", lambda: False)  # the cases-only delivery
    project = _click_like(tmp_path)
    tests = project / "examples" / "tutorial"
    (tests / "tests").mkdir(parents=True)
    (tests / "pyproject.toml").write_text(PYPROJECT.format("tutorial"), encoding="utf-8")
    (tests / "tests" / "test_app.py").write_text("def test_one():" + chr(10) + "    assert True" + chr(10), encoding="utf-8")
    ids = _ids(project)
    assert ensure_skillsrc(project, {}, True, selected_module=ids["app"])["status"] == "created"
    asked = ensure_skillsrc(project, {}, False, selected_module=ids["examples/tutorial"])
    assert [question["field"] for question in asked["questions"]] == [f"modules.{ids['examples/tutorial']}.paths.context"], asked
    done = ensure_skillsrc(project, {asked["questions"][0]["id"]: "no-application-code"}, True, selected_module=ids["examples/tutorial"])
    assert done["status"] == "updated", done
    again = ensure_skillsrc(project, {}, False, selected_module=ids["examples/tutorial"])
    assert again["status"] == "unchanged", again  # the person's answer is not asked again


# --- fx38: ready and scan name the modules of a run in one place (the module the file lacks) ---

def _api_with(tmp_path: Path, name: str) -> tuple[Path, str]:
    """A project whose .skillsrc holds only ``api``; ``name`` is a second module the file lacks."""
    api = tmp_path / "api"
    (api / "src").mkdir(parents=True)
    (api / "pyproject.toml").write_text('[project]\nname="api"\nversion="0.1"\n[project.optional-dependencies]\ntest=["pytest"]\n', encoding="utf-8")
    (api / "src" / "app.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "req.md").write_text("# Req\n\n1. The page shows 1.\n", encoding="utf-8")
    ensure_skillsrc(tmp_path, {}, True, selected_module=_ids(tmp_path)["api"])  # the file is written before the second module appears
    other = tmp_path / name
    if name == "worker":
        _module(tmp_path, "worker")
    else:
        (other / "src").mkdir(parents=True)
        (other / "package.json").write_text('{"name":"web","version":"1.0.0","dependencies":{"react":"18"},"devDependencies":{"jest":"29"}}', encoding="utf-8")
        (other / "src" / "app.ts").write_text("export const a = 1;\n", encoding="utf-8")
    ids = _ids(tmp_path)
    assert list(_written(tmp_path)) == ["api"]
    return tmp_path, ids[name]


def _scan_local_pilot(project: Path, module: str):
    return run_cli("tools.run_pipeline", "scan", "--project", project, "--docs", "docs/req.md", "--profile", "local-pilot-v1", "--module", module)


def _answer(done) -> dict:
    return json.loads(done.stdout[: done.stdout.rindex("}") + 1])


def test_scan_lowers_a_python_module_the_file_lacks_with_no_interpreter_from_the_first_scan(tmp_path: Path) -> None:
    project, module = _api_with(tmp_path, "worker")
    done = _scan_local_pilot(project, module)
    assert done.returncode == 0, done.stdout + done.stderr
    answer = _answer(done)
    assert answer["policy_profile"] == "cases-only-v1" and answer["requested_policy_profile"] == "local-pilot-v1", answer
    assert ".venv" in answer["execution_skipped"]["reason"], answer  # the reason of the lowering, as the second scan gave


def test_scan_refuses_a_language_without_an_adapter_before_the_run_and_the_write(tmp_path: Path) -> None:
    project, module = _api_with(tmp_path, "web")
    before = (project / ".skillsrc").read_bytes()
    done = _scan_local_pilot(project, module)
    assert done.returncode == 2 and "NO_AUTOTEST_LANGUAGE" in done.stdout + done.stderr, done.stdout + done.stderr
    assert not (project / ".pilot-runs").exists() or not any((project / ".pilot-runs").iterdir())  # no run folder
    assert (project / ".skillsrc").read_bytes() == before  # no write


def test_scan_says_a_module_the_project_does_not_know_is_unknown_and_writes_nothing(tmp_path: Path) -> None:
    project, _ = _api_with(tmp_path, "worker")
    before = (project / ".skillsrc").read_bytes()
    done = _scan_local_pilot(project, "typo")
    assert done.returncode == 2 and "MODULE_UNKNOWN" in done.stdout + done.stderr, done.stdout + done.stderr
    assert (project / ".skillsrc").read_bytes() == before


def test_ready_and_the_first_scan_say_the_same_of_a_module_the_file_lacks(tmp_path: Path) -> None:
    project, module = _api_with(tmp_path, "web")
    ready = check(project, ["docs/req.md"], "local-pilot-v1", module)
    said = json.dumps(ready, ensure_ascii=False)
    assert "JavaScript" in said or "TypeScript" in said, said
    scan = _scan_local_pilot(project, module)
    assert "NO_AUTOTEST_LANGUAGE" in scan.stdout + scan.stderr, scan.stdout + scan.stderr


def test_the_hint_of_a_failed_skillsrc_check_names_the_module(tmp_path: Path, monkeypatch) -> None:
    from tools import scan_plan

    project = _click_like(tmp_path)
    module = _ids(project)["app"]

    def broken(*args, **kwargs):
        raise ValueError("boom")  # a file that does not read is the project's; a RuntimeError is the package's: one row of its own (tests/test_scan_plan_shape.py)

    monkeypatch.setattr(scan_plan, "check_skillsrc", broken)
    rows = {row["id"]: row for row in check(project, ["app/docs/req.md"], "cases-only-v1", module)["checks"]}
    assert f"--module {module}" in rows["skillsrc"]["fix"].replace('"', ""), rows["skillsrc"]
