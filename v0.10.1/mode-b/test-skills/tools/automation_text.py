"""The answer of ``tc-to-autotest`` as the reviewer reads it: the code of each file as a file of its own, byte for byte (its sha256 is the
``content_digest``); the symbols and the relations as tables of whole ids, the other fields as JSON; nothing dropped, no id shortened.  A part with
a row the tables do not hold stays JSON; an answer whose files would get one name stays whole (None).  Pure."""
from __future__ import annotations

import hashlib
import json
import re
from functools import partial
from pathlib import Path
from typing import Any, Collection, Mapping, Sequence

from tools import review_view

_ID = re.compile(r"[^\s|=#]+\Z")  # an id a table line can hold
_LOCATORS = {"java_class_method": ("class_fqn", "method_name"), "python_module_function": ("function_name",), "python_class_method": ("qualified_class_name", "method_name")}
_ROW = {"operation": {"kind", "case_id", "step_id", "file_id", "symbol_id"}, "setup": {"kind", "case_id", "setup_id", "file_id", "symbol_id"}, "assertion": {"kind", "case_id", "step_id", "file_id", "symbol_id", "expectation_id", "assertion_id"}}
_json = partial(json.dumps, ensure_ascii=False, separators=(",", ":"))
# W4.2, readability of a Java test (a hint of the code for the reviewer, never a refusal): the rules of the role the text shows
_JAVA_TEST = re.compile(r"@\s*(?:org\s*\.\s*junit\s*\.\s*jupiter\s*\.\s*(?:api|params)\s*\.\s*)?(?:Test|ParameterizedTest)\b")
_NOW = re.compile(r"\bLocalDate\s*\.\s*now\s*\(")
_FIND_ALL_STREAM = re.compile(r"\bfindAll\s*\(\s*\)\s*\.\s*stream\s*\(")
_LITERAL = re.compile(r'"[^"\n]*"')  # a string of the masked text: its quotes kept, its content blank
_UNIFORM = re.compile(r"(.)\1{49,}")
_TYPE_HEAD = re.compile(r"\b(?:class|interface|enum|record)\b")  # the head of a type: its annotations may have «)», it is no method  # one character 50 times or more: one comparison per character, linear


def _symbols(rows: list[Any]) -> str | None:
    lines = []
    for row in rows:
        locator, names = row["locator"], _LOCATORS.get(row["locator"].get("kind"))
        ids = [row["symbol_id"], row["file_id"], locator["kind"], *(locator[name] for name in names or ())]
        if names is None or set(row) != {"file_id", "symbol_id", "locator"} or set(locator) != {"kind", *names} or not all(_ID.match(item) for item in ids):
            return None
        lines.append(" ".join(ids[:3]) + " " + "#".join(ids[3:]))
    return "\n".join(lines)


def _key(row: Mapping[str, Any]) -> tuple[str, str, str]:
    return row["case_id"], row.get("step_id") or row["setup_id"], row.get("assertion_id", "")


def _relations(rows: list[Any], facts: Mapping[tuple[str, str, str], str]) -> str | None:
    """``SYMBOL FILE TC STEP | operation`` for the consecutive rows of a symbol, a case and a step, then ``  EXP`` and ``    ASSERT actual operator expected`` for its assertions
    (the operation and the check as the document has them — *facts*; ``operation`` and none without); the order is the rows'.  An operation row after another row of its head stays JSON."""
    lines: list[str] = []
    head = expectation = None
    for row in rows:
        if set(row) != _ROW.get(row["kind"]) or not all(_ID.match(item) for key, item in row.items() if key != "kind"):
            return None
        new = " ".join(row[name] for name in ("symbol_id", "file_id", "case_id", "setup_id" if row["kind"] == "setup" else "step_id"))
        if new != head:
            head, expectation = new, None
            lines.append(new)
        elif row["kind"] in ("operation", "setup"):
            return None
        if row["kind"] == "setup":  # canonical 1.2.0: the setup helper of a case — it checks nothing
            lines[-1] += " | setup"
        elif row["kind"] == "operation":
            lines[-1] += " | " + facts.get(_key(row), "operation")
        else:
            if row["expectation_id"] != expectation:
                expectation = row["expectation_id"]
                lines.append(f"  {expectation}")
            lines.append(f"    {row['assertion_id']} {facts.get(_key(row), '')}".rstrip())
    return "\n".join(lines)


LEFT_LEGEND = ("остальные файлы первое ревью читало, с тех пор не менялись; в `reviewed_files` назови и их, в `reviewed_symbol_pairs` — все пары таблицы «символы». "
               "Ниже связи и кейсы, которые изменились или названы первым ревью; к остальным у него блокирующих замечаний нет")
PART_BYTES, PART_LINES = 60_000, 1_800  # a part of the view of the cases: an agent's read is cut near 25 thousand tokens (about 65 KB of this text) and at 2 000 lines


def _view_parts(stem: str, text: str) -> list[tuple[str, str, bytes]]:
    """The view of the cases in files of at most PART_BYTES and PART_LINES: the head (requirements, capabilities, boundaries) comes first — in as many parts as it needs,
    cut between its items — and a case is never cut.  A part starts with a line that says where it is, where the assertions are and where the legend is; the bodies, joined by a line break, are the view."""
    groups: list[list[str]] = [[]]
    size = lines = 0
    head, *cases = re.split(r"\n(?=### TC-)", text)
    items = [piece for item in re.split(r"\n(?=## |- )", head) for piece in ([item] if len(item.encode("utf-8")) < PART_BYTES - 400 else item.split("\n"))]
    for block in [*items, *cases]:  # the head by its sections and items (an item longer than a part by lines; a line is never cut), a case whole
        weight, height = len(block.encode("utf-8")) + 1, block.count("\n") + 1
        if groups[-1] and (size + weight > PART_BYTES - 400 or lines + height > PART_LINES - 1):  # 400: room of the first line
            groups.append([])
            size = lines = 0
        groups[-1].append(block)
        size, lines = size + weight, lines + height
    parts = []
    for number, group in enumerate(groups, 1):
        cases = [found[1] for block in group if (found := re.match(r"### (TC-\S+)", block))]
        note = (f"часть {number} из {len(groups)}, " + (f"кейсы {cases[0]} … {cases[-1]}" if cases else "голова вида без кейсов")
                + f"; утверждения (ASSERT) — в {stem}.tables.txt рядом с символом; легенда записи — в части 1")
        parts.append((f"{stem}.autotest-review{f'.{number}' if len(groups) > 1 else ''}.md", "вид кейсов", (note + "\n" + "\n".join(group)).encode("utf-8")))
    return parts


def _methods(masked: str) -> list[tuple[int, int, bool]]:
    """``(start, end, is a test)`` of each method body of masked Java: a ``{`` outside a method whose head (since the last ``{``, ``}`` or ``;``)
    has a ``)`` and is no head of a type (``@SpringBootTest(…) class T {``); a lambda or a block inside a method stays the method's.  One pass over the braces."""
    methods: list[tuple[int, int, bool]] = []
    depth, head, opened = 0, 0, None
    for match in re.finditer(r"[{};]", masked):
        char = match.group()
        if char == "{":
            if opened is None and ")" in masked[head:match.start()] and not _TYPE_HEAD.search(masked, head, match.start()):
                opened = (match.start(), depth, _JAVA_TEST.search(masked, head, match.start()) is not None)
            depth += 1
        elif char == "}":
            depth -= 1
            if opened is not None and depth == opened[1]:
                methods.append((opened[0], match.end(), opened[2]))
                opened = None
        if opened is None:
            head = match.end()
    return methods


def readability_hints(files: list[Mapping[str, Any]]) -> list[str]:
    """The lines of ``## подсказки кода (читаемость)`` for the Java files of the answer (W4.2): ``LocalDate.now()`` in a helper or twice in
    one test, ``findAll().stream()``, a literal of one character 50 times; none without a finding (the tables keep their bytes)."""
    from tools.java_text import mask_java_noncode

    lines: list[str] = []
    for row in files:
        if not str(row["path"]).endswith(".java"):
            continue
        name, text = Path(row["path"]).name, row["content"]
        masked = mask_java_noncode(text, keep_quotes=True)
        line = lambda position: masked.count("\n", 0, position) + 1  # noqa: E731
        methods = _methods(masked)
        for start, end, test in methods:
            calls = [match.start() for match in _NOW.finditer(masked, start, end)]
            if calls and not test:
                lines.append(f"- LocalDate.now() в помощнике {name}:{line(calls[0])} — дата одна на тест: LocalDate today = LocalDate.now() в начале теста, помощнику — параметром")
            elif len(calls) > 1:
                lines.append(f"- LocalDate.now() {len(calls)} раза в тесте {name}:{line(calls[0])} — одна дата на тест")
        lines += [f"- findAll().stream() в {name}:{line(match.start())} — findById" for match in _FIND_ALL_STREAM.finditer(masked)]
        for literal in _LITERAL.finditer(masked):
            run = _UNIFORM.search(text, literal.start() + 1, literal.end() - 1)
            if run is not None:
                lines.append(f"- литерал из {len(run.group())} одинаковых символов в {name}:{line(literal.start())} — "
                             f'"{run.group(1)}".repeat({len(run.group())}) (Java 11+) или константа')
    return lines


_TYPE_NAME = re.compile(r"\b(?:class|interface|enum|record)\s+([A-Za-z_$][\w$]*)")  # Java: every type of the file, an inner one too
_DEF_NAME = re.compile(r"^[^\S\n]*(?:async\s+)?(?:def|class)\s+([A-Za-z_]\w*)", re.M)
_ALWAYS = ("conftest.py",)  # a file a test reads without being told to: whole, changed or not
_SHARED = ("conftest.py", "__init__.py")  # a change of one is a change of every test that sits by it: the whole view


def _names(row: Mapping[str, Any]) -> set[str]:
    """What another file calls this one by: the name of the file and the types (Java) or the functions and classes (Python) it declares."""
    path = Path(str(row["path"]))
    return {path.stem, *(_TYPE_NAME if path.suffix == ".java" else _DEF_NAME).findall(str(row["content"]))}


_IDENTIFIER = re.compile(r"[\w$]+")


def _named_in(names: set[str], text: str) -> bool:
    """Whether the text names one of *names* as a whole word.  A name made of the signs of a word is a word of the text when the text has it as one whole run of such signs: the runs are cut once,
    not the whole text searched for every name (thousands of names of one file times the text of another were n squared); any other name (a file stem with a dash) is searched for."""
    words = None
    for name in names:
        if _IDENTIFIER.fullmatch(name):
            words = set(_IDENTIFIER.findall(text)) if words is None else words
            if name in words:
                return True
        elif re.search(rf"(?<![\w$]){re.escape(name)}(?![\w$])", text):
            return True
    return False


def _names_by(file: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    """The *other* file's text names something *file* declares and *other* does not declare itself (a nested ``Resp`` each class of a module carries is no reference)."""
    return _named_in(_names(file) - _names(other), str(other["content"]))


def _named_by_review(review: Any, document: Mapping[str, Any], files: set[str], symbol_file: Mapping[str, str], rows: Sequence[Mapping[str, Any]]) -> set[str] | None:
    """The cases the BLOCKING findings and the corrections of the first review name: by a case, a step, an expectation, an assertion or a setup (``related_ids``) — that case; by a symbol — the
    cases that point to it and every case of its file; by a file — every case of it.  None where one of them names no case, no symbol and no file, or there is none: the reader then sees it all."""
    try:
        found = review["artifacts"]["autotest_review"]
        entries = [row["related_ids"] for row in found["findings"] if row["severity"] == "BLOCKING"] + [row["related_ids"] for row in found["corrections"]]
    except (KeyError, TypeError):
        return None
    case_of = {}
    for case in document["test_cases"]:
        case_of[case["case_id"]] = case["case_id"]
        case_of.update({item["setup_id"]: case["case_id"] for item in case.get("setup", [])})
        for step in case["steps"]:
            case_of[step["step_id"]] = case["case_id"]
            for expectation in step["expectations"]:
                case_of[expectation["expectation_id"]] = case["case_id"]
                case_of.update({assertion["assertion_id"]: case["case_id"] for assertion in expectation["assertions"]})
    by_symbol: dict[str, set[str]] = {}
    by_file: dict[str, set[str]] = {}
    for row in rows:
        by_symbol.setdefault(row["symbol_id"], set()).add(row["case_id"])
        if row["kind"] != "setup":
            by_file.setdefault(row["file_id"], set()).add(row["case_id"])
    cases: set[str] = set()
    for ids in entries:
        named_cases, named_files = {case_of[item] for item in ids if item in case_of}, {item for item in ids if item in files}
        symbols = [item for item in ids if item in symbol_file]
        if not named_cases and not named_files and not symbols:
            return None
        cases |= named_cases | {case for symbol in symbols for case in by_symbol.get(symbol, ())}
        cases |= {case for file in named_files | {symbol_file[symbol] for symbol in symbols} for case in by_file.get(file, ())}
    return cases


def _file_names(stem: str, files: Sequence[Mapping[str, Any]]) -> list[str] | None:
    """The names of the files of code the reviewer reads; None where a case-blind file system would keep two of them as one (FILE-A and FILE-a)."""
    names = [f"{stem}.{re.sub(r'[^A-Za-z0-9._-]', '_', row['file_id'])}{re.sub(r'[^A-Za-z0-9.]', '', Path(row['path']).suffix)[:12]}.txt" for row in files]  # .txt: inert text, no file of a language is written before the review
    return names if len({name.casefold() for name in names}) == len(names) else None


def unchanged_plan(artifact: Mapping[str, Any], predecessor: Mapping[str, Any], review: Any, document: Mapping[str, Any]) -> tuple[set[str], set[str]] | None:
    """The files and the cases the second review reads whole, the rest being what the first review read and nothing changed; None — it reads it all (as it did).
    The one answer to «what did the second review read»: ``render`` lays out its files by it, and the report keeps by it the notes of the first review about what the second did not read.

    A case did not change only when everything that leads to it equals r1: its rows of every kind (a ``setup`` too), the rows of its symbols whole (locator, kind, file) and the rows of their files
    whole (``path``, ``framework``, the text).  Any doubt — it is shown.  Whole: the files that changed or are new (a row that differs in any field); the cases that did not stay; what a BLOCKING
    finding or a correction of the first review names; the files of those cases, a helper of their ``setup`` too; an unchanged file a changed one names (one level); a ``conftest.py`` and a
    file none of whose symbols is a test.  The whole view where the code cannot tell: a file removed, a changed ``conftest.py`` or ``__init__.py``, a changed file that an unchanged one names,
    other ``excluded_cases`` or ``manual_dispositions``, tables the code cannot read, a changed symbol no row leads to, a finding that names no case and no file, no first review."""
    body, before = artifact["artifacts"], predecessor["artifacts"]
    if _file_names("", body["generated_files"]) is None:  # ``render`` leaves such an answer whole: the reviewer read its JSON
        return None
    files = {row["file_id"]: row for row in body["generated_files"]}
    old = {row["file_id"]: row for row in before["generated_files"]}
    rows = body["implementation_relations"]
    if (set(old) - set(files) or body.get("excluded_cases") != before.get("excluded_cases") or body.get("manual_dispositions") != before.get("manual_dispositions")
            or _relations(rows, {}) is None or _symbols(body["generated_symbols"]) is None):
        return None
    changed = {file_id for file_id, row in files.items() if old.get(file_id) != row}  # the whole row: a new path or framework is a change though the text is the same
    if any(Path(str(files[file_id]["path"])).name in _SHARED for file_id in changed):
        return None
    unchanged = [file_id for file_id in files if file_id not in changed]
    if any(_names_by(files[file_id], files[other]) for file_id in changed for other in unchanged):
        return None
    symbols = {(row["file_id"], row["symbol_id"]): row for row in body["generated_symbols"]}
    symbols0 = {(row["file_id"], row["symbol_id"]): row for row in before["generated_symbols"]}
    by_case: dict[str, list[Mapping[str, Any]]] = {}
    by_case0: dict[str, list[Mapping[str, Any]]] = {}
    for table, target in ((rows, by_case), (before["implementation_relations"], by_case0)):
        for row in table:
            target.setdefault(row["case_id"], []).append(row)
    led_to = {(row["file_id"], row["symbol_id"]) for row in rows}
    if any(symbols.get(pair) != symbols0.get(pair) and pair not in led_to for pair in symbols):  # a changed symbol that no case's row leads to: whose is it?
        return None

    def stayed(case: str) -> bool:
        return by_case.get(case) == by_case0.get(case) and all(
            symbols.get((row["file_id"], row["symbol_id"])) == symbols0.get((row["file_id"], row["symbol_id"])) and files.get(row["file_id"]) == old.get(row["file_id"]) for row in by_case.get(case, ()))

    named = _named_by_review(review, document, set(files), {row["symbol_id"]: row["file_id"] for row in body["generated_symbols"]}, rows)
    if named is None:
        return None
    cases = {case for case in {*by_case, *by_case0} if not stayed(case)} | named
    shown = changed | {row["file_id"] for case in cases for row in by_case.get(case, ())}  # the files of the pairs and of the setups of a case that is shown
    tests = {row["file_id"] for held in by_case.values() for row in held if row["kind"] != "setup"}
    shown |= {file_id for file_id in unchanged if Path(str(files[file_id]["path"])).name in _ALWAYS or file_id not in tests
              or any(_names_by(files[file_id], files[other]) for other in changed)}
    if shown >= set(files) and cases >= set(by_case):  # nothing is left out: the whole view, with nothing said about what the first review read
        return None
    return shown, cases


def render(artifact: Mapping[str, Any], digest: str, document: Mapping[str, Any] | None = None, predecessor: Mapping[str, Any] | None = None, review: Any = None,
           only: Collection[str] | None = None, tag: str = "") -> list[tuple[str, str, bytes]] | None:
    """``(file name, basis, bytes)`` of the files the reviewer reads instead of the JSON of the answer ``digest``; None leaves it whole.
    With the effective *document* the files hold its view of the cases in the short form too (the generator's view is not changed).
    With the first revision (*predecessor*) and the review of it the second review reads what changed (``unchanged_plan``); the rest is named by its digest.
    *only*: the cases the files hold (the repair reads the cases of its failures, not the whole run); *tag* is put after the digest in every name, so that such files are not the ones a review reads."""
    stem, body, files = digest.removeprefix("sha256:") + tag, artifact["artifacts"], artifact["artifacts"]["generated_files"]
    if (names := _file_names(stem, files)) is None:
        return None
    rest = {**artifact, "artifacts": {**{key: item for key, item in body.items() if key not in ("generated_symbols", "implementation_relations")},
                                      "generated_files": [{key: item for key, item in row.items() if key != "content"} for row in files]}}
    plan = None
    if document is not None and predecessor is not None:
        try:
            plan = unchanged_plan(artifact, predecessor, review, document)
        except (KeyError, TypeError, ValueError, AttributeError):  # a shape the plan does not know is read whole
            plan = None
    shown_files, shown_cases = plan if plan is not None else ({row["file_id"] for row in files}, None if only is None else set(only))
    relation_rows = body["implementation_relations"] if shown_cases is None else [row for row in body["implementation_relations"] if row["case_id"] in shown_cases]
    facts = {} if document is None else review_view.autotest_facts(document)
    relations = _relations(relation_rows, facts)
    parts = (("символы", _symbols(body["generated_symbols"]), body["generated_symbols"]), ("связи", relations, relation_rows))
    left = [row for row in files if row["file_id"] not in shown_files]
    tables = "\n".join([f"# Автоматизация r{body['automation_revision']}, id полные; код — файлы {stem}.FILE-… байт в байт; символы: SYMBOL FILE вид класс#метод; связи: SYMBOL FILE TC STEP | "
                        "операция (capability), под ней `  EXP` и `    ASSERT актуальное оператор ожидаемое` — то, чего нет в виде кейсов (запись вида — в его части 1)\n",
                        *([f"## не менялись с r1\n{LEFT_LEGEND}\n" + "\n".join(f"{row['file_id']} {row['path']} {row.get('content_digest') or 'sha256:' + hashlib.sha256(str(row['content']).encode('utf-8')).hexdigest()} не менялся с r1" for row in left) + "\n"] if plan is not None else []),
                        f"## прочие поля (JSON)\n{_json(rest)}\n",
                        *(f"## {title}\n{text}\n" if text is not None else f"## {title} (JSON)\n{_json(rows)}\n" for title, text, rows in parts),
                        *(["## подсказки кода (читаемость)\n" + "\n".join(hints) + "\n"] if (hints := readability_hints([row for row in files if row["file_id"] in shown_files])) else [])])
    moved = [key for row in relation_rows if relations is not None and (key := _key(row)) in facts]  # what the tables hold, the view leaves out
    view = [] if document is None else _view_parts(stem, review_view.render(document, "autotest-review", moved=moved, only=shown_cases).decode("utf-8"))
    return [*((name, "код", row["content"].encode("utf-8")) for name, row in zip(names, files) if row["file_id"] in shown_files), (f"{stem}.tables.txt", "таблицы", tables.encode("utf-8")), *view]
