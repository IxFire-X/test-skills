"""C20 step 3, round 5 (the blind probe № 125): the form of the repair, the words of its roles, and what the verdicts of one failed request are."""
from __future__ import annotations

import json
import shlex
from pathlib import Path

import pytest

from tests.p4_flow import ingest
from tests.test_repair_offer import _as_setup, _failed_run
from tools import api, repair_circle, step_size

REVIEWER = "autotest-reviewer"
SCHEMA = step_size.PACK / "schemas" / "autotest-reviewer-repair-output.schema.json"


def _words(line: str) -> list[str]:
    """A printed command as its tokens (the quotes of the printing taken off)."""
    return [token.strip('"') for token in shlex.split(line, posix=False)]


def test_the_command_of_the_question_is_one_that_exists_and_names_the_run(tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    _as_setup(monkeypatch)
    monkeypatch.setattr(repair_circle, "REPAIR_OFFERED", True)
    project, run_root, _attempt = _failed_run(tmp_path, capsys)

    code, output = ingest(project, run_root, capsys)

    tokens = _words(output["repair"]["repair"])
    assert code == 0 and tokens[1:3] == ["-m", "tools.api"], tokens
    asked = api._parser().parse_args(tokens[3:])  # the parser of the command takes it as it is: ``prepare`` is a command of ``tools.api``, ``run_pipeline`` has none
    assert (asked.command, Path(asked.run_root), asked.stage) == ("prepare", run_root, repair_circle.GENERATOR_STAGE)


def test_the_schema_of_the_reviewer_is_among_the_files_it_reads_in_the_repair_and_the_insert_stays_the_last() -> None:
    files = step_size.role_files(REVIEWER, ("repair",))

    assert SCHEMA in files and files[-1].name == "repair.md" and files.index(SCHEMA) < files.index(files[-1])


@pytest.mark.parametrize(("role", "modes"), [(REVIEWER, ()), (REVIEWER, ("stand",)), (REVIEWER, step_size.REVIEW_MODES), ("tc-to-autotest", ("repair",))])
def test_no_other_role_or_mode_reads_a_schema_among_its_files(role: str, modes: tuple[str, ...]) -> None:
    assert not [path.name for path in step_size.role_files(role, modes) if path.name.endswith(".schema.json")]


def test_the_limits_of_the_reasons_in_the_words_of_the_reviewer_are_those_of_its_schema() -> None:
    props = json.loads(SCHEMA.read_text(encoding="utf-8"))["properties"]
    review = props["artifacts"]["properties"]["repair_review"]["properties"]
    group, verdict, warning = (review["group_reviews"]["items"]["properties"]["reason"]["maxLength"], review["reason"]["maxLength"], props["warnings"]["items"]["maxLength"])
    text = (step_size.PACK / "skills" / REVIEWER / "modes" / "repair.md").read_text(encoding="utf-8")

    assert f"`reason` of a group is at most {group} signs, the `reason` of the verdict at most {verdict}, a warning at most {warning}" in text


QUESTION = "if the application were wrong exactly the way the test failed, would the corrected test show it?"
EXAMPLES = ("writes to the store directly", "`System.setProperty(…)`", "a new `import` of a class", "replaced by a literal", "`X-Mock-Status: 201`")  # the five kinds of the first draft


def test_the_reviewer_is_asked_the_question_before_the_list_and_the_five_kinds_are_its_examples() -> None:
    text = (step_size.PACK / "skills" / REVIEWER / "modes" / "repair.md").read_text(encoding="utf-8")
    asked = text.index(QUESTION)

    assert asked < min(text.index(kind) for kind in EXAMPLES)
    assert "whether or not a line below names it" in text and "examples of them, not their list" in text
    assert all(text.count(kind) == 1 for kind in EXAMPLES)
