"""v0.10, C16, round 3, by the commands of a delivery: the answer of the generator of a mixed batch is judged against everything the code carries — another's text under a number
that is taken is a refusal with the number to start from; an operation another batch of the plan carries is shown to the generator whole, and a description of it in other words
is refused at its own submit, not at the prepare of the batch the code answers.  The pieces: ``test_c16_round3.py``."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import test_carry_flow as cf
from tests import test_profile_flows as flows
from tests.helpers_canon import batch_fragment, renumbered
from tests.helpers_run import published_plan_of
from tests.test_c16_round2_flow import OPERATION, RESULT, _calling
from tests.test_pack_profile import copy_profile
from tools import carry
from tools.canonical_document import with_digest
from tools.pilot_state import derive_state, read_context_selection


@pytest.fixture(scope="module")
def pack(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return copy_profile(tmp_path_factory.mktemp("round3") / "pack", "cases-only")


@pytest.fixture(scope="module")
def late(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Three requirements, a batch each; the cases of the second and the third call the operation described by the line of the second requirement, those of the first none; accepted."""
    run = flows._front(pack, tmp_path_factory.mktemp("round3-source"), "cases-only-v1", requirements=3)
    for path in run["fragments"][1:]:
        flows._put(Path(path), _calling(json.loads(Path(path).read_bytes())))
    flows._cases_to_effective(pack, run)
    return run


def _opened(pack: Path, source: dict, *changed: int) -> tuple[Path, str, dict, dict]:
    """The repeat of *source* with the requirements *changed* said otherwise, its plan, the stages of its batches, and what B1's generator asked for."""
    root, attempt_id = cf._repeat(pack, source, cf._lines(*changed))
    assert cf._plan_from(pack, root, source)[0] == 0
    stages = cf._stages(root, attempt_id)
    assert list(stages) == ["B1", "B3"], list(stages)  # the changed requirement joins B1; B3 is the code's
    code, asked = cf._prepare(pack, root, stages["B1"], "--model-id", "model-generator", "--invocation-id", f"generator-of-{root.name[:8]}")
    assert code == 0, asked
    return root, attempt_id, stages, asked["result"]


def _answer(root: Path, attempt_id: str, *, number: str, operation: dict | None = None) -> bytes:
    """What the generator of B1 writes for the requirement SREQ-0002: a case and a canonical requirement of its own, numbered *number*, and the operation *operation* if any."""
    plan = published_plan_of(root, attempt_id)
    context = read_context_selection(root, attempt_id, plan["batches"][0]["context_receipt_digest"])
    fragment = json.loads(renumbered(json.dumps(batch_fragment(plan, context, 0), ensure_ascii=False), 2))
    fragment["owned_source_requirement_ids"] = list(plan["batches"][0]["owned_source_requirement_ids"])
    if number != "0002":
        fragment = json.loads(json.dumps(fragment, ensure_ascii=False).replace("TC-B1-0002", f"TC-B1-{number}").replace("CREQ-B1-0002", f"CREQ-B1-{number}"))
    fragment["operation_capabilities"] = [operation] if operation else []
    return Path(flows._put(root / "tmp" / "fragment.json", with_digest({key: value for key, value in fragment.items() if key != "digest"}))).read_bytes()


def test_a_case_under_the_number_of_a_carried_one_is_refused_and_the_way_out_is_named(pack: Path, late: dict) -> None:
    root, attempt_id, stages, asked = _opened(pack, late, 2)
    slot = Path(asked["answer_slot"])
    batch_id = published_plan_of(root, attempt_id)["batches"][0]["batch_id"]
    numbers = carry.ready_file(root, attempt_id, derive_state(root), batch_id)["next_numbers"]
    slot.write_bytes(_answer(root, attempt_id, number="0001"))  # the number the carried case TC-B1-0001 holds
    code, refused = flows._api(pack, "submit", "--run-root", str(root), "--stage", stages["B1"])
    text = json.dumps(refused, ensure_ascii=False)
    assert code == 2, refused
    assert "TC-B1-0001 занят перенесённым кейсом" in text and "CREQ-B1-0001 занят перенесённым" in text  # both rows at once
    assert f"новые кейсы — с TC-B1-{numbers['case']:04d}" in text and f"новые канонические требования — с CREQ-B1-{numbers['requirement']:04d}" in text  # the numbers the file names
    slot.write_bytes(_answer(root, attempt_id, number=f"{numbers['case']:04d}"))
    assert flows._api(pack, "submit", "--run-root", str(root), "--stage", stages["B1"], "--transport-attempts", "2")[0] == 0  # the way out: the number named


def test_a_taken_number_is_refused_also_where_the_rest_of_the_answer_is_whole(pack: Path, late: dict) -> None:
    root, attempt_id, stages, asked = _opened(pack, late, 2)
    answer = json.loads(_answer(root, attempt_id, number="0002"))
    taken = json.loads(json.dumps(answer["test_cases"][0], ensure_ascii=False).replace("TC-B1-0002", "TC-B1-0001").replace("STEP-B1-0002", "STEP-B1-0001").replace("EXP-B1-0002", "EXP-B1-0001"))
    taken["title"] = "Другой кейс под занятым номером"
    answer["test_cases"].append(taken)  # the own case of the requirement stays: only the text under the number of the carried one is more
    Path(asked["answer_slot"]).write_bytes(Path(flows._put(root / "tmp" / "fragment.json", with_digest({key: value for key, value in answer.items() if key != "digest"}))).read_bytes())
    code, refused = flows._api(pack, "submit", "--run-root", str(root), "--stage", stages["B1"])
    assert code == 2 and "TC-B1-0001 занят перенесённым кейсом" in json.dumps(refused, ensure_ascii=False), refused  # not written quietly: the carried case would stand in place of it


def test_the_file_of_ready_cases_shows_the_operation_of_the_batch_the_code_answers(pack: Path, late: dict) -> None:
    root, attempt_id, _stages, _asked = _opened(pack, late, 2)
    batch_id = published_plan_of(root, attempt_id)["batches"][0]["batch_id"]
    ready = carry.ready_file(root, attempt_id, derive_state(root), batch_id)
    assert [row["capability_id"] for row in ready["operations_elsewhere"]] == [OPERATION] and ready["operations_elsewhere"][0]["results"] == RESULT
    assert ready["operations_changed"] == [{"id": OPERATION, "requirements": ["SREQ-0002"]}]  # its line is the one the edit changed: it stays as it was, and the generator is told so


def test_an_operation_of_the_other_batch_described_in_other_words_is_refused_at_the_submit_of_its_own_batch(pack: Path, late: dict) -> None:
    root, attempt_id, stages, asked = _opened(pack, late, 2)
    mine = {"capability_id": "CAP-B1-page2", "adapter": "native", "action": "open-page", "arguments": [], "results": RESULT, "provenance": [f"{cf.DOCUMENT}:4 — список: пустой или нет"]}
    Path(asked["answer_slot"]).write_bytes(_answer(root, attempt_id, number="0002", operation=mine))
    code, refused = flows._api(pack, "submit", "--run-root", str(root), "--stage", stages["B1"])
    assert code == 2 and refused["code"] == "BATCH_CAPABILITY_CONFLICT", refused  # not a dead end at the prepare of B3, which no answer of a model can mend
    assert OPERATION in json.dumps(refused, ensure_ascii=False)  # the refusal holds the description to take verbatim


def test_a_ready_canonical_requirement_the_answer_repeats_is_no_refusal(pack: Path, late: dict) -> None:
    root, attempt_id, stages, asked = _opened(pack, late, 2)
    answer = json.loads(_answer(root, attempt_id, number="0002"))
    answer["requirements"].append({"requirement_id": "CREQ-B1-0001", "display_order": 99, "text": "Требование 0001 (в сокращении)", "provenance": []})  # the ready one, as a model copies it from the file
    Path(asked["answer_slot"]).write_bytes(Path(flows._put(root / "tmp" / "fragment.json", with_digest({key: value for key, value in answer.items() if key != "digest"}))).read_bytes())
    code, done = flows._api(pack, "submit", "--run-root", str(root), "--stage", stages["B1"])
    assert code == 0, done  # a repeat: the ready requirement stands as it was, the answer is told it was put back
