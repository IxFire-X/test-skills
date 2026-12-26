"""v0.11 В18: what the person reads of a check of a document.  The marking is sorted by the code into contradictions, what cannot be checked and the other questions; the places
where the code does otherwise stand on top; the words of the model are cleaned as those of a check of cases are."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tools import carry, check_page, pult
from tools.marker_notes import marker_notes
from tools.pause_text import differences
from tools.requirement_lines import doubt_said, missing_said, run_documents, run_views
from tools.run_store import project_of
from tools.scope_pause import gap_rows, marker_of, unclear_of
from tools.pause_text import requirements_of

CONTRADICTIONS, STALE_CASES = "Противоречия", "Устареют кейсы"
NOTHING = "Вопросов не нашлось. Это не значит, что документ без дыр: проверка видит только то, что можно заметить по тексту."
NOT_TAKEN = "В разметке {}: проверьте, что эти пункты документа не пропущены."
OTHERWISE = "Код делает не так, как в документе"
CONTRADICTS = "противоречит"  # the words the marker begins the question of a contradiction with (its SKILL.md)
ASKED = "Какое поведение требуется?"
_IDS = re.compile(r"SREQ-[A-Za-z0-9-]+")


def view(marker: Mapping[str, Any], documents: Mapping[str, bytes | None], views: Mapping[str, str], missing: str) -> dict[str, Any]:
    """``{summary, counted, notes, groups}`` of the marking: a group is ``{title, items}`` or ``{title, text}``, an item ``{label, quotes, text, said}``.  *documents*: path ->
    bytes of the documents of the run, None for one that changed; *missing*: the numbers of the documents no requirement stands for, in the words of the report."""
    requirements = requirements_of(marker)
    held = {path: data for path, data in documents.items() if data is not None}
    rows = pult.requirement_rows({"source_requirements": requirements}, held, (), views)
    by_id = {sid: at for at, row in enumerate(rows) for sid in row["sids"]}
    several = len({row["doc"] for row in rows}) > 1

    def label(row: Mapping[str, Any]) -> str:  # ``plain``: the document gives it no number of its own, the line finds it
        place = f"строка {row['line']}" + (f", {row['doc'].rsplit('/', 1)[-1]}" if several else "") if row["line"] else ""
        if not place:
            return str(row["code"])
        return place if row.get("plain") else f"{row['code']} ({place})"

    def numbered(found: re.Match[str]) -> str:
        if found[0] not in by_id:
            return "другое требование"
        row = rows[by_id[found[0]]]
        return f"(стр. {row['line']})" if row.get("plain") and row["line"] else str(row["code"])

    def said(text: Any) -> str:  # a word of the model: cleaned, a number of ours said as the number of the document
        return _IDS.sub(numbered, check_page.readable(str(text))[0])

    def item(sids: Sequence[str], text: str, whose: str = "", named: str = "") -> tuple[int, dict[str, Any]]:
        found = sorted({by_id[sid] for sid in sids if sid in by_id})
        return (found[0] if found else len(rows)), {"label": " и ".join(label(rows[at]) for at in found) or named,
                                                    "quotes": [check_page.readable(" ".join(filter(None, (rows[at]["lead"], rows[at]["rest"]))))[0] for at in found], "text": text, "said": whose}

    notes = marker_notes(marker.get("warnings") or [], set(by_id))
    questions = [note for note in notes if note["kind"] == "question"]
    against = [note for note in questions if note["topic"].casefold().startswith(CONTRADICTS)]
    pairs = {frozenset(by_id[sid] for sid in (note["number"], *_IDS.findall(note["topic"])) if sid in by_id): note for note in against}  # asked from both sides: one
    contradictions = [item((note["number"], *_IDS.findall(note["topic"])), f"{said(note['topic'])} — {said(note['ask'])}") for note in pairs.values()]
    contradicted = {sid for sid, at in by_id.items() for pair in pairs if at in pair}
    cannot = [item(row["source_requirement_ids"], f"{said(row['missing'])} — {said(row['question'])}", named=said(row["requirement"])) for row in gap_rows(marker)]
    texts = {path: data.decode("utf-8", "replace") for path, data in held.items()}
    cannot += [item((row["source_requirement_id"],), ASKED, said(doubt_said(row))) for row in unclear_of(marker, texts) if "mark" in row and row["source_requirement_id"] not in contradicted]
    other = [item((note["number"],), f"{said(note['topic'])} — {said(note['ask'])}") for note in questions if note not in against]

    counts = len(contradictions), len(cannot), len(other)
    pairs_said = differences(marker, held, [path for path in documents if path not in held], None)
    counted = any(counts) or bool(pairs_said)  # a place where the code does otherwise is no «nothing to ask»
    summary = "Противоречий {}, нечем проверить {}, других вопросов {}.".format(*counts) if counted else NOTHING
    groups: list[dict[str, Any]] = []
    if pairs_said:
        groups.append({"title": OTHERWISE, "text": pairs_said.split("\n", 1)[1]})  # the first line speaks of the stop of a generation: there is none here
    groups += [{"title": title, "items": [row for _at, row in sorted(found, key=lambda pair: pair[0])]}
               for title, found in ((CONTRADICTIONS, contradictions), ("Нечем проверить", cannot), ("Остальные вопросы", other)) if found]
    return {"summary": summary, "counted": counted, "notes": [NOT_TAKEN.format(missing)] if missing else [], "groups": groups}


def stale_said(found: Mapping[str, Any]) -> tuple[str, dict[str, str]]:
    """The words and the group of the page of ``carry.stale_by_edit``."""
    source = f"По принятому набору прогона {carry.earlier_said(found['run_id'], found['day'])} (кейсов в нём {found['total']})."
    if "reason" in found:
        said = f"Какие кейсы устареют после правки, не считаю: {check_page.readable(found['reason'])[0]}."
    else:
        numbers, total = found["stale"], found["total"]
        listed = f"{carry.case_numbers_said(numbers, len(numbers), found.get('titles'))} ({len(numbers)} из {total})" if numbers else f"нет (0 из {total})"
        said = f"Устареют кейсы после правки: {listed}."
    return said, {"title": STALE_CASES, "text": f"{source} {said}"}


def of_run(root: Path, state: Mapping[str, Any], attempt_id: str) -> dict[str, Any]:
    """``view`` of the run in *root* by the marking its journal binds and the documents as it holds them."""
    from tools.model_records import as_recorded  # a document edited since is no reason to lose the marking: it was checked as it was written
    from tools.model_steps import requirement_label_counts  # the steps of the model take the check run: up the layers only inside a function

    with as_recorded(root):
        marker = marker_of(root, state, attempt_id)
        requirements = requirements_of(marker)
        taken = requirement_label_counts(root, attempt_id, len(requirements), requirements) or {}
        documents = run_documents(root, attempt_id, state)
        found = carry.stale_by_edit(project_of(root), root, state, attempt_id, requirements)  # an edited document: what of the accepted cases it leaves stale
    shown = view(marker, documents, run_views(root), missing_said(taken.get("missing") or [], len(taken.get("documents") or [])))
    if found is not None:
        said, group = stale_said(found)
        at = next((index + 1 for index, row in enumerate(shown["groups"]) if row["title"] == CONTRADICTIONS), 0)
        shown["groups"].insert(at, group)
        shown["cases"] = said
    return shown
