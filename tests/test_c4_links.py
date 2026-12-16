"""c4: the package follows no link on the way to what it reads — a run folder in ``.pilot-runs``, a build setting, the folder of a module.

A link is told by a look at the link itself; its target (a folder or a file outside the project) is neither stat-ed, resolved nor opened."""
from __future__ import annotations

import builtins
import contextlib
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from tests.helpers_mode_b import shared_autotest_run
from tests.helpers_project import junction
from tools import assemble_sections, carry, existing_tests, init_skillsrc, model_inputs, project_inventory, run_scan, run_store, run_tests, scan_plan

HEX = "0" * 32
SETTING = "[pytest]\npython_functions = check_*\n"


def _link(link: Path, target: Path, kind: str) -> None:
    if kind == "junction":
        if os.name != "nt":
            pytest.skip("a junction is a Windows form; a symlink is tried on the other systems")
        junction(link, target)
        return
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError as error:
        pytest.skip(f"no right to make a symlink here: {error}")


def _text(path: Any) -> str | None:
    return os.path.normcase(os.fspath(path)) if isinstance(path, (str, os.PathLike)) else None


def _inside(text: str, prefix: str) -> bool:
    return text == prefix or text.startswith(prefix + os.sep)


class Watch:
    """The calls that reach a link's target or go through the link (``os.stat`` that follows it, ``resolve``, ``open``)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.links: list[str] = []
        self.targets: list[str] = []
        self.hits: list[tuple[str, str]] = []
        real_stat, real_realpath, real_open = os.stat, os.path.realpath, builtins.open

        def reaches(text: str, follow: bool) -> bool:
            return any(_inside(text, target) for target in self.targets) or any(
                _inside(text, link) and (text != link or follow) for link in self.links)

        def stat(path: Any, *args: Any, **kwargs: Any) -> Any:
            text = _text(path)
            if text is not None and reaches(text, kwargs.get("follow_symlinks", True)):
                self.hits.append(("stat", text))
            return real_stat(path, *args, **kwargs)

        def realpath(path: Any, *args: Any, **kwargs: Any) -> Any:
            text = _text(path)
            if text is not None and reaches(text, True):
                self.hits.append(("resolve", text))
            return real_realpath(path, *args, **kwargs)

        def opened(file: Any, *args: Any, **kwargs: Any) -> Any:
            text = _text(file)
            if text is not None and reaches(text, True):
                self.hits.append(("open", text))
            return real_open(file, *args, **kwargs)

        monkeypatch.setattr(os, "stat", stat)
        monkeypatch.setattr(os.path, "realpath", realpath)
        monkeypatch.setattr(builtins, "open", opened)

    def on(self, link: Path, target: Path) -> "Watch":
        self.links.append(os.path.normcase(str(link)))
        self.targets.append(os.path.normcase(str(target)))
        return self


@pytest.fixture
def watch(monkeypatch: pytest.MonkeyPatch) -> Callable[[], Watch]:
    return lambda: Watch(monkeypatch)


# ---- 3: the run folders of .pilot-runs ---------------------------------------------------------------

def _run_with(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, kind: str | None) -> SimpleNamespace:
    """A project with a real run, and in ``.pilot-runs`` one more entry: a link to a folder outside the project that holds what a run holds
    (kind), or a plain folder of the same name (None)."""
    run = shared_autotest_run(tmp_path)
    project = run["root"].parent.parent  # the project of a shared run is the folder of its snapshot
    entry = project / ".pilot-runs" / HEX
    outside = tmp_path_factory.mktemp("outside")
    for name in ("events.jsonl", "run-manifest.json"):
        (outside / name).write_text("{}\n", encoding="utf-8")
    (outside / "inventories").mkdir()
    (project / "spec.md").write_text("# Spec\n\n1. The system answers.\n", encoding="utf-8")
    if kind is None:
        shutil.copytree(outside, entry)
    else:
        _link(entry, outside, kind)
    return SimpleNamespace(project=project, root=run["root"], attempt=run["attempt"], entry=entry, outside=outside)


SITES: dict[str, Callable[[SimpleNamespace], Any]] = {
    "init_skillsrc._open_runs": lambda ctx: init_skillsrc._open_runs(ctx.project),
    "carry.earlier_runs": lambda ctx: carry.earlier_runs(ctx.project, ctx.root),
    "carry.plan_source": lambda ctx: carry.plan_source(ctx.root),
    "run_scan._open_run_of": lambda ctx: run_scan._open_run_of(ctx.project, {"module": None, "docs": [], "profile": "local-pilot-v1"}),
    "existing_tests.own_files": lambda ctx: existing_tests.own_files(ctx.project, {"files": []}),
    "existing_tests.for_context": lambda ctx: existing_tests.for_context(ctx.project, {"inventory_digest": "sha256:" + "0" * 64}),
    "model_inputs.marker_reuse_suggestion": lambda ctx: model_inputs.marker_reuse_suggestion(ctx.root, ctx.attempt),
    "assemble_sections.where": lambda ctx: assemble_sections.where(ctx.project, "spec.md"),
}


def _call(site: str, ctx: SimpleNamespace) -> None:
    with contextlib.suppress(Exception):  # what the site answers is not asked here: only what it touches
        SITES[site](ctx)


@pytest.mark.parametrize("kind", ["junction", "symlink"])
@pytest.mark.parametrize("site", SITES)
def test_no_site_follows_a_linked_run_folder(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, watch: Callable[[], Watch], site: str, kind: str) -> None:
    ctx = _run_with(tmp_path, tmp_path_factory, kind)
    spy = watch().on(ctx.entry, ctx.outside)
    _call(site, ctx)
    assert spy.hits == []


@pytest.mark.parametrize("site", SITES)
def test_a_plain_run_folder_is_still_looked_at(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, watch: Callable[[], Watch], site: str) -> None:
    ctx = _run_with(tmp_path, tmp_path_factory, None)
    spy = watch().on(ctx.entry, ctx.outside)
    _call(site, ctx)
    assert spy.hits, "the site never looked into a folder of .pilot-runs: the call of this test does not reach it"


def test_run_roots_lists_the_folders_and_skips_links_and_files(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    runs = tmp_path / ".pilot-runs"
    runs.mkdir()
    (runs / "a").mkdir()
    (runs / ".trace").mkdir()
    (runs / "note.txt").write_text("x", encoding="utf-8")
    outside = tmp_path_factory.mktemp("outside")
    for kind in ("junction", "symlink"):
        with contextlib.suppress(pytest.skip.Exception):  # a form this system cannot make is left out
            _link(runs / f"{kind}-run", outside, kind)
    assert [path.name for path in run_store.run_roots(tmp_path)] == [".trace", "a"]


def test_run_roots_of_a_missing_or_linked_runs_folder_is_empty(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    assert run_store.run_roots(tmp_path) == []
    outside = tmp_path_factory.mktemp("outside")
    (outside / "a").mkdir()
    _link(tmp_path / ".pilot-runs", outside, "junction" if os.name == "nt" else "symlink")
    assert run_store.run_roots(tmp_path) == []


def test_run_roots_of_a_runs_that_is_a_file_is_empty(tmp_path: Path) -> None:
    (tmp_path / ".pilot-runs").write_text("not a folder", encoding="utf-8")
    assert run_store.run_roots(tmp_path) == []


@pytest.mark.parametrize("error", [PermissionError("denied"), OSError(5, "input/output error")])
def test_run_roots_lets_any_other_error_of_the_listing_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: OSError) -> None:
    """A listing that failed is no list without runs: the package must not go on as if no run were there (as the code before ``run_roots`` did not)."""
    (tmp_path / ".pilot-runs").mkdir()

    def broken(path: Any) -> Any:
        raise error

    monkeypatch.setattr(os, "scandir", broken)
    with pytest.raises(OSError) as raised:
        run_store.run_roots(tmp_path)
    assert raised.value is error


def test_run_roots_lets_the_error_of_one_entry_out_and_skips_one_that_went(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runs = tmp_path / ".pilot-runs"
    (runs / "a").mkdir(parents=True)
    (runs / "b").mkdir()
    real = os.scandir

    class Entry:
        def __init__(self, entry: Any, error: OSError) -> None:
            self.name, self._error = entry.name, error

        def stat(self, **_kwargs: Any) -> Any:
            raise self._error

    def listing(path: Any) -> Any:
        found = real(path)
        entries = sorted(found, key=lambda entry: entry.name)
        found.close()
        return contextlib.nullcontext([Entry(entries[0], FileNotFoundError("gone")), entries[1]])

    monkeypatch.setattr(os, "scandir", listing)
    assert [path.name for path in run_store.run_roots(tmp_path)] == ["b"]
    monkeypatch.setattr(os, "scandir", lambda path: contextlib.nullcontext([Entry(next(iter(real(path))), PermissionError("denied"))]))
    with pytest.raises(PermissionError):
        run_store.run_roots(tmp_path)


@pytest.mark.parametrize("kind", ["junction", "symlink"])
def test_the_run_root_of_a_link_is_refused_before_its_target_is_touched(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, watch: Callable[[], Watch], kind: str) -> None:
    (tmp_path / ".pilot-runs").mkdir()
    outside = tmp_path_factory.mktemp("outside")
    _link(tmp_path / ".pilot-runs" / HEX, outside, kind)
    spy = watch().on(tmp_path / ".pilot-runs" / HEX, outside)
    with pytest.raises(ValueError, match="invalid run root"):
        run_store._run_root(tmp_path / ".pilot-runs" / HEX)
    assert spy.hits == []


@pytest.mark.parametrize("kind", ["junction", "symlink"])
def test_a_linked_runs_folder_is_unsafe_without_a_look_at_its_target(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, watch: Callable[[], Watch], kind: str) -> None:
    outside = tmp_path_factory.mktemp("outside")
    _link(tmp_path / ".pilot-runs", outside, kind)
    spy = watch().on(tmp_path / ".pilot-runs", outside)
    assert run_store.run_root_is_unsafe(tmp_path) is True
    assert spy.hits == []


@pytest.mark.parametrize("kind", ["junction", "symlink"])
def test_a_dangling_runs_link_is_unsafe(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, kind: str) -> None:
    gone = tmp_path_factory.mktemp("gone")
    _link(tmp_path / ".pilot-runs", gone, kind)
    shutil.rmtree(gone)
    assert run_store.run_root_is_unsafe(tmp_path) is True


# ---- 4: a setting that is a link ----------------------------------------------------------------------

def _file_link(link: Path, target: Path) -> None:
    target.write_text(SETTING, encoding="utf-8")
    _link(link, target, "symlink")


def test_a_linked_parent_manifest_is_not_stat_followed_nor_taken(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, watch: Callable[[], Watch]) -> None:
    (tmp_path / "mod").mkdir()
    outside = tmp_path_factory.mktemp("outside") / "pom.xml"
    _file_link(tmp_path / "pom.xml", outside)
    spy = watch().on(tmp_path / "pom.xml", outside)
    assert list(project_inventory.parent_manifests(tmp_path, tmp_path / "mod")) == []
    assert spy.hits == []


def test_a_plain_parent_manifest_is_still_taken(tmp_path: Path) -> None:
    (tmp_path / "mod").mkdir()
    (tmp_path / "pom.xml").write_text("<project/>", encoding="utf-8")
    assert list(project_inventory.parent_manifests(tmp_path, tmp_path / "mod")) == [tmp_path / "pom.xml"]


def test_the_walk_of_the_inventory_does_not_resolve_a_linked_setting(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, watch: Callable[[], Watch]) -> None:
    outside = tmp_path_factory.mktemp("outside") / "build.gradle"
    _file_link(tmp_path / "build.gradle", outside)
    (tmp_path / "keep.txt").write_text("x", encoding="utf-8")
    spy = watch().on(tmp_path / "build.gradle", outside)
    inventory = project_inventory.build_inventory(tmp_path, tmp_path)
    assert [row["project_path"] for row in inventory["exclusions"] if row["reason_code"] == "REPARSE_ESCAPE"] == ["build.gradle"]
    assert spy.hits == []


def test_a_linked_pytest_setting_is_not_stat_followed_nor_read(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, watch: Callable[[], Watch]) -> None:
    (tmp_path / "mod").mkdir()
    outside = tmp_path_factory.mktemp("outside") / "pytest.ini"
    _file_link(tmp_path / "mod" / "pytest.ini", outside)
    spy = watch().on(tmp_path / "mod" / "pytest.ini", outside)
    assert run_tests._pytest_names_custom(tmp_path / "mod", tmp_path) is False
    assert spy.hits == []


def test_a_plain_pytest_setting_is_still_read(tmp_path: Path) -> None:
    (tmp_path / "mod").mkdir()
    (tmp_path / "mod" / "pytest.ini").write_text(SETTING, encoding="utf-8")
    assert run_tests._pytest_names_custom(tmp_path / "mod", tmp_path) is True


# ---- 5: a module that is a link out of the project -----------------------------------------------------

@pytest.mark.parametrize("where,kind", [("mod", "junction"), ("mod", "symlink"), ("a/b", "junction"), ("a/b", "symlink")])
def test_names_custom_reads_nothing_behind_a_linked_module(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, watch: Callable[[], Watch], where: str, kind: str) -> None:
    outside = tmp_path_factory.mktemp("outside")
    if where == "mod":  # the last link of the way
        (outside / "pytest.ini").write_text(SETTING, encoding="utf-8")
        link = tmp_path / "mod"
    else:  # a link in the middle: a is the link, b a folder behind it
        (outside / "b").mkdir()
        (outside / "b" / "pytest.ini").write_text(SETTING, encoding="utf-8")
        link = tmp_path / "a"
    _link(link, outside, kind)
    spy = watch().on(link, outside)
    assert run_tests._pytest_names_custom(tmp_path / where, tmp_path) is True  # nothing to judge by: the pair is not called a helper
    assert spy.hits == []


def test_ready_names_a_linked_module_in_its_own_row(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    outside = tmp_path_factory.mktemp("outside")
    _link(tmp_path / "mod", outside, "junction" if os.name == "nt" else "symlink")
    (tmp_path / ".skillsrc").write_text(json.dumps({
        "schema_version": "5.0.0", "version": "3.0", "project": {"name": "p"},
        "discovery": {"on_missing": "automatic", "conflict_policy": "ask_user"},
        "modules": [{"id": "mod", "root": "mod", "stack": {"language": "python", "build_tool": "pip"}, "paths": {"source": ["src"], "tests": ["tests"]}, "detected_from": ["pyproject.toml"]}],
    }), encoding="utf-8")
    row, module = scan_plan.check_module(tmp_path, None)
    assert module is None and row["id"] == "module" and row["level"] == "STOP"
    assert "папка модуля — ссылка (junction или symlink)" in row["message"]
