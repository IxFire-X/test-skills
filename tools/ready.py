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
import json
import os
import re
import shlex
import sys
import tomllib
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools.json_cli import JsonArgumentParser
from tools.names import PROFILE_CASES_ONLY, PROFILE_LOCAL_PILOT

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
                "сверьте папку пакета с поставкой")


def check_pack() -> dict[str, Any]:
    try:
        from tools.doctor import inspect_environment

        report = inspect_environment(PACK)
    except Exception as error:  # the doctor itself is broken: say so, keep checking
        return _row("pack", CASES, "STOP", f"doctor не запустился: {type(error).__name__}: {error}", "сверьте папку пакета с поставкой")
    if report.get("status") == "PASS":
        return _row("pack", CASES, "OK", "пакет цел (doctor PASS)")
    missing = report.get("integrity", {}).get("missing") or []
    crlf = report.get("crlf")  # only the line endings differ — the fix is the .gitattributes line, not a new copy of the package
    return _row("pack", CASES, "STOP", "doctor: " + "; ".join([*map(str, missing), *map(str, report.get("messages") or [])]),
                crlf["fix"] if isinstance(crlf, dict) else "сверьте папку пакета с поставкой (файлы и SHA-256)", {"doctor": report})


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
_N_OPTION = re.compile(r"-n(?:=?\S+)?|--numprocesses(?:=\S+)?")


def jdk_major(folder: str) -> int | None:
    """The major version of a JDK from the name of its folder (``jdk-17.0.9``, ``openjdk-24.0.1``, ``temurin-21``, ``jdk1.8.0_202``, ``java-17-openjdk-amd64``); None where the name has none.
    Only the name: ``release`` of the folder is not read, nothing is started."""
    found = _JDK_IN_NAME.search(folder)
    major = int(found.group(1) or found.group(2)) if found else 0
    return major if 8 <= major <= 40 else None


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
            lines = (root / name).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            if (found := next((match for pattern in GRADLE_TOOLCHAIN if (match := pattern.search(line))), None)) and int(found.group(1)) != have:
                asked = int(found.group(1))
                return [_row("execution:jdk", EXECUTION, "WARN", f"сборка просит JDK {asked} ({name}: {found.group(0)}), а в JAVA_HOME — JDK {have} (по имени папки JAVA_HOME); "
                             f"Gradle возьмёт JDK {asked}, только если он установлен на машине", f"проверьте: gradlew -q javaToolchains; если JDK {asked} там нет — установите его")]
    return []


def _addopts_of(path: Path) -> list[str]:
    """The words of ``addopts`` in a settings file of pytest (``pytest.ini``, ``pyproject.toml``, ``tox.ini``, ``setup.cfg``); none where the file has none or does not read."""
    try:
        text = path.read_text(encoding="utf-8")
        if path.name == "pyproject.toml":
            value = (((tomllib.loads(text).get("tool") or {}).get("pytest") or {}).get("ini_options") or {}).get("addopts")
        else:
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            parser.read_string(text)
            value = parser.get("tool:pytest" if path.name == "setup.cfg" else "pytest", "addopts", fallback=None)
        return [str(word) for word in value] if isinstance(value, list) else shlex.split(value) if isinstance(value, str) else []
    except (OSError, ValueError, configparser.Error):
        return []


def _packages_visible(venv: Path, project: Path) -> list[Path] | None:
    """The folders of packages the environment ``venv`` shows from inside the project (its ``site-packages`` and the project folders its ``.pth`` files add); None where it cannot be told
    what the environment holds — it has no ``site-packages`` here, takes the packages of the system, or adds a folder outside the project."""
    sites = [*venv.glob("Lib/site-packages"), *venv.glob("lib/python*/site-packages")]
    try:
        system = re.search(r"^include-system-site-packages[ \t]*=[ \t]*true", (venv / "pyvenv.cfg").read_text(encoding="utf-8"), re.IGNORECASE | re.MULTILINE) is not None
    except OSError:
        system = False
    if not sites or system:
        return None
    folders = list(sites)
    for site in sites:
        for pth in site.glob("*.pth"):
            try:
                lines = [line.strip() for line in pth.read_text(encoding="utf-8", errors="replace").splitlines()]
            except OSError:
                return None
            for line in lines:
                if line and not line.startswith(("#", "import ", "import\t")):
                    folder = (site / line).resolve()
                    if project not in (folder, *folder.parents):
                        return None
                    folders.append(folder)
    return folders


def xdist_rows(project: Path, module: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The warning of pytest settings that ask for ``-n`` (``addopts`` of the module) while the environment of the module, as far as the project shows it, has no pytest-xdist: pytest
    stops with code 4 on the unknown option.  A warning, never a lowering: the environment may be put right before the tests, and one the row cannot see says nothing."""
    test = module.get("test") if isinstance(module.get("test"), Mapping) else {}
    interpreter = str(test.get("interpreter") or "")
    if test.get("framework") != "pytest" or not interpreter:
        return []
    root = Path(project).resolve() / str(module.get("root") or ".")
    for name in ("pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg"):
        words = _addopts_of(root / name)
        if words:
            break
    else:
        return []
    if not any(_N_OPTION.fullmatch(word) for word in words):
        return []
    folders = _packages_visible((root / interpreter).parent.parent, Path(project).resolve())
    if folders is None or any((folder / "xdist").is_dir() or any(folder.glob("pytest_xdist*")) for folder in folders):
        return []
    return [_row("execution:xdist", EXECUTION, "WARN", f"настройки pytest ({name}: addopts) требуют -n, а pytest-xdist в окружении модуля нет: запуск тестов упадёт с кодом 4",
                 "до запуска тестов установите pytest-xdist в окружение модуля или уберите -n из addopts")]


def _public(row: Mapping[str, Any]) -> dict[str, Any]:
    """The row as ``ready`` prints it: the code, the text and the cause of a verdict are the business of ``scan`` (its refusal), not of the table."""
    return {key: value for key, value in row.items() if key not in ("code", "detail", "cause")}


def check(project: Path, docs: Sequence[str], profile: str | None = None, module: str | None = None,
          target: str | None = None, cases: str | None = None, reference: str | None = None) -> dict[str, Any]:
    """The rows of ``ready``: the machine (Python, the pack, git), then the plan of ``scan`` for this request — its verdicts as they are, ``tools.scan_plan`` — then the build of the
    module (style checks, the Java level), then the reference rows of the plan.  Nothing is written, nothing is started."""
    project = Path(project).resolve()
    rows: list[dict[str, Any]] = [check_python()]
    deps = check_deps()
    if deps["level"] != "OK":  # nothing of the plan is read before the validator of the package works
        skipped = "пропущено до установки зависимостей пакета"
        rows.extend([deps, _git_row(project, profile or ""), *(_row(name, CASES, "WARN", skipped, deps.get("fix")) for name in ("pack", "skillsrc", "module", "scan"))])
        return {"status": "BLOCKED", "project": str(project), "profile": profile or PROFILE_CASES_ONLY, "checks": rows}
    try:  # the import of the plan and the plan are one try: a pack that does not hold together is one row, said as it is, not a traceback and not a row of the project
        from tools import scan_plan

        plan = scan_plan.build_plan(project, docs, profile=profile, module=module, target=target, cases=cases, reference=reference)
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
    parser.add_argument("--docs", action="append", default=[])
    parser.add_argument("--profile", choices=(PROFILE_CASES_ONLY, PROFILE_LOCAL_PILOT), default=None,
                        help="P8a-1: default is what this package can do — local-pilot-v1 with its execution files, else cases-only-v1")
    parser.add_argument("--module")
    parser.add_argument("--target", help="the narrowed context of scan --target, to preview before the scan")
    parser.add_argument("--cases", help="the Zephyr CSV of scan --cases: checked as scan checks it")
    parser.add_argument("--reference", help="the Zephyr CSV of scan --reference: checked as scan checks it")
    args = parser.parse_args(argv)
    report = check(Path(args.project), args.docs, args.profile, args.module, args.target, args.cases, args.reference)
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, default=str))
    print(_table(report), file=sys.stderr)
    return 0 if report["status"] == "READY" else 2


if __name__ == "__main__":
    raise SystemExit(main())


_MOVED = ("check_skillsrc", "legacy_yaml_keys", "execution_facts")  # moved to the plan; ``tools.skillsrc_manifest`` and ``tests/test_sec_c1.py`` still take them from here by name


def __getattr__(name: str) -> Any:
    if name in _MOVED:
        from tools import scan_plan

        return getattr(scan_plan, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
