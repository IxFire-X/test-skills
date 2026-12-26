"""FaT-AU3 (audit C3): a scan with more than one context batch — every generator batch reads the context receipts of the
plan (``context_receipt_digests``), taken in ``batch_index`` order while they add no batch; one context batch keeps the plan,
the inputs and the bytes of before."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.test_batch_size_split import _requirement
from tests.test_marker_parts import _run
from tools import pilot_state
from tools.batch_assembly import WINDOW_SHARE, plan_batches_for_project
from tools.review_view import run_context_note
from tools.step_size import step_window

pytestmark = pytest.mark.contract

HEADER = "sha256:" + "c" * 64


def _requirements() -> list[dict]:
    return [_requirement(1, "REQ-1 Оплата " + "а" * 1000), _requirement(2, "REQ-2 Возврат " + "б" * 1000)]


def _grouping(receipts: list[dict]) -> dict:
    grouping = {"header_digest": HEADER, "context_receipt_digest": receipts[0]["digest"]}
    if len(receipts) > 1:
        grouping["context_receipt_digests"] = [receipt["digest"] for receipt in receipts]
    return grouping


def _number(plan, pattern: str) -> int:
    return int(re.search(pattern, " ".join(plan.notes)).group(1))


def test_one_context_batch_keeps_the_plan_and_its_notes(three) -> None:
    from tools.batch_assembly import canonical_bytes, plan_batches_for_project

    project, _root, _attempt, _baseline, receipts = three
    old = plan_batches_for_project(_requirements(), _grouping(receipts[:1]), project, [], receipts[0])
    listed = plan_batches_for_project(_requirements(), _grouping(receipts[:1]), project, [], [receipts[0]])
    assert canonical_bytes(old) == canonical_bytes(listed) and old.notes == listed.notes
    assert "context_receipt_digests" not in old and not any("контекст:" in note for note in old.notes)


def test_every_context_batch_that_adds_no_batch_is_in_the_plan_in_batch_index_order(three) -> None:
    from tools.batch_assembly import plan_batches_for_project

    project, _root, _attempt, _baseline, receipts = three
    plan = plan_batches_for_project(_requirements(), _grouping(receipts), project, [], list(reversed(receipts)))
    assert plan["context_receipt_digests"] == [receipt["digest"] for receipt in receipts]
    assert plan["context_receipt_digest"] == receipts[0]["digest"] and len(plan["batches"]) == 1
    assert any("видит 3 из 3 батчей контекста" in note for note in plan.notes), plan.notes


def test_a_context_batch_that_would_add_a_batch_stays_out_and_the_note_names_it(three, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import step_limits
    from tools.batch_assembly import WINDOW_SHARE, plan_batches_for_project

    project, _root, _attempt, _baseline, receipts = three
    one = plan_batches_for_project(_requirements(), _grouping(receipts[:1]), project, [], receipts[0])
    step, answer = _number(one, r"вход шага (\d+) Б"), _number(one, r"оценка ответа (\d+) Б")
    # the answer fits beside one receipt in one batch, beside two (each ~72 KB) it would need two batches
    monkeypatch.setattr(step_limits, "step_window", lambda _project: int((step + answer + 10_000) / WINDOW_SHARE))
    plan = plan_batches_for_project(_requirements(), _grouping(receipts), project, [], receipts)
    assert "context_receipt_digests" not in plan and len(plan["batches"]) == 1, plan.notes
    note = next(note for note in plan.notes if note.startswith("контекст:"))
    assert "видит 1 из 3" in note and f"не видит батчи 2 ({receipts[1]['byte_count']} Б), 3" in note, note


def test_plan_batches_needs_every_context_receipt_of_the_grouping(three) -> None:
    from tools.batch_assembly import BatchAssemblyError, plan_batches_for_project

    project, _root, _attempt, _baseline, receipts = three
    with pytest.raises(BatchAssemblyError, match="every context receipt of the grouping"):
        plan_batches_for_project(_requirements(), _grouping(receipts), project, [], receipts[:2])


def _generator_journal(three, listed: list[dict], **plan_fields):
    from tests.test_marker_parts import _marker

    _project, root, attempt_id, baseline, receipts = three
    pilot_state.publish_model_request(root, attempt_id, "context-marker:baseline", model_id="m", invocation_id="marker",
                                      input_digests=[baseline["requirements"]["digest"], baseline["inventory_digest"], *(receipt["digest"] for receipt in receipts)])
    marker = pilot_state.publish_model_stage_artifact(root, attempt_id, "context-marker:baseline", _marker(["src/part0.py — x"]))
    header = pilot_state.publish_generator_input(root, attempt_id, "header", {"kind": "header", "title": "Заголовок"})
    plan = {"kind": "plan", "header_digest": header["digest"], "context_receipt_digest": listed[0]["digest"],
            "batches": [{"batch_id": "BATCH-fixture", "context_receipt_digest": listed[0]["digest"], "header_digest": header["digest"]}]}
    if len(listed) > 1:
        plan["context_receipt_digests"] = [receipt["digest"] for receipt in listed]
    published = pilot_state.publish_generator_input(root, attempt_id, "plan", {**plan, **plan_fields})
    return root, attempt_id, marker["content_digest"], published["digest"], header["digest"]


def test_the_generator_request_takes_the_context_receipts_of_the_plan_in_its_order(three) -> None:
    from tools.step_size import request_files

    receipts = three[4]
    root, attempt_id, marker, plan, header = _generator_journal(three, receipts)
    contexts = [receipt["digest"] for receipt in receipts]
    with pytest.raises(ValueError, match="MODEL_INPUTS_MISMATCH") as refused:
        pilot_state.publish_model_request(root, attempt_id, "tc-generator:BATCH-fixture", model_id="g", invocation_id="gen",
                                          input_digests=[marker, contexts[0], plan, header])
    assert contexts[1] in str(refused.value) and "context_receipt_digests[1]" in str(refused.value)
    pilot_state.publish_model_request(root, attempt_id, "tc-generator:BATCH-fixture", model_id="g", invocation_id="gen",
                                      input_digests=[marker, *contexts, plan, header])
    found = request_files(root, "tc-generator:BATCH-fixture")
    assert found["unresolved"] == [], found
    assert {row["digest"] for row in found["files"] if not row.get("basis")} >= set(contexts)
    maps = [row for row in found["files"] if row.get("basis") == "карта"]
    assert [row["digest"] for row in maps] == [contexts[0]], maps  # one map for all three receipts, no repeat


def test_a_plan_with_a_context_that_is_not_selected_is_refused(three) -> None:
    receipts = three[4]
    fake = dict(receipts[1], digest="sha256:" + "d" * 64)
    with pytest.raises(ValueError, match="GENERATOR_INPUT_CONTEXT"):
        _generator_journal(three, [receipts[0], fake])


def test_the_fragment_binds_plan_and_header_after_the_context_receipts(three) -> None:
    receipts = three[4]
    root, attempt_id, marker, plan, header = _generator_journal(three, receipts)
    contexts = [receipt["digest"] for receipt in receipts]
    value = {"context_receipt_digest": contexts[0], "plan_digest": plan, "header_digest": header,
             "context_receipt": dict(pilot_state.read_context_selection(root, attempt_id, contexts[0]))}
    request = {"stage": "tc-generator", "input_digests": [marker, *contexts, plan, header]}
    pilot_state.validate_generator_artifact_binding(root, attempt_id, request, value)
    with pytest.raises(ValueError, match="generator fragment must match"):
        pilot_state.validate_generator_artifact_binding(root, attempt_id, request, dict(value, header_digest=plan))
    with pytest.raises(ValueError, match="generator fragment must match"):  # a non-context input before the plan
        pilot_state.validate_generator_artifact_binding(root, attempt_id, dict(request, input_digests=[marker, contexts[0], header, plan, header]),
                                                         dict(value, plan_digest=plan))


def test_the_reviewer_view_says_which_context_batches_the_generator_saw(three) -> None:
    from tools.review_view import run_context_note

    receipts = three[4]
    root, attempt_id, *_rest = _generator_journal(three, receipts[:2])
    note = run_context_note(root, attempt_id)
    assert note is not None and "видит 2 из 3" in note and "не видит батчи 3" in note, note


def test_with_one_context_batch_the_reviewer_view_has_no_context_line(tmp_path: Path) -> None:
    found = _run(tmp_path, files=1)
    assert len(found[3]) == 1
    root, attempt_id, *_rest = _generator_journal((tmp_path, *found), found[3])
    assert run_context_note(root, attempt_id) is None


def test_the_plan_that_takes_every_context_batch_keeps_the_step_inside_the_window(three) -> None:
    """Held before by the run of a campaign of 28.10 (two context receipts of a real project), which is on one machine only: three receipts of 72 KB."""
    project, _root, _attempt, _baseline, receipts = three
    plan = plan_batches_for_project(_requirements(), _grouping(receipts), project, [], receipts)
    assert len(plan["context_receipt_digests"]) == 3 and len(plan["batches"]) == 1, plan.notes
    assert _number(plan, r"вход шага (\d+) Б") < step_window(project) * WINDOW_SHARE, plan.notes


def test_plan_batches_estimates_the_volume_of_the_whole_run(three) -> None:
    """P9: the output says how many batches and requirements; no number of the cases to come — 15 of 36 recorded runs fell outside the one that stood here."""
    from tools.batch_assembly import plan_batches_for_project

    project, _root, _attempt, _baseline, receipts = three
    plan = plan_batches_for_project(_requirements(), _grouping(receipts[:1]), project, [], receipts[0])
    assert plan.notes[-1] == f"пачек {len(plan['batches'])}, требований 2", plan.notes


def test_the_person_is_told_of_a_plan_in_words_not_in_bytes() -> None:
    from tools.carry_records import plan_words

    plan = {"source_requirements": [{}] * 13, "batches": [{}] * 3, "out_of_scope": [{}]}
    notes = ["пачек 3: оценка ответа 819630 Б > порог пачки 396754 Б", "BATCH_GROUP_OVER_BUDGET: группа SREQ-0001", "контекст: генератору не хватило места для 21 из 27 файлов, нужных по разметке: a.ts",
             "ВНИМАНИЕ: набор больше ревью. Решите сейчас: вести по разделам или продолжать."]
    said = plan_words(plan, notes)
    assert said[0].startswith("Требований в работе: 13, без кейсов останется 1") and "в 3 захода" in said[0] and "21 из 27" in said[1] and said[2] == notes[3] and len(said) == 3
    assert not any(word in " ".join(said) for word in ("SREQ", "Б ", "BATCH", "пачк", "генератор", "разметк")), said
