"""A Zephyr import CSV filled from the project's own Zephyr export template, beside the published bundle.

``python -m tools.zephyr_template_export --project <abs> --run <id> --cases <bundle .zephyr-scale.csv>`` reads
``.skillsrc`` ``projection.zephyr.template`` and writes ``<doc>.r<N>.zephyr-import.csv`` next to the bundle.  The
bundle and its receipt never change.  Run it once, after the attempt is closed (``ingest`` or ``finish``): only then
is «Автоматизирован» known.  The template's values stay in that CSV and its column names in the command output and ``zephyr-import.json``; a password in them is replaced by ``HIDDEN`` (``hide_text``), the file is not refused.
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Collection, Mapping, Sequence

from tools import output_guard, run_store
from tools.confined_output import is_reparse, read_confined_bytes
from tools.fixes import fix_for
from tools.json_cli import JsonArgumentParser
from tools.case_projections import CUSTOM_KEYS as _CUSTOM_KEYS, HEADERS as _HEADERS, formula_safe as _formula_safe
from tools.zephyr_csv import detect_delimiter, parse_zephyr_csv

TEMPLATE_LIMIT = 1024 * 1024
CHOICE_END = ".zephyr-scale.выбор.csv"  # the file of a choice of cases (``case_selection.CHOSEN``)
AUTOMATED = "Автоматизирован"
_YES_NO = {"да": "нет", "нет": "да", "yes": "no", "no": "yes", "true": "false", "false": "true"}
_YES = {"да", "yes", "true"}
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
SCALE_SUFFIX = ".zephyr-scale.csv"
IMPORT_SUFFIX = ".zephyr-import.csv"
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
    name = header.index("Name")
    stub = next((row for row in rows[1:] if len(row) > name and row[name].strip()), None)
    if stub is None:
        raise ZephyrTemplateError("ZEPHYR_TEMPLATE_EMPTY")
    from tools.cases_import import hide_text  # the one reader of passwords: what the template holds goes on read by it, replaced and never refused

    values = {hide_text(column): hide_text(stub[index] if index < len(stub) else "") for index, column in enumerate(header)
              if column not in _HEADERS or column in _CUSTOM_KEYS}
    return Template(listed, "sha256:" + hashlib.sha256(raw).hexdigest(), delimiter, [hide_text(column) for column in header], values)


def _in_form(sample: str, word: str) -> str:
    if sample.isupper() and len(sample) > 1:
        return word.upper()
    return word.capitalize() if sample[:1].isupper() else word


def _automated(sample: str, automated: bool) -> str:
    """«да» only for an accepted automation with code of this case; written in the template's own form."""
    lower = sample.strip().lower()
    if lower not in _YES_NO:
        return sample
    yes = lower if lower in _YES else _YES_NO[lower]
    return _in_form(sample.strip(), yes if automated else _YES_NO[yes])


def build_import_csv(bundle_csv: bytes, document: Mapping[str, Any], template: Template, *, automated_case_ids: set[str], withheld: Collection[str] = ()) -> bytes:
    """Our bundle CSV, template-only columns appended, custom fields of each case's first row filled; a case whose Key is in ``withheld`` (an unchanged case of the human a value
    is hidden in: a load would put the placeholder over the value in Zephyr) is left out with its step rows."""
    rows = list(csv.reader(io.StringIO(bundle_csv.decode("utf-8-sig"), newline=""), delimiter=","))
    ours = rows[0]
    extra = [column for column in template.header if column not in ours]
    name = ours.index("Name")
    cases = iter(document["test_cases"])
    output = [ours + extra]
    key, left_out = (ours.index("Key") if "Key" in ours else None), False
    for row in rows[1:]:
        left_out = (key is not None and row[key] in withheld) if row[name] else left_out
        if not row[name]:
            output += [] if left_out else [row + [""] * len(extra)]
            continue
        case = next(cases, None)  # none: a case of the human the review rejected, which the file carries after the accepted ones
        if left_out:
            continue
        automated = case is not None and case["case_id"] in automated_case_ids and not case.get("automation_blockers")
        filled = list(row)
        for index, column in enumerate(ours):
            if column == AUTOMATED and column in template.values:
                filled[index] = _formula_safe(_automated(template.values[column], automated))
            elif column in _CUSTOM_KEYS and column in template.values and not filled[index]:
                filled[index] = _formula_safe(template.values[column])
        output.append(filled + [_formula_safe(template.values.get(column, "")) for column in extra])
    buffer = io.StringIO(newline="")
    csv.writer(buffer, delimiter=template.delimiter, quotechar='"', lineterminator="\r\n").writerows(output)
    return buffer.getvalue().encode("utf-8-sig")


def _automation_facts(run_root: Path) -> tuple[bool, set[str]]:
    """Whether the last attempt is closed, and the cases with code in an accepted automation."""
    from tools import pilot_state as pilot

    state = pilot.derive_state(run_root)
    if not state["attempts"] or state["attempts"][-1]["state"] != "TERMINAL":
        return False, set()
    attempt_id = state["attempts"][-1]["attempt_id"]
    result = pilot.read_terminal_result(run_root, attempt_id)
    if result.get("accepted") is not True:
        # a partial automation that passed — «да» only for the cases its retained code covers
        evidence = result.get("evidence") or {}
        if (result.get("reason_code") == "AUTOMATION_PARTIAL" and result.get("verification") == "PASS"
                and evidence.get("generated_retained_count") == evidence.get("generated_required_count")):
            from tools.finalize_attempt import automation_split

            split = automation_split(run_root, attempt_id)
            return True, set(split["automated"]) if split else set()
        return True, set()
    try:
        artifacts = pilot.read_execution_inputs(run_root, attempt_id)["automation_artifact"]["artifacts"]
    except (KeyError, OSError, TypeError, ValueError):
        return True, set()
    return True, {str(row["case_id"]) for row in artifacts.get("implementation_relations") or [] if row.get("case_id")}


def _published_digests(run_root: Path, state: Mapping[str, Any]) -> set[str]:
    """The case documents this run published: the assembled candidate and each attempt's effective revision."""
    from tools import pilot_state as pilot

    digests = {str(event["artifact_digest"]) for event in state["events"]
               if event["event_type"] == "CANDIDATE_PUBLISHED" and event.get("stage_instance_id") == "assembly"}
    for attempt in state["attempts"]:
        try:
            effective = pilot.read_effective_canonical_if_present(run_root, attempt["attempt_id"])
        except (KeyError, OSError, TypeError, ValueError):
            effective = None
        if effective and isinstance(effective.get("document_digest"), str):
            digests.add(effective["document_digest"])
    return digests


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


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _recorded(root: Path) -> Mapping[str, Any]:
    """``zephyr-import.json`` of the run as it lies: what the last export said it wrote; ``{}`` where it is not there or not a record."""
    path = root / "zephyr-import.json"
    try:
        record = {} if is_reparse(path) else json.loads(path.read_text(encoding="utf-8"))  # never through a link
    except (OSError, ValueError, RecursionError):
        return {}
    return record if isinstance(record, dict) else {}


def _package_wrote(path: Path, record: Mapping[str, Any]) -> bool:
    """Whether the file at *path* is, byte for byte, the file the package wrote: the record names a file of that name and the digest of its bytes (``output_sha256``, ``new_output_sha256``).  A record of an
    earlier release names no digest — it proves nothing, and the file is somebody's."""
    if path.is_symlink() or not path.is_file():
        return False
    for named, digest in (("output", "output_sha256"), ("new_output", "new_output_sha256")):
        if isinstance(record.get(named), str) and Path(record[named]).name == path.name:
            return record.get(digest) == _digest(path.read_bytes())
    return False


def _of_a_choice(root: Path, path: Path) -> bool:
    """Whether the file at *path* is one of a choice of cases the record of the choice says the package wrote."""
    if ".выбор" not in path.name:
        return False
    from tools import case_selection  # above this module: up the layers only inside a function

    return not path.is_symlink() and path.is_file() and case_selection.owns(root, path)


def _to_write(root: Path, target: Path, data: bytes) -> bool:
    """Whether *data* is to be written at *target*: not where the file holds these bytes already.  A link, a folder or a file that is not the one the package wrote is a conflict."""
    if not target.is_symlink() and not target.exists():
        return True
    if not target.is_symlink() and target.is_file() and target.read_bytes() == data:
        return False
    if not (_package_wrote(target, _recorded(root)) or _of_a_choice(root, target)):  # a link and a folder are none the package wrote
        raise ZephyrTemplateError("ZEPHYR_EXPORT_CONFLICT", str(target))
    return True


def _install(project: Path, root: Path, target: Path, data: bytes) -> None:
    """Write the import CSV below the run through ``confined_output``: no link is followed; another file of that name is a conflict — unless it is the file the package wrote itself (the export of the template
    of before: its digest is in the record), which is replaced."""
    from tools.confined_output import atomic_write_confined_bytes_at_root

    if _to_write(root, target, data):
        atomic_write_confined_bytes_at_root(project, root, target, data)


def template_is_set(project: Path) -> bool | None:
    """Whether the settings of the project name a template of Zephyr; ``None`` where the settings do not read (nothing is said of the fields then)."""
    try:
        return _template_setting(Path(project).resolve()) is not None
    except Exception:  # noqa: BLE001 - a word about the fields never fails the command that says it: the settings are the scan's to refuse
        return None


def _shown(project: Path, path: Path) -> str:
    try:
        return path.relative_to(project).as_posix()
    except ValueError:
        return str(path)


def _template_words(project: Path, setting: str) -> str | None:
    """The path of the template as a person is shown it: by its text a path inside the project of printable characters (no line break, no mark that turns the text), and no line the rules
    of secrets read as a value; else ``None`` (the words go without it)."""
    from tools.secret_rules import quoted_line_rule  # the one check of a text a person is shown: loaded where the path of the template is shown

    try:
        output_guard.project_path(project, setting)
    except output_guard.OutputRefused:
        return None
    return None if not setting.isprintable() or quoted_line_rule(".md", setting) else setting.replace("\\", "/")


def _command(project: Path, root: Path, bundle_csv: Path) -> str | None:
    """The command that builds the file by the template, as the agent runs it; ``None`` where a path of it cannot be printed for any shell."""
    from tools.run_scan import HostStop, printed  # the heavy module of scan, above this one: loaded where the command is printed

    try:
        return f"{printed(sys.executable)} -m tools.zephyr_template_export --project {printed(project)} --run {root.name} --cases {printed(bundle_csv)}"
    except HostStop:
        return None


def _built(root: Path, target: Path, setting: str, second: Path | None = None) -> bool:
    """The file by the template lies beside the set (and the second file by it, where the run has one), the record of its export holds, the template it names is the one of the settings and has the bytes
    it had, and the bytes of the file are those the record names (a record of an earlier release names none: nothing is told of them): the file is the file of this template, as the package wrote it."""
    if any(path.is_symlink() or not path.is_file() for path in (target, second) if path is not None):
        return False
    record = _recorded(root)
    if second is not None and "output_sha256" in record and "new_output_sha256" not in record:  # the export wrote no second file: the one that lies is somebody's
        return False
    if any(path is not None and key in record and record[key] != _digest(path.read_bytes()) for path, key in ((target, "output_sha256"), (second, "new_output_sha256"))):
        return False
    from tools.run_report import zephyr_import_made_from  # the one reader of zephyr-import.json: its template path and its digest are judged there, never trusted from the file

    return zephyr_import_made_from(root, setting)


_REQUIRED_FIELDS = ("АС", "Вид тестирования", "Команда", "Приоритет теста")  # the fields the words of ``NO_FIELDS`` are about


def _fields_filled(project: Path, root: Path, csv_file: Path) -> bool:
    """Whether every case of the file already has those fields — the cases of the person's own CSV keep theirs — so nothing is to be said of empty fields."""
    from tools.cases_import import cases_path  # asked first: the package fills none of the fields, so only a run of --cases has a file to read

    if cases_path(root) is None:
        return False
    try:
        cases = parse_zephyr_csv(read_confined_bytes(project, csv_file.parent, csv_file) or b"")
    except (OSError, ValueError):
        return False
    return bool(cases) and all(case["management"]["custom_fields"].get(key) for case in cases for key in _REQUIRED_FIELDS)


def zephyr_file(project: Path, root: Path, bundle_csv: Path, second: Path | None = None) -> dict[str, Any] | None:
    """Where the file for Zephyr of an accepted set stands with the fields of Zephyr: ``none`` (no template: its fields are empty — ``filled`` says they are not), ``set`` (a template, the file by it is not built:
    ``import_file`` is where it will be, ``command`` builds it) or ``built``; ``file`` is the file to load, from the project.  The name of the built file is made from the set, not read from the record.
    A repeat that wrote cases anew has a second file, *second* (the second CSV the package wrote, which ``carry.new_only_file_changed`` does not call changed): the same states and the same keys with
    ``new_`` before them — ``new_file``, ``new_import_file`` —, and ``built`` only where both files by the template are there.  ``None`` where the settings do not read.
    Where the person took cases out of the set (``case_selection``), the files are those of the choice, derived again here; ``choice`` says what is said of it."""
    project = Path(project).resolve()
    found, chosen = _choice(project, Path(root))
    if found is not None and "csv" in found:
        bundle_csv, second = found["csv"], found["new"]
    extra = {} if chosen is None else {"choice": chosen}
    try:
        setting = _template_setting(project)
    except Exception:  # noqa: BLE001 - see template_is_set
        if chosen is None:
            return None
        setting = None  # the settings do not read: the file of a choice is still the one to name, never the whole set in silence
    if setting is None:
        filled = {"filled": True} if _fields_filled(project, Path(root), bundle_csv) else {}
        return {"state": "none", "file": _shown(project, bundle_csv), **filled, **({"new_file": _shown(project, second)} if second else {}), **extra}
    target = bundle_csv.with_name(import_name(bundle_csv.name))
    new_target = None if second is None else second.with_name(import_name(second.name))
    template = _template_words(project, setting)
    of_choice = found is not None and "csv" in found  # its files are held to what the choice and the template give now: the record of the last export may be that of the whole set
    if _rederived(project, Path(root), found, setting, target, new_target) if of_choice else _built(Path(root), target, setting, new_target):
        return {"state": "built", "template": template, "file": _shown(project, target), **({"new_file": _shown(project, new_target)} if new_target else {}), **extra}
    command = _command(project, Path(root), bundle_csv)
    lying = [path for path in (target, new_target) if path is not None and (path.is_symlink() or path.exists())]  # a file by that name is there, and the template is not the one it was built by
    record = _recorded(Path(root)) if lying else {}
    return {"state": "set", "template": template, "file": _shown(project, bundle_csv), "import_file": _shown(project, target),
            **({"new_file": _shown(project, second), "new_import_file": _shown(project, new_target)} if second and new_target else {}), **({"command": command} if command else {}),
            **({"stale": "replace" if all(_package_wrote(path, record) or _of_a_choice(Path(root), path) for path in lying) else "keep"} if lying else {}), **extra}


def _choice(project: Path, root: Path) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """``(the choice of the run as it stands, what ``zephyr_file`` says of it)``; ``(None, None)`` where the run has none."""
    if not os.path.lexists(root / "selection.json"):
        return None, None
    from tools import case_selection  # the choice is read where one is there

    found = case_selection.applied(project, root)
    return (None, None) if found is None else (found, case_selection.choice_key(found))


def _choice_files(root: Path, found: Mapping[str, Any], template: Template) -> tuple[bytes, dict[str, Any] | None]:
    """The files by the template of a choice: of the whole choice and, where it has cases written anew, of those."""
    from tools.cases_import import run_hidden_cases  # the CSV of the person: read by an import run only

    withheld = {item["key"] for item in run_hidden_cases(root, found["attempt_id"])["withheld"]}
    _closed, automated = _automation_facts(root)
    data = build_import_csv(found["data"], found["document"], template, automated_case_ids=automated, withheld=withheld)
    if found["new"] is None:
        return data, None
    made = build_import_csv(found["new_data"], found["new_document"], template, automated_case_ids=automated, withheld=withheld)
    rows = sum(1 for _ in csv.reader(io.StringIO(made.decode("utf-8-sig"), newline=""), delimiter=template.delimiter)) - 1
    return data, {"target": found["new"].with_name(import_name(found["new"].name)), "data": made, "rows": rows}


def _rederived(project: Path, root: Path, found: Mapping[str, Any], setting: str, target: Path, new_target: Path | None) -> bool:
    """Whether the files by the template of a choice are, byte for byte, what the template and the choice give now: a choice changes, so the record of an export does not tell it."""
    try:
        data, second = _choice_files(root, found, read_template(project, setting))
        wanted = [(target, data), *([] if second is None else [(new_target, second["data"])])]
        return all(path is not None and not path.is_symlink() and path.read_bytes() == made for path, made in wanted)
    except (ZephyrTemplateError, KeyError, OSError, TypeError, ValueError):
        return False


def files_to_load(found: Mapping[str, Any]) -> tuple[str, str | None]:
    """The one decision of which files a person loads into Zephyr: ``(the file of the whole set, the file of the cases written anew or None)`` of the key ``zephyr_file`` — the file by the template
    where the template is set (built, or still to be built), the file of the export where it is not.  Every place that names a file to load takes it from here."""
    if found["state"] == "set":
        return found["import_file"], found.get("new_import_file")
    return found["file"], found.get("new_file")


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


def resaved_words(names: Sequence[str]) -> str:
    """What the person is told of the files of a set that are not as the package wrote them."""
    return (f"Файл набора {', '.join(names)} изменён после записи (так бывает, если пересохранить его в Excel): взяты кейсы, которые приняло ревью, правки из этого файла в них не попали.")


def export_import_csv(project: Path, run_id: str, bundle_csv: Path) -> dict[str, Any]:
    from tools.confined_output import atomic_write_confined_bytes_at_root

    project = Path(project).resolve()
    relative = _template_setting(project)
    if relative is None:
        return {"status": "skipped", "reason": "NO_TEMPLATE"}
    template = read_template(project, relative)
    from tools.canonical_document import document_sha256
    from tools.effective_canonical import read_effective_canonical_if_present  # the receipt of the set: how its file was built; read only by this command
    from tools.run_pipeline import read_run_coordinate as _read_run_coordinate

    root, _run, state = _read_run_coordinate(project, run_id)
    if is_reparse(root / "zephyr-import.json"):  # said before anything is written: the record could not be written over a link
        raise ZephyrTemplateError("ZEPHYR_EXPORT_CONFLICT", hint="zephyr-import.json в папке прогона — ссылка: пакет по ссылкам не читает и не пишет; ссылку убирает человек, потом повторите выгрузку")
    from tools.model_records import as_recorded  # a closed run is read as it was recorded (like its report): a file of the project edited since is no part of it; lazy: read by this command only

    with as_recorded(root) if state["attempts"] and state["attempts"][-1]["state"] == "TERMINAL" else contextlib.nullcontext():
        try:  # the cases are a file of the bundle this run published: <run>/published, judged by its text and place before it is opened
            bundle_csv = run_store.input_file(bundle_csv, root)
            if (root / "published") not in bundle_csv.parents:
                raise ValueError
            asked = bundle_csv
            chosen = bundle_csv.name.endswith(CHOICE_END)  # the file of a choice: the set it is taken from is judged first, then what its record derives
            if chosen:
                bundle_csv = bundle_csv.with_name(bundle_csv.name.removesuffix(CHOICE_END) + ".zephyr-scale.csv")
            base = bundle_csv.name.removesuffix(".zephyr-scale.csv")
            if base == bundle_csv.name:
                raise ValueError
            document = json.loads(run_store.input_file(bundle_csv.with_name(base + ".json"), root).read_text(encoding="utf-8"))
            cases_bytes = bundle_csv.read_bytes()
        except (OSError, ValueError):  # OutputRefused is a ValueError
            raise ZephyrTemplateError("ZEPHYR_EXPORT_CASES", str(bundle_csv)) from None
        # case IDs repeat between runs, so the set must be one this run published.
        if document_sha256(document) not in _published_digests(root, state):
            raise ZephyrTemplateError("ZEPHYR_EXPORT_RUN_MISMATCH", str(bundle_csv))
        closed, automated = _automation_facts(root)
        if not closed:
            raise ZephyrTemplateError("ZEPHYR_EXPORT_NOT_CLOSED")
        from tools.orchestrate_test_case_revision import published_csv, published_csv_of

        attempt_id = state["attempts"][-1]["attempt_id"]
        receipt = (read_effective_canonical_if_present(root, attempt_id) or {}).get("effective_bundle_receipt")  # how the file was built: its profile and the setting of the name it carries
        try:  # the CSV the rows are copied from is the CSV of the document the run published — the same check the JSON has; the cases of the human the review rejected follow, derived again from the journal
            expected = published_csv_of(root, attempt_id, document, receipt) if receipt and receipt.get("document_sha256") == document_sha256(document) else published_csv(root, attempt_id, document)
        except Exception:  # noqa: BLE001 - a document that cannot build its bundle is not a document to export
            raise ZephyrTemplateError("ZEPHYR_EXPORT_CASES", str(bundle_csv)) from None
        resaved, cases_bytes = expected != cases_bytes, expected  # what the file holds beside the accepted set gets nowhere: the fields go into the cases of the journal, and the person is told
        from tools.cases_import import run_hidden_cases

        hidden = run_hidden_cases(root, state["attempts"][-1]["attempt_id"])
        withheld = {item["key"] for item in hidden["withheld"]}
        if chosen:
            from tools import case_selection  # the choice is read where one is there

            found = case_selection.applied(project, root, state)
            if not found or "csv" not in found or found["csv"].name != asked.name:
                raise ZephyrTemplateError("ZEPHYR_EXPORT_CASES", f"{asked}: файл не тот, что даёт выбор кейсов: повторите select")
            data, second = _choice_files(root, found, template)
            bundle_csv = asked
        else:
            data = build_import_csv(cases_bytes, document, template, automated_case_ids=automated, withheld=withheld)
            second = _second_import(root, attempt_id, bundle_csv, document, receipt, template, automated, withheld)  # a repeat that wrote cases anew: its second file, by the same template, in the same call
        target = bundle_csv.with_name(import_name(bundle_csv.name))
        if chosen:  # the record of the choice knows the files by the template before they are written
            case_selection.claim(project, root, {target.name: data, **({} if second is None else {second["target"].name: second["data"]})})
        if second is not None and "data" in second:
            _to_write(root, second["target"], second["data"])  # a conflict of the second file stops before the first is written: the record names both or neither
        _install(project, root, target, data)
        if second is not None and "data" in second:
            _install(project, root, second["target"], second["data"])
        added = [column for column in template.header if column not in _HEADERS]
        named = [column for column in added if len(column) <= 80 and column == " ".join(column.split())]  # a long or many-line name of the human's template is counted, not printed
        result = {
            "status": "ok", "output": str(target), "template_path": template.path, "template_digest": template.digest,
            "delimiter": template.delimiter, "columns_added": named, **({"columns_added_other": len(added) - len(named)} if len(added) > len(named) else {}),
            "rows": sum(1 for _ in csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), delimiter=template.delimiter)) - 1,
            **({"withheld": hidden["withheld"]} if hidden["withheld"] else {}), **({"to_check": hidden["check"]} if hidden["check"] else {}),  # by Key and row, never a value
            **({"new_output": str(second["target"]), "new_rows": second["rows"]} if second is not None and "data" in second else {}),
            **({"new_not_built": NEW_CHANGED.format(name=second["changed"])} if second is not None and "changed" in second else {}),  # a second file that is not the one the package wrote: no file by the template, and the words
        }
        record = {key: result[key] for key in ("output", "template_path", "template_digest", "columns_added", "columns_added_other", "rows", "withheld", "to_check", "new_output", "new_rows") if key in result}
        record["output_sha256"] = _digest(data)  # what the package wrote, by its bytes: a file of the same name that is not these bytes is somebody's, and the next export leaves it
        if "new_output" in record:
            record["new_output_sha256"] = _digest(second["data"])
        atomic_write_confined_bytes_at_root(project, root, root / "zephyr-import.json",
                                            json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8") + b"\n")
        after = _after_build(project, root, bundle_csv, _run["manifest"], state)
        return {**result, **after, **({"human_summary": f"{after.get('human_summary', '')} {resaved_words([base + '.zephyr-scale.csv'])}".strip()} if resaved else {})}


def _second_import(root: Path, attempt_id: str, bundle_csv: Path, document: Mapping[str, Any], receipt: Mapping[str, Any] | None, template: Template, automated: set[str], withheld: Collection[str]) -> dict[str, Any] | None:
    """The second file of a repeat that carried cases, by the template: the cases written anew, in the file the package wrote beside the set (``carry.write_new_only_bound``), judged as the report judges
    it — the effective set names its digest (``new_only_sha256``), and where it names none (a run of the release before) the file is the one ``carry.new_only_csv`` makes again.  ``None``
    where the run has no such file; ``{"changed": name}`` where it is not the one the package wrote (no file by the template is made of it); else the file to write and the number of its cases."""
    from tools import carry  # the carry is above this module: up the layers only inside a function
    from tools.canonical_document import document_sha256  # the one digest of a set of cases: the receipt names it; loaded where the second file is judged

    if not receipt or receipt.get("document_sha256") != document_sha256(document):
        return None
    ids = carry.written_anew(root, attempt_id, document)
    if not ids:
        return None
    path = carry.new_only_path(bundle_csv.parent, document, len(ids))
    name = path.name
    if path.is_symlink() or not path.is_file():
        return None
    data, naming = path.read_bytes(), receipt.get("naming")
    if "new_only_sha256" in receipt:
        same = not carry.new_only_changed(receipt, data)
    else:
        same = data == carry.new_only_csv(document, ids, receipt["csv_profile"], None if not naming else (naming["template"], naming["system"]), receipt.get("setup_shown", False), mode_b=receipt.get("mode_b") is True)
    if not same:
        return {"changed": name}
    new_cases = {**document, "test_cases": [case for case in document["test_cases"] if case["case_id"] in set(ids)]}
    made = build_import_csv(data, new_cases, template, automated_case_ids=automated, withheld=withheld)
    return {"target": path.with_name(import_name(name)), "data": made, "rows": sum(1 for _ in csv.reader(io.StringIO(made.decode("utf-8-sig"), newline=""), delimiter=template.delimiter)) - 1}


def built_at_finish(project: Path, root: Path, facts: Mapping[str, Any]) -> dict[str, Any]:
    """*facts* of ``finish`` once it has built the file by the template itself: where the template is set and the file by it is not built, the export runs for the set (``export_import_csv`` — the same checks and
    places, a file the package did not write stays) — ``zephyr_file`` is then ``built``, ``human_summary`` the line of that file, ``zephyr_export`` what the export holds back or asks to check.  Nothing to build,
    or an export that does not go: ``finish`` answers as it did, with the command, and its exit code is its own."""
    found = facts.get("zephyr_file")
    if not isinstance(found, Mapping) or found.get("state") != "set":
        return dict(facts)
    try:
        made = export_import_csv(project, root.name, Path(project).resolve() / str(found["file"]))
    except Exception:  # noqa: BLE001 - a file that cannot be built is no failure of the run: the command stays and says why when it is run
        return dict(facts)
    if made.get("zephyr_file") is None:
        return dict(facts)
    held = {key: made[key] for key in ("withheld", "to_check", "new_not_built") if key in made}
    return {**facts, "zephyr_file": made["zephyr_file"], **({"human_summary": made["human_summary"]} if "human_summary" in made else {}), **({"zephyr_export": held} if held else {})}


def _after_build(project: Path, root: Path, bundle_csv: Path, manifest: Mapping[str, Any], state: Mapping[str, Any]) -> dict[str, Any]:
    """What the human is told once the file is built, in place of the words that said its fields were empty: the key and the line of ``finish`` and ``status`` as they say it now."""
    from tools.run_facts import run_outcome_facts  # the line and the key of the outcome are made there; read where the export has built the file it names

    facts = run_outcome_facts(project, root, str(state["attempts"][-1]["attempt_id"]), manifest, state, closed=True)  # the export is of a closed run (ZEPHYR_EXPORT_NOT_CLOSED)
    found, line = facts.get("zephyr_file"), facts.get("human_summary")
    if found is None or found["state"] != "built":
        return {}
    named = f"поля — из шаблона {found['template']}" if found["template"] else "поля — из вашего шаблона"
    return {"zephyr_file": found, "human_summary": line or f"Файл для загрузки в Zephyr: {found['file']} ({named})."}


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = JsonArgumentParser(description="Zephyr import CSV from the project's Zephyr export template (FaT-7).")
    parser.add_argument("--project", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--cases", required=True, help="the published bundle .zephyr-scale.csv")
    args = parser.parse_args(argv)
    from tools.pilot_state import closure_cache

    try:
        with closure_cache():  # the journal is checked once for the command, as for its neighbours
            result = export_import_csv(Path(args.project), args.run, Path(args.cases))
    except ZephyrTemplateError as error:
        print(json.dumps({"status": "error", "code": error.code, "hint": error.hint}, ensure_ascii=False))
        return 2
    except Exception as error:  # noqa: BLE001 - HostStop of the run coordinate and any other failure: one JSON, code 2
        code = getattr(error, "code", None)
        code = code if isinstance(code, str) and code else "ZEPHYR_EXPORT_FAILED"
        print(json.dumps({"status": "error", "code": code, "hint": str(error) or type(error).__name__,
                          **({"fix": fix_for(code)} if fix_for(code) else {})}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    from tools import call_trace

    raise SystemExit(call_trace.run("zephyr_template_export", main))  # TRASSA_TRACE=1: the line of this command in the trace of its run
