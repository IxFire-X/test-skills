"""The plan of scan, round 2 — what the plan worked out the run does not work out again, the mode names every reason, the note on the review has no command.

The run takes the mode (and the reason of a lowering) from the plan; the lowering takes the inventory of the plan; the module is looked for in the project once."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_project import java_project, python_project
from tests.test_scan_plan_table import DOC, _project, _scan
from tools import project_inventory, ready, run_scan, run_status, scan_plan

NESTED_DOCS = ["services/api/docs/feature.md"]


def _lowered_project(tmp_path: Path) -> Path:
    """A module with tests against a stand with no address (``paths.context``, no ``service_url_env``) and no interpreter: two reasons for ``cases-only-v1``."""
    project = python_project(tmp_path, runtime=False)
    (project / "api-tests").mkdir()
    (project / "api-tests" / "test_api.py").write_text("def test_it():\n    pass\n", encoding="utf-8")
    manifest = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    manifest["modules"][0].setdefault("paths", {})["context"] = ["api-tests"]
    (project / ".skillsrc").write_text(json.dumps(manifest), encoding="utf-8")
    return project


def _module(project: Path) -> dict[str, Any]:
    return json.loads((project / ".skillsrc").read_text(encoding="utf-8"))["modules"][0]


def test_the_lowering_names_every_reason(tmp_path: Path) -> None:
    project = _lowered_project(tmp_path)
    found = scan_plan.lowering(project, _module(project))
    assert [row["id"] for row in found][:2] == ["test:level", "execution:build"], found
    plan = scan_plan.build_plan(project, NESTED_DOCS, profile="local-pilot-v1", module="nested")
    assert plan["mode"]["profile"] == "cases-only-v1" and plan["mode"]["skipped"]
    assert plan["mode"]["skipped"]["reason"] == found[0]["reason"] and "сборка не готова" not in plan["mode"]["skipped"]["reason"]  # the first of them, as it was
    rows = {row["id"]: row for row in plan["verdicts"]}
    assert rows["execution:build"]["level"] == "WARN"  # beside the row of the level


def test_the_run_takes_the_mode_and_the_reason_from_the_plan(tmp_path: Path, monkeypatch) -> None:
    project = _lowered_project(tmp_path)
    monkeypatch.setattr(run_status, "_execution_skipped", lambda *_args, **_kwargs: pytest.fail("the plan has said it: the run does not work it out again"))
    seen: list[Any] = []
    from tools import pilot_state

    real = pilot_state.create_scan_run
    monkeypatch.setattr(pilot_state, "create_scan_run", lambda project_root, profile, authorization, request, skipped, *a, **k: (seen.append(skipped), real(project_root, profile, authorization, request, skipped, *a, **k))[1])
    exit_code, answer = _scan(project, monkeypatch, docs=NESTED_DOCS, module="nested", profile="local-pilot-v1")
    assert exit_code == 0, answer
    assert seen and seen[0]["reason"] == scan_plan.lowering(project, _module(project))[0]["reason"], seen


def test_the_lowering_takes_the_inventory_of_the_plan(tmp_path: Path, monkeypatch) -> None:
    project = python_project(tmp_path, runtime=True)
    builds: list[int] = []
    real = project_inventory._build_inventory
    monkeypatch.setattr(project_inventory, "_build_inventory", lambda *a, **k: (builds.append(1), real(*a, **k))[1])
    plan = scan_plan.build_plan(project, NESTED_DOCS, profile="local-pilot-v1", module="nested")
    assert plan["inventory"] is not None and len(builds) == 1, (len(builds), [row["message"] for row in plan["verdicts"] if row["level"] == "STOP"])


def test_the_module_is_looked_for_in_the_project_once(tmp_path: Path, monkeypatch) -> None:
    from tools import discover_project as owner

    project = java_project(tmp_path)  # no .skillsrc, one module, none named: the question «which module» and the choice both look at the project
    found: list[int] = []
    real = owner.discover_project

    def counted(*args, **kwargs):
        found.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(owner, "discover_project", counted)
    row, module = scan_plan.check_module(project, None)
    assert module is not None and len(found) == 1, (len(found), row)


# ---- the note on the review ------------------------------------------------------------------------------------------------------------------------------

ISOLATION = "ревьюер кейсов нужен в свежем контексте: отдельный субагент или вызов без истории генерации"


def _isolation(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in rows if row["id"] == "review:isolation"]


def test_the_note_on_the_review_has_no_command(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    [row] = _isolation(ready.check(project, [DOC], "cases-only-v1")["checks"])
    assert row["message"] == ISOLATION and "details" not in row and "fix" not in row, row
    _exit, answer = _scan(project, monkeypatch, docs=[DOC])
    [note] = _isolation(answer["plan_notes"])
    assert note["message"] == ISOLATION and "accept-self-review" not in json.dumps(answer["plan_notes"]), note
    _exit, accepted = _scan(project, monkeypatch, docs=[DOC], flags=("--accept-self-review",))
    assert not _isolation(accepted["plan_notes"]), accepted["plan_notes"]


def test_the_note_on_the_review_is_not_printed_where_the_review_in_the_session_is_accepted(tmp_path: Path) -> None:
    project = _project(tmp_path)
    plan = scan_plan.build_plan(project, [DOC], profile="cases-only-v1", accept_self_review=True)
    assert not _isolation(plan["notes"]), plan["notes"]
    assert _isolation(scan_plan.build_plan(project, [DOC], profile="cases-only-v1")["notes"])


def test_a_scan_filters_the_context_once(tmp_path: Path, monkeypatch) -> None:
    """The plan filtered the context of the inventory it holds; the run asks the same question of the same inventory and takes the answer (the first scan of a project with no .skillsrc
    has an inventory of its own: it writes .skillsrc first)."""
    project = python_project(tmp_path, runtime=True)
    calls: list[int] = []
    real = run_scan.context_filter
    monkeypatch.setattr(run_scan, "context_filter", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    for _round in range(2):  # the second is --new-run on the same project
        calls.clear()
        exit_code, answer = _scan(project, monkeypatch, docs=NESTED_DOCS, module="nested")
        assert exit_code == 0 and len(calls) == 1, (answer, len(calls))


def test_a_changed_file_is_no_reason_to_take_the_answer_of_before(tmp_path: Path, monkeypatch) -> None:
    """The answer is the answer for this inventory: a file the inventory takes with other bytes is another inventory, asked again."""
    project = python_project(tmp_path, runtime=True)
    scan_plan.build_plan(project, NESTED_DOCS, profile="cases-only-v1", module="nested")
    calls: list[int] = []
    real = run_scan.context_filter
    monkeypatch.setattr(run_scan, "context_filter", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    from tools import run_store

    token = run_store.CLOSURE_CACHE.set({})
    try:
        for text in ("x = 1\n", "x = 2\n"):
            (project / "services" / "api" / "src" / "app.py").write_text(text, encoding="utf-8")
            scan_plan.build_plan(project, NESTED_DOCS, profile="cases-only-v1", module="nested")
    finally:
        run_store.CLOSURE_CACHE.reset(token)
    assert len(calls) == 2, calls
