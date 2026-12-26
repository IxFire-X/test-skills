#!/usr/bin/env python3
"""Validate a JSON artifact against a Draft 2020-12 JSON Schema."""

from __future__ import annotations

from pathlib import Path
from typing import Any

try:
    if __package__:
        from .schema_engine import SchemaError
    else:  # direct CLI execution
        from schema_engine import SchemaError
except ImportError as error:  # pragma: no cover
    SchemaError = Exception
    _IMPORT_ERROR = error
else:
    _IMPORT_ERROR = None

try:
    if __package__:
        from .schema_validation import SchemaRegistryError, StrictJsonError, classify_version, diagnostic, load_json_strict, schema_diagnostics, validator_for
    else:  # direct CLI execution
        from schema_validation import SchemaRegistryError, StrictJsonError, classify_version, diagnostic, load_json_strict, schema_diagnostics, validator_for
except ImportError as error:  # pragma: no cover
    SchemaRegistryError = StrictJsonError = Exception
    _SCHEMA_VALIDATION_IMPORT_ERROR = error
else:
    _SCHEMA_VALIDATION_IMPORT_ERROR = None


def _report_error(message: str) -> tuple[int, dict[str, Any]]:
    return 2, {"status": "error", "errors": [{"path": "", "message": message}]}


def _truncated(path: Path) -> tuple[int, dict[str, Any]] | None:
    """An answer cut in the middle (open string or bracket at the end) — its bytes, a hint and a retry prompt."""
    from tools.step_limits import OUTPUT_TRUNCATED, TRUNCATED_HINT, looks_truncated, truncated_message

    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if not looks_truncated(raw.decode("utf-8", "replace")):
        return None
    return 2, {"status": "error", "errors": [diagnostic("", OUTPUT_TRUNCATED, truncated_message(len(raw)))],
               "retry_prompt": (f"Твой ответ оборван на {len(raw)} Б: JSON не закрыт. Верни тот же ответ целиком одним JSON, "
                                "компактно, без отступов и переносов строк; ничего не сокращай и не опускай."),
               "hint": TRUNCATED_HINT}


def _root_for_schema(schema_path: Path) -> Path:
    return schema_path.resolve().parent.parent


def validate(schema_path: str, artifact_path: str) -> tuple[int, dict[str, Any]]:
    """Validate one artifact; cross-artifact execution evidence belongs to V3 workflow tools."""
    if _IMPORT_ERROR is not None:
        return _report_error(f"missing dependency: {_IMPORT_ERROR}")
    if _SCHEMA_VALIDATION_IMPORT_ERROR is not None:
        return _report_error(f"schema validation unavailable: {_SCHEMA_VALIDATION_IMPORT_ERROR}")
    try:
        from tools.output_guard import package_file
        from tools.run_store import input_file  # a layer above this module: the file lies in a run

        # the schema is a file of the package, the artifact a file of a run (<run>/tmp/): the place of both before either is opened
        schema_file, artifact_file = package_file(schema_path), input_file(artifact_path, None)
    except (ValueError, OSError) as error:  # OutputRefused is a ValueError
        return _report_error(f"path refused: {error}")
    root = _root_for_schema(schema_file)
    try:
        validator_for(schema_file, root)
    except (SchemaRegistryError, StrictJsonError, SchemaError) as error:
        return _report_error(f"schema unreadable: {error}")
    try:
        artifact = load_json_strict(artifact_file)
    except StrictJsonError as error:
        truncated = _truncated(artifact_file)
        return truncated if truncated is not None else _report_error(f"artifact unreadable: {error}")
    try:
        schema = load_json_strict(schema_file)
    except StrictJsonError as error:
        return _report_error(f"schema unreadable: {error}")
    if (
        isinstance(schema, dict)
        and schema.get("properties", {}).get("schema_version", {}).get("const") in {"3.0.0", "4.0.0"}
        and classify_version(artifact)["code"] == "V2_1_BREAKING_CHANGE"
    ):
        return 1, {
            "status": "invalid",
            "errors": [diagnostic("/schema_version", "V2_1_BREAKING_CHANGE", "schema version 2.1.0 is incompatible with canonical model 3.0.0")],
        }
    try:
        errors = schema_diagnostics(artifact, schema_file, root)
    except Exception as error:  # noqa: BLE001  # pragma: no cover
        return _report_error(f"runtime error: {error}")
    if errors:
        return 1, {"status": "invalid", "errors": errors, "retry_prompt": retry_prompt(artifact, errors)}
    return 0, {"status": "valid", "errors": []}


HINT_LIMIT = 80
RETRY_ERRORS = 20
RETRY_BYTES = 4096
RETRY_TAIL = "Исправь только эти поля и верни весь JSON заново по той же схеме."
RETRY_TAIL_MORE = "Исправь поля выше и остальные из полного списка и верни весь JSON заново по той же схеме."


def _short(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= HINT_LIMIT else text[: HINT_LIMIT - 1] + "…"


def _value_at(artifact: Any, pointer: str) -> Any:
    value = artifact
    for token in [part.replace("~1", "/").replace("~0", "~") for part in pointer.split("/")[1:]] if pointer else []:
        value = value[int(token)] if isinstance(value, list) else value[token]
    return value


def _extra_keys(artifact: Any, error: dict[str, str]) -> list[str]:
    """The keys of one object the schema does not know: the path of the error names the first, its message all of them."""
    try:
        owner = _value_at(artifact, (error.get("path") or "").rsplit("/", 1)[0])
    except (KeyError, IndexError, TypeError, ValueError):
        return []
    said = error.get("message") or ""
    return [key for key in sorted(owner) if repr(key) in said] if isinstance(owner, dict) else []


def _at(artifact: Any, pointer: str) -> str:
    try:
        value = _value_at(artifact, pointer)
    except (KeyError, IndexError, TypeError, ValueError):
        return "поле отсутствует"
    if isinstance(value, dict):
        return f"объект с ключами {_short(', '.join(sorted(value)) or '—')}"
    if isinstance(value, list):
        return f"массив из {len(value)} элементов"
    import json

    return _short(json.dumps(value, ensure_ascii=False))


def retry_prompt(artifact: Any, errors: list[dict[str, str]], full_list: str = "") -> str:
    """The text for the one retry of a model stage — each error's path, what is expected and what came."""
    lines = ["Ответ не прошёл проверку схемы:"]
    # The retry input grows by at most RETRY_BYTES: the first RETRY_ERRORS errors that fit, then a count of the rest.
    budget = RETRY_BYTES - len(lines[0].encode("utf-8")) - len(RETRY_TAIL.encode("utf-8")) - 64
    shown = 0
    for error in errors[:RETRY_ERRORS]:
        path = _short(error.get("path") or "/")
        line = f"- {path}: ожидается {error.get('code', '')} ({_short(error.get('message', ''))}); пришло {_at(artifact, error.get('path') or '')}"
        if error.get("code") == "SCHEMA_ADDITIONAL_PROPERTIES":  # the path ends at the extra key: not a code the value should have been
            extra = _extra_keys(artifact, error)
            line = (f"- {path}: лишний ключ {(error.get('path') or '').rsplit('/', 1)[-1]} — убери его" if len(extra) < 2 else
                    f"- {_short((error.get('path') or '').rsplit('/', 1)[0] or '/')}: лишние ключи {', '.join(map(_short, extra))} — убери их")
        if len(line.encode("utf-8")) + 1 > budget:
            break
        budget -= len(line.encode("utf-8")) + 1
        lines.append(line)
        shown += 1
    if len(errors) > shown:
        lines.append(f"и ещё {len(errors) - shown} ошибок" + (f" — полный список: {full_list}" if full_list else ""))
    lines.append(RETRY_TAIL_MORE if len(errors) > shown else RETRY_TAIL)
    return "\n".join(lines) + "\n"


def _emit(report: dict[str, Any]) -> None:
    from tools.json_cli import emit_json

    emit_json(report)


def main() -> int:
    from tools.json_cli import JsonArgumentParser  # the parser of the package: a path on a share is refused while it is read

    class _Parser(JsonArgumentParser):
        def error(self, message: str) -> None:
            _emit({"status": "error", "errors": [{"path": "", "message": f"argument error: {message}"}]})
            raise SystemExit(2)

    parser = _Parser(description=__doc__)
    parser.add_argument("schema_path")
    parser.add_argument("artifact_path")
    args = parser.parse_args()
    exit_code, report = validate(args.schema_path, args.artifact_path)
    _emit(report)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
