"""The text of a command a person or the agent runs, and ``HostStop``, the refusal a command prints.

A value goes into a printed command through ``printed``, ``printed_or`` or ``command_token``: what no shell takes as it is, is refused by its name.
Below the scan and the journal: every module that prints a command takes it from here (``run_scan`` hands the same names on)."""
from __future__ import annotations

import re
import sys

from tools.fixes import fix_for, spent_abort
from tools.secret_rules import shown_word


class HostStop(RuntimeError):
    rule = ""  # the rule of secrets that left a file out, when the refusal is of one: a field of the answer, not of its words
    run = ""  # the earlier run the refusal is about, where the person did not name it: their phrase names it

    def __init__(self, code: str, message: str = "", fix: str | None = None, cause: str = ""):
        super().__init__(message or code)
        self.code, self.cause = code, cause  # cause: the key of its row in ``fixes.OPENSPEC_REASONS``, where the code has several causes
        self.fix = fix or fix_for(code, cause)  # the table has a way out for the codes without a fix at their raise site (for the cause, when it is named)


# the text a human pastes into cmd.exe, PowerShell or sh.  One form for the three: a plain token as it is; a token with a space, a bracket
# or a backslash in double quotes (the same in all three); any other token is not printed.  What quotes cannot hold: ``"`` closes them, ``%``
# and ``!`` are expanded by cmd.exe inside them, ``^`` escapes there, ``$`` and the back quote are expanded by sh and PowerShell inside them, and
# ``& | < > ; ' *`` and the line breaks are not worth the doubt for a path; a backslash at the end of a token escapes the closing quote.  The
# dashes, « », № and ``?`` of a Russian heading are plain text inside double quotes to all three (“ ” „ ‘ ’ are quotes to PowerShell).
_BARE_TOKEN = re.compile(r"[A-Za-z0-9_./:=,#+\-]+")
_QUOTABLE_MARKS = " _./:=,#@+-\\()[]{}~—–«»№?"


def command_token(token: str) -> str:
    """The token as it is printed - plain, or in double quotes - or ``HostStop COMMAND_NOT_PRINTABLE`` naming what cannot be printed."""
    if _BARE_TOKEN.fullmatch(token):
        return token
    if all(char.isalnum() or char in _QUOTABLE_MARKS for char in token) and not token.endswith("\\") and "\\\\" not in token:
        return '"' + token + '"'
    bad = sorted({char for char in token if not (char.isalnum() or char in _QUOTABLE_MARKS)} | ({"\\"} if token.endswith("\\") or "\\\\" in token else set()))
    shown = " ".join(repr(char)[1:-1] if not char.isprintable() else char for char in bad)
    raise HostStop("COMMAND_NOT_PRINTABLE", f"в команде для человека есть символ(ы) {shown}: cmd.exe, PowerShell или sh прочтут их как подстановку, экранирование или кавычку "
                   f"(в «{shown_word(token, 'значение для команды')[:80]}»)",
                   f"переименуйте или переместите проект (или интерпретатор, модуль, документ) в каталог, в имени которого нет {shown}, и начните прогон заново "
                   "(scan --new-run): путь входит в напечатанную команду; для --docs файл#Раздел — раздел без этих символов в заголовке "
                   "или документ целиком")


def printed(value: object) -> str:
    """A value the code puts into a command the agent runs as it is: in double quotes, once ``command_token`` said it prints."""
    command_token(str(value))
    return '"' + str(value) + '"'


def printed_or(value: object, template: str) -> str:
    """``command_token`` for a value in a text that is only advice: the template when no shell takes the value as it is (the advice is not worth a refusal)."""
    try:
        return command_token(str(value))
    except HostStop:
        return template


def abort_command(run_root: object, stage: str, reason: str | None = None) -> str | None:
    """The command that ends ``stage`` without an answer once its retry is spent (the one table of ``spent_abort``) or, with *reason*, for that reason (the window stop of the review of the
    cases: ``WINDOW_ABORT``); None where the stage has no abort."""
    reason = reason or spent_abort(stage)
    return None if reason is None else f"{printed(sys.executable)} -m tools.api submit --run-root {printed(run_root)} --stage {printed(stage)}" + " --abort " + reason
