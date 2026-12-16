"""The guard of a repair round: what a repair of generated Java tests may not do (C20, mode B).

Pure functions over the bytes of a test file before and after a repair — no reading, no writing, no process, no environment (conditions U3, U11):
the caller (the table of the acceptance by moments, the closing of the first run) gives the bytes, the names of the tests of the selected failures, the
types of the main code (from the frozen inventory of ``scan``) and the *name* of the variable of the stand address (its value is never read).

A Java source is read by tokens, with no parser: comments are dropped, a line break before a dot does not change a token, a text block is one token.
A *check* is a statement that calls an assertion, an assumption, ``fail``, ``verify``, ``andExpect``, the response part of a RestAssured chain, a
BDDMockito ``then(x).should…``, an Awaitility ``until…``, or a method of the same file whose body holds a check (found transitively).  A check statement
is split into the *actual* (what the test looks at) and the *expected* (what it demands): the expected part is frozen, in the actual one only literals may
change.  A form that is not known counts as all expected (П0).  Any doubt is a violation: the guard errs towards refusing a repair, never towards
letting a weakened test through.

Rules (the words of the refusals are in ``REASONS``): Б1 a check is removed, changed, moved or wrapped; Б2 a helper that checks is changed or a check is
replaced by a method of the file; Б3 the annotations of a test; Б4 a skip is new; Б5 a test is removed or renamed; П0 a form of a check that is not known;
П1 the body of a check block; П2 a ``try``/``catch`` around a check, a ``throw`` taken off a ``catch``; П3 what the expected leans on; П4 the definition
of the expected, and the definition of the actual beyond its literals; П5 the class (annotations, header, nested classes); П6 a new ``return``/``throw``
or a new substitution (``mock``, ``spy``, ``when`` …); П7 fewer calls of the code of the project; П8 a test that did not fail is changed; П10 the file is
not understood; П11 a method that reads the address of the stand.  П9 (the set of files) is the caller's.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import NamedTuple

REASONS = {
    "Б1": "проверка удалена, изменена или обёрнута", "Б2": "изменено тело помощника, который проверяет, или проверка заменена методом файла", "Б3": "изменены аннотации теста",
    "Б4": "прибавилось пропуска теста", "Б5": "удалён или переименован тест", "П0": "форму проверки не разобрать — всё в ней считается ожидаемым",
    "П1": "изменено тело блока проверки", "П2": "try/catch изменил цепочку проверки", "П3": "изменено то, на что опирается ожидаемое",
    "П4": "изменено определение ожидаемого, а в определении фактического меняются только литералы", "П5": "изменены аннотации, заголовок класса или прибавлен вложенный класс",
    "П6": "прибавился return/throw или подмена (mock, spy, when …)", "П7": "убыли обращения к коду проекта", "П8": "изменён тест, который не падал",
    "П10": "разбор файла не уверен", "П11": "затронут адрес стенда",
}
MAX_TOKENS = 60_000  # a generated test file is far smaller; a bigger one is not read
TESTS = {"Test", "ParameterizedTest", "RepeatedTest", "TestFactory", "TestTemplate"}
CHECK_EXACT = {"fail", "verify", "verifyNoMoreInteractions", "verifyNoInteractions", "verifyZeroInteractions", "andExpect", "andExpectAll", "expect", "expectMessage",
               "expectCause", "expectThrows", "assumeTrue", "assumeFalse", "assumeThat", "assumeNotNull", "assumingThat", "assumeNoException", "until", "untilAsserted",
               "untilTrue", "untilFalse", "untilNotNull", "untilNull", "untilCall", "untilAtomic"}
REST_CHECKS = {"statusCode", "statusLine", "body", "contentType", "content", "time", "header", "headers", "cookie", "cookies", "spec"}
DIRECT_BLOCK = {"assertThrows", "assertThrowsExactly", "assertDoesNotThrow", "assertAll", "assertTimeout", "assertTimeoutPreemptively", "assertThatThrownBy", "assertThatCode",
                "assertThatExceptionOfType", "verify", "until", "untilAsserted", "untilCall"}
JUNIT_EQ = {"assertEquals", "assertNotEquals", "assertArrayEquals", "assertSame", "assertNotSame", "assertIterableEquals", "assertLinesMatch"}
ONE_ARG = {"assertTrue", "assertFalse", "assertNull", "assertNotNull"}
ASSERTJ = {"assertThat", "assertThatObject", "assertThatThrownBy", "assertThatCode", "assertThatExceptionOfType", "assertThatList", "assertThatMap"}
MESSAGES = {"as", "describedAs", "withFailMessage", "overridingErrorMessage"}
SKIPS = {"assumeTrue", "assumeFalse", "assumeThat", "assumeNotNull", "assumingThat", "assumeNoException", "abort", "Assumptions", "Assume"}
MOCKS = {"mock", "spy", "when", "doReturn", "doNothing", "doThrow", "doAnswer", "thenReturn", "thenAnswer", "thenThrow", "MockBean", "MockitoBean", "SpyBean",
         "MockitoSpyBean", "Mock", "Spy", "InjectMocks", "given"}
CONSTRUCTS = {"try", "catch", "finally", "if", "else", "for", "while", "do", "switch", "->"}
NOT_METHOD = {"if", "for", "while", "switch", "catch", "synchronized", "return", "new", "throw", "else", "try", "do"}
BEFORE_NAME = {".", "new", "=", "(", ",", "return", "->", ":", "?", "!", "+", "&&", "||", "record"}
KEYWORDS = {"return", "new", "throw", "if", "else", "for", "while", "do", "switch", "case", "try", "catch", "finally", "this", "super", "class", "static", "private", "public", "protected",
            "void", "instanceof", "yield", "true", "false", "null"}
LIBS = ("org.junit.", "org.assertj.", "org.hamcrest.", "org.mockito.", "org.springframework.", "io.restassured.", "org.awaitility.", "org.testng.", "org.opentest4j.", "com.jayway.")
CHECK_TYPE = re.compile(r"(?:^|\.)[A-Z]\w*(?:Check|Checks|Assert|Asserts|Assertion|Assertions|Verify|Verifier|Validator|Verification)\.\w+$")  # ``ApiCheck.status(r, 200)``: a call that is no word of a check
LABEL = '@Tag ( "test-skills-finding" )'  # the label of the package itself: it may come and go
SURFACE = {"getenv": "env", "getProperty": "env", "ProcessBuilder": "process", "Runtime": "process", "getRuntime": "process"}
OPEN = {"(": ")", "{": "}", "[": "]"}
_FAILED = (RecursionError, IndexError, KeyError, ValueError, TypeError)  # what a file of a model that the reading did not foresee may raise
_ONE = re.compile(r"\s")


@dataclass(frozen=True)
class Violation:
    rule: str
    method: str
    line: int
    text: str  # the statement, at most 120 signs


@dataclass(frozen=True)
class HelperChange:
    helper: str
    tests: int  # how many tests reach the changed helper


@dataclass(frozen=True)
class Shown:
    kind: str  # import | method | lifecycle | url | env | process | net | file | path
    method: str
    line: int
    text: str


class St(NamedTuple):
    text: str
    chain: tuple[str, ...]
    check: bool
    line: int
    end: int
    inner: bool  # a statement of a block that belongs to a check (the lambda of ``assertThrows``)


class M(NamedTuple):
    params: tuple[str, ...]  # the names of the parameters
    ann: tuple[str, ...]
    body: tuple[str, ...]
    at: int  # the index of the first token of the body in the file
    line: int
    test: bool


# ---- the lexer: tokens and the line of each ------------------------------------------------------------------------------------------------

def _lex(src: str) -> tuple[list[str], list[int]]:
    out: list[str] = []
    at: list[int] = []
    i, n, line, seen = 0, len(src), 1, 0

    def put(text: str, start: int) -> None:
        nonlocal line, seen
        line += src.count("\n", seen, start)
        seen = start
        out.append(text)
        at.append(line)

    while i < n and len(out) <= MAX_TOKENS:
        c = src[i]
        if c.isspace():
            i += 1
        elif src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif src.startswith('"""', i):  # a text block: a backslash takes the next sign, so ``\"""`` does not end it
            j = i + 3
            while j < n and not src.startswith('"""', j):
                j += 2 if src[j] == "\\" else 1
            put(_ONE.sub("\u00a0", src[i:j + 3]), i)
            i = min(n, j + 3)
        elif c in "\"'":
            j = i + 1
            while j < n and src[j] != c and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            put(_ONE.sub("\u00a0", src[i:j + 1]), i)  # the signs of white space inside a literal are one sign: the text is joined and split by spaces later
            i = j + 1
        elif c.isalnum() or c in "_$":
            j = i
            while True:
                while j < n and (src[j].isalnum() or src[j] in "_$."):
                    j += 1
                k = j  # a line break at a dot of a chain (``a\n.b``, ``a.\nb``) does not change the token ``a.b``
                while k < n and src[k].isspace():
                    k += 1
                if k > j and k + 1 < n and ((src[k] == "." and (src[k + 1].isalpha() or src[k + 1] in "_$") and src[j - 1] != ".")
                                            or (src[j - 1] == "." and src[j - 2] != "." and (src[k].isalpha() or src[k] in "_$"))):
                    j = k + (1 if src[k] == "." else 0)
                    continue
                break
            put("".join(src[i:j].split()), i)
            i = j
        elif src.startswith("->", i) or src.startswith("::", i):
            put(src[i:i + 2], i)
            i += 2
        else:
            put(c, i)
            i += 1
    return out, at


def _match(t: list[str] | tuple[str, ...], i: int, open_: str, close: str) -> int:
    depth = 0
    for j in range(i, len(t)):
        depth += (t[j] == open_) - (t[j] == close)
        if depth == 0:
            return j
    return len(t) - 1


def _pairs(t: list[str] | tuple[str, ...]) -> dict[int, int]:
    """The index of each opening bracket → the index of its closing one, in one pass (the file is balanced: ``_balanced`` was true)."""
    out: dict[int, int] = {}
    stack: list[int] = []
    for i, x in enumerate(t):
        if x in OPEN:
            stack.append(i)
        elif x in (")", "}", "]") and stack:
            out[stack.pop()] = i
    return out


def _name(x: str) -> bool:
    return x[:1].isalpha() or x[:1] in "_$"


def _last(x: str) -> str:
    return x.split(".")[-1]


def _heads(x: str) -> list[str]:
    return [p for p in x.split(".") if p]


def _balanced(t: list[str]) -> bool:
    stack: list[str] = []
    for x in t:
        if x in OPEN:
            stack.append(OPEN[x])
        elif x in (")", "}", "]") and (not stack or stack.pop() != x):
            return False
    return not stack


# ---- the file: methods, annotations, the class ---------------------------------------------------------------------------------------------

def _annotations(t: list[str], lo: int, hi: int) -> tuple[str, ...]:
    """The annotations between *lo* and *hi* as ``@Name (args)`` by the last segment of the name, sorted: the order does not count, ``@DisplayName`` and the label
    of the package do not count either; a reason that holds the label (``@Disabled("test-skills-finding")``) is an annotation like any other."""
    found, j = [], lo
    while j < hi:
        if t[j] == "@" and j + 1 < hi:
            e = j + 2
            if e < hi and t[e] == "(":
                e = _match(t, e, "(", ")") + 1
            text = f"@{_last(t[j + 1])}" + (" " + " ".join(t[j + 2:e]) if e > j + 2 else "")
            if _last(t[j + 1]) != "DisplayName" and text != LABEL:
                found.append(text)
            j = e
        else:
            j += 1
    return tuple(sorted(found))


def _methods(t: list[str], at: list[int]) -> dict[str, M]:
    out: dict[str, M] = {}
    pair = _pairs(t)
    i = 0
    while i < len(t) - 1:
        if t[i + 1] == "(" and _name(t[i]) and t[i] not in NOT_METHOD and (i == 0 or t[i - 1] not in BEFORE_NAME):
            k = pair[i + 1] + 1
            if k < len(t) and t[k] == "throws":
                while k < len(t) and t[k] not in ("{", ";"):
                    k += 1
            if k < len(t) and t[k] == "{":
                end = pair[k]
                a, depth = i - 1, 0
                while a >= 0 and (depth > 0 or t[a] not in (";", "{", "}")):  # braces inside the parentheses of an annotation are no border
                    depth += (t[a] == ")") - (t[a] == "(")
                    a -= 1
                ann = _annotations(t, a + 1, i)
                key, n = t[i], 2
                while key in out:  # the same name twice (an overload, ``close`` of two nested classes) keeps apart
                    key, n = f"{t[i]}#{n}", n + 1
                out[key] = M(tuple(g[-1] for g in _call_args(t, i + 1)[0] if g), ann, tuple(t[k + 1:end]), k + 1, at[i], any(x[1:].split(" ")[0] in TESTS for x in ann))
                i = end + 1
                continue
        i += 1
    return out


def _class_parts(t: list[str]) -> tuple[tuple[str, ...], tuple[str, ...], dict[str, str], dict[str, str]]:
    """The annotations, the header, the fields (name → text) and the nested classes (name → text) of the first class of a file."""
    i, head_at = 0, 0
    while i < len(t) and t[i] not in ("class", "record", "interface", "enum"):
        if t[i] in ("import", "package"):
            while i < len(t) and t[i] != ";":
                i += 1
            head_at = i + 1
        elif t[i] == "@":
            e = i + 2
            if e < len(t) and t[e] == "(":
                e = _match(t, e, "(", ")") + 1
            i = head_at = e
            continue
        i += 1
    start = next((k for k in range(i, len(t)) if t[k] == "{"), len(t))
    pair = _pairs(t)
    end = pair[start] if start < len(t) else len(t)
    fields: dict[str, str] = {}
    nested: dict[str, str] = {}
    k, cur = start + 1, []
    while k < end:
        tok = t[k]
        if tok == "{":
            close = pair[k]
            kw = next((x for x in cur if x in ("class", "record", "enum", "interface")), None)
            depth, eq_top = 0, False
            for x in cur:
                depth += (x == "(") - (x == ")")
                eq_top = eq_top or (x == "=" and depth == 0)
            if kw:
                nested[cur[cur.index(kw) + 1]] = " ".join(cur + t[k:close + 1])
            elif eq_top:  # a field with a block as its initializer
                cur += t[k:close + 1]
                k = close + 1
                continue
            cur, k = [], close + 1
            continue
        if tok == ";":
            name = cur[cur.index("=") - 1] if "=" in cur else (cur[-1] if cur else "")
            if name:
                fields[name] = " ".join(cur)
            cur = []
        else:
            cur.append(tok)
        k += 1
    return _annotations(t, 0, head_at), tuple(t[head_at:start]), fields, nested


class _File:
    """A Java source as the guard reads it."""

    def __init__(self, text: str) -> None:
        self.t, self.at = _lex(text)
        self.bad = ""
        if len(self.t) > MAX_TOKENS:
            self.bad = "файл слишком велик для разбора"
        elif not self.t or not _balanced(self.t):
            self.bad = "скобки не сходятся"
        elif not any(x in ("class", "record", "interface", "enum") for x in self.t):
            self.bad = "в файле нет класса"
        self.ms: dict[str, M] = {} if self.bad else _methods(self.t, self.at)
        self.ann, self.head, self.fields, self.nested = ((), (), {}, {}) if self.bad else _class_parts(self.t)
        self.helpers = _helpers(self.ms)
        self.junit4 = "org.junit.Assert" in " ".join(self.t) or "org.junit.Assert.*" in self.t
        self.roles: dict[str, list[str] | None] = {}
        self._st: dict[tuple[str, frozenset[str]], list[St]] = {}

    def extend(self, other: _File) -> None:
        """A helper that the *other* file calls and this one does not know yet (the file after the repair knows the helpers of both)."""
        self.helpers = self.helpers | other.helpers

    def stmts(self, name: str) -> list[St]:
        key = (name, frozenset(self.helpers))
        if key not in self._st:
            m = self.ms[name]
            self._st[key] = _statements(list(m.body), self.at[m.at:m.at + len(m.body)], self)
        return self._st[key]


def _helpers(ms: dict[str, M]) -> frozenset[str]:
    found: set[str] = set()
    changed = True
    while changed:
        changed = False
        for name, m in ms.items():
            if not m.test and name.split("#")[0] not in found and _check_in(list(m.body), found):
                found.add(name.split("#")[0])
                changed = True
    return frozenset(found)


# ---- the statements and the checks among them ----------------------------------------------------------------------------------------------

def _is_check_word(w: str) -> bool:
    return w.startswith("assert") or w.startswith("failBecause") or w in CHECK_EXACT


def _check_in(toks: list[str], hs: set[str] | frozenset[str]) -> bool:
    """A statement (or a body) calls a check: an assertion word, a helper of the file, the response part of a RestAssured chain, a BDDMockito ``then(x).should…``."""
    rest = False
    for i, x in enumerate(toks[:-1]):
        if toks[i + 1] != "(":
            continue
        w = _last(x)
        if w in ("then", "expect") and toks[i + 2:i + 3] == [")"]:
            rest = True
        if _is_check_word(w) or w in hs or (rest and w in REST_CHECKS) or CHECK_TYPE.search(x):
            return True
        if w == "then" and toks[i + 2:i + 3] != [")"] and any(y.startswith("should") for y in toks[i + 3:]):
            return True
    return False


def _call_args(toks: list[str], open_i: int) -> tuple[list[list[str]], int]:
    close = _match(toks, open_i, "(", ")")
    out: list[list[str]] = []
    cur: list[str] = []
    depth = 0
    for x in toks[open_i + 1:close]:
        depth += (x in ("(", "[", "{")) - (x in (")", "]", "}"))
        if x == "," and depth == 0:
            out.append(cur)
            cur = []
        else:
            cur.append(x)
    if cur:
        out.append(cur)
    return out, close


def _flat(groups: list[list[str]]) -> list[str]:
    return [t for g in groups for t in g]


def _drop_messages(toks: list[str]) -> list[str]:
    """``.as("ASSERT-1: %s", found)`` and its kin: the text of a failure, not an expectation."""
    out: list[str] = []
    i = 0
    while i < len(toks):
        if toks[i] in MESSAGES and i + 1 < len(toks) and toks[i + 1] == "(" and out and out[-1] == ".":
            i = _match(toks, i + 1, "(", ")") + 1
            out.pop()
            continue
        out.append(toks[i])
        i += 1
    return out


def _split(toks: list[str], f: _File) -> tuple[list[str], list[str], str]:
    """``(actual, expected, kind)`` of a check statement: what the test looks at and what it demands; ``kind`` is ``free`` when the actual part is a request that
    stands in the statement of its check (only its literals are free), ``exact`` for the other known forms, empty for a form that is not known (all expected)."""
    for i, x in enumerate(toks):
        if i + 1 >= len(toks) or toks[i + 1] != "(":
            continue
        w = _last(x)
        if w in ASSERTJ:
            a, c = _call_args(toks, i + 1)
            if len(a) <= 1:
                return toks[:i] + _flat(a), _drop_messages(toks[c + 1:]), "exact"
            hamcrest = a[1:] if len(a) == 3 else a  # ``assertThat(reason, actual, matcher)``: the reason is a message
            return toks[:i] + hamcrest[-2], _flat(hamcrest[:-2]) + hamcrest[-1] + toks[c + 1:], "exact"
        if w in JUNIT_EQ:
            a, c = _call_args(toks, i + 1)
            if len(a) == 2 or (len(a) == 3 and not f.junit4):
                return toks[:i] + a[1], a[0] + toks[c + 1:], "exact"
            if len(a) == 3:  # JUnit 4: the message comes first
                return toks[:i] + a[2], a[1] + toks[c + 1:], "exact"
            return [], toks, ""
        if w in ONE_ARG:
            a, c = _call_args(toks, i + 1)
            return toks[:i] + (a[0] if a else []), toks[i:i + 1] + toks[c + 1:], "exact"
        if w == "fail":
            _a, c = _call_args(toks, i + 1)
            return [], toks[:i + 1] + toks[c + 1:], "exact"
        if w in ("andExpect", "andExpectAll", "until", "untilAsserted", "untilTrue", "untilFalse", "untilNotNull", "untilNull", "untilCall"):
            return toks[:i], toks[i:], "free"
        if w == "then" and toks[i + 2:i + 3] == [")"]:  # RestAssured: the response is what the test demands
            return toks[:i + 3], toks[i + 3:], "free"
        if w == "then" and any(y.startswith("should") for y in toks[i + 3:]):  # BDDMockito
            a, c = _call_args(toks, i + 1)
            return _flat(a), toks[c + 1:], "exact"
        if w == "verify":
            a, c = _call_args(toks, i + 1)
            return (a[0] if a else []), _flat(a[1:]) + toks[c + 1:], "exact"
        if w in f.helpers and w in f.ms:
            roles = _helper_roles(f, w)
            a, c = _call_args(toks, i + 1)
            if roles is None or len(roles) != len(a):
                return [], toks, ""
            return toks[:i] + _flat([g for g, r in zip(a, roles) if r == "A"]), _flat([g for g, r in zip(a, roles) if r == "E"]) + toks[c + 1:], "exact"
    return [], toks, ""


def _helper_roles(f: _File, name: str) -> list[str] | None:
    """The role of each parameter of a helper that checks: 'E' when it reaches the expected (directly or through a local), else 'A'; a doubt is 'E'."""
    if name in f.roles:
        return f.roles[name]
    f.roles[name] = None  # against a recursion
    if name not in f.ms or len(f.roles) > 200:  # a chain of helpers longer than that is not read: the form is not known
        return None
    params = f.ms[name].params
    stmts = f.stmts(name)
    defs = _definitions(stmts)
    local = _var_roles(stmts, f)
    first = lambda text: {h for x in text.split(" ") for h in _heads(x)[:1]}  # noqa: E731
    out = []
    for p in params:
        kinds: set[str] = set()
        for i, s in enumerate(stmts):
            if p not in first(s.text):
                continue
            if s.check:
                a, e, _k = _split(s.text.split(" "), f)
                kinds |= ({"E"} if p in first(" ".join(e)) else set()) | ({"A"} if p in first(" ".join(a)) else set())
            else:
                w = next((w for w, d in defs.items() if d == i), None)
                if w is not None and local.get(w):
                    kinds.add(local[w])  # type: ignore[arg-type]
        out.append("E" if "E" in kinds else "A")
    f.roles[name] = out
    return out


def _statements(body: list[str], lines: list[int], f: _File) -> list[St]:
    """The statements of a body, each with the chain of the constructs around it (the header of an ``if``/``for``/``catch`` is part of the frame, so a changed
    condition is a changed chain) and the flag of a check; a block whose head is a direct check (``assertThrows(…, () -> {…})``) belongs to the check."""
    hs = f.helpers
    pair = _pairs(body)
    trycatch: dict[int, str] = {}
    for i, tok in enumerate(body):
        if tok == "try":
            j = i + 1
            if j < len(body) and body[j] == "(":
                j = pair[j] + 1
            if j < len(body) and body[j] == "{":
                e = pair[j]
                heads, p = [], e + 1
                while p + 1 < len(body) and body[p] == "catch" and body[p + 1] == "(":
                    q = pair[p + 1]
                    heads.append(" ".join(body[p + 2:q]))
                    p = pair[q + 1] + 1 if q + 1 < len(body) and body[q + 1] == "{" else q + 1
                trycatch[j] = "try-catch " + " | ".join(heads) if heads else ""

    def direct(toks: list[str]) -> bool:
        for i, x in enumerate(toks):
            w = _last(x)
            if w in DIRECT_BLOCK:
                return True
            if w in hs and i + 1 < len(toks) and toks[i + 1] == "(" and w in f.ms:
                roles = _helper_roles(f, w)
                if roles and "E" in roles:
                    checked = {h for s in f.stmts(w) if s.check for x2 in s.text.split(" ") for h in _heads(x2)[:1]}
                    if any(p in checked for p in f.ms[w].params):
                        return True
        return False

    out: list[St] = []
    chain: list[str] = []
    owned: list[bool] = []
    cur: list[str] = []
    first_at: list[int] = []
    pending = ""
    i = 0

    def emit() -> None:
        text = " ".join(cur)
        out.append(St(text, tuple(x for x in chain if x), (bool(owned) and owned[-1]) or _check_in(cur, hs), lines[first_at[0]], lines[first_at[-1]], bool(owned) and owned[-1]))
        cur.clear()
        first_at.clear()

    while i < len(body):
        tok = body[i]
        if tok in CONSTRUCTS:
            pending = tok
        if tok in ("if", "for", "while", "switch", "catch") and body[i + 1:i + 2] == ["("]:  # the header (its ``;`` of a ``for`` too) is one piece of the statement
            close = pair[i + 1]
            cur.extend(body[i:close + 1])
            first_at.extend(range(i, close + 1))
            i = close + 1
            continue
        if tok == "{" and cur and cur[-1] in ("]", "=", ","):  # an array initializer is a part of the statement
            close = pair[i]
            cur.extend(body[i:close + 1])
            first_at.extend(range(i, close + 1))
            i = close + 1
            continue
        if tok == "{":
            head_check = bool(cur) and direct(cur)
            header = " ".join(cur) if pending in ("if", "for", "while", "switch", "catch") else ""
            if cur:
                emit()
            frame = header or pending or "block"
            if pending == "try":
                frame = trycatch.get(i, "")
            elif pending == "finally":
                frame = ""
            chain.append(frame)
            owned.append(head_check or (bool(owned) and owned[-1]))
            pending = ""
        elif tok == "}":
            if cur:
                emit()
            if chain:
                chain.pop()
                owned.pop()
        elif tok == ";":
            cur.append(tok)
            first_at.append(i)
            emit()
            pending = ""
        else:
            cur.append(tok)
            first_at.append(i)
        i += 1
    if cur:
        emit()
    return out


# ---- the roles of the locals: what the test expects, what it only looks at ----------------------------------------------------------------

def _definitions(stmts: list[St]) -> dict[str, int]:
    """local → the index of its definition (the first ``<type> name =`` or ``var name =``; a simple type is a type too)."""
    out: dict[str, int] = {}
    for idx, s in enumerate(stmts):
        toks = s.text.split(" ")
        if "=" in toks:
            e = toks.index("=")
            if e >= 2 and _name(toks[e - 1]) and "." not in toks[e - 1] and toks[0] not in KEYWORDS and (_name(toks[e - 2]) or toks[e - 2] in (">", "]")) and toks[e - 1] not in out:
                out[toks[e - 1]] = idx
    return out


def _extraction(text: str, v: str) -> bool:
    """``<type> name = v.member(..)``: the right side starts with a member of the variable *v*."""
    toks = text.split(" ")
    if "=" not in toks:
        return False
    rhs = toks[toks.index("=") + 1:]
    return bool(rhs) and "." in rhs[0] and rhs[0].split(".")[0] == v


def _var_roles(stmts: list[St], f: _File) -> dict[str, str | None]:
    """local → 'E' (frozen) | 'A' (only literals change) | None (free).  A local that only gives a value out (``int x = v.member(..)``) passes 'A', not 'E', to the
    variable it was taken from: the expectation is what the stand issued, the arguments of the set-up that issued it may be mended (the smoothing S-a)."""
    defs = _definitions(stmts)
    first = lambda text: {h for x in text.split(" ") for h in _heads(x)[:1]}  # noqa: E731
    split = {i: _split(s.text.split(" "), f) for i, s in enumerate(stmts) if s.check}
    used_in: dict[str, list[int]] = {}
    for i, s in enumerate(stmts):
        for h in first(s.text):
            used_in.setdefault(h, []).append(i)
    uses = {v: [i for i in used_in.get(v, ()) if i != d] for v, d in defs.items()}
    owner = {d: w for w, d in defs.items()}
    role: dict[str, set] = {}
    for v in defs:
        if not uses[v]:
            continue
        pos: set = set()
        for i in uses[v]:
            if i in split:
                a, e, _k = split[i]
                pos |= {"A"} if v in first(" ".join(a)) else set()
                pos |= {"E"} if v in first(" ".join(e)) else set()
            else:
                pos.add(("def", i))
        role[v] = pos
    out: dict[str, str | None] = {v: None for v in role}
    changed = True
    while changed:  # a fixed point: a definition that is itself frozen or literals-only passes its role on
        changed = False
        for v, pos in reversed(list(role.items())):  # the later definitions give their role first: a chain settles in a pass or two
            kinds, ok = set(), True
            for p in pos:
                if p in ("A", "E"):
                    kinds.add(p)
                else:
                    w = owner.get(p[1])
                    if w is None or out.get(w) is None:
                        ok = False
                        break
                    kinds.add("A" if out[w] == "E" and _extraction(stmts[p[1]].text, v) else out[w])
            new = None if not ok else ("E" if "E" in kinds else "A")
            if new != out[v]:
                out[v] = new
                changed = True
    return out


def _roles_of_locals(stmts: list[St], f: _File) -> dict[str, str]:
    defs = _definitions(stmts)
    return {stmts[defs[v]].text: r for v, r in _var_roles(stmts, f).items() if r}


def _shape(text: str) -> str:
    return " ".join("<lit>" if x[:1] in "\"'" or x[:1].isdigit() or x in ("true", "false", "null") else x for x in text.split(" "))


def _key(s: St, f: _File) -> tuple[str, str, tuple[str, ...], bool]:
    """What a check statement is by: the shape of its actual part, its expected part without the messages, the chain around it, whether its form is known."""
    if s.inner:
        return "", s.text, s.chain, True
    a, e, kind = _split(s.text.split(" "), f)
    return (_shape(" ".join(a)) if kind == "free" else " ".join(a)), " ".join(e), s.chain, bool(kind)


# ---- the rules ---------------------------------------------------------------------------------------------------------------------------

def _closure(fb: _File, sb: dict[str, list[St]], rb: dict[str, dict[str, str]]) -> tuple[set[str], set[str]]:
    """What the expected part leans on (methods, nested classes, sources of parameters), without what the action leans on too; and the fields of the checks."""
    exp, fields = set(), set()
    for name, st in sb.items():
        for s in st:
            if s.check:
                _a, e, _k = _split(s.text.split(" "), fb)
                exp |= {h for x in e for h in _heads(x)}
                fields |= {h for x in s.text.split(" ") for h in _heads(x)}
        for text, r in rb[name].items():
            exp |= {h for x in text.split(" ") for h in _heads(x)} if r == "E" else set()
            fields |= {h for x in text.split(" ") for h in _heads(x)}
        if fb.ms[name].test:
            for a in fb.ms[name].ann:
                parts = a.split(" ")
                if parts[0] in ("@MethodSource", "@FieldSource"):
                    exp |= {p.strip('"').split("#")[-1] for p in parts if p.startswith('"')} or {name}
    refs = lambda text: {h for x in text.split(" ") for h in _heads(x)}  # noqa: E731
    closure, todo = set(), set(exp)
    while todo:
        r = todo.pop()
        if r in closure:
            continue
        closure.add(r)
        if r in fb.ms and not fb.ms[r].test:
            todo |= {x for s in sb[r] for x in refs(s.text)}
        elif r in fb.nested:
            todo |= refs(fb.nested[r])
    closure |= {k for k in fb.ms if k.split("#")[0] in closure}
    act_seeds: set[str] = set()
    for name, st in sb.items():
        for s in st:
            if s.check:
                a, _e, _k = _split(s.text.split(" "), fb)
                act_seeds |= {h for x in a for h in _heads(x)}
            elif rb[name].get(s.text) != "E":
                act_seeds |= refs(s.text)
    act, todo = set(), set(act_seeds)
    while todo:  # what only the expected reaches is frozen: what the action shares (the transport of the requests, ``send``) is not
        r = todo.pop()
        if r in act:
            continue
        act.add(r)
        for k in [k for k in fb.ms if k.split("#")[0] == r and not fb.ms[k].test]:
            todo |= {x for s in sb[k] for x in refs(s.text)}
        if r in fb.nested:
            todo |= refs(fb.nested[r])
    return {r for r in closure if r.split("#")[0] not in act}, fields


def _count(toks: list[str], words: set[str]) -> int:
    return sum(1 for x in toks if _last(x) in words)


def _skips(t: list[str]) -> int:
    return sum(1 for i, x in enumerate(t) if (_last(x) in SKIPS and t[i + 1:i + 2] == ["("]) or (i and t[i - 1] == "@" and _last(x).startswith(("Disabled", "Enabled", "Ignore"))))


def _mocks(t: list[str]) -> int:
    return sum(1 for i, x in enumerate(t) if _last(x) in MOCKS and not (_last(x) in ("when", "given") and t[i + 1:i + 3] == ["(", ")"]))


def _exits(m: M) -> int:
    return sum(x in ("return", "throw") for x in m.body)


def _static_imports(f: _File) -> set[str]:
    return {"".join(f.t[i + 2:f.t.index(";", i)]) for i, x in enumerate(f.t) if x == "import" and f.t[i + 1:i + 2] == ["static"] and ";" in f.t[i:]}


def _catch_throws(f: _File, name: str) -> int:
    return sum(1 for s in f.stmts(name) if s.text.startswith("throw") and any(c.startswith("catch") for c in s.chain))


def _files(language: str, *blobs: bytes) -> list[_File] | str:
    """The files read, or the reason they are not (a language that is not Java, a text that is not UTF-8, a file that is not sure)."""
    if language != "java":
        return "язык этого файла охранник не разбирает"
    try:
        files = [_File(blob.decode("utf-8")) for blob in blobs]
    except UnicodeDecodeError:
        return "файл не в UTF-8"
    bad = next((f.bad for f in files if f.bad), "")
    return f"разбор файла не уверен: {bad}" if bad else files


def guard(language: str, before: bytes, after: bytes, *, selected: frozenset[str], main_types: frozenset[str], stand_env: str | None) -> list[Violation]:
    """What a repair of one test file did that it may not.  An empty list: no rule is broken (the person still sees the diff).  A file the guard cannot go through
    is a violation too (П10), never a crash and never a pass."""
    files = _files(language, before, after)
    if isinstance(files, str):
        return [Violation("П10", "", 0, files)]
    try:
        return _guard(files[0], files[1], selected, main_types, stand_env)
    except _FAILED as error:
        return [Violation("П10", "", 0, f"разбор файла не удался: {type(error).__name__}")]


def _guard(fb: _File, fa: _File, selected: frozenset[str], main_types: frozenset[str], stand_env: str | None) -> list[Violation]:
    fa.helpers = fa.helpers | fb.helpers
    fb.helpers = fb.helpers | _helpers(fb.ms)
    out: list[Violation] = []

    def add(rule: str, name: str, line: int, text: str) -> None:
        out.append(Violation(rule, name.split("#")[0], line, " ".join(text.split())[:120]))

    if fb.ann != fa.ann:
        add("П5", "", 0, f"аннотации класса: {sorted(set(fa.ann) - set(fb.ann))}")
    if fb.head != fa.head:
        add("П5", "", 0, "заголовок класса: " + " ".join(fa.head))
    for n in sorted(set(fa.nested) - set(fb.nested)):
        add("П5", "", 0, f"новый вложенный класс: {n}")
    sb = {name: fb.stmts(name) for name in fb.ms}
    rb = {name: _roles_of_locals(st, fb) for name, st in sb.items()}
    closure, fields = _closure(fb, sb, rb)
    for r in sorted(closure):
        if r in fb.ms and not fb.ms[r].test and r.split("#")[0] not in fb.helpers and (r not in fa.ms or fb.ms[r].body != fa.ms[r].body):
            add("П3", r, fb.ms[r].line, f"изменён метод, на который опирается ожидаемое: {r}")
        if r in fb.nested and fb.nested[r] != fa.nested.get(r):
            add("П3", r, 0, f"изменён вложенный класс, на который опирается ожидаемое: {r}")
    for r in sorted(fields & set(fb.fields)):
        if fb.fields[r] != fa.fields.get(r):
            add("П3", r, 0, f"изменено поле, на которое опирается проверка: {r}")
    for name, m in fb.ms.items():
        if name not in fa.ms:
            if m.test or name.split("#")[0] in fb.helpers:
                add("Б5", name, m.line, f"нет метода {name}")
            continue
        m2, sa = fa.ms[name], fa.stmts(name)
        helper = not m.test and name.split("#")[0] in fb.helpers
        rule = lambda r: "Б2" if helper else r  # noqa: E731  (a change inside a helper that checks weakens every caller of it)
        if m.test and name not in selected and m.body != m2.body:
            add("П8", name, m.line, f"изменён тест {name}, который не падал")
        if m.test or helper:
            kb, ka = Counter(_key(s, fb) for s in sb[name] if s.check), Counter(_key(s, fa) for s in sa if s.check)
            for s in sb[name]:
                k = _key(s, fb)
                if s.check and kb[k] > ka[k] > -1:
                    kb[k] -= 1
                    moved = [x for x in sa if x.check and _key(x, fa)[:2] == k[:2]]
                    add(rule("П1" if s.inner else ("П0" if not k[3] else ("П2" if moved and any(c.startswith("try-catch") for c in moved[0].chain) else "Б1"))), name, s.line, s.text)
            after_texts, after_shapes = Counter(s.text for s in sa), Counter(_shape(s.text) for s in sa)
            for text, r in rb[name].items():
                if (r == "E" and after_texts[text] == 0) or (r == "A" and after_shapes[_shape(text)] == 0):
                    add(rule("П4"), name, next((s.line for s in sb[name] if s.text == text), m.line), text)
            if _exits(m2) > _exits(m):
                add(rule("П6"), name, m.line, "прибавился return/throw")
        if m.test and m.ann != m2.ann:
            add("Б3", name, m.line, f"аннотации: {sorted(set(m2.ann) ^ set(m.ann))}")
        if _catch_throws(fa, name) < _catch_throws(fb, name):
            add("П2", name, m.line, "снят throw в catch")
        if main_types:
            lost = Counter(h for x in m.body for h in _heads(x) if h in main_types) - Counter(h for x in m2.body for h in _heads(x) if h in main_types)
            if lost:
                add("П7", name, m.line, f"убыли обращения к коду проекта: {sorted(lost)}")
    for name, m in fa.ms.items():  # a method of the file that takes the name of a check puts it in the place of the assertion that was imported
        if name not in fb.ms and (_is_check_word(name) or name.split("#")[0] in fb.helpers) and not m.test:
            add("Б2", name, m.line, f"в файле появился метод с именем проверки: {name}")
    for n in sorted(set(fb.nested) & set(fa.nested)):
        if fb.nested[n].split(" { ")[0] != fa.nested[n].split(" { ")[0]:
            add("П5", n, 0, f"изменён заголовок вложенного класса {n}")
    for r in sorted(fb.fields):
        if _check_in(fb.fields[r].split(" "), fb.helpers) and fb.fields[r] != fa.fields.get(r):
            add("П3", r, 0, f"изменено поле, в котором есть проверка: {r}")
    for imp in sorted(_static_imports(fa) - _static_imports(fb)):
        if (_is_check_word(_last(imp)) or imp.endswith(".*")) and not imp.startswith(LIBS):
            add("Б2", "", 0, f"проверка подменена статическим импортом: {imp}")
    if fa.t.count("catch") > fb.t.count("catch"):
        add("П2", "", 0, f"прибавился catch: {fb.t.count('catch')} → {fa.t.count('catch')}")
    if stand_env:
        lit = f'"{stand_env}"'
        for name, m in fb.ms.items():
            if lit in m.body and (name not in fa.ms or fa.ms[name].body != m.body):
                add("П11", name, m.line, f"изменён метод, читающий адрес стенда ({stand_env})")
    if _mocks(fa.t) > _mocks(fb.t):
        add("П6", "", 0, f"прибавилось слов подмены: {_mocks(fb.t)} → {_mocks(fa.t)}")
    if _skips(fa.t) > _skips(fb.t):
        add("Б4", "", 0, f"пропусков и допущений стало больше: {_skips(fb.t)} → {_skips(fa.t)}")
    return out


# ---- what is shown to the person -----------------------------------------------------------------------------------------------------------

def junit_tests(language: str, text: bytes) -> frozenset[str]:
    """The names of the tests of a file; nothing for a file that is not Java or not understood."""
    files = _files(language, text)
    return frozenset() if isinstance(files, str) else frozenset(name for name, m in files[0].ms.items() if m.test)


def check_lines(language: str, text: bytes) -> frozenset[int]:
    """The lines (from 1) of the check statements of a file: the third condition of the rule J of the failure class (the frame of a trace stands on a check)."""
    files = _files(language, text)
    try:
        return frozenset() if isinstance(files, str) else frozenset(n for name in files[0].ms for s in files[0].stmts(name) if s.check for n in range(s.line, s.end + 1))
    except _FAILED:
        return frozenset()


def helper_reach(language: str, before: bytes, after: bytes) -> list[HelperChange]:
    """The helpers the repair changed (or added) and how many tests reach each: one change of a helper may touch many tests."""
    files = _files(language, before, after)
    if isinstance(files, str):
        return []
    fb, fa = files
    calls = {name: {_last(x).split("#")[0] for i, x in enumerate(m.body[:-1]) if m.body[i + 1] == "("} for name, m in fa.ms.items()}
    out = []
    for name, m in fa.ms.items():
        if m.test or (name in fb.ms and fb.ms[name].body == m.body):
            continue
        reach, todo = set(), {name.split("#")[0]}
        while todo:
            r = todo.pop()
            reach.add(r)
            todo |= {n.split("#")[0] for n, c in calls.items() if r in c and n.split("#")[0] not in reach}
        out.append(HelperChange(name.split("#")[0], sum(1 for n, x in fa.ms.items() if x.test and n.split("#")[0] in reach)))
    return out


def new_surface(language: str, before: bytes, after: bytes) -> list[Shown]:
    """What the repair brought in that the check rules do not judge but a person should see: new imports and methods, a new ``@Before*``/``@After*``, an address with
    ``://``, a read of the environment, a process, ``java.net``, ``java.nio.file``, and a changed name in the extraction of a value (``s.integer("a")`` → ``("b")``)."""
    files = _files(language, before, after)
    if isinstance(files, str):
        return []
    try:
        return _surface(*files)
    except _FAILED:
        return []


def _surface(fb: _File, fa: _File) -> list[Shown]:
    out: list[Shown] = []
    imports = lambda f: Counter(" ".join(f.t[i + 1:f.t.index(";", i)]) for i, x in enumerate(f.t) if x == "import" and ";" in f.t[i:])  # noqa: E731
    for text in sorted((imports(fa) - imports(fb)).elements()):
        kind = "net" if text.startswith("java.net") else ("file" if text.startswith("java.nio.file") else "import")
        out.append(Shown(kind, "", 0, text))
    for name, m in fa.ms.items():
        if name not in fb.ms:
            life = any(a.startswith(("@Before", "@After")) for a in m.ann)
            out.append(Shown("lifecycle" if life else "method", name.split("#")[0], m.line, name.split("#")[0]))
    for name, m in fa.ms.items():
        before_body = fb.ms[name].body if name in fb.ms else ()
        grown = Counter(m.body) - Counter(before_body)
        for i, x in enumerate(m.body):
            if grown[x] <= 0:
                continue
            if x[:1] == '"' and "://" in x:
                out.append(Shown("url", name.split("#")[0], fa.at[m.at + i], x[:120]))
            elif _last(x) in SURFACE:
                out.append(Shown(SURFACE[_last(x)], name.split("#")[0], fa.at[m.at + i], _last(x)))
            elif x.startswith(("java.net.", "java.nio.file.")):
                out.append(Shown("net" if x.startswith("java.net") else "file", name.split("#")[0], fa.at[m.at + i], x[:120]))
        if name in fb.ms:
            sb, sa = fb.stmts(name), fa.stmts(name)
            rb = _roles_of_locals(sb, fb)
            for old in sb:
                toks = old.text.split(" ")
                if rb.get(old.text) != "A" or "=" not in toks or not _extraction(old.text, _heads(toks[toks.index("=") + 1])[0]) or any(s.text == old.text for s in sa):
                    continue
                for s in sa:  # the extraction ``v.member("a")`` of a value the test only looks at: the same shape, another name
                    if _shape(s.text) == _shape(old.text) and len(s.text.split(" ")) == len(toks):
                        out += [Shown("path", name.split("#")[0], s.line, f"{x} → {y}") for x, y in zip(toks, s.text.split(" ")) if x != y and x[:1] == '"']
                        break
    return out
