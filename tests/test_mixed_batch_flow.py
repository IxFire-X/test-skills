"""v0.10, C16, step 2, by the commands of a delivery: the requirement of a repeat that the code does not carry joins the batch of the requirement before it; that batch is
asked of a model, which writes for the requirement alone; the code glues the carried part to the answer before every check.  The pieces: ``test_mixed_batch.py``."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.helpers_canon import batch_fragment, refresh_digest, renumbered
from tests.helpers_run import published_plan_of
from tests.test_carry_flow import _by_code, _lines, _plan_from, _prepare, _repeat, _stages
from tests.test_pack_profile import copy_profile
from tools import carry, carry_records, step_size
from tools.orchestrate_test_case_revision import journal_assembly
from tools.pilot_state import derive_state, publication_in, read_attempt_receipt, read_context_selection, read_effective_canonical, read_model_request


@pytest.fixture(scope="module")
def pack(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return copy_profile(tmp_path_factory.mktemp("mixed1") / "pack", "cases-only")


@pytest.fixture(scope="module")
def source(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Three requirements, a batch each, their cases accepted by the review."""
    run = flows._front(pack, tmp_path_factory.mktemp("mixed-source"), "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, run)
    return run


def _answer_for_the_changed(plan: dict, context: dict) -> bytes:
    """What a generator writes for the batch B1 of the repeat, whose requirements are SREQ-0001 (carried) and SREQ-0002 (written anew): its part alone."""
    fragment = batch_fragment(plan, context, 0)
    text = renumbered(json.dumps(fragment, ensure_ascii=False), 2)
    fragment = json.loads(text)
    fragment["owned_source_requirement_ids"] = list(plan["batches"][0]["owned_source_requirement_ids"])
    refresh_digest(fragment)
    return json.dumps(fragment, ensure_ascii=False).encode("utf-8")


@pytest.fixture(scope="module")
def mixed(pack: Path, source: dict) -> dict:
    """The repeat of ``source`` with its second requirement said otherwise: B3 answered by the code, B1 — the mixed one — by a model."""
    root, attempt_id = _repeat(pack, source, _lines(2))
    assert _plan_from(pack, root, source)[0] == 0
    stages, plan = _stages(root, attempt_id), published_plan_of(root, attempt_id)
    assert list(stages) == ["B1", "B3"], f"the changed requirement is to join B1, not to be a batch of its own: {list(stages)}"
    code, asked = _prepare(pack, root, stages["B1"], "--model-id", "model-generator", "--invocation-id", "generator-subagent-2")  # a batch waits for the one before it: B1 first
    assert code == 0, asked
    context = read_context_selection(root, attempt_id, plan["batches"][0]["context_receipt_digest"])
    _put(Path(asked["result"]["answer_slot"]), _answer_for_the_changed(plan, context))
    code, said = flows._api(pack, "submit", "--run-root", str(root), "--stage", stages["B1"])
    if code == 0:
        _by_code(pack, root, source, stages["B3"])
    return {"run_root": root, "attempt_id": attempt_id, "asked": asked["result"], "submitted": said, "code": code, "plan": plan, "stages": stages}


def _put(slot: Path, data: bytes) -> Path:
    slot.parent.mkdir(parents=True, exist_ok=True)
    slot.write_bytes(data)
    return slot


def test_the_requirement_changed_joins_the_batch_of_the_one_before_it(mixed: dict) -> None:
    plan = mixed["plan"]
    assert [(row["namespace"], row["owned_source_requirement_ids"]) for row in plan["batches"]] == [("B1", ["SREQ-0001", "SREQ-0002"]), ("B3", ["SREQ-0003"])]


def test_the_receipt_says_which_batch_is_mixed_and_what_the_generator_writes(mixed: dict) -> None:
    batches = read_attempt_receipt(mixed["run_root"], mixed["attempt_id"], "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]["batches"]
    assert [(row["namespace"], row.get("kind", "whole")) for row in batches] == [("B1", "mixed"), ("B3", "whole")]
    assert batches[0]["fresh"] == ["SREQ-0002"] and [row["source_requirement_id"] for row in batches[0]["requirements"]] == ["SREQ-0001"]
    assert batches[0]["next_numbers"] == {"case": 2, "requirement": 2}


def test_a_mixed_batch_is_asked_of_a_model_that_gets_a_word_and_the_file_of_ready_cases(mixed: dict) -> None:
    asked = mixed["asked"]
    assert asked["nonce"] and asked["answer_slot"] and not asked.get("answered"), asked
    root, attempt_id, stage = mixed["run_root"], mixed["attempt_id"], mixed["stages"]["B1"]
    state = derive_state(root)
    event = next(row for row in state["events"] if row["event_type"] == "MODEL_REQUESTED" and row.get("stage_instance_id") == stage)
    request = read_model_request(root, attempt_id, stage, event["artifact_digest"])
    assert request["model_id"] == "model-generator" and request["nonce_sha256"]
    assert request["input_digests"][-1] == publication_in(state, attempt_id, "carried-cases")["artifact_digest"]
    assert any(item.get("basis") == "готовые кейсы" for item in step_size.stage_inputs(root, stage)["files"])  # the view of what is ready: the last file of the request


def test_the_batch_the_code_answers_stays_whole_and_answered_by_the_code(mixed: dict) -> None:
    root, attempt_id, stage = mixed["run_root"], mixed["attempt_id"], mixed["stages"]["B3"]
    state = derive_state(root)
    event = next(row for row in state["events"] if row["event_type"] == "MODEL_REQUESTED" and row.get("stage_instance_id") == stage)
    request = read_model_request(root, attempt_id, stage, event["artifact_digest"])
    assert request["model_id"] == carry_records.CARRY_MODEL_ID and "nonce_sha256" not in request


def test_the_answer_for_the_changed_requirement_alone_is_accepted_with_the_carried_cases_glued_to_it(mixed: dict, source: dict) -> None:
    assert mixed["code"] == 0 and mixed["submitted"]["result"]["next"]["stage"] == mixed["stages"]["B3"], mixed["submitted"]  # B1 is accepted, B3 is next
    document = journal_assembly(mixed["run_root"], mixed["attempt_id"])[0]
    theirs = read_effective_canonical(source["run_root"], source["attempt_id"])["document"]["test_cases"][0]
    assert [case["case_id"] for case in document["test_cases"]] == ["TC-B1-0001", "TC-B1-0002", "TC-B3-0003"]
    assert carry.case_digest(document["test_cases"][0]) == carry.case_digest(theirs)  # the carried case is the accepted one to the byte


def test_the_generator_of_a_mixed_batch_is_among_the_labels_the_reviewer_is_compared_with(mixed: dict) -> None:
    theirs = read_attempt_receipt(mixed["run_root"], mixed["attempt_id"], "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]["batches"][0]["origin"]["labels"][0]
    labels = carry_records.generator_labels(mixed["run_root"], mixed["attempt_id"])
    assert "generator-subagent-2" in labels and theirs in labels, labels  # the session of the mixed batch, and the one that wrote what is carried


# ---- what the carry lost of a requirement it keeps is named to the generator ----------------------------------------------------------

@pytest.fixture(scope="module")
def needing(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """The source where the first requirement has a second case, a negative one, that names the second requirement."""
    run = flows._front(pack, tmp_path_factory.mktemp("needs-source"), "cases-only-v1", requirements=3)
    path = Path(run["fragments"][0])
    fragment = json.loads(path.read_bytes())
    second = json.loads(renumbered(json.dumps(fragment["test_cases"][0]), 2))
    second.update(title="Негативная проверка, см. SREQ-0002", categories=["negative"], display_order=2, requirement_ids=fragment["test_cases"][0]["requirement_ids"])
    fragment["test_cases"].append(second)
    refresh_digest(fragment)
    path.write_bytes(json.dumps(fragment, ensure_ascii=False).encode("utf-8"))
    flows._cases_to_effective(pack, run)
    return run


def test_a_requirement_that_keeps_its_cases_but_not_a_kind_is_named_to_the_generator_and_the_answer_is_refused_once(pack: Path, needing: dict) -> None:
    root, attempt_id = _repeat(pack, needing, _lines(2))
    assert _plan_from(pack, root, needing)[0] == 0
    stages, plan = _stages(root, attempt_id), published_plan_of(root, attempt_id)
    row = read_attempt_receipt(root, attempt_id, "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]["batches"][0]
    assert (row["kind"], row["fresh"], row["needs"], [item["case_id"] for item in row["cases"]]) == ("mixed", ["SREQ-0002"], [{"requirement": "SREQ-0001", "kinds": ["negative"]}], ["TC-B1-0001"])
    assert row["dropped"] == [{"case_id": "TC-B1-0002", "code": "CASE_NAMED_ID"}] and row["next_numbers"] == {"case": 3, "requirement": 2}  # the number of the dropped case is not given again
    code, asked = _prepare(pack, root, stages["B1"], "--model-id", "model-generator", "--invocation-id", "generator-subagent-3")
    assert code == 0, asked
    context = read_context_selection(root, attempt_id, plan["batches"][0]["context_receipt_digest"])
    _put(Path(asked["result"]["answer_slot"]), _answer_for_the_changed(plan, context))  # the part of the second requirement alone: no negative case for the first
    code, refused = flows._api(pack, "submit", "--run-root", str(root), "--stage", stages["B1"])
    assert code == 2 and refused["code"] == "BATCH_SEMANTIC_CONFLICT" and "SREQ-0001" in json.dumps(refused, ensure_ascii=False) and "negative" in json.dumps(refused), refused
    code, taken = flows._api(pack, "submit", "--run-root", str(root), "--stage", stages["B1"], "--transport-attempts", "2")
    assert code == 0, taken  # the one retry is not refused for it: the run goes on
    _by_code(pack, root, needing, stages["B3"])
    state = derive_state(root)
    assert carry.unmet_after(root, attempt_id, state, journal_assembly(root, attempt_id)[0]) == [{"requirement": "SREQ-0001", "kind": "negative"}, {"requirement": "SREQ-0001", "was": 2, "now": 1}]  # the reviewer and the report say it: the kind, and the second case that is gone
