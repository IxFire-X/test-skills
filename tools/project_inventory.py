"""Controller-owned safe project inventory, execution baseline, and C-lite batches.

This module deliberately accepts controller-resolved roots and opaque identifiers only.
It never serializes source bytes into inventory/baseline receipts and never gives a
caller an opportunity to nominate an arbitrary filesystem path for model context.
"""

from __future__ import annotations

import contextlib
import contextvars
import copy
import hashlib
import os
import re
import shutil
import stat
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping

from tools.confined_output import OutputConfinementError, create_confined_bytes_exclusive, read_confined_bytes, remove_confined_bytes_if_equal
from tools.digests import digest_bytes, json_bytes as _canonical_bytes, json_digest as _digest
from tools.drift_scan import scanner_digest
from tools.scan_rules import INCLUDABLE_RULES, SECRET_DIRS, directory_reason, include_mode, is_source, path_reason, shown_quotes
from tools.stack_catalog import MANIFEST_LANGUAGES
from tools.schema_validation import StrictJsonError, loads_json_strict, schema_diagnostics


ROOT = Path(__file__).resolve().parents[1]


class InventoryError(ValueError):
    """The controller could not build a safe inventory."""


class RuntimeUnavailableError(InventoryError):
    """The build tool or module runtime is not there now (no ``mvn`` on PATH, a missing wrapper or interpreter): a fact of the
    environment a person can restore, not a damaged receipt.  Every other refusal of the same functions stays a closed InventoryError."""


class ContextSelectionError(ValueError):
    """A requested context batch is not safely selectable; ``fix`` is what the human does about it (None: no advice of its own)."""

    def __init__(self, message: str, fix: str | None = None) -> None:
        super().__init__(message)
        self.fix = fix


_BINARY_SUFFIXES = frozenset({
    ".7z", ".a", ".bin", ".class", ".dll", ".dylib", ".exe", ".gif", ".gz", ".ico", ".jar", ".jpeg",
    ".jpg", ".lock", ".mp3", ".mp4", ".o", ".pdf", ".png", ".pyc", ".so", ".tar", ".war", ".webp", ".zip",
})
_GENERATED_SUFFIXES = frozenset({".coverage", ".map", ".min.js"})
_PRIVATE_SUFFIXES = frozenset({".cer", ".crt", ".der", ".kdbx", ".key", ".p12", ".pfx", ".pem", ".ppk"})
_PRIVATE_NAMES = frozenset({"id_dsa", "id_ecdsa", "id_ed25519", "id_rsa"})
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
    ("token-assignment-v1", re.compile(rb"(?i)(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|token)\s*[:=]\s*['\"]?[A-Za-z0-9_./+=-]{8,}")),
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
_QUOTED_ASSIGNMENT = re.compile(rb"(?i)(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|token)['\"]?\s*[:=]\s*['\"]?[A-Za-z0-9_./+=-]{8,}")
# token-assignment-v1 in a source file — the same keys, a quoted literal of 8+ characters on one line.
_SOURCE_TOKEN_LITERAL = re.compile(
    rb"(?i)(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|token)['\"]?\s*[:=]\s*(['\"])(?P<value>[^'\"\r\n]{8,})\1")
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
# non-source files in a secrets/credentials directory are left out also inside src/; any non-source file.
_CLOSED_MANIFESTS = frozenset({
    "pyproject.toml", "requirements.txt", "requirements-dev.txt", "setup.py", "pipfile", "pom.xml",
    "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts", "gradle.properties",
    "libs.versions.toml", "maven.config", "jvm.config", "extensions.xml", "package.json", "go.mod", "go.work",
})
_PARENT_BUILD_PATHS = frozenset({
    "pyproject.toml", "requirements.txt", "requirements-dev.txt", "setup.py", "Pipfile", "pom.xml",
    "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts", "gradle.properties",
    "gradle/libs.versions.toml", ".mvn/maven.config", ".mvn/jvm.config", ".mvn/extensions.xml",
    "package.json", "go.mod", "go.work",
})
_CLOSED_ADAPTER_IDS = frozenset({
    "pytest:selected-symbols-v1", "maven-wrapper:selected-symbols-v1", "maven:selected-symbols-v1", "gradle-wrapper:selected-symbols-v1",
})
_EXECUTION_SOURCE_SUFFIXES = frozenset({
    ".py", ".java", ".kt", ".js", ".jsx", ".ts", ".tsx", ".go", ".rb", ".cs",
})
_EXECUTION_CONFIG_SUFFIXES = frozenset({".json", ".toml", ".yaml", ".yml", ".xml", ".ini", ".cfg"})


def build_skillsrc_authority_receipt(
    skillsrc_bytes: bytes,
    *,
    acceptance_kind: str = "existing-valid",
    approval_digest: str | None = None,
) -> dict[str, Any]:
    """Create the minimal accepted authority receipt embedded in a frozen baseline."""
    if acceptance_kind not in {"existing-valid", "automatic-create", "confirmed-replacement"}:
        raise InventoryError("skillsrc authority kind is invalid")
    if acceptance_kind == "confirmed-replacement":
        if not isinstance(approval_digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", approval_digest):
            raise InventoryError("confirmed replacement requires approval evidence")
    elif approval_digest is not None:
        raise InventoryError("approval evidence is valid only for a confirmed replacement")
    receipt: dict[str, Any] = {
        "schema_version": "1.0.0",
        "acceptance_kind": acceptance_kind,
        "skillsrc_digest": "sha256:" + hashlib.sha256(skillsrc_bytes).hexdigest(),
    }
    if approval_digest is not None:
        receipt["approval_digest"] = approval_digest
    receipt["digest"] = _digest(receipt)
    return receipt


def _validate_receipt_schema(value: Mapping[str, Any], schema_name: str, error_type: type[ValueError]) -> None:
    errors = schema_diagnostics(dict(value), ROOT / "schemas" / schema_name, ROOT)
    if errors:
        raise error_type(f"{schema_name} is invalid: {errors[0]['code']}")


def _content_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return "sha256:" + digest.hexdigest()


def module_runtime_path(project_root: Path, relative_path: str) -> Path:
    """Keep module-local invocation paths, including a standard POSIX venv link."""
    project = Path(project_root).resolve()
    raw = Path(relative_path)
    text = str(relative_path).replace("\\", "/")
    if raw.is_absolute() or not text or text.startswith(("/", "//")) or ":" in text or any(part in {"", ".", ".."} for part in text.split("/")):
        raise InventoryError("runtime path is not a safe relative path")
    candidate = project
    for part in text.split("/"):
        candidate /= part
        if not os.path.lexists(candidate):  # absent is not a link (``_is_reparse`` reads a failed stat as one): the person restores it
            raise RuntimeUnavailableError(f"module runtime {text} does not exist")
        if _is_reparse(candidate):
            if candidate != project / text or os.name == "nt" or not candidate.is_symlink():
                raise InventoryError("runtime path contains a symlink or reparse point")
            # Only the interpreter link of a local venv may name a host runtime.
            config = candidate.parent.parent / "pyvenv.cfg"
            if candidate.parent.name != "bin" or not re.fullmatch(r"python(?:[0-9]+(?:\.[0-9]+)*)?", candidate.name) or _is_reparse(config):
                raise InventoryError("runtime path contains a symlink or reparse point outside a venv")
            try:
                with config.open("rb") as stream:
                    config_bytes = stream.read(65537)
                if len(config_bytes) > 65536:
                    raise ValueError("venv configuration is too large")
                settings = dict(line.split("=", 1) for line in config_bytes.decode("utf-8").splitlines() if "=" in line)
                settings = {key.strip(): value.strip() for key, value in settings.items()}
                runtime_home = Path(settings["home"])
                resolved = candidate.resolve(strict=True)
                if not runtime_home.is_absolute() or resolved.parent != runtime_home.resolve(strict=True) or not re.fullmatch(r"python(?:[0-9]+(?:\.[0-9]+)*)?", resolved.name) or not resolved.is_file():
                    raise ValueError("venv interpreter does not match its home")
            except (KeyError, OSError, UnicodeError, ValueError) as error:
                raise InventoryError("runtime symlink is not bound to a valid local venv") from error
            return candidate
    try:
        candidate.resolve().relative_to(project)
    except (OSError, ValueError) as error:
        raise InventoryError("runtime path escapes project") from error
    if _is_reparse(candidate) or not candidate.is_file():
        raise InventoryError("runtime path is not an exact regular file")
    return candidate


def system_maven_path(executable: str) -> Path:
    """Resolve the one closed host tool; its launcher is the identity boundary."""
    if not isinstance(executable, str) or not executable or "\0" in executable:
        raise InventoryError("system Maven executable is missing")
    from tools.output_guard import local_path_text

    if not local_path_text(executable):  # before any I/O: a share or a device (\\host\x, //host/x, \\?\, \\.\, \??\) is not a local launcher
        raise InventoryError("system Maven path must be a local path: a network share or a device path is not accepted")
    raw = Path(executable)
    if executable != "mvn" and not raw.is_absolute():
        raise InventoryError("system Maven requires mvn or an absolute launcher path")
    found = shutil.which("mvn") if executable == "mvn" else executable
    if not found:
        raise RuntimeUnavailableError("system Maven is unavailable on PATH")
    candidate = Path(found).absolute()
    if candidate.name.casefold() not in ({"mvn.cmd"} if os.name == "nt" else {"mvn"}):
        raise InventoryError("system Maven path must name the closed launcher")
    try:
        candidate = candidate.resolve(strict=True)
    except OSError as error:
        raise RuntimeUnavailableError("system Maven launcher is unavailable") from error
    if not candidate.is_file() or (os.name != "nt" and not os.access(candidate, os.X_OK)):
        raise RuntimeUnavailableError("system Maven launcher is unavailable or not executable")
    return candidate.resolve()


def runtime_identity(project_root: Path, relative_path: str, *, adapter_id: str | None = None) -> str:
    """Bind runtime bytes, and the configuration/target of a POSIX venv link."""
    candidate = system_maven_path(relative_path) if adapter_id == "maven:selected-symbols-v1" else module_runtime_path(project_root, relative_path)
    content = _content_digest(candidate)
    if adapter_id == "maven:selected-symbols-v1":
        return _digest({"path": str(candidate), "launcher": content})
    if candidate.is_symlink():
        return _digest({"runtime": content, "target": str(candidate.resolve(strict=True)), "venv": _content_digest(candidate.parent.parent / "pyvenv.cfg")})
    return content


def _is_reparse(path: Path) -> bool:
    try:
        details = os.stat(path, follow_symlinks=False)
    except OSError:
        return True  # fails closed: a failed stat is a link here, unlike confined_output.is_reparse (module_runtime_path relies on it)
    return path.is_symlink() or bool(getattr(details, "st_file_attributes", 0) & 0x400)


def _relative(project_root: Path, path: Path) -> str:
    return path.resolve(strict=False).relative_to(project_root).as_posix()


def _safe_rel(project_root: Path, path: Path) -> str | None:
    try:
        return _relative(project_root, path)
    except (OSError, ValueError):
        return None


def _lexical_rel(project_root: Path, path: Path) -> str | None:
    try:
        return path.absolute().relative_to(project_root.absolute()).as_posix()
    except ValueError:
        return None


def _opaque_id(project_identity: str, module: str, project_path: str) -> str:
    value = f"pilot-inventory-file-v1\0{project_identity}\0{module}\0{project_path}".encode("utf-8")
    return "file-" + hashlib.sha256(value).hexdigest()[:24]


def project_identity(project_root: Path) -> str:
    normalized = os.path.normcase(str(project_root))
    return "project-" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:24]


_project_identity = project_identity


def _language(path: Path) -> str:
    suffix = path.suffix.casefold()
    return {
        ".py": "python", ".java": "java", ".kt": "kotlin", ".js": "javascript", ".jsx": "javascript",
        ".ts": "typescript", ".tsx": "typescript", ".go": "go", ".rb": "ruby", ".cs": "csharp",
        ".json": "json", ".yaml": "yaml", ".yml": "yaml", ".toml": "toml", ".xml": "xml",
    }.get(suffix, MANIFEST_LANGUAGES.get(path.name, "text"))


def _kind(project_path: str, path: Path) -> str:
    name = path.name.casefold()
    parts = {part.casefold() for part in Path(project_path).parts}
    if name == ".skillsrc" or name in _CLOSED_MANIFESTS or path.suffix.casefold() in {".json", ".toml", ".yaml", ".yml", ".xml", ".ini", ".cfg"}:
        return "config"
    if "test" in name or {"tests", "test", "spec", "specs"} & parts:
        return "test"
    if {"fixture", "fixtures", "resource", "resources"} & parts:
        return "fixture"
    if path.suffix.casefold() in {".py", ".java", ".kt", ".js", ".jsx", ".ts", ".tsx", ".go", ".rb", ".cs"}:
        return "source"
    return "resource"


def _real_credential_url(contents: bytes) -> bool:
    """Is there a credential URL that is no example: its host is no reserved name, or its user or password is no word of examples."""
    return any(not (_EXAMPLE_HOST.search(m["host"]) and _EXAMPLE_WORD.fullmatch(m["user"]) and _EXAMPLE_WORD.fullmatch(m["password"]))
               for m in _URL_PARTS.finditer(contents))


def token_signature_rule(contents: bytes, *, source: bool = False, settings: bool = False) -> str | None:
    """Return the existing scanner rule for a credential-like byte sequence; ``settings``: a settings file, where the key may be quoted."""
    if source:
        # in source code only a string literal is a secret — `this.password = password;` or
        # `Token token = read();` assign a variable, and a dotted property name ("java.net.socks.password") is a name.
        literal = any(not _PROPERTY_NAME.fullmatch(match.group("value")) for match in _SOURCE_TOKEN_LITERAL.finditer(contents))
        return "token-assignment-v1" if literal else next((rule_id for rule_id, signature in _TOKEN_SIGNATURES if rule_id != "token-assignment-v1" and (
            signature.search(contents) if rule_id != "url-credentials-v1" else _real_credential_url(contents))), None)
    # Shell ${NAME:+word} substitutes word; it does not assign word to NAME.
    # Keep word visible, including any real assignment or service token inside it.
    assignments = re.sub(rb"(\$\{[A-Za-z_][A-Za-z0-9_]*):\+", rb"\1 ", contents)
    return next((rule_id for rule_id, signature in _TOKEN_SIGNATURES if rule_id != "token-assignment-v1" and signature.search(contents)
                 or rule_id == "token-assignment-v1" and (_QUOTED_ASSIGNMENT if settings else signature).search(assignments)), None)


# A key in quotes the format hides (``shown_quotes`` marks them \x01): in any format but a spec.  A key in the plain quotes of a document stays
# the example of a requirement (``_QUOTED_ASSIGNMENT`` reads it in settings files only).
_HIDDEN_KEY = re.compile(rb"(?i)(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|token)\x01\s*[:=]\s*[\x01'\"]?[A-Za-z0-9_./+=-]{8,}")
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


def _loose_form(marked: bytes, settings: bool) -> bool:
    for match in _LOOSE_FORMS[settings].finditer(_SHELL_WORD.sub(r"\1 ", marked.decode("utf-8", "replace"))):
        value = match.group("value").strip("`*|")  # the marks of Markdown around it
        if len(value) >= 8 and not (text_word(value) or _NO_VALUE.fullmatch(value) or _LOOSE_NO_VALUE.fullmatch(value)) \
                and _secret_value(value.encode("utf-8")):
            return True
    return False


def _document_form(marked: bytes, settings: bool) -> bool:
    """Whether the text, the hidden quotes marked, assigns a value in one of those forms; ``settings``: the key may stand in plain quotes."""
    for match in _DOCUMENT_FORMS[settings].finditer(marked.decode("utf-8", "replace")):
        quoted, bare = match.group("quoted"), match.group("bare")
        if quoted is None and (match.group("token") or TITLE_WORD.match(bare)):  # the keys of the signature in no quotes are its own to judge
            continue
        value = quoted or bare
        if not _NO_VALUE.fullmatch(value) and _secret_value(value.encode("utf-8")):
            return True
    return False


def _content_rule(path: Path, contents: bytes, *, source: bool, settings: bool, spec: bool = False) -> str | None:
    """The content rules in their order: the token signature, as written and with the quotes the format hides shown; the password of a settings
    file; a key in such quotes (not in a spec) and, of a document, ``_document_form`` and ``_loose_form``.  Those come last: a file keeps the
    rule it had."""
    rule_id = token_signature_rule(contents, source=source, settings=settings) or token_signature_rule(shown_quotes(path.suffix, contents))
    if rule_id is None and _has_password(path, contents):
        rule_id = "password-assignment-v1"
    if rule_id is None:
        marked = shown_quotes(path.suffix, contents, b"\x01")
        if not spec and _HIDDEN_KEY.search(marked) or not source and (
                _document_form(marked or contents, settings) or _loose_form(marked or contents, settings)):
            rule_id = "token-assignment-v1"
    return rule_id


def quoted_line_rule(suffix: str, line: str) -> str | None:
    """``_content_rule`` for a line quoted from a document of ``suffix``, judged as the inventory judges a file of that suffix and no stricter:
    the one check of a text a person is shown."""
    return _content_rule(Path("line" + suffix), line.encode("utf-8", errors="replace"), source=False, settings=suffix.casefold() in _SETTINGS_SUFFIXES)


def _secret_rule(path: Path, contents: bytes, project_path: str | None = None) -> tuple[str, str] | None:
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
    rule_id = _content_rule(path, contents, source=is_source(path.name), settings=path.suffix.casefold() in _SETTINGS_SUFFIXES and not spec, spec=spec)
    return None if rule_id is None else (rule_id, "token-signature")


def _secret_value(raw: bytes) -> bool:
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


def _has_password(path: Path, contents: bytes) -> bool:
    suffix = path.suffix.casefold()
    if suffix in _CONFIG_SUFFIXES:
        if _MESSAGE_BUNDLE.match(path.name):
            return False
        return any((_secret_value(value := match.group("value")) or suffix == ".sh" and _SHELL_DEFAULT.search(value))
                   and not (suffix == ".sh" and _SHELL_REFERENCE.fullmatch(value)) for match in _PASSWORD_LINE.finditer(contents))
    if suffix == ".json":
        return any(_secret_value(match.group("value")) for match in _PASSWORD_JSON.finditer(contents))
    if suffix == ".xml":
        return any(_secret_value(match.group("value")) for pattern in (_PASSWORD_XML, _PASSWORD_XML_ATTR)
                   for match in pattern.finditer(contents))
    return False


def _is_binary_or_generated(path: Path) -> bool:
    name = path.name.casefold()
    return (
        path.suffix.casefold() in _BINARY_SUFFIXES or name.endswith(".min.js") or name.endswith(".generated.py")
        or name.endswith("generated.java") or name.startswith("generated_")
    )


def skillsrc_include(project_root: Path, module_root: Path) -> tuple[str, ...]:
    """``paths.include`` of the module at ``module_root`` in the project's ``.skillsrc`` (every inventory of a run reads it)."""
    return _skillsrc_paths(project_root, module_root, "include")


def skillsrc_exclude(project_root: Path, module_root: Path) -> tuple[str, ...]:
    """``paths.exclude`` of the module — globs kept out of the model context only."""
    return _skillsrc_paths(project_root, module_root, "exclude")


def context_root_problem(project_root: Path, module_root: Path, relative: str) -> str | None:
    """Why ``relative`` (``paths.context``, from the project root) cannot be a context root, or None: it must be
    an existing directory inside the project, outside the module (the module not inside it), with no link on the way."""
    raw = Path(relative)
    if not relative or raw.is_absolute() or "\\" in relative or any(part in {"", ".", ".."} for part in raw.parts):
        return f"{relative}: путь от корня проекта без ., .. и абсолютного пути"
    project, module = Path(project_root).absolute(), Path(module_root).absolute()
    current = project
    for part in raw.parts:
        current /= part
        if _is_reparse(current):
            return f"{relative}: симлинк или reparse-точка"
    if not current.is_dir():
        return f"{relative}: нет такого каталога"
    if current == module or module in current.parents or current in module.parents:
        return f"{relative}: пересекается с модулем"
    return None


def skillsrc_context(project_root: Path, module_root: Path) -> tuple[Path, ...]:
    """The context roots of the module (``paths.context``), checked; read only, for the model context."""
    roots = []
    for relative in _skillsrc_paths(project_root, module_root, "context"):
        problem = context_root_problem(project_root, module_root, relative)
        if problem is not None:
            raise InventoryError(f"CONTEXT_ROOT_INVALID: {problem}")
        root = Path(project_root).absolute() / relative
        if any(root == other or other in root.parents or root in other.parents for other in roots):  # one file would be read twice (S5)
            raise InventoryError(f"CONTEXT_ROOT_INVALID: {relative}: пересекается с другим корнем paths.context — оставьте в .skillsrc у модуля один из них")
        roots.append(root)
    return tuple(roots)


def task_document_problem(project_root: Path, project_path: str, *, skill_pack_root: Path | None = None) -> str | None:
    """Why a task document outside the module cannot join the inventory, or None.  The rules are those of the walk of the
    module (excluded folders, binary and generated files, secrets) and of a proved dependency (no link, not the package)."""
    root = Path(project_root).absolute()
    parts = Path(project_path).parts
    current = root
    for part in parts:
        current /= part
        if _is_reparse(current):
            return f"симлинк или reparse-точка: {project_path}"
    path = root.joinpath(*parts)
    if not path.is_file():
        return f"нет такого файла: {project_path}"
    resolved = path.resolve()
    if skill_pack_root is not None and Path(skill_pack_root).resolve() in (resolved, *resolved.parents):
        return f"исключён правилом skill-pack-root-v1: {project_path}"
    if parts[0] == ".pilot-runs":
        return f"исключён правилом pipeline-state-root-v1: {project_path}"
    reason = path_reason(parts[:-1])
    if reason is not None:
        return f"исключён правилом {reason[1]}: {project_path}"
    if path.suffix.casefold() in _GENERATED_SUFFIXES or _is_binary_or_generated(path):
        return f"исключён правилом binary-generated-v1: {project_path}"
    secret = _secret_rule(path, b"", project_path)
    if secret is None:
        try:
            contents = path.read_bytes()
        except OSError:
            return f"файл не читается: {project_path}"
        if b"\0" in contents[:8192]:
            return f"исключён правилом binary-content-v1: {project_path}"
        secret = _secret_rule(path, contents, project_path)
    if secret is not None:
        return f"исключён правилом {secret[0]}: {project_path}"
    return None


def outside_task_documents(project_root: Path, module_root: Path, project_paths: Iterable[str], *,
                           skill_pack_root: Path | None = None) -> tuple[list[Path], dict[str, str]]:
    """``(files, problems)`` — of the task documents (paths from the project root) those that lie in the project outside
    the module and its context roots: the files join the inventory as proved dependency files (read as documents, never as
    code of the module), the problems say, by path, why one cannot."""
    project, module = Path(project_root).resolve(), Path(module_root).resolve()
    module_path = module.relative_to(project).as_posix()
    context = tuple(_relative(project, root) + "/" for root in skillsrc_context(project, module))
    files: list[Path] = []
    problems: dict[str, str] = {}
    for rel in project_paths:
        if module_path == "." or rel.startswith(module_path + "/") or rel.startswith(context):
            continue  # the walk of the module or of its context decides
        problem = task_document_problem(project, rel, skill_pack_root=skill_pack_root)
        if problem is None:
            files.append(project / Path(rel))
        else:
            problems[rel] = problem
    return files, problems


def _skillsrc_paths(project_root: Path, module_root: Path, key: str) -> tuple[str, ...]:
    path = Path(project_root) / ".skillsrc"
    if not path.is_file():
        return ()
    from tools.skillsrc_manifest import SkillsrcError, normalize_skillsrc, parse_skillsrc_bytes

    try:
        document = normalize_skillsrc(parse_skillsrc_bytes(path.read_bytes()))
    except (OSError, SkillsrcError, StrictJsonError, ValueError):  # an invalid .skillsrc is reported by scan itself
        return ()
    try:
        relative = Path(module_root).resolve().relative_to(Path(project_root).resolve()).as_posix() or "."
    except ValueError:
        return ()
    for module in document.get("modules") or []:
        if isinstance(module, Mapping) and str(module.get("root") or ".").strip("/") in {relative, relative + "/"}:
            paths = module.get("paths") if isinstance(module.get("paths"), Mapping) else {}
            return tuple(str(item) for item in paths.get(key) or [])
    return ()


def _exclusion(project_path: str, reason_code: str, scanner_rule_id: str, safe_label: str) -> dict[str, str]:
    return {
        "project_path": project_path,
        "reason_code": reason_code,
        "scanner_rule_id": scanner_rule_id,
        "safe_label": safe_label,
    }


# within one command (scan, status) the inventory of the same module is built once — scan used to build it again
# for every unfinished run of the request.  The key is the call and the (path, mtime, size) of every project file outside
# .git, the package and the run roots, so any change of a file between two calls builds afresh; no cache between commands.
_INVENTORY_CACHE: contextvars.ContextVar[dict[Any, dict[str, Any]] | None] = contextvars.ContextVar("inventory_cache", default=None)


@contextlib.contextmanager
def inventory_cache():
    """One command's cache of build_inventory; a nested block shares the outer one."""
    if _INVENTORY_CACHE.get() is not None:
        yield
        return
    token = _INVENTORY_CACHE.set({})
    try:
        yield
    finally:
        _INVENTORY_CACHE.reset(token)


def _tree_stamp(project_root: Path, skip: Iterable[Path]) -> tuple[tuple[str, int, int], ...]:
    root = Path(project_root).resolve()
    skipped = {Path(path).resolve() for path in skip}
    stamp: list[tuple[str, int, int]] = []
    for current, directories, files in os.walk(root, followlinks=False):
        base = Path(current)
        directories[:] = sorted(name for name in directories if name != ".git" and not _is_reparse(base / name) and (base / name).resolve() not in skipped)
        for name in sorted(files):
            try:
                stat = (base / name).stat(follow_symlinks=False)
            except OSError:
                continue
            stamp.append(((base / name).relative_to(root).as_posix(), stat.st_mtime_ns, stat.st_size))
    return tuple(stamp)


def build_inventory(
    project_root: Path,
    module_root: Path,
    *,
    skill_pack_root: Path | None = None,
    generated_roots: Iterable[Path] = (),
    proved_dependency_files: Iterable[Path] = (),
    include: Iterable[str] | None = None,
    scanned: Iterable[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Return a complete metadata-only inventory for one controller-selected module (once per command).  ``scanned``: inputs of a baseline
    this scanner froze (``drift_scan``) — a file with the same path and bytes is not judged by its content again, and such a build is not
    cached; None: every file is judged."""
    generated_roots, proved_dependency_files = tuple(generated_roots), tuple(proved_dependency_files)
    passed = {str(row["project_path"]): str(row["content_digest"]) for row in scanned or ()}
    cache = _INVENTORY_CACHE.get()
    if cache is None or passed:
        return _build_inventory(project_root, module_root, skill_pack_root=skill_pack_root, generated_roots=generated_roots,
                                proved_dependency_files=proved_dependency_files, include=include, passed=passed)
    skip = (*generated_roots, *((skill_pack_root,) if skill_pack_root is not None else ()))
    key = (str(Path(project_root).resolve()), str(Path(module_root).resolve()), str(skill_pack_root), tuple(map(str, generated_roots)),
           tuple(sorted(map(str, proved_dependency_files))), None if include is None else tuple(include), _tree_stamp(project_root, skip))
    if key not in cache:
        cache[key] = _build_inventory(project_root, module_root, skill_pack_root=skill_pack_root, generated_roots=generated_roots,
                                      proved_dependency_files=proved_dependency_files, include=include, passed=passed)
    return copy.deepcopy(cache[key])


def _build_inventory(
    project_root: Path,
    module_root: Path,
    *,
    skill_pack_root: Path | None = None,
    generated_roots: Iterable[Path] = (),
    proved_dependency_files: Iterable[Path] = (),
    include: Iterable[str] | None = None,
    passed: Mapping[str, str],
) -> dict[str, Any]:
    """Return a complete metadata-only inventory for one controller-selected module.

    ``include`` (``.skillsrc`` ``paths.include`` of the module): globs relative to the project that bring back a
    directory left out by its name; every file inside still passes the binary and secret rules.
    """
    include = tuple(skillsrc_include(Path(project_root), Path(module_root)) if include is None else include)
    declared_project = Path(project_root).absolute()
    declared_module = Path(module_root).absolute()
    if not declared_project.is_dir() or not declared_module.is_dir():
        raise InventoryError("project and module roots must exist")
    try:
        relative_module = declared_module.relative_to(declared_project)
    except ValueError as error:
        raise InventoryError("module root must be confined to project root") from error
    current = declared_project
    if _is_reparse(current):
        raise InventoryError("project or module root is a symlink or reparse point")
    for part in relative_module.parts:
        current /= part
        if _is_reparse(current):
            raise InventoryError("project or module root is a symlink or reparse point")
    project_root = declared_project.resolve()
    module_root = declared_module.resolve()
    module = relative_module.as_posix() or "."
    skill_root = Path(skill_pack_root).resolve() if skill_pack_root is not None else None
    state_roots = tuple(Path(path).resolve() for path in generated_roots)

    def excluded_root(path: Path) -> tuple[str, str, str] | None:
        if skill_root is not None and (path == skill_root or skill_root in path.parents):
            return "SKILL_PACK", "skill-pack-root-v1", "skill-pack"
        if any(path == root or root in path.parents for root in state_roots):
            return "BUILD_OUTPUT", "pipeline-state-root-v1", "pipeline-state"
        return None
    project_identity = _project_identity(project_root)
    files: list[dict[str, Any]] = []
    exclusions: list[dict[str, str]] = []

    def walk_error(error: OSError) -> None:
        relative = _lexical_rel(project_root, Path(error.filename)) if error.filename else None
        raise InventoryError(f"inventory directory is unreadable: {relative or module}") from error

    # Directories left out by name that a glob of `include` only leads through: (reason, rule) of the passage.
    passages: dict[Path, tuple[str, str]] = {}
    def walk(start: Path, origin: str | None) -> None:
        """One walk of the module or of a context root: the same exclusions, secrets and binaries rules."""
        for current, dir_names, file_names in os.walk(start, topdown=True, followlinks=False, onerror=walk_error):
            current_path = Path(current)
            passage = passages.get(current_path)
            admitted_dirs: list[str] = []
            for name in sorted(dir_names):
                candidate = current_path / name
                project_path = _safe_rel(project_root, candidate)
                if project_path is None or _is_reparse(candidate):
                    lexical_path = _lexical_rel(project_root, candidate)
                    if lexical_path is not None:
                        exclusions.append(_exclusion(lexical_path, "REPARSE_ESCAPE", "reparse-policy-v1", "reparse"))
                    continue
                root_exclusion = excluded_root(candidate)
                if root_exclusion is not None:
                    exclusions.append(_exclusion(project_path, *root_exclusion))
                    continue
                excluded = directory_reason(tuple(project_path.split("/")[:-1]), name)
                mode = include_mode(project_path, include) if include else None
                if passage is not None and excluded is None and mode is None:
                    excluded = passage  # off the way of the glob inside a passage: left out as the passage was
                if excluded is not None and excluded[1] in INCLUDABLE_RULES and mode is not None:
                    if mode == "through":
                        passages[candidate] = excluded
                    excluded = None
                elif passage is not None and mode == "through":
                    passages[candidate] = passage
                if excluded is not None:
                    reason_code, rule = excluded
                    exclusions.append(_exclusion(project_path, reason_code, rule, "excluded-directory"))
                    continue
                admitted_dirs.append(name)
            dir_names[:] = admitted_dirs
            for name in sorted(file_names):
                path = current_path / name
                project_path = _safe_rel(project_root, path)
                if project_path is None or _is_reparse(path):
                    lexical_path = _lexical_rel(project_root, path)
                    if lexical_path is not None:
                        exclusions.append(_exclusion(lexical_path, "REPARSE_ESCAPE", "reparse-policy-v1", "reparse"))
                    continue
                root_exclusion = excluded_root(path)
                if root_exclusion is not None:
                    exclusions.append(_exclusion(project_path, *root_exclusion))
                    continue
                if passage is not None and include_mode(project_path, include) != "full":
                    exclusions.append(_exclusion(project_path, passage[0], passage[1], "excluded-directory"))
                    continue
                try:  # a device (nul on Windows) or a FIFO (reading it hangs) is no file of the project: left out before any read
                    regular = stat.S_ISREG(os.stat(path, follow_symlinks=False).st_mode)
                except OSError:
                    regular = True  # unreadable: the read below says so, as before
                if not regular:
                    exclusions.append(_exclusion(project_path, "UNREADABLE", "regular-file-v1", "not-a-regular-file"))
                    continue
                suffix = path.suffix.casefold()
                if suffix in _GENERATED_SUFFIXES or _is_binary_or_generated(path):
                    exclusions.append(_exclusion(project_path, "BINARY_OR_GENERATED", "binary-generated-v1", "binary-or-generated"))
                    continue
                secret = _secret_rule(path, b"", project_path)
                if secret is not None:
                    rule, label = secret
                    exclusions.append(_exclusion(project_path, "SECRET_SUSPECTED", rule, label))
                    continue
                try:
                    contents = path.read_bytes()
                except OSError as error:
                    if _kind(project_path, path) in {"source", "config"} or suffix in {".md", ".markdown", ".rst", ".txt", ".adoc"}:
                        raise InventoryError(f"required inventory file is unreadable: {project_path}") from error
                    exclusions.append(_exclusion(project_path, "UNREADABLE", "readability-v1", "unreadable"))
                    continue
                if b"\0" in contents[:8192]:
                    exclusions.append(_exclusion(project_path, "BINARY_OR_GENERATED", "binary-content-v1", "binary-or-generated"))
                    continue
                digest = digest_bytes(contents)
                secret = None if passed.get(project_path) == digest else _secret_rule(path, contents, project_path)  # these bytes passed
                if secret is not None:
                    rule, label = secret
                    exclusions.append(_exclusion(project_path, "SECRET_SUSPECTED", rule, label))
                    continue
                files.append({
                    "opaque_id": _opaque_id(project_identity, module, project_path),
                    "project_path": project_path,
                    "kind": _kind(project_path, path),
                    "language": _language(path),
                    "size": len(contents),
                    "content_digest": digest,
                    **({"origin": origin} if origin else {}),
                })
    walk(module_root, None)
    for context_root in skillsrc_context(project_root, module_root):  # read only, for the model context
        walk(context_root.resolve(), "context")
    for declared_dependency in proved_dependency_files:
        raw = Path(declared_dependency)
        candidate = raw if raw.is_absolute() else project_root / raw
        lexical_path = _lexical_rel(project_root, candidate)
        if lexical_path is None:
            raise InventoryError("NOT_RUNNABLE/BASELINE_INCOMPLETE: local dependency escapes project")
        probe = project_root
        for part in Path(lexical_path).parts:
            probe /= part
            if _is_reparse(probe):
                raise InventoryError("NOT_RUNNABLE/BASELINE_INCOMPLETE: local dependency is a reparse path")
        if not candidate.is_file() or excluded_root(candidate) is not None or path_reason(Path(lexical_path).parts[:-1]) is not None:
            raise InventoryError("NOT_RUNNABLE/BASELINE_INCOMPLETE: local dependency is not eligible")
        try:
            candidate.resolve(strict=True).relative_to(module_root)
        except ValueError:
            pass
        else:
            raise InventoryError("proved local dependency must be outside the selected module")
        if _is_binary_or_generated(candidate):
            raise InventoryError("NOT_RUNNABLE/BASELINE_INCOMPLETE: local dependency is binary or generated")
        try:
            contents = candidate.read_bytes()
        except OSError as error:
            raise InventoryError("NOT_RUNNABLE/BASELINE_INCOMPLETE: local dependency is unreadable") from error
        if b"\0" in contents[:8192] or _secret_rule(candidate, contents) is not None:
            raise InventoryError("NOT_RUNNABLE/BASELINE_INCOMPLETE: local dependency is unsafe")
        if any(item["project_path"] == lexical_path for item in files):
            raise InventoryError("proved local dependency duplicates an inventory input")
        files.append({
            "opaque_id": _opaque_id(project_identity, module, lexical_path),
            "project_path": lexical_path,
            "kind": _kind(lexical_path, candidate),
            "language": _language(candidate),
            "size": len(contents),
            "content_digest": "sha256:" + hashlib.sha256(contents).hexdigest(),
        })
    # A nested module executes under its own root, but its parent build manifests
    # can alter resolution and therefore belong to the same declared baseline.
    ancestor = module_root.parent
    while ancestor != project_root.parent:
        for manifest_name in [".skillsrc", *sorted(_PARENT_BUILD_PATHS)]:
            path = ancestor / manifest_name
            if not path.is_file() or _is_reparse(path):
                continue
            project_path = _safe_rel(project_root, path)
            if project_path is None or any(item["project_path"] == project_path for item in files):
                continue
            try:
                contents = path.read_bytes()
            except OSError as error:
                raise InventoryError(f"required parent configuration is unreadable: {project_path}") from error
            secret = _secret_rule(path, contents, project_path)
            if secret is not None:
                rule, label = secret
                exclusions.append(_exclusion(project_path, "SECRET_SUSPECTED", rule, label))
                continue
            files.append({
                "opaque_id": _opaque_id(project_identity, module, project_path), "project_path": project_path,
                "kind": "config", "language": _language(path), "size": len(contents),
                "content_digest": "sha256:" + hashlib.sha256(contents).hexdigest(),
            })
        if ancestor == project_root:
            break
        ancestor = ancestor.parent
    files.sort(key=lambda item: item["project_path"])
    exclusions.sort(key=lambda item: (item["project_path"], item["reason_code"], item["scanner_rule_id"]))
    receipt: dict[str, Any] = {
        "schema_version": "1.0.0", "project": project_root.name, "project_identity": project_identity, "module": module,
        "files": files, "exclusions": exclusions,
    }
    receipt["digest"] = _digest(receipt)
    _validate_receipt_schema(receipt, "inventory-receipt.schema.json", InventoryError)
    _validate_receipt_schema(build_exclusion_receipt(receipt), "exclusion-receipt.schema.json", InventoryError)
    return receipt


def _inventory_index(inventory: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    expected = _digest({key: value for key, value in inventory.items() if key != "digest"})
    if inventory.get("schema_version") != "1.0.0" or inventory.get("digest") != expected:
        raise InventoryError("inventory readback is invalid")
    files = inventory.get("files")
    if not isinstance(files, list):
        raise InventoryError("inventory files are invalid")
    index = {item.get("opaque_id"): item for item in files if isinstance(item, Mapping) and isinstance(item.get("opaque_id"), str)}
    if len(index) != len(files):
        raise InventoryError("inventory opaque IDs are invalid")
    return index


def _require_file_ids(inventory: Mapping[str, Any], file_ids: Iterable[str]) -> list[Mapping[str, Any]]:
    index = _inventory_index(inventory)
    result: list[Mapping[str, Any]] = []
    seen: set[str] = set()
    for opaque_id in file_ids:
        if not isinstance(opaque_id, str) or opaque_id in seen or opaque_id not in index:
            raise InventoryError("baseline requires eligible opaque file IDs")
        seen.add(opaque_id)
        result.append(index[opaque_id])
    return result


def _secret_exclusion_is_execution_significant(item: Mapping[str, Any], module: str) -> bool:
    """Recognize only the closed paths whose bytes can deterministically affect execution."""
    raw_path = item.get("project_path")
    if item.get("reason_code") != "SECRET_SUSPECTED" or not isinstance(raw_path, str):
        return False
    path = Path(raw_path)
    name = path.name.casefold()
    normalized = raw_path.replace("\\", "/").casefold()
    if name in _CLOSED_MANIFESTS or any(
        normalized == candidate.casefold() or normalized.endswith("/" + candidate.casefold())
        for candidate in _PARENT_BUILD_PATHS
    ):
        return True
    module_path = Path() if module == "." else Path(module)
    try:
        module_relative = path.relative_to(module_path)
    except ValueError:
        return False
    relative_parts = {part.casefold() for part in module_relative.parts[:-1]}
    if name == ".env" or name.startswith(".env."):
        return bool(relative_parts & {"test", "tests", "fixture", "fixtures", "resource", "resources"})
    return (
        path.suffix.casefold() in _EXECUTION_SOURCE_SUFFIXES | _EXECUTION_CONFIG_SUFFIXES
        or bool(relative_parts & {"test", "tests", "fixture", "fixtures", "resource", "resources"})
    )


def _validate_adapter_parameters(value: Any) -> None:
    """Phase 2 has no typed adapter-key catalogue, so it accepts no parameters."""
    if not isinstance(value, Mapping) or dict(value):
        raise InventoryError("adapter parameters must be the closed empty object until Phase 6")


def _selected_test_root(project_root: Path, inventory: Mapping[str, Any], skillsrc_path: Path) -> str:
    """Derive the one materialization root from the authoritative selected module."""
    try:
        from tools.skillsrc_manifest import SkillsrcError, load_skillsrc, normalize_skillsrc

        modules = normalize_skillsrc(load_skillsrc(skillsrc_path))["modules"]
    except (OSError, SkillsrcError, KeyError, TypeError, ValueError) as error:
        raise InventoryError("NOT_RUNNABLE/BASELINE_INCOMPLETE: authoritative .skillsrc is invalid") from error
    selected = [item for item in modules if isinstance(item, Mapping) and item.get("root") == inventory.get("module")]
    if len(selected) != 1:
        raise InventoryError("NOT_RUNNABLE/BASELINE_INCOMPLETE: selected module is ambiguous in .skillsrc")
    return _module_test_root(project_root, inventory, selected[0])


def _module_test_root(project_root: Path, inventory: Mapping[str, Any], module: Mapping[str, Any]) -> str:
    """The one test root of a module; the same check for scan and ready."""
    paths = module.get("paths")
    roots = paths.get("tests") if isinstance(paths, Mapping) else None
    if not isinstance(roots, list) or len(roots) != 1 or not isinstance(roots[0], str):
        raise InventoryError("NOT_RUNNABLE/BASELINE_INCOMPLETE: selected module requires one test root")
    test_root = roots[0]
    raw = Path(test_root)
    if raw.is_absolute() or "\\" in test_root or not test_root or any(part in {"", ".", ".."} for part in raw.parts):
        raise InventoryError("NOT_RUNNABLE/BASELINE_INCOMPLETE: selected test root is unsafe")
    try:
        (project_root / Path(str(inventory["module"]))).resolve().relative_to(project_root.resolve())
    except ValueError as error:
        raise InventoryError("NOT_RUNNABLE/BASELINE_INCOMPLETE: selected module escapes project") from error
    return test_root


def _verify_inventory_root(project_root: Path, inventory: Mapping[str, Any]) -> None:
    """Bind the controller root to every frozen eligible inventory byte sequence."""
    files = inventory.get("files")
    if not isinstance(files, list) or not files:
        raise InventoryError("inventory has no eligible files")
    for item in files:
        if not isinstance(item, Mapping) or not isinstance(item.get("project_path"), str):
            raise InventoryError("inventory file identity is invalid")
        relative = Path(item["project_path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise InventoryError("inventory file path is unsafe")
        candidate = project_root / relative
        try:
            candidate.resolve().relative_to(project_root)
        except ValueError as error:
            raise InventoryError("inventory file escapes project root") from error
        if _is_reparse(candidate) or not candidate.is_file() or _content_digest(candidate) != item.get("content_digest"):
            raise InventoryError("project root does not match frozen inventory")


_BLOCKER_TEXT = {
    "selected module requires one test root": ("у модуля должен быть ровно один тестовый корень (paths.tests)",
                                               "оставьте у модуля в .skillsrc один путь в paths.tests"),
    "selected test root is unsafe": ("тестовый корень модуля небезопасен (абсолютный путь, «..» или «\\»)",
                                     "укажите в .skillsrc paths.tests путь внутри модуля через «/»"),
    "selected module escapes project": ("модуль выходит за пределы проекта", "укажите в .skillsrc root модуля внутри проекта"),
}


def _secret_execution_inputs(project_root: Path, inventory: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """Fingerprints of the secret-suspected execution inputs, and the ones that are not a plain project file.

    The bytes are read once, hashed and dropped; only the path, the digest and the size are kept.
    """
    module = str(inventory.get("module", "."))
    fingerprints: list[dict[str, Any]] = []
    unreadable: list[str] = []
    root = Path(project_root).resolve()
    for item in inventory.get("exclusions", []):
        if not isinstance(item, Mapping) or not _secret_exclusion_is_execution_significant(item, module):
            continue
        relative = str(item["project_path"])
        candidate = root / Path(relative)
        chain = [candidate, *[parent for parent in candidate.parents if parent != root and root in parent.parents]]
        try:
            candidate.resolve().relative_to(root)
            if any(_is_reparse(path) for path in chain) or not candidate.is_file():
                raise ValueError
            data = candidate.read_bytes()
        except (OSError, ValueError):
            unreadable.append(relative)
            continue
        fingerprints.append({"project_path": relative, "content_digest": "sha256:" + hashlib.sha256(data).hexdigest(), "byte_count": len(data)})
        del data
    return sorted(fingerprints, key=lambda row: row["project_path"]), sorted(unreadable)


def baseline_blockers(project_root: Path, inventory: Mapping[str, Any], module: Mapping[str, Any], policy_profile: str) -> list[dict[str, str]]:
    """Why a local-pilot baseline cannot be frozen, known before a run — ``[{file, reason, fix}]`` (only reads)."""
    if policy_profile != "local-pilot-v1":
        return []
    blockers: list[dict[str, str]] = []
    try:
        _module_test_root(Path(project_root), inventory, module)
    except InventoryError as error:
        detail = str(error).removeprefix("NOT_RUNNABLE/BASELINE_INCOMPLETE: ")
        reason, fix = _BLOCKER_TEXT.get(detail, (detail, "исправьте модуль в .skillsrc и повторите ready"))
        blockers.append({"file": ".skillsrc", "reason": reason, "fix": fix})
    for relative in _secret_execution_inputs(Path(project_root), inventory)[1]:
        blockers.append({"file": relative, "reason": "файл исполнения с секретом не является обычным файлом проекта (ссылка или каталог)",
                         "fix": "замените ссылку обычным файлом внутри проекта"})
    return blockers


def build_execution_baseline(
    inventory: Mapping[str, Any], *, project_root: Path, requirements: Mapping[str, str], skillsrc_file_id: str,
    skillsrc_authority: Mapping[str, Any],
    execution_file_ids: Iterable[str], parent_build_file_ids: Iterable[str], interpreter_path: str | None = None,
    wrapper_path: str | None = None, adapter_id: str | None = None, build_profile: str | None = None, adapter_parameters: Mapping[str, Any] | None = None,
    interpreter_identity: str | None = None, wrapper_identity: str | None = None,
    proved_dependency_file_ids: Iterable[str] = (), policy_profile: str = "local-pilot-v1",
    executable_path: str | None = None, executable_identity: str | None = None,
    context_file_ids: Iterable[str] = (),
) -> dict[str, Any]:
    """Freeze controller-declared profile-applicable inputs; paths.context files are frozen as context, not build inputs."""
    if policy_profile not in {"cases-only-v1", "local-pilot-v1"}:
        raise InventoryError("baseline policy profile is invalid")
    secret_inputs: list[dict[str, Any]] = []
    if policy_profile == "local-pilot-v1":
        # a secret execution input is bound by its fingerprint; the build reads the real file.
        secret_inputs, unreadable = _secret_execution_inputs(Path(project_root), inventory)
        if unreadable:
            raise InventoryError("NOT_RUNNABLE/BASELINE_INCOMPLETE: secret-suspected execution input is not a regular project file")
    if not isinstance(requirements.get("requirement_id"), str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", requirements["requirement_id"]):
        raise InventoryError("requirements identity is unsafe")
    if not isinstance(requirements.get("digest"), str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", requirements["digest"]):
        raise InventoryError("requirements digest is invalid")
    if policy_profile == "cases-only-v1":
        if any(value is not None for value in (adapter_id, build_profile, adapter_parameters, interpreter_path, interpreter_identity, wrapper_path, wrapper_identity, executable_path, executable_identity)):
            raise InventoryError("cases-only baseline forbids execution facts")
    else:
        if not all(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9._:/-]{1,256}", value) for value in (adapter_id, build_profile)):
            raise InventoryError("execution identity is unsafe")
        if adapter_id not in _CLOSED_ADAPTER_IDS:
            raise InventoryError("adapter ID is not closed")
        if wrapper_path is not None and (not isinstance(wrapper_path, str) or not re.fullmatch(r"[A-Za-z0-9._/-]{1,256}", wrapper_path)):
            raise InventoryError("wrapper path is unsafe")
        if adapter_id == "maven:selected-symbols-v1":
            if not isinstance(executable_path, str) or str(system_maven_path(executable_path)) != executable_path:
                raise InventoryError("system Maven baseline requires the resolved absolute launcher")
            if not isinstance(executable_identity, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", executable_identity):
                raise InventoryError("system Maven requires an executable identity")
            if any(value is not None for value in (interpreter_path, interpreter_identity, wrapper_path, wrapper_identity)):
                raise InventoryError("system Maven forbids module-local runtime facts")
        elif adapter_id == "pytest:selected-symbols-v1":
            if not isinstance(interpreter_path, str) or not re.fullmatch(r"[A-Za-z0-9._:/-]{1,256}", interpreter_path):
                raise InventoryError("pytest requires an interpreter path")
            if not isinstance(interpreter_identity, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", interpreter_identity):
                raise InventoryError("pytest requires an interpreter identity")
            if wrapper_path is not None or wrapper_identity is not None:
                raise InventoryError("pytest forbids a wrapper identity")
        else:
            if wrapper_path is None or not isinstance(wrapper_identity, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", wrapper_identity):
                raise InventoryError("wrapper adapters require a wrapper identity")
            if interpreter_path is not None or interpreter_identity is not None:
                raise InventoryError("wrapper adapters forbid an interpreter identity")
            expected_wrappers = {
                "maven-wrapper:selected-symbols-v1": {"mvnw", "mvnw.cmd"},
                "gradle-wrapper:selected-symbols-v1": {"gradlew", "gradlew.bat"},
            }
            if Path(wrapper_path).name.casefold() not in expected_wrappers[adapter_id]:
                raise InventoryError("wrapper path must name the module-local closed wrapper")
        if adapter_id != "maven:selected-symbols-v1" and (executable_path is not None or executable_identity is not None):
            raise InventoryError("module-local adapters forbid a system executable identity")
    skillsrc_item = _require_file_ids(inventory, [skillsrc_file_id])[0]
    if Path(str(skillsrc_item["project_path"])).name != ".skillsrc":
        raise InventoryError("skillsrc file identity must bind an exact .skillsrc")
    authority = dict(skillsrc_authority)
    if authority.get("digest") != _digest({key: value for key, value in authority.items() if key != "digest"}) or authority.get("skillsrc_digest") != skillsrc_item.get("content_digest"):
        raise InventoryError("skillsrc authority receipt is invalid")
    project_root = Path(project_root).resolve()
    if project_root.name != inventory.get("project"):
        raise InventoryError("project root does not match inventory identity")
    _verify_inventory_root(project_root, inventory)
    test_root = _selected_test_root(project_root, inventory, project_root / Path(str(skillsrc_item["project_path"]))) if policy_profile == "local-pilot-v1" else None
    execution_items = _require_file_ids(inventory, execution_file_ids)
    parent_items = _require_file_ids(inventory, parent_build_file_ids)
    dependency_items = _require_file_ids(inventory, proved_dependency_file_ids)
    context_items = _require_file_ids(inventory, context_file_ids)
    if any(item.get("origin") != "context" for item in context_items):
        raise InventoryError("context inputs must come from paths.context")
    module_prefix = "" if inventory["module"] == "." else str(inventory["module"]) + "/"
    for item in parent_items:
        if item["project_path"].startswith(module_prefix) or Path(str(item["project_path"])).name.casefold() not in _CLOSED_MANIFESTS:
            raise InventoryError("parent build inputs must be parent build manifests")
    selected = [skillsrc_item, *execution_items, *parent_items, *dependency_items, *context_items]
    inputs = [
        {"opaque_id": item["opaque_id"], "project_path": item["project_path"], "content_digest": item["content_digest"]}
        for item in selected
    ]
    if len({item["opaque_id"] for item in inputs}) != len(inputs):
        raise InventoryError("baseline inputs must be unique")
    if {item["opaque_id"] for item in inputs} != set(_inventory_index(inventory)):
        raise InventoryError("execution baseline must cover every eligible inventory input")
    if policy_profile == "local-pilot-v1":
        _validate_adapter_parameters(adapter_parameters)
    baseline: dict[str, Any] = {
        "schema_version": "1.0.0", "policy_profile": policy_profile, "project": inventory["project"], "project_identity": inventory["project_identity"], "module": inventory["module"],
        "inventory_digest": inventory["digest"],
        "requirements": {"requirement_id": requirements["requirement_id"], "digest": requirements["digest"]},
        "skillsrc_file_id": skillsrc_file_id, "skillsrc_authority": authority, "inputs": inputs,
    }
    if policy_profile == "local-pilot-v1":
        baseline.update(test_root=test_root, adapter_id=adapter_id, build_profile=build_profile, adapter_parameters=dict(adapter_parameters))
        if adapter_id == "pytest:selected-symbols-v1":
            baseline["interpreter_path"] = interpreter_path
            baseline["interpreter_identity"] = interpreter_identity
        elif adapter_id == "maven:selected-symbols-v1":
            baseline["executable_path"] = executable_path
            baseline["executable_identity"] = executable_identity
        else:
            baseline["wrapper_path"] = wrapper_path
            baseline["wrapper_identity"] = wrapper_identity
        if secret_inputs:
            baseline["secret_inputs"] = secret_inputs
    baseline["scanner_digest"] = scanner_digest()  # status takes the bytes this scanner passed as passed (drift_scan)
    baseline["digest"] = _digest(baseline)
    _validate_receipt_schema(baseline, "execution-baseline.schema.json", InventoryError)
    return baseline


def _validate_baseline_shape(baseline: Mapping[str, Any]) -> None:
    expected = _digest({key: value for key, value in baseline.items() if key != "digest"})
    if baseline.get("schema_version") != "1.0.0" or baseline.get("digest") != expected:
        raise InventoryError("execution baseline readback is invalid")


def validate_execution_baseline_binding(
    baseline: Mapping[str, Any], inventory: Mapping[str, Any], module_root: Path, *, policy_profile: str = "local-pilot-v1",
) -> None:
    """Prove one frozen baseline is complete, inventory-bound, and executable as declared."""
    _validate_baseline_shape(baseline)
    _validate_receipt_schema(baseline, "execution-baseline.schema.json", InventoryError)
    if baseline.get("policy_profile") != policy_profile:
        raise InventoryError("baseline policy profile does not match the authorized run")
    index = _inventory_index(inventory)
    if (
        baseline.get("project") != inventory.get("project")
        or baseline.get("project_identity") != inventory.get("project_identity")
        or baseline.get("module") != inventory.get("module")
        or baseline.get("inventory_digest") != inventory.get("digest")
    ):
        raise InventoryError("execution baseline inventory binding is invalid")
    inputs = baseline.get("inputs")
    if not isinstance(inputs, list) or {item.get("opaque_id") for item in inputs if isinstance(item, Mapping)} != set(index):
        raise InventoryError("execution baseline must cover every eligible inventory input")
    for item in inputs:
        if not isinstance(item, Mapping):
            raise InventoryError("execution baseline input is invalid")
        current = index.get(item.get("opaque_id"))
        if current is None or item.get("project_path") != current.get("project_path") or item.get("content_digest") != current.get("content_digest"):
            raise InventoryError("execution baseline input binding is invalid")
    skillsrc = index.get(baseline.get("skillsrc_file_id"))
    if skillsrc is None or Path(str(skillsrc.get("project_path"))).name != ".skillsrc":
        raise InventoryError("execution baseline skillsrc binding is invalid")
    authority = baseline.get("skillsrc_authority")
    if not isinstance(authority, Mapping) or authority.get("digest") != _digest({key: value for key, value in authority.items() if key != "digest"}) or authority.get("skillsrc_digest") != skillsrc.get("content_digest"):
        raise InventoryError("execution baseline skillsrc authority is invalid")
    project_root = Path(module_root).resolve()
    if inventory.get("module") != ".":
        for _part in Path(str(inventory["module"])).parts:
            project_root = project_root.parent
    skillsrc_path = project_root / Path(str(skillsrc["project_path"]))
    try:
        from tools.skillsrc_manifest import SkillsrcError, load_skillsrc, normalize_skillsrc

        document = normalize_skillsrc(load_skillsrc(skillsrc_path))
    except (OSError, SkillsrcError, ValueError) as error:
        raise InventoryError("execution baseline skillsrc is not valid authoritative configuration") from error
    if policy_profile == "cases-only-v1":
        return
    if baseline.get("test_root") != _selected_test_root(project_root, inventory, skillsrc_path):
        raise InventoryError("execution baseline test root binding is invalid")
    _validate_adapter_parameters(baseline.get("adapter_parameters"))
    runtime_path = baseline.get("interpreter_path") or baseline.get("wrapper_path") or baseline.get("executable_path")
    if baseline.get("adapter_id") == "maven:selected-symbols-v1":
        selected = [item for item in document["modules"] if item.get("root") == inventory.get("module")]
        test = selected[0].get("test") if len(selected) == 1 else None
        if not isinstance(test, Mapping) or test.get("adapter_id") != baseline["adapter_id"] or str(system_maven_path(test.get("executable"))) != runtime_path:
            raise InventoryError("execution baseline system Maven path binding is invalid")
    identity_key = "interpreter_identity" if baseline.get("adapter_id") == "pytest:selected-symbols-v1" else "executable_identity" if baseline.get("adapter_id") == "maven:selected-symbols-v1" else "wrapper_identity"
    if not isinstance(runtime_path, str) or runtime_identity(module_root, runtime_path, adapter_id=baseline.get("adapter_id")) != baseline.get(identity_key):
        raise InventoryError("execution baseline runtime binding is invalid")


def _freeze_json_receipt(project_root: Path, run_root: Path, path: Path, receipt: Mapping[str, Any], error_type: type[ValueError], *, label: str = "immutable receipt") -> dict[str, Any]:
    """Create once below the pinned ``run_root``; a file that lies there is taken only with the same bytes. The bytes are read back."""
    payload = _canonical_bytes(dict(receipt))
    try:
        created, identity = create_confined_bytes_exclusive(project_root, run_root, Path(path), payload, return_identity=True)
    except OutputConfinementError as error:
        raise error_type(f"{label} cannot be created: {error}") from error
    except OSError as error:
        raise error_type(f"{label} readback failed") from error
    try:
        raw = read_confined_bytes(project_root, run_root, Path(path))
        readback = loads_json_strict(raw.decode("utf-8")) if raw == payload else None
        if readback != dict(receipt):
            raise error_type(f"{label} readback is invalid")
        return readback
    except BaseException as error:
        if created:
            with contextlib.suppress(Exception):
                remove_confined_bytes_if_equal(project_root, run_root, Path(path), payload, expected_identity=identity)
        if isinstance(error, (OutputConfinementError, OSError, StrictJsonError)):
            raise error_type(f"{label} readback failed") from error
        raise


def freeze_inventory_receipt(project_root: Path, run_root: Path, path: Path, inventory: Mapping[str, Any]) -> dict[str, Any]:
    """Persist the controller-owned metadata inventory as an immutable receipt."""
    _inventory_index(inventory)
    _validate_receipt_schema(inventory, "inventory-receipt.schema.json", InventoryError)
    readback = _freeze_json_receipt(project_root, run_root, path, inventory, InventoryError)
    _validate_receipt_schema(readback, "inventory-receipt.schema.json", InventoryError)
    return readback


def _read_json_receipt(project_root: Path, run_root: Path, path: Path, label: str) -> dict[str, Any]:
    """The canonical JSON object of a receipt below the pinned ``run_root``: every directory up to it is held, a link or reparse point refuses."""
    try:
        raw = read_confined_bytes(project_root, run_root, Path(path))
    except OutputConfinementError as error:
        link = "symlink or reparse point" in str(error) or "unsafe" in str(error)  # the core's text says which: a link, or a path outside the run, a file that is none
        raise InventoryError(f"{label} target is a symlink or reparse point ({error})" if link else f"{label} refused: {error}") from error
    except OSError as error:
        raise InventoryError(f"{label} is unreadable") from error
    if raw is None:
        raise InventoryError(f"{label} is unreadable")
    try:
        value = loads_json_strict(raw.decode("utf-8"))
    except (UnicodeDecodeError, StrictJsonError) as error:
        raise InventoryError(f"{label} is unreadable") from error
    if not isinstance(value, dict):
        raise InventoryError(f"{label} is invalid")
    if raw != _canonical_bytes(value):
        raise InventoryError(f"{label} bytes are not canonical")
    return value


def read_inventory_receipt(project_root: Path, run_root: Path, path: Path) -> dict[str, Any]:
    receipt = _read_json_receipt(project_root, run_root, path, "inventory receipt")
    _inventory_index(receipt)
    _validate_receipt_schema(receipt, "inventory-receipt.schema.json", InventoryError)
    return receipt


def build_exclusion_receipt(inventory: Mapping[str, Any]) -> dict[str, Any]:
    """Project safe exclusions into a separate immutable-artifact payload."""
    _inventory_index(inventory)
    exclusions = inventory.get("exclusions")
    if not isinstance(exclusions, list) or not all(isinstance(item, Mapping) and set(item) == {"project_path", "reason_code", "scanner_rule_id", "safe_label"} for item in exclusions):
        raise InventoryError("inventory exclusions are invalid")
    receipt: dict[str, Any] = {"schema_version": "1.0.0", "exclusions": [dict(item) for item in exclusions]}
    receipt["digest"] = _digest(receipt)
    _validate_receipt_schema(receipt, "exclusion-receipt.schema.json", InventoryError)
    return receipt


def _validate_exclusion_receipt(receipt: Mapping[str, Any]) -> None:
    if receipt.get("schema_version") != "1.0.0" or receipt.get("digest") != _digest({key: value for key, value in receipt.items() if key != "digest"}):
        raise InventoryError("exclusion receipt is invalid")
    exclusions = receipt.get("exclusions")
    if not isinstance(exclusions, list) or not all(isinstance(item, Mapping) and set(item) == {"project_path", "reason_code", "scanner_rule_id", "safe_label"} for item in exclusions):
        raise InventoryError("exclusion receipt is invalid")


def freeze_exclusion_receipt(project_root: Path, run_root: Path, path: Path, receipt: Mapping[str, Any]) -> dict[str, Any]:
    _validate_exclusion_receipt(receipt)
    _validate_receipt_schema(receipt, "exclusion-receipt.schema.json", InventoryError)
    readback = _freeze_json_receipt(project_root, run_root, path, receipt, InventoryError)
    _validate_receipt_schema(readback, "exclusion-receipt.schema.json", InventoryError)
    return readback


def read_exclusion_receipt(project_root: Path, run_root: Path, path: Path) -> dict[str, Any]:
    receipt = _read_json_receipt(project_root, run_root, path, "exclusion receipt")
    _validate_exclusion_receipt(receipt)
    _validate_receipt_schema(receipt, "exclusion-receipt.schema.json", InventoryError)
    return receipt


def freeze_execution_baseline(project_root: Path, run_root: Path, path: Path, baseline: Mapping[str, Any]) -> dict[str, Any]:
    """Create a baseline once, then read back identical canonical bytes."""
    _validate_baseline_shape(baseline)
    _validate_receipt_schema(baseline, "execution-baseline.schema.json", InventoryError)
    readback = _freeze_json_receipt(project_root, run_root, path, baseline, InventoryError)
    _validate_baseline_shape(readback)
    _validate_receipt_schema(readback, "execution-baseline.schema.json", InventoryError)
    return readback


def read_execution_baseline(project_root: Path, run_root: Path, path: Path) -> dict[str, Any]:
    value = _read_json_receipt(project_root, run_root, path, "execution baseline")
    _validate_baseline_shape(value)
    _validate_receipt_schema(value, "execution-baseline.schema.json", InventoryError)
    return value


def validate_execution_baseline(
    baseline: Mapping[str, Any], inventory: Mapping[str, Any], *, late_dependency_file_ids: Iterable[str] = (),
    requirements: Mapping[str, str] | None = None, adapter_id: str | None = None, build_profile: str | None = None,
    adapter_parameters: Mapping[str, Any] | None = None, runtime_identity_value: str | None = None,
    policy_profile: str = "local-pilot-v1", project_root: Path | None = None,
) -> dict[str, Any]:
    """Validate a frozen baseline without adding new inputs to it."""
    _validate_baseline_shape(baseline)
    if inventory.get("project") != baseline.get("project") or inventory.get("project_identity") != baseline.get("project_identity") or inventory.get("module") != baseline.get("module"):
        return {"status": "DECLARED_INPUT_DRIFT", "requires_child_attempt": True}
    if requirements is not None and dict(requirements) != baseline.get("requirements"):
        return {"status": "DECLARED_INPUT_DRIFT", "requires_child_attempt": True}
    if adapter_id is not None and adapter_id != baseline.get("adapter_id"):
        return {"status": "DECLARED_INPUT_DRIFT", "requires_child_attempt": True}
    if build_profile is not None and build_profile != baseline.get("build_profile"):
        return {"status": "DECLARED_INPUT_DRIFT", "requires_child_attempt": True}
    if adapter_parameters is not None and dict(adapter_parameters) != baseline.get("adapter_parameters"):
        return {"status": "DECLARED_INPUT_DRIFT", "requires_child_attempt": True}
    if baseline.get("policy_profile") != policy_profile:
        return {"status": "NOT_RUNNABLE", "reason_code": "BASELINE_INCOMPLETE", "requires_child_attempt": True}
    if policy_profile == "local-pilot-v1":
        identity_key = "interpreter_identity" if baseline.get("adapter_id") == "pytest:selected-symbols-v1" else "executable_identity" if baseline.get("adapter_id") == "maven:selected-symbols-v1" else "wrapper_identity"
        if runtime_identity_value is None:
            return {"status": "NOT_RUNNABLE", "reason_code": "BASELINE_INCOMPLETE", "requires_child_attempt": True}
        if runtime_identity_value != baseline.get(identity_key):
            runtime = baseline.get("interpreter_path") or baseline.get("executable_path") or baseline.get("wrapper_path")
            return {"status": "DECLARED_INPUT_DRIFT", "requires_child_attempt": True, "changed": [str(runtime)] if runtime else []}
    late_ids = list(late_dependency_file_ids)
    if late_ids:
        try:
            _require_file_ids(inventory, late_ids)
        except InventoryError:
            pass
        return {"status": "NOT_RUNNABLE", "reason_code": "BASELINE_INCOMPLETE", "requires_child_attempt": True}
    index = _inventory_index(inventory)
    changed = _changed_input_paths(baseline, index)
    if changed:
        return {"status": "DECLARED_INPUT_DRIFT", "requires_child_attempt": True, "changed": changed}
    if baseline.get("secret_inputs"):
        # the secret inputs are compared by fingerprint only; the result names neither bytes nor digests.
        if project_root is None:
            return {"status": "NOT_RUNNABLE", "reason_code": "BASELINE_INCOMPLETE", "requires_child_attempt": True}
        current_secrets, unreadable = _secret_execution_inputs(Path(project_root), inventory)
        if unreadable or current_secrets != baseline["secret_inputs"]:
            before = {row["project_path"]: row for row in baseline["secret_inputs"]}
            after = {row["project_path"]: row for row in current_secrets}
            changed = sorted({*unreadable, *(path for path in {*before, *after} if before.get(path) != after.get(path))})
            return {"status": "DECLARED_INPUT_DRIFT", "requires_child_attempt": True, "changed": changed}
    return {"status": "UNCHANGED", "requires_child_attempt": False}


def _changed_input_paths(baseline: Mapping[str, Any], index: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The project paths added, removed or changed since the baseline — paths only, never bytes or digests."""
    frozen = {item.get("opaque_id"): item for item in baseline.get("inputs", [])}
    changed = {str(item.get("project_path")) for opaque, item in frozen.items()
               if opaque not in index or index[opaque].get("content_digest") != item.get("content_digest")}
    changed |= {str(item.get("project_path")) for opaque, item in index.items() if opaque not in frozen}
    return sorted(changed)


def baseline_external_input_paths(project_root: Path, baseline: Mapping[str, Any]) -> list[Path]:
    """Recover controller-declared parent/dependency files needed to rebuild an inventory."""
    module = baseline.get("module")
    inputs = baseline.get("inputs")
    if not isinstance(module, str) or not isinstance(inputs, list):
        raise InventoryError("execution baseline external inputs are invalid")
    prefix = "" if module == "." else module.rstrip("/") + "/"
    # the paths.context files are read again by build_inventory itself (origin context), not as dependencies
    context = tuple(_relative(project_root, root) + "/" for root in skillsrc_context(project_root, Path(project_root) / module)) if prefix else ()
    result: list[Path] = []
    for item in inputs:
        if not isinstance(item, Mapping) or not isinstance(item.get("project_path"), str):
            raise InventoryError("execution baseline external inputs are invalid")
        project_path = str(item["project_path"])
        if Path(project_path).name == ".skillsrc" or not prefix or project_path.startswith(prefix) or project_path.startswith(context):
            continue
        result.append(Path(project_root) / Path(project_path))
    return result


def _context_receipt(inventory: Mapping[str, Any], batch_index: int, files: list[dict[str, Any]], byte_count: int, byte_set: bytes,
                     skipped: list[dict[str, Any]] | None = None, batch_count: int | None = None, referenced: list[str] | None = None) -> dict[str, Any]:
    receipt: dict[str, Any] = {
        "schema_version": "1.0.0", "inventory_digest": inventory["digest"], "batch_index": batch_index,
        "files": [{key: item[key] for key in ("opaque_id", "project_path", "content_digest", "size")} for item in files],
        "byte_count": byte_count, "byte_set_digest": "sha256:" + hashlib.sha256(byte_set).hexdigest(),
    }
    if skipped:
        receipt["skipped"] = [dict(row) for row in skipped]
    if referenced:  # the templates the code of ``--target`` names, put first (q13); the plan keeps them among the files it reads
        receipt["referenced"] = list(referenced)
    if batch_count is not None:  # a scan cut between the batches is told by the count every receipt carries
        receipt["batch_count"] = batch_count
    receipt["digest"] = _digest(receipt)
    _validate_receipt_schema(receipt, "context-selection-receipt.schema.json", ContextSelectionError)
    return receipt


class ContextStop(ContextSelectionError):
    """A context the filter cannot make useful — a code, the detail and a fix for the human."""

    def __init__(self, code: str, detail: str, fix: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code, self.detail, self.fix = code, detail, fix


_FONT_SUFFIXES = frozenset({".woff", ".woff2", ".ttf", ".eot", ".otf"})
_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".ico", ".bmp", ".webp"})
_LONG_LINE_SUFFIXES = frozenset({".js", ".css", ".svg"})
MINIFIED_MIN_BYTES = 20 * 1024
MINIFIED_LINE_CHARS = 5000
_SIZE_FIX = ("исключите файл из контекста модели (.skillsrc paths.exclude модуля), сузьте контекст (--target) "
             "или поднимите .skillsrc limits.context_batch_bytes: бюджет шага limits.step_input_bytes — только предупреждение, "
             "предел даёт окно модели (≈ 1 МБ у рабочей модели)")


def _read_context_file(project_root: Path, project_path: str) -> bytes:
    """The bytes of one context file, only inside the project and only a regular non-reparse file (filter and batches)."""
    candidate = project_root / Path(project_path)
    try:
        candidate.resolve().relative_to(project_root)
    except (OSError, ValueError) as error:
        raise ContextSelectionError("context path confinement failed") from error
    if _is_reparse(candidate) or not candidate.is_file():
        raise _context_file_refusal(candidate, project_path)  # the one check above decides; this only chooses the words
    try:
        return candidate.read_bytes()
    except OSError as error:
        raise ContextSelectionError(f"файл {project_path} не читается: {error.strerror or error}", _UNREADABLE_FIX) from error


_VANISHED_FIX = "покажи человеку и повтори scan: файл менялся между описью и чтением; на время scan проект не меняй"
_LINKED_FIX = ("покажи человеку: проект стоит в облачной или сетевой папке (или файл — симлинк) — перенести проект на локальный диск "
               "или исключить файл через .skillsrc paths.exclude модуля, затем повторить scan")
_UNREADABLE_FIX = "покажи человеку: проверить права на файл и его папку; не помогло — исключить файл через .skillsrc paths.exclude модуля и повторить scan"


def _context_file_refusal(candidate: Path, project_path: str) -> ContextSelectionError:
    """The refusal of a context file that the check of ``_read_context_file`` turned down: the file and the reason, always one."""
    try:
        details = os.stat(candidate, follow_symlinks=False)
    except FileNotFoundError:
        return ContextSelectionError(f"файл {project_path} исчез или изменился после описи", _VANISHED_FIX)
    except OSError as error:
        return ContextSelectionError(f"файл {project_path} не читается: {error.strerror or error}", _UNREADABLE_FIX)
    if candidate.is_symlink() or getattr(details, "st_file_attributes", 0) & 0x400:
        return ContextSelectionError(f"файл {project_path} — ссылка или reparse-точка (облачная папка, дедупликация, симлинк)", _LINKED_FIX)
    if not stat.S_ISREG(details.st_mode):
        return ContextSelectionError(f"файл {project_path} исчез или изменился после описи: теперь это не обычный файл", _VANISHED_FIX)
    return ContextSelectionError(f"файл {project_path} не прошёл проверку: ссылка, reparse-точка или не обычный файл", _LINKED_FIX)


def _asset_rule(project_path: str, contents: bytes) -> str | None:
    path = Path(project_path)
    suffix, name = path.suffix.casefold(), path.name.casefold()
    if suffix in _FONT_SUFFIXES or suffix == ".svg" and (
        {part.casefold() for part in path.parts[:-1]} & {"font", "fonts"} or b"<font" in contents[:65536] or b"<glyph" in contents[:65536]
    ):
        return "font"
    if suffix in _IMAGE_SUFFIXES:
        return "image"
    if suffix == ".map":
        return "source-map"
    if name.endswith((".min.js", ".min.css")) or suffix in _LONG_LINE_SUFFIXES and len(contents) >= MINIFIED_MIN_BYTES and any(
        len(line) > MINIFIED_LINE_CHARS for line in contents.splitlines()
    ):
        return "minified"
    return None


def context_filter(
    inventory: Mapping[str, Any], project_root: Path, opaque_file_ids: Iterable[str], *, byte_budget: int,
    excludes: Iterable[str] = (), task_ids: Iterable[str] = (), includes: Iterable[str] = (), own: Mapping[str, str] = {},
) -> tuple[list[str], list[dict[str, Any]]]:
    """What the model gets — ``(kept ids, skipped [{project_path, size, reason, rule}])``; only reads.

    ``own`` is ``{project path: run id}`` of the tests the package wrote in an earlier run: they are skipped, not given back to the model.
    Inventory and baseline do not change.  The task documents and closed manifests always stay; a source larger than
    a batch, an exclude of a task document, or nothing left of the code is a ContextStop with a fix.
    """
    from tools.scan_rules import include_mode, is_source, non_code_class

    from_scan = list(opaque_file_ids)
    index = _inventory_index(inventory)
    tasks = set(task_ids)
    patterns = [str(item) for item in excludes]
    kept_by_user = [str(item) for item in includes]  # a file the human put in paths.include stays in the context
    known = {str(item["project_path"]) for item in index.values()}
    kept: list[str] = []
    skipped: list[dict[str, Any]] = []
    for opaque_id in from_scan:
        item = index.get(opaque_id)
        if item is None:
            raise ContextSelectionError("context requires an eligible opaque file ID")
        project_path = str(item["project_path"])
        pattern = next((pattern for pattern in patterns if include_mode(project_path, [pattern]) == "full"), None)
        if opaque_id in tasks:
            if pattern is not None:
                raise ContextStop("CONTEXT_EXCLUDE_TASK_DOCUMENT", project_path,
                                  f"документ задачи нельзя исключить: уберите «{pattern}» из .skillsrc paths.exclude или сузьте шаблон")
            size = int(item.get("size", 0))
            if size > byte_budget:  # a task document is never cut, so it must fit one batch
                raise ContextStop("CONTEXT_TASK_DOCUMENT_TOO_LARGE", f"{project_path}: {size} Б больше пачки {byte_budget} Б",
                                  "разбейте документ задачи на части (по функции на документ) или поднимите .skillsrc "
                                  "limits.context_batch_bytes выше размера документа: бюджет шага limits.step_input_bytes — "
                                  "только предупреждение, предел даёт окно модели (≈ 1 МБ у рабочей модели)")
            kept.append(opaque_id)
            continue
        if Path(project_path).name.casefold() == ".skillsrc" or Path(project_path).name.casefold() in _CLOSED_MANIFESTS:
            kept.append(opaque_id)
            continue
        size = int(item.get("size", 0))
        if pattern is not None:
            skipped.append({"project_path": project_path, "size": size, "reason": "CONTEXT_EXCLUDED_BY_USER", "rule": pattern})
            continue
        if project_path in own and include_mode(project_path, kept_by_user) != "full":  # a file the human named in paths.include stays
            skipped.append({"project_path": project_path, "size": size, "reason": "CONTEXT_OWN_TEST", "rule": f"записан пакетом, прогон {own[project_path]}"})
            continue
        contents = _read_context_file(Path(project_root).resolve(), project_path)
        rule = _asset_rule(project_path, contents)
        if rule is not None:
            skipped.append({"project_path": project_path, "size": size, "reason": "CONTEXT_ASSET", "rule": rule})
        elif (not_code := non_code_class(project_path, known)) is not None and include_mode(project_path, kept_by_user) != "full":
            skipped.append({"project_path": project_path, "size": size, "reason": "CONTEXT_NOT_CODE", "rule": not_code[1]})
        elif size > byte_budget and not is_source(Path(project_path).name):
            skipped.append({"project_path": project_path, "size": size, "reason": "CONTEXT_TOO_LARGE", "rule": f"больше пачки {byte_budget} Б"})
        elif size > byte_budget:
            raise ContextStop("CONTEXT_FILE_TOO_LARGE", f"{project_path}: {size} Б больше пачки {byte_budget} Б", _SIZE_FIX)
        else:
            kept.append(opaque_id)
    code = [opaque for opaque in kept if opaque not in tasks and not (
        Path(str(index[opaque]["project_path"])).name.casefold() == ".skillsrc"
        or Path(str(index[opaque]["project_path"])).name.casefold() in _CLOSED_MANIFESTS)]
    if skipped and not code:
        reasons = {row["reason"] for row in skipped}
        own_only = "CONTEXT_OWN_TEST" in reasons and "CONTEXT_EXCLUDED_BY_USER" not in reasons  # a user exclude may be the cause: its advice stays
        raise ContextStop("CONTEXT_ALL_SKIPPED", f"пропущено {len(skipped)} файлов, кода в контексте не осталось",
                          "весь контекст пропущен: в нём тесты, записанные пакетом в прошлых прогонах (CONTEXT_OWN_TEST); нужный из них верните в .skillsrc paths.include "
                          "или укажите --target на каталог с кодом" if own_only else "весь контекст пропущен: проверьте .skillsrc paths.exclude и --target")
    return kept, sorted(skipped, key=lambda row: row["project_path"])


_TEMPLATE_SUFFIXES = frozenset({".ftlh", ".ftl", ".html", ".htm", ".xhtml", ".jsp", ".jspx", ".mustache", ".hbs", ".vm", ".jte", ".ejs", ".pug", ".njk", ".j2",
                                ".jinja", ".twig", ".tpl"})
_STRING = re.compile(r"""(["'])((?:(?!\1)[^\\\n]|\\.){3,160})\1""")  # a string of one line, in any language: the code is not parsed


def template_refs(inventory: Mapping[str, Any], project_root: Path, kept: Iterable[str], selected: set[str], byte_budget: int) -> dict[str, Any]:
    """The templates outside the selection (``--target`` cut them off) that a string literal of the kept code names: the literal is the tail of the template's path, with or without
    its suffix (``owners/detail`` — ``…/templates/owners/detail.html``), only compared to the inventory's paths.  ``items``: the most named first, within a quarter of a batch and 40 files;
    ``over``: skipped rows of the rest; ``unfound``: the code puts a template name together (a literal ``".ftlh"``, ``"%s.ftlh"``, ``"{id}.html"``) and templates of that suffix lie outside the selection."""
    index = _inventory_index(inventory)
    templates = [item for item in index.values() if item["kind"] in {"fixture", "resource"} and Path(item["project_path"]).suffix.casefold() in _TEMPLATE_SUFFIXES]
    found: dict[str, Any] = {"items": [], "over": [], "unfound": None}
    if all(item["opaque_id"] in selected for item in templates):
        return found
    tails: dict[str, list[Mapping[str, Any]]] = {}
    for item in templates:
        parts = item["project_path"].split("/")
        for start in range(len(parts)):
            tail = "/".join(parts[start:])
            for key in (tail, tail.rsplit(".", 1)[0]):
                tails.setdefault(key, []).append(item)
    refs: Counter[str] = Counter()
    suffixes: set[str] = set()
    root = Path(project_root).resolve()
    for opaque in kept:
        path = str(index[opaque]["project_path"])
        if is_source(Path(path).name):
            for match in _STRING.finditer(_read_context_file(root, path).decode("utf-8", "replace")):
                literal = re.sub(r"^(?:classpath\*?:|file:)?/*", "", match.group(2))
                _, dot, tail = literal.rpartition(".")
                suffixed = bool(dot) and "." + tail.casefold() in _TEMPLATE_SUFFIXES
                carried = tails.get(literal, ())
                refs.update(item["opaque_id"] for item in carried if item["opaque_id"] not in selected and (len(carried) == 1 or "/" in literal or suffixed))  # a bare name that several templates carry names none
                if suffixed and literal not in tails and (literal.startswith(".") or "%" in literal or "{" in literal):
                    suffixes.add("." + tail.casefold())
    room = byte_budget // 4
    for opaque, count in sorted(refs.items(), key=lambda row: (-row[1], str(index[row[0]]["project_path"]))):
        size = int(index[opaque]["size"])
        if len(found["items"]) < 40 and size <= room:
            found["items"].append(index[opaque])
            room -= size
        else:
            found["over"].append({"project_path": index[opaque]["project_path"], "size": size, "reason": "CONTEXT_RESOURCE_OVER_LIMIT",
                                  "rule": f"названы кодом; шаблонам отведена четверть пачки ({byte_budget // 4} Б) и 40 файлов"})
    left = [item for item in templates if item["opaque_id"] not in selected and item["opaque_id"] not in refs and Path(item["project_path"]).suffix.casefold() in suffixes]
    if left:
        found["unfound"] = {"suffixes": sorted(suffixes), "files": len(left), "bytes": sum(int(item["size"]) for item in left)}
    return found


def skipped_summary(skipped: Iterable[Mapping[str, Any]], *, limit: int = 20) -> dict[str, Any]:
    rows = list(skipped)
    by_reason: dict[str, dict[str, int]] = {}
    for row in rows:
        entry = by_reason.setdefault(str(row["reason"]), {"files": 0, "bytes": 0})
        entry["files"] += 1
        entry["bytes"] += int(row["size"])
    return {"files": len(rows), "bytes": sum(int(row["size"]) for row in rows), "by_reason": by_reason,
            "paths": [str(row["project_path"]) for row in rows[:limit]]}


def select_context_batches(
    inventory: Mapping[str, Any], project_root: Path, opaque_file_ids: Iterable[str], *, byte_budget: int,
    include_closed_manifests: bool = True, skipped: list[dict[str, Any]] | None = None, front: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Read verified eligible files into bounded, non-truncated C-lite batches; the ``front`` files (the templates the code names) come first, the rest by path."""
    if type(byte_budget) is not int or byte_budget <= 0:
        raise ContextSelectionError("byte budget must be a positive integer")
    project_root = Path(project_root).resolve()
    index = _inventory_index(inventory)
    if inventory.get("project_identity") != _project_identity(project_root):
        raise ContextSelectionError("context inventory ownership failed")
    requested = list(opaque_file_ids)
    if include_closed_manifests:
        requested.extend(
            item["opaque_id"]
            for item in index.values()
            if Path(item["project_path"]).name.casefold() == ".skillsrc"
            or Path(item["project_path"]).name.casefold() in _CLOSED_MANIFESTS
        )
    selected: list[Mapping[str, Any]] = []
    seen: set[str] = set()
    for opaque_id in requested:
        item = index.get(opaque_id) if isinstance(opaque_id, str) else None
        if item is None or opaque_id in seen:
            if item is None:
                raise ContextSelectionError("context requires an eligible opaque file ID")
            continue
        seen.add(opaque_id)
        selected.append(item)
    first = set(front)
    selected.sort(key=lambda item: (item["opaque_id"] not in first, item["project_path"]))
    groups: list[tuple[list[dict[str, Any]], int, bytes]] = []
    current: list[dict[str, Any]] = []
    current_count = 0
    current_bytes = bytearray()
    for item in selected:
        contents = _read_context_file(project_root, str(item["project_path"]))
        if "sha256:" + hashlib.sha256(contents).hexdigest() != item["content_digest"]:
            raise ContextSelectionError("context digest drift")
        if len(contents) > byte_budget:
            raise ContextSelectionError("context file exceeds byte budget without truncation")
        prepared = {**dict(item), "bytes": contents}
        if current and current_count + len(contents) > byte_budget:
            groups.append((current, current_count, bytes(current_bytes)))
            current, current_count, current_bytes = [], 0, bytearray()
        current.append(prepared)
        current_count += len(contents)
        current_bytes.extend(item["opaque_id"].encode("ascii") + b"\0" + contents)
    if current:
        groups.append((current, current_count, bytes(current_bytes)))
    return [
        {"files": files, "byte_count": count,
         "receipt": _context_receipt(inventory, number, files, count, byte_set, skipped if number == 1 else None, len(groups),
                                     [item["project_path"] for item in selected if item["opaque_id"] in first] if number == 1 else None)}
        for number, (files, count, byte_set) in enumerate(groups, start=1)
    ]


def freeze_context_receipt(project_root: Path, run_root: Path, path: Path, receipt: Mapping[str, Any]) -> dict[str, Any]:
    """Persist exactly one immutable safe receipt for an already selected byte set."""
    expected = _digest({key: value for key, value in receipt.items() if key != "digest"})
    if receipt.get("schema_version") != "1.0.0" or receipt.get("digest") != expected:
        raise ContextSelectionError("context receipt is invalid")
    _validate_receipt_schema(receipt, "context-selection-receipt.schema.json", ContextSelectionError)
    readback = _freeze_json_receipt(project_root, run_root, path, receipt, ContextSelectionError, label="context receipt")
    _validate_receipt_schema(readback, "context-selection-receipt.schema.json", ContextSelectionError)
    return readback


def validate_context_receipt_binding(inventory: Mapping[str, Any], project_root: Path, receipt: Mapping[str, Any]) -> None:
    """Recompute an exact C-lite byte-set receipt from frozen inventory and live bytes."""
    value = dict(receipt)
    expected = _digest({key: item for key, item in value.items() if key != "digest"})
    if value.get("digest") != expected or value.get("inventory_digest") != inventory.get("digest"):
        raise ContextSelectionError("context receipt inventory binding is invalid")
    _validate_receipt_schema(value, "context-selection-receipt.schema.json", ContextSelectionError)
    index = _inventory_index(inventory)
    files = value.get("files")
    if not isinstance(files, list) or not files:
        raise ContextSelectionError("context receipt must bind at least one eligible file")
    byte_set = bytearray()
    byte_count = 0
    seen: set[str] = set()
    project = Path(project_root).resolve()
    for row in files:
        opaque_id = row.get("opaque_id") if isinstance(row, Mapping) else None
        item = index.get(opaque_id)
        if item is None or opaque_id in seen or any(row.get(key) != item.get(key) for key in ("project_path", "content_digest", "size")):
            raise ContextSelectionError("context receipt file ownership is invalid")
        seen.add(opaque_id)
        candidate = project / Path(str(item["project_path"]))
        try:
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(project)
            contents = candidate.read_bytes()
        except (OSError, ValueError) as error:
            raise ContextSelectionError("context receipt file readback failed") from error
        if _is_reparse(candidate) or "sha256:" + hashlib.sha256(contents).hexdigest() != item["content_digest"] or len(contents) != item["size"]:
            raise ContextSelectionError("context receipt file bytes drifted")
        byte_count += len(contents)
        byte_set.extend(str(opaque_id).encode("ascii") + b"\0" + contents)
    if value.get("byte_count") != byte_count or value.get("byte_set_digest") != "sha256:" + hashlib.sha256(bytes(byte_set)).hexdigest():
        raise ContextSelectionError("context receipt byte set is invalid")
