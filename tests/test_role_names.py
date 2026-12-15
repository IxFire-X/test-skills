"""The names that the texts of the roles and the documents of a delivery use are in the code.

A refusal code, a key of an answer or a flag that a role names and the package does not have makes the agent follow a thing that is not there
(a code a role made up, a flag the command does not take).  The texts are read as they stand:
* ``skills/**/*.md`` (the roles, their references and modes): every refusal code (``UPPER_SNAKE``) and every key in single backticks
  (``snake_case`` with a ``_``) is a name of the code of ``tools/`` — a string, an identifier or a keyword — or of ``schemas/``/``contracts/``;
  every ``--flag`` is a flag the package defines;
* every ``--flag`` written next to ``-m tools.X [command]``, in the roles and in the documents of the delivery (``pack_registry.ROOT_FILES``),
  is in the ``--help`` of that command (read in this process, no command is started).
What is not the package's own — a name the reviewer writes itself, an example, a name of another program — stands in ``ALLOWED_*`` with its
reason; a name that no text names any more leaves the list.  A contradiction between a phrase and a check with every name in place
(``--doc`` with ``--run``, a promise of the module by the path) is another class: a test of the phrase, not of the names."""
from __future__ import annotations

import ast
import contextlib
import functools
import importlib
import inspect
import io
import re
import sys
from pathlib import Path
from typing import Callable

from tools import pack_registry

ROOT = Path(__file__).resolve().parents[1]
ROLE_TEXTS = sorted((ROOT / "skills").rglob("*.md"))
DELIVERY_TEXTS = [ROOT / name for name in pack_registry.ROOT_FILES if name.endswith(".md")]

ALLOWED_CODES = {
    "SHARED_CLEANUP_LINK": "a finding code the reviewer writes itself (held by tests/test_rare_modes.py)",
    "REVIEW_EVIDENCE": "the head of a warning note the reviewer writes; the code knows only REVIEW_EVIDENCE_INVALID",
    "BASE_URL": "the name of an environment variable in the sample of a generated test",
    "AFTER_EACH_TEST_METHOD": "a constant of Spring in the text about a generated test",
    "DB_PASSWORD": "an example of a placeholder instead of a secret",
    "DB_PASS": "an example of a placeholder instead of a secret",
    "LOOP_DETECTED": "the stop of the host of the agent for the loop of a subagent, not a code of the package",
}
ALLOWED_KEYS = {
    "operation_capability": "one element of ``operation_capabilities``, named in the singular",
    "owner_id": "a name in the sample of a fragment",
}
ALLOWED_FLAGS = {
    "--help": "every command of argparse takes it",
    "--strict-markers": "a flag of pytest that the text about mode B names",
}

_CODE = re.compile(r"(?<![\w-])[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+(?![\w-])")
_KEY = re.compile(r"`([a-z][a-z0-9]*(?:_[a-z0-9]+)+)`")
_FLAG = re.compile(r"(?<![\w-])--[a-z][a-z0-9-]*")
_COMMAND = re.compile(r"-m tools\.([a-z_0-9]+)([^`\n|;&)]*)")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


@functools.lru_cache(maxsize=1)
def _known() -> tuple[frozenset[str], frozenset[str]]:
    """The words of the code (strings, identifiers, keywords of calls, the text of ``schemas/`` and ``contracts/``) and the flags it defines."""
    words: set[str] = set()
    flags: set[str] = set()
    for path in (ROOT / "tools").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                words.update(_WORD.findall(node.value))
                if re.fullmatch(r"--[a-z][a-z0-9-]*", node.value):
                    flags.add(node.value)
            for identifier in (getattr(node, "id", None), getattr(node, "attr", None), getattr(node, "name", None), getattr(node, "arg", None)):
                if isinstance(identifier, str):
                    words.add(identifier)
    for folder in ("schemas", "contracts"):
        for path in (ROOT / folder).rglob("*.json"):
            words.update(_WORD.findall(path.read_text(encoding="utf-8")))
    return frozenset(words), frozenset(flags)


def unknown_names(text: str) -> list[tuple[int, str, str]]:
    """``(line, kind, name)`` of the refusal codes and the keys of the text that the code does not have."""
    words, _flags = _known()
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        found += [(number, "code", name) for name in _CODE.findall(line) if name not in words]
        found += [(number, "key", name) for name in _KEY.findall(line) if name not in words]
    return found


def unknown_flags(text: str) -> list[tuple[int, str]]:
    """``(line, flag)`` of the flags of the text that no command of the package defines."""
    _words, flags = _known()
    return [(number, flag) for number, line in enumerate(text.splitlines(), 1) for flag in _FLAG.findall(line) if flag not in flags]


@functools.lru_cache(maxsize=None)
def _usage(module: str, command: str | None) -> str | None:
    """The usage block of ``python -m tools.<module> [command] --help`` (read in this process), or None when it answers no help."""
    try:
        main = importlib.import_module(f"tools.{module}").main
    except (ImportError, AttributeError):
        return None
    arguments = [command, "--help"] if command else ["--help"]
    printed, old_argv = io.StringIO(), sys.argv
    sys.argv = [module, *arguments]
    try:
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
            try:
                main(arguments) if inspect.signature(main).parameters else main()
            except SystemExit as stop:
                if stop.code not in (0, None):
                    return None
    finally:
        sys.argv = old_argv
    return re.split(r"\n\s*\n", printed.getvalue(), maxsplit=1)[0]


def help_flags(module: str, command: str | None) -> frozenset[str] | None:
    """The flags of the usage line of ``python -m tools.<module> [command] --help``, or None when it answers no help."""
    usage = _usage(module, command)
    return None if usage is None else frozenset(_FLAG.findall(usage))


def help_commands(module: str) -> frozenset[str]:
    """The commands of a module that has them (``{scan,status,…}`` in its usage); empty when it has none."""
    found = re.search(r"\{([a-z0-9_,-]+)\}", _usage(module, None) or "")
    return frozenset(found.group(1).split(",")) if found else frozenset()


def flags_beside_commands(text: str, help_of: Callable[[str, str | None], frozenset[str] | None] = help_flags) -> list[tuple[int, str]]:
    """``(line, what)``: a ``--flag`` written next to ``-m tools.X [command]`` that is not in the help of that command, or a module that is not there,
    or a word in the place of the command that the module (one that has commands) does not have."""
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        for module, rest in _COMMAND.findall(line):
            if not (ROOT / "tools" / f"{module}.py").is_file():
                found.append((number, f"tools.{module}"))
                continue
            first = rest.split()[0] if rest.split() else ""
            if first.startswith("<"):  # a placeholder names no command: the flag is held by the test of the flags the package defines
                continue
            command = first if re.fullmatch(r"[a-z][a-z0-9-]*", first) else None
            if command and (commands := help_commands(module)) and command not in commands:
                found.append((number, f"tools.{module} {command}"))
                continue
            allowed = (command and help_of(module, command)) or help_of(module, None) or frozenset()
            found += [(number, f"tools.{module} {flag}") for flag in _FLAG.findall(rest) if flag not in allowed and flag != "--help"]
    return found


def _report(texts: list[Path], check: Callable[[str], list]) -> list[str]:
    return [f"{path.relative_to(ROOT).as_posix()}:{row[0]}: {' '.join(map(str, row[1:]))}" for path in texts for row in check(path.read_text(encoding="utf-8"))]


def test_every_code_and_key_of_the_roles_is_in_the_code_or_allowed() -> None:
    assert [line for line in _report(ROLE_TEXTS, unknown_names) if line.split()[-1] not in {**ALLOWED_CODES, **ALLOWED_KEYS}] == []


def test_every_code_of_the_documents_of_the_delivery_is_in_the_code_or_allowed() -> None:
    assert [line for line in _report(DELIVERY_TEXTS, lambda text: [row for row in unknown_names(text) if row[1] == "code"]) if line.split()[-1] not in ALLOWED_CODES] == []


def test_every_flag_of_the_roles_and_the_documents_is_defined_by_a_command_or_allowed() -> None:
    assert [line for line in _report([*ROLE_TEXTS, *DELIVERY_TEXTS], unknown_flags) if line.split()[-1] not in ALLOWED_FLAGS] == []


def test_every_flag_beside_a_command_is_in_the_help_of_that_command() -> None:
    assert _report([*ROLE_TEXTS, *DELIVERY_TEXTS], flags_beside_commands) == []


def test_an_allowed_name_that_no_text_names_any_more_leaves_the_list() -> None:
    corpus = "\n".join(path.read_text(encoding="utf-8") for path in [*ROLE_TEXTS, *DELIVERY_TEXTS])
    assert [name for name in {**ALLOWED_CODES, **ALLOWED_KEYS, **ALLOWED_FLAGS} if name not in corpus] == []


def test_a_code_a_role_made_up_is_found() -> None:
    assert [name for _line, _kind, name in unknown_names("BLOCKING `SHARED_NO_CLEANUP_NOTE` and `BATCH_UNCOVERED_REQUIREMENT`\n")] == ["SHARED_NO_CLEANUP_NOTE"]


def test_a_key_a_role_made_up_is_found() -> None:
    assert [name for _line, _kind, name in unknown_names("the answer has `files_summary` and `no_such_answer_key`\n")] == ["no_such_answer_key"]


def test_a_flag_the_package_does_not_define_is_found() -> None:
    assert unknown_flags("run `scan --module <id> --made-up-flag`\n") == [(1, "--made-up-flag")]


def test_a_flag_of_another_command_beside_a_command_is_found() -> None:
    found = flags_beside_commands("`python -m tools.api prepare --run-root <run> --project <p>`\n")
    assert found == [(1, "tools.api --project")]


def test_a_placeholder_for_the_command_is_left_to_the_test_of_the_defined_flags() -> None:
    assert flags_beside_commands("`python -m tools.api <command> --run-root <run> --made-up-flag`\n") == []


def test_a_flag_of_the_command_beside_it_and_a_command_that_is_not_there() -> None:
    assert flags_beside_commands("`python -m tools.api prepare --run-root <run> --stage <id>`\n") == []
    assert flags_beside_commands("`python -m tools.no_such_command --root x`\n") == [(1, "tools.no_such_command")]


def test_a_command_the_module_does_not_have_is_found_even_without_a_flag() -> None:
    assert flags_beside_commands("`python -m tools.run_pipeline nosuch`\n") == [(1, "tools.run_pipeline nosuch")]


def test_a_command_the_module_has_is_clean_without_a_flag() -> None:
    assert flags_beside_commands("`python -m tools.run_pipeline scan` and `python -m tools.api submit`\n") == []


def test_a_word_after_a_module_without_commands_is_prose_and_is_left_alone() -> None:
    assert flags_beside_commands("python -m tools.doctor now\n") == []
