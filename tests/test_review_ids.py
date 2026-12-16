"""С19: the ids of a review are the code's — the boundary of the review and the answer of the generator say them.  The code puts a field the reviewer left out; another value is refused at ``submit``."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers import prepare_stage, submit_stage
from tests.helpers_mode_b import INDEPENDENT, automation, boundary_of, review, shared_autotest_run
from tests.test_stage_steps import _events

GENERATOR, REVIEWER = "tc-to-autotest:r1", "autotest-reviewer:r1"
FIELDS = ("reviewer_session_id", "generator_invocation_id", "reviewer_invocation_id", "source/document_id", "source/revision")


def _ready(tmp_path: Path) -> tuple[dict, dict]:
    """A run with the generator answered and the reviewer prepared, and the review that is right in every part."""
    run = shared_autotest_run(tmp_path)
    artifact = automation(run["document"], effective_bundle_receipt_digest=run["bundle"])
    assert prepare_stage(run["root"], GENERATOR, "--model-id", "model-automation")[0] == 0
    assert submit_stage(run["root"], GENERATOR, artifact)[0] == 0
    assert prepare_stage(run["root"], REVIEWER, *INDEPENDENT)[0] == 0
    record = boundary_of(run)
    return run, review(run["document"], artifact, record, "ПРИНЯТО", session_id=record["reviewer_session_id"])


def _set(answer: dict, field: str, value: object) -> None:
    body = answer["artifacts"]["autotest_review"]
    *parents, name = field.split("/")
    for key in parents:
        body = body[key]
    if value is None:
        body.pop(name)
    else:
        body[name] = value


@pytest.mark.parametrize(("field", "value"), [("reviewer_session_id", "another-session"), ("generator_invocation_id", "another-generator"), ("reviewer_invocation_id", "another-reviewer"),
                                              ("source/document_id", "TCDOC-another"), ("source/revision", 7)], ids=["session", "generator", "reviewer", "document", "revision"])
def test_an_id_the_journal_does_not_have_is_refused_at_submit_and_nothing_is_written(tmp_path: Path, field: str, value: object) -> None:
    run, answer = _ready(tmp_path)
    _set(answer, field, value)
    before = _events(run["root"])
    code, out = submit_stage(run["root"], REVIEWER, answer, "--dry-run")
    assert code == 2 and out["code"] == "MODEL_RESPONSE_DIGEST_MISMATCH" and f"/artifacts/autotest_review/{field}" in out["message"], out
    assert "удали" in out["fix"] and _events(run["root"]) == before


def test_the_ids_a_reviewer_leaves_out_are_put_by_the_code(tmp_path: Path) -> None:
    run, answer = _ready(tmp_path)
    for field in FIELDS:
        _set(answer, field, None)
    code, out = submit_stage(run["root"], REVIEWER, answer, "--dry-run")
    assert code == 0 and sorted(out["result"]["filled"]) == sorted(f"/artifacts/autotest_review/{field}" for field in FIELDS), out
