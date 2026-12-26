"""A path of the person, of ``.skillsrc`` or of a pom that goes through a link inside the project is refused by the records of the folders on the way: the disk is not asked what lies behind the link, a share would
ask to sign in there."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import pytest

from tests.helpers_project import junction, python_project
from tests.test_c4_links import Watch
from tests.test_java_api_level import PARENT_REF, RELEASE_8, _pom
from tools import build_context, discover_project, doc_sections, output_guard, ready, run_journal, run_pipeline, run_store, scan_plan, stack_catalog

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
