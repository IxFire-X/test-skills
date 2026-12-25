"""A whole run of the automation for the tests of C19: the answer of the generator, the review of it and ``materialize``, on a Python project, and on a Java project with a Maven or a Gradle wrapper.

``flow`` gives what each moment said, so that a test can ask the one question the package owes: what ``submit`` took, ``materialize`` writes."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
from pathlib import Path

from tests.helpers import prepare_stage, submit_stage
from tests.helpers_mode_b import INDEPENDENT, add_second_file, automation, autotest_run, boundary_of, review

GENERATOR, REVIEWER = "tc-to-autotest:r1", "autotest-reviewer:r1"
JAVA_TEST = "package sample;\nimport org.junit.jupiter.api.Test;\nclass ProductsTest {\n  @Test void products() { }\n}\n"
WRAPPERS = {"gradle": ("gradlew.bat", "gradle-wrapper:selected-symbols-v1"), "maven": ("mvnw.cmd", "maven-wrapper:selected-symbols-v1")}


def digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()


def cli(*args: str) -> tuple[int, object]:
    from tools.run_pipeline import main

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(list(args))
    text = out.getvalue()
    try:
        return code, json.loads(text)
    except ValueError:
        return code, text


def python_run(tmp_path: Path, held: dict[str, str] | None = None) -> dict:
    """A run on the Python fixture; *held* are the files the project holds before the scan (an earlier test, a folder of tests)."""
    for path, text in (held or {}).items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text, encoding="utf-8")
    return {**autotest_run(tmp_path), "project": tmp_path}


def python_answer(run: dict, paths: tuple[str, ...] = ("tests/test_products.py",)) -> dict:
    """The answer of the generator: the fixture test at the first path, and a second file for each path more."""
    artifact = automation(run["document"], effective_bundle_receipt_digest=run["bundle"])
    if len(paths) > 1:
        add_second_file(artifact)
    for row, path in zip(artifact["artifacts"]["generated_files"], paths):
        row["path"] = path
    return artifact


def java_run(project: Path, tool: str = "maven", held: dict[str, str] | None = None) -> dict:
    """``autotest_run`` for a Java module with a wrapper of *tool*; *held* are more files the project holds (beside ``src/test/java/x/AppTest.java``)."""
    from tests.helpers_canon import automated_document
    from tests.helpers_review import effective_bundle, published_reviewer_ledger
    from tests.spine_helpers import run_phase_one_spine
    from tools.pilot_state import publish_effective_canonical
    from tools.project_inventory import build_execution_baseline, build_inventory, build_skillsrc_authority_receipt, runtime_identity

    wrapper, adapter = WRAPPERS[tool]
    project.mkdir(parents=True, exist_ok=True)
    files = {wrapper: "@echo off\n", "src/main/java/x/App.java": "package x;\npublic class App {}\n", "src/test/java/x/AppTest.java": "package x;\nclass AppTest {}\n", **(held or {})}
    files.setdefault("build.gradle" if tool == "gradle" else "pom.xml", "plugins { id 'java' }\n" if tool == "gradle" else "<project><modelVersion>4.0.0</modelVersion></project>")
    files[".skillsrc"] = json.dumps({
        "schema_version": "5.0.0", "version": "3.0", "project": {"name": "j"}, "discovery": {"on_missing": "automatic", "conflict_policy": "ask_user"},
        "modules": [{"id": "app", "root": ".", "stack": {"language": "java", "build_tool": tool}, "paths": {"source": ["src/main/java"], "tests": ["src/test/java"]},
                     "test": {"framework": "junit5", "adapter_id": adapter, "wrapper": wrapper, "build_profile": "default", "adapter_parameters": {}},
                     "detected_from": ["build.gradle" if tool == "gradle" else "pom.xml"]}]}) + "\n"
    for path, text in files.items():
        (project / path).parent.mkdir(parents=True, exist_ok=True)
        (project / path).write_text(text, encoding="utf-8")
    (project / wrapper).chmod(0o755)  # the wrapper of a project runs: on Linux ``materialize`` refuses the one without the right (Windows has no such right)
    (project / ".pilot-runs").mkdir(exist_ok=True)  # a second run of the project
    inventory = build_inventory(project, project, generated_roots=(project / ".pilot-runs",))
    by_path = {item["project_path"]: item["opaque_id"] for item in inventory["files"]}
    baseline = build_execution_baseline(
        inventory, project_root=project, requirements={"requirement_id": "fixture", "digest": "sha256:" + "a" * 64}, skillsrc_file_id=by_path[".skillsrc"],
        skillsrc_authority=build_skillsrc_authority_receipt((project / ".skillsrc").read_bytes()),
        execution_file_ids=[opaque for path, opaque in by_path.items() if path != ".skillsrc"], parent_build_file_ids=[], policy_profile="local-pilot-v1",
        interpreter_path=None, interpreter_identity=None, wrapper_path=wrapper, wrapper_identity=runtime_identity(project, wrapper), adapter_id=adapter, build_profile="default",
        adapter_parameters={})
    document = automated_document()
    identity = {"project": str(project.resolve()), "module": ".", "policy_profile": "local-pilot-v1"}
    started = run_phase_one_spine(project, "local-pilot-v1", {"request_id": "cycle", "execution_requested": True}, identity, baseline, {})
    root, attempt = Path(started["run"]["run_root"]), started["state"]["attempts"][0]["attempt_id"]
    effective = publish_effective_canonical(root, attempt, document, effective_bundle(document), published_reviewer_ledger(root, attempt, document))["record"]
    return {"root": root, "attempt": attempt, "document": document, "bundle": effective["effective_bundle_receipt_digest"], "answers": {}, "project": project}


def java_answer(run: dict, files: list[tuple[str, str, str]] | None = None) -> dict:
    """The answer of the generator for Java: *files* are (path, text, class_fqn); each file's one test method is ``products``."""
    artifact = automation(run["document"], effective_bundle_receipt_digest=run["bundle"])
    files = files or [("src/test/java/sample/ProductsTest.java", JAVA_TEST, "sample.ProductsTest")]
    arts = artifact["artifacts"]
    operation, assertion = arts["implementation_relations"]
    arts["generated_files"], arts["generated_symbols"], operations, assertions = [], [], [], []
    for number, (path, text, fqn) in enumerate(files, 1):
        arts["generated_files"].append({"file_id": f"FILE-{number}", "path": path, "language": "java", "framework": "junit5", "content": text, "content_digest": digest(text)})
        arts["generated_symbols"].append({"file_id": f"FILE-{number}", "symbol_id": f"SYMBOL-{number}", "locator": {"kind": "java_class_method", "class_fqn": fqn, "method_name": "products"}})
        operations.append({**operation, "file_id": f"FILE-{number}", "symbol_id": f"SYMBOL-{number}"})
        assertions.append({**assertion, "file_id": f"FILE-{number}", "symbol_id": f"SYMBOL-{number}"})
    arts["implementation_relations"] = operations + assertions
    return artifact


def flow(run: dict, artifact: dict) -> list[tuple[str, int, object]]:
    """submit of the generator → submit of the reviewer → ``materialize``: what each said; the flow stops at the first refusal."""
    log: list[tuple[str, int, object]] = []
    assert prepare_stage(run["root"], GENERATOR, "--model-id", "model-automation")[0] == 0
    code, out = submit_stage(run["root"], GENERATOR, artifact)
    log.append(("submit generator", code, out))
    if code:
        return log
    from tools import pilot_state

    sent = [row for row in pilot_state.derive_state(run["root"])["events"] if row.get("stage_instance_id") == GENERATOR and row["event_type"] == "MODEL_RESPONSE_RECEIVED"][-1]
    stored = pilot_state.read_model_stage_artifact(run["root"], run["attempt"], GENERATOR, sent["artifact_digest"])["artifact"]
    assert prepare_stage(run["root"], REVIEWER, *INDEPENDENT)[0] == 0
    boundary = boundary_of(run)
    code, out = submit_stage(run["root"], REVIEWER, review(run["document"], stored, boundary, "ПРИНЯТО", session_id=boundary["reviewer_session_id"]))
    log.append(("submit reviewer", code, out))
    if code:
        return log
    code, out = cli("materialize", "--project", str(run["project"]), "--run", run["root"].name)
    log.append(("materialize", code, out))
    return log
