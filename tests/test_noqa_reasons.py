"""Every ``# noqa`` of ``tools/`` and ``tests/`` names the code it silences and says why; no file is exempt as a whole.

The gate of ruff (``tools/ci_gate.py``) counts what ruff finds, and a ``# noqa`` takes a finding out of that count: without a reason beside
it the debt can be raised without anyone seeing why.  Three rules hold here: a ``# noqa`` has codes (``# noqa: F401``, never a bare one); a
reason follows them (after ``#``, a dash or in brackets); ``# ruff: noqa`` and ``# flake8: noqa`` — the whole file — are not written at all.
The ``# noqa`` that were there before the rule and say no reason are counted per file in ``WITHOUT_REASON``; the list only shrinks: a new one
fails, and one that was given a reason leaves the list.  ``tests/fixtures`` is not read (ruff does not read it either)."""
from __future__ import annotations

import functools
import io
import re
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = sorted(path for folder in ("tools", "tests") for path in (ROOT / folder).rglob("*.py") if "fixtures" not in path.parts)

_CODE = r"[A-Z]{1,4}[0-9]{1,4}"
_NOQA = re.compile(r"(?:^#|\s#)\s*noqa\b", re.IGNORECASE)
_WHOLE_FILE = re.compile(r"#\s*(?:ruff|flake8)\s*:\s*noqa", re.IGNORECASE)
_CODES_AND_REASON = re.compile(rf"noqa:\s*{_CODE}(?:\s*,\s*{_CODE})*\s*(?:#|—|–|--|-|\()\s*\S", re.IGNORECASE)
_CODES = re.compile(rf"noqa:\s*{_CODE}", re.IGNORECASE)

# file -> how many of its ``# noqa`` say no reason; only shrinks
WITHOUT_REASON: dict[str, int] = {
    "tests/conftest.py": 2,
    "tests/p4_flow.py": 6,
    "tests/test_cases_rewrite.py": 1,
    "tests/test_diagnostics_at_once.py": 1,
    "tests/test_end_to_end_hint.py": 1,
    "tests/test_exec_prepares.py": 1,
    "tests/test_existing_tests.py": 1,
    "tests/test_f9_more_scans.py": 1,
    "tests/test_f9_schema_layer.py": 1,
    "tests/test_hunt8_d6_schema_engine.py": 2,
    "tests/test_one_publication.py": 1,
    "tests/test_param_group_autotests.py": 1,
    "tests/test_parser_robustness.py": 1,
    "tests/test_profile_flows.py": 1,
    "tests/test_schema_engine_differential.py": 3,
    "tests/test_secret_inputs.py": 1,
    "tests/test_sections.py": 1,
    "tests/test_short_wave.py": 1,
    "tests/test_test_design.py": 1,
    "tests/test_url_example.py": 1,
    "tools/automation_text.py": 1,
    "tools/batch_assembly.py": 1,
    "tools/exec_commands.py": 2,
    "tools/existing_tests.py": 1,
    "tools/model_inputs.py": 3,
    "tools/publish_test_case_bundle.py": 1,
    "tools/refusal_log.py": 1,
    "tools/run_report.py": 2,
}


def _verdict(comment: str) -> str | None:
    if _WHOLE_FILE.search(comment):
        return "the whole file"
    if not _NOQA.search(comment):
        return None
    if not _CODES.search(comment):
        return "no code"
    return None if _CODES_AND_REASON.search(comment) else "no reason"


def problems(text: str) -> list[tuple[int, str]]:
    """``(line, what)`` for each comment of a source text that is a whole-file noqa, a noqa without codes or one without a reason."""
    found = [(token.start[0], _verdict(token.string)) for token in tokenize.generate_tokens(io.StringIO(text).readline) if token.type == tokenize.COMMENT]
    return [(row, what) for row, what in found if what]


@functools.lru_cache(maxsize=1)
def _found() -> dict[str, list[tuple[int, str]]]:
    return {path.relative_to(ROOT).as_posix(): rows for path in FILES if (rows := problems(path.read_text(encoding="utf-8")))}


def test_no_file_is_exempt_as_a_whole() -> None:
    assert [f"{name}:{row}" for name, rows in _found().items() for row, what in rows if what == "the whole file"] == []


def test_no_noqa_without_codes_is_written() -> None:
    assert [f"{name}:{row}" for name, rows in _found().items() for row, what in rows if what == "no code"] == []


def test_a_noqa_without_a_reason_is_not_a_new_one() -> None:
    found = {name: sum(1 for _row, what in rows if what == "no reason") for name, rows in _found().items()}
    assert {name: count for name, count in found.items() if count > WITHOUT_REASON.get(name, 0)} == {}


def test_a_noqa_that_was_given_its_reason_leaves_the_list() -> None:
    found = {name: sum(1 for _row, what in rows if what == "no reason") for name, rows in _found().items()}
    assert {name: (was, found.get(name, 0)) for name, was in WITHOUT_REASON.items() if found.get(name, 0) < was} == {}


def test_a_noqa_with_codes_and_a_reason_in_each_form_is_clean() -> None:
    text = "\n".join(["import a  # noqa: F401  # the tests take it from here", "import b  # noqa: F401 - the tests take it", "import c  # noqa: F401, F811 — both",
                      "import d  # noqa: F401  (the tests take it)", "import e  # noqa: F401 -- the tests take it", "import f  # kept  # noqa: F401  # the tests take it"])
    assert problems(text) == []


def test_a_noqa_with_codes_and_no_reason_is_found() -> None:
    assert problems("import a  # noqa: F401\nimport b  # noqa: F401, F811\nimport c  # noqa: F401  the tests take it\n") == [(1, "no reason"), (2, "no reason"), (3, "no reason")]


def test_a_noqa_without_codes_is_found_with_or_without_words() -> None:
    assert problems("import a  # noqa\nimport b  # noqa  because\nimport c  # noqa: because\n") == [(1, "no code"), (2, "no code"), (3, "no code")]


def test_a_noqa_for_the_whole_file_is_found_in_each_spelling() -> None:
    assert problems("# ruff: noqa\n# ruff: noqa: F401\n# flake8: noqa\n#ruff:noqa\n") == [(1, "the whole file"), (2, "the whole file"), (3, "the whole file"), (4, "the whole file")]


def test_the_word_noqa_in_a_string_or_in_prose_is_not_a_noqa() -> None:
    assert problems("text = 'import a  # noqa'\n# the rule noqa is explained in the README\n") == []
