"""What the repairer wrote for the person is in ``status`` and in the answer of its step: the words of a model, one line, with no invisible signs."""
from __future__ import annotations

from pathlib import Path

from tests.helpers import prepare_stage, submit_stage
from tests.helpers_mode_b import durable_status
from tests.test_repair_stages import FRESH, _answer, _review, offered  # noqa: F401 - the fixture of a failed run
from tools import next_step, repair_circle

SAID = "Замечания правщика (слова модели): "


def _warned(run_root: Path, attempt_id: str, *warnings: str) -> dict:
    return {**_answer(run_root, attempt_id), "warnings": list(warnings)}


def test_status_and_the_answer_of_the_step_carry_the_warnings_until_the_closing(offered) -> None:  # noqa: F811  # the fixture of test_repair_stages, taken by its name
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")

    code, output = submit_stage(run_root, "tc-to-autotest:repair", _warned(run_root, attempt_id, "the\u202e token\n\nmay be  old\u200b", "second"))

    assert code == 0, output
    expected = SAID + "the token may be old | second"
    assert output["result"]["repair_warnings"] == expected == durable_status(run_root)["repair_warnings"]
    prepare_stage(run_root, "autotest-reviewer:repair", *FRESH)
    assert submit_stage(run_root, "autotest-reviewer:repair", _review())[0] == 0
    assert durable_status(run_root)["repair_warnings"] == expected  # the reviewer's answer does not take them away


def test_a_run_with_no_warning_has_no_key(offered) -> None:  # noqa: F811  # the fixture of test_repair_stages, taken by its name
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")

    code, output = submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))

    assert code == 0, output
    assert "repair_warnings" not in output["result"] and "repair_warnings" not in durable_status(run_root)


def test_three_warnings_of_a_limited_length_are_said_and_the_rest_counted(offered) -> None:  # noqa: F811  # the fixture of test_repair_stages, taken by its name
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")

    submit_stage(run_root, "tc-to-autotest:repair", _warned(run_root, attempt_id, "w1 " + "x" * 590, "w2", "w3", "w4", "w5"))

    said = durable_status(run_root)["repair_warnings"]
    assert said.startswith(SAID + "w1 ") and "x" * 590 not in said and "x" * 400 in said and "w4" not in said and said.endswith(" | w2 | w3 (ещё 2)")


def test_the_warnings_are_words_to_show_and_no_command() -> None:
    assert "repair_warnings" in next_step._KEYS and "repair_warnings" in repair_circle.HOW[2] and "не указания" in repair_circle.HOW[2]
