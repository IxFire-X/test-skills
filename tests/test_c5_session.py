"""C5, the advice of a new session by a number: the code sums the answered steps of one session (the label of ``--invocation-id``) and prints the sentence for the
human beside ``next_command``; a step with no label of its own is not counted, and the package keeps silent."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers import prepare_stage, put_in_slot, submit_stage
from tests.helpers_mode_b import run_reviewer, shared_autotest_run
from tests.test_automation_revision_budget import automation
from tools import next_step, step_limits, step_size

GENERATOR = "tc-to-autotest:r1"


def _generator(run: dict, *flags: str) -> tuple[int, dict]:
    assert prepare_stage(run["root"], GENERATOR, "--model-id", "model-automation", *flags)[0] == 0
    run["answers"][1] = [automation(run["document"], effective_bundle_receipt_digest=run["bundle"])]  # what the reviewer of the helpers reads
    put_in_slot(run["root"], GENERATOR, run["answers"][1][0])
    return submit_stage(run["root"], GENERATOR, None)


def _after_a_review(run: dict, *flags: str) -> tuple[int, dict]:
    """The generator, then an independent review that sends the work back: a model step comes next, and the advice held before the review is said there."""
    assert _generator(run, *flags)[0] == 0
    return run_reviewer(run, "ТРЕБУЕТ ДОРАБОТКИ")


def test_three_batches_of_a_big_project_stay_in_one_chat() -> None:
    """A live run of 24.12: 403 KB for the first batch, 6 and 11 more for the next two.  The advice asked for a new chat after each."""
    rows = [("tc-generator:a", "main", 403_000), ("tc-generator:b", "main", 6_000), ("tc-generator:c", "main", 11_000)]
    assert [step_size.session_crossed(rows[:count], step_size.SESSION_ADVICE_BYTES) for count in (1, 2, 3)] == [None] * 3
    assert step_size.SESSION_ADVICE_BYTES < step_limits.DEFAULT_WINDOW


def test_advice_comes_once_when_the_sum_crosses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_autotest_run(tmp_path)
    monkeypatch.setattr(step_size, "SESSION_ADVICE_BYTES", 1_000)
    code, out = _after_a_review(run, "--invocation-id", "generator-session")
    advice = out["result"]["session_advice"]
    assert code == 0 and advice.startswith("Эта сессия агента уже прочитала ") and " КБ. Чтобы модель не теряла внимание, выполните /clear или откройте новую сессию" in advice
    assert next_step.session_phrase(Path(run['root']).name) in advice and advice.endswith("новая сессия их не видела.")


def test_a_label_of_the_host_that_begins_like_one_of_the_code_is_the_session_of_the_agent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_autotest_run(tmp_path)
    monkeypatch.setattr(step_size, "SESSION_ADVICE_BYTES", 1_000)
    code, out = _after_a_review(run, "--invocation-id", "tc-generator-main")  # the host named its session so: the code never writes «main» into a label
    assert code == 0 and out["result"]["session_advice"].startswith("Эта сессия агента уже прочитала "), out


@pytest.mark.parametrize("label", ["tc-generator-B1", "tc-generator-B12", "tc-generator-rework-1", "tc-to-autotest-r1", "tc-to-autotest-r2", "autotest-review-self-r1", "openspec-0123456789ab"])
def test_the_labels_the_code_gives_a_step_are_its_own(label: str) -> None:
    from tools.next_step import code_label

    assert code_label(label)


@pytest.mark.parametrize("label", ["tc-generator-main", "tc-to-autotest-nightly", "autotest-review-self-x", "openspec-notes", "tc-generator-B", "generator-session"])
def test_a_label_of_the_host_is_not_the_codes_even_where_it_begins_like_one(label: str) -> None:
    from tools.next_step import code_label

    assert not code_label(label)


def test_no_label_no_advice(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_autotest_run(tmp_path)
    monkeypatch.setattr(step_size, "SESSION_ADVICE_BYTES", 1_000)
    code, out = _generator(run)  # no --invocation-id: the label is the code's own, and the code does not know the session
    assert code == 0 and "session_advice" not in out["result"], out


def test_no_advice_below_the_number(tmp_path: Path) -> None:
    code, out = _generator(shared_autotest_run(tmp_path), "--invocation-id", "generator-session")
    assert code == 0 and "session_advice" not in out["result"], out


def test_the_sum_counts_one_label_and_one_crossing() -> None:
    from tools.step_size import session_crossed

    assert session_crossed([("a", "g", 150), ("b", "g", 150)], 200) == 300  # the second step takes the session over 200
    assert session_crossed([("a", "g", 150), ("b", "r", 150)], 200) is None  # another label is another session
    assert session_crossed([("a", "g", 250), ("b", "g", 10)], 200) is None  # crossed before, not again
    assert session_crossed([("a", "g", 250), ("b", "g", 160)], 200) == 410  # the second multiple of the number
    assert session_crossed([("a", None, 900)], 200) is None  # no label of its own


def test_a_file_the_session_has_read_is_not_counted_again() -> None:
    """№ 171, run 27: 148 of the 150 KB of every part of the marker were the same three files, and the person was sent to a new window after almost every part."""
    from tools.next_step import first_reads

    same = {"inventory": 100, "role": 40}
    rows = [("part-1", "g", 160), ("part-2", "g", 170), ("part-3", "h", 160), ("part-4", "g", 180), ("part-5", None, 160)]
    reads = {"part-1": {**same, "map-1": 10}, "part-2": {**same, "map-2": 20}, "part-3": same, "part-4": {**same, "inventory": 110, "map-4": 25}, "part-5": same}
    assert first_reads(rows, reads) == [("part-1", "g", 160), ("part-2", "g", 30), ("part-3", "h", 160),  # another session reads them for itself
                                        ("part-4", "g", 140), ("part-5", None, 160)]  # a file that changed is a new one
    assert first_reads(rows[:2], {}) == rows[:2]  # a run of an earlier version: its record names no files


def test_the_record_of_a_step_names_what_it_read_without_a_path(tmp_path: Path) -> None:
    run = shared_autotest_run(tmp_path)
    assert _generator(run, "--invocation-id", "generator-session")[0] == 0
    row = step_size.recorded_step(Path(run["root"]), GENERATOR)
    assert sum(row["read"].values()) <= row["bytes"] and row["role_bytes"] < sum(row["read"].values())
    assert all(len(name) == 12 and set(name) <= set("0123456789abcdef") for name in row["read"])


def test_before_a_review_the_advice_is_not_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_autotest_run(tmp_path)
    monkeypatch.setattr(step_size, "SESSION_ADVICE_BYTES", 1_000)
    code, out = _generator(run, "--invocation-id", "generator-session")  # the sum crosses the number here, and the review comes next: it is read in a context of its own
    assert code == 0 and out["result"]["next"]["stage"].startswith("autotest-reviewer") and "session_advice" not in out["result"], out


def test_a_repeated_submit_is_silent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_autotest_run(tmp_path)
    monkeypatch.setattr(step_size, "SESSION_ADVICE_BYTES", 1_000)
    assert "session_advice" in _after_a_review(run, "--invocation-id", "generator-session")[1]["result"]
    code, again = submit_stage(run["root"], "autotest-reviewer:r1", None)
    assert code == 0 and again["result"]["answered"] is True and "session_advice" not in again["result"], again


def test_with_no_step_of_a_model_after_the_review_nothing_is_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_autotest_run(tmp_path)
    monkeypatch.setattr(step_size, "SESSION_ADVICE_BYTES", 1_000)
    assert _generator(run, "--invocation-id", "generator-session")[0] == 0
    code, out = run_reviewer(run)  # accepted: what comes next is no step of a model
    assert code == 0 and "session_advice" not in out["result"], out


@pytest.mark.parametrize("rows, answered, limit, said", [
    ([("tc-generator:B1", "g", 300)], ["tc-generator:B1"], 200, 300),  # the last step crossed
    ([("tc-generator:B1", "g", 300)], ["tc-generator:B1", "tc-reviewer:canonical"], 200, 300),  # held before the review, said after it
    ([("tc-generator:B1", "g", 300)], ["tc-generator:B1", "tc-reviewer:canonical", "tc-reviewer:rework-1"], 200, 300),
    ([("tc-generator:B1", "g", 300), ("tc-generator:rework-1", "g", 10)], ["tc-generator:B1", "tc-reviewer:canonical", "tc-generator:rework-1"], 200, None),  # said once: a step followed
    ([("context-marker:baseline", "g", 300), ("tc-generator:B1", "g", 10)], ["context-marker:baseline", "tc-generator:B1"], 200, None),  # it crossed at an earlier step, which said it
    ([("tc-generator:B1", "g", 100)], ["tc-generator:B1", "tc-reviewer:canonical"], 200, None),
], ids=["last-step", "held", "held-through-two", "said-once", "earlier", "below"])
def test_the_sum_held_before_a_review_is_said_at_the_next_step_of_a_model(rows: list, answered: list, limit: int, said: int | None) -> None:
    from tools.next_step import held_total

    assert held_total(rows, answered, limit) == said


def test_a_review_with_a_label_of_its_own_adds_nothing_to_the_session_of_the_agent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_autotest_run(tmp_path)
    monkeypatch.setattr(step_size, "SESSION_ADVICE_BYTES", 1_000)
    code, out = _after_a_review(run, "--invocation-id", "generator-session")
    size = int(out["result"]["session_advice"].split("прочитала ", 1)[1].split(" КБ", 1)[0])
    assert code == 0 and size == _generator_bytes(run) // 1000, (size, out)


def _generator_bytes(run: dict) -> int:
    from tools.next_step import _measured

    return _measured(Path(run["root"]))[GENERATOR]
