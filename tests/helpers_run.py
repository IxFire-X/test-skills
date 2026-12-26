"""Runs and their steps: a new run, a run with the generator answers published, the marker, the scope pause, imports (moved out of tests/test_*.py, v0.9 step 0.3)."""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.helpers import build_phase_two_baseline, phase_two_baseline
from tests.helpers_canon import automated_document
from tests.helpers_cli import ROOT
from tests.helpers_project import CSV, csv_project, nested_args
from tests.snapshots import key_of, restored, shared
from tools import api, pilot_state, run_pipeline, stage_steps
from tools.pilot_state import append_event, closure_cached, create_run


# ---- from tests/test_reviewer_protocol.py --------------------------------------------------------

def json_digest(value):
    return "sha256:" + hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def review_package(base_bytes=1):
    context_digest = "sha256:" + "e" * 64
    package = {"candidate_digest": "sha256:" + "a" * 64, "candidate_receipt_digest": "sha256:" + "b" * 64, "assembly_digest": "sha256:" + "c" * 64, "context_marker_output_digest": "sha256:" + "9" * 64, "generator_batches": [{"batch_id": "BATCH-fixture", "digest": "sha256:" + "f" * 64, "context_receipt_digest": context_digest}], "inventory_digest": "sha256:" + "d" * 64, "context_receipt_digests": [context_digest], "base_package_byte_count": base_bytes}
    package["package_digest"] = json_digest(package)
    return package


def review_session(*events, same_model=True, same_invocation=False, host=True, status="COMPLETED", package=None, review_verdict="ПРИНЯТО"):
    package = review_package() if package is None else package
    candidate = {"document_id": "TCDOC-x", "revision": 1, "document_sha256": "sha256:" + "a" * 64}
    rejected = review_verdict == "ТРЕБУЕТ ДОРАБОТКИ"
    review = {
        "schema_version": "5.0.0",
        "stage": "tc-reviewer",
        "artifacts": {"validation_report": {
            "verdict": review_verdict,
            "candidate": candidate,
            "effective": None if rejected else candidate,
            "reviewed_case_ids": ["TC-x"],
            "findings": ([{
                "severity": "BLOCKING", "code": "REVIEW_REJECTED",
                "message": "candidate needs rework", "evidence": ["REQ-x"],
                "related_ids": ["TC-x"],
            }] if rejected else []),
            "corrections": [],
        }},
        "warnings": [],
    }
    event_rows = [dict(event) for event in events]
    provided = []
    for event in event_rows:
        if event["event_type"] == "EVIDENCE_PROVIDED":
            provided.append(event["provided_digest"])
            event["cumulative_package_digest"] = json_digest({"package_digest": package["package_digest"], "evidence_digests": provided})
        if event["event_type"] == "AUTHORITATIVE_VERDICT":
            report = review["artifacts"]["validation_report"]
            event["report_digest"] = json_digest(report)
            event["verdict_digest"] = json_digest({"verdict": report["verdict"], "effective": report["effective"]})
            event["verdict"] = "REJECTED" if rejected else "ACCEPTED"
    isolation = {"fresh_context": host, "distinct_invocations": not same_invocation, "role_policy": "canonical-reviewer-v1"}
    isolation["evidence_digest"] = json_digest(isolation)
    value = {
        "schema_version": "1.0.0", "session_id": "review-session-1",
        "package_binding": package, "context_budget_bytes": 1000, "generator_role": "generator", "reviewer_role": "canonical-reviewer",
        "generator_invocation_id": "invoke-1", "reviewer_invocation_id": "invoke-1" if same_invocation else "invoke-2",
        "host_isolation": isolation,
        "events": event_rows, "status": status,
    }
    value["digest"] = json_digest(value)
    return value, package, review


def new_run(tmp_path: Path, profile: str = "cases-only-v1"):
    from tests.spine_helpers import run_phase_one_spine

    identity = {"project": str(tmp_path.resolve()), "module": ".", "policy_profile": profile}
    baseline = build_phase_two_baseline(tmp_path, identity, skill_pack_root=tmp_path / ".pilot-runs")
    run = run_phase_one_spine(tmp_path, profile, {"request_id": "review-1", "execution_requested": profile == "local-pilot-v1"}, identity, baseline, {})
    run_root = Path(run["run"]["run_root"])
    attempt_id = run["state"]["attempts"][0]["attempt_id"]
    return run_root, attempt_id


def bind_session(tmp_path: Path, session: dict, package: dict, profile: str = "cases-only-v1"):
    from tools.orchestrate_test_case_revision import open_reviewer_session

    run_root, attempt_id = new_run(tmp_path, profile)
    start = {key: session[key] for key in ("session_id", "generator_role", "reviewer_role", "generator_invocation_id", "reviewer_invocation_id", "host_isolation", "context_budget_bytes")}
    boundary = open_reviewer_session(run_root, attempt_id, package, start)
    session["boundary_digest"] = boundary["digest"]
    session["digest"] = json_digest({key: value for key, value in session.items() if key != "digest"})
    return run_root, attempt_id


def started_event():
    return {"ordinal": 1, "event_type": "REVIEW_SESSION_STARTED"}


def verdict_event():
    return {"ordinal": 2, "event_type": "AUTHORITATIVE_VERDICT", "verdict": "ACCEPTED", "verdict_digest": "sha256:" + "1" * 64}


def completed_event():
    return {"ordinal": 3, "event_type": "REVIEW_SESSION_COMPLETED"}


# ---- from tests/test_review_requested.py ---------------------------------------------------------

def put_json(path: Path, value) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(value, ensure_ascii=False).encode("utf-8"))
    return str(path)


def mark_written(run_root: Path) -> None:
    """An ownership receipt in the run by its name, of no attempt of its journal: enough for the reader of the written files to open the run."""
    (run_root / "receipts").mkdir(exist_ok=True)
    (run_root / "receipts" / f"{'0' * 32}.materialization-ownership.json").write_text("{}", encoding="utf-8")


def journal_bytes(run_root: Path) -> bytes:
    """J1: the journal WITHOUT its COMMAND_REFUSED events (every refusal adds one); the value remembers how many there were, so a test
    that compares «before / after a refusal» states the one event the refusal added with ``assert_refused_once``."""
    from tests.journal_helpers import journal_minus_refusals

    return journal_minus_refusals(run_root)


@closure_cached  # W4.1: built in one closure_cache, as a command builds it
def generated_run(tmp_path: Path, self_review: bool = False, generated: bool = True, header: dict | None = None,
                  requirements: list | None = None) -> dict:
    """The run of build_generated_run, built once per test process for these arguments and restored in its own project folder
    (tests/snapshots.py): use ``run["project"]``, not ``tmp_path / "project"``.  Where a test patched a function the build calls (another
    project, other fragments, a spy on the requests) it gets a build of its own; a patch deeper than these, or of a value, needs
    build_generated_run."""
    if build_is_patched():
        return build_generated_run(tmp_path, self_review, generated, header, requirements)
    key = key_of("generated-run", self_review, generated, header, requirements)
    return restored(tmp_path, key, lambda project: build_generated_run(project.parent, self_review, generated, header, requirements))[1]


def _places_of_the_build() -> list[tuple[Any, str]]:
    """Where build_generated_run takes the functions it calls by name, and the module that defines each one (pilot_state serves
    derive_state of run_journal: a patch there reaches the build too)."""
    import tests.helpers_canon as canon
    from tools import batch_assembly, pilot_state, project_inventory

    here = sys.modules[__name__]
    called = {canon: ("batch_fragment", "batch_header", "batch_plan"), here: ("new_run", "review_session"), batch_assembly: ("assemble_candidate",),
              pilot_state: ("derive_state", "publish_context_selection", "publish_model_request", "publish_model_stage_artifact",
                            "publish_generator_input", "publish_prior_capabilities"),
              project_inventory: ("read_execution_baseline", "read_inventory_receipt", "select_context_batches")}
    places = [(module, name) for module, names in called.items() for name in names]
    homes = [(sys.modules[getattr(module, name).__module__], name) for module, name in places]
    return list(dict.fromkeys(places + homes))


_PLACES = _places_of_the_build()  # read before any test patched them


def _called_by_the_build() -> dict[tuple[Any, str], Any]:
    """The functions of the build, as their places hold them now."""
    return {place: getattr(*place) for place in _PLACES}


_AS_IMPORTED = _called_by_the_build()  # before any test patched them


def build_is_patched() -> bool:
    """A function the build calls is not the one of the import, or is a lambda or a local function put there (a module may serve the
    function of another one under its name, as pilot_state the steps of model_steps)."""
    return any(function is not _AS_IMPORTED[place] or function.__qualname__ != place[1] for place, function in _called_by_the_build().items())


@closure_cached  # W4.1: built in one closure_cache, as a command builds it
def build_generated_run(tmp_path: Path, self_review: bool = False, generated: bool = True, header: dict | None = None,
                        requirements: list | None = None) -> dict:
    """A run in ``tmp_path / "project"`` with the context, the marker and two generator answers published, started as new_run starts
    one; *header*, *requirements* — another canonical header and source requirements (PG1: 1.1.0 for param_group, no Russian)."""
    from tests.helpers_canon import batch_fragment, batch_header, batch_plan
    from tools.pilot_state import derive_state, publish_context_selection, publish_model_request, publish_model_stage_artifact
    from tools.project_inventory import read_execution_baseline, read_inventory_receipt, select_context_batches

    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    (project / "src" / "evidence.py").write_text("value = 1\n", encoding="utf-8")
    (project / "src" / "extra.py").write_text("extra = 2\n", encoding="utf-8")  # FaT-10c: evidence the reviewer may ask for
    if self_review:  # FaT-10d: a run started with scan --accept-self-review (SELF admitted)
        from tests.helpers import build_phase_two_baseline
        from tests.spine_helpers import run_phase_one_spine

        identity = {"project": str(project.resolve()), "module": ".", "policy_profile": "cases-only-v1"}
        baseline_value = build_phase_two_baseline(project, identity, skill_pack_root=project / ".pilot-runs")
        started = run_phase_one_spine(project, "cases-only-v1", {"request_id": "review-1", "execution_requested": False, "accept_self_review": True},
                                      identity, baseline_value, {})
        run_root, attempt_id = Path(started["run"]["run_root"]), started["state"]["attempts"][0]["attempt_id"]
    else:
        run_root, attempt_id = new_run(project)
    attempt = next(row for row in derive_state(run_root)["attempts"] if row["attempt_id"] == attempt_id)
    baseline = read_execution_baseline(run_root.parent.parent, run_root, run_root / "baselines" / (attempt["baseline_digest"].removeprefix("sha256:") + ".json"))
    inventory = read_inventory_receipt(run_root.parent.parent, run_root, run_root / "inventories" / (baseline["inventory_digest"].removeprefix("sha256:") + ".json"))
    selected = select_context_batches(inventory, project, [next(item["opaque_id"] for item in inventory["files"] if item["project_path"] == "src/evidence.py")], byte_budget=4096)[0]["receipt"]
    context = publish_context_selection(run_root, attempt_id, selected)
    header = batch_header() if header is None else header
    plan = batch_plan(header, context, requirements)
    fragments = [batch_fragment(plan, context, 0), batch_fragment(plan, context, 1)]
    marker = {
        "schema_version": "5.0.0", "stage": "context-marker",
        "artifacts": {"analytics_documentation": {"requirements": []}, "source_code_and_diff": {"sources": ["src/evidence.py — immutable test source"]}},
        "warnings": [],
    }
    from tools.batch_assembly import assemble_candidate

    marker["artifacts"]["analytics_documentation"]["requirements"] = assemble_candidate(header, plan, fragments)[0]["source_requirements"]
    publish_model_request(run_root, attempt_id, "context-marker:baseline", model_id="model-context", invocation_id=f"context-{attempt_id}",
                          input_digests=[baseline["requirements"]["digest"], baseline["inventory_digest"], context["digest"]])
    marker_digest = publish_model_stage_artifact(run_root, attempt_id, "context-marker:baseline", marker)["content_digest"]
    for index, fragment in enumerate(fragments if generated else [], start=1):  # FaT-DG: generated=False stops before the generator
        if index == 1:
            from tools.pilot_state import publish_generator_input

            publish_generator_input(run_root, attempt_id, "header", header)
            publish_generator_input(run_root, attempt_id, "plan", plan)
        stage = f"tc-generator:{fragment['batch_id']}"
        prior = []
        if index > 1:  # FaT-BO: from batch 2 the capabilities of the accepted earlier batches are the fifth input
            from tools.pilot_state import publish_prior_capabilities

            prior = [publish_prior_capabilities(run_root, attempt_id, fragment["batch_id"])["digest"]]
        publish_model_request(run_root, attempt_id, stage, model_id="model-generator", invocation_id=f"invoke-{index}",
                              input_digests=[marker_digest, context["digest"], fragment["plan_digest"], fragment["header_digest"], *prior])
        publish_model_stage_artifact(run_root, attempt_id, stage, fragment)
    session, _package, _review = review_session()
    start = {key: session[key] for key in ("session_id", "generator_role", "reviewer_role", "generator_invocation_id", "reviewer_invocation_id", "host_isolation", "context_budget_bytes")}
    start["context_budget_bytes"] = 10_000_000  # the real package, not the 1000-byte fixture package
    tmp = run_root / "tmp"
    return {
        "run_root": run_root, "attempt_id": attempt_id, "project": project, "tmp": tmp, "fragment_digests": [row["digest"] for row in fragments],
        "header": put_json(tmp / "header.json", header), "plan": put_json(tmp / "plan.json", plan),
        "fragments": [put_json(tmp / f"fragment-{index}.json", value) for index, value in enumerate(fragments)],
        "inventory": put_json(tmp / "inventory.json", inventory), "context": put_json(tmp / "context.json", context),
        "marker": put_json(tmp / "marker.json", marker), "start": put_json(tmp / "session-start.json", start), "marker_digest": marker_digest,
    }


def document_digest_of(path: Path) -> str:
    from tools.canonical_document import document_sha256

    return document_sha256(json.loads(Path(path).read_bytes()))


def write_review_answer(run: dict, verdict: str = "ПРИНЯТО") -> str:
    candidate = json.loads((run["tmp"] / "candidate.json").read_bytes())
    selected = {"document_id": candidate["document_id"], "revision": candidate["revision"], "document_sha256": document_digest_of(run["tmp"] / "candidate.json")}
    rejected = verdict == "ТРЕБУЕТ ДОРАБОТКИ"
    report = {
        "verdict": verdict, "candidate": selected, "effective": None if rejected else selected,
        "reviewed_case_ids": [case["case_id"] for case in candidate["test_cases"]], "corrections": [],
        "findings": [{"severity": "BLOCKING", "code": "REVIEW_REJECTED", "message": "Нужна доработка.", "evidence": ["REQ"],
                      "related_ids": [candidate["test_cases"][0]["case_id"]]}] if rejected else [],
    }
    return put_json(run["tmp"] / "review.json", {"schema_version": "5.0.0", "stage": "tc-reviewer", "artifacts": {"validation_report": report}, "warnings": []})


# ---- from tests/test_pilot_state.py --------------------------------------------------------------

AUTHORIZATION = {"request_id": "request-1", "execution_requested": False}


def module_digest(root: Path) -> str:
    return pilot_state.module_selection_digest(root.parent.parent, ".")


def run_baseline(root: Path) -> dict:
    return phase_two_baseline(root, root.parent.parent, {"module": "."})


# ---- from tests/test_marker_parts.py -------------------------------------------------------------

def marker_requirements() -> list[dict]:
    return automated_document()["source_requirements"]


def marker_answer(sources: list[str], warnings: list[str] | None = None, requirements: list[dict] | None = None) -> dict:
    return {"schema_version": "5.0.0", "stage": "context-marker",
            "artifacts": {"analytics_documentation": {"requirements": requirements if requirements is not None else marker_requirements()},
                          "source_code_and_diff": {"sources": sources}},
            "warnings": list(warnings or [])}


def parts_run(tmp_path: Path, files: int = 3) -> tuple[Path, str, dict, list[dict]]:
    from tools.project_inventory import read_inventory_receipt, select_context_batches

    for index in range(files):
        (tmp_path / "src").mkdir(exist_ok=True)
        (tmp_path / "src" / f"part{index}.py").write_text(f"# part {index}\n" + "X = 1\n" * 12000, encoding="utf-8")
    root = Path(create_run(tmp_path, "cases-only-v1", AUTHORIZATION)["run_root"])
    append_event(root, "MODULE_SELECTED", actor="controller", artifact_digest=module_digest(root))
    baseline = run_baseline(root)
    attempt = pilot_state.create_attempt(root, {"project": str(tmp_path.resolve()), "module": ".", "policy_profile": "cases-only-v1"}, baseline)
    inventory = read_inventory_receipt(root.parent.parent, root, root / "inventories" / (baseline["inventory_digest"].removeprefix("sha256:") + ".json"))
    ids = [item["opaque_id"] for item in inventory["files"]]
    batches = select_context_batches(inventory, tmp_path, ids, byte_budget=100 * 1024)
    receipts = [pilot_state.publish_context_selection(root, attempt["attempt_id"], batch["receipt"]) for batch in batches]
    return root, attempt["attempt_id"], baseline, receipts


def shared_parts_run(tmp_path: Path, files: int = 3) -> tuple[Path, str, dict, list[dict]]:
    """``parts_run`` built once per test process (tests/snapshots.shared)."""
    return shared(tmp_path, parts_run, files)


def publish_requirements(root: Path, attempt_id: str, baseline: dict) -> dict:
    from tools.context_marker_merge import REQUIREMENTS_PLACEHOLDER

    pilot_state.publish_model_request(root, attempt_id, "context-marker:requirements", model_id="model-context", invocation_id="context-req",
                                      input_digests=[baseline["requirements"]["digest"], baseline["inventory_digest"]])
    return pilot_state.publish_model_stage_artifact(root, attempt_id, "context-marker:requirements", marker_answer([REQUIREMENTS_PLACEHOLDER], ["док — требование без ожидаемого результата"]))


def publish_part(root: Path, attempt_id: str, baseline: dict, index: int, receipt: dict, requirements: dict, value: dict,
                 *, legacy: bool = False) -> dict:
    """FaT-P3: a part binds the inventory, its receipt and the requirements answer — not the documents again; ``legacy`` is
    the form of the runs before P3 (the requirements digest first), which stays accepted."""
    stage = f"context-marker:batch-{index:03d}"
    head = [baseline["requirements"]["digest"]] if legacy else []
    pilot_state.publish_model_request(root, attempt_id, stage, model_id="model-context", invocation_id=f"context-part-{index}",
                                      input_digests=[*head, baseline["inventory_digest"], receipt["digest"], requirements["content_digest"]])
    return pilot_state.publish_model_stage_artifact(root, attempt_id, stage, value)


# ---- from tests/test_scope_pause.py --------------------------------------------------------------

GAP = "REQ-1 сценарий (docs/feature.md#pay) — нет наблюдаемого канала — блокирует проверку оплаты — как проверить оплату?"


def payment_marker_rows() -> list[dict]:
    texts = ["REQ-1 Оплата заказа картой.", "REQ-2 Возврат средств клиенту."]
    return [dict(row, text=text) for row, text in zip(marker_requirements(), texts)]


def paused_run(tmp_path: Path, warnings: list[str] | None = None):
    """A run whose single context marker is answered with two requirements and (by default) one gap warning."""
    root, attempt_id, baseline, receipts = parts_run(tmp_path, files=1)
    pilot_state.publish_model_request(root, attempt_id, "context-marker:baseline", model_id="m", invocation_id="marker",
                                      input_digests=[baseline["requirements"]["digest"], baseline["inventory_digest"], receipts[0]["digest"]])
    pilot_state.publish_model_stage_artifact(root, attempt_id, "context-marker:baseline",
                                             marker_answer(["src/part0.py — x"], [GAP] if warnings is None else warnings, requirements=payment_marker_rows()))
    return root, attempt_id, baseline, receipts


def shared_paused_run(tmp_path: Path, warnings: list[str] | None = None):
    """``paused_run`` built once per test process (tests/snapshots.shared)."""
    return shared(tmp_path, paused_run, warnings)


def submit_plan(capsys: pytest.CaptureFixture[str], root: Path) -> tuple[int, dict]:
    """The plan of the batches the way the agent asks for it: the subject in the slot, ``submit --stage plan``."""
    slot = root / "incoming" / "plan.json"
    slot.parent.mkdir(exist_ok=True)
    slot.write_text(json.dumps({"subject": "Оплата и возврат"}, ensure_ascii=False), encoding="utf-8")
    return api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "plan"])


def published_plan_of(root: Path, attempt_id: str) -> dict:
    return dict(pilot_state.generator_input(root.parents[1], root, pilot_state.derive_state(root), attempt_id, "plan"))


def record_scope(root: Path, attempt_id: str, *, excluded: list[str], reason: str | None, proceed: bool) -> dict:
    """The decision of the human, recorded the way ``submit --stage scope`` does it."""
    from tools import scope_pause

    answer = {"decision": "continue"} if proceed else {"decision": "exclude", "excluded": excluded, "reason": reason}
    return scope_pause.commit_decision(root, attempt_id, scope_pause.prepare_decision(root, attempt_id, answer))


def submit_scope(capsys: pytest.CaptureFixture[str], root: Path, answer: object) -> tuple[int, dict]:
    slot = root / "incoming" / "scope.json"
    slot.parent.mkdir(exist_ok=True)
    slot.write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
    return api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "scope"])


def api_with_capsys(capsys: pytest.CaptureFixture[str], argv: list[str]) -> tuple[int, dict]:
    code = api.main(argv)
    return code, json.loads(capsys.readouterr().out)


def scoped_plan(tmp_path: Path, **decision):
    from tools.batch_assembly import plan_batches
    from tools import scope_pause

    root, attempt_id, _baseline, receipts = paused_run(tmp_path)
    record_scope(root, attempt_id, **decision)
    header = pilot_state.publish_generator_input(root, attempt_id, "header", {"kind": "header", "title": "Заголовок"})["digest"]
    evidence = {"header_digest": header, "context_receipt_digest": receipts[0]["digest"]}
    plan = dict(plan_batches(payment_marker_rows(), evidence, out_of_scope=scope_pause.out_of_scope(scope_pause.read_decision(root, attempt_id))))
    pilot_state.publish_generator_input(root, attempt_id, "plan", plan)
    return root, attempt_id, plan


# ---- from tests/test_stage_steps.py --------------------------------------------------------------

def stage_call(capsys: pytest.CaptureFixture[str], command: str, root: Path, stage: str, *extra: str) -> tuple[int, dict]:
    code = api.main([command, "--run-root", str(root), "--stage", stage, *extra])
    return code, json.loads(capsys.readouterr().out)


def write_slot(root: Path, stage: str, value: object) -> None:
    slot = stage_steps.slot(root, stage)
    slot.parent.mkdir(exist_ok=True)
    slot.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def step_events(root: Path) -> list[str]:
    """The facts of the run; the line a refusal leaves (``COMMAND_REFUSED``) is not a step."""
    return [f"{row['event_type']}:{row.get('stage_instance_id')}" for row in pilot_state.derive_state(root)["events"] if row["event_type"] != "COMMAND_REFUSED"]


def durable_status(root: Path) -> dict:
    return run_pipeline._durable_status(root.parents[1], root, stage="status")


def generator_run(tmp_path: Path) -> dict:
    """A run with the context, the marker, the published header and plan (two batches) and a fragment for each; no request of the generator yet."""
    run = generated_run(tmp_path, generated=False)
    header = json.loads(Path(run["header"]).read_bytes())
    header.pop("digest", None)
    pilot_state.publish_generator_input(run["run_root"], run["attempt_id"], "header", header)
    pilot_state.publish_generator_input(run["run_root"], run["attempt_id"], "plan", json.loads(Path(run["plan"]).read_bytes()))
    fragments = [json.loads(Path(path).read_bytes()) for path in run["fragments"]]
    return {**run, "root": run["run_root"], "stages": [f"tc-generator:{item['batch_id']}" for item in fragments], "values": fragments}


def shared_generator_run(tmp_path: Path) -> dict:
    """``generator_run`` built once per test process (tests/snapshots.shared)."""
    return shared(tmp_path, generator_run)


def answer_batch(capsys: pytest.CaptureFixture[str], run: dict, index: int, *extra: str) -> tuple[int, dict]:
    """``prepare`` the batch, put its fragment in the slot, ``submit``."""
    assert stage_call(capsys, "prepare", run["root"], run["stages"][index])[0] == 0
    write_slot(run["root"], run["stages"][index], run["values"][index])
    return stage_call(capsys, "submit", run["root"], run["stages"][index], *extra)


# ---- from tests/test_scan_guard.py ---------------------------------------------------------------

DOCS = "services/api/docs/feature.md"


def scan_request(project: Path, **extra) -> SimpleNamespace:
    args = nested_args(project)
    args.docs = [DOCS]
    for key, value in extra.items():
        setattr(args, key, value)
    return args


def scan_nested(project: Path, monkeypatch: pytest.MonkeyPatch, **extra) -> tuple[int, dict]:
    payloads: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", payloads.append)
    code = run_pipeline.cmd_scan(scan_request(project, **extra))
    monkeypatch.undo()
    return code, payloads[-1]


def run_ids(project: Path) -> list[str]:
    return sorted(path.name for path in (project / ".pilot-runs").iterdir() if path.is_dir())


def status_payload(project: Path, run_id: str, monkeypatch: pytest.MonkeyPatch) -> dict:
    payloads: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", payloads.append)
    run_pipeline.cmd_status(SimpleNamespace(project=str(project), run=run_id))
    monkeypatch.undo()
    return payloads[-1]


def run_command(command: str) -> subprocess.CompletedProcess:
    argv = command if os.name == "nt" else shlex.split(command)
    return subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})


def send_to_rework(project: Path, scan: dict) -> None:
    from tools.orchestrate_test_case_revision import open_reviewer_session, validate_reviewer_session

    run_root, attempt_id = Path(scan["run_root"]), scan["attempt_id"]
    session, binding, review = review_session(started_event(), verdict_event(), completed_event(), review_verdict="ТРЕБУЕТ ДОРАБОТКИ")
    start = {key: session[key] for key in ("session_id", "generator_role", "reviewer_role", "generator_invocation_id",
                                           "reviewer_invocation_id", "host_isolation", "context_budget_bytes")}
    session["boundary_digest"] = open_reviewer_session(run_root, attempt_id, binding, start)["digest"]
    session["digest"] = json_digest({key: value for key, value in session.items() if key != "digest"})
    validate_reviewer_session(session, binding, review, run_root=run_root, attempt_id=attempt_id)


# ---- from tests/test_openspec_selection.py -------------------------------------------------------

def openspec_scan(project: Path, monkeypatch: pytest.MonkeyPatch, docs: list[str], expect: int = 0, new_run: bool = True, cases: str | None = None) -> dict:
    payloads: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", payloads.append)
    args = SimpleNamespace(project=str(project), module=None, target=None, docs=docs, profile="cases-only-v1", new_run=new_run, cases=cases)
    assert run_pipeline.cmd_scan(args) == expect, payloads[-1]
    return payloads[-1]


# ---- from tests/test_self_review.py --------------------------------------------------------------

def self_review_run(tmp_path: Path, profile: str = "local-pilot-v1", *, flag: bool) -> tuple[Path, str]:
    from tests.helpers import build_phase_two_baseline
    from tests.spine_helpers import run_phase_one_spine

    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "tests").mkdir(exist_ok=True)
    identity = {"project": str(tmp_path.resolve()), "module": ".", "policy_profile": profile}
    baseline = build_phase_two_baseline(tmp_path, identity, skill_pack_root=tmp_path / ".pilot-runs")
    authorization = {"request_id": "self-review", "execution_requested": profile == "local-pilot-v1"}
    if flag:
        authorization["accept_self_review"] = True
    run = run_phase_one_spine(tmp_path, profile, authorization, identity, baseline, {})
    return Path(run["run"]["run_root"]), run["state"]["attempts"][0]["attempt_id"]


# ---- from tests/test_review_open_recovery.py -----------------------------------------------------

def crash_once(monkeypatch, owner, name: str, when=lambda *a, **k: True) -> None:
    real = getattr(owner, name)
    state = {"done": False}

    def crash(*args, **kwargs):
        if not state["done"] and when(*args, **kwargs):
            state["done"] = True
            raise OSError(f"simulated crash in {name}")
        return real(*args, **kwargs)

    monkeypatch.setattr(owner, name, crash)


# ---- from tests/test_cases_import.py -------------------------------------------------------------

def csv_scan(project: Path, monkeypatch: pytest.MonkeyPatch, **flags) -> tuple[int, dict]:
    from tools import run_pipeline

    printed: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", printed.append)
    args = SimpleNamespace(project=str(project), module="python-pytest", target=None, docs=None, cases="cases/zephyr.csv",
                           profile="local-pilot-v1", new_run=True)
    for key, value in flags.items():
        setattr(args, key, value)
    code = run_pipeline.cmd_scan(args)
    return code, json.loads(json.dumps(printed[-1], ensure_ascii=False))


def manual_fragment(plan: dict, context: dict, imported: dict, index: int) -> dict:
    """A fragment of one batch as the generator would give it: the human fields of the import, manual steps."""
    from tools.canonical_document import with_digest

    batch = plan["batches"][index]
    ns = batch["namespace"]
    rows = [case for case in imported["cases"] if case["source_requirement_id"] in batch["owned_source_requirement_ids"]]
    management = {"status": None, "folder": None, "components": [], "labels": [], "owner": None, "estimated_time": None,
                  "external_keys": {}, "external_links": {"issues": [], "pages": []}, "custom_fields": {}}
    fragment = {
        "schema_version": "1.0.0", "status": "COMPLETE", "batch_id": batch["batch_id"], "namespace": ns, "plan_digest": plan["digest"],
        "header_digest": plan["header_digest"], "context_receipt_digest": context["digest"], "context_receipt": context,
        "owned_source_requirement_ids": batch["owned_source_requirement_ids"],
        "requirements": [{"requirement_id": f"CREQ-{ns}-{n:03d}", "display_order": n, "text": row["objective"], "provenance": [row["source_requirement_id"]]}
                         for n, row in enumerate(rows, start=1)],
        "source_to_canonical_mappings": [{"source_requirement_id": row["source_requirement_id"], "canonical_requirement_ids": [f"CREQ-{ns}-{n:03d}"]}
                                         for n, row in enumerate(rows, start=1)],
        "operation_capabilities": [],
        "test_cases": [{
            "case_id": f"TC-{ns}-{n:03d}", "display_order": n, "requirement_ids": [f"CREQ-{ns}-{n:03d}"], "title": row["title"],
            "objective": row["objective"], "categories": ["functional"], "priority": row["priority"], "preconditions": row["preconditions"],
            "management": management,
            "steps": [{"step_id": f"STEP-{ns}-{n:03d}-{k}", "display_order": k, "action": step["action"], "test_data": step["test_data"],
                       "manual_only": True, "manual_reason": "Импорт: машинная часть ещё не достроена.", "automation_blockers": [],
                       "operation": None, "inputs": [], "outputs": [],
                       "expectations": [{"expectation_id": f"EXP-{ns}-{n:03d}-{k}-{j}", "display_order": j, "text": text, "assertions": []}
                                        for j, text in enumerate(step["expectations"], start=1)]}
                      for k, step in enumerate(row["steps"], start=1)],
        } for n, row in enumerate(rows, start=1)],
        "diagnostics": [],
    }
    return with_digest(fragment)


@closure_cached  # W4.1: built in one closure_cache, as a command builds it
def csv_to_generator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, csv_text: str = CSV, **plan_options) -> dict:
    """scan --cases → the requirements answered by code (prepare) → the code part of the marker → merge → header and plan published."""
    from tests.helpers_canon import batch_header
    from tools import api, context_marker_parts, pilot_state
    from tools.batch_assembly import plan_batches
    from tools.context_marker_merge import REQUIREMENTS_PLACEHOLDER

    project = csv_project(tmp_path, csv_text)
    _code, scan = csv_scan(project, monkeypatch)
    root, attempt_id = Path(scan["run_root"]), scan["attempt_id"]
    assert api.main(["prepare", "--run-root", str(root), "--stage", "context-marker:requirements"]) == 0
    state = pilot_state.derive_state(root)
    requirements_answer = next(event["artifact_digest"] for event in state["events"] if event["event_type"] == "MODEL_RESPONSE_RECEIVED")
    answer = pilot_state.read_model_stage_artifact(root, attempt_id, "context-marker:requirements", requirements_answer)["artifact"]
    assert answer["artifacts"]["source_code_and_diff"]["sources"] == [REQUIREMENTS_PLACEHOLDER]
    [part] = [row for row in context_marker_parts.plan(root)["parts"] if row["stage"] == "context-marker:batch-001"]
    pilot_state.publish_model_request(root, attempt_id, "context-marker:batch-001", model_id="model-context", invocation_id="context-part-1",
                                      input_digests=part["input_digests"])
    pilot_state.publish_model_stage_artifact(root, attempt_id, "context-marker:batch-001", {
        **answer, "artifacts": {**answer["artifacts"], "source_code_and_diff": {"sources": ["src/sample.py — combine склеивает два значения"]}}})
    marker = context_marker_parts.merge_parts(root)
    context = next(pilot_state.read_context_selection(root, attempt_id, event["artifact_digest"]) for event in pilot_state.derive_state(root)["events"]
                   if event["event_type"] == "CONTEXT_SELECTED")
    header = pilot_state.publish_generator_input(root, attempt_id, "header", batch_header())
    imported = pilot_state.read_attempt_receipt(root, attempt_id, "imported-cases", "ARTIFACT_PUBLISHED")["record"]["imported"]
    plan = plan_batches(answer["artifacts"]["analytics_documentation"]["requirements"],
                        {"header_digest": header["digest"], "context_receipt_digest": context["digest"]},
                        **({"imported": imported} if plan_options else {}), **plan_options)
    published_plan = pilot_state.publish_generator_input(root, attempt_id, "plan", plan)
    return {"project": project, "root": root, "attempt_id": attempt_id, "marker": marker["content_digest"], "context": context,
            "header": batch_header(), "header_digest": header["digest"], "plan": plan, "plan_digest": published_plan["digest"], "imported": imported,
            "batch_skeletons": published_plan.get("batch_skeletons", {}), "published_plan": published_plan}


def batch_skeleton(run: dict, index: int = 0) -> str:
    """FaT-SKB: the digest of the skeleton of batch *index* — the last generator input of that batch."""
    return run["batch_skeletons"][run["plan"]["batches"][index]["batch_id"]]


def batch_stage(run: dict, index: int = 0) -> str:
    return f"tc-generator:{run['plan']['batches'][index]['batch_id']}"


# ---- from tests/test_cases_import_docs.py --------------------------------------------------------

DOC = "# Сумма\n\nR01. combine склеивает строки через двоеточие.\nR02. combine отказывает на None.\nR03. Результат — строка.\n"


def docs_csv_project(tmp_path: Path) -> Path:
    project = csv_project(tmp_path, CSV)
    (project / "docs" / "req.md").write_bytes(DOC.encode("utf-8"))
    return project


def doc_requirements() -> list[dict]:
    digest = "sha256:" + hashlib.sha256(DOC.encode("utf-8")).hexdigest()
    return [{"source_requirement_id": f"SREQ-000{n}", "display_order": n, "text": text, "provenance": [f"docs/req.md:{n + 2}"], "digest": digest}
            for n, text in enumerate(["combine склеивает строки через двоеточие.", "combine отказывает на None.", "Результат — строка."], start=1)]


LINKS = [{"row": 2, "source_requirement_ids": ["SREQ-0001", "SREQ-0003"], "verdict": "fits"},  # a plain document: every row is judged
         {"row": 3, "source_requirement_ids": [], "reason": "пустая правая часть в документах не описана", "verdict": "fits"}]


def links_answer(links=LINKS) -> dict:
    from tools.context_marker_merge import REQUIREMENTS_PLACEHOLDER

    return {"schema_version": "5.0.0", "stage": "context-marker",
            "artifacts": {"analytics_documentation": {"requirements": doc_requirements(), **({"case_links": links} if links is not None else {})},
                          "source_code_and_diff": {"sources": [REQUIREMENTS_PLACEHOLDER]}},
            "warnings": []}


def scanned_docs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, str]:
    project = docs_csv_project(tmp_path)
    code, scan = csv_scan(project, monkeypatch, docs=["docs/req.md"])
    assert code == 0, scan
    return project, Path(scan["run_root"]), scan["attempt_id"]


def request_requirements(root: Path, attempt_id: str) -> None:
    from tools import context_marker_parts, pilot_state

    [step] = [row for row in context_marker_parts.plan(root)["parts"] if row["stage"] == "context-marker:requirements"]
    assert "by_code" not in step, step  # with --docs the model answers the requirements step
    pilot_state.publish_model_request(root, attempt_id, "context-marker:requirements", model_id="model-context",
                                      invocation_id="context-req", input_digests=step["input_digests"])


def docs_to_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exclude: tuple[str, ...] = (), links=LINKS) -> dict:
    from tests.helpers_canon import batch_header
    from tools import context_marker_parts, pilot_state
    from tools.batch_assembly import plan_batches

    project, root, attempt_id = scanned_docs(tmp_path, monkeypatch)
    with pytest.raises(Exception, match="IMPORT_LINKS_NOT_ANSWERED"):
        from tools.cases_import import import_requirements

        import_requirements(root, attempt_id)
    request_requirements(root, attempt_id)
    answer = pilot_state.publish_model_stage_artifact(root, attempt_id, "context-marker:requirements", links_answer(links))
    pilot_state.publish_imported_cases(root, attempt_id)  # the skeleton: the first act of `submit --stage plan`
    [part] = [row for row in context_marker_parts.plan(root)["parts"] if row["stage"] == "context-marker:batch-001"]
    pilot_state.publish_model_request(root, attempt_id, "context-marker:batch-001", model_id="model-context", invocation_id="part-1",
                                      input_digests=part["input_digests"])
    value = pilot_state.read_model_stage_artifact(root, attempt_id, "context-marker:requirements", answer["content_digest"])["artifact"]
    pilot_state.publish_model_stage_artifact(root, attempt_id, "context-marker:batch-001", {
        **value, "artifacts": {**value["artifacts"], "source_code_and_diff": {"sources": ["src/sample.py — combine склеивает два значения"]}}})
    marker = context_marker_parts.merge_parts(root)
    context = next(pilot_state.read_context_selection(root, attempt_id, event["artifact_digest"]) for event in pilot_state.derive_state(root)["events"]
                   if event["event_type"] == "CONTEXT_SELECTED")
    header = pilot_state.publish_generator_input(root, attempt_id, "header", batch_header())
    imported = pilot_state.read_attempt_receipt(root, attempt_id, "imported-cases", "ARTIFACT_PUBLISHED")["record"]["imported"]
    requirements = marker["artifact"]["artifacts"]["analytics_documentation"]["requirements"]
    out_of_scope = ()
    if exclude:  # the human leaves a requirement out on the pause
        from tools import scope_pause

        scope_pause.commit_decision(root, attempt_id, scope_pause.prepare_decision(
            root, attempt_id, {"decision": "exclude", "excluded": list(exclude), "reason": "нет стенда"}))
        out_of_scope = scope_pause.out_of_scope(scope_pause.read_decision(root, attempt_id))
    plan = plan_batches(requirements, {"header_digest": header["digest"], "context_receipt_digest": context["digest"]}, imported=imported, out_of_scope=out_of_scope)
    published = pilot_state.publish_generator_input(root, attempt_id, "plan", plan)
    return {"project": project, "root": root, "attempt_id": attempt_id, "marker": marker["content_digest"], "requirements": requirements,
            "context": context, "header": batch_header(), "header_digest": header["digest"], "plan": plan, "plan_digest": published["digest"],
            "imported": imported, "batch_skeletons": published.get("batch_skeletons", {})}


def _docs_plan_alone(project: Path, exclude: tuple[str, ...], links) -> dict:
    """``docs_to_plan`` into the folder of a snapshot, under patches of its own: none of the build outlives it."""
    project.rmdir()  # the project of the CSV is copied to <folder>/project, which must not be there yet
    with pytest.MonkeyPatch.context() as patches:
        return docs_to_plan(project.parent, patches, exclude, links)


def shared_docs_to_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exclude: tuple[str, ...] = (), links=LINKS) -> dict:
    """``docs_to_plan`` built once per test process (tests/snapshots.shared).  As after a build of its own, the scan leaves
    ``run_pipeline._print`` patched."""
    run = shared(tmp_path, _docs_plan_alone, exclude, links, own=lambda: docs_to_plan(tmp_path, monkeypatch, exclude, links))
    monkeypatch.setattr(run_pipeline, "_print", lambda _payload: None)
    return run


NEW_MANAGEMENT = {"status": None, "folder": None, "components": [], "labels": [], "owner": None, "estimated_time": None,
                  "external_keys": {}, "external_links": {"issues": [], "pages": []}, "custom_fields": {}}


def imported_fragment(run: dict) -> dict:
    """The fragment of the one batch: one canonical requirement per owned source requirement, the human fields and the
    management of the import, a case traced to every requirement it is linked to; manual steps."""
    from tools.canonical_document import with_digest
    from tools.cases_import import canonical_management, case_sources

    [batch] = run["plan"]["batches"]
    ns = batch["namespace"]
    owned = batch["owned_source_requirement_ids"]
    creq = {source: f"CREQ-{ns}-{n:03d}" for n, source in enumerate(owned, start=1)}
    text = {row["source_requirement_id"]: row["text"] for row in run["requirements"]}
    new = [{"source_requirement_ids": [gap["source_requirement_id"]], "title": f"Новый кейс {gap['source_requirement_id']}", "objective": gap["text"],
            "priority": "MEDIUM", "preconditions": [], "management": NEW_MANAGEMENT,
            "steps": [{"action": "Проверить требование", "test_data": "—", "expectations": [gap["text"]]}]}
           for gap in run["imported"].get("gaps") or []]  # one case per requirement without a case, Key empty
    return with_digest({
        "schema_version": "1.0.0", "status": "COMPLETE", "batch_id": batch["batch_id"], "namespace": ns, "plan_digest": run["plan"]["digest"],
        "header_digest": run["plan"]["header_digest"], "context_receipt_digest": run["context"]["digest"], "context_receipt": run["context"],
        "owned_source_requirement_ids": owned,
        "requirements": [{"requirement_id": creq[source], "display_order": n, "text": text[source], "provenance": [source]}
                         for n, source in enumerate(owned, start=1)],
        "source_to_canonical_mappings": [{"source_requirement_id": source, "canonical_requirement_ids": [creq[source]]} for source in owned],
        "operation_capabilities": [],
        "test_cases": [{
            "case_id": f"TC-{ns}-{n:03d}", "display_order": n, "requirement_ids": [creq[source] for source in case_sources(row)], "title": row["title"],
            "objective": row["objective"], "categories": ["functional"], "priority": row["priority"], "preconditions": row["preconditions"],
            "management": canonical_management(row) if "key" in row else row["management"],
            "steps": [{"step_id": f"STEP-{ns}-{n:03d}-{k}", "display_order": k, "action": step["action"], "test_data": step["test_data"],
                       "manual_only": True, "manual_reason": "Импорт: машинная часть ещё не достроена.", "automation_blockers": [],
                       "operation": None, "inputs": [], "outputs": [],
                       "expectations": [{"expectation_id": f"EXP-{ns}-{n:03d}-{k}-{j}", "display_order": j, "text": item, "assertions": []}
                                        for j, item in enumerate(step["expectations"], start=1)]}
                      for k, step in enumerate(row["steps"], start=1)],
        } for n, row in enumerate([*run["imported"]["cases"], *new], start=1)],
        "diagnostics": [],
    })


def changed_fragment(good: dict, change) -> dict:
    from tools.canonical_document import with_digest

    value = json.loads(json.dumps({key: item for key, item in good.items() if key != "digest"}))
    change(value)
    return with_digest(value)
