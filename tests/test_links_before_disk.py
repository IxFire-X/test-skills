"""A path of the person, of ``.skillsrc`` or of a pom that goes through a link inside the project is refused by the records of the folders on the way: the disk is not asked what lies behind the link, a share would
ask to sign in there."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

import pytest

from tests.helpers_project import junction, python_project
from tests.test_c4_links import Watch
from tests.test_java_api_level import PARENT_REF, RELEASE_8, _pom
from tools import build_context, carry, discover_project, doc_sections, init_skillsrc, output_guard, project_inventory, ready, run_journal, run_pipeline, run_store, run_tests, scan_plan, stack_catalog

LINKED = "docs/lnk/spec.md"


@pytest.fixture
def linked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Watch]:
    """A project with a document and ``docs/lnk``, a link to a folder outside that holds a document, a wrapper and a pom that lists ``app``."""
    project, outside = tmp_path.resolve() / "project", tmp_path.resolve() / "outside"
    python_project(tmp_path.resolve(), runtime=False)
    for folder in (project / "docs", project / "app", outside):
        folder.mkdir(parents=True, exist_ok=True)
    (project / "docs" / "real.md").write_text("# T\n\n1. The system returns 200.\n", encoding="utf-8")
    for name, text in (("spec.md", "# T\n\n1. Other.\n"), ("mvnw", "x"), ("pom.xml", _pom(RELEASE_8, modules="<modules><module>../../app</module></modules>"))):
        (outside / name).write_text(text, encoding="utf-8")
    junction(project / "docs" / "lnk", outside)
    return project, Watch(monkeypatch).on(project / "docs" / "lnk", outside)


def _wrapper(project: Path) -> str:
    module = {"id": "app", "root": "app", "stack": {"language": "java"}, "test": {"adapter_id": "maven-wrapper:selected-symbols-v1", "wrapper": "../docs/lnk/mvnw"}}
    return scan_plan.execution_facts(project, module)["reason"]


def _chain(project: Path, relative: str) -> list[Path]:
    (project / "app" / "pom.xml").write_text(_pom(parent=PARENT_REF.format(relative)), encoding="utf-8")
    return discover_project._reactor_chain(project / "app", project)[0]


SITES: dict[str, tuple[Callable[[Path], Any], Callable[[Path], Any]]] = {  # the call, and what it answers
    "inside_unlinked": (lambda p: stack_catalog.inside_unlinked(p, LINKED), lambda p: None),
    "inside_unlinked, absolute": (lambda p: stack_catalog.inside_unlinked(p, p / LINKED), lambda p: None),
    "_docs_rels": (lambda p: scan_plan._docs_rels(p, [LINKED, "docs/real.md"]), lambda p: ["docs/real.md"]),
    "resolve_spec": (lambda p: doc_sections.resolve_spec(p, LINKED + "#T"), lambda p: (LINKED, "T")),
    "relative_to_project": (lambda p: run_store.relative_to_project(p, LINKED), lambda p: LINKED),
    "module_path_problem": (lambda p: run_journal.module_path_problem(p, "docs/lnk"), lambda p: "папка модуля — ссылка (junction или symlink)"),
    "module_path_problem, below": (lambda p: run_journal.module_path_problem(p, "docs/lnk/gone"), lambda p: "папка модуля — ссылка (junction или symlink)"),
    "_reactor_chain": (lambda p: _chain(p, "../docs/lnk/pom.xml"), lambda p: [p / "app" / "pom.xml"]),
}


@pytest.mark.parametrize("site", SITES)
def test_a_path_through_a_link_is_answered_without_a_look_behind_it(linked: tuple[Path, Watch], site: str) -> None:
    project, spy = linked
    call, answer = SITES[site]
    assert (call(project), spy.hits) == (answer(project), [])


def test_build_context_refuses_a_document_through_a_link_without_a_look_behind_it(linked: tuple[Path, Watch]) -> None:
    project, spy = linked
    with pytest.raises(ValueError, match="must stay inside the project"):
        build_context.build_context(project, [Path(LINKED)])
    assert spy.hits == []


def test_a_wrapper_through_a_link_is_named_as_that(linked: tuple[Path, Watch]) -> None:
    project, spy = linked
    assert "путь идёт через ссылку" in _wrapper(project)
    assert spy.hits == []


@pytest.mark.parametrize("ref", ["docs/lnk", "//host/share/app"])
def test_a_module_the_parent_pom_lists_behind_a_link_or_on_a_share_is_not_resolved(linked: tuple[Path, Watch], monkeypatch: pytest.MonkeyPatch, ref: str) -> None:
    project, spy = linked
    real = Path.resolve

    def resolve(self: Path, strict: bool = False) -> Path:
        assert "host" not in str(self), f"a share is resolved: {self}"  # said before the network is asked
        return real(self, strict)

    monkeypatch.setattr(Path, "resolve", resolve)
    (project / "pom.xml").write_text(_pom(RELEASE_8, modules=f"<modules><module>app</module><module>{ref}</module></modules>"), encoding="utf-8")
    assert _chain(project, "../pom.xml") == [project / "app" / "pom.xml", project / "pom.xml"]
    assert spy.hits == []


@pytest.mark.parametrize("command", ["ready", "scan"])
@pytest.mark.parametrize("doc", [LINKED, LINKED + "#T"])
def test_a_command_refuses_a_document_through_a_link_without_a_look_behind_it(linked: tuple[Path, Watch], capsys: pytest.CaptureFixture[str], command: str, doc: str) -> None:
    project, spy = linked
    argv = ["--project", str(project), "--profile", "cases-only-v1", "--docs", doc]
    assert (ready.main(argv) if command == "ready" else run_pipeline.main(["scan", *argv])) != 0
    said = capsys.readouterr().out
    assert "SNAPSHOT_DOCS" in said and "путь идёт через ссылку" in said
    assert spy.hits == []


def test_a_project_opened_through_a_link_keeps_its_plain_documents(tmp_path: Path) -> None:
    real, opened = tmp_path.resolve() / "real", tmp_path.resolve() / "opened"
    (real / "docs").mkdir(parents=True)
    (real / "docs" / "a.md").write_text("x", encoding="utf-8")
    junction(opened, real)
    for project, path in ((opened, "docs/a.md"), (opened, opened / "docs" / "a.md"), (opened, real / "docs" / "a.md"), (real, opened / "docs" / "a.md")):
        assert stack_catalog.inside_unlinked(project, path) == real / "docs" / "a.md"


def test_a_project_on_a_mapped_drive_keeps_its_documents(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The real path of a mapped drive is a share by its text: a path below the project is not refused for that."""
    project = tmp_path.resolve()
    (project / "a.md").write_text("x", encoding="utf-8")
    monkeypatch.setattr(output_guard, "local_path_text", lambda raw: not raw.startswith(str(project)))
    assert stack_catalog.inside_unlinked(project, project / "a.md") == project / "a.md"
    assert stack_catalog.inside_unlinked(project, project.parent / "b.md") is None


@pytest.fixture
def renamed(linked: tuple[Path, Watch]) -> tuple[Path, Path, Watch]:
    """The project of ``linked`` with its second name on the disk, a link beside it: a full path by that name is not below the project by its words."""
    project, spy = linked
    other = project.parent / "other"
    junction(other, project)
    return project, other, spy.on(other / "docs" / "lnk", project.parent / "outside")


def test_a_link_inside_the_project_is_told_in_a_path_by_another_name_of_it(renamed: tuple[Path, Path, Watch]) -> None:
    project, other, spy = renamed
    assert stack_catalog.inside_unlinked(project, other / LINKED) is None
    assert doc_sections.resolve_spec(project, f"{other / LINKED}#T") == (str(other / LINKED), "T")
    assert spy.hits == []


def test_a_link_from_one_place_of_the_project_to_another_is_refused_by_another_name_too(renamed: tuple[Path, Path, Watch]) -> None:
    project, other, _spy = renamed
    junction(project / "again", project / "docs")
    assert stack_catalog.inside_unlinked(project, other / "again" / "real.md") is None


def test_a_link_beside_the_project_that_leads_to_a_share_is_not_followed(linked: tuple[Path, Watch], monkeypatch: pytest.MonkeyPatch) -> None:
    project, spy = linked
    beside = project.parent / "beside"
    junction(beside, project.parent / "outside")
    spy.on(beside, project.parent / "outside")
    monkeypatch.setattr(os, "readlink", lambda path: r"\\?\UNC\host\share")
    assert stack_catalog.inside_unlinked(project, beside / "spec.md") is None
    assert spy.hits == []


def test_a_project_of_a_mapped_drive_keeps_a_document_named_by_the_drive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The project is known by its real path, a share; the person names the document by the letter: no folder on the way is a link, and ``resolve`` leads to the project."""
    share, drive = tmp_path.resolve() / "share", tmp_path.resolve() / "drive"
    for folder in (share, drive):
        (folder / "docs").mkdir(parents=True)
        (folder / "docs" / "a.md").write_text("x", encoding="utf-8")
    real = Path.resolve
    monkeypatch.setattr(Path, "resolve", lambda self, strict=False: share / self.relative_to(drive) if self.is_relative_to(drive) else real(self, strict))
    monkeypatch.setattr(output_guard, "local_path_text", lambda raw: not raw.startswith(str(share)))
    assert stack_catalog.inside_unlinked(share, drive / "docs" / "a.md") == share / "docs" / "a.md"
    junction(drive / "lnk", drive / "docs")
    assert stack_catalog.inside_unlinked(share, drive / "lnk" / "a.md") is None


def _behind(linked: tuple[Path, Watch], place: str, *files: tuple[str, str]) -> tuple[Path, Watch]:
    """``linked`` with *files* behind one more link of the project, at *place*."""
    project, spy = linked
    outside = project.parent / "outside"
    for name, text in files:
        (outside / name).parent.mkdir(parents=True, exist_ok=True)
        (outside / name).write_text(text, encoding="utf-8")
    (project / place).parent.mkdir(parents=True, exist_ok=True)
    junction(project / place, outside)
    spy.on(project / place, outside)
    spy.hits.clear()
    return project, spy


def test_a_gradle_subproject_behind_a_link_is_no_module_and_is_not_looked_at(linked: tuple[Path, Watch]) -> None:
    project, spy = _behind(linked, "a", ("b/src/main/java/A.java", "class A {}\n"))
    (project / "settings.gradle").write_text("include 'a:b'\n", encoding="utf-8")
    (project / "build.gradle").write_text("plugins { id 'java' }\n", encoding="utf-8")
    assert "a/b" not in [module["root"] for module in discover_project.discover_project(project)["modules"]]
    assert spy.hits == []


def test_the_folders_of_a_module_behind_a_linked_src_are_not_looked_at(linked: tuple[Path, Watch]) -> None:
    project, spy = _behind(linked, "app/src", ("main/java/A.java", "class A {}\n"), ("test/java/ATest.java", "import org.junit.Test;\n"))
    assert discover_project._paths(project, project / "app") == {}
    assert not discover_project._has_code(project, project / "app")
    assert spy.hits == []


def test_a_linked_source_file_beside_the_tests_is_not_resolved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, outside = tmp_path.resolve() / "project", tmp_path.resolve() / "outside"
    (project / "src" / "test").mkdir(parents=True)
    outside.mkdir()
    junction(project / "src" / "linked.java", outside)
    spy = Watch(monkeypatch).on(project / "src" / "linked.java", outside)
    discover_project._paths(project, project)
    assert spy.hits == []


@pytest.fixture
def linked_builds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Watch]:
    """A Java module whose every build file and ``gradle`` folder is a link that leads out of the project."""
    project, outside = tmp_path.resolve() / "project", tmp_path.resolve() / "outside"
    (project / "app").mkdir(parents=True)
    outside.mkdir()
    (project / ".skillsrc").write_text("{}", encoding="utf-8")
    (project / "app" / "a.md").write_text("x", encoding="utf-8")
    spy = Watch(monkeypatch)
    for name in ("pom.xml", "build.gradle", "build.gradle.kts", "gradle", "mvnw", "mvnw.cmd", "gradlew", "gradlew.bat"):
        junction(project / "app" / name, outside)
        spy.on(project / "app" / name, outside)
    return project, spy


BUILD_SITES: dict[str, tuple[Callable[[Path], Any], Any]] = {
    "_reactor_chain": (lambda p: discover_project._reactor_chain(p / "app", p), ([], None)),
    "build_files": (lambda p: discover_project.build_files(p / "app", p), []),
    "other_java_tests": (lambda p: discover_project.other_java_tests(p / "app", p), None),
    "java_api_level": (lambda p: discover_project.java_api_level(p / "app", p), None),
    "junit_params_available": (lambda p: discover_project.junit_params_available(p / "app", p), False),
    "_catalog_libraries": (lambda p: discover_project._catalog_libraries(p / "app", p), {}),
    "module_test_evidenced": (lambda p: discover_project.module_test_evidenced(p, {"stack": {"language": "java"}, "test": {"framework": "junit5"}, "detected_from": ["app/pom.xml"]}), False),
    "build_tool_missing": (lambda p: init_skillsrc.build_tool_missing({"root": "app", "stack": {"language": "java", "build_tool": "gradle"}}, p) is None, False),
    "_unlisted_module": (lambda p: scan_plan._unlisted_module(p, [], ["app/a.md"]), None),
    "project_fingerprint": (lambda p: discover_project.project_fingerprint(p, ["app/pom.xml"]) == discover_project.project_fingerprint(p, []), True),
}


@pytest.mark.parametrize("site", BUILD_SITES)
def test_a_linked_build_file_is_no_file(linked_builds: tuple[Path, Watch], site: str) -> None:
    project, spy = linked_builds
    call, answer = BUILD_SITES[site]
    assert (call(project), spy.hits) == (answer, [])


def test_a_linked_wrapper_is_not_taken(linked_builds: tuple[Path, Watch]) -> None:
    project, spy = linked_builds
    (project / "pom.xml").write_text(_pom(RELEASE_8), encoding="utf-8")
    for name in ("mvnw", "mvnw.cmd"):
        junction(project / name, project.parent / "outside")
        spy.on(project / name, project.parent / "outside")
    module, = discover_project.discover_project(project)["modules"]
    assert "wrapper" not in (module.get("test") or {}) and spy.hits == []


@pytest.mark.parametrize("place, name", [(".venv", "python.exe"), (".venv/Scripts", "python.exe")])
@pytest.mark.parametrize("share", [False, True])
def test_a_link_to_the_interpreter_is_followed_on_this_machine_and_not_to_a_share(linked: tuple[Path, Watch], monkeypatch: pytest.MonkeyPatch, place: str, name: str, share: bool) -> None:
    below = f"Scripts/{name}" if place == ".venv" else name
    project, spy = _behind(linked, f"app/{place}", (below, "x"))
    if share:
        monkeypatch.setattr(os, "readlink", lambda path: r"\\?\UNC\host\share")
    module = {"id": "app", "root": "app", "stack": {"language": "python"}, "test": {"adapter_id": "pytest:selected-symbols-v1", "interpreter": f".venv/Scripts/{name}"}}
    facts = scan_plan.execution_facts(project, module)
    assert facts["ready"] is not share
    if share:
        assert "не найден" in facts["reason"] and spy.hits == []


def test_an_interpreter_on_a_share_is_not_asked(linked: tuple[Path, Watch], monkeypatch: pytest.MonkeyPatch) -> None:
    project, _spy = linked
    real = os.stat

    def stat(path: Any, *args: Any, **kwargs: Any) -> Any:
        assert "host" not in str(path), f"a share is asked: {path}"  # said before the network is
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", stat)
    module = {"id": "app", "root": "app", "stack": {"language": "python"}, "test": {"adapter_id": "pytest:selected-symbols-v1", "interpreter": "//host/share/python.exe"}}
    assert not scan_plan.execution_facts(project, module)["ready"]


def test_a_share_that_is_no_full_path_here_is_refused_by_its_text(linked: tuple[Path, Watch], monkeypatch: pytest.MonkeyPatch) -> None:
    """``\\\\server\\share`` is a plain name below the project on Linux: only a full path below the project goes on without its text being judged."""
    project, _spy = linked
    monkeypatch.setattr(output_guard, "local_path_text", lambda raw: False)
    assert stack_catalog.inside_unlinked(project, "docs/real.md") is None
    assert stack_catalog.inside_unlinked(project, project / "docs" / "real.md") == project / "docs" / "real.md"


RUN_SITES: dict[str, tuple[Callable[[Path], Any], type[Exception]]] = {
    "_read_context_file": (lambda p: project_inventory._read_context_file(p, LINKED), project_inventory.ContextSelectionError),
    "_read_context_file, the file itself": (lambda p: project_inventory._read_context_file(p, "docs/lnk"), project_inventory.ContextSelectionError),
    "_verify_inventory_root": (lambda p: project_inventory._verify_inventory_root(p, {"files": [{"project_path": LINKED}]}), project_inventory.InventoryError),
}


@pytest.mark.parametrize("site", RUN_SITES)
def test_a_file_that_became_a_link_in_the_middle_of_a_run_is_refused_without_a_look_behind_it(linked: tuple[Path, Watch], site: str) -> None:
    project, spy = linked
    call, refusal = RUN_SITES[site]
    with pytest.raises(refusal):
        call(project)
    assert spy.hits == []


def test_a_test_the_model_places_behind_a_link_is_not_looked_at(linked: tuple[Path, Watch]) -> None:
    project, spy = linked
    assert run_tests._path(project, LINKED) is None
    assert spy.hits == []


def test_a_document_of_an_older_run_that_became_a_link_is_not_followed(linked: tuple[Path, Watch], monkeypatch: pytest.MonkeyPatch) -> None:
    project, spy = linked
    monkeypatch.setattr(run_store, "read_run", lambda root: {"manifest": {"scan_request": {"docs": [LINKED, "docs/real.md"]}}})
    assert carry.task_documents(project, project) == {"docs/real.md"}
    assert spy.hits == []


def test_a_pass_over_many_files_asks_a_folder_once_and_still_tells_a_link(linked: tuple[Path, Watch], monkeypatch: pytest.MonkeyPatch) -> None:
    project, spy = linked
    asked: list[Path] = []
    real = stack_catalog._is_reparse
    monkeypatch.setattr(stack_catalog, "_is_reparse", lambda path: asked.append(path) or real(path))
    plain: set[Path] = set()
    assert [stack_catalog.through_link(project, project / name, plain) for name in ("docs/real.md", "docs/gone.md", LINKED, LINKED)] == [False, False, True, True]
    assert asked.count(project / "docs") == 1 and project / "docs" / "lnk" not in plain
    assert spy.hits == []
