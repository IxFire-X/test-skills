"""Why an accepted set of cases is not said to be ready to load: every reason, from one function, for the report, the page of the acceptance, ``status`` and ``finish``.

Pure: *facts* is the report or the same keys of it (``run_report.trust_facts`` reads them from the journal), *document* the accepted canon.  A requirement is a record of the marker
(``SREQ-…``); the page joins the ones of a line of the document only to show them.  Not here: the numbers a document gives its requirements, the words about the outcome (``run_outcome``)."""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import Any

from tools import run_outcome
from tools.names import plural
from tools.openspec_scope import PARTIAL
from tools.zephyr_template import GONE, gone_why

READY, LOOK, HOLD = "Кейсы можно загружать в Zephyr", "Кейсы можно загружать в Zephyr после просмотра", "Кейсы пока не загружайте"
NOTHING = "Загружать в Zephyr нечего"
SET_READY, SET_LOOK = "Набор проверен", "Набор стоит просмотреть"  # where the section on Zephyr is what says whether to load, and what: the head speaks of the set
HOLDS = ("CLOSING_INVALID", "FILE_GONE", "FILE_CHANGED")  # nothing is loaded until it is mended: the other reasons wait
COVERAGE = ("NO_CASE", "PART_CUT")  # the reasons that are a list of requirements: the report names them once, in its scope line
TRUSTED_CANARIES = ("ALL_CAUGHT", "MOSTLY_CAUGHT")
WRONG = "неверный"
SHOWN = 5  # requirements a reason names
_NO_MARKUP = str.maketrans("<>[]`*|", "‹›()'∗¦")  # a line of a document in the words of a reason, which report.md takes as they are: no tag, link, code or table of it


def _coverage(facts: Mapping[str, Any], document: Mapping[str, Any], named: Mapping[str, str | None], left: Collection[str] = ()) -> dict[str, list[str]]:
    """``{"without", "part", "wrong", "bare"}`` — the source requirements with no case in the set; with a case and a part of them that waits for an answer; whose cases the person took out, one of
    them as a wrong one; whose cases the person took out for any other reason."""
    owners: dict[str, list[str]] = {}
    for row in document["source_to_canonical_mappings"]:
        for name in row["canonical_requirement_ids"]:
            owners.setdefault(name, []).append(str(row["source_requirement_id"]))
    held: dict[str, set[str]] = {}
    for case in document["test_cases"]:
        for name in case["requirement_ids"]:
            for sid in owners.get(name, ()):
                held.setdefault(sid, set()).add(case["case_id"])
    known = list(dict.fromkeys(str(row["source_requirement_id"]) for row in (*document["source_requirements"], *document["source_to_canonical_mappings"])))  # the page takes the ones that wait out of the first
    cut = [*left, *((facts.get("unconfirmed") or {}).get("without_case") or ()), *(str(row["source_requirement_id"]) for row in (facts.get("scope") or {}).get("out_of_scope") or ())]
    waits = {sid for row in (facts.get("acceptance") or {}).get("awaiting") or () for sid in owners.get(str(row["requirement"]), ())}
    gone = [sid for sid in known if held.get(sid) and held[sid] <= set(named)]
    wrong = [sid for sid in gone if any(named[case] == WRONG for case in held[sid])]
    return {"without": [*(sid for sid in known if sid not in held), *(sid for sid in dict.fromkeys(cut) if sid not in known)], "part": [sid for sid in known if sid in held and (sid in waits or sid in left)],
            "wrong": wrong, "bare": [sid for sid in gone if sid not in wrong]}


def reasons(facts: Mapping[str, Any], document: Mapping[str, Any], named: Mapping[str, str | None] | None = None, left: Collection[str] = ()) -> list[dict[str, Any]]:
    """Every reason, the heaviest first, each ``{"code", …}`` with the numbers its words need; ``sids`` — the requirements it is about.  *named*: the cases the person took out of the file, with why; *left*: the
    requirements the page shows with the words why they, or a part of them, have no case."""
    acceptance, canaries, added = facts.get("acceptance") or {}, facts.get("review_canaries") or {}, facts.get("complement") or {}
    cover = _coverage(facts, document, named or {}, left)
    found: list[dict[str, Any]] = []
    if run_outcome.closing_invalid(facts):
        found.append({"code": "CLOSING_INVALID"})
    if facts.get("zephyr_gone"):
        found.append({"code": "FILE_GONE", "gone": facts["zephyr_gone"]})
    if facts.get("changed_files"):
        found.append({"code": "FILE_CHANGED", "files": list(facts["changed_files"])})
    if cover["wrong"]:
        found.append({"code": "TAKEN_OUT", "sids": cover["wrong"]})
    if acceptance.get("outcome") == "PARTIAL":
        found.append({"code": "NOT_WHOLE", "left": acceptance["generated"] - acceptance["accepted"] if isinstance(acceptance.get("generated"), int) and isinstance(acceptance.get("accepted"), int) else 0})
    elif acceptance.get("outcome") != "ACCEPTED_WHOLE":  # a document with no outcome: the review took it and a record of the run does not read, or it did not take it
        found.append({"code": "UNREAD", "record": facts.get("unread_record")} if run_outcome.no_set(facts) == "unread" and not acceptance else {"code": "NOT_ACCEPTED"})
    if added.get("base_notes"):
        found.append({"code": "BASE_NOTES"})
    if not (facts.get("reviewer_isolation_state") == "verified" and (acceptance.get("rework") or {}).get("independent", True) and added.get("base_review") != "self"):  # the base has a review of its own
        found.append({"code": "SELF"})
    found += _weak(canaries, "")
    if added:
        found += _weak(added["base_canaries"], "BASE_") if "base_canaries" in added else [{"code": "BASE_UNKNOWN"}]
    if any(str(line).startswith(PARTIAL) for line in facts.get("openspec_scope") or ()):
        found.append({"code": "CHANGE_PART"})
    if labels := facts.get("requirement_labels"):
        found.append({"code": "LABELS", "labels": sum(int(row["labels"]) for row in labels.get("documents") or ()), "requirements": labels.get("requirements")})
    if places := facts.get("openspec_unread"):  # of a specification of OpenSpec: path → the lines of the places that look like a requirement and were not read; "unknown": the run has no record
        found.append({"code": "UNREAD_UNKNOWN"} if places == "unknown" else {"code": "UNREAD_PLACES", "files": places})
    found += [{"code": code, "sids": cover[key]} for code, key in (("NO_CASE", "without"), ("PART_CUT", "part")) if cover[key]]
    return found


def _weak(canaries: Mapping[str, Any], of: str) -> list[dict[str, Any]]:
    """The reason of a review that did not find the planted errors, or was not tried by them; *of* — ``BASE_`` for the review of the set a complement began with."""
    if canaries.get("status") == "MISMATCH":
        return [{"code": of + "CANARY_MISMATCH"}]
    if not canaries.get("seeded"):  # nothing to mutate, or a run before the measure: «found 0 of 0» is no count
        return [{"code": of + "NO_CANARIES"}]
    return [] if canaries.get("status") in TRUSTED_CANARIES else [{"code": of + "CANARIES", "caught": canaries.get("caught"), "seeded": canaries["seeded"]}]


def weak(canaries: Mapping[str, Any]) -> bool:
    return bool(_weak(canaries, ""))


def lost_of(named: Mapping[str, str | None], held: Collection[str]) -> dict[str, str | None]:
    """*named*, the cases the person took out of the file, as the coverage is judged by them. *held* — those of them that are the person's own: such a case stays, in the file as its CSV had it
    or in Zephyr, and leaves no requirement without a case. One marked as wrong is still said as such."""
    return {case_id: why for case_id, why in named.items() if why == WRONG or case_id not in held}


def taken_out(facts: Mapping[str, Any], document: Mapping[str, Any], named: Mapping[str, str | None]) -> tuple[list[str], list[str]]:
    """``(taken out as wrong, taken out otherwise)`` — the requirements the person's choice left with no case in the file."""
    cover = _coverage(facts, document, named)
    return cover["wrong"], cover["bare"]


def covered(facts: Mapping[str, Any]) -> bool:
    """Whether «every requirement has a case» may be said of a set the review left no gap in: nothing waits, nothing was left out before the plan, no number of the document and no place of a
    specification of OpenSpec was left behind."""
    return not ((facts.get("acceptance") or {}).get("awaiting") or facts.get("requirement_labels") or facts.get("openspec_unread") or (facts.get("unconfirmed") or {}).get("without_case") or (facts.get("scope") or {}).get("out_of_scope"))


def _several(codes: Sequence[str]) -> str:
    return ", ".join(codes[:SHOWN]) + (f" и ещё {len(codes) - SHOWN}" if len(codes) > SHOWN else "")


_PLAIN = {"CLOSING_INVALID": "запись о закрытии прогона не сходится, начните новый прогон", "NOT_ACCEPTED": "набор не принят ревью", "BASE_NOTES": "у ревью есть замечания к прежним кейсам",
          "SELF": "их проверяла та же сессия, что писала", "NO_CANARIES": "ревьюер не проверялся нарочно подложенными ошибками", "CANARY_MISMATCH": "проверка ревьюера подложенными ошибками сорвалась",
          "BASE_NO_CANARIES": "ревьюер прежних кейсов не проверялся нарочно подложенными ошибками", "BASE_CANARY_MISMATCH": "проверка ревьюера прежних кейсов подложенными ошибками сорвалась",
          "BASE_UNKNOWN": "как проверены прежние кейсы, неизвестно", "CHANGE_PART": "взяты не все требования изменения"}


def _places_listed(files: Mapping[str, Sequence[Mapping[str, Any]]]) -> str:
    """Where the places not read are: of each file its lines, the first of them with their words where the file is as the run read it."""
    said = []
    for path, rows in sorted(files.items()):
        worded = [row for row in rows if "words" in row][:3]
        rest = [row["line"] for row in rows[len(worded):]]
        parts = [f"строка {row['line']} «{row['words'].translate(_NO_MARKUP).replace('://', ':⁄⁄')}»" for row in worded]
        if rest:
            parts.append(f"{'ещё ' if worded else ''}{'строка' if len(rest) == 1 else 'строки'} {', '.join(map(str, rest[:10]))}" + (f" и ещё {len(rest) - 10}" if len(rest) > 10 else ""))
        said.append(f"{path} — {', '.join(parts)}")
    return "; ".join(said[:SHOWN]) + (f"; и ещё файлов: {len(said) - SHOWN}" if len(said) > SHOWN else "")


def words(reason: Mapping[str, Any]) -> str:
    """A reason in the words of the person.  ``codes`` — its requirements as the page names them, ``part`` — the ones of them a line of the document holds in part; without them (``status`` does not
    read the documents for their numbers) the report is named."""
    code, codes, part = reason["code"], list(reason.get("codes") or ()), list(reason.get("part") or ())
    if code in _PLAIN:
        return _PLAIN[code]
    if code == "FILE_CHANGED":
        many = len(reason["files"]) > 1
        return f"{'файлы' if many else 'файл'} {', '.join(reason['files'])} {'изменены' if many else 'изменён'} после записи"
    if code == "FILE_GONE":
        return f"{GONE[0].lower()}{GONE[1:]}: {gone_why(reason['gone'])}"
    if code == "UNREAD":
        return "не читается запись прогона" + (f" {reason['record']}" if reason.get("record") else "")
    if code == "NOT_WHOLE":
        left = int(reason.get("left") or 0)
        return f"принята только часть набора, {plural(left, 'не вошёл', 'не вошло', 'не вошло')} {left} {plural(left, 'кейс', 'кейса', 'кейсов')}" if left else "принята только часть набора"
    if code in ("CANARIES", "BASE_CANARIES"):
        who, caught, seeded = "ревьюер прежних кейсов" if code == "BASE_CANARIES" else "ревьюер", reason.get("caught"), reason.get("seeded")
        if not (isinstance(caught, int) and isinstance(seeded, int)):
            return f"{who} нашёл не все нарочно подложенные ошибки"
        return f"{who} {f'нашёл только {caught}' if caught else 'не нашёл ни одной'} из {seeded} нарочно подложенных ошибок"
    if code == "LABELS":
        return f"номеров в документе {reason['labels']}, а требований взято {reason['requirements']}"
    if code == "UNREAD_PLACES":
        return f"в файлах OpenSpec не прочитано мест, похожих на требование: {sum(map(len, reason['files'].values()))}, кейсов по ним нет ({_places_listed(reason['files'])})"
    if code == "UNREAD_UNKNOWN":
        return "непрочитанные места в файлах OpenSpec в этом прогоне не считались"
    if code == "TAKEN_OUT":
        said = [f"у {plural(len(codes), 'требования', 'требований', 'требований')} {_several(codes)} не осталось кейсов, вы сняли их как неверные"] if codes else []
        said += [f"часть {plural(len(part), 'требования', 'требований', 'требований')} {_several(part)} осталась без кейса, вы сняли его как неверный"] if part else []
        return "; ".join(said) or "есть требования, у которых вы сняли все кейсы как неверные (какие — в report.md)"
    if not codes:  # which of them are a part of a line only the page knows
        return "не у всех требований есть кейсы (каких нет — в report.md)"
    if code == "PART_CUT":
        return f"частично без кейса — {_several(codes)}"
    return f"без кейса {'осталось требование' if len(codes) == 1 else 'остались требования'} {_several(codes)}"


def said(found: Sequence[Mapping[str, Any]], canaries: Mapping[str, Any], every: bool = True, without: Collection[str] = (), nothing: bool = False, chooses: bool = False) -> tuple[str, str]:
    """``(head, why)`` of the line about the loading.  *every*: the words «every requirement has a case» may stand beside a set with no reason; *without* — the codes another line of the place names;
    *nothing*: the file for Zephyr holds no case, every one stays there as it was — the line says there is nothing to load, not that the cases may be loaded.  *chooses*: the section on Zephyr
    has no one way to load (``pult``): the head does not tell to load, a person who must not would read it first."""
    if holds := [reason for reason in found if reason["code"] in HOLDS]:
        if len(holds) == 1 and holds[0]["code"] == "FILE_GONE":
            return GONE, gone_why(holds[0]["gone"])
        return HOLD, "; ".join(words(reason) for reason in holds)
    if nothing:
        rest = "; ".join(dict.fromkeys(words(reason) for reason in found if reason["code"] not in without))
        return NOTHING, "все кейсы без изменений" + (f". Посмотрите всё же: {rest}" if rest else "")
    if found:
        return SET_LOOK if chooses else LOOK, "; ".join(dict.fromkeys(words(reason) for reason in found if reason["code"] not in without))
    return SET_READY if chooses else READY, f"ревьюер нашёл {canaries.get('caught')} из {canaries.get('seeded')} нарочно подложенных ошибок" + (", у каждого требования есть кейс" if every else "")
