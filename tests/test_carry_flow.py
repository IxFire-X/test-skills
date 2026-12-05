"""v0.9, B5, by the commands of a delivery: a run whose cases the review accepted whole, its document changed, a new scan and marker — and the plan of a
repeat (``prepare --stage plan --reuse-from``).  What the code decides piece by piece: ``test_carry.py``."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.helpers_run import published_plan_of
from tests.test_pack_profile import copy_profile
from tools.pilot_state import derive_state, publication_in, read_attempt_receipt

DOCUMENT = "docs/requirements.md"


@pytest.fixture(scope="module")
def pack(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return copy_profile(tmp_path_factory.mktemp("carry1") / "pack", "cases-only")


@pytest.fixture(scope="module")
def source(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Three requirements, a batch each, their cases accepted by the review."""
    run = flows._front(pack, tmp_path_factory.mktemp("carry-source"), "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, run)
    return run


def _lines(changed: int = 0) -> list[str]:
    """The requirement lines of the document of ``source``; ``changed`` — the one that says another thing now."""
    return [f"REQ-{number} " + ("Пользователь видит пустой список. " if number == changed else "Пользователь видит список значений. ") * 60 for number in (1, 2, 3)]


def _repeat(pack: Path, source: dict, lines: list[str], *, title: str = "Требования", warnings: tuple[str, ...] = ()) -> tuple[Path, str]:
    """The document of the project of ``source`` says ``title`` and ``lines`` now; a new scan and its marker, one requirement a line: the new run waits for
    its plan."""
    (source["project"] / DOCUMENT).write_text(f"# {title}\n\n" + "\n".join(lines) + "\n", encoding="utf-8")
    code, scanned = flows._scan(pack, "--project", str(source["project"]), "--docs", DOCUMENT, "--profile", "cases-only-v1", "--module", "python-pytest", "--new-run")
    assert code == 0, scanned
    root = Path(scanned["run_root"])
    code, prepared = flows._api(pack, "prepare", "--run-root", str(root), "--stage", "context-marker:baseline", "--model-id", "model-context")
    assert code == 0, prepared
    requirements = [{"source_requirement_id": f"SREQ-{number:04d}", "display_order": number, "text": line, "provenance": [f"{DOCUMENT}:{number + 2}"],
                     "digest": "sha256:" + hashlib.sha256(line.encode("utf-8")).hexdigest()} for number, line in enumerate(lines, start=1)]
    flows._put(Path(prepared["result"]["answer_slot"]), {
        "schema_version": "5.0.0", "stage": "context-marker", "warnings": list(warnings),
        "artifacts": {"analytics_documentation": {"requirements": requirements}, "source_code_and_diff": {"sources": ["src/sample.py — immutable test source"]}}})
    code, answered = flows._api(pack, "submit", "--run-root", str(root), "--stage", "context-marker:baseline")
    assert code == 0, answered
    return root, str(scanned["attempt_id"])


def _plan_from(pack: Path, root: Path, source: dict) -> tuple[int, dict]:
    return flows._api(pack, "prepare", "--run-root", str(root), "--stage", "plan", "--reuse-from", source["run_root"].name)


def _carries(root: Path, attempt_id: str) -> bool:
    return publication_in(derive_state(root), attempt_id, "carried-cases") is not None


def test_the_plan_of_a_repeat_writes_anew_only_what_changed(pack: Path, source: dict) -> None:
    root, attempt_id = _repeat(pack, source, _lines(changed=2))
    code, planned = _plan_from(pack, root, source)
    assert code == 0 and planned["result"]["answered"] is True and planned["result"]["carry"] == {"carried": True}, planned
    plan = published_plan_of(root, attempt_id)
    assert [(row["namespace"], row["owned_source_requirement_ids"]) for row in plan["batches"]] == [
        ("B1", ["SREQ-0001"]), ("B3", ["SREQ-0003"]), ("B4", ["SREQ-0002"])] and plan["order"] == "requirements"
    carried = read_attempt_receipt(root, attempt_id, "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]
    assert (carried["plan_digest"], carried["affected"], [row["namespace"] for row in carried["batches"]]) == (plan["digest"], ["SREQ-0002"], ["B1", "B3"])


def test_a_repeat_that_carries_nothing_asks_for_the_ordinary_plan_and_says_why(pack: Path, source: dict) -> None:
    root, attempt_id = _repeat(pack, source, _lines(changed=2), title="Требования, редакция 2")
    code, said = _plan_from(pack, root, source)
    assert code == 0 and said["result"]["carry"] == {"carried": False, "reason": f"изменены строки вне блоков требований: {DOCUMENT}"}, said
    assert said["result"]["answer_slot"] == str(root / "incoming" / "plan.json") and not _carries(root, attempt_id), said


def test_the_pause_of_the_scope_holds_a_repeat_too(pack: Path, source: dict) -> None:
    gap = f"REQ-2 сценарий ({DOCUMENT}:4) — нет наблюдаемого канала — блокирует проверку списка — как увидеть список?"
    root, attempt_id = _repeat(pack, source, _lines(changed=2), warnings=(gap,))
    code, refused = _plan_from(pack, root, source)
    assert code == 2 and refused["code"] == "SCOPE_PENDING" and not _carries(root, attempt_id), refused
