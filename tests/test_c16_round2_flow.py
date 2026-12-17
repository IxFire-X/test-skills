"""v0.10, C16, round 2, by the commands of a delivery: the reviewer of a repeat reads the operation whose line the edit changed and the requirements it changed (the path
receipt -> view, which no test held), the same one when the source was itself a repeat, the plan says its reasons to the human and the case numbers to the agent.
The pieces: ``test_c16_round2.py``."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import test_carry_flow as cf
from tests import test_profile_flows as flows
from tests.helpers_canon import batch_fragment, refresh_digest
from tests.helpers_run import published_plan_of
from tests.test_pack_profile import copy_profile
from tools import carry, run_report
from tools.pilot_state import derive_state, read_context_selection

OPERATION = "CAP-page"
RESULT = [{"name": "count", "semantic_type": {"kind": "json", "type": "integer"}}]


@pytest.fixture(scope="module")
def pack(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return copy_profile(tmp_path_factory.mktemp("round2") / "pack", "cases-only")


def _calling(fragment: dict) -> dict:
    """The cases of the batch call the operation OPERATION, described by the line 4 of the document: the line of the second requirement."""
    fragment["operation_capabilities"] = [{"capability_id": OPERATION, "adapter": "native", "action": "open-page", "arguments": [], "results": RESULT,
                                           "provenance": [f"{cf.DOCUMENT}:4 — список: пустой или нет"]}]
    for case in fragment["test_cases"]:
        for step in case["steps"]:
            step.update(manual_only=False, manual_reason=None, operation={"kind": "project_action", "capability_id": OPERATION})
            expectation = step["expectations"][0]
            expectation["assertions"] = [{"assertion_id": expectation["expectation_id"].replace("EXP-", "ASSERT-") + "-1", "display_order": 1,
                                          "actual": {"kind": "project_result", "name": "count"}, "operator": "equals", "expected": {"kind": "literal", "value": 0}}]
    refresh_digest(fragment)
    return fragment


@pytest.fixture(scope="module")
def source(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Three requirements, a batch each, every case calls the operation described by the line of the second requirement; accepted."""
    run = flows._front(pack, tmp_path_factory.mktemp("round2-source"), "cases-only-v1", requirements=3)
    for path in run["fragments"]:
        flows._put(Path(path), _calling(json.loads(Path(path).read_bytes())))
    flows._cases_to_effective(pack, run)
    return run


def _hints(root: Path) -> list[str]:
    """The lines of the hints of the code in the view of the reviewer of the run."""
    return [row for view in sorted((root / "review-views").glob("*.md")) for row in view.read_text(encoding="utf-8").splitlines() if row.startswith("- CV_CARRIED")]


def test_the_reviewer_and_the_report_of_a_repeat_name_the_operation_and_the_requirement_whose_line_changed(pack: Path, source: dict) -> None:
    root, attempt_id = cf._repeat(pack, source, cf._lines(2))
    assert cf._plan_from(pack, root, source)[0] == 0
    stages = cf._stages(root, attempt_id)
    cf._written_by_model(pack, root, attempt_id, stages["B1"], 2)
    cf._by_code(pack, root, source, stages["B3"])
    cf._accepted_by_review(pack, root, attempt_id)
    assert _hints(root) == [
        f"- CV_CARRIED_OPERATION: операция {OPERATION} описана по строке требования SREQ-0002, которую правка изменила; её зовут перенесённые кейсы (2): TC-B1-0001, TC-B3-0003. "
        "Проверь, что они ещё верны: они перенесены как были.",
        "- CV_CARRIED_CHANGED: Перенесено 2 кейсов. Изменены требования: SREQ-0002. Прочти их новый текст и проверь, не стал ли неверным кто-то из перенесённых."]
    report = run_report.build_report(source["project"], root.name)[0]
    lines = run_report.render_markdown(report).splitlines()
    assert "- У 2 из них изменилась строка, по которой описана операция: ревьюеру они названы." in lines and "CV_CARRIED_OPERATION" in report["warnings"]


def _model_part(plan: dict, context: dict) -> dict:
    """What a generator writes for the batch B1 of a repeat whose first requirement is its own to write: its part alone, numbered above the carried one."""
    text = json.dumps(batch_fragment(plan, context, 0), ensure_ascii=False).replace("B1-0001", "B1-0002")
    fragment = json.loads(text)
    fragment["owned_source_requirement_ids"] = list(plan["batches"][0]["owned_source_requirement_ids"])
    refresh_digest(fragment)
    return fragment


def _answered(pack: Path, root: Path, attempt_id: str, source: dict) -> None:
    """Every batch of the repeat answered — B1, which takes the requirement written anew, by a model, the others by the code — and the set accepted."""
    stages, plan = cf._stages(root, attempt_id), published_plan_of(root, attempt_id)
    code, asked = cf._prepare(pack, root, stages["B1"], "--model-id", "model-generator", "--invocation-id", f"generator-of-{root.name[:8]}")
    assert code == 0, asked
    context = read_context_selection(root, attempt_id, plan["batches"][0]["context_receipt_digest"])
    cf._submit(pack, root, stages["B1"], asked["result"]["answer_slot"], json.dumps(_model_part(plan, context), ensure_ascii=False).encode("utf-8"))
    for namespace, stage in stages.items():
        if namespace != "B1":
            cf._by_code(pack, root, source, stage)
    cf._accepted_by_review(pack, root, attempt_id)


def test_a_repeat_of_a_repeat_still_names_the_operation_whose_line_the_edit_changed(pack: Path, source: dict) -> None:
    top = "REQ-0 " + "Пользователь открывает страницу. " * 60
    first, first_attempt = cf._repeat(pack, source, [top, *cf._lines()])  # a requirement above the rest: every line moves down by one, none is said otherwise
    assert cf._plan_from(pack, first, source)[0] == 0
    _answered(pack, first, first_attempt, source)
    second, second_attempt = cf._repeat(pack, source, [top, *cf._lines(2)])  # the second requirement of the first document, the fifth line of this one
    assert cf._plan_from(pack, second, {"run_root": first})[0] == 0
    named = carry.operations_to_check(second, second_attempt, derive_state(second))
    assert named.get(OPERATION), named  # the line 4 of the document of the first run is the line of the requirement above; of the second, the line of the changed one


def test_the_plan_of_a_repeat_tells_the_human_its_reasons_and_the_agent_the_numbers_of_the_cases(pack: Path, source: dict) -> None:
    root, _attempt = cf._repeat(pack, source, cf._lines(2))
    code, planned = cf._plan_from(pack, root, source)
    assert code == 0, planned
    result = planned["result"]
    assert [note for note in result["notes"] if "Кейсов переносится" in note] == ["Кейсов переносится: 2 из 3; требований пишется заново: 1. Не идут — изменено или удалено требование кейса: 1."]
    assert result["carry"]["left"] == [{"code": "CASE_REQ_CHANGED", "reason": "изменено или удалено требование кейса", "case_ids": ["TC-B2-0002"], "count": 1}]
