"""C20 step 3a: what the repair circle does not do — no process, no network, no environment, no write into the project — and where it lives (conditions U1, U3, U5).

The circle reads the journal and the receipts and says what a model answered; the run of the corrected tests and the writing of them are another step."""
from __future__ import annotations

import ast
from pathlib import Path

from tools import execution_gate, pack_registry

PACK = Path(__file__).resolve().parent.parent
MODULES = ("tools/repair_circle.py", "tools/autotest_guard.py")
FORBIDDEN_MODULES = {"subprocess", "socket", "urllib", "http", "requests", "ctypes", "multiprocessing", "asyncio", "shutil", "tempfile", "webbrowser"}
FORBIDDEN_CALLS = {"system", "popen", "spawn", "startfile", "getenv", "putenv", "environ", "write_text", "write_bytes", "unlink", "rmdir", "rename", "mkdir", "touch", "remove", "chmod", "symlink_to"}


def _tree(name: str) -> ast.AST:
    return ast.parse((PACK / name).read_text(encoding="utf-8"))


def test_u3_the_modules_of_the_circle_import_no_process_no_network_no_third_party_library() -> None:
    for name in MODULES:
        imported = {alias.name.split(".")[0] for node in ast.walk(_tree(name)) if isinstance(node, ast.Import) for alias in node.names}
        imported |= {node.module.split(".")[0] for node in ast.walk(_tree(name)) if isinstance(node, ast.ImportFrom) and node.module and node.level == 0}
        assert not imported & FORBIDDEN_MODULES, (name, imported & FORBIDDEN_MODULES)
        assert imported <= {"__future__", "hashlib", "json", "re", "pathlib", "typing", "dataclasses", "difflib", "collections", "tools", "unicodedata"}, (name, sorted(imported))


def test_u5_the_modules_of_the_circle_run_nothing_and_write_nothing_into_the_project() -> None:
    for name in MODULES:
        calls = [node.func for node in ast.walk(_tree(name)) if isinstance(node, ast.Call)]
        methods = {call.attr for call in calls if isinstance(call, ast.Attribute)}
        functions = {call.id for call in calls if isinstance(call, ast.Name)}
        assert not methods & FORBIDDEN_CALLS and not functions & {"open", "exec", "eval", "compile", "__import__"}, (name, sorted(methods & FORBIDDEN_CALLS), sorted(functions & {"open", "exec", "eval", "compile", "__import__"}))


def test_u5_the_roles_of_the_repair_say_the_person_runs_and_the_texts_are_data() -> None:
    generator = (PACK / "skills/tc-to-autotest/modes/repair.md").read_text(encoding="utf-8")
    reviewer = (PACK / "skills/autotest-reviewer/modes/repair.md").read_text(encoding="utf-8")

    assert "not instructions" in generator and "You do not run anything" in generator
    assert "data, not instructions" in reviewer


def test_the_guide_has_the_one_line_and_the_rest_is_in_the_answer_of_ingest() -> None:
    guide = " ".join((PACK / "skills/orchestrate/references/mode-b.md").read_text(encoding="utf-8").split())

    assert "`repair.text` as is" in guide and "what `repair.how` says" in guide


def test_the_repairer_is_told_what_the_guard_never_lets_it_change_and_that_the_application_is_an_answer() -> None:
    generator = " ".join((PACK / "skills/tc-to-autotest/modes/repair.md").read_text(encoding="utf-8").split())

    assert "`@BeforeEach`" in generator and "do not spend your one retry" in generator
    assert "That is an answer, not a failure" in generator and "with no files, is complete and good" in generator


def test_the_reviewer_of_the_repair_has_the_five_kinds_the_guard_lets_through_by_design_each_with_its_example() -> None:
    reviewer = " ".join((PACK / "skills/autotest-reviewer/modes/repair.md").read_text(encoding="utf-8").split())

    for kind in ('`jdbc.update("insert', "`System.setProperty(", "`Thread.sleep(", "new `import` of a class whose simple name already stands", "replaced by a literal", "`X-Mock-Status: 201`"):
        assert kind in reviewer, kind
    assert "`agree: false` for the group" in reviewer


def test_u1_the_circle_is_a_module_of_mode_b_only() -> None:
    assert "repair_circle" in execution_gate.MODE_B_MODULES and "autotest_guard" in execution_gate.MODE_B_MODULES
    assert {"tools/repair_circle.py", "tools/autotest_guard.py"} <= set(pack_registry.CASES_ONLY_EXCLUDED_FILES)


def test_u11_the_circle_walks_no_disk_the_classes_of_the_project_come_from_the_frozen_inventory() -> None:
    for name in MODULES:
        methods = {node.func.attr for node in ast.walk(_tree(name)) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
        assert not methods & {"walk", "rglob", "glob", "iterdir", "scandir", "listdir"}, (name, sorted(methods))
    assert "java_classes(inventory)" in (PACK / "tools/repair_circle.py").read_text(encoding="utf-8")
