import hashlib
import os
import shutil
import time
from pathlib import Path

import pytest

from tests.test_f1 import _opened
from tests.test_stage_steps import _junction
from tools import pilot_state
from tools.project_inventory import (
    InventoryError,
    _canonical_bytes,
    build_exclusion_receipt,
    build_inventory,
    freeze_context_receipt,
    freeze_exclusion_receipt,
    freeze_inventory_receipt,
    read_exclusion_receipt,
    read_inventory_receipt,
)
from tools.secret_rules import token_signature_rule


def test_shell_alternate_value_is_not_a_password_assignment():
    assert token_signature_rule(b'echo "${MVNW_PASSWORD:+has-password}"') is None
    assert token_signature_rule(b'echo "${READY:+PASSWORD=sensitive-value}"') == "token-assignment-v1"


def test_inventory_is_metadata_only_complete_and_excludes_secrets(tmp_path: Path) -> None:
    module = tmp_path / "project" / "service"
    module.mkdir(parents=True)
    for number in range(105):
        (module / "src").mkdir(exist_ok=True)
        (module / "src" / f"unit_{number}.py").write_text(f"VALUE = {number}\n", encoding="utf-8")
    (module / "pyproject.toml").write_text("[project]\nname = 'service'\n", encoding="utf-8")
    (module / ".env").write_text("API_TOKEN=ultra-secret-value\n", encoding="utf-8")
    (module / "target").mkdir()
    (module / "target" / "compiled.class").write_bytes(b"\0binary")

    inventory = build_inventory(tmp_path / "project", module)

    assert len(inventory["files"]) == 106
    assert {entry["project_path"] for entry in inventory["files"]} >= {
        "service/pyproject.toml", "service/src/unit_0.py", "service/src/unit_104.py"
    }
    assert all("content" not in entry for entry in inventory["files"])
    assert all(entry["opaque_id"].startswith("file-") for entry in inventory["files"])
    secret = next(item for item in inventory["exclusions"] if item["project_path"] == "service/.env")
    assert secret == {
        "project_path": "service/.env",
        "reason_code": "SECRET_SUSPECTED",
        "scanner_rule_id": "filename-dotenv-v1",
        "safe_label": "dotenv",
    }
    serialized = repr(inventory)
    assert "ultra-secret-value" not in serialized
    assert hashlib.sha256(b"API_TOKEN=ultra-secret-value\n").hexdigest() not in serialized
    (tmp_path / "receipts").mkdir()
    receipts = tmp_path / "receipts"
    frozen_inventory = freeze_inventory_receipt(tmp_path, receipts, receipts / "inventory.json", inventory)
    assert read_inventory_receipt(tmp_path, receipts, receipts / "inventory.json") == frozen_inventory
    (receipts / "inventory.json").write_bytes((receipts / "inventory.json").read_bytes() + b" ")
    with pytest.raises(InventoryError, match="canonical"):
        read_inventory_receipt(tmp_path, receipts, receipts / "inventory.json")
    exclusion_receipt = build_exclusion_receipt(inventory)
    frozen_exclusions = freeze_exclusion_receipt(tmp_path, receipts, receipts / "exclusions.json", exclusion_receipt)
    assert read_exclusion_receipt(tmp_path, receipts, receipts / "exclusions.json") == frozen_exclusions


def test_inventory_excludes_skill_pack_and_reparse_escape(tmp_path: Path) -> None:
    project = tmp_path / "project"
    module = project / "nested"
    skill_pack = module / "pipeline"
    module.mkdir(parents=True)
    skill_pack.mkdir()
    (module / "app.py").write_text("pass\n", encoding="utf-8")
    (skill_pack / "SKILL.md").write_text("not project source\n", encoding="utf-8")
    outside = tmp_path / "outside.py"
    outside.write_text("outside\n", encoding="utf-8")
    link = module / "outside-link.py"
    try:
        link.symlink_to(outside)
    except OSError:
        pass

    inventory = build_inventory(project, module, skill_pack_root=skill_pack)

    assert [item["project_path"] for item in inventory["files"]] == ["nested/app.py"]
    reasons = {item["reason_code"] for item in inventory["exclusions"]}
    assert "SKILL_PACK" in reasons
    if link.exists() or link.is_symlink():
        assert any(item["project_path"] == "nested/outside-link.py" and item["reason_code"] == "REPARSE_ESCAPE" for item in inventory["exclusions"])


def test_inventory_rejects_a_reparse_module_root(tmp_path: Path) -> None:
    project = tmp_path / "project"
    module = project / "module"
    project.mkdir()
    module.mkdir()
    link = project / "linked-module"
    try:
        link.symlink_to(module, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks are unavailable")
    with pytest.raises(InventoryError, match="symlink or reparse"):
        build_inventory(project, link)


def test_nested_inventory_keeps_project_root_skillsrc_as_a_baseline_candidate(tmp_path: Path) -> None:
    project = tmp_path / "project"
    module = project / "parent" / "child"
    module.mkdir(parents=True)
    (project / ".skillsrc").write_text('{"version":"5"}\n', encoding="utf-8")
    (module / "app.py").write_text("pass\n", encoding="utf-8")

    inventory = build_inventory(project, module)

    root_skillsrc = next(item for item in inventory["files"] if item["project_path"] == ".skillsrc")
    assert root_skillsrc["kind"] == "config"
    assert inventory["project_identity"].startswith("project-")


def test_inventory_does_not_drop_a_user_requirements_to_do_directory(tmp_path: Path) -> None:
    project = tmp_path / "project"
    requirements = project / "to_do"
    requirements.mkdir(parents=True)
    (requirements / "feature.md").write_text("Требование пользователя\n", encoding="utf-8")

    inventory = build_inventory(project, project)

    assert [item["project_path"] for item in inventory["files"]] == ["to_do/feature.md"]


# --- FaT-S1: url-credentials-v1 is linear and finds what it found before --------------------------------------------

@pytest.mark.parametrize(("text", "found"), [
    (b"https://tester:Secr3t9@stand.local/login", True),
    (b"1http" + b"://u:p@host", True),  # a run that starts with a digit but holds a letter
    (b"x" * 40 + b"://u:p@host", True),  # a scheme longer than 32 characters
    (b"jdbc:postgresql://admin:Pa55word@db:5432/app", True),
    (b"-.+://u:p@host", False),  # no letter before «://»
    (b"ftp://anonymous@host", False),  # no password
    (b"https://host/path?a=b:c@d", False),
])
def test_url_credentials_finds_the_same_as_before(text: bytes, found: bool) -> None:
    assert (token_signature_rule(text) == "url-credentials-v1") is found


def test_url_credentials_on_a_long_run_without_a_scheme_is_fast() -> None:

    started = time.perf_counter()
    assert token_signature_rule(b"a" * 280_000) is None
    assert time.perf_counter() - started < 2


# test_v06_fix10.py until П4 — v0.6 fix10: the receipts of the inventory and of the context are written through
# ``confined_output``; a receipt that lies is taken only when its bytes are the fresh ones.


def _spine_run(project: Path, *, other: bool = False) -> tuple[Path, dict, dict]:
    """A run with its module selected, the fresh inventory and the baseline of the project (``other``: with another test file)."""
    from tests.test_phase2_spine import AUTHORIZATION as authorization, _baseline

    root = Path(pilot_state.create_run(project, "cases-only-v1", authorization)["run_root"])
    inventory, baseline = _baseline(project, generated_root=root.parent)
    if other:  # the receipts of another, consistent inventory
        (project / "test_app.py").write_text("def test_other(): pass" + chr(10), encoding="utf-8")
        inventory, baseline = _rebuilt(project, root.parent)
    pilot_state.append_event(root, "MODULE_SELECTED", actor="controller", artifact_digest=pilot_state.module_selection_digest(project, "."))
    return root, inventory, baseline


def _rebuilt(project: Path, generated_root: Path) -> tuple[dict, dict]:
    from tests.test_phase2_spine import _file_id
    from tools.project_inventory import build_execution_baseline, build_inventory, build_skillsrc_authority_receipt

    inventory = build_inventory(project, project, generated_roots=(generated_root,))
    return inventory, build_execution_baseline(
        inventory, project_root=project, requirements={"requirement_id": "req-1", "digest": "sha256:" + "a" * 64},
        skillsrc_file_id=_file_id(inventory, ".skillsrc"), skillsrc_authority=build_skillsrc_authority_receipt((project / ".skillsrc").read_bytes()),
        execution_file_ids=[_file_id(inventory, "pyproject.toml"), _file_id(inventory, "test_app.py")], parent_build_file_ids=[], policy_profile="cases-only-v1",
    )


def _name(digest: str) -> str:
    return digest.removeprefix("sha256:") + ".json"


# ---- 2: the bytes of the receipts, an equal file, a failed write -----------------------------------------------------------------------------------

def test_the_receipts_of_the_phase_two_inputs_are_the_canonical_bytes_under_their_digests(tmp_path: Path) -> None:
    root, inventory, baseline = _spine_run(tmp_path)
    frozen = pilot_state.freeze_phase_two_inputs(root, tmp_path, tmp_path, baseline)
    for folder, receipt in (("inventories", frozen["inventory"]), ("exclusions", frozen["exclusions"]), ("baselines", frozen["baseline"])):
        assert (root / folder / _name(receipt["digest"])).read_bytes() == _canonical_bytes(receipt), folder


def test_a_receipt_that_lies_with_equal_bytes_is_taken_again_with_the_same_answer(tmp_path: Path) -> None:
    root, inventory, baseline = _spine_run(tmp_path)
    first = pilot_state.freeze_phase_two_inputs(root, tmp_path, tmp_path, baseline)
    assert pilot_state.freeze_phase_two_inputs(root, tmp_path, tmp_path, baseline) == first
    target = root / "inventories" / _name(first["inventory"]["digest"])
    assert freeze_inventory_receipt(tmp_path, root, target, inventory) == first["inventory"]


def _context_receipt() -> dict:
    from tests.test_batch_assembly import _context_receipt

    return _context_receipt()


def test_a_failed_write_of_a_context_receipt_leaves_no_receipt_and_the_repeat_goes_through(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "run").mkdir()
    target = tmp_path / "run" / "c.json"
    receipt = _context_receipt()
    real, failed = os.fsync, []

    def fsync_that_fails_once(descriptor: int) -> None:
        if not failed:
            failed.append(descriptor)
            raise OSError("no space left")
        real(descriptor)

    monkeypatch.setattr(os, "fsync", fsync_that_fails_once)
    with pytest.raises(OSError) as refused:
        freeze_context_receipt(tmp_path, tmp_path / "run", target, receipt)
    assert refused.value.code == "RUN_WRITE_FAILED" and not target.exists()
    assert freeze_context_receipt(tmp_path, tmp_path / "run", target, receipt) == receipt


# ---- 3: a receipt that lies there is no receipt unless its bytes are the fresh ones ----------------------------------------------------------------

def test_a_consistent_pair_of_inventory_and_baseline_laid_under_the_fresh_names_is_refused_and_left_as_it_is(tmp_path: Path) -> None:
    other_inventory, other_baseline = _spine_run(tmp_path, other=True)[1:]
    shutil.rmtree(tmp_path / ".pilot-runs")
    root, inventory, baseline = _spine_run(tmp_path)
    assert other_inventory["digest"] != inventory["digest"] and other_baseline["digest"] != baseline["digest"]
    laid = {
        root / "inventories" / _name(inventory["digest"]): other_inventory,
        root / "inventories" / _name(other_inventory["digest"]): other_inventory,
        root / "baselines" / _name(baseline["digest"]): other_baseline,
        root / "baselines" / _name(other_baseline["digest"]): other_baseline,
    }
    for path, receipt in laid.items():
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(_canonical_bytes(receipt))
    before_events = len(pilot_state.derive_state(root)["events"])
    before_files = {path: path.read_bytes() for path in laid}
    with pytest.raises(ValueError, match="phase two input receipt is invalid"):
        pilot_state.freeze_phase_two_inputs(root, tmp_path, tmp_path, baseline)
    assert len(pilot_state.derive_state(root)["events"]) == before_events
    assert {path: path.read_bytes() for path in laid} == before_files and not (root / "exclusions").exists()


# ---- 5: the receipts of the context are read through the pinned root --------------------------------------------------------------------------

def test_a_context_directory_that_is_a_junction_to_a_copy_outside_the_run_is_no_receipt(tmp_path: Path) -> None:
    run = _opened(tmp_path)
    root, attempt = Path(run["run_root"]), run["attempt_id"]
    folder = root / "context-selections" / attempt
    digest = "sha256:" + next(folder.glob("*.json")).stem
    outside = tmp_path / "outside" / attempt
    shutil.copytree(folder, outside)
    shutil.rmtree(folder)
    _junction(folder, outside)
    with pytest.raises(ValueError):
        pilot_state.read_context_selection(root, attempt, digest)
