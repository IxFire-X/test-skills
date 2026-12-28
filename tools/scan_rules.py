"""Which directories and file names a scan leaves out, and the summary of what it left out.

One source for the inventory (``project_inventory``) and the module search (``stack_catalog``,
``discover_project``, ``init_skillsrc``).  A directory is judged by its name *and* place: names of build output,
dependencies and secrets that are also ordinary package names (``build``, ``coverage``, ``credentials``…) are left
out only outside a ``src`` tree; inside ``src/…`` they are code, and the content rules decide.
"""

from __future__ import annotations

import functools
import posixpath
import re
from fnmatch import fnmatchcase
from typing import Any, Container, Iterable, Mapping, Sequence

VCS_DIRS = frozenset({".git", ".hg", ".svn"})
# Work directories that the build tool of the module itself writes while the build the package prints runs, so no input of the baseline (a file the
# build rewrites cannot be restored: BASELINE_DRIFT on every ingest).  Each name is one tool's own directory: ``.gradle`` (Gradle project cache: its
# properties files are rewritten on every build, its stores are binary and were never inputs), ``__pycache__`` (CPython), ``.pytest_cache`` (pytest);
# ``build`` (Gradle) and ``target`` (Maven) are in DUAL_DIRS below, ``test-results`` (the pytest report) too.  What stays under digest: sources, build files
# (build.gradle, pom.xml, pyproject.toml, gradle/wrapper), the wrapper/interpreter identity, the generated tests and the fingerprints of the reports.
CACHE_DIRS = frozenset({"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".gradle"})
DEPENDENCY_DIRS = frozenset({"node_modules", ".venv", "venv", "site-packages", ".tox"})
# Tools and CLI agents: settings, skills, worktrees — never project code.
TOOLING_DIRS = frozenset({".idea", ".vscode", ".tools", ".worktrees", ".gigacode", ".claude", ".codex", ".qwen", ".gemini"})
# Build output and dependencies whose names are also package names: left out only outside src/.
DUAL_DIRS = frozenset({"build", "target", "dist", "out", "coverage", "htmlcov", "generated", "generated-sources", "test-results", "allure-results", "allure-report", "vendor"})
SECRET_DIRS = frozenset({"secrets", ".secrets", "credentials", ".credentials"})
SOURCE_SUFFIXES = frozenset({
    ".java", ".kt", ".kts", ".scala", ".groovy", ".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".cs", ".rb", ".php",
    ".swift", ".c", ".cc", ".cpp", ".h", ".hpp",
})
# Only these name rules can be lifted by `paths.include`; files inside still pass every file rule.
INCLUDABLE_RULES = frozenset({"output-directory-v1", "dependency-directory-v1", "secret-directory-v1"})
# The content rules of secret_rules (token_signature_rule): a source file that fell out by them is worth a look.
CONTENT_RULES = frozenset({"token-assignment-v1", "github-token-v1", "openai-key-v1", "service-token-v1", "aws-key-v1",
                           "google-key-v1", "jwt-v1", "url-credentials-v1", "private-key-pem-v1", "password-assignment-v1"})
_SUMMARY_PATHS = 10


def _in_src(parents: Sequence[str]) -> bool:
    return any(part.casefold() == "src" for part in parents)


def directory_reason(parents: Sequence[str], name: str) -> tuple[str, str] | None:
    """``(reason_code, scanner_rule_id)`` when the directory ``name`` under ``parents`` is left out."""
    folded = name.casefold()
    if folded in VCS_DIRS:
        return "VCS", "vcs-directory-v1"
    if folded in CACHE_DIRS:
        return "BUILD_OUTPUT", "output-directory-v1"
    if folded in DEPENDENCY_DIRS:
        return "DEPENDENCY", "dependency-directory-v1"
    if folded in TOOLING_DIRS:
        return "EXCLUDED_DIRECTORY", "tooling-directory-v1"
    if _in_src(parents):
        return None
    if folded in DUAL_DIRS:
        return ("DEPENDENCY", "dependency-directory-v1") if folded == "vendor" else ("BUILD_OUTPUT", "output-directory-v1")
    if folded in SECRET_DIRS:
        return "SECRET_SUSPECTED", "secret-directory-v1"
    return None


def path_reason(parts: Sequence[str]) -> tuple[str, str] | None:
    """The first directory of ``parts`` (all of them directories) that is left out, judged in its place."""
    for index, part in enumerate(parts):
        reason = directory_reason(parts[:index], part)
        if reason is not None:
            return reason
    return None


_LOG_NAME = re.compile(r"\.log(?:\.\d[\d_-]*)*\Z", re.IGNORECASE)  # app.log, app.log.1, app.log.2026-12-25.0; not audit.log.ts
_LOG_DIRS = frozenset({"log", "logs"})
_SAMPLE_DIRS = frozenset({"resources", "fixtures", "examples", "samples"})


def is_log_name(project_path: str) -> bool:
    return _LOG_NAME.search(project_path) is not None


def is_log(project_path: str, module: str = ".") -> bool:
    """Whether the file is a log a running application writes: the tests of the printed command make it grow, so it is no input of the baseline.  Told by its name and its place — the root of the
    project or of *module*, a folder of logs; a ``.log`` anywhere else, or among samples, may be what the code reads: an input, and no drift while it only grows (``validate_execution_baseline``)."""
    folder, _slash, name = project_path.rpartition("/")
    folders = {part.casefold() for part in folder.split("/")}
    return is_log_name(name) and (folder in ("", module) or bool(folders & _LOG_DIRS) and not folders & _SAMPLE_DIRS)


_OTHER_CODE = (".rs", ".vue", ".svelte", ".sql", ".dart")  # code the scan does not call a source


def is_code(path: str) -> bool:
    """Whether the file is code of the application or of its tests: what a run that read none of them says nothing of."""
    name = path.rpartition("/")[2].casefold()
    return is_source(name) and not name.endswith(".gradle.kts") or name.endswith(_OTHER_CODE)


def is_source(name: str) -> bool:
    suffix = "." + name.rsplit(".", 1)[-1].casefold() if "." in name else ""
    return suffix in SOURCE_SUFFIXES


_LICENSE_NAME = re.compile(r"(license|licence|notice|copying)(\.(txt|md|rst|html))?", re.IGNORECASE)
_TRANSLATION = re.compile(r"(?P<base>.+?)_(?P<language>[a-z]{2})(?:_[A-Z]{2})?\.properties")  # a two-letter language: not _dev, _prod
CASE_LANGUAGE = "ru"  # the cases are written in ru-RU: a Russian bundle is the source of the texts of their expectations, never left out
_PREPROCESSOR_STYLES = frozenset({".scss", ".sass", ".less"})


def non_code_class(project_path: str, known: Container[str] = ()) -> tuple[str, str] | None:
    """``(class, rule id)`` when the file is no code a model reads — it stays in the inventory and the baseline,
    only the context of the model leaves it out: a licence text outside ``src/``, a translation of a resource bundle (not the Russian one, the language of the cases) whose main
    file is there (``known`` holds the project paths of the inventory), a style preprocessor source, an SVG image.  The classes were
    checked against the markup of 48 runs: none of them is cited by a requirement.  Not here: CI and container files (cited
    by the markup of some projects) and SQL of other dialects (the active one is not told by the files)."""
    folder, _slash, name = project_path.rpartition("/")
    suffix = "." + name.rsplit(".", 1)[-1].casefold() if "." in name else ""
    inside_src = any(part.casefold() == "src" for part in folder.split("/"))  # a page template license.html under src/ is no licence text
    if _LICENSE_NAME.fullmatch(name) and not inside_src:
        return "license", "license-file-v1"
    if suffix in _PREPROCESSOR_STYLES:
        return "style-source", "style-source-v1"
    if suffix == ".svg":
        return "image", "svg-image-v1"
    match = _TRANSLATION.fullmatch(name)
    if (match is not None and match.group("language") != CASE_LANGUAGE
            and (f"{folder}/{match.group('base')}.properties" if folder else f"{match.group('base')}.properties") in known):
        return "translation", "translation-file-v1"
    return None


def include_mode(project_path: str, include: Iterable[str]) -> str | None:
    """``"full"`` when a glob covers the path (it or a parent); ``"through"`` when a glob only leads inside it.

    A directory included "through" is a passage: only its children on the way of a glob are walked, a file right in it
    only when a glob covers that file.
    """
    parts = project_path.strip("/").split("/")
    through = False
    for pattern in (item.strip("/") for item in include):
        bare = pattern[:-3] if pattern.endswith("/**") else pattern
        bares = (bare, bare[3:]) if bare.startswith("**/") else (bare,)  # «**/x» is x at any depth, the root too
        if any(fnmatchcase("/".join(parts[:depth]), one) for one in bares for depth in range(1, len(parts) + 1)):
            return "full"
        if bare.startswith("/".join(parts) + "/"):
            through = True
    return "through" if through else None


@functools.lru_cache(maxsize=256)
def _one_spelling(glob: str) -> str:
    """A glob in the one form it is compared in: no blanks around it, «/» for «\\», no «./», «//» or «..» inside, small letters."""
    return posixpath.normpath(glob.strip().replace("\\", "/")).casefold()


def closing_glob(project_path: str, excludes: Iterable[str]) -> str | None:
    """The glob of ``paths.exclude``, as the person wrote it, that keeps the file from the model; None: none does.  The one question of every place that asks it: a folder the person closed stays closed
    however its path is spelled (``./x``, ``X``, ``x\\y``)."""
    path = project_path.casefold()
    return next((glob for glob in excludes if include_mode(path, (_one_spelling(glob),)) == "full"), None)


def idle_globs(excludes: Iterable[str], inventory: Mapping[str, Any]) -> list[tuple[str, str | None]]:
    """``(glob, the same glob from the root of the project or None)`` of each glob of ``paths.exclude`` that closes nothing of the inventory of the module: neither a file the model may get nor one that is
    left out anyway.  The second is given where the glob would close something, were it written from the folder of the module."""
    files = [str(row["project_path"]) for row in inventory["files"]]
    out = [str(row["project_path"]).casefold() for row in inventory["exclusions"]]

    def closes(glob: str) -> bool:
        return any(closing_glob(path, (glob,)) is not None for path in files) or any(include_mode(path, (_one_spelling(glob),)) is not None for path in out)

    found: list[tuple[str, str | None]] = []
    for glob in dict.fromkeys(excludes):
        if not closes(glob):
            right = f"{inventory['module']}/{posixpath.normpath(glob.strip().replace(chr(92), '/')).lstrip('/')}"
            found.append((glob, right if inventory["module"] != "." and closes(right) else None))
    return found


def exclusion_summary(exclusions: Iterable[Mapping[str, Any]], module: str = ".") -> dict[str, Any]:
    """Counts by reason and rule, up to ten paths each, and the exclusions a person should look at."""
    prefix = "" if module in {"", "."} else module.rstrip("/") + "/"
    by_reason: dict[str, dict[str, Any]] = {}
    suspicious: dict[str, list[str]] = {}
    for row in sorted(exclusions, key=lambda item: str(item.get("project_path"))):
        reason, rule, path = str(row.get("reason_code")), str(row.get("scanner_rule_id")), str(row.get("project_path"))
        entry = by_reason.setdefault(reason, {"count": 0, "rules": {}, "paths": []})
        entry["count"] += 1
        entry["rules"][rule] = entry["rules"].get(rule, 0) + 1
        if len(entry["paths"]) < _SUMMARY_PATHS:
            entry["paths"].append(path)
        kind = _suspicious_kind(path, rule, prefix)
        if kind is not None and len(suspicious.setdefault(kind, [])) < _SUMMARY_PATHS:
            suspicious[kind].append(path)
    return {"total": sum(entry["count"] for entry in by_reason.values()), "by_reason": by_reason, "suspicious": suspicious,
            "hint": "лишнее исключение возвращает .skillsrc paths.include модуля (glob от корня проекта); "
                    "файлы с секретами и бинарные include не возвращает"}


def _suspicious_kind(path: str, rule: str, prefix: str) -> str | None:
    name = path.rsplit("/", 1)[-1].casefold()
    if rule in {"output-directory-v1", "dependency-directory-v1"} and name in DUAL_DIRS:
        inside = path[len(prefix):] if path.startswith(prefix) else path
        return None if "/" not in inside else "dual_name_outside_module_root"  # target/ at the module root is expected
    if rule == "secret-filename-v1":
        return "secret_filename"
    if rule in CONTENT_RULES:
        return "source_secret_content" if is_source(name) else "secret_content"  # a setting, a specification, a document
    return None


# How a file format writes a quote so that its bytes do not show the one a reader sees: ``password = ""…""`` in a CSV cell.
# « » “ ” „ in UTF-8: a document writes them around a value as it writes "
_TYPOGRAPHIC = rb"\xc2[\xab\xbb]|\xe2\x80[\x9c-\x9e]"
_HIDDEN_QUOTES = {suffix: re.compile(form + _TYPOGRAPHIC) for suffixes, form in (
    ((".csv",), rb'""|'),
    ((".json",), rb'\\(?:"|u00(?:22|27)|x2[27])|'),  # \" or the quote by its number
    ((".yaml", ".yml"), rb"\\(?:\"|u00(?:22|27)|x2[27])|''|"),  # and '' inside a string in '
    ((".xml", ".html", ".htm", ".md"), rb"&(?:(?i:quot|apos)|#0*3[49](?![0-9])|#[xX]0*2[27](?![0-9a-fA-F]));?|"),  # " and ', by name or number, any zeros and case, «;» or not
    ((".txt",), rb""),
) for suffix in suffixes}


def shown_quotes(suffix: str, contents: bytes, quote: bytes = b'"') -> bytes:
    """The bytes with the quotes the file's format hides shown as ``quote``, for a second pass of the secret signatures; empty when it hides none."""
    hidden = _HIDDEN_QUOTES.get(suffix.casefold())
    shown = hidden.sub(quote, contents) if hidden else contents
    return b"" if shown == contents else shown
