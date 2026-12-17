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


def _document() -> dict:
    """The effective document in miniature: the case A stands on a source requirement (the canon says it otherwise), B on none, C is not asked about."""
    return {"requirements": [{"requirement_id": "R1", "text": "canon: a user may register"}, {"requirement_id": "R2", "text": "canon: a user may log in"}],
            "source_requirements": [{"source_requirement_id": "S1", "text": "`POST /users` with a name and an email   creates the user and answers 201"}],
            "source_to_canonical_mappings": [{"source_requirement_id": "S1", "canonical_requirement_ids": ["R1"]}],
            "test_cases": [{"case_id": "A", "title": "register", "objective": "a user registers", "preconditions": [], "requirement_ids": ["R1"]},
                           {"case_id": "B", "title": "log in", "objective": "a user logs in", "preconditions": [], "requirement_ids": ["R2"]},
                           {"case_id": "C", "title": "other", "objective": "another case", "preconditions": [], "requirement_ids": ["R1"]}]}


def test_the_repairer_reads_the_source_texts_of_the_cases_it_may_name_and_the_case_where_the_documents_say_nothing() -> None:
    text = repair_circle.requirements_view_bytes(_document(), {"A", "B"}).decode("utf-8")

    assert "## A" in text and "`POST /users` with a name and an email creates the user and answers 201" in text  # the source text, its spaces collapsed
    assert "canon: a user may register" not in text  # the canon is no text a quotation is held against
    assert "## B" in text and "the documents say nothing of this case" in text and "log in" in text
    assert "## C" not in text


def test_a_quotation_copied_from_the_view_of_the_requirements_is_one_the_check_accepts() -> None:
    document = _document()
    requirements, case_texts = repair_circle.requirement_texts(document)
    view = repair_circle.requirements_view_bytes(document, {"A"}).decode("utf-8")
    line = next(row for row in view.splitlines() if row.startswith("- "))[2:]
    groups = {"groups": [{"group": "G1", "class": "setup", "cases": ["A"]}]}

    copied = {"group": "G1", "side": "application", "case_id": "A", "quote": line[:40], "reason": "the answer is 403"}
    canon = {**copied, "quote": "canon: a user may register"}

    assert repair_circle.verdict_rows(groups, [copied], requirements, case_texts=case_texts) == []
    assert [row["code"] for row in repair_circle.verdict_rows(groups, [canon], requirements, case_texts=case_texts)] == ["REPAIR_VERDICT_QUOTE"]


def test_the_words_of_the_repairer_name_the_file_the_code_writes_and_ask_for_the_request_that_failed() -> None:
    text = (step_size.PACK / "skills" / "tc-to-autotest" / "modes" / "repair.md").read_text(encoding="utf-8")

    assert f"`….{step_size.REPAIR_VIEW_TAG.lstrip('.')}.requirements.md`" in text
    assert "which request of the set-up failed — its method and address" in text and "is no ground for either verdict" in text
