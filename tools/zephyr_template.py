"""The template of the fields of Zephyr: the setting of the project that names it, the one reader of it, the names of the files by it and the words a person is told of them.

Not here: the file by the template — it is built, recorded and judged in ``zephyr_template_export``, above this module."""
from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from tools.confined_output import is_reparse
from tools.names import shown
from tools.zephyr_csv import CUSTOM_KEYS as _CUSTOM_KEYS, HEADERS as _HEADERS, detect_delimiter


TEMPLATE_LIMIT = 1024 * 1024
_HINTS = {
    "ZEPHYR_TEMPLATE_OUTSIDE": "шаблон должен лежать внутри проекта: укажите путь от корня проекта в .skillsrc projection.zephyr.template",
    "ZEPHYR_TEMPLATE_MISSING": "файла шаблона нет: проверьте путь в .skillsrc projection.zephyr.template",
    "ZEPHYR_TEMPLATE_TOO_LARGE": "шаблон больше 1 МБ: оставьте в экспорте Zephyr несколько заглушек",
    "ZEPHYR_TEMPLATE_ENCODING": "сохраните шаблон в UTF-8 (Excel: Файл → Сохранить как → CSV UTF-8) и повторите",
    "ZEPHYR_TEMPLATE_NOT_CSV": "шаблон не похож на CSV: нужен экспорт тест-кейсов из Zephyr Scale в CSV",
    "ZEPHYR_TEMPLATE_DELIMITER": "не удалось определить разделитель по заголовку: нужен «,» или «;» и колонки Zephyr (Name, …)",
    "ZEPHYR_TEMPLATE_COLUMNS": f"в шаблоне нужна колонка Name и хотя бы одна из: {', '.join(_CUSTOM_KEYS)}",
    "ZEPHYR_TEMPLATE_EMPTY": "в шаблоне нет ни одной заполненной заглушки (строки с Name)",
    "ZEPHYR_EXPORT_NOT_CLOSED": "запустите экспорт после закрытия попытки (ingest или finish): тогда известен статус автоматизации",
    "ZEPHYR_EXPORT_RUN_MISMATCH": "этот набор кейсов опубликован другим прогоном: укажите --run того прогона, который его опубликовал",
    "ZEPHYR_EXPORT_CASES": "--cases — это файл <doc>.r<N>.zephyr-scale.csv опубликованного набора, рядом с ним должен лежать <doc>.r<N>.json",
    "ZEPHYR_EXPORT_CONFLICT": "рядом уже лежит .zephyr-import.csv, который записал не пакет или который вы изменили: пакет его не трогает — переименуйте или удалите его и повторите",
}
NO_FIELDS = "Если ваш Zephyr требует при создании кейса заполнить свои поля (АС, Команда…), файл он не примет: пакет не знает, что в них писать, и оставляет их пустыми."
THREE_STEPS = ("Создайте в Zephyr пустой кейс с заполненными обязательными полями, выгрузите его в CSV, положите в проект "
               "и скажите агенту: «возьми поля Zephyr из файла <путь>».")
READY_NO_FIELDS = "Поля Zephyr не заданы: АС, Команда и другие обязательные поля в файле будут пустыми, и Zephyr может его не принять."
READY_NO_FIELDS_FIX = ("создайте в Zephyr пустой тест-кейс с заполненными обязательными полями, выгрузите его в CSV и положите в проект до прогона, а когда прогон закончится, скажите агенту: "
                       "«возьми поля Zephyr из файла <путь к выгрузке>». Прогон уже идёт — положите файл после его конца: новый файл в проекте посреди прогона останавливает автотесты.")
NEW_CHANGED = "Файл {name} изменён после записи пакета — не загружайте его."  # said by the report and by the export of a second file that is not the one the package wrote


def import_name(scale_name: str) -> str:
    """The name of the file by the template made from the file of the export (*scale_name*): the file of the set or the second file of a repeat, ``…zephyr-scale…`` → ``…zephyr-import…``."""
    return scale_name.replace(".zephyr-scale.", ".zephyr-import.", 1)


class ZephyrTemplateError(ValueError):
    def __init__(self, code: str, detail: str = "", hint: str = "") -> None:
        self.code, self.hint = code, hint or _HINTS[code]
        super().__init__(f"{code}: {detail or self.hint}")


@dataclass(frozen=True)
class Template:
    path: str
    digest: str
    delimiter: str
    header: list[str]
    values: dict[str, str] = field(default_factory=dict)


def _listed_path(project: Path, relative: str) -> str:
    """The path of the template as the inventory has it, however it is written («./», another case of the letters on Windows); ValueError where it leads out of the project or through a link."""
    candidate = project / relative
    parts = candidate.relative_to(project).parts if not Path(relative).is_absolute() else ()
    if not parts or ".." in parts:
        raise ValueError
    current = project
    for part in parts:
        current = current / part
        if is_reparse(current):  # a junction too: ``os.path.isjunction`` is of Python 3.12
            raise ValueError
    return candidate.resolve().relative_to(project).as_posix()


def read_template(project: Path, relative: str) -> Template:
    """Read the template inside the project, through no link or junction, and take the first filled stub row.  Its ``path`` is the one the inventory has, however the key writes it («./»,
    another case of the letters on Windows): the carry tells by it that nothing but the template was set."""
    project = Path(project).resolve()
    candidate = project / relative
    try:
        listed = _listed_path(project, relative)
    except ValueError:
        raise ZephyrTemplateError("ZEPHYR_TEMPLATE_OUTSIDE", relative) from None
    if not candidate.is_file():
        raise ZephyrTemplateError("ZEPHYR_TEMPLATE_MISSING", relative)
    if candidate.stat().st_size > TEMPLATE_LIMIT:
        raise ZephyrTemplateError("ZEPHYR_TEMPLATE_TOO_LARGE")
    raw = candidate.read_bytes()
    if len(raw) > TEMPLATE_LIMIT:
        raise ZephyrTemplateError("ZEPHYR_TEMPLATE_TOO_LARGE")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ZephyrTemplateError("ZEPHYR_TEMPLATE_ENCODING") from None
    try:  # the one delimiter rule of the Zephyr CSV reader
        delimiter = detect_delimiter(text)
    except ValueError as error:
        raise ZephyrTemplateError("ZEPHYR_TEMPLATE_NOT_CSV" if str(error) == "ZEPHYR_CSV_NOT_CSV" else "ZEPHYR_TEMPLATE_DELIMITER") from None
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    except csv.Error:  # a cell past the limit of the reader: no export of Zephyr
        raise ZephyrTemplateError("ZEPHYR_TEMPLATE_NOT_CSV") from None
    header = [cell.strip() for cell in rows[0]]
    if "Name" not in header or not set(header) & set(_CUSTOM_KEYS):
        raise ZephyrTemplateError("ZEPHYR_TEMPLATE_COLUMNS")
    if twice := sorted({cell for cell in header if cell and header.count(cell) > 1 and (cell not in _HEADERS or cell in _CUSTOM_KEYS)}):
        from tools.cases_import import hide_text  # a header can be a row of data: a name is printed with a password in it hidden

        raise ZephyrTemplateError("ZEPHYR_TEMPLATE_COLUMNS", hint=f"колонка «{shown(hide_text(twice[0]))}» в шаблоне повторяется: какое из значений брать, не видно; оставьте одну и повторите")
    name = header.index("Name")
    stub = next((row for row in rows[1:] if len(row) > name and row[name].strip()), None)
    if stub is None:
        raise ZephyrTemplateError("ZEPHYR_TEMPLATE_EMPTY")
    from tools.cases_import import hide_text  # the one reader of passwords: what the template holds goes on read by it, replaced and never refused

    values = {hide_text(column): hide_text(stub[index] if index < len(stub) else "") for index, column in enumerate(header)
              if column not in _HEADERS or column in _CUSTOM_KEYS}
    return Template(listed, "sha256:" + hashlib.sha256(raw).hexdigest(), delimiter, [hide_text(column) for column in header], values)


def _template_setting(project: Path) -> str | None:
    path = project / ".skillsrc"
    if not path.is_file():
        return None
    from tools.skillsrc_manifest import load_skillsrc

    value = ((load_skillsrc(path).get("projection") or {}).get("zephyr") or {}).get("template")
    if not isinstance(value, str) or not value:
        return None
    try:  # the one form the record of an export and the words to the person hold
        return _listed_path(Path(project).resolve(), value)
    except (OSError, ValueError):  # a path the reader of the template refuses: as it is written, for the reader to name
        return value


template_setting = _template_setting  # the setting as the assembly of the sections reads it


REQUIRED_FIELDS = ("АС", "Вид тестирования", "Команда", "Приоритет теста")  # the fields the words of ``NO_FIELDS`` and ``EMPTY_FIELDS`` are about
EMPTY_FIELDS = "В шаблоне Zephyr пусты поля: {fields} — в файле они {state}, и Zephyr такой файл не примет."
EMPTY_FIELDS_FIX = "заполните их в кейсе-образце, выгрузите его в CSV заново и скажите агенту: «возьми поля Zephyr из файла <путь>»"


def fields_empty_in_template(project: Path) -> list[str] | None:
    """The required fields the template has a column of and no value for; none where the settings or the template do not read (the export is the one to refuse it).  ``None`` where no
    template is set."""
    try:
        setting = _template_setting(Path(project).resolve())
        if setting is None:
            return None
        template = read_template(project, setting)
    except Exception:  # noqa: BLE001 - see template_is_set
        return []
    return [key for key in REQUIRED_FIELDS if key in template.header and not template.values.get(key, "").strip()]


def empty_fields_words(found: Mapping[str, Any]) -> str:
    """The words after a file by a template that has required fields empty (``empty`` of the key ``zephyr_file``); "" where it has none."""
    if not found.get("empty"):
        return ""
    return f"{EMPTY_FIELDS.format(fields=', '.join(found['empty']), state='тоже пустые')} {EMPTY_FIELDS_FIX[0].upper()}{EMPTY_FIELDS_FIX[1:]}."


def template_is_set(project: Path) -> bool | None:
    """Whether the settings of the project name a template of Zephyr; ``None`` where the settings do not read (nothing is said of the fields then)."""
    try:
        return _template_setting(Path(project).resolve()) is not None
    except Exception:  # noqa: BLE001 - a word about the fields never fails the command that says it: the settings are the scan's to refuse
        return None


def files_to_load(found: Mapping[str, Any]) -> tuple[str, str | None]:
    """The one decision of which files a person loads into Zephyr: ``(the file of the whole set, the file of the cases written anew or None)`` of the key ``zephyr_file`` — the file by the template
    where the template is set (built, or still to be built), the file of the export where it is not.  Every place that names a file to load takes it from here.  ``(None, None)`` where
    every case stays in Zephyr as it was: there is no file to load."""
    if found.get("in_file") == 0:
        return None, None
    if found["state"] == "set":
        return found["import_file"], found.get("new_import_file")
    return found["file"], found.get("new_file")


GONE = "Файла для Zephyr в прогоне нет"


def gone_why(gone: Mapping[str, Any]) -> str:
    """After ``GONE``: what became of the file of an accepted set and what to do.  *gone*: ``csv`` — where it lay, ``read`` — the set to read, where that file is there."""
    return f"его удалили или перенесли. Верните {gone['csv']} на место" + (f"; набор для чтения — {gone['read']}" if gone.get("read") else "")


def changed_files(found: Mapping[str, Any] | None) -> list[str]:
    """Of the key ``zephyr_file``: the files to load that lie there and do not hold the accepted set any more — empty, cut or with cases missing —, by their paths from the project.  A file a person
    saved again with every case in it is not one (``edited``), a file that is not there is another fact."""
    return [str(found["file"])] if found and found.get("broken") else []


def not_built_words(found: Mapping[str, Any], show: Callable[[str], str], command: str | None = None) -> str:
    """What a person is told where the template is set and the file by it is not built yet (``set``): that it is not there, how it is made (*command*: the line that builds it, where the place can
    carry one; else the agent builds it) and that the file of the export, whose fields are empty, is not to load.  *show*: how the place writes a path of the key."""
    many = bool(found.get("new_import_file"))
    empty = [show(path) for path in (found["file"], found.get("new_file")) if path]
    no_fields = f"{'Файлы' if many else 'Файл'} {' и '.join(empty)} не грузите: поля в {'них' if many else 'нём'} пустые."
    if stale := found.get("stale"):  # a file by that name lies, built by the template of before: it is not to load, and the export replaces it only if the package wrote it
        it, new = ("их", "новые") if many else ("его", "новый")
        what = f"Лежащие там файлы {'собраны' if stale == 'replace' else 'записаны не пакетом или изменены после записи'}" if many else \
            f"Лежащий там файл {'собран' if stale == 'replace' else 'записан не пакетом или изменён после записи'}"
        made = (f"замените {it} командой {command}" if command else f"агент заменит {it} следующим шагом") if stale == "replace" else \
            (f"удалите или переименуйте {it} и соберите командой {command}" if command else f"удалите или переименуйте {it}, тогда агент соберёт {new}")
        return f"{what}{' по прежнему шаблону' if stale == 'replace' else ''} — не грузите {it}: {made}. {no_fields}"
    made = f"соберите командой {command}" if command else f"агент соберёт {'их' if many else 'его'} следующим шагом"
    return f"{'Файлов по шаблону' if many else 'Его'} ещё нет: {made}. {no_fields}"
