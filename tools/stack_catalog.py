"""Shared, deterministic build-stack marker catalog."""

from __future__ import annotations

import os
from pathlib import Path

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
NO_AUTOTEST_FIX = "повторите ready и scan с --profile cases-only-v1 — кейсы без автотестов"


KOTLIN_NO_AUTOTEST = "в модуле исходники Kotlin; автотесты пакет пишет на Java и Python: local-pilot-v1 недоступен, на Kotlin — только кейсы"  # Gradle builds no ``.java`` in ``src/*/kotlin``


def no_autotest_message(language: object, kotlin: bool = False) -> str | None:
    """The refusal of a request for autotests in a language of ``STACK_LABELS`` the package has no adapter for (it never writes them there), or on a module
    whose sources are Kotlin (*kotlin*, see ``discover_project.kotlin_sources``); None otherwise."""
    if kotlin and language == "java":
        return KOTLIN_NO_AUTOTEST
    if isinstance(language, str) and language in STACK_LABELS and language not in AUTOTEST_LANGUAGES:
        label = {"typescript": "JavaScript/TypeScript"}.get(language, STACK_LABELS[language])  # a package.json project may be JavaScript
        return f"автотесты на {label} пакет не пишет: local-pilot-v1 недоступен, на {label} — только кейсы"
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


def confined_files(root: Path) -> list[Path]:
    """Walk root without following links, skipping directories left out in their place (tools.scan_rules)."""
    root = Path(root)
    try:
        resolved_root = root.resolve()
    except OSError:
        return []
    found: list[Path] = []
    for current, dirs, files in os.walk(root, followlinks=False):
        base = Path(current)
        try:
            parents = base.relative_to(root).parts
        except ValueError:
            parents = ()
        dirs[:] = sorted(name for name in dirs if not is_ignored_dir(parents, name) and not _is_reparse(base / name))
        for name in sorted(files):
            path = base / name
            if _is_reparse(path):
                continue
            try:
                path.resolve().relative_to(resolved_root)
            except (OSError, ValueError):
                continue
            found.append(path)
    return found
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


def no_module_text(root: Path) -> tuple[str, str]:
    """``(message, fix)`` for a project in which discovery finds no module: the signs of other stacks found there and the stacks
    the package supports (the manifests of MANIFEST_LANGUAGES).  The fix never names a command that gives the same refusal."""
    names = {path.name for path in confined_files(root)}
    found: dict[str, list[str]] = {}
    for sign, stack in FOREIGN_STACK_SIGNS:
        if any(name.endswith(sign[1:]) for name in names) if sign.startswith("*") else sign in names:
            found.setdefault(stack, []).append(sign)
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
