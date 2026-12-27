"""The code's half of the check of a set of cases: the page of the model (the seven sections of ``references/audit.md``) sorted against the set and the
documents it was asked about, the second look at its remarks, and the two windows a person reads.  No file and no journal here — ``check_run`` brings both."""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any
from tools.names import plural

SECTIONS = ("Требования без кейсов", "Ветки внутри требований без кейса", "Повторы", "Кейсы, которые не следуют из требований",
            "Кейсы, которые противоречат требованиям", "Слабые проверки", "Главные вопросы аналитику")
LABELS = {1: "нет кейса", 2: "нет ветки", 3: "повтор", 4: "лишний кейс", 5: "противоречит", 6: "слабая проверка"}
ORDER = (5, 6, 3, 2, 1, 4)  # the order of the windows: what contradicts first, what is extra last
MAIN, FOLD, QUESTIONS = 12, 20, 10
VERDICTS = ("подтверждаю", "снять", "не уверен")
WHY_LIMIT = 500
_HEADING = re.compile(r"(#{1,6})[ \t]*(?:(\d)[ \t]*[.)])?(.*)")
_BULLET = re.compile(r"(?:[-*•]|\d{1,3}[.)])[ \t]+(\S.*)")
_NOTHING = re.compile(r"(?i)(?:нет|—|-|нет замечаний|замечаний нет|не найдено)\.?")
_QUOTE = re.compile(r'«([^«»]*)»|["“„]([^"“”„]*)["“”]')
_PLAIN = re.compile(r"[\s`*_#|«»\"'“”„‘’.,;:!?()\[\]{}<>—–-]+")
_GAP = re.compile(r"\.{3}|…")
_DIGITS = re.compile(r"(?<!\d)\d+\Z")  # from the start of the run of digits only: a long Key is read once
_NO_REMARK = {"нет", "замечаний", "замечания", "замечание", "не", "найдено", "пунктов", "пункт", "шт"}  # what a heading may say beside its name: a count, «нет»
SILENT = "Модель прислала одни заголовки разделов — ни замечаний, ни «нет»: набор не проверен. Прочитайте check-answer.txt или повторите проверку."


def _plain(text: str) -> str:
    return _PLAIN.sub(" ", text.lower()).strip()


def _name(case: Mapping[str, Any]) -> str:
    return str(case.get("key") or case.get("title") or "")


def _case_text(case: Mapping[str, Any]) -> str:
    head = [f"{case['key']}: {case['title']}" if case.get("key") else str(case.get("title", ""))]
    head += [f"{said}: {case[field]}" for said, field in (("предусловие", "preconditions"), ("цель", "objective")) if str(case.get(field, "")).strip()]
    steps = [f"  шаг: {step.get('action', '')} | данные: {step.get('test_data', '')} | ожидание: {step.get('expected', '')}" for step in case.get("steps", [])]
    return "\n".join([" | ".join(head), *steps])


def _beside(title: str, section: int) -> list[str]:
    """The words the heading of *section* says beside a name of a section (*title* and the names are ``_plain``): all of them where it is no name."""
    for name in map(_plain, (SECTIONS[section - 1], *SECTIONS)):
        if name.startswith(title):
            return []
        if title.startswith(name):
            return title[len(name):].split()
    return title.split()


def _sections(page: str, keyish: re.Pattern[str] | None) -> tuple[dict[int, list[str]], int, bool]:
    """``(the items of each section the model wrote, the lines that are not read, whether the sections are headings alone)``: every line with words is read or counted.  Read are the heading of a section, an item, its indented line,
    «нет» in any form, the title of the page and the label of a group — a heading of no section with items right under it.  A heading with nothing under it may be a remark, and one with a Key
    holds what no item has: both are counted, as is a heading of a section that says more than its name and «нет».  A heading deeper than the one of its section stays in it, unless it names
    another section."""
    found: dict[int, list[str]] = {}
    other, section, item, depth, label, first = 0, None, None, 0, False, True  # *label*: a heading that waits for a line under it
    none_said = False  # «нет» stands somewhere: the model answered, and found nothing there
    for raw in page.split("\n"):
        line = raw.strip()
        if not line:
            continue
        top, first = first, False
        if heading := _HEADING.fullmatch(line):
            number, title = heading.group(2), _plain(heading.group(3))
            named = [at for at, name in enumerate(SECTIONS, 1) if len(title) >= 5 and (_plain(name).startswith(title) or title.startswith(_plain(name)))]
            other, label, item = other + label, False, None
            keyed = bool(keyish and keyish.search(line))
            if section and len(heading.group(1)) > depth and len(named) != 1:
                other, label = other + keyed, bool(title) and not keyed
                continue
            depth = len(heading.group(1))
            section = int(number) if number and 1 <= int(number) <= len(SECTIONS) else named[0] if len(named) == 1 else None
            beside = _beside(title, section) if section else []
            if section:
                found.setdefault(section, [])
            remark = any(not word.isdigit() and word not in _NO_REMARK for word in beside)  # written into the heading: no item holds it
            none_said = none_said or bool(beside) and not remark
            other, label = other + (keyed or remark), bool(title) and not keyed and not section and not (top and depth == 1)
        elif raw[0] in " \t" and item is not None:
            found[section][item] += f" {line.lstrip('-*• ')}"
        elif section and (bullet := _BULLET.fullmatch(line)):
            body = bullet.group(1).strip()
            item, label = None, False
            if _NOTHING.fullmatch(body.strip(" *_")):
                none_said = True
            else:
                found[section].append(body)
                item = len(found[section]) - 1
        elif _NOTHING.fullmatch(line.strip(" *_")):
            item, label, none_said = None, False, True
        elif _plain(line):  # a line of dashes alone says nothing
            other, item = other + 1, None
    return found, other + label, bool(found) and not (none_said or other or label or any(found.values()))


def _doubt(section: int, text: str, documents: str, titles: str, cases: str) -> str:
    """A quote of the remark that stands nowhere: in the sections of the requirements a quote is the document's (or a title of a case), in the others the
    document's or a case's."""
    where = (documents, titles if section < 3 else cases)
    for match in _QUOTE.finditer(text):
        parts = [part for part in map(_plain, _GAP.split(match.group(1) or match.group(2) or "")) if part]
        if sum(map(len, parts)) >= 6 and not any(_in_order(parts, hay) for hay in where):
            return "цитата не найдена"
    return ""


def _in_order(parts: list[str], hay: str) -> bool:
    at = 0
    for part in parts:
        at = hay.find(part, at)
        if at < 0:
            return False
        at += len(part)
    return True


def sort_out(page: str, cases: list[Mapping[str, Any]], documents: list[str]) -> dict[str, Any]:
    """The remarks of sections 1–6 with the cases each names, the questions of section 7, the remarks left out for a Key no case has, the sections the model did
    not write and the lines that are no item."""
    keys = [str(case["key"]) for case in cases if case.get("key")]
    shapes = sorted({_DIGITS.sub("", key) for key in keys if _DIGITS.search(key)} | ({"[A-Z][A-Z0-9_]*-T"} if keys else set()))
    keyish = re.compile(r"(?<![\w-])(?:" + "|".join(shape if shape.startswith("[") else re.escape(shape) for shape in shapes) + r")\d+(?![\w-])") if shapes else None
    sections, other, silent = _sections(page, keyish)
    text_of_documents = "\n".join(documents)
    hay = (_plain(text_of_documents), _plain("\n".join(str(case.get("title", "")) for case in cases)), _plain("\n".join(map(_case_text, cases))))
    items: list[dict[str, Any]] = []
    unknown = 0
    for section in sorted(number for number in sections if number in LABELS):
        for body in sections[section]:
            said = set(keyish.findall(body)) if keyish else set()
            plain = _plain(body)
            named = [_name(case) for case in cases
                     if (case.get("key") and str(case["key"]) in said) or (not case.get("key") and len(title := _plain(str(case.get("title", "")))) >= 6 and title in plain)]
            strange = said - set(keys) - set(keyish.findall(text_of_documents) if keyish else ())
            if any(not name.isdigit() for name in strange):  # where the Keys are bare numbers, any number of the text looks like one («статус 404»)
                unknown += 1
                continue
            items.append({"id": f"P{len(items) + 1:03d}", "section": section, "text": body, "keys": named, "doubt": _doubt(section, body, *hay)})
    asked = sections.get(7, [])
    return {"items": items, "questions": asked[:QUESTIONS], "more_questions": max(0, len(asked) - QUESTIONS), "unknown": unknown, "other": other,
            "missing": [name for number, name in enumerate(SECTIONS, 1) if number not in sections], "silent": silent}


def pack(found: Mapping[str, Any], cases: list[Mapping[str, Any]], documents: list[str]) -> dict[str, Any]:
    """What the second look reads: each remark with the text of the cases it names, the requirements, and the names of every case (for «no case»)."""
    texts: dict[str, str] = {}
    for case in cases:  # two cases of one title and no Key: the second look reads both, a remark does not say which it means
        texts[_name(case)] = "\n".join(filter(None, (texts.get(_name(case)), _case_text(case))))
    return {"requirements": "\n\n".join(documents), "all_case_names": [f"{case['key']}: {case['title']}" if case.get("key") else str(case.get("title", "")) for case in cases],
            "items": [{"id": item["id"], "finding": item["text"], "cases": {name: texts[name] for name in item["keys"]}} for item in found["items"]]}


def verdicts(value: Any, ids: list[str]) -> dict[str, dict[str, str]]:
    """The answer of the second look, closed: one verdict for each id and no other, «why» a short text."""
    wrong = not (isinstance(value, Mapping) and set(value) == set(ids)) or any(
        not (isinstance(row, Mapping) and set(row) <= {"v", "why"} and row.get("v") in VERDICTS and isinstance(row.get("why", ""), str) and len(row.get("why", "")) <= WHY_LIMIT)
        for row in value.values())
    if wrong:
        raise ValueError(f'MODEL_STAGE_ARTIFACT_INVALID: ответ второго взгляда — JSON {{"<id>": {{"v": "{"|".join(VERDICTS)}", "why": "до {WHY_LIMIT} знаков"}}}} по всем id пачки ('
                         f"{len(ids)}) и без других; fix: исправь файл в answer_slot и повтори submit")
    return {key: {"v": row["v"], "why": row.get("why", "")} for key, row in value.items()}


def windows(found: Mapping[str, Any], second: Mapping[str, Mapping[str, str]] | None) -> dict[str, Any]:
    """What a person reads: the first ``MAIN`` sure remarks in the order of the kinds, up to ``FOLD`` more (the doubtful ones last), the rest counted."""
    rows, removed = [], 0
    for item in found["items"]:
        verdict = (second or {}).get(item["id"]) or {}
        if verdict.get("v") == "снять":
            removed += 1
            continue
        unsure = ("второй взгляд не уверен" + (f": {verdict['why']}" if verdict.get("why") else "")) if verdict.get("v") == "не уверен" else ""
        rows.append({**item, "doubt": "; ".join(filter(None, (item["doubt"], unsure)))})
    ranked = sorted(rows, key=lambda row: (bool(row["doubt"]), ORDER.index(row["section"]), int(row["id"][1:])))
    main = [row for row in ranked[:MAIN] if not row["doubt"]]
    fold = ranked[len(main):len(main) + FOLD]
    return {"main": main, "fold": fold, "hidden": len(ranked) - len(main) - len(fold), "removed": removed, "total": len(rows)}


def person(found: Mapping[str, Any], second: Mapping[str, Mapping[str, str]] | None) -> dict[str, Any]:
    """What the person reads of a check: the two windows, the questions, the sentence of the counts and what else they must know — the one text of ``finish``,
    the report and the page."""
    view = windows(found, second)
    unread = found["other"] + found["unknown"]
    nothing = not view["total"] and not view["removed"]
    silent = bool(found.get("silent"))  # headings alone: neither a remark nor «нет»
    empty, removed = nothing and not unread and not found["missing"] and not silent, view["removed"]
    summary = (f"Готовых замечаний нет, но {unread} {plural(unread, 'строку', 'строки', 'строк')} ответа модели разобрать не удалось: замечания могут быть там, прочитайте check-answer.txt." if nothing and unread else
               SILENT if silent else
               "Замечаний не нашлось. Это не значит, что набор полон: проверка находит большинство дыр, не все." if empty else
               f"Замечаний {view['total']}, вопросов аналитику {len(found['questions'])}"
               + (f"; ещё {removed} {plural(removed, 'замечание', 'замечания', 'замечаний')} снял второй взгляд" if removed else "") + ".")
    missing, one = "», «".join(found["missing"]), len(found["missing"]) == 1
    notes = [f"Модель не написала {'раздел' if one else 'разделы'}: «{missing}» — замечаний по {'нему' if one else 'ним'} нет не потому, что всё хорошо."] if missing else []
    notes += ["Замечания не перепроверены: свежего взгляда не было — отнеситесь к ним строже."] if view["total"] and second is None else []
    notes += [f"{said}: {count} — {where}." for said, count, where in (
        ("Кодом выброшено замечаний с несуществующим кейсом", found["unknown"], "они в check-answer.txt"),
        ("Ещё замечаний не показано (предел списка)", view["hidden"], "все они в check-answer.txt"),
        ("Ещё вопросов аналитику не показано", found.get("more_questions", 0), "все они в check-answer.txt"),  # an answer recorded before has no such number
        ("Строк вне пунктов", found["other"], "они в check-answer.txt")) if count]
    return {"main": view["main"], "fold": view["fold"], "questions": list(found["questions"]), "summary": summary, "counted": not empty, "notes": [note.replace(" — .", ".") for note in notes]}

