"""Code hints on the light test design the generator writes into its own answer — never a stop.

A requirement may carry ``design`` (input parameters, valid and invalid classes, numeric bounds); a case may carry
``technique`` and ``design_refs`` (which class or bound it checks; for DT/PAIRWISE one reference per parameter is
the combination).  The hints say what the references do not cover.  They name only IDs, never case text, and stay
silent on a document that uses none of the fields, so an old answer keeps its assembly receipt bytes.

Further hints on vague expectations that work on any document: a refusal seen only as «failed», a refused write
without a state check, a write confirmed only by «no error».  They read the machine part of the steps, rewrite nothing.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import re
from collections import Counter
from typing import Any, Callable, Collection, Iterable, Mapping, Sequence

HINT_LIMIT = 50
HINT_BYTES = 4096
# the receipt caps the design hints and the expectation hints apart, so neither group pushes the other
# out; two groups with their remainder entries stay within HINT_LIMIT and HINT_BYTES.
GROUP_LIMIT = HINT_LIMIT // 2  # entries of a group, its remainder entry included
GROUP_BYTES = HINT_BYTES // 2
_EXPECTATION_CODES = frozenset({"TD_VAGUE_EXPECTATION", "TD_NEGATIVE_NO_STATE_CHECK", "TD_WEAK_SUCCESS"})
DETAIL_LIMIT = 200  # the assembly receipt schema bound; no allowed input may exceed it
PAIRS_PER_REQUIREMENT = 3
# Important hints first, so many pairs never push a missing negative case out of the capped list.
_SEVERITY = {"TD_NEGATIVE_MISSING": 0, "TD_VAGUE_EXPECTATION": 1, "TD_NEGATIVE_NO_STATE_CHECK": 2, "TD_BOUNDARY_MISSING": 3,
             "TD_BOUNDARY_UNDECLARED": 4, "TD_WEAK_SUCCESS": 5, "TD_REF_UNKNOWN": 6, "TD_PAIR_UNCOVERED": 7}
TECHNIQUES = ("EP", "BVA", "DT", "PAIRWISE", "OTHER")
# the Russian name of a technique in human projections; the machine field keeps the code
TECHNIQUE_NAMES = {"EP": "Классы эквивалентности", "BVA": "Граничные значения", "DT": "Таблица решений",
                   "PAIRWISE": "Попарное тестирование", "OTHER": "Другая техника"}


def technique_name(code: str) -> str:
    """The human name of a ``technique`` code (an unknown code as it is)."""
    return TECHNIQUE_NAMES.get(code, code)
# the word of a technique in the Labels of a Zephyr case: the name above in lower case, joined by hyphens (a label is split by a space and by a comma); OTHER is no technique
TECHNIQUE_LABELS = {code: TECHNIQUE_NAMES[code].lower().replace(" ", "-") for code in TECHNIQUES if code != "OTHER"}
_LABEL_WORDS = frozenset(word.casefold() for word in TECHNIQUE_LABELS.values())


def with_technique_label(labels: Sequence[str], technique: str | None) -> list[str]:
    """The labels of a case without a Key with the word of its technique: the word of today stands in the place of the word of the dictionary the labels held (the case came back in a CSV, the model
    named another technique), any other word of the dictionary goes — one technique to a case — and where there is none the word comes last.  No technique, or OTHER: the labels stay as they
    are, the word they hold too.  The other labels, a person's or the package's, are never touched."""
    word = TECHNIQUE_LABELS.get(technique or "")
    if not word:
        return list(labels)
    result, placed = [], False
    for label in labels:
        if label.casefold() not in _LABEL_WORDS:
            result.append(label)
        elif not placed:
            result.append(label if label.casefold() == word else word)
            placed = True
    return result if placed else [*result, word]


def with_requirement_labels(labels: Sequence[str], numbers: Sequence[str], known: Collection[str]) -> list[str]:
    """The labels of a case without a Key with the numbers of its requirements before the word of its technique: a label that reads as a number of the document (*known*) is one the
    package put earlier and goes for the numbers of today.  No number today: the labels stay as they are."""
    if not numbers:
        return list(labels)
    old = {number.casefold() for number in known}
    kept = [label for label in labels if label.casefold() not in old]
    at = next((index for index, label in enumerate(kept) if label.casefold() in _LABEL_WORDS), len(kept))
    return [*kept[:at], *numbers, *kept[at:]]


_COMBINING = {"DT", "PAIRWISE"}
_BOUND_SIDES = {"min": ("min", "below_min"), "max": ("max", "above_max")}
# A leading requirement ID or section number ("3.1", "O01.", "REQ-7") is not a bound.
_LEADING_ID = re.compile(r"^\s*(?:[A-Za-zА-Яа-я]{0,8}-?\d+(?:\.\d+)*\.?|\d+(?:\.\d+)+\.?)\s+")
_NUMBER = r"\d+(?:[.,]\d+)?"
_COMPARISON = re.compile(
    rf"(?:\bот\s+{_NUMBER}\s+до\s+{_NUMBER}"
    rf"|\bне\s+(?:более|менее|больше|меньше)\s+{_NUMBER}"
    rf"|\b(?:максимум|минимум)\s+{_NUMBER}"
    rf"|\bдо\s+{_NUMBER}\s+символ"
    rf"|(?:≤|≥|<=|>=|<|>)\s*{_NUMBER})",
    re.IGNORECASE,
)


def uses_test_design(document: Mapping[str, Any]) -> bool:
    return any("design" in requirement for requirement in document.get("requirements", [])) or any(
        "technique" in case for case in document.get("test_cases", []))


def _clip(text: str) -> str:
    """Deterministic cut to DETAIL_LIMIT: the head and a short digest of the whole text."""
    if len(text) <= DETAIL_LIMIT:
        return text
    return text[: DETAIL_LIMIT - 10] + "…" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:9]


def _hint(code: str, requirement_id: str, parameter: str | None, detail: str) -> dict[str, str]:
    return {"code": code, "requirement_id": requirement_id, **({"parameter": parameter} if parameter else {}), "detail": _clip(detail)}


def has_comparison(text: str) -> bool:
    lines = [_LEADING_ID.sub("", line, count=1) for line in str(text).splitlines()]
    return any(_COMPARISON.search(line) for line in lines)


def design_hints(document: Mapping[str, Any]) -> list[dict[str, str]]:
    """Every gap between the declared design and the cases' references, in requirement order."""
    if not uses_test_design(document):
        return []
    hints: list[dict[str, str]] = []
    cases = list(document.get("test_cases", []))
    for requirement in sorted(document.get("requirements", []), key=lambda item: item.get("display_order", 0)):
        requirement_id = requirement["requirement_id"]
        parameters = {parameter["id"]: parameter for parameter in (requirement.get("design") or {}).get("parameters", [])}
        own = [case for case in cases if requirement_id in case.get("requirement_ids", [])]
        refs = [(case, ref) for case in own for ref in case.get("design_refs", []) if ref.get("parameter") in parameters]
        for case in own:
            for ref in case.get("design_refs", []):
                parameter = parameters.get(ref.get("parameter"))
                known_elsewhere = any(ref.get("parameter") in {p["id"] for p in (other.get("design") or {}).get("parameters", [])}
                                      for other in document.get("requirements", []) if other["requirement_id"] in case.get("requirement_ids", []))
                if parameter is None:
                    if not known_elsewhere and case.get("requirement_ids", [None])[0] == requirement_id:
                        hints.append(_hint("TD_REF_UNKNOWN", requirement_id, ref.get("parameter"), f"{case['case_id']}:{ref.get('parameter')}"))
                    continue
                classes = {item["id"] for item in parameter["valid"] + parameter["invalid"]}
                bounds = parameter.get("bounds") or {}
                bad_class = "class" in ref and ref["class"] not in classes
                bad_bound = "bound" in ref and not any(ref["bound"] in sides and side in bounds for side, sides in _BOUND_SIDES.items())
                if bad_class or bad_bound:
                    hints.append(_hint("TD_REF_UNKNOWN", requirement_id, parameter["id"], f"{case['case_id']}:{ref.get('class') or ref.get('bound')}"))
        for parameter_id, parameter in parameters.items():
            covered = {ref.get("class") for _case, ref in refs if ref["parameter"] == parameter_id}
            for item in parameter["invalid"]:
                if item["id"] not in covered:
                    hints.append(_hint("TD_NEGATIVE_MISSING", requirement_id, parameter_id, item["id"]))
            bounds = parameter.get("bounds") or {}
            hit = {ref.get("bound") for _case, ref in refs if ref["parameter"] == parameter_id}
            for side, names in _BOUND_SIDES.items():
                if side in bounds:
                    for name in names:
                        if name not in hit:
                            hints.append(_hint("TD_BOUNDARY_MISSING", requirement_id, parameter_id, name))
        hints.extend(_pair_hints(requirement_id, parameters, own))
        if has_comparison(requirement.get("text", "")) and not any(parameter.get("bounds") for parameter in parameters.values()):
            hints.append(_hint("TD_BOUNDARY_UNDECLARED", requirement_id, None, "в тексте есть сравнение или диапазон, границ в design нет"))
    order = {requirement["requirement_id"]: index for index, requirement in enumerate(
        sorted(document.get("requirements", []), key=lambda item: item.get("display_order", 0)))}
    return sorted(hints, key=lambda hint: (_SEVERITY[hint["code"]], order.get(hint["requirement_id"], 0)))


def _pair_hints(requirement_id: str, parameters: Mapping[str, Mapping[str, Any]], cases: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    """Every pair of valid classes of two parameters must meet in some DT/PAIRWISE case (only with ≥ 3 parameters)."""
    factors = {parameter_id: [item["id"] for item in parameter["valid"]] for parameter_id, parameter in parameters.items() if parameter["valid"]}
    if len(factors) < 3:
        return []
    combinations = [{ref["parameter"]: ref.get("class") for ref in case.get("design_refs", []) if "class" in ref}
                    for case in cases if case.get("technique") in _COMBINING]
    missing = [f"{first}={a},{second}={b}"
               for (first, first_values), (second, second_values) in itertools.combinations(sorted(factors.items()), 2)
               for a, b in itertools.product(first_values, second_values)
               if not any(row.get(first) == a and row.get(second) == b for row in combinations)]
    hints = [_hint("TD_PAIR_UNCOVERED", requirement_id, None, detail) for detail in missing[:PAIRS_PER_REQUIREMENT]]
    if len(missing) > PAIRS_PER_REQUIREMENT:
        hints.append(_hint("TD_PAIR_UNCOVERED", requirement_id, None, f"и ещё {len(missing) - PAIRS_PER_REQUIREMENT} пар"))
    return hints


def capped(hints: list[dict[str, Any]], more: str = "TD_MORE", *, limit: int = HINT_LIMIT, byte_limit: int = HINT_BYTES,
           label: str = "") -> list[dict[str, Any]]:
    """At most ``limit`` entries and ``byte_limit`` of compact JSON; the rest is counted in one ``more`` entry."""
    kept: list[dict[str, Any]] = []
    suffix = f" ({label})" if label else ""
    reserve = len(f'{{"code":"{more}","detail":"и ещё 00000{suffix}"}}'.encode("utf-8")) + 2
    for hint in hints:
        candidate = kept + [hint]
        if len(candidate) > limit or len(json.dumps(candidate, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + reserve > byte_limit:
            break
        kept = candidate
    if len(kept) < len(hints):
        kept.append({"code": more, "detail": f"и ещё {len(hints) - len(kept)}{suffix}"})
    return kept


def capped_code_hints(hints: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The assembly receipt hints — design and expectation groups capped apart, the order kept."""
    if len(hints) <= HINT_LIMIT and len(json.dumps(hints, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) <= HINT_BYTES:
        return list(hints)
    groups = {"дизайн": [hint for hint in hints if hint["code"] not in _EXPECTATION_CODES],
              "ожидания": [hint for hint in hints if hint["code"] in _EXPECTATION_CODES]}
    kept: set[int] = set()
    remainders: list[dict[str, Any]] = []
    for label, rows in groups.items():  # GROUP_LIMIT entries per group: its hints and its one remainder entry
        own = {id(hint) for hint in rows}
        for hint in capped(rows, limit=GROUP_LIMIT - 1, byte_limit=GROUP_BYTES, label=label):
            if id(hint) in own:
                kept.add(id(hint))
            else:
                remainders.append(hint)
    return [hint for hint in hints if id(hint) in kept] + remainders


# --- vague expectations on any document -------------------------------------------------------

_OUTCOME_FLAG = re.compile(r"^(?:is_?)?(failed|failure|error|errored|success|succeeded|ok)$", re.IGNORECASE)
_FAILURE_FLAGS = {"failed", "failure", "error", "errored"}
_STATUS_NAMES = {"status", "statuscode", "status_code", "httpstatus", "http_status", "responsestatus", "response_status"}
_ERROR_NAME = re.compile(r"error|exception|violation|fault|reject|invalid", re.IGNORECASE)
_STATE_NAME = re.compile(r"added|delta|count|changed|created|deleted|removed|total|rows|unchanged|snapshot|before|after", re.IGNORECASE)
_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_METHOD_INPUTS = {"method", "httpmethod", "http_method", "verb"}
_WRITE_WORDS = {"create", "add", "new", "update", "edit", "save", "delete", "remove", "post", "put", "patch", "insert", "register", "submit", "book", "cancel"}
_READ_WORDS = {"open", "get", "read", "view", "show", "list", "find", "search", "count", "fetch", "load", "check", "verify"}
_WORD = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")
_EMPTY = ([], {}, "", 0, False, None)


def _actual_name(assertion: Mapping[str, Any]) -> str:
    actual = assertion.get("actual") or {}
    if actual.get("kind") == "http_status":
        return "status"
    return str(actual.get("name") or actual.get("output_id") or str(actual.get("pointer") or "").rsplit("/", 1)[-1])


def _literal(assertion: Mapping[str, Any]) -> Any:
    expected = assertion.get("expected") or {}
    return expected.get("value") if expected.get("kind") == "literal" else None


def _flag(assertion: Mapping[str, Any]) -> bool | None:
    """True when the assertion says «the step failed», False when «it succeeded», None when it is no outcome flag."""
    match = _OUTCOME_FLAG.match(_actual_name(assertion))
    value = _literal(assertion)
    if not match or assertion.get("operator") != "equals" or not isinstance(value, bool):
        return None
    return value == (match.group(1).lower() in _FAILURE_FLAGS)


def _is_status(assertion: Mapping[str, Any]) -> bool:
    return _actual_name(assertion).lower() in _STATUS_NAMES


def _error_status(assertion: Mapping[str, Any]) -> bool:
    value = _literal(assertion)
    return (_is_status(assertion) and assertion.get("operator") == "equals"
            and isinstance(value, int) and not isinstance(value, bool) and value >= 400)


def _status_range(assertion: Mapping[str, Any]) -> bool:
    value = _literal(assertion)
    return (_is_status(assertion) and assertion.get("operator") in {"greater_than", "greater_or_equal"}
            and isinstance(value, int) and not isinstance(value, bool) and value >= 399)


def _error_field(assertion: Mapping[str, Any]) -> bool:
    if not _ERROR_NAME.search(_actual_name(assertion)) or _flag(assertion) is not None:
        return False
    return assertion.get("operator") == "exists" or (assertion.get("operator") in {"equals", "contains", "matches", "length_equals"}
                                                     and _literal(assertion) not in _EMPTY)


def _assertions(step: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [assertion for expectation in step.get("expectations") or [] for assertion in expectation.get("assertions") or []]


def _writes(step: Mapping[str, Any], actions: Mapping[str, str]) -> bool:
    """A step changes data: an HTTP write method, a ``method`` input with one, else a write word in the capability action."""
    operation = step.get("operation") or {}
    if operation.get("kind") == "http":
        return str(operation.get("method", "")).upper() in _WRITE_METHODS
    for item in step.get("inputs") or []:
        source = item.get("source") or {}
        if str((item.get("target") or {}).get("name", "")).lower() in _METHOD_INPUTS and source.get("kind") == "literal":
            return str(source.get("value", "")).upper() in _WRITE_METHODS
    capability = str(operation.get("capability_id") or "")
    words = [word.lower() for word in _WORD.findall(actions.get(capability) or re.sub(r"^CAP-[A-Za-z0-9]+-", "", capability))]
    return bool(words) and words[0] not in _READ_WORDS and any(word in _WRITE_WORDS for word in words)


def _rejected(step: Mapping[str, Any]) -> bool:
    return any(_flag(assertion) is True or _error_status(assertion) or _status_range(assertion) or _error_field(assertion)
               for assertion in _assertions(step))


def _generic(assertion: Mapping[str, Any]) -> bool:
    """Says only «it worked»: an outcome flag, a status, existence, or a number above zero."""
    value = _literal(assertion)
    return (_flag(assertion) is not None or _is_status(assertion) or assertion.get("operator") in {"exists", "not_exists"}
            or (assertion.get("operator") in {"greater_than", "greater_or_equal"} and isinstance(value, (int, float)) and value <= 0))


def _state_checked(step: Mapping[str, Any]) -> bool:
    return any((assertion.get("expected") or {}).get("kind") == "step_output"
               or (_STATE_NAME.search(_actual_name(assertion)) and not _ERROR_NAME.search(_actual_name(assertion))
                   and _flag(assertion) is None and not _is_status(assertion))
               for assertion in _assertions(step))


def _automated(step: Mapping[str, Any]) -> bool:
    return not step.get("manual_only") and bool(step.get("operation"))


def _shown(assertion: Mapping[str, Any]) -> str:
    value = _literal(assertion)
    if _status_range(assertion):
        return f"{_actual_name(assertion)}{'>=' if assertion.get('operator') == 'greater_or_equal' else '>'}{value}"
    return f"{_actual_name(assertion)}={json.dumps(value, ensure_ascii=False)}"


def _case_hint(code: str, case: Mapping[str, Any], step: Mapping[str, Any], detail: str) -> dict[str, str]:
    return {"code": code, "case_id": case["case_id"], "step_id": step["step_id"], "detail": _clip(detail)}


def expectation_hints(document: Mapping[str, Any]) -> list[dict[str, str]]:
    """A refusal without a concrete observation, a refused write without a state check, a write confirmed only by «no error».

    Reads only the machine part of the steps and names IDs and result names, never case text; silent on manual steps.
    """
    actions = {str(item.get("capability_id")): str(item.get("action") or "") for item in document.get("operation_capabilities") or []}
    hints: list[dict[str, str]] = []
    for case in document.get("test_cases") or []:
        steps = [step for step in case.get("steps") or [] if _automated(step)]
        for index, step in enumerate(steps):
            assertions = _assertions(step)
            vague = [assertion for assertion in assertions if _flag(assertion) is True or _status_range(assertion)]
            concrete = any(_error_status(assertion) or (_error_field(assertion) and assertion.get("operator") != "exists")
                           or (assertion.get("actual") or {}).get("kind") == "http_body" for assertion in assertions)
            if vague and not concrete:
                hints.append(_case_hint("TD_VAGUE_EXPECTATION", case, step, "только " + ", ".join(_shown(assertion) for assertion in vague)))
            if _writes(step, actions) and _rejected(step) and not _state_checked(step) and not any(
                    not _writes(later, actions) and _assertions(later) for later in steps[index + 1:]):
                hints.append(_case_hint("TD_NEGATIVE_NO_STATE_CHECK", case, step, "после отказа нет сверки сохранённых данных"))
        successes = [index for index, step in enumerate(steps) if _writes(step, actions) and not _rejected(step) and _assertions(step)]
        if successes:
            index = successes[-1]
            step = steps[index]
            if all(_generic(assertion) for assertion in _assertions(step)) and not any(
                    not _writes(later, actions) and any(not _generic(assertion) for assertion in _assertions(later)) for later in steps[index + 1:]):
                names = sorted({_actual_name(assertion) for assertion in _assertions(step)})
                hints.append(_case_hint("TD_WEAK_SUCCESS", case, step, "только " + ", ".join(names)))
    return hints


def code_hints(document: Mapping[str, Any]) -> list[dict[str, str]]:
    """The hints in one order of importance (a stable sort keeps requirement and case order)."""
    return sorted(design_hints(document) + expectation_hints(document), key=lambda hint: _SEVERITY[hint["code"]])


def technique_counts(document: Mapping[str, Any]) -> dict[str, int]:
    counts = Counter(case.get("technique", "none") for case in document.get("test_cases", []))
    return {name: counts.get(name, 0) for name in (*TECHNIQUES, "none")}


# The quality pass of a batch (the state nobody checks and the human text): the code names the cases of a batch whose human text a
# tester would mark «no», offered at ``submit --dry-run`` of the batch — never a refusal: the agent asks the generator once, for every entry together,
# before the batch is written; the one repeat of the stage stays.  Three rules, each over its own threshold (``QUALITY_SHARE`` of the cases and
# ``QUALITY_MIN`` cases; two weak runs 61 % and 36 % on the first, every accepted run of ours ≤ 18 %):
#   S  — a refused write whose expectation claims the state (nothing created, saved, changed) and no step checks it (our runs: 62 % of the cases named were
#        blocked by the review on the state, 35 of 35 in one run; the bare hint 20 %);
#   R2 — «не сохранён» in the expectation of the refusal, and no visible sign of it (a number, «прежн», a search…): a machine check does not put it out,
#        the tester reads the text (5 of 5 cases of the readers' «no», 0 of 27 of the «yes»);
#   R1 — a vague expectation: «успешно», «корректно», «ошибка поля» without the field, «данные изменены» without values (7 of 25, 0 of 47).
# The cases of an import that carry a Zephyr Key are the human's — their text and steps are not the generator's to change — and are counted neither
# among the named nor among the cases of the batch.  The rules are fitted on one project (Haiku): of 38 batches of our runs 2
# are over a threshold (Sonnet 0 of 18).
_STATE_CLAIM = re.compile(r"не\s+(?:был[аио]?\s+)?(?:созда|сохран|измен|добав|появ|запис|удал)|остал\w{0,40}\s+(?:прежн|без\s+измен)|не\s+меня"
                         r"|(?:создани|сохранени|изменени|добавлени|удалени)\w{0,6}[^.;:\n]{0,40}?\s+не\s+(?:выполнен|произош|прошл|состоял)", re.IGNORECASE)
_VISIBLE = re.compile(r"\d|прежн|по-прежнему|числ|количеств|запис\w{0,40} (?:нет|не)|не найден|пуст|в списке|в карточке|в базе нет|ровно", re.IGNORECASE)
_VAGUE = re.compile(r"(?<!не)успешн|(?<!не)корректн|ошибк\w{0,40} пол[яе](?=\s*(?:[;.,]|$))|данные изменен\w*(?=\s*(?:[;.,]|$))", re.IGNORECASE)
QUALITY_SHARE, QUALITY_MIN = 0.25, 5
# C — the data are shared and a case leaves the records it created (a set of 136 was rejected whole for 61 of them); the thresholds are those above.
# Q — an expectation quotes a text, or names a code without quotes, taken from the code (the quotes: 94 of 11 901 cases of our runs, 59 % right).  Not under the thresholds above: one case is enough,
#     the tester reads the document and not the code.
_QUOTE = re.compile(r'«([^«»\n]*)»|“([^“”\n]*)”|„([^„“”\n]*)[“”]|"([^"\n]*)"')
# a code written without quotes — capitals with parts joined by «-» or «_», or with digits; a standard or an ID of a case or a requirement is none
_CODE_WORD = re.compile(r"(?<![\w{<./-])(?:[A-Z]{2}[A-Z0-9]*(?:[-_][A-Z0-9]+)+|[A-Z]{2,}[0-9][A-Z0-9]*)(?![\w}>/-])")
_NO_PROJECT_CODE = re.compile(r"(?:UTF|ISO|RFC|SHA|MD|HTTP|TC|REQ|SREQ|CREQ|FR|NFR|UC)[-_]?[0-9]")
_CODE_TAKEN = re.compile(r"сейчас|из\s+кода|по\s+исходн\w{0,4}\s+код|в\s+(?:этом|данном)\s+компоненте|currently|characteri[sz]"
                         r"|(?:текущ|current)\w{0,6}\s+(?:\w{1,20}\s+){0,2}?(?:компонент|реализац|верси|поведени|сообщени|текст|код|component|implementation|behaviou?r|message|text|version)", re.IGNORECASE)
_QUALITY_ONCE = ("; попроси генератора один раз по всем записям `quality` сразу (тот же запрос стадии, его прежний ответ и все записи), положи новый "
                 "ответ в слот, повтори --dry-run, затем submit; без прохода — сразу submit")
QUALITY_FIX = "в этих кейсах ожидание обещает, что запись не создана или не изменилась, а шага проверки нет: допиши после отказа шаг чтения (GET по id из ответа, список или поиск по уникальному значению из данных кейса); обещание не убирай и не переписывай другими словами; если у операции такого чтения нет, оставь обещание и оформи проверку как ручную (`manual_only` с причиной)" + _QUALITY_ONCE
QUALITY_HUMAN = ("Код нашёл кейсы, где ожидание обещает «запись не создана» или «не изменилась», а шага, который это проверяет, нет: {found} из {cases} "
                 "кейсов пачки. Агент один раз попросит генератор дописать проверку до ревью.")
QUALITY_FIX_R2 = "в этих кейсах ожидание говорит «не сохранён» или «не изменилось», но не называет, по чему это видно: допиши в ожидание число записей, повторное открытие или поиск, либо шаг чтения (GET по id или поиск по уникальному значению из данных кейса); обещание не убирай и не переписывай другими словами; если признака нет, оставь обещание и оформи проверку как ручную (`manual_only` с причиной)" + _QUALITY_ONCE
QUALITY_HUMAN_R2 = ("Код нашёл кейсы, где ожидание говорит «не сохранён» или «не изменилось», но не называет, по чему это видно (число записей, повторное "
                    "открытие, поиск): {found} из {cases} кейсов пачки. Агент один раз попросит генератор дописать признак до ревью.")
QUALITY_FIX_R1 = "в этих кейсах ожидание расплывчатое: назови поле, значение или код ответа вместо «успешно», «корректно», «ошибка поля»" + _QUALITY_ONCE
QUALITY_HUMAN_R1 = ("Код нашёл кейсы с расплывчатым ожиданием («успешно», «корректно», «ошибка поля» без названия поля, «данные изменены» без значений): "
                    "{found} из {cases} кейсов пачки. Агент один раз попросит генератор уточнить их до ревью.")
QUALITY_FIX_Q = ("в этих кейсах ожидание цитирует текст или называет обозначение (поле `text`), которое код нашёл только в коде проекта: если его нет ни в документе, ни в данных "
                 "кейса, напиши наблюдаемый результат без цитаты и без этого обозначения; остальное не меняй" + _QUALITY_ONCE)
QUALITY_HUMAN_Q = ("Код нашёл в {found} из {cases} кейсов пачки текст в кавычках или обозначение вроде USER_NOT_FOUND, которых нет в документах: они есть только в коде. "
                   "Агент один раз попросит генератора заменить их тем, что говорит документ.")
QUALITY_FIX_C = ("данные стенда общие, а эти кейсы создают записи и не убирают их: допиши в конец шаг «Уборка: …» — удаление созданного запросами самой системы по id из ответов (SQL не пиши) и проверку, что записи нет; "
                 "чего по правилу о чужих записях удалять нельзя, назови в этом шаге словами (что остаётся и почему); остальное не меняй" + _QUALITY_ONCE)
QUALITY_HUMAN_C = ("Код нашёл кейсы, которые создают записи в общей среде и не убирают их: {found} из {cases} кейсов пачки. "
                   "Агент один раз попросит генератора дописать уборку до ревью.")
QUALITY_FIX_SIZE = ("набор не вместится в ревью: вход с ролью и ответом по расчёту {bytes} Б при пределе {limit} Б. Сведи кейсы, которые различаются только значениями одного параметра, "
                    "в `param_group` (в виде ревью группа показана один раз); кейсы и проверки не выбрасывай и не объединяй; сводить нечего — оставь ответ как есть" + _QUALITY_ONCE
                    + ". Строку `human` этой записи скажи человеку дословно")
QUALITY_HUMAN_SIZE = ("Ревью этого набора по расчёту не вместится в окно модели: вход ревью с ответом — около {bytes} КБ, помещается {limit} КБ. Агент один раз попросит генератор "
                      "свести кейсы одного вида в группы. Если и тогда не вместится, эти кейсы без ревью не выйдут: скажите агенту закрыть этот прогон и начать заново по разделам документа.")


def size_entry(total: int, limit: int) -> dict[str, Any]:
    """The entry of ``quality`` of a set whose review is over the window (``review_fit``): *total* bytes of the review, *limit* that fit."""
    return {"rule": "W", "code": "REVIEW_OVER_WINDOW", "bytes": total, "limit_bytes": limit,
            "fix": QUALITY_FIX_SIZE.format(bytes=total, limit=limit), "human": QUALITY_HUMAN_SIZE.format(bytes=-(-total // 1000), limit=limit // 1000)}


def _expectation_texts(step: Mapping[str, Any]) -> list[str]:
    return [str(expectation.get("text") or "") for expectation in step.get("expectations") or []]


def _unseen_state(case: Mapping[str, Any]) -> str | None:
    """R2: the id of the last step, when its expectation claims the state of a refusal and no expectation of it names a visible sign."""
    steps = case.get("steps") or []
    texts = _expectation_texts(steps[-1]) if steps else []
    claims = any(_STATE_CLAIM.search(text) and re.search(r"ошибк|форм|отказ", text, re.IGNORECASE) for text in texts)
    return steps[-1].get("step_id") if claims and not any(_VISIBLE.search(_STATE_CLAIM.sub("", text)) for text in texts) else None


def _vague_text(case: Mapping[str, Any]) -> str | None:
    """R1: the id of the first step whose expectation is vague."""
    return next((step.get("step_id") for step in case.get("steps") or [] if any(_VAGUE.search(text) for text in _expectation_texts(step))), None)


def _plain(text: str) -> str:
    return " ".join(text.lower().replace("ё", "е").split())


def _strings(value: Any, skip: tuple[str, ...]) -> Iterable[str]:
    """Every text under *value*, the keys of *skip* left out."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (Mapping, list)):
        for key, item in value.items() if isinstance(value, Mapping) else enumerate(value):
            if key not in skip:
                yield from _strings(item, skip)


def _quotes(text: str) -> Iterable[tuple[str, str]]:
    """``(quote, its plain form)`` of the quoted texts of two words or more — a file name, a code or a key is one word; no address, no placeholder of a value."""
    for match in _QUOTE.finditer(text):
        quote = next(group for group in match.groups() if group is not None).strip()
        plain = _plain(quote)
        if len(quote) <= 120 and " " in plain and re.search(r"[a-zа-я]{3}", plain) and not re.search(r"[<{]|метк", plain) and not plain.startswith(("/", "http")):
            yield quote, plain


def _codes(text: str) -> Iterable[str]:
    """The codes *text* names without quotes (or in quotes of one word, which ``_quotes`` leaves)."""
    return (code for code in _CODE_WORD.findall(text) if not _NO_PROJECT_CODE.match(code))


def quoted_from_code(fragment: Mapping[str, Any], sources: Callable[[], tuple[str, str] | None]) -> dict[str, Any] | None:
    """The entry Q of ``quality``: quotes and codes of expectations that no document has, the case does not give and the code of the context has word for word (a code —
    in its own letters, a quote — whatever the case of letters).  *sources* (``model_inputs.quote_sources``) is read only when there is something to look up; a case that
    says itself its text is the current one of the code is left as it is."""
    cases = [case for case in fragment.get("test_cases") or []]
    asked: dict[tuple[Any, Any, str], tuple[str, str]] = {}  # the plain form, and the code as written (empty for a quote)
    for case in cases:
        if any(_CODE_TAKEN.search(text) for text in _strings(case, ("inputs", "test_data"))):
            continue
        own = _plain(" ".join(_strings(case, ("expectations", "title", "objective"))))
        asked.update(((case.get("case_id"), step.get("step_id"), said), (plain, code)) for step in case.get("steps") or [] for text in _expectation_texts(step)
                     for said, plain, code in [*((quote, plain, "") for quote, plain in _quotes(text)), *((code, _plain(code), code) for code in _codes(text))]
                     if plain not in own)
    if not asked or (read := sources()) is None:
        return None
    documents, plain_code = (_plain(part) for part in read)
    rows = [{"case_id": case_id, "step_id": step_id, "text": said} for (case_id, step_id, said), (plain, code) in asked.items()
            if plain not in documents and (code in read[1] if code else plain in plain_code)]
    if not rows:
        return None
    return {"rule": "Q", "code": "TEXT_FROM_CODE", "cases": rows, "fix": QUALITY_FIX_Q, "human": QUALITY_HUMAN_Q.format(found=len({row["case_id"] for row in rows}), cases=len(cases))}


def _resource(operation: Any) -> tuple[str, str]:
    """``(method, path)`` of an HTTP operation, every part of the path in braces as ``{}``; empty for any other."""
    if not isinstance(operation, Mapping) or operation.get("kind") != "http":
        return "", ""
    return str(operation.get("method", "")).upper(), re.sub(r"\{[^{}]*\}", "{}", str(operation.get("path") or "")).rstrip("/")


def _accepted(step: Mapping[str, Any]) -> bool:
    codes = [value for assertion in _assertions(step) if _is_status(assertion) and assertion.get("operator") == "equals" and isinstance(value := _literal(assertion), int)]
    return not codes or all(200 <= code < 300 for code in codes)


def of_the_model(fragment: Mapping[str, Any], own: Collection[str]) -> Mapping[str, Any]:
    """The fragment without the cases of the person's CSV (*own*, ``model_records.own_cases``): the advice on quality is for what the model wrote."""
    return fragment if not own else {**fragment, "test_cases": [case for case in fragment.get("test_cases") or [] if not (isinstance(case, Mapping) and case.get("case_id") in own)]}


def left_behind(fragment: Mapping[str, Any]) -> dict[str, Any] | None:
    """The entry C of ``quality``, for data that are shared (``stand.shared_data``): cases that POST more records of a resource than they DELETE, where the batch
    knows a DELETE of that resource (a record the system has no delete for stays without words) and the case says nothing of «Уборка»."""
    cases = [case for case in fragment.get("test_cases") or []]
    deletable = {path.removesuffix("/{}") for case in cases for step in case.get("steps") or [] for method, path in [_resource(step.get("operation"))] if method == "DELETE"}
    rows = []
    for case in cases:
        if any("уборк" in text.lower() for text in _strings(case, ())):  # the step, or the words that say what is left and why
            continue
        balance: Counter[str] = Counter()
        made: dict[str, Any] = {}
        for step in [*(case.get("setup") or []), *(case.get("steps") or [])]:
            method, path = _resource(step.get("operation"))
            if method == "POST" and path in deletable and _accepted(step):
                balance[path] += 1
                made[path] = step.get("step_id")
            elif method == "DELETE":
                balance[path.removesuffix("/{}")] -= 1
        if left := [made[path] for path, count in balance.items() if count > 0]:
            rows.append({"case_id": case.get("case_id"), "step_id": left[0]})
    if len(rows) < max(QUALITY_MIN, QUALITY_SHARE * len(cases)):
        return None
    return {"rule": "C", "code": "SHARED_RECORDS_LEFT", "cases": rows, "fix": QUALITY_FIX_C, "human": QUALITY_HUMAN_C.format(found=len(rows), cases=len(cases))}


def quality_pass(fragment: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    """``quality`` of a batch: one entry for each rule (S, R2, R1) that names at least ``QUALITY_MIN`` cases and ``QUALITY_SHARE`` of the cases of the batch
    (the caller leaves the cases of the person's CSV out: ``model_records.own_cases``), with its cases, its ``fix`` and its ``human`` line; None when no rule is over."""
    cases = [case for case in fragment.get("test_cases") or []]
    steps = {(case.get("case_id"), step.get("step_id")): step for case in cases for step in case.get("steps") or []}
    unchecked = [hint for hint in expectation_hints({**fragment, "test_cases": cases}) if hint["code"] == "TD_NEGATIVE_NO_STATE_CHECK" and any(
        _STATE_CLAIM.search(text) for text in _expectation_texts(steps[(hint["case_id"], hint["step_id"])]))]
    named = [("S", "TD_NEGATIVE_NO_STATE_CHECK", QUALITY_FIX, QUALITY_HUMAN, [(hint["case_id"], hint["step_id"]) for hint in unchecked]),
             ("R2", "TEXT_STATE_NOT_VISIBLE", QUALITY_FIX_R2, QUALITY_HUMAN_R2, [(case["case_id"], step) for case in cases  # a case S names is told once: R2 is what S leaves
                                                                                if case["case_id"] not in {hint["case_id"] for hint in unchecked} and (step := _unseen_state(case))]),
             ("R1", "TEXT_VAGUE_EXPECTATION", QUALITY_FIX_R1, QUALITY_HUMAN_R1, [(case["case_id"], step) for case in cases if (step := _vague_text(case))])]
    found = [{"rule": rule, "code": code, "cases": [{"case_id": case_id, "step_id": step} for case_id, step in rows], "fix": fix,
              "human": human.format(found=len({case_id for case_id, _step in rows}), cases=len(cases))}
             for rule, code, fix, human, rows in named if len({case_id for case_id, _step in rows}) >= max(QUALITY_MIN, QUALITY_SHARE * len(cases))]
    return found or None
