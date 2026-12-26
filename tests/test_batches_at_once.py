"""v0.10, C26, step 3: the batches of the generator go in waves — the first batch alone, then the others at once (``status`` names them: ``ready``), as many as
``limits.parts_at_once`` allows (1 by default: one after another, the words of ``status`` and the bytes of the requests are the old ones); the batches are accepted in any
order and the set is the same bytes; it is assembled by the answer that completes it."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.helpers_canon import batch_fragment, batch_header, batch_plan, letter_digest, refresh_digest
from tests.helpers_run import ROOT, durable_status, generator_run, new_run, stage_call, step_events, write_slot
from tools import pilot_state, run_pipeline, step_limits
from tools.orchestrate_test_case_revision import journal_assembly
from tools.run_receipts import read_attempt_receipt


def _in_english(value: object) -> object:
    """The same fragment with no Russian letter in it."""
    if isinstance(value, str):
        return re.sub("[А-Яа-яЁё]", "x", value)
    if isinstance(value, list):
        return [_in_english(item) for item in value]
    if isinstance(value, dict):
        return {key: _in_english(item) for key, item in value.items()}
    return value


def build_run(tmp_path: Path, count: int = 4, limit: int | None = None, english: bool = False) -> dict:
    """A run with the marker, the header and a plan of *count* batches (a requirement each) and a fragment for each; no request of the generator yet.
    *limit*: ``limits.parts_at_once`` of the ``.skillsrc`` the run froze; *english*: no Russian letter in the document (the header, the requirements, the fragments)."""
    from tools.pilot_state import derive_state, publish_context_selection, publish_generator_input, publish_model_request, publish_model_stage_artifact
    from tools.project_inventory import read_execution_baseline, read_inventory_receipt, select_context_batches

    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    (project / "src" / "evidence.py").write_text("value = 1\n", encoding="utf-8")
    if limit is not None:
        (project / ".skillsrc").write_text(json.dumps({"project": {"name": "p", "language": "python"}, "limits": {"parts_at_once": limit}}), encoding="utf-8")
    run_root, attempt_id = new_run(project)
    attempt = next(row for row in derive_state(run_root)["attempts"] if row["attempt_id"] == attempt_id)
    baseline = read_execution_baseline(run_root.parent.parent, run_root, run_root / "baselines" / (attempt["baseline_digest"].removeprefix("sha256:") + ".json"))
    inventory = read_inventory_receipt(run_root.parent.parent, run_root, run_root / "inventories" / (baseline["inventory_digest"].removeprefix("sha256:") + ".json"))
    selected = select_context_batches(inventory, project, [next(item["opaque_id"] for item in inventory["files"] if item["project_path"] == "src/evidence.py")], byte_budget=4096)[0]["receipt"]
    context = publish_context_selection(run_root, attempt_id, selected)
    header = batch_header()
    if english:
        header["metadata"]["subject"]["name"] = "Payments"
    requirements = [{"source_requirement_id": f"SREQ-r{i}", "display_order": i, "text": f"Requirement {i}" if english else f"Требование {i}", "provenance": [f"source:r{i}"], "digest": letter_digest("abcdefghij"[i - 1])}
                    for i in range(1, count + 1)]
    plan = batch_plan(header, context, requirements)
    assert len(plan["batches"]) == count
    values = [batch_fragment(plan, context, index) for index in range(count)]
    if english:
        values = [_in_english(value) for value in values]
        for value in values:
            refresh_digest(value)
    marker = {"schema_version": "5.0.0", "stage": "context-marker", "warnings": [],
              "artifacts": {"analytics_documentation": {"requirements": [dict(row) for row in plan["source_requirements"]]}, "source_code_and_diff": {"sources": ["src/evidence.py — immutable test source"]}}}
    publish_model_request(run_root, attempt_id, "context-marker:baseline", model_id="model-context", invocation_id=f"context-{attempt_id}",
                          input_digests=[baseline["requirements"]["digest"], baseline["inventory_digest"], context["digest"]])
    publish_model_stage_artifact(run_root, attempt_id, "context-marker:baseline", marker)
    publish_generator_input(run_root, attempt_id, "header", header)
    publish_generator_input(run_root, attempt_id, "plan", plan)
    return {"root": run_root, "attempt_id": attempt_id, "project": project, "plan": plan, "context": context, "values": values,
            "stages": [f"tc-generator:{row['batch_id']}" for row in plan["batches"]]}


def _label(index: int) -> tuple[str, ...]:
    return ("--model-id", "model-1", "--invocation-id", f"batch-{index}")


def _prepare(capsys: pytest.CaptureFixture[str], run: dict, index: int) -> tuple[int, dict]:
    """The agent of one batch (numbered from 1): its own label."""
    return stage_call(capsys, "prepare", run["root"], run["stages"][index - 1], *_label(index))


def _go(capsys: pytest.CaptureFixture[str], run: dict, index: int, value: object | None = None) -> dict:
    """``prepare`` the batch, put its fragment in the slot, ``submit``; both must go."""
    code, said = _prepare(capsys, run, index)
    assert code == 0, json.dumps(said, ensure_ascii=False)[:1500]
    write_slot(run["root"], run["stages"][index - 1], run["values"][index - 1] if value is None else value)
    code, said = stage_call(capsys, "submit", run["root"], run["stages"][index - 1])
    assert code == 0, json.dumps(said, ensure_ascii=False)[:1500]
    return said["result"]


def _words(rows: list[dict]) -> list[tuple[str, str]]:
    return [(row["verb"], row["stage"]) for row in rows]


def _stage(run: dict, index: int) -> str:
    return run["stages"][index - 1]


def _set_of(run: dict) -> dict:
    """The set of the cases the journal gives: the bytes and the numbers of the cases."""
    candidate, receipt, _fragments = journal_assembly(run["root"], run["attempt_id"])
    return {"document": json.dumps(candidate, ensure_ascii=False, sort_keys=True), "numbers": [(case["case_id"], case["display_order"]) for case in candidate["test_cases"]],
            "document_digest": receipt["document_digest"]}


# ---- what status says ---------------------------------------------------------------------------------------------------------

def test_before_the_first_batch_is_answered_status_names_its_one_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = build_run(tmp_path, limit=3)
    assert _words(durable_status(run["root"])["ready"]) == [("prepare", _stage(run, 1))]
    assert _prepare(capsys, run, 1)[0] == 0
    assert _words(durable_status(run["root"])["ready"]) == [("submit", _stage(run, 1))]


def test_after_the_first_batch_status_names_the_others(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = build_run(tmp_path, limit=3)
    _go(capsys, run, 1)
    found = durable_status(run["root"])
    assert _words(found["ready"]) == [("prepare", _stage(run, 2)), ("prepare", _stage(run, 3)), ("prepare", _stage(run, 4))]
    assert found["next"] == {"verb": "prepare", "stage": _stage(run, 2)} and found["ready"][0]["next_command"] == found["next_command"]


def test_each_ready_batch_has_the_command_of_its_own_stage(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = build_run(tmp_path, limit=3)
    _go(capsys, run, 1)
    for index, row in enumerate(durable_status(run["root"])["ready"], start=2):
        assert " -m tools.api prepare --run-root " in row["next_command"] and row["next_command"].endswith(f' --stage "{_stage(run, index)}"')


def test_the_limit_caps_the_ready_batches(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = build_run(tmp_path, limit=2)
    _go(capsys, run, 1)
    assert _words(durable_status(run["root"])["ready"]) == [("prepare", _stage(run, 2)), ("prepare", _stage(run, 3))]


def test_a_batch_in_flight_comes_first_and_is_next(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = build_run(tmp_path, limit=3)
    _go(capsys, run, 1)
    assert _prepare(capsys, run, 3)[0] == 0
    found = durable_status(run["root"])
    assert _words(found["ready"]) == [("submit", _stage(run, 3)), ("prepare", _stage(run, 2)), ("prepare", _stage(run, 4))]
    assert found["next"] == {"verb": "submit", "stage": _stage(run, 3)}


def test_the_batch_left_alone_is_one_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = build_run(tmp_path, limit=3)
    for index in (1, 3, 2):
        _go(capsys, run, index)
    assert _words(durable_status(run["root"])["ready"]) == [("prepare", _stage(run, 4))]


def test_at_one_batch_there_is_no_ready_and_the_next_is_the_old_one(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = build_run(tmp_path)
    _go(capsys, run, 1)
    found = durable_status(run["root"])
    assert "ready" not in found and found["next"] == {"verb": "prepare", "stage": _stage(run, 2)}
    code, said = _prepare(capsys, run, 3)
    assert code != 0 and "STAGE_WAITS" in json.dumps(said, ensure_ascii=False) and _stage(run, 2) in json.dumps(said, ensure_ascii=False)


def test_no_batch_goes_before_the_first_is_answered(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = build_run(tmp_path, limit=3)
    for index in (2, 3):
        code, said = _prepare(capsys, run, index)
        assert code != 0 and "STAGE_WAITS" in json.dumps(said, ensure_ascii=False)


def test_a_later_batch_does_not_wait_for_the_one_before_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = build_run(tmp_path, limit=3)
    _go(capsys, run, 1)
    assert _prepare(capsys, run, 3)[0] == 0 and _prepare(capsys, run, 4)[0] == 0


def test_a_run_of_one_or_two_batches_never_reads_the_limit(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """The limit matters from the third batch on: a shorter run is the one it was, with no read of the file added."""
    run = build_run(tmp_path, count=2)

    def refuse(*_args, **_kwargs):
        raise AssertionError("the limit is read in a run of two batches")

    monkeypatch.setattr(step_limits, "parts_at_once", refuse)
    durable_status(run["root"])
    _go(capsys, run, 1)
    durable_status(run["root"])
    _go(capsys, run, 2)


# ---- the order of the answers changes nothing ---------------------------------------------------------------------------------

_REFERENCE: dict[str, dict] = {}


def _reference_set(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    """The set of the batches taken one after another (2, 3, 4), made once: the bytes of it do not depend on the run it was made in."""
    if "set" not in _REFERENCE:
        reference = build_run(tmp_path / "reference", limit=3)
        for index in (1, 2, 3, 4):
            _go(capsys, reference, index)
        _REFERENCE["set"] = _set_of(reference)
    return _REFERENCE["set"]


@pytest.mark.parametrize("order", [(3, 2, 4), (2, 4, 3), (4, 3, 2), (4, 2, 3)])
def test_the_set_is_the_same_whatever_the_order_the_batches_are_accepted(tmp_path: Path, capsys: pytest.CaptureFixture[str], order: tuple[int, ...]) -> None:
    reference = _reference_set(tmp_path, capsys)
    run = build_run(tmp_path / "waves", limit=3)
    _go(capsys, run, 1)
    for index in order:
        _go(capsys, run, index)
    found = _set_of(run)
    assert found == reference
    assert [number for number, _order in found["numbers"]] == sorted(number for number, _order in found["numbers"])  # the numbers go by the plan, not by the answers


@pytest.mark.parametrize("order", [(2, 3, 4), (4, 3, 2), (3, 4, 2)])
def test_the_set_is_the_same_when_every_batch_is_asked_before_any_is_answered(tmp_path: Path, capsys: pytest.CaptureFixture[str], order: tuple[int, ...]) -> None:
    """All three take the first batch alone: the requests differ from those of the batches in turn, the set does not."""
    reference = _reference_set(tmp_path, capsys)
    run = build_run(tmp_path / "waves", limit=3)
    _go(capsys, run, 1)
    for index in (2, 3, 4):
        assert _prepare(capsys, run, index)[0] == 0
        write_slot(run["root"], _stage(run, index), run["values"][index - 1])
    for index in order:
        assert stage_call(capsys, "submit", run["root"], _stage(run, index))[0] == 0
    assert _set_of(run) == reference


def test_only_the_answer_that_completes_the_set_gives_the_candidate(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = build_run(tmp_path, limit=3)
    _go(capsys, run, 1)
    results = {index: _go(capsys, run, index) for index in (4, 2, 3)}
    assert ["candidate" in results[index] for index in (4, 2, 3)] == [False, False, True]
    assert results[3]["candidate"]["cases"] == 4 and results[3]["candidate"]["document_digest"] == _set_of(run)["document_digest"]


def test_the_set_is_assembled_once_by_the_answer_that_completes_it(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import batch_assembly

    calls: list[int] = []
    real = batch_assembly.assemble_candidate.__wrapped__ if hasattr(batch_assembly.assemble_candidate, "__wrapped__") else batch_assembly.assemble_candidate
    monkeypatch.setattr(batch_assembly, "assemble_candidate", lambda header, plan, fragments, *own: (calls.append(len(fragments)), real(header, plan, fragments, *own))[1])
    run = build_run(tmp_path, limit=3)
    _go(capsys, run, 1)
    calls.clear()
    for index in (4, 2):
        _go(capsys, run, index)
    assert calls == []  # the set is not whole: no assembly yet
    _go(capsys, run, 3)
    assert calls and set(calls) == {4}


def test_a_refused_set_leaves_the_answer_that_completes_it_unwritten(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import batch_assembly

    run = build_run(tmp_path, limit=3)
    for index in (1, 4, 2):
        _go(capsys, run, index)
    assert _prepare(capsys, run, 3)[0] == 0
    write_slot(run["root"], _stage(run, 3), run["values"][2])
    real = batch_assembly.assemble_candidate
    monkeypatch.setattr(batch_assembly, "assemble_candidate", lambda *_args: (_ for _ in ()).throw(batch_assembly.BatchAssemblyError("BATCH_SEMANTIC_CONFLICT", "the set is not whole")))
    code, said = stage_call(capsys, "submit", run["root"], _stage(run, 3))
    assert code != 0 and "BATCH_SEMANTIC_CONFLICT" in json.dumps(said, ensure_ascii=False)
    assert f"MODEL_RESPONSE_RECEIVED:{_stage(run, 3)}" not in step_events(run["root"])
    monkeypatch.setattr(batch_assembly, "assemble_candidate", real)
    code, said = stage_call(capsys, "submit", run["root"], _stage(run, 3))  # the one retry is there
    assert code == 0 and said["result"]["candidate"]["cases"] == 4


def test_a_batch_that_failed_does_not_stop_the_others(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = build_run(tmp_path, limit=3)
    _go(capsys, run, 1)
    for index in (2, 3, 4):
        assert _prepare(capsys, run, index)[0] == 0
    write_slot(run["root"], _stage(run, 3), {"not": "a fragment"})
    assert stage_call(capsys, "submit", run["root"], _stage(run, 3))[0] != 0
    for index in (2, 4):
        write_slot(run["root"], _stage(run, index), run["values"][index - 1])
        assert stage_call(capsys, "submit", run["root"], _stage(run, index))[0] == 0
    assert _words(durable_status(run["root"])["ready"]) == [("submit", _stage(run, 3))]
    write_slot(run["root"], _stage(run, 3), run["values"][2])
    code, said = stage_call(capsys, "submit", run["root"], _stage(run, 3))
    assert code == 0 and said["result"]["candidate"]["cases"] == 4


# ---- the answers of the last batches at the same moment ---------------------------------------------------------------------

def test_the_answers_of_the_last_three_batches_at_the_same_moment_leave_a_whole_journal_and_one_assembly(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The risk of the step: each of the three decides «I am not the last» on the journal it read before the others wrote — and none assembles the set."""
    run = build_run(tmp_path, limit=3)
    _go(capsys, run, 1)
    for index in (2, 3, 4):
        assert _prepare(capsys, run, index)[0] == 0
        write_slot(run["root"], _stage(run, index), run["values"][index - 1])
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    calls = [subprocess.Popen([sys.executable, "-B", "-m", "tools.api", "submit", "--run-root", str(run["root"]), "--stage", _stage(run, index)], cwd=ROOT, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8") for index in (2, 3, 4)]
    answers = [(call.wait(timeout=180), json.loads(call.stdout.read() or "{}")) for call in calls]
    assert [code for code, _ in answers] == [0, 0, 0], answers
    assert sum("candidate" in out["result"] for _, out in answers) == 1  # one assembly, whichever answer was the last to be written
    events = step_events(run["root"])  # the journal reads back whole: no writer overtook another
    assert sum(event.startswith("MODEL_RESPONSE_RECEIVED:tc-generator:BATCH-") for event in events) == 4
    assert _set_of(run)["document_digest"] == next(out["result"]["candidate"]["document_digest"] for _, out in answers if "candidate" in out["result"])


# ---- the operations the later batches take -----------------------------------------------------------------------------------

def _receipt_of(run: dict, index: int) -> dict:
    """The receipt of the capabilities of the batches before the batch: what it took and from whom."""
    batch_id = run["plan"]["batches"][index - 1]["batch_id"]
    return json.loads(next((run["root"] / "receipts").glob(f"*.prior-capabilities-{batch_id}.json")).read_text(encoding="utf-8"))["prior_capabilities"]


def _value_in_turn(run: dict, index: int) -> dict:
    """What a run at one batch at a time gives the batch from the same journal: every earlier batch, no word of composition."""
    state = pilot_state.derive_state(run["root"])
    return dict(pilot_state._prior_capabilities_value(run["project"], run["root"], state, run["attempt_id"], run["plan"]["batches"][index - 1]["batch_id"], None))


def test_a_batch_asked_in_turn_in_waves_has_the_receipt_of_a_run_at_one_batch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The batches one after another at limit 3: batch 3 sees the operations of batch 2, the receipt is byte for byte the one of limit 1 (no word of composition)."""
    run = build_run(tmp_path, limit=3)
    _declare(run, 1, _capability("open"))
    _declare(run, 2, _capability("close"))
    for index in (1, 2):
        _go(capsys, run, index)
    assert _prepare(capsys, run, 3)[0] == 0
    prior = _receipt_of(run, 3)
    assert [item["capability_id"] for item in prior["operation_capabilities"]] == ["CAP-close", "CAP-open"] and "composition" not in prior
    assert json.dumps(prior, sort_keys=True) == json.dumps(_value_in_turn(run, 3), sort_keys=True)


def test_the_fourth_batch_asked_in_turn_in_waves_has_the_receipt_of_a_run_at_one_batch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = build_run(tmp_path, limit=3)
    for index in (1, 2, 3):
        _go(capsys, run, index)
    assert _prepare(capsys, run, 4)[0] == 0
    prior = _receipt_of(run, 4)
    assert [row["batch_id"] for row in prior["fragment_digests"]] == [row["batch_id"] for row in run["plan"]["batches"][:3]] and "composition" not in prior
    assert json.dumps(prior, sort_keys=True) == json.dumps(_value_in_turn(run, 4), sort_keys=True)


def _wave_of_four(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    """Batches 1 and 2 accepted, 3 asked and not answered, 4 asked after it; each declares an operation of its own."""
    run = build_run(tmp_path, limit=3)
    for index, action in enumerate(("open", "close", "copy", "move"), start=1):
        _declare(run, index, _capability(action))
    for index in (1, 2):
        _go(capsys, run, index)
    assert _prepare(capsys, run, 3)[0] == 0 and _prepare(capsys, run, 4)[0] == 0
    return run


def test_a_batch_of_a_wave_takes_the_batches_accepted_by_its_request_and_the_receipt_says_which(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = _wave_of_four(tmp_path, capsys)
    prior = _receipt_of(run, 4)
    assert [row["batch_id"] for row in prior["fragment_digests"]] == [row["batch_id"] for row in run["plan"]["batches"][:2]] and prior["composition"] == "accepted"
    assert [item["capability_id"] for item in prior["operation_capabilities"]] == ["CAP-close", "CAP-open"]  # batch 3 is not accepted: its operation is not there


def test_a_batch_of_a_wave_asked_with_the_first_batch_accepted_only_takes_it_alone(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = build_run(tmp_path, limit=3)
    _go(capsys, run, 1)
    assert _prepare(capsys, run, 2)[0] == 0 and _prepare(capsys, run, 3)[0] == 0
    prior = _receipt_of(run, 3)
    assert [row["batch_id"] for row in prior["fragment_digests"]] == [run["plan"]["batches"][0]["batch_id"]] and prior["composition"] == "accepted"


def test_the_receipt_of_a_wave_batch_stands_when_the_batches_it_did_not_take_are_accepted_later(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The check and the repeat of ``prepare`` take what the receipt names, not what the journal has by now."""
    run = _wave_of_four(tmp_path, capsys)
    before = _receipt_of(run, 4)
    assert before["composition"] == "accepted" and len(before["fragment_digests"]) == 2
    write_slot(run["root"], _stage(run, 3), run["values"][2])
    assert stage_call(capsys, "submit", run["root"], _stage(run, 3))[0] == 0  # batch 3 is accepted now, the receipt of batch 4 does not name it
    assert read_attempt_receipt(run["root"], run["attempt_id"], f"prior-capabilities-{run['plan']['batches'][3]['batch_id']}", "ARTIFACT_PUBLISHED")["record"]["prior_capabilities"] == before
    assert _prepare(capsys, run, 4)[0] == 0 and _receipt_of(run, 4) == before
    write_slot(run["root"], _stage(run, 4), run["values"][3])
    code, said = stage_call(capsys, "submit", run["root"], _stage(run, 4))
    assert code == 0 and said["result"]["candidate"]["cases"] == 4


def _forged_prior(run: dict, index: int, named: tuple[int, ...], word: str | None = None) -> dict:
    """A value of the prior capabilities of batch *index* that names the batches *named* (their operations, their digests) and says *word* — sealed as the code seals it."""
    from tools.canonical_document import with_digest

    rows = [{"batch_id": run["plan"]["batches"][number - 1]["batch_id"], "digest": run["values"][number - 1]["digest"]} for number in named]
    capabilities = sorted((item for number in named for item in run["values"][number - 1]["operation_capabilities"]), key=lambda item: item["capability_id"])
    return with_digest({"schema_version": "1.0.0", "plan_digest": run["plan"]["digest"], "batch_id": run["plan"]["batches"][index - 1]["batch_id"],
                        "fragment_digests": rows, "operation_capabilities": capabilities, **({"composition": word} if word else {})})


def _publish_prior(run: dict, index: int, value: dict) -> None:
    pilot_state.publish_bound(run["root"], run["attempt_id"], f"prior-capabilities-{run['plan']['batches'][index - 1]['batch_id']}", {"prior_capabilities": value})


def _run_with_batches_1_2_and_4_accepted(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    run = build_run(tmp_path, limit=3)
    for index, action in enumerate(("open", "close", "copy", "move"), start=1):
        _declare(run, index, _capability(action))
    for index in (1, 2, 4):
        _go(capsys, run, index)
    return run


def test_the_receipt_of_every_earlier_batch_with_no_word_is_the_one_the_check_takes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The control of the four that follow: the same helper makes a value that the check accepts."""
    run = _run_with_batches_1_2_and_4_accepted(tmp_path, capsys)
    _publish_prior(run, 3, _forged_prior(run, 3, (1, 2)))


@pytest.mark.parametrize("named, word", [((1, 2, 4), None), ((2,), "accepted"), ((1, 2), "accepted"), ((1,), None), ((1,), "first")],
                         ids=["a later batch named", "no first batch", "the word on a whole set", "a part with no word", "a word nobody knows"])
def test_a_receipt_that_names_what_the_journal_does_not_give_for_it_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str], named: tuple[int, ...], word: str | None) -> None:
    run = _run_with_batches_1_2_and_4_accepted(tmp_path, capsys)
    with pytest.raises(ValueError):
        _publish_prior(run, 3, _forged_prior(run, 3, named, word))
def test_at_one_batch_the_capabilities_are_those_of_every_earlier_batch_and_the_receipt_has_no_new_word(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = build_run(tmp_path)
    for index in (1, 2):
        _go(capsys, run, index)
    assert _prepare(capsys, run, 3)[0] == 0
    prior = _receipt_of(run, 3)
    assert [row["batch_id"] for row in prior["fragment_digests"]] == [row["batch_id"] for row in run["plan"]["batches"][:2]] and "composition" not in prior


def test_at_one_batch_a_request_before_the_batch_before_it_is_answered_is_refused_by_name(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The limit still says how a batch is asked: at one batch the earlier batches are every one of them, in waves those accepted."""
    from tools import model_inputs

    run = build_run(tmp_path)
    _go(capsys, run, 1)
    state = pilot_state.derive_state(run["root"])
    with pytest.raises(ValueError, match="по очереди.*" + run["plan"]["batches"][1]["batch_id"]):
        model_inputs._prior_capabilities_value(run["project"], run["root"], state, run["attempt_id"], run["plan"]["batches"][2]["batch_id"], model_inputs.BY_LIMIT)


def test_the_second_batch_takes_the_first_one_in_either_way(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """For batch 2 the first batch is every earlier batch: the same set and the same words as in the line."""
    waves = build_run(tmp_path / "waves", limit=3)
    line = build_run(tmp_path / "line")
    for run in (waves, line):
        _declare(run, 1, _capability("open", "-a"))
        _go(capsys, run, 1)
        assert _prepare(capsys, run, 2)[0] == 0
    first, second = _receipt_of(waves, 2), _receipt_of(line, 2)
    assert len(first["fragment_digests"]) == 1 and "composition" not in first and "composition" not in second
    assert first["operation_capabilities"] == second["operation_capabilities"]


def test_a_limit_changed_after_the_request_does_not_break_the_run(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """The receipt says what it took; the check reads that, not the limit: a .skillsrc edited after the scan gives the defaults (``run_limits``) and the run goes on."""
    run = build_run(tmp_path, limit=3)
    _go(capsys, run, 1)
    assert _prepare(capsys, run, 2)[0] == 0 and _prepare(capsys, run, 3)[0] == 0 and _receipt_of(run, 3)["composition"] == "accepted"
    monkeypatch.setattr(pilot_state, "frozen_skillsrc_matches", lambda *_args: False)  # the file is no longer the one the run froze
    batch_id = run["plan"]["batches"][2]["batch_id"]  # the receipt is read afresh and still says what it took
    assert read_attempt_receipt(run["root"], run["attempt_id"], f"prior-capabilities-{batch_id}", "ARTIFACT_PUBLISHED")["record"]["prior_capabilities"]["composition"] == "accepted"
    for index in (2, 3):  # at limit 1 the third waits for the second: it is answered first, and the receipt of the third still names the first only
        write_slot(run["root"], _stage(run, index), run["values"][index - 1])
        code, said = stage_call(capsys, "submit", run["root"], _stage(run, index))
        assert code == 0, json.dumps(said, ensure_ascii=False)[:1500]
    assert _go(capsys, run, 4)["candidate"]["cases"] == 4


def _declare(run: dict, index: int, *capabilities: dict) -> None:
    """The capabilities batch *index* (from 1) declares in the fragment it will answer with."""
    run["values"][index - 1]["operation_capabilities"] = list(capabilities)
    refresh_digest(run["values"][index - 1])


def _capability(action: str, words: str = "") -> dict:
    """A capability described in its *words* (the provenance): the same action in other words is another set of bytes."""
    return {"capability_id": f"CAP-{action}", "adapter": "native", "action": action, "arguments": [], "results": [], "provenance": [f"source:cap{words}"]}


def _two_describe_the_same_capabilities(tmp_path: Path) -> dict:
    """Batches 2 and 3 declare the same two capabilities, each in its own words; the first and the fourth none."""
    run = build_run(tmp_path, limit=3)
    _declare(run, 1)
    _declare(run, 2, _capability("open", "-a"), _capability("close", "-a"))
    _declare(run, 3, _capability("open", "-b"), _capability("close", "-b"))
    _declare(run, 4)
    return run


def test_the_batch_accepted_second_that_differs_in_an_operation_is_refused_with_every_difference(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = _two_describe_the_same_capabilities(tmp_path)
    for index in (1, 3):  # the third is accepted before the second: its words win
        _go(capsys, run, index)
    assert _prepare(capsys, run, 2)[0] == 0
    write_slot(run["root"], _stage(run, 2), run["values"][1])
    code, said = stage_call(capsys, "submit", run["root"], _stage(run, 2))
    text = json.dumps(said, ensure_ascii=False)
    assert code != 0 and "BATCH_CAPABILITY_CONFLICT" in text and "CAP-open" in text and "CAP-close" in text  # both differences, one refusal
    assert f"MODEL_RESPONSE_RECEIVED:{_stage(run, 2)}" not in step_events(run["root"])


def test_the_refused_batch_is_taken_once_it_says_the_words_of_the_first_accepted(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = _two_describe_the_same_capabilities(tmp_path)
    for index in (1, 3):
        _go(capsys, run, index)
    run["values"][1]["operation_capabilities"] = json.loads(json.dumps(run["values"][2]["operation_capabilities"]))
    refresh_digest(run["values"][1])
    _go(capsys, run, 2)
    assert _go(capsys, run, 4)["candidate"]["cases"] == 4


def test_the_words_of_the_first_accepted_win_in_the_other_order_too(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = _two_describe_the_same_capabilities(tmp_path)
    for index in (1, 2):  # now the second is accepted first and the third is the one refused
        _go(capsys, run, index)
    assert _prepare(capsys, run, 3)[0] == 0
    write_slot(run["root"], _stage(run, 3), run["values"][2])
    code, said = stage_call(capsys, "submit", run["root"], _stage(run, 3))
    assert code != 0 and "BATCH_CAPABILITY_CONFLICT" in json.dumps(said, ensure_ascii=False)


def test_one_difference_in_an_operation_says_what_it_said_before(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """One refusal of a capability keeps its words — the batches one after another say the same as in v0.9."""
    run = build_run(tmp_path)
    _declare(run, 1, _capability("open", "-a"))
    _declare(run, 2, _capability("open", "-b"))
    _go(capsys, run, 1)
    assert _prepare(capsys, run, 2)[0] == 0
    write_slot(run["root"], _stage(run, 2), run["values"][1])
    code, said = stage_call(capsys, "submit", run["root"], _stage(run, 2))
    text = json.dumps(said, ensure_ascii=False)
    assert code != 0 and "capability CAP-open differs from capability CAP-open of another batch; take it verbatim from the prior capabilities input" in text and "CAP-close" not in text


def _earlier_of(run: dict, index: int) -> list[dict]:
    """The accepted fragments the journal gives as the earlier ones of batch *index*."""
    state = pilot_state.derive_state(run["root"])
    plan = pilot_state.generator_input(run["project"], run["root"], state, run["attempt_id"], "plan")
    return pilot_state.accepted_earlier_fragments(run["project"], run["root"], state, run["attempt_id"], plan, run["plan"]["batches"][index - 1]["batch_id"])


def test_at_one_batch_the_journal_wants_the_answer_of_every_earlier_batch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = build_run(tmp_path)
    _go(capsys, run, 1)
    with pytest.raises(ValueError, match="MODEL_INPUTS_MISMATCH.*по очереди.*" + run["plan"]["batches"][1]["batch_id"]):
        _earlier_of(run, 3)


def test_a_batch_in_waves_wants_the_first_answer_only_and_takes_the_later_ones_accepted_before_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = build_run(tmp_path, limit=3)
    _go(capsys, run, 1)
    assert _prepare(capsys, run, 3)[0] == 0
    assert [row["batch_id"] for row in _earlier_of(run, 3)] == [run["plan"]["batches"][0]["batch_id"]]
    _go(capsys, run, 4)
    assert [row["batch_id"] for row in _earlier_of(run, 3)] == [run["plan"]["batches"][0]["batch_id"], run["plan"]["batches"][3]["batch_id"]]


def test_the_rules_of_the_whole_document_are_checked_by_the_answer_that_completes_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A document with no Russian prose anywhere (ru-RU): no batch can say it alone — the answer that completes the set is refused, whichever batch it is."""
    run = build_run(tmp_path, limit=3, english=True)
    for index in (1, 4, 2):
        _go(capsys, run, index)
    assert _prepare(capsys, run, 3)[0] == 0
    write_slot(run["root"], _stage(run, 3), run["values"][2])
    code, said = stage_call(capsys, "submit", run["root"], _stage(run, 3))
    assert code != 0 and "SEMANTIC_RU_RU_HUMAN_FIELDS" in json.dumps(said, ensure_ascii=False) and "of the whole document" in json.dumps(said, ensure_ascii=False)


def test_a_journal_that_asked_a_batch_which_waits_is_one_line(monkeypatch: pytest.MonkeyPatch) -> None:
    """No command asks a batch that waits (``prepare`` refuses it); a journal that has one says its line only — the step ``next`` names, not the batch that may go."""
    from tools import stage_steps

    monkeypatch.setattr(stage_steps, "_at_once", lambda *_args: 3)
    parts = [{"stage": f"tc-generator:B{index}", "done": False, **({"waits": "x"} if index > 1 else {})} for index in (1, 2, 3, 4)]
    state = {"events": [{"attempt_id": "a", "stage_instance_id": "tc-generator:B3", "event_type": "MODEL_REQUESTED"}]}
    pending = [part for part in parts if not part["done"]]
    assert stage_steps._ready_batches(Path("."), state, "a", parts, pending, parts[2]) == [{"verb": "submit", "stage": "tc-generator:B3"}]


def test_the_answer_of_the_rework_is_no_batch_to_assemble(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The rework is answered after the set is whole: the check of the generator stands aside for a stage that is none of the batches of the plan."""
    from tools import stage_steps

    run = build_run(tmp_path)
    for index in (1, 2, 3, 4):
        _go(capsys, run, index)
    assert stage_steps._assemble(run["root"], "tc-generator:rework-1", {"status": "COMPLETE"}, False, None) is None


# ---- the limit is read once for a command -------------------------------------------------------------------------------------

def _count_limit_reads(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """One entry for each read of ``limits.parts_at_once`` of the run (the read of the file is behind it)."""
    reads: list[int] = []
    real = step_limits.parts_at_once

    def counting(*args, **kwargs):
        reads.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(step_limits, "parts_at_once", counting)
    return reads


def _status(capsys: pytest.CaptureFixture[str], run: dict) -> dict:
    """The command ``status`` itself (its own closure), not the function under it."""
    capsys.readouterr()
    assert run_pipeline.main(["status", "--project", str(run["root"].parents[1]), "--run", run["root"].name]) == 0
    return json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("limit", [1, 3])
def test_status_of_a_run_of_four_batches_reads_the_limit_once(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, limit: int) -> None:
    """Whatever the limit: the steps of the generator and the line ``ready`` take the number from one read."""
    run = build_run(tmp_path, limit=limit)
    reads = _count_limit_reads(monkeypatch)
    seen = []
    for index in (None, 1, 2):  # no batch answered, the first, the first two
        if index:
            _go(capsys, run, index)
        reads.clear()
        _status(capsys, run)
        seen.append(len(reads))
    assert max(seen) <= 1, seen


@pytest.mark.parametrize("limit", [1, 3])
def test_a_batch_command_reads_the_limit_once(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, limit: int) -> None:
    """``prepare`` and ``submit`` of each batch (their next step too): the request takes the number of the steps, not a read of its own."""
    run = build_run(tmp_path, limit=limit)
    reads = _count_limit_reads(monkeypatch)
    seen = []
    for index in (1, 2, 3, 4):
        for verb in ("prepare", "submit"):
            if verb == "submit":
                write_slot(run["root"], _stage(run, index), run["values"][index - 1])
            reads.clear()
            assert stage_call(capsys, verb, run["root"], _stage(run, index), *(_label(index) if verb == "prepare" else ()))[0] == 0
            seen.append((verb, index, len(reads)))
    assert max(count for _verb, _index, count in seen) <= 1, seen


def test_every_batch_answered_status_names_no_ready_batch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Nothing is left to go: ``ready`` does not repeat the last batch of the plan (in waves it is not the one that completed the set); the generator's own step is the submit ``next`` says."""
    from tools import stage_steps

    run = build_run(tmp_path, limit=3)
    for index in (1, 2, 4, 3):
        _go(capsys, run, index)
    assert "ready" not in durable_status(run["root"])
    said = stage_steps.stage_status(run["root"], "tc-generator")
    assert "ready" not in said and said["next"] == {"verb": "submit", "stage": _stage(run, 4)}


def test_every_batch_and_the_rework_answered_status_names_no_ready_batch(monkeypatch: pytest.MonkeyPatch) -> None:
    """The set is whole and the rework is answered: the line of the rework is the step ``next`` names, ``ready`` says nothing of it."""
    from tools import stage_steps

    monkeypatch.setattr(stage_steps, "_at_once", lambda *_args: 3)
    parts = [{"stage": stage, "done": True} for stage in ("tc-generator:B1", "tc-generator:B2", "tc-generator:B3", "tc-generator:rework-1")]
    assert stage_steps._ready_batches(Path("."), {"events": []}, "a", parts, [], parts[-1]) is None


# ---- the words for the tester -------------------------------------------------------------------------------------------------

def _guide(name: str) -> str:
    return " ".join((ROOT / name).read_text(encoding="utf-8").split())


def test_usage_tells_the_key_its_range_its_default_and_how_to_turn_it_on() -> None:
    text = _guide("USAGE.md")
    assert "`limits.parts_at_once`, число от 1 до 10). Без ключа части разметки идут по пять разом, пачки генератора кейсов — по одной" in text and '"limits": {"parts_at_once": 5}' in text
    assert "возьмёт новый прогон — `scan --new-run`" in text and "Правка `.skillsrc` посреди прогона (любого ключа) его останавливает" in text


def test_usage_tells_what_the_waves_give_and_what_they_cost() -> None:
    text = _guide("USAGE.md")
    assert "генератор 36,5 \u2192 26,6 мин" in text and "прогон до принятого ревью 52,3 \u2192 43,2 мин" in text and "11 из 11" in text
    assert "позже принятая получает отказ со всеми расхождениями и один повтор" in text and "на документе в одну-две пачки ничего не меняется" in text


def test_how_to_use_says_the_run_stays_with_the_main_agent_when_the_batches_go_at_once() -> None:
    assert "основной агент отдаёт субагентам только части разметки и пачки кейсов — сам прогон остаётся за ним" in _guide("HOW-TO-USE.md")


def test_how_to_use_tells_how_to_turn_it_on_without_a_file_outside_the_delivery() -> None:  # release code review F5: USAGE.md is in no delivery
    text = _guide("HOW-TO-USE.md")
    assert '"limits": {"parts_at_once": 5}' in text and "USAGE.md" not in text


def test_the_schema_says_the_limit_holds_the_batches_of_the_generator() -> None:
    schema = json.loads((ROOT / "schemas" / "skillsrc.schema.json").read_text(encoding="utf-8"))
    assert "batches of the test-case generator" in schema["$defs"]["limits"]["properties"]["parts_at_once"]["description"]


def test_the_sample_generator_run_of_two_batches_goes_as_it_went(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The two batches of the plain fixture one after another: the second's request holds both the first's capabilities, no word of waves."""
    run = generator_run(tmp_path)
    for index in (0, 1):
        assert stage_call(capsys, "prepare", run["root"], run["stages"][index])[0] == 0
        write_slot(run["root"], run["stages"][index], run["values"][index])
        assert stage_call(capsys, "submit", run["root"], run["stages"][index])[0] == 0
    assert "ready" not in durable_status(run["root"]) and pilot_state.derive_state(run["root"])["events"]
