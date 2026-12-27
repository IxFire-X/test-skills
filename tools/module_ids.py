"""The id of a module of .skillsrc is the path of its folder (``api``, ``services/core``).

Hex of the folder name (``root--617069``) is kept for names the id cannot carry, and as the old form: ``--module`` still
takes it, with the warning MODULE_ID_LEGACY and the new id.  A ``.`` stays out of the plain set: ``modules.<id>.stack.language``
(the field of a question) is split on dots.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from tools.command_text import printed, printed_or
from tools.secret_rules import quoted_line_rule, shown_word

_PLAIN = re.compile(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*")


def legacy_module_id(root: str) -> str:
    """The earlier id: ``root`` for the project folder, else ``root--`` and the hex of each path part."""
    if root == ".":
        return "root"
    return "root--" + "--".join(part.encode("utf-8").hex() for part in root.split("/"))


def module_id_for(root: str) -> str:
    """The current id of the module whose folder is ``root`` (a path from the project root, ``.`` for the root itself)."""
    if root == ".":
        return "root"
    if root == "root" or _PLAIN.fullmatch(root) is None:  # a folder named root would be the id of the project folder
        return legacy_module_id(root)
    return root


def _given(value: str) -> str:
    return value.strip().replace("\\", "/").rstrip("/")


def _root(module: Mapping[str, Any]) -> str | None:
    root = module.get("root")
    return root if isinstance(root, str) and root else None


def alias_match(modules: Sequence[Mapping[str, Any]], given: str) -> Mapping[str, Any] | None:
    """The one module whose current or old id (of its folder) is ``given``; none when there is no such, or several."""
    wanted = _given(given)
    found = [module for module in modules
             if (root := _root(module)) is not None and wanted in {module_id_for(root), legacy_module_id(root)}]
    return found[0] if len(found) == 1 else None


def select(modules: Sequence[Mapping[str, Any]], given: str) -> Mapping[str, Any] | None:
    """The module named by ``--module``: the exact id of .skillsrc first, then the id of its folder in either form."""
    exact = [module for module in modules if module.get("id") == given]
    if len(exact) == 1:
        return exact[0]
    return None if exact else alias_match(modules, given)


def legacy_warning(module: Mapping[str, Any], given: str | None) -> str | None:
    """MODULE_ID_LEGACY when ``--module`` is the hex form of a folder that now has a plainer id."""
    root = _root(module)
    if given is None or root is None:
        return None
    current, old = module_id_for(root), legacy_module_id(root)
    if _given(given) != old or old == current:
        return None
    return f"MODULE_ID_LEGACY: --module {given} — старая запись id; id этого модуля теперь {current}, пишите --module {current}"


def current_id(modules: Sequence[Mapping[str, Any]], given: str | None) -> str | None:
    """``given`` as the id the discovery of ``modules`` gives that module (``given`` itself when it names none)."""
    if given is None:
        return None
    module = select(modules, given)
    return str(module["id"]) if module is not None and isinstance(module.get("id"), str) else given


def _id(module: Mapping[str, Any]) -> str:
    """The id of a module as a message says it: the word of the ``.skillsrc``, or its place where the rules read it as a password or a token."""
    return shown_word(module.get("id"), ".skillsrc: id модуля")


def module_unknown(modules: Sequence[Mapping[str, Any]], module_id: str | None) -> tuple[str, str]:
    """``(text, fix)`` of ``MODULE_UNKNOWN`` — the one text of ``ready`` and ``scan``."""
    known = ", ".join(f"{_id(row)} (root {row.get('root')})" for row in modules)
    ids = [_id(row) for row in modules]
    return (f"модуля {shown_word(module_id, '--module')} нет в .skillsrc: --module — id модуля или путь его папки; модули: {known}",
            f"--module {printed_or(ids[0], '<id>')}" if len(ids) == 1 else "--module <id>: " + " | ".join(ids))


module_said = _id  # the public name: the rows of the plan of a scan name a module the same way


def module_words(module: str | None) -> str:
    """`` --module <id>`` of a printed command; a name the rules read as a secret is left out of it (the command then names no module: the person adds the one the file holds)."""
    return f" --module {printed(module)}" if module and quoted_line_rule("", module) is None else ""
