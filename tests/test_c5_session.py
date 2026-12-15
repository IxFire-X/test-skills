"""C5, the advice of a new session by a number: the code sums the answered steps of one session (the label of ``--invocation-id``) and prints the sentence for the
human beside ``next_command``; a step with no label of its own is not counted, and the package keeps silent."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers import prepare_stage, put_in_slot, submit_stage
from tests.helpers_mode_b import run_reviewer, shared_autotest_run
from tests.test_automation_revision_budget import automation
from tools import step_size

GENERATOR = "tc-to-autotest:r1"


def _generator(run: dict, *flags: str) -> tuple[int, dict]:
    assert prepare_stage(run["root"], GENERATOR, "--model-id", "model-automation", *flags)[0] == 0
    run["answers"][1] = [automation(run["document"], effective_bundle_receipt_digest=run["bundle"])]  # what the reviewer of the helpers reads
    put_in_slot(run["root"], GENERATOR, run["answers"][1][0])
    return submit_stage(run["root"], GENERATOR, None)


def test_the_number_of_the_advice_is_the_one_of_the_skill() -> None:
    assert step_size.SESSION_ADVICE_BYTES == 250_000


def test_advice_comes_once_when_the_sum_crosses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_autotest_run(tmp_path)
    monkeypatch.setattr(step_size, "SESSION_ADVICE_BYTES", 1_000)
    code, out = _generator(run, "--invocation-id", "generator-session")
    advice = out["result"]["session_advice"]
    assert code == 0 and advice.startswith("Эта сессия агента уже прочитала ") and " КБ. Чтобы модель не теряла внимание, выполните /clear или откройте новую сессию" in advice
    assert f"«продолжай test-skills {Path(run['root']).name}»" in advice


def test_a_label_of_the_host_that_begins_like_one_of_the_code_is_the_session_of_the_agent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_autotest_run(tmp_path)
    monkeypatch.setattr(step_size, "SESSION_ADVICE_BYTES", 1_000)
    code, out = _generator(run, "--invocation-id", "tc-generator-main")  # the host named its session so: the code never writes «main» into a label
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


def test_a_repeated_submit_is_silent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_autotest_run(tmp_path)
    monkeypatch.setattr(step_size, "SESSION_ADVICE_BYTES", 1_000)
    assert "session_advice" in _generator(run, "--invocation-id", "generator-session")[1]["result"]
    code, again = submit_stage(run["root"], GENERATOR, None)
    assert code == 0 and again["result"]["answered"] is True and "session_advice" not in again["result"], again


def test_a_review_with_a_label_of_its_own_is_no_session_of_the_agent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_autotest_run(tmp_path)
    monkeypatch.setattr(step_size, "SESSION_ADVICE_BYTES", 1_000)
    assert "session_advice" in _generator(run, "--invocation-id", "generator-session")[1]["result"]  # the session of the agent crossed the number here
    code, out = run_reviewer(run, "ТРЕБУЕТ ДОРАБОТКИ")  # the independent reviewer (a label no other role has) sends the work back: a model step comes next
    assert code == 0 and out["result"]["next"]["verb"] == "prepare" and "session_advice" not in out["result"], out
