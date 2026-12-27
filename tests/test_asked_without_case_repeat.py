"""В11-У6: a repeat does not count a requirement asked about as covered.  The first run asks about one of the two canonical requirements of its first line and writes no case
for it; a repeat of the same document takes the question along and lists it again; with the line edited, or with no room for a question in the set, the line goes to the generator anew."""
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


def _affected(root: Path, attempt_id: str) -> list[str]:
    return read_attempt_receipt(root, attempt_id, "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]["affected"]


def test_a_repeat_takes_the_question_along_and_lists_the_requirement_again(pack: Path, asked: dict) -> None:
    root, attempt_id = _repeat(pack, asked, _five(), tail="\n")
    assert _plan_from(pack, root, asked)[0] == 0 and _affected(root, attempt_id) == []
    for stage in _stages(root, attempt_id).values():
        _by_code(pack, root, asked, stage)
    _accepted_by_review(pack, root, attempt_id)
    document = read_effective_canonical(root, attempt_id)["document"]
    assert len(document["requirements_without_case"]) == 1
    said = _json("finish", "--project", str(asked["project"]), "--run", root.name)
    assert "Без кейса, ждут ответа аналитика: " in said["human_summary"], said["human_summary"]


@pytest.mark.parametrize(("lines", "affected"), [(_five()[:4], ["SREQ-0001"]), (_five(5), ["SREQ-0001", "SREQ-0005"])], ids=["a-line-removed", "another-line-edited"])
def test_with_no_room_for_the_question_the_line_goes_to_the_model_and_the_run_goes_on(pack: Path, asked: dict, lines: list[str], affected: list[str]) -> None:
    """Found by k1 (27.12): four requirements may leave none without a case, and the carried question stopped the run at its first ``prepare``."""
    root, attempt_id = _repeat(pack, asked, lines)
    assert _plan_from(pack, root, asked)[0] == 0 and _affected(root, attempt_id) == affected
    code, opened = _prepare(pack, root, next(iter(_stages(root, attempt_id).values())), "--model-id", "model-generator", "--invocation-id", f"generator-of-{root.name[:8]}")
    assert code == 0 and opened["result"]["nonce"], opened


def test_with_its_line_edited_the_requirement_goes_to_the_generator_again(pack: Path, asked: dict) -> None:
    root, attempt_id = _repeat(pack, asked, _five(1))
    assert _plan_from(pack, root, asked)[0] == 0
    assert _affected(root, attempt_id) == ["SREQ-0001"]
