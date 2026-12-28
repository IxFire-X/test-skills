"""A name a walrus binds on some ways only is not read on a way that skipped it.

``only is None or (sid := row["id"]) in only`` leaves ``sid`` unbound when ``only`` is None, and the element of the comprehension reads it: a ``NameError`` that only one
combination of inputs reaches.  Watched are the names a walrus binds in a later operand of ``and``/``or`` or in a branch of a conditional expression; each function of
``tools/`` is walked, and a read of such a name stands only where every way to it has bound it (a comprehension counts as run at least once; a nested ``def`` is walked
for its own names).
"""
from __future__ import annotations

import ast
from pathlib import Path
from typing import Iterator, Optional

import pytest

pytestmark = pytest.mark.contract

TOOLS = Path(__file__).resolve().parents[1] / "tools"
SCOPES = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)

State = Optional[frozenset]  # the watched names bound on every way here; None — no way leads here


def _own(node: ast.AST) -> Iterator[ast.AST]:
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(child, SCOPES):
            yield from _own(child)


def _watched(scope: ast.AST) -> frozenset[str]:
    names: set[str] = set()
    elsewhere: set[str] = set()
    for node in _own(scope):
        parts = node.values[1:] if isinstance(node, ast.BoolOp) else (node.body, node.orelse) if isinstance(node, ast.IfExp) else ()
        names |= {found.target.id for part in parts for found in ast.walk(part) if isinstance(found, ast.NamedExpr)}
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            elsewhere |= set(node.names)
    return frozenset(names - elsewhere)


def _join(*states: State) -> State:
    live = [state for state in states if state is not None]
    return frozenset.intersection(*live) if live else None


class _Walk:
    def __init__(self, names: frozenset[str]) -> None:
        self.names, self.reads, self.breaks = names, set(), []

    def value(self, node: ast.AST, bound: State) -> State:
        return _join(*self.test(node, bound))

    def test(self, node: ast.AST, bound: State) -> tuple[State, State]:
        """The state where *node* is true and where it is false."""
        if isinstance(node, ast.BoolOp):
            conjunction, stopped = isinstance(node.op, ast.And), []
            for part in node.values:
                true, false = self.test(part, bound)
                bound, stop = (true, false) if conjunction else (false, true)
                stopped.append(stop)
            return (bound, _join(*stopped)) if conjunction else (_join(*stopped), bound)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            true, false = self.test(node.operand, bound)
            return false, true
        if isinstance(node, ast.NamedExpr):
            true, false = self.test(node.value, bound)
            return true | {node.target.id}, false | {node.target.id}
        if isinstance(node, ast.IfExp):
            true, false = self.test(node.test, bound)
            first, second = self.test(node.body, true), self.test(node.orelse, false)
            return _join(first[0], second[0]), _join(first[1], second[1])
        if isinstance(node, COMPREHENSIONS):
            skipped, local = [], {row.id for part in node.generators for row in ast.walk(part.target) if isinstance(row, ast.Name)} - bound
            for part in node.generators:
                bound = self.value(part.target, self.value(part.iter, bound))
                for condition in part.ifs:
                    bound, false = self.test(condition, bound)
                    skipped.append(false)
            for part in (node.key, node.value) if isinstance(node, ast.DictComp) else (node.elt,):
                bound = self.value(part, bound)
            bound = _join(bound, *skipped) - local  # the variables of its loops are its own
        elif isinstance(node, ast.Lambda):
            self.value(node.body, bound)
        elif isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Store):
                bound = bound | {node.id}
            elif node.id in self.names and node.id not in bound:
                self.reads.add((node.lineno, node.id))
        else:
            for child in ast.iter_child_nodes(node):
                bound = self.value(child, bound)
        return bound, bound

    def block(self, body: list[ast.stmt], bound: State) -> State:
        for node in body:
            if bound is None:
                break
            bound = self.statement(node, bound)
        return bound

    def loop(self, body: list[ast.stmt], bound: State) -> list[State]:
        self.breaks.append([])
        self.block(body, bound)
        return self.breaks.pop()

    def statement(self, node: ast.stmt, bound: State) -> State:
        if isinstance(node, ast.If):
            true, false = self.test(node.test, bound)
            return _join(self.block(node.body, true), self.block(node.orelse, false))
        if isinstance(node, ast.While):
            true, false = self.test(node.test, bound)
            if isinstance(node.test, ast.Constant) and node.test.value:
                false = None
            breaks = self.loop(node.body, true)
            return _join(self.block(node.orelse, false), *breaks)
        if isinstance(node, (ast.For, ast.AsyncFor)):
            bound = self.value(node.iter, bound)
            breaks = self.loop(node.body, self.value(node.target, bound))
            return _join(self.block(node.orelse, bound), *breaks)
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                bound = self.value(item, bound)
            return self.block(node.body, bound)
        if isinstance(node, ast.Try):
            done = self.block(node.body, bound)
            ways = [None if done is None else self.block(node.orelse, done)]
            ways += [self.block(handler.body, bound | {handler.name} if handler.name else bound) for handler in node.handlers]
            after, last = _join(*ways), self.block(node.finalbody, bound)
            return None if after is None or last is None else after | last
        if isinstance(node, ast.Assert):
            true, false = self.test(node.test, bound)
            if node.msg:
                self.value(node.msg, false)
            return true
        if isinstance(node, SCOPES):
            return bound | {node.name}
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            return bound | {alias.asname or alias.name.split(".")[0] for alias in node.names}
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            bound = self.value(node.value, bound)
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                bound = self.value(target, bound)
            return bound
        for child in ast.iter_child_nodes(node):
            bound = self.value(child, bound)
        if isinstance(node, ast.Break):
            self.breaks[-1].append(bound)
        return None if isinstance(node, (ast.Return, ast.Raise, ast.Break, ast.Continue)) else bound


def unbound_reads(source: str) -> list[tuple[str, str, int]]:
    """``(the function, the name, the line)`` of every read a way without the walrus reaches."""
    found = []
    for scope in ast.walk(ast.parse(source)):
        if isinstance(scope, SCOPES) and (names := _watched(scope)):
            arguments = getattr(scope, "args", None)
            walk = _Walk(names)
            walk.block(scope.body, frozenset() if arguments is None else frozenset(row.arg for row in ast.walk(arguments) if isinstance(row, ast.arg)))
            found += [(getattr(scope, "name", "<module>"), name, line) for line, name in sorted(walk.reads)]
    return found


def _function(body: str) -> str:
    return "def f(a, b, rows, only):\n" + "".join(f"    {line}\n" for line in body.splitlines())


@pytest.mark.parametrize("body", [
    "return {sid for row in rows if only is None or (sid := str(row)) in only}",
    "seen = [x for x in rows]\nif a or (x := b):\n    return x",
    "if a or (x := b):\n    return x",
    "y = a and (x := b)\nreturn x",
    "y = (x := b) if a else 0\nreturn x",
    "if a and (x := b):\n    pass\nelse:\n    return x",
    "if not (a and (x := b)):\n    pass\nreturn x",
    "for row in rows:\n    if row or (x := b):\n        break\nreturn x",
], ids=["comprehension-or", "after-a-loop-variable-of-a-comprehension", "if-or", "after-and", "one-branch", "else-of-and", "guard-that-stays", "after-a-loop"])
def test_a_read_a_skipped_walrus_reaches_is_refused(body: str) -> None:
    assert unbound_reads(_function(body))


@pytest.mark.parametrize("body", [
    "if a and (x := b):\n    return x",
    "return a and (x := b) and x.real",
    "return a or (x := b) or x",
    "return x.real if a and (x := b) else None",
    "return [x for row in rows if row and (x := row.real)]",
    "if not a or not (x := b):\n    return None\nreturn x",
    "for row in rows:\n    if not row or not (x := row.real):\n        continue\n    return x",
    "x = None\nif a or (x := b):\n    return x",
    "while a and (x := b()):\n    a = x",
    "try:\n    if not (a and (x := b)):\n        raise ValueError\nexcept KeyError:\n    return None\nreturn x",
], ids=["if-and", "later-operand-of-and", "later-operand-of-or", "ternary-and", "filter", "guard-that-leaves", "guard-in-a-loop", "bound-before", "while", "guard-that-raises"])
def test_a_read_every_way_to_which_binds_the_name_stands(body: str) -> None:
    assert unbound_reads(_function(body)) == []


# Promise 412: the pause of a repeat where requirements were left out before falls with NameError. The fix of the line takes this entry away.
EXCEPTIONS = {("scope_pause.py", "_still_open", "sid")}


def test_no_tool_reads_a_name_its_walrus_may_have_skipped() -> None:
    found = {(path.name, function, name, line) for path in sorted(TOOLS.glob("*.py")) for function, name, line in unbound_reads(path.read_text(encoding="utf-8"))}
    new = sorted(f"{file}:{line} `{name}` in {function}" for file, function, name, line in found if (file, function, name) not in EXCEPTIONS)
    assert new == [], f"read on a way where the walrus did not run: {new}"
    gone = EXCEPTIONS - {row[:3] for row in found}
    assert not gone, f"mended but still listed (take it off EXCEPTIONS): {gone}"
