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
from typing import Any, Collection, Mapping

from tools import output_guard
from tools.fixes import fix_for
from tools.json_cli import JsonArgumentParser
from tools.case_projections import CUSTOM_KEYS as _CUSTOM_KEYS, HEADERS as _HEADERS, formula_safe as _formula_safe
from tools.zephyr_csv import detect_delimiter

TEMPLATE_LIMIT = 1024 * 1024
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
    "ZEPHYR_EXPORT_CONFLICT": "рядом уже лежит другой .zephyr-import.csv: переименуйте или удалите его, если он больше не нужен",
}


NO_FIELDS = "Файл не загрузится, если в вашем Zephyr есть обязательные поля (АС, Команда…): в нём они пустые."
THREE_STEPS = ("Создайте в Zephyr пустой кейс с заполненными обязательными полями, выгрузите его в CSV, положите в проект "
               "и скажите агенту: «возьми поля Zephyr из файла <путь>».")
READY_NO_FIELDS = "Поля Zephyr не заданы: АС, Команда и другие обязательные поля в файле будут пустыми, и Zephyr может его не принять."
READY_NO_FIELDS_FIX = ("пока агент пишет кейсы, создайте в Zephyr пустой тест-кейс с заполненными обязательными полями, выгрузите его в CSV и положите в проект; "
                       "потом скажите агенту: «возьми поля Zephyr из файла <путь к выгрузке>».")
SCALE_SUFFIX = ".zephyr-scale.csv"
IMPORT_SUFFIX = ".zephyr-import.csv"


class ZephyrTemplateError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code, self.hint = code, _HINTS[code]
        super().__init__(f"{code}: {detail or self.hint}")


@dataclass(frozen=True)
class Template:
    path: str
    digest: str
    delimiter: str
    header: list[str]
    values: dict[str, str] = field(default_factory=dict)


def read_template(project: Path, relative: str) -> Template:
    """Read the template inside the project, through no link or junction, and take the first filled stub row."""
    project = Path(project).resolve()
    candidate = project / relative
    try:
        parts = candidate.relative_to(project).parts if not Path(relative).is_absolute() else ()
        if not parts or ".." in parts:
            raise ValueError
        current = project
        for part in parts:
            current = current / part
            if current.is_symlink() or getattr(os.path, "isjunction", lambda _p: False)(current):
                raise ValueError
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
    rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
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
    return Template(relative.replace("\\", "/"), "sha256:" + hashlib.sha256(raw).hexdigest(), delimiter, [hide_text(column) for column in header], values)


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
    return value if isinstance(value, str) and value else None


def _install(project: Path, root: Path, target: Path, data: bytes) -> None:
    """Write the import CSV below the run through ``confined_output``: no link is followed; another file of that name is a conflict."""
    from tools.confined_output import atomic_write_confined_bytes_at_root

    if target.is_symlink() or target.exists():
        if target.is_symlink() or not target.is_file() or target.read_bytes() != data:
            raise ZephyrTemplateError("ZEPHYR_EXPORT_CONFLICT", str(target))
        return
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
    """The path of the template as a person is shown it: by its text a path inside the project, and no line the rules of secrets read as a value; else ``None`` (the words go without it)."""
    from tools.secret_rules import quoted_line_rule  # the one check of a text a person is shown: loaded where the path of the template is shown

    try:
        output_guard.project_path(project, setting)
    except output_guard.OutputRefused:
        return None
    return None if quoted_line_rule(".md", setting) else setting.replace("\\", "/")


def _command(project: Path, root: Path, bundle_csv: Path) -> str | None:
    """The command that builds the file by the template, as the agent runs it; ``None`` where a path of it cannot be printed for any shell."""
    from tools.run_scan import HostStop, printed  # the heavy module of scan, above this one: loaded where the command is printed

    try:
        return f"{printed(sys.executable)} -m tools.zephyr_template_export --project {printed(project)} --run {root.name} --cases {printed(bundle_csv)}"
    except HostStop:
        return None


def _built(root: Path, target: Path, setting: str) -> bool:
    """The file by the template lies beside the set, the record of its export holds, the template it names is the one of the settings and has the bytes it had: the file is the file of this template."""
    if target.is_symlink() or not target.is_file():
        return False
    from tools.run_report import zephyr_import_made_from  # the one reader of zephyr-import.json: its template path and its digest are judged there, never trusted from the file

    return zephyr_import_made_from(root, setting)


def zephyr_file(project: Path, root: Path, bundle_csv: Path) -> dict[str, Any] | None:
    """Where the file for Zephyr of an accepted set stands with the fields of Zephyr: ``none`` (no template: its fields are empty), ``set`` (a template, the file by it is not built:
    ``import_file`` is where it will be, ``command`` builds it) or ``built``; ``file`` is the file to load, from the project.  The name of the built file is made from the set, not read from the record.
    ``None`` where the settings do not read."""
    project = Path(project).resolve()
    try:
        setting = _template_setting(project)
    except Exception:  # noqa: BLE001 - see template_is_set
        return None
    if setting is None:
        return {"state": "none", "file": _shown(project, bundle_csv)}
    target = bundle_csv.with_name(bundle_csv.name.removesuffix(SCALE_SUFFIX) + IMPORT_SUFFIX)
    template = _template_words(project, setting)
    if _built(Path(root), target, setting):
        return {"state": "built", "template": template, "file": _shown(project, target)}
    command = _command(project, Path(root), bundle_csv)
    return {"state": "set", "template": template, "file": _shown(project, bundle_csv), "import_file": _shown(project, target), **({"command": command} if command else {})}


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
    from tools.model_records import as_recorded  # a closed run is read as it was recorded (like its report): a file of the project edited since is no part of it; lazy: read by this command only

    with as_recorded(root) if state["attempts"] and state["attempts"][-1]["state"] == "TERMINAL" else contextlib.nullcontext():
        try:  # the cases are a file of the bundle this run published: <run>/published, judged by its text and place before it is opened
            bundle_csv = output_guard.input_file(bundle_csv, root)
            if (root / "published") not in bundle_csv.parents:
                raise ValueError
            base = bundle_csv.name.removesuffix(".zephyr-scale.csv")
            if base == bundle_csv.name:
                raise ValueError
            document = json.loads(output_guard.input_file(bundle_csv.with_name(base + ".json"), root).read_text(encoding="utf-8"))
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
        if expected != cases_bytes:
            raise ZephyrTemplateError("ZEPHYR_EXPORT_CASES", f"{bundle_csv}: файл не соответствует документу рядом (.json); пересоберите bundle: submit --stage tc-reviewer:canonical")
        from tools.cases_import import run_hidden_cases

        hidden = run_hidden_cases(root, state["attempts"][-1]["attempt_id"])
        data = build_import_csv(cases_bytes, document, template, automated_case_ids=automated, withheld={item["key"] for item in hidden["withheld"]})
        target = bundle_csv.with_name(base + ".zephyr-import.csv")
        _install(project, root, target, data)
        added = [column for column in template.header if column not in _HEADERS]
        named = [column for column in added if len(column) <= 80 and column == " ".join(column.split())]  # a long or many-line name of the human's template is counted, not printed
        result = {
            "status": "ok", "output": str(target), "template_path": template.path, "template_digest": template.digest,
            "delimiter": template.delimiter, "columns_added": named, **({"columns_added_other": len(added) - len(named)} if len(added) > len(named) else {}),
            "rows": sum(1 for _ in csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), delimiter=template.delimiter)) - 1,
            **({"withheld": hidden["withheld"]} if hidden["withheld"] else {}), **({"to_check": hidden["check"]} if hidden["check"] else {}),  # by Key and row, never a value
        }
        record = {key: result[key] for key in ("output", "template_path", "template_digest", "columns_added", "columns_added_other", "rows", "withheld", "to_check") if key in result}
        atomic_write_confined_bytes_at_root(project, root, root / "zephyr-import.json",
                                            json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8") + b"\n")
        return {**result, **_after_build(project, root, bundle_csv, _run["manifest"], state)}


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
