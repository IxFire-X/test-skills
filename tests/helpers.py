import ast
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from tests.helpers_forge import generator_requests_before_dg  # noqa: F401 -- the tests of other files take it here
from tools import api

MODULE_PYTHON = ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"

def literal_start(node: ast.expr | None) -> str:
    """The literal start of a text written as an expression — a string, an f-string, a sum: how the message of a raise site opens."""
    if isinstance(node, ast.JoinedStr):
        return literal_start(node.values[0]) if node.values else ""
    if isinstance(node, ast.BinOp):
        return literal_start(node.left)
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def build_phase_two_baseline(
    project: Path,
    identity: dict,
    *,
    skill_pack_root: Path | None = None,
    resolved_skill_pack_root: Path | None = None,
) -> dict:
    """Build one truthful Phase 2 baseline before a run boundary exists."""
    from tools.project_inventory import build_execution_baseline, build_inventory, build_skillsrc_authority_receipt

    project = Path(project).resolve()
    module = project / identity["module"]
    interpreter = MODULE_PYTHON
    policy_profile = identity.get("policy_profile", "local-pilot-v1")
    if skill_pack_root is not None:
        Path(skill_pack_root).mkdir(parents=True, exist_ok=True)
    skillsrc = project / ".skillsrc"
    if not skillsrc.exists():
        skillsrc.write_text(json.dumps({
            "schema_version": "5.0.0",
            "version": "3.0",
            "project": {"name": project.name},
            "discovery": {"on_missing": "automatic", "conflict_policy": "ask_user"},
            "modules": [{
                "id": "fixture", "root": identity["module"],
                "stack": {"language": "python", "build_tool": "pip"},
                "paths": {"source": ["src"], "tests": ["tests"]},
                **({"test": {"framework": "pytest", "adapter_id": "pytest:selected-symbols-v1", "interpreter": interpreter, "build_profile": "default", "adapter_parameters": {}}} if policy_profile == "local-pilot-v1" else {}),
                "detected_from": ["pyproject.toml"],
            }],
        }, ensure_ascii=False) + "\n", encoding="utf-8")
    if policy_profile == "local-pilot-v1":
        runtime = module / interpreter
        runtime.parent.mkdir(parents=True, exist_ok=True)
        if not runtime.exists():
            runtime.write_bytes(b"fixture-runtime-v1")
            runtime.chmod(0o755)
    inventory = build_inventory(
        project,
        module,
        skill_pack_root=resolved_skill_pack_root,
        generated_roots=() if skill_pack_root is None else (skill_pack_root,),
    )
    by_path = {item["project_path"]: item["opaque_id"] for item in inventory["files"]}
    module_prefix = "" if identity["module"] == "." else identity["module"].replace("\\", "/") + "/"
    parent_build_names = {
        "pyproject.toml", "requirements.txt", "requirements-dev.txt", "setup.py", "pipfile", "pom.xml",
        "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts", "package.json", "go.mod", "go.work",
    }
    parent_ids = [
        item["opaque_id"] for item in inventory["files"]
        if item["project_path"] != ".skillsrc"
        and module_prefix
        and not item["project_path"].startswith(module_prefix)
        and Path(item["project_path"]).name.casefold() in parent_build_names
    ]
    execution_ids = [
        item["opaque_id"] for item in inventory["files"]
        if item["opaque_id"] != by_path[".skillsrc"] and item["opaque_id"] not in parent_ids
    ]
    from tools.project_inventory import runtime_identity
    runtime_facts = {}
    if policy_profile == "local-pilot-v1":
        runtime_facts = {"interpreter_path": interpreter, "interpreter_identity": runtime_identity(module, interpreter), "adapter_id": "pytest:selected-symbols-v1", "build_profile": "default", "adapter_parameters": {}}
    return build_execution_baseline(
        inventory, project_root=project, requirements={"requirement_id": "fixture", "digest": "sha256:" + "a" * 64},
        skillsrc_file_id=by_path[".skillsrc"],
        skillsrc_authority=build_skillsrc_authority_receipt(skillsrc.read_bytes()),
        execution_file_ids=execution_ids, parent_build_file_ids=parent_ids,
        policy_profile=policy_profile, **runtime_facts,
    )


def phase_two_baseline(root: Path, project: Path, identity: dict) -> dict:
    """Fixture-only real Phase 2 proof for tests that create durable attempts."""
    from tools.pilot_state import freeze_phase_two_inputs, read_run

    project = Path(project).resolve()
    module = project / identity["module"]
    identity = {**identity, "policy_profile": read_run(root)["manifest"]["policy_profile"]}
    baseline = build_phase_two_baseline(project, identity, skill_pack_root=Path(root).parent)
    return dict(freeze_phase_two_inputs(root, project, module, baseline)["baseline"])


def run_module(root: Path, module: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )


def projection_fixture(root: Path, target: Path) -> Path:
    from tools.render_contract_docs import _rendered_files

    contract_dir = target / "contracts"
    contract_dir.mkdir(parents=True)
    shutil.copy2(root / "contracts" / "pipeline.json", contract_dir / "pipeline.json")
    contract = json.loads((contract_dir / "pipeline.json").read_text(encoding="utf-8"))
    for relative_path, contents in _rendered_files(contract).items():
        path = target / relative_path
        path.write_text(contents, encoding="utf-8", newline="\n")
    return target


def publish_fixture_generator_inputs(run_root, attempt_id: str, batch_ids, context_digest: str) -> tuple[str, str]:
    """FaT-DG: a minimal plan and header published the way a run publishes them, for fixtures whose generator
    fragments carry no real plan; returns (plan digest, header digest)."""
    from tools.pilot_state import publish_generator_input

    header = publish_generator_input(run_root, attempt_id, "header", {"kind": "fixture-header"})["digest"]
    plan = publish_generator_input(run_root, attempt_id, "plan", {
        "kind": "fixture-plan", "header_digest": header,
        "batches": [{"batch_id": batch_id, "context_receipt_digest": context_digest, "header_digest": header} for batch_id in batch_ids],
    })["digest"]
    return plan, header


def run_tmp(tmp_path: Path) -> Path:
    """``<run>/tmp`` of a real run under *tmp_path*: where an agent puts the files a standalone checker reads (output_guard rule R)."""
    from tests.helpers_run import self_review_run

    run_root, _attempt = self_review_run(tmp_path, "cases-only-v1", flag=False)
    directory = run_root / "tmp"
    directory.mkdir(exist_ok=True)
    return directory


# ---- the cycle of the agent over one stage: ``prepare`` -> the answer in the slot -> ``submit`` (in process, through ``api.main``) ----

def api_call(*argv: str) -> tuple[int, dict]:
    """One command of ``tools.api`` in this process: the exit code and the last JSON line it printed (the result or the refusal)."""

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = api.main(list(argv))
    return code, json.loads(buffer.getvalue().strip().splitlines()[-1])


def put_in_slot(run_root: Path, stage: str, answer: object) -> Path:
    """The answer into the slot of the stage: a path is copied byte for byte, bytes as they are, any other value is written as JSON."""
    from tools import stage_steps

    slot = stage_steps.slot(run_root, stage)
    slot.parent.mkdir(exist_ok=True)
    if isinstance(answer, (str, Path)):
        answer = Path(answer).read_bytes()
    slot.write_bytes(answer if isinstance(answer, bytes) else json.dumps(answer, ensure_ascii=False).encode("utf-8"))
    return slot


def prepare_stage(run_root: Path, stage: str, *extra: str) -> tuple[int, dict]:
    return api_call("prepare", "--run-root", str(run_root), "--stage", stage, *extra)


def submit_stage(run_root: Path, stage: str, answer: object = None, *extra: str) -> tuple[int, dict]:
    """``submit`` of the stage; *answer* (if given) is put into the slot first, ``None`` leaves the slot as it is."""
    if answer is not None:
        put_in_slot(run_root, stage, answer)
    return api_call("submit", "--run-root", str(run_root), "--stage", stage, *extra)


def answer_stage(run_root: Path, stage: str, answer: object, *extra: str, prepare: tuple[str, ...] = ()) -> tuple[int, dict]:
    """``prepare`` the stage, put the answer into its slot, ``submit`` it; stops at the first refusal and returns it."""
    code, out = prepare_stage(run_root, stage, *prepare)
    return (code, out) if code else submit_stage(run_root, stage, answer, *extra)
