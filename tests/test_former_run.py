"""A run scanned by another version of the package, whose rules of secrets left other files out: it goes on, or it says the package was updated — never that
the person changed the files."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import helpers_mode_b
from tests.helpers_project import CSV
from tests.helpers_run import batch_stage, csv_scan, csv_to_generator, docs_csv_project, links_answer
from tests.p4_flow import flow_args
from tests.test_phase2_scan import _project
from tests.test_scan_exclusions import _write
from tests.test_stage_steps import PLAN, REQUIREMENTS, SUBJECT, _answer_the_part, _call, _put
from tests.test_task_docs_context import _scan
from tools import api, project_inventory, repair_circle, run_journal, run_pipeline, run_scan, secret_rules, stages
from tools.cases_import import is_code_requirements, requirements_answer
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


@pytest.mark.slow
def test_a_former_run_with_autotests_says_the_package_was_updated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root = _former_run(tmp_path, monkeypatch)
    status = _answer(capsys, lambda: run_pipeline.cmd_status(SimpleNamespace(project=str(project), run=run_root.name)))
    closed = _answer(capsys, lambda: cmd_materialize(flow_args(project, run_root)))
    said = json.dumps([status, closed], ensure_ascii=False)
    assert status["state"] == "drift" and status["recovery"].startswith(UPDATED) and status["drift"]["fix"].startswith(UPDATED)
    assert closed["reason"] == "BASELINE_DRIFT" and UPDATED in closed["message"]
    assert "изменились после scan" not in said and "верните" not in said


@pytest.mark.slow
def test_a_former_run_with_a_file_changed_by_hand_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root = _former_run(tmp_path, monkeypatch)
    (project / "src" / "sample.py").write_text("changed = 1\n", encoding="utf-8")
    closed = _answer(capsys, lambda: cmd_materialize(flow_args(project, run_root)))
    assert "изменились после scan" in closed["message"] and UPDATED not in closed["message"]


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
