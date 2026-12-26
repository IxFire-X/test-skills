"""FaT-A: what is useless for tests does not go to the model — always visibly; inventory and baseline do not change."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.test_first_run import _python_project, _write
from tests.test_phase2_scan import _args
from tools import run_pipeline
from tools.project_inventory import ContextSelectionError, build_inventory, context_filter
from tools.ready import check
from tools.scan_plan import check_closed
from tools.scan_rules import closing_glob

MODULE = "services/api"
DOCS = "services/api/docs/feature.md"
BIG = 300 * 1024


def _project(tmp_path: Path, *, exclude: list[str] | None = None, include: list[str] | None = None) -> Path:
    project = _python_project(tmp_path, runtime=True)
    if exclude is not None or include is not None:
        from tools.init_skillsrc import _payload
        from tools.skillsrc_manifest import load_skillsrc

        document = load_skillsrc(project / ".skillsrc")
        if exclude is not None:
            document["modules"][0]["paths"]["exclude"] = exclude
        if include is not None:
            document["modules"][0]["paths"]["include"] = include
        (project / ".skillsrc").write_bytes(_payload(document))
    return project


def _scan(project: Path, monkeypatch: pytest.MonkeyPatch, target: str | None = None) -> tuple[int, dict]:
    payloads: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", payloads.append)
    args = _args(project)
    args.profile = "cases-only-v1"
    args.docs = [DOCS]
    args.target = target
    return run_pipeline.cmd_scan(args), payloads[-1]


def _receipts(scan: dict) -> list[dict]:
    root = Path(scan["run_root"])
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted((root / "context-selections").rglob("*.json"))]


def _selected_paths(receipts: list[dict]) -> set[str]:
    return {row["project_path"] for receipt in receipts for row in receipt["files"]}


def _skipped(receipts: list[dict]) -> dict[str, tuple[str, str]]:
    rows = [row for receipt in receipts for row in receipt.get("skipped", [])]
    return {row["project_path"]: (row["reason"], row["rule"]) for row in rows}


def test_assets_and_large_non_sources_are_skipped_visibly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _write(project, f"{MODULE}/src/main/resources/static/css/big.css", "a{color:red}\n" * (BIG // 13 + 1))
    _write(project, f"{MODULE}/src/main/resources/static/fonts/x.svg", '<svg><defs><font id="x"><glyph unicode="a"/></font></defs></svg>\n')
    code, scan = _scan(project, monkeypatch)
    assert code == 0, scan
    receipts = _receipts(scan)
    skipped = _skipped(receipts)
    assert skipped[f"{MODULE}/src/main/resources/static/css/big.css"][0] == "CONTEXT_TOO_LARGE"
    assert skipped[f"{MODULE}/src/main/resources/static/fonts/x.svg"] == ("CONTEXT_ASSET", "font")
    assert not set(skipped) & _selected_paths(receipts)
    assert "skipped" in receipts[0] and all("skipped" not in receipt for receipt in receipts[1:])
    assert scan["context_skipped"]["files"] == 2 and scan["context_skipped"]["by_reason"]["CONTEXT_ASSET"]["files"] == 1
    inventory = json.loads(next((Path(scan["run_root"]) / "inventories").glob("*.json")).read_text(encoding="utf-8"))
    tracked = {row["project_path"] for row in inventory["files"]}
    assert set(skipped) <= tracked


def test_minified_code_is_skipped_but_one_line_data_stays(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    line = "x" * 30 * 1024
    _write(project, f"{MODULE}/static/app.min.js", "var a=1;\n")
    _write(project, f"{MODULE}/static/bundle.js", f"var s='{line}';\n")
    _write(project, f"{MODULE}/static/small.css", "a{color:red}\n")
    _write(project, f"{MODULE}/tests/data/payload.json", json.dumps({"value": line}))
    code, scan = _scan(project, monkeypatch)
    assert code == 0, scan
    receipts = _receipts(scan)
    skipped = _skipped(receipts)
    # *.min.js is already left out of the inventory as generated; it never reaches the context either way.
    assert f"{MODULE}/static/app.min.js" not in _selected_paths(receipts)
    assert skipped[f"{MODULE}/static/bundle.js"] == ("CONTEXT_ASSET", "minified")
    assert {f"{MODULE}/static/small.css", f"{MODULE}/tests/data/payload.json"} <= _selected_paths(receipts)


def test_a_source_larger_than_the_batch_named_in_target_stops_with_a_hint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _write(project, f"{MODULE}/src/Big.java", "class Big {\n" + "  int a = 1;\n" * (BIG // 13 + 1) + "}\n")
    code, scan = _scan(project, monkeypatch, target="src/Big.java")
    assert code == 2 and scan["reason"] == "CONTEXT_FILE_TOO_LARGE", scan
    assert f"{MODULE}/src/Big.java" in scan["detail"] and "paths.exclude" in scan["fix"]


def test_user_exclude_skips_and_beats_include(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, exclude=[f"{MODULE}/static/**"], include=[f"{MODULE}/static/**"])
    _write(project, f"{MODULE}/static/page.css", "a{color:red}\n")
    code, scan = _scan(project, monkeypatch)
    assert code == 0, scan
    receipts = _receipts(scan)
    assert _skipped(receipts)[f"{MODULE}/static/page.css"] == ("CONTEXT_EXCLUDED_BY_USER", f"{MODULE}/static/**")
    assert f"{MODULE}/static/page.css" not in _selected_paths(receipts)


@pytest.mark.parametrize("glob", ["./services/api/private/**", "Services/API/Private/**", "services/api/private/", "services//api/./private/**", "**/PRIVATE"])
def test_a_folder_is_closed_however_the_glob_is_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, glob: str) -> None:
    project = _project(tmp_path, exclude=[glob])
    _write(project, f"{MODULE}/private/keys.py", "PLAN = 1\n")
    code, scan = _scan(project, monkeypatch)
    assert code == 0, scan
    receipts = _receipts(scan)
    assert _skipped(receipts)[f"{MODULE}/private/keys.py"] == ("CONTEXT_EXCLUDED_BY_USER", glob)  # said as the person wrote it
    assert f"{MODULE}/private/keys.py" not in _selected_paths(receipts)


@pytest.mark.parametrize("root", ["services/api", *(["services\\api", "Services/API"] if os.name == "nt" else [])])
def test_a_folder_is_closed_however_the_root_of_the_module_is_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, root: str) -> None:
    project = _project(tmp_path, exclude=[f"{MODULE}/private/**"])
    document = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    document["modules"][0]["root"] = root
    (project / ".skillsrc").write_text(json.dumps(document), encoding="utf-8")
    _write(project, f"{MODULE}/private/keys.py", "PLAN = 1\n")
    code, scan = _scan(project, monkeypatch)
    assert code == 0, scan
    assert f"{MODULE}/private/keys.py" not in _selected_paths(_receipts(scan))


def _said(project: Path, monkeypatch: pytest.MonkeyPatch, row: str) -> tuple[list[str], list[str]]:
    """The words of the row in ``ready`` and the warnings of ``scan`` that hold them."""
    ready = [f"{item['message']}; {item['fix']}" for item in check(project, [DOCS], module=_args(project).module)["checks"] if item["id"] == row]
    code, scan = _scan(project, monkeypatch)
    assert code == 0, scan
    return ready, [text for text in scan.get("warnings") or [] if text in ready]


@pytest.mark.parametrize("glob, right", [("private/**", f"{MODULE}/private/**"), ("./Private", f"{MODULE}/Private"), (f"{MODULE}/privat/**", None), ("nowhere/**", None)])
def test_a_glob_that_closes_nothing_is_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, glob: str, right: str | None) -> None:
    project = _project(tmp_path, exclude=[glob, f"{MODULE}/closed/**"])
    for folder in ("private", "closed"):
        _write(project, f"{MODULE}/{folder}/keys.py", "PLAN = 1\n")
    ready, scan = _said(project, monkeypatch, "context:excludes")
    assert len(ready) == 1 and scan == ready
    assert f"«{glob}»" in ready[0] and "от корня проекта" in ready[0] and "closed" not in ready[0]
    assert (f"«{right}»" in ready[0]) if right else "→" not in ready[0]


@pytest.mark.parametrize("glob", [f"{MODULE}/private/**", f" {MODULE}/private/** ", "./Services/api/private", "**/node_modules/**", f"{MODULE}/node_modules/lib/**", f"{MODULE}/.env"])
def test_a_glob_of_what_is_closed_is_not_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, glob: str) -> None:
    project = _project(tmp_path, exclude=[glob])
    for name in ("private/keys.py", "node_modules/lib/a.js", ".env"):
        _write(project, f"{MODULE}/{name}", "PLAN = 1\n")
    assert _said(project, monkeypatch, "context:excludes") == ([], [])


def test_a_glob_that_looks_like_a_secret_is_not_printed(tmp_path: Path) -> None:
    module = {"root": "app", "paths": {"exclude": ["password=Qwerty" + "123!x/**"]}}
    [row] = check_closed(module, {"module": "app", "files": [], "exclusions": []})
    assert "Qwerty" not in row["message"] + row["fix"] and "значение скрыто" in row["message"]


def test_blanks_around_a_glob_change_nothing() -> None:
    assert closing_glob("private/keys.py", ["  private/** "]) == "  private/** "


@pytest.mark.skipif(os.name != "nt", reason="another spelling of the same folder")
@pytest.mark.parametrize("root", ["services\\api", "Services/API"])
def test_a_root_written_otherwise_is_said_where_a_key_is_lost_by_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, root: str) -> None:
    project = _project(tmp_path, exclude=[f"{MODULE}/src/none/**"], include=[f"{MODULE}/build/**"])
    document = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    document["modules"][0]["root"] = root
    (project / ".skillsrc").write_text(json.dumps(document), encoding="utf-8")
    ready, scan = _said(project, monkeypatch, "context:root")
    assert len(ready) == 1 and scan == ready
    assert f"«{root}»" in ready[0] and f"«{MODULE}»" in ready[0] and "paths.include" in ready[0] and "paths.context" not in ready[0]
    del document["modules"][0]["paths"]["include"]
    (project / ".skillsrc").write_text(json.dumps(document), encoding="utf-8")
    assert [item for item in check(project, [DOCS], module=_args(project).module)["checks"] if item["id"] == "context:root"] == []


def test_a_glob_closes_no_neighbour() -> None:
    for glob in ("./private/**", "Private", "private\\**", "/private/", "private/*.py", "x/../private/**"):
        assert closing_glob("private/keys.py", [glob]) == glob
        assert closing_glob("private2/keys.py", [glob]) is None and closing_glob("src/private.py", [glob]) is None


def test_the_task_document_cannot_be_excluded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, exclude=[f"{MODULE}/docs/**"])
    code, scan = _scan(project, monkeypatch)
    assert code == 2 and scan["reason"] == "CONTEXT_EXCLUDE_TASK_DOCUMENT", scan
    assert "paths.exclude" in scan["fix"]


BESIDE = {"docs/logo.svg": "<svg/>", "LICENSE": "MIT", "docs/dump.json": '{"a": "' + "x" * (400 * 1024) + '"}'}


def _documents_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *beside: str) -> tuple[int, dict]:
    project = tmp_path / "project"
    _write(project, "docs/req.md", "# T\n\n1. The system returns 200.\n")
    for name in beside:
        _write(project, name, BESIDE.get(name, "package main\n"))
    payloads: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", payloads.append)
    code = run_pipeline.main(["scan", "--project", str(project), "--docs", "docs/req.md", "--profile", "cases-only-v1"])
    return code, payloads[-1]


@pytest.mark.parametrize("beside", [("docs/logo.svg",), ("LICENSE",), ("docs/dump.json",), ("LICENSE", "docs/logo.svg"), ("main.go", "LICENSE")], ids=" ".join)
def test_a_document_with_only_resources_beside_it_is_scanned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, beside: tuple[str, ...]) -> None:
    code, scan = _documents_alone(tmp_path, monkeypatch, *beside)
    assert code == 0, scan


def test_everything_skipped_is_a_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, exclude=[f"{MODULE}/src/**", f"{MODULE}/pyproject.toml"])
    code, scan = _scan(project, monkeypatch)
    assert code == 2 and scan["reason"] == "CONTEXT_ALL_SKIPPED", scan
    assert "paths.exclude" in scan["fix"] and "--target" in scan["fix"]


def test_old_projects_keep_their_receipts_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, scan = _scan(_project(tmp_path), monkeypatch)
    assert code == 0, scan
    assert all("skipped" not in receipt for receipt in _receipts(scan))
    assert scan.get("context_skipped", {"files": 0})["files"] == 0


def test_ready_shows_the_same_skip_as_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _write(project, f"{MODULE}/static/app.min.js", "var a=1;\n")
    _write(project, f"{MODULE}/static/fonts/x.woff2", "font\n")
    report = check(project, [DOCS], profile="cases-only-v1")
    row = next(item for item in report["checks"] if item["id"] == "context:selection")
    code, scan = _scan(project, monkeypatch)
    assert code == 0, scan
    assert row["details"]["files"] == scan["context_skipped"]["files"] and row["details"]["bytes"] == scan["context_skipped"]["bytes"]


def test_ready_stops_on_a_source_larger_than_the_batch_named_in_target(tmp_path: Path) -> None:
    project = _project(tmp_path)
    _write(project, f"{MODULE}/src/Big.java", "class Big {\n" + "  int a = 1;\n" * (BIG // 13 + 1) + "}\n")
    report = check(project, [DOCS], profile="cases-only-v1", target="src/Big.java")
    stops = [item for item in report["checks"] if item["level"] == "STOP" and item["id"] != "pack"]
    assert stops and stops[0]["id"] == "context:too-large" and "paths.exclude" in stops[0]["fix"]


def test_the_filter_reads_a_context_file_with_the_same_checks_as_the_batches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A file replaced by a link after the inventory is refused before a byte outside the project is read."""

    project = _project(tmp_path)
    target = _write(project, f"{MODULE}/static/page.css", "a{color:red}\n")
    inventory = build_inventory(project, project / MODULE)
    outside = _write(tmp_path, "outside/secret.css", "outside-bytes\n")
    target.unlink()
    try:
        os.symlink(outside, target)
    except OSError:
        pytest.skip("symlinks are not available here")
    reads: list[Path] = []
    original = Path.read_bytes

    def tracked(self: Path) -> bytes:
        reads.append(self.resolve())
        return original(self)

    monkeypatch.setattr(Path, "read_bytes", tracked)
    ids = [row["opaque_id"] for row in inventory["files"]]
    with pytest.raises(ContextSelectionError):
        context_filter(inventory, project, ids, byte_budget=262144)
    assert outside.resolve() not in reads
