"""v0.10, C26, step 2: the parts of the marker go at once — ``status`` names every part that may go now (``ready``), as many as ``limits.parts_at_once`` allows
(v0.11: five by default for the parts of the marker, one for the batches of the generator; at 1 no ``ready``, the words of ``status`` are the old ones); the parts are accepted in any order and the merge is the same bytes."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.helpers_run import ROOT, durable_status, marker_answer, parts_run, publish_part, publish_requirements, shared_parts_run, stage_call, step_events, write_slot
from tools import context_marker_parts, pilot_state, run_journal, run_lock, step_limits
from tools.context_marker_parts import _ready
from tools.fixes import FIXES
from tools.skillsrc_manifest import SkillsrcError, parse_skillsrc_bytes
from tools.stage_steps import stage_status

REQUIREMENTS = "context-marker:requirements"


def _part(index: int) -> str:
    return f"context-marker:batch-{index:03d}"


@pytest.fixture(autouse=True)
def _one_receipt_a_part(monkeypatch: pytest.MonkeyPatch) -> None:
    """With no model window a part holds one receipt: three files, three parts."""
    monkeypatch.setattr(step_limits, "DEFAULT_WINDOW", 0)


def _at_once(monkeypatch: pytest.MonkeyPatch, count: int) -> None:
    """The limit as the run froze it (the live .skillsrc of the run is the frozen one)."""
    monkeypatch.setattr(step_limits, "_live_limits", lambda _project: {"parts_at_once": count})
    monkeypatch.setattr(pilot_state, "frozen_skillsrc_matches", lambda *_args: True)


def _answered_requirements(tmp_path: Path) -> Path:
    root, attempt_id, baseline, _receipts = shared_parts_run(tmp_path)
    publish_requirements(root, attempt_id, baseline)
    return root


def _answer(index: int) -> dict:
    return marker_answer([f"src/part{index - 1}.py — наблюдение части {index}"], [f"часть {index} — код для SREQ-x не найден"])


def _go(capsys: pytest.CaptureFixture[str], root: Path, index: int, value: object | None = None) -> tuple[int, dict]:
    """The agent of one part: its own label, its answer in the slot, ``submit``."""
    assert stage_call(capsys, "prepare", root, _part(index), "--model-id", "model-1", "--invocation-id", f"part-{index}")[0] == 0
    write_slot(root, _part(index), _answer(index) if value is None else value)
    return stage_call(capsys, "submit", root, _part(index))


def _words(rows: list[dict]) -> list[tuple[str, str]]:
    return [(row["verb"], row["stage"]) for row in rows]


def test_status_names_every_part_that_may_go_now(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _answered_requirements(tmp_path)
    _at_once(monkeypatch, 3)
    found = durable_status(root)
    assert _words(found["ready"]) == [("prepare", _part(1)), ("prepare", _part(2)), ("prepare", _part(3))]
    assert found["next"] == {"verb": "prepare", "stage": _part(1)} and found["ready"][0]["next_command"] == found["next_command"]


def test_each_ready_part_has_the_command_of_its_own_stage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _answered_requirements(tmp_path)
    _at_once(monkeypatch, 3)
    for index, row in enumerate(durable_status(root)["ready"], start=1):
        assert " -m tools.api prepare --run-root " in row["next_command"] and row["next_command"].endswith(f' --stage "{_part(index)}"')


def test_the_limit_caps_the_ready_parts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _answered_requirements(tmp_path)
    _at_once(monkeypatch, 2)
    assert _words(durable_status(root)["ready"]) == [("prepare", _part(1)), ("prepare", _part(2))]


def test_a_part_in_flight_comes_first_and_is_next(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _answered_requirements(tmp_path)
    _at_once(monkeypatch, 3)
    assert stage_call(capsys, "prepare", root, _part(2), "--model-id", "model-1", "--invocation-id", "part-2")[0] == 0
    found = durable_status(root)
    assert found["next"] == {"verb": "submit", "stage": _part(2)}
    assert _words(found["ready"]) == [("submit", _part(2)), ("prepare", _part(1)), ("prepare", _part(3))]


def test_a_part_in_flight_keeps_its_place_under_the_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _answered_requirements(tmp_path)
    _at_once(monkeypatch, 2)
    assert stage_call(capsys, "prepare", root, _part(3), "--model-id", "model-1", "--invocation-id", "part-3")[0] == 0
    assert _words(durable_status(root)["ready"]) == [("submit", _part(3)), ("prepare", _part(1))]


def test_the_parts_in_flight_take_the_places_before_a_part_to_begin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _answered_requirements(tmp_path)
    _at_once(monkeypatch, 2)
    for index in (2, 3):
        assert stage_call(capsys, "prepare", root, _part(index), "--model-id", "model-1", "--invocation-id", f"part-{index}")[0] == 0
    assert _words(durable_status(root)["ready"]) == [("submit", _part(2)), ("submit", _part(3))]


def test_the_requirements_step_is_the_work_of_the_lead(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its questions go to the person, and nothing goes beside it: no ``ready``, the command follows on."""
    root, *_ = shared_parts_run(tmp_path)
    _at_once(monkeypatch, 3)
    found = durable_status(root)
    assert "ready" not in found and found["next"] == {"verb": "prepare", "stage": REQUIREMENTS}


def test_every_part_answered_and_no_merge_the_step_is_that_one_submit_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A merge cut after the last answer: ``submit`` of a part repeats it — the one step, whatever the limit."""
    root, attempt_id, baseline, receipts = shared_parts_run(tmp_path)
    requirements = publish_requirements(root, attempt_id, baseline)
    for index, receipt in enumerate(receipts, start=1):
        publish_part(root, attempt_id, baseline, index, receipt, requirements, _answer(index))
    _at_once(monkeypatch, 3)
    found = durable_status(root)
    assert _words(found["ready"]) == [("submit", _part(3))] and found["next"] == {"verb": "submit", "stage": _part(3)}


def test_with_the_requirements_in_flight_no_part_is_ready(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, *_ = shared_parts_run(tmp_path)
    _at_once(monkeypatch, 3)
    assert stage_call(capsys, "prepare", root, REQUIREMENTS, "--model-id", "model-1", "--invocation-id", "req-1")[0] == 0
    assert "ready" not in durable_status(root)


def test_a_plan_where_the_requirements_step_and_a_part_wait_together_names_no_part() -> None:
    """The requirements step with no answer and a part asked: a journal no command makes, but one the plan may be asked of."""
    parts = [{"stage": REQUIREMENTS, "done": False}, {"stage": _part(1), "done": False, "waits": "ждёт ответа context-marker:requirements"},
             {"stage": _part(2), "done": False, "waits": "ждёт ответа context-marker:requirements"}]
    assert _ready(parts, {_part(1): "sha256:one", _part(2): "sha256:two"}, 3) == _ready(parts, {}, 3) == []


def test_the_answer_of_a_part_says_which_parts_are_ready(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _answered_requirements(tmp_path)
    _at_once(monkeypatch, 3)
    code, out = _go(capsys, root, 1)
    assert code == 0 and _words(out["result"]["ready"]) == [("prepare", _part(2)), ("prepare", _part(3))] and out["result"]["next"]["stage"] == _part(2)


def test_one_part_at_once_says_no_ready(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _answered_requirements(tmp_path)
    _at_once(monkeypatch, 1)
    plain = stage_status(root, "context-marker")
    assert set(plain) == {"next", "waiting_for", "budget", "answer_slot"}
    assert "ready" not in durable_status(root) and plain["next"] == {"verb": "prepare", "stage": _part(1)}


def test_the_parts_of_the_marker_go_at_once_with_no_key_in_the_settings(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The person's word of 15.12: up to ten subagents work.  The parts have nothing to agree on, the batches of the generator do (one operation in two wordings) and stay in turn."""
    root = _answered_requirements(tmp_path)
    found = durable_status(root)
    assert _words(found["ready"]) == [("prepare", _part(1)), ("prepare", _part(2)), ("prepare", _part(3))]
    code, out = _go(capsys, root, 1)
    assert code == 0 and _words(out["result"]["ready"]) == [("prepare", _part(2)), ("prepare", _part(3))]
    assert step_limits.parts_at_once(tmp_path) == 1


def _calls(monkeypatch: pytest.MonkeyPatch, module: object, name: str) -> list[int]:
    """Counts the calls of ``module.name``."""
    seen, real = [], getattr(module, name)
    monkeypatch.setattr(module, name, lambda *args, **kwargs: (seen.append(1), real(*args, **kwargs))[1])
    return seen


def test_a_command_reads_the_inventory_once_whatever_the_number_of_portions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """The run is locked while a command works: 38 readings of one inventory held the four other parts out for eight seconds each."""
    root = _answered_requirements(tmp_path)
    reads = _calls(monkeypatch, run_journal, "read_inventory_receipt")
    assert stage_call(capsys, "prepare", root, _part(1), "--model-id", "model-1", "--invocation-id", "part-1")[0] == 0
    assert len(reads) == 1


def test_the_commands_of_the_parts_do_not_plan_them_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _answered_requirements(tmp_path)
    for index in (1, 2, 3):
        assert stage_call(capsys, "prepare", root, _part(index), "--model-id", "model-1", "--invocation-id", f"part-{index}")[0] == 0
    plans = _calls(monkeypatch, context_marker_parts, "plan")
    found = durable_status(root)
    assert len(found["ready"]) == 3 and all(not row["next_command"].endswith(" --follow") for row in found["ready"])
    assert len(plans) == 1


def test_the_lock_waits_for_the_other_parts_and_its_refusal_does_not_forbid_them() -> None:
    """Ten parts of nine seconds, and less than the two minutes the hosts give a command."""
    assert 90 <= run_lock.WAIT_SECONDS <= 100
    assert "не запускай параллельно" not in FIXES["CONCURRENT_WRITER"] and "повтори ту же команду" in FIXES["CONCURRENT_WRITER"] and run_lock.LOOK_SECONDS <= 30
    assert "не запускайте параллельно" not in " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())


def test_one_part_alone_is_the_work_of_the_lead(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, attempt_id, baseline, _receipts = parts_run(tmp_path, files=1)
    monkeypatch.setattr(pilot_state, "openspec_marker_by_code", lambda _root: True)  # a run in parts whatever their number
    publish_requirements(root, attempt_id, baseline)
    found = durable_status(root)
    assert found["next"]["stage"] == _part(1) and "ready" not in found


def test_the_answer_of_a_part_has_no_ready_with_one_part_at_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _answered_requirements(tmp_path)
    _at_once(monkeypatch, 1)
    code, out = _go(capsys, root, 1)
    assert code == 0 and "ready" not in out["result"] and out["result"]["next"]["stage"] == _part(2)


@pytest.mark.parametrize("order", [(2, 1, 3), (3, 2, 1), (2, 3, 1)])
def test_parts_accepted_in_another_order_merge_to_the_same_bytes(tmp_path: Path, capsys: pytest.CaptureFixture[str], order: tuple[int, ...]) -> None:
    merged = {}
    for name, turn in (("in-turn", (1, 2, 3)), ("shuffled", order)):
        folder = tmp_path / name
        folder.mkdir()
        root, attempt_id, baseline, _receipts = parts_run(folder)
        publish_requirements(root, attempt_id, baseline)
        for index in turn:
            code, out = _go(capsys, root, index)
            assert code == 0 and ("merged" in out["result"]) == (index == turn[-1])  # the merge is the step of the last answer, whichever part it is
        digest = out["result"]["merged"]["content_digest"]
        merged[name] = (digest, pilot_state.read_model_stage_artifact(root, attempt_id, "context-marker:baseline", digest)["artifact"])
    assert merged["in-turn"][0] == merged["shuffled"][0] and json.dumps(merged["in-turn"][1], sort_keys=True) == json.dumps(merged["shuffled"][1], sort_keys=True)


def test_a_part_that_fails_does_not_stop_the_others(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _answered_requirements(tmp_path)
    _at_once(monkeypatch, 3)
    assert stage_call(capsys, "prepare", root, _part(1), "--model-id", "model-1", "--invocation-id", "part-1")[0] == 0
    write_slot(root, _part(1), {"nothing": "of the schema"})
    assert stage_call(capsys, "submit", root, _part(1))[0] != 0
    assert [_go(capsys, root, index)[0] for index in (2, 3)] == [0, 0]
    assert _words(durable_status(root)["ready"]) == [("submit", _part(1))]
    write_slot(root, _part(1), _answer(1))
    code, out = stage_call(capsys, "submit", root, _part(1))
    assert code == 0 and "content_digest" in out["result"]["merged"]


def test_the_merge_waits_for_every_part(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _answered_requirements(tmp_path)
    _at_once(monkeypatch, 3)
    assert [("merged" in _go(capsys, root, index)[1]["result"]) for index in (3, 1)] == [False, False]
    assert _words(durable_status(root)["ready"]) == [("prepare", _part(2))]


def test_the_answers_of_every_part_at_the_same_moment_leave_a_whole_journal_and_one_merge(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _answered_requirements(tmp_path)
    for index in (1, 2, 3):
        assert stage_call(capsys, "prepare", root, _part(index), "--model-id", "model-1", "--invocation-id", f"part-{index}")[0] == 0
        write_slot(root, _part(index), _answer(index))
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    calls = [subprocess.Popen([sys.executable, "-B", "-m", "tools.api", "submit", "--run-root", str(root), "--stage", _part(index)], cwd=ROOT, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8") for index in (1, 2, 3)]
    answers = [(call.wait(timeout=120), json.loads(call.stdout.read() or "{}")) for call in calls]
    assert [code for code, _ in answers] == [0, 0, 0] and sum("merged" in out["result"] for _, out in answers) == 1
    events = step_events(root)  # the journal reads back whole: no writer overtook another
    assert [event for event in events if event.endswith(":context-marker:baseline")] == ["MODEL_REQUESTED:context-marker:baseline", "MODEL_RESPONSE_RECEIVED:context-marker:baseline"]
    assert sum(event.startswith("MODEL_RESPONSE_RECEIVED:context-marker:batch-") for event in events) == 3


def _skillsrc(limits: str) -> bytes:
    return ('{"project":{"name":"p","language":"python"},"limits":' + limits + "}").encode("utf-8")


@pytest.mark.parametrize("count", [1, 2, 3, 4, 10])
def test_one_to_ten_parts_at_once_are_taken(tmp_path: Path, count: int) -> None:
    (tmp_path / ".skillsrc").write_bytes(_skillsrc('{"parts_at_once":%d}' % count))
    assert step_limits.parts_at_once(tmp_path) == count


def test_no_key_is_one_batch_at_once(tmp_path: Path) -> None:
    assert step_limits.parts_at_once(tmp_path) == 1
    (tmp_path / ".skillsrc").write_bytes(_skillsrc('{"context_batch_bytes":1048576}'))
    assert step_limits.parts_at_once(tmp_path) == 1


@pytest.mark.parametrize("value", ["11", "100", "0", "-1"])
def test_more_than_ten_or_less_than_one_is_refused_with_the_key_the_range_and_a_fix(value: str) -> None:
    with pytest.raises(SkillsrcError) as caught:
        parse_skillsrc_bytes(_skillsrc('{"parts_at_once":%s}' % value))
    assert caught.value.code == "schema_invalid" and "limits.parts_at_once" in str(caught.value) and "1" in str(caught.value) and "10" in str(caught.value)
    assert "limits.parts_at_once" in caught.value.fix and value in caught.value.fix


@pytest.mark.parametrize("value", ["0", "11"])
def test_the_refusal_of_a_number_out_of_range_names_the_batches_of_the_generator_too(value: str) -> None:
    """The limit holds the batches of the generator beside the parts of the marker (C26 step 3): the words of the refusal say so."""
    with pytest.raises(SkillsrcError) as caught:
        parse_skillsrc_bytes(_skillsrc('{"parts_at_once":%s}' % value))
    assert "частей разметки и пачек генератора" in str(caught.value) and "без ключа — по пять частей и по одной пачке" in caught.value.fix


def test_a_part_count_that_is_not_a_whole_number_is_refused() -> None:
    for value in ("2.5", '"2"', "true"):
        with pytest.raises(SkillsrcError):
            parse_skillsrc_bytes(_skillsrc('{"parts_at_once":%s}' % value))


def test_the_schema_describes_the_key_and_its_default() -> None:
    schema = json.loads((ROOT / "schemas" / "skillsrc.schema.json").read_text(encoding="utf-8"))
    key = schema["$defs"]["limits"]["properties"]["parts_at_once"]
    assert key["type"] == "integer" and "default 5 for the parts of the marker, 1 for the batches" in key["description"] and "10" in key["description"]


def test_a_part_open_under_another_label_is_gone_on_with_by_its_prepare(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A new session after a cut: the part has a request and no answer.  ``next`` named a ``submit`` with nothing to submit."""
    root = _answered_requirements(tmp_path)
    assert stage_call(capsys, "prepare", root, _part(1), "--model-id", "model-1", "--invocation-id", "gone")[0] == 0
    code, out = stage_call(capsys, "prepare", root, _part(1), "--model-id", "model-1", "--invocation-id", "new")
    assert code != 0 and "STAGE_CLAIMED" in json.dumps(out) and " -m tools.api prepare " in out["next"] and "--invocation-id" not in out["next"], out
    assert stage_call(capsys, "prepare", root, _part(1))[0] == 0


def test_no_text_of_the_lead_forbids_what_another_asks_of_the_subagents() -> None:
    """Until 24.12 requests.md gave a subagent the review only, beside the words of SKILL.md that give it a part."""
    requests = (ROOT / "skills" / "orchestrate" / "references" / "requests.md").read_text(encoding="utf-8")
    skill = (ROOT / "skills" / "orchestrate" / "SKILL.md").read_text(encoding="utf-8")
    assert "a subagent gets only the review in a fresh context and the parts `status` names in `ready`" in requests
    assert "Do not open the files of a part yourself: go on by `status`." in skill and "a subagent that stopped — finish its part yourself" in skill
    assert "a part whose `answer_slot` has no file goes to a subagent anew: `prepare` of it without `--invocation-id`" in skill


def test_the_skill_says_how_to_run_the_ready_parts_and_what_to_do_without_subagents() -> None:
    text = (ROOT / "skills" / "orchestrate" / "SKILL.md").read_text(encoding="utf-8")
    marking = text.split("1. **Marking.**", 1)[1].split("2. **Pause.**", 1)[0]
    assert "`ready`" in marking and "`limits.parts_at_once`" in marking and "in turn" in marking and 4 <= len(marking.strip().splitlines()) <= 7

