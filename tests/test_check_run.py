"""v0.11 В5, step 1: the check run (``scan --check``) — a set of cases or a document is checked, nothing is written for Zephyr and nothing is accepted."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_project import CSV, csv_project, csv_row
from tests.helpers_run import durable_status, marker_answer, new_run, stage_call, step_events, write_slot
from tests.test_release_ways_out import _argv, _main
from tools import pilot_state, pult, run_pipeline, stage_steps, step_limits, step_size
from tools.context_marker_merge import REQUIREMENTS_PLACEHOLDER

SPEC = "# Склейка\n\nФункция combine соединяет значения через двоеточие.\n"
CASES = ("--check", "cases", "--cases", "cases/zephyr.csv", "--docs", "docs/spec.md")
DOC = ("--check", "doc", "--docs", "docs/spec.md")


def _project(tmp_path: Path, csv_text: str = CSV, spec: str = SPEC) -> Path:
    project = csv_project(tmp_path, csv_text)
    (project / "docs").mkdir(exist_ok=True)
    (project / "docs" / "spec.md").write_text(spec, encoding="utf-8")
    return project


def _scan(project: Path, monkeypatch: pytest.MonkeyPatch, *flags: str, anew: tuple[str, ...] = ("--new-run",)) -> Path:
    printed: list[dict] = []
    with monkeypatch.context() as patch:
        patch.setattr(run_pipeline, "_print", printed.append)
        args = run_pipeline.build_parser().parse_args(["scan", "--project", str(project), "--module", "python-pytest", *anew, *flags])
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


def _marked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Path:
    """A check of a document with its whole marking answered, not closed yet."""
    root = _checked(tmp_path, monkeypatch, DOC)
    for part in step_size.plan(root)["parts"]:
        stage = part["stage"]
        assert stage_call(capsys, "prepare", root, stage)[0] == 0
        write_slot(root, stage, marker_answer([REQUIREMENTS_PLACEHOLDER] if stage.endswith("requirements") else ["src — наблюдение"]))
        code, answer = stage_call(capsys, "submit", root, stage)
        assert code == 0, answer
    return root


def _closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Path:
    root = _answered(tmp_path, monkeypatch, capsys)
    code, done = _command(capsys, "finish", root)
    assert code == 0, done
    return root


def _finished(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], root: Path) -> Path:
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


@pytest.mark.parametrize(("flags", "state", "stage"), [(CASES, "check", "check:cases"), (DOC, "marker", "context-marker:baseline")])
def test_the_next_step_of_a_check_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flags: tuple[str, ...], state: str, stage: str) -> None:
    status = durable_status(_checked(tmp_path, monkeypatch, flags))
    assert (status["state"], status["next"]) == (state, {"verb": "prepare", "stage": stage}), status
    assert stage in status["next_command"], status


@pytest.mark.parametrize("stage", ["context-marker:requirements", "tc-generator:BATCH-001", "tc-reviewer:canonical", "plan"])
def test_a_check_run_refuses_the_steps_of_a_generation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], stage: str) -> None:
    root = _checked(tmp_path, monkeypatch)
    before = step_events(root)
    code, refused = stage_call(capsys, "prepare", root, stage)
    assert (code, refused["code"]) == (2, "CHECK_RUN_STEP"), refused
    assert step_events(root) == before


def test_the_check_step_reads_copies_with_passwords_hidden(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path, csv_row(data="пароль: Qwerty123"), "# Вход\n\nThe password is Zorro2024\n")
    root = _scan(project, monkeypatch, *CASES)
    code, told = stage_call(capsys, "prepare", root, "check:cases")
    assert code == 0, told
    read = told["result"]["read"]
    paths = [Path(read["cases"]), *map(Path, read["documents"])]
    text = "".join(path.read_text(encoding="utf-8") for path in paths)
    assert "Qwerty123" not in text and "Zorro2024" not in text and "Вход" in text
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


def test_an_abandon_of_an_answered_check_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _answered(tmp_path, monkeypatch, capsys)
    code, refused = _command(capsys, "finish", root, "--abandon", "LEFT_BEFORE_REVIEW")
    assert (code, refused["code"]) == (2, "ABANDON_NOT_NEEDED"), refused


NOT_CHECKED = "Проверки не было: ответа модели в этом прогоне нет, прогон закрыт. Чтобы проверить, попросите агента начать проверку заново."


def _left(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, root: Path, flags: tuple[str, ...]) -> None:
    """``finish --abandon`` closes the unanswered check *root*, and a plain scan of the same request starts a new one."""
    code, done = _command(capsys, "finish", root, "--abandon", "LEFT_BEFORE_REVIEW")
    assert (code, done.get("human_summary")) == (0, NOT_CHECKED) and "--check" in done["next_run"]["command"], done
    assert _scan(root.parents[1], monkeypatch, *flags, anew=()) != root


@pytest.mark.parametrize("flags", [CASES, DOC], ids=["cases", "doc"])
def test_a_check_stopped_before_its_answer_is_left_by_abandon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], flags: tuple[str, ...]) -> None:
    _left(capsys, monkeypatch, _checked(tmp_path, monkeypatch, flags), flags)


def test_a_check_with_a_spent_retry_is_left_by_the_command_status_names(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """``status`` said «finish --abandon», ``finish`` refused it, a plain ``finish`` refused too and no new check could start (live review 27.12)."""
    root = _checked(tmp_path, monkeypatch, DOC)
    stage = "context-marker:baseline"
    assert stage_call(capsys, "prepare", root, stage)[0] == 0
    for attempt, extra in enumerate(((), ("--transport-attempts", "2"))):
        write_slot(root, stage, {"x": attempt})  # another answer: the same bytes again are no second try
        assert stage_call(capsys, "submit", root, stage, *extra)[0] == 2
    assert "--abandon LEFT_BEFORE_REVIEW" in durable_status(root)["next_command"]
    _left(capsys, monkeypatch, root, DOC)


def test_a_check_answered_at_the_second_try_is_closed_without_abandon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch)
    assert stage_call(capsys, "prepare", root, "check:cases")[0] == 0
    write_slot(root, "check:cases", {"x": 1})
    assert stage_call(capsys, "submit", root, "check:cases")[0] == 2
    write_slot(root, "check:cases", {"page": "## Главные вопросы аналитику\nНет."})
    assert stage_call(capsys, "submit", root, "check:cases", "--transport-attempts", "2")[0] == 0
    code, done = _command(capsys, "finish", root)
    assert code == 0 and done["reason_code"] == "CHECK_ONLY", done


def test_a_check_run_cannot_close_as_ordinary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _checked(tmp_path, monkeypatch)
    attempt_id = pilot_state.derive_state(root)["attempts"][-1]["attempt_id"]
    for event_type in ("ATTEMPT_TERMINAL", "CANDIDATE_PUBLISHED"):
        with pytest.raises(ValueError, match="^CHECK_RUN_STEP"):
            pilot_state.append_event(root, event_type, actor="controller", attempt_id=attempt_id, artifact_digest="sha256:" + "d" * 64,
                                     **({"stage_instance_id": "assembly"} if event_type == "CANDIDATE_PUBLISHED" else {}))


@pytest.mark.parametrize("kind", ["check-result", "check-answer", "check-second"])
def test_an_ordinary_run_cannot_close_as_checked(tmp_path: Path, kind: str) -> None:
    root, attempt_id = new_run(tmp_path)
    before = step_events(root)
    with pytest.raises(ValueError, match="^CHECK_RUN_STEP"):
        pilot_state.append_event(root, "ARTIFACT_PUBLISHED", actor="controller", attempt_id=attempt_id, artifact_digest="sha256:" + "d" * 64, kind=kind)
    assert step_events(root) == before


def test_a_closed_check_takes_no_further_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _closed(tmp_path, monkeypatch, capsys)
    attempt_id = pilot_state.derive_state(root)["attempts"][-1]["attempt_id"]
    with pytest.raises(ValueError, match="^RUN_CHECKED"):
        pilot_state.append_event(root, "ARTIFACT_PUBLISHED", actor="controller", attempt_id=attempt_id, artifact_digest="sha256:" + "d" * 64, kind="scope-decision")


def test_a_check_run_is_no_source_of_anything_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _closed(tmp_path, monkeypatch, capsys)
    code, refused = _command(capsys, "select", root, "--drop", "1")
    assert (code, refused["code"]) == (2, "SELECTION_NOT_ACCEPTED"), refused
    for command in ("status", "report", "finish"):
        code, told = _command(capsys, command, root)
        assert code == 0 and "zephyr_file" not in told and "accepted" not in str(told.get("human_summary")), told
    assert not (root / "published").exists()
    report = json.loads((root / "report.json").read_text(encoding="utf-8"))
    assert not pult.pickable(report) and "collection" not in report  # nothing to choose from (select) and no file of the requests of a set
    later = _scan(root.parents[1], monkeypatch, "--docs", "docs/spec.md", "--cases", "cases/zephyr.csv", "--profile", "cases-only-v1")
    from tools import carry

    assert carry.repeat_verdict(later)["run_id"] is None


def test_the_next_scan_of_a_closed_check_starts_a_new_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _closed(tmp_path, monkeypatch, capsys)
    printed: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", printed.append)
    args = run_pipeline.build_parser().parse_args(["scan", "--project", str(root.parents[1]), "--module", "python-pytest", *CASES])
    assert run_pipeline.cmd_scan(args) == 0 and printed[-1]["run_root"] != str(root), printed[-1]


def test_the_answer_of_the_check_step_leads_to_finish(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    status = durable_status(_answered(tmp_path, monkeypatch, capsys))
    assert (status["state"], status["next"]["verb"]) == ("closure", "finish"), status


def test_a_check_of_a_document_closes_after_its_marking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _marked(tmp_path, monkeypatch, capsys)
    status = durable_status(root)
    assert (status["state"], status["next"]["verb"]) == ("closure", "finish"), status
    code, done = _command(capsys, "finish", root)
    assert code == 0 and done["reason_code"] == "CHECK_ONLY" and durable_status(root)["state"] == "done", done


def test_an_open_check_does_not_block_the_generation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _checked(tmp_path, monkeypatch)
    printed: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", printed.append)
    scan = ["scan", "--project", str(root.parents[1]), "--module", "python-pytest"]
    assert run_pipeline.cmd_scan(run_pipeline.build_parser().parse_args([*scan, *CASES])) == 2
    assert printed[-1]["reason"] == "SCAN_RUN_IN_PROGRESS" and "--check cases" in json.dumps(printed[-1], ensure_ascii=False), printed[-1]
    generation = [*scan, "--docs", "docs/spec.md", "--cases", "cases/zephyr.csv", "--profile", "cases-only-v1"]
    assert run_pipeline.cmd_scan(run_pipeline.build_parser().parse_args(generation)) == 0 and printed[-1]["run_root"] != str(root), printed[-1]


def test_a_project_changed_after_a_closed_check_is_not_its_drift(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _closed(tmp_path, monkeypatch, capsys)
    (root.parents[1] / "docs" / "spec.md").write_text(SPEC + "Ещё строка.\n", encoding="utf-8")
    _code, status = _command(capsys, "status", root)
    assert status["state"] == "done" and "drift" not in status, status


def test_a_changed_csv_names_the_scan_of_this_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch)
    (root.parents[1] / "cases" / "zephyr.csv").write_bytes((root.parents[1] / "cases" / "zephyr.csv").read_bytes() + b"\n")
    code, refused = stage_call(capsys, "prepare", root, "check:cases")
    assert (code, refused["code"]) == (2, "IMPORT_CSV_CHANGED"), refused
    assert "--check cases" in refused["fix"] and "--new-run" in refused["fix"], refused["fix"]


def test_a_check_larger_than_the_window_is_warned_before_the_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(step_limits, "DEFAULT_WINDOW", 100)  # the window the scan freezes: nothing of a check fits it
    root = _checked(tmp_path, monkeypatch)
    code, told = stage_call(capsys, "prepare", root, "check:cases")
    budget = told["result"]["budget"]
    assert code == 0 and not budget["fits"] and "окно модели" in budget["human"] and told["result"]["for_human"] == budget["human"], told


def test_the_size_of_a_check_is_measured_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch)
    told = [stage_call(capsys, "prepare", root, "check:cases")[1]["result"] for _ in range(2)][-1]
    assert told["budget"]["fits"] and "for_human" not in told, told
    rows = [json.loads(line) for line in (root / "step-sizes.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [row["step"] for row in rows] == ["check:cases"] and rows[0]["bytes"] == told["budget"]["bytes"] > 0, rows


def _report(capsys: pytest.CaptureFixture[str], root: Path) -> str:
    code, told = _command(capsys, "report", root)
    assert code == 0, told
    return Path(told["report_md"]).read_text(encoding="utf-8")


@pytest.mark.parametrize("closed", [_closed, lambda *at: _finished(*at, _marked(*at))], ids=["cases", "doc"])
def test_the_report_of_a_check_says_it_is_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], closed) -> None:
    said = _report(capsys, closed(tmp_path, monkeypatch, capsys))
    assert "Это прогон проверки: кейсов для Zephyr он не создаёт." in said, said
    assert "не проверен ревью" not in said and "Страницы приёмки нет" not in said, said


def test_the_report_of_a_check_of_cases_names_the_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _closed(tmp_path, monkeypatch, capsys)
    assert f"Ответ проверки: .pilot-runs/{root.name}/check-answer.txt" in _report(capsys, root)
    assert "## Главные вопросы аналитику\nНет." in (root / "check-answer.txt").read_text(encoding="utf-8")


def test_the_answer_text_hides_a_password(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch)
    stage_call(capsys, "prepare", root, "check:cases")
    write_slot(root, "check:cases", {"page": "## Главные вопросы\nThe password is Zorro2024"})
    assert stage_call(capsys, "submit", root, "check:cases")[0] == 0
    assert "Zorro2024" not in (root / "check-answer.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize(("flags", "stage"), [(CASES, "check:cases"), (DOC, "context-marker:baseline")], ids=["cases", "doc"])
def test_a_document_changed_while_a_check_waits_has_one_way_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                                                flags: tuple[str, ...], stage: str) -> None:
    root = _checked(tmp_path, monkeypatch, flags)
    asked = "check:cases" if flags == CASES else step_size.plan(root)["parts"][0]["stage"]
    assert stage_call(capsys, "prepare", root, asked)[0] == 0
    (root.parents[1] / "docs" / "spec.md").write_text(SPEC + "Ещё одно требование.\n", encoding="utf-8")
    command = _command(capsys, "status", root)[1]["drift"]["command"]  # the one command status prints
    printed: list[dict] = []
    with monkeypatch.context() as patch:
        patch.setattr(run_pipeline, "_print", printed.append)
        code = run_pipeline.main(_argv(command))
    scanned = printed[-1]
    assert code == 0, scanned
    new = Path(scanned["run_root"])
    assert new != root and durable_status(new)["next"] == {"verb": "prepare", "stage": stage}, scanned
    assert json.loads((new / "run-manifest.json").read_text(encoding="utf-8"))["scan_request"]["check"] == flags[1]


def _said_of_the_check(capsys: pytest.CaptureFixture[str], root: Path) -> tuple[str, str]:
    """``(the first line of «Итог» of the report, the file of the questions)`` of the run *root*."""
    code, told = _command(capsys, "report", root)
    assert code == 0, told
    total = (root / "report.md").read_text(encoding="utf-8").split("## Итог", 1)[1].split("##", 1)[0]
    return total.strip().splitlines()[0], (root / "questions-for-analyst.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("flags", [CASES, DOC], ids=["cases", "doc"])
def test_the_report_of_a_left_check_says_first_that_no_check_was_made(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], flags: tuple[str, ...]) -> None:
    """The report said only that a check makes no cases, and the file of the questions said there are none: read as «all is clean» (live review 27.12)."""
    root = _checked(tmp_path, monkeypatch, flags)
    assert _command(capsys, "finish", root, "--abandon", "LEFT_BEFORE_REVIEW")[0] == 0
    first, questions = _said_of_the_check(capsys, root)
    assert first == NOT_CHECKED and "вопросов нет" not in questions and "Проверки не было" in questions, (first, questions)


def test_the_report_of_an_unanswered_open_check_says_it_is_not_made_yet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first, questions = _said_of_the_check(capsys, _checked(tmp_path, monkeypatch))
    assert first == "Проверка ещё не сделана: ответа модели в этом прогоне пока нет." and "вопросов нет" not in questions, (first, questions)


def test_the_report_of_an_answered_check_says_what_it_said_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first, _questions = _said_of_the_check(capsys, _answered(tmp_path, monkeypatch, capsys))
    assert first == "Это прогон проверки: кейсов для Zephyr он не создаёт.", first


def test_the_refused_finish_of_an_unanswered_check_names_the_way_to_leave_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _checked(tmp_path, monkeypatch, DOC)
    _code, refused = _command(capsys, "finish", root)
    assert "--abandon LEFT_BEFORE_REVIEW" in refused["fix"] and " status " in refused["fix"], refused
