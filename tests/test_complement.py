"""v0.11 Ш3 «дополни набор»: a new run takes an accepted «Только кейсы» set whole, byte for byte, and writes only the checks it lacks."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.helpers_canon import batch_fragment, self_digest
from tests.helpers_run import published_plan_of
from tests.test_carry_flow import pack  # noqa: F401  (the fixture of the flow, taken by its name)
from tools import case_selection, complement, run_pipeline, run_report
from tools.batch_assembly import canonical_bytes
from tools.pilot_state import read_context_selection, read_effective_canonical

REVIEWER = "reviewer-of-the-complement"


def _source(pack: Path, folder: Path, edit=None, requirements: int = 3) -> dict:  # noqa: F811
    """``requirements`` requirements, a batch each, their cases accepted by the review; ``edit(fragments)`` changes the answers of the generator before they are taken."""
    run = flows._front(pack, folder, "cases-only-v1", requirements=requirements)
    if edit:
        fragments = [json.loads(Path(path).read_bytes()) for path in run["fragments"]]
        edit(fragments)
        for path, fragment in zip(run["fragments"], fragments):
            fragment["digest"] = self_digest(fragment)
            flows._put(Path(path), fragment)
    flows._cases_to_effective(pack, run)
    _command("finish", "--project", str(run["project"]), "--run", run["run_root"].name)
    return run


@pytest.fixture(scope="module")
def source(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:  # noqa: F811
    return _source(pack, tmp_path_factory.mktemp("complement-source"))


def _scan(pack: Path, run: dict) -> tuple[int, dict]:  # noqa: F811
    return flows._scan(pack, "--project", str(run["project"]), "--complement", run["run_root"].name, "--new-run")  # beside the complement another test left open


def _begin(pack: Path, run: dict) -> tuple[Path, str]:  # noqa: F811
    """A complement of ``run`` up to its plan: the marking and the plan are the code's, no model is asked."""
    code, scanned = _scan(pack, run)
    assert code == 0, scanned
    root = Path(scanned["run_root"])
    for stage, extra in (("context-marker:baseline", ("--model-id", "model-context")), ("plan", ())):
        code, said = flows._api(pack, "prepare", "--run-root", str(root), "--stage", stage, *extra)
        assert code == 0 and said["result"]["model_call"] is False, said
    return root, str(scanned["attempt_id"])


def _new_case(root: Path, attempt_id: str, index: int, number: int, title: str = "Дописанный") -> dict:
    """A case of the batch ``index`` numbered ``number``, over the canonical requirement the base already has there."""
    plan = published_plan_of(root, attempt_id)
    batch = plan["batches"][index]
    context = read_context_selection(root, attempt_id, batch["context_receipt_digest"])
    case = batch_fragment(plan, context, index)["test_cases"][0]
    old, new = batch["owned_source_requirement_ids"][0].removeprefix("SREQ-"), f"{number:04d}"
    case["case_id"] = f"TC-{batch['namespace']}-{new}"
    case["title"] = title
    step = case["steps"][0]
    step["step_id"] = step["step_id"].replace(old, new)
    step["expectations"][0]["expectation_id"] = step["expectations"][0]["expectation_id"].replace(old, new)
    return case


def _answer(pack: Path, root: Path, attempt_id: str, index: int, cases: list[dict]) -> tuple[int, dict]:  # noqa: F811
    """The generator of the batch ``index``: what it writes is the cases of its own alone, the code puts the base into its answer."""
    plan = published_plan_of(root, attempt_id)
    batch = plan["batches"][index]
    stage = f"tc-generator:{batch['batch_id']}"
    code, asked = flows._api(pack, "prepare", "--run-root", str(root), "--stage", stage, "--model-id", "model-generator",
                             "--invocation-id", f"generator-{index}-{root.name[:8]}")
    assert code == 0 and asked["result"]["nonce"], asked
    context = read_context_selection(root, attempt_id, batch["context_receipt_digest"])
    fragment = batch_fragment(plan, context, index)
    fragment.update(requirements=[], source_to_canonical_mappings=[], operation_capabilities=[], test_cases=cases)
    fragment["digest"] = self_digest(fragment)
    flows._put(Path(asked["result"]["answer_slot"]), fragment)
    return flows._api(pack, "submit", "--run-root", str(root), "--stage", stage)


def _written(pack: Path, root: Path, attempt_id: str, added: dict[int, list[dict]] | None = None) -> None:  # noqa: F811
    """Every batch of the complement answered; ``added``: the cases each batch writes (none where not named)."""
    for index in range(len(published_plan_of(root, attempt_id)["batches"])):
        code, said = _answer(pack, root, attempt_id, index, (added or {}).get(index, []))
        assert code == 0, said


def _reviewed(pack: Path, root: Path, attempt_id: str, findings: list[list[str]] | None = None) -> str:  # noqa: F811
    """The review of the whole set; ``findings``: the ids each blocking finding names (none — accepted)."""
    from tools.orchestrate_test_case_revision import journal_assembly

    code, opened = flows._api(pack, "prepare", "--run-root", str(root), "--stage", "tc-reviewer:canonical", "--invocation-id", REVIEWER, "--fresh-context", "yes")
    assert code == 0, opened
    candidate = journal_assembly(root, attempt_id)[0]
    selected = {"document_id": candidate["document_id"], "revision": candidate["revision"], "document_sha256": "sha256:" + __import__("hashlib").sha256(canonical_bytes(candidate)).hexdigest()}
    rejected = findings is not None
    report = {"verdict": "ТРЕБУЕТ ДОРАБОТКИ" if rejected else "ПРИНЯТО", "candidate": selected, "effective": None if rejected else selected,
              "reviewed_case_ids": [case["case_id"] for case in candidate["test_cases"]], "corrections": [],
              "findings": [{"severity": "BLOCKING", "code": "REVIEW_REJECTED", "message": "Нужна доработка.", "evidence": ["REQ"], "related_ids": ids} for ids in findings or []]}
    flows._put(Path(opened["result"]["answer_slot"]), {"schema_version": "5.0.0", "stage": "tc-reviewer", "artifacts": {"validation_report": report}, "warnings": []})
    code, said = flows._api(pack, "submit", "--run-root", str(root), "--stage", "tc-reviewer:canonical")
    assert code == 0, said
    return said["result"]["status"]


def _done(pack: Path, run: dict, added: dict[int, list[dict]] | None = None, findings: list[list[str]] | None = None) -> tuple[Path, str]:  # noqa: F811
    root, attempt_id = _begin(pack, run)
    _written(pack, root, attempt_id, added)
    assert _reviewed(pack, root, attempt_id, findings) == "EFFECTIVE_SELECTED"
    return root, attempt_id


def _set(root: Path, attempt_id: str) -> dict:
    return read_effective_canonical(root, attempt_id)["document"]


def _ids(root: Path, attempt_id: str) -> list[str]:
    return [case["case_id"] for case in _set(root, attempt_id)["test_cases"]]


def _command(*argv: str) -> dict:
    out = io.StringIO()
    with __import__("contextlib").redirect_stdout(out):
        run_pipeline.main(list(argv))
    return json.loads(out.getvalue())


def test_complement_leaves_the_base_byte_for_byte(pack: Path, source: dict) -> None:  # noqa: F811
    root, attempt_id = _done(pack, source)
    theirs, mine = _set(source["run_root"], source["attempt_id"]), _set(root, attempt_id)
    for name in ("test_cases", "requirements", "source_to_canonical_mappings", "source_requirements", "operation_capabilities"):
        assert canonical_bytes(mine[name]) == canonical_bytes(theirs[name]), name


def test_added_cases_stand_after_the_base(pack: Path, source: dict) -> None:  # noqa: F811
    root, attempt_id = _begin(pack, source)
    _written(pack, root, attempt_id, {0: [_new_case(root, attempt_id, 0, 2)], 2: [_new_case(root, attempt_id, 2, 4)]})
    assert _reviewed(pack, root, attempt_id) == "EFFECTIVE_SELECTED"
    assert _ids(root, attempt_id) == ["TC-B1-0001", "TC-B2-0002", "TC-B3-0003", "TC-B1-0002", "TC-B3-0004"]
    assert _set(root, attempt_id)["base_cases"] == ["TC-B1-0001", "TC-B2-0002", "TC-B3-0003"]


def test_a_changed_base_case_is_refused(pack: Path, source: dict) -> None:  # noqa: F811
    root, attempt_id = _begin(pack, source)
    changed = _new_case(root, attempt_id, 0, 1, title="Переписанный")
    code, refused = _answer(pack, root, attempt_id, 0, [changed])
    assert code == 2 and refused["code"] == "BATCH_ID_CONFLICT", refused


def test_a_rejected_added_case_is_the_only_loss(pack: Path, source: dict) -> None:  # noqa: F811
    root, attempt_id = _begin(pack, source)
    _written(pack, root, attempt_id, {0: [_new_case(root, attempt_id, 0, 2)], 1: [_new_case(root, attempt_id, 1, 3)]})
    assert _reviewed(pack, root, attempt_id, [["TC-B1-0002"], ["TC-B2-0002"]]) == "EFFECTIVE_SELECTED"  # the added one of B1, and a case of the base
    assert _ids(root, attempt_id) == ["TC-B1-0001", "TC-B2-0002", "TC-B3-0003", "TC-B2-0003"]


def test_a_finding_without_a_case_takes_out_only_the_added(pack: Path, source: dict) -> None:  # noqa: F811
    root, attempt_id = _begin(pack, source)
    _written(pack, root, attempt_id, {0: [_new_case(root, attempt_id, 0, 2)], 1: [_new_case(root, attempt_id, 1, 3)]})
    assert _reviewed(pack, root, attempt_id, [["CREQ-B1-0001"], ["CREQ-B1-0001"]]) == "EFFECTIVE_SELECTED"  # asked once more, it still names no case
    assert _ids(root, attempt_id) == ["TC-B1-0001", "TC-B2-0002", "TC-B3-0003"]


def test_a_run_without_an_accepted_set_is_no_source(pack: Path, tmp_path: Path) -> None:  # noqa: F811
    open_run = flows._front(pack, tmp_path, "cases-only-v1", requirements=3)
    code, refused = _scan(pack, open_run)
    assert code == 2 and refused["code"] == "COMPLEMENT_SOURCE_NOT_ACCEPTED", refused


def test_an_accepted_run_that_is_not_closed_is_no_source(pack: Path, tmp_path: Path) -> None:  # noqa: F811
    open_run = flows._front(pack, tmp_path, "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, open_run)
    code, refused = _scan(pack, open_run)
    assert code == 2 and refused["code"] == "COMPLEMENT_SOURCE_NOT_ACCEPTED" and "finish" in refused["message"], refused


@pytest.mark.parametrize("request_", [{"check": "cases", "profile": "cases-only-v1"}, {"profile": "local-pilot-v1"}], ids=["a-check-run", "autotests"])
def test_only_an_ordinary_run_of_cases_is_a_source(request_: dict) -> None:
    assert complement.kind_refused(request_)


def test_complement_of_changed_documents_is_refused(pack: Path, tmp_path: Path) -> None:  # noqa: F811
    run = _source(pack, tmp_path)
    document = run["project"] / "docs" / "requirements.md"
    document.write_text(document.read_text(encoding="utf-8").replace("список значений", "пустой список", 1), encoding="utf-8")
    code, refused = _scan(pack, run)
    assert code == 2 and refused["code"] == "COMPLEMENT_SOURCE_CHANGED", refused


def test_the_only_new_file_holds_the_added(pack: Path, source: dict) -> None:  # noqa: F811
    root, attempt_id = _begin(pack, source)
    _written(pack, root, attempt_id, {1: [_new_case(root, attempt_id, 1, 3, title="Отказ без прав")]})
    assert _reviewed(pack, root, attempt_id) == "EFFECTIVE_SELECTED"
    [new] = list((root / "published").rglob("*.zephyr-scale.*-1.csv"))
    rows = list(csv.reader(io.StringIO(new.read_text(encoding="utf-8-sig"))))
    said = "\n".join("\n".join(row) for row in rows[1:])
    assert "Отказ без прав" in said and "Проверка" not in said, said


def test_the_cases_the_person_dropped_stay_dropped(pack: Path, tmp_path: Path) -> None:  # noqa: F811
    run = _source(pack, tmp_path)
    _command("select", "--project", str(run["project"]), "--run", run["run_root"].name, "--drop", "2", "--yes")
    root, attempt_id = _begin(pack, run)
    _written(pack, root, attempt_id, {0: [_new_case(root, attempt_id, 0, 2)]})
    assert _reviewed(pack, root, attempt_id) == "EFFECTIVE_SELECTED"
    said = _command("finish", "--project", str(run["project"]), "--run", root.name)
    run_report.write_report(run["project"], root.name)
    found = case_selection.applied(run["project"], root)
    assert [label for label, _why in found["dropped"]] == ["ТК-2"], (said, found)


def _setup_and_a_question(fragments: list[dict]) -> None:
    """The case of the first batch gets a setup, its batch a second canonical requirement only a question covers."""
    fragment = fragments[0]
    case = fragment["test_cases"][0]
    case["preconditions"] = ["Есть список значений"]
    case["setup"] = [{"setup_id": "SETUP-B1-0001-01", "display_order": 1, "precondition_index": 0,
                      "operation": {"kind": "project_action", "capability_id": "CAP-shared"}, "inputs": [], "outputs": []}]
    fragment["requirements"].append({"requirement_id": "CREQ-B1-0009", "display_order": 2, "text": "Неизвестный отказ", "provenance": ["source:0001"]})
    fragment["source_to_canonical_mappings"][0]["canonical_requirement_ids"].append("CREQ-B1-0009")
    fragment["analyst_questions"] = [{"question": "Какой код отказа?", "requirement_ids": ["CREQ-B1-0009"]}]


def test_setup_and_requirements_without_a_case_pass_unchanged(pack: Path, tmp_path: Path) -> None:  # noqa: F811
    run = _source(pack, tmp_path, _setup_and_a_question, requirements=5)  # one of five may wait for the analyst
    theirs = _set(run["run_root"], run["attempt_id"])
    assert theirs["requirements_without_case"] == ["CREQ-B1-0009"] and theirs["test_cases"][0]["setup"], theirs
    root, attempt_id = _done(pack, run)
    mine = _set(root, attempt_id)
    assert mine["requirements_without_case"] == ["CREQ-B1-0009"]
    assert canonical_bytes(mine["test_cases"]) == canonical_bytes(theirs["test_cases"])
