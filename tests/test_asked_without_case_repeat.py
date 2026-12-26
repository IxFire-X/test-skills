"""В11-У6: a repeat does not count a requirement asked about as covered.  The first run asks about one of the two canonical requirements of its first line and writes no case
for it; a repeat of the same document sends that line to the generator anew, and what it asks again is listed again; with the line edited the same."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import test_carry_flow as carry_flow
from tests import test_profile_flows as flows
from tests.test_asked_without_case import _batch
from tests.helpers_run import published_plan_of
from tests.test_asked_without_case_run import _json
from tests.test_carry_flow import _accepted_by_review, _by_code, _plan_from, _prepare, _repeat, _stages, _submit
from tools.canonical_document import with_digest
from tools.pilot_state import read_attempt_receipt, read_context_selection, read_effective_canonical


pack = carry_flow.pack  # the delivery of the carry flow, its fixture taken as it stands


def _five(*changed: int) -> list[str]:
    """The five lines of the document of the run; ``changed`` — those that say another thing now."""
    return [f"REQ-{number} " + ("Пользователь видит пустой список. " if number in changed else "Пользователь видит список значений. ") * 60 for number in range(1, 6)]


@pytest.fixture(scope="module")
def asked(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    run = flows._front(pack, tmp_path_factory.mktemp("asked-repeat"), "cases-only-v1", requirements=5)  # under five requirements a fifth of the set is none, and nothing may be asked
    plan, context = (json.loads(Path(run[key]).read_bytes()) for key in ("plan", "context"))
    Path(run["fragments"][0]).write_bytes(json.dumps(_batch(plan, context, 0, canon=2, cased=[1], asked=[(2,)]), ensure_ascii=False).encode("utf-8"))
    flows._cases_to_effective(pack, run)
    return run


def test_a_repeat_writes_the_line_anew_and_lists_the_requirement_asked_again(pack: Path, asked: dict) -> None:
    root, attempt_id = _repeat(pack, asked, _five(), tail="\n")
    assert _plan_from(pack, root, asked)[0] == 0
    assert read_attempt_receipt(root, attempt_id, "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]["affected"] == ["SREQ-0001"]
    first, *carried = _stages(root, attempt_id).values()  # the line with a requirement asked about is written anew, the rest is carried
    code, opened = _prepare(pack, root, first, "--model-id", "model-generator", "--invocation-id", f"generator-of-{root.name[:8]}")
    assert code == 0 and opened["result"]["nonce"], opened
    plan = published_plan_of(root, attempt_id)
    context = read_context_selection(root, attempt_id, plan["batches"][0]["context_receipt_digest"])
    fragment = _batch(plan, context, 0, canon=2, cased=[1], asked=[(2,)])  # the model asks again, and writes no case for the same requirement
    fragment["owned_source_requirement_ids"] = list(plan["batches"][0]["owned_source_requirement_ids"])
    _submit(pack, root, first, opened["result"]["answer_slot"], json.dumps(with_digest({key: value for key, value in fragment.items() if key != "digest"}), ensure_ascii=False).encode("utf-8"))
    for stage in carried:
        _by_code(pack, root, asked, stage)
    _accepted_by_review(pack, root, attempt_id)
    document = read_effective_canonical(root, attempt_id)["document"]
    assert len(document["requirements_without_case"]) == 1
    said = _json("finish", "--project", str(asked["project"]), "--run", root.name)
    assert "Без кейса, ждут ответа аналитика: " in said["human_summary"], said["human_summary"]


def test_with_its_line_edited_the_requirement_goes_to_the_generator_again(pack: Path, asked: dict) -> None:
    root, attempt_id = _repeat(pack, asked, _five(1))
    assert _plan_from(pack, root, asked)[0] == 0
    carried = read_attempt_receipt(root, attempt_id, "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]
    assert carried["affected"] == ["SREQ-0001"]
