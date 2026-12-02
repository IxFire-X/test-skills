"""Package 4: a credential URL of a source is no secret when its host is a name RFC 2606 keeps for examples and its credentials are words of
examples — the comment of marshmallow's ``validate.py`` — and a secret in every other case, a real password under ``example.com`` included."""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from tools.project_inventory import _secret_rule, token_signature_rule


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
