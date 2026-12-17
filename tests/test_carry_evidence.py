"""v0.9, B5 fix: a source whose reviewer read a document of the task is a source of a carry (the blocks of the requirements are proved by the receipt
``requirement-blocks``); what the reviewer read besides is compared as before."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_project import write
from tests.test_carry import PAGE, _accepted, _found
from tests.helpers_run import build_generated_run
from tests.test_review_canaries import _answer, _select
from tests.test_reuse_cases import REVIEW, _new
from tools import carry, model_inputs, pilot_state, reuse_evidence, stage_steps

TEXT = "Оплата.\nВозврат.\n"
CHANGED = "Оплата картой.\nВозврат.\n"  # the first requirement says another thing
EXTRA = "src/extra.py"
NOTES = "notes.md"


def _accepted_with(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, evidence: list[str]) -> dict[str, Any]:
    """An accepted run of ``test_carry._accepted`` whose project holds ``PAGE`` and ``notes.md`` and whose reviewer read *evidence*."""
    write(tmp_path / "project", PAGE, TEXT)
    write(tmp_path / "project", NOTES, "Заметки.\n")
    return _accepted(tmp_path, monkeypatch, evidence=evidence)


def _again(source: dict[str, Any], monkeypatch: pytest.MonkeyPatch, text: str = TEXT, *, edited: dict[str, str] | None = None, docs: bool = True) -> dict[str, Any]:
    """What a new run of the project, the files *edited* written first and its documents saying *text*, carries from *source*; *docs*: ``PAGE`` is named by ``--docs``."""
    for path, content in (edited or {}).items():
        write(source["project"], path, content)
    monkeypatch.setattr(carry, "run_documents", lambda *_run: {PAGE: text.encode()})
    monkeypatch.setattr(carry, "task_documents", lambda *_run: {PAGE} if docs else set())
    return _found(source, _later(source))


def test_the_words_of_the_reviewer_are_compared_on_the_way_of_a_carry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted_with(tmp_path, monkeypatch, [EXTRA])
    monkeypatch.setattr(carry, "code_differences", lambda *_run: [])  # what the code of the context says is apart: this is the check of the evidence alone
    assert f"«{EXTRA}»" in _again(source, monkeypatch, edited={EXTRA: "extra = 3\n"})["reason"]


def test_a_document_of_the_task_the_reviewer_read_does_not_keep_a_carry_when_a_block_changed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted_with(tmp_path, monkeypatch, [PAGE])
    found = _again(source, monkeypatch, CHANGED, edited={PAGE: CHANGED})
    assert "reason" not in found and found["choice"]["affected"] == ["SREQ-payment"]


def test_a_line_outside_the_blocks_is_refused_by_the_blocks_not_by_the_words_of_the_reviewer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted_with(tmp_path, monkeypatch, [PAGE])
    monkeypatch.setattr(reuse_evidence, "said", lambda *_args: pytest.fail("the receipt of the blocks refuses first"))
    text = TEXT + "# Прочее\nНовая строка.\n"
    assert _again(source, monkeypatch, text, edited={PAGE: text}) == {"reason": f"изменены строки вне требований: {PAGE}. Ответ на вопрос аналитика ставьте в строку требования или сразу под ней: новый раздел заставляет писать все кейсы заново", "code": "DOCS_OUTSIDE", "decided": True}


def test_a_changed_file_of_the_code_the_reviewer_read_with_the_document_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted_with(tmp_path, monkeypatch, [PAGE, EXTRA])
    found = _again(source, monkeypatch, CHANGED, edited={PAGE: CHANGED, EXTRA: "extra = 3\n"})
    assert EXTRA in found["reason"] and PAGE not in found["reason"]


@pytest.mark.parametrize("apart", [False, True], ids=["by-the-code", "by-the-words-of-the-reviewer"])
def test_a_file_outside_the_documents_the_reviewer_read_and_changed_is_named_without_docs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, apart: bool) -> None:
    source = _accepted_with(tmp_path, monkeypatch, [NOTES])
    if apart:
        monkeypatch.setattr(carry, "code_differences", lambda *_run: [])
    assert f"{NOTES}" in _again(source, monkeypatch, edited={NOTES: "Другие заметки.\n"}, docs=False)["reason"]


def test_a_document_of_a_run_without_its_receipt_of_blocks_is_compared_by_the_words_of_the_reviewer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted_with(tmp_path, monkeypatch, [PAGE])
    monkeypatch.setattr(carry, "run_documents", lambda *_run: {PAGE: None})  # the new run holds no blocks: its document changed or is gone
    monkeypatch.setattr(carry, "task_documents", lambda *_run: {PAGE})
    write(source["project"], PAGE, CHANGED)
    reason = _found(source, _later(source))["reason"]
    assert f"читало файл «{PAGE}»" in reason


def _later(source: dict[str, Any]) -> Path:
    """A new run of the project as it is now, its context the file of the code the source froze — as a scan of the same module selects it."""
    from tools.project_inventory import read_execution_baseline, read_inventory_receipt, select_context_batches

    run_root, attempt_id = _new(source["project"])
    attempt = next(row for row in pilot_state.derive_state(run_root)["attempts"] if row["attempt_id"] == attempt_id)
    baseline = read_execution_baseline(run_root.parent.parent, run_root, run_root / "baselines" / (attempt["baseline_digest"].removeprefix("sha256:") + ".json"))
    inventory = read_inventory_receipt(run_root.parent.parent, run_root, run_root / "inventories" / (baseline["inventory_digest"].removeprefix("sha256:") + ".json"))
    only = [row["opaque_id"] for row in inventory["files"] if row["project_path"] == "src/evidence.py"]
    context = pilot_state.publish_context_selection(run_root, attempt_id, select_context_batches(inventory, source["project"].resolve(), only, byte_budget=4096)[0]["receipt"])
    pilot_state.publish_model_request(run_root, attempt_id, "context-marker:baseline", model_id="m", invocation_id="m-1", reuse_from=None,
                                      input_digests=[baseline["requirements"]["digest"], baseline["inventory_digest"], context["digest"]])  # the marking of the source's answer
    pilot_state.publish_model_stage_artifact(run_root, attempt_id, "context-marker:baseline", json.loads(Path(source["marker"]).read_bytes()))
    return run_root.resolve()


def _review_source(tmp_path: Path) -> dict[str, Any]:
    """A run whose reviewer read ``PAGE``, then ``PAGE`` says another thing."""
    write(tmp_path / "project", PAGE, TEXT)
    run = build_generated_run(tmp_path)
    stage_steps.prepare(run["run_root"], REVIEW, invocation_id="reviewer-subagent-1", fresh_context=True)
    _select(run, {**_answer(run), "evidence": [PAGE]})
    write(run["project"], PAGE, CHANGED)
    return run


@pytest.mark.parametrize("family", ["review", "plan"])
def test_a_source_whose_reviewer_read_a_changed_document_is_refused_outside_a_carry(tmp_path: Path, family: str) -> None:
    source = _review_source(tmp_path)
    root = _later(source)
    state, project = pilot_state.derive_state(root), source["project"].resolve()
    attempt_id = str(state["attempts"][-1]["attempt_id"])
    refusal = model_inputs._cases_refusal(project, root, state, attempt_id, model_inputs.run_source(project, source["run_root"].name), family)
    assert refusal is not None and f"читало файл «{PAGE}»" in carry.say(refusal)


def test_the_scan_does_not_offer_the_cases_whose_reviewer_read_a_changed_document(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _review_source(tmp_path)
    root = _later(source)
    state, project = pilot_state.derive_state(root), source["project"].resolve()
    monkeypatch.setattr(model_inputs, "_input_differences", lambda *_args: [])  # the words of the reviewer, not the inputs of the new run
    whole = model_inputs.run_source(project, source["run_root"].name)
    flag = model_inputs._cases_rows(project, root, state, str(state["attempts"][-1]["attempt_id"]), whole, lambda stage: stage)[1]
    assert f"«{PAGE}»" in carry.say(flag["cases"])


def test_a_source_of_another_package_whose_reviewer_read_the_document_is_still_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted_with(tmp_path, monkeypatch, [PAGE])
    monkeypatch.setattr(model_inputs, "skill_pack_digest", lambda: "sha256:" + "f" * 64)
    assert carry.REASONS["PACK_UPDATED"] in _again(source, monkeypatch, CHANGED, edited={PAGE: CHANGED})["reason"]


def test_the_second_check_of_the_package_refuses_a_source_read_whole_when_the_documents_are_apart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted_with(tmp_path, monkeypatch, [PAGE])
    real = model_inputs.other_pack  # the first check (the source read by its receipts) passes; the second one, of the source read whole, is the one that holds here
    monkeypatch.setattr(model_inputs, "other_pack", lambda found, *rest: carry.reason_for("PACK_UPDATED") if "aside" in found else real(found, *rest))
    assert carry.REASONS["PACK_UPDATED"] in _again(source, monkeypatch, CHANGED, edited={PAGE: CHANGED})["reason"]
