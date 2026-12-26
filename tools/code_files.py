"""``python -m tools.code_files --project <abs> [--module <ID> | --folder <path in the project>]`` — the sources that «проверь код, документа нет» may open, by the rules of the
inventory.  Reads only: no run, no journal, no file is written."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Iterable, Sequence

from tools.confined_output import is_reparse
from tools.json_cli import JsonArgumentParser
from tools.project_inventory import build_inventory
from tools.scan_rules import closing_glob, is_source
from tools.skillsrc_manifest import SkillsrcError, normalize_skillsrc, parse_skillsrc_bytes, resolve_module_root, select_module

LISTED = 600  # sources named at most: a larger module is asked for folder by folder


def code_files(project: Path, module: str | None = None, folder: str | None = None) -> dict[str, Any]:
    project = project.absolute()
    modules: list[Any] = []  # whose ``paths.exclude`` holds: the module taken; of a folder — every module, or the folder would open what they keep from the model
    if os.path.lexists(settings := project / ".skillsrc"):
        if is_reparse(settings):
            raise SkillsrcError("skillsrc_link", ".skillsrc is a link: it is not read")
        document = normalize_skillsrc(parse_skillsrc_bytes(settings.read_bytes(), project=project))
        modules = document["modules"] if folder is not None else [select_module(document, module)]
    chosen: Any = {"root": folder or "."} if folder is not None or not modules else modules[0]
    excludes = [str(glob) for one in modules for glob in (one.get("paths") or {}).get("exclude") or []]
    root = project / resolve_module_root(project, chosen).relative_to(project.resolve())  # no «..», no way out of the project, no link on the way
    inventory = build_inventory(project, root, skill_pack_root=Path(__file__).resolve().parents[1])
    inside = "" if inventory["module"] == "." else inventory["module"] + "/"
    def paths(rows: Iterable[Any], reason: str | None = None) -> list[str]:
        return [row["project_path"] for row in rows if row["project_path"].startswith(inside) and (reason is None or row["reason_code"] == reason)]

    found = {"files": [path for path in paths(inventory["files"]) if is_source(path.rsplit("/", 1)[-1])],
             "not_opened": [path for path in paths(inventory["exclusions"], "SECRET_SUSPECTED") if is_source(path.rsplit("/", 1)[-1])],
             "links": paths(inventory["exclusions"], "REPARSE_ESCAPE")}
    closed = {path for rows in found.values() for path in rows if closing_glob(path, excludes) is not None}  # the comparison of context_filter
    given = {key: [path for path in rows if path not in closed and path.isprintable()] for key, rows in found.items()}  # a path goes to a person only as it shows
    return {"module": inventory["module"], **given, "files": given["files"][:LISTED], "more": max(0, len(given["files"]) - LISTED), "excluded": len(closed),
            "unnamed": sum(map(len, found.values())) - len(closed) - sum(map(len, given.values()))}


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = JsonArgumentParser(description="The sources a check of code without a document may open. Reads only.")
    parser.add_argument("--project", required=True)
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--module")
    where.add_argument("--folder")
    args = parser.parse_args(argv)
    try:
        said: dict[str, Any] = {"status": "ok", "result": code_files(Path(args.project), args.module, args.folder)}
    except (ValueError, OSError) as error:  # the refusals of the settings and of the inventory are ValueError
        said = {"status": "error", "code": str(getattr(error, "code", "code_files_unreadable")).upper(), "message": "".join(sign for sign in str(error) if sign.isprintable())[:300],
                "fix": "--module <ID of modules[] in .skillsrc> or --folder <folder inside the project>"}
    print(json.dumps(said, ensure_ascii=False, sort_keys=True))
    return 0 if said["status"] == "ok" else 2


if __name__ == "__main__":
    raise SystemExit(main())
