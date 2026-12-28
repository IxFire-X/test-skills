"""What a run remembers of a carry, and the words of its refusals: the receipt ``carried-cases`` read and checked, the reasons why nothing or only part is taken
(``REASONS``), the rows of a plan that carries.  Here no source is chosen and no case is cut: that is ``carry``, which stands above."""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from copy import deepcopy
from itertools import combinations
from pathlib import Path
from typing import Any, NamedTuple

from tools import model_records, run_journal, run_receipts
from tools.canonical_document import canonical_bytes
from tools.confined_output import read_confined_bytes
from tools.digests import json_digest
from tools.doc_sections import is_answers_file
from tools.fixes import CLOSE_RUN_FIX
from tools.names import ADDED_FOR_TESTS
from tools.run_store import relative_to_project, run_roots
from tools.zephyr_template import read_template


CARRIED_KIND = "carried-cases"  # the receipt of a run whose plan carries: ``{carried: {source, plan_digest, batches, affected, share}}``
CARRY_MODEL_ID = "controller:carry"  # the label of the request of a carried batch: the report counts it as a step of the code; whether a batch is carried, the receipt says
_CONTENT = ("source_to_canonical_mappings", "requirements", "operation_capabilities", "test_cases", "analyst_questions", "diagnostics")
_NAMED_IDS = 5  # so many ids a reason prints; the rest is «и ещё N»
SAMPLES_INPUT = "образцы стиля"  # the name of the style samples among the inputs the cases of two runs are compared by (``model_inputs.input_differences``)
# ---- the reasons why nothing — or only part — is taken from an earlier run: a code, one text, the details apart ---------------------------------
# What a run takes from an earlier one is decided once (``repeat_verdict``).  A reason is a ``Refusal`` — its code and its details (fingerprints, names of inputs,
# files) —, the text a human reads comes from this table only: ``scan``, ``next``, ``prepare --reuse-from`` and the report say one reason in the same words.
# What stands before «; fix: » is for the person too and names no command and no flag; what is for the agent alone stands after it, and the report leaves it out.
REASONS = {
    "NO_CARRY_CSV": "в прогоне по вашему файлу CSV кейсы из прошлых прогонов не переносятся: каждый кейс файла проверяется заново",
    "NO_SOURCE": "нет прошлого прогона с разметкой",
    "OTHER_MODULE": "другой модуль ({module})",
    "REVIEW_NOT_ACCEPTED": "ревью кейсов не принято ({verdict}){more}",
    "CHECK_NO_CASES": "это прогон проверки документа: кейсов в нём нет",
    "LEFT_NO_BATCH": "готовых пачек в нём нет",
    "LEFT_CARRIED": "он сам брал кейсы из прошлого прогона и не дошёл до ревью — из него ничего не берётся",  # of a run left before its review
    "DRIFT": "дрейф: после исполнения источника baseline разошёлся",
    "PACK_UPDATED": "пакет обновлён с прошлого прогона — разметка, ответы моделей и автотесты прошлого прогона не берутся, они получаются заново",
    "PACK_OLD": "прежний набор сделан версией пакета до 0.11.0 — из него ничего не переносится, кейсы пишутся заново",
    "INPUTS_DIFFER": "входы иные: {names}",
    "SAMPLES_DIFFER": "входы иные: образцы стиля (.skillsrc style.samples)",
    "CODE_DIFFERS": "код не тот, что у источника: {names}",
    "CODE_ADDED": "в прошлый раз шли без кода",
    "SECTION_DOC_EDITED": "взят только раздел документа: кейсы переносятся, только когда вне названных разделов файл не менялся, а это не подтверждается: {path}",
    "DOC_EDITED_LATER": "входы иные: {names} — целиком прошлый прогон не берётся; fix: какие кейсы перенесутся, скажет `next` после разметки",
    "SET_IN_PART": "ревью приняло не все кейсы ({verdict}) — целиком прошлый прогон не берётся; fix: какие из принятых перенесутся, скажет `next` после разметки",
    "SOURCE_CSV": "кейсы прогона по вашему файлу CSV не переносятся",
    "NO_BLOCKS": "у него нет квитанции requirement-blocks",
    "DOCS_SET": "другой набор документов задачи",
    "DOCS_OUTSIDE": "изменены строки вне требований: {path}. Ответ на вопрос аналитика ставьте в строку требования или сразу под ней: новый раздел без требований заставляет писать все кейсы заново",
    "DOCS_ORDER": "общие требования стоят в другом порядке: {path}",
    "ANSWERS_CHANGED": "изменён файл ответов: все кейсы пишутся заново{count}; CSV того прогона остаётся на месте{unplaced}",
    "DOC_GONE": "документ этого прогона изменён или пропал",
    "CANON_BROKEN": "канон прогона-источника не разбирается: {error}",
    "ALL_PARAPHRASED": "модель записала требования этого документа своими словами, поэтому не видно, что изменилось: кейсы пишутся заново",
    "MOSTLY_PARAPHRASED": "дословно в документе стоят требований: {verbatim}; остальные разметка записала своими словами — затронуто больше половины: кейсы пишутся заново",
    "NO_GROUP_CONFIRMED": "ни у одного кейса прошлого прогона не подтверждены те же требования и строки документов",
    "OVER_HALF_CHANGED": "{what} — {share}",  # ``half_said``
    "CASE_REQ_CHANGED": "изменено или удалено требование кейса",
    "CASE_REQ_REMOVED": "требование кейса удалено: писать нечего",
    "CASE_NEW_CHECKS": "кейс не проходит проверки этой версии пакета",
    "CASE_REQ_OUTSIDE": "требование кейса вне охвата этого прогона",
    "CASE_STALE_LINE": "проверка или данные кейса опираются на строку изменённого требования",
    "CASE_STALE_CHECK": "проверка или данные кейса ждут значения, которого изменённая строка требования больше не называет",
    "CASE_NAMED_ID": "в тексте назван номер требования, которое изменено или получило другой номер",
    "CASE_LINES_UNKNOWN": "кейс перенесён в прошлый прогон из более раннего, и строки, на которые он опирается, там не записаны",
    "CASE_VARIANT": "вариант группы параметров идёт только вместе с остальными",
    "CASE_NO_COVER": "у требования нет кейса, который можно перенести",
    "SOURCE_REVIEW_OPEN": "ревью источника не закрыто принятым набором",
    "REVIEW_READ_FILE": "{what}",  # the sentence of ``reuse_evidence.said``, which names the file
    "REVIEW_NAMED_CODEWORD": "ревьюер источника заявил свежий контекст, но назвал слово генератора — такой набор не берётся",
    "NEW_RUN_DIFFERS": "{what}",  # what of the new run differs from the source's, for the stage of the review
    "AT_BASELINE": "исполнение или проект иные: baseline прогона не тот",
    "AT_NOT_WRITTEN": "автотесты в прогоне не писались",
    "AT_REV2": "автотесты принимались на ревизии 2 — берутся только принятые на ревизии 1",
    "AT_REVIEW_NOT_ACCEPTED": "ревью автотестов r1 не принято ({verdict})",
    "SOURCE_INVALID": "{text}",  # REUSE_SOURCE_INVALID: the file of the source that does not read as the journal binds it, with its own words
    "PATH_UNPRINTABLE": "путь файла ответа источника нельзя записать в команде",
    "SEARCH_FAILED": "поиск не удался: {error}",
    "CASES_OF_OTHER_RUN": "кейсы — из прогона {run}; fix: какие перенесутся, скажет `next` после разметки",
}
_TARGET_WAS_NONE = "; прошлый прогон был без «Код:»: с этими словами не перенесётся ни один прежний кейс. Уберите «Код: {}» из запроса — сколько перенесётся, станет видно после разметки"  # ``carry._other_folder``
_TARGET_WAS = "; прошлый прогон был с «Код: {}»: без этих слов не перенесётся ни один прежний кейс. Напишите их в запросе — сколько перенесётся, станет видно после разметки"


class Refusal(NamedTuple):
    """Why something is not taken: the *code* of ``REASONS`` and the *details* the text takes its words from, or keeps apart (fingerprints, files).  Not a ``str``: the
    code stays whatever it is joined to."""
    code: str
    details: dict[str, Any]


class _Blank(dict):
    def __missing__(self, key: str) -> str:
        return ""


def reason_for(code: str, **details: Any) -> Refusal:
    return Refusal(code, details)


def say(refused: Refusal) -> str:
    """The one text of a reason, from ``REASONS``."""
    text = REASONS[refused.code].format_map(_Blank(refused.details))
    if "was_target" in refused.details:
        was = refused.details["was_target"]
        text += _TARGET_WAS.format(was) if was else _TARGET_WAS_NONE.format(refused.details["now_target"])
    return text


def half_said(changed: Sequence[str], gone: Sequence[str], count: int, total: int) -> dict[str, str]:
    """The two halves of ``OVER_HALF_CHANGED``: the requirements *changed* and *gone* by the labels of their documents («—»: a requirement that has none), and whether the *count* of them
    is itself over half of the *total* — where it is not, their cases take more with them."""
    changed, gone = [name for name in changed if name != "—"], [name for name in gone if name != "—"]
    names = list(dict.fromkeys([*changed, *gone]))
    if not names:
        return {"what": "изменения документа", "share": "затронуто больше половины набора"}
    one = len(names) == 1
    verb = ("изменено" if one else "изменены") if not gone else ("удалено" if one else "удалены") if not changed else "изменены или удалены"
    return {"what": f"{verb} {'требование' if one else 'требования'} {_few(names)}", "share": ("" if 2 * count > total else "затронуто ") + "больше половины набора"}


def _few(ids: Sequence[str]) -> str:
    """At most ``_NAMED_IDS`` of *ids*, then the count of the rest."""
    return ", ".join(ids[:_NAMED_IDS]) + (f" и ещё {len(ids) - _NAMED_IDS}" if len(ids) > _NAMED_IDS else "")


def _written_as(settings: Mapping[str, Any], earlier: Any) -> bool:
    """Whether the digest *earlier* is that of a file with *settings* and nothing else.  The digest is all a run holds of its ``.skillsrc``, so the bytes are written again: as the package writes the file
    (``init_skillsrc``: indent 2, a closing line break), and as an editor saves the same — indent 4, the line ends of Windows, no closing break, the sign of UTF-8 at its start (Notepad).
    A file laid out otherwise is proved nothing of."""
    for indent in (2, 4):
        text = json.dumps(settings, ensure_ascii=False, indent=indent)
        for end in ("\n", "\r\n"):
            for last, sign in ((end, ""), ("", ""), (end, "\ufeff"), ("", "\ufeff")):
                if "sha256:" + hashlib.sha256((sign + text.replace("\n", end) + last).encode("utf-8")).hexdigest() == earlier:
                    return True
    return False


def _by_the_template_alone(settings: Mapping[str, Any], earlier: Any) -> bool:
    """Whether the ``.skillsrc`` that the digest *earlier* belongs to is *settings* without the key ``projection.zephyr.template``: one laid out by hand (:func:`_written_as`),
    or one that differs by anything more, is not proved to differ by the template alone (and stays a difference of the code)."""
    return _written_as(_without_template(settings), earlier)


def _without_template(settings: Mapping[str, Any]) -> dict[str, Any]:
    rest = deepcopy(dict(settings))
    del rest["projection"]["zephyr"]["template"]
    for key in ("zephyr", "projection"):  # the objects that held that key alone go with it
        holder = rest["projection"] if key == "zephyr" else rest
        if not holder[key]:
            del holder[key]
    return rest


def _by_the_tests_alone(settings: Mapping[str, Any], earlier: Any) -> bool:
    """The same of the settings of the autotests: whether *earlier* is the digest of *settings* without the key ``test`` of one module and some of ``ADDED_FOR_TESTS`` — what a run of cases
    only leaves out and the first scan with autotests adds (``init_skillsrc.with_tests``).  The cases rest on nothing in them but the code a folder brings, and its files are compared by themselves."""
    for index, module in enumerate(settings.get("modules") or []):
        if not isinstance(module, Mapping) or "test" not in module:
            continue
        there = [place for place in ADDED_FOR_TESTS if place[-1] in (module if len(place) == 1 else module.get(place[0]) or {})]
        for count in range(len(there) + 1):
            for taken in combinations(there, count):
                bare = _without(module, (("test",), *taken))
                rest = {**settings, "modules": [bare if at == index else row for at, row in enumerate(settings["modules"])]}
                if _written_as(rest, earlier):
                    return True
    return False


def _without(module: Mapping[str, Any], places: Collection[tuple[str, ...]]) -> dict[str, Any]:
    """*module* without the keys *places*; an object that held them alone goes with them."""
    bare = deepcopy(dict(module))
    for *holder, key in places:
        inner = bare[holder[0]] if holder else bare
        del inner[key]
        if not inner:
            del bare[holder[0]]
    return bare


def changed_by_the_template(project: Path, source: Mapping[str, Any], changed: Collection[str]) -> bool:
    """Whether the files *changed* since *source* was scanned are the template of the fields of Zephyr, where it was put there after it, the one key of ``.skillsrc`` that names it and the settings
    of the autotests the first scan with them added (``_by_the_tests_alone``), nothing else: the cases rest on none of them (as ``code_differences`` sets them aside)."""
    from tools.run_journal import frozen_baseline, frozen_inventory  # the journal of the run: loaded where the settings it froze are asked

    try:
        settings = json.loads((Path(project) / ".skillsrc").read_bytes())
        held = {row["project_path"]: row["content_digest"] for row in
                frozen_inventory(Path(project), source["root"], str(frozen_baseline(source["root"], source["attempt"])["inventory_digest"]))["files"]}
        if set(changed) == {".skillsrc"} and _by_the_tests_alone(settings, held.get(".skillsrc")):
            return True
        path = read_template(project, settings["projection"]["zephyr"]["template"]).path
        named = {".skillsrc"} if path in held else {path, ".skillsrc"}  # the file may have lain in the project before that run, as `ready` advises: then the key alone is new, and an edit of the file is one
        return path.casefold().endswith(".csv") and set(changed) == named and (_by_the_template_alone(settings, held.get(".skillsrc")) or _by_the_tests_alone(_without_template(settings), held.get(".skillsrc")))
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return False


def earlier_runs(project: Path, root: Path, only: str | None = None) -> list[Path]:
    """The earlier runs of the project with a journal, the newest first — the one search of them: ``scan``, ``next`` and the carry read this list.  *only*: that one run."""
    found = [path for path in run_roots(project) if path.name != root.name and (path / "events.jsonl").is_file() and only in (None, path.name)]
    return sorted(found, key=lambda item: (item / "events.jsonl").stat().st_mtime, reverse=True)


def requested_documents(project: Path, run: Path) -> list[str]:
    """The documents the scan of *run* took (``--docs``, a section with its name), as project paths — of a moved run too; a file of answers is no other document."""
    manifest = json.loads(read_confined_bytes(Path(project), run, run / "run-manifest.json") or b"{}")  # as the scan compares requests: the owner refuses a run of another folder
    return sorted(path for item in (manifest.get("scan_request") or {}).get("docs") or [] if not is_answers_file(path := relative_to_project(Path(project), str(item))))


def _recorded_carry(root: Path, attempt_id: str, state: Mapping[str, Any], plan_digest: str) -> Mapping[str, Any] | None:
    """The value of the receipt ``carried-cases`` of a run where it is for the plan *plan_digest*: None without one, or with one for another plan — the
    agent put the ordinary plan, and the receipt holds nothing."""
    from tools.run_receipts import publication_in, read_attempt_receipt  # the owner of the receipts: the facade is not reached for more often (test_pilot_state_refs)

    if publication_in(state, attempt_id, CARRIED_KIND) is None:
        return None
    value = read_attempt_receipt(root, attempt_id, CARRIED_KIND, "ARTIFACT_PUBLISHED")["record"]["carried"]
    return value if value["plan_digest"] == plan_digest else None


def content_digest(fragment: Mapping[str, Any]) -> str:
    """What a carried batch says — all of an answer but its bindings to the run."""
    return json_digest({name: fragment.get(name) for name in _CONTENT})


def pasted_digest(fragment: Mapping[str, Any], requirements: Collection[str], cases: Collection[str], operations: Collection[str]) -> str:
    """What a mixed batch says of the part the code carried — the one thing of a recorded answer the receipt vouches for: the mappings of the carried requirements
    and the canonical requirements they name, the cases and the operations of the receipt, each by its id and all but ``display_order`` (what a glue renumbers)."""
    def bare(rows: Iterable[Mapping[str, Any]], key: str) -> list[dict[str, Any]]:
        return sorted(({name: item for name, item in row.items() if name != "display_order"} for row in rows if isinstance(row, dict)), key=lambda row: str(row.get(key)))

    mapped = [row for row in fragment.get("source_to_canonical_mappings") or () if isinstance(row, dict) and row.get("source_requirement_id") in requirements]
    named = {name for row in mapped for name in row.get("canonical_requirement_ids", ())}
    return json_digest({"mappings": bare(mapped, "source_requirement_id"),
                        "requirements": bare((row for row in fragment.get("requirements") or () if isinstance(row, dict) and row.get("requirement_id") in named), "requirement_id"),
                        "operations": bare((row for row in fragment.get("operation_capabilities") or () if isinstance(row, dict) and row.get("capability_id") in operations), "capability_id"),
                        "cases": bare((row for row in fragment.get("test_cases") or () if isinstance(row, dict) and row.get("case_id") in cases), "case_id")})


def _listed(root: Path, attempt_id: str, state: Mapping[str, Any], plan_digest: str) -> dict[str, Mapping[str, Any]]:
    """``{batch_id: its row of the receipt carried-cases}`` — every batch of the plan *plan_digest* that holds carried cases, whole or mixed."""
    return {row["batch_id"]: row for row in (_recorded_carry(root, attempt_id, state, plan_digest) or {}).get("batches", ())}


def request_inputs(root: Path, attempt_id: str, state: Mapping[str, Any], plan_digest: str, batch_id: str) -> list[tuple[str, str]]:
    """The further input of the request of a carried batch — the digest of the receipt ``carried-cases`` — with where it comes from; none of another batch."""
    if batch_id not in _listed(root, attempt_id, state, plan_digest):
        return []
    mixed = _listed(root, attempt_id, state, plan_digest)[batch_id].get("kind", "whole") == "mixed"
    return [(str(run_receipts.publication_in(state, attempt_id, CARRIED_KIND)["artifact_digest"]),
             f"квитанция {CARRIED_KIND}: " + (f"часть пачки {batch_id} перенесена, остальное пишет модель" if mixed else f"пачку {batch_id} отвечает код"))]


def check_carried(root: Path, attempt_id: str, state: Mapping[str, Any], plan: Mapping[str, Any], fragments: Sequence[Mapping[str, Any]]) -> None:
    """The recorded answers *fragments*, in the order of *plan*: the one of a carried batch says what the receipt says of it, or the set is not assembled."""
    from tools import model_records  # the refusal of the answer that is not the recorded one: the records of the steps stand above this module

    listed = _listed(root, attempt_id, state, plan["digest"])
    for batch, fragment in zip(plan["batches"], fragments, strict=True):
        if not (entry := listed.get(batch["batch_id"])):
            continue
        if entry.get("kind", "whole") == "mixed":  # the answer is the model's: what the code carried stands in it as the receipt says, to the byte
            said = pasted_digest(fragment, {row["source_requirement_id"] for row in entry["requirements"]}, {row["case_id"] for row in entry["cases"]},
                                 {row["capability_id"] for row in entry["operations"]})
        else:
            said = content_digest(fragment)
        if said != entry["content"]:
            raise model_records.ModelReuseMismatch(f"MODEL_REUSE_MISMATCH: пачка {batch['namespace']} перенесена, а записанный ответ не тот, что в квитанции "
                                                  f"{CARRIED_KIND}; fix: {CLOSE_RUN_FIX}")


def carried_origins(root: Path, attempt_id: str, state: Mapping[str, Any], asked: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """``origin`` of every carried batch of a run in which the code answered one — one of *asked*, requests of its generator, binds the receipt
    carried-cases (it was proved against the source before the code made that request); [] else, and the receipt is not read."""
    receipt = run_receipts.publication_in(state, attempt_id, CARRIED_KIND)
    if receipt is None or all(request["input_digests"][-1] != receipt["artifact_digest"] for request in asked):
        return []
    carried = run_receipts.read_attempt_receipt(root, attempt_id, CARRIED_KIND, "ARTIFACT_PUBLISHED")["record"]["carried"]
    return [row["origin"] for row in carried["batches"]]


def generator_labels(root: Path, attempt_id: str) -> list[str]:
    """The labels of every session that wrote cases of the set, that of the first batch a model answered first: of the request of each batch of the run —
    one of the code (``CARRY_MODEL_ID``) names no session, one that mixes carried cases with a model's (it binds the receipt carried-cases too) does — and,
    where a request binds the receipt, of the generators of the source that the receipt keeps (``carried_origins``).  Empty where no batch has a request."""
    state = run_journal.derive_state(root)
    asked = [model_records.read_model_request(root, attempt_id, str(event["stage_instance_id"]), str(event["artifact_digest"])) for event in state["events"]
             if event.get("attempt_id") == attempt_id and event["event_type"] == "MODEL_REQUESTED" and str(event.get("stage_instance_id")).startswith("tc-generator:BATCH-")]
    own = [str(request["invocation_id"]) for request in asked if request.get("model_id") != CARRY_MODEL_ID]
    return own + [label for origin in carried_origins(root, attempt_id, state, asked) for label in origin["labels"]]


def batch_row(ordinal: int, namespace: str, owned: Sequence[str], header_digest: str, context_digest: str) -> dict[str, Any]:
    """One batch of a plan; its id is made of its place, its requirements and its bindings (of every plan: ``batch_assembly`` takes it from here)."""
    seed = {"ordinal": ordinal, "owned_source_requirement_ids": list(owned), "header_digest": header_digest, "context_receipt_digest": context_digest}
    return {"batch_id": "BATCH-" + hashlib.sha256(canonical_bytes(seed)).hexdigest()[:16], **seed, "namespace": namespace, "completeness": "COMPLETE"}


def volume_note(plan: Mapping[str, Any]) -> str:
    """The volume of the run, so that the person sees at once how long it will take (the last note of every plan)."""
    counted = len(plan["source_requirements"])  # the excluded requirements get no cases
    return f"пачек {len(plan['batches'])}, требований {counted}" + (f" (вне охвата {len(plan['out_of_scope'])})" if plan.get("out_of_scope") else "")


_FOR_THE_PERSON = ("ВНИМАНИЕ: ", "Кейсов переносится: ", "Дополняется набор ", "Прогон ")  # the notes of a plan written in the words of a person; the rest is measured in bytes, for the log
_MISSED = re.compile(r"контекст: генератору не хватило места для (\d+) из (\d+) файлов")


def plan_words(plan: Mapping[str, Any], notes: Sequence[str]) -> list[str]:
    """What the person is told of a plan: how much is written and in how many goes, what of the code is not read whole, and the notes that ask or warn.  No number of the cases to
    come: of 36 recorded runs 15 fell outside the estimate that stood here, up to 19 cases for a requirement."""
    counted, left, goes = len(plan["source_requirements"]), len(plan.get("out_of_scope") or ()), len(plan["batches"])
    said = f"Требований в работе: {counted}" + (f", без кейсов останется {left}: по ним нужен ответ, или вы их исключили" if left else "") + "."
    if goes > 1:
        said += f" Набор большой, кейсы напишу в {goes} {'захода' if goes < 5 else 'заходов'}."
    missed = next((found for note in notes if (found := _MISSED.match(note))), None)
    return [said, *([f"Код поместился не весь: {missed.group(1)} из {missed.group(2)} нужных файлов. По ним кейсы опираются на заметки первого чтения."] if missed else []),
            *(note for note in notes if note.startswith(_FOR_THE_PERSON))]


def in_requirement_order(plan: Mapping[str, Any], ordered: Sequence[Mapping[str, Any]], document: dict[str, Any]) -> None:
    """The canonical document of a plan ``order: requirements`` — one that writes batches beside the carried ones: the mappings, the canonical
    requirements and the cases of the fragments *ordered* are interleaved by the place of their source requirements.  A batch keeps the order of its
    answer; a row of it stands by the furthest first requirement met in its batch so far.  Any other plan keeps the order of its batches."""
    if "order" not in plan:
        return
    place = {row["source_requirement_id"]: row["display_order"] for row in document["source_requirements"]}
    first: dict[str, int] = {}  # canonical requirement → the place of the first source requirement that maps to it
    for row in document["source_to_canonical_mappings"]:
        for item in row["canonical_requirement_ids"]:
            first[item] = min(first.get(item, len(place)), place.get(row["source_requirement_id"], 0))  # an unknown id is the audit's to refuse
    for name, key, stands in (("source_to_canonical_mappings", "source_requirement_id", lambda row: place.get(row["source_requirement_id"], 0)),
                              ("requirements", "requirement_id", lambda row: first.get(row["requirement_id"], 0)),
                              ("test_cases", "case_id", lambda row: min((first.get(item, 0) for item in row["requirement_ids"]), default=0))):
        rows = {row[key]: row for row in document[name]}
        reached: list[tuple[int, int, int, str]] = []
        for number, fragment in enumerate(ordered):
            far = 0
            for index, row in enumerate(fragment[name]):
                far = max(far, stands(rows[row[key]]))
                reached.append((far, number, index, row[key]))
        document[name] = [rows[item] for *_where, item in sorted(reached)]


# the public names of what ``carry`` reads here
recorded_carry = _recorded_carry
carried_rows = _listed
by_the_template_alone = _by_the_template_alone
by_the_tests_alone = _by_the_tests_alone
