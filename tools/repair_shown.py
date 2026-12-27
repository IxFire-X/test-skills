"""The change of a repair as the report may print it: a diff built here from the bytes that ran and the content of the accepted answer, never taken from a model, and printed only
where its text is safe to show (security V3-U5, V3-U6, V3-U7).  Functions of values only; a module of mode B."""
from __future__ import annotations

import difflib
import unicodedata
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools.cases_import import hide_text  # the rules of secrets on a text a person is shown
from tools.secret_rules import secret_rule  # the rules of secrets of a file of the project

CHECK_WORDS = ("assert", "raises", "skip", "xfail", "assum", "Assum", "abort")  # a change of a line with one of these is not printed: a check is read in the files of the run (V3-U7)
UNSEEN = frozenset({"Cc", "Cf", "Zl", "Zp"})  # the categories of the signs that are not seen, turn a text over or end a line; a tab is the one that stays
SECRET = "в правке похожее на пароль или токен — смотрите файл прогона"


def shown_files(before: Mapping[str, tuple[str, str]], files: Sequence[Mapping[str, Any]], module: str = ".") -> dict[str, Any]:
    """``{"files": [lines of the diff, …]}`` of the *files* of an accepted answer (``path``, ``content``) over *before* (path → id and content of the file that ran), or
    ``{"why": …}`` — one line, with ``read`` where it sends the person to the file of the answer — where the change must not be printed: a file that did not run; a name that does not print; a value that reads as a password or a token; a sign
    that is not seen; a changed line with a check.  The ends of the lines are not part of the diff.  *module*: the folder of the module the paths are of, "." at the root of the project — the
    names in the diff are from that root, so that the person applies it there."""
    shown = []
    for item in files:
        path, after = item.get("path"), item.get("content")
        known = before.get(path) if isinstance(path, str) else None
        if known is None or not isinstance(after, str):
            return {"why": "ответ правщика не читается"}
        if not path.isprintable() or not module.isprintable():
            return {"why": "имя файла в ней не печатается"}
        if any(secret_rule(Path(path), text.encode("utf-8", "replace")) for text in (known[1], after)):
            return {"why": SECRET, "read": True}
        old, new = (text.replace("\r\n", "\n").removesuffix("\n").split("\n") for text in (known[1], after))
        name = path if module == "." else f"{module}/{path}"
        diff = list(difflib.unified_diff(old, new, f"a/{name}", f"b/{name}", n=3, lineterm=""))
        if not diff:
            return {"why": "в ней изменены только концы строк"}
        if any(sign != "\t" and unicodedata.category(sign) in UNSEEN for line in diff for sign in line):
            return {"why": "в правке есть невидимые знаки"}
        if hide_text("\n".join(diff)) != "\n".join(diff):
            return {"why": SECRET, "read": True}
        if any(word in line for line in diff[2:] if line.startswith(("-", "+")) for word in CHECK_WORDS):  # diff[:2] are the two names of the file
            return {"why": "она меняет строку с проверкой (assert, raises, skip, xfail, assume, abort) — сверьте её по файлу прогона", "read": True}
        shown.append(diff)
    return {"files": shown}
