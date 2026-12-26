"""Shared, deterministic build-stack marker catalog."""

from __future__ import annotations

import itertools
import json
import os
import stat
from pathlib import Path
from typing import Callable, Iterable, Iterator

if __package__:
    from .confined_output import is_reparse as _is_reparse
    from .scan_rules import directory_reason, path_reason
else:  # direct CLI execution of discover_project / init_skillsrc
    from confined_output import is_reparse as _is_reparse
    from scan_rules import directory_reason, path_reason


# The module search and the explicit paths of .skillsrc also skip task drafts; the inventory keeps them (a task's
# requirements live in docs/to_do/<task>/ and reach the model only through the inventory).
SEARCH_ONLY_DIRS = frozenset({"to_do", ".pilot-runs"})  # .pilot-runs: the runs of the package, never project documents


def is_ignored_dir(parents: tuple[str, ...], name: str) -> bool:
    return name.casefold() in SEARCH_ONLY_DIRS or directory_reason(parents, name) is not None


def is_ignored_path(parts: tuple[str, ...]) -> bool:
    """Any directory of ``parts`` left out in its place (the inventory rules plus the search-only ones)."""
    return any(part.casefold() in SEARCH_ONLY_DIRS for part in parts) or path_reason(parts) is not None

MANIFEST_LANGUAGES = {
    "pyproject.toml": "python", "requirements.txt": "python",
    "requirements-dev.txt": "python", "setup.py": "python", "Pipfile": "python",
    "pom.xml": "java", "build.gradle": "java", "build.gradle.kts": "java",
    "package.json": "typescript", "go.mod": "go",
}
STACK_LABELS = {"python": "Python", "java": "Java", "typescript": "TypeScript", "go": "Go"}  # how the message names a language of MANIFEST_LANGUAGES
AUTOTEST_LANGUAGES = frozenset({"python", "java"})  # the languages the package writes autotests in (the adapters of ``execution_adapters``)
NO_AUTOTEST_FIX = "повторите ready и scan с --profile cases-only — кейсы без автотестов"


def no_autotest_message(language: object, kotlin: bool = False) -> str | None:
    """The refusal of a request for autotests in a language of ``STACK_LABELS`` the package has no adapter for (it never writes them there), or on a
    JVM module whose test folder is a Kotlin one (*kotlin*, see ``discover_project.kotlin_tests``: Gradle builds no Java there); None otherwise."""
    if isinstance(language, str) and language in STACK_LABELS and (language not in AUTOTEST_LANGUAGES or (kotlin and language == "java")):
        label = "Kotlin" if kotlin else {"typescript": "JavaScript/TypeScript"}.get(language, STACK_LABELS[language])  # a package.json project may be JavaScript
        return f"автотесты на {label} пакет не пишет: режим «Кейсы и автотесты» недоступен, на {label} — только кейсы"
    return None


DOCUMENT_SUFFIXES = frozenset({".md", ".markdown", ".txt", ".adoc", ".rst"})  # the documents that make a project of documents only a module `documents`
WORKSPACE_MANIFESTS = {"settings.gradle", "settings.gradle.kts", "go.work"}
NO_MANIFESTS = "build manifests were not found"  # the two refusals of discovery that mean "no module of a supported stack"
NO_RUNNABLE = "runnable modules were not found"
NO_MODULE_ERRORS = frozenset({NO_MANIFESTS, NO_RUNNABLE})
# Signs of other stacks: for the message only, discovery never reads this table.  ("*.ext" matches a suffix, a bare name a file name.)
FOREIGN_STACK_SIGNS = (("*.csproj", ".NET"), ("*.fsproj", ".NET"), ("*.vbproj", ".NET"), ("*.sln", ".NET"), ("*.slnx", ".NET"), ("Cargo.toml", "Rust"),
                       ("Gemfile", "Ruby"), ("composer.json", "PHP"), ("Package.swift", "Swift"), ("mix.exs", "Elixir"),
                       ("build.sbt", "Scala"), ("pubspec.yaml", "Dart"))


def walk_confined(top: Path, onerror: Callable[[OSError], None] | None = None) -> Iterator[tuple[Path, list[str], list[str], list[str]]]:
    """``os.walk`` of *top* that follows no link: each entry is told by its own record before any call that could follow it — a symbolic link or a reparse point (a junction) is neither a folder nor a file here,
    and nor is one whose ``stat`` fails: both come in ``links``, to be left alone or named.  Yields ``(folder, folders, files, links)`` top-down; the caller may prune or order ``folders`` in place."""
    pending = [Path(top)]
    while pending:
        folder = pending.pop()
        try:
            with os.scandir(folder) as found:
                entries = list(found)
        except OSError as error:
            if onerror is not None:
                onerror(error)
            continue
        folders: list[str] = []
        files: list[str] = []
        links: list[str] = []
        for entry in entries:
            try:
                details = entry.stat(follow_symlinks=False)
                linked = entry.is_symlink() or bool(getattr(details, "st_file_attributes", 0) & 0x400)
            except OSError:
                links.append(entry.name)
                continue
            (links if linked else folders if stat.S_ISDIR(details.st_mode) else files).append(entry.name)
        yield folder, folders, files, links
        pending.extend(folder / name for name in reversed(folders))


def through_link(root: Path, path: Path, plain: set[Path] | None = None) -> bool:
    """A symbolic link or a junction on the way from *root* down to *path*: each folder is told by its own record before anything behind it is asked.  A path that is not below *root* by its words is none of
    this question — it is outside the project and refused as that.  ``plain``: what one pass over many files has asked already and found no link; it is not asked again and grows here."""
    if plain is not None and path in plain:
        return False
    try:
        parts = Path(path).relative_to(root).parts
    except ValueError:
        return False
    step = Path(root)
    for part in parts:
        step = step.parent if part == ".." else step / part
        if part == ".." or plain is not None and step in plain:
            continue
        if _is_reparse(step):
            return True
        if plain is not None:
            plain.add(step)
    return False


def links_read(typed: Path, root: Path | None = None) -> Path | None:
    """The full path *typed* with the links on its way read and not followed; None where a link leads to a share or a device, or stands inside *root* where one is given (a path by another letter of the
    drive or by a link beside the project).  A letter of a drive is no link: a project on a mapped drive keeps its documents."""
    from tools.output_guard import local_path_text  # this module also runs as a script, outside the package

    if not typed.is_absolute():  # the current folder of another drive
        return None
    step, rest = Path(typed.anchor), list(reversed(Path(os.path.normpath(typed) if os.name == "nt" else typed).parts[1:]))  # Windows takes ``..`` by the words, before any link
    for _ in range(4096):  # links that lead to each other never end
        if not rest:
            return step
        part = rest.pop()
        if part == "..":
            step = step.parent
        elif not _is_reparse(step / part):
            step /= part
        elif root is not None and step.resolve().is_relative_to(root):  # no link is left on the way to *step*
            return None
        else:
            try:
                target = os.readlink(step / part)
            except ValueError:  # a mark of a cloud folder and the like: not a link
                step /= part
                continue
            except OSError:  # no right to read the link, or it is gone
                return None
            if target[:4] == "\\\\?\\" and target[5:6] == ":":  # the way Windows writes a local target
                target = target[4:]
            if not local_path_text(target):
                return None
            step /= target
            step, rest = Path(step.anchor), rest + list(reversed(step.parts[1:]))
    return None


def inside_unlinked(project: Path, path: str | Path) -> Path | None:
    """The real path of *path* (as typed: relative to *project* or absolute) inside *project*, or None: outside it, on a share or a device, or through a link.  The path is judged by its text, then by the
    records of the folders on the way, and only then resolved: a link to a share asks to sign in there.  A full path below *project* by its words is not judged by its text: the person named the project,
    and a mapped drive resolves to a share."""
    from tools.output_guard import local_path_text  # this module also runs as a script, outside the package

    try:
        typed = project / path
        if not local_path_text(str(path)) and not (Path(path).is_absolute() and typed.is_relative_to(project)):
            return None
        root = project.resolve()
        if through_link(project, typed) or through_link(root, typed):
            return None
        if not (typed.is_relative_to(project) or typed.is_relative_to(root)) and (typed := links_read(typed, root)) is None:
            return None
        resolved = typed.resolve()
        resolved.relative_to(root)
    except (OSError, ValueError):
        return None
    return resolved


def _walk(root: Path) -> Iterator[tuple[Path, list[str]]]:
    """``(folder, names of its files)`` of the walk below *root* without following links, the folders left out in their place (``tools.scan_rules``) and the links never entered: the one walk of
    ``confined_files`` and of ``confined_dirs``."""
    for base, dirs, files, _links in walk_confined(root):
        try:
            parents = base.relative_to(root).parts
        except ValueError:
            parents = ()
        dirs[:] = sorted(name for name in dirs if not is_ignored_dir(parents, name))
        yield base, sorted(files)


def confined_files(root: Path) -> list[Path]:
    """Walk root without following links, skipping directories left out in their place (tools.scan_rules).  No file is resolved: a path made of folders that are no links and a name that is no link
    cannot lead out of the root."""
    return [base / name for base, files in _walk(Path(root)) for name in files]


def confined_dirs(root: Path) -> list[Path]:
    """The folders ``confined_files`` walks, the root among them: the same walk, no look at a file."""
    return [base for base, _files in _walk(Path(root))]


PACK_MANIFEST_FIELDS = ("package_version", "skill_pack_digest", "delivery_profiles", "stage_registry")  # the fields of ``release/manifest.json`` of this package: no other file of that name has them
_PACK_MANIFEST_LIMIT = 4 * 1024 * 1024


def is_pack_copy(directory: Path) -> bool:
    """A folder that holds a copy of this package: ``skills/orchestrate/SKILL.md`` and ``release/manifest.json`` that has the fields of the manifest of the package (``PACK_MANIFEST_FIELDS``).  A project
    that develops skills of its own has the first and not the second; neither is read through a link.  The one sign — discovery of the modules and the inventory of the project take a copy by it."""
    skill, manifest = Path(directory) / "skills" / "orchestrate" / "SKILL.md", Path(directory) / "release" / "manifest.json"
    try:
        if any(_is_reparse(place) for place in (skill.parent.parent, skill.parent, skill, manifest.parent, manifest)):  # each folder on the way too: a junction ``release`` would show a file from outside the project
            return False
        if not skill.is_file() or not manifest.is_file() or manifest.stat().st_size > _PACK_MANIFEST_LIMIT:
            return False
        data = json.loads(manifest.read_bytes())
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and all(field in data for field in PACK_MANIFEST_FIELDS)


SIBLINGS_LOOKED_AT = 200  # the folders beside the running package that are looked at: a project that keeps hundreds of folders there is not asked about each


def pack_copies(root: Path, own: Path | None = None, files: Iterable[Path] | None = None) -> list[Path]:
    """The folders below the project *root* that hold another copy of the package — not *own*, the one that runs, and never the project itself or a folder the project lies in.  Found among *files*
    (the files ``confined_files`` gives, where the caller has them) by the place of ``SKILL.md``; without them by the folders ``confined_dirs`` gives (the walk of the folders only: ``skills/orchestrate``
    is one of them, as the folder of ``SKILL.md`` is where the files are walked).  The folders ``confined_files`` leaves out (``.tools``) are not walked: they are no part of the project; the folders beside the running package are looked at (up to ``SIBLINGS_LOOKED_AT``), so a copy in ``.tools`` next to it is found, and a copy deeper in it is not."""
    root = Path(root).resolve()
    own_path = None if own is None else Path(own).resolve()
    if files is None:
        walked = set(confined_dirs(root))
        places = [base.parent.parent for base in walked if base.name.casefold() == "orchestrate" and base.parent.name.casefold() == "skills"]  # a folder is walked only below the folders walked: ``skills`` is one of them
    else:
        places = [path.parent.parent.parent for path in files if path.name.casefold() == "skill.md" and path.parent.name.casefold() == "orchestrate" and path.parent.parent.name.casefold() == "skills"]
    if own_path is not None and root in own_path.parents:  # the package runs inside the project: the folders beside it are looked at too — ``.tools`` is where the package asks to be put, and the walk leaves it out
        try:
            places = [*places, *(entry for entry in itertools.islice(own_path.parent.iterdir(), SIBLINGS_LOOKED_AT) if entry.is_dir())]
        except OSError:  # a folder that cannot be read has no neighbours to name
            pass
    kept = set()
    for place in places:
        candidate = place.resolve()
        if root in candidate.parents and candidate != own_path and is_pack_copy(candidate):
            kept.add(candidate)
    return sorted(kept)


PYTHON_FRAMEWORK_MARKERS = [("django", "django"), ("rest_framework", "django"), ("djangorestframework", "django"), ("fastapi", "fastapi"), ("flask", "flask"), ("aiohttp", "aiohttp"), ("tornado", "tornado")]
JAVA_FRAMEWORK_MARKERS = [("spring-boot-starter", "spring-boot"), ("org.springframework.boot", "spring-boot"), ("quarkus", "quarkus"), ("micronaut", "micronaut")]
JS_FRAMEWORK_MARKERS = [('"express"', "express"), ('"next"', "nextjs"), ('"nuxt"', "nuxt"), ('"@nestjs/core"', "nestjs"), ('"fastify"', "fastify")]
GO_FRAMEWORK_MARKERS = [("github.com/gin-gonic/gin", "gin"), ("github.com/labstack/echo", "echo"), ("github.com/gofiber/fiber", "fiber"), ("github.com/gorilla/mux", "gorilla-mux")]
PYTHON_TEST_MARKERS = [("pytest", "pytest"), ("unittest", "unittest")]
# spring-boot-starter-test (Boot >= 2.2) brings JUnit 5; discover_project drops it next to JUnit 4.
JAVA_TEST_MARKERS = [("junit-jupiter", "junit5"), ("spring-boot-starter-test", "junit5")]
JS_TEST_MARKERS = [('"jest"', "jest"), ('"mocha"', "mocha")]
GO_TEST_MARKERS: list[tuple[str, str]] = []


def manifest_language(name: str) -> str | None:
    return MANIFEST_LANGUAGES.get(name)


def foreign_stacks(names: Iterable[str]) -> dict[str, list[str]]:
    """``{stack: signs}`` of ``FOREIGN_STACK_SIGNS`` found among the file names *names*."""
    held = set(names)
    found: dict[str, list[str]] = {}
    for sign, stack in FOREIGN_STACK_SIGNS:
        if any(name.endswith(sign[1:]) for name in held) if sign.startswith("*") else sign in held:
            found.setdefault(stack, []).append(sign)
    return found


def no_module_text(root: Path) -> tuple[str, str]:
    """``(message, fix)`` for a project in which discovery finds no module: the signs of other stacks found there and the stacks
    the package supports (the manifests of MANIFEST_LANGUAGES).  The fix never names a command that gives the same refusal."""
    names = {path.name for path in confined_files(root)}
    found = foreign_stacks(names)
    supported = {}
    for manifest, language in MANIFEST_LANGUAGES.items():
        supported.setdefault(STACK_LABELS.get(language, language), []).append(manifest)
    message = "модулей поддерживаемых стеков не найдено"
    if found:
        message += "; найдено: " + "; ".join(f"{stack}: {', '.join(signs)}" for stack, signs in found.items())
    builds = sorted(name for name in names if name in MANIFEST_LANGUAGES or name in WORKSPACE_MANIFESTS)
    if builds:
        message += "; файлы сборки есть (" + ", ".join(builds) + "), но модуля с исходным кодом рядом с ними нет"
    message += ". Пакет работает только с модулями стеков: " + "; ".join(f"{label} ({', '.join(files)})" for label, files in supported.items())
    fix = ("кейсы только по документам пакет делает для папки без исходных файлов и без файлов сборки: положите документы (" + ", ".join(sorted(DOCUMENT_SUFFIXES)) + ") в такую папку "
           "и запустите ready на ней; код этого проекта пакет не разбирает")
    return message, fix
