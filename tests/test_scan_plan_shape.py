"""The plan of scan, round 2 — its shape: no broad ``except`` in the plan, imports of the plan at the top of the module, a fault of the package is one row of ``ready`` and no row of ``scan``,
and no advice or command of the delivery leads to a ``scan`` that has no document."""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

from tests.test_scan_plan_table import DOC, _project, _scan, _stops
from tools import ready, run_scan, scan_plan

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "tools" / "scan_plan.py"


def _functions_imports(path: Path) -> list[tuple[int, str]]:
    source = path.read_text(encoding="utf-8")
    lines = source.splitlines()
    return [(node.lineno, lines[node.lineno - 1]) for node in ast.walk(ast.parse(source)) if isinstance(node, (ast.Import, ast.ImportFrom)) and node.col_offset > 0]


def test_the_plan_has_no_broad_except() -> None:
    broad = [node.lineno for node in ast.walk(ast.parse(PLAN.read_text(encoding="utf-8"))) if isinstance(node, ast.ExceptHandler)
             and (node.type is None or (isinstance(node.type, ast.Name) and node.type.id in {"Exception", "BaseException"}))]
    assert not broad, f"a fault of the package is the business of ready (one row) and of the common path of scan, not of the plan: lines {broad}"


def test_an_import_of_the_plan_is_inside_a_function_only_for_a_cycle() -> None:
    inside = [(number, line.strip()) for number, line in _functions_imports(PLAN) if "cycle" not in line]
    assert not inside, f"an import goes to the top of the module, or says the cycle it breaks: {inside}"


def test_ready_says_a_fault_of_the_package_in_one_row(tmp_path: Path, monkeypatch) -> None:
    def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(scan_plan, "build_plan", broken)
    report = ready.check(_project(tmp_path), [DOC], "cases-only-v1")
    plan_rows = [row for row in _stops(report) if "boom" in row["message"]]
    assert len(plan_rows) == 1 and plan_rows[0]["message"] == "проверка не закончена — ошибка пакета, а не проекта: RuntimeError: boom", plan_rows
    assert plan_rows[0]["fix"] == "пришлите эту строку тому, кто дал вам пакет" and report["status"] == "BLOCKED"


def test_ready_says_a_package_that_cannot_be_imported_in_one_row(tmp_path: Path, monkeypatch) -> None:
    import tools

    monkeypatch.delattr(tools, "scan_plan")
    monkeypatch.setitem(sys.modules, "tools.scan_plan", None)  # the import of the plan fails
    report = ready.check(_project(tmp_path), [DOC], "cases-only-v1")
    rows = [row for row in _stops(report) if row["message"].startswith("проверка не закончена — ошибка пакета, а не проекта: ")]
    assert len(rows) == 1 and rows[0]["fix"] == "пришлите эту строку тому, кто дал вам пакет", report["checks"]


def test_scan_does_not_hide_a_fault_of_the_package(tmp_path: Path, monkeypatch) -> None:
    def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    project = _project(tmp_path)
    monkeypatch.setattr(scan_plan, "build_plan", broken)
    exit_code, answer = _scan(project, monkeypatch, docs=[DOC])
    assert exit_code == 2 and answer["reason"] == "boom" and "проверка не закончена" not in str(answer), answer  # the common path, as before the plan
    assert not (project / ".pilot-runs").exists()


# ---- a scan the delivery names has a document ------------------------------------------------------------------------------------------------------------

def _plain_constants(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    parts = {id(part) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for part in node.values}  # a piece of a command put together in code
    return [(node.lineno, node.value) for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in parts]


def test_no_text_of_the_code_names_a_scan_command_without_a_document() -> None:
    bad = [(path.name, number) for path in sorted((ROOT / "tools").glob("*.py")) for number, text in _plain_constants(path)
           if re.search(r"scan --project|run_pipeline scan", text) and not re.search(r"--docs|--cases|--complement", text)]  # a complement takes the documents of its run
    assert not bad, f"a scan without --docs and --cases is DOCS_REQUIRED: {bad}"


def test_the_command_of_a_request_with_no_document_names_one(tmp_path: Path) -> None:
    command = run_scan.scan_command(tmp_path, {"profile": "cases-only-v1"})
    assert "--docs <документ>" in command, command


SAID = re.compile(r"без `--docs`|without `--docs`|в том числе без|also without")
PLACES = ("USAGE.md", "HOW-TO-USE.md", "README.md", "QUICKSTART.md", "skills/orchestrate/references/openspec.md", "skills/orchestrate/SKILL.md")


@pytest.mark.parametrize("name", PLACES)
def test_no_text_of_the_delivery_says_a_scan_goes_on_without_documents(name: str) -> None:
    text = " ".join((ROOT / name).read_text(encoding="utf-8").split())
    sentences = re.split(r"(?<=[.;])\s", text)
    bad = [sentence[:140] for sentence in sentences if SAID.search(sentence) and "--cases" not in sentence]
    assert not bad, f"a scan without --docs is refused (DOCS_REQUIRED) unless --cases is given: {bad}"


def test_the_fix_of_a_delivery_without_the_execution_names_a_document() -> None:
    from tools import fixes

    fix = fixes.fix_for("MODE_B_NOT_IN_PACKAGE")
    assert fix is not None and "--docs" in fix, fix


def test_a_stop_of_the_plan_made_for_scan_always_has_a_code(tmp_path: Path, monkeypatch) -> None:
    """The questions of .skillsrc are ready's: where the module cannot be chosen, the plan made for scan says no row (scan asks its own), the plan made for ready says the row."""
    def refuses(*_args, **_kwargs):
        raise ValueError("boom")

    monkeypatch.setattr(scan_plan, "check_module", refuses)
    project = _project(tmp_path)
    for_scan = scan_plan.build_plan(project, [DOC], profile="cases-only-v1", full=False)
    assert not [row for row in for_scan["verdicts"] if row["level"] == "STOP" and not row.get("code")], for_scan["verdicts"]
    for_ready = scan_plan.build_plan(project, [DOC], profile="cases-only-v1")
    assert any(row["id"] == "module" and row["level"] == "STOP" for row in for_ready["verdicts"])
