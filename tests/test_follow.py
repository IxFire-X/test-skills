"""В14: ``submit --follow`` checks and takes an answer in one call and runs the steps of the code behind it — the form of the plan, the pause of the scope, the closing
and the report of a run of cases only.  Without the flag ``submit`` is what it was."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from tests.helpers_review import boundary_and_removed, canary_answer, finding, first_two_cases, open_with_canaries
from tests.helpers_run import (GAP, durable_status, generated_run, marker_answer, payment_marker_rows, shared_generator_run, shared_parts_run,
                               stage_call as call, step_events, write_slot as put)
from tools import finalize_attempt, orchestrate_test_case_revision as orchestrate, review_steps, run_status, stage_steps, step_limits, step_size
from tools.fixes import after_a_check

REVIEW = "tc-reviewer:canonical"
MARKER = "context-marker:baseline"


def _prepared(tmp_path: Path, capsys: pytest.CaptureFixture[str], value: object = None) -> tuple[Path, str]:
    """A batch asked, with its answer in the slot."""
    tmp_path.mkdir(exist_ok=True)
    run = shared_generator_run(tmp_path)
    assert call(capsys, "prepare", run["root"], run["stages"][0])[0] == 0
    put(run["root"], run["stages"][0], run["values"][0] if value is None else value)
    return run["root"], run["stages"][0]


def _shape(root: Path) -> tuple[list[str], list[str]]:
    """The events and the receipts of a run with the ids of its batches left out: two runs differ in them."""
    names = sorted(path.name.partition(".")[2] for path in (root / "receipts").iterdir())
    return [re.sub(r"BATCH-[0-9a-f]+", "BATCH", row) for row in step_events(root)], [re.sub(r"BATCH-[0-9a-f]+", "BATCH", name) for name in names]


def test_follow_records_what_a_dry_run_and_a_submit_record(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    plain, stage = _prepared(tmp_path / "a", capsys)
    assert call(capsys, "submit", plain, stage, "--dry-run")[0] == 0
    _code, two = call(capsys, "submit", plain, stage)
    followed, stage = _prepared(tmp_path / "b", capsys)
    code, one = call(capsys, "submit", followed, stage, "--follow")
    assert code == 0 and "dry_run" not in one
    assert _shape(followed) == _shape(plain)
    assert "followed" not in one["result"] and one["result"]["next"]["verb"] == two["result"]["next"]["verb"]  # the step of a model is not run


def test_quality_writes_nothing_and_the_plain_submit_takes_the_answer(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    quality = [{"rule": "S", "code": "TD_NEGATIVE_NO_STATE_CHECK", "cases": [], "fix": "f", "human": "h"}]
    monkeypatch.setattr(stage_steps, "quality_pass", lambda _value: quality)
    root, stage = _prepared(tmp_path, capsys)
    before = step_events(root)
    code, out = call(capsys, "submit", root, stage, "--follow")
    result = out["result"]
    assert code == 0 and out["dry_run"] and result["quality"] == quality and step_events(root) == before
    assert result["next"] == {"verb": "submit", "stage": stage} and result["next_command"].endswith(f'--stage "{stage}"') and "--follow" in result["note"]
    code, out = call(capsys, "submit", root, stage)
    assert code == 0 and "dry_run" not in out and step_events(root) != before


def test_a_refused_answer_under_follow_spends_no_retry(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, stage = _prepared(tmp_path, capsys, {"status": "COMPLETE"})
    before = step_events(root)
    for again in (False, True):
        put(root, stage, {"status": "COMPLETE", "again": again})
        code, out = call(capsys, "submit", root, stage, "--follow")
        assert code == 2 and out["next"].endswith(f'--stage "{stage}" --follow') and out["next_command_add"]
    assert step_events(root) == before and not (root / "refusals.jsonl").exists() and (root / "dry-run-refusals.jsonl").is_file()


@pytest.mark.parametrize("written", ['{"status": "COMPLETE"}', "{not json"], ids=["schema", "no json"])
def test_a_refusal_under_follow_names_one_command_in_the_fix_and_in_next(tmp_path: Path, capsys: pytest.CaptureFixture[str], written: str) -> None:
    """The fix said «submit --transport-attempts 2» beside another ``next``: an agent that took the fix spent the one retry (live review 27.12)."""
    root, stage = _prepared(tmp_path, capsys)
    stage_steps.slot(root, stage).write_text(written, encoding="utf-8")
    code, out = call(capsys, "submit", root, stage, "--follow")
    said = out["fix"] + out["message"]
    assert code == 2 and "next" in out["fix"] and "--transport-attempts" not in said and "единственным повтором" not in said, out
    code, plain = call(capsys, "submit", root, stage)  # without the flag the refusal is recorded and names the retry, as before
    assert code == 2 and "--transport-attempts 2" in plain["fix"] + plain["next"], plain


def test_the_fifth_refused_check_of_a_step_asks_the_person(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, stage = _prepared(tmp_path, capsys, {"status": "COMPLETE"})
    asked = []
    for again in range(6):
        put(root, stage, {"status": "COMPLETE", "again": again})
        out = call(capsys, "submit", root, stage, "--follow")[1]
        asked.append(out.get("waiting_for") == "human" and "другая модель" in out["human"])
    assert asked == [False] * 4 + [True] * 2 and out["next"].endswith("--follow") and not (root / "refusals.jsonl").exists()


def test_a_refusal_that_is_no_answer_is_recorded_as_before(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    code, out = call(capsys, "submit", run["root"], run["stages"][0], "--follow")
    assert code == 2 and out["code"] == "STAGE_NOT_PREPARED" and (run["root"] / "refusals.jsonl").is_file()


def _marked(tmp_path: Path, capsys: pytest.CaptureFixture[str], warnings: list[str]) -> Path:
    root = shared_parts_run(tmp_path, files=1)[0]
    assert call(capsys, "prepare", root, MARKER, "--model-id", "m1")[0] == 0
    put(root, MARKER, marker_answer(["src/part0.py — x"], warnings, requirements=payment_marker_rows()))
    return root


def test_the_marking_is_followed_by_the_form_of_the_plan(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _marked(tmp_path, capsys, [])
    code, out = call(capsys, "submit", root, MARKER, "--follow")
    result = out["result"]
    assert code == 0 and list(result["followed"]) == ["prepare"]
    assert result["answer"] and result["answer_slot"].endswith("plan.json") and result["requirements"] == 2
    assert result["next"] == {"verb": "submit", "stage": "plan"} and result["next_command"].endswith('--stage "plan" --follow')


def test_a_pause_is_shown_and_no_plan_is_built(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _marked(tmp_path, capsys, [GAP])
    code, out = call(capsys, "submit", root, MARKER, "--follow")
    result = out["result"]
    assert code == 0 and result["pause_text"] and result["pause_items"] is not None and result["state"] == "scope_pause" and result["waiting_for"] == "human"
    assert result["next"] == {"verb": "submit", "stage": "scope"} and "answer" not in result
    put(root, "scope", {"decision": "continue"})
    code, out = call(capsys, "submit", root, "scope", "--follow")
    assert code == 0 and out["result"]["next"] == {"verb": "submit", "stage": "plan"} and out["result"]["answer"]


def test_a_question_the_code_cannot_read_leaves_the_marking_unwritten(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _marked(tmp_path, capsys, ["вопрос (docs/a.md:1) — что отвечать на пустое имя?"])
    before = step_events(root)
    code, out = call(capsys, "submit", root, MARKER, "--follow")
    assert code == 0 and out["result"]["unread_questions"] and "unread_questions" in out["result"]["note"] and step_events(root) == before, out


def test_without_follow_the_answer_is_what_it_was(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _marked(tmp_path, capsys, [])
    code, out = call(capsys, "submit", root, MARKER)
    assert code == 0 and "followed" not in out["result"] and "answer" not in out["result"] and out["result"]["next"] == {"verb": "prepare", "stage": "plan"}


@pytest.mark.parametrize("stage, flagged", [("tc-generator:BATCH-0000000000000000", False), ("context-marker:batch-001", False), ("context-marker:requirements", True),
                                            (REVIEW, True), ("plan", True)])
def test_a_part_that_goes_beside_others_is_not_told_to_follow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str, flagged: bool) -> None:
    run = shared_generator_run(tmp_path)
    monkeypatch.setattr(step_limits, "run_parts_at_once", lambda *_args: 3)
    monkeypatch.setattr(step_size, "plan", lambda _root: {"ready": [{"verb": "submit", "stage": stage}]} if ":batch-" in stage else {})
    assert run_status.next_command(run["project"], run["root"], {"verb": "submit", "stage": stage}).endswith(" --follow") is flagged


def _reviewing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rejected: bool = False) -> dict:
    """The review asked, its answer in the slot."""
    monkeypatch.setattr(orchestrate, "reject_share", lambda *_args: 50)
    monkeypatch.setattr(review_steps, "reject_share", lambda *_args: 50)
    run = generated_run(tmp_path)
    open_with_canaries(run, monkeypatch)
    one = first_two_cases(run)[0]
    findings = [*boundary_and_removed(run), finding("BLOCKING", [one["case_id"]], "Нет проверки состояния.")] if rejected else []
    put(run["run_root"], REVIEW, canary_answer(run, "ТРЕБУЕТ ДОРАБОТКИ" if rejected else "ПРИНЯТО", findings=findings))
    return run


def _closed(run: dict, out: dict) -> None:
    result, root = out["result"], run["run_root"]
    assert list(result["followed"]) == ["finish", "report"] and result["followed"]["finish"]["stage"] == "finish"
    assert result["human_summary"] and result["zephyr_file"] and result["next"] == {"verb": None, "stage": None} and "next_command" not in result
    assert durable_status(root)["state"] == "done" and (root / "report.md").is_file()


def test_the_last_review_closes_the_run_and_writes_the_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _reviewing(tmp_path, monkeypatch)
    code, out = call(capsys, "submit", run["run_root"], REVIEW, "--follow")  # one JSON answer: ``call`` parses the whole output
    assert code == 0 and out["status"] == "ok"
    _closed(run, out)


def test_a_review_that_sends_cases_back_closes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _reviewing(tmp_path, monkeypatch, rejected=True)
    code, out = call(capsys, "submit", run["run_root"], REVIEW, "--follow")
    assert code == 0 and "followed" not in out["result"] and out["result"]["next"] == {"verb": "prepare", "stage": "tc-generator:rework-1"}
    assert not (run["run_root"] / "report.md").exists()


def test_a_closing_that_is_refused_leaves_the_answer_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _reviewing(tmp_path, monkeypatch)

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise finalize_attempt.FinalizationError("FINALIZATION_BLOCKED: закрытие не прошло")

    with monkeypatch.context() as broken:
        broken.setattr(finalize_attempt, "finalize_durable_branch_attempt", refuse)
        code, out = call(capsys, "submit", run["run_root"], REVIEW, "--follow")
    result = out["result"]
    refused = result["follow_refusal"]
    assert code == 0 and result["outcome"] and refused["command"] == "finish" and refused["code"] and "закрытие не прошло" in refused["message"]
    assert result["next"]["verb"] == "finish" and "report" not in result["followed"]
    assert '"command": "submit"' not in (run["run_root"] / "refusals.jsonl").read_text(encoding="utf-8")
    code, out = call(capsys, "submit", run["run_root"], REVIEW, "--follow")  # the repeat goes on from the step that was refused
    assert code == 0
    _closed(run, out)


@pytest.mark.parametrize("cut", ["after-the-answer", "after-the-closing"])
def test_a_repeat_after_a_cut_finishes_the_chain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], cut: str) -> None:
    run = _reviewing(tmp_path, monkeypatch)
    assert call(capsys, "submit", run["run_root"], REVIEW)[0] == 0
    if cut == "after-the-closing":
        from tools import run_pipeline

        run_pipeline.main(["finish", "--project", str(run["project"]), "--run", run["run_root"].name])
        capsys.readouterr()
    code, out = call(capsys, "submit", run["run_root"], REVIEW, "--follow")
    assert code == 0
    _closed(run, out)
    events = step_events(run["run_root"])
    code, out = call(capsys, "submit", run["run_root"], REVIEW, "--follow")
    assert code == 0, out
    assert step_events(run["run_root"]) == events and out["result"]["human_summary"]


def test_a_stale_next_command_of_the_old_way_still_works_after_the_chain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import run_pipeline

    run = _reviewing(tmp_path, monkeypatch)
    assert call(capsys, "submit", run["run_root"], REVIEW, "--follow")[0] == 0
    for command in ("finish", "report"):
        run_pipeline.main([command, "--project", str(run["project"]), "--run", run["run_root"].name])
        assert '"status": "ok"' in capsys.readouterr().out


# a command of the answer sent again, as the refusals say it; the plan, the scope and the triage are answered by no model: their commands are their own
_SENT_AGAIN = re.compile(r"(?:повтор\w*|подай|отдай)\s+(?:[^\s.;—:]+\s+){0,3}?`?(?:tools\.api\s+)?(?<![-\w])submit\b(?!\s+--stage (?:plan|scope))|--transport-attempts 2")


def _said_in_the_package() -> list[str]:
    """Every string of ``tools/`` as the code would print it: the parts of an f-string joined."""
    found = []
    for path in sorted((Path(__file__).resolve().parents[1] / "tools").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.append(node.value)
            elif isinstance(node, ast.JoinedStr):
                found.append("".join(str(part.value) if isinstance(part, ast.Constant) else "x" for part in node.values))
    return found


def test_no_words_of_a_refusal_send_the_answer_again_after_a_check() -> None:
    """A new phrase with a command of a retry turns this red: add it to ``fixes._OF_THE_RETRY`` (live review 27.12)."""
    of_finish = "ревью кейсов приняло документ, но effective canonical не выбран"  # a refusal of ``finish``: no check of an answer says it
    left = [after_a_check(text) for text in _said_in_the_package() if not text.startswith(of_finish) and _SENT_AGAIN.search(after_a_check(text))]
    assert not left, left
