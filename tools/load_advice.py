"""What to load into Zephyr: the one place that says it (v1.0).

The package does not know what lies in Zephyr, so it asks nothing and gives a row for each case: by which run the person loaded the last time — by none, by the run
the cases of this one were taken from, by another, by this one before a choice.  Who does as the row of the case says has exactly the set of this run there.
«I do not remember» is «by another»: the whole set, and the earlier cases of the package to the archive — right whatever lay there.  But never the cases of the
person: after a run by the export of Zephyr (``--cases``) they have a Key, and no row sends them to the archive."""
from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

from tools.carry_records import earlier_runs, requested_documents
from tools.confined_output import read_confined_bytes
from tools.names import plural

NEVER, BASE, OTHER, SAME = "never", "base", "other", "same"  # by which run the person loaded the last time
ONCE = "Загрузите один раз: повторная загрузка создаёт дубли."  # after the rows, where there is a choice between them
LISTED = 12  # cases named one by one, the rest are counted


class Row(NamedTuple):
    """What to do in one case: *load* — ``whole``, ``new``, None (nothing) or ``report`` (what is new is told there); *archive* — ``all`` the earlier cases of the package, ``named`` in the text."""

    when: str
    load: str | None
    text: str
    archive: str | None = None


class Earlier(NamedTuple):
    run_id: str
    by_export: bool  # made by the export of the person: its cases have a Key


def _overlap(ours: str, theirs: str) -> bool:
    """Whether two documents of a scan (``path`` or ``path#section``) have a common part: a section and its whole file do, two sections do not."""
    (path, _, section), (other, _, their) = ours.partition("#"), theirs.partition("#")
    if path != other:
        return path.startswith(other.rstrip("/") + "/") or other.startswith(path.rstrip("/") + "/")
    return not section or not their or section == their


def earlier_sets(project: Path, root: Path) -> list[Earlier]:
    """The other runs of the project with a file for Zephyr by a document of this one.  Of a run only its manifest and the names in ``published`` are read, never its journal;
    a run of another version of the package counts too — its set may be the one that is loaded."""
    try:
        ours = requested_documents(project, root)
    except (AttributeError, OSError, TypeError, ValueError):
        return []
    found = []
    for run in earlier_runs(project, root) if ours else []:
        try:
            if not any(path.name.endswith(".zephyr-scale.csv") for path in (run / "published").iterdir()):
                continue
            if any(_overlap(mine, other) for mine in ours for other in requested_documents(project, run)):
                found.append(Earlier(run.name, by_export(project, run)))
        except (AttributeError, OSError, TypeError, ValueError):
            continue
    return found


def by_export(project: Path, run: Path) -> bool:
    manifest = json.loads(read_confined_bytes(Path(project), run, run / "run-manifest.json") or b"{}")
    return bool((manifest.get("scan_request") or {}).get("cases"))


def about(documents: Sequence[str]) -> str:
    """Whose earlier cases make way for this set: of what this run covers — a run by a section leaves the rest of the document alone."""
    if len(documents) == 1:
        section = documents[0].partition("#")[2]
        return f"по разделу «{section}»" if section else "по этому документу"
    return "по этим разделам" if documents and all("#" in name for name in documents) else "по этим документам" if documents else "по этому документу"


def named(cases: Sequence[str]) -> str:
    return ", ".join(cases[:LISTED]) + (f" и ещё {len(cases) - LISTED}" if len(cases) > LISTED else "")


def load_advice(whole: str, *, base: str | None = None, new: tuple[str | None, int | None] | None = None, others: bool = False, after_export: bool = False,
                by_export: int | None = None, taken_out: Sequence[str] = (), to_archive: Sequence[str] = (), returned: bool = False, scope: str = "по этому документу") -> list[Row]:
    """The rows, the likeliest first; one row is a run with nothing to choose.  *whole*, *new* — the file of the set and of its new cases (``(None, None)``: what is new is not known), as
    ``files_to_load`` gives them; *base* — the run the cases were taken from (``carry.earlier_said``); *others* — a set of one more run stands in the project (``earlier_sets``), *after_export* —
    one of them by the export of the person; *by_export* — of a run by the export, how many of its cases have no Key; *taken_out* — the cases a choice made in this run took out, *to_archive* —
    those of them the set of *base* holds, *returned* — cases taken out in this run are back: «ТК-n «название»»; *scope* — ``about`` of the documents of the run."""
    rows = []
    if by_export is not None:
        fresh = f", без Key ({by_export}) создадутся новыми" if by_export else ""
        rows = [Row(NEVER, "whole", f"Грузите весь набор: {whole}. Ваши кейсы с Key обновятся{fresh}."),
                Row(OTHER, None, "После этой выгрузки уже что-то грузили — не грузите: новые кейсы задвоятся. Сделайте свежую выгрузку из Zephyr и повторите прогон по ней.")]
    else:
        if base:
            run, _, day = base.partition(", ")
            loaded = f"Последний раз грузили по прогону {run}" + (f" от {day}" if day else "")
            name, count = new or (None, 0)
            gone = f" Снятые кейсы уберите в архив: {named(to_archive)}." if to_archive else ""
            archive = "named" if to_archive else None
            if name:
                rows.append(Row(BASE, "new", f"{loaded} — грузите только новое: {name} ({count} {plural(count or 0, 'кейс', 'кейса', 'кейсов')}).{gone}", archive))
            elif count is None:
                rows.append(Row(BASE, "report", f"{loaded} — что из набора новое, сказано в report.md, раздел «Что делать в Zephyr».{gone}", archive))
            else:
                rows.append(Row(BASE, None, f"{loaded} — загружать нечего.{gone}", archive))
        several = bool(base or others or returned or taken_out)
        rows.append(Row(NEVER, "whole", f"Кейсы {scope} в Zephyr ещё не грузили — грузите весь набор: {whole}." if several else f"Грузите весь набор: {whole}."))
        if others or returned:
            when = "Грузили этот набор без возвращённых кейсов, по другому прогону или не помните" if returned else "Грузили по другому прогону или не помните"
            rows.append(Row(OTHER, None, f"{when} — этот файл не грузите: в Zephyr уже лежат ваши кейсы с Key. Сделайте свежую выгрузку из Zephyr и повторите прогон по ней.") if after_export else
                        Row(OTHER, "whole", f"{when} — грузите весь набор: {whole}, а прежние кейсы Камертона {scope} уберите в архив.", "all"))
    if taken_out and by_export is None:  # in a run by the export a case taken out may be the person's own
        rows.append(Row(SAME, None, f"Файл этого прогона уже загрузили, а потом сняли кейсы — ничего не грузите, уберите в архив: {named(taken_out)}.", "named"))
    return rows
