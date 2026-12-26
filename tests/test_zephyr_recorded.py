"""C9, round 2: a closed run is read as it was recorded by the assembly by sections and by the export of the template (a file of the project edited since is
no part of it), and a review opened before this version closes by the profile it was opened with."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_restored_cases import _export, _rejected
from tests.test_zephyr_name import SETTING

V4, V6, V7 = "zephyr-scale-step-row-24-v4", "zephyr-scale-step-row-24-v6", "zephyr-scale-step-row-24-v7"


def _rewrite_setting(project: Path, **zephyr: str) -> None:
    """The ``.skillsrc`` of the project as a person edits it after the run: the setting of the name taken away or changed, the rest as it was."""
    path = project / ".skillsrc"
    document = json.loads(path.read_text(encoding="utf-8"))
    part = document["projection"]["zephyr"]
    for key in ("name_template", "system"):
        part.pop(key, None)
    part.update(zephyr)
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")


@pytest.mark.parametrize("edit", [{}, {"name_template": "{система} :: {название}", "system": "Склад"}], ids=["setting removed", "setting changed"])
def test_a_closed_run_with_cases_sent_back_is_assembled_and_exported_after_the_skillsrc_changed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                               capsys: pytest.CaptureFixture[str], edit: dict[str, str]) -> None:
    from tools.assemble_sections import assemble

    run = _rejected(tmp_path, monkeypatch, capsys, 1, profile="cases-only-v1", zephyr=SETTING)  # the review sent a case back: a partial acceptance, 40 of 47 sets of the campaign
    bundle, export = _export(run, capsys)
    _rewrite_setting(run["project"], **edit)
    assert [row["csv"] for row in assemble(run["project"], [run["root"].name])["runs"]] == ["included"]
    assert export(run["project"], run["root"].name, bundle)["status"] == "ok"


def _open_as_0_9_2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, profile: str = V6) -> dict:
    """A run whose review was opened by an earlier version: its profile (v6), no setting of the name and no mark of the shown data."""
    from tests.helpers_review import open_with_canaries
    from tests.test_review_requested import _generated_run
    from tools import orchestrate_test_case_revision as orchestrate, review_steps

    run = _generated_run(tmp_path)
    real, planned = orchestrate.review_inputs, orchestrate.planned_receipt
    with pytest.MonkeyPatch.context() as old:
        old.setattr(orchestrate, "_PROFILE", profile)
        old.setattr(review_steps, "_PROFILE", profile)
        old.setattr(orchestrate, "_naming", lambda _root: None)
        old.setattr(orchestrate, "planned_receipt", lambda *args, **kwargs: planned(*args, **{**kwargs, "setup_shown": False}))
        old.setattr(review_steps, "review_inputs", lambda *args, **kwargs: real(*args, **{**kwargs, "csv_profile": profile}))
        open_with_canaries(run, monkeypatch)
    return run


@pytest.mark.parametrize("profile", [V6, V4], ids=["the one before", "an old one"])
def test_a_review_opened_by_0_9_2_is_closed_by_its_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], profile: str) -> None:
    from tests.helpers_review import canary_answer, submit_review
    from tests.test_finish import _finish
    from tools import pilot_state
    from tools.publish_test_case_bundle import build_bundle

    run = _open_as_0_9_2(tmp_path, monkeypatch, profile)
    done = submit_review(run, canary_answer(run))
    assert done["status"] == "EFFECTIVE_SELECTED", done
    effective = pilot_state.read_effective_canonical(run["run_root"], run["attempt_id"])
    assert effective["effective_bundle_receipt"]["csv_profile"] == profile and "naming" not in effective["effective_bundle_receipt"]
    [csv_path] = (run["run_root"] / "published").glob("*.zephyr-scale.csv")
    assert csv_path.read_bytes() == build_bundle(effective["document"], profile).csv_bytes
    assert _finish(run["project"], run["run_root"], capsys)[1]["completion"] == "COMPLETE"


def test_a_rework_of_a_review_opened_by_0_9_2_ends_in_its_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.helpers_review import assembled_candidate, boundary_and_removed, canary_answer, finding, submit_review
    from tests.test_finish import _finish
    from tools import pilot_state

    run = _open_as_0_9_2(tmp_path, monkeypatch)
    target = assembled_candidate(run)["test_cases"][0]
    answer = canary_answer(run, "ТРЕБУЕТ ДОРАБОТКИ", findings=[*boundary_and_removed(run), finding("BLOCKING", [target["case_id"]], "Нет проверки состояния.")])
    assert submit_review(run, answer)["status"] == "REWORK_PENDING"
    _finish(run["project"], run["run_root"], capsys)  # the rework is not asked: the set is r2 and the case sent back is in REJECTED-CASES
    receipt = pilot_state.read_effective_canonical(run["run_root"], run["attempt_id"])["effective_bundle_receipt"]
    assert receipt["csv_profile"] == V6 and "naming" not in receipt
