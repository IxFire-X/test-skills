"""v0.7.2 t3: what status and finish say to a person — the outcome of a set of cases in a line, and the refusal that stopped a run before its attempt."""
from __future__ import annotations

import json
from pathlib import Path

from tests.test_review_canaries import _answer, _generated_run, _open, _select
from tools import pilot_state, refusal_log, run_pipeline

AUTHORIZATION = {"request_id": "request-1", "execution_requested": False}


def _run(tmp_path: Path) -> Path:
    return Path(pilot_state.create_run(tmp_path, "cases-only-v1", AUTHORIZATION)["run_root"])


def _status(root: Path) -> dict:
    return run_pipeline._durable_status(root.parents[1], root, stage="status")


def test_status_names_the_last_refusal_before_an_attempt(tmp_path: Path) -> None:
    root = _run(tmp_path)
    refusal_log.record_refusal(root, "scan", "SNAPSHOT_DOCS")
    refusal_log.record_refusal(root, "scan", "SCAN_RUN_IN_PROGRESS")
    status = _status(root)
    assert "SCAN_RUN_IN_PROGRESS (scan," in status["stop_detail"] and status["stop_human"]


def test_status_keeps_the_old_phrase_without_a_refusal(tmp_path: Path) -> None:
    assert "may have no persisted cause" in _status(_run(tmp_path))["stop_detail"]


def test_a_refusal_line_the_journal_does_not_confirm_is_not_named(tmp_path: Path) -> None:
    root = _run(tmp_path)
    (root / "refusals.jsonl").write_text('{"at": "2026-11-25T00:00:00Z", "code": "MADE_UP", "command": "scan"}\n', encoding="utf-8")
    assert "MADE_UP" not in _status(root)["stop_detail"]


def test_a_whole_set_names_the_csv() -> None:
    text = run_pipeline.human_summary({"outcome": "ACCEPTED_WHOLE", "generated": 12, "accepted": 12, "removed": 0}, "p/x.zephyr-scale.csv", True)
    assert text == "Кейсы приняты (12 из 12), файл для Zephyr готов: p/x.zephyr-scale.csv."


def test_a_partial_set_names_the_rejected() -> None:
    acceptance = {"outcome": "PARTIAL", "generated": 12, "accepted": 9, "removed": 3}
    text = run_pipeline.human_summary(acceptance, "p/x.zephyr-scale.csv", True)
    assert text.startswith("Кейсы приняты частично (9 из 12): 3 не вошли в файл (отклонены ревью или сняты вместе со своей группой); файл") and "p/x.REJECTED-CASES.html" in text
    one = run_pipeline.human_summary({"outcome": "PARTIAL", "generated": 8, "accepted": 7, "removed": 1}, "p/x.zephyr-scale.csv", True)
    assert one.startswith("Кейсы приняты частично (7 из 8): 1 не вошёл в файл (отклонён ревью или снят вместе со своей группой); файл")


def test_a_rework_says_there_is_no_file() -> None:
    text = run_pipeline.human_summary({"outcome": "REWORK", "reason": "OVER_SHARE", "generated": 12, "accepted": 0, "removed": 5}, None, False)
    assert text == "Кейсы требуют доработки: ревью отклонило 5 из 12 (больше допустимой доли), файл для Zephyr не создан."


def test_a_rework_names_the_cases_with_the_words_of_the_reviewer() -> None:
    """Neither the line nor the report named the file, and nothing said what comes next."""
    acceptance = {"outcome": "REWORK", "reason": "OVER_SHARE", "generated": 10, "accepted": 0, "removed": 6}
    text = run_pipeline.human_summary(acceptance, None, False, sent_back="runs/x/published/a.r1.REJECTED.html")
    assert "Кейсы с замечаниями — runs/x/published/a.r1.REJECTED.html" in text and "начать новый прогон" in text


def test_an_accepted_set_whose_csv_is_gone_says_so() -> None:
    text = run_pipeline.human_summary({"outcome": "ACCEPTED_WHOLE", "generated": 2, "accepted": 2, "removed": 0}, "p/x.zephyr-scale.csv", False, readable="p/x.html")
    assert text == "Кейсы приняты (2 из 2). Файла для Zephyr в прогоне нет: его удалили или перенесли. Верните p/x.zephyr-scale.csv на место; набор для чтения — p/x.html."


def _command(capsys, *argv: str) -> dict:
    run_pipeline.main(list(argv))
    return json.loads(capsys.readouterr().out)


def test_status_and_finish_of_a_reviewed_cases_only_run_say_the_outcome(tmp_path: Path, capsys, monkeypatch) -> None:
    run = _generated_run(tmp_path)
    _open(run, monkeypatch)
    _select(run, _answer(run, "ПРИНЯТО"))
    capsys.readouterr()
    where = ("--project", str(run["run_root"].parents[1]), "--run", run["run_root"].name)
    status, finish = _command(capsys, "status", *where), _command(capsys, "finish", *where)
    assert status["human_summary"].startswith("Кейсы приняты (") and finish["human_summary"] == status["human_summary"] and finish["accepted"] is False


def test_finish_says_the_numbers_of_the_cases_where_variants_share_them(tmp_path: Path, capsys, monkeypatch) -> None:
    from tests import test_profile_flows as flows
    from tests.test_pack_profile import copy_profile
    from tools import orchestrate_test_case_revision, run_facts

    pack = copy_profile(tmp_path / "pack", "cases-only")
    run = flows._front(pack, tmp_path, "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, run)
    monkeypatch.setattr(run_facts, "_shares_numbers", lambda document: True)
    monkeypatch.setattr(orchestrate_test_case_revision, "shown_numbers",  # two variants of one case share a number of the document of cases
                        lambda root, attempt_id, effective, answer=None: {case["case_id"]: 1 + at // 2 for at, case in enumerate(effective["test_cases"])})
    said = _command(capsys, "finish", "--project", str(run["project"]), "--run", run["run_root"].name)["human_summary"]
    assert said.startswith("Кейсы приняты (3 из 3; на странице приёмки это ТК-1…ТК-2: у части кейсов — варианты)"), said


def test_a_set_the_numbers_cannot_be_read_from_costs_their_word_alone(tmp_path: Path, capsys, monkeypatch) -> None:
    from tests import test_profile_flows as flows
    from tests.test_pack_profile import copy_profile
    from tools import run_facts

    def broken(document) -> bool:
        raise AttributeError("an odd set")

    pack = copy_profile(tmp_path / "pack", "cases-only")
    run = flows._front(pack, tmp_path, "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, run)
    monkeypatch.setattr(run_facts, "_shares_numbers", broken)
    said = _command(capsys, "finish", "--project", str(run["project"]), "--run", run["run_root"].name)["human_summary"]
    assert said.startswith("Кейсы приняты (3 из 3)"), said


REPLACED = "После начала этого прогона пакет заменили: прогон начинала другая его версия."
OTHER_PACK = "sha256:" + "0" * 64


def _reviewed(tmp_path: Path) -> tuple[Path, dict, tuple[str, ...]]:
    """A run of cases only whose set is reviewed and not yet closed, made by a copy of the package."""
    from tests import test_profile_flows as flows
    from tests.test_pack_profile import copy_profile

    pack = copy_profile(tmp_path / "pack", "cases-only")
    run = flows._front(pack, tmp_path, "cases-only-v1")
    flows._cases_to_effective(pack, run)
    return pack, run, ("--project", str(run["project"]), "--run", run["run_root"].name)


def _report_says(run_root: Path) -> int:
    from tools import run_report

    run_report.write_report(run_root.parents[1], run_root.name)
    return (run_root / "report.md").read_text(encoding="utf-8").splitlines().count(f"- {REPLACED}")


def test_an_open_run_says_that_the_package_was_replaced(tmp_path: Path, capsys, monkeypatch) -> None:
    from tests import test_profile_flows as flows
    from tools import model_inputs

    pack, run, where = _reviewed(tmp_path)
    code, same = flows._cli(pack, "tools.run_pipeline", "status", *where)  # the package the run began with
    assert code == 0 and REPLACED not in same["human_summary"], same
    monkeypatch.setattr(model_inputs, "skill_pack_digest", lambda: OTHER_PACK)
    status = _command(capsys, "status", *where)
    assert status["human_summary"].endswith(REPLACED) and _report_says(run["run_root"]) == 1, status


def test_a_finished_run_says_nothing_of_the_package_of_today(tmp_path: Path, capsys, monkeypatch) -> None:
    from tests import test_profile_flows as flows
    from tools import model_inputs

    pack, run, where = _reviewed(tmp_path)
    code, finished = flows._cli(pack, "tools.run_pipeline", "finish", *where)
    assert code in (0, 1), finished
    monkeypatch.setattr(model_inputs, "skill_pack_digest", lambda: OTHER_PACK)  # the package was updated after the run
    status = _command(capsys, "status", *where)
    assert status["human_summary"].startswith("Кейсы приняты") and REPLACED not in status["human_summary"] and _report_says(run["run_root"]) == 0, status


def test_finish_by_another_package_says_so_and_only_then(tmp_path: Path, capsys, monkeypatch) -> None:
    from tools import model_inputs

    _pack, _run_of, where = _reviewed(tmp_path)  # the marking was asked by the package that began the run
    monkeypatch.setattr(model_inputs, "skill_pack_digest", lambda: OTHER_PACK)
    finished = _command(capsys, "finish", *where)  # the run goes on as this command starts and is closed when it ends
    again = _command(capsys, "finish", *where)
    assert finished["human_summary"].count(REPLACED) == 1 and finished["human_summary"].endswith(REPLACED), finished
    assert REPLACED not in again["human_summary"], again


def test_one_package_from_the_start_to_the_report_is_said_nowhere(tmp_path: Path) -> None:
    from tests import test_profile_flows as flows

    pack, run, where = _reviewed(tmp_path)
    code, finished = flows._cli(pack, "tools.run_pipeline", "finish", *where)
    assert code in (0, 1), finished
    code, reported = flows._cli(pack, "tools.run_pipeline", "report", *where)
    report = (run["run_root"] / "report.md").read_text(encoding="utf-8")
    assert code == 0 and finished["human_summary"].startswith("Кейсы приняты") and REPLACED not in finished["human_summary"] + report, (finished, reported)


def test_two_packages_inside_a_run_are_said_after_it_is_closed_too(tmp_path: Path, capsys, monkeypatch) -> None:
    from tests.helpers_run import links_answer, request_requirements, scanned_docs
    from tools import model_inputs, model_steps, pilot_state, step_size

    project, root, attempt_id = scanned_docs(tmp_path, monkeypatch)
    monkeypatch.undo()  # the scan took the printing of the commands
    request_requirements(root, attempt_id)
    pilot_state.publish_model_stage_artifact(root, attempt_id, "context-marker:requirements", links_answer())
    pilot_state.publish_imported_cases(root, attempt_id)
    [part] = [row for row in step_size.plan(root)["parts"] if row["stage"] == "context-marker:batch-001"]
    with monkeypatch.context() as replaced:  # the second part of the marking is asked by another package
        replaced.setattr(model_steps, "skill_pack_digest", lambda: OTHER_PACK)
        pilot_state.publish_model_request(root, attempt_id, "context-marker:batch-001", model_id="model-context", invocation_id="part-1", input_digests=part["input_digests"])
    monkeypatch.setattr(model_inputs, "skill_pack_digest", lambda: OTHER_PACK)  # the last request is by the package that runs: the records alone differ
    assert _report_says(root) == 1
    capsys.readouterr()
    left = _command(capsys, "finish", "--project", str(project), "--run", root.name, "--abandon", "LEFT_BEFORE_REVIEW")  # the run is over: it takes no further step
    assert left["status"] == "ok" and _report_says(root) == 1, left


def test_status_of_a_closed_run_still_says_the_outcome_after_the_settings_were_edited(tmp_path: Path, capsys, monkeypatch) -> None:
    from tests.test_zephyr_template import _template_bytes

    run = _generated_run(tmp_path)
    _open(run, monkeypatch)
    _select(run, _answer(run, "ПРИНЯТО"))
    capsys.readouterr()
    project = run["run_root"].parents[1]
    where = ("--project", str(project), "--run", run["run_root"].name)
    _command(capsys, "finish", *where)
    (project / "zephyr").mkdir()
    (project / "zephyr" / "stubs.csv").write_bytes(_template_bytes())
    settings = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    settings["projection"] = {"zephyr": {"template": "zephyr/stubs.csv"}}
    (project / ".skillsrc").write_text(json.dumps(settings), encoding="utf-8")  # the way a person puts a template in: after the run is closed
    assert _command(capsys, "status", *where).get("human_summary", "").startswith("Кейсы приняты (2 из 2)")  # the outcome of the run, said as ``finish`` said it, though the line goes on with the new state of the template
