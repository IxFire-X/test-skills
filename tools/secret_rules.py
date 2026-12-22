"""The rules that decide whether a file, or a line of text, holds a secret: by its name and place, and by its content.

``secret_rule`` is the rule the inventory leaves a file out by and ``--cases`` refuses a CSV by, ``quoted_line_rule`` judges a line a
person is shown, ``token_signature_rule`` guards what a journal or a log writes.  The bytes of this module are part of the digest of the
scanner (``drift_scan``).
"""

from __future__ import annotations

import base64
import binascii
import re
from pathlib import Path
from typing import Iterator

from tools.scan_rules import SECRET_DIRS, is_source, shown_quotes

_PRIVATE_SUFFIXES = frozenset({".cer", ".crt", ".der", ".kdbx", ".key", ".p12", ".pfx", ".pem", ".ppk"})
_PRIVATE_NAMES = frozenset({".netrc", ".pgpass", "_netrc", "id_dsa", "id_ecdsa", "id_ed25519", "id_rsa", "pgpass.conf"})  # «machine … password», «host:port:db:user:password»
# the plural too (secrets.json, passwords.txt, api_keys.yaml) — but not «tokens»: tokens.json is the common name of design tokens.
_SECRET_NAME = re.compile(r"(?:^|[._-])(credentials?|passwords?|passwd|private|secrets?|token|api[_-]?keys?)(?:$|[._-])", re.I)
# the form of «scheme://user:password@» for text (str), where the old ``[A-Za-z][A-Za-z0-9+.-]*://…`` was still written: one attempt per
# run of scheme characters instead of one per letter of it (100 KB of letters — 8 s).  ``URL_CREDENTIALS_TEXT`` finds the credentials,
# ``URL_USERINFO_TEXT`` any user info (group 1 is everything before the user info, so a sub keeps it); the matches are the old ones.
URL_CREDENTIALS_TEXT = re.compile(r"(?<![A-Za-z0-9+.-])(?>[0-9+.-]*)[A-Za-z][A-Za-z0-9+.-]*+://[^/\s:@]+:[^/\s@]+@")
URL_USERINFO_TEXT = re.compile(r"(?<![A-Za-z0-9+.-])((?>[0-9+.-]*)[A-Za-z][A-Za-z0-9+.-]*+://)[^/@\s]+@")
# a credential URL of a SOURCE that is an example, not a secret (validate.py of marshmallow: «# e.g. 'ftp://foo:bar@ftp.example.org/'»): BOTH its host is a
# name RFC 2606 keeps for examples and its user and password are words of examples (or a <…>, ${…}, {{…}} placeholder) — a real password under
# example.com is still a secret.  Any other credential URL, anywhere in the file, keeps the file out.  ``_URL_PARTS`` looks ahead, so it judges every start the
# signature of ``url-credentials-v1`` finds (a second URL may begin inside the first), and a host never holds «@» (a password may).
_EXAMPLE_HOST = re.compile(rb"(?i)(?:^|\.)example\.(?:com|org|net)$|\.example$")
_EXAMPLE_WORD = re.compile(rb"(?i)(?:foo|bar|baz|user|username|login|pass|password|passwd|pwd|secret|xxx|changeme|example|<[^<>]*>|\$\{[^}]*\}|\{\{[^}]*\}\})")
_URL_PARTS = re.compile(rb"(?<![A-Za-z0-9+.-])(?=(?>[0-9+.-]*)[A-Za-z][A-Za-z0-9+.-]*+://(?P<user>[^/\s:@]+):(?P<password>[^/\s@]+)@(?P<host>[^/\s:@?#'\"<>)\]]*))")
_TOKEN_SIGNATURES = (
    ("token-assignment-v1", re.compile(rb"(?i)(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|token)\s*[:=]\s*['\"]?(?P<value>[A-Za-z0-9_./+=-]{8,})")),
    ("github-token-v1", re.compile(rb"\b(?:ghp|github_pat)_[A-Za-z0-9_]{16,}\b")),
    ("openai-key-v1", re.compile(rb"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("service-token-v1", re.compile(rb"\b(?:glpat[-_]|sk_live_|rk_live_|xox[bpars]-|hf_|npm_|pypi-)[A-Za-z0-9_-]{8,}")),
    ("aws-key-v1", re.compile(rb"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("google-key-v1", re.compile(rb"\bAIza[A-Za-z0-9_-]{20,}")),
    # ``\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+`` tried every «-eyJ» of a long run of base64url characters as a start and ran each to the
    # end of the run (100 KB of «-eyJ» — 2.4 s).  Every start of that kind ends at the same place, so one attempt per run says it all: from the start of a
    # run (nothing of the class before it), look ahead for an «eyJ» at a word boundary inside the run (at its start or after a dash) with a character after
    # it, then take the three dotted segments without backtracking.  The same matches, found once per run.
    ("jwt-v1", re.compile(rb"(?<![A-Za-z0-9_-])(?=(?:[A-Za-z0-9_]*+-)*?eyJ[A-Za-z0-9_-])[A-Za-z0-9_-]++\.[A-Za-z0-9_-]++\.[A-Za-z0-9_-]++")),
    # the same matches as ``[A-Za-z][A-Za-z0-9+.-]*://…`` (a run before «://» that holds a letter), tried once per
    # run: the old pattern re-read a long run of letters without «://» from each of its letters (140 KB — 28 s).
    ("url-credentials-v1", re.compile(rb"(?<![A-Za-z0-9+.-])(?>[0-9+.-]*)[A-Za-z][A-Za-z0-9+.-]*+://[^/\s:@]+:[^/\s@]+@")),
    ("private-key-pem-v1", re.compile(rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")),  # PEM, and «BEGIN PGP PRIVATE KEY BLOCK»
)
# token-assignment-v1 in a settings file: the key may be quoted («"api_key": "…"», YAML «"token": …»).  Not in documents and API-test collections
# (.md .txt .bru .hurl): there it is an example of the requirement, and the task document must never fall out (live/ 27.11: 58 such, none a secret).
_OPENAPI = re.compile(rb"(?m)^[ \t{]*[\'\"]?(?:openapi|swagger)[\'\"]?[ \t]*:[ \t]*[\'\"]?\d")  # an OpenAPI/Swagger document (its version) in .json/.yaml
_SETTINGS_SUFFIXES = frozenset({".json", ".yml", ".yaml", ".properties", ".ini", ".cfg", ".toml", ".conf"})
_HEADER_SETTINGS = _SETTINGS_SUFFIXES | {".sh", ".xml"}  # the settings a header of a request is written in
_QUOTED_ASSIGNMENT = re.compile(rb"(?i)(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|token)['\"]?\s*[:=]\s*['\"]?(?P<value>[A-Za-z0-9_./+=-]{8,})")
# token-assignment-v1 in a source file — the same keys, a quoted literal of 8+ characters on one line.
_SOURCE_TOKEN_LITERAL = re.compile(
    rb"(?i)(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|token)['\"]?\s*[:=]\s*(['\"])(?P<value>[^'\"\r\n]{8,})\1")
# the same literal after a type that stands between the name and the value: Kotlin/Swift/Scala ``val password: String = "…"``, TypeScript/Python ``password: string = '…'``,
# Go ``password := "…"`` and ``var password string = "…"`` — one rule for the form «name — type — a value in quotes», not one for each language.  All on one line (``[ \t]``,
# never ``\s``: «if not password:» and the next line is no declaration); no quote between the name and the type (an attribute); the quote of the value follows the sign at once, so a comparison (``{password: flag == "…"}``) is no declaration; a value
# with a blank is a sentence (``if not password: error = "Password is required"``), not a password: it is not read in this form.
_TYPE = rb"[A-Za-z_][\w.?]*"
_SOURCE_TYPED_LITERAL = re.compile(
    rb"(?i)(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|token)(?::[ \t]*" + _TYPE + rb"[ \t]*=|[ \t]*:=|[ \t]+" + _TYPE
    + rb"[ \t]+=)[ \t]*(['\"])(?P<value>[^'\"\s]{8,})\1")
_PROPERTY_NAME = re.compile(rb"[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)+")
# a password set in YAML/properties of any length and alphabet; an empty value or a ${placeholder} is no secret.
# the rule reads the value on the key's own line — YAML list items and quoted keys, any .json, XML elements, a
# ${X:default} with a default, a short secret.  Not a secret: an empty value, ${X} or ${X:}, a true/false/yes/no/on/off
# flag.  Message bundles (messages*.properties, ValidationMessages*.properties) are texts, never passwords.
_CONFIG_SUFFIXES = frozenset({".yml", ".yaml", ".properties", ".ini", ".cfg", ".toml", ".conf", ".sh"})  # not .txt: requirement documents are .txt too
_SHELL_REFERENCE = re.compile(rb"\s*['\"]?\$(?:\{[A-Za-z_][A-Za-z0-9_]*(?::?[-=+]|:?\?[^}]*)?\}|[A-Za-z_][A-Za-z0-9_]*|[0-9@*#?])['\"]?\s*")  # $VAR, ${VAR}, ${VAR:-} (empty), $1: a reference
_SHELL_DEFAULT = re.compile(rb"\$\{[A-Za-z_][A-Za-z0-9_]*:?[-=][^}]")  # ${VAR:-v} ${VAR-v} ${VAR:=v} ${VAR=v}: v is a value of the script, a secret
# the key is one atomic group.  What follows a key (a quote, a blank, «:», «=», «>») is not a word character, so the key must run to the end of its
# word run whichever keyword it holds — and trying every keyword of a long run, each with a second ``[\w.-]*`` to the end of the run, was k x n (100 KB of
# «pwd» did not finish).  The earliest keyword is enough.
_PASSWORD_KEY = rb"(?>[\w.-]*?(?:password|passwd|pwd|secret)[\w.-]*)"
_PASSWORD_LINE = re.compile(rb"(?im)^[ \t]*(?:-[ \t]+|(?:export|declare|local|readonly)[ \t]+(?:-\w+[ \t]+)*)?(['\"]?)" + _PASSWORD_KEY + rb"\1[ \t]*[:=][ \t]*(?P<value>[^\r\n]*)")
_PASSWORD_JSON = re.compile(rb'(?i)"' + _PASSWORD_KEY + rb'"\s*:\s*"(?P<value>(?:[^"\\]|\\.)*+)"')
# A tag is read up to its «>» and never over a «<»: neither may stand inside a start tag of well-formed XML, and a look-ahead that runs to the end of the text
# from every «<» of a file with no «>» was n squared (100 KB of «<a » — it did not finish).
_PASSWORD_XML = re.compile(rb"(?is)<(?P<tag>" + _PASSWORD_KEY + rb")(?:\s[^<>]*+)?(?<!/)>(?P<value>[^<]*)</(?P=tag)\s*>")
# a Spring XML bean property or map entry — <property name="password" value="…"/>, <entry key="secret" value="…"/>
_PASSWORD_XML_ATTR = re.compile(
    rb"(?is)<[\w:.-]+\s(?=[^<>]*\b(?:name|key)\s*=\s*([\"'])" + _PASSWORD_KEY + rb"\1)[^<>]*?\bvalue\s*=\s*([\"'])(?P<value>[^\"'>]*)\2")
_PLACEHOLDER = re.compile(rb"\$\{\{[^}]*\}\}|\$\{[^}:]*(?::(?P<default>[^}]*))?\}")  # ${{ secrets.X }}: a CI reference
_FLAG_VALUES = frozenset({b"true", b"false", b"yes", b"no", b"on", b"off"})
_MESSAGE_BUNDLE = re.compile(r"(?i)^(?:validation)?messages[\w.-]*\.properties$")


# Four forms that are no password, each a closed form of the whole value, each where the user said it (v0.11): a field type with its size in a document,
# a route in code and documents, a Russian phrase in code, «{{ name }}» in code and settings.  They loosen the decision of the inventory alone — never a
# cell of a CSV of cases nor a line a person is shown.
_DOCUMENT_SUFFIXES = frozenset({".md", ".markdown", ".mdx", ".txt", ".adoc", ".rst", ".bru", ".hurl"})
_LOOSE_DOCUMENT, _LOOSE_CODE, _LOOSE_SETTINGS = frozenset({"type", "route"}), frozenset({"route", "phrase", "braces"}), frozenset({"braces"})
_VALUE_END = r"""(?=$|[\s|,;\]*`'"\x01}]|[.)](?!\w))"""  # what may stand right after a value that ends here
_FIELD_TYPE = re.compile(
    r"(?i)(?:n?varchar2?|n?char(?:acter)?|n?text|string|number|numeric|decimal|int(?:eger)?|bigint|smallint|tinyint|float|double|real|binary|varbinary"
    r"|raw|bit|timestamp|datetime2?|time|blob|n?clob|uuid|guid|строка|число|целое|дробное|текст|символы)\(\d{1,5}(?:,[ \t]?\d{1,5})?\)" + _VALUE_END)
_SEGMENT = r"(?:v\d++|[a-z]++(?:[A-Z][a-z]++)*+(?:[-_.][a-z0-9]++)*+|\{\w++\}|:\w++)"  # «v1» first: the group of the route gives nothing back
_ROUTE = re.compile(r"/" + _SEGMENT + r"(?:/" + _SEGMENT + r")++/?" + _VALUE_END)
_PHRASE_WORD = re.compile(r"""[«"'(]*+(?:[А-Яа-яЁё]++(?:-[А-Яа-яЁё]++)*+|[A-Za-z]{1,5}+|\d{1,4}+)?+[.,!?:;)»"'…%—–-]*+""")  # Latin words and numbers stay short
_CYRILLIC_WORD = re.compile(r"[А-Яа-яЁё]{2}")
_BRACED_NAME = re.compile(r"\{\{[ \t]*+[A-Za-z_][\w.]*+[ \t]*+\}\}")  # a name alone: a filter and a tail are a value


def _russian_phrase(value: str) -> bool:
    words = value.split()
    return len(words) > 1 and sum(1 for word in words if _CYRILLIC_WORD.search(word)) >= 2 and all(_PHRASE_WORD.fullmatch(word) for word in words)


def _loosened_at(text: str, start: int, loose: frozenset[str]) -> bool:
    """Is the value of a document that begins at ``start`` a field type or a route, to its end."""
    return bool("type" in loose and _FIELD_TYPE.match(text, start) or "route" in loose and _ROUTE.match(text, start))


def _loosened_value(raw: bytes, loose: frozenset[str]) -> bool:
    """Is the whole value — a literal of code, a value of a line of a setting or of a specification, its quotes aside — one of the forms of ``loose``."""
    if not loose:
        return False
    value = raw.decode("utf-8", "replace").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    return bool("type" in loose and _FIELD_TYPE.fullmatch(value) or "route" in loose and _ROUTE.fullmatch(value)
                or "phrase" in loose and _russian_phrase(value) or "braces" in loose and _BRACED_NAME.fullmatch(value))


def _assigned(pattern: re.Pattern[bytes], contents: bytes, loose: frozenset[str]) -> bool:
    """Does ``pattern`` of «key — value» read a value that is none of the forms of ``loose``; the bytes are read as latin-1, a sign for a byte."""
    if not loose:
        return pattern.search(contents) is not None
    text = contents.decode("latin-1")
    return any(not _loosened_at(text, match.start("value"), loose) for match in pattern.finditer(contents))


def _real_credential_url(contents: bytes) -> bool:
    """Is there a credential URL that is no example: its host is no reserved name, or its user or password is no word of examples."""
    return any(not (_EXAMPLE_HOST.search(m["host"]) and _EXAMPLE_WORD.fullmatch(m["user"]) and _EXAMPLE_WORD.fullmatch(m["password"]))
               for m in _URL_PARTS.finditer(contents))


# A token in a header of HTTP — Authorization (Bearer, Basic), X-Api-Key, a pair of Cookie — and «Bearer <token>» in quotes with no name of a header (a
# constant of code, a pair of a collection).  Read in code, in settings and in a text a person is shown; not in a document, where such a line is the
# example of a requirement, and not by the guards of what a journal keeps (``token_signature_rule`` with no ``source``): a record is read by the rules
# it was written by.  Patterns of text: bytes are read as latin-1, a sign for a byte.
_HEADER_GAP = r"""['"]?\]?[ \t]*[:=,][ \t]*['"`]?"""  # between the name of a header and its value: of a line, a call, a map, a JSON
_HEADER_VALUE = r"[A-Za-z0-9._~+/=-]{8,}+"
_AUTHORIZATION = re.compile(r"\b(?:proxy-)?authorization" + _HEADER_GAP + r"(?P<scheme>bearer|basic)[ \t]+(?P<value>" + _HEADER_VALUE + r")", re.I | re.A)
_API_KEY_HEADER = re.compile(r"\bx-api-key" + _HEADER_GAP + r"(?P<value>" + _HEADER_VALUE + r")", re.I | re.A)
_COOKIE = re.compile(r"""\b(?:set-)?cookie['"]?\]?[ \t]*[:,][ \t]*['"`]?(?P<pairs>[A-Za-z0-9_.-]{1,64}+=[^\r\n'"`]{0,2000}+)""", re.I | re.A)
_COOKIE_PAIR = re.compile(r"""(?<![A-Za-z0-9_.-])(?P<name>[A-Za-z0-9_.-]{1,64}+)=(?P<value>[^;,\s'"`]*+)""")
_COOKIE_ATTRIBUTES = frozenset({"path", "domain", "expires", "max-age", "samesite", "secure", "httponly", "priority", "partitioned"})
_BEARER_LITERAL = re.compile(r"""(['"`])bearer[ \t]+(?P<value>[A-Za-z0-9._~+/=-]{20,}+)\1""", re.I | re.A)
_HEADER_WORD = re.compile(r"(?i)authorization|x-api-key|cookie")  # a line with none of them has no header
_QUOTE = re.compile(r"""['"`]""")
_PLAIN_WORD = re.compile(r"[a-z]++(?:[_-][a-z]++)*+|[A-Z]++(?:_[A-Z0-9]++)*+|[A-Z]?[a-z]++(?:[A-Z][a-z]++)++|[A-Z][a-z]++")


def _no_token(value: str) -> bool:
    """A word or a stub where a token stands: «token-authentication», «xxxxxxxx», «eyJ...»."""
    return "..." in value or not value.strip("xX*.-_") or bool(_PLAIN_WORD.fullmatch(value))


def _basic_pair(value: str) -> bool:
    try:
        return b":" in base64.b64decode(value + "=" * (-len(value) % 4), validate=True)
    except (binascii.Error, ValueError):
        return False


def _named_spans(text: str) -> Iterator[tuple[int, int]]:
    """The spans of the tokens that stand after the name of a header."""
    for match in _AUTHORIZATION.finditer(text):
        value = match.group("value")
        if _basic_pair(value) if match.group("scheme").lower() == "basic" else not _no_token(value):
            yield match.span("value")
    for match in _API_KEY_HEADER.finditer(text):
        if not _no_token(match.group("value")):
            yield match.span("value")
    for match in _COOKIE.finditer(text):
        for pair in _COOKIE_PAIR.finditer(text, match.start("pairs"), match.end("pairs")):
            value = pair.group("value")
            if len(value) >= 8 and pair.group("name").lower() not in _COOKIE_ATTRIBUTES and value[0] not in "$<{%" and not _no_token(value) \
                    and secret_value(value.encode("utf-8", "replace")):
                yield pair.span("value")


def header_spans(text: str) -> Iterator[tuple[int, int]]:
    """The spans of the tokens of the headers of ``text`` and of its «Bearer <token>» literals."""
    yield from _named_spans(text)
    for match in _BEARER_LITERAL.finditer(text):
        if not _no_token(match.group("value")):
            yield match.span("value")


def _header_in(contents: bytes, *, code: bool) -> bool:
    """Is there a token of a header; ``code``: a source, where a header counts on a line that has a quote before the value — a line of a comment has none."""
    text = contents.decode("latin-1")
    if not code:
        return any(True for _ in header_spans(text))
    if any(not _no_token(match.group("value")) for match in _BEARER_LITERAL.finditer(text)):
        return True
    for line in text.split("\n"):  # line by line: the first quote of a line is looked for once, however many headers stand on it
        if _HEADER_WORD.search(line) and (quote := _QUOTE.search(line)) and any(start > quote.start() for start, _end in _named_spans(line)):
            return True
    return False


# The forms of a password v0.11 reads beside the «key = value» above.  A call that sets a password, «pass» as a whole word of a name, a value in
# backticks; of a build, a Dockerfile and SQL — the lines they write it in; of a kubeconfig — its key.  Read in the inventory of the files they stand in
# (a document keeps its examples) and in every line a person is shown; the guards of a journal read as before.
_SET = rb"""(['"`])(?P<value>(?:(?!\$\{)[^'"`\s]){8,})\1"""  # a value in quotes, 8 signs and no blank
_PASSWORD_CALLS = (
    re.compile(rb"(?i)(?:\b(?:set|with)\w*?|\.)(?:password|passwd|pwd)[ \t]*\([ \t]*" + _SET + rb"[ \t]*\)"),  # setPassword("v"), .password("v")
    re.compile(rb"""(?i)\.(?:put|set|setproperty|param)\([ \t]*['"][\w.-]*(?:password|passwd|pwd)['"][ \t]*,[ \t]*""" + _SET),  # put("password", "v")
    re.compile(rb"""(?i)\bgetConnection\([^()\r\n]{0,200}?,[ \t]*['"][^'"\r\n]*['"][ \t]*,[ \t]*""" + _SET + rb"[ \t]*\)"),  # (url, user, "v")
)
_PASS_VARIABLE = re.compile(rb"""(?:(?<![A-Za-z])(?:pass|PASS)|(?<=[a-z0-9])Pass)(?![A-Za-z])['"]?[ \t]*(?::=|[:=])[ \t]*""" + _SET)  # dbPass = "v"
_TICKS = re.compile(rb"""(?i)(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|token)['"]?[ \t]*[:=][ \t]*(`)(?P<value>(?:(?!\$\{)[^`\r\n]){8,})`""")
_TICK_SUFFIXES = frozenset({".js", ".jsx", ".ts", ".tsx", ".go"})  # the languages where backticks hold a string
_FORM_WORD = re.compile(rb"(?i)pass|pwd|getconnection|`")  # a line with none of them has no such form
_COMMENT_LINE = re.compile(rb"[ \t]*(?://|/\*|\*(?!\w)|#|--|<!--)")
_EXAMPLE_VALUES = frozenset({b"password", b"secret", b"changeme"})  # «setPassword("password")» of a test: a new form says nothing of exactly these
_BUILD_PASSWORD = re.compile(rb"""(?<![\w.])password(?:[ \t]*=[ \t]*|[ \t]+)(['"])(?P<value>[^'"$\r\n]{4,})\1""")  # password 'v' of build.gradle
_IMAGE_PASSWORD = re.compile(rb"(?im)^[ \t]*(?:ENV|ARG)[ \t]+\w*(?:PASSWORD|PASSWD|PWD|PASS|SECRET|TOKEN)(?:[ \t]*=[ \t]*|[ \t]+)(?P<value>[^\s$=<{]{4,})[ \t\r]*$")
_SQL_PASSWORD = re.compile(rb"(?i)\b(?:identified[ \t]+by|password)[ \t]+'(?P<value>[^'$<{\r\n]{4,})'")
_CLIENT_KEY = re.compile(rb"client-key-data[ \t]*:[ \t]*[A-Za-z0-9+/=]{40,}")  # the private key of a kubeconfig, in base64
_PASS_SETTING = re.compile(rb"""(?m)^[ \t]*(?:-[ \t]+|export[ \t]+)?(['"]?)(?:(?i:pass)|(?>[\w.-]*?(?:[_.-](?i:pass)|(?<=[a-z0-9])Pass)(?![\w.-])))\1[ \t]*[:=][ \t]*(?P<value>[^\r\n]*)""")
_PASS_MEMBER = re.compile(rb"""(?<=")(?:(?i:pass)|(?>[\w.-]*?(?:[_.-](?i:pass)|(?<=[a-z0-9])Pass)(?=")))"[ \t\r\n]*:[ \t\r\n]*(?P<value>"(?:[^"\\]|\\.)*+")""")
_NUMBER = re.compile(rb"[+-]?\d[\d_.,]*%?|null|~")


def _no_value(value: bytes) -> bool:
    """A stub or a placeholder of a new form: «xxxxxxxx», «********», «<password>», «{{ x }}», «$NAME», a dotted name of a property."""
    text = value.decode("utf-8", "replace")
    placeholder = _BRACED_NAME if text.startswith("{{") else _NO_VALUE
    return not value.strip(b"xX*.-_") or bool(placeholder.fullmatch(text) or _PROPERTY_NAME.fullmatch(value))


def _set_in_code(contents: bytes, *, ticks: bool, loose: frozenset[str]) -> bool:
    """A call that sets a password, a «pass» variable, a value in backticks — line by line: a call in a line of a comment is not read."""
    for line in contents.split(b"\n"):
        if not _FORM_WORD.search(line):
            continue
        values = [] if _COMMENT_LINE.match(line) else [match["value"] for call in _PASSWORD_CALLS for match in call.finditer(line)
                                                        if match["value"] not in _EXAMPLE_VALUES]
        values += [match["value"] for match in _PASS_VARIABLE.finditer(line)]
        values += [match["value"] for match in _TICKS.finditer(line)] if ticks else []
        if not all(_no_value(value) or _loosened_value(value, loose) for value in values):
            return True
    return False


def _pass_of_setting(contents: bytes, suffix: str) -> bool:
    """«pass: v» of a setting, «"dbPass": "v"» of a JSON: a string of 4 signs with no blank — not a flag, a number or a share of a report."""
    for match in (_PASS_MEMBER if suffix == ".json" else _PASS_SETTING).finditer(contents):
        value = match["value"].strip()
        quoted = len(value) > 1 and value[:1] == value[-1:] and value[:1] in (b"'", b'"')
        value = value[1:-1] if quoted else value.split(b" #")[0].strip()  # a comment of YAML stands after a blank
        if len(value) >= 4 and not any(byte in value for byte in b" \t") and secret_value(value) and not _no_value(value) \
                and not _NUMBER.fullmatch(value):
            return True
    return False


def _new_form(path: Path, contents: bytes, place: str | None, loose: frozenset[str] = frozenset()) -> str | None:
    """The rule of the forms above; ``place``: where ``contents`` stand — ``"code"``, ``"settings"``, ``"shown"`` (a line a person is shown), None."""
    name, suffix = path.name.casefold(), path.suffix.casefold()
    if (place in ("settings", "shown") or not suffix) and _CLIENT_KEY.search(contents):
        return "private-key-pem-v1"
    if place in ("code", "shown") and _set_in_code(contents, ticks=place == "shown" or suffix in _TICK_SUFFIXES, loose=loose):
        return "token-assignment-v1"
    built = [_BUILD_PASSWORD] if suffix == ".gradle" else []
    built += [_IMAGE_PASSWORD] if name.startswith("dockerfile") or suffix == ".dockerfile" or place == "shown" else []
    built += [_SQL_PASSWORD] if suffix == ".sql" or place == "shown" else []
    if any(not _no_value(match["value"]) and secret_value(match["value"]) for form in built for match in form.finditer(contents)):
        return "password-assignment-v1"
    if (place in ("settings", "shown") and (suffix in _CONFIG_SUFFIXES or suffix == ".json") and not _MESSAGE_BUNDLE.match(path.name)
            and _pass_of_setting(contents, suffix)):
        return "password-assignment-v1"
    return None


def token_signature_rule(contents: bytes, *, source: bool = False, settings: bool = False, headers: bool | None = None,
                         loose: frozenset[str] = frozenset()) -> str | None:
    """Return the existing scanner rule for a credential-like byte sequence; ``settings``: a settings file, where the key may be quoted;
    ``headers``: read the headers of HTTP too — by default where the text is a line of code (``source``)."""
    found = _signature_found(contents, source=source, settings=settings, loose=loose)
    if found is None and (source if headers is None else headers) and _header_in(contents, code=False):
        return "token-assignment-v1"
    return found


def _signature_found(contents: bytes, *, source: bool, settings: bool, loose: frozenset[str]) -> str | None:
    if source:
        # in source code only a string literal is a secret — `this.password = password;` or
        # `Token token = read();` assign a variable, and a dotted property name ("java.net.socks.password") is a name.
        literal = any(not (_PROPERTY_NAME.fullmatch(match.group("value")) or _loosened_value(match.group("value"), loose))
                      for pattern in (_SOURCE_TOKEN_LITERAL, _SOURCE_TYPED_LITERAL) for match in pattern.finditer(contents))
        return "token-assignment-v1" if literal else next((rule_id for rule_id, signature in _TOKEN_SIGNATURES if rule_id != "token-assignment-v1" and (
            signature.search(contents) if rule_id != "url-credentials-v1" else _real_credential_url(contents))), None)
    # Shell ${NAME:+word} substitutes word; it does not assign word to NAME.
    # Keep word visible, including any real assignment or service token inside it.
    assignments = re.sub(rb"(\$\{[A-Za-z_][A-Za-z0-9_]*):\+", rb"\1 ", contents)
    return next((rule_id for rule_id, signature in _TOKEN_SIGNATURES if rule_id != "token-assignment-v1" and signature.search(contents)
                 or rule_id == "token-assignment-v1" and _assigned(_QUOTED_ASSIGNMENT if settings else signature, assignments, loose)), None)


def signature_rule(path: Path, contents: bytes) -> str | None:
    """The first rule of the signatures — a token, a private key, an address with a login and a password — that reads ``contents`` of a document, as it is
    and with the quotes the format hides shown.  No rule of «key — value»: ``token_signature_rule`` tries that one first, and where both stand in a text it
    names it, not the signature."""
    return next((rule_id for text in (contents, shown_quotes(path.suffix, contents)) for rule_id, signature in _TOKEN_SIGNATURES
                 if rule_id != "token-assignment-v1" and signature.search(text)), None)


# A key in quotes the format hides (``shown_quotes`` marks them \x01): in any format but a spec.  A key in the plain quotes of a document stays
# the example of a requirement (``_QUOTED_ASSIGNMENT`` reads it in settings files only).
_HIDDEN_KEY = re.compile(rb"(?i)(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|token)\x01\s*[:=]\s*[\x01'\"]?(?P<value>[A-Za-z0-9_./+=-]{8,})")
# A document writes a password the signature of tokens does not read: a value in quotes made of any characters but blanks and quotes, and the
# keys «пароль» and «pwd», in quotes or not (both patterns look first at the first letter of a key: for time alone).  A word of Russian letters alone in no quotes is a word of the text; a placeholder is no value.
TITLE_WORD = re.compile(r"[А-Яа-яЁё]+\Z")
_DOCUMENT_FORM = (r"""(?i)(?=[apstп])(?:(?P<token>api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|token)|(?<![a-z])pwd|пароль)%s\s*[:=]\s*"""
                  r"""(?:(?P<q>[\x01'"])(?P<quoted>[^\s\x01'"]{8,}+)(?P=q)|(?P<bare>[^\s\x01'",;]{8,}+))""")
_DOCUMENT_FORMS = {settings: re.compile(_DOCUMENT_FORM % (r"""[\x01'"]?""" if settings else r"\x01?")) for settings in (False, True)}
# a placeholder: a name in angles with no other sign, a variable in capitals, in small letters or in camel case («$Adm1nPass» is none of them)
_NO_VALUE = re.compile(r"<[\w\s./:|-]*>|\{\{[^{}]*\}\}|\$(?:[A-Z_][A-Z0-9_]*|[a-z_][a-z0-9_]*|[a-z]+(?:[A-Z][a-z]*)+)|\$[\w.-]+\$|\*+")
# What those two leave out: a value of any characters in no quotes under the keys of the signature (it reads its own alphabet only), and what
# Markdown writes around a value: a decorated key, backticks, a row of a table, an arrow, a dash.  The exceptions below are of these readings
# alone: a word of letters, a ``#{…}`` parameter, a short default of a placeholder, the word of ``${NAME:+…}``, ``&name=`` after a value of curl.
_SIGNATURE_KEY = r"(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|token)"
_ANY_KEY = r"(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|token|(?<![a-z])pwd|пароль)"
_LOOSE_FORM = (r"(?i)(?=[apstп|])(?:" + _SIGNATURE_KEY + r"%s\s*[:=]\s*"
               r"|" + _ANY_KEY + r"(?:[*_`]{1,3}\x01?\s*[:=]\s*|\s*[:=]\s*(?:\*{1,3}[ \t]+|(?=[*`]))|[*_`]{0,3}[ \t]*(?:=>|->|→|[—–]|[ \t]-[ \t])[ \t]*)"
               r"|\|[ \t]*[*_`]{0,3}" + _ANY_KEY + r"[*_`]{0,3}[ \t]*\|[ \t]*)"
               r"""[*_`\x01'"]{0,4}(?P<value>(?:(?!&[\w.-]+=)[^\s\x01'",;]){8,}+)""")
_LOOSE_FORMS = {settings: re.compile(_LOOSE_FORM % (r"""[\x01'"]?""" if settings else r"\x01?")) for settings in (False, True)}
_LOOSE_NO_VALUE = re.compile(r"#\{[^{}]*\}|\$\{[^}:]*:[^}]{0,7}\}")
_SHELL_WORD = re.compile(r"(\$\{[A-Za-z_][A-Za-z0-9_]*):\+")  # as ``token_signature_rule``: the word of ``:+`` is no value of the name


def text_word(value: str) -> bool:
    """Letters alone, whatever stands around them, are a word of a text."""
    core = value.strip("()[]{}<>_.:!?|…\\")
    return bool(core) and all(char.isalpha() or char in "-/" for char in core)


def _loose_spans(text: str, settings: bool, loose: frozenset[str] = frozenset()) -> Iterator[tuple[int, int]]:
    """The span of the value of each reading of ``_LOOSE_FORM`` that is a secret."""
    for match in _LOOSE_FORMS[settings].finditer(text):
        raw = match.group("value")
        value = raw.strip("`*|")  # the marks of Markdown around it
        if len(value) >= 8 and not (text_word(value) or _NO_VALUE.fullmatch(value) or _LOOSE_NO_VALUE.fullmatch(value)) \
                and secret_value(value.encode("utf-8")) and not _loosened_at(text, match.start("value") + len(raw) - len(raw.lstrip("`*|")), loose):
            yield match.span("value")


def _loose_form(marked: bytes, settings: bool, loose: frozenset[str]) -> bool:
    return any(True for _ in _loose_spans(_SHELL_WORD.sub(r"\1 ", marked.decode("utf-8", "replace")), settings, loose))


def _document_spans(text: str, settings: bool, loose: frozenset[str] = frozenset()) -> Iterator[tuple[int, int]]:
    """The span of the value of each reading of ``_DOCUMENT_FORM`` that is a secret; ``settings``: the key may stand in plain quotes."""
    for match in _DOCUMENT_FORMS[settings].finditer(text):
        quoted, bare = match.group("quoted"), match.group("bare")
        if quoted is None and (match.group("token") or TITLE_WORD.match(bare)):  # the keys of the signature in no quotes are its own to judge
            continue
        group = "quoted" if quoted else "bare"
        if not _NO_VALUE.fullmatch(quoted or bare) and secret_value((quoted or bare).encode("utf-8")) and not _loosened_at(text, match.start(group), loose):
            yield match.span(group)


def _document_form(marked: bytes, settings: bool, loose: frozenset[str]) -> bool:
    """Whether the text, the hidden quotes marked, assigns a value in one of those forms; ``settings``: the key may stand in plain quotes."""
    return any(True for _ in _document_spans(marked.decode("utf-8", "replace"), settings, loose))


_ASSIGNED = re.compile(r"(?i)(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|token)['\"]?\s*[:=]\s*['\"]?(?P<value>[A-Za-z0-9_./+=-]{8,})")


def assigned_spans(text: str) -> list[tuple[int, int]]:
    """The spans of the values the content rules read as set to a key in the text of one cell of a CSV (a key may stand in its plain quotes):
    the signature of tokens, ``_document_form``, ``_loose_form`` and ``header_spans`` — what a replacement of the value must take out."""
    return [*(match.span("value") for match in _ASSIGNED.finditer(text)), *_document_spans(text, True), *_loose_spans(text, True), *header_spans(text)]


def _content_rule(path: Path, contents: bytes, *, source: bool, settings: bool, spec: bool = False, place: str | None = None,
                  loose: frozenset[str] = frozenset()) -> str | None:
    """The content rules in their order: the token signature, as written and with the quotes the format hides shown; the password of a settings
    file; a key in such quotes (not in a spec) and, of a document, ``_document_form`` and ``_loose_form``; the new forms and the tokens of the
    headers (``place``: as ``_new_form``'s).  Those two come last: a file keeps the rule it had.  ``loose``: the forms that are no secret here."""
    rule_id = token_signature_rule(contents, source=source, settings=settings, headers=False, loose=loose) or token_signature_rule(
        shown_quotes(path.suffix, contents), loose=loose)
    if rule_id is None and _has_password(path, contents, loose):
        rule_id = "password-assignment-v1"
    if rule_id is None:
        marked = shown_quotes(path.suffix, contents, b"\x01")
        if not spec and _assigned(_HIDDEN_KEY, marked, loose) or not source and (
                _document_form(marked or contents, settings, loose) or _loose_form(marked or contents, settings, loose)):
            rule_id = "token-assignment-v1"
    if rule_id is None:
        rule_id = _new_form(path, contents, place, loose)
    if rule_id is None and place and any(_header_in(text, code=place == "code") for text in (contents, shown_quotes(path.suffix, contents)) if text):
        rule_id = "token-assignment-v1"
    return rule_id


def quoted_line_rule(suffix: str, line: str) -> str | None:
    """``_content_rule`` for a line quoted from a document of ``suffix``, judged as the inventory judges a file of that suffix and no stricter:
    the one check of a text a person is shown."""
    return _content_rule(Path("line" + suffix), line.encode("utf-8", errors="replace"), source=False, settings=suffix.casefold() in _SETTINGS_SUFFIXES,
                         place="shown")


def shown_word(text: object, place: str) -> str:
    """A word of a file of the person — a module id, an interpreter, a line of an older ``.skillsrc``, the text of an error of its parse — as a message may carry it: the word itself, or
    ``place`` (the file and the field or the line a person looks at) where the rules read it as a password or a token.  The check is ``quoted_line_rule``'s: nothing else is hidden."""
    word = str(text)
    return word if quoted_line_rule("", word) is None else f"<{place}: значение скрыто>"


def secret_rule(path: Path, contents: bytes, project_path: str | None = None) -> tuple[str, str] | None:
    name = path.name.casefold()
    if project_path is not None and not is_source(path.name) and any(
            part.casefold() in SECRET_DIRS for part in project_path.split("/")[:-1]):
        return "secret-directory-v1", "credential-material"
    if name == ".env" or name.startswith(".env.") or name.endswith(".env"):  # .env, .env.local, prod.env, secrets.env
        return "filename-dotenv-v1", "dotenv"
    if path.suffix.casefold() in _PRIVATE_SUFFIXES or name in _PRIVATE_NAMES:
        return "private-extension-v1", "private-material"
    # a secret-looking name is a rule for non-source files; a source file is judged by its content.
    # Secret directories are left out by place (scan_rules.directory_reason); inside src/ only their non-source files (above).
    if not is_source(path.name) and _SECRET_NAME.search(path.stem):
        return "secret-filename-v1", "credential-material"
    spec = path.suffix.casefold() in _SETTINGS_SUFFIXES and bool(_OPENAPI.search(contents[:4096]))  # a spec is a document: its examples stay
    suffix = path.suffix.casefold()
    place = "code" if is_source(path.name) or suffix == ".gradle" else "settings" if suffix in _HEADER_SETTINGS and not spec else None
    loose = (_LOOSE_CODE if place == "code" else _LOOSE_SETTINGS if place == "settings"
             else _LOOSE_DOCUMENT if suffix in _DOCUMENT_SUFFIXES or spec else frozenset())
    rule_id = _content_rule(path, contents, source=is_source(path.name), settings=suffix in _SETTINGS_SUFFIXES and not spec, spec=spec, place=place, loose=loose)
    return None if rule_id is None else (rule_id, "token-signature")


def secret_value(raw: bytes) -> bool:
    """A value is a secret unless it is empty, a flag, or only placeholders without a default."""
    value = raw.strip()
    if len(value) >= 2 and value[:1] == value[-1:] and value[:1] in (b"'", b'"'):
        value = value[1:-1].strip()
    if not value or value.lower() in _FLAG_VALUES:
        return False
    placeholders = list(_PLACEHOLDER.finditer(value, 0, value.rfind(b"}") + 1))  # each match ends at a «}»: past the last one only failures, each to the end
    if placeholders and not b"".join(value[a:b] for a, b in zip([0, *(m.end() for m in placeholders)], [*(m.start() for m in placeholders), len(value)])).strip():
        return any((match.group("default") or b"").strip() for match in placeholders)
    return True


def _has_password(path: Path, contents: bytes, loose: frozenset[str] = frozenset()) -> bool:
    suffix = path.suffix.casefold()
    if suffix in _CONFIG_SUFFIXES:
        if _MESSAGE_BUNDLE.match(path.name):
            return False
        return any((secret_value(value := match.group("value")) and not _loosened_value(value, loose) or suffix == ".sh" and _SHELL_DEFAULT.search(value))
                   and not (suffix == ".sh" and _SHELL_REFERENCE.fullmatch(value)) for match in _PASSWORD_LINE.finditer(contents))
    if suffix == ".json":
        return any(secret_value(match.group("value")) and not _loosened_value(match.group("value"), loose) for match in _PASSWORD_JSON.finditer(contents))
    if suffix == ".xml":
        return any(secret_value(match.group("value")) and not _loosened_value(match.group("value"), loose)
                   for pattern in (_PASSWORD_XML, _PASSWORD_XML_ATTR) for match in pattern.finditer(contents))
    return False
