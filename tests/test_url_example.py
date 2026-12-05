"""Package 4: a credential URL of a source is no secret when its host is a name RFC 2606 keeps for examples and its credentials are words of
examples — the comment of marshmallow's ``validate.py`` — and a secret in every other case, a real password under ``example.com`` included."""
from __future__ import annotations

import random
import time
from pathlib import Path

import pytest

from tools.secret_rules import _EXAMPLE_HOST, _EXAMPLE_WORD, _TOKEN_SIGNATURES, _URL_PARTS, _real_credential_url, token_signature_rule
from tools.secret_rules import secret_rule as _secret_rule


def _rule(name: str, text: str) -> str | None:
    found = _secret_rule(Path(name), text.encode("utf-8"), name)
    return found[0] if found else None


@pytest.mark.parametrize("url", [
    "ftp://foo:bar@ftp.example.org/",  # validate.py:151 of marshmallow
    "https://user:<пароль>@host.example/",  # a placeholder in angle brackets, the .example domain
    "ftp://${USER}:${PASS}@example.net/x",
    "ftp://{{user}}:{{pass}}@x.example.com/",
    "ftp://Foo:BAR@Ftp.Example.ORG/",  # the case of letters does not matter
])
def test_an_example_url_in_the_comment_of_a_source_is_no_secret(url: str) -> None:
    assert _rule("validate.py", f"# e.g. '{url}'\n") is None


@pytest.mark.parametrize("url", [
    "ftp://foo:bar@ftp.corp.internal/",  # another host
    "https://admin:Xk9#prodPass@api.example.com",  # a real-looking password under a reserved name
    "ftp://foo:bar@ftp.example.com.evil.net/",  # the name is read to its end
    "ftp://foo:bar@db.test/", "ftp://foo:bar@localhost/", "ftp://foo:bar@example/",  # not the names of examples
    "ftp://admin:bar@ftp.example.org/",  # the user is no word of examples
])
def test_any_other_credential_url_in_a_source_keeps_it_out(url: str) -> None:
    assert _rule("config.py", f"# {url}\n") == "url-credentials-v1"


def test_one_real_url_beside_an_example_keeps_the_source_out() -> None:
    assert _rule("a.py", "# ftp://foo:bar@ftp.example.org/ and https://u:pw@db.prod.local/\n") == "url-credentials-v1"


def test_the_same_example_in_a_document_is_still_a_secret() -> None:
    assert _rule("guide.md", "ftp://foo:bar@ftp.example.org/\n") == "url-credentials-v1"  # the area of the rule: sources


def test_the_check_of_the_url_is_no_slower_than_the_signature() -> None:
    data = b"a://b:c@" * 12_500  # 100 KB of the shape of a credential URL
    started = time.perf_counter()
    token_signature_rule(data, source=True)
    assert time.perf_counter() - started < 2


def test_a_password_with_an_at_sign_is_not_taken_for_an_example_host() -> None:
    assert _rule("a.py", "# https://user:secret@2026@api.example.com/x\n") == "url-credentials-v1"  # the password is «secret@2026», the host «2026»


def test_a_real_url_that_begins_inside_an_example_url_keeps_the_source_out() -> None:
    assert _rule("a.py", "# ftp://foo:bar@x.example.com://admin:Real9@corp.local/\n") == "url-credentials-v1"


# every start the old signature finds is judged: brute force, start by start, against the rule
_OLD = next(signature for rule_id, signature in _TOKEN_SIGNATURES if rule_id == "url-credentials-v1")
_WORDS = ("ftp", "://", "foo", ":", "bar", "@", "x.example.com", "example.org", " ", "user", "corp.local", "pass", "/", ".example", "Real9")


def _by_every_start(data: bytes) -> bool:
    for start in range(len(data)):
        if _OLD.match(data, start):
            parts = _URL_PARTS.match(data, start)
            assert parts is not None, data
            if not (_EXAMPLE_HOST.search(parts["host"]) and _EXAMPLE_WORD.fullmatch(parts["user"]) and _EXAMPLE_WORD.fullmatch(parts["password"])):
                return True
    return False


def _urls(chooser: random.Random) -> str:
    """One to three credential URLs of parts that mix the examples with the real, glued by separators that make them begin inside each other."""
    scheme, user, password = ("ftp", "x.example.com", "a"), ("foo", "admin", "user", "<u>", "{{user}}"), ("bar", "Real9", "secret@2026", "pass", "${P}")
    host, glue = ("ftp.example.org", "x.example.com", "corp.local", "example", "host.example", "2026"), (" ", "", "/", "://", "@", "'")
    one = lambda: f"{chooser.choice(scheme)}://{chooser.choice(user)}:{chooser.choice(password)}@{chooser.choice(host)}"  # noqa: E731
    return chooser.choice(glue).join(one() for _ in range(chooser.randint(1, 3)))


def test_the_rule_judges_every_match_of_the_old_signature() -> None:
    chooser = random.Random(20261202)
    letters = "ftp:/@.example.com foobar x"
    samples = ["".join(chooser.choice(letters) for _ in range(chooser.randint(1, 30))) for _ in range(20_000)]
    samples += ["".join(chooser.choice(_WORDS) for _ in range(chooser.randint(1, 7))) for _ in range(20_000)]
    samples += [_urls(chooser) for _ in range(20_000)]
    wrong = [text for text in samples if _real_credential_url(text.encode()) != _by_every_start(text.encode())]
    assert wrong == [] and any(_OLD.search(text.encode()) for text in samples)
