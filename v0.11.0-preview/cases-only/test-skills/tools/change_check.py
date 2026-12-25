"""v0.11 В18, step 2: «проверь изменение» — the check of a document whose ``--docs`` name one change of OpenSpec.

The check reads no code of the project: no marking is asked, its step comes right after the scan.  The requirements of the base specifications of the areas of the change are
numbered R01.., the ADDED and MODIFIED requirements of its delta files are the numbered items
the model answers one by one (``skills/orchestrate/references/check-change.md``).  The answer is closed: every item once, no other key, short strings.  The code checks
each quote against the requirement it names (what is not confirmed is folded), keeps three «not said» of an item and counts the cases of the last accepted run the change
makes stale (``carry.accepted_links``)."""
from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from tools import carry, check_page, check_run
from tools.build_context import OPENSPEC_PATH
from tools.cases_import import hide_document
from tools.confined_output import atomic_write_confined_bytes_at_root
from tools.doc_sections import resolve_spec
from tools.openspec_headings import headings as read_headings, renames
from tools.model_records import named_docs
from tools.openspec_scope import DISPUTED, PARTIAL
from tools.run_journal import CHECK_ANSWER_KIND
from tools.run_store import project_of, read_run

STEP = "check:change"
ROLE_FILE = Path(__file__).resolve().parents[1] / "skills" / "orchestrate" / "references" / "check-change.md"
BASE_FILE, ITEMS_FILE = "change-base.md", "change-items.md"
MOST = 3  # «not said» of an item
SAID_MOST, NAME_MOST = 1200, 80  # the words of the chat on any change, and the name of the change in them
ROWS, LETTERS, WHOLE = 60, 2000, 200_000  # the answer: rows of a list, a string, the whole of it
START = "Проверяю изменение {} против действующих требований: что противоречит и чего не сказано. С кодом не сравниваю, кейсы не пишу, файлы не меняю."
MIXED = ("--check doc проверяет изменение OpenSpec по одной его папке: openspec/changes/<имя> без других документов; spec.md областей берётся сам. "
         "Названо вместе: {}")
TITLE = "Проверка изменения"
HEAD = "Ниже — ответ модели на проверку изменения: её слова, рядом слова действующих требований. Это не приёмка."
AGAINST, STALE_CASES, DOUBT_CASES = "Противоречит действующему", "Устареют кейсы", "Под вопросом, пока противоречие не решено"
NOT_SAID, FOLDED, CLEAN = "Не сказано", "Не подтвердились по тексту требований", "Пункты без замечаний"
NO_CASES = "Принятых кейсов по этим требованиям в проекте нет — какие устареют, не считаю."
NEW_ONLY = "Действующие требования изменение не меняет и не удаляет — кейсы по связям не устаревают."
NO_BASE = "Действующих требований по областям изменения нет: противоречия с ними не искал."
NOTHING = "Это не значит, что в изменении нет дыр: проверка видит только то, что можно заметить по тексту."
NOT_APPLIED = "Не применено"  # the points of the change the composition of the requirements did not take


def change_of(docs: Sequence[str]) -> str | None:
    """The live change the documents of a check ask about — a delta file of it among them; None where there is none.  A file beside it, of another change or of none, is
    refused: the requirements that stand are the ``spec.md`` of its areas, taken by the code."""
    paths = [doc.replace("\\", "/").partition("#")[0] for doc in docs]
    names = sorted({found[3] for path in paths if (found := OPENSPEC_PATH.fullmatch(path)) and found[3] and found[3] != "archive"})
    if not names:
        return None
    others = [path for path in paths if not path.startswith(f"openspec/changes/{names[0]}/")]
    if others:
        raise ValueError(MIXED.format(", ".join([f"openspec/changes/{names[0]}", *others])))
    return names[0]


def of_docs(project: Path, docs: Sequence[str]) -> str | None:
    """:func:`change_of` of the values of ``--docs`` of a scan, however they were typed."""
    from tools.run_scan import relative_to_project  # the scan stands above: up the layers only inside a function

    return change_of([relative_to_project(project.resolve(), resolve_spec(project, doc)[0]) for doc in docs])


def of_run(root: Path) -> str | None:
    """The change the check run in *root* asks about; None in any other run."""
    if (read_run(Path(root))["manifest"].get("scan_request") or {}).get("check") != "doc":
        return None
    try:
        return change_of(named_docs(project_of(Path(root)), Path(root)))
    except ValueError:  # a mix is refused by the scan: no run holds one
        return None


def _said(text: Any) -> str:
    """A word of the model or of the documents as the person reads it: cleaned by the one rule, one line."""
    return " ".join(check_page.readable(str(text))[0].split())


def _blocks(text: str) -> list[tuple[str, str, str]]:
    """``(section, name, text under the heading)`` of every «### Requirement:» of a file of a specification."""
    found = read_headings(text)
    rows, section = [], ""
    for index, heading in enumerate(found):
        if heading.kind == "section":
            section = heading.name.removesuffix(" Requirements")
        elif heading.kind == "requirement":
            end = next((item.start for item in found[index + 1:] if item.kind in ("section", "requirement", "")), len(text))
            rows.append((section, heading.name, text[heading.end:end].strip()))
    return rows


def _renamed(text: str) -> dict[str, str]:
    """``TO name → FROM name`` of the RENAMED of a delta file."""
    found, pairs, old = read_headings(text), {}, None
    for index, heading in enumerate(found):
        if heading.kind == "section" and heading.name.removesuffix(" Requirements") == "RENAMED":
            for kind, name in renames(text, found, index):
                if kind == "FROM":
                    old = name
                elif old is not None:
                    pairs[name], old = old, None
    return pairs


def compose(held: Mapping[str, str], docs: Sequence[str]) -> dict[str, Any]:
    """What the model reads, from the texts *held* (path → text) of the run and the files ``--docs`` names: the requirements of the areas of the change (``R01``..), its
    items, what it removes and renames, the names (``wanted``) of the requirements that stand and that it changes, how many ``points`` it has and how many of them edit a
    requirement that is not there (``missing``).  Values read as passwords are hidden."""
    deltas = sorted((path, found[4]) for path in docs if (found := OPENSPEC_PATH.fullmatch(path)) and found[3])
    areas = sorted({area for _path, area in deltas})
    requirements: list[dict[str, str]] = []
    hidden = 0

    def clean(text: str) -> str:
        nonlocal hidden
        words, lines = hide_document(text)
        hidden += lines
        return words

    for area in areas:
        for _section, name, body in _blocks(held.get(f"openspec/specs/{area}/spec.md", "")):
            requirements.append({"id": f"R{len(requirements) + 1:02}", "area": area, "name": name, "text": clean(body)})
    ids = {(row["area"], row["name"]): row["id"] for row in requirements}
    items: list[dict[str, Any]] = []
    removed: list[str] = []
    renamed: list[tuple[str, str]] = []
    wanted: set[tuple[str, str]] = set()
    points = missing = 0
    for path, area in deltas:
        text = held.get(path, "")
        pairs = _renamed(text)
        renamed += [(ids.get((area, old), old), clean(new)) for new, old in pairs.items()]
        wanted |= {(area, old) for old in pairs.values()}
        points += len(pairs)
        missing += sum((area, old) not in ids and (area, new) not in ids for new, old in pairs.items())  # renamed already: no loss
        for section, name, body in _blocks(text):
            old = pairs.get(name, name)
            points += section in ("ADDED", "MODIFIED", "REMOVED")
            missing += section in ("MODIFIED", "REMOVED") and (area, old) not in ids and (area, name) not in ids
            if section == "REMOVED":
                removed.append(ids.get((area, old), ""))
                wanted.add((area, old))
            elif section in ("ADDED", "MODIFIED"):
                items.append({"number": len(items) + 1, "kind": section, "area": area, "name": clean(name), "text": clean(body),
                              "replaces": ids.get((area, old)) if section == "MODIFIED" else None})
                if section == "MODIFIED" and (area, old) in ids:
                    wanted.add((area, old))
    return {"areas": areas, "requirements": requirements, "items": items, "removed": [sid for sid in removed if sid], "renamed": renamed,
            "wanted": sorted(wanted), "hidden": hidden, "points": points, "missing": missing}


def _base_text(composed: Mapping[str, Any]) -> str:
    rows = [f"## {row['id']}. {row['name']} (область {row['area']})\n{row['text']}" for row in composed["requirements"]]
    return "\n\n".join(["# Действующий документ: требования с номерами", *(rows or [NO_BASE])]) + "\n"


def _items_text(name: str, composed: Mapping[str, Any]) -> str:
    parts, section = [f"# Изменение: {name}"], ""
    for item in composed["items"]:
        if item["kind"] != section:
            section = item["kind"]
            parts.append(f"## {section} Requirements")
        instead = f"(заменяет {item['replaces']})" if item["replaces"] else f"(область {item['area']})"
        parts.append(f"### Пункт {item['number']}. Requirement: {item['name']} {instead}\n{item['text']}")
    names = {row["id"]: row["name"] for row in composed["requirements"]}
    if composed["removed"]:
        parts.append("## Удаляются: после изменения не действуют\n" + "\n".join(f"- {sid}. {names[sid]}" for sid in composed["removed"]))
    if composed["renamed"]:
        parts.append("## Переименованы\n" + "\n".join(f"- {old}{f'. {names[old]}' if old in names else ''} — теперь «{new}»" for old, new in composed["renamed"]))
    return "\n\n".join(parts) + "\n"


def _composed(root: Path) -> tuple[str, dict[str, Any]]:
    """``(the change, compose)`` of the run, from the OpenSpec files its context receipts bind, checked against their bytes."""
    from tools.model_records import openspec_snapshots  # the records of the journal: up the layers only inside a function
    from tools.run_journal import derive_state  # the journal (its owner, not the facade)

    project = project_of(root)
    state = derive_state(root)
    held = {row["path"]: row["content"] for row in openspec_snapshots(project, root, state, state["attempts"][-1])}
    docs = named_docs(project, root)
    return str(change_of(docs)), compose(held, docs)


def _requirements_by_code(root: Path) -> None:
    """The requirements of the change as the code composes them, recorded once: the lines of what does not apply come from them.  No model is asked."""
    from tools.model_steps import openspec_marker_requirements  # the steps of the model take the check run: up the layers only inside a function
    from tools.run_journal import derive_state  # the journal (its owner, not the facade)

    openspec_marker_requirements(root, str(derive_state(root)["attempts"][-1]["attempt_id"]))


def ask(root: Path, step: Mapping[str, Any]) -> dict[str, Any]:
    """What the model reads for the check of the change; the two files are written while the step waits for its answer."""
    folder = root / "doc-sections"
    asked: dict[str, Any] = {"read": {"base": str(folder / BASE_FILE), "change": str(folder / ITEMS_FILE), "role_files": [str(ROLE_FILE)]}}
    if step["done"]:
        return asked
    project = project_of(root)
    name, composed = _composed(root)
    _requirements_by_code(root)
    hidden = composed["hidden"]
    for file, text in ((BASE_FILE, _base_text(composed)), (ITEMS_FILE, _items_text(name, composed))):
        text, lines = hide_document(text)  # the texts of the requirements are clean already, their names are not
        hidden += lines
        atomic_write_confined_bytes_at_root(project, root, folder / file, text.encode("utf-8"))
    asked["budget"], over = check_run.size(project, root, [folder / BASE_FILE, folder / ITEMS_FILE, ROLE_FILE], STEP, "разделить изменение на два поменьше")
    said = [asked["budget"]["human"]] if over else []
    if hidden:
        said.append(check_run.HIDDEN_DOCS.format(hidden))
    if said:
        asked["for_human"] = " ".join(said)
    return asked


def _refused(why: str) -> ValueError:
    return ValueError(f'MODEL_STAGE_ARTIFACT_INVALID: {why}; fix: в answer_slot один JSON {{"items": [{{"item": 1, "contradicts": [{{"requirement": "R01", "quote": "…", '
                      '"why": "…"}], "not_said": ["…"]}]} — каждый пункт изменения один раз, других полей нет; исправь и повтори submit')


def _word(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value) <= LETTERS


def answer_rows(value: Any, items: int) -> list[dict[str, Any]]:
    """The rows of the answer, one for each of the *items* of the change; anything else is refused."""
    if not (isinstance(value, Mapping) and set(value) == {"items"} and isinstance(value["items"], list) and len(json.dumps(value, ensure_ascii=False)) <= WHOLE):
        raise _refused(f"ответ проверки изменения — объект с одним полем items (не больше {WHOLE} знаков)")
    for row in value["items"]:
        if not (isinstance(row, Mapping) and set(row) == {"item", "contradicts", "not_said"}):
            raise _refused("у строки items ровно три поля: item, contradicts, not_said")
        if type(row["item"]) is not int or not 1 <= row["item"] <= items:
            raise _refused(f"item — номер пункта изменения, от 1 до {items}")
        if not all(isinstance(row[key], list) and len(row[key]) <= ROWS for key in ("contradicts", "not_said")):
            raise _refused(f"contradicts и not_said — списки, не длиннее {ROWS}")
        if not all(isinstance(found, Mapping) and set(found) == {"requirement", "quote", "why"} and all(map(_word, found.values())) for found in row["contradicts"]):
            raise _refused(f"у противоречия ровно три непустые строки до {LETTERS} знаков: requirement, quote, why")
        if not all(map(_word, row["not_said"])):
            raise _refused(f"not_said — непустые строки до {LETTERS} знаков")
    given = [row["item"] for row in value["items"]]
    if len(given) != len(set(given)):
        raise _refused("пункт назван дважды")
    if missing := sorted(set(range(1, items + 1)) - set(given)):
        raise _refused(f"нет ответа по пунктам: {', '.join(map(str, missing))}")
    return sorted(value["items"], key=lambda row: row["item"])


def _plain(text: str) -> str:
    return " ".join(text.replace("*", "").replace("`", "").split()).casefold()


def _doubtful(found: Mapping[str, str], item: Mapping[str, Any], requirements: Mapping[str, Mapping[str, str]], removed: Collection[str]) -> str | None:
    """Why a contradiction of the model is not shown as one; None: its quote stands in the requirement it names."""
    sid = found["requirement"].strip()
    if sid not in requirements:
        return "такого требования нет"
    if sid == item["replaces"]:
        return "это требование пункт сам заменяет"
    if sid in removed:
        return "это требование изменение удаляет"
    quote = _plain(found["quote"]).strip(" .…«»\"'“”„")
    if not quote or quote not in _plain(f"{requirements[sid]['name']}\n{requirements[sid]['text']}"):
        return f"цитаты нет в {sid}"
    return None


def _sorted(composed: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The answer sorted by the code: ``against``, ``folded`` and ``not_said`` (items of the page), ``clean`` (the items with no remark), ``cut`` (the «not said» past
    three of an item) and ``contradicted`` (the names of the requirements a confirmed contradiction stands against)."""
    requirements = {row["id"]: row for row in composed["requirements"]}
    against, folded, not_said, clean, cut, contradicted = [], [], [], [], 0, set()
    for item, row in zip(composed["items"], rows):
        who = f"Пункт {item['number']} ({_said(item['name'])})"
        if not row["contradicts"] and not row["not_said"]:
            clean.append(f"{item['number']} ({_said(item['name'])})")
        for found in row["contradicts"]:
            sid = found["requirement"].strip()
            if why := _doubtful(found, item, requirements, composed["removed"]):
                folded.append({"label": who, "quotes": [_said(found["quote"])], "text": _said(found["why"]), "said": f"{why}: {_said(sid)}"})
                continue
            held = requirements[sid]
            contradicted.add((held["area"], held["name"]))
            to = f"против {sid} «{_said(held['name'])}»"
            against.append({"label": f"{who} {to}", "item": who, "against": to, "quotes": [_said(found["quote"])], "text": _said(found["why"]), "said": ""})
        not_said += [{"label": who, "quotes": [], "text": _said(text), "said": ""} for text in row["not_said"][:MOST]]
        cut += max(0, len(row["not_said"]) - MOST)
    return {"against": against, "folded": folded, "not_said": not_said, "clean": clean, "cut": cut, "contradicted": sorted(contradicted)}


NAMED_CASES = 10  # the numbers of so many cases are always listed


def _linked(links: Mapping[str, Any], names: Collection[tuple[str, str]], skip: Collection[str] = ()) -> tuple[list[str], list[str], int]:
    """``(numbers, wide, found)`` of the cases of *links* that stand for a requirement of *names*: a requirement more than half of the set, and more than ``NAMED_CASES``, stand
    for is said by its count (``wide``), the numbers of the other cases are listed; ``found`` counts them all.  *skip*: the numbers said already."""
    total = links["total"]
    rows = [(number, hit) for number, stands in links["rows"] if number not in skip and (hit := [name for name in map(tuple, stands) if name in names])]
    counts = {name: sum(name in hit for _number, hit in rows) for name in names}
    wide = sorted(name for name, count in counts.items() if count > max(NAMED_CASES, total / 2))
    numbers = [number for number, hit in rows if not set(hit) & set(wide)]
    said = [f"требование «{_said(name[1])}» сквозное — его проверяют {counts[name]} из {total} кейсов, номера не перечисляю" for name in wide]
    return numbers, said, len(rows)


def _stale(project: Path, root: Path, wanted: set[tuple[str, str]], contradicted: set[tuple[str, str]], missing: int = 0) -> dict[str, str]:
    """``{words, short, stale, doubt}`` of the cases: *words* for the person and *short* (their counts alone, where the words would not fit the chat), the two texts of the
    page (``""`` where there is none).  *wanted*: the requirements that stand and that the change changes or removes; *contradicted*: those a confirmed contradiction
    stands against.  *missing*: the points that edit a requirement that is not there — such a change is never said to edit nothing."""
    contradicted = contradicted - wanted
    links = (carry.accepted_links(project, root, wanted) if wanted else None) or (carry.accepted_links(project, root, contradicted) if contradicted else None)
    if links is None:
        none = NO_CASES if wanted or missing else NEW_ONLY  # one line: a change that edits nothing stales nothing, whatever it contradicts
        return {"words": none, "short": none, "stale": "", "doubt": ""}
    source = f"По принятому набору прогона {carry.earlier_said(links['run_id'], links['day'])} (кейсов в нём {links['total']})."
    words, short, stale, doubt, numbers = [], [], "", "", []
    if wanted:
        numbers, wide, count = _linked(links, wanted)
        listed = f"{carry.id_ranges(numbers)} ({len(numbers)} из {links['total']})" if numbers else "" if wide else f"нет (0 из {links['total']})"
        stale = "; ".join(filter(None, [listed, *wide]))
        words.append(f"{STALE_CASES}: {stale}.")
        short.append(f"{STALE_CASES}: {count} из {links['total']}, номера на странице." if count else words[-1])
    elif not missing:
        words.append(NEW_ONLY)
        short.append(NEW_ONLY)
    listed_doubt, wide, count = _linked(links, contradicted, numbers)
    if listed_doubt or wide:
        many = f" (кейсов {len(listed_doubt)})" if len(listed_doubt) > 2 else ""  # they are said as ranges: a live check named 57 numbers in a row
        doubt = "; ".join(filter(None, [carry.id_ranges(listed_doubt) + many, *wide]))
        words.append(f"{DOUBT_CASES}: {doubt}.")
        short.append(f"{DOUBT_CASES}: {count}, номера на странице.")
    return {"words": " ".join(words), "short": " ".join(short), "stale": f"{source} {stale}." if stale else "", "doubt": f"{source} {doubt}." if doubt else ""}


def _lead(points: int, missing: int) -> str:
    """What the person hears first where points of the change edit requirements that are not there: most likely it was written for another version of them."""
    if not missing:
        return ""
    rows = "пункта" if points % 10 == 1 and points % 100 != 11 else "пунктов"
    what = "правит требование, которого в действующих нет." if missing % 10 == 1 and missing % 100 != 11 else "правят требования, которых в действующих нет."
    said = f"{missing} из {points} {rows} {what}"
    if missing == 1:
        return said
    return f"Похоже, изменение написано к другой версии требований: {said} Сначала сверьте его с текущими требованиями."


def _by_item(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The contradictions under their point, the point once (an answer recorded before that names no point keeps its flat rows)."""
    grouped: list[dict[str, Any]] = []
    for row in rows:
        if "item" not in row:
            grouped.append(dict(row))
            continue
        if not grouped or grouped[-1].get("label") != row["item"] or "rows" not in grouped[-1]:
            grouped.append({"label": row["item"], "rows": []})
        grouped[-1]["rows"].append({"label": row["against"], **{key: row[key] for key in ("quotes", "text", "said")}})
    return grouped


def take(root: Path, value: Any, dry_run: bool) -> dict[str, Any]:
    """Record the answer of the check of the change and what the code made of it: a file of the run bound to the journal, once."""
    from tools.model_steps import openspec_code_lines  # the steps of the model take the check run: up the layers only inside a function
    from tools.run_journal import derive_state  # the journal (its owner, not the facade)

    name, composed = _composed(root)
    rows = answer_rows(value, len(composed["items"]))
    if not dry_run:
        _requirements_by_code(root)  # recorded by prepare: here for a submit that came without it
        state = derive_state(root)
        attempt_id = str(state["attempts"][-1]["attempt_id"])
        project = project_of(root)
        found = _sorted(composed, rows)
        wanted = {(area, title) for area, title in composed["wanted"]}
        cases = _stale(project, root, wanted, {(area, title) for area, title in found.pop("contradicted")}, composed["missing"])
        lines = [line for line in openspec_code_lines(root, attempt_id) if line.startswith((DISPUTED, PARTIAL))]
        record = {"attempt_id": attempt_id, "change": name, "areas": composed["areas"], "requirements": len(composed["requirements"]), "lines": lines, "found": found,
                  "points": composed["points"], "missing": composed["missing"], "cases": cases}
        check_run.bind(root, attempt_id, check_run.ANSWER_FILE, record, CHECK_ANSWER_KIND, "check answer")
    return {"answered": True}


def view(root: Path, state: Mapping[str, Any], attempt_id: str) -> dict[str, Any]:
    """What the person reads of the check of the change, from the record the journal binds: ``{title, said, lead, summary, notes, groups}`` of the page; ``compared_short``,
    ``left``, ``cases``, ``cases_short``, ``change`` and ``asked`` for the words of the chat."""
    record = check_run.recorded(root, state, attempt_id)
    if record is None:
        raise check_run.unbound(check_run.ANSWER_FILE)
    found, cases = record["found"], record["cases"]
    summary = f"Противоречий действующим требованиям {len(found['against'])}, не сказано {len(found['not_said'])}."
    areas = ", ".join(map(_said, record["areas"]))
    compared = f"Сравнивал с действующими требованиями областей: {areas}." if record["requirements"] else NO_BASE
    compared_short = f"Сравнивал с действующими требованиями областей: {len(record['areas'])} — список на странице." if record["requirements"] else NO_BASE
    notes = [compared, *([f"Не подтвердились по тексту требований и свёрнуты: {len(found['folded'])}."] if found["folded"] else []),
             *([f"Не сказано сверх трёх на пункт не показано: {found['cut']}."] if found["cut"] else []),
             *([] if found["against"] or found["not_said"] else [NOTHING])]
    left = [{"label": "", "quotes": [], "text": _said(line.removeprefix(DISPUTED)), "said": ""} for line in record["lines"] if line.startswith(DISPUTED)]
    groups: list[dict[str, Any]] = [{"title": AGAINST, "items": _by_item(found["against"])}] if found["against"] else []
    groups += [{"title": title, "text": text} for title, text in ((STALE_CASES, cases["stale"]), (DOUBT_CASES, cases["doubt"])) if text]
    groups += [{"title": title, "items": rows, "fold": True} for title, rows in ((NOT_SAID, found["not_said"]), (NOT_APPLIED, left), (FOLDED, found["folded"])) if rows]
    if found["clean"]:
        groups.append({"title": CLEAN, "text": ", ".join(found["clean"])})
    return {"title": TITLE, "said": HEAD, "lead": _lead(record.get("points", 0), record.get("missing", 0)), "summary": summary, "notes": notes, "groups": groups,
            "compared_short": compared_short, "left": len(left), "cases": cases["words"], "cases_short": cases.get("short", cases["words"]), "change": record["change"],
            "asked": bool(found["against"] or found["not_said"])}


def words(run_id: str, shown: Mapping[str, Any], note: str) -> str:
    """The words the person gets as the check of the change is closed, of the same :func:`view` the page is written from, no longer than ``SAID_MOST`` on any change: the
    cases, then the areas, are said by their counts where they would not fit.  *note*: a document changed since."""
    name, summary = _said(shown["change"]), shown["summary"]
    name = name if len(name) <= NAME_MOST else name[:NAME_MOST - 1] + "…"
    said = f"Изменение {name}: " + summary[0].lower() + summary[1:]
    left = f"Не применено требований изменения: {shown['left']} — список на странице." if shown["left"] else ""
    reply = "Ответьте здесь — впишу в изменение с вашего согласия." if shown["asked"] else ""
    page = f"Откройте .pilot-runs/{run_id}/{check_run.PAGE_FILE}. На ней тексты изменения и требований, за пределы компании не отправляйте."
    compared, rest = shown["notes"][0], shown["notes"][1:]

    def told(cases: str, areas: str) -> str:
        return " ".join(filter(None, [shown["lead"], said, left, cases, page, reply, areas, *rest, note]))

    text = told(shown["cases"], compared)
    if len(text) > SAID_MOST:
        text = told(shown["cases_short"], compared)
    if len(text) > SAID_MOST:
        text = told(shown["cases_short"], shown["compared_short"])
    return text
