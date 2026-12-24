"""C20 step 3a, round 4 (the review of cfca270c): while the circle runs a drift is answered by the closing at every step of it, ``materialize --restore`` keeps the edit of a person,
a stand that is silent is read the same in the type and in the text, the question names the rest only as it knows it."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_p4_ingest import _args, _human_run, _ingest, _materialize, _out, _project, _with_restore
from tools import exec_commands, fixes, quarantine, stages
from tools import repair_circle as rc
from tools.stages import AUTOMATION, AUTOMATION_REVIEW, CLOSURE, DRIFT

# ---- N5-A: one question, «does the circle run», not a list of steps -----------------------------------------------------------------------------

CIRCLE_STEPS = [AUTOMATION, ("automation", "submit"), AUTOMATION_REVIEW, ("automation_review", "submit"), CLOSURE, DRIFT]


def _facts(step: tuple[str, str], **more) -> dict:
    return {"attempt_id": "A", "next_step": step, "policy_profile": "local-pilot-v1", "repair_circle": True, **more}


@pytest.mark.parametrize("step", CIRCLE_STEPS)
@pytest.mark.parametrize("what", [{"drift": {"changed": ["a.txt"]}}, {"repair_files": ["T.java (изменён)"]}, {"drift": {"changed": ["a.txt"]}, "repair_files": ["T.java (изменён)"]}])
def test_at_every_step_of_the_circle_a_drift_or_an_edit_is_answered_by_the_closing(step: tuple[str, str], what: dict) -> None:
    result = stages.next_action(_facts(step, **what))

    assert (result["state"], result["next"]["verb"], result["waiting_for"]) == ("closure", "finish", "human")
    assert "--new-run" not in result["recovery"] and "drift.command" not in result["recovery"] and "finish" in result["recovery"]


@pytest.mark.parametrize("step", CIRCLE_STEPS)
def test_a_run_without_a_circle_goes_on_as_it_did_at_a_drift(step: tuple[str, str]) -> None:
    result = stages.next_action(_facts(step, repair_circle=False, drift={"changed": ["a.txt"]}))

    assert (result["state"], result["next"]["verb"]) == ("drift", "scan")


def test_a_step_that_is_not_known_is_not_taken_by_the_circle() -> None:
    with_circle = stages.next_action(_facts(("unknown", None), drift={"changed": ["a.txt"]}))
    without = stages.next_action(_facts(("unknown", None), repair_circle=False, drift={"changed": ["a.txt"]}))

    assert with_circle == without


def test_a_run_whose_files_cannot_be_verified_is_not_sent_to_the_closing_by_the_circle() -> None:
    result = stages.next_action(_facts(DRIFT, stop_reason="EVIDENCE_UNVERIFIED", drift={"changed": ["a.txt"]}))

    assert (result["state"], result["next"]["verb"]) == ("drift", "scan")


def test_a_closed_run_is_done_whatever_the_circle_and_the_drift_say() -> None:
    result = stages.next_action({**_facts(CLOSURE, drift={"changed": ["a.txt"]}), "next_step": None})

    assert result["state"] == "done"


def test_the_recovery_of_the_closing_for_a_drift_gives_one_way_out() -> None:
    recovery = stages._RECOVERY["files_repair"]

    assert "finish" in recovery and "--new-run" not in recovery and "drift.command" not in recovery


# ---- N5-B: materialize --restore keeps what it replaces ----------------------------------------------------------------------------------------

def _restored(tmp_path: Path, capsys, edit: bytes):
    project, run_root, _attempt_id = _project(tmp_path)
    _materialize(project, run_root, capsys)
    target = project / "tests" / "test_generated.py"
    original = target.read_bytes()
    target.write_bytes(edit)
    code = exec_commands.cmd_materialize(_with_restore(_args(project, run_root)))
    return project, run_root, target, original, code, _out(capsys)


def test_a_file_edited_by_a_person_is_copied_into_the_run_before_it_is_written_again(tmp_path: Path, capsys) -> None:
    edit = b"# my own version\n"

    _project_dir, run_root, target, original, code, output = _restored(tmp_path, capsys, edit)

    assert code == 0 and target.read_bytes() == original and output["files_restored"] == ["tests/test_generated.py"]
    kept = run_root / "replaced" / "tests" / "test_generated.py"
    assert kept.read_bytes() == edit and output["files_kept"] == {"tests/test_generated.py": kept.relative_to(run_root).as_posix()}
    assert "Ваш вариант сохранён" in output["kept_note"] and kept.relative_to(run_root).as_posix() in output["kept_note"]


def test_a_second_restore_keeps_the_new_edit_under_a_number_and_does_not_lose_the_first(tmp_path: Path, capsys) -> None:
    project, run_root, target, _original, _code, _output = _restored(tmp_path, capsys, b"# the first edit\n")
    target.write_bytes(b"# the second edit\n")

    code = exec_commands.cmd_materialize(_with_restore(_args(project, run_root)))
    output = _out(capsys)

    assert code == 0
    assert (run_root / "replaced" / "tests" / "test_generated.py").read_bytes() == b"# the first edit\n"
    second = run_root / "replaced" / "tests" / "test_generated.2.py"
    assert second.read_bytes() == b"# the second edit\n" and output["files_kept"]["tests/test_generated.py"] == second.relative_to(run_root).as_posix()


def test_a_file_that_is_gone_has_no_copy_and_is_written_again(tmp_path: Path, capsys) -> None:
    project, run_root, _target, original, _code, _output = _restored(tmp_path, capsys, b"x")
    target = project / "tests" / "test_generated.py"
    target.unlink()

    code = exec_commands.cmd_materialize(_with_restore(_args(project, run_root)))
    output = _out(capsys)

    assert code == 0 and target.read_bytes() == original and "files_kept" not in output and "kept_note" not in output


def test_a_file_as_materialize_wrote_it_is_left_alone_and_has_no_copy(tmp_path: Path, capsys) -> None:
    project, run_root, _target, _original, _code, _output = _restored(tmp_path, capsys, b"x")

    code = exec_commands.cmd_materialize(_with_restore(_args(project, run_root)))
    output = _out(capsys)

    assert code == 0 and "files_restored" not in output and "files_kept" not in output and sorted(path.name for path in (run_root / "replaced").rglob("*") if path.is_file()) == ["test_generated.py"]


def test_the_copy_is_made_of_a_file_whose_bytes_are_not_the_recorded_and_of_no_other(tmp_path: Path) -> None:
    import hashlib

    project = tmp_path / "project"
    anchor = project / "tests"
    anchor.mkdir(parents=True)
    root = project / ".pilot-runs" / "r"
    root.mkdir(parents=True)
    target = anchor / "T.py"
    target.write_bytes(b"as written\n")
    wrote = "sha256:" + hashlib.sha256(b"as written\n").hexdigest()

    assert exec_commands._keep_replaced(project, root, anchor, target, "tests/T.py", wrote) is None and not (root / "replaced").exists()
    target.write_bytes(b"as edited\n")
    assert exec_commands._keep_replaced(project, root, anchor, target, "tests/T.py", wrote) == "replaced/tests/T.py"
    target.unlink()
    assert exec_commands._keep_replaced(project, root, anchor, target, "tests/T.py", wrote) is None


def test_where_the_copy_cannot_be_made_the_file_is_not_touched_and_is_named(tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import confined_output

    def refuse(*_args, **_kwargs):
        raise confined_output.OutputConfinementError("no room")

    project, run_root, _target, _original, _code, _output = _restored(tmp_path, capsys, b"# first\n")
    target = project / "tests" / "test_generated.py"
    target.write_bytes(b"# mine\n")
    monkeypatch.setattr(confined_output, "create_confined_bytes_exclusive", refuse)

    code = exec_commands.cmd_materialize(_with_restore(_args(project, run_root)))
    output = _out(capsys)

    assert code == 0 and target.read_bytes() == b"# mine\n" and output["files_not_restorable"] == ["tests/test_generated.py"] and "files_restored" not in output


def test_the_copies_are_written_only_inside_the_run_folder(tmp_path: Path, capsys) -> None:
    project, run_root, _target, _original, _code, output = _restored(tmp_path, capsys, b"# mine\n")

    assert all(not Path(value).is_absolute() and ".." not in Path(value).parts and (run_root / value).resolve().is_relative_to((run_root / "replaced").resolve())
               for value in output["files_kept"].values())
    assert [path.relative_to(project).as_posix() for path in project.rglob("test_generated*.py") if run_root not in path.parents] == ["tests/test_generated.py"]


def test_the_run_goes_on_to_a_passing_ingest_after_a_restore_that_kept_an_edit(tmp_path: Path, capsys) -> None:
    from tools import run_pipeline

    project, run_root, _attempt_id = _project(tmp_path)
    printed = _materialize(project, run_root, capsys)
    target = project / "tests" / "test_generated.py"
    target.write_bytes(target.read_bytes() + b"\n# by hand\n")
    assert exec_commands.cmd_materialize(_with_restore(_args(project, run_root))) == 0
    _out(capsys)
    assert (run_root / "replaced" / "tests" / "test_generated.py").is_file()

    status = run_pipeline.status_result(project, run_root.name)
    assert status["state"] == "human_run" and not status.get("evidence_errors")
    assert _human_run(project, printed).returncode == 0
    code, output = _ingest(project, run_root, capsys)

    assert code == 0 and output["verdict"] == "PASS" and output["accepted"] is True, output


def test_the_refusal_after_an_edit_says_the_edit_is_kept_by_the_command_it_advises(tmp_path: Path, capsys) -> None:
    project, run_root, _attempt_id = _project(tmp_path)
    printed = _materialize(project, run_root, capsys)
    target = project / "tests" / "test_generated.py"
    target.write_bytes(target.read_bytes() + b"\n# by hand\n")
    assert _human_run(project, printed).returncode == 0

    code, output = _ingest(project, run_root, capsys)

    assert code == 2 and output["reason"] == "INGEST_TESTS_CHANGED" and "ваши правки сохранятся в" in output["fix"] and "replaced" in output["fix"]


def test_the_fix_of_the_refusal_and_the_guide_say_the_same_words() -> None:
    guide = (Path(__file__).resolve().parent.parent / "HOW-TO-USE-AUTOTESTS.md").read_text(encoding="utf-8")

    assert "ваши правки сохранятся в" in fixes.FIXES["INGEST_TESTS_CHANGED"]
    assert any("--restore" in line and "сохранятся в" in line and "replaced" in line for line in guide.splitlines())


# ---- N16: a stand that is silent is read in the text too -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("message", ["SETUP-S1 failed: java.net.ConnectException: Connection refused", "wrapped: java.net.http.HttpTimeoutException: request timed out",
                                     "Caused by: java.net.SocketTimeoutException: Read timed out"])
def test_a_set_up_that_wraps_a_network_error_is_a_silent_stand(message: str) -> None:
    assert quarantine.stand_is_silent("com.x.OwnersTest$SetupFailed", message) and quarantine.stand_key("com.x.OwnersTest$SetupFailed", message) == "нет соединения"


@pytest.mark.parametrize("message", ["SETUP-S1 failed: HTTP 500, body: java.net.ConnectException: db down", "SETUP-S1 failed: HTTP 403, body: {}", "x", ""])
def test_a_message_with_an_answer_of_the_application_is_no_silent_stand_whatever_its_body_says(message: str) -> None:
    assert not quarantine.stand_is_silent("com.x.OwnersTest$SetupFailed", message)


def test_a_wrapped_network_error_is_not_offered_for_a_repair_and_is_named_the_stand() -> None:
    wrapped = {"nodeid": "f::1", "failure_class": "setup", "failure_type": "com.x.OwnersTest$SetupFailed", "message": "SETUP-S1 failed: java.net.ConnectException: Connection refused", "place": "A.java:1"}
    plain = {"nodeid": "f::2", "failure_class": "setup", "failure_type": "com.x.OwnersTest$SetupFailed", "message": "SETUP-S2 failed: HTTP 403, body: {}", "place": "A.java:1"}

    assert [row["nodeid"] for row in rc.selected_rows([wrapped, plain])] == ["f::2"] and rc.rest_kinds([wrapped, plain]) == {"stand": 1}
    assert exec_commands._failure_classes({"failed_methods": [wrapped, plain]}) == {"failure_classes": {"stand": 1, "setup": 1}}


# ---- N17: the question names the rest as it knows it ------------------------------------------------------------------------------------------

def test_a_question_that_was_not_told_the_kinds_of_the_rest_does_not_call_it_a_check() -> None:
    document = {"groups": [{"class": "setup", "count": 3, "message": "", "answer_code": 403}], "groups_omitted": 0, "selected_count": 3}

    asked = rc.question(document, failed=9, total=9, repair="R", close="F")["text"]

    assert "проверка не сошлась" not in asked and "6 — падения другого вида, их починка не трогает" in asked
