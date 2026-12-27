"""The rules that decide whether a file, or a line of text, holds a secret: by its name and place, and by its content.

``secret_rule`` is the rule the inventory leaves a file out by and ``--cases`` refuses a CSV by, ``quoted_line_rule`` judges a line a
person is shown, ``token_signature_rule`` guards what a journal or a log writes.  The bytes of this module are part of the digest of the
scanner (``drift_scan``).
"""

from __future__ import annotations

import base64
import binascii
import re
from bisect import bisect_left
from pathlib import Path
from typing import Any, Iterator

from tools.scan_rules import SECRET_DIRS, is_source, shown_quotes

_PRIVATE_SUFFIXES = frozenset({".cer", ".crt", ".der", ".kdbx", ".key", ".p12", ".pfx", ".pem", ".ppk"})
_PRIVATE_NAMES = frozenset({".netrc", ".pgpass", "_netrc", "id_dsa", "id_ecdsa", "id_ed25519", "id_rsa", "pgpass.conf"})  # «machine … password», «host:port:db:user:password»
# the plural too (secrets.json, passwords.txt, api_keys.yaml) — but not «tokens»: tokens.json is the common name of design tokens.
_SECRET_NAME = re.compile(r"(?:^|[._-])(credentials?|passwords?|passwd|private|secrets?|token|api[_-]?keys?)(?:$|[._-])", re.I)
# a list of them with a blank or a bracket for a border («my passwords.txt»), for a file that is no prose.  The plural alone: «Reset password.txt», «Get token.bru», «Client credentials.bru» are
# names of requirements and of requests, read as v0.11 read them; what they hold is judged by the rules of the content
_SECRET_WORDS_NAME = re.compile(r"(?:^|[ ()._-])(passwords|secrets)(?:$|[ ()._-])", re.I)
_PROSE_SUFFIXES = frozenset({".md", ".markdown", ".mdx", ".adoc", ".rst"})
# a page, a request or a migration about a password («reset_password.html», «09-login-empty-password.bru»): «password» in the singular beside a word of what is done with it or of a wrong one, and no
# other secret word.  «db-password.xml» and «password.html» say no such thing and stay closed; what an opened file holds is judged by the rules of the content
_PASSWORD_PAGES = frozenset({".html", ".htm", ".mjml", ".xml", ".bru", ".http"})
_PASSWORD_DEEDS = frozenset({"reset", "forgot", "forgotten", "change", "update", "recover", "recovery", "restore", "empty", "wrong", "invalid", "incorrect", "short", "weak", "expired", "validation", "policy", "reuse"})
_NAME_PASSWORD = re.compile(r"(?:(?<=[._-])|^)password(?=$|[._-])", re.I)
_COPY_MARK = re.compile(r"(?: ?\(\d{1,3}\)| - (?:копия|copy))++$", re.I)  # what a file manager writes to the name of a copy: the copy is what the file is
# the form of «scheme://user:password@» for text (str), where the old ``[A-Za-z][A-Za-z0-9+.-]*://…`` was still written: one attempt per
# run of scheme characters instead of one per letter of it (100 KB of letters — 8 s).  ``URL_CREDENTIALS_TEXT`` finds the credentials,
# ``URL_USERINFO_TEXT`` any user info (group 1 is everything before the user info, so a sub keeps it); the matches are the old ones.
URL_CREDENTIALS_TEXT = re.compile(r"(?<![A-Za-z0-9+.-])(?>[0-9+.-]*)[A-Za-z][A-Za-z0-9+.-]*+://[^/\s:@]+:[^/\s@]+@")
URL_USERINFO_TEXT = re.compile(r"(?<![A-Za-z0-9+.-])((?>[0-9+.-]*)[A-Za-z][A-Za-z0-9+.-]*+://)[^/@\s]+@")
# the name of a header that carries a secret, before whatever holds its value: «Authorization=[Basic …]» of a Java map has no form the rules of the values read, so the name alone hides the line
SECRET_HEADER_LINE = re.compile(r"(?<![A-Za-z])(?:(?:proxy-|www-)?authorization|(?:set-)?cookie|x-(?:[a-z]{1,20}-){0,3}(?:key|token|auth))(?![A-Za-z])\W{0,4}[=:,(\[]", re.I)
# the name of a header whose value no file may hold, wherever the header stands: «auth» as the start of a word but «author» of none, and the key of idempotency is no secret
_SECRET_HEADER_NAME = re.compile(r"authorization|cookie|token|secret|password|api[-_]?key|session|csrf|subscription-key|access-key|signature|(?<![a-z])auth(?!ors?(?![a-z]))"
                                 r"|(?<![a-z])x-(?:(?!idempotency-)[a-z]{1,20}-){0,3}key(?![a-z])", re.I)
# the names that are told as a header with no word «headers» over them: the whole text, never a word of it («add-auth» of a command line)
_HEADER_ALONE = re.compile(r"(?:proxy-)?authorization|x-(?:[a-z]{1,20}-){0,3}(?:key|token|auth)", re.I)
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
# (.md .txt .bru .hurl): there it is an example of the requirement, and the task document must never fall out (our runs: 58 such, none a secret).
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


# Four forms that are no password, each a closed form of the whole value, each only where it is met: a field type with its size in a document,
# a route in code and documents, a Russian phrase in code, «{{ name }}» in code and settings.  They loosen the decision of the inventory alone — never a
# cell of a CSV of cases nor a line a person is shown.
_DOCUMENT_SUFFIXES = frozenset({".md", ".markdown", ".mdx", ".txt", ".adoc", ".rst", ".bru", ".hurl"})
_LOOSE_DOCUMENT, _LOOSE_CODE, _LOOSE_SETTINGS = frozenset({"type", "route"}), frozenset({"route", "phrase", "braces"}), frozenset({"braces"})
_VALUE_END = r"""(?=$|[\s|,;\]*`'"\x01}]|[.)](?!\w))"""  # what may stand right after a value that ends here
_FIELD_TYPE = re.compile(
    r"(?i)(?:n?varchar2?|n?char(?:acter)?|n?text|string|number|numeric|decimal|int(?:eger)?|bigint|smallint|tinyint|float|double|real|binary|varbinary"
    r"|raw|bit|timestamp|datetime2?|time|blob|n?clob|uuid|guid|строка|число|целое|дробное|текст|символы)\(\d{1,5}(?:,[ \t]?\d{1,5})?\)" + _VALUE_END)
# a word that is never a value, in a document of prose alone: the closed list — whether a field must be given, and the types of a field in letters alone (the short ones
# are no finding: a value has 8 signs), and the names of the fields of an answer of OAuth.  The words in small letters, capitals or with a first capital, the names as they are; not in quotes, to a
# blank, the end or the signs of a sentence or of Markdown before one.  What stands behind it on the line must be such words, words of Russian letters or a Russian phrase (``_plain_tail``):
# «password: required, <a password>» keeps the document out.
_WORD_SUFFIXES = frozenset({".md", ".txt", ".adoc", ".rst"})
_WORDS = ("required", "optional", "mandatory", "undefined", "nullable", "character", "timestamp", "datetime", "smallint", "varbinary")
_FIELD_NAMES = ("access_token", "refresh_token", "id_token", "token_type", "expires_in")
_CLOSED_WORDS = frozenset(form for word in _WORDS for form in (word, word.capitalize(), word.upper())) | frozenset(_FIELD_NAMES)
_WORD = re.compile(r"""(?<!['"\x01])(?:""" + "|".join(sorted(_CLOSED_WORDS)) + r""")(?=[.,;)\]}|`*'"\x01]*+(?:\s|$))""")
# a line of code of the same documents that asks the program for the value: a call or an index behind a dot or a name, to its end.  Names of letters alone, a name in quotes only where the value is
# looked up by it (an index, ``get``, ``getenv``, ``getProperty``), a method and its arguments as code writes them (from a small letter, or a constant in capitals), and behind «=» alone, not «:» or a
# cell of a table: a value written beside the code, inside it or as a default keeps the document out (``_plain_tail`` reads what stands behind).
_CODE_NAME = r"[A-Za-z_]{1,40}+"
_CODE_KEY = r"""(?P<{0}>['"\x01])[A-Za-z_][A-Za-z_.-]{{0,60}}+(?P={0})"""
_CODE_ARGUMENT = rf"(?:[a-z_][A-Za-z_]{{0,39}}+(?:\.{_CODE_NAME}){{0,4}}+|[A-Z][A-Z_]{{1,39}}+(?![a-z]))"
_CODE_ARGUMENTS = rf"{_CODE_ARGUMENT}(?:,[ ]?{_CODE_ARGUMENT}){{0,5}}+"
_CODE_VALUE = re.compile(rf"{_CODE_NAME}(?:\.{_CODE_NAME}){{0,4}}+\[{_CODE_KEY.format('index')}\]|(?:{_CODE_NAME}\.){{1,4}}(?:get|getenv|getProperty)\({_CODE_KEY.format('name')}\)"
                         rf"|(?:{_CODE_NAME}\.){{1,4}}[a-z_][A-Za-z_]{{0,39}}+\((?:{_CODE_ARGUMENTS})?\)")
_TAIL_SIGNS = " .,;:!?()[]{}|*_`'\"\x01«»…%/\\–—-"  # what stands around a word of a sentence, of a table or of Markdown
_RUSSIAN_WORD = re.compile(r"[А-Яа-яЁё]+(?:-[А-Яа-яЁё]+)*")
_TAIL_LIMIT = 400  # signs of a line read behind the word: a longer one keeps the document out (and the time of a line of many keys is bounded)
_SEGMENT = r"(?:v\d{1,3}|[a-z]++(?:[A-Z][a-z]++)*+(?:[-_.][a-z]++)*+|\{[A-Za-z_]++\}|:[A-Za-z_]++)"  # «v1» first: the group of the route gives nothing back
_ROUTE = re.compile(r"/" + _SEGMENT + r"(?:/" + _SEGMENT + r")++/?" + _VALUE_END)
_PHRASE_WORD = re.compile(r"""[«"'(]*+(?:[А-Яа-яЁё]++(?:-[А-Яа-яЁё]++)*+|[A-Za-z]{1,5}+|\d{1,4}+)?+[.,!?:;)»"'…%—–-]*+""")  # Latin words and numbers stay short
_CYRILLIC_WORD = re.compile(r"[А-Яа-яЁё]{2}")
_BRACED_NAME = re.compile(r"\{\{[ \t]*+[A-Za-z_][\w.]*+[ \t]*+\}\}")  # a name alone: a filter and a tail are a value


def secret_header_name(name: str) -> bool:
    """Whether the value of the header *name* is a secret: one answer for a step, a preparation and the collection of Postman."""
    return _SECRET_HEADER_NAME.search(name) is not None


def header_alone(text: str) -> bool:
    """*text* is the name of a secret header and nothing else."""
    return _HEADER_ALONE.fullmatch(text) is not None


def _russian_phrase(value: str) -> bool:
    words = value.split()
    return len(words) > 1 and sum(1 for word in words if _CYRILLIC_WORD.search(word)) >= 2 and all(_PHRASE_WORD.fullmatch(word) for word in words)


def _plain_tail(text: str, at: int) -> bool:
    """Whether the rest of the line from ``at`` holds nothing that may be a value: the closed words, words of Russian letters alone, or a phrase the rule of Russian phrases passes."""
    tail = text[at:at + _TAIL_LIMIT + 1].split("\n", 1)[0]
    if len(tail) > _TAIL_LIMIT:
        return False
    try:
        tail = tail.encode("latin-1").decode("utf-8")  # the signature reads the bytes as latin-1; a text that is no such reading stays as it is
    except UnicodeError:
        pass
    words = [word for part in tail.replace("|", " ").split() if (word := part.strip(_TAIL_SIGNS)) and word not in _CLOSED_WORDS]
    return all(_RUSSIAN_WORD.fullmatch(word) for word in words) or _russian_phrase(" ".join(words))


def _asked_by_code(text: str, start: int) -> re.Match[str] | None:
    """The line of code behind «=» that asks the program for the value (``_CODE_VALUE``)."""
    return _CODE_VALUE.match(text, start) if text[max(0, start - 8):start].rstrip(" \t").endswith("=") else None


def _loosened_at(text: str, start: int, loose: frozenset[str]) -> bool:
    """Is the value of a document that begins at ``start`` a field type, a route, a word that is never a value or a line of code that asks for the value, to its end."""
    return bool("type" in loose and _FIELD_TYPE.match(text, start) or "route" in loose and _ROUTE.match(text, start) or "word" in loose and (word := _WORD.match(text, start) or _asked_by_code(text, start)) and _plain_tail(text, word.end()))


def _loosened_value(raw: bytes, loose: frozenset[str]) -> bool:
    """Is the whole value — a literal of code, a value of a line of a setting or of a specification, its quotes aside — one of the forms of ``loose``."""
    if not loose:
        return False
    value = raw.decode("utf-8", "replace").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    return bool("type" in loose and _FIELD_TYPE.fullmatch(value) or "route" in loose and _ROUTE.fullmatch(value)
                or "phrase" in loose and _russian_phrase(value) or "braces" in loose and _BRACED_NAME.fullmatch(value))


def _assigned_matches(pattern: re.Pattern[bytes], contents: bytes, loose: frozenset[str]) -> Iterator[re.Match[bytes]]:
    """The findings of ``pattern`` of «key — value» whose value is none of the forms of ``loose``; the bytes are read as latin-1, a sign for a byte."""
    if not loose:
        return pattern.finditer(contents)
    text = contents.decode("latin-1")
    return (match for match in pattern.finditer(contents) if not _loosened_at(text, match.start("value"), loose))


def _assigned(pattern: re.Pattern[bytes], contents: bytes, loose: frozenset[str]) -> bool:
    return next(_assigned_matches(pattern, contents, loose), None) is not None


def _real_urls(contents: bytes) -> Iterator[re.Match[bytes]]:
    """The credential URLs that are no example: the host is no reserved name, or the user or the password is no word of examples."""
    return (m for m in _URL_PARTS.finditer(contents)
            if not (_EXAMPLE_HOST.search(m["host"]) and _EXAMPLE_WORD.fullmatch(m["user"]) and _EXAMPLE_WORD.fullmatch(m["password"])))


def _real_credential_url(contents: bytes) -> bool:
    return next(_real_urls(contents), None) is not None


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
_HEADER_NAMES = ("authorization", "x-api-key", "cookie", "bearer")  # every rule of the headers reads re.ASCII: lower() loses none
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
    low = text.lower()
    if not any(word in low for word in _HEADER_NAMES):  # a text with none of them has no header: four searches of it are not made
        return
    yield from _named_spans(text)
    for match in _BEARER_LITERAL.finditer(text):
        if not _no_token(match.group("value")):
            yield match.span("value")


def _lines_with(word: re.Pattern[Any], text: Any, newline: Any) -> Iterator[tuple[int, Any]]:
    """``(start, line)`` of each line of ``text`` that ``word`` is found in, once — the lines without it are not walked."""
    end = -1
    for hit in word.finditer(text):
        if hit.start() > end:
            start, end = text.rfind(newline, 0, hit.start()) + 1, text.find(newline, hit.start())
            end = len(text) if end < 0 else end
            yield start, text[start:end]


def _header_places(text: str, *, code: bool) -> Iterator[int]:
    """Where a token of a header stands; ``code``: a source, where a header counts on a line that has a quote before the value — a line of a comment has none."""
    if not code:
        yield from (start for start, _end in header_spans(text))
        return
    yield from (match.start("value") for match in _BEARER_LITERAL.finditer(text) if not _no_token(match.group("value")))
    for at, line in _lines_with(_HEADER_WORD, text, "\n"):  # line by line: the first quote of a line is looked for once, however many headers stand on it
        if quote := _QUOTE.search(line):
            yield from (at + start for start, _end in _named_spans(line) if start > quote.start())


def _header_in(contents: bytes, *, code: bool) -> bool:
    return next(_header_places(contents.decode("latin-1"), code=code), None) is not None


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
# Go ``password := `v` `` and ``var password string = `v` `` (TypeScript ``password: string = `v` `` the same): after a type or ``:=`` a value with no blank, as ``_SOURCE_TYPED_LITERAL``
_TYPED_TICKS = re.compile(rb"""(?i)(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|token)(?:[ \t]*:=|:[ \t]*""" + _TYPE + rb"""[ \t]*=|[ \t]+""" + _TYPE
                          + rb"""[ \t]+=)[ \t]*(`)(?P<value>(?:(?!\$\{)[^`\s]){8,})`""")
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


# ordinary code and settings of the same form, read by the inventory (``told`` of ``loose``): each is a closed form, and what is not wholly of it stays a password.  The code of an error a
# check of a password gives — every word of it from the first row, one at least from the second; the status PASS; an address under «proxy_pass» (a bare word there is the password of a proxy);
# a step of a pipeline («last_pass» is a keeper of passwords, no step)
_ERROR_JUDGES = frozenset(b"short long weak required missing invalid must mismatch match empty blank expired incorrect wrong min max reused common error exceeded different".split())
_ERROR_WORDS = _ERROR_JUDGES | frozenset(b"too be is not no do does contain contains at least one same as old new password passwords username email digit digits letter letters number special character "
                                         b"characters char chars symbol uppercase lowercase length size policy strength format confirm confirmation field value".split())
_PASS_STATUS = frozenset({b"successful", b"succeeded", b"completed"})
_ADDRESS_PASS = re.compile(rb"(?i)(?:proxy|fastcgi|uwsgi|scgi|grpc)_pass")
_ADDRESS = re.compile(rb"(?i)(?:https?|grpcs?)://[^\s@]+|unix:[^\s@]+|[a-z][a-z0-9.-]*:\d{2,5}")
_STEP_PASS = re.compile(rb"(?i)(?:first|second|third|single|multi|two)[_-]pass")
_STEP_NAME = re.compile(rb"[a-z]+(?:[_-][a-z]+)*")


def _error_code(value: bytes) -> bool:
    """«too_short», «must_contain_digit», «required»: a value made of the words of an error alone."""
    words = re.split(rb"[_.-]", value.lower())
    return _ERROR_WORDS.issuperset(words) and not _ERROR_JUDGES.isdisjoint(words)


def _told_setting(key: bytes, value: bytes) -> bool:
    """An address under a key of a server, or the name of a step under a key of a pipeline."""
    return bool(_ADDRESS_PASS.fullmatch(key) and _ADDRESS.fullmatch(value) or _STEP_PASS.fullmatch(key) and _STEP_NAME.fullmatch(value))


def _no_value(value: bytes) -> bool:
    """A stub or a placeholder of a new form: «xxxxxxxx», «********», «<password>», «{{ x }}», «$NAME», a dotted name of a property."""
    text = value.decode("utf-8", "replace")
    placeholder = _BRACED_NAME if text.startswith("{{") else _NO_VALUE
    return not value.strip(b"xX*.-_") or bool(placeholder.fullmatch(text) or _PROPERTY_NAME.fullmatch(value))


def _set_places(contents: bytes, *, ticks: bool, loose: frozenset[str]) -> Iterator[int]:
    """Where a call sets a password, or a «pass» variable or backticks hold one — line by line: a call in a line of a comment is not read."""
    for at, line in _lines_with(_FORM_WORD, contents, b"\n"):
        found = [] if _COMMENT_LINE.match(line) else [match for call in _PASSWORD_CALLS for match in call.finditer(line) if match["value"] not in _EXAMPLE_VALUES
                                                      and not ("told" in loose and call is _PASSWORD_CALLS[1] and _error_code(match["value"]))]
        found += [match for match in _PASS_VARIABLE.finditer(line) if not ("told" in loose and match[0].startswith(b"PASS") and match["value"] in _PASS_STATUS)]
        found += [match for pattern in (_TICKS, _TYPED_TICKS) for match in pattern.finditer(line)] if ticks else []
        yield from (at + match.start("value") for match in found if not (_no_value(match["value"]) or _loosened_value(match["value"], loose)))


def _pass_places(contents: bytes, suffix: str, loose: frozenset[str]) -> Iterator[int]:
    """Where «pass: v» of a setting or «"dbPass": "v"» of a JSON holds a string of 4 signs with no blank — not a flag, a number or a share of a report."""
    for match in (_PASS_MEMBER if suffix == ".json" else _PASS_SETTING).finditer(contents):
        value = match["value"].strip()
        quoted = len(value) > 1 and value[:1] == value[-1:] and value[:1] in (b"'", b'"')
        value = value[1:-1] if quoted else value.split(b" #")[0].strip()  # a comment of YAML stands after a blank
        if len(value) >= 4 and not any(byte in value for byte in b" \t") and secret_value(value) and not _no_value(value) \
                and not _NUMBER.fullmatch(value) and not ("told" in loose and _told_setting(contents[match.start():match.start("value")].strip(b" \t\r\n:='\"-"), value)):
            yield match.start("value")


def _new_forms(path: Path, contents: bytes, place: str | None, loose: frozenset[str]) -> Iterator[tuple[str, int]]:
    """``(rule, place)`` of each finding of the forms above; ``place`` of the text: ``"code"``, ``"settings"``, ``"shown"`` (a line a person is shown), None."""
    name, suffix = path.name.casefold(), path.suffix.casefold()
    if place in ("settings", "shown") or not suffix:
        yield from (("private-key-pem-v1", match.start()) for match in _CLIENT_KEY.finditer(contents))
    if place in ("code", "shown"):
        yield from (("token-assignment-v1", at) for at in _set_places(contents, ticks=place == "shown" or suffix in _TICK_SUFFIXES, loose=loose))
    built = [_BUILD_PASSWORD] if suffix == ".gradle" else []
    built += [_IMAGE_PASSWORD] if name.startswith("dockerfile") or suffix == ".dockerfile" or place == "shown" else []
    built += [_SQL_PASSWORD] if suffix == ".sql" or place == "shown" else []
    yield from (("password-assignment-v1", match.start("value")) for form in built for match in form.finditer(contents)
                if not _no_value(match["value"]) and secret_value(match["value"]))
    if place in ("settings", "shown") and (suffix in _CONFIG_SUFFIXES or suffix == ".json") and not _MESSAGE_BUNDLE.match(path.name):
        yield from (("password-assignment-v1", at) for at in _pass_places(contents, suffix, loose))


def _new_form(path: Path, contents: bytes, place: str | None, loose: frozenset[str] = frozenset()) -> str | None:
    return next((rule_id for rule_id, _at in _new_forms(path, contents, place, loose)), None)


def token_signature_rule(contents: bytes, *, source: bool = False, settings: bool = False, headers: bool | None = None,
                         loose: frozenset[str] = frozenset()) -> str | None:
    """Return the existing scanner rule for a credential-like byte sequence; ``settings``: a settings file, where the key may be quoted;
    ``headers``: read the headers of HTTP too — by default where the text is a line of code (``source``)."""
    found = next((rule_id for rule_id, _text, _at in _signatures(contents, source=source, settings=settings, loose=loose)), None)
    if found is None and (source if headers is None else headers) and _header_in(contents, code=False):
        return "token-assignment-v1"
    return found


def _signatures(contents: bytes, *, source: bool, settings: bool, loose: frozenset[str]) -> Iterator[tuple[str, bytes, int]]:
    """``(rule, text, place in it)`` of each finding of the signatures in ``contents``, in the order of the rules: the first names the rule of a file."""
    if source:
        # in source code only a string literal is a secret — `this.password = password;` or
        # `Token token = read();` assign a variable, and a dotted property name ("java.net.socks.password") is a name.
        yield from (("token-assignment-v1", contents, match.start("value")) for pattern in (_SOURCE_TOKEN_LITERAL, _SOURCE_TYPED_LITERAL)
                    for match in pattern.finditer(contents)
                    if not (_PROPERTY_NAME.fullmatch(match.group("value")) or _loosened_value(match.group("value"), loose)))
        for rule_id, signature in _TOKEN_SIGNATURES:
            if rule_id != "token-assignment-v1" and signature.search(contents):  # most rules find nothing: no generator for them
                found = _real_urls(contents) if rule_id == "url-credentials-v1" else signature.finditer(contents)
                yield from ((rule_id, contents, match.start()) for match in found)
        return
    # Shell ${NAME:+word} substitutes word; it does not assign word to NAME.
    # Keep word visible, including any real assignment or service token inside it.
    assignments = re.sub(rb"(\$\{[A-Za-z_][A-Za-z0-9_]*):\+", rb"\1 ", contents)
    for rule_id, signature in _TOKEN_SIGNATURES:
        if rule_id == "token-assignment-v1":
            found = _assigned_matches(_QUOTED_ASSIGNMENT if settings else signature, assignments, loose)
            yield from ((rule_id, assignments, match.start("value")) for match in found)
        elif signature.search(contents):
            yield from ((rule_id, contents, match.start()) for match in signature.finditer(contents))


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


def _document_spans(text: str, settings: bool, loose: frozenset[str] = frozenset(), tokens: bool = True) -> Iterator[tuple[int, int]]:
    """The span of the value of each reading of ``_DOCUMENT_FORM`` that is a secret; ``settings``: the key may stand in plain quotes; ``tokens`` False: of the keys «pwd» and «пароль» alone."""
    for match in _DOCUMENT_FORMS[settings].finditer(text):
        if not tokens and match.group("token"):
            continue
        quoted, bare = match.group("quoted"), match.group("bare")
        if quoted is None and (match.group("token") or TITLE_WORD.match(bare)):  # the keys of the signature in no quotes are its own to judge
            continue
        group = "quoted" if quoted else "bare"
        if not _NO_VALUE.fullmatch(quoted or bare) and secret_value((quoted or bare).encode("utf-8")) and not _loosened_at(text, match.start(group), loose):
            yield match.span(group)


def _document_form(marked: bytes, settings: bool, loose: frozenset[str]) -> bool:
    """Whether the text, the hidden quotes marked, assigns a value in one of those forms; ``settings``: the key may stand in plain quotes."""
    return any(True for _ in _document_spans(marked.decode("utf-8", "replace"), settings, loose))


def worded_password(line: str) -> bool:
    """Whether a line sets a password under «pwd» or «пароль», which the signature of tokens does not read — for a line of the output of a run."""
    return any(True for _ in _document_spans(line, True, tokens=False))


_ASSIGNED = re.compile(r"(?i)(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|token)['\"]?\s*[:=]\s*['\"]?(?P<value>[A-Za-z0-9_./+=-]{8,})")


def assigned_spans(text: str, headers: bool = True) -> list[tuple[int, int]]:
    """The spans of the values the content rules read as set to a key in the text of one cell of a CSV (a key may stand in its plain quotes):
    the signature of tokens, ``_document_form``, ``_loose_form`` and ``header_spans`` — what a replacement of the value must take out.  ``headers``
    False: the rules before the headers of HTTP, by which a run made before them wrote its cases."""
    return [*(match.span("value") for match in _ASSIGNED.finditer(text)), *_document_spans(text, True), *_loose_spans(text, True), *(header_spans(text) if headers else ())]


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


def _password_page(path: Path) -> bool:
    """Whether the name is of a page, a request or a migration about a password, not of a file that keeps one."""
    rest = _NAME_PASSWORD.sub("", path.stem)
    return (path.suffix.casefold() in _PASSWORD_PAGES and rest != path.stem and not _PASSWORD_DEEDS.isdisjoint(re.split(r"[ ._-]", rest.casefold()))
            and not _SECRET_NAME.search(rest) and not _SECRET_WORDS_NAME.search(rest))


def secret_rule(path: Path, contents: bytes, project_path: str | None = None, *, former: bool = False) -> tuple[str, str] | None:
    """``(rule, label)`` of the secret of a file, or None.  ``former``: as the package before 1.0 read it, where «password: required» and «token = s.dumps(data)» of a document were secrets, as
    was the name «reset_password.html», and «passwords (1).txt» and «.envrc» were names like any other."""
    name = path.name.casefold()
    if not former:  # the mark of a copy stands after the whole name («server.key (1)») or before the suffix («server (1).key»)
        name, path = _COPY_MARK.sub("", name), path.with_name(_COPY_MARK.sub("", path.name) or path.name)
        path = path.with_name((_COPY_MARK.sub("", path.stem) or path.stem) + path.suffix)
    if project_path is not None and not is_source(path.name) and any(
            part.casefold() in SECRET_DIRS for part in project_path.split("/")[:-1]):
        return "secret-directory-v1", "credential-material"
    if name == ".env" or name.startswith(".env.") or name.endswith(".env") or not former and name.startswith(".env") and not name.startswith(".environment"):  # .env, .env.local, prod.env, .envrc
        return "filename-dotenv-v1", "dotenv"
    if path.suffix.casefold() in _PRIVATE_SUFFIXES or name in _PRIVATE_NAMES:
        return "private-extension-v1", "private-material"
    # a secret-looking name is a rule for non-source files; a source file is judged by its content.
    # Secret directories are left out by place (scan_rules.directory_reason); inside src/ only their non-source files (above).
    if not is_source(path.name) and (_SECRET_NAME.search(path.stem) and (former or not _password_page(path)) or not former and path.suffix.casefold() not in _PROSE_SUFFIXES and _SECRET_WORDS_NAME.search(path.stem)):
        return "secret-filename-v1", "credential-material"
    reading = _reading(path, contents)
    rule_id = _content_rule(path, contents, **(reading if not former else {**reading, "loose": reading["loose"] - {"word", "told"}}))
    return None if rule_id is None else (rule_id, "token-signature")


def _reading(path: Path, contents: bytes) -> dict[str, Any]:
    """How the inventory reads the content of this file: the arguments of ``_content_rule`` and ``_places``."""
    suffix, source = path.suffix.casefold(), is_source(path.name)
    spec = suffix in _SETTINGS_SUFFIXES and bool(_OPENAPI.search(contents[:4096]))  # a spec is a document: its examples stay
    place = "code" if source or suffix == ".gradle" else "settings" if suffix in _HEADER_SETTINGS and not spec else None
    loose = (_LOOSE_CODE if place == "code" else _LOOSE_SETTINGS if place == "settings"
             else _LOOSE_DOCUMENT if suffix in _DOCUMENT_SUFFIXES or spec else frozenset())
    loose |= {"word", "told"} if suffix in _WORD_SUFFIXES else {"told"}
    return {"source": source, "settings": suffix in _SETTINGS_SUFFIXES and not spec, "spec": spec, "place": place, "loose": loose}


def _places(path: Path, contents: bytes, *, source: bool, settings: bool, spec: bool, place: str | None,
            loose: frozenset[str]) -> Iterator[tuple[bytes | str, int]]:
    """``(text, place in it)`` of every finding of the content rules: the readings of ``_content_rule``, each finding of them and not the first alone."""
    shown = shown_quotes(path.suffix, contents)
    yield from ((read, at) for _rule, read, at in _signatures(contents, source=source, settings=settings, loose=loose))
    yield from ((read, at) for _rule, read, at in _signatures(shown, source=False, settings=False, loose=loose))
    yield from ((contents, at) for at in _password_places(path, contents, loose))
    marked = shown_quotes(path.suffix, contents, b"\x01")
    if not spec:
        yield from ((marked, match.start("value")) for match in _assigned_matches(_HIDDEN_KEY, marked, loose))
    if not source:
        document = (marked or contents).decode("utf-8", "replace")
        yield from ((document, start) for start, _end in _document_spans(document, settings, loose))
        expanded = _SHELL_WORD.sub(r"\1 ", document)
        yield from ((expanded, start) for start, _end in _loose_spans(expanded, settings, loose))
    yield from ((contents, at) for _rule, at in _new_forms(path, contents, place, loose))
    for read in (contents, shown) if place else ():
        decoded = read.decode("latin-1")
        yield from ((decoded, at) for at in _header_places(decoded, code=place == "code"))


def secret_lines(path: Path, contents: bytes, project_path: str | None = None, limit: int = 3) -> list[int]:
    """The numbers (from 1, at most ``limit``) of the lines where the content rules read a secret of this file; empty where the file is left out by its name
    or its place, or not at all.  A number is counted from the place of the finding in the whole text: a value on a line of its own has its own."""
    found = secret_rule(path, contents, project_path)
    if found is None or found[1] != "token-signature":
        return []
    breaks: dict[bytes | str, list[int]] = {}
    lines: set[int] = set()
    for read, at in _places(path, contents, **_reading(path, contents)):
        if read not in breaks:
            breaks[read] = [match.start() for match in re.finditer(b"\n" if isinstance(read, bytes) else "\n", read)]
        lines.add(bisect_left(breaks[read], at) + 1)
    return sorted(lines)[:limit]


def header_lines(whole: str, given: str, limit: int = 3) -> list[int]:
    """The lines of a document (``whole``) where a token of a header stands that the model gets too (``given``: the document, or its named sections)."""
    said = {given[start:end] for start, end in header_spans(given)}
    if not said:
        return []
    breaks = [at for at, sign in enumerate(whole) if sign == "\n"]
    return sorted({bisect_left(breaks, start) + 1 for start, end in header_spans(whole) if whole[start:end] in said})[:limit]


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


def _password_places(path: Path, contents: bytes, loose: frozenset[str]) -> Iterator[int]:
    """Where a settings file sets a password of any length and alphabet."""
    suffix = path.suffix.casefold()
    if suffix in _CONFIG_SUFFIXES and not _MESSAGE_BUNDLE.match(path.name):
        for match in _PASSWORD_LINE.finditer(contents):
            value = match.group("value")
            if (secret_value(value) and not _loosened_value(value, loose) or suffix == ".sh" and _SHELL_DEFAULT.search(value)) \
                    and not (suffix == ".sh" and _SHELL_REFERENCE.fullmatch(value)):
                yield match.start("value")
        return
    patterns = (_PASSWORD_JSON,) if suffix == ".json" else (_PASSWORD_XML, _PASSWORD_XML_ATTR) if suffix == ".xml" else ()
    yield from (match.start("value") for pattern in patterns for match in pattern.finditer(contents)
                if secret_value(match.group("value")) and not _loosened_value(match.group("value"), loose))


def _has_password(path: Path, contents: bytes, loose: frozenset[str] = frozenset()) -> bool:
    return next(_password_places(path, contents, loose), None) is not None


SECRET_WORDS = "(слова не показаны: в них похоже на секрет)"


def shown_words(text: Any) -> str:
    """The words of a note of the marking as they leave it — the pause, the JSON of ``status`` and ``prepare``, the draft and the report of the questions: the one rule of the secrets
    (``quoted_line_rule``) is asked of the words, and the words it reads as a secret are not shown."""
    said = str(text)
    return SECRET_WORDS if quoted_line_rule("", said) else said
