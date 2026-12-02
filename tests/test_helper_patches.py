"""A patch of a shared builder goes into the module of ``tests/helpers_*`` the builder takes its names from.  The aliases a test file keeps of
those modules are not the builder's names: a patch there reaches nothing, and the test may pass for the wrong reason (v0.9 step 0.3)."""
from __future__ import annotations

import ast
import re
from pathlib import Path

TESTS = Path(__file__).resolve().parent
_DOTTED = re.compile(r"tests\.(test_\w+)\.(\w+)")


def _aliases_of_helpers(module: str) -> set[str]:
    """The names ``tests.<module>`` takes from tests/helpers_* at its top."""
    tree = ast.parse((TESTS / f"{module}.py").read_text(encoding="utf-8"))
    return {alias.asname or alias.name for node in tree.body if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("tests.helpers_")
            for alias in node.names}


def _patched(node: ast.AST, modules: dict[str, str]) -> tuple[str | None, str | None]:
    """(test module, name) that *node* patches: ``setattr`` or ``patch.object`` of a module, ``setattr`` or ``patch`` of a dotted name, an assignment."""
    if isinstance(node, ast.Call) and node.args:
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str) and (dotted := _DOTTED.fullmatch(first.value)):
            return dotted.group(1), dotted.group(2)
        if isinstance(node.func, ast.Attribute) and node.func.attr in ("setattr", "object") and len(node.args) > 1:
            return modules.get(ast.unparse(first)), getattr(node.args[1], "value", None)
    if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Attribute):
        return modules.get(ast.unparse(node.targets[0].value)), node.targets[0].attr
    return None, None


def _stale_patches(path: Path) -> list[str]:
    """The patches in *path* of such an alias, of another test file or of its own module."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules = {"sys.modules[__name__]": path.stem}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "tests":
            modules.update({a.asname or a.name: a.name for a in node.names if a.name.startswith("test_")})
        elif isinstance(node, ast.Import):
            modules.update({a.asname or a.name: a.name.removeprefix("tests.") for a in node.names if a.name.startswith("tests.test_")})
    found = []
    for node in ast.walk(tree):
        owner, name = _patched(node, modules)
        if owner and (TESTS / f"{owner}.py").is_file() and name in _aliases_of_helpers(owner):
            found.append(f"{path.name}:{node.lineno} patches {owner}.{name}")
    return found


def test_no_test_patches_the_alias_of_a_shared_builder() -> None:
    found = [row for path in sorted(TESTS.glob("test_*.py")) for row in _stale_patches(path)]
    assert found == [], "patch the name in the tests/helpers_* module the builder takes it from:\n" + "\n".join(found)


def test_the_guard_sees_the_shapes_of_a_patch(tmp_path: Path) -> None:
    probe = tmp_path / "probe.py"
    probe.write_text("from tests import test_cases_import_docs as docs\n"
                     "def t(monkeypatch, mock):\n"
                     "    monkeypatch.setattr(docs, '_to_plan', None)\n"
                     "    mock.patch('tests.test_generated_delta._effective_bundle', None)\n"
                     "    mock.patch.object(docs, '_scanned', None)\n"
                     "    docs._changed = None\n", encoding="utf-8")
    assert sorted(row.split()[0] for row in _stale_patches(probe)) == ["probe.py:3", "probe.py:4", "probe.py:5", "probe.py:6"]
