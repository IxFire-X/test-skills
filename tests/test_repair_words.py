"""What the repairer and the reviewer of a repair wrote — reasons, quotations, warnings, the refusal — reaches a person only through the rules of secrets, and with no address of the stand (security, finding H4)."""
from __future__ import annotations

import json

import pytest

from tools import repair_circle as rc
from tools.secret_rules import SECRET_WORDS
from tools.run_report import _repair_lines

from tests.test_repair_shown import _Circle

PASSWORD = "Adm1n" + "Secret99"  # split: the repository keeps no password
TOKEN = "eyJhbGciOiJIUzI1NiJ9" + ".eyJzdWIiOiJxIn0.c2lnbmF0dXJl"
BASIC = "YWRtaW46" + "QWRtMW5TZWNyZXQ5OQ=="
SECRETS = [(f"в тесте лежит Authorization: Basic {BASIC}", BASIC), (f"в тесте password={PASSWORD}", PASSWORD), (f"Bearer {TOKEN}", TOKEN)]
HOST = "stand.local"
ADDRESS = "стенд http" + f"://{HOST}:8080/owners не отвечает"  # split: the package keeps no plain address (test_build_style)


def _said(monkeypatch: pytest.MonkeyPatch, words: str, *, refused: bool) -> tuple[str, str]:
    """The report's lines and its JSON of a repair where every free word of the two roles is *words*."""
    _Circle(monkeypatch, verdict="ОТКЛОНИТЬ" if refused else "ПРИНЯТЬ", reason=words, quote=words, verdict_reason=words, said=words, warnings=(words,))
    found = rc.report_facts("project", "root", "A")
    return "\n".join(_repair_lines({"repair": found})), json.dumps(found, ensure_ascii=False)


@pytest.mark.parametrize("refused", [False, True])
@pytest.mark.parametrize("words, secret", SECRETS)
def test_a_secret_in_the_words_of_a_role_is_not_shown(monkeypatch: pytest.MonkeyPatch, words: str, secret: str, refused: bool) -> None:
    text, kept = _said(monkeypatch, words, refused=refused)

    assert secret not in text and secret not in kept and SECRET_WORDS in text and SECRET_WORDS in kept


@pytest.mark.parametrize("refused", [False, True])
def test_the_address_of_the_stand_is_hidden_in_the_words_of_a_role(monkeypatch: pytest.MonkeyPatch, refused: bool) -> None:
    text, kept = _said(monkeypatch, ADDRESS, refused=refused)

    assert HOST not in text and HOST not in kept and "/owners" in text


@pytest.mark.parametrize("words, secret", SECRETS + [(ADDRESS, HOST)])
def test_status_does_not_show_a_secret_or_the_address_of_a_warning(monkeypatch: pytest.MonkeyPatch, words: str, secret: str) -> None:
    monkeypatch.setattr(rc, "_published_warnings", lambda root, attempt_id, stage: [words])

    assert secret not in rc.warnings_note("root", "A")["repair_warnings"]


def test_the_rules_read_the_whole_line_before_it_is_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    words = "а " * ((rc.WARNING_CHARS - 40) // 2) + f"токен {TOKEN}"  # the cut falls inside the token, and no header names it: a part of it reads as no token
    monkeypatch.setattr(rc, "_published_warnings", lambda root, attempt_id, stage: [words])

    assert TOKEN[:12] not in rc.warnings_note("root", "A")["repair_warnings"]
