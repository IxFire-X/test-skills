"""A run scanned by another version of the package, whose rules of secrets left other files out: it goes on, or it says the package was updated — never that
the person changed the files."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import helpers_mode_b
from tests.helpers import MODULE_PYTHON
from tests.helpers_project import CSV
from tests.helpers_run import batch_stage, scan_nested, csv_scan, csv_to_generator, docs_csv_project, links_answer
from tests.p4_flow import flow_args
from tests.test_f1 import _pipeline
from tests.test_f3_scan_finish import _crash_nth, _scan_argv, _two_batch_project
from tests.test_first_run import _python_project
from tests.test_phase2_scan import _project
from tests.test_scan_exclusions import _write
from tests.test_stage_steps import PLAN, REQUIREMENTS, SUBJECT, _answer_the_part, _call, _put
from tests.test_task_docs_context import _scan
from tools import api, pilot_state, project_inventory, repair_circle, run_journal, run_pipeline, run_scan, secret_rules, stages
from tools.cases_import import is_code_requirements
from tools.model_records import requirements_answer
from tools.exec_commands import cmd_materialize
from tools.pilot_state import derive_state

UPDATED = "пакет обновился, правила стали строже"
FORM = 'def make(db):\n    db.set_password("Qw3rty' + 'Zx9")\n'  # only the new rules read a secret in it


def _no_new_form(former: pytest.MonkeyPatch) -> None:
    former.setattr(secret_rules, "_new_form", lambda *args, **kwargs: None)


def _no_route(former: pytest.MonkeyPatch) -> None:
    former.setattr(secret_rules, "_LOOSE_CODE", frozenset())


COOKIE = "при Cookie: JSESSIONID=" + "9F8E7D6C5B4A32" + "10FEDCBA"


def _no_headers(former: pytest.MonkeyPatch) -> None:
    former.setattr(secret_rules, "header_spans", lambda text: iter(()))
    former.setattr(secret_rules, "_header_places", lambda text, *, code: iter(()))


def _former(former: pytest.MonkeyPatch, rules=_no_new_form) -> None:
    """The rules and the scanner of the version before."""
    rules(former)
    former.setattr(project_inventory, "scanner_digest", lambda: "sha256:" + "0" * 64)


def _former_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """A run with autotests to the accepted review by the former rules."""
    written = helpers_mode_b.module_python

    def with_file(project: Path) -> None:
        written(project)
        (project / "src" / "api_client.py").write_text(FORM, encoding="utf-8")

    with monkeypatch.context() as former:
        former.setattr(helpers_mode_b, "module_python", with_file)
        _former(former)
        project, run_root, _attempt = helpers_mode_b.prepared_project(tmp_path)
    return project, run_root


def _answer(capsys: pytest.CaptureFixture[str], call) -> dict:
    capsys.readouterr()
    call()
    printed = capsys.readouterr().out
    return json.JSONDecoder().raw_decode(printed[printed.index("{"):])[0]


def test_a_former_run_with_autotests_says_the_package_was_updated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root = _former_run(tmp_path, monkeypatch)
    status = _answer(capsys, lambda: run_pipeline.cmd_status(SimpleNamespace(project=str(project), run=run_root.name)))
    closed = _answer(capsys, lambda: cmd_materialize(flow_args(project, run_root)))
    said = json.dumps([status, closed], ensure_ascii=False)
    assert status["state"] == "drift" and status["recovery"].startswith(UPDATED) and status["drift"]["fix"].startswith(UPDATED)
    assert closed["reason"] == "BASELINE_DRIFT" and UPDATED in closed["message"]
    assert "изменились после scan" not in said and "верните" not in said and "ваши файлы ни при чём" in closed["human"]


def _before_the_words(former: pytest.MonkeyPatch) -> None:
    rule = secret_rules.secret_rule
    former.setattr(project_inventory, "_secret_rule", lambda *args: rule(*args, former=True))


BESIDE = {"docs/login.md": "password: required\n", "docs/passwords (1).txt": "the list of the fields\n", "docs/server.key (1)": "the list of the fields\n"}  # left out before and taken now; taken before and left out now


def _former_run_beside_them(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    written = helpers_mode_b.module_python

    def with_files(project: Path) -> None:
        written(project)
        for name, text in BESIDE.items():
            _write(project, name, text)

    with monkeypatch.context() as former:
        former.setattr(helpers_mode_b, "module_python", with_files)
        _former(former, _before_the_words)
        project, run_root, _attempt = helpers_mode_b.prepared_project(tmp_path)
    return project, run_root


def test_a_former_run_with_autotests_keeps_its_list_of_files_and_goes_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root = _former_run_beside_them(tmp_path, monkeypatch)
    status = _answer(capsys, lambda: run_pipeline.cmd_status(SimpleNamespace(project=str(project), run=run_root.name)))
    made = _answer(capsys, lambda: cmd_materialize(flow_args(project, run_root)))
    assert status["state"] != "drift" and "drift" not in status, status
    assert made["status"] == "ok", made


@pytest.mark.parametrize("name", BESIDE)
def test_such_a_file_changed_by_a_hand_is_a_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], name: str) -> None:
    project, run_root = _former_run_beside_them(tmp_path, monkeypatch)
    _write(project, name, "No word of it.\n")
    status = _answer(capsys, lambda: run_pipeline.cmd_status(SimpleNamespace(project=str(project), run=run_root.name)))
    assert status["state"] == "drift" and name in status["drift"]["changed"]


def test_a_former_run_with_a_file_changed_by_hand_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root = _former_run(tmp_path, monkeypatch)
    (project / "src" / "sample.py").write_text("changed = 1\n", encoding="utf-8")
    closed = _answer(capsys, lambda: cmd_materialize(flow_args(project, run_root)))
    assert "изменились после scan" in closed["message"] and UPDATED not in closed["message"]


def test_a_former_run_with_a_file_added_by_hand_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root = _former_run(tmp_path, monkeypatch)
    (project / "src" / "helper.py").write_text("HELPER = 1\n", encoding="utf-8")
    status = _answer(capsys, lambda: run_pipeline.cmd_status(SimpleNamespace(project=str(project), run=run_root.name)))
    closed = _answer(capsys, lambda: cmd_materialize(flow_args(project, run_root)))
    assert "src/helper.py" in status["drift"]["changed"] and not status["recovery"].startswith(UPDATED)
    assert "изменились после scan" in closed["message"] and "src/helper.py" in closed["message"] and UPDATED not in closed["message"]


def test_a_former_run_of_a_nested_module_says_updated_of_a_build_file_of_the_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    project = tmp_path / "project"
    module = project / "services" / "api"
    shutil.copytree(Path(__file__).parent / "fixtures" / "projects" / "python-pytest", module, ignore=shutil.ignore_patterns(".skillsrc"))
    (project / ".skillsrc").write_text(json.dumps({
        "schema_version": "5.0.0", "version": "3.0", "project": {"name": "fixture"}, "discovery": {"on_missing": "automatic", "conflict_policy": "ask_user"},
        "modules": [{"id": "python-pytest", "root": "services/api", "stack": {"language": "python", "build_tool": "pip"},
                     "paths": {"source": ["src"], "tests": ["tests"]}, "detected_from": ["services/api/pyproject.toml"],
                     "test": {"framework": "pytest", "adapter_id": "pytest:selected-symbols-v1", "interpreter": MODULE_PYTHON, "build_profile": "default",
                              "adapter_parameters": {}}}]}), encoding="utf-8")
    (project / "build.gradle").write_text("publishing { password 'Qw3rty" + "Zx9' }\n", encoding="utf-8")  # only the new rules read a secret in it
    helpers_mode_b.module_python(module)
    with monkeypatch.context() as former:
        _former(former)
        run_root = helpers_mode_b.reviewed_inputs(project, module="services/api", materialize=False)[4]
    status = _answer(capsys, lambda: run_pipeline.cmd_status(SimpleNamespace(project=str(project), run=run_root.name)))
    closed = _answer(capsys, lambda: cmd_materialize(flow_args(project, run_root)))
    assert "drift_check_error" not in status and status["state"] == "drift" and status["recovery"].startswith(UPDATED), status
    assert closed["reason"] == "BASELINE_DRIFT" and UPDATED in closed["message"], closed


def test_a_parent_build_file_with_a_secret_is_left_out_once_by_a_check_and_refused_by_a_scan(tmp_path: Path) -> None:
    module = tmp_path / "services" / "api"
    module.mkdir(parents=True)
    build = tmp_path / "build.gradle"
    build.write_text("publishing { password 'Qw3rty" + "Zx9' }\n", encoding="utf-8")
    found = project_inventory.build_inventory(tmp_path, module, proved_dependency_files=[build], of_baseline=True)
    assert [row["project_path"] for row in found["exclusions"]] == ["build.gradle"] and not found["files"]
    with pytest.raises(project_inventory.InventoryError, match="local dependency is unsafe"):
        project_inventory.build_inventory(tmp_path, module, proved_dependency_files=[build])


@pytest.mark.parametrize("rules, name, text", [
    (_no_new_form, "src/api_client.py", FORM),  # this version takes less
    (_no_route, "src/routes.py", 'TOKEN = "/api/v1/token"\n'),  # and here more
], ids=["stricter", "looser"])
def test_a_former_run_of_cases_goes_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], rules, name: str, text: str) -> None:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(module, name, text)
    _write(module, "docs/to_do/T1/spec.md", "Задача.\n")
    with monkeypatch.context() as former:
        _former(former, rules)
        scan = _scan(project, former, ["services/api/docs/to_do/T1/spec.md"])
    status = _answer(capsys, lambda: run_pipeline.cmd_status(SimpleNamespace(project=str(project), run=scan["run_id"])))
    assert status["status"] == "ok" and status["state"] != "drift" and status["drift"]["fix"].startswith(UPDATED)
    assert api.main(["prepare", "--run-root", scan["run_root"], "--stage", status["next"]["stage"]]) == 0


def _former_scan_of_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, dict]:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(module, "src/api_client.py", FORM)
    _write(module, "docs/to_do/T1/spec.md", "Задача.\n")
    with monkeypatch.context() as former:
        _former(former)
        scan = _scan(project, former, [TASK])
    return project, module, scan


TASK = "services/api/docs/to_do/T1/spec.md"


def test_the_same_scan_does_not_leave_a_former_run_of_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, _module, first = _former_scan_of_cases(tmp_path, monkeypatch)
    again = _scan(project, monkeypatch, [TASK], expect=2)
    assert again["reason"] == "SCAN_RUN_IN_PROGRESS" and again["run_id"] == first["run_id"], again


def test_the_same_scan_leaves_a_former_run_whose_file_was_changed_by_hand(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, module, first = _former_scan_of_cases(tmp_path, monkeypatch)
    _write(module, "src/app.py", "X = 2\n")
    again = _scan(project, monkeypatch, [TASK])
    [left] = again["abandoned_runs"]
    assert first["run_id"] in left and "дрейф" in left and UPDATED not in left


def test_the_same_scan_leaves_a_former_run_with_autotests_and_says_the_package_was_updated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _python_project(tmp_path, runtime=True)
    _write(project, "services/api/src/api_client.py", FORM)
    with monkeypatch.context() as former:
        _former(former)
        code, first = scan_nested(project, former)
    assert code == 0 and first["policy_profile"] == "local-pilot-v1", first
    code, again = scan_nested(project, monkeypatch)
    [left] = again["abandoned_runs"]
    assert code == 0 and first["run_id"] in left and UPDATED in left and "дрейф" not in left


def test_a_former_scan_cut_half_way_is_not_finished_by_the_new_rules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """The batches it lacks would be made of files the new rules leave out."""
    project = _two_batch_project(tmp_path)
    _write(project, "services/api/src/api_client.py", FORM)
    with monkeypatch.context() as former:
        _former(former)
        _crash_nth(former, pilot_state, "publish_context_selection", 2)
        assert _pipeline(capsys, _scan_argv(project))[0] == 2
    [cut] = (project / ".pilot-runs").iterdir()
    code, again = _pipeline(capsys, _scan_argv(project))
    [left] = again["abandoned_runs"]
    assert code == 0 and again["run_id"] != cut.name and cut.name in left and UPDATED in left


def test_a_former_run_of_cases_with_unreadable_evidence_is_not_told_to_bring_files_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                        capsys: pytest.CaptureFixture[str]) -> None:
    project, module = _project(tmp_path)
    _write(module, "src/api_client.py", FORM)
    _write(module, "docs/to_do/T1/spec.md", "Задача.\n")
    with monkeypatch.context() as former:
        _former(former)
        scan = _scan(project, former, ["services/api/docs/to_do/T1/spec.md"])
    for selection in Path(scan["run_root"], "context-selections").rglob("*.json"):
        selection.write_text("{}", encoding="utf-8")  # the run cannot read what it wrote
    status = _answer(capsys, lambda: run_pipeline.cmd_status(SimpleNamespace(project=str(project), run=scan["run_id"])))
    assert status["state"] == "drift" and status["drift"]["fix"].startswith(UPDATED) and "верните" not in json.dumps(status, ensure_ascii=False), status


def test_the_repair_of_a_former_run_says_the_package_was_updated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_journal, "derive_state", lambda root: {"attempts": [{"attempt_id": "a", "module": "."}]})
    monkeypatch.setattr(run_scan, "baseline_check", lambda *args, **kwargs: {"status": "DECLARED_INPUT_DRIFT", "changed": ["src/a.py"], "rules_changed": True})
    [said] = repair_circle._project_changed(tmp_path, tmp_path, "a")
    assert said.startswith(UPDATED) and "изменились" not in said


def test_a_former_run_under_repair_is_closed_and_not_called_changed() -> None:
    facts = {"attempt_id": "a", "next_step": ("automation", "prepare"), "repair_circle": True, "policy_profile": "local-pilot-v1",
             "drift": {"changed": ["src/a.py"], "rules_changed": True}, "repair_files": [stages.RULES_UPDATED]}
    said = stages.next_action(facts)
    assert said["state"] == "closure" and said["recovery"].startswith(UPDATED) and "изменил" not in said["recovery"]


@pytest.mark.parametrize("where", ["аргументами «a» и «b»", "значения через двоеточие"], ids=["a step", "an objective"])
def test_a_former_import_with_a_cookie_goes_on_and_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                                               where: str) -> None:
    text = CSV.replace(where, COOKIE)
    with monkeypatch.context() as former:
        _former(former, _no_headers)
        run = csv_to_generator(tmp_path, former, text)
    root, project = run["root"], run["project"]
    attempt = derive_state(root)["attempts"][-1]
    assert is_code_requirements(root, attempt, requirements_answer(root, run["attempt_id"]))  # by it the merged marker is not read as OpenSpec
    assert api.main(["prepare", "--run-root", str(root), "--stage", batch_stage(run)]) == 0, capsys.readouterr().out
    finished = _answer(capsys, lambda: run_pipeline.cmd_finish(SimpleNamespace(project=str(project), run=root.name, abandon="LEFT_BEFORE_REVIEW")))
    report = _answer(capsys, lambda: run_pipeline.cmd_report(SimpleNamespace(project=str(project), run=root.name)))
    assert finished["status"] == "ok" and report["status"] == "ok", (finished, report)


def test_a_former_import_with_documents_keeps_its_merged_marker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    with monkeypatch.context() as former:
        _former(former, _no_headers)
        project = docs_csv_project(tmp_path)
        csv = project / "cases" / "zephyr.csv"
        csv.write_bytes(csv.read_bytes().replace("с пустой правой частью".encode(), COOKIE.encode()))  # a case no document asks for: its requirement is its objective
        _code, scan = csv_scan(project, former, docs=["docs/req.md"])
        root, attempt_id = Path(scan["run_root"]), scan["attempt_id"]
        assert _call(capsys, "prepare", root, REQUIREMENTS)[0] == 0
        _put(root, REQUIREMENTS, links_answer())
        assert _call(capsys, "submit", root, REQUIREMENTS)[0] == 0
        _answer_the_part(capsys, root, attempt_id)  # the merged marker is written here
    _put(root, PLAN, SUBJECT)
    code, out = _call(capsys, "submit", root, PLAN)
    assert code == 0 and out["result"]["plan"]["batches"], out
