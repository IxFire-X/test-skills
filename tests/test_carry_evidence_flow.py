"""v0.9, B5 fix, by the commands of a delivery: the reviewers read the document of the task (``evidence``); a repeat of a repeat still carries from the repeat.
The pieces: ``test_carry_evidence.py``; the flow without evidence: ``test_carry_flow.py``."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.helpers_review import verdict_file
from tests.test_carry_flow import DOCUMENT, _answered, _lines, _next_command, _plan_from, _prepare, _repeat, _stages, _submit
from tests.test_pack_profile import copy_profile
from tools import run_report, stage_steps
from tools.pilot_state import read_attempt_receipt, read_reviewer_session_ledger


def _reading(run: dict) -> str:
    """The verdict of the reviewer of *run*, who read the document of the task."""
    answer = json.loads(Path(verdict_file(run)).read_bytes())
    path = Path(run["tmp"]) / "verdict-evidence.json"
    path.write_text(json.dumps({**answer, "evidence": [DOCUMENT]}, ensure_ascii=False), encoding="utf-8")
    return str(path)


@pytest.fixture(scope="module")
def pack(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return copy_profile(tmp_path_factory.mktemp("carry-evidence") / "pack", "cases-only")


@pytest.fixture(scope="module")
def source(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Three requirements, a batch each, their cases accepted by a review that read the document."""
    run = flows._front(pack, tmp_path_factory.mktemp("carry-evidence-source"), "cases-only-v1", requirements=3)
    real = flows._api

    def reading_api(pack_: Path, command: str, *argv: str) -> tuple[int, dict]:
        """``submit`` of the review: the verdict in the slot names the document as the evidence it read."""
        if command == "submit" and "tc-reviewer:canonical" in argv:
            slot = stage_steps.slot(Path(argv[argv.index("--run-root") + 1]), "tc-reviewer:canonical")
            slot.write_text(json.dumps({**json.loads(slot.read_bytes()), "evidence": [DOCUMENT]}, ensure_ascii=False), encoding="utf-8")
        return real(pack_, command, *argv)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(flows, "_api", reading_api)
        flows._cases_to_effective(pack, run)
    assert any(row["event_type"] == "EVIDENCE_PROVIDED" for row in read_reviewer_session_ledger(run["run_root"], run["attempt_id"])["events"])
    return run


@pytest.fixture(scope="module")
def repeated(pack: Path, source: dict) -> dict:
    """A repeat of ``source`` with its second requirement changed, accepted by a review that read the document."""
    root, attempt_id = _answered(pack, source)
    code, opened = _prepare(pack, root, "tc-reviewer:canonical", "--invocation-id", "reviewer-subagent-1", "--fresh-context", "yes")
    assert code == 0, opened
    run = {"run_root": root, "attempt_id": attempt_id, "tmp": root / "tmp"}
    assert _submit(pack, root, "tc-reviewer:canonical", opened["result"]["answer_slot"], Path(_reading(run)).read_bytes())["status"] == "EFFECTIVE_SELECTED"
    return {**run, "project": source["project"]}


def test_a_repeat_whose_source_reviewer_read_the_document_carries_what_did_not_change(source: dict, repeated: dict) -> None:
    carried = read_attempt_receipt(repeated["run_root"], repeated["attempt_id"], "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]
    assert carried["source"]["run_id"] == source["run_root"].name and carried["affected"] == ["SREQ-0002"]


def test_the_report_of_a_repeat_whose_reviewer_read_the_document_says_what_was_carried(source: dict, repeated: dict) -> None:
    """The commands after the review (``report``) do not prove the carry again: what the reviewer was given later is no input of it."""
    report = run_report.build_report(repeated["project"], repeated["run_root"].name)[0]
    assert any(line.startswith("- Перенесено без переписывания: 2 из 3 кейсов") for line in run_report.render_markdown(report).splitlines())


def test_a_repeat_of_a_repeat_carries_from_the_repeat_whose_reviewer_read_the_document(pack: Path, source: dict, repeated: dict) -> None:
    root, attempt_id = _repeat(pack, source, _lines(1, 2))
    assert _next_command(pack, source, root).endswith(f" --reuse-from {repeated['run_root'].name}")
    assert _plan_from(pack, root, repeated)[0] == 0
    carried = read_attempt_receipt(root, attempt_id, "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]
    assert {row["namespace"]: row["origin"]["run_id"] for row in carried["batches"]} == {"B1": source["run_root"].name, "B3": source["run_root"].name}  # the run a batch was first written in
    assert _stages(root, attempt_id)


def test_a_line_outside_the_blocks_still_keeps_a_source_whose_reviewer_read_the_document_from_a_carry(pack: Path, source: dict) -> None:
    root = _repeat(pack, source, _lines(2), title="Требования, редакция 2")[0]
    said = _plan_from(pack, root, source)[1]["result"]["carry"]
    assert said == {"carried": False, "reason": f"изменены строки вне требований: {DOCUMENT}. Ответ на вопрос аналитика ставьте в строку требования или сразу под ней: новый раздел без требований заставляет писать все кейсы заново"}
