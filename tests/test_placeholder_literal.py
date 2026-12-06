"""The generator of the autotests never writes the run-label token into the data of a test: a literal of a closed list is refused before the write."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tests.helpers import prepare_stage, put_in_slot, submit_stage
from tests.helpers_mode_b import add_second_file, automation, shared_autotest_run
from tests.test_stage_steps import _events
from tools import generated_delta, stage_steps

GENERATOR, REVIEWER = "tc-to-autotest:r1", "autotest-reviewer:r1"
TOKEN = "<метка прогона>"
CODE = "AUTOMATION_PLACEHOLDER_LITERAL"


def _with(run: dict, body: str) -> dict:
    artifact = automation(run["document"], effective_bundle_receipt_digest=run["bundle"])
    row = artifact["artifacts"]["generated_files"][0]
    row["content"] = f"def test_products():\n{body}    assert True\n"
    row["content_digest"] = "sha256:" + hashlib.sha256(row["content"].encode("utf-8")).hexdigest()
    return artifact


@pytest.mark.parametrize("body", [f'    name = "Pilot{TOKEN}001"\n', f"    # {TOKEN}\n"], ids=["data", "comment"])
@pytest.mark.parametrize("flags", [("--dry-run",), ()], ids=["dry-run", "submit"])
def test_the_token_in_the_content_is_refused_before_the_write_with_its_code_and_pointer(tmp_path: Path, body: str, flags: tuple) -> None:
    run = shared_autotest_run(tmp_path)
    prepare_stage(run["root"], GENERATOR, "--model-id", "model-automation")
    before = _events(run["root"])
    code, out = submit_stage(run["root"], GENERATOR, _with(run, body), *flags)
    assert code == 2 and f"/artifacts/generated_files/0/content {CODE}" in json.dumps(out, ensure_ascii=False) and "суффикс" in out["fix"] and _events(run["root"]) == before


@pytest.mark.parametrize("body", ['    name = "PilotAb001"\n', '    name = "List<String>"\n', '    name = "<пароль>"\n'], ids=["letters", "generic-type", "other-placeholder"])
def test_a_suffix_of_letters_and_other_angle_brackets_are_taken(tmp_path: Path, body: str) -> None:
    run = shared_autotest_run(tmp_path)
    prepare_stage(run["root"], GENERATOR, "--model-id", "model-automation")
    assert submit_stage(run["root"], GENERATOR, _with(run, body), "--dry-run")[0] == 0


def test_an_old_journal_with_the_token_goes_to_materialize_as_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_review_pair_order import _pairs
    from tests.helpers_mode_b import INDEPENDENT, boundary_of, review

    run = shared_autotest_run(tmp_path)
    monkeypatch.setitem(stage_steps.STEPS, "tc-to-autotest", (*stage_steps.STEPS["tc-to-autotest"][:2], None))  # a journal of a build that never looked at the token
    artifact = _with(run, f'    name = "Pilot{TOKEN}001"\n')
    run["answers"][1] = [artifact]
    prepare_stage(run["root"], GENERATOR, "--model-id", "model-automation")
    assert submit_stage(run["root"], GENERATOR, artifact)[0] == 0 and prepare_stage(run["root"], REVIEWER, *INDEPENDENT)[0] == 0
    record = boundary_of(run)
    assert submit_stage(run["root"], REVIEWER, review(run["document"], artifact, record, "ПРИНЯТО", session_id=record["reviewer_session_id"]))[0] == 0
    assert generated_delta.materialization_refusal(run["root"], run["attempt"]) is None


@pytest.mark.parametrize(("pairs", "text"), [("pairs", "reviewed_symbol_pairs"), ("files", "reviewed_files")])
def test_the_early_refusal_of_the_review_carries_the_hint_of_its_code(tmp_path: Path, pairs: str, text: str) -> None:
    from tests.test_review_pair_order import FIRST, _answer, _files, _file_rows, _pairs

    run = shared_autotest_run(tmp_path)
    answer = _answer(run)
    _pairs(answer, [FIRST]) if pairs == "pairs" else _files(answer, _file_rows(answer)[:1])
    code, out = submit_stage(run["root"], REVIEWER, answer, "--dry-run")
    assert code == 2 and text in out["fix"] and "порядок не важен" in out["fix"]
