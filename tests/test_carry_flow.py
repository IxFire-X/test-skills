"""v0.9, B5, by the commands of a delivery: a run whose cases the review accepted whole, its document changed, a new scan and marker — the plan of a
repeat (``prepare --stage plan --reuse-from``) and its batches.  What the code decides piece by piece: ``test_carry.py``."""
from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
from pathlib import Path
from typing import Any

import pytest

from tests import test_profile_flows as flows
from tests.helpers_canon import batch_fragment, renumbered
from tests.helpers_review import verdict_file
from tests.helpers_run import published_plan_of, step_events
from tests.test_pack_profile import copy_profile
from tools import carry, pack_registry, run_report, stage_steps
from tools.canonical_document import with_digest
from tools.clock import local_day
from tools.orchestrate_test_case_revision import journal_assembly
from tools.pilot_state import (as_recorded, closure_cache, derive_state, publication_in, publish_model_stage_artifact, read_attempt_receipt, read_context_selection,
                               read_effective_canonical, read_model_request)
from tools.review_canaries import nonce_digest
from tools.zephyr_template import NO_FIELDS, THREE_STEPS

DOCUMENT = "docs/requirements.md"
ANSWERS = "docs/otvety.md"


@pytest.fixture(scope="module")
def pack(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return copy_profile(tmp_path_factory.mktemp("carry1") / "pack", "cases-only")


@pytest.fixture(scope="module")
def source(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Three requirements, a batch each, their cases accepted by the review."""
    run = flows._front(pack, tmp_path_factory.mktemp("carry-source"), "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, run)
    return run


@pytest.fixture(scope="module")
def alone(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """The same as ``source``, in a project of its own: no test makes an accepted repeat there, so the earlier runs that say why are the same in any order of the tests."""
    run = flows._front(pack, tmp_path_factory.mktemp("carry-alone"), "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, run)
    return run


def _earlier(source: dict) -> str:
    """How the report calls the set of the run ``source``: its run (eight characters) and the day its journal ends."""
    last = json.loads(next(row for row in reversed((source["run_root"] / "events.jsonl").read_text(encoding="utf-8").splitlines()) if row.strip()))["observed_at"]
    return f"{source['run_root'].name[:8]}, {'.'.join(reversed(local_day(last).split('-')))}"


def _report_lines(project: Path, run_id: str) -> list[str]:
    """``report.md`` as the run builds it: the section on Zephyr is handed beside the data of ``report.json``."""
    handed: dict[str, Any] = {}
    report = run_report.build_report(project, run_id, handed=handed)[0]
    return run_report.render_markdown({**report, "zephyr_said": handed.get("zephyr_said")}).splitlines()


def _lines(*changed: int) -> list[str]:
    """The requirement lines of the document of ``source``; ``changed`` — those that say another thing now."""
    return [f"REQ-{number} " + ("Пользователь видит пустой список. " if number in changed else "Пользователь видит список значений. ") * 60 for number in (1, 2, 3)]


def _repeat(pack: Path, source: dict, lines: list[str], *, title: str = "Требования", warnings: tuple[str, ...] = (), tail: str = "",
            spec: str | None = None, said: list[dict] | None = None, told: Any = None, document: str = DOCUMENT, worded: dict[int, str] | None = None) -> tuple[Path, str]:
    """The document of the project of ``source`` says ``title`` and ``lines`` now (``tail``: blank lines, no part of any requirement); a new scan and its
    marker, one requirement a line: the new run waits for its plan."""
    (source["project"] / document).write_text(f"# {title}\n\n" + "\n".join(lines) + "\n" + tail, encoding="utf-8")
    code, scanned = flows._scan(pack, "--project", str(source["project"]), "--docs", spec or document, *(("--docs", ANSWERS) if told else ()), "--profile", "cases-only-v1", "--module", "python-pytest", "--new-run")
    assert code == 0, scanned
    if said is not None:
        said.append(scanned)  # the answer of the scan, for a test of its words
    root = Path(scanned["run_root"])
    code, prepared = flows._api(pack, "prepare", "--run-root", str(root), "--stage", "context-marker:baseline", "--model-id", "model-context")
    assert code == 0, prepared
    requirements = [{"source_requirement_id": f"SREQ-{number:04d}", "display_order": number, "text": line, "provenance": [f"{document}:{number + 2}"],
                     "digest": "sha256:" + hashlib.sha256(line.encode("utf-8")).hexdigest()} for number, line in enumerate([(worded or {}).get(at, row) for at, row in enumerate(lines, start=1)], start=1)]
    if told:
        told(requirements)  # the marking writes the answers of the file of answers into the requirements
    flows._put(Path(prepared["result"]["answer_slot"]), {
        "schema_version": "5.0.0", "stage": "context-marker", "warnings": list(warnings),
        "artifacts": {"analytics_documentation": {"requirements": requirements}, "source_code_and_diff": {"sources": ["src/sample.py — immutable test source"]}}})
    code, answered = flows._api(pack, "submit", "--run-root", str(root), "--stage", "context-marker:baseline")
    assert code == 0, answered
    return root, str(scanned["attempt_id"])


def _plan_from(pack: Path, root: Path, source: dict) -> tuple[int, dict]:
    return flows._api(pack, "prepare", "--run-root", str(root), "--stage", "plan", "--reuse-from", source["run_root"].name)


def _carries(root: Path, attempt_id: str) -> bool:
    return publication_in(derive_state(root), attempt_id, "carried-cases") is not None


def _stages(root: Path, attempt_id: str) -> dict[str, str]:
    """``{namespace: the stage of its batch}`` of the plan."""
    return {row["namespace"]: f"tc-generator:{row['batch_id']}" for row in published_plan_of(root, attempt_id)["batches"]}


def _prepare(pack: Path, root: Path, stage: str, *more: str) -> tuple[int, dict]:
    return flows._api(pack, "prepare", "--run-root", str(root), "--stage", stage, *more)


def _by_code(pack: Path, root: Path, source: dict, stage: str) -> dict:
    """``prepare`` of a carried batch answers it: no model, no control word, no slot."""
    code, said = _prepare(pack, root, stage)
    assert code == 0, said
    result = said["result"]
    assert (result["answered"], result["model_call"], result["reused_from"]) == (True, False, source["run_root"].name), said
    assert not {"nonce", "nonce_note", "answer_slot"} & result.keys(), said
    return result


def _submit(pack: Path, root: Path, stage: str, slot: str, answer: bytes) -> dict:
    Path(slot).write_bytes(answer)
    code, said = flows._api(pack, "submit", "--run-root", str(root), "--stage", stage)
    assert code == 0, said
    return said["result"]


def _written_by_model(pack: Path, root: Path, attempt_id: str, stage: str, number: int, title: str | None = None) -> dict:
    """The model writes the batch B1 of a repeat whose requirement SREQ-``number`` is its own to write: its part alone, the code puts the carried cases into the answer."""
    plan = published_plan_of(root, attempt_id)
    code, asked = _prepare(pack, root, stage, "--model-id", "model-generator", "--invocation-id", f"generator-of-{root.name[:8]}")
    assert code == 0 and asked["result"]["nonce"], asked
    context = read_context_selection(root, attempt_id, plan["batches"][0]["context_receipt_digest"])
    fragment = json.loads(renumbered(json.dumps(batch_fragment(plan, context, 0), ensure_ascii=False), number))
    fragment["owned_source_requirement_ids"] = list(plan["batches"][0]["owned_source_requirement_ids"])
    for case in fragment["test_cases"] if title else []:
        case["title"] = title
    data = Path(flows._put(root / "tmp" / "fragment.json", with_digest({key: value for key, value in fragment.items() if key != "digest"}))).read_bytes()
    return _submit(pack, root, stage, asked["result"]["answer_slot"], data)


def _answered(pack: Path, source: dict) -> tuple[Path, str]:
    """A repeat of ``source`` with its second requirement changed, every batch answered: B1 — it takes the changed requirement, the code puts the carried one into
    the answer — by the model, B3 by the code."""
    root, attempt_id = _repeat(pack, source, _lines(2))
    assert _plan_from(pack, root, source)[0] == 0
    stages = _stages(root, attempt_id)
    assert list(stages) == ["B1", "B3"]
    _written_by_model(pack, root, attempt_id, stages["B1"], 2)
    assert "candidate" in _by_code(pack, root, source, stages["B3"])
    return root, attempt_id


def _all_carried(pack: Path, source: dict) -> tuple[Path, str]:
    """A repeat of ``source`` with no requirement changed: every batch answered by the code."""
    root, attempt_id = _repeat(pack, source, _lines(), tail="\n")
    assert _plan_from(pack, root, source)[0] == 0
    for stage in _stages(root, attempt_id).values():
        _by_code(pack, root, source, stage)
    return root, attempt_id


def _accepted_by_review(pack: Path, root: Path, attempt_id: str) -> None:
    code, opened = _prepare(pack, root, "tc-reviewer:canonical", "--invocation-id", "reviewer-subagent-1", "--fresh-context", "yes")
    assert code == 0, opened
    verdict = Path(verdict_file({"run_root": root, "attempt_id": attempt_id, "tmp": root / "tmp"})).read_bytes()
    assert _submit(pack, root, "tc-reviewer:canonical", opened["result"]["answer_slot"], verdict)["status"] == "EFFECTIVE_SELECTED"


@pytest.fixture(scope="module")
def repeated(pack: Path, source: dict) -> dict:
    """The repeat of ``_answered``, accepted by the review."""
    root, attempt_id = _answered(pack, source)
    _accepted_by_review(pack, root, attempt_id)
    return {"run_root": root, "attempt_id": attempt_id, "project": source["project"]}


def test_the_carried_cases_stand_as_the_review_of_the_source_accepted_them(source: dict, repeated: dict) -> None:
    theirs, mine = (read_effective_canonical(run["run_root"], run["attempt_id"])["document"]["test_cases"] for run in (source, repeated))
    assert [case["case_id"] for case in mine] == ["TC-B1-0001", "TC-B1-0002", "TC-B3-0003"]
    assert [carry.case_digest(mine[0]), carry.case_digest(mine[2])] == [carry.case_digest(theirs[0]), carry.case_digest(theirs[2])]


def test_the_generator_of_the_source_is_no_independent_reviewer_of_a_mixed_set(pack: Path, source: dict) -> None:
    root, attempt_id = _answered(pack, source)
    theirs = read_attempt_receipt(root, attempt_id, "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]["batches"][0]["origin"]["labels"][0]
    before = step_events(root)
    code, refused = _prepare(pack, root, "tc-reviewer:canonical", "--invocation-id", theirs, "--fresh-context", "yes")
    assert code == 2 and refused["code"] == "INDEPENDENCE_UNVERIFIED" and step_events(root) == before, refused


@pytest.mark.parametrize("changed", [(2,), ()], ids=["a-mixed-set", "all-carried"])
def test_a_generator_of_the_source_who_reviews_a_repeat_under_a_new_label_is_given_away_by_its_word(pack: Path, source: dict, changed: tuple[int, ...]) -> None:
    root, attempt_id = _answered(pack, source) if changed else _all_carried(pack, source)
    code, opened = _prepare(pack, root, "tc-reviewer:canonical", "--invocation-id", "reviewer-subagent-1", "--fresh-context", "yes")
    assert code == 0, opened
    answer = json.loads(Path(verdict_file({"run_root": root, "attempt_id": attempt_id, "tmp": root / "tmp"})).read_bytes())
    answer["codeword_seen"] = source["nonces"][0]  # the word of the session that wrote the batch B1 of the source, which the code carries
    Path(opened["result"]["answer_slot"]).write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
    before = step_events(root)
    code, refused = flows._api(pack, "submit", "--run-root", str(root), "--stage", "tc-reviewer:canonical")
    assert code == 2 and refused["code"] == "REVIEW_CODEWORD_NAMED" and step_events(root) == before, refused


def test_a_repeat_of_a_repeat_keeps_who_wrote_each_batch(pack: Path, source: dict, repeated: dict) -> None:
    root, attempt_id = _repeat(pack, source, _lines(1, 2))
    assert _plan_from(pack, root, repeated)[0] == 0
    carried = read_attempt_receipt(root, attempt_id, "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]
    by_name = {row["namespace"]: row for row in carried["batches"]}
    assert {name: row["origin"]["run_id"] for name, row in by_name.items()} == {"B1": source["run_root"].name, "B3": source["run_root"].name}  # the run a batch was first written in
    assert by_name["B3"]["origin"]["nonces"] == [nonce_digest(source["nonces"][2])]  # kept through a carry of a carry
    assert [by_name["B1"].get("kind"), by_name["B1"]["fresh"]] == ["mixed", ["SREQ-0001"]]  # B1 of the repeat was mixed: its carried part is its second requirement, the model's
    assert len(by_name["B1"]["origin"]["labels"]) == 2 and len(by_name["B3"]["origin"]["labels"]) == 1  # B1: the session of the source and the one of the repeat
    _written_by_model(pack, root, attempt_id, _stages(root, attempt_id)["B1"], 1)
    _by_code(pack, root, repeated, _stages(root, attempt_id)["B3"])


def test_where_no_requirement_changed_the_code_writes_the_set_of_the_source(pack: Path, source: dict) -> None:
    root, attempt_id = _repeat(pack, source, _lines(), tail="\n")
    assert _plan_from(pack, root, source)[1]["result"]["carry"] == {"carried": True}
    stages = _stages(root, attempt_id)
    status = flows._status(pack, source["project"], root.name, "generator", "prepare")
    assert status["next"]["stage"] == stages["B1"] and "answer_slot" not in status, status
    last = [_by_code(pack, root, source, stage) for stage in stages.values()][-1]
    assert last["candidate"]["cases"] == 3
    assert journal_assembly(root, attempt_id)[0] == read_effective_canonical(source["run_root"], source["attempt_id"])["document"]
    state = derive_state(root)
    asked = next(row for row in state["events"] if row["event_type"] == "MODEL_REQUESTED" and row.get("stage_instance_id") == stages["B1"])
    request = read_model_request(root, attempt_id, stages["B1"], asked["artifact_digest"])
    assert request["model_id"] == "controller:carry" and "nonce_sha256" not in request
    assert request["input_digests"][-1] == publication_in(state, attempt_id, "carried-cases")["artifact_digest"]


def test_a_carried_batch_cut_after_its_request_is_answered_by_submit_not_by_the_slot(pack: Path, source: dict) -> None:
    root, attempt_id = _repeat(pack, source, _lines(), tail="\n")
    assert _plan_from(pack, root, source)[0] == 0
    stage = _stages(root, attempt_id)["B1"]
    stage_steps.request_batch(root, attempt_id, stage)  # a prepare cut between its request and its answer
    status = flows._status(pack, source["project"], root.name, "generator", "submit")
    assert status["next"]["stage"] == stage and "answer_slot" not in status, status
    assert _submit(pack, root, stage, str(stage_steps.slot(root, stage)), b"{}")["model_call"] is False


def test_a_changed_answer_of_a_carried_batch_assembles_nothing(pack: Path, source: dict) -> None:
    root, attempt_id = _repeat(pack, source, _lines(), tail="\n")
    assert _plan_from(pack, root, source)[0] == 0
    stages = _stages(root, attempt_id)
    stage_steps.request_batch(root, attempt_id, stages["B1"])
    fragment = carry.code_fragment(root, attempt_id, stages["B1"].partition(":")[2])[0]
    fragment["test_cases"][0]["title"] = "Другая проверка"
    publish_model_stage_artifact(root, attempt_id, stages["B1"], with_digest({key: value for key, value in fragment.items() if key != "digest"}))
    _by_code(pack, root, source, stages["B2"])
    code, refused = _prepare(pack, root, stages["B3"])
    assert code == 2 and refused["code"] == "MODEL_REUSE_MISMATCH", refused


def test_the_plan_of_a_repeat_writes_anew_only_what_changed(pack: Path, source: dict) -> None:
    root, attempt_id = _repeat(pack, source, _lines(2))
    code, planned = _plan_from(pack, root, source)
    assert code == 0 and planned["result"]["answered"] is True and planned["result"]["carry"]["carried"] is True, planned
    assert ("Кейсов переносится: 2 из 3; требований пишется заново: 1. Не идут — изменено или удалено требование кейса: 1."
            in planned["result"]["notes"]), planned["result"]["notes"]
    plan = published_plan_of(root, attempt_id)
    assert [(row["namespace"], row["owned_source_requirement_ids"]) for row in plan["batches"]] == [
        ("B1", ["SREQ-0001", "SREQ-0002"]), ("B3", ["SREQ-0003"])] and plan["order"] == "requirements"
    carried = read_attempt_receipt(root, attempt_id, "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]
    assert (carried["plan_digest"], carried["affected"], [row["namespace"] for row in carried["batches"]]) == (plan["digest"], ["SREQ-0002"], ["B1", "B3"])
    assert planned["result"]["requirements_file"].endswith("requirements.md"), planned  # a plan published without a submit says its scope there too


def _told(words: str) -> Any:
    def write(rows: list[dict]) -> list[str]:
        text = f"{words} {rows[1]['text']}"
        rows[1].update(text=text, provenance=[*rows[1]["provenance"], f"{ANSWERS}:1"], digest="sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest())
        return ["Ответ к REQ-2: в списке не больше 20 значений."]
    return write


def test_an_edit_beside_an_answered_requirement_writes_anew_only_the_edited_one(pack: Path, tmp_path: Path) -> None:
    """Live run 84 (27.12): the marking worded the same answer anew, and the whole set was written again."""
    first = flows._front(pack, tmp_path, "cases-only-v1", requirements=3, told=_told("В списке до 20 значений."))
    flows._cases_to_effective(pack, first)
    root, attempt_id = _repeat(pack, first, _lines(3), told=_told("Значений — до 20."))
    code, planned = _plan_from(pack, root, first)
    assert code == 0, planned
    recorded = read_attempt_receipt(root, attempt_id, "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]
    assert (recorded["affected"], recorded["changed"], recorded["answered"]) == (["SREQ-0003"], ["SREQ-0003"], ["SREQ-0002"])
    assert sorted(row["source_requirement_id"] for batch in recorded["batches"] for row in batch["requirements"]) == ["SREQ-0001", "SREQ-0002"]
    whole = [batch["batch_id"] for batch in published_plan_of(root, attempt_id)["batches"] if "SREQ-0003" not in batch["owned_source_requirement_ids"]]
    for batch in whole:  # the receipt is proved against the first run here
        _by_code(pack, root, first, f"tc-generator:{batch}")
    code, asked = _prepare(pack, root, *(stage for stage in _stages(root, attempt_id).values() if stage.removeprefix("tc-generator:") not in whole), "--model-id", "model-generator")
    assert whole and code == 0 and asked["result"]["nonce"], asked  # the edited requirement alone is asked of the model


def test_a_repeat_that_carries_nothing_asks_for_the_ordinary_plan_and_says_why(pack: Path, source: dict) -> None:
    root, attempt_id = _repeat(pack, source, _lines(2), title="Требования, редакция 2")
    code, said = _plan_from(pack, root, source)
    assert code == 0 and said["result"]["carry"] == {"carried": False, "reason": f"изменены строки вне требований: {DOCUMENT}. Ответ на вопрос аналитика ставьте в строку требования или сразу под ней: новый раздел без требований заставляет писать все кейсы заново"}, said
    assert said["result"]["answer_slot"] == str(root / "incoming" / "plan.json") and not _carries(root, attempt_id), said


def test_the_pause_of_the_scope_holds_a_repeat_too(pack: Path, source: dict) -> None:
    gap = f"REQ-2 сценарий ({DOCUMENT}:4) — нет наблюдаемого канала — блокирует проверку списка — как увидеть список?"
    root, attempt_id = _repeat(pack, source, _lines(2), warnings=(gap,))
    code, refused = _plan_from(pack, root, source)
    assert code == 2 and refused["code"] == "SCOPE_PENDING" and not _carries(root, attempt_id), refused
    assert "--reuse-from" not in flows._status(pack, source["project"], root.name, "scope_pause", "prepare", "human")["next_command"]


def _next_command(pack: Path, source: dict, root: Path) -> str:
    return flows._status(pack, source["project"], root.name, "generator", "prepare")["next_command"]


def test_after_the_marking_next_names_a_run_to_carry_from(pack: Path, source: dict) -> None:
    root = _repeat(pack, source, _lines(2))[0]
    command = _next_command(pack, source, root)
    code, planned = _prepare(pack, root, "plan", "--reuse-from", command.rpartition(" --reuse-from ")[2])
    assert code == 0 and planned["result"]["carry"]["carried"] is True, (command, planned)


def test_next_names_the_ordinary_plan_where_no_run_gives_a_carry(pack: Path, source: dict) -> None:
    root = _repeat(pack, source, _lines(2), title="Требования, редакция 3")[0]
    command = _next_command(pack, source, root)
    assert "--reuse-from" not in command, command


def test_next_says_why_the_plan_is_written_anew_where_the_groups_do_not_carry(pack: Path, alone: dict) -> None:
    root = _repeat(pack, alone, _lines(1, 2))[0]
    status = flows._status(pack, alone["project"], root.name, "generator", "prepare")
    assert "--reuse-from" not in status["next_command"]
    assert status["carry_reason"] == "изменены требования REQ-1, REQ-2 — больше половины набора"


def test_next_says_nothing_of_the_carry_where_the_plan_carries(pack: Path, alone: dict) -> None:
    root = _repeat(pack, alone, _lines(2))[0]
    status = flows._status(pack, alone["project"], root.name, "generator", "prepare")
    assert " --reuse-from " in status["next_command"] and "carry_reason" not in status


def test_next_gives_the_other_reason_of_the_source_in_the_same_field(pack: Path, alone: dict) -> None:
    root = _repeat(pack, alone, _lines(2), title="Требования, редакция 4")[0]
    status = flows._status(pack, alone["project"], root.name, "generator", "prepare")
    assert status["carry_reason"] == f"изменены строки вне требований: {DOCUMENT}. Ответ на вопрос аналитика ставьте в строку требования или сразу под ней: новый раздел без требований заставляет писать все кейсы заново", status


def test_the_first_report_warns_where_the_marking_retold_the_document_and_the_report_of_a_repeat_does_not(source: dict, repeated: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(carry, "paraphrase_counts", lambda root, attempt_id, state: {"verbatim": 1, "total": 4})
    document = source["project"] / DOCUMENT  # a report reads the document as the run read it: later tests changed it
    document.write_text("# Требования\n\n" + "\n".join(_lines()) + "\n", encoding="utf-8")
    first = run_report.build_report(source["project"], source["run_root"].name)[0]
    document.write_text("# Требования\n\n" + "\n".join(_lines(2)) + "\n", encoding="utf-8")
    again = run_report.build_report(repeated["project"], repeated["run_root"].name)[0]
    assert "CV_PARAPHRASED" in first["warnings"] and first["paraphrase"] == {"verbatim": 1, "total": 4}
    assert "CV_PARAPHRASED" not in again["warnings"] and "paraphrase" not in again
    assert any(row.startswith("- После правки документа большую часть кейсов придётся писать заново: дословно в документе стоят 1 из 4 требований") for row in run_report.render_markdown(first).splitlines())


def test_the_report_of_a_repeat_says_what_was_carried(source: dict, repeated: dict) -> None:
    (source["project"] / DOCUMENT).write_text("\n".join(["# Требования", "", *_lines(2), ""]), encoding="utf-8")  # as the repeat read it: later tests changed it
    report = run_report.build_report(repeated["project"], repeated["run_root"].name)[0]
    line = (f"- Перенесено без переписывания: 2 из 3 кейсов — их требования и строки документов, по которым написаны проверки, не изменились (прогон {source['run_root'].name[:8]}, "
            "генератор — model-generator). Написано заново: 1. Ревью — всего набора.")
    lines = _report_lines(repeated["project"], repeated["run_root"].name)
    assert line in lines
    published = repeated["run_root"] / "published"
    full, new = (next(published.glob(pattern)).name for pattern in ("*.zephyr-scale.csv", "*.zephyr-scale.новые-*.csv"))
    earlier = next((source["run_root"] / "published").glob("*.html")).name  # the document of cases of the earlier run: the numbers «прошлого набора» are its numbers
    time = next(index for index, row in enumerate(lines) if row.startswith("Время: "))
    assert lines.index("## Итог") < lines.index("## Что делать в Zephyr") < lines.index("## Подробнее о повторе") < lines.index("## О прогоне") < time < lines.index("- Профиль: Только кейсы")  # the thing to do first, the story after, the facts of the run last: «Гарантия» and «Время» are under «О прогоне»
    before = next((source["run_root"] / "published").glob("*.zephyr-scale.csv")).name  # the CSV of the earlier run is named as the new one: the sets are told apart by their runs
    of = source["run_root"].name[:8]
    assert before == full and f"| А. По прогону {_earlier(source).replace(', ', ' от ')} (весь файл или только новые) | 1 кейс | новые: 1 |" in lines, lines
    assert f"| Б. По другому прогону или не помните | все 3 кейса прогона {of} | весь файл: 3 |" in lines, lines
    assert "- «Проверка» (прежний ТК-2)" in lines and "Остальные 2 прежних кейса не трогайте." in lines, lines
    assert f"2. **Загрузите** `{new}` — только новые, 1 кейс." in lines, lines
    assert f"- Номера прежних кейсов — по `.pilot-runs/{source['run_root'].name}/published/{earlier}`." in lines, lines
    assert [row for row in lines if "с удалённым пропадёт история запусков" in row], lines
    assert "- Написано заново: ТК-2 «Проверка» (1). Изменены требования: REQ-2." in lines  # the number of the document of cases, the number of the requirement in its document
    assert lines[lines.index("## Что делать в Zephyr"):].index("- Нужно сохранить прежние ключи Zephyr — повторяйте по выгрузке (--cases).") < lines.index("## Подробнее о повторе")
    assert not [row for row in lines if row.startswith(("- CSV — весь набор", "- Переписаны кейсы требований"))]
    assert "TC-B" not in "\n".join(lines) and report["carried_cases"]["anew"] == ["TC-B1-0002"]  # the ids of the package stay in the record, not in the text for the person
    changed = report["carried_cases"]  # the record keeps the ids of the requirements beside their names: the report says them by the number of the page
    assert changed["changed_ids"] and set(changed["changed_ids"]) <= set(changed["affected"]) and len(changed["changed_ids"]) == len(changed["changed"])
    assert not [row for row in lines if row.startswith("- Повтор: из прогона")]  # the run carries by groups: the line above says it


def _hidden(*paths: Path) -> Any:
    """The files *paths* are not in their folder while the block runs: the report says only what lies there."""
    class Hidden:
        def __enter__(self) -> None:
            for path in paths:
                path.rename(path.with_name(path.name + ".hidden"))

        def __exit__(self, *_exc: object) -> None:
            for path in paths:
                path.with_name(path.name + ".hidden").rename(path)

    return Hidden()


def test_a_file_of_the_earlier_set_that_is_not_in_its_folder_is_not_named(source: dict, repeated: dict) -> None:
    (source["project"] / DOCUMENT).write_text("\n".join(["# Требования", "", *_lines(2), ""]), encoding="utf-8")
    earlier = [*(source["run_root"] / "published").glob("*.html"), *(source["run_root"] / "published").glob("*.md"), *(source["run_root"] / "published").glob("*.zephyr-scale.csv")]
    with _hidden(*earlier):
        lines = _report_lines(repeated["project"], repeated["run_root"].name)
    assert f"| А. По прогону {_earlier(source).replace(', ', ' от ')} (весь файл или только новые) | 1 кейс | новые: 1 |" in lines, lines
    assert "- «Проверка» (прежний ТК-2)" in lines and not [row for row in lines if f".pilot-runs/{source['run_root'].name}" in row], lines
    assert f"- Номера прежних кейсов — по документу кейсов прогона {source['run_root'].name[:8]}." in lines, lines


def test_without_the_csv_of_the_set_the_report_does_not_send_to_zephyr(source: dict, repeated: dict) -> None:
    (source["project"] / DOCUMENT).write_text("\n".join(["# Требования", "", *_lines(2), ""]), encoding="utf-8")
    with _hidden(*(repeated["run_root"] / "published").glob("*.zephyr-scale*.csv")):
        lines = _report_lines(repeated["project"], repeated["run_root"].name)
    assert "## Что делать в Zephyr" not in lines and not [row for row in lines if "грузите" in row]


def test_the_second_file_holds_what_was_written_anew_and_finish_sends_to_the_report(pack: Path, source: dict) -> None:
    root, attempt_id = _answered(pack, source)
    _accepted_by_review(pack, root, attempt_id)
    published = root / "published"
    full, new = (next(published.glob(pattern)) for pattern in ("*.zephyr-scale.csv", "*.zephyr-scale.новые-*.csv"))
    rows, only = (list(csv.reader(io.StringIO(path.read_bytes().decode("utf-8-sig")))) for path in (full, new))
    title = next(case["title"] for case in read_effective_canonical(root, attempt_id)["document"]["test_cases"] if case["case_id"] == "TC-B1-0002")
    assert new.name.endswith(".новые-1.csv") and [row[1] for row in only[1:] if row[1]] == [title] and title in [row[1] for row in rows]  # the head and the one case written anew
    _code, finished = flows._cli(pack, "tools.run_pipeline", "finish", "--project", str(source["project"]), "--run", root.name)  # the exit code of a run of cases is not zero: nothing is verified by execution
    rows = finished["human_summary"].splitlines()
    of = source["run_root"].name[:8]
    assert rows[2:4] == [f"- по прогону {of}: убрать в архив 1, загрузить новые 1;", f"- по другому или не помните: убрать в архив все 3 кейса прогона {of}, загрузить весь файл (3);"], finished
    assert "Названия кейсов и что проверить — в отчёте, раздел «Что делать в Zephyr»." in finished["human_summary"], finished  # the chat names no file: the report does
    assert rows[0] == "Кейсы приняты (3 из 3)." and rows[-1].endswith(
        f"{NO_FIELDS} {THREE_STEPS} Перед загрузкой просмотрите кейсы: ревьюер не проверялся нарочно подложенными ошибками."), finished  # no template: the fields of both files are empty


# the document gives no numbers: a requirement is its words, and an edited one has no name in common with the one it was
PLAIN = [word + " " + "Пользователь видит список значений. " * 60 for word in ("Черновик.", "Лента.", "Комментарий.")]


@pytest.fixture(scope="module")
def plain(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """``source`` with no number on a requirement."""
    run = flows._front(pack, tmp_path_factory.mktemp("carry-plain"), "cases-only-v1", requirements=3, lines=PLAIN)
    flows._cases_to_effective(pack, run)
    return run


def test_the_case_of_an_edited_requirement_without_a_number_written_under_another_title_is_checked_against_it(pack: Path, plain: dict) -> None:
    root, attempt_id = _repeat(pack, plain, [PLAIN[0], PLAIN[1].replace("список", "пустой список"), PLAIN[2]])
    assert _plan_from(pack, root, plain)[0] == 0
    stages = _stages(root, attempt_id)
    _written_by_model(pack, root, attempt_id, stages["B1"], 2, title="Другая проверка")
    _by_code(pack, root, plain, stages["B3"])
    _accepted_by_review(pack, root, attempt_id)
    lines = _report_lines(plain["project"], root.name)
    start = next(at for at, row in enumerate(lines) if row.startswith("### А."))  # the steps of the person who loaded the run the cases came from
    steps = lines[start:next(at for at in range(start + 1, len(lines)) if lines[at].startswith("### "))]
    assert "Новые по нему в файле: «Другая проверка»." in steps and [row for row in steps if "Проверьте" in row] and [row for row in steps if "(прежний ТК-2)" in row], steps
    assert not [row for row in steps if "не написан заново" in row or "Вместо" in row], steps


def test_a_repeat_that_drops_a_requirement_says_what_changed_and_how_to_load_the_csv(pack: Path, source: dict) -> None:
    """A removed requirement writes nothing anew, and the set of Zephyr keeps its cases: the report says so as it does where cases are written."""
    root, attempt_id = _repeat(pack, source, _lines()[:2])
    assert _plan_from(pack, root, source)[0] == 0
    for stage in _stages(root, attempt_id).values():
        _by_code(pack, root, source, stage)
    _accepted_by_review(pack, root, attempt_id)
    (source["project"] / DOCUMENT).write_text("\n".join(["# Требования", "", *_lines()[:2], ""]), encoding="utf-8")
    lines = _report_lines(source["project"], root.name)
    assert any(row.startswith("- Перенесено без переписывания: 2 из 2 кейсов") for row in lines)
    assert "- Написано заново: ничего. В этом наборе нет: REQ-3 (удалено из документа или не записано разметкой)." in lines, lines
    assert f"| А. По прогону {_earlier(source).replace(', ', ' от ')} (весь файл или только новые) | 1 кейс | ничего: новых кейсов нет |" in lines, lines
    assert "- «Проверка» (прежний ТК-3) — его требования в документе больше нет" in lines and "2. Загружать нечего: новых кейсов нет." in lines, lines
    assert not [row for row in lines if ".новые-" in row or "Оба файла" in row] and not list((root / "published").glob("*.новые-*"))  # nothing is new: no second file
    _code, finished = flows._cli(pack, "tools.run_pipeline", "finish", "--project", str(source["project"]), "--run", root.name)
    [row] = [row for row in finished["human_summary"].splitlines() if row.startswith(f"- по прогону {source['run_root'].name[:8]}: ")]
    assert "убрать в архив 1" in row and "загружать нечего" in row, finished


@pytest.mark.parametrize("edited", [(), (3,)], ids=["the line as it was", "the line edited"])
def test_a_requirement_the_marking_did_not_write_down_is_not_told_removed_and_its_case_is_checked(pack: Path, source: dict, edited: tuple[int, ...]) -> None:
    """The third requirement stands in the document — its words or, edited, its number — and the new marking names two: the carry counts it removed, the earlier case is not
    sent to the archive for that."""
    root, attempt_id = _repeat(pack, source, _lines()[:2], tail=_lines(*edited)[2] + "\n")
    assert _plan_from(pack, root, source)[0] == 0
    _written_by_model(pack, root, attempt_id, _stages(root, attempt_id)["B1"], 2, title="Другая проверка")  # the cases of the fixture have one title, and pairs go by it
    _accepted_by_review(pack, root, attempt_id)
    lines = _report_lines(source["project"], root.name)
    assert not [row for row in lines if "требования в документе больше нет" in row], lines
    assert bool([row for row in lines if "Изменилось требование REQ-3" in row]) is bool(edited), lines  # held by its number, its words gone: it is still told changed
    told = [at for at, row in enumerate(lines) if "Требования нет в этом наборе" in row]  # in the row of the run the cases came from and in the row of another one
    assert len(told) == 2 and all([row for row in lines[at:at + 8] if "(прежний ТК-3)" in row] for at in told), lines
    assert not [row for row in lines if "Уберите в архив все" in row], lines
    [anew] = [row for row in lines if row.startswith("- Написано заново: ")]
    assert "Удален" not in anew and "В этом наборе нет, хотя в документе есть: REQ-3" in anew, anew


def test_a_requirement_the_marking_wrote_in_other_words_is_not_told_changed_and_its_earlier_case_goes_for_the_new_one(pack: Path, source: dict) -> None:
    """The line of the third requirement is as it was, the new marking says it otherwise: a case written anew for it takes the place of the earlier one, or the two would lie in Zephyr."""
    root, attempt_id = _repeat(pack, source, _lines(), worded={3: "REQ-3 Список значений виден пользователю."})
    assert _plan_from(pack, root, source)[0] == 0
    stages = _stages(root, attempt_id)
    _by_code(pack, root, source, stages["B1"])
    plan = published_plan_of(root, attempt_id)
    assert [batch["owned_source_requirement_ids"] for batch in plan["batches"]] == [["SREQ-0001"], ["SREQ-0002", "SREQ-0003"]]
    code, asked = _prepare(pack, root, stages["B2"], "--model-id", "model-generator", "--invocation-id", f"generator-of-{root.name[:8]}")
    assert code == 0, asked
    fragment = batch_fragment(plan, read_context_selection(root, attempt_id, plan["batches"][1]["context_receipt_digest"]), 1)
    third = copy.deepcopy(fragment)
    third["requirements"][0].update(requirement_id="CREQ-B2-0003", display_order=100, text="Требование 0003")
    third["source_to_canonical_mappings"][0].update(source_requirement_id="SREQ-0003", canonical_requirement_ids=["CREQ-B2-0003"])
    third["test_cases"][0].update(case_id="TC-B2-0004", display_order=100, requirement_ids=["CREQ-B2-0003"], title="Другая проверка")
    for case, mark in ((fragment["test_cases"][0], "-2"), (third["test_cases"][0], "-3")):  # ids of steps and of what they expect are global, the carried cases hold the former
        for step in case["steps"]:
            step["step_id"] += mark
            for expectation in step["expectations"]:
                expectation["expectation_id"] += mark
    fragment["test_cases"][0].update(case_id="TC-B2-0003", title="Иная проверка")  # the ids before them are of the carried cases
    for key in ("requirements", "source_to_canonical_mappings", "test_cases"):
        fragment[key] += third[key]
    fragment["owned_source_requirement_ids"] = ["SREQ-0002", "SREQ-0003"]
    data = Path(flows._put(root / "tmp" / "fragment.json", with_digest({key: value for key, value in fragment.items() if key != "digest"}))).read_bytes()
    _submit(pack, root, stages["B2"], asked["result"]["answer_slot"], data)
    _accepted_by_review(pack, root, attempt_id)
    lines = _report_lines(source["project"], root.name)
    assert not [row for row in lines if row.startswith("**Изменил")], lines
    [told] = [at for at, row in enumerate(lines) if row.startswith("Требование REQ-3 в документе не менялось, но кейс по нему написан заново.")]
    assert lines[told].endswith("Прежний — в архив, вместо него в файле: «Другая проверка».") and "(прежний ТК-3)" in "".join(lines[told:told + 4]), lines


def test_a_repeat_that_changes_a_requirement_and_drops_its_neighbour_says_how_many_are_gone_at_least(pack: Path, source: dict) -> None:
    """The second requirement said otherwise and the third is gone: the package cannot tell which of the two the one new line stands for, so it says one is gone at least."""
    root, attempt_id = _repeat(pack, source, _lines(2)[:2])
    assert _plan_from(pack, root, source)[0] == 0
    stages = _stages(root, attempt_id)
    assert list(stages) == ["B1"], stages
    _written_by_model(pack, root, attempt_id, stages["B1"], 2)
    _accepted_by_review(pack, root, attempt_id)
    (source["project"] / DOCUMENT).write_text("\n".join(["# Требования", "", *_lines(2)[:2], ""]), encoding="utf-8")
    lines = run_report.render_markdown(run_report.build_report(source["project"], root.name)[0]).splitlines()
    assert any(row.startswith("- Написано заново: ТК-2 «Проверка» (1).") and row.endswith("В этом наборе нет не меньше 1 из: REQ-2, REQ-3 (удалены из документа или не записаны разметкой).") for row in lines), lines


def test_an_assembly_made_as_recorded_is_made_live_again_in_the_same_closure(pack: Path, source: dict) -> None:
    root, attempt_id = _all_carried(pack, source)
    (source["project"] / DOCUMENT).write_text("# Требования\n\n" + "\n".join(_lines(1)) + "\n", encoding="utf-8")
    with closure_cache():
        with as_recorded(root):
            journal_assembly(root, attempt_id)
        with pytest.raises(ValueError):
            journal_assembly(root, attempt_id)


def test_a_receipt_read_as_recorded_is_checked_live_again_in_the_same_closure(source: dict) -> None:
    root, attempt_id = source["run_root"], source["attempt_id"]
    kind = next(str(event["kind"]) for event in derive_state(root)["events"] if str(event.get("kind") or "").startswith("prior-capabilities-"))
    first = read_context_selection(root, attempt_id, published_plan_of(root, attempt_id)["batches"][0]["context_receipt_digest"], live=False)
    changed = source["project"] / first["files"][0]["project_path"]
    original = changed.read_bytes()
    changed.write_bytes(original + b"\n# changed\n")
    try:
        with closure_cache():
            with as_recorded(root):
                read_attempt_receipt(root, attempt_id, kind, "ARTIFACT_PUBLISHED")
            with pytest.raises(ValueError):
                read_attempt_receipt(root, attempt_id, kind, "ARTIFACT_PUBLISHED")
    finally:
        changed.write_bytes(original)


@pytest.fixture(scope="module")
def limited(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """``source`` in a project whose ``.skillsrc`` has no rework round and lets the first review take half of the set out: a review that sends a case back publishes the rest."""
    real, patch = flows._skillsrc, pytest.MonkeyPatch()

    def with_limits(project: Path, window: int | None) -> None:
        real(project, window)
        written = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
        (project / ".skillsrc").write_text(json.dumps({**written, "limits": {**written.get("limits", {}), "rework_rounds": 0, "review_reject_share": 50}}, ensure_ascii=False), encoding="utf-8")

    patch.setattr(flows, "_skillsrc", with_limits)
    try:
        run = flows._front(pack, tmp_path_factory.mktemp("carry-limited"), "cases-only-v1", requirements=3)
    finally:
        patch.undo()
    flows._cases_to_effective(pack, run)
    return run


def test_the_numbers_of_the_report_are_those_of_the_document_where_the_code_took_cases_out(pack: Path, limited: dict) -> None:
    """The first review sent a case back and nothing is reworked: the set is the rest, its document keeps the numbers of the set the reviewer read — so does the report."""
    root, attempt_id = _answered(pack, limited)  # B1 and B3 carried, the case of B4 written anew: ТК-1, ТК-2, ТК-3 to the reviewer
    code, opened = _prepare(pack, root, "tc-reviewer:canonical", "--invocation-id", "reviewer-subagent-1", "--fresh-context", "yes")
    assert code == 0, opened
    sent_back = Path(verdict_file({"run_root": root, "attempt_id": attempt_id, "tmp": root / "tmp"}, "ТРЕБУЕТ ДОРАБОТКИ")).read_bytes()  # the first case goes back
    assert _submit(pack, root, "tc-reviewer:canonical", opened["result"]["answer_slot"], sent_back)["status"] == "EFFECTIVE_SELECTED"
    (limited["project"] / DOCUMENT).write_text("\n".join(["# Требования", "", *_lines(2), ""]), encoding="utf-8")
    report = run_report.build_report(limited["project"], root.name)[0]
    document = next(path for path in (root / "published").glob("*.md") if "REJECTED-CASES" not in path.name).read_text(encoding="utf-8")  # beside the document lies the one of the rejected cases
    assert "## ТК-2. " in document and "## ТК-1. " not in document  # the document of the rest keeps ТК-2 and ТК-3
    assert "- Написано заново: ТК-2 «Проверка» (1)." in run_report.render_markdown(report)


# ---- an update of the package between the two runs ------------------------------------------------------------------------------------------

OTHER_VERSION = "Прежний набор сделан другой версией пакета; перенесённые из него кейсы ревьюер проверяет вместе с новыми."


@pytest.fixture(scope="module")
def updated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The package after an update: one file another, the manifest of it — so another fingerprint of the package."""
    found = copy_profile(tmp_path_factory.mktemp("carry-updated") / "pack", "cases-only")
    manifest = found / "release" / "manifest.json"
    value = json.loads(manifest.read_bytes())
    (found / "README.md").write_bytes((found / "README.md").read_bytes() + b"\n")
    value["registry"] = [{**row, "digest": pack_registry.digest_bytes((found / row["path"]).read_bytes())} for row in value["registry"] if (found / row["path"]).is_file()]
    value["skill_pack_digest"] = pack_registry.digest_bytes(pack_registry.canonical(value["registry"]))
    value["delivery_profiles"] = pack_registry.delivery_profiles(value["registry"])
    value["digest"] = pack_registry.manifest_digest(value)
    manifest.write_bytes(json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8"))
    return found


def test_after_an_update_of_the_package_the_report_and_finish_say_the_set_is_of_another_version(updated: Path, source: dict) -> None:
    root, attempt_id = _answered(updated, source)
    _accepted_by_review(updated, root, attempt_id)
    _code, finished = flows._cli(updated, "tools.run_pipeline", "finish", "--project", str(source["project"]), "--run", root.name)
    (source["project"] / DOCUMENT).write_text("\n".join(["# Требования", "", *_lines(2), ""]), encoding="utf-8")
    report = run_report.render_markdown(run_report.build_report(source["project"], root.name)[0]).splitlines()
    assert "- " + OTHER_VERSION in report and OTHER_VERSION in finished["human_summary"], finished


def test_a_repeat_of_the_same_package_says_no_word_of_a_version(repeated: dict) -> None:
    (repeated["project"] / DOCUMENT).write_text("\n".join(["# Требования", "", *_lines(2), ""]), encoding="utf-8")
    assert OTHER_VERSION not in run_report.render_markdown(run_report.build_report(repeated["project"], repeated["run_root"].name)[0])


# ---- a document under a new name (order of 27.12) -------------------------------------------------------------------------------------------

RENAMED = "docs/requirements-v2.md"


@pytest.fixture
def renamed(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """A project of its own, its accepted set, and then the document under a new name."""
    run = flows._front(pack, tmp_path_factory.mktemp("carry-renamed"), "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, run)
    (run["project"] / DOCUMENT).unlink()
    return run


def test_a_document_under_a_new_name_is_offered_and_every_case_is_carried(pack: Path, renamed: dict) -> None:
    root, attempt_id = _repeat(pack, renamed, _lines(), document=RENAMED)
    assert f"--reuse-from {renamed['run_root'].name}" in _next_command(pack, renamed, root)
    assert _plan_from(pack, root, renamed)[0] == 0
    for stage in _stages(root, attempt_id).values():
        _by_code(pack, root, renamed, stage)
    _accepted_by_review(pack, root, attempt_id)
    finished, _reported = (flows._cli(pack, "tools.run_pipeline", command, "--project", str(renamed["project"]), "--run", root.name)[1] for command in ("finish", "report"))
    report = (root / "report.md").read_text(encoding="utf-8")
    said = f"| А. По прогону {_earlier(renamed).replace(', ', ' от ')} (весь файл или только новые) | — | ничего: новых кейсов нет |"
    assert said in report.splitlines(), report
    assert "большинство требований там те же" not in report + finished["human_summary"]
    written = [root / "report.md", *(root / "published").glob("*.zephyr-scale*.csv"), *(root / "published").glob("*.md"), *(root / "published").glob("*.json")]
    assert not [path.name for path in written if DOCUMENT in path.read_text(encoding="utf-8-sig")]
    assert all(RENAMED in path.read_text(encoding="utf-8") for path in (root / "published").glob("*.json"))  # the cases name the file of now


def test_the_code_is_compared_under_a_new_name_of_the_document_too(pack: Path, renamed: dict) -> None:
    sample = renamed["project"] / "src" / "sample.py"
    sample.write_text(sample.read_text(encoding="utf-8") + "\nLIMIT = 20\n", encoding="utf-8")
    root = _repeat(pack, renamed, _lines(), document=RENAMED)[0]
    status = flows._status(pack, renamed["project"], root.name, "generator", "prepare")
    said = status["carry_reason"]
    assert "--reuse-from" not in status["next_command"] and "src/sample.py" in said and RENAMED not in said and DOCUMENT not in said, status


def test_the_reason_the_report_gives_for_carrying_nothing_is_that_of_the_plan_or_none(pack: Path, tmp_path: Path) -> None:
    """The report asks the search again after the plan. It reads what the two runs froze, so a file that came since changes nothing; a file the run froze that changed since
    leaves it without a word, never with another reason."""
    from tools.load_advice import not_carried_said

    run = flows._front(pack, tmp_path, "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, run)
    (run["project"] / "src" / "stray.py").write_text("STRAY = 1\n", encoding="utf-8")
    root, _attempt = _repeat(pack, run, _lines())
    reason = flows._cli(pack, "tools.run_pipeline", "status", "--project", str(run["project"]), "--run", root.name)[1]["carry_reason"].partition(": ")[2]  # as ``next`` said at the plan
    earlier = {run["run_root"].name}
    said = not_carried_said(run["project"], root, earlier)
    assert "src/stray.py" in reason and said and reason.rstrip(".").endswith(said[1]), (said, reason)
    (run["project"] / "tests" / "test_written_by_the_run.py").write_text("def test_new() -> None:\n    pass\n", encoding="utf-8")
    assert not_carried_said(run["project"], root, earlier) == said
    (run["project"] / DOCUMENT).write_text("# Требования\n\nREQ-1 Другое.\n", encoding="utf-8")
    assert not_carried_said(run["project"], root, earlier) is None


def test_the_first_file_of_answers_is_no_other_document(pack: Path, tmp_path: Path) -> None:
    first = flows._front(pack, tmp_path, "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, first)
    (first["project"] / ANSWERS).write_text("Ответ к REQ-2: в списке не больше 20 значений.\n", encoding="utf-8")
    root = _repeat(pack, first, _lines(), told=_told("В списке до 20 значений."))[0]
    assert f"--reuse-from {first['run_root'].name}" in _next_command(pack, first, root)
    said = _plan_from(pack, root, first)[1]["result"]["carry"]
    assert said["carried"] is True, said


def test_the_reason_names_the_run_it_is_of_where_the_newest_does_not_read(pack: Path, tmp_path: Path) -> None:
    from tools.load_advice import not_carried_said

    first = flows._front(pack, tmp_path, "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, first)
    newest, attempt = _all_carried(pack, first)
    _accepted_by_review(pack, newest, attempt)
    (newest / "events.jsonl").write_bytes(b"not a journal\n")
    (first["project"] / "src" / "stray.py").write_text("STRAY = 1\n", encoding="utf-8")
    root, _attempt = _repeat(pack, first, _lines())
    said = not_carried_said(first["project"], root, {first["run_root"].name, newest.name})
    assert said and said[0] == first["run_root"].name and "src/stray.py" in said[1], said
