"""v0.9 A2-в: the receipts of an attempt lie in one folder, each file named by its attempt and kind."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tests.helpers_run import new_run
from tools import carry, effective_canonical, execution_gate, execution_journal, model_inputs, run_closure, run_receipts

ATTEMPT = "a" * 32
FAMILIES = ("imported-cases-BATCH-x", "prior-capabilities-BATCH-x")


@pytest.mark.parametrize("kind", [*run_receipts.RECEIPT_KINDS, *FAMILIES])
def test_the_file_of_a_receipt_is_named_by_its_attempt_and_kind(tmp_path: Path, kind: str) -> None:
    assert run_receipts.receipt_target(tmp_path, ATTEMPT, kind) == tmp_path / "receipts" / f"{ATTEMPT}.{kind}.json"


@pytest.mark.parametrize(("attempt", "kind"), [(ATTEMPT, "no-such-kind"), (ATTEMPT, "prior-capabilities-x"), (ATTEMPT, "imported-cases-BATCH-../x"),
                                               ("../x", "batch-plan")])
def test_a_kind_a_batch_or_an_attempt_outside_the_lists_has_no_file(tmp_path: Path, attempt: str, kind: str) -> None:
    with pytest.raises(ValueError, match="invalid factual receipt"):
        run_receipts.receipt_target(tmp_path, attempt, kind)


def test_every_kind_has_a_check_and_every_check_a_kind() -> None:
    checks = {**run_receipts._RECEIPT_CHECKS, **effective_canonical.RECEIPT_CHECKS, **run_closure.RECEIPT_CHECKS, **model_inputs.RECEIPT_CHECKS,
              **execution_journal.RECEIPT_CHECKS, **carry.RECEIPT_CHECKS}
    assert set(checks) == set(run_receipts.RECEIPT_KINDS)
    assert {prefix for prefix, _check in model_inputs.RECEIPT_FAMILIES} == {run_receipts.PRIOR_KIND, run_receipts.SKELETON_KIND}


def _unchecked(kinds: tuple[str, ...]) -> list[str]:
    return [kind for kind in kinds if run_receipts._check_of(kind) is None]


def test_the_journal_loaded_alone_finds_the_check_of_every_kind() -> None:
    """A fresh interpreter: nobody has loaded the owners before the first receipt is checked."""
    code = f"from tools import run_receipts as r; print([k for k in (*r.RECEIPT_KINDS, *{FAMILIES}) if r._check_of(k) is None])"
    done = subprocess.run([sys.executable, "-B", "-c", code], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, encoding="utf-8")
    assert (done.stdout.strip(), done.returncode) == ("[]", 0), done.stderr


def test_a_kind_written_wrong_in_the_list_or_by_its_owner_has_no_check(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _unchecked((*run_receipts.RECEIPT_KINDS, "review-canarie")) == ["review-canarie"]
    monkeypatch.setattr(run_closure, "RECEIPT_CHECKS", {"review-canarie": run_closure.RECEIPT_CHECKS["review-canaries"]})
    assert _unchecked(run_receipts.RECEIPT_KINDS) == ["review-canaries"]


def test_an_owner_missing_from_the_list_leaves_its_kinds_without_a_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(execution_gate, "RECEIPT_OWNERS", tuple(name for name in execution_gate.RECEIPT_OWNERS if name != "carry"))
    assert set(_unchecked(run_receipts.RECEIPT_KINDS)) == set(carry.RECEIPT_CHECKS)


def test_an_owner_written_wrong_stops_the_run_and_does_not_call_the_receipt_bad(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(execution_gate, "RECEIPT_OWNERS", ("run_closur",))
    with pytest.raises(ImportError):
        run_receipts._check_of("review-canaries")


def test_the_execution_inputs_are_not_published_after_materialization_began(tmp_path: Path) -> None:
    root, attempt_id = new_run(tmp_path, "local-pilot-v1")
    ownership = run_receipts.receipt_target(root, attempt_id, "materialization-ownership")
    ownership.parent.mkdir(exist_ok=True)
    ownership.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="frontier is closed"):
        execution_journal.publish_execution_inputs(root, attempt_id, {}, {})


@pytest.mark.parametrize(("name", "opened"), [("materialization-ownership/", True), (f"receipts/{ATTEMPT}.materialization-ownership.json", True),
                                              (f"receipts/{ATTEMPT}.generated-delta.json", True), (f"receipts/{ATTEMPT}.batch-plan.json", False)])
def test_a_run_is_opened_for_the_written_files_by_its_ownership_receipt_or_a_begun_materialize(tmp_path: Path, name: str, opened: bool) -> None:
    mark = tmp_path / name
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.mkdir() if name.endswith("/") else mark.write_text("{}", encoding="utf-8")
    assert run_receipts.may_have_written(tmp_path) is opened


def test_a_run_of_v08_with_an_attempt_id_that_is_none_names_no_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="invalid factual receipt"):
        run_receipts._v08_target(tmp_path, "../x", "disposition-receipt")


def test_the_plan_and_the_header_receipts_count_as_plan_in_the_composition_of_a_step(tmp_path: Path) -> None:
    from tools.run_report import _composition

    root = tmp_path / ".pilot-runs" / ("b" * 32)
    rows = [{"path": str(run_receipts.receipt_target(root, ATTEMPT, kind)), "bytes": size}
            for kind, size in (("batch-plan", 3), ("generator-header", 5), ("style-samples", 7))]
    found = _composition({"files": rows, "bindings": []}, tmp_path, root)
    assert (found["plan_header"], found["other"]) == (8, 7)
