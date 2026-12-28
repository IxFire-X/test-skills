"""The guard of a repair round: what a repair of generated Java tests may change (C20, mode B).

Pure functions over the bytes of a test file before and after a repair — no reading, no writing, no process, no environment (conditions U3, U11):
the caller (the table of the acceptance by moments, the closing of the first run) gives the bytes, the names of the tests of the selected failures, the
names of the methods of the set-up (the relation ``setup`` of the accepted automation), the types of the main code (from the frozen inventory of ``scan``) and
the *name* of the variable of the stand address (its value is never read).

The principle is *forbidden what is not allowed*, not a list of known weakenings.  The file is cut into pieces without a rest — imports, the skeleton
(class headers, fields, annotations, method headers), the bodies of the methods, in them the statements — and every piece that differs after the repair has to be in
a place where a change is allowed:

* the imports (a plain one; a static one only if no check reads its name);
* the body of a method of the set-up and a new private method that only such places call: anything but a way out, a substitution, a check, a block of behaviour,
  a name that a check reads;
* in a failing test: a statement before its first check, outside every frame, that touches no name a check reads (the value a check reads may be read on the right
  of a new declaration); the definition of the value a check reads — one that reads the answer (``int status = resp.status();``) changes its literals only, one that asks
  for it (``Resp resp = send("/x");``) stays one chain of calls on the same receiver with nothing outside the parentheses, the call that reads the answer or sends the
  request the same (a request call may be another one), a call of the file only by a name that leads to the old one; a statement in a frame that is another statement
  on the same receiver; the part of a chain before its first word of a check (``given()…get(p)``, ``mvc.perform(…)``);
Not among them (round 5): the helper through which the checked request goes — ``send``, a builder of the address, the user, the token, whoever else it serves.  The value a
check reads is made through it, so a change of it changes what the test asks; the guard names it (П14), the caller sets the file aside and the person mends it.

Everything else is frozen: the check with its frame, the expected and what it leans on, the names a check reads, the life cycle, the annotations, the fields, the
other classes, the tests that did not fail.  What the guard does not understand is not let through (П10).  The words of the refusals (``REASONS``) explain a refusal;
they are not the net.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Callable, Container, Iterable, NamedTuple, Sequence

from tools.java_text import java_obscured, java_spans, mask_java_comments

REASONS = {
    "Б1": "проверка удалена, изменена, обёрнута или прибавлена", "Б2": "изменено тело помощника, который проверяет, или помощник, который приносит фактическое, потерял вызов", "Б3": "изменены аннотации теста",
    "Б4": "прибавилось пропуска теста", "Б5": "удалён или переименован метод", "П0": "форму проверки не разобрать — всё в ней считается ожидаемым",
    "П1": "изменено тело блока проверки", "П2": "прибавился catch или снят throw в catch", "П3": "изменён метод, не названный подготовкой и не приносящий фактическое",
    "П4": "изменено определение ожидаемого, а определение фактического — не те же вызовы того же получателя, а то, что читает ответ, — не только литералы", "П5": "изменено вне тел методов: заголовок класса, поле, заголовок метода, вложенный класс",
    "П6": "прибавился выход, подмена, поведение в лямбде или анонимном классе", "П7": "убыли обращения к коду проекта", "П8": "изменён тест, который не падал",
    "П10": "разбор файла не уверен", "П11": "затронут адрес стенда", "П12": "оператор читает или меняет то, что читает проверка",
    "П13": "оператор вне места, где менять можно (после первой проверки или внутри рамки)",
    "П14": "через этот помощник идёт проверяемый запрос: правка изменит то, что тест проверяет",
    "П15": "убран или заменён шаг, о котором нельзя доказать, что он ничего не проверяет",
}
CLOSED = "П14"  # the helper through which a checked request goes: a repair does not change it, whoever else it serves (the caller sets the file aside, the person mends it)
MAX_TOKENS = 60_000  # a generated test file is far smaller; a bigger one is not read
MAX_STATEMENTS = 400  # of a method: the alignment of two longer bodies is not made
MAX_BODY = 3_000  # tokens of a body that is compared token by token
MAX_NESTING = 32  # blocks one in another in a method
MAX_HUNKS = 100
MAX_LITERALS = 12  # changed literals that are shown, the rest is counted
MAX_SHOWN = 200
TESTS = {"Test", "ParameterizedTest", "RepeatedTest", "TestFactory", "TestTemplate"}
CHECK_EXACT = {"fail", "verify", "verifyNoMoreInteractions", "verifyNoInteractions", "verifyZeroInteractions", "andExpect", "andExpectAll", "expect", "expectMessage",
               "expectCause", "expectThrows", "assumeTrue", "assumeFalse", "assumeThat", "assumeNotNull", "assumingThat", "assumeNoException", "abort", "until", "untilAsserted",
               "untilTrue", "untilFalse", "untilNotNull", "untilNull", "untilCall", "untilAtomic"}
REST_CHECKS = {"statusCode", "statusLine", "body", "contentType", "content", "time", "header", "headers", "cookie", "cookies", "spec"}
DIRECT_BLOCK = {"assertThrows", "assertThrowsExactly", "assertDoesNotThrow", "assertAll", "assertTimeout", "assertTimeoutPreemptively", "assertThatThrownBy", "assertThatCode",
                "assertThatExceptionOfType", "verify", "until", "untilAsserted", "untilCall"}
JUNIT_EQ = {"assertEquals", "assertNotEquals", "assertArrayEquals", "assertSame", "assertNotSame", "assertIterableEquals", "assertLinesMatch"}
ONE_ARG = {"assertTrue", "assertFalse", "assertNull", "assertNotNull"}
ASSERTJ = {"assertThat", "assertThatObject", "assertThatThrownBy", "assertThatCode", "assertThatExceptionOfType", "assertThatList", "assertThatMap"}
MESSAGES = {"as", "describedAs", "withFailMessage", "overridingErrorMessage"}
MOCKS = {"mock", "spy", "when", "doReturn", "doNothing", "doThrow", "doAnswer", "thenReturn", "thenAnswer", "thenThrow", "MockBean", "MockitoBean", "SpyBean",
         "MockitoSpyBean", "Mock", "Spy", "InjectMocks", "given"}
REFLECTION = {"setField", "setAccessible", "forName", "getDeclaredField", "getDeclaredMethod", "newInstance", "invoke", "ReflectionTestUtils", "ReflectionUtils", "Whitebox",
              "mockStatic", "mockConstruction", "MockedStatic"}  # a field or a class replaced behind the back of the test
EXITS = {"return", "throw", "continue", "break", "yield"}
SKIP_THROWS = ("Skip", "TestSkipped", "TestAborted", "IncompleteExecution", "AssumptionViolated", "Assum")  # an exception that skips a test is no failure of the set-up
CONSTRUCTS = {"try", "catch", "finally", "if", "else", "for", "while", "do", "switch", "->"}
NOT_METHOD = {"if", "for", "while", "switch", "catch", "synchronized", "return", "new", "throw", "else", "try", "do"}
BEFORE_NAME = {".", "new", "=", "(", ",", "return", "->", ":", "?", "!", "+", "&&", "||", "record"}
REQUESTS = frozenset(("get", "post", "put", "patch", "delete", "head", "options", "exchange", "execute", "send", "request", "perform", "postForEntity", "postForObject", "getForEntity", "getForObject", "patchForObject"))  # the calls that send a request: one may become another
HTTP = {"RestAssured", "given", "RequestSpecification", "RestTemplate", "TestRestTemplate", "RestClient", "WebClient", "WebTestClient", "MockMvc", "HttpClient", "CloseableHttpClient",
        "OkHttpClient"}  # what sends a request by its class (``given()`` of RestAssured too)
NODES = {"JsonNode", "ObjectNode", "ArrayNode", "JSONObject", "JSONArray", "JsonObject", "JsonArray"}  # the values of JSON a test fills and reads: they send nothing
FILLS = {"put", "putAll", "putIfAbsent", "add", "addAll", "addProperty", "set", "replace"}  # the calls by which an object is filled with data
SAVES = frozenset(("save", "saveAll", "saveAndFlush", "persist", "persistAndFlush"))  # what these put into the system comes back from it, as after a request
GIVEN = frozenset(("Autowired", "Inject", "PersistenceContext"))  # the framework gives the object
STUBS = frozenset(("Mock", "MockBean", "MockitoBean", "Spy", "SpyBean", "MockitoSpyBean"))  # and this one the test makes up itself
ADDRESS = re.compile(r'"(?:https?://|/|%s/)')  # a literal of an address: a whole one, a path, a format that begins with its base
PLAIN = {"String", "int", "long", "short", "byte", "char", "boolean", "double", "float", "Integer", "Long", "Short", "Byte", "Character", "Boolean", "Double", "Float", "UUID",
         "BigDecimal", "BigInteger", "LocalDate", "LocalDateTime", "Instant", "Duration"}  # a value of these types cannot be changed by what it is passed to: reading it is harmless
COLLECTIONS = {"Map", "HashMap", "LinkedHashMap", "TreeMap", "List", "ArrayList", "LinkedList", "Set", "HashSet", "LinkedHashSet", "TreeSet", "Deque", "ArrayDeque", "StringBuilder", "Properties"}  # the classes of java.util that hold the data of a test
LANGUAGE = {"String", "List", "Set", "Map", "Collections", "Arrays", "Objects", "Optional", "Stream"}  # the classes of the language whose static calls make a value of what they are given
COMPARES = {"equals", "equalsIgnoreCase", "contentEquals", "contains", "containsAll", "containsKey", "containsValue", "startsWith", "endsWith", "matches", "compare",
            "compareTo", "indexOf", "isEqual"}  # the calls that hold a value against another: what stands in one is demanded, it goes nowhere
FAILURES = {"AssertionError", "AssertionFailedError", "ComparisonFailure", "ArrayComparisonFailure", "MultipleFailuresError", "MultipleAssertionsError", "SoftAssertionError",
            "JUnitSoftAssertionError"}  # ``AssertionError`` and what the test libraries make of it
PREPARATION_FAILED = "SetupFailed"  # what a preparation of a generated test throws, an ``AssertionError`` or not: it checks nothing
KEYWORDS = {"return", "new", "throw", "if", "else", "for", "while", "do", "switch", "case", "try", "catch", "finally", "this", "super", "class", "static", "private", "public", "protected",
            "void", "instanceof", "yield", "true", "false", "null"}
LIBS = ("org.junit.", "org.assertj.", "org.hamcrest.", "org.mockito.", "org.springframework.", "io.restassured.", "org.awaitility.", "org.testng.", "org.opentest4j.", "com.jayway.")
JDK = ("java.", "javax.", "jakarta.")  # the classes of the language and of its platform
CHECK_TYPE = re.compile(r"(?:^|\.)(?:(?:[A-Za-z_]\w*)?(?:Check|Checker|Assert|Assertion|Verify|Verifier|Validator|Verification)s?|(?:check|checker|assertion|verifier|validator)s?)\.\w+$")  # ``ApiCheck.status(r, 200)``, ``checks.status(r, 200)``: a call that is no word of a check
CHECK_WORD = re.compile(r"assert|failBecause|(?:expect|should)(?:$|[A-Z])")  # the word a check begins with, of a library the guard knows or not: ``expectStatus``, ``shouldHave``; ``expected(…)`` is a value, ``verifyEmail(…)`` may be a word of the application
LABEL = ("@", "Tag", "(", '"test-skills-finding"', ")")  # the label of the package itself: it may come and go
SURFACE = {"getenv": "env", "getProperty": "env", "setProperty": "env", "ProcessBuilder": "process", "Runtime": "process", "getRuntime": "process", "exit": "process", "halt": "process",
           **dict.fromkeys(REFLECTION, "reflection"), **dict.fromkeys(("Socket", "ServerSocket", "DatagramSocket", "HttpClient", "HttpURLConnection", "URLConnection", "URL"), "net"),
           **dict.fromkeys(("Files", "FileWriter", "FileOutputStream", "FileInputStream", "FileReader", "RandomAccessFile"), "file")}  # what the repair brought in, wherever in the file
OPEN = {"(": ")", "{": "}", "[": "]"}
_FAILED = (RecursionError, IndexError, KeyError, ValueError, TypeError)  # what a file of a model that the reading did not foresee may raise
_ONE = re.compile(r"\s")
_TYPE_KEYWORDS = ("class", "interface", "enum", "record")


Add = Callable[[str, str, int, str], None]  # ``add(rule, key of the method, line, text)``: what a rule says when it refuses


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
    kind: str  # import | method | lifecycle | url | env | process | net | file | reflection | literal
    method: str
    line: int
    text: str


@dataclass(frozen=True)
class Piece:
    kind: str  # import | package | header | field | initializer | constructor | method-header | statement | opaque
    start: int  # the index of its first token
    end: int  # one past its last


class St(NamedTuple):
    text: str
    chain: tuple[str, ...]
    check: bool
    line: int
    end: int
    inner: bool  # a statement of a block that belongs to a check (the lambda of ``assertThrows``)
    lo: int  # the first and the last token of the statement in the body of its method
    hi: int
    head: bool = False  # the head of a block (``if (…)``, ``try (…)``, ``for (…)``): it stands before a ``{``


class M(NamedTuple):
    name: str
    cls: str  # the path of the classes around it: ``T.Inner``
    params: tuple[str, ...]  # the names of the parameters
    ann: tuple[str, ...]
    body: tuple[str, ...]
    at: int  # the index of the first token of the body in the file
    line: int
    test: bool
    hdr: int  # the first token of its header (annotations, modifiers, type, name)
    end: int  # the index of the closing brace


# ---- the lexer: tokens and the line of each ------------------------------------------------------------------------------------------------

def _lex(src: str) -> tuple[list[str], list[int], bool]:
    """``(tokens, the line of each, every literal closed)``: the comments and literals come from the one lexer of Java text (``java_text``)."""
    out: list[str] = []
    at: list[int] = []
    state = [1, 0]  # the line of the last token, the offset to which lines are counted

    def put(text: str, start: int) -> None:
        state[0] += src.count("\n", state[1], start)
        state[1] = start
        out.append(text)
        at.append(state[0])

    ok, pos = True, 0
    code = mask_java_comments(src)  # a comment inside a chain (``reply // why`` + ``.status()``) is a space: the name is one token with or without it
    for kind, start, end, _opening, closing in [*(span for span in java_spans(src) if span[0] != "comment"), ("end", len(src), len(src), 0, 0)]:
        _code(code, pos, start, put, out)
        if kind in ("string", "char", "text"):
            ok = ok and bool(closing)
            put(_ONE.sub("\u00a0", src[start:end]), start)  # the signs of white space inside a literal are one sign: the text is joined and split by spaces later
        elif kind == "name":
            ok = False  # a name in backticks is not Java
        pos = end
        if len(out) > MAX_TOKENS:
            break
    return out, at, ok


def _code(src: str, i: int, n: int, put: object, out: list[str]) -> None:
    """The tokens of the code in ``src[i:n]``: a name with its dots (a line break at a dot of a chain does not change the token), ``->``, ``::``, any other sign alone."""
    while i < n and len(out) <= MAX_TOKENS:
        c = src[i]
        if c.isspace():
            i += 1
        elif c.isalnum() or c in "_$":
            j = i
            while True:
                while j < n and (src[j].isalnum() or src[j] in "_$."):
                    j += 1
                k = j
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


def _match(t: Sequence[str], i: int, open_: str, close: str) -> int:
    depth = 0
    for j in range(i, len(t)):
        depth += (t[j] == open_) - (t[j] == close)
        if depth == 0:
            return j
    return len(t) - 1


def _pairs(t: Sequence[str]) -> dict[int, int]:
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


def _balanced(t: Sequence[str]) -> bool:
    stack: list[str] = []
    for x in t:
        if x in OPEN:
            stack.append(OPEN[x])
        elif x in (")", "}", "]") and (not stack or stack.pop() != x):
            return False
    return not stack


# ---- the file: classes, methods, the skeleton ---------------------------------------------------------------------------------------------

def _annotations(t: Sequence[str], lo: int, hi: int) -> tuple[str, ...]:
    """The annotations between *lo* and *hi* as ``@Name (args)`` by the last segment of the name."""
    found, j = [], lo
    while j < hi:
        if t[j] == "@" and j + 1 < hi:
            e = j + 2
            if e < hi and t[e] == "(":
                e = _match(t, e, "(", ")") + 1
            found.append(f"@{_last(t[j + 1])}" + (" " + " ".join(t[j + 2:e]) if e > j + 2 else ""))
            j = e
        else:
            j += 1
    return tuple(found)


def _classes(t: Sequence[str], pair: dict[int, int]) -> list[tuple[str, int, int, int]] | None:
    """``(name, keyword, open, close)`` of every class, interface, enum and record; None where a header is not read."""
    out = []
    for i, x in enumerate(t):
        if x not in _TYPE_KEYWORDS or (i and t[i - 1] in ("@", ".")):
            continue  # ``@interface``, ``int[].class``
        if x == "record" and not (i + 2 < len(t) and _name(t[i + 1]) and t[i + 2] in ("(", "<")):
            continue  # a name that is no declaration
        if i + 1 >= len(t) or not _name(t[i + 1]) or t[i + 1] in KEYWORDS:
            return None
        j = i + 2
        while j < len(t) and t[j] != "{":
            j = pair[j] + 1 if t[j] == "(" else j + 1
        if j >= len(t):
            return None
        out.append((t[i + 1], i, j, pair[j]))
    return out


def _params(t: Sequence[str], open_i: int, close: int) -> tuple[str, ...]:
    """The names of the parameters of a method: the last word of each group of the list, cut at the commas outside ``()``, ``[]``, ``{}`` and ``<>`` (``Map<String, Object> m``)."""
    groups: list[list[str]] = [[]]
    depth = 0
    for x in t[open_i + 1:close]:
        depth += (x in ("(", "[", "{", "<")) - (x in (")", "]", "}", ">"))
        if x == "," and depth == 0:
            groups.append([])
        else:
            groups[-1].append(x)
    return tuple(g[-1] for g in groups if g)


def _methods(t: Sequence[str], at: Sequence[int], classes: Sequence[tuple[str, int, int, int]], pair: dict[int, int]) -> dict[str, M]:
    out: dict[str, M] = {}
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
                around = sorted((c for c in classes if c[2] < i < c[3]), key=lambda c: c[2])
                cls = ".".join(c[0] for c in around)
                base, n = f"{cls}.{t[i]}", 2
                key = base
                while key in out:  # the same name twice (an overload) keeps apart
                    key, n = f"{base}#{n}", n + 1
                out[key] = M(t[i], cls, _params(t, i + 1, pair[i + 1]), ann, tuple(t[k + 1:end]), k + 1, at[i], any(x[1:].split(" ")[0] in TESTS for x in ann), a + 1, end)
                i = end + 1
                continue
        i += 1
    return out


def _cut(f: _File) -> list[Piece]:
    """The file cut into leaves without a rest: the imports and the package, the headers of the classes, the fields, the initializers, the header of each method with its
    closing brace, the statements of each body (with the braces of its blocks), and one ``opaque`` leaf for what is not cut (the constants of an enum)."""
    marks: list[Piece] = []
    first = min(c[1] for c in f.classes)
    i = 0
    while i < first:
        if f.t[i] in ("import", "package"):
            j = f.t.index(";", i)
            marks.append(Piece(f.t[i], i, j + 1))
            i = j
        i += 1
    for _n, kw, opening, close in f.classes:
        if f.t[kw] == "enum":
            j = opening + 1
            while j < close and f.t[j] != ";":
                j = f.pair[j] + 1 if f.t[j] in OPEN else j + 1
            marks.append(Piece("opaque", opening + 1, j))
    for key, m in f.ms.items():
        marks.append(Piece("constructor" if m.name == m.cls.rsplit(".", 1)[-1] else "method-header", m.hdr, m.at))
        marks.append(Piece("method-header", m.end, m.end + 1))
        at = m.at
        for s in f.stmts(key):
            marks += [Piece("statement", at, m.at + s.lo)] if m.at + s.lo > at else []
            marks.append(Piece("statement", m.at + s.lo, m.at + s.hi + 1))
            at = m.at + s.hi + 1
        marks += [Piece("statement", at, m.end)] if m.end > at else []
    marks = sorted((mark for mark in marks if mark.end > mark.start), key=lambda mark: (mark.start, -mark.end))
    edges = {c[2] for c in f.classes} | {c[3] for c in f.classes}
    out: list[Piece] = []
    at = 0
    for mark in [*marks, Piece("end", len(f.t), len(f.t))]:
        if mark.start < at:
            continue  # inside what an earlier piece holds (a method in the body of an enum constant)
        for a, b in _segments(f.t[at:mark.start]):
            end = at + b + (b < mark.start - at)
            out.append(Piece("header" if at + b in edges or at + b >= mark.start else ("field" if f.t[at + b] == ";" else "initializer"), at + a, end))
        if mark.kind != "end":
            out.append(mark)
        at = mark.end
    return out


def _skeleton(f: _File, skip: frozenset[str] = frozenset()) -> tuple[list[str], list[int]]:
    """The tokens of the leaves that are not statements and not imports, without the labels the package puts and the names a person gives (``@DisplayName``):
    ``(tokens, the index of each in the file)``.  A method in *skip* is left out whole."""
    cut = bytearray(len(f.t))
    for leaf in f.leaves:
        if leaf.kind in ("statement", "import"):
            cut[leaf.start:leaf.end] = b"\x01" * (leaf.end - leaf.start)
    for key in skip:
        m = f.ms[key]
        cut[m.hdr:m.end + 1] = b"\x01" * (m.end + 1 - m.hdr)
    for i, x in enumerate(f.t):
        if x == "@" and _last((f.t[i + 1:i + 2] or [""])[0]) == "DisplayName" and f.t[i + 2:i + 3] == ["("]:
            cut[i:f.pair[i + 2] + 1] = b"\x01" * (f.pair[i + 2] + 1 - i)
        elif tuple(f.t[i:i + len(LABEL)]) == LABEL:
            cut[i:i + len(LABEL)] = b"\x01" * len(LABEL)
    kept = [i for i in range(len(f.t)) if not cut[i]]
    return [_last(f.t[i]) if i and f.t[i - 1] == "@" else f.t[i] for i in kept], kept


def _segments(t: Sequence[str]) -> list[tuple[int, int]]:
    """``(start, the index of the sign that ends it)`` of the segments of a run of members: a segment ends at ``;``, ``{`` or ``}``, but not inside parentheses and not at
    the braces of an array (``= {1, 2}``, ``int[] {1}``); a rest without a sign is ``(start, len)``."""
    out, start, depth, i = [], 0, 0, 0
    while i < len(t):
        x = t[i]
        depth += (x == "(") - (x == ")")
        if x == "{" and depth == 0 and i and t[i - 1] in ("=", "]"):
            i = _match(t, i, "{", "}")
        elif x in (";", "{", "}") and depth == 0:
            out.append((start, i))
            start = i + 1
        i += 1
    return out + ([(start, len(t))] if start < len(t) else [])


def _fields(skeleton: Sequence[str]) -> dict[str, str]:
    """The fields: a segment of the skeleton that ends at ``;`` — the name before ``=`` (or the last one) and the token before it (its type, ``String`` of ``List<String>``'s
    ``>`` is not a type the guard knows)."""
    out: dict[str, str] = {}
    for a, b in _segments(skeleton):
        if b < len(skeleton) and skeleton[b] == ";":
            depth, name, kind = 0, "", ""
            for y in skeleton[a:b]:
                depth += (y == "(") - (y == ")")
                if y == "=" and depth == 0:
                    break
                if _name(y) and depth == 0 and y not in KEYWORDS and "." not in y:
                    name, kind = y, kind if not name else name
            tokens = skeleton[a:b]
            out[name] = tokens[tokens.index(name) - 1] if name and tokens.index(name) else ""
    out.pop("", None)
    return out


class _File:
    """A Java source as the guard reads it."""

    def __init__(self, text: str) -> None:
        self.t, self.at, ok = _lex(text)
        self.bad = ""
        self.pair: dict[int, int] = {}
        self.classes: list[tuple[str, int, int, int]] = []
        self.ms: dict[str, M] = {}
        self.leaves: list[Piece] = []
        self.skeleton: list[str] = []
        self.fields: dict[str, str] = {}
        self.roles: dict[str, list[str] | None] = {}
        self.filled: set[str] | None = None  # the names the file fills with data, read once (``_filled``)
        self.given: set[tuple[str, str]] | None = None  # the names the framework gave, read once (``_givens``)
        self._st: dict[tuple[str, frozenset[str], bool], list[St]] = {}
        self.obscured = java_obscured(text) is not None  # the text reads otherwise than javac reads it: the pieces are made, the guard does not judge such a file
        if not ok:
            self.bad = "литерал не закрыт"
        elif len(self.t) > MAX_TOKENS:
            self.bad = "файл слишком велик для разбора"
        elif not self.t or not _balanced(self.t):
            self.bad = "скобки не сходятся"
        else:
            self.pair = _pairs(self.t)
            self.classes = _classes(self.t, self.pair) or []
            if not self.classes:
                self.bad = "в файле нет класса или заголовок класса не разобран"
            elif self.t[max(c[3] for c in self.classes) + 1:]:
                self.bad = "после последнего класса остались знаки"
            else:
                self.ms = _methods(self.t, self.at, self.classes, self.pair)
        self.named = {m.name: key for key, m in reversed(list(self.ms.items())) if not m.test}  # a method by its name (the first of an overload)
        self.helpers = _helpers(self.ms, lambda body: _check_in(body, frozenset()))
        self.throwers: frozenset[str] = frozenset()  # set by the guard: the methods that only throw a failure, a call of one checks by all it is given
        self.junit4 = "org.junit.Assert" in " ".join(self.t)
        if not self.bad:
            self.leaves = _cut(self)
            self.skeleton, _at = _skeleton(self)
            self.fields = _fields(self.skeleton)
            if self._stray():
                self.bad = "член класса не разобран"

    def _stray(self) -> bool:
        """A segment of the skeleton that begins with a sign no member begins with (``= 1;``)."""
        return any(a < b and self.skeleton[a] not in ("{", "}", ";") and not (_name(self.skeleton[a]) or self.skeleton[a] in ("@", "<", "(", "[")) for a, b in _segments(self.skeleton))

    def stmts(self, key: str, ret: bool = False) -> list[St]:
        """The statements of a method; with *ret* its ``return`` stands where a check stands (a helper that brings the value is read like a failing test)."""
        cache = (key, frozenset(self.helpers), ret)
        if cache not in self._st:
            m = self.ms[key]
            self._st[cache] = _statements(list(m.body), self.at[m.at:m.at + len(m.body)], self, ret)
        return self._st[cache]


def _throwers(f: _File) -> frozenset[str]:
    """The ``void`` methods that fail by their own hand: their body makes an ``AssertionError`` or a class of the file that extends one, or calls such a method.  A method
    that brings a value is none: it sends, parses or prepares, and what it throws says nothing about what it is given."""
    children: dict[str, list[str]] = {}
    for i in range(1, len(f.t) - 1):
        if f.t[i] == "extends":
            children.setdefault(_last(f.t[i + 1]), []).append(f.t[i - 1])
    failures, todo = set(FAILURES), list(FAILURES)
    while todo:  # a queue: «? extends T» of a large file makes thousands of these pairs
        for name in children.get(todo.pop(), ()):
            if name not in failures:
                failures.add(name)
                todo.append(name)
    failures.discard(PREPARATION_FAILED)
    silent = {key: m for key, m in f.ms.items() if "void" in f.t[m.hdr:m.at]}
    return _helpers(silent, lambda body: any(a == "new" and _last(b) in failures for a, b in zip(body, body[1:])))


def _helpers(ms: dict[str, M], holds: Callable[[Sequence[str]], bool]) -> frozenset[str]:
    """The names of the methods whose body *holds* a check, transitively (a queue over the callers: every method is looked at once)."""
    callers: dict[str, set[str]] = {}
    found: set[str] = set()
    for m in ms.values():
        if m.test:
            continue
        if holds(m.body):
            found.add(m.name)
        for i, x in enumerate(m.body[:-1]):
            if m.body[i + 1] == "(":
                callers.setdefault(_last(x), set()).add(m.name)
            elif x == "::":  # ``all.forEach(this::checkOk)`` calls it as surely
                callers.setdefault(m.body[i + 1], set()).add(m.name)
    todo = list(found)
    while todo:
        for name in callers.get(todo.pop(), ()):
            if name not in found:
                found.add(name)
                todo.append(name)
    return frozenset(found)


# ---- the statements and the checks among them ----------------------------------------------------------------------------------------------

def _is_check_word(w: str) -> bool:
    return w in CHECK_EXACT or CHECK_WORD.match(w) is not None


def _check_in(toks: Sequence[str], hs: set[str] | frozenset[str]) -> bool:
    """A statement (or a body) calls a check: an assertion word, a helper of the file, the response part of a RestAssured chain, a BDDMockito ``then(x).should…``."""
    rest = False
    should = max((j for j, y in enumerate(toks) if y.startswith("should")), default=-1)  # once: a ``then(`` is looked at for it again and again
    for i, x in enumerate(toks[:-1]):
        if x == "::" and i:  # a method handed on by a reference is called as surely as one written out
            w = toks[i + 1]
            if _is_check_word(w) or w in hs or CHECK_TYPE.search(f"{toks[i - 1]}.{w}"):
                return True
        if toks[i + 1] != "(":
            continue
        w = _last(x)
        if w in ("then", "expect") and toks[i + 2:i + 3] == [")"]:
            rest = True
        if _is_check_word(w) or w in hs or (rest and w in REST_CHECKS) or CHECK_TYPE.search(x):
            return True
        if w == "then" and toks[i + 2:i + 3] != [")"] and should >= i + 3:
            return True
    return False


def _call_args(toks: Sequence[str], open_i: int) -> tuple[list[list[str]], int]:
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


def _drop_because(toks: list[str]) -> list[str]:
    """``shouldBe(visible.because(label))``: the reason is the text of a failure; one with a call in it stays."""
    for i, x in enumerate(toks[:-1]):
        if _last(x) == "because" and toks[i + 1] == "(" and "(" not in toks[i + 2:(close := _match(toks, i + 1, "(", ")"))]:
            return toks[:i + 2] + _drop_because(toks[close:])
    return toks


def _msg_first(a: Sequence[Sequence[str]], f: _File) -> bool:
    """JUnit 4 puts the message of an assertion first: the file says it uses that (``org.junit.Assert``), or the first argument is a string and the last is not."""
    def text(g: Sequence[str]) -> bool:
        return len(g) == 1 and g[0][:1] == '"'
    return f.junit4 or (text(a[0]) and not text(a[-1]))


def _split(toks: list[str], f: _File) -> tuple[list[str], list[str], str]:
    """``(actual, expected, kind)`` of a check statement: what the test looks at and what it demands; ``kind`` is ``free`` when the actual part is a request that
    stands in the statement of its check (the part before the first word of a check), ``exact`` for the other known forms, empty for a form that is not known (all expected)."""
    should = max((j for j, y in enumerate(toks) if y.startswith("should")), default=-1)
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
            if len(a) == 2 or (len(a) == 3 and not _msg_first(a, f)):
                return toks[:i] + a[1], a[0] + toks[c + 1:], "exact"
            if len(a) == 3:  # JUnit 4: the message comes first
                return toks[:i] + a[2], a[1] + toks[c + 1:], "exact"
            return [], toks, ""
        if w in ONE_ARG:
            a, c = _call_args(toks, i + 1)
            a = a[1:] if len(a) == 2 and _msg_first(a, f) else a
            return toks[:i] + (a[0] if a else []), toks[i:i + 1] + toks[c + 1:], "exact"
        if w == "fail":
            _a, c = _call_args(toks, i + 1)
            return [], toks[:i + 1] + toks[c + 1:], "exact"
        if w in ("andExpect", "andExpectAll", "until", "untilAsserted", "untilTrue", "untilFalse", "untilNotNull", "untilNull", "untilCall"):
            head = x.rpartition(".")[0]  # ``result.andExpect(…)``: the value the test looks at is ``result``
            if head:
                return toks[:i] + [head], [".", w] + toks[i + 1:], "free"
            at = i - 1 if toks[i - 1:i] == ["."] else i  # the dot that joins the check to the request is part of the check
            return toks[:at], toks[at:], "free"
        if w == "then" and toks[i + 2:i + 3] == [")"]:  # RestAssured: the response is what the test demands
            return toks[:i + 3], toks[i + 3:], "free"
        if w == "then" and should >= i + 3:  # BDDMockito
            a, c = _call_args(toks, i + 1)
            return _flat(a), toks[c + 1:], "exact"
        if w == "verify":
            a, c = _call_args(toks, i + 1)
            return (a[0] if a else []), _flat(a[1:]) + toks[c + 1:], "exact"
        if w in f.helpers and w in f.named:
            roles = None if w in f.throwers else _helper_roles(f, w)
            a, c = _call_args(toks, i + 1)
            if roles is None or len(roles) != len(a):
                return [], toks, ""
            return toks[:i] + _flat([g for g, r in zip(a, roles) if r == "A"]), _flat([g for g, r in zip(a, roles) if r == "E"]) + toks[c + 1:], "exact"
    if toks[:1] == ["return"]:  # a helper that brings the value: its ``return`` stands where a check stands; the arguments of the call it returns are free
        a = toks[1:-1] if toks[-1:] == [";"] else toks[1:]
        return a, ["return", ";"], "free" if a[1:2] == ["("] and a[0] != "new" and _name(a[0]) else "exact"
    return [], _drop_because(toks), ""


def _helper_roles(f: _File, name: str) -> list[str] | None:
    """The role of each parameter of a helper that checks: 'E' when it reaches the expected (directly or through a local), else 'A'; a doubt is 'E'."""
    if name in f.roles:
        return f.roles[name]
    f.roles[name] = None  # against a recursion
    if name not in f.named or len(f.roles) > 200:  # a chain of helpers longer than that is not read: the form is not known
        return None
    key = f.named[name]
    params = f.ms[key].params
    stmts = f.stmts(key)
    defs = _definitions(stmts)
    local = _var_roles(stmts, f, key)
    out = []
    for p in params:
        kinds: set[str] = set()
        for i, s in enumerate(stmts):
            if p not in _first(s.text):
                continue
            if s.check:
                a, e, _k = _split(s.text.split(" "), f)
                kinds |= ({"E"} if p in _first(" ".join(e)) else set()) | ({"A"} if p in _first(" ".join(a)) else set())
            else:
                w = next((w for w, d in defs.items() if d == i), None)
                if w is not None and local.get(w):
                    kinds.add(local[w])  # type: ignore[arg-type]
        out.append("E" if "E" in kinds else "A")
    f.roles[name] = out
    return out


def _new_call(toks: Sequence[str], i: int) -> int | None:
    """The index of the ``)`` that closes ``new T<…>(…`` at the token *i*, or None."""
    j = i + 1
    while j < len(toks) and toks[j] != "(" and (_name(toks[j]) or toks[j] in ("<", ">", ",", "?")):
        j += 1
    return _match(toks, j, "(", ")") if j < len(toks) and toks[j] == "(" else None


def _statements(body: list[str], lines: list[int], f: _File, ret: bool = False) -> list[St]:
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

    def direct(toks: list[str]) -> bool:  # the block passed to ``assertThrows(…, () -> {…})`` and its kin belongs to the check
        return any(_last(x) in DIRECT_BLOCK for x in toks)

    out: list[St] = []
    chain: list[str] = []
    owned: list[bool] = []
    cur: list[str] = []
    first_at: list[int] = []
    pending = ""
    i = 0

    def emit(head: bool = False) -> None:
        text = " ".join(cur)
        out.append(St(text, tuple(x for x in chain if x), (bool(owned) and owned[-1]) or _check_in(cur, hs) or (ret and cur[:1] == ["return"]), lines[first_at[0]], lines[first_at[-1]], bool(owned) and owned[-1],
                      first_at[0], first_at[-1], head))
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
        if tok == "{" and cur and (cur[-1] in ("]", "=", ",") or (cur[-1] == ")" and "new" in cur and _new_call(cur, max(i for i, x in enumerate(cur) if x == "new")) == len(cur) - 1)):  # an array initializer, a class made on the spot
            close = pair[i]
            cur.extend(body[i:close + 1])
            first_at.extend(range(i, close + 1))
            i = close + 1
            continue
        if tok == "{":
            head_check = bool(cur) and direct(cur)
            header = " ".join(cur) if pending in ("if", "for", "while", "switch", "catch") else ""
            if cur:
                emit(True)
            frame = header or pending or "block"
            if pending == "try":
                frame = trycatch.get(i, "")
            elif pending == "finally":
                frame = ""
            if len(chain) >= MAX_NESTING:
                raise ValueError("nesting")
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

def _target(toks: Sequence[str]) -> tuple[str, int] | None:
    """``(name, the index of =)`` of ``<type> name = …`` or ``name = …`` at the start of a statement; None for a compare, a compound assignment, a field of something."""
    if "=" not in toks:
        return None
    e = toks.index("=")
    name = toks[e - 1] if e else ""
    if not e or toks[e + 1:e + 2] == ["="] or not _name(name) or "." in name or name in KEYWORDS or toks[0] in KEYWORDS:
        return None
    return (name, e) if e == 1 or _name(toks[e - 2]) or toks[e - 2] in (">", "]") else None


def _definitions(stmts: list[St]) -> dict[str, int]:
    """local → the index of its first ``<type> name =`` or ``name =`` (a simple type is a type too)."""
    out: dict[str, int] = {}
    for idx, s in enumerate(stmts):
        if (found := _target(s.text.split(" "))) and found[0] not in out:
            out[found[0]] = idx
    return out


def _extraction(text: str, v: str) -> bool:
    """``<type> name = v.member(..)``: the right side starts with a member of the variable *v*."""
    toks = text.split(" ")
    if "=" not in toks:
        return False
    rhs = toks[toks.index("=") + 1:]
    return bool(rhs) and "." in rhs[0] and rhs[0].split(".")[0] == v


def _var_roles(stmts: list[St], f: _File, key: str) -> dict[str, str | None]:
    """local → 'E' (frozen) | 'A' (the value a check looks at) | None.  A local that only gives a value out (``int x = v.member(..)``) passes 'A', not 'E', to the
    variable it was taken from where every value of that variable is an answer to a request (``_asked``): the expectation is what the stand issued, the arguments of the set-up that
    issued it may be mended.  Any other value a check is made of is traced to where it is set, and there it stays."""
    defs = _definitions(stmts)
    split = {i: _split(s.text.split(" "), f) for i, s in enumerate(stmts) if s.check}
    used_in: dict[str, list[int]] = {}
    for i, s in enumerate(stmts):
        for h in _first(s.text):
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
                pos |= {"A"} if v in _first(" ".join(a)) else set()
                pos |= {"E"} if v in _first(" ".join(e)) else set()
            elif i in owner:
                pos.add(("def", i))
        if pos:
            role[v] = pos
    out: dict[str, str | None] = {v: None for v in role}
    sets: dict[str, list[list[str]]] = {}  # every value a variable is set to in the body
    for s in stmts:
        toks = s.text.split(" ")
        if found := _target(toks):
            sets.setdefault(found[0], []).append(toks[found[1] + 1:])
    asked: dict[str, bool] = {}
    changed = True
    while changed:  # a fixed point: a definition that is itself frozen or the value a check looks at passes its role on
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
                    kinds.add("A" if out[w] == "E" and _extraction(stmts[p[1]].text, v) and _asked(v, sets, asked, f, key) else out[w])
            new = None if not ok else ("E" if "E" in kinds else "A")
            if new != out[v]:
                out[v] = new
                changed = True
    return out


def _roles_of_locals(stmts: list[St], f: _File, key: str) -> dict[str, str]:
    """statement text → the role of the variable it sets (every statement that sets it, not only the first)."""
    roles = _var_roles(stmts, f, key)
    return {s.text: roles[found[0]] for s in stmts if (found := _target(s.text.split(" "))) and roles.get(found[0])}


def _reads(a: Sequence[str]) -> tuple[set[str], set[str]]:
    """``(the variables the left part of a check is, the variables that only go into a call in it)``: ``reply`` of ``reply.status()``, ``status`` of ``assertThat(status)``;
    ``s`` of ``g(s)``.  Brackets that only group a value, a call that compares it (``r.body().equals(label)``) and one of the language (``String.valueOf(label)``) give
    nothing away: what stands there is read by the check itself."""
    whole: set[str] = set()
    inputs: set[str] = set()
    given: list[bool] = []  # per open bracket: what stands in it only goes into a call
    for i, x in enumerate(a):
        if x == "(":
            called, into = a[i - 1] if i else "", bool(given) and given[-1]
            if called and _name(called) and called not in KEYWORDS:
                if _last(called) in COMPARES:
                    into = False
                elif called.split(".")[0] not in LANGUAGE | PLAIN | {"Math"}:
                    into = True
            given.append(into)
        elif x == ")" and given:
            given.pop()
        head = x.split(".")[0]
        if not _name(head) or head in KEYWORDS:
            continue
        if "." in x:
            if not (head[:1].isupper() and not head.isupper()):
                whole.add(head)
        elif a[i + 1:i + 2] != ["("]:
            (inputs if given and given[-1] else whole).add(head)
    return whole, inputs


def _first(text: str) -> set[str]:
    """The variables a statement uses: the first name of each word that is no call of a method, no keyword and no class (``Assertions.assertEquals``)."""
    toks = text.split(" ")
    return {h for i, x in enumerate(toks) for h in _heads(x)[:1]
            if _name(h) and h not in KEYWORDS and not (h == x and toks[i + 1:i + 2] == ["("]) and not (h != x and h[:1].isupper() and not h.isupper())}


def _plain_text(args: Sequence[str]) -> bool:
    """The arguments of a message are text: string literals, joined by ``+`` or ``,`` — and there is one (``.as()`` is a hole where a message was)."""
    return any(t[:1] == '"' for t in args) and all(t[:1] == '"' or t in (",", "+") for t in args)


def _quiet(toks: list[str], f: _File) -> list[str]:
    """The tokens of a statement without the messages that are plain text: ``.as("one")`` and the string literal a JUnit assertion takes as its message (a message that
    is code is no plain text and stays)."""
    out: list[str] = []
    i = 0
    while i < len(toks):
        if toks[i] in MESSAGES and toks[i + 1:i + 2] == ["("] and out and out[-1] == "." and _plain_text(toks[i + 2:_match(toks, i + 1, "(", ")")]):
            i = _match(toks, i + 1, "(", ")") + 1
            out.pop()
            continue
        out.append(toks[i])
        i += 1
    for i, x in enumerate(out):
        if out[i + 1:i + 2] == ["("] and (_last(x) in JUNIT_EQ or _last(x) in ONE_ARG):
            groups, close = _call_args(out, i + 1)
            need = 3 if _last(x) in JUNIT_EQ else 2
            at = 0 if _msg_first(groups, f) else need - 1
            if len(groups) == need and len(groups[at]) == 1 and groups[at][0][:1] == '"':
                del groups[at]
                kept = [t for k, g in enumerate(groups) for t in ([","] if k else []) + g]
                return out[:i + 2] + kept + out[close:]
            break
    return out


def _skey(s: St, f: _File) -> tuple:
    """What a statement is by, for the alignment of two bodies: the statement as it is; but a check in a chain by the part from its first word of a check on (the request
    before it is a request, judged on its own)."""
    if s.check and not s.inner:
        a, e, kind = _split(s.text.split(" "), f)
        if kind == "free":
            return "c", " ".join(e), s.chain
    return "s", " ".join(_quiet(s.text.split(" "), f)) if s.check else s.text, s.chain, s.check


# ---- what the checks read ---------------------------------------------------------------------------------------------------------------

class _Cone:
    """What the checks of the selected tests read, found in the file before the repair: the names (locals and fields) a check reads and what they were taken
    from, the fields among them, and the methods of the file the value a check looks at leans on."""

    def __init__(self, f: _File, keys: Iterable[str], ret: bool = False, setup: frozenset[str] = frozenset()) -> None:
        self.setup = setup
        self.calls: set[str] = set()  # the words a check calls (a method of the file named so would be called by it)
        self.names: set[str] = set()
        self.expected: set[str] = set()
        self.plain: set[str] = set()  # the names whose type cannot be changed by what they are passed to
        self.direct: set[str] = set()  # the variables a check looks at itself (``status``, ``reply.status()``) and what they are made of
        self.inputs: set[str] = set()  # the variables that only go into a call the check looks at (``g(s)``)
        self.roles: dict[str, dict[str, str]] = {}
        seeds: set[str] = set()
        methods: list[tuple[list[St], dict[str, int]]] = []
        for key in keys:
            st = f.stmts(key, ret)
            self.roles[key] = _roles_of_locals(st, f, key)
            for s in st:
                if s.check:
                    toks = s.text.split(" ")
                    a, e, _kind = _split(toks, f)
                    self.calls |= {_last(x) for x, after in zip(toks, toks[1:]) if after == "(" and _name(x)}
                    self.names |= _first(" ".join(a)) | _first(" ".join(e)) | _first(" ".join(s.chain))  # a message is no name a check reads
                    self.expected |= _first(" ".join(e))
                    whole, inputs = _reads(a)
                    self.direct |= whole
                    self.inputs |= inputs - whole
                    seeds |= {_last(x) for x in a if "." not in x}
            defs = _definitions(st)
            for v, i in defs.items():
                toks = st[i].text.split(" ")
                if toks[toks.index("=") - 2] in PLAIN:
                    self.plain.add(v)
            methods.append((st, defs))
            for text, role in self.roles[key].items():
                if role == "A":
                    seeds |= {x for x in text.split(" ") if "." not in x}
                else:
                    self.expected |= _first(text)
        taken = [(v, _first(st[i].text)) for st, defs in methods for v, i in defs.items()]
        known = -1
        while known < (known := len(self.names) + len(self.expected) + len(self.direct)):  # the names are of all the methods together: one walk over them would hang on its order
            for st, defs in methods:
                self._receivers(st, defs)
            for v, words in taken:
                if words & self.names:  # a local taken from what a check reads is read by it too
                    self.names.add(v)
                if v in self.expected:
                    self.expected |= words
        for key in keys:  # the methods a variable a check looks at is made by are the ones that bring the value
            for s in f.stmts(key, ret):
                found = _target(s.text.split(" "))
                if found and found[0] in self.direct:
                    seeds |= {x for x in s.text.split(" ") if _name(x) and "." not in x}
        self.fields = {n for n in f.fields if n in self.names | self.expected}
        self.plain |= {n for n in self.names | self.expected if f.fields.get(n) in PLAIN}
        self.own_calls: set[str] = set()
        todo = {x for x in seeds if x in f.named}
        while todo:
            name = todo.pop()
            if name in self.own_calls:
                continue
            self.own_calls.add(name)
            body = f.ms[f.named[name]].body
            todo |= {x for i, x in enumerate(body[:-1]) if body[i + 1] == "(" and x in f.named and x not in self.own_calls}


    def _receivers(self, st: list[St], defs: dict[str, int]) -> None:
        """The variables the value a check looks at is made of: what a *direct* variable is taken from — the receiver of its call — is direct too;
        what only goes into the call as an argument (a body, a header) is not."""
        grew = True
        while grew:
            grew = False
            for s in st:
                found = _target(s.text.split(" "))
                if found and found[0] in self.direct:
                    toks = s.text.split(" ")
                    for x in toks[found[1] + 1:]:
                        head = x.split(".")[0]
                        if "." in x and head in defs and head not in self.direct:
                            self.direct.add(head)
                            grew = True


# ---- the table: what a repair may change ------------------------------------------------------------------------------------------------

def _keys_of(f: _File, names: frozenset[str]) -> tuple[set[str], list[str]]:
    """``(the keys of the tests the names select, the names that select none)``: a name is the path of the classes and the method, or the method alone when it is the only one."""
    tests = {key: m for key, m in f.ms.items() if m.test}
    plain = Counter(m.name for m in tests.values())
    keys = {key for key, m in tests.items() if key.split("#")[0] in names or (plain[m.name] == 1 and m.name in names)}
    known = {key.split("#")[0] for key in tests} | {m.name for m in tests.values() if plain[m.name] == 1}
    return keys, sorted(names - known)


def _new_indexes(before: Sequence[str], after: Sequence[str], first: Container[int] = ()) -> list[int]:
    """The indexes of the tokens *after* has more of than *before* (each token as many times as it grew: of equal ones those of *first*, then from the end — the new ones come last
    in a pass over the body; one pass, no alignment of two long bodies)."""
    extra = Counter(after) - Counter(before)
    out: list[int] = []
    for i in sorted(range(len(after) - 1, -1, -1), key=lambda i: i not in first):
        if extra[after[i]] > 0:
            extra[after[i]] -= 1
            out.append(i)
    return sorted(out)


def _on_new_lines(f: _File, m: M, g: _File, other: M) -> set[int]:
    """The indexes in the body of *m* (of the file *f*) of the tokens on a line the body of *other* does not have: where a person is shown a token that stands in the method twice."""
    def lines(file: _File, method: M) -> dict[int, list[str]]:
        rows: dict[int, list[str]] = {}
        for j, x in enumerate(method.body):
            rows.setdefault(file.at[method.at + j], []).append(x)
        return rows

    had = {tuple(row) for row in lines(g, other).values()}
    came = {at for at, row in lines(f, m).items() if tuple(row) not in had}  # a line once, not once for each token of it: a method may stand on one long line
    return {j for j in range(len(m.body)) if f.at[m.at + j] in came}


def _anonymous(toks: Sequence[str], i: int) -> bool:
    """``new T<…>(…) {`` with a body: a class made on the spot (an empty body, ``{ }``, is a type and no behaviour)."""
    close = _new_call(toks, i) if toks[i] == "new" else None
    return close is not None and toks[close + 1:close + 2] == ["{"] and toks[close + 2:close + 3] != ["}"]


def _bad_token(toks: Sequence[str], new: Iterable[int], own: Iterable[str], exits: bool = True) -> tuple[str, str] | None:
    """The first new token that leaves the test, substitutes the code under test, puts behaviour in a lambda or an anonymous class, or is a check: ``(rule, token)``."""
    for i in new:
        x = toks[i]
        w = _last(x)
        if (exits and x in EXITS) or (w in ("exit", "halt") and "." in x):
            return "П6", x
        if x in ("->", "::") or _anonymous(toks, i) or w in REFLECTION or REFLECTION & set(x.split(".")):
            return "П6", x
        if w in MOCKS and w not in own and not (w in ("when", "given") and toks[i + 1:i + 3] == ["(", ")"]):
            return "П6", x
        if toks[i + 1:i + 2] == ["("] and (_is_check_word(w) or CHECK_TYPE.search(x)):
            return "Б1", x
    return None


def _tail_return_only(toks: Sequence[str]) -> int | None:
    """The index of the one ``return`` that ends a body (``… return x;``), or None."""
    if not toks or toks[-1] != ";":
        return None
    at = max((i for i, x in enumerate(toks) if x == "return"), default=-1)
    return at if at >= 0 and toks[at:].count(";") == 1 else None


def _known(toks: list[str], f: _File) -> bool:
    """A check statement the guard knows: a form it splits, or a call of an ``assert…`` word (frozen whole, ``assertThrows``); not a word of some other DSL (``expect(201)``)."""
    return bool(_split(toks, f)[2]) or any(_last(x).startswith("assert") and toks[i + 1:i + 2] == ["("] for i, x in enumerate(toks))


def _guard(fb: _File, fa: _File, selected: frozenset[str], main_types: frozenset[str], stand_env: str | None, setup: frozenset[str]) -> list[Violation]:
    checking = fb.helpers  # the methods with a word of a check: the body of one is judged as the body of a test
    fb.throwers = fa.throwers = (_throwers(fb) | _throwers(fa)) - checking - setup
    fb.helpers, fa.helpers = checking | fb.throwers, fa.helpers | checking | fa.throwers  # a check that the file after the repair calls through a helper of the file before is still a check
    out: list[Violation] = []

    def add(rule: str, key: str, line: int, text: str) -> None:
        out.append(Violation(rule, key.split("#")[0].rpartition(".")[2], line, " ".join(text.split())[:120]))

    keys, unknown = _keys_of(fb, selected)
    if unknown:
        return [Violation("П10", "", 0, "в файле нет теста с именем: " + ", ".join(unknown[:3]))]
    mended = {k for k, m in fb.ms.items() if not m.test and m.name in checking and k in fa.ms and fa.ms[k].body != m.body}  # the helpers that check and were touched
    for key in sorted(keys | mended):
        if len(fb.stmts(key)) > MAX_STATEMENTS:
            return [Violation("П10", key.split("#")[0].rpartition(".")[2], fb.ms[key].line, "в методе слишком много операторов для сравнения")]
    for key in sorted(keys):
        if not any(s.check and _known(s.text.split(" "), fb) for s in fb.stmts(key)):
            return [Violation("П10", key.split("#")[0], fb.ms[key].line, "в упавшем тесте нет проверки, которую охранник узнаёт")]
    new_keys = frozenset(k for k in fa.ms if k not in fb.ms)
    gone = frozenset(k for k in fb.ms if k not in fa.ms)
    for key in sorted(gone):
        add("Б5", key, fb.ms[key].line, f"нет метода {key.split('#')[0]}")
    cone = _Cone(fb, keys | mended, False, setup)
    _imports_rules(fb, fa, cone, add)
    skeleton_before, at_before = _skeleton(fb, gone)
    skeleton_after, at_after = _skeleton(fa, new_keys)
    if skeleton_before != skeleton_after:
        d = next((i for i, (x, y) in enumerate(zip(skeleton_before, skeleton_after)) if x != y), min(len(skeleton_before), len(skeleton_after)))
        window = skeleton_before[max(0, d - 8):d + 8] + skeleton_after[max(0, d - 8):d + 8]
        add("Б3" if "@" in window else "П5", "", fa.at[at_after[min(d, len(at_after) - 1)]] if at_after else 0, " ".join(skeleton_after[d:d + 10]))
    for key, mb in fb.ms.items():
        ma = fa.ms.get(key)
        if ma is None or ma.body == mb.body:
            continue
        if mb.test:
            if key not in keys:
                add("П8", key, mb.line, f"изменён тест {mb.name}, который не падал")
            else:
                _test_rules(key, fb, fa, cone, add)
            _common_rules(key, mb, ma, fb, fa, main_types, stand_env, add)
            continue
        if mb.name in checking:
            _test_rules(key, fb, fa, cone, add)
            _common_rules(key, mb, ma, fb, fa, main_types, stand_env, add)
        elif any(a.startswith(("@Before", "@After")) for a in mb.ann):
            add("П3", key, mb.line, f"изменён метод жизненного цикла: {mb.name}")
        elif mb.name in setup:  # a method the automation names a set-up is free in its body: it prepares one case
            _body_rules(key, mb, ma, fb, fa, cone, add)
            _common_rules(key, mb, ma, fb, fa, main_types, stand_env, add)
        elif mb.name in cone.own_calls:  # any other the value of a check comes from is the helper through which the checked request goes (``send``, ``user``, a builder of the address): closed whole
            add(CLOSED, key, mb.line, f"помощник {mb.name}")
        else:
            add("П3", key, mb.line, f"изменён метод, не названный подготовкой и не приносящий фактическое: {mb.name}")
    for key in sorted(new_keys):
        _new_method_rules(key, fa.ms[key], fb, fa, cone, add)
    return out


def _common_rules(key: str, mb: M, ma: M, fb: _File, fa: _File, main_types: frozenset[str], stand_env: str | None, add: Add) -> None:
    if main_types:
        lost = Counter(h for x in mb.body for h in _heads(x) if h in main_types) - Counter(h for x in ma.body for h in _heads(x) if h in main_types)
        if lost:
            add("П7", key, mb.line, f"убыли обращения к коду проекта: {sorted(lost)}")
    if stand_env and f'"{stand_env}"' in mb.body:
        add("П11", key, mb.line, f"изменён метод, читающий адрес стенда ({stand_env})")


def _imports(f: _File) -> Counter:
    first = min((c[1] for c in f.classes), default=len(f.t))
    return Counter(" ".join(f.t[i + 1:f.t.index(";", i)]) for i, x in enumerate(f.t[:first]) if x == "import" and ";" in f.t[i:])


def _taken_over(fb: _File, fa: _File) -> list[tuple[str, str]]:
    """``(import, package)`` of each import a repair adds that takes a name over: the file used a class of that simple name, and it imports a package of the project
    whole (``com.app.http.*``), so the name may have meant the class of that package.  No name is taken over by a class of the language or of a library, by one of that
    very package, or where the file has the name as a variable."""
    before = _imports(fb)
    whole = {x.split(" ")[0].rstrip(".") for x in before if x.endswith("*") and not x.startswith("static ")}
    project = sorted(w for w in whole if not f"{w}.".startswith(LIBS + JDK))
    if not project:
        return []
    last = max(i for i, x in enumerate(fb.t) if x == "import")
    rest = fb.t[fb.t.index(";", last) + 1:]
    heads = {x.split(".")[0] for x in rest}
    variables = {x for p, x, n in zip(rest, rest[1:], rest[2:])
                 if n in ("=", ";", ",", ")", ":") and (p in (">", "]") or _name(p) and p not in KEYWORDS and p not in ("extends", "implements", "instanceof"))}
    out = []
    for text in sorted((_imports(fa) - before).elements()):
        package, _, name = text.rpartition(".")
        if text.startswith("static ") or text.endswith("*") or text.startswith(LIBS + JDK) or package in whole:
            continue
        if name in heads - variables:
            out.append((text, project[0]))
    return out


def _imports_rules(fb: _File, fa: _File, cone: _Cone, add: Add) -> None:
    """An import goes through; a static one only if no check reads its name, and none is taken away that a check reads."""
    read = {_last(x) for s in (s for k in fb.ms for s in fb.stmts(k) if s.check) for x in s.text.split(" ")}
    for text in sorted((_imports(fa) - _imports(fb)).elements()):
        name = _last(text.split(" ")[-1])
        if text.startswith("static ") and not text[7:].startswith(LIBS) and (name == "*" or _is_check_word(name) or name in read or name in cone.names or name in _own_calls(fb)):
            add("Б2", "", 0, f"проверка подменена статическим импортом: {text}")
    old_names = {_last(x.split(" ")[-1]): x for x in _imports(fb) if not x.endswith("*")}
    for text in sorted((_imports(fa) - _imports(fb)).elements()):
        name = _last(text.split(" ")[-1])
        if name in old_names and old_names[name] != text and not text.endswith("*"):
            add("Б2", "", 0, f"имя {name} теперь из другого пакета: {old_names[name]} → {text}")
    for text, package in _taken_over(fb, fa):
        add("Б2", "", 0, f"имя {_last(text)} могло значить класс пакета {package}, теперь: {text}")
    for text in sorted((_imports(fb) - _imports(fa)).elements()):
        name = _last(text.split(" ")[-1])
        if text.startswith("static ") and (name == "*" or name in read or _is_check_word(name)):
            add("Б2", "", 0, f"убран статический импорт, на который опирается проверка: {text}")


def _assigned(toks: Sequence[str]) -> list[str]:
    """The names a statement changes: the left of ``=`` and of ``+=``, ``-=`` …, the operand of ``++`` and ``--`` (``this.x`` is ``x``; of ``a.b = 1`` it is ``a``)."""
    out: list[str] = []
    for i, x in enumerate(toks):
        target = ""
        if x == "=" and i and toks[i - 1] not in ("=", "!", "<", ">") and toks[i + 1:i + 2] != ["="]:
            j = i - 2 if toks[i - 1] in ("+", "-", "*", "/", "%", "&", "|", "^") and i > 1 else i - 1
            while j > 0 and toks[j] == "]":  # ``a[i] = …``: the array
                j = max(k for k in range(j) if toks[k] == "[") - 1
            target = toks[j] if j >= 0 else ""
        elif x in ("+", "-") and toks[i + 1:i + 2] == [x]:
            target = toks[i - 1] if i and _name(toks[i - 1]) else (toks[i + 2] if _name((toks[i + 2:i + 3] or [""])[0]) else "")
        if target and _name(target):
            out.append(target.removeprefix("this.").split(".")[0])
    return out


def _touches(toks: Sequence[str], names: Iterable[str], plain: Iterable[str] = ()) -> Counter:
    """How often each of *names* is met in the tokens: every use of one that may be changed by what it is passed to, and every assignment to any."""
    names, plain = set(names), set(plain)
    heads = Counter(x.removeprefix("this.").split(".")[0] for x in toks if x.removeprefix("this.").split(".")[0] in names and (x.removeprefix("this.") != x.removeprefix("this.").split(".")[0] or x not in plain))
    return heads + Counter(f"={h}" for h in _assigned(toks) if h in names)


def _exits(toks: Sequence[str], thrown: Iterable[str]) -> Counter:
    """The ways out of a body that count against it: a bare ``return``, a ``return`` of a literal, a ``throw`` of anything the file did not throw before (or of what skips a
    test), ``break``, ``continue``, ``yield``.  ``return created.id();`` and ``throw new SetupFailed(…)`` where the file threw ``SetupFailed`` before are no new way out."""
    thrown = set(thrown)
    out: Counter = Counter()
    for i, x in enumerate(toks):
        if x not in EXITS:
            continue
        if x == "return" and not (toks[i + 1:i + 2] == [";"] or (toks[i + 2:i + 3] == [";"] and (toks[i + 1][:1] in "\"'0123456789" or toks[i + 1] in ("true", "false", "null")))):
            continue
        if x == "throw" and toks[i + 1:i + 2] == ["new"] and _last(toks[i + 2]) in thrown and not _last(toks[i + 2]).startswith(SKIP_THROWS):
            continue
        out[x] += 1
    return out


def _body_rules(key: str, mb: M, ma: M, fb: _File, fa: _File, cone: _Cone, add: Add) -> None:
    """A method of the set-up: anything but what leaves, substitutes, checks, or touches a field a check reads."""
    tb, ta = list(mb.body), list(ma.body)
    if max(len(tb), len(ta)) > MAX_BODY:
        add("П10", key, mb.line, "тело метода слишком велико для сравнения")
        return
    new = _new_indexes(tb, ta)
    found = _bad_token(ta, new, fa.named, exits=False)
    if found is None:
        thrown = {_last(fb.t[i + 2]) for i, x in enumerate(fb.t) if x == "throw" and fb.t[i + 1:i + 2] == ["new"] and i + 2 < len(fb.t)}
        before = _exits(tb, thrown)
        found = next((("П6", w) for w, n in _exits(ta, thrown).items() if n > before[w]), None)
    if found is not None:
        add(found[0], key, ma.line, f"{mb.name}: {found[1]}")
    if touched := _touches(ta, cone.fields) - _touches(tb, cone.fields):
        add("П12", key, ma.line, f"{mb.name}: {sorted(touched)[0]}")
    if ta.count("catch") > tb.count("catch") or ta.count("throw") < tb.count("throw"):
        add("П2", key, ma.line, f"{mb.name}: прибавился catch или снят throw")


def _own_calls(f: _File) -> dict[str, set[int | None]]:
    """The calls with no receiver (``send(x)``, ``this.send(x)``, ``super::send``) by their name, with the numbers of their arguments (None: a reference, any number): the ones a method or
    a static import that comes with a repair can take over."""
    out: dict[str, set[int | None]] = {}
    headers = {i for m in f.ms.values() for i in range(m.hdr, m.at)}
    for i, x in enumerate(f.t[:-1]):
        if i in headers:
            continue
        name = x.removeprefix("this.").removeprefix("super.")
        if x == "::" and f.t[i - 1] in ("this", "super"):
            out.setdefault(f.t[i + 1], set()).add(None)
        elif f.t[i + 1] == "(" and _name(name) and "." not in name and name not in NOT_METHOD and f.t[i - 1:i] not in (["."], ["new"], ["@"]):
            out.setdefault(name, set()).add(len(_call_args(f.t, i + 1)[0]))
    return out


def _may_mean(f: _File, m: M, many: bool) -> bool:
    """A call the file had may mean the new method *m* (*many*: it takes a list of any length): it hides one of the parent class, or is chosen over the overload that was called."""
    counts = _own_calls(f).get(m.name, set())
    return bool(counts) and (None in counts or many or len(m.params) in counts)


def _new_method_rules(key: str, m: M, fb: _File, fa: _File, cone: _Cone, add: Add) -> None:
    """A new method: private, no annotation, a name no check reads, no way out but the one ``return`` that ends it, nothing a check reads."""
    if "private" not in fa.t[m.hdr:m.at] or m.ann:
        add("П5", key, m.line, f"новый метод {m.name} не private или с аннотацией")
        return
    many = any(x.endswith("...") for x in fa.t[m.hdr:m.at])
    moved = m.name in _own_calls(fb) and _may_mean(fa, m, many)  # a call of the file the repair sends over to a new overload
    if _is_check_word(m.name) or m.name in cone.calls or m.name in fb.helpers or moved or _may_mean(fb, m, many):
        add("Б2", key, m.line, f"в файле появился метод с именем, которое читает проверка: {m.name}")
        return
    body = list(m.body)
    tail = _tail_return_only(body)
    new = [i for i in range(len(body)) if i != tail]
    if (found := _bad_token(body, new, fa.named)) is not None:
        add(found[0], key, m.line, f"{m.name}: {found[1]}")
    if touched := _touches(body, cone.fields):
        add("П12", key, m.line, f"{m.name}: {sorted(touched)[0]}")
    if "catch" in body:
        add("П2", key, m.line, f"{m.name}: catch")


def _declared(s: St) -> str | None:
    """The name a statement sets (``<type> name = …`` or ``name = …``), or None."""
    found = _target(s.text.split(" "))
    return found[0] if found else None


def _test_rules(key: str, fb: _File, fa: _File, cone: _Cone, add: Add, ret: bool = False) -> None:
    """The statements of a failing test, aligned: what is equal stays; every difference has to be one of the allowed ones.  With *ret* a helper that brings the value is read
    so, its ``return`` where a check stands."""
    sb, sa = fb.stmts(key, ret), fa.stmts(key, ret)
    m = fb.ms[key]
    if len(sa) > MAX_STATEMENTS:  # the file before was counted at the start
        add("П10", key, m.line, "в тесте слишком много операторов для сравнения")
        return
    roles = cone.roles[key]
    first_before = next((i for i, s in enumerate(sb) if s.check), len(sb))
    first_after = next((i for i, s in enumerate(sa) if s.check), len(sa))
    ops = [op for op in SequenceMatcher(None, [_skey(s, fb) for s in sb], [_skey(s, fa) for s in sa], autojunk=False).get_opcodes()]
    if sum(op[0] != "equal" for op in ops) > MAX_HUNKS:
        add("П10", key, m.line, "правок в тесте слишком много")
        return
    own = fa.named
    read = _read_by_checks(sb, fb, key)
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            for d, a in zip(range(i1, i2), range(j1, j2)):
                if sb[d].check and not sb[d].inner:
                    _request_rules(key, sb[d], sa[a], fb, fa, own, add, sa)
            continue
        deleted, inserted = list(range(i1, i2)), list(range(j1, j2))
        paired: set[int] = set()
        standing: set[int] = set()  # the statements that stand for one that may be a check
        for d in deleted:
            s = sb[d]
            role = roles.get(s.text)
            if s.check:
                add("П1" if s.inner else ("П0" if not _split(s.text.split(" "), fb)[2] else "Б1"), key, s.line, s.text)
            elif role == "E":
                add("П4", key, s.line, s.text)
            elif role == "A":
                name = _declared(s)
                mate = next((a for a in inserted if a not in paired and name is not None and _declared(sa[a]) == name), None)
                if mate is None:
                    add("П4", key, s.line, s.text)
                else:
                    paired.add(mate)
                    _definition_rules(key, s, sa[mate], "whole" if name in cone.direct else ("input" if name in cone.inputs else ""), cone, fa, add)
            elif (s.chain or s.head or d > first_before) and (mate := _same_step(s, d, sa, inserted, paired, cone, own)) is not None:
                paired.add(mate)
            elif s.chain or s.head or d > first_before:
                add("П13", key, s.line, s.text)
            elif _feeds(s, fb, key, read):
                add("П12", key, s.line, s.text)
            elif not _checks_nothing(s, fb, key):
                if (mate := next((a for a in inserted if a not in standing and not sa[a].chain and _same_calls(_judged(s, fb, key), _judged(sa[a], fa, key))), None)) is None:
                    add("П15", key, s.line, s.text)
                else:
                    standing.add(mate)  # not in *paired*: it is judged below as any statement that came
        for a in inserted:
            if a in paired:
                continue
            s = sa[a]
            if s.check:
                add("Б1", key, s.line, s.text)
            elif s.chain or s.head or a > first_after:
                add("П13", key, s.line, s.text)
            else:
                _free_rules(key, s, cone, sb, own, add)


def _type_of(f: _File, key: str, name: str, ends: tuple[str, ...] = ("=", ";", ":")) -> str | None:
    """The class a variable of the method *key* (a local, else a field) is declared of: ``Map`` of ``Map<String, Object> body = …``, ``ArticleCleanup`` of ``var cleanup = new ArticleCleanup(…)``;
    None where it is not declared in the file, or declared of two classes.  *ends*: what stands after a declared name."""
    for toks in (f.ms[key].body, f.skeleton):
        found = set()
        for i, x in enumerate(toks[:-1]):
            if x != name or toks[i + 1] not in ends or i == 0:
                continue
            j = i - 1
            if toks[j] == ">":
                depth = 0
                while j >= 0:
                    depth += (toks[j] == ">") - (toks[j] == "<")
                    j -= 1
                    if depth == 0:
                        break
            if j < 0 or not _name(toks[j]) or toks[j] in KEYWORDS:
                continue  # a new value of a variable, no declaration
            found.add(_made_by(list(toks[i + 1:i + 4])) if toks[j] == "var" else _last(toks[j]))
        if found:
            return found.pop() if len(found) == 1 else None
    return None


def _made_by(toks: list[str]) -> str | None:
    """What ``var name = …`` (*toks* from the ``=``) is made by: the class of ``new T(…)`` or of ``T.make(…)``, the word of ``given()``; None for anything else."""
    if len(toks) < 3 or toks[0] != "=":
        return None
    if toks[1] == "new":
        return _last(toks[2])
    head = toks[1].partition(".")[0]
    return head if head[:1].isupper() or head == "given" and toks[2] == "(" else None


def _is_text(g: Sequence[str], f: _File, key: str) -> bool:
    """An argument that can only be the text of a message: a literal, a sum with one, ``() -> …``, a variable declared a ``String`` — a tolerance (``assertEquals(5.0, x, near)``) is none."""
    if len(g) == 1:
        return g[0][:1] == '"' or _type_of(f, key, g[0].removeprefix("this.")) == "String"
    depth = 0
    for i, x in enumerate(g):
        depth += (x in ("(", "[", "{")) - (x in (")", "]", "}"))
        if depth == 0 and x[:1] == '"' and "+" in (*g[i + 1:i + 2], *g[max(i - 1, 0):i]):
            return True
    return list(g[:2]) == ["(", ")"]


def _without_messages(toks: Sequence[str], f: _File, key: str) -> list[str]:
    """The tokens of a check without the arguments that are only its message: of a JUnit assertion, of ``assertThat(reason, actual, matcher)``, of ``as``, ``withFailMessage``, ``because``."""
    cut: set[int] = set()
    for i, x in enumerate(toks[:-1]):
        w = _last(x)
        need = 3 if w in JUNIT_EQ or w == "assertThat" else 2 if w in ONE_ARG else 0
        said = w == "because" or w in MESSAGES and toks[i - 1:i] == ["."]
        if toks[i + 1] != "(" or not (need or said):
            continue
        groups, close = _call_args(toks, i + 1)
        if said:
            cut |= set(range(i + 2, close)) if groups and _is_text(groups[0], f, key) else set()
        elif len(groups) == need:
            first, last = _is_text(groups[0], f, key), _is_text(groups[-1], f, key)
            if first and (f.junit4 or w == "assertThat" or not last):
                cut |= set(range(i + 2, i + 2 + len(groups[0])))
            elif last and not f.junit4 and w != "assertThat" and (not first or "org.junit.jupiter" in " ".join(f.t)):
                cut |= set(range(close - len(groups[-1]), close))
    return [x for i, x in enumerate(toks) if i not in cut]


def _read_by_checks(stmts: Sequence[St], f: _File, key: str) -> set[str]:
    """The variables the checks of a body read, and what their values are read out of: ``errors`` of ``int found = errors.size();`` or ``String.join(",", errors)`` where a check reads
    ``found``.  What goes into a request (``send(body)``) is not among them: the test asks by it, the check does not look at it.
    Nor is what only stands in the message of a check."""
    read = set().union(*(_first(" ".join(_without_messages(s.text.split(" "), f, key))) | _first(" ".join(s.chain)) for s in stmts if s.check))
    grew = True
    while grew:
        grew = False
        for s in stmts:
            toks = s.text.split(" ")
            if (found := _target(toks)) is None or found[0] not in read:
                continue
            rhs = toks[found[1] + 1:]
            out = {x.removeprefix("this.").split(".")[0] for i, x in enumerate(rhs) if "." in x[1:] and _name(x) and not _sends(rhs, i, f, key)}
            if len(rhs) == 2 or rhs[0].split(".")[0] in LANGUAGE or rhs[0] == "new" and _last(rhs[1]) in COLLECTIONS:  # another name, or a value the language makes of it
                out |= _first(" ".join(rhs))
            if new := {x for x in out if x not in KEYWORDS and (not x[:1].isupper() or x.isupper())} - read:
                read |= new
                grew = True
    return read


def _sends(rhs: Sequence[str], at: int, f: _File, key: str) -> bool:
    """The call *rhs[at]* is proven to send a request: what it is called on is of a class of an HTTP library, or it asks by an address and is called on nothing the file fills with data.
    Its receiver is then how the value is asked for, and a repair may set it up otherwise.  Not proven — it sends nothing: what the receiver holds is data of the check
    (``expected.get("name")``, ``expected.get("/name")`` after ``expected.put("/name", "Ann")``)."""
    receiver, _dot, name = rhs[at].removeprefix("this.").rpartition(".")
    if name not in REQUESTS:
        return False
    kind = _type_of(f, key, receiver, ("=", ";", ":", ",", ")")) or receiver  # a parameter of the test is declared too; ``RestAssured.get`` is the class itself
    if kind in HTTP or kind in COLLECTIONS | NODES:
        return kind in HTTP
    if at + 1 >= len(rhs) or rhs[at + 1] != "(" or (receiver and _filled(f, receiver)):
        return False
    args = _call_args(rhs, at + 1)[0]
    return bool(args) and _by_address(args[0], f, key, set())


def _set_to(f: _File, key: str, name: str) -> Iterable[Sequence[str]]:
    """What the method *key* and the fields of the file set *name* to: the tokens after its ``=``, to the end of the statement."""
    for toks in (f.ms[key].body, f.skeleton):
        for i in range(len(toks) - 2):
            if toks[i] == name and toks[i + 1] == "=" and toks[i + 2] != "=":
                end, depth = i + 2, 0
                while end < len(toks) and (depth or toks[end] != ";"):
                    depth += (toks[end] in OPEN) - (toks[end] in OPEN.values())
                    end += 1
                yield toks[i + 2:end]


def _by_address(toks: Sequence[str], f: _File, key: str, seen: set[str]) -> bool:
    """An expression holds an address: a literal of one (``ADDRESS``) in it — in a sum, a ``String.format``, a ``URI.create`` — or in what a name of it is set to."""
    for x in toks:
        if ADDRESS.match(x):
            return True
        name = x.removeprefix("this.")
        if _name(name) and "." not in name and name not in seen and len(seen) < 8:
            seen.add(name)
            if any(_by_address(value, f, key, seen) for value in _set_to(f, key, name)):
                return True
    return False


def _filled(f: _File, receiver: str) -> bool:
    """The file fills *receiver* with data: a ``put``, an ``add`` or a constructor on it is given a value that is no address.  Such an object sends nothing, whatever its keys look like."""
    if f.filled is None:
        f.filled = set()
        for i, x in enumerate(f.t[:-1]):
            owner, _dot, method = x.removeprefix("this.").rpartition(".")
            if owner and method in FILLS and f.t[i + 1] == "(":
                target, opened = owner, i + 1
            elif x == "=" and f.t[i + 1] == "new" and "(" in f.t[i + 2:i + 12]:
                target, opened = f.t[i - 1].removeprefix("this."), f.t.index("(", i + 2)
            else:
                continue
            if any(len(g) == 1 and (g[0][:1] in "\"'0123456789" or g[0] in ("true", "false")) and not ADDRESS.match(g[0]) for g in _call_args(f.t, opened)[0]):
                f.filled.add(target)
    return receiver in f.filled


def _marks(toks: Sequence[str], at: int) -> set[str]:
    """The annotations of the declaration whose name stands at *toks[at]*."""
    found: set[str] = set()
    depth, j = 0, at - 1
    while j >= 0 and (depth or toks[j] not in ("(", ";", "{", "}", ",")):
        depth += (toks[j] in (")", ">", "]")) - (toks[j] in ("(", "<", "["))
        if toks[j] == "@" and not depth:
            found.add(_last(toks[j + 1]))
        j -= 1
    return found


def _givens(f: _File) -> set[tuple[str, str]]:
    """``(method, name)`` of a parameter and ``("", name)`` of a field that the framework gave: annotated so, or a parameter of the constructor of a test class (and the field it is set
    to).  Not a stub, not of a type the file stubs, and set nowhere else: what a test puts there itself is its own."""
    tests = {key.split("#")[0].rpartition(".")[0] for key, m in f.ms.items() if m.test}
    given: dict[tuple[str, str], str] = {}  # → the type it is declared of
    stubbed: set[str] = set()
    for i in range(1, len(f.skeleton) - 1):
        name = f.skeleton[i]
        if name in f.fields and f.skeleton[i + 1] in (";", "="):
            marks = _marks(f.skeleton, i)
            if marks & STUBS:
                stubbed.add(f.fields[name])
            elif marks & GIVEN:
                given["", name] = f.fields[name]
    from_constructor: set[int] = set()  # where a field is set to what the constructor was given
    for key, m in f.ms.items():
        owner = key.split("#")[0].rpartition(".")[0]
        built = m.name == owner.rpartition(".")[2] and owner in tests
        params, set_to = set(m.params), {}
        for i in range(m.at, m.at + len(m.body) - 2) if built else ():
            if f.t[i + 1] == "=":
                set_to.setdefault(f.t[i + 2], []).append(i)
        for j in range(m.hdr, m.at - 1):
            name = f.t[j]
            if name not in params or f.t[j + 1] not in (",", ")"):
                continue
            marks, kind = _marks(f.t, j), _last(f.t[j - 1])
            if marks & STUBS:
                stubbed.add(kind)
            elif built or marks & GIVEN:
                given[key, name] = kind
                for i in set_to.get(name, ()):
                    given["", f.t[i].removeprefix("this.")] = kind
                    from_constructor.add(i)
    for i, x in enumerate(f.t[:-2]):
        if (_last(x) in ("mock", "spy") or f.t[i - 1] == "@" and _last(x) in STUBS) and f.t[i + 1] == "(":
            stubbed |= {_last(y.removesuffix(".class")) for y in f.t[i + 2:f.pair.get(i + 1, i + 2)] if y.endswith(".class")}
    anew = {x.removeprefix("this.") for i, x in enumerate(f.t[:-2]) if f.t[i + 1] == "=" and f.t[i + 2] != "=" and i not in from_constructor}
    return {key for key, kind in given.items() if kind not in stubbed and key[1] not in anew}


def _saves(toks: Sequence[str], at: int, f: _File, key: str) -> bool:
    """The call *toks[at]* saves through an object the framework gave: ``owners.save(…)``, ``em.persist(…)``."""
    receiver, _dot, method = toks[at].removeprefix("this.").rpartition(".")
    if method not in SAVES or not receiver or "." in receiver or at + 1 >= len(toks) or toks[at + 1] != "(":
        return False
    if f.given is None:
        f.given = _givens(f)
    return (key if receiver in f.ms[key].params else "", receiver) in f.given


def _issues(toks: Sequence[str], at: int, f: _File, key: str, seen: set[str]) -> bool:
    """The call *toks[at]* is proven to issue a request: ``_sends`` proves it, it is ``given()``, it saves through an object of the framework (``_saves``), or it is a method of the file
    in which such a call stands."""
    name = toks[at].removeprefix("this.")
    if name in HTTP or _sends(toks, at, f, key) or _saves(toks, at, f, key):
        return True
    if name not in f.named or name in seen or len(seen) > 8:
        return False
    seen.add(name)
    inner = f.named[name]
    body = f.ms[inner].body
    return any(body[i + 1] == "(" and _issues(body, i, f, inner, seen) for i in range(len(body) - 1))


def _asked(name: str, sets: dict[str, list[list[str]]], asked: dict[str, bool], f: _File, key: str, depth: int = 0) -> bool:
    """Every value the variable *name* is set to is an answer to a request that is proven to be sent: one chain of calls with such a call in it (``send("/x").body()``), or taken from a
    variable that is such an answer itself (``made.body()``).  A ``new``, a literal, a call the guard does not know — no: the value is the test's own."""
    if name not in asked:
        asked[name] = False  # against a circle; a chain longer than a test writes is not followed
        values = sets.get(name) if depth < 32 else None
        asked[name] = bool(values) and all(_answers(rhs, sets, asked, f, key, depth) for rhs in values or ())
    return asked[name]


def _answers(rhs: Sequence[str], sets: dict[str, list[list[str]]], asked: dict[str, bool], f: _File, key: str, depth: int) -> bool:
    chain = _chain(rhs)
    if chain is None:
        return False
    i = 0
    while i < len(rhs) - 1:
        if rhs[i] in OPEN:  # what stands in brackets is what the request is asked with
            i = _match(rhs, i, rhs[i], OPEN[rhs[i]]) + 1
            continue
        if rhs[i + 1] == "(" and _name(rhs[i]) and _issues(rhs, i, f, key, set()):
            return True
        i += 1
    root = chain[0].split(".")[0] if chain[1] else rhs[0].split(".")[0] if len(rhs) == 2 else ""
    return bool(root) and _asked(root, sets, asked, f, key, depth + 1)


def _feeds(s: St, f: _File, key: str, read: set[str]) -> bool:
    """The statement changes what a check reads (*read*): it sets it, calls a method on it, or hands a collection on to be filled."""
    toks = s.text.split(" ")
    if set(_assigned(toks)) & read:
        return True
    at = _match(toks, 1, "(", ")") + 1 if toks[0] == "if" and toks[1:2] == ["("] else 0  # ``if (r.status() != 200) errors.add("bad");``
    if at < len(toks) and "." in toks[at] and toks[at].removeprefix("this.").split(".")[0] in read:
        return True
    return any(_type_of(f, key, name) in COLLECTIONS for name in _first(s.text) & read)


def _judged(s: St, f: _File, key: str) -> list[str]:
    """The tokens by which it is seen whether a statement may check: of ``boolean ok = client.validateResponse(r, 200);``, whose ``ok`` nothing reads, the call, as
    if it stood alone — it is given a variable of the test and may be what checks it."""
    toks = s.text.split(" ")
    at = toks.index("=") if "=" in toks else 0
    name, rhs, body = toks[at - 1] if at else "", toks[at + 1:], list(f.ms[key].body)
    if not _name(name) or "." in name or rhs[:1] == ["="]:  # no ``name = …``: of a primitive type too, which ``_target`` does not read
        return toks
    if any(x.split(".")[0] == name and (x != name or body[i + 1:i + 2] != ["="] or body[i + 2:i + 3] == ["="]) for i, x in enumerate(body)):
        return toks  # the value is read
    if _call_tail(rhs) is None or (chain := _chain(rhs)) is None or chain[0].split(".")[0] in LANGUAGE:
        return toks
    given = rhs[rhs.index("(") + 1:]
    return rhs if any(_name(x) and _type_of(f, key, x.split(".")[0]) for x in given) else toks


def _checks_nothing(s: St, f: _File, key: str) -> bool:
    """It is seen in the file that the statement checks nothing: it sets a variable, calls nothing, is a chain of methods of the file with no check in them and of calls that send a
    request, or calls a method of an object whose class is seen: one of this file, the method with no check in it, or a collection of the language."""
    toks = _judged(s, f, key)
    if _assigned(toks) or "(" not in toks:
        return True
    chain = _chain(toks)
    if chain is None:
        return False
    if all(name in REQUESTS or (not chain[0] and name in f.named and name not in f.helpers) for name in chain[1]):
        return True
    kind = _type_of(f, key, chain[0]) if chain[0] and "." not in chain[0] and len(chain[1]) == 1 else None
    if kind in {c[0] for c in f.classes}:
        return chain[1][0] not in f.helpers and any(m.name == chain[1][0] and m.cls.rsplit(".", 1)[-1] == kind for m in f.ms.values())
    return kind in COLLECTIONS


def _same_calls(old: Sequence[str], new: Sequence[str]) -> bool:
    """The same calls on the same receiver, the arguments free; a call that sends a request may be another that sends it."""
    a, b = _chain(old), _chain(new)
    return a is not None and b is not None and a[0] == b[0] and len(a[1]) == len(b[1]) and all(x == y or {x, y} <= REQUESTS for x, y in zip(a[1], b[1]))


def _same_step(s, d, after, inserted, paired, cone, own):
    """The statement of *after* that stands for *s* in the same frame: the same receiver and the same first call, other arguments (``request.param("a", x)`` for
    ``request.param("b", x)``), nothing a check reads touched; or the same ``throw`` with another text."""
    tb = s.text.split(" ")
    for a in inserted:
        n = after[a]
        ta = n.text.split(" ")
        if a in paired or n.check or n.head or n.chain != s.chain:
            continue
        if tb[0] == "throw" and [x for x in tb if x[:1] != '"'] == [x for x in ta if x[:1] != '"']:
            return a
        root = tb[0].split(".")[0]
        if "." in tb[0] and root not in cone.names and ta[0].split(".")[0] == root and "." in ta[0] and tb[1] == ta[1] == "(" and "=" not in ta and _bad_token(ta, range(len(ta)), own) is None and not _touches(ta, cone.names | cone.direct) - _touches(tb, cone.names | cone.direct):
            return a
    return None


def _free_rules(key: str, s: St, cone: _Cone, before: list[St], own: Iterable[str], add: Add) -> None:
    """A new statement before the first check, outside every frame: it leaves nothing, substitutes nothing and changes nothing a check reads; what a check reads it may only
    read — on the right of a new declaration (``int id = created.id();``), or as a value that cannot be changed (a string, a number)."""
    toks = s.text.split(" ")
    if (found := _bad_token(toks, range(len(toks)), own)) is not None:
        add(found[0], key, s.line, s.text)
        return
    touched = _touches(toks, cone.names, cone.plain)
    if touched and not _read_only(s, cone, before):
        add("П12", key, s.line, s.text)


def _read_only(s: St, cone: _Cone, before: list[St]) -> bool:
    """``<type> name = … ;`` with the new *name* and one ``=``: what the right side reads, the left does not change."""
    toks = s.text.split(" ")
    name = _declared(s)
    return name is not None and toks.index("=") >= 2 and name not in cone.names and name not in {n for b in before for n in [_declared(b)] if n} and toks.count("=") == 1


def _call_tail(rhs: Sequence[str]) -> str | None:
    """The receiver of the call a definition starts with (a cast in front is not read): ``client`` of ``client.call(…)``, empty for ``send(…)``; None where it starts with
    anything else (a literal, ``new``, a name that is no call)."""
    if rhs[:1] == ["("] and (close := _match(rhs, 0, "(", ")")) + 1 < len(rhs) and _name(rhs[close + 1]) and rhs[close + 1] not in KEYWORDS:
        rhs = rhs[close + 1:]
    return rhs[0].rpartition(".")[0] if rhs and _name(rhs[0]) and rhs[0] not in KEYWORDS and rhs[1:2] == ["("] else None


def _first_call(rhs: Sequence[str]) -> str:
    """The first name of a call in the right side of a definition (``seedOwner`` of ``seedOwner("a")``, ``Map.of`` of ``new X(Map.of(…))``), or empty."""
    return next((x for i, x in enumerate(rhs) if rhs[i + 1:i + 2] == ["("] and _name(x) and x not in KEYWORDS), "")


def _roots(rhs: Sequence[str]) -> set[str]:
    """The variables the right side of a definition calls something on (``o`` of ``o.getMeta()``): what the value is taken from.  Empty for a bare call."""
    return {x.split(".")[0] for x in rhs if "." in x and _name(x) and not (x[:1].isupper() and not x.split(".")[0].isupper())}


def _literal(rhs: Sequence[str]) -> bool:
    """The right side of a definition is one literal: a string, a char, a number, ``true`` or ``false``."""
    return len(rhs) == 2 and rhs[1] == ";" and (rhs[0][:1] in "\"'0123456789" or rhs[0] in ("true", "false"))


def _reaches(f: _File, calls: Iterable[str], target: str) -> bool:
    """Some method of the file called by *calls* (or one it calls, on and on) calls *target*."""
    seen: set[str] = set()
    todo = {c for c in calls if c in f.named}
    while todo:
        name = todo.pop()
        seen.add(name)
        body = f.ms[f.named[name]].body
        if target in body:
            return True
        todo |= {x for x in body if x in f.named and x not in seen}
    return False


def _chain(toks: Sequence[str]) -> tuple[str, list[str]] | None:
    """``(the receiver of the first call, the names of the calls)`` of the one postfix expression *toks* (``send(x).status()`` → ``("", ["send", "status"])``, ``mvc.perform(x)`` →
    ``("mvc", ["perform"])``; a cast in front is not read); None where something else stands outside the parentheses: an operator, ``?``, a literal, ``new``."""
    toks = list(toks[:-1]) if toks[-1:] == [";"] else list(toks)
    if toks[:1] == ["("] and (close := _match(toks, 0, "(", ")")) + 1 < len(toks):
        toks = toks[close + 1:]
    calls: list[str] = []
    receiver = ""
    i = 0
    while i < len(toks):
        x = toks[i]
        if x in ("(", "["):
            i = _match(toks, i, x, OPEN[x]) + 1
            continue
        if x == "." or (_name(x) and x not in KEYWORDS) or (x[:1] == "." and len(x) > 1):
            if toks[i + 1:i + 2] == ["("]:
                if not calls:
                    receiver = x.removeprefix("this.").rpartition(".")[0]
                calls.append(_last(x))
            i += 1
            continue
        return None
    return receiver, calls


def _plain_value(toks: Sequence[str]) -> list[str]:
    """*toks* without what changes the type of a value or stops the test where the value is missing and nothing else: a cast in front, and ``Objects.requireNonNull(x, "message")``
    — it gives ``x`` back or throws, so it can make a test fail, never pass."""
    out = list(toks)
    if out[:1] == ["("] and (close := _match(out, 0, "(", ")")) + 1 < len(out) and (_name(out[close + 1]) or out[close + 1] == "(") and out[close + 1] not in KEYWORDS:
        out = out[close + 1:]
    i = 0
    while i < len(out):
        if out[i] == "Objects.requireNonNull" and out[i + 1:i + 2] == ["("]:
            groups, close = _call_args(out, i + 1)
            if groups and len(groups) <= 2 and (len(groups) == 1 or (len(groups[1]) == 1 and groups[1][0][:1] == '"')):
                out[i:close + 1] = groups[0]
                continue
        i += 1
    return out


def _same_value(was: Sequence[str], rhs: Sequence[str], cone: _Cone, fa: _File) -> bool:
    """The definition of the value a check looks at still says what it said.  One that reads the answer (it starts from a variable that is itself such a value) differs in its literals
    only.  One that asks for it stays one chain of calls on the same receiver, its arguments free, nothing outside the parentheses; where the chain is longer than one call the last
    one — what is read of the answer — is the same (the call that sends the request may be another that sends it: ``post`` for ``get``, ``exchange`` for ``postForEntity``); a call of the file's own may change its name only to one that leads to the old one."""
    def bare(toks: Sequence[str]) -> list[str]:
        return ["_" if x[:1] in "\"'0123456789" or x.endswith(".class") else x for x in _plain_value(toks)]
    if bare(was) == bare(rhs):
        return True
    if {x.split(".")[0] for x in was if _name(x)} & cone.direct:
        return False
    a, b = _chain(was), _chain(rhs)
    if a is None or b is None or not (a[1] and b[1]):
        return False
    old, new = a[1], b[1]
    if a[0] != b[0]:  # another receiver: only the call that moved into a method of the file, and that method leads to the old call
        return not b[0] and len(new) == 1 and _reaches(fa, [new[0]], _first_call(was))
    if old[0] != new[0] and not a[0] and not (_reaches(fa, [new[0]], old[0]) or (new[0] not in fa.named and old[0] in REQUESTS and new[0] in REQUESTS)):  # a call of the file's own: only one that leads to the old; a verb of a library (a static import) for another
        return False
    if len(old) == len(new) == 1 and old != new:  # one call by another name: a call that sends a request for another, or a call of the file that leads to the old one
        return (old[0] in REQUESTS and new[0] in REQUESTS) or bool(not a[0] and _reaches(fa, [new[0]], old[0]))
    return len(old) == len(new) == 1 or old[-1] == new[-1] or (old[:-1] == new[:-1] and old[-1] in REQUESTS and new[-1] in REQUESTS)


def _definition_rules(key: str, old: St, new: St, kind: str, cone: _Cone, fa: _File, add: Add) -> None:
    """The statement that sets a variable the value of a check depends on.  The variable a check looks at (*direct*): a call on the
    same receiver (or one that reaches the old call), never a literal or a new object, the arguments and the name of the call free.  A variable that only goes into such a call (a body, a header): free
    where the statement leaves, substitutes and assigns nothing a check reads."""
    tb, ta, own = old.text.split(" "), new.text.split(" "), fa.named
    eb, ea = (_target(tb) or ("", 0))[1], (_target(ta) or ("", 0))[1]  # the statements were paired by the name they set: both have a ``=``
    rhs, was = ta[ea + 1:], tb[eb + 1:]
    asks = _literal(was) and _call_tail(rhs) == "" and _first_call(rhs) in cone.setup  # a literal given up for a call of a set-up: the test now makes its own record
    if kind and not (kind == "input" and _literal(was) and (_literal(rhs) or asks)) and (_call_tail(rhs) is None or not (_call_tail(was) == _call_tail(rhs) or (_roots(was) and _roots(was) <= _roots(rhs)) or _reaches(fa, [_first_call(rhs)], _first_call(was))) or _assigned(rhs)):
        add("П4", key, new.line, new.text)
    elif not kind and not (_literal(was) and (_literal(rhs) or asks)) and (_first_call(was) or "\0") not in rhs and not _reaches(fa, rhs, _first_call(was)):  # what only goes into a definition: the call it was made by stays
        add("П4", key, new.line, new.text)
    elif kind == "whole" and not _same_value(was, rhs, cone, fa):
        add("П4", key, new.line, new.text)
    elif (found := _bad_token(rhs, range(len(rhs)), own)) is not None:
        add(found[0], key, new.line, new.text)
    elif set(_assigned(rhs)) & cone.names:
        add("П12", key, new.line, new.text)


def _made_of(stmts: Sequence[St], word: str, call: str) -> bool:
    """*word* (``reply.status``) is a call on a local that a statement of the body sets from *call*: ``Reply reply = send(…); return reply.status();`` for ``return send(…).status();``"""
    root = word.split(".")[0]
    return any((found := _target(s.text.split(" "))) and found[0] == root and _first_call(s.text.split(" ")[found[1] + 1:]) == call for s in stmts)


def _request_rules(key: str, old: St, new: St, fb: _File, fa: _File, own: Iterable[str], add: Add, after: Sequence[St] = ()) -> None:
    """The part of a check in a chain that stands before its first word of a check is a request: the same root, nothing that assigns, leaves or substitutes."""
    ab, aa = _split(old.text.split(" "), fb), _split(new.text.split(" "), fa)
    if ab[2] != "free" or aa[2] != "free" or ab[0] == aa[0]:
        return
    moved = old.text.startswith("return ") and bool(ab[0] and aa[0]) and (_reaches(fa, [aa[0][0]], ab[0][0]) or _made_of(after, aa[0][0], ab[0][0]))  # the call moved into a method, or into a local
    if not ab[0] or not aa[0] or (ab[0][0] != aa[0][0] and not moved) or _assigned(aa[0]) or "{" in aa[0] or aa[0].count("!") > ab[0].count("!"):
        add("П4", key, new.line, new.text)
    elif (found := _bad_token(aa[0], range(len(aa[0])), own)) is not None:
        add(found[0], key, new.line, new.text)


# ---- the pieces of a file ---------------------------------------------------------------------------------------------------------------------

def pieces(language: str, source: bytes) -> tuple[tuple[str, ...], tuple[Piece, ...]] | None:
    """``(tokens, leaves)``: the tokens of the file and the leaves the guard compares — they follow one another from the first token to the last, none is left out, none
    is in two; None for a file that is not Java, not UTF-8 or not read.  What the guard cannot cut (the constants of an enum) is one ``opaque`` leaf."""
    files = _files(language, source)
    return None if isinstance(files, str) else (tuple(files[0].t), tuple(files[0].leaves))


# ---- what is shown to the person --------------------------------------------------------------------------------------------------------

def _files(language: str, *blobs: bytes) -> list[_File] | str:
    """The files read, or the reason they are not (a language that is not Java, a text that is not UTF-8, a file that is not sure)."""
    if language != "java":
        return "язык этого файла охранник не разбирает"
    try:
        files = [_File(blob.decode("utf-8")) for blob in blobs]
    except UnicodeDecodeError:
        return "файл не в UTF-8"
    except _FAILED as error:
        return f"разбор файла не удался: {type(error).__name__}"
    bad = next((f.bad for f in files if f.bad), "")
    return f"разбор файла не уверен: {bad}" if bad else files


def guard(language: str, before: bytes, after: bytes, *, selected: frozenset[str], main_types: frozenset[str], stand_env: str | None,
          setup: frozenset[str] = frozenset()) -> list[Violation]:
    """What a repair of one test file changed where it may not.  An empty list: everything that changed is in a place where a change is allowed (the person still sees
    the diff).  A file the guard cannot go through is a violation too (П10), never a crash and never a pass.  *selected*: the tests of the failures, by the path of their
    classes and the method (``T.Inner.name``) or by the name when it is the only one; *setup*: the names of the methods of the set-up."""
    files = _files(language, before, after)
    if isinstance(files, str):
        return [Violation("П10", "", 0, files)]
    if any(f.obscured for f in files):
        return [Violation("П10", "", 0, "текст читается иначе, чем его читает javac (escape юникода или невидимый знак)")]
    try:
        return _guard(files[0], files[1], selected, main_types, stand_env, setup)
    except _FAILED as error:
        return [Violation("П10", "", 0, f"разбор файла не удался: {type(error).__name__}")]


def junit_tests(language: str, text: bytes) -> frozenset[str]:
    """The names of the tests of a file — the path of the classes and the method, and the method alone when it is the only one of its name; nothing for a file that is not
    Java or not understood."""
    files = _files(language, text)
    if isinstance(files, str):
        return frozenset()
    tests = {key: m for key, m in files[0].ms.items() if m.test}
    plain = Counter(m.name for m in tests.values())
    return frozenset({key.split("#")[0] for key in tests} | {m.name for m in tests.values() if plain[m.name] == 1})


def check_lines(language: str, text: bytes) -> frozenset[int]:
    """The lines (from 1) of the check statements of a file: the third condition of the rule J of the failure class (the frame of a trace stands on a check)."""
    files = _files(language, text)
    try:
        return frozenset() if isinstance(files, str) else frozenset(n for key in files[0].ms for s in files[0].stmts(key) if s.check for n in range(s.line, s.end + 1))
    except _FAILED:
        return frozenset()


def helper_reach(language: str, before: bytes, after: bytes) -> list[HelperChange]:
    """The helpers the repair changed (or added) and how many tests reach each: one change of a helper may touch many tests; a method of the life cycle reaches every test."""
    files = _files(language, before, after)
    if isinstance(files, str):
        return []
    fb, fa = files
    calls = {m.name: {_last(x) for i, x in enumerate(m.body[:-1]) if m.body[i + 1] == "("} for m in fa.ms.values()}
    tests = [m for m in fa.ms.values() if m.test]
    out = []
    for key, m in fa.ms.items():
        if m.test or (key in fb.ms and fb.ms[key].body == m.body):
            continue
        if any(a.startswith(("@Before", "@After")) for a in m.ann):
            out.append(HelperChange(m.name, len(tests)))
            continue
        reach, todo = set(), {m.name}
        while todo:
            r = todo.pop()
            reach.add(r)
            todo |= {n for n, c in calls.items() if r in c and n not in reach}
        out.append(HelperChange(m.name, sum(1 for t in tests if t.name in reach)))
    return out


def _signatures(f: _File) -> Counter:
    """The methods of a file by what a call of them has to match: ``(name, number of parameters)``, the number ``None`` for a list of any length (``String...``)."""
    return Counter((m.name, None if any(x.endswith("...") for x in f.t[m.hdr:m.at]) else len(m.params)) for m in f.ms.values())


def new_signatures(language: str, before: bytes, after: bytes) -> frozenset[tuple[str, int | None]]:
    """The methods a repair added to a file, as ``(name, number of parameters)`` (``None``: a list of any length): declared after, not before.  A file that is not read has none."""
    files = _files(language, before, after)
    if isinstance(files, str):
        return frozenset()
    try:
        return frozenset(set(_signatures(files[1])) - set(_signatures(files[0])))
    except _FAILED:
        return frozenset()


def new_calls(language: str, before: bytes, after: bytes) -> frozenset[tuple[str, int]]:
    """The calls a repair added to a file, as ``(name, number of arguments)``: more sites after than before, the name the last word of the call (``client.reset(…)`` → ``reset``), and
    not a method the file declares itself.  It reads the bodies of the methods only; a file that is not read has none."""
    files = _files(language, before, after)
    if isinstance(files, str):
        return frozenset()

    def calls(f: _File) -> Counter:
        found: Counter = Counter()
        for m in f.ms.values():
            for i, x in _called(m.body):
                found[(_last(x), len(_call_args(m.body, i + 1)[0]))] += 1
        return found

    try:
        declared = _signatures(files[1])
        return frozenset(key for key in calls(files[1]) - calls(files[0]) if key not in declared and (key[0], None) not in declared)
    except _FAILED:
        return frozenset()


def new_surface(language: str, before: bytes, after: bytes) -> list[Shown]:
    """What the repair brought in that a person should see, wherever in the file: new imports and methods, a new ``@Before*``/``@After*``, an address with ``://``, a read
    of the environment, a process, reflection, ``java.net``, ``java.nio.file``, and every literal that changed in a method (``"/owners" → "/v2/owners"``)."""
    files = _files(language, before, after)
    if isinstance(files, str):
        return []
    try:
        return _surface(*files)
    except _FAILED:
        return []


def _called(body: Sequence[str]) -> list[tuple[int, str]]:
    """``(the index, the name)`` of each call in a body."""
    return [(i, x) for i, x in enumerate(body[:-1]) if body[i + 1] == "(" and _name(x) and x not in KEYWORDS and x not in NOT_METHOD]


def _surface(fb: _File, fa: _File) -> list[Shown]:
    out: list[Shown] = []
    for text in sorted((_imports(fa) - _imports(fb)).elements()):
        kind = "net" if text.startswith("java.net") else ("file" if text.startswith("java.nio.file") else "import")
        out.append(Shown(kind, "", 0, text))
    for key, m in fa.ms.items():
        if key not in fb.ms:
            life = any(a.startswith(("@Before", "@After")) for a in m.ann)
            out.append(Shown("lifecycle" if life else "method", m.name, m.line, m.name))
    grown = Counter(fa.t) - Counter(fb.t)
    for i, x in enumerate(fa.t):
        if grown[x] <= 0:
            continue
        if x[:1] == '"' and "://" in x:
            out.append(Shown("url", "", fa.at[i], x[:120]))
        elif _last(x) in SURFACE and fa.t[i + 1:i + 2] != ["="]:
            out.append(Shown(SURFACE[_last(x)], "", fa.at[i], _last(x)))
        elif x.startswith(("java.net.", "java.nio.file.")):
            out.append(Shown("net" if x.startswith("java.net") else "file", "", fa.at[i], x[:120]))
    literals: list[Shown] = []
    calls: list[Shown] = []
    for key, mb in fb.ms.items():
        ma = fa.ms.get(key)
        if ma is None or ma.body == mb.body:
            continue
        before_literals = [(j, x) for j, x in enumerate(mb.body) if x[:1] in "\"'0123456789" or x.endswith(".class")]  # a class literal is a literal: ``Map.class`` for ``Object.class``
        after_literals = [(j, x) for j, x in enumerate(ma.body) if x[:1] in "\"'0123456789" or x.endswith(".class")]
        stale, fresh = _on_new_lines(fb, mb, fa, ma), _on_new_lines(fa, ma, fb, mb)  # the lines that went and the lines that came
        old = [before_literals[i][1] for i in _new_indexes([x for _j, x in after_literals], [x for _j, x in before_literals],
                                                           {i for i, (j, _x) in enumerate(before_literals) if j in stale})]  # the literals that went, in the order they stood
        new = [after_literals[i] for i in _new_indexes([x for _j, x in before_literals], [x for _j, x in after_literals], {i for i, (j, _x) in enumerate(after_literals) if j in fresh})]
        for k, (j, x) in enumerate(new):
            literals.append(Shown("literal", ma.name, fa.at[ma.at + j], f"{old[k]} → {x}" if k < len(old) else f"+ {x}"))
        literals += [Shown("literal", ma.name, ma.line, f"- {x}") for x in old[len(new):]]
        called_before, called_after = _called(mb.body), _called(ma.body)  # the call a request is made by: ``post`` → ``get``, a helper by another one
        gone = [called_before[i] for i in _new_indexes([x for _j, x in called_after], [x for _j, x in called_before], {i for i, (j, _x) in enumerate(called_before) if j in stale})]
        came = [called_after[i] for i in _new_indexes([x for _j, x in called_before], [x for _j, x in called_after], {i for i, (j, _x) in enumerate(called_after) if j in fresh})]
        for k, (j, x) in enumerate(came):
            note = " (другой помощник теста)" if x in fa.named and k < len(gone) else ""
            calls.append(Shown("call", ma.name, fa.at[ma.at + j], f"вызов: {gone[k][1]}(…) → {x}(…){note}" if k < len(gone) else f"вызов: + {x}(…)"))
        calls += [Shown("call", ma.name, ma.line, f"вызов: - {x}(…)") for _j, x in gone[len(came):]]
    out += calls  # a call replaced is the thing a person has to see first: before the literals, outside their limit
    out += literals[:MAX_LITERALS] + ([Shown("literal", "", 0, f"и ещё {len(literals) - MAX_LITERALS}")] if len(literals) > MAX_LITERALS else [])
    return [Shown(row.kind, row.method, row.line, row.text.replace("\u00a0", " ")[:120]) for row in out[:MAX_SHOWN]]
