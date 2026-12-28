"""Properties of a document — its version, date, author and the list of its changes — are no rules of the product: an edit of them writes no case anew.  In doubt a line is a rule."""
from __future__ import annotations

from typing import Any

import pytest

from tools import carry
from tools.carry_records import Refusal

PAGE = "docs/requirements.md"
TITLE = "# Требования\n\n"
BODY = "## Заказы\n\nREQ-1 Пользователь создаёт заказ.\nREQ-2 Пользователь отменяет заказ.\n\n## Оплата\n\nREQ-3 Пользователь оплачивает заказ.\n"


def _rows(text: str) -> list[dict[str, Any]]:
    return [{"source_requirement_id": "SREQ-" + line.split()[0][4:], "text": line, "provenance": [f"{PAGE}:{at}"]} for at, line in enumerate(text.splitlines(), 1) if line.startswith("REQ-")]


def _blocks(text: str) -> dict[str, Any]:
    return carry.requirement_blocks(_rows(text), {PAGE: text.encode("utf-8")})


def _outside(before: str, after: str, source: dict[str, Any] | None = None) -> Any:
    """What the difference of two texts outside the requirements asks: ``(the ids written anew, why)``, or the refusal of the whole carry."""
    return carry._outside_differs(source or _blocks(before), _blocks(after), pages=lambda: (_rows(after), {PAGE: after.encode("utf-8")}, {}))


def _head(line: str) -> str:
    return f"{TITLE}{line}\n\n{BODY}"


def _table(rows: str, head: str = "| Версия | Дата | Автор | Что изменено |", under: str = TITLE) -> str:
    return f"{under}{head}\n|{'---|' * (head.count('|') - 1)}\n{rows}\n{BODY}"


def _history(rows: str, name: str = "История изменений") -> str:
    return f"{TITLE}{BODY}\n## {name}\n\n| Версия | Что изменено |\n|---|---|\n{rows}"


PROPERTIES = {
    "a version with a colon": (_head("Версия: 1.2"), _head("Версия: 1.3")),
    "a bold word": (_head("**Версия** 1.2"), _head("**Версия** 1.3")),
    "a bold word with a colon": (_head("**Версия:** 1.2"), _head("**Версия:** 2.0")),
    "a row of a table": (_head("| Версия | 1.2 |"), _head("| Версия | 1.3 |")),
    "a front matter": (f"---\nversion: 1.2\nupdated: 2026-12-01\n---\n{_head('')}", f"---\nversion: 1.3\nupdated: 2026-12-27\n---\n{_head('')}"),
    "a version with its date": (_head("Версия 1 от 01.12.2026."), _head("Версия 2 от 27.12.2026.")),
    "a date and an author": (_head("Дата: 01.12.2026\nАвтор: Анна Смирнова"), _head("Дата: 1 декабря 2026 г.\nАвтор: Иванов И. И.")),
    "a version that was not there": (_head(""), _head("Ревизия: 3")),
    "a version taken away": (_head("Обновлено: 27.12.2026"), _head("")),
    "a row of the history added": (_history("| 1.0 | первая |\n"), _history("| 1.0 | первая |\n| 1.1 | добавлена отмена |\n")),
    "a history that was not there": (f"{TITLE}{BODY}", _history("| 1.0 | первая |\n", "Лист изменений")),
    "a numbered changelog": (_history("| 1.0 | first |\n", "7. Changelog"), _history("| 1.1 | second |\n", "7. Changelog")),
    "a label of two words": (_head("Версия документа: 1.2\nДата последнего изменения: 01.12.2026"), _head("Версия документа: 1.3\nДата последнего изменения: 27.12.2026")),
    "a label in English": (_head("Document version: 1.2\nLast updated: 2026-12-01"), _head("Document version: 1.3\nLast modified: 2026-12-27")),
    "a line in italics": (_head("*Версия 1.2 от 27.12.2026*"), _head("*Версия 1.3 от 28.12.2026*")),
    "an item of a list and a quotation": (_head("- Версия: 1.2\n> Дата: 01.12.2026"), _head("- Версия: 1.3\n> Дата: 27.12.2026")),
    "a draft mark and a date after a comma": (_head("Версия: 1.2 (черновик)\nРевизия 4, 01.12.2026"), _head("Версия: 1.3 (проект)\nРевизия 5, 27.12.2026")),
    "a table of versions under the title": (_table("| 1.0 | 01.12.2026 | Анна | первая |\n"), _table("| 1.0 | 01.12.2026 | Анна | первая |\n| 1.1 | 27.12.2026 | Анна | отмена |\n")),
    "a table of versions that was not there": (f"{TITLE}{BODY}", _table("| 1.0 | first |\n", "| Version | Changes |")),
    "a table of versions under a property": (_table("| 01.12.2026 | первая |\n", "| Дата | Изменения |", f"{TITLE}Версия: 1\n\n"), _table("| 27.12.2026 | вторая |\n", "| Дата | Изменения |", f"{TITLE}Версия: 2\n\n")),
}

RULES = {
    "a version of something": (_head("Версия API: 2"), _head("Версия API: 3")),
    "a date of something": (_head("Дата вступления в силу: 01.01.2027"), _head("Дата вступления в силу: 01.02.2027")),
    "a status": (_head("Статус: черновик"), _head("Статус: утверждён")),
    "a version inside a section": (_head("").replace("## Оплата\n\n", "## Оплата\n\nВерсия: 2\n\n"), _head("").replace("## Оплата\n\n", "## Оплата\n\nВерсия: 3\n\n")),
    "words after the number": (_head("Версия: 2, оплата частями запрещена"), _head("Версия: 2, оплата частями разрешена")),
    "a value that is no name": (_head("Автор: заказ видит только автор"), _head("Автор: заказ видит любой")),
    "a section of another name": (f"{TITLE}{BODY}", f"{TITLE}{BODY}\n## Глоссарий\n\nЗаказ — запись о покупке.\n"),
    "a line before the sections": (_head("Все суммы указаны в рублях."), _head("Все суммы указаны в копейках.")),
    "a number with no word of the list": (_head("Лимит: 1.2"), _head("Лимит: 1.3")),
    "a version with no heading over the requirements": ("Версия: 1.2\n\nREQ-1 Заказ создаётся.\n", "Версия: 1.3\n\nREQ-1 Заказ создаётся.\n"),
    "a table of fields": (_table("| срок | 30 дней |\n", "| Поле | Описание |"), _table("| срок | 60 дней |\n", "| Поле | Описание |")),
    "a table of limits by date": (_table("| 01.12.2026 | 100 |\n", "| Дата | Лимит |"), _table("| 01.12.2026 | 200 |\n", "| Дата | Лимит |")),
    "a table of days under a section": (_table("| 01.01 | выходной |\n", "| Дата | Описание |", f"{TITLE}## Календарь\n\n"), _table("| 01.01 | рабочий |\n", "| Дата | Описание |", f"{TITLE}## Календарь\n\n")),
    "a table after words under the title": (_table("| 01.01 | выходной |\n", "| Дата | Описание |", f"{TITLE}Праздники:\n\n"), _table("| 01.01 | рабочий |\n", "| Дата | Описание |", f"{TITLE}Праздники:\n\n")),
    "a date of a thing": (_head("Дата отгрузки: 27.12.2026"), _head("Дата отгрузки: 28.12.2026")),
    "a role for an author": (_head("Автор: Администратор"), _head("Автор: Покупатель")),
    "a history that holds a requirement": (f"{TITLE}{BODY}\n## История изменений\n\nЗаписи не удаляются.\nREQ-4 Изменения заказа видны.\n",
                                           f"{TITLE}{BODY}\n## История изменений\n\nЗаписи удаляются через год.\nREQ-4 Изменения заказа видны.\n"),
}


@pytest.mark.parametrize(("before", "after"), PROPERTIES.values(), ids=PROPERTIES)
def test_a_property_of_the_document_writes_nothing_anew(before: str, after: str) -> None:
    assert _outside(before, after) == (set(), [])


@pytest.mark.parametrize(("before", "after"), RULES.values(), ids=RULES)
def test_in_doubt_a_line_is_a_rule(before: str, after: str) -> None:
    found = _outside(before, after)
    assert isinstance(found, Refusal) or found[0], found


def test_a_history_edited_with_the_lead_of_a_section_writes_anew_that_section_alone() -> None:
    before = _history("| 1.0 | первая |\n").replace("## Оплата\n\n", "## Оплата\n\nОплата картой.\n\n")
    after = _history("| 1.1 | оплата по счёту |\n").replace("## Оплата\n\n", "## Оплата\n\nОплата по счёту.\n\n")
    found = _outside(before, after)
    assert not isinstance(found, Refusal) and found[0] == {"SREQ-3"}, found


def _as_before(blocks: dict[str, Any]) -> dict[str, Any]:
    """The receipt as it was written before the properties were told apart."""
    rows = [{**{key: value for key, value in row.items() if key != "body"}, "sections": [{key: value for key, value in part.items() if key not in ("body", "history")} for part in row["sections"]]}
            for row in blocks["documents"]]
    return {**blocks, "documents": rows}


@pytest.mark.parametrize("text", [_head("Версия: 1.2"), _history("| 1.0 | первая |\n")], ids=["a version", "a history"])
def test_a_receipt_of_before_carries_a_document_nobody_edited(text: str) -> None:
    assert _outside(text, text, _as_before(_blocks(text))) == (set(), [])


def test_a_receipt_of_before_does_not_prove_that_the_version_alone_changed() -> None:
    found = _outside("", _head("Версия: 1.3"), _as_before(_blocks(_head("Версия: 1.2"))))
    assert isinstance(found, Refusal), found
