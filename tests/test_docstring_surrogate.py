"""A docstring of ``tests`` or ``tools`` holds no lone surrogate (``"\\ud800"`` written without ``r``): Python 3.13 cannot compile the file, and pytest reports the whole file as a collection error there."""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = sorted(path for folder in ("tests", "tools") for path in (ROOT / folder).rglob("*.py") if "fixtures" not in path.parts)


def _lone(text: str) -> bool:
    return any(0xD800 <= ord(char) <= 0xDFFF for char in text)


def test_no_docstring_holds_a_lone_surrogate() -> None:
    bad = [f"{path.relative_to(ROOT).as_posix()}: {getattr(node, 'name', 'module')}" for path in FILES for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
           if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and _lone(ast.get_docstring(node, clean=False) or "")]
    assert not bad, f"write the docstring as r\"\"\"…\"\"\": {bad}"
