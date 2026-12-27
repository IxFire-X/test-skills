"""v0.11: a repeat that carried cases and was left before its review does not stand between the accepted run and the next one — the marking comes of the left
run, the cases and the person's choice of the accepted one."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tests import test_carry_flow as carry_flow
from tests import test_profile_flows as flows
from tests.test_carry_flow import pack  # noqa: F401  (the fixture of the flow, taken by its name)
from tests.test_selection_repeat import _command, _finished, _source, _titles


@pytest.fixture(scope="module")
def chain(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:  # noqa: F811  (pytest takes the fixture of the module by its name)
    """``accepted`` with its first case taken out; the document edited; ``left`` — a repeat that carried and was left before the review; ``new`` — the next scan."""
    accepted = _source(pack, tmp_path_factory.mktemp("left-carry"), "1")
    left, _attempt = carry_flow._answered(pack, accepted)
    said = _command("finish", "--project", str(accepted["project"]), "--run", left.name, "--abandon", "LEFT_BEFORE_REVIEW")
    assert said["status"] == "ok", said
    code, scanned = flows._scan(pack, "--project", str(accepted["project"]), "--docs", carry_flow.DOCUMENT, "--profile", "cases-only-v1", "--module", "python-pytest",
                                "--new-run")
    assert code == 0, scanned
    new = Path(scanned["run_root"])
    status = _command("status", "--project", str(accepted["project"]), "--run", new.name)
    return {"accepted": accepted, "left": left, "new": new, "attempt_id": str(scanned["attempt_id"]), "scan": scanned, "status": status}


def test_the_scan_and_status_say_the_marking_is_of_the_left_run_and_the_cases_of_the_accepted(chain: dict) -> None:
    reuse, accepted = chain["scan"]["reuse"], chain["accepted"]["run_root"].name
    assert reuse["run_id"] == chain["left"].name and "разметка берётся" in reuse["left"] and "план" not in reuse["left"], reuse
    assert reuse["cases"]["code"] == "CASES_OF_OTHER_RUN" and accepted in reuse["cases"]["reason"], reuse
    assert [row["stage"] for row in reuse["stages"]] == ["context-marker:baseline"], reuse
    assert "разметка берётся" in chain["status"]["reuse_note"] and accepted in chain["status"]["reuse_note"], chain["status"]


def test_the_plan_is_carried_from_the_accepted_run_and_the_case_taken_out_stays_out(pack: Path, chain: dict) -> None:  # noqa: F811  (pytest takes the fixture of the module by its name)
    accepted, new, attempt_id = chain["accepted"], chain["new"], chain["attempt_id"]
    status = chain["status"]
    for _step in range(3):
        if status["next"]["stage"] == "plan":
            break
        flag = status["next_command"].partition("--reuse-from ")[2].split()
        code, taken = flows._api(pack, "prepare", "--run-root", str(new), "--stage", status["next"]["stage"], *(["--reuse-from", flag[0].strip('"\'')] if flag else []))
        assert code == 0, taken
        status = _command("status", "--project", str(accepted["project"]), "--run", new.name)
    assert status["next"]["stage"] == "plan" and f"--reuse-from {accepted['run_root'].name}" in status["next_command"], status
    code, planned = carry_flow._plan_from(pack, new, accepted)
    assert code == 0 and planned["result"]["carry"]["carried"], planned
    stages = carry_flow._stages(new, attempt_id)
    carry_flow._written_by_model(pack, new, attempt_id, stages["B1"], 2)
    carry_flow._by_code(pack, new, accepted, stages["B3"])
    carry_flow._accepted_by_review(pack, new, attempt_id)
    _finished(accepted["project"], new)
    assert _titles(accepted["project"], new) == ["ТК-1"]


def test_the_ordinary_plan_and_batches_of_a_left_run_are_still_taken(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (pytest takes the fixture of the module by its name)
    accepted = _source(pack, tmp_path_factory.mktemp("left-ordinary"), "1")
    left, attempt_id = carry_flow._repeat(pack, accepted, carry_flow._lines(2))
    code, asked = flows._api(pack, "prepare", "--run-root", str(left), "--stage", "plan")  # the ordinary plan of a repeat: no --reuse-from
    assert code == 0, asked
    flows._put(Path(asked["result"]["answer_slot"]), {"subject": "Фикстура"})
    assert flows._api(pack, "submit", "--run-root", str(left), "--stage", "plan")[0] == 0
    stage = carry_flow._stages(left, attempt_id)["B1"]
    carry_flow._written_by_model(pack, left, attempt_id, stage, 1)
    assert _command("finish", "--project", str(accepted["project"]), "--run", left.name, "--abandon", "LEFT_BEFORE_REVIEW")["status"] == "ok"
    code, scanned = flows._scan(pack, "--project", str(accepted["project"]), "--docs", carry_flow.DOCUMENT, "--profile", "cases-only-v1", "--module",
                                "python-pytest", "--new-run")
    assert code == 0, scanned
    reuse = scanned["reuse"]
    assert reuse["run_id"] == left.name and "план и готовые пачки" in reuse["left"] and "cases" not in reuse, reuse
    assert [row["stage"] for row in reuse["stages"]] == ["context-marker:baseline", "plan", stage], reuse


def test_where_the_accepted_run_is_gone_the_reason_stays_and_no_plan_is_promised(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (pytest takes the fixture of the module by its name)
    accepted = _source(pack, tmp_path_factory.mktemp("left-alone"), "1")
    left, _attempt = carry_flow._answered(pack, accepted)
    assert _command("finish", "--project", str(accepted["project"]), "--run", left.name, "--abandon", "LEFT_BEFORE_REVIEW")["status"] == "ok"
    shutil.rmtree(accepted["run_root"])  # the person removed the old run
    code, scanned = flows._scan(pack, "--project", str(accepted["project"]), "--docs", carry_flow.DOCUMENT, "--profile", "cases-only-v1", "--module",
                                "python-pytest", "--new-run")
    assert code == 0, scanned
    reuse = scanned["reuse"]
    assert reuse["run_id"] == left.name and "разметка берётся" in reuse["left"] and "план" not in reuse["left"], reuse
    assert reuse["cases"]["code"] == "LEFT_CARRIED" and [row["stage"] for row in reuse["stages"]] == ["context-marker:baseline"], reuse
    note = _command("status", "--project", str(accepted["project"]), "--run", Path(scanned["run_root"]).name)["reuse_note"]
    assert "разметка берётся" in note and "сам брал кейсы из прошлого прогона" in note and "пачки берутся" not in note, note


def test_an_accepted_run_that_carried_is_still_offered_for_the_plan(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (pytest takes the fixture of the module by its name)
    accepted = _source(pack, tmp_path_factory.mktemp("carried-accepted"), "1")
    repeated, attempt_id = carry_flow._answered(pack, accepted)
    carry_flow._accepted_by_review(pack, repeated, attempt_id)
    _finished(accepted["project"], repeated)
    code, scanned = flows._scan(pack, "--project", str(accepted["project"]), "--docs", carry_flow.DOCUMENT, "--profile", "cases-only-v1", "--module",
                                "python-pytest", "--new-run")
    assert code == 0, scanned
    reuse = scanned["reuse"]
    assert reuse["run_id"] == repeated.name and "left" not in reuse and "plan" in [row["stage"] for row in reuse["stages"]], reuse
