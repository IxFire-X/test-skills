"""Readiness of a project for a first run: every check at once, each problem with the command that fixes it.

``python -m tools.ready --project <abs> --docs <path> [--docs …] [--profile …] [--module <ID>]`` only reads: it starts no process.  It never stops at the first problem.
Its own rows are the machine and the build of the project: Python and the package dependencies, the pack itself (doctor), git, the style checks of the project, the
Java level, the JDK a Gradle build asks for against ``JAVA_HOME``, pytest-xdist where the settings ask for ``-n`` (warnings, read from files: nothing is started).  Everything the request itself brings — the documents, ``.skillsrc``, the module, the inventory with its exclusions, the context, the mode of the run and the build
it needs (the wrapper, system ``mvn``, the JDK, the interpreter of the module) — is the plan of ``scan`` (``tools.scan_plan``): ``ready`` prints its verdicts, so it stops where
``scan`` stops.  The JSON report goes to stdout, a table to stderr; the exit code is 0 when cases can start.

At module level only the standard library and two small modules of the package (the argument parser, the names); the rest is imported in the check that needs it, and the plan
of ``scan`` inside one ``try``, so a broken package is a row (``deps``, ``pack`` or ``plan``) and not a traceback.
"""

from __future__ import annotations

import configparser
import importlib.util
import json
import os
import re
import shlex
import stat
import sys
import tomllib
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools.json_cli import JsonArgumentParser
from tools.names import PROFILE_CASES_ONLY, PROFILE_LOCAL_PILOT, profile_named, typed_path

PACK = Path(__file__).resolve().parents[1]
CASES, EXECUTION = "cases", "execution"
_LABELS = {"OK": "OK", "WARN": "ВНИМАНИЕ", "STOP": "СТОП"}


def _row(check_id: str, block: str, level: str, message: str, fix: str | None = None, details: Mapping[str, Any] | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {"id": check_id, "block": block, "level": level, "message": message}
    if fix:
        row["fix"] = fix
    if details:
        row["details"] = dict(details)
    return row


def check_python() -> dict[str, Any]:
    version = ".".join(str(part) for part in sys.version_info[:3])
    if sys.version_info >= (3, 11):
        return _row("python", CASES, "OK", f"Python {version} ({sys.executable})")
    return _row("python", CASES, "STOP", f"Python {version} старше 3.11", "запустите пакет интерпретатором Python 3.11–3.13")


def _compiled() -> bool:
    """Whether the package has a compiled copy of itself on the disk: with one, a command starts as fast as ever, though nothing new is written."""
    return os.path.isfile(importlib.util.cache_from_source(str(PACK / "tools" / "ready.py")))


def bytecode_rows() -> list[dict[str, Any]]:
    """The cache of compiled code switched off by the environment of the agent's program: every command of a run compiles the package anew.  The words are the agent's: the person types no command."""
    if not os.environ.get("PYTHONDONTWRITEBYTECODE") or _compiled():
        return []
    return [_row("python:bytecode", CASES, "WARN", "кэш байткода Python выключен окружением агента: каждая команда пакета запускается примерно вдвое дольше",
                 "это не стоп. Агенту: если настройки среды это позволяют, не задавай PYTHONDONTWRITEBYTECODE для команд пакета; человека набирать команды не проси")]


REPLACE_PACK = "в папке пакета не те файлы, что в поставке: удалите папку пакета целиком и положите поставку заново, не поверх старой"


def check_deps() -> dict[str, Any]:
    """The package needs no third-party software: only its own schema validator has to import."""
    try:
        from tools.schema_engine import Draft202012Validator

        if Draft202012Validator({"type": "string"}).is_valid("x"):
            return _row("deps", CASES, "OK", "собственный валидатор схем импортируется; стороннее ПО не нужно")
        problem = "валидатор вернул неверный ответ"
    except Exception as error:
        problem = f"{type(error).__name__}: {error}"
    return _row("deps", CASES, "STOP", f"не импортируется собственный валидатор схем (tools/schema_engine.py): {problem}",
                REPLACE_PACK)


def check_pack() -> dict[str, Any]:
    try:
        from tools.doctor import inspect_environment

        report = inspect_environment(PACK)
    except Exception as error:  # the doctor itself is broken: say so, keep checking
        return _row("pack", CASES, "STOP", f"doctor не запустился: {type(error).__name__}: {error}", REPLACE_PACK)
    if report.get("status") == "PASS":
        return _row("pack", CASES, "OK", "; ".join(filter(None, ("пакет цел (doctor PASS)", report.get("for_human")))))  # the fingerprint: the person holds it against the page the pack was taken from
    missing = report.get("integrity", {}).get("missing") or []
    crlf = report.get("crlf")  # only the line endings differ — the fix is the .gitattributes line, not a new copy of the package
    return _row("pack", CASES, "STOP", "doctor: " + "; ".join([*map(str, missing), *map(str, report.get("messages") or [])]),
                crlf["fix"] if isinstance(crlf, dict) else REPLACE_PACK, {"doctor": report})


def _git_row(project: Path, profile: str) -> dict[str, Any]:
    """The ``git`` row.  No profile runs ``git``: ``git status`` can run a clean filter or a hook of the project's own configuration.
    The row stays because the table of ``ready`` has always had it; it says only what the package does."""
    return _row("git", CASES, "OK", "git не нужен: git не вызывается, проект сравнивается по описи файлов")


_EXCLUSIONS = {
    "nohttp": ("в maven-checkstyle-plugin, в <configuration> выполнения nohttp, допишите через запятую в <excludes>: "
               "**/{pack}/**,**/.pilot-runs/**  (например <excludes>…,**/{pack}/**,**/.pilot-runs/**</excludes>); "
               "для Gradle: nohttp {{ source.exclude(\"{pack}/**\", \".pilot-runs/**\") }}"),
    "apache-rat": "в apache-rat-plugin, в <configuration>: <excludes><exclude>{pack}/**</exclude><exclude>.pilot-runs/**</exclude></excludes>"
                  " (с RAT 0.17 параметр называется <inputExcludes>)",
    "license-mycila": "в com.mycila license-maven-plugin, в <licenseSet> (до 4.x — в <configuration>): "
                      "<excludes><exclude>{pack}/**</exclude><exclude>.pilot-runs/**</exclude></excludes>",
}


def _pack_folder(project: Path) -> str:
    try:
        return PACK.resolve().relative_to(Path(project).resolve()).parts[0]
    except (ValueError, IndexError):
        return ".tools"


def style_rows(project: Path, module: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The project's style checks (read from its build files) and what its own build needs to skip the package."""
    from tools import execution_gate

    GRADLE, MAVEN, SYSTEM_MAVEN, project_style_checks, style_notes, whole_project_checks = execution_gate.from_mode_b(
        "execution_adapters", "GRADLE", "MAVEN", "SYSTEM_MAVEN", "project_style_checks", "style_notes", "whole_project_checks",
    )

    root = Path(project).resolve()
    module_root = (root / str(module.get("root") or ".")).resolve()
    checks = project_style_checks(root, module_root)
    test = module.get("test") if isinstance(module.get("test"), Mapping) else {}
    adapter = str(test.get("adapter_id"))
    if not checks or adapter not in {MAVEN, SYSTEM_MAVEN, GRADLE}:
        return []
    executable = str(test.get("executable") or "mvn") if adapter == SYSTEM_MAVEN else str(module_root / str(test.get("wrapper") or ""))
    hint = style_notes(adapter, executable, checks, ("<сгенерированные файлы>",)).get("format_hint")
    skipped = ("при запуске выбранных тестов пакет их пропускает флагами пропуска" if adapter != GRADLE
               else "задача test Gradle от них не зависит")
    rows = [_row("execution:style", EXECUTION, "WARN", f"проект проверяет стиль: {', '.join(checks)}; {skipped}", hint)]
    whole = whole_project_checks(checks)
    if whole:
        pack = _pack_folder(root)
        rows.append(_row(
            "execution:project-checks", EXECUTION, "WARN",
            # RAT fell on a task document in commons-lang — the checks see every file outside the project's git.
            f"проверки проекта ({', '.join(whole)}) видят файлы, которых нет в git проекта: {pack}/ (окружение пакета, "
            "в нём есть ссылки http), .pilot-runs/, новые документы требований; ваша собственная сборка проекта "
            "на них упадёт, запуск тестов пакета эти проверки пропускает",
            "; ".join(_EXCLUSIONS[name].format(pack=pack) for name in whole)))
    return rows


def java_level_rows(project: Path, module: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The Java level the module's build gives its tests — the generated tests use only that API."""
    if ((module.get("stack") or {}) if isinstance(module.get("stack"), Mapping) else {}).get("language") != "java":
        return []
    from tools.discover_project import java_api_level

    level = java_api_level(Path(project).resolve() / str(module.get("root") or "."), Path(project).resolve())
    if level is None:
        return [_row("execution:java-level", EXECUTION, "OK", "уровень Java модуля в его сборке не задан (или задан во внешнем "
                     "родительском pom) — пакет не ограничивает API автотестов; сборка проверит сама")]
    return [_row("execution:java-level", EXECUTION, "OK", f"уровень Java модуля: {level['level']} ({'; '.join(level['evidence'])}); "
                 f"автотесты — только API Java {level['level']}, новее отклонит submit генератора (RUNNER_API_LEVEL)")]


_JDK_IN_NAME = re.compile(r"(?<![0-9.])(?:1\.(\d{1,2})|(\d{1,2}))(?![0-9])")
_JDK_AFTER_WORD = re.compile(r"(?:jdk|java|jre|openjdk|temurin|corretto|zulu)[-_ ]?(?:1\.(\d{1,2})|(\d{1,2}))(?![0-9])", re.IGNORECASE)
_N_OPTION = re.compile(r"-n(?:=?\S+)?|--numprocesses(?:=\S+)?")


def jdk_major(folder: str) -> int | None:
    """The major version of a JDK from the name of its folder (``jdk-17.0.9``, ``openjdk-24.0.1``, ``temurin-21``, ``jdk1.8.0_202``, ``java-17-openjdk-amd64``): the number after the word of a JDK (jdk, java, jre,
    openjdk, temurin, corretto, zulu); without such a word the one number the name has; None where the name has none, or several and no such word.
    Only the name: ``release`` of the folder is not read, nothing is started."""
    found = _JDK_AFTER_WORD.search(folder)
    if found is None:
        numbers = list(_JDK_IN_NAME.finditer(folder))
        found = numbers[0] if len(numbers) == 1 else None
    major = int(found.group(1) or found.group(2)) if found else 0
    return major if 8 <= major <= 40 else None


def _without_block_comments(text: str) -> str:
    """*text* with each ``/* … */`` made one space, in one pass: ``re.sub(r"/\\*.*?\\*/")`` scanned to the end from every unclosed ``/*`` (n², release security
    review N1).  The same cut: the first ``/*``, the nearest ``*/`` after it; an unclosed ``/*`` and all after it stay as they are."""
    parts, at = [], 0
    while (start := text.find("/*", at)) != -1 and (end := text.find("*/", start + 2)) != -1:
        parts += [text[at:start], " "]
        at = end + 2
    return "".join(parts) + text[at:]


def jdk_rows(project: Path, module: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The warning of a Gradle build that asks for a JDK (``jvmToolchain N``, ``JavaLanguageVersion.of(N)``) other than the one the folder of ``JAVA_HOME`` names: Gradle takes the JDK of its
    toolchain only if the machine has it, and a build that fails for it fails on the first minute.  A warning, never a stop: Gradle finds a JDK beside ``JAVA_HOME`` too."""
    stack = module.get("stack") if isinstance(module.get("stack"), Mapping) else {}
    home = os.environ.get("JAVA_HOME", "").rstrip("\\/")
    have = jdk_major(Path(home).name) if home else None
    if stack.get("language") != "java" or stack.get("build_tool") != "gradle" or have is None:
        return []
    from tools.discover_project import GRADLE_TOOLCHAIN  # as ``java_level_rows`` takes it: the discovery is asked only for a Gradle module with a JDK in ``JAVA_HOME``

    root = Path(project).resolve() / str(module.get("root") or ".")
    for name in ("build.gradle.kts", "build.gradle"):
        try:
            text = (root / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in _without_block_comments(text).splitlines():  # a comment is no setting of the build
            line = line.split("//", 1)[0]
            if (found := next((match for pattern in GRADLE_TOOLCHAIN if (match := pattern.search(line))), None)) and int(found.group(1)) != have:
                asked = int(found.group(1))
                return [_row("execution:jdk", EXECUTION, "WARN", f"сборка просит JDK {asked} ({name}: {found.group(0)}), а в JAVA_HOME — JDK {have} (по имени папки JAVA_HOME); "
                             f"Gradle возьмёт JDK {asked}, только если он установлен на машине", f"проверьте: gradlew -q javaToolchains; если JDK {asked} там нет — установите его")]
    return []


_SERVICE_PTH = frozenset({"distutils-precedence.pth", "_virtualenv.pth"})  # the two files every virtualenv holds: neither adds a folder


def _plain(path: Path, project: Path) -> bool:
    """The path lies below the project, with no ``..``, and no part of it is a link or a junction (a reparse point): what lies behind one is not the project's, and to look is to open a folder outside
    it, a share too.  A part that cannot be looked at is no plain one."""
    try:
        parts = path.relative_to(project).parts
    except ValueError:
        return False
    here = project
    for part in parts:
        if part == "..":  # before anything is looked at
            return False
        here = here / part
        try:
            status = here.lstat()
        except OSError:
            return False
        if stat.S_ISLNK(status.st_mode) or getattr(status, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            return False
    return True


def _pytest_settings(path: Path, project: Path) -> list[str] | None:
    """The words of ``addopts`` of the section of pytest in a settings file — ``pytest.ini`` always has it (even empty), ``pyproject.toml`` as ``[tool.pytest.ini_options]``, ``tox.ini`` as ``[pytest]``,
    ``setup.cfg`` as ``[tool:pytest]``; ``[]`` where the section has no ``addopts``, where the file is a link or does not read (what it says cannot be told: nothing after it is looked at either);
    None where there is no such file or it has no section of pytest — pytest takes the first file that has one, and the next is looked at."""
    if not os.path.lexists(path):
        return None
    if not _plain(path, project):
        return []
    try:
        text = path.read_text(encoding="utf-8")
        if path.name == "pyproject.toml":
            tool = tomllib.loads(text).get("tool")
            section = tool.get("pytest") if isinstance(tool, dict) else None
            section = section.get("ini_options") if isinstance(section, dict) else None
            if not isinstance(section, dict):
                return None
            value = section.get("addopts")
        else:
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            parser.read_string(text)
            heading = "tool:pytest" if path.name == "setup.cfg" else "pytest"
            if path.name != "pytest.ini" and not parser.has_section(heading):
                return None
            value = parser.get(heading, "addopts", fallback=None)
        return [str(word) for word in value] if isinstance(value, list) else shlex.split(value) if isinstance(value, str) else []
    except (OSError, ValueError, configparser.Error):
        return []


def _packages_visible(venv: Path, project: Path) -> list[Path] | None:
    """The ``site-packages`` folders the environment ``venv`` shows from inside the project; None where it cannot be told what the environment holds: it has none here, it takes the packages of the system,
    a link or a junction is on the way to them (not looked behind), or a ``.pth`` file is there that is no service file of a virtualenv — such a file adds folders, and what it names may lie outside the project
    or on a share: it is not read.  The files of a folder are only listed."""
    if not _plain(venv, project):  # first: what lies behind a link is not touched, not even to ask whether a file is there
        return None
    config = venv / "pyvenv.cfg"
    if os.path.lexists(config) and (not _plain(config, project) or re.search(r"^include-system-site-packages[ \t]*=[ \t]*true", config.read_text(encoding="utf-8"), re.IGNORECASE | re.MULTILINE)):
        return None
    candidates = [venv / "Lib" / "site-packages"]
    if _plain(venv / "lib", project):  # nothing below a link is listed
        candidates += [folder / "site-packages" for folder in (venv / "lib").glob("python*")]
    sites = [site for site in candidates if _plain(site, project)]
    if not sites or any(pth.name not in _SERVICE_PTH for site in sites for pth in site.glob("*.pth")):
        return None
    return sites


def xdist_rows(project: Path, module: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The warning of pytest settings that ask for ``-n`` (``addopts`` of the module) while the environment of the module, as far as the project shows it, has no pytest-xdist: pytest
    stops with code 4 on the unknown option.  A warning, never a lowering: the environment may be put right before the tests, and one the row cannot see says nothing — what lies outside the project
    is never opened for it."""
    test = module.get("test") if isinstance(module.get("test"), Mapping) else {}
    interpreter = str(test.get("interpreter") or "")
    if test.get("framework") != "pytest" or not interpreter:
        return []
    project = Path(project).resolve()
    root = project / str(module.get("root") or ".")
    for name in ("pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg"):
        if (words := _pytest_settings(root / name, project)) is not None:
            break  # the first file that has the section of pytest is the file pytest reads
    else:
        return []
    if not any(_N_OPTION.fullmatch(word) for word in words):
        return []
    try:
        folders = _packages_visible((root / interpreter).parent.parent, project)
        if folders is None or any((folder / "xdist").is_dir() or any(folder.glob("pytest_xdist*")) for folder in folders):
            return []
    except (OSError, ValueError):  # an environment that does not read (or whose config is no text) is one the row cannot see
        return []
    return [_row("execution:xdist", EXECUTION, "WARN", f"настройки pytest ({name}: addopts) требуют -n, а pytest-xdist в окружении модуля нет: запуск тестов упадёт с кодом 4",
                 "до запуска тестов установите pytest-xdist в окружение модуля или уберите -n из addopts")]


def zephyr_rows(project: Path) -> list[dict[str, Any]]:
    """The fields of Zephyr the file for import has empty — no template is set, or the template has them empty: a line before the run, so that a person has the export made while the model writes.
    Never a stop, never a question; nothing where the template gives every field or the settings do not read."""
    from tools import zephyr_template  # the words are the template's: one place for them, loaded where the row is made

    empty = zephyr_template.fields_empty_in_template(project)  # the one reading of the settings here
    if empty is None:
        return [_row("zephyr", CASES, "WARN", zephyr_template.READY_NO_FIELDS, zephyr_template.READY_NO_FIELDS_FIX)]
    if empty:
        said = zephyr_template.EMPTY_FIELDS.format(fields=", ".join(empty), state="тоже будут пустыми")
        return [_row("zephyr", CASES, "WARN", said, zephyr_template.EMPTY_FIELDS_FIX)]
    return []


def copies_rows(project: Path) -> list[dict[str, Any]]:
    """Another copy of the package inside the project, said in one line.  The copy is no module and no file of the project (discovery and the inventory leave it out by one sign, ``stack_catalog.is_pack_copy``);
    the line says that it is there, where it lies and which copy runs."""
    from tools.secret_rules import shown_word  # the one check of a text a person is shown: a folder name is such a text
    from tools.stack_catalog import pack_copies  # the one function that finds the copies: loaded where the row is made

    root = Path(project).resolve()
    try:
        copies = [shown_word(path.relative_to(root).as_posix(), "папка копии пакета") for path in pack_copies(root, PACK)]
    except OSError:  # a project that cannot be walked is the scan's to refuse, not this line's
        return []
    if not copies:
        return []
    fix = "оставьте одну — ту, из которой работаете. На прогон вторая не влияет, но при обновлении их легко перепутать."
    try:
        here = shown_word(PACK.resolve().relative_to(root).as_posix(), "папка пакета")
    except ValueError:
        return [_row("copies", CASES, "WARN", f"в проекте лежит копия пакета: {'; '.join(copies)}; работает пакет вне проекта.", fix)]
    count = len(copies) + 1
    said = "две копии" if count == 2 else f"{count} {'копии' if count % 10 in (2, 3, 4) and count // 10 != 1 else 'копий'}"
    return [_row("copies", CASES, "WARN", f"в проекте {said} пакета: {'; '.join(copies)}; эта — {here}.", fix)]


def _public(row: Mapping[str, Any]) -> dict[str, Any]:
    """The row as ``ready`` prints it: the code, the text and the cause of a verdict are the business of ``scan`` (its refusal), not of the table."""
    return {key: value for key, value in row.items() if key not in ("code", "detail", "cause")}


def check(project: Path, docs: Sequence[str], profile: str | None = None, module: str | None = None,
          target: str | None = None, cases: str | None = None, reference: str | None = None, defect: str | None = None, kind: str | None = None) -> dict[str, Any]:
    """*kind*: the check the scan will be (``scan --check``), planned as ``scan`` plans it.
    The rows of ``ready``: the machine (Python, the pack, git), then the plan of ``scan`` for this request — its verdicts as they are, ``tools.scan_plan`` — then the build of the
    module (style checks, the Java level), then the reference rows of the plan.  Nothing is written, nothing is started."""
    project = Path(project).resolve()
    profile = PROFILE_CASES_ONLY if kind else profile  # a check writes no test, whatever this package can do
    rows: list[dict[str, Any]] = [check_python()]
    deps = check_deps()
    if deps["level"] != "OK":  # nothing of the plan is read before the validator of the package works
        skipped = "пропущено до установки зависимостей пакета"
        rows.extend([deps, _git_row(project, profile or ""), *(_row(name, CASES, "WARN", skipped, deps.get("fix")) for name in ("pack", "skillsrc", "module", "scan"))])
        return {"status": "BLOCKED", "project": str(project), "profile": profile or PROFILE_CASES_ONLY, "checks": rows}
    try:  # the import of the plan and the plan are one try: a pack that does not hold together is one row, said as it is, not a traceback and not a row of the project
        from tools import scan_plan

        plan = scan_plan.build_plan(project, docs, profile=profile, module=module, target=target, cases=cases, reference=reference, defect=defect, check=kind)
    except Exception as error:  # noqa: BLE001 - a fault of the package: the check did not finish, and the line says whose it is
        rows.extend([deps, _git_row(project, profile or ""), check_pack(), _row("plan", CASES, "STOP", f"проверка не закончена — ошибка пакета, а не проекта: {type(error).__name__}: {error}",
                                                                                "пришлите эту строку тому, кто дал вам пакет")])
        return {"status": "BLOCKED", "project": str(project), "profile": profile or PROFILE_CASES_ONLY, "checks": rows}
    if plan["halt"] == "project":  # one row, not the stops of docs, .skillsrc and module the absent folder would give
        return {"status": "BLOCKED", "project": str(project), "profile": plan["requested_profile"], "checks": [*rows, *map(_public, plan["verdicts"])]}
    rows.extend([deps, _git_row(project, plan["profile"]), check_pack()])
    rows.extend(plan["verdicts"])
    selected, mode = plan["module"], plan["mode"]
    if selected is not None and plan["profile"] == PROFILE_LOCAL_PILOT and not mode["stopped"]:  # the build of the module: the rows that are the machine's, not the plan's
        rows.extend(style_rows(project, selected))
        rows.extend(java_level_rows(project, selected))
        rows.extend(jdk_rows(project, selected))
        rows.extend(xdist_rows(project, selected))
    rows.extend(plan["notes"])
    rows.extend(zephyr_rows(project))
    rows.extend(bytecode_rows())
    rows.extend(copies_rows(project))
    rows = [_public(row) for row in rows]
    blocked = any(row["level"] == "STOP" and row["block"] == CASES for row in rows)
    return {"status": "BLOCKED" if blocked else "READY", "project": str(project), "profile": plan["requested_profile"], "checks": rows}


def _table(report: Mapping[str, Any]) -> str:
    lines = [f"Готовность: {'можно начинать кейсы' if report['status'] == 'READY' else 'есть СТОП'} — {report['project']}"]
    for block, title in ((CASES, "Для кейсов"), (EXECUTION, "Нужно только для исполнения")):
        rows = [row for row in report["checks"] if row["block"] == block]
        if rows:
            lines.append(f"[{title}]")
            for row in rows:
                lines.append(f"  {_LABELS[row['level']]:<9} {row['id']}: {row['message']}")
                if row.get("fix") and row["level"] != "OK":
                    lines.append(f"            исправить: {row['fix']}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = JsonArgumentParser(description="Readiness of a project for a run: every problem at once, with fixes.")
    parser.add_argument("--project", required=True)
    parser.add_argument("--docs", type=typed_path, action="append", default=[])
    parser.add_argument("--profile", type=profile_named, metavar="{cases-only,cases-and-autotests}", default=None,
                        help="P8a-1: default is what this package can do — cases-and-autotests with its execution files, else cases-only")
    parser.add_argument("--module")
    parser.add_argument("--check", choices=("cases", "doc"), help="the check of scan --check: it goes in cases-only, and one of an OpenSpec change asks no module")
    parser.add_argument("--target", help="the narrowed context of scan --target, to preview before the scan")
    parser.add_argument("--cases", help="the Zephyr CSV of scan --cases: checked as scan checks it")
    parser.add_argument("--reference", help="the Zephyr CSV of scan --reference: checked as scan checks it")
    from tools import execution_gate  # in main: a package that does not hold together is a row of check, not of the import
    if execution_gate.mode_b_available():
        parser.add_argument("--defect", help="the description of a defect of scan --defect: checked as scan checks it")
    args = parser.parse_args(argv)
    report = check(Path(args.project), args.docs, args.profile, args.module, args.target, args.cases, args.reference, getattr(args, "defect", None), args.check)
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, default=str))
    print(_table(report), file=sys.stderr)
    return 0 if report["status"] == "READY" else 2


if __name__ == "__main__":
    raise SystemExit(main())


_MOVED = ("check_skillsrc", "execution_facts")  # moved to the plan; the tests still take them from here by name


def __getattr__(name: str) -> Any:
    if name in _MOVED:
        from tools import scan_plan

        return getattr(scan_plan, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
