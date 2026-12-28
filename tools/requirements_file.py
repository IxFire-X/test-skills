"""``<run>/requirements.md`` — what the markup took as requirements, for the human: one row per requirement with the line of the user's own document,
its place and what the run does with it.  Code builds it from the journal and the documents — no wording of the model, no model call — and nothing of
the package reads it back: like ``report.md`` it only shows."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from tools import cases_import, model_records, pause_text, scope_pause
from tools.confined_output import atomic_write_confined_bytes_at_root
from tools.doc_sections import is_answers_file
from tools.marker_notes import parse_note
from tools.requirement_lines import ORIGIN_MARKER, ORIGIN_UNSEEN, document_lines, mark_origins, mark_place, mark_said, quoted_place, recorded_from_line, requirement_source, run_documents
from tools.run_journal import derive_state, is_left
from tools.run_store import project_of
from tools.scope_pause import FILE_NAME, FORMS, build, counted_disagreements, gap_summary, marker_of as _marker, reason_texts, recorded, refuse_after_plan as _refuse_after_plan, scope_state, unclear_of
from tools.requirement_lines import named_line
from tools.secret_rules import quoted_line_rule
from tools.case_projections import escape_human

CELL_LIMIT = 800  # characters of a line of a document the table shows
NAMED_CODES = 20  # the requirements the line of other wordings names, the rest by their number

# The texts of the human, word for word as the user was shown them.
TITLE = "Требования, взятые в прогон"
INTRO = "Строки ниже взяты кодом из ваших документов, какими они были в начале прогона (пароль в ячейке CSV с кейсами заменён на <пароль>), — это не пересказ модели. Файл только показывает разметку: прогон его не читает, правка файла ничего не меняет."
COLUMNS = ("Код", "Строка документа", "Где", "Дальше")
NEXT_GOING = "Что дальше: прогон не останавливается, по требованиям с пометкой «в кейсы» пишутся кейсы. Если взято не то или чего-то не хватает, остановите агента и попросите начать новый прогон."
NEXT_PAUSE = "Что дальше: прогон ждёт вашего ответа — в части требований пробелы. Назовите агенту, какие исключить, или скажите «продолжай»."
NEXT_PAUSE_THEME = "Что дальше: прогон ждёт вашего ответа — документ не говорит, каким статусом или текстом отвечать. Ответьте, что знаете, или скажите «продолжай»: кейс проверит только то, что документ называет."
NEXT_PAUSE_REQUEST = "Что дальше: прогон ждёт вашего ответа — вы просили сначала показать разметку. Скажите «продолжай» или назовите, какие требования исключить."
NEXT_PAUSE_NAMED = "Что дальше: прогон ждёт вашего ответа — из названного раздела не взято ни одного требования. Добавьте требования в раздел и начните новым прогоном или скажите «продолжай»."
NEXT_PAUSE_AGAIN = "Что дальше: прогон ждёт вашего ответа — в прошлый раз часть требований вы исключили. Скажите, исключить их снова или взять в кейсы."
NEXT_PLANNED = "Что дальше: список зафиксирован, кейсы пишутся по нему; другой список — только новым прогоном. Что получилось по каждому требованию, скажет отчёт (report.md)."
NEXT_STOPPED = "Что дальше: прогон остановлен, кейсы по этому списку дальше не пишутся; новый заход — новым прогоном."
IN_CASES = "в кейсы"
ASKED = "в кейсы, есть вопрос аналитику"
WAITING = "ждёт вашего решения: пробел"
WAITING_CUT = "ждёт вашего решения: ожидаемый результат помечен неясным"
WAITING_THEME = "ждёт вашего ответа: не назван статус или текст ответа"
EXCLUDED = "без кейса: исключено вами"
EXCLUDED_UNASKED = "без кейса: " + scope_pause.UNASKED  # recorded in a run that did not stop on the scope
UNCLEAR = "без кейса: ожидаемый результат помечен неясным"
MISSING = {"no_line": "— (разметка не назвала строку документа)", "csv_line": "— (разметка сослалась на строку CSV с кейсами, её текст здесь не показываем)", "empty": "— (на названной строке нет текста)", "unreadable": "— (документ не читается или изменён после начала прогона)"}
HIDDEN = "— (строка не показана: в ней есть похожее на секрет)"
MORE = "… (дальше — в документе)"
RECORD_PLACE = "{path}, запись {number}"
OTHER_WORDS = "Сверьте {codes}: разметка записала требование не теми словами, что в документе, а кейсы пишутся по записи разметки."
ANSWER_WORDS = "В {codes} разметка вписала ответы из файла ответов. Сверьте, верно ли она их поняла: кейсы пишутся по её записи."
OTHER_WORDS_TITLE = "Как записала разметка (это пересказ модели):"  # under the table: the words of the requirements the line above names, as the marking wrote them
HIDDEN_WORDS = "(слова не показаны: в них есть похожее на секрет)"
WORDS_LIMIT = 300  # characters of the marker's words of one requirement
AND_MORE = "и ещё {count}"
RENAMED_LINE = "- {code}: переименовано: было {old}, стало {new} — в документе пока старое имя."
_RENAMED_MARK = " — RENAMED Requirement: "  # the mark the composition of OpenSpec gives a renamed requirement: «old -> new»


def write_requirements_file(run_root: Path, stopped: bool = False, *, draft: bool = False) -> dict[str, str]:
    """Write the file anew from the journal: ``{"requirements_file": path}``; ``{}`` where there is nothing to write (the markup is not accepted, the attempt
    is closed or left); ``{"requirements_file_error": what}`` where it cannot be written.  ``stopped`` — ``finish --abandon`` has just closed or left the
    attempt: the file is written once more and says so, the column «Дальше» as at the stop.  *draft*: the markup has just been accepted — where no ``questions-for-analyst.md`` stands yet, its
    draft is written over the same reads (:func:`write_draft`; the report writes the file anew).  Never raises: the answer it shows is already recorded."""
    try:
        root = Path(run_root).resolve()
        state = derive_state(root)
        if not state["attempts"]:
            return {}
        attempt = state["attempts"][-1]
        attempt_id = str(attempt["attempt_id"])
        if not stopped and (attempt["state"] == "TERMINAL" or is_left(state["events"], attempt_id)):
            return {}
        marker = scope_pause.marker_of(root, state, attempt_id)
        if marker is None:
            return {}
        drafted = write_draft(root, attempt_id, state, marker=marker) if draft and not (root / "questions-for-analyst.md").is_file() else None
        target = root / FILE_NAME
        atomic_write_confined_bytes_at_root(project_of(root), root, target, cases_import.shown_text(_render(root, state, attempt, marker, stopped)).encode("utf-8"))
    except Exception as error:  # noqa: BLE001 — a view of an accepted answer: nothing here may fail the call that accepted it
        return {"requirements_file_error": f"{type(error).__name__}: {error}"[:300]}
    return {"requirements_file": str(target), **({"questions_draft": str(drafted)} if drafted else {})}


def _render(root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any], marker: Mapping[str, Any], stopped: bool) -> str:
    attempt_id = str(attempt["attempt_id"])
    requirements = sorted(pause_text.requirements_of(marker), key=lambda row: row.get("display_order") or 0)
    found = run_documents(root, attempt_id, state)
    documents = {path: data for path, data in found.items() if data is not None}
    unread = [path for path, data in found.items() if data is None]
    csv = (cases_import.cases_path(root) or "").replace("\\", "/") or None  # the CSV of --cases: a record of it is quoted, a line of it never
    cited: dict[str, set[int]] = {}  # the lines requirements are taken from: the paragraph of one ends where another's begins
    for requirement in requirements:
        place = quoted_place(requirement, documents, csv)
        if place is not None and place[1] is not None:
            cited.setdefault(place[0], set()).add(place[1])
    head, status = _scope(root, state, attempt, marker, requirements)
    rows, other_words, answered, renamed, said = [], [], set(), [], {str(row["source_requirement_id"]): " ".join(str(row.get("text") or "").split()) for row in requirements}
    for requirement in requirements:
        code = str(requirement["source_requirement_id"])
        source = requirement_source(requirement, documents, cited, unread, csv)
        if source["text"] is not None and not _as_recorded(str(requirement.get("text") or ""), source, documents):
            names = _renamed(requirement, source, documents)
            if names is None:
                other_words.append(code)
                if any(is_answers_file(mark_place(mark)[0]) for mark in requirement.get("provenance") or ()):  # the difference is the answer of the person, not a slip of the marking
                    answered.add(code)
            else:
                renamed.append((code, *names))
        rows.append(_row((escape_human(code, cell=True), _cell(source), _where(source), status[code])))
    empty = scope_pause.named_of(root, attempt_id, state, marker)  # what the human named and the marking took nothing from: said before the table, which may be long
    lines = [f"# {TITLE}", "", INTRO, "", NEXT_STOPPED if stopped else head, "", *([*(named_line(row) for row in empty), ""] if empty else []), _row(COLUMNS), "|---|---|---|---|", *rows]
    if renamed:
        word = lambda name: "(имя не показано)" if quoted_line_rule(".md", name) else f"«{escape_human(_clip(name))}»"
        lines += ["", *(RENAMED_LINE.format(code=escape_human(code), old=word(old), new=word(new)) for code, old, new in renamed[:NAMED_CODES])]
        lines += [AND_MORE.format(count=len(renamed) - NAMED_CODES)] if len(renamed) > NAMED_CODES else []
    if other_words:
        for sentence, codes in ((OTHER_WORDS, [code for code in other_words if code not in answered]), (ANSWER_WORDS, [code for code in other_words if code in answered])):
            named = ", ".join(codes[:NAMED_CODES]) + ("" if len(codes) <= NAMED_CODES else " " + AND_MORE.format(count=len(codes) - NAMED_CODES))
            lines += ["", sentence.format(codes=escape_human(named))] if codes else []
        lines += ["", OTHER_WORDS_TITLE,
                  *(f"- {escape_human(code)}: " + (HIDDEN_WORDS if quoted_line_rule("", said[code]) else f"«{escape_human(_clip(said[code]))}»") for code in other_words[:NAMED_CODES])]
    return "\n".join(lines) + "\n"


def _clip(text: str) -> str:
    return text if len(text) <= WORDS_LIMIT else text[:WORDS_LIMIT].rsplit(" ", 1)[0].rstrip(" ,;:—-") + "…"


def _scope(root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any], marker: Mapping[str, Any],
           requirements: Sequence[Mapping[str, Any]]) -> tuple[str, dict[str, str]]:
    """``(the line «что дальше», requirement -> its column «Дальше»)`` — by the functions the plan itself uses; once the plan is published, by the plan."""
    attempt_id = str(attempt["attempt_id"])
    texts = scope_pause.document_texts(root, attempt_id, state)
    published = scope_pause.published_scope(root, attempt_id, state)
    pending, fresh = False, None
    if published is not None:
        head = NEXT_PLANNED
        excluded = {str(row["source_requirement_id"]) for row in published["out_of_scope"]}
        cut = set(published["unclear_cut"])
    else:
        scope = scope_pause.scope_state(root, attempt_id, state, marker)
        pending = scope["pending"]
        fresh = None if scope.get("fresh") is None else set(scope["fresh"])  # a round stops on what is new to the human only: the others do not wait
        reasons = {row["code"] for row in scope["reasons"]}
        head = (NEXT_GOING if not pending else NEXT_PAUSE if reasons & {"gap", "tbd"} else NEXT_PAUSE_THEME if "theme" in reasons else NEXT_PAUSE_NAMED if "named" in reasons
                else NEXT_PAUSE_AGAIN if "again" in reasons else NEXT_PAUSE_REQUEST)
        excluded = {str(row["source_requirement_id"]) for row in scope_pause.out_of_scope(scope["decision"])}
        cut = {str(row["source_requirement_id"]) for row in scope_pause.cut_rows(requirements, excluded, model_records.run_skeleton(root, attempt), texts, scope_pause.kept_of(scope["decision"]), marker.get("warnings") or [])}
    marks = scope_pause.unset_marks(requirements, texts, marker.get("warnings") or [])
    cut_said = {code: mark_said(marks[code], origin) for code, origin in mark_origins(requirements, {code: marks[code] for code in cut if code in marks}, texts).items()
                if origin in (ORIGIN_MARKER, ORIGIN_UNSEEN)}  # a mark the document's line has is said as it always was; the marker's alone, as its own
    gaps = {code for row in scope_pause.gap_rows(marker) for code in row["source_requirement_ids"]}
    themed = {code for row in scope["gaps"] if row.get("theme") for code in row["source_requirement_ids"]} if published is None else set()
    asked = gaps | {str(row["source_requirement_id"]) for row in scope_pause.unclear_of(marker, texts)}
    status = {}
    without = EXCLUDED if not excluded or scope_pause.asked(root, attempt_id, state) else EXCLUDED_UNASKED
    for requirement in requirements:
        code = str(requirement["source_requirement_id"])
        waits = pending and (fresh is None or code in fresh)
        status[code] = (without if code in excluded else WAITING if waits and code in gaps else WAITING_THEME if waits and code in themed
                        else f"ждёт вашего решения: {cut_said[code]}" if waits and code in cut_said else WAITING_CUT if waits and code in cut
                        else f"без кейса: {cut_said[code]}" if code in cut_said else UNCLEAR if code in cut
                        else ASKED if code in asked else IN_CASES)
    return head, status


def _as_recorded(text: str, source: Mapping[str, Any], documents: Mapping[str, bytes]) -> bool:
    """Whether the wording the markup recorded — the one the cases are written from — is the document's own at that place."""
    if source["record"] is not None:
        return recorded_from_line(text, [source["text"]], 1)
    return recorded_from_line(text, document_lines(documents[source["path"]]), source["lines"][0])


def _renamed(requirement: Mapping[str, Any], source: Mapping[str, Any], documents: Mapping[str, bytes]) -> tuple[str, str] | None:
    """``(old name, new name)`` of a requirement a change renamed whose lines stand word for word under the old heading; None for any other."""
    header, _, body = str(requirement.get("text") or "").partition("\n")
    new = header.partition(":")[2].strip()
    old = next((mark.partition(_RENAMED_MARK)[2].removesuffix(f" -> {new}") for mark in map(str, requirement.get("provenance") or []) if _RENAMED_MARK in mark and mark.endswith(f" -> {new}")), None)
    if old is None or body.strip() and not _as_recorded(body, source, documents):
        return None
    return old, new


def _row(cells: Sequence[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def _cell(source: Mapping[str, Any]) -> str:
    if source["missing"]:
        return MISSING[source["missing"]]
    text = source["text"]
    if quoted_line_rule(Path(source["path"]).suffix, text):  # the whole text, not only the shown part: a cut must not leave a half of a secret
        return HIDDEN
    shown = text if len(text) <= CELL_LIMIT else text[:CELL_LIMIT].rstrip()
    tail = f" {MORE}" if shown != text or shown.endswith(":") else ""
    return escape_human(shown, cell=True) + tail


def _where(source: Mapping[str, Any]) -> str:
    if source["path"] is None:
        return "—"
    path = escape_human(source["path"], cell=True)
    if source["record"] is not None:
        return RECORD_PLACE.format(path=path, number=source["record"])
    if source["lines"] is None:
        return path
    first, last = source["lines"]
    return f"{path}:{first}" + (f"–{last}" if last != first else "")


def draft_questions(marker: Mapping[str, Any], code: Sequence[str] = (), texts: Mapping[str, str] | None = None, count: Sequence[int] | None = None) -> str:
    """``questions-for-analyst.md`` of the marker's warnings alone — the same text the report builds from all of the run's."""
    from tools.run_report import analyst_questions

    return analyst_questions(marker.get("warnings") or [], unclear=unclear_of(marker, texts), code=code, count=count)


def ask(root: Path, attempt_id: str, step: Mapping[str, Any], state: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """``prepare --stage scope``: the decision that stands, or the words of the stop for the human (``pause_text``, ``pause_text_all``, ``pause_items``), the draft of the questions,
    the gaps and the two forms of the answer.  *state*: the journal as the step read it."""
    if step["done"]:
        return recorded(step["decision"], answered=True)
    _refuse_after_plan(root, attempt_id)
    state = state if state is not None else derive_state(root)
    marker = _marker(root, state, attempt_id)
    if not step["pending"]:  # no stop is in force: the human is asked nothing, the answer is «no stop», the plan is next; the questions go to the file where a reason holds
        draft = write_draft(root, attempt_id, state, step["gaps"], marker, questions=True) if step["reasons"] else None
        return {"stop": False, "pause_reasons": reason_texts(step["reasons"]), "pause_text": pause_text.no_stop(draft is not None), **({"questions_draft": str(draft)} if draft else {}),
                **gap_summary(step["gaps"]), "answers": FORMS}
    draft = write_draft(root, attempt_id, state, step["gaps"], marker, questions=True)  # the gaps the step has worked out: the documents are not read a second time for the draft
    reasons = reason_texts(step["reasons"])
    fresh = step.get("fresh")  # a round shows what is new to the human: the rows and the questions of the requirements that stand on a new reason
    view = (build(Path(root).resolve(), attempt_id, state, marker, reasons, step["gaps"] if fresh is None else step["fresh_gaps"], draft is not None, step.get("named_new", step["named"]),
                             only=None if fresh is None else set(fresh), again=step.get("again")) if marker is not None else {})
    return {"pause_reasons": reasons, **view, **({"questions_draft": str(draft)} if draft else {}), **gap_summary(step["gaps"]), "answers": FORMS}


def write_draft(run_root: Path, attempt_id: str, state: Mapping[str, Any] | None = None, gaps: Sequence[Mapping[str, Any]] | None = None, marker: Mapping[str, Any] | None = None,
                *, questions: bool = False) -> Path | None:
    """The draft ``questions-for-analyst.md`` of the marker's gaps and disagreements of the code and the document (the report rewrites the file with the whole run's; ``questions-draft-<attempt>.md`` beside it keeps
    the draft as written (``pause_text.DRAFT_COPY``): the lines the person may have copied into the file of answers stay known);
    None while the marker has neither.  *questions*: the stop shows the questions of the marker too, the draft holds them where there is no gap (the human asked to see the marking)."""
    from tools import model_steps, run_journal

    root = Path(run_root).resolve()
    state = state if state is not None else run_journal.derive_state(root)
    marker = marker if marker is not None else _marker(root, state, attempt_id)
    texts = None if marker is None else scope_pause.document_texts(root, attempt_id, state)  # a mark may stand on the line of the document and not in the words of the marking
    if marker is None or not ((scope_state(root, attempt_id, state, marker)["gaps"] if gaps is None else gaps) or questions and unclear_of(marker, texts)
                              or any(parse_note(warning)["kind"] == "pair" for warning in marker.get("warnings") or [])):
        return None
    from tools.confined_output import atomic_write_confined_bytes_at_root

    data = draft_questions(marker, model_steps.openspec_code_lines(root, attempt_id, state), texts, counted_disagreements(root, attempt_id, state, marker)).encode("utf-8")
    for name in (pause_text.DRAFT_COPY.format(attempt_id[:8]), pause_text.FILE):  # the way the report writes them: confined, never through a link
        atomic_write_confined_bytes_at_root(project_of(root), root, root / name, data)
    return root / pause_text.FILE
