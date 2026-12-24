"""0.10.1: every ``*.md`` file a text of a delivery names is a file of that very delivery (the profile the text is in: ``cases-only``, ``mode-b``) — a text of the kit that sends the reader to a file the kit does not carry
is a broken link (the one test of ``USAGE.md`` held only one such name).

What is a link and what is not.  A name is a link to a file of the package when it is the path of a file of the package registry (``release/manifest.json``): as written, below the folder of the text that names it
(``../orchestrate/references/x.md``, ``references/mode-b.md``), or below the place the package is put into a project (``.tools/test-skills/skills/...``); a name with no folder is a link when a file of the package is
called so.  Any other name is a file of the person's project, of a run or of an example (``report.md``, ``spec.md``, ``docs/req.md``, ``.code-map.md``): it is not looked for.  A name in capitals with no folder
(``HOW-TO-USE-AUTOTESTS.md``) is always a link: a typo of one must not pass as an example."""
from __future__ import annotations

import posixpath
import re
from pathlib import Path

import pytest

from tools import pack_registry

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = {row["path"] for row in pack_registry.registry_rows(ROOT)}
NAME = re.compile(r"(?<![\w./-])((?:[\w.-]+/)*[\w.-]+\.md)\b")
INSTALLED = ".tools/test-skills/"  # where QUICKSTART.md puts the package in a project
# the mentions that name a file the profile does not carry on purpose: (the text, the name) -> the words of the same text that say so
SAID = {
    ("HOW-TO-USE.md", "HOW-TO-USE-AUTOTESTS.md"): "если файла нет, поставка — только для кейсов",
    ("README.md", "HOW-TO-USE-AUTOTESTS.md"): "есть только в поставке с файлом",
    ("skills/orchestrate/SKILL.md", "references/mode-b.md"): "`cases-only` has none",
    ("CONTRACTS.md", "skills/tc-to-autotest/SKILL.md"): "in the delivery of the profile `cases-and-autotests` only",
    ("CONTRACTS.md", "skills/autotest-reviewer/SKILL.md"): "in the delivery of the profile `cases-and-autotests` only",
}


def _files(name: str, text: str, files: set[str]) -> list[str]:
    """The files of *files* the *name* written in the text *text* stands for."""
    name = name.removeprefix(INSTALLED)
    own = {posixpath.normpath(name), posixpath.normpath(posixpath.join(posixpath.dirname(text), name))} & files
    return sorted(own) or ([path for path in sorted(files) if posixpath.basename(path) == name] if "/" not in name else [])


def _mentions(profile: str) -> list[tuple[str, str, str]]:
    kept = set(pack_registry.profile_paths(PACKAGE, profile))
    rows = []
    for text in sorted(path for path in kept if path.endswith(".md")):
        body = (ROOT / text).read_text(encoding="utf-8")
        rows += [(text, match.group(1), body) for match in NAME.finditer(body)]
    return rows


def _said(text: str, name: str, body: str) -> bool:
    return (text, name) in SAID and SAID[(text, name)] in body


@pytest.mark.parametrize("profile", ["cases-only", "mode-b"])
def test_every_md_file_a_text_of_a_delivery_names_is_in_that_delivery(profile: str) -> None:
    kept = set(pack_registry.profile_paths(PACKAGE, profile))
    broken = sorted({f"{text}: {name}" for text, name, body in _mentions(profile) if _files(name, text, PACKAGE) and not _files(name, text, kept) and not _said(text, name, body)})
    assert not broken, f"a text of the {profile} delivery names a file the delivery does not carry: {broken}"


@pytest.mark.parametrize("profile", ["cases-only", "mode-b"])
def test_a_name_in_capitals_with_no_folder_is_a_file_of_the_package_not_a_typo(profile: str) -> None:
    typos = sorted({f"{text}: {name}" for text, name, _body in _mentions(profile) if re.fullmatch(r"[A-Z][A-Z0-9-]*\.md", name) and not _files(name, text, PACKAGE)})
    assert not typos, f"a name of a document of the package that the package does not have: {typos}"


def test_a_mention_that_is_let_through_is_still_there_and_still_the_one_the_profile_does_not_carry() -> None:
    seen = {(text, name) for text, name, _body in _mentions("cases-only")}
    kept = set(pack_registry.profile_paths(PACKAGE, "cases-only"))
    for (text, name), words in SAID.items():
        assert (text, name) in seen and not _files(name, text, kept) and words in (ROOT / text).read_text(encoding="utf-8"), (text, name)
