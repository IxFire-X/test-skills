"""The plan of scan: every stop of the plan is a row of ``ready`` and the refusal of ``scan`` — one code, one text, one fix, and no run behind the refusal.

One table (a request that stops, the code it stops with) replaces the pairs of ``test_ready_scan_parity``: for each row the first stop of ``ready`` and the
refusal of ``scan`` are compared field by field."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_project import csv_project, csv_row
from tests.test_c4_links import _link
from tools import ready, run_pipeline, run_scan, scan_plan

FIXTURE_MULTI = Path(__file__).parent / "fixtures" / "maven-multimodule"
DOC = "docs/req.md"


def _scan(project: Path, monkeypatch: pytest.MonkeyPatch, *, docs: list[str], module: str | None = None, target: str | None = None,
          cases: str | None = None, reference: str | None = None, profile: str = "cases-only-v1", flags: tuple[str, ...] = ()) -> tuple[int, dict[str, Any]]:
    printed: list[dict[str, Any]] = []
    monkeypatch.setattr(run_pipeline, "_print", printed.append)
    args = ["scan", "--project", str(project), "--profile", profile, "--new-run", *flags]
    for doc in docs:
        args += ["--docs", doc]
    for flag, value in (("--module", module), ("--target", target), ("--cases", cases), ("--reference", reference)):
        if value is not None:
            args += [flag, value]
    code = run_pipeline.main(args)
    return code, json.loads(json.dumps(printed[-1], ensure_ascii=False, default=str))


def _stops(report: dict[str, Any]) -> list[dict[str, Any]]:
    return [row for row in report["checks"] if row["level"] == "STOP" and row["id"] != "pack"]  # the pack row is the manifest of the delivery, rebuilt by its own commit


def agree(project: Path, monkeypatch: pytest.MonkeyPatch, code: str, *, docs: list[str] | None = None, runs_left: bool = False, **request: Any) -> None:
    """The first stop of ``ready`` and the refusal of ``scan`` for one request: the same code, the same text, the same fix; the refusal leaves no run."""
    docs = [DOC] if docs is None else docs
    profile = request.get("profile", "cases-only-v1")
    report = ready.check(project, docs, profile, request.get("module"), request.get("target"), request.get("cases"), request.get("reference"))
    exit_code, refusal = _scan(project, monkeypatch, docs=docs, **request)
    refusal = {**refusal, "reason": refusal.get("reason") or refusal.get("code"), "detail": refusal.get("detail") or refusal.get("message")}  # a refusal with a code of its own prints «code» and «message»
    stops = _stops(report)
    assert report["status"] == "BLOCKED" and stops, report["checks"]
    assert exit_code == 2 and refusal["status"] == "error" and refusal["reason"] == code, refusal
    first = stops[0]
    assert first.get("fix"), first  # a stop without a fix leaves the person with nothing to do
    plan = scan_plan.build_plan(project, docs, profile=profile, module=request.get("module"), target=request.get("target"), cases=request.get("cases"),
                                reference=request.get("reference"), full=False)
    assert all(row.get("code") for row in plan["verdicts"] if row["level"] == "STOP"), plan["verdicts"]  # scan refuses by the code: a stop of the plan made for scan has one
    detail = str(refusal["detail"]).removeprefix(f"{code}: ")
    assert first["message"].count(code) == 1 and detail in first["message"], (first["message"], refusal["detail"])
    assert first.get("fix") == refusal["fix"], (first.get("fix"), refusal["fix"])
    assert "run_id" not in refusal and (runs_left or not (project / ".pilot-runs").exists()), "a refusal of the plan creates no run"


def _project(tmp_path: Path) -> Path:
    return csv_project(tmp_path)


def _skillsrc(project: Path, **changes: Any) -> None:
    manifest = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    manifest.update(changes)
    (project / ".skillsrc").write_text(json.dumps(manifest), encoding="utf-8")


def _documents_only(tmp_path: Path) -> Path:
    project = tmp_path / "doc-only"
    (project / "docs").mkdir(parents=True)
    (project / DOC).write_text("# Требования\n\nВладелец питомца: имя, фамилия, телефон из 10 цифр.\n", encoding="utf-8")
    return project


def test_no_document_and_no_cases_is_a_stop(tmp_path: Path, monkeypatch) -> None:
    agree(_project(tmp_path), monkeypatch, "DOCS_REQUIRED", docs=[])


def test_the_cases_of_the_tester_are_the_document_of_the_run(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    report = ready.check(project, [], "cases-only-v1", None, None, "cases/zephyr.csv", None)
    exit_code, answer = _scan(project, monkeypatch, docs=[], cases="cases/zephyr.csv")
    assert not _stops(report) and exit_code == 0 and answer["status"] == "ok"


def test_a_document_that_is_not_there(tmp_path: Path, monkeypatch) -> None:
    agree(_project(tmp_path), monkeypatch, "SNAPSHOT_DOCS", docs=["docs/nope.md"])


def test_a_document_outside_the_project(tmp_path: Path, monkeypatch) -> None:
    agree(_project(tmp_path), monkeypatch, "SNAPSHOT_DOCS", docs=["../outside.md"])


def test_a_document_that_is_not_utf8(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    (project / "docs" / "w.md").write_bytes("# Сумма\n\nСлучай\n".encode("cp1251"))
    agree(project, monkeypatch, "DOCS_ENCODING", docs=["docs/w.md"])
    assert [row["id"] for row in _stops(ready.check(project, ["docs/w.md"], "cases-only-v1"))] == ["docs:docs/w.md"]


def test_a_section_the_document_lacks(tmp_path: Path, monkeypatch) -> None:
    agree(_project(tmp_path), monkeypatch, "TASK_DOC_SECTION_MISSING", docs=[f"{DOC}#Нет такого раздела"])


def test_a_file_and_its_own_section(tmp_path: Path, monkeypatch) -> None:
    agree(_project(tmp_path), monkeypatch, "TASK_DOC_SECTION_CONFLICT", docs=[DOC, f"{DOC}#Сумма"])


def test_a_zephyr_csv_named_as_a_document(tmp_path: Path, monkeypatch) -> None:
    agree(_project(tmp_path), monkeypatch, "DOCS_ZEPHYR_CSV", docs=["cases/zephyr.csv"])


def test_a_document_in_a_folder_the_inventory_leaves_out(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    (project / "build").mkdir()
    shutil.copy(project / "docs" / "req.md", project / "build" / "req.md")
    agree(project, monkeypatch, "TASK_DOC_OUTSIDE_CONTEXT", docs=["build/req.md"])


def test_two_documents_the_inventory_leaves_out(tmp_path: Path, monkeypatch) -> None:
    """scan refuses by the first of them, ready says both: the first row of ready is the refusal of scan."""
    project = _project(tmp_path)
    (project / "build").mkdir()
    for name in ("a.md", "b.md"):
        shutil.copy(project / "docs" / "req.md", project / "build" / name)
    agree(project, monkeypatch, "TASK_DOC_OUTSIDE_CONTEXT", docs=["build/a.md", "build/b.md"])
    paths = [row.get("details", {}).get("path") for row in _stops(ready.check(project, ["build/a.md", "build/b.md"], "cases-only-v1"))]
    assert paths == ["build/a.md", "build/b.md"], paths


def test_a_module_the_project_does_not_have(tmp_path: Path, monkeypatch) -> None:
    agree(_project(tmp_path), monkeypatch, "MODULE_UNKNOWN", module="no-such-module")


def test_a_module_of_several_is_not_named(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "multi"
    shutil.copytree(FIXTURE_MULTI, project)
    agree(project, monkeypatch, "MODULE_REQUIRED", docs=["docs/feature.md"])


def test_a_module_whose_folder_is_not_there(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    manifest = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    manifest["modules"][0]["root"] = "no-such-folder"
    _skillsrc(project, modules=manifest["modules"])
    agree(project, monkeypatch, "MODULE_ROOT_INVALID")


def test_a_target_the_module_does_not_have(tmp_path: Path, monkeypatch) -> None:
    agree(_project(tmp_path), monkeypatch, "SOURCE_TARGET_INVALID", target="no-such-folder")


def test_a_project_of_documents_has_nothing_to_run(tmp_path: Path, monkeypatch) -> None:
    agree(_documents_only(tmp_path), monkeypatch, "NO_BUILD_MODULE", profile="local-pilot-v1")


def test_a_run_folder_that_is_a_link(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    (tmp_path / "elsewhere").mkdir()
    _link(project / ".pilot-runs", tmp_path / "elsewhere", "junction")
    agree(project, monkeypatch, "RUN_ROOT_UNSAFE", runs_left=True)


def test_a_profile_the_package_does_not_have(tmp_path: Path, monkeypatch) -> None:
    from tools import execution_gate

    monkeypatch.setattr(execution_gate, "resolve_profile", lambda profile: ("cases-only-v1", "в этой поставке нет файлов исполнения (tools/exec_*.py): local-pilot-v1 она не предлагает"))
    agree(_project(tmp_path), monkeypatch, "PROFILE_NOT_IN_PACKAGE", profile="local-pilot-v1")


def test_a_skillsrc_in_the_old_format(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    (project / ".skillsrc").write_text("limits:\n  context_batch_bytes: 1000\n", encoding="utf-8")
    agree(project, monkeypatch, "invalid_json")
    assert [row["id"] for row in _stops(ready.check(project, [DOC], "cases-only-v1"))] == ["skillsrc"]  # the module row says nothing of a file that is read no further


def _samples(project: Path, name: str, text: str | None = None) -> None:
    _skillsrc(project, style={"samples": name})
    if text is not None:
        (project / name).write_text(text, encoding="utf-8")


def test_style_samples_that_are_not_there(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    _samples(project, "cases/missing.csv")
    agree(project, monkeypatch, "SNAPSHOT_DOCS")


def test_style_samples_that_are_no_csv(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    _samples(project, DOC)
    agree(project, monkeypatch, "ZEPHYR_CSV_NOT_CSV")


def test_style_samples_with_a_secret(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    _samples(project, "cases/style.csv", csv_row(data="token ghp_" + "a1B2c3D4" * 5))
    agree(project, monkeypatch, "IMPORT_CSV_SECRET")


def test_a_reference_that_is_not_there(tmp_path: Path, monkeypatch) -> None:
    agree(_project(tmp_path), monkeypatch, "SNAPSHOT_DOCS", reference="cases/missing.csv")


def test_a_stop_put_into_the_plan_is_a_row_of_ready_without_a_line_of_ready(tmp_path: Path, monkeypatch) -> None:
    from tools import scan_plan

    def new_stop(*_args: Any, **_kwargs: Any) -> list[dict[str, Any]]:
        return [scan_plan.verdict("new:stop", "STOP", "SOME_NEW_CODE", "the plan stops here", "the fix of the plan")]

    monkeypatch.setattr(scan_plan, "request_verdicts", new_stop)
    [row] = _stops(ready.check(_project(tmp_path), [DOC], "cases-only-v1"))[:1]
    assert "SOME_NEW_CODE" in row["message"] and row["fix"] == "the fix of the plan"
    exit_code, refusal = _scan(_project(tmp_path / "again"), monkeypatch, docs=[DOC])
    assert exit_code == 2 and refusal["reason"] == "SOME_NEW_CODE" and refusal["fix"] == "the fix of the plan"


def test_the_requirements_document_is_parsed_once_by_ready(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    count = {"parsed": 0}
    real = run_scan._read_docs

    def counting(*args: Any, **kwargs: Any) -> Any:
        count["parsed"] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(run_scan, "_read_docs", counting)
    assert not _stops(ready.check(project, [DOC], "cases-only-v1"))
    assert count["parsed"] == 1


def test_scan_gives_the_notes_of_the_plan_beside_its_warnings(tmp_path: Path, monkeypatch) -> None:
    exit_code, answer = _scan(_project(tmp_path), monkeypatch, docs=[DOC])
    notes = {row["id"] for row in answer["plan_notes"]}
    assert exit_code == 0 and {"run:freeze", "review:isolation"} <= notes
    assert all("plan_notes" not in str(warning) for warning in answer.get("warnings") or [])


def test_the_mode_of_the_run_is_a_field_of_the_plan(tmp_path: Path) -> None:
    from tools import scan_plan

    plan = scan_plan.build_plan(_project(tmp_path), [DOC], profile="cases-only-v1")
    assert plan["mode"]["profile"] == "cases-only-v1" and plan["mode"]["skipped"] is None


def test_ready_writes_nothing_into_the_project(tmp_path: Path) -> None:
    project = _project(tmp_path)
    _samples(project, "cases/missing.csv")

    def tree() -> dict[str, bytes]:
        return {path.relative_to(project).as_posix(): path.read_bytes() for path in sorted(project.rglob("*")) if path.is_file()}

    before = tree()
    ready.check(project, [DOC], "cases-only-v1", cases="cases/zephyr.csv", reference="cases/zephyr.csv")
    assert tree() == before and not (project / ".pilot-runs").exists()
