"""The words of «Что делать в Zephyr» are printed from the advice alone, one table of cases for the three forms."""
import ast
import re
from pathlib import Path

import pytest

from tools.zephyr_fates import (AFTER_EXPORT, OWN_FILE, ARCHIVE, CHECK, DROPPED_BEFORE, DROPPED_HERE, EXPORT_USED, NEW_DROPPED, NOTHING, NOTHING_NEW, OLD_FILE, OTHER, OUTSIDE, RENAMED, REPLACED, REWRITTEN, SAME, SAME_TITLE,
                                SOURCE, STAYS, Advice, Case, Column, Export, Load, NotCarried, Prior, Question)
from tools.carry_records import reason_for, say
from tools.zephyr_words import CHAT, DATA, FULL, PAGE, PRICE, WHOLE_SET, render

WHOLE = Load("a/published/set.zephyr-scale.csv", 4, whole=True)
NEW = Load("a/published/set.zephyr-scale.новые-2.csv", 2, new_only=True)
CHOSEN = Load("a/published/b.csv", 1, chosen=True)  # no word is read from the name of a file
PART = Load("a/published/c.csv", 4)
FIRST, SECOND = "1" * 32, "2" * 32


def prior(title, fate=ARCHIVE, why=SAME_TITLE, run=FIRST, number="ТК-1", **more):
    return Prior(Case(number, title), run, "27.12.2026", fate, why, **more)


def full(*columns, **more):
    return "\n".join(render(Advice(columns, ("docs/a.md",), **more), FULL))


def chat(*columns, **more):
    return "\n".join(render(Advice(columns, ("docs/a.md",), **more), CHAT))


def never(load=WHOLE):
    return Column(NOTHING, load)


def test_no_column_says_nothing():
    assert render(Advice(()), FULL) == []


def test_one_column_is_the_load_alone_without_a_table():
    said = full(never())
    assert "`set.zephyr-scale.csv` — весь набор, 4 кейса" in said and "|" not in said and "в прошлый раз" not in said


def test_the_table_has_a_row_and_a_heading_for_each_column():
    said = full(Column(SOURCE, NEW, (prior("Вход"),), run_id=FIRST, day="27.12.2026"), never())
    assert "| А. По прогону 11111111 от 27.12.2026" in said and "| Б. Ничего не грузили" in said and "### А." in said and "### Б." in said


def test_a_listed_case_is_named_by_its_title_with_the_earlier_number():
    assert "- «Вход» (прежний ТК-7)" in full(Column(SOURCE, NEW, (prior("Вход", number="ТК-7"), prior("Выход", STAYS, "carried")), run_id=FIRST), never())


def test_the_cases_that_stay_are_counted_not_listed():
    said = full(Column(SOURCE, NEW, (prior("Вход"), prior("Выход", STAYS, "carried")), run_id=FIRST), never())
    assert "Остальной 1 прежний кейс не трогайте." in said and "«Выход»" not in said


def test_the_archive_goes_before_the_load():
    said = full(Column(SOURCE, NEW, (prior("Вход"),), run_id=FIRST), never())
    assert said.index("1. **Уберите в архив") < said.index("2. **Загрузите")


def test_every_earlier_case_of_one_run_with_the_whole_file_is_one_phrase():
    said = full(Column(OTHER, WHOLE, (prior("Вход", why=REPLACED), prior("Выход", why=REPLACED))), never())
    assert "все 2 кейса прогона 11111111" in said and "«Вход»" not in said


def _look(changed):
    return f"Проверяет то же, что один из новых в файле, или то, что в {changed} изменилось, — в архив; проверяет то, чего у новых нет, — оставьте."


def test_every_earlier_case_of_two_runs_names_the_runs():
    said = full(Column(OTHER, WHOLE, (prior("Вход", why=REPLACED), prior("Выход", why=REPLACED, run=SECOND))), never())
    assert "из прогонов 11111111 и 22222222" in said and "«Вход»" not in said


def test_a_file_that_is_not_the_whole_set_never_archives_all_in_one_phrase():
    said = full(Column(OTHER, CHOSEN, (prior("Вход"), prior("Выход"))), never(CHOSEN))
    assert "все 2" not in said and "- «Вход»" in said


def test_a_check_says_what_changed_which_cases_are_new_and_both_outcomes():
    said = full(Column(OTHER, CHOSEN, (prior("Вход", CHECK, REWRITTEN, changed=("A01",), new=(Case("ТК-2", "Вход по коду"),)),)), never(CHOSEN))
    assert "Изменилось требование A01" in said and "Новые по нему в файле: «Вход по коду»." in said and _look("A01") in said and "остальное оставьте" not in said


def test_a_new_case_that_was_taken_out_is_not_called_a_case_of_the_file():
    said = full(Column(OTHER, CHOSEN, (prior("Вход", CHECK, NEW_DROPPED, new=(Case("ТК-2", "Вход по коду"),)),)), never(CHOSEN))
    assert "замены в файле нет" in said and "в файле: «Вход по коду»" not in said


def test_beside_a_chosen_file_the_whole_set_is_the_second_way():
    said = full(Column(OTHER, CHOSEN, (prior("Вход", CHECK, REWRITTEN),)), never(CHOSEN))
    assert "Хотите заменить набор целиком" in said and "ваш выбор, 1 кейс" in said


def test_the_whole_file_needs_no_second_way():
    assert "Хотите заменить набор целиком" not in full(Column(OTHER, WHOLE, (prior("Вход"),)), never())


def test_the_cases_taken_out_before_are_one_phrase_beside_the_whole_file():
    said = full(Column(OTHER, WHOLE, (prior("Вход", why=DROPPED_BEFORE), prior("Выход"))), never())
    assert said.count("Среди них 1, которые вы снимали в прошлом прогоне; не нужны — скажите агенту снять.") == 2


def test_the_doubles_taken_out_here_keep_one_copy():
    said = full(Column(SAME, None, (prior("Вход", STAYS, DROPPED_HERE, said="дубль"),), nothing="own_file"), never())
    assert "уберите в архив только лишнюю копию" in said and "- «Вход»" in said


def test_a_case_taken_out_without_a_reason_is_checked():
    said = full(Column(SAME, None, (prior("Вход", CHECK, DROPPED_HERE),), nothing="own_file"), never())
    assert "Вы сняли без причины" in said and "Сняли как повтор — оставьте" in said


def test_the_returned_cases_are_listed():
    said = full(Column(SAME, None, restore=(Case("ТК-3", "Выход"),), nothing="own_file"), never())
    assert "Верните из архива Zephyr" in said and "- «Выход»" in said


def test_the_cases_outside_the_run_are_left_alone():
    said = full(Column(OTHER, WHOLE, (prior("Вход"), prior("Выход", OUTSIDE, "out_of_scope"))), never())
    assert "1 прежний кейс вне охвата этого прогона не трогайте." in said


def test_the_question_stands_above_and_its_cases_stand_apart():
    said = full(Column(OTHER, WHOLE, (prior("Вход"), prior("Чужой", why=REPLACED, asked=True))), never(), question=Question(OLD_FILE, ("docs/old.md",)))
    assert said.index("`docs/old.md`") < said.index("### А.") and said.index("Если да") < said.index("- «Чужой»")


_ALL = Column(OTHER, WHOLE, (prior("Вход", why=REPLACED), prior("Выход", why=REPLACED), prior("Чужой", why=REPLACED, run=SECOND, asked=True)))


def _asked(*files, code=OLD_FILE, **more):
    return full(_ALL, never(), question=Question(code, files), **more)


def test_the_question_asks_whether_the_former_file_is_still_in_force():
    said = _asked("docs/old.md")
    assert "Файл `docs/old.md` ещё лежит в проекте. Это прежняя версия этого документа, и она больше не действует?" in said
    assert "Нет, или она действует вместе с новой — не убирайте в архив ни одного её кейса, что бы ни говорила ваша строка." in said


def test_the_question_of_a_renamed_set_opens_by_the_set():
    said = _asked("docs/old.md", code=RENAMED)
    assert "По файлу `docs/old.md` в проекте есть набор. Это прежняя версия этого документа, и она больше не действует?" in said and "ещё лежит" not in said


def test_the_question_of_several_files_speaks_of_them():
    said = _asked("docs/old.md", "docs/older.md")
    assert "По файлам `docs/old.md`, `docs/older.md` в проекте есть наборы. Это прежние версии этого документа, и они больше не действуют?" in said
    assert "не убирайте в архив ни одного их кейса" in said


def test_under_the_question_all_of_a_run_is_not_told_without_the_file_asked_about():
    said = _asked("docs/old.md")
    row = next(line for line in said.splitlines() if line.startswith("| А."))
    assert "все 2 кейса прогона 11111111 (при ответе «нет» — кроме кейсов файла из вопроса)" in row
    assert "При ответе «нет» на вопрос выше кейсы файла `docs/old.md` не трогайте, даже названные так же." in said.split("### А.")[1]
    assert "кроме кейсов файла из вопроса" in chat(_ALL, never(), question=Question(OLD_FILE, ("docs/old.md",)))


def test_without_a_question_all_of_a_run_is_told_with_no_exception():
    assert "из вопроса" not in full(Column(OTHER, WHOLE, (prior("Вход", why=REPLACED), prior("Выход", why=REPLACED))), never())


def test_under_the_question_the_set_that_does_not_read_is_not_all_either():
    said = full(Column(OTHER, WHOLE), never(), question=Question(OLD_FILE, ("docs/old.md",)), lost=True)
    assert "При ответе «нет» на вопрос выше кейсы файла `docs/old.md` не трогайте" in said


def test_a_case_taken_out_with_no_reason_is_listed_without_a_word_for_it():
    said = full(Column(OTHER, CHOSEN, (prior("Вход", why=DROPPED_HERE), prior("Выход", OUTSIDE, "out_of_scope"))), never(CHOSEN))
    assert "- «Вход» (прежний ТК-1) — вы сняли без причины" in said and "None" not in said


def test_a_list_of_requirements_names_three_and_is_said_once():
    names = tuple(f"P0{at}" for at in range(1, 8))
    said = full(Column(OTHER, CHOSEN, (prior("Вход", CHECK, REWRITTEN, changed=names),)), never(CHOSEN))
    assert "P01, P02, P03 и ещё 4" in said and said.count("P01") == 1 and "P04" not in said and "в этих требованиях изменилось" in said


def apart(there, load=CHOSEN):
    return Column(OTHER, load, unpaired=True, there=there)


def test_where_nothing_was_carried_and_the_repeats_are_taken_out_the_earlier_cases_are_left():
    said = full(apart(46), never(CHOSEN), doubles=3, total=4)
    assert "**Загрузите** `b.csv`" in said and "46 прежних кейсов не трогайте." in said and f"{WHOLE_SET} {PRICE}" in said
    assert "Замените набор" not in said and "Проверьте" not in said and "сравни с прежним" not in said
    assert "Прежние кейсы не трогайте." in full(apart(None), never(CHOSEN), doubles=3, total=4)


def test_where_nothing_was_carried_and_no_repeat_is_taken_out_keeping_is_advised_first_and_replacing_is_told_with_its_price():
    said = full(apart(46, WHOLE), never())
    keep, replace = said.index("Советуем сохранить прежние и добавить только новое"), said.index("Или замените набор: уберите в архив все прежние кейсы по этому документу")
    assert keep < replace and "«сравни с прежним набором и оставь только новое»" in said[keep:replace] and "только новые после сравнения" in said
    assert "`set.zephyr-scale.csv` — 4 кейса" in said[replace:] and PRICE in said[replace:] and "не убирайте" not in said and WHOLE_SET not in said
    talk = chat(apart(46, WHOLE), never())
    assert talk.index("«сравни с прежним набором и оставь только новое»") < talk.index("заменить набор") and "пропадут" in talk


def test_where_this_run_covers_less_than_the_earlier_set_nothing_goes_to_the_archive():
    less = (("narrower", 0), ("excluded", 8), ("refused", 2), ("lost", 0))
    said = full(apart(46, WHOLE)._replace(less=less), never())
    assert ("Прежние кейсы не убирайте: этот прогон покрывает не всё, что прежний набор (взято меньше документов или разделов; исключено 8 требований; ревью не приняло 2 кейса; "
            "прежний набор не прочитался).") in said
    assert "«сравни с прежним набором и оставь только новое»" in said and "только оставшиеся" in said
    assert "замените набор" not in said and "в архив все прежние" not in said and WHOLE_SET not in said and PRICE not in said
    assert "прежние не убирать" in chat(apart(46, WHOLE)._replace(less=less), never())
    kept = full(apart(46)._replace(less=less), never(CHOSEN), doubles=3, total=4)  # the repeats taken out: as ever, and the whole set is not offered
    assert "46 прежних кейсов не трогайте." in kept and WHOLE_SET not in kept and "сравни с прежним" not in kept
    assert "ревью приняло не все кейсы" in full(apart(46, WHOLE)._replace(less=(("refused", 0),)), never())
    assert "Сравнить не с чем — загрузите весь файл `set.zephyr-scale.csv`" in said  # a set that does not read may leave nothing to compare with
    assert "Сравнить не с чем" not in full(apart(46, WHOLE)._replace(less=(("narrower", 0),)), never())


def test_in_a_run_against_the_earlier_set_nothing_is_loaded_before_the_repeats_are_out_and_the_set_is_never_replaced():
    waits = full(apart(46, WHOLE)._replace(new_only=True))
    assert "Повторы прежнего набора ещё не сняты — до снятия ничего не грузите; после снятия грузите только файл выбора." in waits
    assert "Замените" not in waits and "Загрузите" not in waits and "архив" not in waits
    done = full(apart(46)._replace(new_only=True), never(CHOSEN), doubles=3, total=4)
    assert "**Загрузите** `b.csv`" in done and "46 прежних кейсов не трогайте." in done
    assert WHOLE_SET not in done and "заменить набор" not in chat(apart(46)._replace(new_only=True), never(CHOSEN), doubles=3, total=4)


def test_where_nothing_was_carried_the_requirements_that_changed_are_named_beside_the_forks():
    """The earlier cases are not told apart, so what may be out of date is said by the requirements of the document that changed (the owner: never left without a word)."""
    one = full(apart(46, WHOLE)._replace(turned=("REQ-2",), turned_after="a" * 32), never())
    assert "Документ меняли после прогона aaaaaaaa: требование REQ-2 изменилось, кейсы по нему могли устареть." in one and "«обнови кейсы из выгрузки»" in one
    assert one.index("только оставшиеся") < one.index("могли устареть") < one.index("замените набор")
    two = full(apart(46)._replace(turned=("REQ-2", "REQ-5"), turned_after="a" * 32), never(CHOSEN), doubles=3, total=4)
    assert "требования REQ-2, REQ-5 изменились, кейсы по ним могли устареть." in two and "46 прежних кейсов не трогайте." in two
    seven = tuple(Case(f"ТК-{n}", f"Кейс {n}") for n in range(1, 8))
    many = full(apart(46, WHOLE)._replace(turned=("REQ-1", "REQ-2", "REQ-3", "REQ-4", "REQ-5"), turned_after="b" * 32, turned_cases=seven), never())
    assert "Документ меняли после прогона bbbbbbbb: требования REQ-1, REQ-2, REQ-3, REQ-4, REQ-5 изменились, кейсы по ним могли устареть." in many  # the numbers are how the rest is found
    assert "Прежние кейсы по ним: «Кейс 1» (прежний ТК-1), «Кейс 2» (прежний ТК-2)" in many and "«Кейс 5» (прежний ТК-5) и ещё 2 — все на странице приёмки прогона, кейсы которого вы грузили." in many
    assert "Кейс 6" not in many and "Прежние кейсы по ним" not in one.split("могли устареть")[0]
    assert "могли устареть" in chat(apart(46, WHOLE)._replace(turned=("REQ-2",)), never())
    assert "могли устареть" not in full(apart(46, WHOLE), never()) and "могли устареть" not in chat(apart(46, WHOLE), never())


def test_the_root_of_the_project_is_not_shown_as_a_code():
    said = full(apart(1), never(), not_carried=NotCarried(FIRST, say(reason_for("OTHER_MODULE", module="."))))
    assert "брали другой модуль проекта" in said and "(.)" not in said
    assert "другой модуль (web)" in full(apart(1), never(), not_carried=NotCarried(FIRST, say(reason_for("OTHER_MODULE", module="web"))))


def test_nothing_new_loads_nothing():
    assert "ничего: новых кейсов нет" in full(Column(SOURCE, None, run_id=FIRST, nothing=NOTHING_NEW), never())


def test_after_an_export_the_file_is_not_loaded():
    assert "не грузите" in full(Column(OTHER, None, nothing=AFTER_EXPORT), never())


def test_a_run_by_the_export_keeps_its_two_rows():
    said = full(never(), Column(OTHER, None, nothing=EXPORT_USED), export=Export(False, 2, 0))
    assert "После этой выгрузки ничего не грузили" in said and "без Key (2)" in said and "Сделайте свежую выгрузку" in said


def test_why_nothing_was_carried_is_said_once_above():
    said = full(Column(OTHER, WHOLE, (prior("Вход"),)), never(), not_carried=NotCarried(FIRST, "изменены требования; fix: повторите"))
    assert said.count("Из прогона 11111111 ничего не перенесено, все кейсы написаны заново: изменены требования.") == 1


def test_the_report_escapes_a_title_and_the_chat_does_not_name_it():
    advice = Advice((Column(SOURCE, NEW, (prior("a|b"),), run_id=FIRST), never()))
    assert "a\\|b" in "\n".join(render(advice, FULL, escape=lambda text: text.replace("|", "\\|")))
    assert "a|b" not in "\n".join(render(advice, CHAT))


def test_the_chat_says_the_numbers_of_each_column_and_points_to_the_report():
    said = chat(Column(SOURCE, NEW, (prior("Вход"), prior("Выход", CHECK, REWRITTEN)), run_id=FIRST), never())
    assert "по прогону 11111111: убрать в архив 1, загрузить новые 2, проверить 1;" in said and "ничего не грузили: загрузить весь файл (4)." in said and "раздел «Что делать в Zephyr»" in said


def test_the_page_has_the_lists_of_the_report_and_no_markup():
    page = render(Advice((Column(SOURCE, NEW, (prior("Вход"),), run_id=FIRST), never())), PAGE)
    assert [row["title"][:2] for row in page["rows"]] == ["А.", "Б."] and ["item", "«Вход» (прежний ТК-1)"] in page["rows"][0]["parts"]
    assert not any("**" in text or "`" in text for row in page["rows"] for _kind, text in row["parts"])


def test_a_group_opens_with_what_changed_and_what_to_look_for_once():
    said = full(Column(OTHER, CHOSEN, (prior("Вход", CHECK, REWRITTEN, changed=("A01",)), prior("Выход", CHECK, REWRITTEN, changed=("A01",)))), never(CHOSEN))
    look = _look("A01")
    assert said.count(look) == 1 and said.index("Изменилось требование A01") < said.index(look) < said.index("«Вход»")


def test_the_second_way_stands_right_under_the_table():
    said = full(Column(OTHER, CHOSEN, (prior("Вход", CHECK, REWRITTEN),)), never(CHOSEN))
    assert said.count("Хотите заменить набор целиком") == 1 and said.index("| Б. ") < said.index("Хотите заменить набор целиком") < said.index("### А.")


def test_a_file_that_is_not_called_whole_archives_by_name_and_is_not_called_the_set():
    said = full(Column(OTHER, PART, (prior("Вход"), prior("Выход"))), never(PART))
    assert "все 2" not in said and "- «Вход»" in said and "весь набор" not in said


def test_a_group_changed_by_link_alone_stands_last_and_says_so():
    linked = prior("Правка", CHECK, REWRITTEN, by_link=(("A04", "A01"),))
    said = full(Column(OTHER, CHOSEN, (linked, prior("Вход", CHECK, REWRITTEN, changed=("A01",)))), never(CHOSEN))
    assert said.index("Изменилось требование A01") < said.index("A04 ссылается на A01, а оно изменилось")
    assert said.count(_look("A01")) == 2


def test_never_loaded_stands_after_the_other_run():
    said = full(never(), Column(OTHER, WHOLE, (prior("Вход"),)))
    assert "| А. Кейсы прошлых прогонов" in said and "| Б. Ничего не грузили" in said


def test_the_copies_of_the_doubles_are_in_the_table_and_the_chat():
    column = Column(SAME, None, (prior("Вход", STAYS, DROPPED_HERE, said="дубль"),), nothing="own_file")
    assert "| лишние копии: 1 |" in full(column, never())
    assert "убрать в архив лишние копии: 1, ничего не грузить;" in chat(column, never()) or "убрать в архив лишние копии: 1, ничего не грузить." in chat(column, never())


def test_most_taken_out_as_doubles_returns_them_first_and_loads_the_whole_set():
    said = full(Column(NOTHING, CHOSEN), Column(OTHER, CHOSEN, (prior("Вход", CHECK, REWRITTEN),)), doubles=3, total=4)
    own = said[said.index("### Б."):]
    assert own.index("1. Скажите агенту «верни все кейсы»") < own.index("2. **Загрузите** весь набор — 4 кейса") and "`b.csv`" not in own
    assert "| Б. Ничего не грузили | весь набор: 4 | — |" in said


def test_a_few_doubles_are_asked_about_before_the_load():
    said = full(Column(NOTHING, CHOSEN), Column(OTHER, CHOSEN, (prior("Вход"),)), doubles=1, total=4)
    own = said[said.index("### Б."):]
    assert own.index("Если сняли повторы прежних кейсов") < own.index("**Загрузите** `b.csv`")


def test_the_chat_keeps_what_is_of_one_row_in_its_row():
    said = chat(Column(NOTHING, CHOSEN), Column(OTHER, CHOSEN, (prior("Вход", CHECK, REWRITTEN),)), doubles=3, total=4).splitlines()
    assert "сначала скажите «верни все кейсы», потом загрузить весь набор (4)" in said[2] and "заменить набор целиком" in said[1]
    assert said[3:] == ["Названия кейсов и что проверить — в отчёте, раздел «Что делать в Zephyr»."]


def test_the_cases_taken_out_before_stand_in_the_rows_of_the_whole_file():
    said = chat(Column(OTHER, WHOLE, (prior("Вход", why=DROPPED_BEFORE), prior("Выход"))), never()).splitlines()
    assert all("среди них 1 снятых вами раньше" in row for row in said[1:3]) and not any(line.startswith("Среди") for line in said)


def test_a_file_is_called_by_its_name():
    said = full(never())
    assert "`set.zephyr-scale.csv`" in said and "published" not in said


# the words that send the person to load or to archive are the printer's alone; elsewhere each is named here with why it is no advice on the earlier cases
ELSEWHERE = {
    "Общий файл не грузите": "a file that holds nothing to load",
    "не тот, что записал пакет: не грузите его": "a file changed by hand",
    "не грузите: поля в": "a file by the template with empty fields",
    "— не грузите ": "a file by the template that is not there",
    "не грузите его. Скажите агенту повторить прогон": "a file changed by hand",
    "CSV без слова «выбор» в имени не грузите": "the files of the set beside those of the choice",
    "после переноса изменения в архив": "the archive of an OpenSpec change, not of Zephyr",
    "изменение уже в архиве": "the archive of an OpenSpec change, not of Zephyr",
    "Это изменение уже в архиве": "the archive of an OpenSpec change, not of Zephyr",
    "после загрузки нового уберёте все прежние": "the question of the scan before a set is written anew: no file is there yet",
    "загрузите файлы прогонов по одному": "the one file of several runs: what the assembly itself builds",
    "грузите только": "the one file of several runs: what the assembly itself builds",
    "уже в Zephyr — общий файл не грузите": "the one file of several runs: what the assembly itself builds",
    "Ничего не грузили — грузите общий файл": "the one file of several runs: what the assembly itself builds",
}


def test_only_the_printer_says_to_load_or_to_archive() -> None:
    said, found = re.compile(r"(?<![а-яё])(?:за)?грузите(?![а-яё])|в архив", re.I), []
    for path in sorted((Path(__file__).resolve().parents[1] / "tools").glob("*.py")):
        if path.name == "zephyr_words.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docs = {id(node.body[0].value) for node in ast.walk(tree) if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body and isinstance(node.body[0], ast.Expr)}
        found += [f"{path.name}:{node.lineno} {node.value}" for node in ast.walk(tree)
                  if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs and said.search(node.value) and not any(part in node.value for part in ELSEWHERE)]
    assert found == []


def test_the_data_of_the_advice_holds_numbers_and_no_title():
    old = prior("Вход", CHECK, REWRITTEN, new=(Case("ТК-2", "Новый вход"),), changed=("A01",))
    column = Column(OTHER, Load("a/b.csv", 1, only=(Case("ТК-2", "Новый вход"),)), (old,), restore=(Case("ТК-3", "Выход"),))
    said = render(Advice((never(), column), ("docs/a.md",)), DATA)
    assert said["columns"][1]["cases"][0]["number"] == "ТК-1" and said["columns"][1]["cases"][0]["new"] == ["ТК-2"]
    assert said["columns"][1]["load"]["only"] == ["ТК-2"] and said["columns"][1]["restore"] == ["ТК-3"]
    assert not any(title in repr(said) for title in ("Вход", "Выход"))


def test_the_whole_set_without_the_wrong_ones_names_them():
    wrong = prior("Выход", why=DROPPED_HERE, said="неверный")
    column = Column(OTHER, Load("a/published/set.zephyr-scale.csv", 3, only=(Case("ТК-1", "Вход"),), whole=True), (prior("Вход"), wrong))
    said = full(column, never())
    own = said[said.index("### А."):said.index("### Б.")]
    assert "весь набор без неверных, 3 кейса. Не загружайте эти:\n\n- «Выход»" in own and "только эти" not in own
    assert "весь набор без неверных: 3" in said and "весь файл без неверных (3)" in chat(column, never())


def test_the_chat_says_to_bring_a_returned_case_back_from_the_archive() -> None:
    """Story of a review (27.12): archived by the advice, then «верни все кейсы» — the chat said only that there is nothing to load."""
    column = Column(SOURCE, None, (), "nothing_new", "a" * 32, "17.12.2026", (Case("ТК-3", "Выход"),))
    assert "вернуть из архива, если убирали: 1" in chat(column, never())


def test_where_a_set_does_not_read_the_row_of_another_run_sends_every_case_of_the_package_to_the_archive() -> None:
    column = Column(OTHER, Load("a/published/set.zephyr-scale.csv", 3, whole=True))
    advice = Advice((never(), column), ("docs/a.md",), lost=True)
    said = render(advice, FULL, str)
    text = "\n".join(said)
    assert "Уберите в архив все кейсы Камертона по этому документу" in text and "не прочитался" in text, text


def test_the_chat_sends_to_the_report_for_the_file_where_it_names_no_case() -> None:
    """Story of the matrix (28.12): a repeat that carried every case — the chat counted «весь файл (3)» and said nowhere which file that is."""
    said = chat(Column(SOURCE, None, (), "nothing_new", "a" * 32), never())
    assert said.splitlines()[-1] == "Какой файл грузить — в отчёте, раздел «Что делать в Zephyr».", said


@pytest.mark.parametrize(("source", "row", "talk"), ((True, "Грузили без возвращённых кейсов, по другому прогону или не помните", "грузили без возвращённых, по другому или не помните"),
                                                     (False, "Грузили без возвращённых кейсов, прошлые прогоны или не помните", "грузили без возвращённых или прошлые кейсы")))
def test_after_a_return_the_row_of_who_loaded_without_the_case_is_told_apart(source: bool, row: str, talk: str) -> None:
    """Sweep № 267: loaded the file without a case, then returned it — by the old names the person took «this file is loaded already» and the case never reached Zephyr."""
    columns = [Column(SOURCE, NEW, (), run_id="a" * 32)] if source else []
    columns += [never(), Column(OTHER, WHOLE, (prior("Вход"),)), Column(SAME, None, (), "own_file", restore=(Case("ТК-3", "Выход"),))]
    said, spoken = full(*columns), chat(*columns)
    assert f". {row} |" in said and "Файл этого прогона вместе с возвращёнными, а потом меняли выбор" in said, said
    assert f"- {talk}: " in spoken and "- этот файл уже грузили вместе с ними, потом меняли выбор: " in spoken, spoken


@pytest.mark.parametrize(("reason", "head", "text"), (
    ("дубль", "**Новые вы сняли как повтор — 2 кейса.**", "Прежние оставьте; в архив только те, где осталось то, что в A01, A03 изменилось."),
    (None, "**Изменились требования A01, A03. A04 ссылается на A01, а оно изменилось. Новый кейс на это место вы сняли: замены в файле нет — 2 кейса.**",
     "Проверяет то, что в этих требованиях изменилось, — в архив; остальное оставьте.")), ids=["a-double", "no-reason"])
def test_new_cases_taken_out_for_one_reason_make_one_group_whatever_their_requirements(reason, head, text):
    """Live chains read by eye (28.12): the person had taken the new ones out as doubles of the earlier, and three groups told to archive the earlier by what had changed."""
    dropped = [prior("Вход", CHECK, NEW_DROPPED, changed=("A01",), by_link=(("A04", "A01"),), said=reason), prior("Выход", CHECK, NEW_DROPPED, number="ТК-2", changed=("A03",), said=reason)]
    said = full(Column(SOURCE, NEW, tuple(dropped), run_id=FIRST, day="27.12.2026"), never())
    assert head in said and text in said and said.count("кейс на это место") + said.count("Новые вы сняли") == 1, said


_BESIDE = "Проверяет то же, что один из новых в файле, — в архив; проверяет то, чего у новых нет, — оставьте."


def _otherwise(why, fate, count=2, **more):
    cases = [prior(f"Вход {n}", fate, why, number=f"ТК-{n}", changed=("REQ-3",), now=len(more["new"]), **more) for n in range(1, count + 1)]
    return full(Column(SOURCE, NEW, tuple(cases), run_id=FIRST), never())


def test_cases_written_anew_for_an_untouched_requirement_go_to_the_archive_and_the_new_ones_are_named():
    said = _otherwise("reworded", ARCHIVE, was=2, new=(Case("ТК-7", "Вход по коду"), Case("ТК-8", "Вход по паролю")))
    assert "Требование REQ-3 в документе не менялось, но кейсы по нему написаны заново. Прежние — в архив, вместо них в файле: «Вход по коду», «Вход по паролю»." in said
    assert "- «Вход 1» (прежний ТК-1)" in said and "Изменил" not in said
    one = _otherwise("reworded", ARCHIVE, 1, was=1, new=(Case("ТК-7", "Вход по коду"),))
    assert "Требование REQ-3 в документе не менялось, но кейс по нему написан заново. Прежний — в архив, вместо него в файле: «Вход по коду»." in one


def test_fewer_new_cases_of_an_untouched_requirement_are_compared_by_the_person():
    said = _otherwise("fewer", CHECK, was=3, new=(Case("ТК-7", "Вход по коду"), Case("ТК-8", "Вход по паролю")))
    assert "**Требование REQ-3 в документе не менялось, но кейсов по нему стало меньше: было 3, теперь 2.**" in said
    assert _BESIDE in said and "Новые по нему в файле: «Вход по коду», «Вход по паролю»." in said and "Изменил" not in said


def test_a_requirement_written_otherwise_is_not_called_changed():
    said = _otherwise("unsure", CHECK, was=2, new=(Case("ТК-7", "Вход по коду"),))
    assert "**Требование REQ-3 записано иначе, чем в прошлом прогоне, — 2 кейса.**" in said
    assert _BESIDE in said and "Изменил" not in said
    assert "— 1 кейс.**" in _otherwise("unsure", CHECK, 1, was=1, new=(Case("ТК-7", "Вход по коду"),))


@pytest.mark.parametrize(("why", "head"), [("new_dropped", "Часть новых кейсов по требованию вы сняли"), ("new_refused", "Часть новых кейсов по требованию ревью не приняло")])
def test_no_word_tells_to_keep_a_case_whose_copy_may_be_in_the_file(why, head):
    case = prior("Вход", CHECK, why, new=(Case("ТК-7", "Вход по коду"),), beside="new")
    said = full(Column(OTHER, CHOSEN, (case,)), never(CHOSEN))
    assert f"**{head} — 1 кейс.**" in said and _BESIDE in said and "Новые по нему в файле: «Вход по коду»." in said
    assert "остальное оставьте" not in said and "Нужен и верен" not in said and "замены в файле нет" not in said
    changed = full(Column(OTHER, CHOSEN, (case._replace(changed=("A01",)),)), never(CHOSEN))
    assert "Проверяет то же, что один из новых в файле, или то, что в A01 изменилось, — в архив; проверяет то, чего у новых нет, — оставьте." in changed


def test_the_cases_that_make_way_for_ones_of_their_requirement_are_named_with_what_stands_instead():
    said = full(Column(OTHER, CHOSEN, (prior("Вход", why=REWRITTEN, new=(Case("ТК-7", "Вход по коду"),)),)), never(CHOSEN))
    assert "Вместо него в файле: «Вход по коду»." in said and "- «Вход» (прежний ТК-1)" in said


def test_carried_cases_of_the_requirement_are_not_called_new():
    said = full(Column(OTHER, CHOSEN, (prior("Вход", CHECK, "fewer", changed=("REQ-3",), was=2, new=(Case("ТК-7", "Вход по коду"),), beside="kept"),)), never(CHOSEN))
    assert "По нему в файле: «Вход по коду»." in said and "Новые по нему" not in said and "один из кейсов файла по нему" in said


def test_cases_whose_new_ones_were_taken_out_as_doubles_are_listed_by_the_ones_left():
    left, other = (Case("ТК-7", "Вход по коду"),), (Case("ТК-8", "Выход"),)
    cases = tuple(prior(title, CHECK, "new_dropped", number=number, said="дубль", new=new, beside="new") for title, number, new in (("Вход", "ТК-1", left), ("Код", "ТК-2", left), ("Уход", "ТК-3", other)))
    said = full(Column(OTHER, CHOSEN, cases), never(CHOSEN))
    assert "**Новые кейсы по этим требованиям вы сняли как дубль — 3 прежних кейса остаются.**" in said
    assert said.count("Уберите в архив только тот прежний, который повторяет новый из файла.") == 1
    assert said.index("Оставлен в файле: «Вход по коду» — прежние по тем же требованиям:") < said.index("«Код»") < said.index("Оставлен в файле: «Выход»") < said.index("«Уход»")
    assert "остальное оставьте" not in said and "Изменил" not in said


def test_doubles_of_a_changed_requirement_are_also_read_against_what_changed():
    case = prior("Вход", CHECK, "new_dropped", said="дубль", changed=("A01",), new=(Case("ТК-7", "Вход по коду"), Case("ТК-8", "Выход")), beside="new")
    said = full(Column(OTHER, CHOSEN, (case, prior("Код", CHECK, "new_dropped", number="ТК-2", said="дубль", new=(Case("ТК-7", "Вход по коду"),), beside="new"))), never(CHOSEN))
    assert "**Требование A01 изменилось, а новые кейсы по нему вы сняли как дубль — 1 прежний кейс.**" in said
    assert ("Прежний кейс уберите в архив, если он проверяет то, что в A01 изменилось, или если его повторяет один из новых, оставленных в файле. Остальные оставьте.") in said
    assert "— 1 прежний кейс остаётся.**" in said and "Оставлены в файле: «Вход по коду», «Выход» — прежние по тем же требованиям:" in said


def test_doubles_of_a_requirement_that_refers_to_a_changed_one_name_both():
    cases = (prior("Вход", CHECK, "new_dropped", said="дубль", changed=("A01",), new=(Case("ТК-7", "Вход по коду"),), beside="new"),
             prior("Код", CHECK, "new_dropped", number="ТК-2", said="дубль", by_link=(("A04", "A01"),), new=(Case("ТК-7", "Вход по коду"),), beside="new"))
    said = full(Column(OTHER, CHOSEN, cases), never(CHOSEN))
    assert "**Требование A01 изменилось (A04 на него ссылается), а новые кейсы по ним вы сняли как дубль — 2 прежних кейса.**" in said


def _fewer(title, number, **more):
    new = (Case("ТК-7", "Вход по коду"),)
    return prior(title, ARCHIVE, "fewer", number=number, changed=("REQ-3",), was=3, now=1, new=new, beside="new", fewer=(("REQ-3", 3, new),), **more)


_LINE = ("По требованию REQ-3 новых кейсов меньше, чем было: 1 вместо 3. Если какой-то прежний проверяет то, чего нет у новых, оставьте его. "
         "Прежние без одноимённого нового: «Вход» (прежний ТК-1), «Граница» (прежний ТК-2). Новые: «Вход по коду».")


def test_fewer_new_cases_go_to_the_archive_with_one_line_of_their_requirement():
    said = full(Column(OTHER, CHOSEN, (_fewer("Вход", "ТК-1"), _fewer("Граница", "ТК-2"), prior("Уход", number="ТК-3"))), never(CHOSEN))
    assert "**Уберите в архив 3 прежних кейса:**" in said and said.count(_LINE) == 1 and "Проверьте" not in said, said
    assert said.count("«Вход» (прежний ТК-1)") == 1 and said.index("«Уход»") < said.index(_LINE)


def test_beside_the_whole_set_every_earlier_case_is_one_phrase_and_fewer_is_told_after_it():
    said = full(Column(OTHER, WHOLE, (_fewer("Вход", "ТК-1"), _fewer("Граница", "ТК-2"))), never())
    assert "**Уберите в архив все 2 кейса прогона 11111111**, какие есть в Zephyr." in said and _LINE in said and "кроме названных" not in said, said


def test_a_requirement_with_no_case_left_in_the_file_is_not_compared_with_new_ones():
    said = _otherwise("fewer", CHECK, 1, was=1, new=())
    assert "было 1, теперь 0." in said and "По нему в файле нет ни одного кейса: нужен и верен — оставьте; устарел — в архив." in said and "один из новых" not in said


def test_cases_of_one_requirement_and_one_count_make_one_group_whatever_stands_beside_each():
    cases = tuple(prior(title, CHECK, "fewer", number=number, changed=("REQ-3",), was=8, now=6, new=new, beside="new")
                  for title, number, new in (("Вход", "ТК-1", (Case("ТК-7", "Вход по коду"),)), ("Код", "ТК-2", (Case("ТК-7", "Вход по коду"), Case("ТК-8", "Выход")))))
    said = full(Column(OTHER, CHOSEN, cases), never(CHOSEN))
    assert said.count("было 8, теперь 6.") == 1 and "Новые по нему в файле: «Вход по коду», «Выход»." in said, said


def test_after_the_repeats_are_out_their_count_stands_beside_the_advice_to_leave_the_earlier_cases():
    """The package knows no pairs: that a repeat was taken out does not say that all were."""
    said = full(apart(46), never(CHOSEN), doubles=3, total=4)
    assert "Снято как повтор 3 из 4 кейсов; все ли повторы прежнего набора сняты, пакет не проверяет — остались, будут копии." in said
    assert "снято как повтор 3 из 4 кейсов; все ли повторы прежнего набора сняты, пакет не проверяет — остались, будут копии" in chat(apart(46), never(CHOSEN), doubles=3, total=4)
    assert "из 21 кейса;" in full(apart(46), never(CHOSEN), doubles=3, total=21) and "из 21 кейса;" in chat(apart(46), never(CHOSEN), doubles=3, total=21) and "Снято как повтор" not in full(apart(46, WHOLE), never())


def test_the_cases_taken_out_earlier_are_named_before_anything_is_loaded():
    seven = tuple(Case(f"ТК-{n}", f"Кейс {n}") for n in range(1, 8))
    said = full(apart(46, WHOLE)._replace(taken_out=seven, taken_run="c" * 32), never())
    assert "В прогоне cccccccc вы сняли как неверные или лишние 7 кейсов. Те из них, что лежат в Zephyr с тем, за что вы их сняли, уберите в архив до загрузки: «Кейс 1» (прежний ТК-1), " in said
    assert "«Кейс 5» (прежний ТК-5) и ещё 2 — их названия спросите у агента. Этот прогон мог написать их заново: такие не грузите." in said and "Кейс 6" not in said
    assert said.index("уберите в архив до загрузки") < said.index("только оставшиеся") and "снятые вами раньше: 7" in said
    one = full(apart(46, WHOLE)._replace(taken_out=seven[:1]), never())
    assert "В прошлых прогонах вы сняли как неверные или лишние 1 кейс. Если он лежит в Zephyr и в нём то, за что вы его сняли, уберите его в архив до загрузки: «Кейс 1» (прежний ТК-1). Этот прогон мог написать его заново: такой не грузите." in one
    assert "сняли как неверные" not in full(apart(46, WHOLE), never())


def test_the_comparison_names_the_set_it_goes_against_and_asks_which_one_lies_where_there_are_several():
    """A person who loaded an earlier set and skipped the latest one would otherwise lose the new cases: they are repeats of a set Zephyr does not hold."""
    last = {"against": "c" * 32, "against_day": "28.12.2026"}
    one = full(apart(46, WHOLE)._replace(**last), never())
    assert "Сравнение пойдёт с набором прогона cccccccc от 28.12.2026." in one and "другого прогона" not in one
    several = apart(46, WHOLE)._replace(**last, others=True)
    many = full(several, never())
    assert "Если в Zephyr лежат кейсы другого прогона, назовите его агенту: сравнивать надо с тем, что там лежит." in many
    assert "Не знаете, что там лежит, — не сравнивайте: загрузите весь файл `set.zephyr-scale.csv` и уберите повторы в Zephyr." in many
    assert "с набором прогона cccccccc от 28.12.2026; лежит другой — назовите его" in chat(several, never())
    done = full(apart(46)._replace(**last, others=True), never(CHOSEN), doubles=3, total=4)
    assert "остались, будут копии." in done and "Повторы снимали по набору прогона cccccccc от 28.12.2026, если вы не называли агенту другой. Лежат кейсы другого прогона — скажите «верни все кейсы» и назовите его." in done
    assert "Повторы снимали по набору прогона cccccccc от 28.12.2026." in full(apart(46)._replace(**last), never(CHOSEN), doubles=3, total=4)


def test_who_loaded_this_run_without_the_returned_cases_loads_them_alone():
    """After «верни все кейсы»: a comparison with an earlier set would load again what this run's file has brought already."""
    back = Column(SAME, None, restore=(Case("ТК-2", "Вернулся"),), nothing=OWN_FILE)
    said = full(apart(46, WHOLE)._replace(against="c" * 32), never(), back)
    assert "Грузили файл этого прогона без возвращённых кейсов — не сравнивайте: из `set.zephyr-scale.csv` загрузите только те из них, чьей проверки в Zephyr ещё нет (снятые как повтор лежат там прежними кейсами): «Вернулся» (прежний ТК-2)." in said
    assert "Грузили файл этого прогона без" not in full(apart(46, WHOLE), never())


def test_a_requirement_of_the_earlier_set_that_this_set_does_not_name_keeps_the_earlier_cases():
    """«Replace» would archive the only check of it."""
    def said(*labels):
        return full(apart(46, WHOLE)._replace(less=(("unnamed", len(labels)),), unheld=labels), never())
    one = said("A06")
    assert "Прежние кейсы не убирайте: этот прогон покрывает не всё, что прежний набор (в этом наборе нет 1 требования прежнего: A06)." in one and "замените набор" not in one
    assert "нет 7 требований прежнего: A01, A02, A03, A04, A05 и ещё 2)" in said(*(f"A0{n}" for n in range(1, 8)))
