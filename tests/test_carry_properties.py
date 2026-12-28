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


def _in(name: str, text: str) -> str:
    """A document with a section of its own before the sections of the requirements."""
    return f"{TITLE}## {name}\n\n{text}\n\n{BODY}"


def _part(name: str, before: str, after: str) -> tuple[str, str]:
    return _in(name, before), _in(name, after)


def _log(name: str, before: str, after: str, level: str = "##") -> tuple[str, str]:
    return f"{TITLE}{BODY}\n{level} {name}\n\n{before}\n", f"{TITLE}{BODY}\n{level} {name}\n\n{after}\n"


def _under(head: str, before: str, after: str) -> tuple[str, str]:
    return _table(f"{before}\n", head), _table(f"{after}\n", head)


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
    "a section about the document": _part("О документе", "Версия: 1.2\nАвтор: Анна Смирнова", "Версия: 1.3\nАвтор: Иван Петров"),
    "a history as a list with dates": _log("История изменений", "- 1.0 (01.12.2026) — первая", "- 1.0 (01.12.2026) — первая\n- 27.12.2026 — отмена"),
    "a version beside a status": (_head("**Версия:** 1.2\n**Статус:** черновик"), _head("**Версия:** 1.3\n**Статус:** черновик")),
    "an edition": (_head("Редакция: 2"), _head("Редакция: 3")),
    "an edition of a day": (_head("Редакция от 01.12.2026"), _head("Редакция от 27.12.2026")),
    "the days of creation and of approval": (_head("Дата создания: 01.12.2026\nДата утверждения: 01.12.2026"), _head("Дата создания: 01.12.2026\nДата утверждения: 27.12.2026")),
    "the last change": (_head("Последнее изменение: 01.12.2026"), _head("Последнее изменение: 27.12.2026")),
    "changed": (_head("Изменено: 01.12.2026"), _head("Изменено: 27.12.2026")),
    **{f"a history named {name}": _log(name, "- 1.0 (01.12.2026) — первая", "- 1.0 (01.12.2026) — первая\n- 27.12.2026 — отмена")
       for name in ("История изменений документа", "История версий", "Журнал изменений", "Change log", "История правок", "Лист регистрации изменений", "Version history")},
    "columns: a number, a day, an author, the description of changes": _under("| № | Дата | Автор | Описание изменений |", "| 1 | 01.12.2026 | Анна | первая |", "| 1 | 01.12.2026 | Анна | первая |\n| 2 | 27.12.2026 | Анна | отмена |"),
    "columns: a version, a day, a change": _under("| Версия | Дата | Изменение |", "| 1.0 | 01.12.2026 | первая |", "| 1.0 | 01.12.2026 | первая |\n| 1.1 | 27.12.2026 | отмена |"),
    "columns: comments": _under("| Версия | Дата | Автор | Комментарии |", "| 1.0 | 01.12.2026 | Анна | первая |", "| 1.0 | 01.12.2026 | Анна | первая |\n| 1.1 | 27.12.2026 | Анна | отмена |"),
    "columns: who changed and a note": _under("| Номер | Дата | Кто изменил | Изменение | Примечание |", "| 1 | 01.12.2026 | Анна | первая | — |", "| 1 | 27.12.2026 | Анна | отмена | — |"),
    "a card with a project and a status": (_head("Проект: Заказы\nСтатус: черновик\nВерсия: 1.2"), _head("Проект: Заказы\nСтатус: черновик\nВерсия: 1.3")),
    "a front matter with a title and tags": (f"---\ntitle: Заказы\ntags:\n  - api\nstatus: draft\nversion: 1.2\n---\n{_head('')}", f"---\ntitle: Заказы\ntags:\n  - api\nstatus: draft\nversion: 1.3\n---\n{_head('')}"),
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
    "a protocol of a gateway": _part("Интеграция со шлюзом", "Протокол: REST\nВерсия: 2\nТаймаут: 30 секунд", "Протокол: REST\nВерсия: 3\nТаймаут: 30 секунд"),
    "a protocol as a list": _part("Интеграция со шлюзом", "- Протокол: REST\n- Версия: 2", "- Протокол: REST\n- Версия: 3"),
    "a protocol as a table": _part("Интеграция со шлюзом", "| Параметр | Значение |\n|---|---|\n| Версия | 2 |", "| Параметр | Значение |\n|---|---|\n| Версия | 3 |"),
    "a settings file in yaml": _part("Формат файла настроек", "```yaml\nversion: 1\n```", "```yaml\nversion: 2\n```"),
    "an answer in json": _part("Формат ответа", "```json\n{\n  \"version\": 1\n}\n```", "```json\n{\n  \"version\": 2\n}\n```"),
    "a date field of a request": _part("Формат запроса", "```yaml\ndate: 2026-12-01\n```", "```yaml\ndate: 01.12.2026\n```"),
    "a day of an action": _part("Акция «Зима»", "Скидка 10 %.\nДата: 31.12.2026", "Скидка 10 %.\nДата: 15.01.2027"),
    "a date the line above speaks of": (_head("Тарифы действуют с даты документа.\nДата: 01.01.2027"), _head("Тарифы действуют с даты документа.\nДата: 01.02.2027")),
    "a least version of a channel": _part("Безопасность", "Шифрование канала:\n- Протокол: TLS\n- Версия: 1.2", "Шифрование канала:\n- Протокол: TLS\n- Версия: 1.3"),
    "a calendar under the title": _under("| Дата | Описание |", "| 31.12 | до 18:00 |", "| 31.12 | не принимаются |"),
    "a compatibility under the title": _under("| Версия | Описание |", "| 1 | работает |", "| 1 | требует обновления |"),
    "rates by day under the title": _under("| Дата | Комментарий |", "| 01.01.2027 | комиссия 2 % |", "| 01.01.2027 | комиссия 3 % |"),
    "a history of an order as a function": _log("История изменений", "Записи хранятся 3 года.", "Записи хранятся 1 год."),
    "the same a level deeper": _log("История изменений", "Записи хранятся 3 года.", "Записи хранятся 1 год.", "###"),
    "what a release of the product holds": _log("Changelog", "- 2.0: оплата картой и по счёту", "- 2.0: только оплата картой"),
    "an author that is a unit": (_head("Автор: Служба Поддержки"), _head("Автор: Отдел Продаж")),
    "a stock count": _part("Склад", "Остатки сверяются раз в квартал.\nРевизия: 4", "Остатки сверяются раз в квартал.\nРевизия: 12"),
    "a quoted version": _part("Интеграция", "> Версия: 2", "> Версия: 3"),
    "a version of an application": _part("Мобильное приложение", "Поддерживается с версии ниже.\nВерсия: 5.2", "Поддерживается с версии ниже.\nВерсия: 6.0"),
    "a day as a number": _part("Отчётный период", "Отчёт закрывается в день ниже.\nДата: 25", "Отчёт закрывается в день ниже.\nДата: 28"),
    "a version in a block of code under the title": (_head("```\nВерсия: 2\n```"), _head("```\nВерсия: 3\n```")),
    "a history with a line that is no entry": _log("История изменений", "- 27.12.2026 — отмена\n\nЗаписи хранятся 3 года.", "- 27.12.2026 — отмена\n\nЗаписи хранятся 1 год."),
    "a version after a section": (_in("Интеграция", "Обмен по REST.\n\n### Параметры\n\nВерсия: 2"), _in("Интеграция", "Обмен по REST.\n\n### Параметры\n\nВерсия: 3")),
    "a section named changes alone": _log("Изменения", "- 27.12.2026 — комиссия 2 %", "- 27.12.2026 — комиссия 3 %"),
    "a number and a day make no table of versions": _under("| № | Дата | Примечание |", "| 1 | 01.01.2027 | комиссия 2 % |", "| 1 | 01.01.2027 | комиссия 3 % |"),
    "a card of a gateway under the title": (_head("Протокол: REST\nВерсия: 2\nТаймаут: 30 секунд"), _head("Протокол: REST\nВерсия: 3\nТаймаут: 30 секунд")),
    "a card as a list": (_head("- Протокол: TLS\n- Версия: 1.2\n- Порт: 443"), _head("- Протокол: TLS\n- Версия: 1.3\n- Порт: 443")),
    "a card as a table of two columns": (_head("| Параметр | Значение |\n|---|---|\n| Протокол | REST |\n| Версия | 2 |"), _head("| Параметр | Значение |\n|---|---|\n| Протокол | REST |\n| Версия | 3 |")),
    "a card of a tariff": (_head("Тариф: базовый\nДата: 01.01.2027\nКомиссия: 2 %"), _head("Тариф: базовый\nДата: 01.02.2027\nКомиссия: 2 %")),
    "a card of a period": (_head("Период: месяц\nДата: 25"), _head("Период: месяц\nДата: 28")),
    "a card in bold": (_head("**Платформа:** Android\n**Версия:** 12"), _head("**Платформа:** Android\n**Версия:** 14")),
    "a front matter of a schema": (f"---\nschema: orders\nversion: 2\n---\n{_head('')}", f"---\nschema: orders\nversion: 3\n---\n{_head('')}"),
    "a card of a protocol in the section about the document": _part("О документе", "Протокол: REST\nВерсия: 2", "Протокол: REST\nВерсия: 3"),
    "a card as a quotation": (_head("> Протокол: TLS\n> Версия: 1.2"), _head("> Протокол: TLS\n> Версия: 1.3")),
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
    rows = [{**{key: value for key, value in row.items() if key not in ("body", "own")}, "sections": [{key: value for key, value in part.items() if key not in ("body", "history")} for part in row["sections"]]}
            for row in blocks["documents"]]
    return {**blocks, "documents": rows}


@pytest.mark.parametrize("text", [_head("Версия: 1.2"), _history("| 1.0 | первая |\n")], ids=["a version", "a history"])
def test_a_receipt_of_before_carries_a_document_nobody_edited(text: str) -> None:
    assert _outside(text, text, _as_before(_blocks(text))) == (set(), [])


def test_a_receipt_of_before_does_not_prove_that_the_version_alone_changed() -> None:
    found = _outside("", _head("Версия: 1.3"), _as_before(_blocks(_head("Версия: 1.2"))))
    assert isinstance(found, Refusal), found


def _edited(before: str, after: str, source: dict[str, Any] | None = None) -> list[str]:
    """What the report and the check of a document say of the edit of the lines that are no rules."""
    blocks = _blocks(after)
    return carry.properties_said(carry.property_edits(source or _blocks(before), blocks), blocks)


EDITED = {
    "a version": (_head("Версия: 1.2"), _head("Версия: 1.3"), ["Правку строки 3 (свойства документа) правилом не считаю."]),
    "a version and a day": (_head("Версия: 1.2\nДата: 01.12.2026"), _head("Версия: 1.3\nДата: 27.12.2026"), ["Правку строк 3, 4 (свойства документа) правилом не считаю."]),
    "a row of the history added": (_history("| 1.0 | первая |\n"), _history("| 1.0 | первая |\n| 1.1 | отмена |\n"), ["Правку строки 17 (свойства документа) правилом не считаю."]),
    "a property taken away": (_head("Версия: 1.2\nДата: 01.12.2026"), _head("Версия: 1.2"), ["Убранные строки свойств документа правилом не считаю."]),
    "nothing": (_head("Версия: 1.2"), _head("Версия: 1.2"), []),
    "a rule alone": (_head("Все суммы в рублях."), _head("Все суммы в копейках."), []),
    "a rule and a version": (_head("Версия: 1.2\n\nВсе суммы в рублях."), _head("Версия: 1.3\n\nВсе суммы в копейках."), ["Правку строки 3 (свойства документа) правилом не считаю."]),
}


@pytest.mark.parametrize(("before", "after", "said"), EDITED.values(), ids=EDITED)
def test_the_lines_edited_that_are_no_rules_are_named(before: str, after: str, said: list[str]) -> None:
    assert _edited(before, after) == said


def test_of_two_documents_the_one_of_the_lines_is_named() -> None:
    def two(line: str) -> dict[str, Any]:
        texts = {PAGE: _head(line).encode("utf-8"), "docs/more.md": f"{TITLE}{BODY.replace('REQ-', 'ALT-')}".encode("utf-8")}
        rows = _rows(_head(line)) + [{**row, "source_requirement_id": "SALT-" + row["source_requirement_id"], "provenance": ["docs/more.md:5"]} for row in _rows(_head(line))[:1]]
        return carry.requirement_blocks(rows, texts)

    after = two("Версия: 1.3")
    assert carry.properties_said(carry.property_edits(two("Версия: 1.2"), after), after) == [f"Правку строки 3 в {PAGE} (свойства документа) правилом не считаю."]


def test_a_receipt_without_the_lines_names_them_only_where_nothing_else_differs() -> None:
    assert _edited("", _head("Версия: 1.2"), _as_before(_blocks(_head("")))) == ["Правку строки 3 (свойства документа) правилом не считаю."]
    assert _edited("", _head("Версия: 1.2\n\nВсе суммы в копейках."), _as_before(_blocks(_head("Все суммы в рублях.")))) == []
