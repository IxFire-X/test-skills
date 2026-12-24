"""C20 step 3a: the two stages of the repair — what ``status`` names, what ``prepare`` gives the model, what ``submit`` refuses and records, and that nothing is written to the project.

The fixture project is Python: its failures are given the class of a failed set-up, and ``checked_files`` — the guard, which reads Java alone — is replaced, so that a test says
what the guard says; what the guard says of a file is the business of ``test_repair_circle`` and ``test_autotest_guard``."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tests.helpers import prepare_stage, submit_stage
from tests.helpers_mode_b import durable_status
from tests.p4_flow import ingest, materialize, word, write_report
from tests.test_exec_prepares import _project
from tests.test_repair_offer import REPORT, _as_setup, _failing
from tools import pilot_state, repair_circle


@pytest.fixture()
def offered(tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch):
    """The first run failed in the set-up and ``ingest`` left the attempt open: ``(project, run_root, attempt_id)``."""
    _as_setup(monkeypatch)
    monkeypatch.setattr(repair_circle, "REPAIR_OFFERED", True)
    monkeypatch.setattr(repair_circle, "checked_files", lambda *args, **kwargs: {"violations": [], "shown": [], "helpers": [], "shared": []})
    project, run_root, attempt_id = _project(tmp_path)
    printed = materialize(project, run_root, capsys)
    write_report(project / REPORT, _failing(word(printed)))
    code, output = ingest(project, run_root, capsys)
    assert code == 0 and output["finalization"] == "open"
    return project, run_root, attempt_id


def _tree(project: Path) -> dict[str, str]:
    return {path.relative_to(project).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(project.rglob("*")) if path.is_file() and ".pilot-runs" not in path.parts}


def _input(run_root: Path, attempt_id: str) -> dict:
    return pilot_state.read_attempt_receipt(run_root, attempt_id, "repair-input", "ARTIFACT_PUBLISHED")["record"]["payload"]


def _generated(run_root: Path, attempt_id: str) -> dict:
    from tools.run_report import automation_artifact

    return automation_artifact(run_root, pilot_state.derive_state(run_root)["events"])["artifacts"]["generated_files"][0]


def _quote(run_root: Path, attempt_id: str) -> str:
    document = pilot_state.read_effective_canonical(run_root, attempt_id)["document"]
    requirements, case_texts = repair_circle.requirement_texts(document)
    group = _input(run_root, attempt_id)["groups"][0]
    texts = requirements.get(group["cases"][0]) or [case_texts[group["cases"][0]]]
    return texts[0][:20]


def _answer(run_root: Path, attempt_id: str, *, side: str = "test", changed: bool = True, **mistakes) -> dict:
    group = _input(run_root, attempt_id)["groups"][0]
    file = _generated(run_root, attempt_id)
    verdict = {"group": group["group"], "side": side, "case_id": group["cases"][0], "quote": _quote(run_root, attempt_id), "reason": "the test sends no date"}
    files = [{"file_id": file["file_id"], "path": file["path"], "content": file["content"] + ("\n# changed\n" if changed else "")}] if changed else []
    artifacts = {"verdicts": [verdict], "files": files, **mistakes}
    return {"schema_version": "5.0.0", "stage": "tc-to-autotest-repair", "artifacts": artifacts, "warnings": []}


def _review(verdict: str = "ПРИНЯТЬ", agree: bool = True) -> dict:
    return {"schema_version": "5.0.0", "stage": "autotest-reviewer-repair", "warnings": [],
            "artifacts": {"repair_review": {"verdict": verdict, "reason": "the change moves the request, not the check", "group_reviews": [{"group": "G1", "agree": agree, "reason": "yes"}]}}}


FRESH = ("--fresh-context", "yes", "--invocation-id", "reviewer-session")


def test_status_names_the_repair_after_an_ingest_that_left_the_attempt_open(offered) -> None:
    _project_dir, run_root, _attempt_id = offered

    status = durable_status(run_root)

    assert status["state"] == "automation" and status["next"] == {"verb": "prepare", "stage": "tc-to-autotest:repair"}
    assert status["waiting_for"] == "human"  # the question stands: an agent that goes on by status does not begin a repair that the person has not asked for


def test_status_of_the_open_attempt_says_how_to_close_it_as_it_is(offered) -> None:
    _project_dir, run_root, _attempt_id = offered

    status = durable_status(run_root)

    assert "finish" in status["close_now"] and str(run_root.name) in status["close_now"]


def test_an_answer_of_the_application_says_that_the_second_model_did_not_check_it(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id, side="application", changed=False))

    assert durable_status(run_root)["repair_note"] == repair_circle.EMPTY_REPAIR_NOTE


def _written(project: Path, run_root: Path, attempt_id: str) -> Path:
    """The file of the generated test as materialize wrote it into the project."""
    return next(path for path in project.rglob(Path(_generated(run_root, attempt_id)["path"]).name) if ".pilot-runs" not in path.parts)


def _model_requests(run_root: Path) -> int:
    return sum(1 for event in pilot_state.derive_state(run_root)["events"] if event["event_type"] == "MODEL_REQUESTED" and str(event.get("stage_instance_id")).endswith(":repair"))


def test_a_test_file_edited_after_the_run_is_named_and_the_model_is_not_asked(offered) -> None:
    project, run_root, attempt_id = offered
    path = _written(project, run_root, attempt_id)
    path.write_text(path.read_text(encoding="utf-8") + "\n# edited by hand\n", encoding="utf-8")

    code, output = prepare_stage(run_root, "tc-to-autotest:repair")

    assert code != 0 and "REPAIR_FILES_CHANGED" in str(output) and f"{path.name} (изменён)" in str(output) and "finish" in str(output)
    assert "restore" not in str(output) and _model_requests(run_root) == 0  # the edit of a person is not erased by an advice of the package


def test_a_test_file_deleted_after_the_run_is_named_and_the_model_is_not_asked(offered) -> None:
    project, run_root, attempt_id = offered
    path = _written(project, run_root, attempt_id)
    path.unlink()

    code, output = prepare_stage(run_root, "tc-to-autotest:repair")

    assert code != 0 and f"{path.name} (удалён)" in str(output) and _model_requests(run_root) == 0


def test_the_stages_are_unknown_while_the_circle_is_off(offered, monkeypatch: pytest.MonkeyPatch) -> None:
    _project_dir, run_root, _attempt_id = offered
    monkeypatch.setattr(repair_circle, "REPAIR_OFFERED", False)

    code, output = prepare_stage(run_root, "tc-to-autotest:repair")

    assert code != 0 and "STAGE_UNKNOWN" in str(output)


def test_prepare_gives_the_repairer_its_input_and_the_tests_that_ran(offered) -> None:
    _project_dir, run_root, attempt_id = offered

    code, output = prepare_stage(run_root, "tc-to-autotest:repair", "--model-id", "model-repair")

    assert code == 0, output
    paths = " ".join(output["result"]["read"]["head"])
    assert f"{attempt_id}.repair-input.json" in paths
    request = pilot_state.read_model_request(run_root, attempt_id, "tc-to-autotest:repair", next(
        event["artifact_digest"] for event in pilot_state.derive_state(run_root)["events"] if event["event_type"] == "MODEL_REQUESTED" and event["stage_instance_id"] == "tc-to-autotest:repair"))
    assert request["input_digests"] == [pilot_state.read_attempt_receipt(run_root, attempt_id, "repair-input", "ARTIFACT_PUBLISHED")["record"]["digest"]]


def test_a_good_answer_is_recorded_with_the_digests_the_code_fills_and_the_project_is_not_touched(offered) -> None:
    project, run_root, attempt_id = offered
    before = _tree(project)
    prepare_stage(run_root, "tc-to-autotest:repair")

    code, output = submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))

    assert code == 0, output
    recorded = repair_circle.answer_of(run_root, attempt_id)
    assert recorded["repair_input_digest"].startswith("sha256:") and recorded["files"][0]["content_digest"].startswith("sha256:")
    assert _tree(project) == before


def test_the_status_after_the_repairer_names_its_reviewer_and_after_the_reviewer_the_finish(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))
    assert durable_status(run_root)["next"] == {"verb": "prepare", "stage": "autotest-reviewer:repair"}

    assert prepare_stage(run_root, "autotest-reviewer:repair", *FRESH)[0] == 0
    code, output = submit_stage(run_root, "autotest-reviewer:repair", _review())

    assert code == 0, output
    status = durable_status(run_root)
    assert status["state"] == "closure" and status["next"]["verb"] == "finish"


def test_the_reviewer_reads_the_change_the_code_built(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))

    code, output = prepare_stage(run_root, "autotest-reviewer:repair", *FRESH)

    assert code == 0, output
    view = next(Path(path) for path in output["result"]["read"]["head"] if path.endswith(".repair.md"))
    text = view.read_text(encoding="utf-8")
    assert "Кто прав" in text and "правщик — тест" in text and "+# changed" in text


def test_an_answer_without_the_verdict_of_the_setup_group_is_refused_and_nothing_is_written(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    answer = _answer(run_root, attempt_id)
    answer["artifacts"]["verdicts"] = []

    code, output = submit_stage(run_root, "tc-to-autotest:repair", answer)

    assert code != 0 and "REPAIR_VERDICT_MISSING" in str(output)
    assert repair_circle.answer_of(run_root, attempt_id) is None


def test_a_quote_that_is_not_in_the_requirement_is_refused(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    answer = _answer(run_root, attempt_id)
    answer["artifacts"]["verdicts"][0]["quote"] = "the owner must own a pet and a house"

    code, output = submit_stage(run_root, "tc-to-autotest:repair", answer)

    assert code != 0 and "REPAIR_VERDICT_QUOTE" in str(output)


def test_the_application_verdict_with_no_file_is_an_answer_with_no_reviewer(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")

    code, output = submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id, side="application", changed=False))

    assert code == 0, output
    status = durable_status(run_root)
    assert status["next"]["verb"] == "finish" and status["state"] == "closure"


def test_a_reviewer_that_does_not_agree_with_a_group_called_the_tests_cannot_accept(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))
    prepare_stage(run_root, "autotest-reviewer:repair", *FRESH)

    code, output = submit_stage(run_root, "autotest-reviewer:repair", _review(agree=False))

    assert code != 0 and "REPAIR_REVIEW_ACCEPT_DISAGREE" in str(output)


def test_a_reviewer_may_reject_and_the_rejection_is_recorded(offered) -> None:
    _project_dir, run_root, _attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, _attempt_id))
    prepare_stage(run_root, "autotest-reviewer:repair", *FRESH)

    code, output = submit_stage(run_root, "autotest-reviewer:repair", _review(verdict="ОТКЛОНИТЬ", agree=False))

    assert code == 0, output


def test_the_reviewer_of_the_same_session_as_the_repairer_is_refused(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair", "--invocation-id", "one-session")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))

    code, output = prepare_stage(run_root, "autotest-reviewer:repair", "--fresh-context", "yes", "--invocation-id", "one-session")

    assert code != 0 and "INDEPENDENCE_UNVERIFIED" in str(output)


def test_the_second_refusal_of_the_repairer_leaves_finish_as_the_way_out(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    bad = _answer(run_root, attempt_id)
    bad["artifacts"]["verdicts"] = []
    assert submit_stage(run_root, "tc-to-autotest:repair", bad)[0] != 0

    again = {**bad, "warnings": ["a second bad answer"]}  # the very same file spends nothing (V24)
    assert submit_stage(run_root, "tc-to-autotest:repair", again, "--transport-attempts", "2")[0] != 0

    status = durable_status(run_root)
    assert status["next"]["verb"] == "finish" and "починка не принята" in status["recovery"]


def _whole_circle(run_root: Path, attempt_id: str) -> None:
    assert prepare_stage(run_root, "tc-to-autotest:repair")[0] == 0
    assert submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))[0] == 0
    assert prepare_stage(run_root, "autotest-reviewer:repair", *FRESH)[0] == 0
    assert submit_stage(run_root, "autotest-reviewer:repair", _review())[0] == 0


def _events(run_root: Path, kind: str) -> list[dict]:
    return [event for event in pilot_state.derive_state(run_root)["events"] if event["event_type"] == kind]


def test_u8_the_whole_circle_starts_no_second_run(offered) -> None:
    _project_dir, run_root, attempt_id = offered

    _whole_circle(run_root, attempt_id)

    assert len(_events(run_root, "EXECUTION_STARTED")) == 1


def test_nothing_is_written_into_the_project(offered) -> None:
    project, run_root, attempt_id = offered
    before = _tree(project)

    _whole_circle(run_root, attempt_id)

    assert _tree(project) == before


def test_u6_the_command_the_human_was_given_is_not_touched(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    command = pilot_state.read_attempt_receipt(run_root, attempt_id, "materialization-command", "ARTIFACT_PUBLISHED")["record"]

    _whole_circle(run_root, attempt_id)

    assert pilot_state.read_attempt_receipt(run_root, attempt_id, "materialization-command", "ARTIFACT_PUBLISHED")["record"] == command


def test_u7_an_accept_of_other_bytes_than_the_repairers_answer_is_refused(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))
    prepare_stage(run_root, "autotest-reviewer:repair", *FRESH)
    answer = _review()
    answer["artifacts"]["repair_review"]["repair_digest"] = "sha256:" + "0" * 64

    code, output = submit_stage(run_root, "autotest-reviewer:repair", answer)

    assert code != 0 and "repair_digest" in str(output)
    assert not _events(run_root, "MODEL_RESPONSE_RECEIVED")[-1]["stage_instance_id"] == "autotest-reviewer:repair"


def test_u7_the_digest_the_code_put_is_the_one_of_the_answer_the_reviewer_read(offered) -> None:
    _project_dir, run_root, attempt_id = offered

    _whole_circle(run_root, attempt_id)

    sent = [event for event in _events(run_root, "MODEL_RESPONSE_RECEIVED") if event["stage_instance_id"] == "tc-to-autotest:repair"][-1]
    reviewed = [event for event in _events(run_root, "MODEL_RESPONSE_RECEIVED") if event["stage_instance_id"] == "autotest-reviewer:repair"][-1]
    stored = pilot_state.read_model_stage_artifact(run_root, attempt_id, "autotest-reviewer:repair", reviewed["artifact_digest"])["artifact"]
    assert stored["artifacts"]["repair_review"]["repair_digest"] == sent["artifact_digest"]


def test_u10_a_finished_circle_is_not_asked_again(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    _whole_circle(run_root, attempt_id)
    requests = len(_events(run_root, "MODEL_REQUESTED"))

    code, output = prepare_stage(run_root, "tc-to-autotest:repair")

    assert code == 0 and output["result"]["answered"] is True and len(_events(run_root, "MODEL_REQUESTED")) == requests


def test_the_finish_after_the_circle_closes_the_attempt_by_the_result_of_the_first_run(offered, capsys) -> None:
    from tests.helpers_mode_b import finish_run

    project, run_root, attempt_id = offered
    _whole_circle(run_root, attempt_id)
    capsys.readouterr()

    code, output = finish_run(project, run_root, capsys)

    assert code == 1 and output["accepted"] is False and pilot_state.derive_state(run_root)["attempts"][-1]["state"] == "TERMINAL"
    assert len(_events(run_root, "EXECUTION_STARTED")) == 1


def test_the_report_after_the_circle_counts_the_two_calls_and_keeps_the_first_run_as_it_was(offered, capsys) -> None:
    import json
    from types import SimpleNamespace

    from tools.run_pipeline import cmd_report

    def written() -> dict:
        code = cmd_report(SimpleNamespace(project=str(project), run=run_root.name))
        assert code == 0
        return json.loads(Path(json.loads(capsys.readouterr().out)["report_json"]).read_text(encoding="utf-8"))

    project, run_root, attempt_id = offered
    before = written()

    _whole_circle(run_root, attempt_id)
    after = written()

    assert [row["stage"] for row in after["model_calls"]][-2:] == ["tc-to-autotest:repair", "autotest-reviewer:repair"] and after["model_totals"]["calls"] == before["model_totals"]["calls"] + 2
    assert all(after[key] == before[key] for key in ("autotest_review_notes", "review_notes", "autotest_assertions", "execution_stats"))
    assert after["counts"]["execution"] == before["counts"]["execution"] == "FAIL" and after["counts"]["model_calls"] == before["counts"]["model_calls"] + 2


def test_the_reviewer_of_the_repair_is_asked_for_the_statement_of_its_session(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))

    code, output = prepare_stage(run_root, "autotest-reviewer:repair")

    assert code != 0 and "FRESH_CONTEXT_REQUIRED" in str(output)


def test_a_dry_run_of_a_good_answer_records_nothing(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")

    code, output = submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id), "--dry-run")

    assert code == 0, output
    assert not [event for event in _events(run_root, "MODEL_RESPONSE_RECEIVED") if event["stage_instance_id"] == "tc-to-autotest:repair"]


def test_a_dry_run_of_a_bad_answer_is_refused_and_records_nothing(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    answer = _answer(run_root, attempt_id)
    answer["artifacts"]["verdicts"] = []

    code, output = submit_stage(run_root, "tc-to-autotest:repair", answer, "--dry-run")

    assert code != 0 and "REPAIR_VERDICT_MISSING" in str(output)
    assert not [event for event in _events(run_root, "MODEL_RESPONSE_RECEIVED") if event["stage_instance_id"] == "tc-to-autotest:repair"]


def test_a_repair_that_does_not_read_back_is_refused_where_the_view_for_the_reviewer_is_built(offered, monkeypatch: pytest.MonkeyPatch) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))
    monkeypatch.setattr(repair_circle, "review_view_bytes", lambda *_args: (_ for _ in ()).throw(KeyError("repair-input")))

    code, output = prepare_stage(run_root, "autotest-reviewer:repair", *FRESH)

    assert code != 0 and "REPAIR_INPUT_UNREADABLE" in str(output) and "finish" in str(output)


# ---- round 2 (the review of 55404583): a drift, an ingest asked again, the session of the reviewer, the report -------------------------------

def test_a_project_changed_after_the_run_gives_the_closing_in_status_and_no_repair_begins(offered) -> None:
    from tools import run_pipeline

    project, run_root, attempt_id = offered
    (project / "late.txt").write_text("late\n", encoding="utf-8")

    status = run_pipeline.status_result(project, run_root.name)
    code, output = prepare_stage(run_root, "tc-to-autotest:repair")

    assert status["state"] == "closure" and status["next"]["verb"] == "finish" and status["waiting_for"] == "human" and "finish" in status["next_command"]
    assert "починка не начнётся" in status["recovery"] and "finish" in status["recovery"] and "ingest откажет" not in status["recovery"]
    assert code != 0 and "REPAIR_FILES_CHANGED" in str(output) and "late.txt" in str(output) and _model_requests(run_root) == 0


def test_an_ingest_asked_again_after_the_project_changed_closes_the_attempt_and_offers_no_repair(offered, capsys) -> None:
    project, run_root, attempt_id = offered
    (project / "late.txt").write_text("late\n", encoding="utf-8")

    code, output = ingest(project, run_root, capsys)

    assert "repair" not in output and output["finalization"] == "complete" and output["accepted"] is False
    assert pilot_state.derive_state(run_root)["attempts"][-1]["state"] == "TERMINAL" and _model_requests(run_root) == 0


def test_an_ingest_asked_again_after_the_circle_began_says_where_it_stands_and_asks_nothing(offered, capsys) -> None:
    project, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))

    code, output = ingest(project, run_root, capsys)

    assert code == 0 and output["finalization"] == "open" and output["repair"]["state"]["generator"] == "ответил" and "уже начата" in output["repair"]["text"]
    assert "Починить эти тесты?" not in output["repair"]["text"] and "finish" in output["repair"]["close"]
    assert pilot_state.derive_state(run_root)["attempts"][-1]["state"] != "TERMINAL"


def test_a_reviewer_that_is_a_session_that_wrote_the_tests_is_refused_whatever_session_it_was(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))
    writer = sorted(repair_circle.generator_labels(run_root, attempt_id))[0]

    code, output = prepare_stage(run_root, "autotest-reviewer:repair", "--fresh-context", "yes", "--invocation-id", writer)

    assert code != 0 and "INDEPENDENCE_UNVERIFIED" in str(output)
    assert not [event for event in _events(run_root, "MODEL_REQUESTED") if event["stage_instance_id"] == "autotest-reviewer:repair"]


def _report(project: Path, run_root: Path, capsys) -> dict:
    import json
    from types import SimpleNamespace

    from tools.run_pipeline import cmd_report

    capsys.readouterr()
    assert cmd_report(SimpleNamespace(project=str(project), run=run_root.name)) == 0
    return json.loads(Path(json.loads(capsys.readouterr().out)["report_json"]).read_text(encoding="utf-8"))


def test_a_review_that_is_not_fresh_has_the_label_of_the_code_and_the_report_says_self(offered, capsys) -> None:
    from tools.run_report import _repair_lines

    project, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))
    code, output = prepare_stage(run_root, "autotest-reviewer:repair", "--fresh-context", "no", "--accept-self-review", "--invocation-id", "some-host-label")
    assert code == 0, output
    asked = [event for event in _events(run_root, "MODEL_REQUESTED") if event["stage_instance_id"] == "autotest-reviewer:repair"][-1]
    assert pilot_state.read_model_request(run_root, attempt_id, "autotest-reviewer:repair", asked["artifact_digest"])["invocation_id"] == repair_circle.SELF_LABEL

    report = _report(project, run_root, capsys)

    assert report["repair"]["self"] is True and len(report["repair"]["files"]) == 1
    assert "(SELF)" in "\n".join(_repair_lines(report))


def test_the_report_names_a_group_the_model_called_the_applications_without_its_quotation_and_says_no_second_model_saw_it(offered, capsys) -> None:
    from tools.run_report import _repair_lines

    project, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    assert submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id, side="application", changed=False))[0] == 0

    report = _report(project, run_root, capsys)

    verdict = report["repair"]["verdicts"][0]
    text = "\n".join(_repair_lines(report))
    assert verdict["side"] == "application" and verdict["of"] in ("requirement", "case") and verdict["quote"] not in text  # no second model: no quotation put before the person
    assert "виновато приложение" in text and "Вторая модель: не проверяла" in text


def test_the_report_of_an_open_attempt_says_how_many_tests_failed(offered, capsys) -> None:
    import json
    from types import SimpleNamespace

    from tools.run_pipeline import cmd_report
    from tools.run_report import _tests_clause

    project, run_root, attempt_id = offered
    assert cmd_report(SimpleNamespace(project=str(project), run=run_root.name)) == 0
    report = json.loads(Path(json.loads(capsys.readouterr().out)["report_json"]).read_text(encoding="utf-8"))

    assert "упали 1 из 1" in _tests_clause(report) and "попытка не закрыта" in _tests_clause(report)


def test_the_verdict_of_the_application_stays_in_the_report_after_the_finish(offered, capsys) -> None:
    from tests.helpers_mode_b import finish_run

    project, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    assert submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id, side="application", changed=False))[0] == 0
    assert durable_status(run_root)["next"]["verb"] == "finish"
    finish_run(project, run_root, capsys)

    report = _report(project, run_root, capsys)

    assert pilot_state.derive_state(run_root)["attempts"][-1]["state"] == "TERMINAL"
    assert [row["side"] for row in report["repair"]["verdicts"]] == ["application"] and report["repair"]["files"] == []


def test_the_repairer_reads_the_cases_of_its_groups_in_files_of_its_own_and_the_files_of_a_review_keep_their_names(offered) -> None:
    import json

    _project_dir, run_root, _attempt_id = offered

    code, output = prepare_stage(run_root, "tc-to-autotest:repair")

    assert code == 0, output
    rows = json.loads(Path(output["result"]["read"]["list_path"]).read_text(encoding="utf-8"))["files"]
    views = [Path(row["path"]).name for row in rows if row.get("basis") in ("вид кейсов", "таблицы", "код")]
    assert views and all(".repair." in name for name in views), views


# ---- round 3: what was decided is what is written -------------------------------------------------------------------------------------------

def test_the_verdict_of_the_reviewer_is_in_the_state_and_in_the_report_after_the_circle(offered, capsys) -> None:
    from tools.run_report import _repair_lines

    project, run_root, attempt_id = offered
    _whole_circle(run_root, attempt_id)

    report = _report(project, run_root, capsys)

    assert repair_circle.repair_state(run_root, attempt_id)["verdict"] == "ПРИНЯТЬ"
    assert "ревьюер ответил: ПРИНЯТЬ" in repair_circle.state_text(repair_circle.repair_state(run_root, attempt_id))
    text = "\n".join(_repair_lines(report))
    assert "Готовая правка — вторая модель приняла." in text and "> ```diff" in text and "ревью нет" not in text


def test_the_disagreement_of_the_reviewer_is_in_the_report_and_in_the_state(offered, capsys) -> None:
    from tools.run_report import _repair_lines

    project, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))
    prepare_stage(run_root, "autotest-reviewer:repair", *FRESH)
    code, output = submit_stage(run_root, "autotest-reviewer:repair", _review("ОТКЛОНИТЬ", agree=False))
    assert code == 0, output

    report = _report(project, run_root, capsys)

    assert repair_circle.repair_state(run_root, attempt_id)["disagree"] == ["G1"]
    assert "не согласен с группами G1" in repair_circle.state_text(repair_circle.repair_state(run_root, attempt_id))
    text = "\n".join(_repair_lines(report))
    assert "виноват тест" in text and "Вторая модель: не согласна" in text and "Вторая модель правку не приняла:" in text and "```" not in text


def test_the_reviewer_of_the_repair_reads_the_verdicts_of_the_groups_in_its_view(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))

    code, output = prepare_stage(run_root, "autotest-reviewer:repair", *FRESH)

    assert code == 0, output.get("message") or output
    view = next(Path(path) for path in output["result"]["read"]["head"] if path.endswith(".repair.md"))
    assert "G1 (" in view.read_text(encoding="utf-8") and "правщик — тест" in view.read_text(encoding="utf-8")


# ---- round 3: a drift or an edit while the circle runs is answered by the closing, and no advice erases the edit of a person ----------------------

def test_a_drift_found_by_an_ingest_asked_again_after_the_circle_began_is_answered_by_the_closing_in_status(offered, capsys) -> None:
    from tools import run_pipeline

    project, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))
    (project / "late.txt").write_text("late\n", encoding="utf-8")
    ingest(project, run_root, capsys)

    status = run_pipeline.status_result(project, run_root.name)

    assert status["state"] == "closure" and status["next"]["verb"] == "finish" and status["waiting_for"] == "human" and "finish" in status["next_command"]
    assert "restore" not in str(status) and "--new-run" not in status["next_command"]


def test_a_test_file_edited_after_the_question_is_answered_by_the_closing_in_status_and_no_advice_erases_the_edit(offered) -> None:
    from tools import run_pipeline

    project, run_root, attempt_id = offered
    path = _written(project, run_root, attempt_id)
    path.write_text(path.read_text(encoding="utf-8") + "\n# edited by hand\n", encoding="utf-8")

    status = run_pipeline.status_result(project, run_root.name)

    assert status["state"] == "closure" and status["next"]["verb"] == "finish" and status["waiting_for"] == "human"
    assert f"{path.name} (изменён)" in status["recovery"] and "restore" not in str(status) and "починка не начнётся" in status["recovery"]


def test_an_ingest_asked_again_after_a_test_file_was_edited_says_so_and_names_the_closing(offered, capsys) -> None:
    project, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))
    path = _written(project, run_root, attempt_id)
    path.write_text(path.read_text(encoding="utf-8") + "\n# edited by hand\n", encoding="utf-8")

    code, output = ingest(project, run_root, capsys)

    text = str(output["repair"]["text"])
    assert f"{path.name} (изменён)" in text and "finish" in text and "restore" not in text


def test_once_the_repairer_has_answered_the_review_is_the_agents_to_ask_without_a_new_word_of_the_person(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))

    status = durable_status(run_root)

    assert status["next"] == {"verb": "prepare", "stage": "autotest-reviewer:repair"} and status["waiting_for"] == "agent"


# ---- round 4: the circle at its every step, the word of the person once -----------------------------------------------------------------------

def test_after_the_prepare_of_the_repairer_the_person_has_said_yes_and_status_waits_for_the_model(offered) -> None:
    _project_dir, run_root, _attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")

    status = durable_status(run_root)

    assert status["next"]["verb"] == "prepare" and status["waiting_for"] == "model"


def test_a_refused_answer_of_the_repairer_does_not_send_the_agent_back_to_the_person(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    code, _output = submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id, side="application", changed=True))
    assert code != 0

    status = durable_status(run_root)

    assert status["waiting_for"] != "human"


@pytest.mark.parametrize("until", ["repairer asked", "repairer answered", "reviewer asked"])
def test_a_project_that_moved_is_answered_by_the_closing_after_every_step_of_the_circle(offered, until: str) -> None:
    from tools import run_pipeline

    project, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    if until != "repairer asked":
        submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))
    if until == "reviewer asked":
        prepare_stage(run_root, "autotest-reviewer:repair", *FRESH)
    (project / "late.txt").write_text("late\n", encoding="utf-8")

    status = run_pipeline.status_result(project, run_root.name)

    assert (status["state"], status["next"]["verb"], status["waiting_for"]) == ("closure", "finish", "human")
    assert "--new-run" not in str(status.get("recovery")) and set(status.get("drift") or {}) <= {"changed"} and "--new-run" not in status.get("next_command", "")


def test_the_prepare_of_the_reviewer_of_the_repair_lists_the_schema_of_its_answer_among_the_files_it_reads(offered) -> None:
    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))

    code, output = prepare_stage(run_root, "autotest-reviewer:repair", *FRESH)

    names = [Path(path).name for path in output["result"]["read"]["role_files"]]
    assert code == 0 and names[-2:] == ["autotest-reviewer-repair-output.schema.json", "repair.md"], names


def test_the_repairer_is_given_the_requirements_a_quotation_is_held_against_in_a_file_of_its_own(offered) -> None:
    import json

    _project_dir, run_root, attempt_id = offered

    code, output = prepare_stage(run_root, "tc-to-autotest:repair")

    assert code == 0, output
    rows = json.loads(Path(output["result"]["read"]["list_path"]).read_text(encoding="utf-8"))["files"]
    given = [row for row in rows if row.get("basis") == "требования"]
    assert len(given) == 1 and given[0]["path"].endswith(".repair.requirements.md"), rows
    document = pilot_state.read_effective_canonical(run_root, attempt_id)["document"]
    expected = repair_circle.requirements_view_bytes(document, repair_circle.cases_of_input(run_root, attempt_id))
    assert Path(given[0]["path"]).read_bytes() == expected and given[0]["bytes"] == len(expected)
    assert _quote(run_root, attempt_id) in Path(given[0]["path"]).read_text(encoding="utf-8")  # the quotation the check takes is in the file the model reads


def test_the_reviewer_of_the_repair_is_given_the_requirements_the_repairer_read_in_the_same_bytes(offered) -> None:
    import json

    _project_dir, run_root, attempt_id = offered
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))

    code, output = prepare_stage(run_root, "autotest-reviewer:repair", *FRESH)

    assert code == 0, output
    rows = json.loads(Path(output["result"]["read"]["list_path"]).read_text(encoding="utf-8"))["files"]
    given = [row for row in rows if row.get("basis") == "требования"]
    assert len(given) == 1 and given[0]["path"].endswith(".repair.requirements.md"), rows  # the file the quotation of a verdict is held against, as the repairer was given it
    document = pilot_state.read_effective_canonical(run_root, attempt_id)["document"]
    expected = repair_circle.requirements_view_bytes(document, repair_circle.cases_of_input(run_root, attempt_id))
    assert Path(given[0]["path"]).read_bytes() == expected and given[0]["bytes"] == len(expected)


def _closing_guard(monkeypatch: pytest.MonkeyPatch, run_root: Path, attempt_id: str) -> str:
    """The guard says of the one file of the answer that it changes the helper of the checked request (``П14``); the path of that file."""
    path = _generated(run_root, attempt_id)["path"]
    monkeypatch.setattr(repair_circle, "checked_files", lambda *args, **kwargs: {"violations": [(path, repair_circle.CLOSED_RULE, "send", 12, "помощник send")], "shown": [], "helpers": [], "shared": []})
    return path


def test_an_answer_whose_only_file_changes_the_helper_of_the_request_is_taken_without_the_file_and_has_no_reviewer(offered, monkeypatch: pytest.MonkeyPatch) -> None:
    _project_dir, run_root, attempt_id = offered
    path = _closing_guard(monkeypatch, run_root, attempt_id)
    prepare_stage(run_root, "tc-to-autotest:repair")

    code, output = submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))

    assert code == 0, output  # not refused: the file is the person's, the answer is taken
    taken = repair_circle.answer_of(run_root, attempt_id)
    assert taken["files"] == [] and taken["closed"] == {path: ["send"]}
    assert durable_status(run_root)["next"]["verb"] == "finish"  # nothing left to review
    assert repair_circle.CLOSED_WORDS in repair_circle.state_text(repair_circle.repair_state(run_root, attempt_id))


def test_an_answer_that_blames_the_test_and_has_only_a_file_set_aside_is_not_told_as_the_application_blamed(offered, monkeypatch: pytest.MonkeyPatch) -> None:
    _project_dir, run_root, attempt_id = offered
    _closing_guard(monkeypatch, run_root, attempt_id)
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))

    note = durable_status(run_root)["repair_note"]

    assert "приложени" not in note, note  # the model blamed the test: the change is set aside, nothing was said of the application
    assert note == repair_circle.SET_ASIDE_NOTE and note != repair_circle.EMPTY_REPAIR_NOTE


def test_the_status_of_files_set_aside_beside_a_verdict_of_the_application_says_both(offered, monkeypatch: pytest.MonkeyPatch) -> None:
    _project_dir, run_root, attempt_id = offered
    _closing_guard(monkeypatch, run_root, attempt_id)
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))
    taken = repair_circle.answer_of(run_root, attempt_id)
    monkeypatch.setattr(repair_circle, "answer_of", lambda *args: {**taken, "verdicts": [{**taken["verdicts"][0], "side": "application"}]})

    note = durable_status(run_root)["repair_note"]

    assert note.startswith(repair_circle.SET_ASIDE_NOTE) and note.endswith("Модель считает неправым приложение."), note


def test_a_file_with_no_test_in_it_is_set_aside_in_the_status_the_report_and_the_view_of_the_reviewer_with_its_own_words(offered, monkeypatch: pytest.MonkeyPatch) -> None:
    project, run_root, attempt_id = offered
    path = _generated(run_root, attempt_id)["path"]
    monkeypatch.setattr(repair_circle, "checked_files", lambda *args, **kwargs: {"violations": [(path, "П3", "call", 3, "изменён метод")], "shown": [], "helpers": [], "shared": [],
                                                                                 "outside": {path: ["call"]}})
    prepare_stage(run_root, "tc-to-autotest:repair")

    code, output = submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))

    assert code == 0, output  # not refused: the one repeat of the repairer is not spent on a file the guard cannot tell the helper of the request in
    taken = repair_circle.answer_of(run_root, attempt_id)
    assert taken["files"] == [] and taken["closed"] == {path: ["call"]} and taken["outside"] == [path]
    assert durable_status(run_root)["repair_note"] == repair_circle.SET_ASIDE_NOTE
    assert repair_circle.OUTSIDE_WORDS in repair_circle.state_text(repair_circle.repair_state(run_root, attempt_id))
    found = repair_circle.report_facts(project, run_root, attempt_id)
    assert [(row["path"], row["helpers"], row["outside"]) for row in found["closed"]] == [(path, ["call"], True)]
    view = repair_circle.review_view_bytes(project, run_root, attempt_id).decode("utf-8")
    assert f"- {path}: файл без тестов; изменено: call" in view and repair_circle.OUTSIDE_WORDS in view and repair_circle.CLOSED_WORDS not in view


def test_the_report_and_the_view_of_the_reviewer_name_the_file_set_aside_and_say_what_the_person_does(offered, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    project, run_root, attempt_id = offered
    path = _closing_guard(monkeypatch, run_root, attempt_id)
    prepare_stage(run_root, "tc-to-autotest:repair")
    submit_stage(run_root, "tc-to-autotest:repair", _answer(run_root, attempt_id))

    found = repair_circle.report_facts(project, run_root, attempt_id)
    view = repair_circle.review_view_bytes(project, run_root, attempt_id).decode("utf-8")

    assert [(row["path"], row["helpers"], row["groups"]) for row in found["closed"]] == [(path, ["send"], ["G1"])] and found["files"] == []
    assert "Не взято починкой" in view and f"- {path}: помощник send; группы: G1" in view and repair_circle.CLOSED_WORDS in view
    from tools import run_report
    from tools.case_projections import escape_inline

    assert any(escape_inline(path) in line and repair_circle.CLOSED_WORDS in line for line in run_report._repair_lines({"repair": found}))  # a path is printed as plain text of the report
