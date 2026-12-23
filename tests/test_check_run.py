"""v0.11 В5, step 1: the check run (``scan --check``) — a set of cases or a document is checked, nothing is written for Zephyr and nothing is accepted."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_project import CSV, csv_project, csv_row
from tests.helpers_run import durable_status, new_run, stage_call, step_events, write_slot
from tests.test_release_ways_out import _main
from tools import pilot_state, run_pipeline, stage_steps

SPEC = "# Склейка\n\nФункция combine соединяет значения через двоеточие.\n"
CASES = ("--check", "cases", "--cases", "cases/zephyr.csv", "--docs", "docs/spec.md")
DOC = ("--check", "doc", "--docs", "docs/spec.md")


def _project(tmp_path: Path, csv_text: str = CSV, spec: str = SPEC) -> Path:
    project = csv_project(tmp_path, csv_text)
    (project / "docs").mkdir(exist_ok=True)
    (project / "docs" / "spec.md").write_text(spec, encoding="utf-8")
    return project


def _scan(project: Path, monkeypatch: pytest.MonkeyPatch, *flags: str) -> Path:
    printed: list[dict] = []
    with monkeypatch.context() as patch:
        patch.setattr(run_pipeline, "_print", printed.append)
        args = run_pipeline.build_parser().parse_args(["scan", "--project", str(project), "--module", "python-pytest", "--new-run", *flags])
        code = run_pipeline.cmd_scan(args)
    assert code == 0, printed[-1]
    return Path(printed[-1]["run_root"])


def _checked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flags: tuple[str, ...] = CASES) -> Path:
    return _scan(_project(tmp_path), monkeypatch, *flags)


def _command(capsys: pytest.CaptureFixture[str], command: str, root: Path, *extra: str) -> tuple[int, dict]:
    return _main(capsys, [command, "--project", str(root.parents[1]), "--run", root.name, *extra])


def _answered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Path:
    """A check of cases with the answer of its step recorded, not closed yet."""
    root = _checked(tmp_path, monkeypatch)
    assert stage_call(capsys, "prepare", root, "check:cases")[0] == 0
    write_slot(root, "check:cases", {"page": "## Главные вопросы аналитику\nНет."})
    code, answer = stage_call(capsys, "submit", root, "check:cases")
    assert code == 0, answer
    return root


def _closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Path:
    root = _answered(tmp_path, monkeypatch, capsys)
    code, done = _command(capsys, "finish", root)
    assert code == 0, done
    return root


@pytest.mark.parametrize("flags", [
    ("--check", "cases", "--docs", "docs/spec.md"),
    ("--check", "cases", "--cases", "cases/zephyr.csv"),
    ("--check", "doc", "--docs", "docs/spec.md", "--cases", "cases/zephyr.csv"),
    (*CASES, "--profile", "local-pilot-v1"),
])
def test_check_flags_that_do_not_fit_write_no_run(tmp_path: Path, capsys: pytest.CaptureFixture[str], flags: tuple[str, ...]) -> None:
    project = _project(tmp_path)
    code, refused = _main(capsys, ["scan", "--project", str(project), "--module", "python-pytest", *flags])
    assert code == 2 and refused["code"] == "INVALID_ARGUMENT" and refused["fix"], refused
    assert not (project / ".pilot-runs").exists() or not any((project / ".pilot-runs").iterdir())


@pytest.mark.parametrize("flags", [CASES, DOC])
def test_the_check_kind_is_in_the_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flags: tuple[str, ...]) -> None:
    root = _checked(tmp_path, monkeypatch, flags)
    manifest = json.loads((root / "run-manifest.json").read_text(encoding="utf-8"))
    assert manifest["scan_request"]["check"] == flags[1] and manifest["policy_profile"] == "cases-only-v1"


@pytest.mark.parametrize(("flags", "state"), [(CASES, "check"), (DOC, "marker")])
def test_the_next_step_of_a_check_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flags: tuple[str, ...], state: str) -> None:
    status = durable_status(_checked(tmp_path, monkeypatch, flags))
    assert (status["state"], status["next"]["verb"]) == (state, "prepare"), status


@pytest.mark.parametrize("stage", ["context-marker:requirements", "tc-generator:BATCH-001", "tc-reviewer:canonical", "plan"])
def test_a_check_run_refuses_the_steps_of_a_generation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], stage: str) -> None:
    root = _checked(tmp_path, monkeypatch)
    before = step_events(root)
    code, refused = stage_call(capsys, "prepare", root, stage)
    assert (code, refused["code"]) == (2, "CHECK_RUN_STEP"), refused
    assert step_events(root) == before


def test_the_check_step_reads_copies_with_passwords_hidden(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path, csv_row(data="пароль: Qwerty123"), "# Вход\n\nВойти с паролем: Zorro-2024.\n")
    root = _scan(project, monkeypatch, *CASES)
    code, told = stage_call(capsys, "prepare", root, "check:cases")
    assert code == 0, told
    paths = [Path(told["read"]["cases"]), *map(Path, told["read"]["documents"])]
    text = "".join(path.read_text(encoding="utf-8") for path in paths)
    assert "Qwerty123" not in text and "Zorro-2024" not in text and "Вход" in text
    assert all(path.is_relative_to(root) for path in paths)


@pytest.mark.parametrize("answer", [
    '{"page": "x", "verdict": "ok"}', '{"page": 5}', '{"page": "  "}', '["x"]',
    '{"page": ' + "[" * 10_000 + "]" * 10_000 + "}",
    json.dumps({"page": "x" * 200_001}),
], ids=["extra field", "not a text", "empty", "not an object", "nesting", "oversize"])
def test_a_check_answer_beyond_the_schema_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], answer: str) -> None:
    root = _checked(tmp_path, monkeypatch)
    assert stage_call(capsys, "prepare", root, "check:cases")[0] == 0
    stage_steps.slot(root, "check:cases").write_text(answer, encoding="utf-8")
    before = step_events(root)
    code, refused = stage_call(capsys, "submit", root, "check:cases")
    assert code == 2 and refused["code"] in {"MODEL_STAGE_ARTIFACT_INVALID", "ANSWER_JSON_INVALID"}, refused
    assert step_events(root) == before


def test_finish_closes_a_check_without_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _answered(tmp_path, monkeypatch, capsys)
    code, done = _command(capsys, "finish", root)
    assert code == 0 and (done["accepted"], done["completion"], done["reason_code"]) == (False, "PARTIAL", "CHECK_ONLY"), done
    assert not (root / "published").exists() and durable_status(root)["state"] == "done"


def test_a_repeated_finish_of_a_check_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _closed(tmp_path, monkeypatch, capsys)
    before = step_events(root)
    assert _command(capsys, "finish", root)[0] == 0
    assert step_events(root) == before


def test_finish_of_an_unanswered_check_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch)
    code, refused = _command(capsys, "finish", root)
    assert (code, refused["code"]) == (2, "FINISH_FACT_UNDETERMINED"), refused
    assert durable_status(root)["state"] == "check"


def test_status_says_checked_not_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _closed(tmp_path, monkeypatch, capsys)
    _code, status = _command(capsys, "status", root)
    assert status["human_summary"].startswith("Проверка готова") and "принят" not in status["human_summary"].lower(), status
    assert status["accepted"] is False and status["stop_reason"] == "CHECK_ONLY", status


def test_an_abandon_of_a_check_run_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch)
    code, refused = _command(capsys, "finish", root, "--abandon", "LEFT_BEFORE_REVIEW")
    assert (code, refused["code"]) == (2, "ABANDON_NOT_NEEDED"), refused


def test_a_check_run_cannot_close_as_ordinary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _checked(tmp_path, monkeypatch)
    attempt_id = pilot_state.derive_state(root)["attempts"][-1]["attempt_id"]
    for event_type in ("ATTEMPT_TERMINAL", "CANDIDATE_PUBLISHED"):
        with pytest.raises(ValueError, match="^CHECK_RUN_STEP"):
            pilot_state.append_event(root, event_type, actor="controller", attempt_id=attempt_id, artifact_digest="sha256:" + "d" * 64,
                                     **({"stage_instance_id": "assembly"} if event_type == "CANDIDATE_PUBLISHED" else {}))


def test_an_ordinary_run_cannot_close_as_checked(tmp_path: Path) -> None:
    root, attempt_id = new_run(tmp_path)
    before = step_events(root)
    with pytest.raises(ValueError, match="^CHECK_RUN_STEP"):
        pilot_state.append_event(root, "ARTIFACT_PUBLISHED", actor="controller", attempt_id=attempt_id, artifact_digest="sha256:" + "d" * 64, kind="check-result")
    assert step_events(root) == before


def test_a_closed_check_takes_no_further_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _closed(tmp_path, monkeypatch, capsys)
    attempt_id = pilot_state.derive_state(root)["attempts"][-1]["attempt_id"]
    with pytest.raises(ValueError, match="^RUN_CHECKED"):
        pilot_state.append_event(root, "ARTIFACT_PUBLISHED", actor="controller", attempt_id=attempt_id, artifact_digest="sha256:" + "d" * 64, kind="scope-decision")


def test_a_check_run_is_no_source_of_anything_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _closed(tmp_path, monkeypatch, capsys)
    code, refused = _command(capsys, "select", root, "--drop", "1")
    assert (code, refused["code"]) == (2, "SELECTION_MODE"), refused
    for command in ("status", "report", "finish"):
        code, told = _command(capsys, command, root)
        assert code == 0 and "zephyr_file" not in told and "accepted" not in str(told.get("human_summary")), told
    assert not (root / "published").exists()
    later = _scan(root.parents[1], monkeypatch, "--docs", "docs/spec.md", "--cases", "cases/zephyr.csv", "--profile", "cases-only-v1")
    from tools import carry

    assert carry.repeat_verdict(later)["run_id"] is None


def test_the_next_scan_of_a_closed_check_starts_a_new_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _closed(tmp_path, monkeypatch, capsys)
    printed: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", printed.append)
    args = run_pipeline.build_parser().parse_args(["scan", "--project", str(root.parents[1]), "--module", "python-pytest", *CASES])
    assert run_pipeline.cmd_scan(args) == 0 and printed[-1]["run_root"] != str(root), printed[-1]
