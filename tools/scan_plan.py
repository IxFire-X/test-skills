"""The plan of ``scan``: what ``scan`` would do with a request, worked out before anything is written — the one place that says what stops it.

``build_plan`` only reads.  It goes through the stages of ``scan`` in its order (the request, ``.skillsrc``, the module, the inventory, the documents, the context,
the mode of the run) and returns the verdicts: each a stop or a warning with its code, text and fix.  ``scan`` refuses by the first stop that has a code, before a
run or a file of the project is made; ``ready`` prints the same verdicts as rows, beside the rows of the machine and the build that are its own.  A stop that is new
is written once, in a stage here: ``ready`` and ``scan`` take it from the plan.

The parts of the package are imported at the top, as in any module of it.  A package that does not hold together fails here, at the import: ``ready`` imports this module and
builds the plan inside one ``try`` and says the fault as its one row ``plan`` (an error of the package, not of the project); ``scan`` has no such guard, it is the package itself.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys
import time
import types
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Sequence

from tools import (
    build_context,
    cases_import,
    cases_scope,
    change_check,
    discover_project,
    doc_pictures,
    doc_sections,
    execution_gate,
    fixes,
    init_skillsrc,
    json_cli,
    module_ids,
    named_docs,
    openspec_scope,
    output_guard,
    project_inventory,
    run_journal,
    run_scan,
    run_store,
    scan_rules,
    skillsrc_manifest,
    stack_catalog,
    stages,
    stand,
)
from tools.names import PROFILE_CASES_ONLY, PROFILE_LOCAL_PILOT
from tools.module_ids import module_said as _id, module_unknown
from tools.secret_rules import quoted_line_rule, shown_word
from tools.skillsrc_manifest import legacy_yaml_keys, older_yaml_stop

PACK = Path(__file__).resolve().parents[1]
CASES, EXECUTION = "cases", "execution"
BUILD_FAILS_TO_CASES = "прогон пойдёт в режиме «Только кейсы»"
NO_BUILD_MODULE_TEXT = "в проекте только документы, сборки и тестов нет: режим «Кейсы и автотесты» недоступен"
NO_BUILD_MODULE_FIX = "повтори команду с --profile cases-only — кейсы по документам без автотестов"
# the same refusal where ``.skillsrc`` says documents only and the project has got a build since: who wrote the record decides what is said of it
OUTDATED_TEXT = ("в .skillsrc у модуля {module} записано «только документы»: пакет записал это, когда сборки в проекте не было, а теперь она есть (модули: {found}); "
                 "режим «Кейсы и автотесты» ждёт новый .skillsrc")
BY_HAND_TEXT = "в .skillsrc у модуля {module} записано «только документы» (записано не пакетом), а в проекте есть сборка (модули: {found}): пакет эту запись сам не меняет"
NEW_SKILLSRC_FIX = ("составь новый .skillsrc: {command} — ответь на его вопросы, пакет покажет замену и спросит подтверждение; нужны только кейсы — повтори команду "
                    "с --profile cases-only")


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
    human = fixes.human_for(code, cause) if level == "STOP" else None
    said = detail if code in detail else f"{code}: {detail}"
    human = human and human.removesuffix(f" ({code})")  # the detail beside it says the code
    row = _row(check_id, block, level, f"{human} ({said})" if human else said, fix, details)
    row.update(code=code, detail=detail, cause=cause)
    return row


def stop_of(error: BaseException, check_id: str, *, block: str = CASES) -> dict[str, Any]:
    """The stop a refusal of ``scan`` is: ``HostStop``, ``CasesImportError``, ``SkillsrcError``, ``ContextStop``, or a ``ValueError`` that begins with its code (``CODE: text; fix: …``)."""
    cause = str(getattr(error, "cause", "") or "")
    if hasattr(error, "code") and not isinstance(error, OSError):
        code = str(error.code)
        detail = str(getattr(error, "detail", None) or error)
        fix = getattr(error, "fix", None) or fixes.fix_for(code, cause)
        row = verdict(check_id, "STOP", code, detail.split("; fix: ")[0], fix, block=block, cause=cause)
        if rule := getattr(error, "rule", ""):  # the rule of secrets, a field of the answer (its words do not name it)
            row["rule"] = rule
        return row
    if isinstance(error, ValueError) and json_cli.error_code_prefix(str(error)):
        fields = json_cli.error_fields(error)
        code = fields["code"]
        return verdict(check_id, "STOP", code, fields["message"].split("; fix: ")[0].removeprefix(f"{code}: "), fields.get("fix"), block=block, cause=cause)
    raise error


# ---- the checks the stages call: .skillsrc (its keys, questions and drift), the modules of the project, the facts of the build, the test level, the base of OpenSpec, the size ----


def _pack_root_in(root: Path) -> Path | None:
    """The folder of the package when it lies inside the project (the inventory leaves it out), else None."""
    try:
        return PACK if PACK.resolve().is_relative_to(root) else None
    except ValueError:
        return None


def _init_command(project: Path, module: str | None = None, autotests: bool = True, code: str | None = None) -> str:
    """The command that writes ``.skillsrc``; a module the rules read as a secret is left out of it (the command then names no module: the person adds the one the file holds)."""
    named = module if module and quoted_line_rule("", module) is None else None
    return (f"{run_scan.printed(sys.executable)} -m tools.init_skillsrc --project {run_scan.printed(project)}" + (f" --module {run_scan.printed(named)}" if named else "")
            + init_skillsrc.request_words(autotests, code))


def _question_text(questions: Any) -> str:
    """The first question of the discovery the package cannot answer itself, in the words of the tester (the raw questions stay in ``details``/``fix``)."""
    first = next((item for item in questions or [] if isinstance(item, Mapping)), {})
    field = str(first.get("field", "?"))
    if field.endswith(".paths.source"):
        folders = [shown_word(item.get("id"), "папка кода") for item in first.get("options") or [] if isinstance(item, Mapping) and item.get("id") != "provide-source-root"]
        named = f" Папки с кодом в модуле: {', '.join(folders)} — назовите нужные через запятую." if folders else ""
        return f"пакет не нашёл, где лежит исходный код модуля {shown_word(field.removeprefix('modules.').removesuffix('.paths.source'), '.skillsrc: id модуля')}. Скажите агенту папку исходников (от корня модуля).{named}"
    if not field.endswith(".test.framework"):
        return f"пакет не смог сам определить настройку проекта ({shown_word(field, '.skillsrc: поле вопроса')}). Скажите агенту, что указать."
    options = ", ".join(str(item.get("id")) for item in first.get("options") or [] if isinstance(item, Mapping))
    return f"пакет не смог сам выбрать, чем запускать тесты модуля {shown_word(field.removeprefix('modules.').removesuffix('.test.framework'), '.skillsrc: id модуля')}. Скажите агенту вариант из списка: {options}."\
        + (" Если JUnit 5 в модуле нет, скажите «Только кейсы»: автотесты пакет пишет только на JUnit 5." if options == "junit5" else "")


def check_skillsrc(project: Path, module: str | None = None, autotests: bool = True, code: str | None = None, seen: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """Validity of .skillsrc and its drift from the project, through the existing init flow (no write).  *seen* — the look at the project the caller has."""
    builds: list[tuple[str, list[tuple[str, str]]]] = []
    taken: list[tuple[str, str]] = []
    offered: list[tuple[str, list[str]]] = []
    noted: list[tuple[str, str]] = []
    rows = _skillsrc_rows(project, module, autotests, code, builds, taken, offered, noted, seen)
    return (rows + [_row("skillsrc:note", CASES, level, text) for level, text in noted] + [_code_folder_row(name, folder) for name, folder in taken] + [_module_folders_row(name, folders) for name, folders in offered]
            + [_build_tool_row(name, files) for name, files in builds])


def preview_notes(receipt: Mapping[str, Any], autotests: bool = True) -> list[tuple[str, str]]:
    """``(level, words)`` of what the init of ``.skillsrc`` notes beside its receipt, without its codes: an open run the write would stop is a warning.  Left out: the record of a
    runner taken for a module outside the task, the build files the ``build:samples`` row says already, and, for cases only, the level of autotests."""
    found = []
    for note in map(str, receipt.get("warnings") or []):
        if note.endswith(init_skillsrc.NOT_SELECTED_EVIDENCE) or discover_project.SAMPLE_BUILD in note or (not autotests and note.startswith("TEST_LEVEL_")):
            continue
        found.append(("WARN" if note.startswith("OPEN_RUN:") else "OK", shown_word(_NOTE_CODE.sub("", note), ".skillsrc: заметка о записи")))
    return found


_NOTE_CODE = re.compile(r"^[A-Z][A-Z_]+: ")


def _module_folders_row(module: str, folders: Sequence[str]) -> dict[str, Any]:
    """A module of tests with folders of its own beside them: whether the application is there is the person's word, and the answer for it is said."""
    name, said = shown_word(module, ".skillsrc: id модуля"), [shown_word(folder, "папка кода") for folder in folders]
    return _row("skillsrc:module-folders", CASES, "WARN", f"Если приложение лежит в самом модуле {name} (папки с кодом: {', '.join(said)}), ответьте вместо этого "
                f"{{\"module:{name}:paths.source\": \"{','.join(said)}\"}}.")


def _code_folder_row(module: str, folder: str) -> dict[str, Any]:
    """The one folder of code a module has, taken without a question: the person is told which."""
    whose = "Код проекта" if module == "root" else f"Код модуля {shown_word(module, '.skillsrc: id модуля')}"
    return _row("skillsrc:code-folder", CASES, "OK", f"{whose}: папка {shown_word(folder, 'папка кода')} — других папок с кодом в нём нет.")


def _build_tool_row(module: str, files: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """A run of cases only is not asked which of two build tools of a module works: the person is told there are two."""
    named = sorted(files, key=lambda item: (item[0] != "maven", item))
    said = ", и ".join(f"{dict(maven='Maven', gradle='Gradle').get(tool, tool)} ({shown_word(path, 'файл сборки')})" for tool, path in named)
    where = "" if module == "root" else f"модуль {shown_word(module, '.skillsrc: id модуля')}: "
    return _row("skillsrc:build-tool", EXECUTION, "OK", f"Сборщик: {where}в проекте есть и {said}. Для кейсов это неважно — не спрашиваю. Для автотестов уточнить, какой из них рабочий.")


def _skillsrc_rows(project: Path, module: str | None, autotests: bool, code: str | None, builds: list[tuple[str, list[tuple[str, str]]]], taken: list[tuple[str, str]],
                   offered: list[tuple[str, list[str]]], noted: list[tuple[str, str]], seen: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    unreadable = skillsrc_manifest.skillsrc_file_problem(Path(project) / ".skillsrc")  # the scan's SKILLSRC_UNREADABLE, seen here first
    if unreadable is not None:
        return [_row("skillsrc", CASES, "STOP", f"SKILLSRC_UNREADABLE: {unreadable}", fixes.fix_for("SKILLSRC_UNREADABLE"))]
    try:
        commented = skillsrc_manifest.json_with_comments((Path(project) / ".skillsrc").read_bytes().decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError):
        commented = False
    if commented:  # said as it is, before the file is taken for anything else
        return [_row("skillsrc", CASES, "STOP", skillsrc_manifest.COMMENTS_MESSAGE, skillsrc_manifest.COMMENTS_FIX)]
    legacy = legacy_yaml_keys(project)
    if legacy is not None:
        return [_row("skillsrc", CASES, "STOP", *older_yaml_stop(legacy, _init_command(project, module, autotests, code)))]
    receipt = init_skillsrc.ensure_skillsrc(Path(project), {}, write=False, selected_module=module, autotests=autotests, code=code, seen=seen)
    builds.extend(receipt.get("_builds") or [])
    taken.extend(receipt.get("_taken") or [])
    offered.extend(receipt.get("_offered") or [])
    status = receipt.get("status")
    if status == "preview":  # nothing is written yet: what the write would say is heard before it, not after
        noted.extend(preview_notes(receipt, autotests))
    if receipt.get("_appended") and status in {"preview", "needs_input"}:  # the file has no module of the task: scan adds it, the written ones stay
        if status == "preview":
            return [_row("skillsrc", CASES, "OK", f".skillsrc валиден; модуля {shown_word(receipt['_appended'], '--module')} в нём нет — первый scan допишет его по проекту, записанные модули не тронет")]
        return [_row("skillsrc", CASES, "STOP", f"в .skillsrc нет модуля {shown_word(receipt['_appended'], '--module')}: " + _question_text(receipt.get("questions")),
                     init_skillsrc.answers_hint(Path(project), receipt.get("questions") or [], module, autotests, code), {"questions": receipt.get("questions")})]
    if (completed := receipt.get("_completed")) and status in {"preview", "needs_input"}:  # written for cases only: the first scan with autotests adds what they need
        name = shown_word(completed, ".skillsrc: id модуля")
        if status == "preview":
            return [_row("skillsrc", CASES, "OK", f".skillsrc валиден; настройки автотестов модуля {name} первый scan допишет, остальное не тронет")]
        return [_row("skillsrc", CASES, "STOP", f"в .skillsrc нет настроек автотестов модуля {name}: " + _question_text(receipt.get("questions")),
                     init_skillsrc.answers_hint(Path(project), receipt.get("questions") or [], module, autotests, code), {"questions": receipt.get("questions")})]
    if module is None and (status == "conflict" or status == "needs_input" and not (Path(project) / ".skillsrc").is_file()) and module_choice(project):
        return []  # no question about a module (the first of the list) before the module is named: the module row says so
    if status == "error" and receipt.get("_fix") and stack_catalog.NO_MODULE_ERRORS.issuperset(receipt.get("errors") or ["?"]):  # one stop, with or without a .skillsrc: no module of a supported stack
        return [verdict("skillsrc", "STOP", "NO_SUPPORTED_MODULE", str(receipt["_message"]), str(receipt["_fix"]), details={"no_module": True})]
    if receipt.get("_unread"):  # a build file of the task does not read: there is nothing to write by; a file that is there is taken by the scan as it is
        if (Path(project) / ".skillsrc").is_file():
            return [_row("skillsrc", CASES, "WARN", f".skillsrc валиден, scan возьмёт его как есть; {receipt['_message']}", str(receipt["_fix"]))]
        return [_row("skillsrc", CASES, "STOP", f".skillsrc не создаётся: {receipt['_message']}", str(receipt["_fix"]), {"no_module": True})]
    if not (Path(project) / ".skillsrc").is_file():
        return [_row("skillsrc", CASES, "OK", ".skillsrc нет — первый scan создаст его по проекту")] if status in {"preview", "created"} else \
            [_row("skillsrc", CASES, "STOP", ".skillsrc не создаётся: " + (_question_text(receipt.get("questions")) if status == "needs_input"
                                                                         else f"{status} {shown_word(receipt.get('errors') or receipt.get('questions'), '.skillsrc: вопросы разбора')}"),
                  init_skillsrc.answers_hint(Path(project), receipt.get("questions") or [], module, autotests, code) if status == "needs_input" else _init_command(project, module, autotests, code))]
    if status in {"unchanged", "preview"}:
        return [_row("skillsrc", CASES, "OK", ".skillsrc валиден и совпадает с проектом")]
    proposal = receipt.get("proposal")
    if status == "needs_input" and isinstance(proposal, Mapping):
        diff = proposal.get("structural_diff")
        approval = {"approval_id": "ready-" + str(proposal["proposed_digest"]).removeprefix("sha256:")[:12],
                    "original_digest": proposal["original_digest"], "proposed_digest": proposal["proposed_digest"]}
        fix = ("сохраните approval в файл и подтвердите замену: " + _init_command(project, module, autotests, code)
               + ' --write --replacement-approval <файл approval> --immutable-evidence-dir <каталог для копии прежнего .skillsrc>')
        changed = {str(row.get("path")) for row in diff or [] if isinstance(row, Mapping)}
        before, after = _test_change(project)
        switch = any(path.endswith("/test/adapter_id") for path in changed) and (after or {}).get("adapter_id") == "maven:selected-symbols-v1"
        diff = {"paths": diff, "preserved": receipt.get("_preserved") or [], "test_before": before, "test_after": after}
        check_id, block = ("execution:skillsrc-switch", EXECUTION) if switch else ("skillsrc", CASES)
        message = ("в .skillsrc записан wrapper, которого нет в проекте; предлагается системный mvn" if switch
                   else ".skillsrc расходится с проектом; предлагается замена")
        if gone := receipt.get("_gone"):
            message += "; замена уберёт из файла то, чьей папки в проекте нет: " + ", ".join(shown_word(name, ".skillsrc: id модуля") for name in gone)
        return [_row(check_id, block, "WARN", message, fix, {"diff": diff, "approval": approval})]
    if status == "needs_input":
        # The scan takes an existing valid .skillsrc as it is; a discovery question only says detection is unsure.
        return [_row("skillsrc", CASES, "OK", ".skillsrc валиден; scan возьмёт его как есть (обнаружение по проекту не однозначно)",
                     None, {"questions": receipt.get("questions")})]
    if status == "conflict":
        return [_row("skillsrc", CASES, "STOP", f".skillsrc требует ответа ({status})", init_skillsrc.answers_hint(Path(project), receipt.get("questions") or [], module, autotests, code),
                     {"questions": receipt.get("questions")})]
    if receipt.get("_fix"):  # a foreign file — what is wrong in it (the key or the line) and the way out
        return [_row("skillsrc", CASES, "STOP", f".skillsrc невалиден: {shown_word(receipt.get('_message'), '.skillsrc: текст ошибки разбора')}", str(receipt["_fix"]))]
    return [_row("skillsrc", CASES, "STOP", f".skillsrc невалиден: {', '.join(map(str, receipt.get('errors') or [status]))}", _init_command(project, module, autotests, code) + " --write")]


def _test_change(project: Path) -> tuple[Mapping[str, Any] | None, Mapping[str, Any] | None]:
    """The ``test`` section of the first module now and as the project detection would write it (values for the diff)."""
    try:
        existing = skillsrc_manifest.normalize_skillsrc(skillsrc_manifest.load_skillsrc(Path(project) / ".skillsrc"))["modules"]
        proposed = proposed_modules(project)
    except (OSError, ValueError):  # the diff values are a courtesy; the structural diff above is the binding part (a file that does not read, an answer init cannot give)
        return None, None
    by_id = {str(module.get("id")): module for module in proposed}
    for module in existing:
        if str(module.get("id")) in by_id and module.get("test") != by_id[str(module.get("id"))].get("test"):
            return module.get("test"), by_id[str(module.get("id"))].get("test")
    return None, None


def _modules(project: Path, selected: str | None = None, discovery: Mapping[str, Any] | None = None, autotests: bool = True, code: str | None = None) -> list[dict[str, Any]]:
    path = Path(project) / ".skillsrc"
    if path.is_file():
        document = skillsrc_manifest.load_skillsrc(path)
        written = list(skillsrc_manifest.normalize_skillsrc(document)["modules"])
        if init_skillsrc.module_absent(document, selected):  # the module of the task the file lacks: the one scan adds

            chosen = module_ids.select(proposed_modules(project, selected, known_only=True, autotests=autotests, code=code), str(selected))
            written += [chosen] if chosen is not None else []
        return written
    return proposed_modules(project, selected, discovery=discovery, autotests=autotests, code=code)


run_modules = _modules  # the modules of a run as ready and scan see them (public name for run_scan)


def proposed_modules(project: Path, selected: str | None = None, known_only: bool = False, discovery: Mapping[str, Any] | None = None, autotests: bool = True,
                     code: str | None = None) -> list[dict[str, Any]]:
    """The modules the first scan would write into a missing .skillsrc; ``known_only``: none when ``selected`` is no module of the project; ``discovery``: the look at the project
    the caller has taken already."""
    root = Path(project).resolve()
    discovery = discovery if discovery is not None else discover_project.discover_project(root, named=() if selected is None else (selected,), cases_only=not autotests)
    if known_only and selected is not None:
        if module_ids.select(discovery.get("modules", []), selected) is None:  # a name the project does not know: no question about the others, select_module says so
            return []
    discovery, _taken, _offered = init_skillsrc.with_code_folders(root, discovery, not autotests)  # as the first scan writes it: of cases only, the one folder of code is its sources
    if not autotests:  # and what only autotests need is not asked
        discovery = init_skillsrc.for_cases_only(root, discovery, selected, code)
    discovery, _omitted = init_skillsrc.omit_foreign_open(discovery, selected)  # a module outside the task with a question is not written
    return list(skillsrc_manifest.normalize_skillsrc(init_skillsrc.compile_skillsrc(discovery, init_skillsrc.not_selected_defaults(discovery, selected)[0], root))["modules"])


def _found_modules(project: Path, modules: Sequence[Mapping[str, Any]] | None = None, discovery: Mapping[str, Any] | None = None) -> Sequence[Mapping[str, Any]]:
    """The modules the question about the module is about: what ``.skillsrc`` holds; the look at the project where there is no file, or no person chose what it holds."""
    try:
        if (Path(project) / ".skillsrc").is_file() and not skillsrc_manifest.module_unasked(project):
            return modules if modules is not None else _modules(project)
        return (discovery if discovery is not None else discover_project.discover_project(Path(project).resolve()))["modules"]
    except (OSError, ValueError):  # the other rows say what is wrong with the project
        return []


def default_module(project: Path) -> str | None:
    """The module a run that reads no code takes with no question: «root», else the first of the list; None where the project leaves no choice to make."""
    ids = [str(item["id"]) for item in _found_modules(project)]
    return ("root" if "root" in ids else ids[0]) if len(ids) > 1 else None


def _deepest(modules: Sequence[Mapping[str, Any]], relative: str) -> str | None:
    """The id of the module whose folder holds the path most closely; None where no module holds it, or two of one folder."""
    path = PurePosixPath(relative)
    inside = [(len(PurePosixPath(str(item["root"])).parts), str(item["id"])) for item in modules if path.is_relative_to(str(item["root"]))]
    depth = max((parts for parts, _id_ in inside), default=0)
    found = [name for parts, name in inside if parts == depth]
    return found[0] if len(found) == 1 else None


def _unlisted_module(root: Path, modules: Sequence[Mapping[str, Any]], docs: Sequence[str]) -> str | None:
    """The module that holds every document while ``.skillsrc`` does not have it: the file names the modules of the runs before, and the document of another is not run on their code.
    The project is looked at only when a build file lies on the way to a document no written module holds."""
    if not (root / ".skillsrc").is_file():
        return None  # the look at the project has every module
    named = _docs_rels(root, docs)
    if not named or len(named) != len(docs) or any(_deepest(modules, relative) is not None for relative in named):
        return None
    if not all(any(discover_project.own_file(root / folder / name) for folder in list(PurePosixPath(relative).parents)[:-1] for name in stack_catalog.MANIFEST_LANGUAGES) for relative in named):
        return None
    owners = {_deepest(discover_project.discover_project(root, docs=named)["modules"], relative) for relative in named}
    return owners.pop() if len(owners) == 1 else None


def module_by_path(project: Path, docs: Sequence[str], target: str | None, discovery: Mapping[str, Any] | None = None,
                   root_by_document: bool = True, held: Sequence[Mapping[str, Any]] | None = None) -> tuple[str, str, str | None] | None:
    """``(id, by what, the target as that module reads it)`` of the one module the paths of a request name, for a project of several when none is named: ``--target`` first (the modules that
    have this folder or file: from the folder of a module, as ``--target`` is read, or from the root of the project, as a person copies it — then the module that holds it most closely), then ``--docs`` (the module that holds every document most closely).  Without *root_by_document* the root module beside nested ones is not named by documents alone.  None — the question stays."""
    root = Path(project).resolve()
    modules = _found_modules(root, held, discovery)
    if (unlisted := _unlisted_module(root, modules, docs)) is not None:
        return unlisted, "по пути документа", target
    if len(modules) < 2 and not any(discover_project.OUTSIDE_TASK in line for line in (discovery or {}).get("warnings") or []):  # one module left because another does not read: the document names it
        return None
    candidates: dict[str, str | None] = {str(item["id"]): target for item in modules}  # the module → the target from its folder
    if target:
        relative = target.replace("\\", "/").strip().rstrip("/")
        candidates = {str(item["id"]): target for item in modules if item["root"] != "." and init_skillsrc.resolve_explicit_target(root, f"{item['root']}/{relative}") is not None}
        holder = _deepest(modules, relative) if init_skillsrc.resolve_explicit_target(root, relative) is not None else None
        for item in modules:
            if str(item["id"]) == holder and holder not in candidates:
                candidates[holder] = target if item["root"] == "." else relative.removeprefix(str(item["root"])).strip("/") or None
        if len(candidates) == 1:
            [(only, read)] = candidates.items()
            return only, "по папке кода из запроса", read
    named = _docs_rels(root, docs)
    if not named or len(named) != len(docs):
        return None
    owners = {_deepest(modules, relative) for relative in named}
    owner = owners.pop() if len(owners) == 1 else None
    if not root_by_document and any(str(item["id"]) == owner and item["root"] == "." for item in modules):
        return None
    return (owner, "по пути документа", candidates[owner]) if owner in candidates else None


def _root_alone_takes_tests(modules: Sequence[Mapping[str, Any]]) -> bool:
    """No module beside the root can hold autotests (a site, a folder of deployment in TypeScript): the tests have one place to go, so the document may name the root."""
    return not any(item["root"] != "." and mode_stop(item) is None for item in modules)


def module_choice(project: Path, modules: Sequence[Mapping[str, Any]] | None = None, discovery: Mapping[str, Any] | None = None) -> str | None:
    """«назовите модуль: --module <id>; модули: …» for a project of several modules when none is named (up to 12 ids), else None.  ``modules``: what ``.skillsrc`` holds, ``discovery``: the look at the project, when the caller has them."""
    ids = [shown_word(item["id"], ".skillsrc: id модуля") for item in _found_modules(project, modules, discovery)]
    return f"назовите модуль: --module <id>; модули: {', '.join(ids[:12])}" + (f" …и ещё {len(ids) - 12}" if len(ids) > 12 else "") if len(ids) > 1 else None


SHARED_ROWS = {  # by stand.SHARED_DATA_DEFAULT: what a module without the key gets, and the key that says otherwise
    False: ("общая среда не отмечена (shared_data нет): кейсы пишутся как для среды, где других записей нет",
            "если кейсы проходят там, где есть чужие записи, — впишите в .skillsrc у модуля {id} \"shared_data\": true"),
    True: ("среда модуля считается общей (shared_data нет): кейсы создают записи с меткой прогона и удаляют их шагом «Уборка», если в системе есть удаление",
           "если среда только ваша — впишите в .skillsrc у модуля {id} \"shared_data\": false"),
}


def check_shared_data(module: Mapping[str, Any]) -> dict[str, Any] | None:
    """One OK row for a module without ``shared_data`` (a module at a stand is shared and needs none): what the package takes and the key that says otherwise."""
    if "shared_data" in module or (skillsrc_manifest.module_test_level(module) or ("",))[0] == "stand":
        return None
    said, fix = SHARED_ROWS[stand.SHARED_DATA_DEFAULT]
    return _row("data:shared", CASES, "OK", said, fix.format(id=_id(module)))


def _docs_rels(root: Path, docs: Sequence[str]) -> list[str]:
    """The existing files of --docs inside the project, as paths from its root (the others are the docs rows' business).
    ``путь#Раздел`` is the file ``путь``; the heading is the docs row's business."""
    rels = []
    for raw in docs:
        path = stack_catalog.inside_unlinked(root, doc_sections.resolve_spec(root, raw)[0])  # None: the docs row has refused it
        if path is not None and path.is_relative_to(root) and path.is_file():
            rels.append(path.relative_to(root).as_posix())
    return rels


def _no_autotest_said(module: Mapping[str, Any]) -> tuple[str, str] | None:
    """``(refusal, fix)`` for a module whose language the package writes no autotests in, or whose test folder is a Kotlin one."""
    language = (module.get("stack") or {}).get("language") if isinstance(module.get("stack"), Mapping) else None
    said = stack_catalog.no_autotest_message(language, language == "java" and discover_project.kotlin_tests(dict(module)))
    return None if said is None else (said, stack_catalog.NO_AUTOTEST_FIX)


def execution_facts(project: Path, module: Mapping[str, Any]) -> dict[str, Any]:
    """Whether the module can be built and tested by the package: ``{"ready", "reason", "fix"}`` (only reads)."""
    root = Path(project).resolve()
    module_root = root / str(module.get("root") or ".")
    test = module.get("test") if isinstance(module.get("test"), Mapping) else None
    language = (module.get("stack") or {}).get("language") if isinstance(module.get("stack"), Mapping) else None
    problems: list[tuple[str, str]] = []
    if language == "java" and (test or {}).get("framework") != "junit5" and (other := discover_project.other_java_tests(module_root, root)) is not None:
        name, build = other
        problems.append((f"тесты модуля на {name} ({shown_word(build, 'файл сборки')}), а автотесты пакет пишет только на JUnit 5",
                         "для автотестов добавьте в сборку модуля JUnit 5 (junit-jupiter); без него пакет сделает только кейсы"))
    elif test is None:
        # the reason init gave (no build tool), else the general one
        problems.append(init_skillsrc.build_tool_missing(module, root) or ("у модуля нет тестового адаптера в .skillsrc", _init_command(project, str(module.get("id") or "") or None)))
    else:
        adapter = str(test.get("adapter_id"))
        if adapter in {"maven-wrapper:selected-symbols-v1", "gradle-wrapper:selected-symbols-v1"}:
            wrapper, said = module_root / str(test.get("wrapper") or ""), shown_word(test.get("wrapper"), ".skillsrc: test.wrapper")
            linked = stack_catalog.through_link(root, wrapper)  # before anything follows it
            usable = not linked and wrapper.is_file() and (os.name == "nt" or os.access(wrapper, os.X_OK))
            if not usable:
                state = "путь идёт через ссылку" if linked else "не исполняемый" if wrapper.is_file() else "нет"
                if adapter.startswith("gradle"):
                    problems.append((f"{said}: {state}; системный gradle не поддерживается, нужен wrapper",
                                     "добавьте gradle wrapper (gradlew) в проект или сделайте его исполняемым (chmod +x gradlew); агент wrapper не создаёт"))
                elif shutil.which("mvn"):
                    problems.append((f"{said}: {state}, но системный mvn есть",
                                     "переключите .skillsrc на системный mvn (проверка execution:skillsrc-switch)"))
                else:
                    problems.append((f"{said}: {state}, системного mvn нет",
                                     "установите Maven (mvn в PATH) или добавьте mvnw в проект (chmod +x mvnw); агент его не создаёт"))
        elif adapter == "maven:selected-symbols-v1":
            try:
                project_inventory.system_maven_path(str(test.get("executable")))
            except (project_inventory.InventoryError, OSError) as error:
                problems.append((f"системный mvn недоступен: {error}", "установите Maven и добавьте mvn в PATH"))
        elif adapter == "pytest:selected-symbols-v1":
            named = str(test.get("interpreter") or "")  # a link is lawful here (``.venv/bin/python``), one to a share is not followed
            interpreter = stack_catalog.links_read(module_root / named) if output_guard.local_path_text(named) else None
            if interpreter is None or not interpreter.is_file():
                problems.append((f"интерпретатор модуля {shown_word(test.get('interpreter'), '.skillsrc: test.interpreter')} не найден",
                                 f"окружение модуля готовит человек: python -m venv {run_scan.printed_or(module_root / '.venv', '<папка модуля>/.venv')}, затем библиотеки для тестов. "
                                 "Агент окружение не создаёт и библиотеки не ставит. Без окружения доступны только кейсы."))
    if language == "java" and not (os.environ.get("JAVA_HOME") or shutil.which("java")):
        problems.append(("JDK не найден (нет JAVA_HOME и java в PATH)", "установите JDK и задайте JAVA_HOME"))
    if not problems:
        return {"ready": True, "reason": None, "fix": None}
    return {"ready": False, "reason": "; ".join(reason for reason, _fix in problems), "fix": "; ".join(fix for _reason, fix in problems)}


def _built(project: Path) -> list[Mapping[str, Any]]:
    """The modules of the project that are no documents, as the project stands now — whatever its ``.skillsrc`` says."""
    found = discover_project.discover_project(Path(project).resolve(), cases_only=True).get("modules") or []
    return [module for module in found if (module.get("stack") or {}).get("language") != "documents"]


def _read_modules(project: Path, paths: Sequence[str]) -> list[Mapping[str, Any]]:
    """The modules with code the package reads in a project whose ``.skillsrc`` says documents only: the file is older than the code.  The project is looked at only when it has a build file."""
    if not any(PurePosixPath(path).name in stack_catalog.MANIFEST_LANGUAGES for path in paths):
        return []
    return _built(project)


def _written_by_package(project: Path, module: str) -> bool:
    """Whether the record of *module* in ``.skillsrc`` is the one the package writes for a project of documents: those four keys, the root of the project, documents it was found by."""
    record = next((row for row in skillsrc_manifest.load_skillsrc(Path(project) / ".skillsrc").get("modules") or [] if isinstance(row, Mapping) and row.get("id") == module), {})
    return (set(record) == {"id", "root", "stack", "detected_from"} and record["root"] == "." and set(record["stack"]) == {"language"}
            and all(PurePosixPath(str(path)).suffix.casefold() in stack_catalog.DOCUMENT_SUFFIXES for path in record["detected_from"]))


def _outdated(project: Path, module: Mapping[str, Any]) -> tuple[str, str, str, str] | None:
    """The refusal of a documents module of ``.skillsrc`` in a project that has a build: what the file says, who wrote it, the command that offers the new one; None for any other."""
    if not (Path(project) / ".skillsrc").is_file():
        return None
    try:
        found = _built(project)
        by_package = bool(found) and _written_by_package(project, str(module.get("id")))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):  # a project or a file that does not read: the old refusal stands
        return None
    if not found:
        return None
    said = (OUTDATED_TEXT if by_package else BY_HAND_TEXT).format(module=_id(module), found=", ".join(_id(item) for item in found))
    return "NO_BUILD_MODULE", said, NEW_SKILLSRC_FIX.format(command=_init_command(project)), "outdated" if by_package else "written"


def foreign_stack_rows(module: Mapping[str, Any], paths: Sequence[str], project: Path, target: str | None = None) -> list[dict[str, Any]]:
    """The run goes by the documents alone and the person is told why: a ``.skillsrc`` older than the code of the project, a stack the package does not read, or a module in which no code
    was found.  *paths* — the files of the inventory, no second walk of the project; *target* — the folder of code the request named: it goes to the model, and is not advised again."""
    sources = sorted({PurePosixPath(path).suffix.casefold() for path in paths if scan_rules.is_source(PurePosixPath(path).name)})
    if (module.get("stack") or {}).get("language") != "documents":
        if (module.get("paths") or {}).get("source") or (module.get("paths") or {}).get("tests") or (module.get("paths") or {}).get("context") or sources:
            return []
        return [_row("module:foreign", CASES, "WARN", f"кода в модуле {_id(module)} пакет не нашёл: кейсы пойдут только по документам", None if target else CODE_FOLDER_FIX)]
    goes = "модель прочитает названную папку кода как есть" if target else "кейсы пойдут только по документам"
    if (Path(project) / ".skillsrc").is_file() and (known := _read_modules(project, paths)):
        holder = _deepest(known, target.replace("\\", "/")) if target else None
        names = [_id(item) for item in known]
        name = holder or next((item["id"] for item in known if item["id"] != module.get("id")), None)
        if name is None or name == module.get("id"):  # the name of the build leads back to this very record: --module would say the same again
            return [_row("module:foreign", CASES, "WARN", f"в .skillsrc записано «только документы», а в проекте есть код, который пакет читает (модули: {', '.join(names)}): {goes}",
                         NEW_FOR_CODE_FIX.format(command=_init_command(project)))]
        return [_row("module:foreign", CASES, "WARN", f"в .skillsrc записано «только документы», а в проекте есть код, который пакет читает (модули: {', '.join(names)}); "
                     f"без имени модуля он не разбирается: {goes}", f"назовите агенту модуль задачи: --module {run_scan.printed_or(shown_word(name, '--module'), '<id модуля>')}")]
    found = stack_catalog.foreign_stacks(PurePosixPath(path).name for path in paths)
    if not found and not sources:
        return []
    said = "; ".join(f"{stack}: {', '.join(signs)}" for stack, signs in found.items()) or ", ".join("*" + suffix for suffix in sources)
    lone = not found and frozenset().union(*discover_project.SOURCE_SUFFIXES.values()).issuperset(sources)  # a language the package reads, but no build file makes the folder a module
    why = f"у кода проекта ({said}) нет файла сборки, поэтому пакет его не разбирает" if lone else f"код проекта пакет не разбирает ({said})"
    return [_row("module:foreign", CASES, "WARN", f"{why}: {goes}", None if target else CODE_FOLDER_FIX)]


NEW_FOR_CODE_FIX = "если код нужен, составьте новый .skillsrc: {command} — пакет покажет замену и спросит подтверждение"
CODE_FOLDER_FIX = "если код для кейсов нужен, назовите агенту его папку (--target)"


def _framework_rows(project: Path, module: Mapping[str, Any]) -> list[dict[str, Any]]:
    """JUnit 5 by the word of the person in a Java module whose tests import another framework: taken, with the words ``scan`` says of a framework the build does not show."""
    if (module.get("stack") or {}).get("language") != "java" or (said := discover_project.unproven_framework(project, module)) is None:
        return []
    root = Path(project).resolve()
    return [_row("test:framework", EXECUTION, "WARN", said)] if discover_project.other_java_tests(root / str(module.get("root") or "."), root) is not None else []


def check_test_level(module: Mapping[str, Any]) -> dict[str, Any]:
    """The level of the module's autotests — declared (OK) or derived (WARN with the key to write); a module without tests has none."""
    found = skillsrc_manifest.module_test_level(module)
    if found is None:
        return _row("test:level", CASES, "OK", "у модуля нет блока test: уровня автотестов нет")
    if (module.get("paths") or {}).get("context") and not module.get("service_url_env"):  # before the derived «stand»: it needs the variable
        return _row("test:level", CASES, "WARN", f"у модуля {_id(module)} есть paths.context, но нет service_url_env: {BUILD_FAILS_TO_CASES}",
                    f"если нужны автотесты против стенда — впишите в .skillsrc у модуля {_id(module)} service_url_env: <ИМЯ> — переменную "
                    "окружения с адресом поднятого стенда")
    note = skillsrc_manifest.level_derived_note(module)
    if note is not None:
        return _row("test:level", CASES, "WARN", f"TEST_LEVEL_DERIVED: {note[0]}", note[1])
    return _row("test:level", CASES, "OK", f"уровень автотестов: {found[0]} (задан в .skillsrc)")


def check_openspec_base(project: Path, docs: Sequence[str], paths: Sequence[str] = (), cases: bool = False, excludes: Sequence[str] = (), state: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """An area a change of OpenSpec touches whose spec.md has no «### Requirement:» — the line scan warns with, before any model; a docs row says a document that does not read.
    A run of the change only (``paths`` — the inventory, ``excludes`` — paths.exclude of .skillsrc): the lines of its scope, its neighbours and what does not apply, as scan says them."""
    root = Path(project).resolve()
    try:
        files = list((state or {}).get("docs") or named_docs.expand_docs(root, list(docs)))
    except (run_scan.HostStop, OSError, ValueError):  # the docs rows and the context row say what does not read
        return []
    named = _docs_rels(root, files)

    def read(rels: Sequence[str], **mark: bool) -> list[dict[str, Any]]:  # inside the project only, as check_size reads; no link on the way (project_file), as scan reads
        found = []
        for rel in rels:
            try:
                text = output_guard.project_file(root, rel).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError, output_guard.OutputRefused):
                continue
            found.append({"path": rel, "sha256": "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest(), "content": text, **mark})
        return found

    entries = [dict(row) for row in (state or {}).get("entries") or [] if str(row["path"]).startswith("openspec/")] if state and "entries" in state else read([rel for rel in named if rel.startswith("openspec/")])  # the documents the request was read into once
    rows = [_row("openspec:unmarked", CASES, "WARN", run_scan.UNMARKED_BASELINE.format(area=area), "это не стоп; чтобы был регресс области, владелец базы размечает требования разделами `### Requirement:`")
            for area in build_context.openspec_unmarked_areas([row for row in entries if not row.get("section")])]
    base = build_context.openspec_change_only(named, list(paths), cases)
    if not base:
        return rows
    areas = [path for path in paths if build_context.openspec_unnamed_baseline(path, named) and path not in base and scan_rules.closing_glob(path, excludes) is None]
    proposals = [path for name in sorted(build_context.openspec_selected_changes(named)) if (path := f"openspec/changes/{name}/proposal.md") in paths]
    try:
        _applied, lines = build_context.openspec_applied(entries + read(base, base=True) + read([*areas, *proposals], context=True))
    except build_context.RequirementConflict:  # the context row stops on it, as scan does
        return rows
    disputed = [line for line in lines if line.startswith(openspec_scope.DISPUTED)]
    for head, row_id, level in ((openspec_scope.SCOPE, "openspec:scope", "OK"), (openspec_scope.NEIGHBOURS, "openspec:neighbours", "WARN"), (openspec_scope.PARTIAL, "openspec:partial", "WARN")):
        rows += [_row(row_id, CASES, level, line, details={"disputed": disputed} if head == openspec_scope.PARTIAL else None) for line in lines if line.startswith(head)]
    return rows


SECTION_NAMES_SAID = 8  # the sections a document leaves out that ``docs:section`` names; the rest are counted
SECTION_ADVICE = "если в них есть нужные требования, назовите их тоже: "
SECTION_READ_ANYWAY = ". Общие правила и данные оттуда модель прочтёт и так, когда будет писать кейсы."


def _docs_form(path: str, title: str) -> str:
    """``--docs`` with the section as a person types it: the token of ``command_token`` — or, where no shell takes the title, the place to write it by hand."""
    return "--docs " + run_scan.printed_or(f"{path}#{title}", f'"{path}#…" (заголовок «{title}» с символом, который оболочка читает иначе: набери аргумент сам)')


def section_rows(documents: Mapping[str, str], named: Mapping[str, Sequence[str]]) -> list[dict[str, Any]]:
    """A warning for each document named by sections that has a part the requirements will not be taken from: the requirements come from the lines of the sections named (the step that writes the cases still reads the whole file).  The intro, and the
    sections of the top level that no named section touches (up to ``SECTION_NAMES_SAID`` names): what a requirement leans on — the general rules, the format of errors, the data — is as
    likely there as anywhere.  The advice is the form of ``--docs`` with the sections named and the first left out; a heading no shell takes is said without it, and one that reads as a secret is never said."""
    rows = []
    for path, titles in named.items():
        text = documents[path]
        try:
            intro, others = doc_sections.left_out_parts(text, [doc_sections.find_section(text, title, path) for title in titles])
        except doc_sections.SectionMissing:
            continue  # the docs row says it
        if intro is None and not others:
            continue
        suffix = PurePosixPath(path).suffix or ".md"
        # a heading is quoted as every line of a document is: the one check of the text a person is shown; a subsection says the chapter it lies in, unless that heading reads as a secret
        shown = [(line, None if quoted_line_rule(suffix, title) else title, f" (внутри «{parent}»)" if parent and not quoted_line_rule(suffix, parent) else "") for line, title, parent in others]
        place = "строка" if intro and intro[0] == intro[1] else "строки"
        parts = ([f"вступление ({place} {intro[0]}" + ("" if intro[0] == intro[1] else f"–{intro[1]}") + ")"] if intro else []) \
            + [(f"«{title}»" if title else f"заголовок в строке {line}") + inside for line, title, inside in shown[:SECTION_NAMES_SAID]]
        more = len(shown) - SECTION_NAMES_SAID
        # the first section left out that ``--docs путь#Заголовок`` reaches: the first heading of that title is the section itself, and a heading read as a secret is not said
        target = next((title for line, title, _inside in shown if title and doc_sections.find_section(text, title, path).first == line), None)
        said = sorted(dict.fromkeys(titles), key=lambda title: doc_sections.find_section(text, title, path).first)
        if target is None or any(quoted_line_rule(suffix, title) for title in said):
            fix = "если там определения или общие условия, перенесите их в названный раздел или назовите файл целиком: --docs " + run_scan.printed_or(path, path)
        else:
            fix = SECTION_ADVICE + " ".join(_docs_form(path, title) for title in [*said, target]) + SECTION_READ_ANYWAY
        rows.append(_row("docs:section", CASES, "WARN", f"из {path} требования возьмутся только из названных разделов; не вошли: " + ", ".join(parts) + (f" и ещё {more}" if more > 0 else ""), fix))
    return rows


def check_size(project: Path, docs: Sequence[str], automation: bool, language: str | None = None, state: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """The numbers of the plain documents against what one review holds (``build_context.large_document``): a line, never a stop — the plan stops a run that cannot be reviewed; and, for a
    document named by sections, what the sections leave out (``section_rows``)."""
    root = Path(project).resolve()
    documents: dict[str, str] = {}
    named: dict[str, list[str]] = {}
    held = (state or {}).get("texts") or {}
    for raw in docs:
        for rel in _docs_rels(root, [raw]):
            if rel not in held:
                continue  # the docs row says it
            documents[rel] = held[rel]
            if heading := doc_sections.resolve_spec(root, raw)[1]:
                named.setdefault(rel, []).append(heading)
    pictures = [_row("docs:pictures", CASES, "WARN", doc_pictures.message(document), doc_pictures.fix(document)) for document in doc_pictures.of_documents(documents, root)]
    fences = [_row("docs:fence", CASES, "WARN", f"В документе {shown_word(path, 'имя документа')} блок кода со строки {first}, похоже, не закрыт: внутри него остались заголовки "
                   + ", ".join(f"«{shown_word(title, 'заголовок')}» (строка {line})" for line, title in inside[:SECTION_NAMES_SAID])
                   + (f" и ещё {len(inside) - SECTION_NAMES_SAID}" if len(inside) > SECTION_NAMES_SAID else "") + ", как разделы они не видны",
                   "закройте блок строкой из тех же знаков (``` или ~~~) и повторите") for path, text in sorted(documents.items())
              if not path.startswith("openspec/") for first, inside in doc_sections.hidden_headings(text)]
    fences += [_row("docs:fence", CASES, "WARN", f"В документе {shown_word(path, 'имя документа')}, строка {unclosed[0]}, блок кода не закрыт: строки после него прочитаны как текст",
                   "закройте блок строкой из тех же знаков (``` или ~~~) и повторите") for path, text in sorted(documents.items())
              if not path.startswith("openspec/") and (unclosed := doc_sections.code_blocks(doc_sections.text_lines(text))[1])]  # a file of OpenSpec says its own
    twin = [_row("docs:twin", CASES, "WARN", what, way) for what, way in run_scan.twin_headings(root, state["docs"] if (state or {}).get("entries") else [])]  # as they were read, a folder by its files; not read: the docs row says it
    try:
        found = build_context.large_document(root, documents, named, automation, language=language)
    except (OSError, ValueError):  # a foreign .skillsrc (SkillsrcError is a ValueError): the skillsrc row says what is wrong
        return [*fences, *twin, *pictures]
    return [*([_row("docs:size", CASES, "WARN", build_context.say(found[1], found[2]))] if found else []), *section_rows(documents, named), *fences, *twin, *pictures]


# ---- the stages of the plan -------------------------------------------------------------------------------------------------------------------------------


def select_module(modules: Sequence[Mapping[str, Any]], module_id: str | None) -> tuple[Mapping[str, Any] | None, str | None]:
    """The module of the request by the one selection of ``scan`` (``skillsrc_manifest.select_module``): ``(module, None)``, or ``(None, the code that refused)``."""
    try:
        return skillsrc_manifest.select_module({"modules": list(modules)}, module_id), None
    except skillsrc_manifest.SkillsrcError as error:
        return None, error.code


def _with_tests(root: Path, module_id: str | None, module: Mapping[str, Any]) -> Mapping[str, Any]:
    """The module as the scan will have it: with the settings of its autotests, where ``.skillsrc`` was written for cases only and the scan adds them (``init_skillsrc.with_tests``)."""
    if "test" in module or not (root / ".skillsrc").is_file():
        return module
    named = str(module["id"])
    look = discover_project.discover_project(root, named=(str(module["root"]),), languages={named: str((module.get("stack") or {}).get("language"))})
    return init_skillsrc.with_tests(root, skillsrc_manifest.load_skillsrc(root / ".skillsrc"), init_skillsrc.with_code_folders(root, look, False)[0], module_id, {}) or module


def check_module(project: Path, module_id: str | None, autotests: bool = True, code: str | None = None,
                 samples: list[str] | None = None, discovery: Mapping[str, Any] | None = None,
                 held: Sequence[Mapping[str, Any]] | None = None) -> tuple[dict[str, Any], Mapping[str, Any] | None]:
    """``samples`` receives the lines about the build files of test data and examples that the look at the project could not read.  *held* — the modules of ``.skillsrc`` where the
    caller has read them: the file is read once."""
    if discovery is None and not (Path(project) / ".skillsrc").is_file():  # the project is looked at once: for the question and for the choice
        discovery = discover_project.discover_project(Path(project).resolve(), named=() if module_id is None else (module_id,), cases_only=not autotests)
    if samples is not None and discovery is not None:
        samples.extend(line for line in discovery.get("warnings") or [] if discover_project.SAMPLE_BUILD in line)
    if held is None and module_id is None and discovery is None:  # the file is read once for the question and for the choice
        try:
            held = _modules(project, None)
        except (OSError, ValueError):  # said below, by the choice itself
            held = None
    if discovery is not None and discovery.get("status") == "error" and stack_catalog.NO_MODULE_ERRORS.issuperset(discovery.get("errors") or ["?"]):  # nothing of a supported stack to write a .skillsrc by
        return verdict("module", "STOP", "NO_SUPPORTED_MODULE", *stack_catalog.no_module_text(Path(project).resolve())), None
    choice = module_choice(project, held, discovery) if module_id is None else None
    if choice:
        return verdict("module", "STOP", "MODULE_REQUIRED", choice, "повторите команду с --module <id> из этого списка"), None
    modules = held if held is not None else _modules(project, module_id, discovery, autotests, code)
    module, problem = select_module(modules, module_id)
    if module is None:
        if problem == "module_unknown" or (module_id is not None and modules):
            detail, fix = module_unknown(modules, module_id)
            return verdict("module", "STOP", "MODULE_UNKNOWN", detail, fix), None
        return _row("module", CASES, "STOP", "модулей нет" if not modules else f"модуль выбрать нельзя: {problem}", "укажите --module <ID> из списка"), None

    if autotests:
        module = _with_tests(Path(project).resolve(), module_id, module)
    problem = run_journal.module_path_problem(Path(project).resolve(), module.get("root"))  # what create_attempt checks, before the scan meets it
    if problem is not None:
        return verdict("module", "STOP", "MODULE_ROOT_INVALID", f"модуль {_id(module)}: {problem}",
                       "в .skillsrc у модуля root — путь его папки от корня проекта (папка есть, без «..» и ссылок); поправьте и повторите команду"), None
    legacy = module_ids.legacy_warning(module, module_id)
    if legacy is not None:  # the old hex id works; the row says what to write instead
        return _row("module", CASES, "WARN", f"модуль {_id(module)} ({module.get('root')}); {legacy}", legacy.split("пишите ", 1)[1]), module
    return _row("module", CASES, "OK", f"модуль {_id(module)} ({module.get('root')})"), module


def _docs_id(error: BaseException, typed: Sequence[str]) -> str:
    """The row of a document the refusal names (its path is in the text), else ``docs``."""
    culprit = next((raw for raw in typed if raw.split("#", 1)[0] and raw.split("#", 1)[0] in str(error)), None)
    return f"docs:{culprit}" if culprit else "docs"


def _doc_rows(project: Path, typed: Sequence[str], entries: Sequence[Mapping[str, str]]) -> list[dict[str, Any]]:
    """The OK row of each document named: what it is and how large — from the entries the request was read into once."""
    root, rows = Path(project).resolve(), []
    held = {str(entry["path"]): entry for entry in entries}
    for raw in typed:
        spec, heading = doc_sections.resolve_spec(root, raw)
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
    rows: list[dict[str, Any]] = []
    defect = getattr(request, "defect", None)
    if not typed and not cases and not defect:
        rows.append(verdict("docs", "STOP", "DOCS_REQUIRED", "не указан ни один документ требований", "добавьте --docs <путь внутри проекта>"))
    try:
        run_scan.scan_command(project, run_scan.scan_request(request))  # a value no shell takes as it is is no request: said before anything else
        state["docs"] = named_docs.expand_docs(project, list(typed))  # a folder is the files under it, as scan takes them
    except run_scan.HostStop as stop:
        state["halt"] = True
        return [*rows, stop_of(stop, "command")]
    if (archive := run_scan.archive_without_cases(state["docs"], bool(cases))) is not None:  # said here, whatever stops the inventory later: the id is the one the scope of the documents gives it
        rows.append(stop_of(archive, "context:openspec"))
    if state["docs"]:
        try:
            state["entries"], _raw, state["texts"] = run_scan.docs_full(project, state["docs"])
            rows.extend(_doc_rows(project, typed, state["entries"]))
        except (run_scan.HostStop, ValueError) as error:
            state["docs_stop"] = True
            each = _each_document(project, typed, state) if state.get("full") and len(typed) > 1 else []
            rows.extend(each or [stop_of(error, _docs_id(error, typed))])
    if cases:
        try:
            rel, count, hidden, _pinned = state["cases"] = run_scan.check_cases(project, cases)
            rows.append(_row("cases", CASES, "OK", f"{rel}: кейсов {count} — scan --cases возьмёт их" + (f". {hidden}" if hidden else "")))
        except (run_scan.HostStop, cases_import.CasesImportError) as refusal:
            state["cases"] = None
            rows.append(stop_of(refusal, "cases"))
    if defect:
        try:
            rel, data = execution_gate.from_mode_b("defect_source", "read")[0](project, defect)
            state["defect"] = (rel, "sha256:" + hashlib.sha256(data).hexdigest(), data)
            rows.append(_row("defect", CASES, "OK", f"{rel}: описание дефекта — scan --defect возьмёт его"))
        except run_scan.HostStop as refusal:
            rows.append(stop_of(refusal, "defect"))
    return rows


def _each_document(project: Path, typed: Sequence[str], state: dict[str, Any]) -> list[dict[str, Any]]:
    """``ready`` only: every document that does not read says so, not the first alone (``scan`` refuses by the first).  Empty when each reads alone — the fault is in the set (a file named
    whole and by section, several changes), and the one stop of the whole read says it.  The texts of those that read go to ``state`` (``each_texts``): the early look judges them."""
    rows: list[dict[str, Any]] = []
    failed = False
    for raw in typed:
        try:
            entries, _digests, texts = run_scan.docs_full(project, named_docs.expand_docs(project, [raw]))
            rows.extend(_doc_rows(project, [raw], entries))
            state.setdefault("each_texts", {}).update(texts)
            state.setdefault("each_docs", []).append(raw)
            state.setdefault("each_entries", []).extend(entries)
        except (run_scan.HostStop, ValueError) as error:
            failed = True
            rows.append(stop_of(error, f"docs:{raw}"))
    return rows if failed else []


def preflight_verdicts(project: Path, state: dict[str, Any], cases_rel: str | None, reference: str | None) -> list[dict[str, Any]]:
    """The refusals of ``scan`` before a run is made: ``.skillsrc`` that cannot be read, the delta of the cases, the reference, the samples of style."""
    try:
        if state.get("docs_stop"):
            run_scan.preflight_skillsrc(project)  # the documents have their stop: the file of .skillsrc is still looked at
        else:
            run_scan.scan_preflight(project, state.get("docs") or None, cases_rel, reference)  # .skillsrc first, then the documents, the reference, the samples
    except skillsrc_manifest.SkillsrcError as error:
        return [stop_of(error, "skillsrc")]
    except run_scan.HostStop as stop:
        return [stop_of(stop, "skillsrc" if stop.code == "SKILLSRC_UNREADABLE" else "preflight")]
    return []


def _outside_row(path: str, stop: BaseException) -> dict[str, Any]:
    """The row of one file the inventory leaves out — a document, the CSV of the cases, ``.skillsrc``: its path is the input the row is about (a repeat is the same code about the same path)."""
    row = stop_of(stop, {"CASES_CSV_NOT_IN_INVENTORY": "cases:inventory", "SKILLSRC_NOT_IN_INVENTORY": "skillsrc:inventory"}.get(getattr(stop, "code", ""), "docs:outside"))
    row["details"] = {"path": path}
    return row


def early_document_verdicts(project: Path, state: Mapping[str, Any]) -> list[dict[str, Any]]:
    """A row for each document the rules of the inventory leave out, judged on the file itself — where no inventory can say it: no module is chosen yet (a tester who has a question to
    answer first hears of the documents too), or the documents do not read as a set (``ready`` only: ``scan`` meets the same stop at its inventory).  The two rules ``paths.include``
    of the module lifts are the inventory's to decide."""
    root, texts = Path(project).resolve(), {**(state.get("each_texts") or {}), **(state.get("texts") or {})}
    rows: list[dict[str, Any]] = []
    for relative in _docs_rels(root, state.get("docs") or []):
        if relative not in texts:
            continue
        problem = project_inventory.task_document_problem(root, relative, skill_pack_root=_pack_root_in(root), contents=texts[relative].encode("utf-8"))
        if problem is None or any(f"правилом {rule}:" in problem for rule in ("output-directory-v1", "dependency-directory-v1")):
            continue
        rows.append(_outside_row(relative, run_scan.HostStop("TASK_DOC_OUTSIDE_CONTEXT", f"документ задачи {relative} не может войти в inventory: {problem} — модель его не получит",
                                                              named_docs.task_doc_fix(relative, problem), cause=named_docs.task_doc_cause(problem))))
    cases = (state.get("cases") or (None,))[0]  # the CSV of --cases is judged by the place and the name the same way: the inventory binds it as it binds a document
    reason = run_scan.csv_place_reason(root, cases) if cases else None
    if reason is not None and not any(f"правилом {rule}:" in reason for rule in ("output-directory-v1", "dependency-directory-v1")):
        rows.append(_outside_row(cases, run_scan.cases_csv_stop(cases, reason)))
    return rows


def check_scan(project: Path, module: Mapping[str, Any], docs: Sequence[str] = (), cases_rel: str | None = None, state: Mapping[str, Any] | None = None) -> tuple[list[dict[str, Any]], Mapping[str, Any] | None]:
    """``(the rows, the inventory)`` of the module as ``scan`` builds it, with the task documents that lie outside the module (the root of a multi-module project); the rows are the stops,
    one for each document the rules leave out, and the inventory None where the inventory cannot be made."""
    state = state if state is not None else {}
    state.setdefault("docs", list(docs))
    state.setdefault("inventory_docs", state["docs"])

    root = Path(project).resolve()
    module_root = (root / str(module.get("root") or ".")).resolve()
    started = time.monotonic()
    try:
        task_files, left_out = run_scan.outside_task_problems(root, module_root, state.get("inventory_docs") or None, cases_rel)
        if left_out:
            return [_outside_row(path, stop) for path, stop in left_out], None
        state["inventory_key"] = (str(module_root), tuple(sorted(map(str, task_files))))  # what ``scan`` compares before it takes this inventory as its own
        inventory = project_inventory.build_inventory(root, module_root, skill_pack_root=named_docs.scan_skill_pack_root(root), generated_roots=(root / ".pilot-runs",), proved_dependency_files=task_files)
    except run_scan.HostStop as stop:
        return [stop_of(stop, "scan")], None
    except (project_inventory.InventoryError, ValueError, OSError) as error:  # the stop scan makes on the same error
        if isinstance(error, ValueError) and json_cli.error_code_prefix(str(error)):  # a refusal with its own code: the code and fix scan takes it by
            return [stop_of(error, "scan")], None
        return [verdict("scan", "STOP", "INVENTORY_INVALID", run_scan.inventory_invalid_detail(error), fixes.fix_for("INVENTORY_INVALID"))], None
    seconds = round(time.monotonic() - started, 2)
    summary = scan_rules.exclusion_summary(inventory["exclusions"], module_root.relative_to(root).as_posix() or ".")
    details = {"files": len(inventory["files"]), "bytes": sum(int(item["size"]) for item in inventory["files"]), "seconds": seconds, "exclusion_summary": summary}
    message = f"скан: {details['files']} файлов, {details['bytes']} Б, {seconds} с; исключено {summary['total']}"
    rows = [_row("scan", CASES, "WARN", message + "; среди пропущенных есть файлы, которые стоит проверить", SUSPICIOUS_FIX, details) if summary["suspicious"] else _row("scan", CASES, "OK", message, None, details)]
    if (left := run_scan.skillsrc_left_out(root, inventory)) is not None:  # the baseline of the run is bound to .skillsrc: one the inventory leaves out (a value like a password) stops the run before it begins
        rows.append(_outside_row(".skillsrc", left))
    if (left := run_scan.cases_left_out(root, inventory, cases_rel)) is not None:  # the CSV of --cases is bound by the digest of the inventory: one it leaves out is no input of the run
        rows.append(_outside_row(str(cases_rel), left))
    return rows, inventory


SUSPICIOUS_FIX = ("если какой-то из этих файлов модели нужен, добавьте его в настройки модуля в .skillsrc; "
                  "файлы с паролями и двоичные не вернутся (ключ paths.include)")
_LEFT_OUT = {"CONTEXT_NOT_CODE": "не код", "CONTEXT_TOO_LARGE": "слишком крупные", "CONTEXT_ASSET": "стили, картинки и прочие ресурсы", "CONTEXT_OWN_TEST": "тесты прошлых прогонов",
             "CONTEXT_EXCLUDED_BY_USER": "исключены вами", "CONTEXT_RESOURCE_OVER_LIMIT": "крупные ресурсы"}


def left_out_words(by_reason: Mapping[str, Mapping[str, Any]]) -> str:
    """The files that do not go to the model, by why, in words."""
    return ", ".join(f"{_LEFT_OUT.get(code, code)} — {value['files']} ({value['bytes']} Б)" for code, value in by_reason.items())


def check_closed(module: Mapping[str, Any], inventory: Mapping[str, Any]) -> list[dict[str, Any]]:
    """What ``paths`` of the module says and the package does not do: a glob of ``paths.exclude`` that closes nothing, and ``paths.include`` and ``paths.context`` lost by a root written otherwise than
    the folder is named on the disk."""
    paths, rows = module.get("paths") if isinstance(module.get("paths"), Mapping) else {}, []
    if idle := scan_rules.idle_globs([str(item) for item in paths.get("exclude") or []], inventory):
        shown = [(shown_word(glob, ".skillsrc: paths.exclude"), right and shown_word(right, ".skillsrc: paths.exclude")) for glob, right in idle[:5]]
        rest = f" и ещё {len(idle) - 5}" if len(idle) > 5 else ""
        right = ", ".join(f"«{glob}» → «{better}»" for glob, better in shown if better)
        rows.append(_row("context:excludes", CASES, "WARN", f"в .skillsrc (paths.exclude) {', '.join(f'«{glob}»' for glob, _right in shown)}{rest}: ни один файл модуля не подошёл, от модели это ничего не закрывает",
                         "путь пишется от корня проекта" + (f", замените: {right}" if right else "; проверьте его")))
    root, folder = str(module.get("root") or "."), str(inventory["module"])
    lost = [f"paths.{key}" for key in ("include", "context") if paths.get(key)]
    if lost and root.strip("/") != folder:
        rows.append(_row("context:root", CASES, "WARN", f"папка модуля в .skillsrc записана «{shown_word(root, '.skillsrc: root модуля')}», а на диске она «{folder}»: {' и '.join(lost)} не действу{'ют' if len(lost) > 1 else 'ет'}",
                         f"запишите в .skillsrc root модуля так: «{folder}»"))
    return rows


def check_context(project: Path, module: Mapping[str, Any], docs: Sequence[str], inventory: Mapping[str, Any], target: str | None = None, cases: str | None = None,
                  entries: Sequence[Mapping[str, str]] = (), cases_only: bool = False) -> list[dict[str, Any]]:
    """The rows of what will not go to the model and why — the stops of the task documents (one for each document the inventory does not hold) and of the context filter of ``scan``,
    the same functions."""
    root = Path(project).resolve()
    module_root = (root / str(module.get("root") or ".")).resolve()
    try:
        _kept, skipped, _budget, templates = run_scan.context_preview(inventory, root, module_root, list(docs) or None, target, cases, cases_only,
                                                                             (module.get("stack") or {}).get("language") == "documents")
    except project_inventory.ContextStop as stop:
        return [stop_of(stop, {"CONTEXT_FILE_TOO_LARGE": "context:too-large"}.get(stop.code, "context:" + stop.code.removeprefix("CONTEXT_").casefold().replace("_", "-")))]
    except cases_scope.ScopeSourceError as error:  # scan stops on the same delta file
        return [verdict("context:scope", "STOP", "SNAPSHOT_DOCS", str(error), run_scan.scope_fix(error))]
    except run_scan.HostStop as stop:
        if stop.code == "TASK_DOC_OUTSIDE_CONTEXT" and (left_out := run_scan.left_out_documents(inventory, entries, root)):  # scan raises the first of them, ready says every one
            return [_outside_row(path, each) for path, each in left_out]
        return [stop_of(stop, {"TASK_DOC_OUTSIDE_CONTEXT": "docs:outside", "SOURCE_TARGET_INVALID": "context:target", "OPENSPEC_SOURCE_CONFLICT": "context:openspec"}.get(stop.code, "context:selection"))]
    summary = project_inventory.skipped_summary(skipped)
    large = [_row("context:large", CASES, "WARN", project_inventory.large_sources_words(rows), project_inventory.LARGE_ADVICE)] if (rows := project_inventory.large_sources(skipped)) else []
    reasons = left_out_words(summary["by_reason"])
    message = (f"модели не пойдут {summary['files']} файлов, {summary['bytes']} Б: {reasons}" if summary["files"] else "в контекст модели идёт всё отобранное")
    if templates["paths"]:
        shown = ", ".join(templates["paths"][:5]) + (f" и ещё {len(templates['paths']) - 5}" if len(templates["paths"]) > 5 else "")
        message += f"; из кода --target подтянуты шаблоны: {len(templates['paths'])} файлов, {templates['bytes']} Б ({shown}) — код называет их по имени"
    if (lost := templates["unfound"]) is not None:
        return [_row("context:selection", CASES, "WARN", f"{message}; код называет шаблоны ({', '.join(lost['suffixes'])}), но файл не найден по имени: таких файлов вне --target: {lost['files']} ({lost['bytes']} Б)",
                    "расширьте --target до общего родителя (например --target src/main): так шаблоны войдут целиком", summary), *large]
    return [_row("context:selection", CASES, "OK", message, None, summary), *large]


def lowering(project: Path, module: Mapping[str, Any], inventory: Mapping[str, Any] | None = None) -> list[dict[str, str]]:
    """Every reason a run asked for ``local-pilot-v1`` goes as ``cases-only-v1``: ``[{"id", "reason", "message", "fix"}]`` — the module has tests only and no address of the stand, the
    build is not ready, the files the baseline cannot bind (one row each).  ``reason`` is what the run records (``skipped_reason``), ``message`` what ``ready`` prints.  The inventory
    is the plan's: without it the files are looked for in an inventory of their own, and only when nothing has been found before."""
    found: list[dict[str, str]] = []
    if (module.get("paths") or {}).get("context") and not module.get("service_url_env"):  # the tests call an application the package does not start
        found.append({"id": "test:level", "reason": "модуль только с тестами: приложение поднимает человек, адрес стенда не объявлен",
                      "message": f"у модуля {_id(module)} есть paths.context, но нет service_url_env: {BUILD_FAILS_TO_CASES}",
                      "fix": f"если нужны автотесты против стенда — впишите в .skillsrc у модуля {_id(module)} service_url_env: <ИМЯ> — переменную "
                             "окружения с адресом поднятого стенда"})
    facts = execution_facts(project, module)
    if not facts["ready"]:
        found.append({"id": "execution:build", "reason": str(facts["reason"]), "message": f"сборка не готова: {facts['reason']}; без неё {BUILD_FAILS_TO_CASES}", "fix": str(facts["fix"])})
    if inventory is not None:
        blockers = project_inventory.baseline_blockers(Path(project).resolve(), inventory, module, PROFILE_LOCAL_PILOT)
    else:
        blockers = [] if found else run_scan.scan_baseline_blockers(project, module)
    found += [{"id": f"execution:baseline:{blocker['file']}", "reason": f"{blocker['file']}: {blocker['reason']}", "message": f"{blocker['file']}: {blocker['reason']}; {BUILD_FAILS_TO_CASES}",
               "fix": blocker["fix"]} for blocker in blockers]
    return found


def skipped_of(found: Sequence[Mapping[str, str]]) -> dict[str, str]:
    """What the run records of the lowering: the first reason (the files the baseline cannot bind are one reason, said together), as ``scan`` has always said it."""
    first = [row for row in found if row["id"].startswith("execution:baseline:")] if found[0]["id"].startswith("execution:baseline:") else [found[0]]
    return {"reason": "; ".join(row["reason"] for row in first), "fix": "; ".join(row["fix"] for row in first)}


def mode_stop(module: Mapping[str, Any], project: Path | None = None) -> tuple[str, str, str, str] | None:
    """``(code, text, fix, cause)`` of the request a module cannot be run in at all — documents only, a language with no autotests: refused, not lowered.  *project*: a documents module of
    its ``.skillsrc`` is told apart where the project has a build (``_outdated``)."""
    if (module.get("stack") or {}).get("language") == "documents":
        if project is not None and (outdated := _outdated(project, module)):
            return outdated
        return "NO_BUILD_MODULE", NO_BUILD_MODULE_TEXT, NO_BUILD_MODULE_FIX, ""
    said = _no_autotest_said(module)
    return None if said is None else ("NO_AUTOTEST_LANGUAGE", said[0], said[1], "")


def mode_verdicts(project: Path, module: Mapping[str, Any], profile: str, requested: str, inventory: Mapping[str, Any] | None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The mode the run goes in: ``{"profile", "requested", "skipped": {reason, fix} | None, "stopped"}`` and the rows that say why it is not the one asked for."""
    mode: dict[str, Any] = {"profile": profile, "requested": requested, "skipped": None, "stopped": False}
    if profile != PROFILE_LOCAL_PILOT:
        return [], mode
    if (stop := mode_stop(module, project)) is not None:
        mode["stopped"] = True
        return [verdict("execution:build", "STOP", *stop[:3], cause=stop[3])], mode
    found = lowering(project, module, inventory)
    if not found:
        return [_row("execution:build", EXECUTION, "OK", "сборка и тесты модуля готовы")], mode
    mode.update(profile=PROFILE_CASES_ONLY, skipped=skipped_of(found))
    return [_row(row["id"], EXECUTION, "WARN", row["message"], row["fix"]) for row in found if row["id"] != "test:level"], mode  # the row of the level said it already


def notes_of(project: Path, profile: str, selected: Mapping[str, Any] | None, mode: Mapping[str, Any], accept_self_review: bool = False) -> list[dict[str, Any]]:
    """The reference rows of a request that nothing stops (level OK, never a warning): the shared data, the freeze of the files after ``scan``, the review in a fresh context
    (not said where the review in the same session is accepted: by the flag of the request, or by ``review.self`` of ``.skillsrc``, said in its own words)."""
    rows = []
    if selected is not None and (shared := check_shared_data(selected)) is not None:
        rows.append(shared)
    if profile == PROFILE_LOCAL_PILOT and stages.stops_on_drift(mode["profile"]):
        freeze = ("после scan не меняйте файлы проекта и .skillsrc до finish или ingest: иначе materialize закроет прогон, "
                  "а ingest остановится на дрейфе; вернуть файлы или начать новый scan")
    else:  # PT2: the cases-only profile has no execution
        freeze = ("после scan не меняйте файлы проекта и .skillsrc до finish: прогон идёт по снимку на момент scan, а изменённый файл "
                  "контекста остановит шаг; чтобы учесть изменения, начните новый scan")
    rows.append(_row("run:freeze", CASES, "OK", freeze))

    if skillsrc_manifest.skillsrc_review_self(project):  # the project has answered once, in .skillsrc
        rows.append(_row("review:isolation", CASES, "OK", "в .skillsrc review.self: true — ревью в той же сессии принимается с пометкой SELF, "
                         "вопрос не задаётся (свежий контекст всё равно лучше)"))
    elif not accept_self_review:
        rows.append(_row("review:isolation", CASES, "OK", "ревьюер кейсов нужен в свежем контексте: отдельный субагент или вызов без истории генерации"))
    return rows


def request_of(project: Path, typed: Sequence[str], profile: str | None, module: str | None, target: str | None, cases: str | None, reference: str | None,
               defect: str | None = None) -> Any:
    """The request as the namespace of the flags of ``scan`` (``run_scan._scan_request`` reads it)."""
    return types.SimpleNamespace(project=str(project), docs=list(typed), profile=profile or PROFILE_LOCAL_PILOT, module=module, target=target, cases=cases, reference=reference,
                                 **({"defect": defect} if defect else {}))


def build_plan(project: Path, docs: Sequence[str], *, profile: str | None = None, module: str | None = None, target: str | None = None,
               cases: str | None = None, reference: str | None = None, full: bool = True, accept_self_review: bool = False, defect: str | None = None,
               check: str | None = None) -> dict[str, Any]:
    """The plan of ``scan`` for a request — only reads (nothing is written, no process is started).  ``full``: also what ``ready`` alone stops on (the questions of ``.skillsrc``,
    its drift from the project); ``scan`` leaves them to its own questions, so a stop of the plan made for ``scan`` always has its code.

    Returns ``verdicts`` (rows with ``id``, ``block``, ``level``, ``message``, ``fix``; a stop with a ``code`` is a refusal of ``scan``), ``notes`` (reference rows), ``profile`` (of
    the request, as the package can do it), ``mode`` (what the run goes in), ``docs`` (the files of ``--docs``), ``cases`` (what ``check_cases`` gave), ``inventory``, ``module``.
    A check (*check*: ``scan --check``) of an OpenSpec change reads no code: with no ``module`` named the plan takes one and says it in ``module_taken``.
    Several modules and none named: the one the paths of the request name is taken and said in ``module_by_path`` (``module_by_path``).
    A fault of the package is no verdict: it is raised, and ``ready`` and ``scan`` each say it in their own way."""
    project = Path(project).resolve()
    requested = profile or execution_gate.default_profile()  # what this package can do
    effective, refused = execution_gate.resolve_profile(profile or None)  # "" is no profile; a refused profile runs as cases-only: no execution rows
    plan: dict[str, Any] = {"verdicts": [], "notes": [], "profile": effective, "requested_profile": requested, "typed": list(docs), "docs": list(docs), "cases": None, "defect": None,
                            "inventory": None, "inventory_key": None, "module": None, "paths": [], "excludes": (), "halt": None,
                            "mode": {"profile": effective, "requested": requested, "skipped": None, "stopped": False}}
    out: list[dict[str, Any]] = plan["verdicts"]
    if missing := run_scan.project_not_found(project):  # one row, not the stops of docs, .skillsrc and module the absent folder would give
        plan["halt"] = "project"
        out.append(stop_of(missing, "project"))
        return plan
    token = run_store.CLOSURE_CACHE.set({}) if run_store.CLOSURE_CACHE.get() is None else None  # the files of the request are read once for the stages that follow
    state: dict[str, Any] = {"docs": list(docs), "full": full, "asked_defect": defect, "check": check}
    try:
        _stages(plan, state, project, docs, (requested, effective, refused), module, target, cases, reference, full, accept_self_review)
        if full and plan["module"] is None:  # where no inventory says it, the documents are judged on the files themselves
            out.extend(early_document_verdicts(project, state))
        said: set[tuple[str, str, Any]] = set()  # a stop is said once for an input: the same code about the same path
        for row in list(out):
            key = (row["id"], row.get("code"), (row.get("details") or {}).get("path"))
            if row["level"] == "STOP" and row.get("code") and key in said:
                out.remove(row)
            elif row["level"] == "STOP" and row.get("code"):
                said.add(key)
        if _csv_not_promised(project, plan):  # one file, one answer: no «scan takes it» beside the refusal of the inventory
            out[:] = [row for row in out if not (row["id"] == "cases" and row["level"] == "OK")]
    finally:
        if token is not None:
            run_store.CLOSURE_CACHE.reset(token)
    return plan


def _csv_not_promised(project: Path, plan: Mapping[str, Any]) -> bool:
    """Whether the row «scan --cases takes it» would say what the inventory does not: it has refused the CSV, or none is built and the rules of places leave the file out."""
    if not plan["cases"]:
        return False
    if any(row["id"] == "cases:inventory" for row in plan["verdicts"]):
        return True
    return plan["inventory"] is None and run_scan.csv_place_reason(project, plan["cases"][0]) is not None


def _stages(plan: dict[str, Any], state: dict[str, Any], project: Path, docs: Sequence[str], profiles: tuple[str, str, str | None], module: str | None, target: str | None,
            cases: str | None, reference: str | None, full: bool, accept_self_review: bool) -> None:
    """The stages of the plan in the order of ``scan``; a stage that stops the rest ends the plan."""
    requested, effective, refused = profiles
    out: list[dict[str, Any]] = plan["verdicts"]
    if refused:
        out.append(verdict("profile", "STOP", "PROFILE_NOT_IN_PACKAGE", refused, _fix("PROFILE_NOT_IN_PACKAGE")))
    if (unsafe := run_store.run_root_problem(project)) is not None:
        out.append(verdict("run_root", "STOP", "RUN_ROOT_UNSAFE", unsafe[0], unsafe[1] or _fix("RUN_ROOT_UNSAFE")))
    request = request_of(project, docs, requested, module, target, cases, reference, state.get("asked_defect"))
    out.extend(request_verdicts(project, docs, cases, reference, state, request))
    plan["docs"], plan["cases"], plan["defect"] = state.get("docs", list(docs)), state.get("cases"), state.get("defect")
    if state.get("halt"):
        plan["halt"] = "command"
        return
    cases_rel = plan["cases"][0] if plan["cases"] else None
    # the documents the inventory judges: those of the request; where they do not read as a set, those that read each alone (ready only: scan has refused by then)
    state["inventory_docs"] = (named_docs.expand_docs(project, state["each_docs"]) if state.get("each_docs") else []) if state.get("docs_stop") else state["docs"]
    state["inventory_entries"] = state.get("entries") or state.get("each_entries") or []
    out.extend(preflight_verdicts(project, state, cases_rel, reference))
    if module is None and state.get("check") == "doc" and not state.get("docs_stop"):
        try:
            if change_check.of_docs(project, plan["docs"]):
                module = plan["module_taken"] = default_module(project)
        except ValueError:  # a change named beside another document: the command refuses it
            pass
    discovery, by_path, held = None, None, None
    if module is None and not state.get("docs_stop"):
        try:
            if (project / ".skillsrc").is_file():
                held = _modules(project)
            else:
                discovery = discover_project.discover_project(project, docs=_docs_rels(project, plan["docs"]), cases_only=requested != PROFILE_LOCAL_PILOT)
            # where the module decides where the tests go, for a check, and after a check that took a module by itself, the root is not taken by a document alone
            root_by_document = (requested != PROFILE_LOCAL_PILOT or _root_alone_takes_tests(_found_modules(project, held, discovery))) and not state.get("check") and not skillsrc_manifest.module_unasked(project)
            by_path = module_by_path(project, plan["docs"], target, discovery, root_by_document, held)
        except (OSError, ValueError):  # a project or a .skillsrc that does not read: the stages below say it
            pass
    if by_path is not None:
        module, target = plan["module_by_path"], plan["target"] = by_path[0], by_path[2]
        held = held if any(str(item["id"]) == module for item in held or ()) else None  # a module the file lacks is added by the reading that is asked for it
    skillsrc_stopped = any(row["level"] == "STOP" and row["id"] == "skillsrc" for row in out)
    if full and not skillsrc_stopped:
        try:
            out.extend(check_skillsrc(project, module, requested == PROFILE_LOCAL_PILOT, target, discovery))
        except skillsrc_manifest.SkillsrcError as error:
            out.append(stop_of(error, "skillsrc"))
        except (OSError, ValueError) as error:  # a file that does not read, an answer init cannot give
            out.append(_row("skillsrc", CASES, "STOP", f"{type(error).__name__}: {shown_word(error, '.skillsrc: текст ошибки разбора')}", _init_command(project, module, requested == PROFILE_LOCAL_PILOT, target)))
    no_module = any(row["id"] == "skillsrc" and (row.get("details") or {}).get("no_module") for row in out)  # the skillsrc row said it; no second stop
    if skillsrc_stopped or no_module:
        return
    samples: list[str] = []
    try:
        module_row, selected = check_module(project, module, requested == PROFILE_LOCAL_PILOT, target, samples, discovery, held)
        if by_path is not None and module_row["level"] == "OK":
            module_row = {**module_row, "message": f"{module_row['message']} — взят {by_path[1]}; нужен другой — назовите его агенту"}
    except (OSError, ValueError) as error:  # .skillsrc that does not read, a question of init no answer is given to: the questions of .skillsrc are ready's, scan asks its own
        if not full:
            plan["halt"] = "module"
            return
        said = "модуль назвать нельзя, пока нет ответа на вопрос строки skillsrc" if isinstance(error, init_skillsrc.NeedsInput) else f".skillsrc не читается: {type(error).__name__}: {shown_word(error, '.skillsrc: текст ошибки разбора')}"
        module_row, selected = _row("module", CASES, "STOP", said, _init_command(project, module, requested == PROFILE_LOCAL_PILOT, target)), None
    out.append(module_row)
    if samples:
        out.append(_row("build:samples", CASES, "WARN", "; ".join(samples[:5]) + (f" …и ещё {len(samples) - 5}" if len(samples) > 5 else ""),
                        "если это настоящий модуль, поправьте файл или объявите модуль в .skillsrc"))
    plan["module"] = selected
    if selected is None:
        return
    if execution_gate.execution_available():  # the level is a fact of mode B; the cases-only delivery has no autotests to run
        out.append(check_test_level(selected))
        if requested == PROFILE_LOCAL_PILOT:
            out.extend(_framework_rows(project, selected))
    inventory, mode_rows = None, None
    try:
        rows, inventory = check_scan(project, selected, state["inventory_docs"], cases_rel, state)
        out.extend(rows)
        plan["inventory"], plan["inventory_key"] = inventory, state.get("inventory_key")
        if inventory is not None:
            plan["paths"] = [str(item["project_path"]) for item in inventory.get("files", [])]
            out.extend(foreign_stack_rows(selected, plan["paths"], project, target))
            if full:  # the scope of a change (the openspec baseline row) is a row of ready
                plan["excludes"] = project_inventory.skillsrc_exclude(project, (project / str(selected.get("root") or ".")).resolve())
            mode_rows, plan["mode"] = mode_verdicts(project, selected, effective, requested, inventory)  # before the context: a run of cases only leaves a large source out
            if not state.get("docs_stop") or state["inventory_docs"]:
                out.extend(check_context(project, selected, state["inventory_docs"], inventory, target, cases_rel, entries=state["inventory_entries"],
                                         cases_only=plan["mode"]["profile"] == PROFILE_CASES_ONLY))
            out.extend(check_closed(selected, inventory))
    except (project_inventory.InventoryError, ValueError, OSError) as error:  # the stop scan makes on the same error
        if any(row["level"] == "STOP" and row["id"].startswith("docs") for row in out):
            pass  # the document has its stop: not said twice
        elif isinstance(error, ValueError) and json_cli.error_code_prefix(str(error)):  # a refusal with its own code: the code and fix scan takes it by
            out.append(stop_of(error, "scan"))
        else:
            out.append(verdict("scan", "STOP", "INVENTORY_INVALID", run_scan.inventory_invalid_detail(error), _fix("INVENTORY_INVALID")))
    if mode_rows is None:
        mode_rows, plan["mode"] = mode_verdicts(project, selected, effective, requested, inventory)
    out.extend(mode_rows)
    if full and not any(row["id"] == "context:openspec" and row["level"] == "STOP" for row in out):  # a row of ready; beside the stop of a MODIFIED the warning only confuses
        out.extend(check_openspec_base(project, list(docs), plan["paths"], bool(cases), plan["excludes"], state))
    language = (selected.get("stack") or {}).get("language") if isinstance(selected.get("stack"), Mapping) else None
    out.extend(check_size(project, list(docs), plan["mode"]["profile"] == PROFILE_LOCAL_PILOT and not plan["mode"]["stopped"], language, state))
    plan["notes"] = notes_of(project, effective, selected, plan["mode"], accept_self_review)


def _fix(code: str) -> str | None:
    return fixes.fix_for(code)


def refusals(plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The stops of the plan that ``scan`` refuses with, in the order of the plan."""
    return [row for row in plan["verdicts"] if row["level"] == "STOP" and row.get("code")]


def refusal_payload(row: Mapping[str, Any]) -> dict[str, Any]:
    """The answer of ``scan`` to a stop of the plan (before a run is made)."""
    return {"status": "error", "stage": "scan", "reason": row["code"], "code": row["code"], "detail": row["detail"], "message": row["detail"], **({"fix": row["fix"]} if row.get("fix") else {}),
            **({name: row[name] for name in ("cause", "rule") if row.get(name)})}


def plan_note_rows(plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The reference rows of the plan as ``scan`` prints them (``plan_notes``): ``id``, ``message`` and the ``fix`` when there is one."""
    return [{key: row[key] for key in ("id", "message", "fix") if row.get(key)} for row in plan["notes"]]
