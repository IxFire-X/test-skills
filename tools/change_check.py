"""v0.11 В18, step 2: «проверь изменение» — the check of a document whose ``--docs`` name one change of OpenSpec.

The check reads no code of the project: no marking is asked, its step comes right after the scan.  The requirements of the base specifications of the areas of the change are
numbered R01.., the ADDED and MODIFIED requirements of its delta files are the numbered items
the model answers one by one (``skills/orchestrate/references/check-change.md``).  The answer is closed: every item once, no other key, short strings.  The code checks
each quote against the requirement it names (what is not confirmed is folded), keeps three «not said» of an item and counts the cases of the last accepted run the change
makes stale (``carry.accepted_links``)."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from tools import carry, check_page
from tools.build_context import OPENSPEC_PATH
from tools.cases_import import hide_document
from tools.confined_output import read_confined_bytes
from tools.doc_sections import resolve_spec
from tools.fixes import fix_for
from tools.openspec_headings import UNCLOSED, UNREAD, block_end, headings as read_headings, renames
from tools.model_records import named_docs
from tools.openspec_scope import DISPUTED
from tools.run_journal import CHECK_ANSWER_KIND
from tools.run_store import project_of, read_run, relative_to_project, run_project_move

STEP = "check:change"
ROLE_FILE = Path(__file__).resolve().parents[1] / "skills" / "orchestrate" / "references" / "check-change.md"
BASE_FILE, ITEMS_FILE = "change-base.md", "change-items.md"
ANSWER_FILE, PAGE_FILE = "check-answer.json", "check.html"  # the answer the journal binds and the page for the person, the same in every check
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
MOVED_RUNS = "Папку проекта переносили: прогоны, сделанные до переноса, здесь не читаются — какие принятые кейсы устареют, не считаю."
MOVED_TOO = "Папку проекта переносили: прогоны, сделанные до переноса, здесь не читаются — их кейсы в этот счёт не вошли."  # sets of the runs after the move are counted
NEW_ONLY = "Действующие требования изменение не меняет и не удаляет — кейсы по связям не устаревают."
NO_BASE = "Действующих требований по областям изменения нет: противоречия с ними не искал."
NOTHING = "Это не значит, что в изменении нет дыр: проверка видит только то, что можно заметить по тексту."
NOT_APPLIED = "Не применено"  # the points of the change the composition of the requirements did not take
NOT_READ = "Не прочитано"  # the lines of the files of OpenSpec that are no requirement the composition reads: the model saw none of them
PLACES_SHOWN = 3  # the files of unread lines the first words name; the rest are counted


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
            rows.append((section, heading.name, text[heading.end:block_end(found, index, text)].strip()))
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


def _moved_runs(project: Path) -> bool:
    """Whether a run of the project was made before its folder moved: such a run is not read, so «no accepted cases» would not be known to be so."""
    return any(run_project_move(project, run.parent) is not None for run in (project / ".pilot-runs").glob("*/run-manifest.json"))


def _as_loaded(project: Path, links: Mapping[str, Any]) -> dict[str, Any]:
    """*links* of an accepted set as its file is: a case the person took out by ``select`` is none of it — nothing of it goes stale (a group stays while a variant of it does)."""
    from tools.case_selection import held_out  # the choice is above this module: loaded where a set is linked

    run = project / ".pilot-runs" / str(links["run_id"])
    gone = {label.split(" ", 1)[0] for label in held_out(project, run, None)}
    rows = [row for row in links["rows"] if row[0] not in gone]
    return {**links, "rows": rows, "total": links["total"] - len(links["rows"]) + len(rows)}


def _stale(project: Path, root: Path, wanted: set[tuple[str, str]], contradicted: set[tuple[str, str]], missing: int = 0) -> dict[str, str]:
    """``{words, short, stale, doubt}`` of the cases: *words* for the person and *short* (their counts alone, where the words would not fit the chat), the two texts of the
    page (``""`` where there is none).  *wanted*: the requirements that stand and that the change changes or removes; *contradicted*: those a confirmed contradiction
    stands against.  *missing*: the points that edit a requirement that is not there — such a change is never said to edit nothing."""
    contradicted = contradicted - wanted
    sets = [_as_loaded(project, links) for links in carry.accepted_links(project, root, wanted | contradicted)]
    if not sets:
        none = (MOVED_RUNS if _moved_runs(project) else NO_CASES) if wanted or missing else NEW_ONLY  # one line: a change that edits nothing stales nothing, whatever it contradicts
        return {"words": none, "short": none, "stale": "", "doubt": ""}
    total, several, taken = sum(links["total"] for links in sets), len(sets) > 1, set()
    stale, doubt, stale_count, doubt_count = [], [], 0, 0  # a part for each set: (the set as the page names it, its run for the words, the numbers)
    for links in sets:
        held = {name for _number, stands in links["rows"] for name in map(tuple, stands)} - taken  # a requirement is the newest set's that has it
        taken |= held
        earlier = carry.earlier_said(links["run_id"], links["day"])
        source = f"По принятому набору прогона {earlier} (кейсов в нём {links['total']})."
        numbers, wide, count = _linked(links, wanted & held)
        if count:
            listed = f"{carry.case_numbers_said(numbers, len(numbers), links.get('titles'))} ({len(numbers)} из {links['total']})" if numbers else ""
            stale.append((source, earlier, "; ".join(filter(None, [listed, *wide]))))
            stale_count += count
        numbers, wide, count = _linked(links, contradicted & held, numbers)
        if count:
            many = f" (кейсов {len(numbers)})" if len(numbers) > 2 else ""  # they are said as ranges: a live check named 57 numbers in a row
            doubt.append((source, earlier, "; ".join(filter(None, [carry.case_numbers_said(numbers, len(numbers), links.get("titles")) + many if numbers else "", *wide]))))
            doubt_count += count

    def said(parts: Sequence[tuple[str, str, str]]) -> str:  # of several sets each is named: a number «ТК-n» is of its own set
        return "; ".join(f"в прогоне {earlier} — {text}" if several else text for _source, earlier, text in parts)

    def shown(parts: Sequence[tuple[str, str, str]]) -> str:
        return "\n".join(f"{source} {text}." for source, _earlier, text in parts)

    words, short = [], []
    if wanted:
        words.append(f"{STALE_CASES}: {said(stale) or f'нет (0 из {total})'}.")
        short.append(f"{STALE_CASES}: {stale_count} из {total}, номера на странице." if stale else words[-1])
    elif not missing:
        words.append(NEW_ONLY)
        short.append(NEW_ONLY)
    if doubt:
        words.append(f"{DOUBT_CASES}: {said(doubt)}.")
        short.append(f"{DOUBT_CASES}: {doubt_count}, номера на странице.")
    none = f"По принятому набору прогона {carry.earlier_said(sets[0]['run_id'], sets[0]['day'])} (кейсов в нём {total}). нет (0 из {total})." if wanted and not stale and not several else ""
    moved = [MOVED_TOO] if _moved_runs(project) else []
    return {"words": " ".join(words + moved), "short": " ".join(short + moved), "stale": "\n".join([shown(stale) or none, *moved]), "doubt": shown(doubt)}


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


def recorded(root: Path, state: Mapping[str, Any], attempt_id: str, kind: str = CHECK_ANSWER_KIND, name: str = ANSWER_FILE) -> dict[str, Any] | None:
    """A file of the run as the journal binds it; None where there is none, or the file is not the bytes of its publication."""
    digest = next((event["artifact_digest"] for event in state["events"] if event.get("attempt_id") == attempt_id and event.get("kind") == kind), None)
    data = read_confined_bytes(project_of(root), root, root / name) if digest else None
    return json.loads(data) if data is not None and "sha256:" + hashlib.sha256(data).hexdigest() == digest else None


def unbound(name: str) -> ValueError:
    return ValueError(f"CHECK_ANSWER_UNBOUND: {name} в прогоне — не те байты, что записаны в журнале; fix: {fix_for('CHECK_ANSWER_UNBOUND')}")


def _summary(found: Mapping[str, Any], unread: Sequence[str]) -> str:
    """The first words of what the check came to: the counts — and where a part of the files is not read, that first where there is nothing to count: «0» of a part is no «0» of the change."""
    counts = f"Противоречий действующим требованиям {len(found['against'])}, не сказано {len(found['not_said'])}."
    if not unread:
        return counts
    places = ", ".join(_said(line.partition(" — ")[0]) for line in unread[:PLACES_SHOWN]) + (f" и ещё {len(unread) - PLACES_SHOWN}" if len(unread) > PLACES_SHOWN else "")
    said = f"не всё прочитано — этих строк модель не видела: {places}; что это за строки — на странице."
    return f"{counts} {said[:1].upper()}{said[1:]}" if found["against"] or found["not_said"] else f"Готовых замечаний нет, но {said}"


def view(root: Path, state: Mapping[str, Any], attempt_id: str) -> dict[str, Any]:
    """What the person reads of the check of the change, from the record the journal binds: ``{title, said, lead, summary, notes, groups}`` of the page; ``compared_short``,
    ``left``, ``cases``, ``cases_short``, ``change`` and ``asked`` for the words of the chat."""
    record = recorded(root, state, attempt_id)
    if record is None:
        raise unbound(ANSWER_FILE)
    found, cases = record["found"], record["cases"]
    unread = record.get("unread") or []  # an answer recorded by an earlier build has none
    summary = _summary(found, unread)
    areas = ", ".join(map(_said, record["areas"]))
    compared = f"Сравнивал с действующими требованиями областей: {areas}." if record["requirements"] else NO_BASE
    compared_short = f"Сравнивал с действующими требованиями областей: {len(record['areas'])} — список на странице." if record["requirements"] else NO_BASE
    notes = [compared, *([f"Не подтвердились по тексту требований и свёрнуты: {len(found['folded'])}."] if found["folded"] else []),
             *([f"Не сказано сверх трёх на пункт не показано: {found['cut']}."] if found["cut"] else []),
             *([] if found["against"] or found["not_said"] else [NOTHING])]
    left = [{"label": "", "quotes": [], "text": _said(line.removeprefix(DISPUTED)), "said": ""} for line in record["lines"] if line.startswith(DISPUTED)]
    groups: list[dict[str, Any]] = [{"title": AGAINST, "items": _by_item(found["against"])}] if found["against"] else []
    if unread:
        groups.append({"title": NOT_READ, "items": [{"label": "", "quotes": [], "text": _said(line), "said": ""} for line in unread]})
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
    page = f"Откройте .pilot-runs/{run_id}/{PAGE_FILE}. На ней тексты изменения и требований, за пределы компании не отправляйте."
    compared, rest = shown["notes"][0], shown["notes"][1:]

    def told(cases: str, areas: str) -> str:
        return " ".join(filter(None, [shown["lead"], said, left, cases, page, reply, areas, *rest, note]))

    text = told(shown["cases"], compared)
    if len(text) > SAID_MOST:
        text = told(shown["cases_short"], compared)
    if len(text) > SAID_MOST:
        text = told(shown["cases_short"], shown["compared_short"])
    return text


# Public names for the step of the check in ``check_run``: the same objects under names without an underscore (П1).
base_text = _base_text
composed_of = _composed
items_text = _items_text
sorted_answer = _sorted
stale_cases = _stale
