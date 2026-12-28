"""Every command and flag the words of the package name exists: the Russian strings of ``tools`` and the instructions of ``skills`` are held to the parsers of the commands."""
from __future__ import annotations

import argparse
import ast
import re
from collections.abc import Iterator
from pathlib import Path

from tools import api, run_pipeline

ROOT = Path(__file__).resolve().parents[1]
NOT_OURS = {
    "--help": "argparse adds it to every parser",
    "--deselect": "a flag of pytest, in the line that runs the tests again",
}
SAID_TO_BE_NONE = {("tools/json_cli.py", "--attempt"): "the words say that neither prepare nor submit has it"}  # (file, flag)


def _subcommands(parser: argparse.ArgumentParser) -> dict[str, set[str]]:
    [action] = [item for item in parser._actions if isinstance(item, argparse._SubParsersAction)]
    return {name: {flag for row in sub._actions for flag in row.option_strings} for name, sub in action.choices.items()}


COMMANDS = {"api": _subcommands(api._parser()), "run_pipeline": _subcommands(run_pipeline.build_parser())}
_TOOLS = {path.stem: ast.parse(path.read_text(encoding="utf-8")) for path in sorted((ROOT / "tools").glob("*.py"))}
FLAGS = {flag for commands in COMMANDS.values() for flags in commands.values() for flag in flags} | {
    arg.value for tree in _TOOLS.values() for node in ast.walk(tree) if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "add_argument"
    for arg in node.args if isinstance(arg, ast.Constant)}


def _said() -> Iterator[tuple[str, str]]:
    """``(where, words)``: every Russian string of the code, docstrings apart, an f-string as one with ``<>`` for what it puts in, and every line of the instructions."""
    for name, tree in _TOOLS.items():
        skip = {id(node.body[0].value) for node in ast.walk(tree)
                if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body and isinstance(node.body[0], ast.Expr)}
        skip |= {id(part) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for part in node.values}
        for node in ast.walk(tree):
            if id(node) in skip:
                continue
            if isinstance(node, ast.JoinedStr):
                words = "".join(part.value if isinstance(part, ast.Constant) else "<>" for part in node.values)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                words = node.value
            else:
                continue
            if re.search("[а-яё]", words):
                yield f"tools/{name}.py:{node.lineno}", words
    for path in sorted((ROOT / "skills").rglob("*.md")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            yield f"{path.relative_to(ROOT).as_posix()}:{number}", line


SAID = list(_said())
_FLAG = re.compile(r"(?<![\w-])--[a-z][a-z0-9-]*")


def test_every_flag_the_words_name_is_one_a_command_takes() -> None:
    unknown = [f"{where} {flag}" for where, words in SAID for flag in _FLAG.findall(words)
               if flag not in FLAGS | NOT_OURS.keys() and (where.partition(":")[0], flag) not in SAID_TO_BE_NONE]
    assert not unknown, unknown


def test_every_command_the_words_name_exists() -> None:
    gone, started = [], {name for name, tree in _TOOLS.items() if any(isinstance(node, ast.FunctionDef) and node.name == "main" for node in tree.body)}
    for where, words in SAID:
        gone += [f"{where} tools.{module}" for module in re.findall(r"\btools\.([a-z_]+)", words) if module not in _TOOLS]
        gone += [f"{where} -m tools.{module}" for module in re.findall(r"-m tools\.([a-z_]+)", words) if module in _TOOLS and module not in started]
        gone += [f"{where} {tool} {command}" for tool, command in re.findall(r"\b(api|run_pipeline) ([a-z][a-z-]+)", words) if command not in COMMANDS[tool]]
    assert not gone, gone


def test_a_flag_in_a_command_line_is_one_that_command_takes() -> None:
    """«submit --fresh-context» names two things that exist and a line that does not.  A command line is ``api X``, ``run_pipeline X`` or ``X`` after a backtick,
    with its flags and values up to the first word that is neither."""
    by_name = {name: flags | NOT_OURS.keys() for commands in COMMANDS.values() for name, flags in commands.items()}
    line = re.compile(rf"(?:\b(?:api|run_pipeline) |`)({'|'.join(by_name)})((?: +(?:{_FLAG.pattern}|<[^>`]*>|[A-Za-z0-9_:./|=…{{}}\[\]-]+))+)")
    wrong = [f"{where} {command} {flag}" for where, words in SAID for command, rest in line.findall(words) for flag in _FLAG.findall(rest) if flag not in by_name[command]]
    assert not wrong, wrong
