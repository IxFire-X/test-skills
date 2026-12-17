"""C20 step 3a: the two stages of the repair — what ``status`` names, what ``prepare`` gives the model, what ``submit`` refuses and records, and that nothing is written to the project.

The fixture project is Python (the failures of Java alone have a class: rule J), so its failures are given the class of a failed set-up and the guard, which reads Java, is
given a free hand; what the guard says of a file is the business of ``test_repair_circle`` and ``test_autotest_guard``."""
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
    monkeypatch.setattr(repair_circle, "checked_files", lambda *args, **kwargs: {"violations": [], "shown": [], "helpers": []})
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

    assert code != 0 and "REPAIR_FILES_CHANGED" in str(output) and f"{path.name} (изменён)" in str(output) and "materialize --restore" in str(output)
    assert _model_requests(run_root) == 0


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

    assert submit_stage(run_root, "tc-to-autotest:repair", bad, "--transport-attempts", "2")[0] != 0

    status = durable_status(run_root)
    assert status["next"]["verb"] == "finish" and "починка не принята" in status["recovery"]
