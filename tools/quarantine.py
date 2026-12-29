"""Marking of the failed test methods as findings (wave 3, F; contract amendment A4; q1).

A test that failed by the requirement is a finding, not a quarantined test: it stays active, and the package only labels it, one line
directly above the method:

* JUnit 5 — ``@org.junit.jupiter.api.Tag("test-skills-finding") // test-skills finding: <ref> <note>`` (fully qualified, no import changes): one option of the build leaves them out;
* pytest — ``# test-skills finding: <ref> <note>``, a comment: a marker the project has not registered stops the collection of all its tests under ``--strict-markers`` or
  ``filterwarnings = error``; ``--deselect`` leaves the test out.

A file of an earlier run may still carry the old line (``@Disabled("test-skills quarantine: …")``, ``@pytest.mark.test_skills_finding``, strict ``xfail``): it is recognised, not doubled.
Nothing else in the file changes.
"""
from __future__ import annotations

import collections
import re
from http import HTTPStatus
from typing import Any, Iterable, Mapping, Sequence

from tools.code_slices import slice_file

TAG = "test-skills-finding"
MARK = "test-skills finding"
_OLD = re.escape("test-skills quarantine")
_JAVA_LINE = re.compile(r'^\s*(?:@org\.junit\.jupiter\.api\.Tag\("' + TAG + r'"\) // ' + re.escape(MARK) + r':[^\n]*|'
                        r'@org\.junit\.jupiter\.api\.Disabled\("' + _OLD + r':[^\n]*\))\s*$')
_PYTHON_LINE = re.compile(r'^\s*(?:(?:@pytest\.mark\.test_skills_finding  )?# ' + re.escape(MARK) + r':[^\n]*|'
                          r'@pytest\.mark\.xfail\(strict=True, reason="' + _OLD + r':[^\n]*\))\s*$')
_SAFE = re.compile(r"[^A-Za-zА-Яа-яЁё0-9 ._:/#@=+-]")
_ADDRESS = re.compile(r"\b[A-Za-z][A-Za-z0-9+.-]{0,63}://[^\s/\"'<>)\]]+")  # scheme://host[:port]: the path stays — the repair needs it


_ASSERT_REF = re.compile(r"ASSERT-[A-Za-z0-9_.:-]*[A-Za-z0-9_]")  # a ref ends on a letter, a digit or «_»: the «:» or «.» after the id is not its part
SETUP_REF = re.compile(r"\bSETUP-[A-Za-z0-9_.:-]*[A-Za-z0-9_]")  # canonical 1.2.0: the setup helper throws SetupFailed with the id of its setup
NOTE_LIMIT = 120
_SEVERAL = re.compile(r"\(\d+ failures?\)$")  # the head of several failures: JUnit assertAll and AssertJ soft assertions end it with «(N failures)»
_EXCEPTION_CLASS = re.compile(r"^[\w.$]+(?:Error|Exception): ")
# what ends the lines of one check in a failure of several: the next failure of AssertJ, an exception (the next check of JUnit) or a frame
_CHECK_END = re.compile(r"^(?:-- failure \d+ --|[\w.$]+(?:Error|Exception)(?::|$)|at [\w.$<>]+\()")
_ONLY_LABEL = re.compile(r"^(?:\[[^\]]*ASSERT-[^\]]*\]|ASSERT-[A-Za-z0-9_.:-]+)$")  # a line that is a label and nothing else (brackets not paired)


def _bracket_end(line: str) -> int:
    """The index after the bracket that closes the «[» the line starts with, or 0: no «[» at the start or no pair.  A label of AssertJ
    ``as(…)`` carries the body of an answer («{"errors":[]}»), whose own brackets must not end the label."""
    depth = 0
    for index, char in enumerate(line):
        depth += (char == "[") - (char == "]")
        if depth == 0:
            return index + 1 if line.startswith("[") else 0
    return 0


def _only_label(line: str) -> bool:
    """The line is a label and nothing else: read to the paired bracket; with no pair, as the first «]» ends it."""
    end = _bracket_end(line)
    return (end == len(line) and "ASSERT-" in line) if end else bool(_ONLY_LABEL.match(line))


def _check_lines(lines: Sequence[str], start: int) -> str:
    """The line *start* without the class of its exception, with the lines of its check after it joined by a space — up to the next
    label, ``-- failure N --``, an exception or a frame of the stack."""
    rest = []
    for line in lines[start + 1:]:
        if _CHECK_END.match(line) or _ASSERT_REF.search(line):
            break
        rest.append(line)
    return " ".join([_EXCEPTION_CLASS.sub("", lines[start]), *rest])


def failure_line(text: str) -> str:
    """The line of a framework failure that names it: the first one; for several failures (whose head names no check) the line of the
    first ``ASSERT-…`` label, without its indent and the class of its exception, with the lines of that check after it («expected: 201»,
    «but was: 403»); the same for one failure whose first line is its label alone («[ASSERT-1] » of AssertJ ``as(…)``)."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if lines and _SEVERAL.search(lines[0]):
        start = next((index for index, line in enumerate(lines) if index and _ASSERT_REF.search(line)), None)
        if start is not None:
            return _check_lines(lines, start)
    if lines and _only_label(_EXCEPTION_CLASS.sub("", lines[0])):
        return _check_lines(lines, 0)
    return lines[0] if lines else ""


def _safe_words(text: str) -> str:
    """The words of a mark, Russian ones too, anything else is ``_``.  «И» is written small: its UTF-8 has the one byte a compiler told
    windows-1251 cannot read, and it fails on that byte in a comment as well."""
    return _SAFE.sub("_", text).replace("И", "и")


def mask_addresses(text: str, mark: str = "<адрес>") -> str:
    """The host of an address in a text of the stand is *mark*; what follows it (the path) stays."""
    return _ADDRESS.sub(mark, text)


_FAILURE_HEAD, _FAILURE_TAIL = 299, 200  # characters kept of a longer text of a failure: its label and what was expected, 500 with the «…» between them


def masked_failure_text(text: str) -> str:
    """A line of framework output that looks like a secret (the check the runner output gets) is ``<redacted>``: the text of a failure goes
    into the receipt, the report and the annotation of a quarantined method.  The rules read the whole line; only then is it cut, in characters."""
    from tools.execution_journal import canonical_runner_output

    lead = re.match(r"\[?(?:ASSERT|SETUP)-[A-Za-z0-9_.:-]+\]?", text)  # AssertJ writes it in brackets; the label of the assertion (or of the setup, 1.2.0) is the reference of the quarantine mark, not free text
    head, rest = (lead.group(0), text[lead.end():]) if lead else ("", text)
    masked = canonical_runner_output(rest, limit=1 << 30, headers=True).decode("utf-8", errors="replace") if rest.strip() else rest  # no cut in bytes: a Russian character takes two
    kept = head + (" " + masked.strip() if head and masked.strip() == "<redacted>" else masked)
    return kept if len(kept) <= _FAILURE_HEAD + 1 + _FAILURE_TAIL else f"{kept[:_FAILURE_HEAD]}…{kept[-_FAILURE_TAIL:]}"


def failure_note(message: str) -> tuple[str, str]:
    """``(ref, message)`` of a framework failure — the ``ASSERT-…`` label or ``FAIL``, and its first line made safe."""
    first = masked_failure_text((message or "").strip().splitlines()[0].strip()) if (message or "").strip() else ""
    first = mask_addresses(first, "<address>")  # the address of the stand is not written into the source file either
    match = _ASSERT_REF.search(first)
    if match and match.start() == int(first.startswith("[")):  # AssertJ writes the label of ``as(…)`` in brackets
        # The mark already shows the ref, so the note does not repeat it.
        first = first[match.end():].lstrip(" :-]")
    elif not match and (setup := SETUP_REF.search(first)):  # a setup that did not succeed: no check of the case ran, the ref is the setup
        return setup.group(0), _safe_words(first)[:NOTE_LIMIT].rstrip()
    return (match.group(0) if match else "FAIL"), _safe_words(first)[:NOTE_LIMIT].rstrip()


# --- the causes of the failures --------------------------------------------------------------

_STATUS_WORD = re.compile(r"status|\bHTTP\b|код ответа", re.IGNORECASE)  # status, statusCode, status_code, getStatus(), Status expected
_EXCEPTION = re.compile(r"\b([A-Z]\w*(?:Exception|Error))\b")
_NOT_A_CAUSE = frozenset({"MultipleFailuresError", "AssertionFailedError", "AssertionError"})  # the wrappers of the checks themselves
_HEAD = re.compile(r"[(_]\d+ failures?[)_]$")  # the head of several failures that names no check, as the report wrote it or as a note
_LABEL = re.compile(r"^(?:\[[^\]]*\]|ASSERT-[A-Za-z0-9_.:-]+)\s*")  # the label of the check: the mark has it, the cause is what follows (brackets not paired)
_PLACE = re.compile(r" at [\w.$<>]+\S*$")  # the place of the check, not its cause
_CODE = re.compile(r"[1-5](?:(?<![^\W_].)|(?<=\bHTTP.)|(?<=\bHttp.)|(?<=\bhttp.))(?<!\..)\d\d(?![^\W_]|\.\d)")  # a code of an answer in the text of a failure — no digits of a word («HTTP404» apart), of «0x…» or of a digest; two setups with another code are two causes; the first digit leads, so the engine tries the digits 1-5 only
_DATE = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)")
_LITERAL = re.compile(r""""[^"]*"|'[^']*'|<[^<>]*>""")  # a literal as AssertJ ("…"), pytest ('…') and JUnit (<…>) write it
CAUSE_LIMIT = 80
CAUSE_RULES = ("status", "exception")  # the rules that name a cause (the code of the answer, the class); a text is a kind of mismatch
ONE_CAUSE_MIN = 5  # «one cause» of the summary: at least this many methods and at least half of the failed ones
# no version number in the words: it lives in the contract only (tests/test_pack_profile.py)
UNKNOWN_CAUSE = "текст падения не сохранён (прогон старой версии пакета или проверка без текста)"


def _literal(match: re.Match[str]) -> str:
    """A literal of the test data never leaves for the report: a date is ``"<дата>"`` (a shift of a day stays one cause), the rest
    ``"…"``, in the quotes it had; the empty one and the ``<redacted>`` of the mask hold no data."""
    value = match.group(0)
    inner, close = value[1:-1], value[-1]
    if not inner or value == "<redacted>":
        return value
    return "<дата>" if close == ">" and _DATE.fullmatch(inner) else f"{value[0]}<дата>{close}" if _DATE.fullmatch(inner) else f"{value[0]}…{close}"


def failure_cause(kind: str, text: str, whole: bool, reads_status: bool | None = None) -> tuple[str, str, str | None]:
    """``(rule, key, expected code)`` of one failure, the first rule that fits: ``status`` — the actual code of the answer (the key)
    and the expected one, when *reads_status* (the check of the label in the canon reads a status) or, with no check in the canon
    (``None``), when a word of the status is in the text; ``exception`` — the last class of an error; ``text`` — the text without the
    literals, the dates, the place of the check and long numbers; ``unknown`` — no text.  *whole*: the text is the one before the note,
    its quotes whole; a note has its quotes as ``_`` already, a literal could not be cut out of it, so it gives the code and the class only."""
    text = (text or "").strip()
    text = text[_bracket_end(text):].lstrip() if _bracket_end(text) else _LABEL.sub("", text)
    came, wanted, _named = answer_codes(text)
    if came and wanted and (reads_status if reads_status is not None else bool(_STATUS_WORD.search(text))):
        return "status", came, wanted
    found = [name for name in _EXCEPTION.findall(text) if name not in _NOT_A_CAUSE]
    if kind == "error" and found:
        return "exception", found[-1], None
    if not whole or not text or _HEAD.search(text):
        return "unknown", "", None
    text = text.splitlines()[0].strip()  # the check, not a frame of the stack after it (a text not cut by failure_line)
    text = _DATE.sub("<дата>", _LITERAL.sub(_literal, _PLACE.sub("", text)))
    return "text", re.sub(r"\d{4,}", "#", text)[:CAUSE_LIMIT].rstrip(), None


FLAKY_NAMED = 5  # the flaky tests the line names; the rest are counted


def flaky_line(names: Sequence[str], count: int, fix: str, *, failed: bool = False) -> str:
    """The line about the tests that failed and passed on a rerun — for ``ingest`` and the report.  Beside a failed run (*failed*) the run has its result, and the line
    only counts them; without one the attempt is closed (its result is written once), and the way on is a new run: *fix*, the command of ``model_inputs.new_run_fix``."""
    shown = list(names)[:FLAKY_NAMED]
    more = f" и ещё {count - len(shown)}" if count > len(shown) else ""
    if failed:
        return f"Ещё нестабильных: {count} (упали, на повторе прошли): {', '.join(shown)}{more}. Нестабильный тест не считается прошедшим."
    return (f"Нестабильных тестов: {count} (упали, на повторе прошли): {', '.join(shown)}{more}. Нестабильный тест не считается прошедшим, поэтому результат запуска не определён. "
            f"Результат этой попытки записан и не меняется: разберитесь с этими тестами, затем {fix}")


NETWORK_TYPES = frozenset({"ConnectException", "UnknownHostException", "NoRouteToHostException", "HttpConnectTimeoutException", "ResourceAccessException",
                           "HttpTimeoutException", "SocketTimeoutException", "SocketException", "SSLHandshakeException", "HttpHostConnectException", "ConnectTimeoutException",
                           "NoHttpResponseException", "WebClientRequestException"})  # the stand is not reached or does not answer in time


PYTHON_NETWORK_TYPES = frozenset({"ConnectionError", "ConnectionRefusedError", "ConnectionResetError", "ConnectionAbortedError", "TimeoutError", "timeout", "gaierror", "URLError",
                                  "RemoteDisconnected", "ReadTimeout", "ConnectTimeout", "ConnectError", "NewConnectionError", "MaxRetryError", "SSLError"})  # the same, by the name of a Python type: a type only
# (``timeout`` is a name of a type of Python 3.9, a word of a key and of a message): in the text of a set-up they are searched as whole words, ``timeout`` apart
_PYTHON_NETWORK_WORD = re.compile(r"\b(?:" + "|".join(sorted(PYTHON_NETWORK_TYPES - {"timeout"})) + r")\b")
_OS_ERROR_NUMBER = re.compile(r"\[(?:Errno|WinError) \d+\]")  # ``[Errno 111] Connection refused``: the number of the system is no code of an answer


# What stands right before a number of three digits that is no code of an answer: a port (after an address, or named) and a time (``timeout=300``; «Gateway Timeout: 504» is an answer).
_PORT_BEFORE = re.compile(r"(?:(?:://|@|\b(?:to|host)\s|/(?=[^/\s:]*\.))[^/\s:]*|\blocalhost|[\w-]\.[\w-]+|[\]>]|(?:refused|timed out|unreachable)(?:: no further information)?: [\w-]+):$|\b(?:port|порт\w{0,3})\W{0,3}$|\('[^']*',\s?$", re.IGNORECASE)
_TIME_BEFORE = re.compile(r"timeout\w{0,8}\s?=\s?$|(?<!gateway )(?<!gateway)(?<!request )(?<!request)timeout\w{0,8}(?:\W{1,3}|\sof\s)$|\btimed out (?:after|in) $", re.IGNORECASE)
_TIME_UNIT = re.compile(r"\s?(?:ms|msecs?|millis(?:econds?)?|s|secs?|seconds?|мс|сек(?:унд\w?)?)\b", re.IGNORECASE)


# The one reading of the code that came and of the code the test wanted.  A pair of a framework has its order: JUnit and AssertJ («expected: <201> but was: <403>», ``_201_`` of a
# note), MockMvc («Status expected:<201 CREATED> but was:<400 BAD_REQUEST>»), RestAssured («Expected status code <201> but was <403>»); pytest writes the actual one first
# («assert 403 == 201»), and its «where 403 = …» says which of the two came.  In other words the words beside a code say it: a failure names both in either order.
_STATUS = re.compile(r"expected(?:\s{1,8}status\s{1,8}code)?:?\s{0,8}[<_\[]?\s?([1-5]\d\d)(?:\s[A-Z_]{2,30})?\s?[>_\]]?\s{0,8},?\s{0,8}(?:but was|but found|received):?\s{0,8}[<_\[]?\s?([1-5]\d\d)(?!\d)",
                     re.IGNORECASE)
_PYTEST_STATUS = re.compile(r"\bassert\s+([1-5]\d\d)\s*==\s*([1-5]\d\d)(?!\d)")
_STATUS_BOUND = re.compile(r"expecting actual:\s{0,16}([1-5]\d\d)\s{1,16}to be (?:greater|less) than(?: or equal to)?:\s{0,16}[2-5]00(?!\d)", re.IGNORECASE)  # AssertJ, a class of statuses
_PYTEST_WHERE = re.compile(r"\bwhere ([1-5]\d\d) = ")
_WANTED_BEFORE = re.compile(r"\bexpected|ожидал|ожидает|ожидаем|\bжда(?:ли|л[аио]?)\b|вместо|instead of|\bwant(?:ed)?\b|==\s*$", re.IGNORECASE)  # «unexpected status 500» wants nothing
_CLAUSE = re.compile(r"[,;]")
_SHOULD_BEFORE = re.compile(r"(?:\bshould|долж[а-яё]{1,4}|нуж[а-яё]{1,4})(?:\s+(?:be|return|быть|вернуть|дать|ответить))?\W{0,3}$", re.IGNORECASE)  # right before the code only:
# «should be 201», «должен вернуть 201»; «Заказ должен создаться: статус 500» says what came
_WANTED_AFTER = re.compile(r"\W{0,3}(?:(?:was|is|были?|был[ао])\s)?(?:expected|wanted|ожидал|ждали)", re.IGNORECASE)
_CAME_BEFORE = re.compile(r"expecting actual:\s{0,16}$|(?:\b(?:was|but|got|received|returned|responded|answered|actual)|приш(?:ёл|ел|ло|ла|ли)|получ(?:ен|или?)[а-яё]{0,3}|вернул[а-яё]{0,3}|ответил[а-яё]{0,2})\b[^\d\n]{0,24}$", re.IGNORECASE)


_SAID_BEFORE = re.compile(r"(?:\bHTTP(?:/\d(?:\.\d)?)?|status(?:[ _]?code)?|\bcode|HTTPError|статус|код(?: ответа)?|\bответ(?:ил[аио]?)?|\banswered|\bresponded|\bresponse"
                         r"|\b(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s{1,4}[^\s/]{0,80}/\S{0,80}(?:\s{1,4}(?:returned|вернул[аио]?))?(?:\s{0,4}->)?)\W{0,3}$", re.IGNORECASE)  # a number named a code of
# an answer: by a word of an answer before it, or by the request it follows («POST /owners вернул 201», «DELETE /orders/250: 403»); «returned 3» alone names nothing
_LIBRARY_ERROR = r"(?:HttpServerErrorException|HttpClientErrorException|WebClientResponseException|HttpStatusCodeException|FeignException)(?:[$.]\w{1,60})?"
_FAILED_BEFORE = re.compile(r"(?:(?:\bserver|\bсервер|\bстенд|\bсервис)\s{1,4}(?:returned|responded(?:\s{1,4}with)?|вернул[аио]?|ответил[аио]?)(?:\s{1,4}(?:an?\s{1,4})?(?:ошибк[а-яё]|error))?"
                            rf"|\bошибк[а-яё]|\berror|{_LIBRARY_ERROR}:)\W{{0,3}}$", re.IGNORECASE)  # these name a status of failure only: «сервер вернул 200 записей» counts
_FEIGN_AFTER = re.compile(r"\]\s{0,4}during\s{1,4}\[(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\]")  # «[500] during [POST] to […]»
_CAME_AFTER = re.compile(r"\W{0,3}(?:was\s)?(?:received|получен[оа]?)\b(?!\s{0,4}[:=]?\s{0,4}[<\[]?\d)", re.IGNORECASE)  # «201 expected, 500 received»; «получен 403» is of the next
_CLASS_WANTED = re.compile(r"(?:\bexpected|\bwant(?:ed)?|ожидал[аио]?|\bжда(?:ли|л[аио]?))\W{1,3}(?:(?:a|status|code|статус|код)\W{1,3}){0,2}[245]xx\b", re.IGNORECASE)  # «expected 2xx»
_ONE_NUMBER = re.compile(r"(?:(?:\bgot|приш(?:ёл|ел|ло|ла))\s{1,4}([45]\d\d)(?!\d)|\A\W{0,8}([45]\d\d)\.?\s{0,4}\Z)", re.IGNORECASE)  # «got 404», «SETUP-1: 401»
_COUNTS = re.compile(r" {1,3}(?!(?:на|при|для|в|во|с|со|по|из|от|без|до|после|вместо|но|а|и|или|не|for|on|at|in|from|to|when|during|while|with|instead|not|and|or|but|expected|wanted|received|error|server|client|status|response|code|статус|код|ответ|ошибк[а-яё]{1,3})\b)[^\W\d_]{3,30}\b(?!\s{0,3}:)", re.IGNORECASE)  # a noun right after a number: «вернул 500 записей» counts them
_HOST = re.compile(r"://[^/\s]{0,200}")  # its port is no number of the text


_BODY = re.compile(r"""\{\s{0,4}\\?["'}\[{]""")  # where the JSON body of an answer begins: «{id}» of a path is none
_BRACE = re.compile(r"[{}]")
_PAGE = re.compile(r"(?:<!DOCTYPE|<html)\b(?:.*</html>|.*)|<\?xml.*", re.IGNORECASE | re.DOTALL)  # the page that is the body of an answer
_PHRASES = {str(status.value): status.phrase.lower() for status in HTTPStatus}  # «403 Forbidden», «404 Not Found»: a number with its own phrase is a code of an answer
_ANSWERED = frozenset(code for code in _PHRASES if code[0] in "245") | {"301", "302", "303", "304", "307", "308"}  # the statuses a pair of wanted and came is of; «300» is a round number of data
_ALONE = re.compile(r"(?:(?:failed|ошибка):\s{0,4}([45]\d\d)|\(([45]\d\d)\))\.?\s{0,4}$", re.IGNORECASE)  # «SETUP-1 failed: 503», «owner not created (400)»
_IN_NAME = re.compile(r"(?:/|[?&][\w.-]{1,40}=|\bTC-[\w-]{0,40})$")  # «/orders/250», «?id=250», «TC-101»: a number of a path, of a query or of a case is none


def _codes(text: str) -> list[re.Match[str]]:
    """The numbers of *text* that may be a code of an answer: no port, no time, no part of a name."""
    codes = []
    for found in _CODE.finditer(text):
        before = text[max(0, found.start() - 80):found.start()]  # bounded: a long text is read in one pass
        if not (_PORT_BEFORE.search(before) or _IN_NAME.search(before) or _TIME_BEFORE.search(before) or _TIME_UNIT.match(text, found.end())):
            codes.append(found)
            if len(codes) == 8:  # the words of the failure stand at its head
                break
    return codes


def _words(text: str) -> str:
    """*text* without the bodies of the answers in it, where a code stands in what is left: the code of the server and the pair of a check stand around a body — before it, or after
    the description that holds it — and the body's own «code» and numbers are the application's."""
    kept, at, start, depth = [], 0, 0, 0
    for brace in _BRACE.finditer(text):
        if depth:
            depth += 1 if brace.group() == "{" else -1
            if not depth:
                at = brace.end()
        elif _BODY.match(text, brace.start()):
            kept.append(text[at:brace.start()])
            start, depth = brace.start(), 1
    if depth:  # a body cut in its middle: to its last brace, or to the end
        at = text.rfind("}", start) + 1 or len(text)
    words = _PAGE.sub(" ", " ".join([*kept, text[at:]]))
    return words if words == text or _codes(words) else text


def answer_codes(text: str) -> tuple[str | None, str | None, bool]:
    """``(the code that came, the code the test wanted, the text calls the one that came a code of an answer — or a test library wrote the pair)`` of the text of a failure.  All who ask — the group of the failures, the
    line about the stand, the words of a repair, the note in the file of the test — ask here.  A number of the system, a port, a time and a number of a path or an id are no code; a body of
    an answer is not read where a code stands around it.  Where it is not seen which of the codes came, none is named."""
    whole = SETUP_REF.sub("", _OS_ERROR_NUMBER.sub("", text))
    text = _words(whole)
    codes = _codes(text)
    came, said, plain, wanted, named = [], [], [], [], set()
    for at, found in enumerate(codes):
        before = text[max(codes[at - 1].end() if at else 0, found.start() - 80):found.start()]
        after = text[found.end():min(found.end() + 80, codes[at + 1].start() if at + 1 < len(codes) else len(text))]
        code = found.group(0)
        phrase = _PHRASES.get(code, "\n")
        said_so = bool(_SAID_BEFORE.search(before)) or after.lstrip(" ").lower().replace("_", " ").startswith((phrase, "server error", "client error")) \
            or before.rstrip(" :(").lower().replace(" ", "").endswith(phrase.replace(" ", "")) \
            or before.endswith("<") and code[0] in "45" and code in _PHRASES \
            or before.endswith("[") and bool(_FEIGN_AFTER.match(after)) \
            or code[0] in "45" and code in _PHRASES and bool(_FAILED_BEFORE.search(before)) and not _COUNTS.match(after)  # «Gateway Timeout: 504», «$NotFound: 404», «<503>»
        if said_so:
            named.add(code)
        if _WANTED_AFTER.match(after) and (at + 1 == len(codes) or _CAME_BEFORE.search(after) or _CAME_AFTER.match(text, codes[at + 1].end())):  # «201 expected, got 403»; in «403 (expected 201)» the word is of the next code
            wanted.append(code)
        elif _CAME_BEFORE.search(before) or _CAME_AFTER.match(text, found.end()):
            came.append(code)
        elif _WANTED_BEFORE.search(_CLAUSE.split(before)[-1]) or _SHOULD_BEFORE.search(before):  # a word of the wanted reaches to the end of its clause: «ожидался id, ответ 200»
            wanted.append(code)
        else:
            (said if said_so else plain).append(code)
    where = _PYTEST_WHERE.search(text)
    written = True  # by a test library: its pair needs no word beside it
    if pair := _STATUS.search(text):
        first = (pair.group(2), pair.group(1))
    elif pair := _PYTEST_STATUS.search(text):
        first = (pair.group(2), pair.group(1)) if where and where.group(1) == pair.group(2) else (pair.group(1), pair.group(2))
    else:
        written = False
        seen = [where.group(1)] if where else came or said[:1] or plain  # an answer is named first, its body after; two that came, or two bare numbers, say nothing
        first = (seen[0] if len(set(seen)) == 1 else None, wanted[0] if wanted else None)
    came, wanted = first
    written = written or (bound := _STATUS_BOUND.search(text)) is not None and bound.group(1) == came and came in _PHRASES  # «Expecting actual: 200 to be greater than or equal to: 400»
    written = written or came in _ANSWERED and wanted in _ANSWERED  # «expected 400, got 404»: two statuses, one wanted, one came
    if not written and len({found.group(0) for found in codes}) == 1 and (alone := _ALONE.search(text)):
        written = (alone.group(1) or alone.group(2)) == came and came in _PHRASES  # the one number of the text, at its end, where a status is written
    written = written or came in _ANSWERED and _CLASS_WANTED.search(text) is not None
    if not written and len(re.findall(r"\d+", _HOST.sub("://", text))) == 1 and (one := _ONE_NUMBER.search(text)) and not _COUNTS.match(text, one.end()):
        written = (one.group(1) or one.group(2)) == came and came in _PHRASES
    return came, wanted, came is not None and (written or came in named or any(  # «500 {"status":500}»: the body calls the number a status
        found.group(0) == came and _SAID_BEFORE.search(whole[max(0, found.start() - 80):found.start()]) for found in _codes(whole)))


def _answer_of(message: str, failure_type: str = "") -> str | None:
    """The code of the answer a failure calls one: the question about the stand asks a person, so a bare number of the data («got 250») says nothing of the stand.  The class of an error
    of an HTTP library (*failure_type*) stands before its text."""
    if re.search(_LIBRARY_ERROR, failure_type):
        message = f"{failure_type.rsplit('.', 1)[-1]}: {message}"
    came, _wanted, called = answer_codes(message)
    return came if called else None


def stand_is_silent(failure_type: str, message: str = "") -> bool:
    """The failure says the stand was not reached or did not answer: its type is a network one, or a set-up wrapped it (``SetupFailed … ConnectException: Connection refused``) and the text
    holds no answer of the application — no answer was read, so it is neither a check nor a fault of the test.  A text with a code of an answer (``HTTP 500, body: … ConnectException``)
    is the application's own answer, whatever its body quotes.  The one reading of the question to the person, of the report and of the choice of what a repair may touch.  A Python type
    (``PYTHON_NETWORK_TYPES``) says it by its name; the text of a failure that is not a set-up never does, for a message of the application may quote any word."""
    name = failure_type.rsplit(".", 1)[-1].rsplit("$", 1)[-1]
    if name in NETWORK_TYPES or (name in PYTHON_NETWORK_TYPES and "." not in failure_type):  # a Python type comes by its simple name; ``com.microsoft.playwright.TimeoutError`` of Java is a page that did not show an element
        return True
    if name.startswith("Assertion") or name in ("ComparisonFailure", "MultipleFailuresError"):  # a check that did not hold read an answer, whatever it quotes
        return False
    return (any(name in message for name in NETWORK_TYPES) or (name == "SetupFailed" and _PYTHON_NETWORK_WORD.search(message) is not None)) and _answer_of(message, failure_type) is None


def stand_key(failure_type: str, message: str) -> str | None:
    """What one failure of a set-up (or of the network) says of the stand — the code of the answer or «нет соединения»; None when it says nothing (no text, a masked
    one, no code).  The id of the set-up and the time are no part of it."""
    if stand_is_silent(failure_type, message):
        return "нет соединения"
    code = _answer_of(message, failure_type)  # a masked text or none has no code: it is no key
    return f"ответ {code}" if code else None


def _method_name(locator: Mapping[str, Any]) -> str:
    if locator.get("kind") == "java_class_method":
        return f"{str(locator['class_fqn']).rsplit('.', 1)[-1]}.{locator['method_name']}"
    if locator.get("kind") == "python_class_method":
        return f"{locator['qualified_class_name']}.{locator['method_name']}"
    return str(locator.get("function_name"))


method_name = _method_name  # the name of a marked method: the report ties the text of a failure to it (quarantine.failure_texts)


def _method_index(execution: Mapping[str, Any], automation: Mapping[str, Any] | None) -> dict[str, tuple[str, str]]:
    """``node id -> (path, method)`` of the generated methods of *automation*; nothing when it is not the one the run executed."""
    from tools.automation_validation import automation_sha256

    try:
        if not automation or automation_sha256(automation) != execution.get("automation_sha256"):
            return {}
        artifacts = automation["artifacts"]
        paths = {row["file_id"]: row["path"] for row in artifacts["generated_files"]}
        return {f"{row['file_id']}::{row['symbol_id']}": (paths[row["file_id"]], method_name(row["locator"])) for row in artifacts["generated_symbols"]}
    except (KeyError, TypeError, ValueError):
        return {}


def cases_of_tests(execution: Mapping[str, Any], automation: Mapping[str, Any] | None) -> dict[tuple[str, str], list[str]]:
    """``(path, method) -> the ids of the cases`` the generated test checks, by the implementation relations of *automation* (a helper of setup is no test), by the same ties
    as ``failure_texts``: nothing when the automation is not the one the run executed."""
    names = _method_index(execution, automation)
    found: dict[tuple[str, str], list[str]] = {}
    try:
        relations = automation["artifacts"]["implementation_relations"] if automation else []
    except (KeyError, TypeError):
        return {}
    for row in relations:
        place = names.get(f"{row.get('file_id')}::{row.get('symbol_id')}")
        if place and row.get("kind") != "setup" and row.get("case_id") not in found.setdefault(place, []):
            found[place].append(row["case_id"])
    return {place: ids for place, ids in found.items() if ids}


def failure_texts(execution: Mapping[str, Any], automation: Mapping[str, Any] | None) -> dict[tuple[str, str], str]:
    """``(path, method) -> text`` of each failure before its note: ``failed_methods[].message`` of the execution receipt (masked, the
    quotes whole), tied to its method by the symbols of the automation; nothing when the automation is not the one the run executed."""
    names = _method_index(execution, automation)
    return {names[row["nodeid"]]: str(row.get("message") or "") for row in execution.get("failed_methods") or []
            if isinstance(row, Mapping) and row.get("nodeid") in names}


def failure_places(execution: Mapping[str, Any], automation: Mapping[str, Any] | None) -> dict[tuple[str, str], dict[str, str]]:
    """``(path, method) -> {"failure_class", "place"}`` of each failure the receipt classed (a Java run of this version), by the same ties as
    ``failure_texts``; the place only where the class names one.  A failure of a type that says the stand was silent has the class ``stand``."""
    names = _method_index(execution, automation)
    return {names[row["nodeid"]]: {**{key: str(row[key]) for key in ("failure_class", "place") if row.get(key)},
                                   **({"failure_class": "stand"} if stand_is_silent(str(row.get("failure_type") or ""), str(row.get("message") or "")) else {})} for row in execution.get("failed_methods") or []
            if isinstance(row, Mapping) and row.get("nodeid") in names and row.get("failure_class")}


def flaky_names(execution: Mapping[str, Any], automation: Mapping[str, Any] | None) -> list[str]:
    """The names of the methods that failed and passed on a rerun, in the order of the receipt; a node the automation does not know is left out."""
    names = _method_index(execution, automation)
    return [names[row["nodeid"]][1] for row in execution.get("flaky_methods") or [] if isinstance(row, Mapping) and row.get("nodeid") in names]


def status_checks(document: Mapping[str, Any] | None) -> dict[str, bool]:
    """``assertion_id -> reads a status`` of each check of the canon: its ``actual`` is ``http_status``, or a ``project_result``
    whose name is the status («status», «statusCode» — R5–R8 read the code of the answer so, none has ``http_status``).  The label of
    a failure is the ``assertion_id`` of its check; a label the canon does not know (an old run, no canon) is not here."""
    checks: dict[str, bool] = {}
    try:
        for case in (document or {}).get("test_cases") or []:
            for step in case.get("steps") or []:
                for expectation in step.get("expectations") or []:
                    for assertion in expectation.get("assertions") or []:
                        actual = assertion.get("actual") or {}
                        checks[str(assertion["assertion_id"])] = actual.get("kind") == "http_status" or (
                            actual.get("kind") == "project_result" and bool(_STATUS_WORD.search(str(actual.get("name") or ""))))
    except (AttributeError, KeyError, TypeError):
        return {}
    return checks


def setup_lines(document: Mapping[str, Any] | None) -> dict[str, str]:
    """``setup_id -> the precondition line it prepares`` of each setup of the canon (1.2.0); nothing for a canon without setup."""
    try:
        return {str(item["setup_id"]): str(case["preconditions"][item["precondition_index"]]) for case in (document or {}).get("test_cases") or []
                for item in case.get("setup") or [] if item["precondition_index"] < len(case["preconditions"])}
    except (AttributeError, KeyError, TypeError):
        return {}


# the cause of a setup that did not succeed: the checks of these cases never ran
SETUP_CAUSE = "Подготовка не удалась: {setup_id} «{line}» — {count} автотест(ов); проверки этих кейсов не выполнялись — сначала почините подготовку (адрес, данные, доступ)"


def failure_groups(rows: Sequence[Mapping[str, Any]], texts: Mapping[tuple[str, str], str] | None = None,
                   checks: Mapping[str, bool] | None = None, setups: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """The failed methods of the findings (``file, method, ref, kind, message``) grouped by cause, the biggest group first:
    ``{"cause", "rule", "count", "methods"}``.  A status groups by the actual code, whatever was expected («all answered 403» is one
    cause).  The text of a method comes from *texts* (``failure_texts``); without it the note decides by the code and the class only.
    *checks* (``status_checks``): whether the check of the label reads a status, the same for a text and a note.  *setups* (``setup_lines``):
    a failure whose ref is a setup of the canon is the cause «подготовка не удалась», apart from the checks; setups that failed in the same words (the text without their ids) are one group."""
    texts, checks, setups = texts or {}, checks or {}, setups or {}
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        whole = texts.get((str(row.get("file")), str(row.get("method"))))
        if str(row.get("ref")) in setups:
            # a setup that failed in the same words is one cause whatever its id: the id is cut out of the text; no text, no merge
            text = SETUP_REF.sub("", str(row.get("message") or "") if whole is None else whole)
            rule, key, expected = failure_cause(str(row.get("kind") or ""), text, whole is not None)
            rule, key = ("setup", str(row.get("ref"))) if rule == "unknown" else ("setup", f"{rule}|{key}|{expected or ''}|{','.join(sorted(set(_CODE.findall(text))))}")
        else:
            rule, key, expected = failure_cause(str(row.get("kind") or ""), str(row.get("message") or "") if whole is None else whole,
                                                whole is not None, checks.get(str(row.get("ref"))))
        group = groups.setdefault((rule, key), {"rule": rule, "key": key, "expected": collections.Counter(), "methods": [], "setups": []})
        group["methods"].append(str(row.get("method")))
        if rule == "setup" and str(row.get("ref")) not in group["setups"]:
            group["setups"].append(str(row.get("ref")))
        if expected:
            group["expected"][expected] += 1
    found = []
    for group in groups.values():
        expected = ", ".join(f"{code} ({count})" for code, count in sorted(group["expected"].items(), key=lambda item: (-item[1], item[0])))
        cause = {"status": f"ответ {group['key']} вместо ожидаемого {expected}", "exception": f"исключение {group['key']}",
                 "text": group["key"]}.get(group["rule"], UNKNOWN_CAUSE)
        if group["rule"] == "setup":
            lines = list(dict.fromkeys(setups[item] for item in group["setups"]))
            cause = SETUP_CAUSE.format(setup_id=", ".join(group["setups"]), line="»; «".join(lines), count=len(group["methods"]))
        found.append({"cause": cause, "rule": group["rule"], "count": len(group["methods"]), "methods": group["methods"]})
    return sorted(found, key=lambda group: -group["count"])  # stable: among equal groups the first seen stays first


def one_cause(groups: Sequence[Mapping[str, Any]], failed: int) -> Mapping[str, Any] | None:
    """The group of the summary line: the biggest group of a rule that names a cause, when it holds at least ``ONE_CAUSE_MIN``
    methods and at least half of the *failed* ones; a text without its literals is a kind of mismatch, not one cause (R7, R8)."""
    top = next((group for group in groups if group["rule"] in CAUSE_RULES), None)
    return top if top and top["count"] >= ONE_CAUSE_MIN and 2 * top["count"] >= failed else None


_ROWS = re.compile(r"rows TC-[A-Za-z0-9_.:-]*[A-Za-z0-9_](?:\+TC-[A-Za-z0-9_.:-]*[A-Za-z0-9_])*")  # the cases of a group that failed, written by the package before the words of the failure


# a check of two plain values — a number, true, false, null — in the words of the frameworks: no text of an application fits it
_PLAIN = r"(-?\d{1,6}(?:\.\d{1,6})?|true|false|null)(?![^\W_]|\.)"  # «<» and «>» come as «_» from a note; a longer number may be a phone or a tax number of an answer
_PLAIN_PAIR = re.compile(rf"expected(?:\s+status\s+code)?:?\s{{0,4}}[<_]?\s?{_PLAIN}\s?[>_]?\s{{0,4}},?\s{{0,4}}but was:?\s{{0,4}}[<_]?\s?{_PLAIN}", re.IGNORECASE)


def _plain_pair(text: str) -> tuple[str, str] | None:
    """``(expected, actual)`` of a check of two plain values, as the texts of the frameworks write it; two codes of an answer are ``answer_codes``'."""
    found = _PLAIN_PAIR.search(text)
    return (found.group(1), found.group(2)) if found else None


def _note(reason: str, ref: str) -> str:
    """The mark's text: the label the finding is told by (*reason*) and what of its failure (*ref*) is no word of the application — two plain values, the code of the answer, else the class of the
    exception.  The mark stays in a file of the project the next agent reads, and an application can say «run it» in any of its messages; the whole text is in the receipt and the report."""
    pair, class_name = _plain_pair(_words(ref)), next((name for name in _EXCEPTION.findall(ref) if name not in _NOT_A_CAUSE), "")
    came, wanted, named = answer_codes(ref)
    said = f"ожидали {wanted}, пришло {came}" if came and wanted else f"ожидали {pair[0]}, пришло {pair[1]}" if pair else f"HTTP {came}" if named else class_name[:80]
    rows = _ROWS.match(ref)
    return " ".join(filter(None, (f"{MARK}: {_safe_words(reason)}", rows and rows.group(), said)))


def _split(content: str) -> tuple[list[str], str, bool]:
    newline = "\r\n" if "\r\n" in content else "\n"
    trailing = content.endswith(("\n",))
    lines = content.replace("\r\n", "\n").split("\n")
    if trailing:
        lines = lines[:-1]
    return lines, newline, trailing


def _join(lines: Sequence[str], newline: str, trailing: bool) -> str:
    return newline.join(lines) + (newline if trailing else "")


def _members(path: str, content: str, locators: Sequence[Mapping[str, object]]):
    symbols = [{"symbol_id": f"Q{index}", "locator": dict(locator)} for index, locator in enumerate(locators)]
    language = "python" if path.endswith(".py") else "java"
    slices = slice_file({"file_id": "quarantine", "path": path, "content": content.replace("\r\n", "\n"), "language": language}, symbols)
    return [slices.symbols[f"Q{index}"] for index in range(len(locators))], language


def is_marked(line: str) -> bool:
    return bool(_JAVA_LINE.match(line) or _PYTHON_LINE.match(line))


def quarantine(path: str, content: str, methods: Iterable[tuple[Mapping[str, object], str, str]]) -> str:
    """Label each ``(locator, reason, ref)`` method as a finding; an already marked method keeps its mark."""
    methods = list(methods)
    if not methods:
        return content
    lines, newline, trailing = _split(content)
    members, language = _members(path, content, [locator for locator, _reason, _ref in methods])
    inserts = []
    for member, (_locator, reason, ref) in zip(members, methods):
        first = lines[member.start - 1]
        if member.start >= 2 and is_marked(lines[member.start - 2]) or any(is_marked(line) for line in lines[member.start - 1:member.end]):
            continue
        indent = first[:len(first) - len(first.lstrip())]
        text = (f'@org.junit.jupiter.api.Tag("{TAG}") // {_note(reason, ref)}' if language == "java"
                else f"# {_note(reason, ref)}")
        inserts.append((member.start - 1, indent + text))
    for index, line in sorted(inserts, reverse=True):
        lines.insert(index, line)
    return _join(lines, newline, trailing)
