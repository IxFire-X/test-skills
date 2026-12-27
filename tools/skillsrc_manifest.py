"""Validation and normalization for portable ``.skillsrc`` manifests."""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import json
import os
import re
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Mapping, Sequence

try:
    from tools.confined_output import atomic_write_confined_bytes_at_root, read_confined_bytes, remove_confined_bytes_if_equal
    from tools.confined_output import is_reparse as _is_reparse
    from tools.schema_engine import Draft202012Validator
    from tools.schema_validation import StrictJsonError, loads_json_strict
    from tools.secret_rules import shown_word
except ImportError:  # direct execution from tools/
    from confined_output import atomic_write_confined_bytes_at_root, read_confined_bytes, remove_confined_bytes_if_equal
    from confined_output import is_reparse as _is_reparse
    from schema_engine import Draft202012Validator
    from schema_validation import StrictJsonError, loads_json_strict
    from secret_rules import shown_word


class SkillsrcError(ValueError):
    def __init__(
        self,
        code: str,
        message: str,
        details: list[dict[str, object]] | None = None,
        fix: str | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.details = details or []
        self.fix = fix


def _unreadable(problem: str) -> SkillsrcError:
    return SkillsrcError("skillsrc_unreadable", f"SKILLSRC_UNREADABLE: {problem}",
                         fix="положите .skillsrc обычным файлом в корень проекта (не каталогом, junction или ссылкой) и начните новый прогон: scan --new-run")


_UNASKED = b"the module was taken by a check that reads no code\n"


def _unasked_mark(project: Path) -> tuple[Path, Path, Path]:
    root = Path(project).resolve()
    return root, root / ".pilot-runs", root / ".pilot-runs" / "init" / "module-not-asked"  # not a key of the file: an older package reads it as before


def module_unasked(project: Path) -> bool:
    """True after a run that reads no code took a module of a project that had no ``.skillsrc``: what it wrote is no person's choice, the next run asks for the module."""
    try:
        return read_confined_bytes(*_unasked_mark(project)) == _UNASKED
    except (OSError, ValueError):
        return False


def mark_module_unasked(project: Path, unasked: bool) -> None:
    """Keep or drop what :func:`module_unasked` reads."""
    if unasked:
        atomic_write_confined_bytes_at_root(*_unasked_mark(project), _UNASKED)
    else:
        remove_confined_bytes_if_equal(*_unasked_mark(project), _UNASKED)


def load_skillsrc(path: Path, schema_path: Path | None = None) -> dict[str, Any]:
    """Load a JSON manifest and validate it against the bundled schema.  A ``.skillsrc`` that is a link is refused: a file of the project is read as it lies, never through a link."""
    if path.name == ".skillsrc" and _is_reparse(path):
        raise _unreadable(".skillsrc — не обычный файл (каталог, junction или ссылка)")
    return parse_skillsrc_bytes(path.read_bytes(), schema_path, project=path.parent if path.name == ".skillsrc" else None)


_TEST_LEVELS = ("in-process", "stand")


def module_test_level(module: Mapping[str, Any]) -> tuple[str, str] | None:
    """``(level, source)`` of a module's autotests — ``declared`` by ``test.level``, else ``derived`` by the old rule (a module that
    reads the sources of an application it does not start, ``paths.context``, is a ``stand``; any other is ``in-process``).  None when
    the module has no ``test`` block (documents): there is nothing to run, so no level."""
    test = module.get("test")
    if not isinstance(test, Mapping):
        return None
    declared = test.get("level")
    if declared in _TEST_LEVELS:
        return str(declared), "declared"
    return ("stand" if (module.get("paths") or {}).get("context") else "in-process"), "derived"


def level_derived_note(module: Mapping[str, Any]) -> tuple[str, str] | None:
    """``(what, fix)`` when the level of the module's autotests is derived, not declared — the fix names the key and the value to write."""
    found = module_test_level(module)
    if found is None or found[1] != "derived":
        return None
    value, name = found[0], shown_word(module.get("id"), ".skillsrc: id модуля")
    why = "есть paths.context: исходники приложения лежат отдельно" if value == "stand" else "paths.context нет"
    fix = f"укажите в .skillsrc у модуля {name} test.level: {value}"
    if value == "in-process":
        fix += "; если тесты ходят в поднятый стенд — test.level: stand и service_url_env: <ИМЯ> (переменная окружения с адресом стенда)"
    return f"уровень автотестов модуля {name} выведен ({value}: {why})", fix


PARTS_AT_ONCE_MAX = 10  # the parts of the marker that go at the same time: up to ten subagents were seen to run together, which is an observation and not a measure


def _validate_parts_at_once(document: Mapping[str, Any]) -> None:
    """``limits.parts_at_once`` is 1..``PARTS_AT_ONCE_MAX``: another number is refused where the file is read, with its key, its range and the way out — a limit over its bound has no message of its own in the schema."""
    limits = document.get("limits")
    value = limits.get("parts_at_once") if isinstance(limits, Mapping) else None
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)) or 1 <= value <= PARTS_AT_ONCE_MAX:
        return  # absent, or not a number (the schema says what it is)
    cause = f"limits.parts_at_once: {value} — частей разметки и пачек генератора разом от 1 до {PARTS_AT_ONCE_MAX}, без ключа — по пять частей и по одной пачке"
    raise SkillsrcError("schema_invalid", cause, [{"path": "/limits/parts_at_once", "message": cause}],
                        fix=f"причина: {cause}. Поставьте в limits.parts_at_once число от 1 до {PARTS_AT_ONCE_MAX} или уберите ключ; остальное в файле оставьте как есть")


def _validate_test_levels(document: Mapping[str, Any]) -> None:
    """A declared ``test.level`` must agree with the keys that say the same: ``stand`` has the address of its stand
    (``service_url_env``), ``in-process`` has neither it nor ``paths.context``.  A derived level is never refused here."""
    for module in document.get("modules") or []:
        if not isinstance(module, Mapping) or not isinstance(module.get("test"), Mapping) or module["test"].get("level") not in _TEST_LEVELS:
            continue
        level, name = module["test"]["level"], shown_word(module.get("id"), ".skillsrc: id модуля")
        has_env, has_context = bool(module.get("service_url_env")), bool((module.get("paths") or {}).get("context"))
        if level == "stand" and not has_env:
            raise SkillsrcError("test_level_conflict", f"модуль {name}: test.level: stand, но service_url_env не задан",
                                [{"path": "/modules", "id": name}],
                                fix=f"у модуля {name} укажите service_url_env: <ИМЯ> — переменную окружения с адресом поднятого стенда, "
                                    "или test.level: in-process, если стенд не нужен")
        if level == "in-process" and (has_env or has_context):
            keys = " и ".join(key for key, present in (("service_url_env", has_env), ("paths.context", has_context)) if present)
            raise SkillsrcError("test_level_conflict", f"модуль {name}: test.level: in-process, но заданы {keys}",
                                [{"path": "/modules", "id": name}],
                                fix=f"у модуля {name} уберите {keys} или укажите test.level: stand (с service_url_env)")


NAME_FIELDS = ("{система}", "{требование}", "{название}")  # what the template of the name of a case may hold (``projection.zephyr.name_template``)
_KNOWN_FIELDS = "можно {система}, {требование}, {название}"
_FIELD_WORD = re.compile(r"[^\W\d_]{1,20}")
_BRACED = re.compile(r"\{([^{}]*)\}")


def name_template_problem(template: str, system: str) -> str | None:
    """Why *template* is no template of the name of a case — the text goes to the person — or None: only the three fields, ``{название}`` once, and ``{система}`` only with a system.
    A word in the braces is named when it is a word of letters, nothing else of the person's text is said back."""
    rest = template
    for field in NAME_FIELDS:
        rest = rest.replace(field, "")
    if "{" in rest or "}" in rest:
        stray = _BRACED.search(rest)
        if stray and _FIELD_WORD.fullmatch(stray.group(1)):
            return f"поле «{{{stray.group(1)}}}» в шаблоне названия неизвестно; {_KNOWN_FIELDS}, и {{название}} нужно ровно одно"
        return f"в шаблоне названия «{{» и «}}» стоят только в полях: {_KNOWN_FIELDS}"
    if template.count("{название}") != 1:
        return "в шаблоне названия должно быть ровно одно {название}"
    if "{требование}{название}" in template or "{название}{требование}" in template:
        return "в шаблоне названия {требование} и {название} не должны стоять вплотную: между ними нужен пробел или знак"
    if "{система}" in template and not system:
        return "в шаблоне есть {система}, а projection.zephyr.system не задан: впишите название системы так, как его пишет ваша команда"
    return None


def _zephyr_settings(document: Mapping[str, Any]) -> Mapping[str, Any]:
    zephyr = (document.get("projection") or {}).get("zephyr")
    return zephyr if isinstance(zephyr, Mapping) else {}


def _one_space(value: Any) -> str:
    """A value of the setting with its blanks, tabs and line ends told as one space; none (``null``) is empty."""
    return " ".join(value.split()) if isinstance(value, str) else ""


_NAME_LIMITS = (("name_template", 120), ("system", 40))


def _setting_problem(zephyr: Mapping[str, Any]) -> tuple[str, str] | None:
    """``(field, why)`` of the first thing wrong with the setting of the name, or None: a field that is no string, one that is too long, a system with braces, a template that cannot be filled.
    The text goes to the person; nothing of the values is said back.  An empty or ``null`` field is no setting."""
    for field, limit in _NAME_LIMITS:
        value = zephyr.get(field)
        if value is not None and not isinstance(value, str):
            return field, "нужна строка"
        if len(_one_space(value)) > limit:
            return field, f"длиннее {limit} знаков"
    system, template = _one_space(zephyr.get("system")), _one_space(zephyr.get("name_template"))
    if "{" in system or "}" in system:
        return "system", "в названии системы нет места фигурным скобкам"
    problem = name_template_problem(template, system) if template else None
    return ("name_template", problem) if problem else None


def name_setting_refusal(zephyr: Mapping[str, Any]) -> SkillsrcError | None:
    """The refusal a setting of the name deserves — its field and its cause, a fix that says nothing of renaming the file — or None where it can be used."""
    found = _setting_problem(zephyr)
    if found is None:
        return None
    field, problem = found
    cause = f"projection.zephyr.{field}: {problem}"
    return SkillsrcError("schema_invalid", cause, [{"path": f"/projection/zephyr/{field}", "message": problem}],
                         fix=f"причина: {cause}. Исправьте это поле в .skillsrc или уберите его: без name_template названия кейсов не меняются; остальное в файле оставьте как есть")


def _validate_projection_name(document: Mapping[str, Any]) -> None:
    """A setting of the name that cannot be used is refused where the file is read — by ``ready``, ``scan`` and every other reader — with its field and its cause."""
    refusal = name_setting_refusal(_zephyr_settings(document))
    if refusal is not None:
        raise refusal


def name_setting(project: Path, *, frozen: bool | None = None) -> tuple[str, str] | None:
    """``(template, system)`` of the name of a case from the ``.skillsrc`` of *project*, their blanks told as one space; None where there is no file or no template (off: the names stay
    what they were).  The system is empty where the template does not use it.  The file is read as the other readers read it: a link, a directory or an unreadable file in its place is
    refused (``skillsrc_file_problem``), and *frozen* — whether its bytes are those the run froze at ``scan`` (``frozen_skillsrc_matches``; None where that cannot be told) — False is a drift."""
    path = Path(project) / ".skillsrc"
    if (problem := skillsrc_file_problem(path)) is not None:
        raise _unreadable(problem)
    if not path.is_file():
        return None
    if frozen is False:
        raise SkillsrcError("skillsrc_drift", ".skillsrc изменён после scan: название кейсов читается из того файла, который прогон заморозил",
                            fix="верните .skillsrc, каким он был при scan, или начните новый прогон: scan --new-run (новое значение возьмёт он)")
    zephyr = _zephyr_settings(load_skillsrc(path))
    template = _one_space(zephyr.get("name_template"))
    return (template, _one_space(zephyr.get("system")) if "{система}" in template else "") if template else None


def skillsrc_file_problem(path: Path) -> str | None:
    """Why *path* cannot be read as ``.skillsrc`` — a directory, a junction or a link (the file must lie in the project itself),
    or an unreadable one; None when it is absent or a regular readable file."""
    import stat

    try:
        details = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as error:
        return f".skillsrc не читается ({type(error).__name__})"
    if stat.S_ISLNK(details.st_mode) or getattr(details, "st_file_attributes", 0) & 0x400 or not stat.S_ISREG(details.st_mode):
        return ".skillsrc — не обычный файл (каталог, junction или ссылка)"
    try:
        with open(path, "rb"):
            pass
    except OSError as error:
        return f".skillsrc не читается ({type(error).__name__})"
    return None


COMMENTS_MESSAGE = ".skillsrc — JSON с комментариями: JSON их не допускает"
COMMENTS_FIX = ("уберите комментарии (`//…` и `/* … */`) из .skillsrc, остальное оставьте как есть: файл не YAML, переименовывать его и переносить "
                "из него нечего")


def _strip_json_comments(text: str) -> str:
    """``text`` without the ``//…`` and ``/* … */`` comments that stand outside the strings; one pass."""
    out: list[str] = []
    position, size, in_string = 0, len(text), False
    while position < size:
        char = text[position]
        if in_string:
            out.append(char)
            if char == "\\":
                out.append(text[position + 1:position + 2])
                position += 1
            elif char == '"':
                in_string = False
            position += 1
        elif char == '"':
            in_string = True
            out.append(char)
            position += 1
        elif text.startswith("//", position):
            end = text.find("\n", position)
            position = size if end < 0 else end
        elif text.startswith("/*", position):
            end = text.find("*/", position + 2)
            position = size if end < 0 else end + 2
            out.append(" ")
        else:
            out.append(char)
            position += 1
    return "".join(out)


def json_with_comments(text: str) -> bool:
    """A text that is JSON once its comments are cut — it has some, and what is left opens an object or an array.  It is no YAML:
    the first character alone (``{``) does not tell, and a file that begins with ``//`` is not a YAML one."""
    source = text.removeprefix("\ufeff")
    stripped = _strip_json_comments(source)
    return stripped != source and stripped.lstrip()[:1] in ("{", "[")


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

    if json_with_comments(text):  # a file that begins with // is JSON with comments, not YAML
        return None
    lines, found, depth = text.splitlines(), [], None
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if depth is not None:  # the body of the key that was found: deeper lines, comments and blanks stay out of it
            if stripped and not stripped.startswith("#") and len(line) - len(line.lstrip()) > depth:
                found.append(f"  {shown_word(line.rstrip(), f'.skillsrc, строка {number}')[:200]}")
                continue
            depth = None
        match = _LEGACY_KEY_LINE.match(line)
        if match and match["key"] in _LEGACY_KEYS:
            found.append(f"{_LEGACY_KEYS[match['key']]} (строка {number}): {shown_word(line.strip(), '.skillsrc')[:200]}")
            depth = len(match["indent"].replace("-", " "))
    return found[:60]


def older_yaml_stop(lines: list[str], command: str) -> tuple[str, str, dict[str, Any]]:
    """``(message, fix, details)`` of the refusal of an older YAML ``.skillsrc``: *lines* are the settings to carry over (``legacy_yaml_keys``), *command* the
    printed command that writes the new file.  The one owner of these words: the plan of ``scan`` and the reader of the file say them alike."""
    keys = lines or ["в файле нет limits, review, service_url_env, paths.include, projection — переносить нечего"]
    return (".skillsrc в старом формате YAML: пакет читает JSON",
            "переименуйте .skillsrc в .skillsrc.yaml.bak, создайте новый: " + command + " --write; затем перенесите в него "
            "значения этих ключей (в JSON): " + " | ".join(keys), {"legacy_yaml_keys": keys})


def _legacy_yaml_row(project: Path | None) -> dict[str, Any] | None:
    """The message and the fix of an older YAML ``.skillsrc``, in Russian, as the plan of ``scan`` says them; None when the file is not one."""
    if project is None or (lines := legacy_yaml_keys(project)) is None:
        return None
    import sys  # only where the file is refused, as in ``_fix_text``

    from tools.command_text import HostStop, printed  # the same
    from tools.fixes import fix_for  # the same

    if (problem := skillsrc_file_problem(Path(project) / ".skillsrc")) is not None:  # a link or a file that does not open is said first, as the plan does
        return {"message": f"SKILLSRC_UNREADABLE: {problem}", "fix": fix_for("SKILLSRC_UNREADABLE")}
    try:
        python, where = printed(sys.executable), printed(project)
    except HostStop:  # a value no shell takes as it is: the template, as in ``_fix_text``
        python, where = "python", "<проект>"
    message, fix, _details = older_yaml_stop(lines, f"{python} -m tools.init_skillsrc --project {where}")
    return {"message": message, "fix": fix}


def skillsrc_review_self(project: Path) -> bool:
    """``.skillsrc`` ``review.self: true`` — the project admits a review in the same session at every run, so scan asks
    nothing.  A missing, unreadable or invalid manifest, a missing key or ``self: false`` is the question asked as before."""
    try:
        document = load_skillsrc(Path(project) / ".skillsrc")
    except (OSError, SkillsrcError):
        return False
    return (document.get("review") or {}).get("self") is True


def _fix_text(cause: str, project: Path | None) -> str:
    """Every refusal of a foreign ``.skillsrc`` says what is wrong (the key or the line) and how to get a valid one."""
    import sys

    from tools.command_text import HostStop, printed

    try:
        python, where = printed(sys.executable), (printed(project) if project is not None else "<проект>")
    except HostStop:  # a value no shell takes as it is: the template, not the value
        python, where = "python", "<проект>"
    return (f"причина: {cause}. Исправьте этот файл по схеме или переименуйте его в .skillsrc.bak и создайте новый: "
            f"{python} -m tools.init_skillsrc --project {where} --write (значения limits, review и другие перенесите из .bak)")


def _schema_cause(details: Sequence[Mapping[str, Any]]) -> str:
    """The first schema message that names a key or a type; the ones that repeat the whole document are left out."""
    for row in details:
        message = str(row.get("message", ""))
        if message and not message.startswith(("{", "[")):
            path = str(row.get("path", "/"))
            return f"{path if path != '/' else 'верхний уровень'}: {message[:200]}"
    return "файл не по схеме .skillsrc"


_VALUE_FAULTS = ("type", "enum", "const", "minimum", "maximum", "minLength", "maxLength")  # the faults of a value of a key (the others — a missing key, a key the file does not know — are faults of the shape)
_WANTED_KIND = {"integer": ("нужно", "целое число"), "number": ("нужно", "число"), "string": ("нужна", "строка"), "boolean": ("нужно", "true или false"), "array": ("нужен", "список"), "object": ("нужен", "объект")}
_RANGE_OF = {"limits.parts_at_once": (1, PARTS_AT_ONCE_MAX)}  # the range the code checks where the schema only says «a whole number»


def _key_name(path: Sequence[Any]) -> str:
    """``limits.parts_at_once``, ``modules[0].paths.source`` — the key as a person finds it in the file."""
    name = ""
    for step in path:
        name += f"[{step}]" if isinstance(step, int) else ("." if name else "") + str(step)
    return name


def _stands(value: Any, key: str) -> str:
    """What stands in the key, in words; the value itself only through ``shown_word`` (a value the rules read as a password or a token is hidden)."""
    place = f".skillsrc: ключ {key}"
    if value is None:
        return "пусто (null)"
    if isinstance(value, bool):
        return f"значение {'true' if value else 'false'}"
    if isinstance(value, str):
        word = shown_word(value, place)  # read whole by the rules of the secrets, then cut: a message is not the place of a long value
        return f"строка «{word if len(word) <= 80 or word != value else word[:79] + '…'}»"
    if isinstance(value, int):
        return f"число {shown_word(value, place)}"
    if isinstance(value, float):
        return f"дробное число {shown_word(value, place)}"
    return "список" if isinstance(value, list) else "объект"


def _wanted(schema: Mapping[str, Any], key: str, instance: Any = None) -> tuple[str, str]:
    """``(verb, words)`` of what must stand in the key, from the schema node of the key (the table «kind of the value -> words»); a number or a truth value where a string must stand is told to be one in quotes
    (``3.0`` is not the string «3.0», and «стоит число 5, а нужно только 5» says nothing)."""
    if key in _RANGE_OF:
        return "нужно", f"целое число от {_RANGE_OF[key][0]} до {_RANGE_OF[key][1]}"
    bare = isinstance(instance, (bool, int, float))
    if "enum" in schema:
        if bare and all(isinstance(item, str) for item in schema["enum"]):
            return "нужна", "строка, одна из: " + ", ".join(f'"{item}"' for item in schema["enum"]) + " (в кавычках)"
        return "нужно", "одно из: " + ", ".join(str(item) for item in schema["enum"])
    if "const" in schema:
        if bare and isinstance(schema["const"], str):
            return "нужна", f'строка "{schema["const"]}" (в кавычках)'
        return "нужно", f"только {schema['const']}"
    kind = schema.get("type")
    kind = kind if isinstance(kind, str) else kind[0] if isinstance(kind, list) and kind else ""
    verb, words = _WANTED_KIND.get(kind, ("нужно", "значение другого вида"))
    low, high = schema.get("minimum", schema.get("minLength")), schema.get("maximum", schema.get("maxLength"))
    if kind in ("integer", "number"):
        words += f" от {low} до {high}" if low is not None and high is not None else f" не меньше {low}" if low is not None else f" не больше {high}" if high is not None else ""
    elif kind == "string":
        words = f"строка от {low} до {high} знаков" if low is not None and high is not None else f"строка не длиннее {high} знаков" if high is not None else "непустая строка" if low else words
    elif kind == "array" and isinstance(schema.get("items"), Mapping) and schema["items"].get("type") == "string":
        words = "список строк"
    return verb, words


_KIND_KEYS = (("stack", "language"), ("stack", "build_tool"), ("test", "adapter_id"))  # the keys by which one kind of module (pip, gradle, maven with a wrapper, maven of the system) is told from another


def _tells_kind(fault: Any) -> bool:
    return fault.validator == "const" and tuple(str(step) for step in list(fault.absolute_path)[-2:]) in _KIND_KEYS


def _same_fault(left: Any, right: Any) -> bool:
    return list(left.absolute_path) == list(right.absolute_path) and left.validator == right.validator and left.message == right.message


def _faults(error: Any, shape: int | None = None) -> list[Any]:
    """The faults of a value under one error of the schema.  A choice of the schema (``oneOf``) is read through the branches the file fits and no other: a module is one of the kinds (pip, gradle, maven),
    and the fault of a branch of a kind that the module is not (``build_tool: only maven`` for a pip module) is no fault of the file.  A branch fits where none of its faults is of the keys that tell the kinds
    (``_KIND_KEYS``); of several that fit (the maven with a wrapper and the one of the system differ in the test only) the faults all of them have are said; where none fits the kind is not told, nothing is
    said, and the general refusal stands — a wrong key is worse than none.  ``shape``: the branch of the file as a whole (the older flat one or the one with modules) that the file says it is."""
    if not error.context:
        return [error] if error.validator in _VALUE_FAULTS and list(error.absolute_path) else []
    if error.validator != "oneOf":
        return [fault for child in error.context for fault in _faults(child)]
    branches: dict[Any, list[Any]] = {}
    for child in error.context:
        branches.setdefault(child.schema_path[0] if child.schema_path else None, []).append(child)
    if shape is not None:
        return [fault for child in branches.get(shape, []) for fault in _faults(child)]
    fitting = [faults for faults in ([fault for child in children for fault in _faults(child)] for children in branches.values()) if not any(_tells_kind(fault) for fault in faults)]
    return [fault for fault in fitting[0] if all(any(_same_fault(fault, other) for other in rest) for rest in fitting[1:])] if fitting else []


def _value_fault(document: Mapping[str, Any], errors: Sequence[Any]) -> SkillsrcError | None:
    """The refusal of the first key whose value is of the wrong kind or out of its range: the key, what stands in it, what must stand there, and the request to correct that key — the
    other settings of the file are not to be lost for one key.  The schema holds the file as one of two shapes (the older flat and the one with modules): the faults are those of the
    shape the file says it is (``version``), and in a module those of the kind of module it is (``_faults``).  None where no key has a wrong value or the key cannot be told (the general refusal)."""
    shape = 1 if str(document.get("version")) == "3.0" else 0
    found = [fault for error in errors for fault in _faults(error, shape if error.validator == "oneOf" and not list(error.absolute_path) else None)]
    if not found:
        return None
    error = min(found, key=lambda item: tuple(str(step) for step in item.absolute_path))
    key = shown_word(_key_name(list(error.absolute_path)), ".skillsrc: ключ")
    verb, wanted = _wanted(error.schema if isinstance(error.schema, Mapping) else {}, key, error.instance)
    cause = f"{key}: стоит {_stands(error.instance, key)}, а {verb} {wanted}"
    return SkillsrcError("schema_invalid", f".skillsrc: {cause}", [{"path": "/" + "/".join(map(str, error.absolute_path)), "message": cause}],
                         fix=f"причина: {cause}. Исправьте ключ {key} в .skillsrc: {verb} {wanted}. Остальные настройки файла не трогайте, переименовывать файл не нужно.")


def parse_skillsrc_bytes(data: bytes, schema_path: Path | None = None, *, project: Path | None = None) -> dict[str, Any]:
    """Parse and validate one exact UTF-8 manifest byte sequence; *project* is where the file lies, for the fix of an older YAML one.  The same bytes are
    checked once for a process (a command asks many times); each caller gets its own copy.  A refusal is not remembered."""
    return deepcopy(_parsed(data, schema_path or Path(__file__).resolve().parents[1] / "schemas" / "skillsrc.schema.json", project))


@lru_cache(maxsize=4)
def _parsed(data: bytes, schema_path: Path, project: Path | None) -> dict[str, Any]:
    try:
        source = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise SkillsrcError(
            "invalid_encoding",
            ".skillsrc must be UTF-8",
            [{"path": "/", "message": str(error)}],
            fix=_fix_text("файл не в UTF-8", project),
        ) from error
    try:
        document = loads_json_strict(source.removeprefix("\ufeff"))
    except StrictJsonError as error:
        if json_with_comments(source):
            raise SkillsrcError("invalid_json", COMMENTS_MESSAGE, [{"path": "/", "message": str(error)}], fix=COMMENTS_FIX) from error
        legacy = _legacy_yaml_row(project)
        cause = "файл пуст" if not source.strip() else f"это не JSON ({error})"
        raise SkillsrcError(
            "invalid_json",
            legacy["message"] if legacy else ".skillsrc must be one JSON object",
            [{"path": "/", "message": str(error)}],
            fix=legacy.get("fix") if legacy else _fix_text(cause, project),
        ) from error
    if not isinstance(document, dict):
        raise SkillsrcError("invalid_shape", ".skillsrc must be a mapping", fix=_fix_text("на верхнем уровне должен быть объект JSON {…}", project))

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    errors = sorted(
        Draft202012Validator(schema).iter_errors(document),
        key=lambda item: list(item.absolute_path),
    )
    if errors:
        details = [{"path": "/" + "/".join(map(str, error.absolute_path)), "message": error.message} for error in errors]
        if (fault := _value_fault(document, errors)) is not None:
            raise fault
        raise SkillsrcError("schema_invalid", ".skillsrc failed schema validation", details, fix=_fix_text(_schema_cause(details), project))
    _validate_unique_module_ids(document)
    _validate_document_paths(document)
    _validate_test_levels(document)
    _validate_parts_at_once(document)
    _validate_projection_name(document)
    return document


def normalize_skillsrc(document: Mapping[str, Any]) -> dict[str, Any]:
    """Return the common project/module representation for v2 and v3 manifests."""
    _validate_unique_module_ids(document)
    _validate_document_paths(document)
    if document.get("version") == "3.0":
        project = deepcopy(document["project"])
        for key in ("version", "discovery", "resolution", "contracts", "skills_registry"):
            if key in document:
                project[key] = deepcopy(document[key])
        return {
            "project": project,
            "modules": deepcopy(document["modules"]),
        }

    project = deepcopy(dict(document["project"]))
    stack = {"language": project.pop("language")}
    for key in ("framework", "build_tool"):
        if key in project:
            stack[key] = project.pop(key)
    if "methodology" in document:
        project["methodology"] = deepcopy(document["methodology"])

    module: dict[str, Any] = {"id": "root", "root": ".", "stack": stack}
    paths = _array_values(document.get("paths", {}))
    if paths:
        module["paths"] = paths
    test = deepcopy(dict(document.get("test", {})))
    if test:
        module["test"] = test
    feature_sources = _array_values(document.get("sdd", {}))
    if feature_sources:
        module["feature_sources"] = feature_sources

    return {"project": project, "modules": [module]}


def select_module(normalized: Mapping[str, Any], module_id: str | None) -> dict[str, Any]:
    """Select a module, requiring an explicit ID for multi-module projects."""
    modules = list(normalized["modules"])
    if module_id is None and len(modules) == 1:
        return modules[0]
    if module_id is None:
        raise SkillsrcError("module_required", "module selection is required")
    matches = [(index, module) for index, module in enumerate(modules) if module["id"] == module_id]
    if not matches:
        from tools.module_ids import alias_match  # the id of the folder, in its current or old (hex) form

        alias = alias_match(modules, module_id)
        if alias is not None:
            return alias
        raise SkillsrcError("module_unknown", f"unknown module: {shown_word(module_id, '--module')}")
    if len(matches) > 1:
        raise SkillsrcError(
            "module_ambiguous",
            f"ambiguous module: {shown_word(module_id, '--module')}",
            [{"path": "/modules", "id": module_id, "indices": [index for index, _ in matches]}],
        )
    return matches[0][1]


def resolve_module_root(project_root: Path, module: Mapping[str, Any]) -> Path:
    """Resolve an existing module root confined without symlink/reparse hops."""
    root = module.get("root")
    problem = _portable_path_problem(root) if isinstance(root, str) and root else "invalid path"
    if problem:
        raise SkillsrcError(
            "unsafe_module_root",
            "unsafe module root",
            [{"path": "/root", "message": problem}],
        )

    resolved_project_root = project_root.resolve()
    candidate = resolved_project_root / root
    probe = resolved_project_root
    for part in Path(root).parts:
        probe = probe / part
        if _is_reparse(probe):
            raise SkillsrcError(
                "unsafe_module_root",
                "unsafe module root",
                [{"path": "/root", "message": "symlink or reparse hop is not allowed"}],
            )
    if not candidate.exists() or not candidate.is_dir():
        raise SkillsrcError(
            "unsafe_module_root",
            "unsafe module root",
            [{"path": "/root", "message": "module root must be an existing directory"}],
        )
    resolved_module_root = candidate.resolve()
    try:
        common = os.path.commonpath([str(resolved_project_root), str(resolved_module_root)])
    except ValueError as error:
        raise SkillsrcError(
            "unsafe_module_root",
            "unsafe module root",
            [{"path": "/root", "message": "path escapes project root"}],
        ) from error
    if common != str(resolved_project_root):
        raise SkillsrcError(
            "unsafe_module_root",
            "unsafe module root",
            [{"path": "/root", "message": "path escapes project root"}],
        )
    return resolved_module_root


def _validate_unique_module_ids(document: Mapping[str, Any]) -> None:
    if document.get("version") != "3.0":
        return
    modules = document.get("modules")
    if not isinstance(modules, list):
        return
    indices_by_id: dict[str, list[int]] = {}
    for index, module in enumerate(modules):
        if isinstance(module, Mapping) and isinstance(module.get("id"), str):
            indices_by_id.setdefault(module["id"], []).append(index)
    duplicates = [
        (module_id, indices)
        for module_id, indices in indices_by_id.items()
        if len(indices) > 1
    ]
    if duplicates:
        raise SkillsrcError(
            "duplicate_module_id",
            "duplicate module id",
            [
                {
                    "path": f"/modules/{indices[1]}/id",
                    "message": f"duplicate module id: {module_id}",
                    "id": module_id,
                    "indices": indices,
                }
                for module_id, indices in duplicates
            ],
        )


def _validate_document_paths(document: Mapping[str, Any]) -> None:
    details: list[dict[str, object]] = []
    if document.get("version") == "3.0":
        _validate_v3_paths(document, details)
    else:
        _validate_v2_paths(document, details)
    _validate_registry_paths(document, details)
    if details:
        raise SkillsrcError("unsafe_path", "unsafe path", details)


def _validate_v2_paths(document: Mapping[str, Any], details: list[dict[str, object]]) -> None:
    for group_name in ("paths", "sdd"):
        group = document.get(group_name)
        if not isinstance(group, Mapping):
            continue
        for key, value in group.items():
            _append_path_error(details, f"/{group_name}/{key}", value)


def _validate_v3_paths(document: Mapping[str, Any], details: list[dict[str, object]]) -> None:
    modules = document.get("modules")
    if not isinstance(modules, list):
        return
    for index, module in enumerate(modules):
        if not isinstance(module, Mapping):
            continue
        base = f"/modules/{index}"
        _append_path_error(details, f"{base}/root", module.get("root"))
        for group_name in ("paths", "feature_sources"):
            group = module.get(group_name)
            if not isinstance(group, Mapping):
                continue
            for key, values in group.items():
                if isinstance(values, list):
                    for value_index, value in enumerate(values):
                        _append_path_error(details, f"{base}/{group_name}/{key}/{value_index}", value)
        detected_from = module.get("detected_from")
        if isinstance(detected_from, list):
            for value_index, value in enumerate(detected_from):
                _append_path_error(details, f"{base}/detected_from/{value_index}", value)
        test = module.get("test")
        if isinstance(test, Mapping):
            for key in ("wrapper", "interpreter"):
                if key in test:
                    _append_path_error(details, f"{base}/test/{key}", test[key])


def _validate_registry_paths(document: Mapping[str, Any], details: list[dict[str, object]]) -> None:
    registry = document.get("skills_registry")
    if not isinstance(registry, Mapping):
        return
    for skill_id, skill in registry.items():
        if not isinstance(skill, Mapping):
            continue
        for key in ("path", "skill_file", "input_contract", "output_contract"):
            if key in skill:
                _append_path_error(details, f"/skills_registry/{skill_id}/{key}", skill[key])


def _append_path_error(details: list[dict[str, object]], path: str, value: Any) -> None:
    if not isinstance(value, str):
        return
    problem = _portable_path_problem(value)
    if problem:
        details.append({"path": path, "message": problem})


def _portable_path_problem(value: str) -> str | None:
    windows_path = PureWindowsPath(value)
    posix_path = PurePosixPath(value)
    if value.startswith(("/", "\\")):
        return "absolute or rooted path is not allowed"
    if windows_path.is_absolute() or windows_path.drive or posix_path.is_absolute():
        return "absolute or drive-relative path is not allowed"
    if ".." in windows_path.parts or ".." in posix_path.parts:
        return "parent traversal is not allowed"
    return None


def _array_values(values: Mapping[str, Any]) -> dict[str, list[Any]]:
    return {key: deepcopy(value) if isinstance(value, list) else [deepcopy(value)] for key, value in values.items()}
