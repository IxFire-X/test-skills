"""FaT-CR: the context marker of an earlier accepted run with the very same inputs is reused through the same two commands.

Code finds and checks the source and the agent decides; the reused answer passes every check of a fresh one, and a
reuse is not a model call.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_first_run import _python_project
from tests.test_scan_guard import _scan
from tools import carry, orchestrate_test_case_revision as revision, pilot_state, review_canaries
from tools.pilot_state import ModelReuseMismatch, derive_state, publish_model_stage_artifact
from tools.carry import marker_reuse_suggestion
from tools.pilot_state import reuse_family, skill_pack_digest
from tools.run_report import write_report


def _source(project: Path) -> tuple[Path, str]:
    """A run whose canonical review is accepted: its context marker is a reuse source."""
    from tests.test_automation_revision_budget import automated_document
    from tests.test_generated_delta import _reviewer_protocol_inputs
    from tests.test_self_review import _run

    run_root, attempt_id = _run(project, "cases-only-v1", flag=False)
    _reviewer_protocol_inputs(automated_document(), run_root, attempt_id, bundle_root=run_root / "bundle")
    return run_root, attempt_id


def _fresh(project: Path, *, changed: bool = False) -> tuple[Path, str, list[str]]:
    """A new run of the same project up to its marker request: its inputs, as a scan of the same project gives them.

    ``changed``: a file was added to the project since the source run — its inventory, so its marker inputs, differ."""
    if changed:
        (project / "tests" / "added_since.py").write_text("x = 1\n", encoding="utf-8")
    from tests.test_self_review import _run
    from tools.pilot_state import derive_state, publish_context_selection
    from tools.project_inventory import read_execution_baseline, read_inventory_receipt, select_context_batches

    run_root, attempt_id = _run(project, "cases-only-v1", flag=False)
    attempt = next(row for row in derive_state(run_root)["attempts"] if row["attempt_id"] == attempt_id)
    baseline = read_execution_baseline(run_root.parent.parent, run_root, run_root / "baselines" / (attempt["baseline_digest"].removeprefix("sha256:") + ".json"))
    inventory = read_inventory_receipt(run_root.parent.parent, run_root, run_root / "inventories" / (baseline["inventory_digest"].removeprefix("sha256:") + ".json"))
    context = publish_context_selection(run_root, attempt_id, select_context_batches(inventory, project, [], byte_budget=64 * 1024)[0]["receipt"])
    return run_root, attempt_id, [baseline["requirements"]["digest"], baseline["inventory_digest"], context["digest"]]


def _marker(run_root: Path, attempt_id: str) -> tuple[dict, str]:
    from tools.pilot_state import derive_state, read_model_stage_artifact

    event = next(row for row in derive_state(run_root)["events"] if row["event_type"] == "MODEL_RESPONSE_RECEIVED"
                 and row.get("stage_instance_id") == "context-marker:baseline")
    stored = read_model_stage_artifact(run_root, attempt_id, "context-marker:baseline", event["artifact_digest"])
    return dict(stored["artifact"]), str(event["artifact_digest"])


def _request(run_root: Path, attempt_id: str, inputs: list[str], reuse_from: str | None):
    from tools.pilot_state import publish_model_request

    return publish_model_request(run_root, attempt_id, "context-marker:baseline", model_id="reuse", invocation_id=f"reuse-{attempt_id}",
                                 input_digests=inputs, reuse_from=reuse_from)


def test_the_marker_of_an_accepted_run_with_the_same_inputs_is_reused_unchanged(tmp_path: Path) -> None:
    source_root, source_attempt = _source(tmp_path)
    marker, digest = _marker(source_root, source_attempt)
    run_root, attempt_id, inputs = _fresh(tmp_path)
    request = _request(run_root, attempt_id, inputs, source_root.name)
    assert request["reuse"] == {"run_id": source_root.name, "attempt_id": source_attempt, "response_digest": digest,
                                          "request_digest": request["reuse"]["request_digest"]}
    assert request["skill_pack_digest"] == skill_pack_digest() is not None
    published = publish_model_stage_artifact(run_root, attempt_id, "context-marker:baseline", marker)
    assert published["content_digest"] == digest


def test_the_marker_of_a_source_is_taken_whatever_the_profile_of_the_new_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The marker is reused as it was: the profile is no input of it (a scan of the same project gives the same inventory and requirements in both profiles);
    only the cases, the plan and the review ask the baseline of the run."""
    source_root, source_attempt = _source(tmp_path)
    _marker_value, digest = _marker(source_root, source_attempt)
    run_root, attempt_id, inputs = _fresh(tmp_path)
    real = pilot_state.frozen_baseline
    monkeypatch.setattr(pilot_state, "frozen_baseline", lambda root, attempt: {**real(root, attempt), **({"policy_profile": "local-pilot-v1"} if Path(root) == run_root else {})})
    assert _request(run_root, attempt_id, inputs, source_root.name)["reuse"]["response_digest"] == digest


def test_a_changed_answer_to_a_reuse_request_is_refused_and_nothing_is_written(tmp_path: Path) -> None:
    source_root, source_attempt = _source(tmp_path)
    marker, digest = _marker(source_root, source_attempt)
    run_root, attempt_id, inputs = _fresh(tmp_path)
    _request(run_root, attempt_id, inputs, source_root.name)
    marker["warnings"] = ["иначе"]
    with pytest.raises(ModelReuseMismatch) as refused:
        publish_model_stage_artifact(run_root, attempt_id, "context-marker:baseline", marker)
    assert refused.value.code == "MODEL_REUSE_MISMATCH" and digest in str(refused.value)
    assert not [row for row in derive_state(run_root)["events"] if row["event_type"] == "MODEL_RESPONSE_RECEIVED"]


@pytest.mark.parametrize("case", ["unknown run", "the same run", "review not accepted", "other inputs", "other package", "drift"])
def test_a_source_is_refused_unless_every_condition_holds(tmp_path: Path, case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    if case == "review not accepted":  # the marker reached the generator, the review of the cases did not accept them
        monkeypatch.setattr(pilot_state, "_review_verdict", lambda *args: None)  # no review at all: the marker is not taken (a rejected set is: tails13)
    source_root, _attempt = _source(tmp_path)
    run_root, attempt_id, inputs = _fresh(tmp_path, changed=case == "other inputs")
    source = {"unknown run": "0" * 32, "the same run": run_root.name}.get(case, source_root.name)
    if case == "other package":  # any change of the package (its skill_pack_digest) cancels the reuse
        monkeypatch.setattr(pilot_state, "skill_pack_digest", lambda: "sha256:" + "e" * 64)
    if case == "drift":
        monkeypatch.setattr(pilot_state, "_has_drifted", lambda root, attempt: True)
    with pytest.raises(pilot_state.ModelReuseRefused) as refused:
        _request(run_root, attempt_id, inputs, source)
    assert refused.value.code == "MODEL_REUSE_REFUSED"
    expected = {"unknown run": "нет прогона", "the same run": "тот же прогон", "review not accepted": "ревью кейсов не принято",
                "other inputs": "входы иные", "other package": "пакет обновлён", "drift": "дрейф"}[case]
    assert expected in str(refused.value), str(refused.value)


def test_reuse_takes_the_stages_of_the_list_only() -> None:
    assert reuse_family("tc-generator:rework-2") is None and reuse_family("tc-generator:rework-1") == "rework"  # the exact names, not the prefix tc-generator:


def test_a_fresh_marker_request_records_its_role_and_no_reuse(tmp_path: Path) -> None:
    run_root, attempt_id, inputs = _fresh(tmp_path)
    record = _request(run_root, attempt_id, inputs, None)
    assert record["skill_pack_digest"] == skill_pack_digest() and "reuse" not in record and record["schema_version"] == "1.1.0"


def test_a_source_recorded_without_the_package_digest_is_not_offered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A run from before FaT-CR (no skill_pack_digest in its marker request) falls out, honestly."""
    monkeypatch.setattr(pilot_state, "skill_pack_digest", lambda: None)
    source_root, _attempt = _source(tmp_path)
    monkeypatch.undo()
    run_root, attempt_id, _inputs = _fresh(tmp_path)
    reuse = carry.marker_reuse_suggestion(run_root, attempt_id)
    assert reuse["run_id"] is None and reuse["source_run_id"] == source_root.name and "пакет обновлён" in reuse["reason"]


def test_the_scan_suggestion_names_the_source_and_the_commands(tmp_path: Path) -> None:
    source_root, _attempt = _source(tmp_path)
    marker, digest = _marker(source_root, _attempt)
    run_root, attempt_id, inputs = _fresh(tmp_path)
    reuse = marker_reuse_suggestion(run_root, attempt_id)
    assert reuse["run_id"] == source_root.name
    [stage] = reuse["stages"]
    assert stage["stage"] == "context-marker:baseline" and stage["response_digest"] == digest
    assert stage["command"] == f'python -m tools.api prepare --run-root "{run_root}" --stage context-marker:baseline --reuse-from {source_root.name}'


@pytest.mark.parametrize("outcome, state", [("REWORK", None), ("PARTIAL", "unfinished")])
def test_a_marker_is_taken_from_a_run_whose_set_was_not_accepted_and_the_cases_are_not(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str, state: str | None) -> None:
    source_root, _attempt = _source(tmp_path)
    monkeypatch.setattr(pilot_state, "_review_verdict", lambda *args: "ТРЕБУЕТ ДОРАБОТКИ")
    monkeypatch.setattr(review_canaries, "recorded_answer", lambda *args: None)
    monkeypatch.setattr(revision, "rework_state", lambda *args: state)
    monkeypatch.setattr(revision, "acceptance_summary", lambda *args: {"outcome": outcome})
    run_root, attempt_id, inputs = _fresh(tmp_path)
    reuse = carry.marker_reuse_suggestion(run_root, attempt_id)
    assert reuse["run_id"] == source_root.name and [row["stage"] for row in reuse["stages"]] == ["context-marker:baseline"], reuse
    assert reuse["cases"]["reused"] is False and f"исход {outcome}" in reuse["cases"]["reason"], reuse
    assert _request(run_root, attempt_id, inputs, source_root.name)["reuse"]["run_id"] == source_root.name  # prepare --reuse-from takes it too


def test_the_scan_suggestion_says_which_input_differs(tmp_path: Path) -> None:
    source_root, _attempt = _source(tmp_path)
    run_root, attempt_id, inputs = _fresh(tmp_path, changed=True)
    reuse = marker_reuse_suggestion(run_root, attempt_id)
    assert reuse["run_id"] is None and reuse["source_run_id"] == source_root.name and "входы иные: в проекте изменились файлы" in reuse["reason"] and reuse["files"]["added"]["paths"] == ["tests/added_since.py"]
    names = [row["input"] for row in reuse["differences"]]
    assert names[0] == "inventory", names
    assert reuse["differences"][0]["given"] == inputs[1] and reuse["differences"][0]["source"] != inputs[1]


def test_the_scan_suggestion_without_an_earlier_run_is_null_with_a_reason(tmp_path: Path) -> None:
    run_root, attempt_id, _inputs = _fresh(tmp_path)
    assert marker_reuse_suggestion(run_root, attempt_id) == {"run_id": None, "reason": "нет прошлого прогона с разметкой", "code": "NO_SOURCE"}


def test_a_reuse_is_not_a_model_call_in_the_report(tmp_path: Path) -> None:
    source_root, source_attempt = _source(tmp_path)
    marker, _digest = _marker(source_root, source_attempt)
    run_root, attempt_id, inputs = _fresh(tmp_path)
    _request(run_root, attempt_id, inputs, source_root.name)
    publish_model_stage_artifact(run_root, attempt_id, "context-marker:baseline", marker)
    write_report(tmp_path, run_root.name)
    report = json.loads((run_root / "report.json").read_text(encoding="utf-8"))
    [call] = report["model_calls"]
    assert call["by"] == "reuse" and call["reused_from"] == source_root.name and call["tokens_est"] is None
    assert report["counts"]["model_calls"] == 0 and report["counts"]["reused_calls"] == 1
    assert "повтор " + source_root.name[:8] in (run_root / "report.md").read_text(encoding="utf-8")


def test_a_reused_marker_goes_through_the_same_openspec_reconciliation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Audit D4: the source checks of a fresh answer (OpenSpec on the merged marker) run on a reused one too, not around it."""
    source_root, source_attempt = _source(tmp_path)
    marker, _digest = _marker(source_root, source_attempt)
    run_root, attempt_id, inputs = _fresh(tmp_path)
    _request(run_root, attempt_id, inputs, source_root.name)
    seen: list[str] = []
    original = pilot_state._validate_context_marker_sources
    monkeypatch.setattr(pilot_state, "_validate_context_marker_sources",
                        lambda *args, **said: seen.append(args[4]["stage_instance_id"]) or original(*args, **said))
    pilot_state.publish_model_stage_artifact(run_root, attempt_id, "context-marker:baseline", marker)
    assert seen and set(seen) == {"context-marker:baseline"}  # on the write and on its read-back


def test_the_scan_prints_the_reuse_suggestion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, payload = _scan(_python_project(tmp_path, runtime=False), monkeypatch)
    assert code == 0 and payload["reuse"] == {"run_id": None, "reason": "нет прошлого прогона с разметкой", "code": "NO_SOURCE"}


def _parts_source(project: Path, monkeypatch: pytest.MonkeyPatch, inputs: list[str], module: str, requirements_by: str, parts: int = 2) -> str:
    """A source marked in parts (requirements, batch-001.., merged baseline), stubbed at the seams _run_source and _input_differences.

    Its parts all bind the one context receipt of the fresh run, so the callers stub _marker_base to the fresh inputs."""
    from tools import pilot_state

    source_id = "f" * 32
    (project / ".pilot-runs" / source_id).mkdir(parents=True)
    (project / ".pilot-runs" / source_id / "events.jsonl").write_text("", encoding="utf-8")
    pack = pilot_state.skill_pack_digest()
    req, inv, ctx = inputs
    answer = "sha256:" + "a" * 64
    stages = {"context-marker:requirements": ({"input_digests": [req, inv], "model_id": requirements_by, "skill_pack_digest": pack}, answer)}
    for number in range(parts, 0, -1):  # recorded out of order on purpose: the order is the code's
        stages[f"context-marker:batch-{number:03d}"] = ({"input_digests": [req, inv, ctx, answer], "model_id": "m", "skill_pack_digest": pack},
                                                        f"sha256:{number:064x}")
    stages["context-marker:baseline"] = ({"input_digests": [req, inv, ctx], "model_id": "controller:context-marker-merge"}, "sha256:" + "c" * 64)
    fake = {"run_id": source_id, "root": project / ".pilot-runs" / source_id, "state": {}, "attempt": {"attempt_id": "e" * 32, "module": module},
            "stages": stages, "pack": pack, "verdict": "ПРИНЯТО", "drift": False}
    monkeypatch.setattr(pilot_state, "_run_source", lambda project, run_id, whole=True, **_wait: fake if run_id == source_id else (_ for _ in ()).throw(ValueError()))
    monkeypatch.setattr(pilot_state, "_input_differences", lambda source, root, attempt: [])
    monkeypatch.setattr(pilot_state, "_marker_differences", lambda *args: [])  # the source is no run on disk: its project is not compared here
    return source_id


@pytest.mark.parametrize("parts", [2, 11])
def test_the_commands_of_a_marker_in_parts_come_in_the_order_the_journal_accepts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, parts: int) -> None:
    run_root, attempt_id, inputs = _fresh(tmp_path)
    module = next(row for row in pilot_state.derive_state(run_root)["attempts"] if row["attempt_id"] == attempt_id)["module"]
    source_id = _parts_source(tmp_path, monkeypatch, inputs, module, "m", parts)
    monkeypatch.setattr(pilot_state, "_marker_base", lambda source: inputs)
    reuse = carry.marker_reuse_suggestion(run_root, attempt_id)
    assert reuse["run_id"] == source_id
    assert [row["stage"] for row in reuse["stages"]] == ["context-marker:requirements", *(f"context-marker:batch-{n:03d}" for n in range(1, parts + 1))]
    assert all("--reuse-from " + source_id in row["command"] for row in reuse["stages"])


@pytest.mark.parametrize("by", ["controller:cases-import", "controller:openspec-marker"])
def test_a_source_whose_requirements_were_made_by_code_starts_with_that_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, by: str) -> None:
    run_root, attempt_id, inputs = _fresh(tmp_path)
    module = next(row for row in pilot_state.derive_state(run_root)["attempts"] if row["attempt_id"] == attempt_id)["module"]
    _parts_source(tmp_path, monkeypatch, inputs, module, by)
    monkeypatch.setattr(pilot_state, "_marker_base", lambda source: inputs)
    reuse = carry.marker_reuse_suggestion(run_root, attempt_id)
    first, *rest = reuse["stages"]
    assert first == {"stage": "context-marker:requirements", "by": "code",
                     "command": f'python -m tools.api prepare --run-root "{run_root}" --stage context-marker:requirements'}
    assert [row["stage"] for row in rest] == ["context-marker:batch-001", "context-marker:batch-002"]


def test_the_next_command_has_the_flag_only_for_a_stage_the_suggestion_offers_with_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.run_status import next_command

    run_root, attempt_id, inputs = _fresh(tmp_path)
    module = next(row for row in pilot_state.derive_state(run_root)["attempts"] if row["attempt_id"] == attempt_id)["module"]
    source_id = _parts_source(tmp_path, monkeypatch, inputs, module, "controller:cases-import", 2)
    monkeypatch.setattr(pilot_state, "_marker_base", lambda source: inputs)

    def command(verb: str, stage: str) -> str:
        return next_command(tmp_path, run_root, {"verb": verb, "stage": stage}) or ""

    assert command("prepare", "context-marker:batch-001").endswith(f" --reuse-from {source_id}")
    assert "--reuse-from" not in command("prepare", "context-marker:requirements")  # offered by code: the command of the offer has no flag
    assert "--reuse-from" not in command("prepare", "context-marker:batch-009")  # not in the offer
    assert "--reuse-from" not in command("submit", "context-marker:batch-001")  # the reuse is a prepare


def test_the_next_command_takes_the_offer_it_is_given_and_reads_no_other_for_a_stage_that_is_never_reused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.run_status import next_command

    run_root, _attempt_id, _inputs = _fresh(tmp_path)

    def never(*_args: object) -> dict:
        raise AssertionError("the suggestion was searched again")

    monkeypatch.setattr(carry, "marker_reuse_suggestion", never)
    offer = {"run_id": "a" * 32, "stages": [{"stage": "plan", "command": "x"}]}
    assert (next_command(tmp_path, run_root, {"verb": "prepare", "stage": "plan"}, None, offer) or "").endswith(" --reuse-from " + "a" * 32)  # the scan has its offer: no second search
    assert "--reuse-from" not in (next_command(tmp_path, run_root, {"verb": "prepare", "stage": "tc-generator:rework-2"}) or "")  # a stage no reuse takes: no search at all


def test_the_scan_searches_the_earlier_runs_once_for_its_suggestion_and_its_next_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    real = carry.marker_reuse_suggestion
    monkeypatch.setattr(carry, "marker_reuse_suggestion", lambda *args: calls.append(args) or real(*args))
    code, payload = _scan(_python_project(tmp_path, runtime=False), monkeypatch)
    assert code == 0 and payload["next_command"] and len(calls) == 1


def test_a_plan_has_no_flag_where_the_suggestion_offers_the_marker_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.run_status import next_command

    run_root, attempt_id, inputs = _fresh(tmp_path)
    module = next(row for row in pilot_state.derive_state(run_root)["attempts"] if row["attempt_id"] == attempt_id)["module"]
    source_id = _parts_source(tmp_path, monkeypatch, inputs, module, "m", 1)
    monkeypatch.setattr(pilot_state, "_marker_base", lambda source: inputs)
    monkeypatch.setattr(pilot_state, "_cases_rows", lambda *args: ([], {"cases": carry.reason_for("REVIEW_NOT_ACCEPTED", verdict="не принято", more="")}))
    assert carry.marker_reuse_suggestion(run_root, attempt_id)["run_id"] == source_id
    assert (next_command(tmp_path, run_root, {"verb": "prepare", "stage": "context-marker:batch-001"}) or "").endswith(f" --reuse-from {source_id}")
    assert "--reuse-from" not in (next_command(tmp_path, run_root, {"verb": "prepare", "stage": "plan"}) or "")


def test_a_request_of_the_code_is_neither_a_stage_taken_nor_done_anew(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.run_status import next_command

    run_root, attempt_id, inputs = _fresh(tmp_path)
    module = next(row for row in pilot_state.derive_state(run_root)["attempts"] if row["attempt_id"] == attempt_id)["module"]
    source_id = _parts_source(tmp_path, monkeypatch, inputs, module, "controller:cases-import", 2)
    monkeypatch.setattr(pilot_state, "_marker_base", lambda source: inputs)
    pilot_state.publish_model_request(run_root, attempt_id, "context-marker:requirements", model_id="controller:cases-import", invocation_id="code", input_digests=inputs[:2])
    assert (next_command(tmp_path, run_root, {"verb": "prepare", "stage": "context-marker:batch-001"}) or "").endswith(f" --reuse-from {source_id}")




def test_a_repeat_with_nothing_offered_says_why_the_cases_are_not_carried_where_they_never_are(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import carry

    _source(tmp_path)
    run_root, attempt_id, _inputs = _fresh(tmp_path, changed=True)
    plain = carry.marker_reuse_suggestion(run_root, attempt_id)
    assert plain["run_id"] is None and plain["cases"]["code"] != "NO_CARRY_CSV", plain  # a run of cases only: the cases may be carried; what keeps them is another reason
    monkeypatch.setattr(carry, "_csv_given", lambda root: True)  # the cases of a file: the profile of the autotests answers the same way
    said = carry.marker_reuse_suggestion(run_root, attempt_id)
    assert said["run_id"] is None and (said["cases"]["code"], said["cases"]["reason"]) == ("NO_CARRY_CSV", carry.REASONS["NO_CARRY_CSV"]), said


def test_a_repeat_of_a_run_with_autotests_says_what_a_run_of_cases_says(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _source(tmp_path)
    run_root, attempt_id, _inputs = _fresh(tmp_path, changed=True)
    plain = carry.marker_reuse_suggestion(run_root, attempt_id)
    real = pilot_state._attempt_of
    monkeypatch.setattr(pilot_state, "_attempt_of", lambda *args: {**real(*args), "policy_profile": "local-pilot-v1"})  # the profile of mode B
    said = carry.marker_reuse_suggestion(run_root, attempt_id)
    assert said["run_id"] is None and said["cases"]["code"] != "NO_CARRY_AUTOTESTS"
    assert (said["cases"]["code"], said["cases"]["reason"]) == (plain["cases"]["code"], plain["cases"]["reason"]), said  # the cases are carried by either profile


def test_a_first_run_has_no_earlier_run_to_say_anything_about(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import carry

    monkeypatch.setattr(carry, "_csv_given", lambda root: True)
    run_root, attempt_id, _inputs = _fresh(tmp_path)
    assert carry.marker_reuse_suggestion(run_root, attempt_id) == {"run_id": None, "reason": "нет прошлого прогона с разметкой", "code": "NO_SOURCE"}


def _suggestion_after_pack_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, new_pack: bool) -> dict:
    """A source of the same project, a new run whose inputs differ (a file added), and — when ``new_pack`` — a package other than the source's."""
    source_root, _attempt = _source(tmp_path)
    run_root, attempt_id, _inputs = _fresh(tmp_path, changed=True)
    if new_pack:
        monkeypatch.setattr(pilot_state, "skill_pack_digest", lambda: "sha256:" + "e" * 64)
    reuse = marker_reuse_suggestion(run_root, attempt_id)
    assert reuse["run_id"] is None and reuse["source_run_id"] == source_root.name
    return reuse


def test_a_changed_package_is_the_first_reason_of_the_scan_whatever_else_changed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reuse = _suggestion_after_pack_change(tmp_path, monkeypatch, new_pack=True)
    assert reuse["code"] == "PACK_UPDATED" and reuse["reason"] == f"прогон {reuse['source_run_id']}: {carry.REASONS['PACK_UPDATED']}", reuse
    assert reuse["details"]["this_pack"] == "sha256:" + "e" * 64 and "входы иные" not in reuse["reason"]  # the fingerprints are apart, the words are one


def test_the_same_package_and_a_changed_input_keeps_the_reason_about_the_inputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reason = _suggestion_after_pack_change(tmp_path, monkeypatch, new_pack=False)["reason"]
    assert "входы иные" in reason and "пакет" not in reason, reason


def _cases_reason(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, new_pack: bool) -> str:
    from tools.model_inputs import _cases_rows, _run_source

    source_root, _attempt = _source(tmp_path)
    run_root, attempt_id, _inputs = _fresh(tmp_path, changed=True)
    source = _run_source(tmp_path, source_root.name, whole=False)
    if new_pack:
        monkeypatch.setattr(pilot_state, "skill_pack_digest", lambda: "sha256:" + "e" * 64)
    rows, said = _cases_rows(tmp_path, run_root, derive_state(run_root), attempt_id, source, lambda stage: stage)
    assert rows == []
    from tools import carry

    return carry.say(said["cases"])


def test_a_changed_package_is_the_first_reason_of_the_cases_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import carry

    assert _cases_reason(tmp_path, monkeypatch, new_pack=True) == carry.REASONS["PACK_UPDATED"]


def test_the_same_package_and_changed_inputs_keep_the_reason_of_the_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _cases_reason(tmp_path, monkeypatch, new_pack=False).startswith("входы иные")


@pytest.mark.parametrize(("receipt", "answer", "taken"), [("ctx-2", "answer", True), ("ctx-other", "answer", False), ("ctx-2", "another", False)])
def test_a_part_of_a_marker_is_taken_after_the_template_of_zephyr_was_set(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, receipt: str, answer: str, taken: bool) -> None:
    """The scan offers every part; the step of a part read its answer for a receipt and its receipt for the inventory."""
    from tools import model_inputs

    files = {"ctx-1": "src/a.py", "ctx-2": "src/a.py", "ctx-other": "src/b.py"}
    stage = "context-marker:batch-001"
    source = {"run_id": "r", "root": tmp_path, "state": {}, "attempt": {"attempt_id": "S"}, "stages": {stage: ({"input_digests": ["inv-1", "ctx-1", "answer"], "role_policy": "p", "digest": "d", "model_id": "m"}, "x")}}
    monkeypatch.setattr(model_inputs, "_checked_source", lambda *_args: (source, "marker"))
    monkeypatch.setattr(model_inputs, "_tokens", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(model_inputs, "_of_the_template", lambda *_args: {".skillsrc", "zephyr/f.csv"})
    monkeypatch.setattr(model_inputs, "read_context_selection", lambda _root, _attempt, digest, live: {"files": [{"project_path": files[digest], "content_digest": files[digest]}]})

    def reuse() -> dict:
        return model_inputs._reuse_source(tmp_path, tmp_path, {}, {"attempt_id": "A"}, stage, ["inv-2", receipt, answer], "p", "r")

    if taken:
        assert reuse()["run_id"] == "r"
    else:
        with pytest.raises(ValueError, match="MODEL_REUSE_REFUSED"):
            reuse()
