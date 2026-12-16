"""The plan of ``scan``: what ``scan`` would do with a request, worked out before anything is written — the one place that says what stops it.

``build_plan`` only reads.  It goes through the stages of ``scan`` in its order (the request, ``.skillsrc``, the module, the inventory, the documents, the context,
the mode of the run) and returns the verdicts: each a stop or a warning with its code, text and fix.  ``scan`` refuses by the first stop that has a code, before a
run or a file of the project is made; ``ready`` prints the same verdicts as rows, beside the rows of the machine and the build that are its own.  A stop that is new
is written once, in a stage here: ``ready`` and ``scan`` take it from the plan.

Only the standard library at module level, as ``ready``: every part of the package is imported inside the stage that needs it, so a broken pack is a row and not a traceback.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import time
import types
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools.names import PROFILE_CASES_ONLY, PROFILE_LOCAL_PILOT

PACK = Path(__file__).resolve().parents[1]
CASES, EXECUTION = "cases", "execution"
BUILD_FAILS_TO_CASES = "прогон пойдёт как cases-only-v1"
NO_BUILD_MODULE_TEXT = "в проекте только документы, сборки и тестов нет: local-pilot-v1 недоступен"
NO_BUILD_MODULE_FIX = "повтори команду с --profile cases-only-v1 — кейсы по документам без автотестов"


def _row(check_id: str, block: str, level: str, message: str, fix: str | None = None, details: Mapping[str, Any] | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {"id": check_id, "block": block, "level": level, "message": message}
    if fix:
        row["fix"] = fix
    if details:
        row["details"] = dict(details)
    return row


def verdict(check_id: str, level: str, code: str, detail: str, fix: str | None = None, *, block: str = CASES, cause: str = "",
            details: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """A verdict with a code: ``scan`` refuses with its ``code``, ``detail``, ``fix`` and ``cause``; the row of ``ready`` is its ``message`` (the phrase of the code first, then the
    code and the text, the code said once).  A row without a code (``_row``) is what ``ready`` alone stops on."""
    from tools.fixes import human_for  # lazy: a broken pack is a row of the plan, not a traceback

    human = human_for(code, cause) if level == "STOP" else None
    said = detail if code in detail else f"{code}: {detail}"
    row = _row(check_id, block, level, f"{human} ({said})" if human else said, fix, details)
    row.update(code=code, detail=detail, cause=cause)
    return row


def stop_of(error: BaseException, check_id: str, *, block: str = CASES) -> dict[str, Any]:
    """The stop a refusal of ``scan`` is: ``HostStop``, ``CasesImportError``, ``SkillsrcError``, ``ContextStop``, or a ``ValueError`` that begins with its code (``CODE: text; fix: …``)."""
    from tools.fixes import fix_for  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.json_cli import error_code_prefix, error_fields  # lazy: a broken pack is a row of the plan, not a traceback

    cause = str(getattr(error, "cause", "") or "")
    if hasattr(error, "code") and not isinstance(error, OSError):
        code = str(error.code)
        detail = str(getattr(error, "detail", None) or error)
        fix = getattr(error, "fix", None) or fix_for(code, cause)
        return verdict(check_id, "STOP", code, detail.split("; fix: ")[0], fix, block=block, cause=cause)
    if isinstance(error, ValueError) and error_code_prefix(str(error)):
        fields = error_fields(error)
        code = fields["code"]
        return verdict(check_id, "STOP", code, fields["message"].split("; fix: ")[0].removeprefix(f"{code}: "), fields.get("fix"), block=block, cause=cause)
    raise error


# ---- what the stages take over from ready (moved as they were) ------------------------------------------------------------------------------------------


def _pack_root_in(root: Path) -> Path | None:
    """The folder of the package when it lies inside the project (the inventory leaves it out), else None."""
    try:
        return PACK if PACK.resolve().is_relative_to(root) else None
    except ValueError:
        return None


def _init_command(project: Path, module: str | None = None) -> str:
    from tools.run_pipeline import printed  # lazy: a broken pack is a row of the plan, not a traceback

    return f"{printed(sys.executable)} -m tools.init_skillsrc --project {printed(project)}" + (f" --module {printed(module)}" if module else "")


_LEGACY_KEYS = {"limits": "limits", "review": "review", "service_url_env": "service_url_env", "include": "paths.include",
                "projection": "projection"}


_LEGACY_KEY_LINE = re.compile(r"^(?P<indent>[ \t-]*)(?P<key>[A-Za-z_][A-Za-z0-9_]*)[ \t]*:(?P<rest>.*)$")


def legacy_yaml_keys(project: Path) -> list[str] | None:
    """The lines of an older YAML ``.skillsrc`` that carry settings worth moving into the JSON one (``limits``, ``review``,
    ``service_url_env``, ``paths.include``, ``projection``); None when the file is missing or is a JSON object.  YAML is not
    parsed: the lines are read as text, so nothing here can execute or fail on the content."""
    path = Path(project) / ".skillsrc"
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    if not text.strip() or text.lstrip().startswith(("{", "[")):  # a JSON array is no YAML either (invalid_shape, with its fix)
        return None
    from tools.skillsrc_manifest import json_with_comments  # lazy: a broken pack is a row of the plan, not a traceback

    if json_with_comments(text):  # a file that begins with // is JSON with comments, not YAML
        return None
    lines, found, depth = text.splitlines(), [], None
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if depth is not None:  # the body of the key that was found: deeper lines, comments and blanks stay out of it
            if stripped and not stripped.startswith("#") and len(line) - len(line.lstrip()) > depth:
                found.append(f"  {line.rstrip()[:200]}")
                continue
            depth = None
        match = _LEGACY_KEY_LINE.match(line)
        if match and match["key"] in _LEGACY_KEYS:
            found.append(f"{_LEGACY_KEYS[match['key']]} (строка {number}): {line.strip()[:200]}")
            depth = len(match["indent"].replace("-", " "))
    return found[:60]


def _question_text(questions: Any) -> str:
    """The first question of the discovery the package cannot answer itself, in the words of the tester (the raw questions stay in ``details``/``fix``)."""
    first = next((item for item in questions or [] if isinstance(item, Mapping)), {})
    field = str(first.get("field", "?"))
    if field.endswith(".paths.source"):
        return f"пакет не нашёл, где лежит исходный код модуля {field.removeprefix('modules.').removesuffix('.paths.source')}. Скажите агенту папку исходников (от корня модуля)."
    if not field.endswith(".test.framework"):
        return f"пакет не смог сам определить настройку проекта ({field}). Скажите агенту, что указать."
    options = ", ".join(str(item.get("id")) for item in first.get("options") or [] if isinstance(item, Mapping))
    return f"пакет не смог сам выбрать, чем запускать тесты модуля {field.removeprefix('modules.').removesuffix('.test.framework')}. Скажите агенту вариант из списка: {options}."


def check_skillsrc(project: Path, module: str | None = None) -> list[dict[str, Any]]:
    """Validity of .skillsrc and its drift from the project, through the existing init flow (no write)."""
    from tools.fixes import fix_for  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.init_skillsrc import answers_hint, ensure_skillsrc  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.stack_catalog import NO_MODULE_ERRORS  # the package is imported inside the check that needs it (ready starts before its dependencies are known)
    from tools.skillsrc_manifest import COMMENTS_FIX, COMMENTS_MESSAGE, json_with_comments, skillsrc_file_problem  # lazy: a broken pack is a row of the plan, not a traceback

    unreadable = skillsrc_file_problem(Path(project) / ".skillsrc")  # the scan's SKILLSRC_UNREADABLE, seen here first
    if unreadable is not None:
        return [_row("skillsrc", CASES, "STOP", f"SKILLSRC_UNREADABLE: {unreadable}", fix_for("SKILLSRC_UNREADABLE"))]
    try:
        commented = json_with_comments((Path(project) / ".skillsrc").read_bytes().decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError):
        commented = False
    if commented:  # said as it is, before the file is taken for anything else
        return [_row("skillsrc", CASES, "STOP", COMMENTS_MESSAGE, COMMENTS_FIX)]
    legacy = legacy_yaml_keys(project)
    if legacy is not None:
        keys = legacy or ["в файле нет limits, review, service_url_env, paths.include, projection — переносить нечего"]
        return [_row("skillsrc", CASES, "STOP", ".skillsrc в старом формате YAML: пакет читает JSON",
                     "переименуйте .skillsrc в .skillsrc.yaml.bak, создайте новый: " + _init_command(project, module) + " --write; затем перенесите в него "
                     "значения этих ключей (в JSON): " + " | ".join(keys), {"legacy_yaml_keys": keys})]
    receipt = ensure_skillsrc(Path(project), {}, write=False, selected_module=module)
    status = receipt.get("status")
    if receipt.get("_appended") and status in {"preview", "needs_input"}:  # the file has no module of the task: scan adds it, the written ones stay
        if status == "preview":
            return [_row("skillsrc", CASES, "OK", f".skillsrc валиден; модуля {receipt['_appended']} в нём нет — первый scan допишет его по проекту, записанные модули не тронет")]
        return [_row("skillsrc", CASES, "STOP", f"в .skillsrc нет модуля {receipt['_appended']}: " + _question_text(receipt.get("questions")),
                     answers_hint(Path(project), receipt.get("questions") or [], module), {"questions": receipt.get("questions")})]
    if module is None and (status == "conflict" or status == "needs_input" and not (Path(project) / ".skillsrc").is_file()) and module_choice(project):
        return []  # no question about a module (the first of the list) before the module is named: the module row says so
    if status == "error" and receipt.get("_fix") and NO_MODULE_ERRORS.issuperset(receipt.get("errors") or ["?"]):  # one stop, with or without a .skillsrc: no module of a supported stack
        return [_row("skillsrc", CASES, "STOP", str(receipt["_message"]), str(receipt["_fix"]), {"no_module": True})]
    if not (Path(project) / ".skillsrc").is_file():
        return [_row("skillsrc", CASES, "OK", ".skillsrc нет — первый scan создаст его по проекту")] if status in {"preview", "created"} else \
            [_row("skillsrc", CASES, "STOP", ".skillsrc не создаётся: " + (_question_text(receipt.get("questions")) if status == "needs_input"
                                                                         else f"{status} {receipt.get('errors') or receipt.get('questions')}"),
                  answers_hint(Path(project), receipt.get("questions") or [], module) if status == "needs_input" else _init_command(project, module))]
    if status in {"unchanged", "preview"}:
        return [_row("skillsrc", CASES, "OK", ".skillsrc валиден и совпадает с проектом")]
    proposal = receipt.get("proposal")
    if status == "needs_input" and isinstance(proposal, Mapping):
        diff = proposal.get("structural_diff")
        approval = {"approval_id": "ready-" + str(proposal["proposed_digest"]).removeprefix("sha256:")[:12],
                    "original_digest": proposal["original_digest"], "proposed_digest": proposal["proposed_digest"]}
        fix = ("сохраните approval в файл и подтвердите замену: " + _init_command(project, module)
               + ' --write --replacement-approval <файл approval> --immutable-evidence-dir <каталог для копии прежнего .skillsrc>')
        changed = {str(row.get("path")) for row in diff or [] if isinstance(row, Mapping)}
        before, after = _test_change(project)
        switch = any(path.endswith("/test/adapter_id") for path in changed) and (after or {}).get("adapter_id") == "maven:selected-symbols-v1"
        diff = {"paths": diff, "preserved": receipt.get("_preserved") or [], "test_before": before, "test_after": after}
        check_id, block = ("execution:skillsrc-switch", EXECUTION) if switch else ("skillsrc", CASES)
        message = ("в .skillsrc записан wrapper, которого нет в проекте; предлагается системный mvn" if switch
                   else ".skillsrc расходится с проектом; предлагается замена")
        return [_row(check_id, block, "WARN", message, fix, {"diff": diff, "approval": approval})]
    if status == "needs_input":
        # The scan takes an existing valid .skillsrc as it is; a discovery question only says detection is unsure.
        return [_row("skillsrc", CASES, "OK", ".skillsrc валиден; scan возьмёт его как есть (обнаружение по проекту не однозначно)",
                     None, {"questions": receipt.get("questions")})]
    if status == "conflict":
        return [_row("skillsrc", CASES, "STOP", f".skillsrc требует ответа ({status})", answers_hint(Path(project), receipt.get("questions") or [], module),
                     {"questions": receipt.get("questions")})]
    if receipt.get("_fix"):  # a foreign file — what is wrong in it (the key or the line) and the way out
        return [_row("skillsrc", CASES, "STOP", f".skillsrc невалиден: {receipt.get('_message')}", str(receipt["_fix"]))]
    return [_row("skillsrc", CASES, "STOP", f".skillsrc невалиден: {', '.join(map(str, receipt.get('errors') or [status]))}", _init_command(project, module) + " --write")]


def _test_change(project: Path) -> tuple[Mapping[str, Any] | None, Mapping[str, Any] | None]:
    """The ``test`` section of the first module now and as the project detection would write it (values for the diff)."""
    from tools.skillsrc_manifest import load_skillsrc, normalize_skillsrc  # lazy: a broken pack is a row of the plan, not a traceback

    try:
        existing = normalize_skillsrc(load_skillsrc(Path(project) / ".skillsrc"))["modules"]
        proposed = proposed_modules(project)
    except Exception:  # noqa: BLE001 - the diff values are a courtesy; the structural diff above is the binding part
        return None, None
    by_id = {str(module.get("id")): module for module in proposed}
    for module in existing:
        if str(module.get("id")) in by_id and module.get("test") != by_id[str(module.get("id"))].get("test"):
            return module.get("test"), by_id[str(module.get("id"))].get("test")
    return None, None


def _modules(project: Path, selected: str | None = None) -> list[dict[str, Any]]:
    from tools.skillsrc_manifest import load_skillsrc, normalize_skillsrc  # lazy: a broken pack is a row of the plan, not a traceback

    from tools.init_skillsrc import module_absent  # the init flow is read when a module is named, not at import

    path = Path(project) / ".skillsrc"
    if path.is_file():
        document = load_skillsrc(path)
        written = list(normalize_skillsrc(document)["modules"])
        if module_absent(document, selected):  # the module of the task the file lacks: the one scan adds
            from tools.module_ids import select  # read only for a module the file lacks

            chosen = select(proposed_modules(project, selected, known_only=True), str(selected))
            written += [chosen] if chosen is not None else []
        return written
    return proposed_modules(project, selected)


run_modules = _modules  # the modules of a run as ready and scan see them (public name for run_scan)


def proposed_modules(project: Path, selected: str | None = None, known_only: bool = False) -> list[dict[str, Any]]:
    """The modules the first scan would write into a missing .skillsrc; ``known_only``: none when ``selected`` is no module of the project."""
    from tools.discover_project import discover_project  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.init_skillsrc import compile_skillsrc, not_selected_defaults, omit_foreign_open  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.skillsrc_manifest import normalize_skillsrc  # lazy: a broken pack is a row of the plan, not a traceback

    root = Path(project).resolve()
    discovery = discover_project(root)
    if known_only and selected is not None:
        from tools.module_ids import select  # read only for a named module

        if select(discovery.get("modules", []), selected) is None:  # a name the project does not know: no question about the others, select_module says so
            return []
    discovery, _omitted = omit_foreign_open(discovery, selected)  # a module outside the task with a question is not written
    return list(normalize_skillsrc(compile_skillsrc(discovery, not_selected_defaults(discovery, selected)[0], root))["modules"])


def module_choice(project: Path, modules: Sequence[Mapping[str, Any]] | None = None) -> str | None:
    """«назовите модуль: --module <id>; модули: …» for a project of several modules when none is named (up to 12 ids), else None.  ``modules``: what ``.skillsrc`` holds, when the caller has read it."""
    from tools.discover_project import discover_project  # lazy: a broken pack is a row of the plan, not a traceback

    try:
        found = (modules if modules is not None else _modules(project)) if (Path(project) / ".skillsrc").is_file() else discover_project(Path(project).resolve())["modules"]
    except Exception:  # noqa: BLE001 - the other rows say what is wrong with the project
        return None
    ids = [str(item["id"]) for item in found]
    return f"назовите модуль: --module <id>; модули: {', '.join(ids[:12])}" + (f" …и ещё {len(ids) - 12}" if len(ids) > 12 else "") if len(ids) > 1 else None


SHARED_ROWS = {  # by stand.SHARED_DATA_DEFAULT: what a module without the key gets, and the key that says otherwise
    False: ("общая среда не отмечена (shared_data нет): кейсы пишутся как для среды, где других записей нет",
            "если кейсы проходят там, где есть чужие записи, — впишите в .skillsrc у модуля {id} \"shared_data\": true"),
    True: ("среда модуля считается общей (shared_data нет): кейсы создают записи с меткой прогона и удаляют их шагом «Уборка»",
           "если среда только ваша — впишите в .skillsrc у модуля {id} \"shared_data\": false"),
}


def check_shared_data(module: Mapping[str, Any]) -> dict[str, Any] | None:
    """One OK row for a module without ``shared_data`` (a module at a stand is shared and needs none): what the package takes and the key that says otherwise."""
    from tools.skillsrc_manifest import module_test_level  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.stand import SHARED_DATA_DEFAULT  # lazy: a broken pack is a row of the plan, not a traceback

    if "shared_data" in module or (module_test_level(module) or ("",))[0] == "stand":
        return None
    said, fix = SHARED_ROWS[SHARED_DATA_DEFAULT]
    return _row("data:shared", CASES, "OK", said, fix.format(id=module.get("id")))


def _docs_rels(root: Path, docs: Sequence[str]) -> list[str]:
    """The existing files of --docs inside the project, as paths from its root (the others are the docs rows' business).
    ``путь#Раздел`` is the file ``путь``; the heading is the docs row's business."""
    from tools.doc_sections import resolve_spec  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.output_guard import local_path_text  # lazy: a broken pack is a row of the plan, not a traceback

    rels = []
    for raw in docs:
        if not local_path_text(raw):  # the docs row has refused it
            continue
        candidate = Path(resolve_spec(root, raw)[0])
        path = (candidate if candidate.is_absolute() else root / candidate).resolve()
        if path.is_file() and path.is_relative_to(root):
            rels.append(path.relative_to(root).as_posix())
    return rels


def _no_autotest_said(module: Mapping[str, Any]) -> tuple[str, str] | None:
    """``(refusal, fix)`` for a module whose language the package writes no autotests in, or whose test folder is a Kotlin one."""
    from tools.discover_project import kotlin_tests  # imported where used, as the one below
    from tools.stack_catalog import NO_AUTOTEST_FIX, no_autotest_message  # imported where used: ready starts before its dependencies are known

    language = (module.get("stack") or {}).get("language") if isinstance(module.get("stack"), Mapping) else None
    said = no_autotest_message(language, language == "java" and kotlin_tests(dict(module)))
    return None if said is None else (said, NO_AUTOTEST_FIX)


def execution_facts(project: Path, module: Mapping[str, Any]) -> dict[str, Any]:
    """Whether the module can be built and tested by the package: ``{"ready", "reason", "fix"}`` (only reads)."""
    from tools.run_scan import printed_or  # lazy: a broken pack is a row of the plan, not a traceback

    root = Path(project).resolve()
    module_root = root / str(module.get("root") or ".")
    test = module.get("test") if isinstance(module.get("test"), Mapping) else None
    language = (module.get("stack") or {}).get("language") if isinstance(module.get("stack"), Mapping) else None
    problems: list[tuple[str, str]] = []
    if test is None:
        from tools.init_skillsrc import build_tool_missing  # lazy: a broken pack is a row of the plan, not a traceback

        # the reason init gave (no build tool), else the general one
        problems.append(build_tool_missing(module, root) or ("у модуля нет тестового адаптера в .skillsrc", _init_command(project, str(module.get("id") or "") or None)))
    else:
        adapter = str(test.get("adapter_id"))
        if adapter in {"maven-wrapper:selected-symbols-v1", "gradle-wrapper:selected-symbols-v1"}:
            wrapper = module_root / str(test.get("wrapper") or "")
            usable = wrapper.is_file() and (os.name == "nt" or os.access(wrapper, os.X_OK))
            if not usable:
                state = "не исполняемый" if wrapper.is_file() else "нет"
                if adapter.startswith("gradle"):
                    problems.append((f"{test.get('wrapper')}: {state}; системный gradle не поддерживается, нужен wrapper",
                                     "добавьте gradle wrapper (gradlew) в проект или сделайте его исполняемым (chmod +x gradlew); агент wrapper не создаёт"))
                elif shutil.which("mvn"):
                    problems.append((f"{test.get('wrapper')}: {state}, но системный mvn есть",
                                     "переключите .skillsrc на системный mvn (проверка execution:skillsrc-switch)"))
                else:
                    problems.append((f"{test.get('wrapper')}: {state}, системного mvn нет",
                                     "установите Maven (mvn в PATH) или добавьте mvnw в проект (chmod +x mvnw); агент его не создаёт"))
        elif adapter == "maven:selected-symbols-v1":
            from tools.project_inventory import InventoryError, system_maven_path  # lazy: a broken pack is a row of the plan, not a traceback

            try:
                system_maven_path(str(test.get("executable")))
            except (InventoryError, OSError) as error:
                problems.append((f"системный mvn недоступен: {error}", "установите Maven и добавьте mvn в PATH"))
        elif adapter == "pytest:selected-symbols-v1":
            interpreter = module_root / str(test.get("interpreter") or "")
            if not interpreter.is_file():
                problems.append((f"интерпретатор модуля {test.get('interpreter')} не найден",
                                 f"создайте окружение модуля: python -m venv {printed_or(module_root / '.venv', '<папка модуля>/.venv')} и установите его тестовые зависимости"))
    if language == "java" and not (os.environ.get("JAVA_HOME") or shutil.which("java")):
        problems.append(("JDK не найден (нет JAVA_HOME и java в PATH)", "установите JDK и задайте JAVA_HOME"))
    if not problems:
        return {"ready": True, "reason": None, "fix": None}
    return {"ready": False, "reason": "; ".join(reason for reason, _fix in problems), "fix": "; ".join(fix for _reason, fix in problems)}


def _self_review_scan(project: Path, docs: Sequence[str], profile: str, module: str | None, target: str | None = None, cases: str | None = None,
                      reference: str | None = None) -> str:
    """The full scan command of this very request plus the flag — an agent runs a fix verbatim (package python); every value
    through ``printed``."""
    from tools.run_pipeline import printed  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.run_scan import command_token  # lazy: a broken pack is a row of the plan, not a traceback

    parts = [f"{printed(sys.executable)} -m tools.run_pipeline scan --project {printed(project)}", *(f"--docs {printed(doc)}" for doc in docs),
             f"--profile {command_token(profile)}", *([f"--module {printed(module)}"] if module else []), *([f"--target {printed(target)}"] if target else []),
             *([f"--cases {printed(cases)}"] if cases else []), *([f"--reference {printed(reference)}"] if reference else []), "--accept-self-review"]
    return " ".join(parts)


def check_test_level(module: Mapping[str, Any]) -> dict[str, Any]:
    """The level of the module's autotests — declared (OK) or derived (WARN with the key to write); a module without tests has none."""
    from tools.skillsrc_manifest import level_derived_note, module_test_level  # lazy: a broken pack is a row of the plan, not a traceback

    found = module_test_level(module)
    if found is None:
        return _row("test:level", CASES, "OK", "у модуля нет блока test: уровня автотестов нет")
    if (module.get("paths") or {}).get("context") and not module.get("service_url_env"):  # before the derived «stand»: it needs the variable
        return _row("test:level", CASES, "WARN", f"у модуля {module.get('id')} есть paths.context, но нет service_url_env: {BUILD_FAILS_TO_CASES}",
                    f"если нужны автотесты против стенда — впишите в .skillsrc у модуля {module.get('id')} service_url_env: <ИМЯ> — переменную "
                    "окружения с адресом поднятого стенда")
    note = level_derived_note(module)
    if note is not None:
        return _row("test:level", CASES, "WARN", f"TEST_LEVEL_DERIVED: {note[0]}", note[1])
    return _row("test:level", CASES, "OK", f"уровень автотестов: {found[0]} (задан в .skillsrc)")


def check_openspec_base(project: Path, docs: Sequence[str], paths: Sequence[str] = (), cases: bool = False, excludes: Sequence[str] = (), state: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """An area a change of OpenSpec touches whose spec.md has no «### Requirement:» — the line scan warns with, before any model; a docs row says a document that does not read.
    A run of the change only (``paths`` — the inventory, ``excludes`` — paths.exclude of .skillsrc): the lines of its scope, its neighbours and what does not apply, as scan says them."""
    import hashlib  # lazy: a broken pack is a row of the plan, not a traceback

    from tools.build_context import RequirementConflict, openspec_applied, openspec_change_only, openspec_selected_changes, openspec_unmarked_areas, openspec_unnamed_baseline  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.openspec_scope import DISPUTED, NEIGHBOURS, PARTIAL, SCOPE  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.output_guard import OutputRefused, project_file  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.run_scan import UNMARKED_BASELINE, expand_docs  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.scan_rules import include_mode  # lazy: a broken pack is a row of the plan, not a traceback

    root = Path(project).resolve()
    try:
        files = list((state or {}).get("docs") or expand_docs(root, list(docs)))
    except Exception:  # noqa: BLE001 - the docs rows and the context row say what does not read
        return []
    named = _docs_rels(root, files)

    def read(rels: Sequence[str], **mark: bool) -> list[dict[str, Any]]:  # inside the project only, as check_size reads; no link on the way (project_file), as scan reads
        found = []
        for rel in rels:
            try:
                text = project_file(root, rel).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError, OutputRefused):
                continue
            found.append({"path": rel, "sha256": "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest(), "content": text, **mark})
        return found

    entries = [dict(row) for row in (state or {}).get("entries") or [] if str(row["path"]).startswith("openspec/")] if state and "entries" in state else read([rel for rel in named if rel.startswith("openspec/")])  # the documents the request was read into once
    rows = [_row("openspec:unmarked", CASES, "WARN", UNMARKED_BASELINE.format(area=area), "это не стоп; чтобы был регресс области, владелец базы размечает требования разделами `### Requirement:`")
            for area in openspec_unmarked_areas(entries)]
    base = openspec_change_only(named, list(paths), cases)
    if not base:
        return rows
    areas = [path for path in paths if openspec_unnamed_baseline(path, named) and path not in base and include_mode(path, excludes) != "full"]
    proposals = [path for name in sorted(openspec_selected_changes(named)) if (path := f"openspec/changes/{name}/proposal.md") in paths]
    try:
        _applied, lines = openspec_applied(entries + read(base, base=True) + read([*areas, *proposals], context=True))
    except RequirementConflict:  # the context row stops on it, as scan does
        return rows
    disputed = [line for line in lines if line.startswith(DISPUTED)]
    for head, row_id, level in ((SCOPE, "openspec:scope", "OK"), (NEIGHBOURS, "openspec:neighbours", "WARN"), (PARTIAL, "openspec:partial", "WARN")):
        rows += [_row(row_id, CASES, level, line, details={"disputed": disputed} if head == PARTIAL else None) for line in lines if line.startswith(head)]
    return rows


def check_size(project: Path, docs: Sequence[str], automation: bool, language: str | None = None, state: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """The numbers of the plain documents against what one review holds (``build_context.large_document``): a line, never a stop — the plan stops a run that cannot be reviewed."""
    from tools.build_context import large_document, say  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.doc_sections import resolve_spec  # lazy: a broken pack is a row of the plan, not a traceback

    root = Path(project).resolve()
    documents: dict[str, str] = {}
    named: dict[str, list[str]] = {}
    held = (state or {}).get("texts") or {}
    for raw in docs:
        for rel in _docs_rels(root, [raw]):
            if rel not in held:
                continue  # the docs row says it
            documents[rel] = held[rel]
            if heading := resolve_spec(root, raw)[1]:
                named.setdefault(rel, []).append(heading)
    try:
        found = large_document(root, documents, named, automation, language=language)
    except (OSError, ValueError):  # a foreign .skillsrc (SkillsrcError is a ValueError): the skillsrc row says what is wrong
        return []
    return [_row("docs:size", CASES, "WARN", say(found[1], found[2]))] if found else []


# ---- the stages of the plan -------------------------------------------------------------------------------------------------------------------------------


def select_module(modules: Sequence[Mapping[str, Any]], module_id: str | None) -> tuple[Mapping[str, Any] | None, str | None]:
    """The module of the request by the one selection of ``scan`` (``skillsrc_manifest.select_module``): ``(module, None)``, or ``(None, the code that refused)``."""
    from tools.skillsrc_manifest import SkillsrcError, select_module as selected  # lazy: a broken pack is a row of the plan, not a traceback

    try:
        return selected({"modules": list(modules)}, module_id), None
    except SkillsrcError as error:
        return None, error.code


def module_unknown(modules: Sequence[Mapping[str, Any]], module_id: str | None) -> tuple[str, str]:
    """``(text, fix)`` of ``MODULE_UNKNOWN`` — the one text of ``ready`` and ``scan``."""
    from tools.run_scan import printed_or  # lazy: a broken pack is a row of the plan, not a traceback

    known = ", ".join(f"{row['id']} (root {row.get('root')})" for row in modules)
    ids = [str(row["id"]) for row in modules]
    return (f"модуля {module_id} нет в .skillsrc: --module — id модуля или путь его папки; модули: {known}",
            f"--module {printed_or(ids[0], '<id>')}" if len(ids) == 1 else "--module <id>: " + " | ".join(ids))


def check_module(project: Path, module_id: str | None) -> tuple[dict[str, Any], Mapping[str, Any] | None]:
    held: list[dict[str, Any]] | None = None
    if module_id is None and (Path(project) / ".skillsrc").is_file():  # the file is read once for the question and for the choice
        try:
            held = _modules(project, None)
        except Exception:  # noqa: BLE001 - said below, by the choice itself
            held = None
    choice = module_choice(project, held) if module_id is None else None
    if choice:
        return verdict("module", "STOP", "MODULE_REQUIRED", choice, "повторите команду с --module <id> из этого списка"), None
    modules = held if held is not None else _modules(project, module_id)
    module, problem = select_module(modules, module_id)
    if module is None:
        if problem == "module_unknown" or (module_id is not None and modules):
            detail, fix = module_unknown(modules, module_id)
            return verdict("module", "STOP", "MODULE_UNKNOWN", detail, fix), None
        return _row("module", CASES, "STOP", "модулей нет" if not modules else f"модуль выбрать нельзя: {problem}", "укажите --module <ID> из списка"), None
    from tools.module_ids import legacy_warning  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.run_journal import module_path_problem  # lazy: a broken pack is a row of the plan, not a traceback

    problem = module_path_problem(Path(project).resolve(), module.get("root"))  # what create_attempt checks, before the scan meets it
    if problem is not None:
        return verdict("module", "STOP", "MODULE_ROOT_INVALID", f"модуль {module.get('id')}: {problem}",
                       "в .skillsrc у модуля root — путь его папки от корня проекта (папка есть, без «..» и ссылок); поправьте и повторите команду"), None
    legacy = legacy_warning(module, module_id)
    if legacy is not None:  # the old hex id works; the row says what to write instead
        return _row("module", CASES, "WARN", f"модуль {module.get('id')} ({module.get('root')}); {legacy}", legacy.split("пишите ", 1)[1]), module
    return _row("module", CASES, "OK", f"модуль {module.get('id')} ({module.get('root')})"), module


def _docs_id(error: BaseException, typed: Sequence[str]) -> str:
    """The row of a document the refusal names (its path is in the text), else ``docs``."""
    culprit = next((raw for raw in typed if raw.split("#", 1)[0] and raw.split("#", 1)[0] in str(error)), None)
    return f"docs:{culprit}" if culprit else "docs"


def _doc_rows(project: Path, typed: Sequence[str], entries: Sequence[Mapping[str, str]]) -> list[dict[str, Any]]:
    """The OK row of each document named: what it is and how large — from the entries the request was read into once."""
    from tools.doc_sections import resolve_spec  # lazy: a broken pack is a row of the plan, not a traceback

    root, rows = Path(project).resolve(), []
    held = {str(entry["path"]): entry for entry in entries}
    for raw in typed:
        spec, heading = resolve_spec(root, raw)
        candidate = Path(spec)
        path = (candidate if candidate.is_absolute() else root / candidate).resolve()
        if path.is_dir():
            rows.append(_row(f"docs:{raw}", CASES, "OK", f"{raw} — папка: scan берёт файлы OpenSpec под ней"))
            continue
        entry = held.get(path.relative_to(root).as_posix())
        if entry is None:
            continue
        size = path.stat().st_size
        rows.append(_row(f"docs:{raw}", CASES, "OK", f"{raw} — раздел, строки {entry.get('lines', '').replace('-', '–')} из {size} Б файла" if heading is not None and entry.get("lines")
                         else f"{raw} — {size} Б"))
    return rows


def request_verdicts(project: Path, typed: Sequence[str], cases: str | None, reference: str | None, state: dict[str, Any], request: Any) -> list[dict[str, Any]]:
    """The request as typed: a document (or the cases) is named, every value prints in a command, each document reads, the CSV of ``--cases`` is the file ``scan`` takes.
    The files are read once, into ``state`` (``docs``, ``entries``, ``texts``, ``cases``)."""
    from tools import run_scan  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.cases_import import CasesImportError  # lazy: a broken pack is a row of the plan, not a traceback

    rows: list[dict[str, Any]] = []
    if not typed and not cases:
        rows.append(verdict("docs", "STOP", "DOCS_REQUIRED", "не указан ни один документ требований", "добавьте --docs <путь внутри проекта>"))
    try:
        run_scan.scan_command(project, run_scan.scan_request(request))  # a value no shell takes as it is is no request: said before anything else
        state["docs"] = run_scan.expand_docs(project, list(typed))  # a folder is the files under it, as scan takes them
    except run_scan.HostStop as stop:
        state["halt"] = True
        return [*rows, stop_of(stop, "command")]
    if state["docs"]:
        try:
            state["entries"], _raw, state["texts"] = run_scan.docs_full(project, state["docs"])
            rows.extend(_doc_rows(project, typed, state["entries"]))
        except (run_scan.HostStop, ValueError, OSError) as error:
            state["docs_stop"] = True
            each = _each_document(project, typed) if state.get("full") and len(typed) > 1 else []
            rows.extend(each or [stop_of(error, _docs_id(error, typed))])
    if cases:
        try:
            rel, count, hidden, _pinned = state["cases"] = run_scan.check_cases(project, cases)
            rows.append(_row("cases", CASES, "OK", f"{rel}: кейсов {count} — scan --cases возьмёт их" + (f". {hidden}" if hidden else "")))
        except (run_scan.HostStop, CasesImportError) as refusal:
            state["cases"] = None
            rows.append(stop_of(refusal, "cases"))
    return rows


def _each_document(project: Path, typed: Sequence[str]) -> list[dict[str, Any]]:
    """``ready`` only: every document that does not read says so, not the first alone (``scan`` refuses by the first).  Empty when each reads alone — the fault is in the set (a file named
    whole and by section, several changes), and the one stop of the whole read says it."""
    from tools import run_scan  # lazy: a broken pack is a row of the plan, not a traceback

    rows: list[dict[str, Any]] = []
    failed = False
    for raw in typed:
        try:
            entries = run_scan.docs_full(project, run_scan.expand_docs(project, [raw]))[0]
            rows.extend(_doc_rows(project, [raw], entries))
        except (run_scan.HostStop, ValueError, OSError) as error:
            failed = True
            rows.append(stop_of(error, f"docs:{raw}"))
    return rows if failed else []


def preflight_verdicts(project: Path, state: dict[str, Any], cases_rel: str | None, reference: str | None) -> list[dict[str, Any]]:
    """The refusals of ``scan`` before a run is made: ``.skillsrc`` that cannot be read, the delta of the cases, the reference, the samples of style."""
    from tools import run_scan  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.skillsrc_manifest import SkillsrcError  # lazy: a broken pack is a row of the plan, not a traceback

    try:
        if state.get("docs_stop"):
            run_scan.preflight_skillsrc(project)  # the documents have their stop: the file of .skillsrc is still looked at
        else:
            run_scan.scan_preflight(project, state.get("docs") or None, cases_rel, reference)  # .skillsrc first, then the documents, the reference, the samples
    except SkillsrcError as error:
        return [stop_of(error, "skillsrc")]
    except run_scan.HostStop as stop:
        return [stop_of(stop, "skillsrc" if stop.code == "SKILLSRC_UNREADABLE" else "preflight")]
    return []


def early_document_verdicts(project: Path, state: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The first document the rules of the inventory leave out, judged on the file itself — before a module is chosen, so a tester who has a question to answer first hears of the document
    too (``ready`` only: ``scan`` meets the same stop at its inventory).  The two rules ``paths.include`` of the module lifts are the inventory's to decide."""
    from tools.project_inventory import task_document_problem  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.run_scan import task_doc_cause, task_doc_fix  # lazy: a broken pack is a row of the plan, not a traceback

    root, texts = Path(project).resolve(), state.get("texts") or {}
    for relative in _docs_rels(root, state.get("docs") or []):
        if relative not in texts:
            continue
        problem = task_document_problem(root, relative, skill_pack_root=_pack_root_in(root), contents=texts[relative].encode("utf-8"))
        if problem is None or any(f"правилом {rule}:" in problem for rule in ("output-directory-v1", "dependency-directory-v1")):
            continue
        return [verdict("docs:outside", "STOP", "TASK_DOC_OUTSIDE_CONTEXT", f"документ задачи {relative} не может войти в inventory: {problem} — модель его не получит",
                        task_doc_fix(relative, problem), cause=task_doc_cause(problem))]
    return []


def check_scan(project: Path, module: Mapping[str, Any], docs: Sequence[str] = (), cases_rel: str | None = None, state: Mapping[str, Any] | None = None) -> tuple[dict[str, Any], Mapping[str, Any] | None]:
    """``(the row, the inventory)`` of the module as ``scan`` builds it, with the task documents that lie outside the module (the root of a multi-module project); the row is a stop and
    the inventory None where the inventory cannot be made."""
    state = state if state is not None else {}
    state.setdefault("docs", list(docs))
    from tools import run_scan  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.fixes import fix_for  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.json_cli import error_code_prefix  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.project_inventory import InventoryError, build_inventory  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.scan_rules import exclusion_summary  # lazy: a broken pack is a row of the plan, not a traceback

    root = Path(project).resolve()
    module_root = (root / str(module.get("root") or ".")).resolve()
    started = time.monotonic()
    try:
        task_files = [] if state.get("docs_stop") else run_scan.outside_task_files(root, module_root, state.get("docs") or None, cases_rel)
        state["inventory_key"] = (str(module_root), tuple(sorted(map(str, task_files))))  # what ``scan`` compares before it takes this inventory as its own
        inventory = build_inventory(root, module_root, skill_pack_root=run_scan.scan_skill_pack_root(root), generated_roots=(root / ".pilot-runs",), proved_dependency_files=task_files)
    except run_scan.HostStop as stop:
        return stop_of(stop, "docs:outside"), None
    except (InventoryError, ValueError, OSError) as error:  # the stop scan makes on the same error
        if isinstance(error, ValueError) and error_code_prefix(str(error)):  # a refusal with its own code: the code and fix scan takes it by
            return stop_of(error, "scan"), None
        return verdict("scan", "STOP", "INVENTORY_INVALID", run_scan.inventory_invalid_detail(error), fix_for("INVENTORY_INVALID")), None
    seconds = round(time.monotonic() - started, 2)
    summary = exclusion_summary(inventory["exclusions"], module_root.relative_to(root).as_posix() or ".")
    details = {"files": len(inventory["files"]), "bytes": sum(int(item["size"]) for item in inventory["files"]), "seconds": seconds, "exclusion_summary": summary}
    message = f"скан: {details['files']} файлов, {details['bytes']} Б, {seconds} с; исключено {summary['total']}"
    if summary["suspicious"]:
        return _row("scan", CASES, "WARN", message + "; есть подозрительные исключения", summary["hint"], details), inventory
    return _row("scan", CASES, "OK", message, None, details), inventory


def check_context(project: Path, module: Mapping[str, Any], docs: Sequence[str], inventory: Mapping[str, Any], target: str | None = None, cases: str | None = None) -> dict[str, Any]:
    """The row of what will not go to the model and why — the stops of the task documents and of the context filter of ``scan``, the same functions."""
    from tools import run_scan  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.cases_scope import ScopeSourceError  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.project_inventory import ContextStop, skipped_summary  # lazy: a broken pack is a row of the plan, not a traceback

    root = Path(project).resolve()
    module_root = (root / str(module.get("root") or ".")).resolve()
    try:
        _kept, skipped, budget, templates = run_scan.context_preview(inventory, root, module_root, list(docs) or None, target, cases)
    except ContextStop as stop:
        return stop_of(stop, {"CONTEXT_FILE_TOO_LARGE": "context:too-large"}.get(stop.code, "context:" + stop.code.removeprefix("CONTEXT_").casefold().replace("_", "-")))
    except ScopeSourceError as error:  # scan stops on the same delta file
        return verdict("context:scope", "STOP", "SNAPSHOT_DOCS", str(error), run_scan.scope_fix(error))
    except run_scan.HostStop as stop:
        return stop_of(stop, {"TASK_DOC_OUTSIDE_CONTEXT": "docs:outside", "SOURCE_TARGET_INVALID": "context:target", "OPENSPEC_SOURCE_CONFLICT": "context:openspec"}.get(stop.code, "context:selection"))
    summary = skipped_summary(skipped)
    reasons = ", ".join(f"{code} {value['files']} ({value['bytes']} Б)" for code, value in summary["by_reason"].items())
    message = (f"модели не пойдут {summary['files']} файлов, {summary['bytes']} Б: {reasons}" if summary["files"] else "в контекст модели идёт всё отобранное")
    if templates["paths"]:
        shown = ", ".join(templates["paths"][:5]) + (f" и ещё {len(templates['paths']) - 5}" if len(templates["paths"]) > 5 else "")
        message += f"; из кода --target подтянуты шаблоны: {len(templates['paths'])} файлов, {templates['bytes']} Б ({shown}) — код называет их по имени"
    if (lost := templates["unfound"]) is not None:
        return _row("context:selection", CASES, "WARN", f"{message}; код называет шаблоны ({', '.join(lost['suffixes'])}), но файл не найден по имени: таких файлов вне --target: {lost['files']} ({lost['bytes']} Б)",
                    "расширьте --target до общего родителя (например --target src/main): так шаблоны войдут целиком", summary)
    return _row("context:selection", CASES, "OK", message + f"; пачка {budget} Б", None, summary)


def lowering(project: Path, module: Mapping[str, Any], inventory: Mapping[str, Any] | None = None) -> list[dict[str, str]]:
    """Why a run asked for ``local-pilot-v1`` goes as ``cases-only-v1``: ``[{"id", "message", "fix"}]`` — the module has tests only and no address of the stand, the build is not
    ready, the files the baseline cannot bind.  One text each, in ``ready`` and in the ``execution_skipped`` of ``scan``."""
    from tools import run_scan  # lazy: a broken pack is a row of the plan, not a traceback

    found: list[dict[str, str]] = []
    if (module.get("paths") or {}).get("context") and not module.get("service_url_env"):  # the tests call an application the package does not start
        found.append({"id": "test:level", "message": f"у модуля {module.get('id')} есть paths.context, но нет service_url_env: {BUILD_FAILS_TO_CASES}",
                      "fix": f"если нужны автотесты против стенда — впишите в .skillsrc у модуля {module.get('id')} service_url_env: <ИМЯ> — переменную "
                             "окружения с адресом поднятого стенда"})
        return found
    facts = execution_facts(project, module)
    if not facts["ready"]:
        return [{"id": "execution:build", "message": f"сборка не готова: {facts['reason']}; без неё {BUILD_FAILS_TO_CASES}", "fix": str(facts["fix"])}]
    return [{"id": f"execution:baseline:{blocker['file']}", "message": f"{blocker['file']}: {blocker['reason']}; {BUILD_FAILS_TO_CASES}", "fix": blocker["fix"]}
            for blocker in run_scan.scan_baseline_blockers(project, module)]


def mode_stop(module: Mapping[str, Any]) -> tuple[str, str, str] | None:
    """``(code, text, fix)`` of the request a module cannot be run in at all — documents only, a language with no autotests: refused, not lowered."""
    if (module.get("stack") or {}).get("language") == "documents":
        return "NO_BUILD_MODULE", NO_BUILD_MODULE_TEXT, NO_BUILD_MODULE_FIX
    said = _no_autotest_said(module)
    return None if said is None else ("NO_AUTOTEST_LANGUAGE", said[0], said[1])


def mode_verdicts(project: Path, module: Mapping[str, Any], profile: str, requested: str, inventory: Mapping[str, Any] | None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The mode the run goes in: ``{"profile", "requested", "skipped": {reason, fix} | None, "stopped"}`` and the rows that say why it is not the one asked for."""
    mode: dict[str, Any] = {"profile": profile, "requested": requested, "skipped": None, "stopped": False}
    if profile != PROFILE_LOCAL_PILOT:
        return [], mode
    if (stop := mode_stop(module)) is not None:
        mode["stopped"] = True
        return [verdict("execution:build", "STOP", *stop)], mode
    found = lowering(project, module, inventory)
    if not found:
        return [_row("execution:build", EXECUTION, "OK", "сборка и тесты модуля готовы")], mode
    mode.update(profile=PROFILE_CASES_ONLY, skipped={"reason": "; ".join(row["message"] for row in found), "fix": "; ".join(row["fix"] for row in found)})
    return [_row(row["id"], EXECUTION, "WARN", row["message"], row["fix"]) for row in found if row["id"] != "test:level"], mode  # the row of the level said it already


def notes_of(project: Path, typed: Sequence[str], profile: str, module_id: str | None, target: str | None, cases: str | None, reference: str | None,
             selected: Mapping[str, Any] | None, mode: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The reference rows of a request that nothing stops (level OK, never a warning): the shared data, the freeze of the files after ``scan``, the review in a fresh context."""
    from tools.stages import stops_on_drift  # lazy: a broken pack is a row of the plan, not a traceback

    rows = []
    if selected is not None and (shared := check_shared_data(selected)) is not None:
        rows.append(shared)
    if profile == PROFILE_LOCAL_PILOT and stops_on_drift(mode["profile"]):
        freeze = ("после scan не меняйте файлы проекта и .skillsrc до finish или ingest: иначе materialize закроет прогон, "
                  "а ingest остановится на дрейфе; вернуть файлы или начать новый scan")
    else:  # PT2: the cases-only profile has no execution
        freeze = ("после scan не меняйте файлы проекта и .skillsrc до finish: прогон идёт по снимку на момент scan, а изменённый файл "
                  "контекста остановит шаг; чтобы учесть изменения, начните новый scan")
    rows.append(_row("run:freeze", CASES, "OK", freeze))
    from tools.skillsrc_manifest import skillsrc_review_self  # lazy: a broken pack is a row of the plan, not a traceback

    if skillsrc_review_self(project):  # the project has answered once, in .skillsrc
        rows.append(_row("review:isolation", CASES, "OK", "в .skillsrc review.self: true — ревью в той же сессии принимается с пометкой SELF, "
                         "вопрос не задаётся (свежий контекст всё равно лучше)"))
    else:
        rows.append(_row("review:isolation", CASES, "OK", "ревьюер кейсов нужен в свежем контексте (отдельный субагент или вызов без истории генерации); если программа с моделью так не умеет — "
                         "спросите человека о прогоне с пометкой SELF; команду scan с флагом SELF (details.self_review_scan) — только после его «да»",
                         None, {"self_review_scan": _self_review_scan(project, typed, profile, module_id, target, cases, reference)}))
    return rows


def request_of(project: Path, typed: Sequence[str], profile: str | None, module: str | None, target: str | None, cases: str | None, reference: str | None) -> Any:
    """The request as the namespace of the flags of ``scan`` (``run_scan._scan_request`` reads it)."""
    return types.SimpleNamespace(project=str(project), docs=list(typed), profile=profile or PROFILE_LOCAL_PILOT, module=module, target=target, cases=cases, reference=reference)


def build_plan(project: Path, docs: Sequence[str], *, profile: str | None = None, module: str | None = None, target: str | None = None,
               cases: str | None = None, reference: str | None = None, full: bool = True) -> dict[str, Any]:
    """The plan of ``scan`` for a request — only reads (nothing is written, no process is started).  ``full``: also what ``ready`` alone stops on (the questions of ``.skillsrc``,
    its drift from the project); ``scan`` leaves them to its own questions.

    Returns ``verdicts`` (rows with ``id``, ``block``, ``level``, ``message``, ``fix``; a stop with a ``code`` is a refusal of ``scan``), ``notes`` (reference rows), ``profile`` (of
    the request, as the package can do it), ``mode`` (what the run goes in), ``docs`` (the files of ``--docs``), ``cases`` (what ``check_cases`` gave), ``inventory``, ``module``."""
    from tools import execution_gate, run_scan  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.json_cli import error_code_prefix  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.project_inventory import InventoryError  # lazy: a broken pack is a row of the plan, not a traceback
    from tools.run_store import CLOSURE_CACHE  # lazy: a broken pack is a row of the plan, not a traceback

    project = Path(project).resolve()
    requested = profile or execution_gate.default_profile()  # what this package can do
    effective, refused = execution_gate.resolve_profile(profile or None)  # "" is no profile; a refused profile runs as cases-only: no execution rows
    plan: dict[str, Any] = {"verdicts": [], "notes": [], "profile": effective, "requested_profile": requested, "typed": list(docs), "docs": list(docs), "cases": None,
                            "inventory": None, "inventory_key": None, "module": None, "paths": [], "excludes": (), "halt": None,
                            "mode": {"profile": effective, "requested": requested, "skipped": None, "stopped": False}}
    out: list[dict[str, Any]] = plan["verdicts"]
    if missing := run_scan.project_not_found(project):  # one row, not the stops of docs, .skillsrc and module the absent folder would give
        plan["halt"] = "project"
        out.append(stop_of(missing, "project"))
        return plan
    token = CLOSURE_CACHE.set({}) if CLOSURE_CACHE.get() is None else None  # the files of the request are read once for the stages that follow
    try:
        if refused:
            out.append(verdict("profile", "STOP", "PROFILE_NOT_IN_PACKAGE", refused, _fix("PROFILE_NOT_IN_PACKAGE")))
        from tools.run_store import run_root_is_unsafe  # lazy: a broken pack is a row of the plan, not a traceback

        if run_root_is_unsafe(project):
            out.append(verdict("run_root", "STOP", "RUN_ROOT_UNSAFE", ".pilot-runs в проекте — ссылка (junction или симлинк): прогоны по ссылкам не пишутся", _fix("RUN_ROOT_UNSAFE")))
        state: dict[str, Any] = {"docs": list(docs), "full": full}
        request = request_of(project, docs, requested, module, target, cases, reference)
        out.extend(request_verdicts(project, docs, cases, reference, state, request))
        plan["docs"], plan["cases"] = state.get("docs", list(docs)), state.get("cases")
        if state.get("halt"):
            plan["halt"] = "command"
            return plan
        cases_rel = plan["cases"][0] if plan["cases"] else None
        out.extend(preflight_verdicts(project, state, cases_rel, reference))
        skillsrc_stopped = any(row["level"] == "STOP" and row["id"] == "skillsrc" for row in out)
        if full and not state.get("docs_stop"):
            out.extend(early_document_verdicts(project, state))
        if full and not skillsrc_stopped:
            try:
                out.extend(check_skillsrc(project, module))
            except Exception as error:  # noqa: BLE001 - a broken .skillsrc is the STOP row of the plan, not a traceback
                out.append(_row("skillsrc", CASES, "STOP", f"{type(error).__name__}: {error}", _init_command(project, module)))
        no_module = any(row["id"] == "skillsrc" and (row.get("details") or {}).get("no_module") for row in out)  # the skillsrc row said it; no second stop
        if skillsrc_stopped or no_module:
            return plan
        try:
            module_row, selected = check_module(project, module)
        except Exception as error:  # noqa: BLE001 - a module that cannot be chosen is the STOP row of the plan, not a traceback
            said = "модуль назвать нельзя, пока нет ответа на вопрос строки skillsrc" if type(error).__name__ == "NeedsInput" else f".skillsrc не читается: {type(error).__name__}: {error}"
            module_row, selected = _row("module", CASES, "STOP", said, _init_command(project, module)), None
        out.append(module_row)
        plan["module"] = selected
        if selected is None:
            return plan
        if execution_gate.execution_available():  # the level is a fact of mode B; the cases-only delivery has no autotests to run
            out.append(check_test_level(selected))
        inventory = None
        try:
            row, inventory = check_scan(project, selected, state.get("docs") or (), cases_rel, state)
            out.append(row)
            plan["inventory"], plan["inventory_key"] = inventory, state.get("inventory_key")
            if inventory is not None:
                plan["paths"] = [str(item["project_path"]) for item in inventory.get("files", [])]
                from tools.project_inventory import skillsrc_exclude  # lazy: a broken pack is a row of the plan, not a traceback

                if full:  # the scope of a change (the openspec baseline row) is a row of ready
                    plan["excludes"] = skillsrc_exclude(project, (project / str(selected.get("root") or ".")).resolve())
                if not state.get("docs_stop"):
                    out.append(check_context(project, selected, state.get("docs") or [], inventory, target, cases_rel))
        except (InventoryError, ValueError, OSError) as error:  # the stop scan makes on the same error
            if any(row["level"] == "STOP" and row["id"].startswith("docs") for row in out):
                pass  # the document has its stop: not said twice
            elif isinstance(error, ValueError) and error_code_prefix(str(error)):  # a refusal with its own code: the code and fix scan takes it by
                out.append(stop_of(error, "scan"))
            else:
                out.append(verdict("scan", "STOP", "INVENTORY_INVALID", run_scan.inventory_invalid_detail(error), _fix("INVENTORY_INVALID")))
        except Exception as error:  # noqa: BLE001 - whatever stops the first scan is the STOP row of the plan, not a traceback
            out.append(_row("scan", CASES, "STOP", f"скан не прошёл: {type(error).__name__}: {error}", "исправьте причину и повторите команду"))
        rows, plan["mode"] = mode_verdicts(project, selected, effective, requested, inventory)
        out.extend(rows)
        if full and not any(row["id"] == "context:openspec" and row["level"] == "STOP" for row in out):  # a row of ready; beside the stop of a MODIFIED the warning only confuses
            out.extend(check_openspec_base(project, list(docs), plan["paths"], bool(cases), plan["excludes"], state))
        language = (selected.get("stack") or {}).get("language") if isinstance(selected.get("stack"), Mapping) else None
        out.extend(check_size(project, list(docs), plan["mode"]["profile"] == PROFILE_LOCAL_PILOT and not plan["mode"]["stopped"], language, state))
        plan["notes"] = notes_of(project, docs, effective, module, target, cases, reference, selected, plan["mode"])
        said: set[tuple[str, str]] = set()  # a stop the early look at the document and the inventory both make is said once
        for row in list(out):
            if row["level"] == "STOP" and row.get("code") and (row["id"], row["code"]) in said:
                out.remove(row)
            elif row["level"] == "STOP" and row.get("code"):
                said.add((row["id"], row["code"]))
    finally:
        if token is not None:
            CLOSURE_CACHE.reset(token)
    return plan


def _fix(code: str) -> str | None:
    from tools.fixes import fix_for  # lazy: a broken pack is a row of the plan, not a traceback

    return fix_for(code)


def refusals(plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The stops of the plan that ``scan`` refuses with, in the order of the plan."""
    return [row for row in plan["verdicts"] if row["level"] == "STOP" and row.get("code")]


def refusal_payload(row: Mapping[str, Any]) -> dict[str, Any]:
    """The answer of ``scan`` to a stop of the plan (before a run is made)."""
    return {"status": "error", "stage": "scan", "reason": row["code"], "code": row["code"], "detail": row["detail"], "message": row["detail"], **({"fix": row["fix"]} if row.get("fix") else {}),
            **({"cause": row["cause"]} if row.get("cause") else {})}


def plan_note_rows(plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The reference rows of the plan as ``scan`` prints them (``plan_notes``): ``id``, ``message`` and the ``fix`` when there is one."""
    return [{key: row[key] for key in ("id", "message", "fix") if row.get(key)} for row in plan["notes"]]
