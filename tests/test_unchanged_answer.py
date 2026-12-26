"""The very file that was refused spends no retry of the stage (v0.11, V24): only another bad answer does, and ``status`` says what was refused."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tests.helpers_review import open_with_canaries
from tests.helpers_run import durable_status, shared_generator_run, stage_call, write_slot
from tests.test_parts_at_once import _answered_requirements, _at_once, _go, _part
from tests.test_review_requested import _generated_run
from tools import model_steps, pilot_state, refusal_log, stage_steps, step_limits
from tools.fixes import RETRY_SPENT
from tools.refusal_log import spent_stages

BAD = {"schema_version": "0"}
OTHER = {"schema_version": "0", "batch_id": "x"}
REVIEW = "tc-reviewer:canonical"


def _refused(capsys: pytest.CaptureFixture[str], run: dict, text: str | None = None) -> tuple[Path, str]:
    """The first batch asked for and one bad answer of it refused."""
    root, stage = run["root"], run["stages"][0]
    assert stage_call(capsys, "prepare", root, stage)[0] == 0
    write_slot(root, stage, BAD)
    if text is not None:
        stage_steps.slot(root, stage).write_text(text, encoding="utf-8")
    assert stage_call(capsys, "submit", root, stage)[0] == 2
    return root, stage


def _counted(root: Path, stage: str) -> int:
    """The refused answers of the stage the journal counts."""
    return sum(event.get("stage_instance_id") == stage for event in pilot_state.derive_state(root)["events"] if event["event_type"] == "COMMAND_REFUSED")


def test_same_file_spends_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = _refused(capsys, run)
    code, out = stage_call(capsys, "submit", root, stage, "--transport-attempts", "2")
    assert code == 2 and out["code"] == "ANSWER_UNCHANGED", out
    assert stage not in spent_stages(root, run["attempt_id"]) and _counted(root, stage) == 1
    write_slot(root, stage, run["values"][0])
    assert stage_call(capsys, "submit", root, stage, "--transport-attempts", "2")[0] == 0


def test_same_cut_file_spends_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = _refused(capsys, run, text="{")
    code, out = stage_call(capsys, "submit", root, stage)
    assert code == 2 and out["code"] == "ANSWER_UNCHANGED", out
    assert stage not in spent_stages(root, run["attempt_id"])


def test_another_bad_answer_spends(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = _refused(capsys, run)
    write_slot(root, stage, OTHER)
    code, out = stage_call(capsys, "submit", root, stage, "--transport-attempts", "2")
    assert code == 2 and out["fix"].startswith(RETRY_SPENT) and stage in spent_stages(root, run["attempt_id"]), out


def test_unchanged_after_a_spent_retry_is_still_exhausted(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = _refused(capsys, run)
    write_slot(root, stage, OTHER)
    assert stage_call(capsys, "submit", root, stage, "--transport-attempts", "2")[0] == 2
    code, out = stage_call(capsys, "submit", root, stage, "--transport-attempts", "2")
    assert code == 2 and out["code"] == "MODEL_STAGE_RETRY_EXHAUSTED", out


def test_many_unchanged_then_one_other_bad_answer_spends_once(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = _refused(capsys, run)
    for _ in range(3):
        assert stage_call(capsys, "submit", root, stage)[1]["code"] == "ANSWER_UNCHANGED"
    write_slot(root, stage, OTHER)
    assert stage_call(capsys, "submit", root, stage)[1]["fix"].startswith(RETRY_SPENT)
    assert _counted(root, stage) == 2
    unchanged = json.loads((root / "refusals.jsonl").read_bytes().split(b"\n")[1])
    assert unchanged["code"] == "ANSWER_UNCHANGED" and "spent" not in unchanged and "answer_sha256" not in unchanged, unchanged


def test_status_names_the_refusal(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = _refused(capsys, run)
    status = durable_status(root)
    assert status["answer_refused"]["code"] == "MODEL_STAGE_ARTIFACT_INVALID" and status["answer_refused"]["fix"], status
    assert status["next_command"].endswith(f'--stage "{stage}" --follow --transport-attempts 2'), status["next_command"]
    assert "answer_slot" in status["recovery"] and "--dry-run" in status["recovery"], status["recovery"]


def test_status_after_unchanged_names_the_first_refusal(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = _refused(capsys, run)
    assert stage_call(capsys, "submit", root, stage)[1]["code"] == "ANSWER_UNCHANGED"
    assert durable_status(root)["answer_refused"]["code"] == "MODEL_STAGE_ARTIFACT_INVALID"


def test_old_line_without_print_as_before(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A run of 0.10.1: its line holds no fingerprint of the answer, so there is nothing to compare with."""
    run = shared_generator_run(tmp_path)
    root, stage = run["root"], run["stages"][0]
    assert stage_call(capsys, "prepare", root, stage)[0] == 0
    write_slot(root, stage, BAD)
    refusal_log.record_refusal(root, "submit", "MODEL_STAGE_ARTIFACT_INVALID", stage, answer=True)
    assert durable_status(root)["answer_refused"]["code"] == "MODEL_STAGE_ARTIFACT_INVALID"
    code, out = stage_call(capsys, "submit", root, stage)
    assert code == 2 and out["code"] != "ANSWER_UNCHANGED" and out["fix"].startswith(RETRY_SPENT), out


def test_line_no_event_confirms_ignored(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = _refused(capsys, run)
    write_slot(root, stage, OTHER)
    digest = hashlib.sha256(stage_steps.slot(root, stage).read_bytes()).hexdigest()
    forged = {"command": "submit", "code": "X", "stage": stage, "attempt": run["attempt_id"], "answer_sha256": digest}
    with (root / "refusals.jsonl").open("ab") as stream:
        stream.write(json.dumps(forged).encode("utf-8") + b"\n")
    code, out = stage_call(capsys, "submit", root, stage)
    assert code == 2 and out["code"] != "ANSWER_UNCHANGED" and out["fix"].startswith(RETRY_SPENT), out


def test_a_ready_part_with_a_refused_answer_carries_the_flag(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(step_limits, "DEFAULT_WINDOW", 0)  # a part holds one receipt: three files, three parts
    root = _answered_requirements(tmp_path)
    _at_once(monkeypatch, 3)
    assert _go(capsys, root, 2, {**BAD, "stage": "context-marker"})[1]["code"] == "MODEL_STAGE_ARTIFACT_INVALID"
    rows = {row["stage"]: row for row in durable_status(root)["ready"]}
    assert rows[_part(2)]["next_command"].endswith(f'--stage "{_part(2)}" --transport-attempts 2'), rows[_part(2)]
    assert rows[_part(1)]["next_command"].endswith(f'--stage "{_part(1)}"') and "answer_refused" not in rows[_part(1)], rows[_part(1)]


def test_the_advice_that_is_kept_hides_what_reads_as_a_secret(tmp_path: Path) -> None:
    run = shared_generator_run(tmp_path)
    root, value = run["root"], "Qw" + "erty" + "-9137x"
    refusal_log.record_refusal(root, "submit", "MODEL_STAGE_ARTIFACT_INVALID", run["stages"][0], answer=True, fix=f"первая строка\npassword={value}")
    text = (root / "refusals.jsonl").read_text(encoding="utf-8")
    assert value not in text and "первая строка" in text and "значение скрыто" in text, text


def test_a_refused_review_names_no_case_anywhere(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """The session that reads ``status`` may have written the cases: a refusal of the reviewer's answer may name a case with a control error."""
    run = _generated_run(tmp_path)
    open_with_canaries(run, monkeypatch)
    root, told = run["run_root"], "TC-0001 значение 6"

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise ValueError(f"REVIEW_DECISION_INVALID: /x; fix: исправь {told}")

    monkeypatch.setattr(model_steps, "_validate_model_stage_artifact", refuse)  # the first check of the words of an answer
    write_slot(root, REVIEW, {"schema_version": "5.0.0", "stage": "tc-reviewer", "artifacts": {"validation_report": {}}, "warnings": []})
    assert stage_call(capsys, "submit", root, REVIEW, "--dry-run")[0] == 2
    assert stage_call(capsys, "submit", root, REVIEW)[0] == 2
    status = durable_status(root)
    assert status["answer_refused"] == {"code": "REVIEW_DECISION_INVALID"}, status
    assert "TC-0001" not in json.dumps(status, ensure_ascii=False) and "ревьюера" in status["recovery"]
    for name in ("refusals.jsonl", "dry-run-refusals.jsonl"):
        assert "TC-0001" not in (root / name).read_text(encoding="utf-8"), name
