"""The words of «Что делать в Zephyr», the one printer of the advice (``zephyr_fates.Advice``) for the report, the chat and the page (v1.0).

A person finds the row of what they loaded the last time and does its steps: archive, load, check.  The advice says what each earlier case is to become, and these words add nothing to it: an earlier
case is named by its title with the number of its own set, a step with nothing to do is not printed, and «every earlier case» is said only where the whole set is loaded and all of them go."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import PurePosixPath
from typing import Any, NamedTuple

from tools.carry_records import REASONS
from tools.load_advice import COMPARE_WORDS, NOT_CARRIED_WHY, REPLACE_PRICE, about
from tools.names import plural, repeats_taken
from tools.selection_line import DOUBLE
from tools.zephyr_csv import nothing_to_load
from tools.zephyr_fates import (AFTER_EXPORT, ALL_STAY, ARCHIVE, CHECK, DROPPED_BEFORE, DROPPED_HERE, EXPORT_USED, MENDED, NAMESAKE, NEW_DROPPED, NEW_REFUSED, NOT_CARRIED, NOT_KNOWN, NOT_NAMED, NOTHING, NOTHING_NEW, OLD_FILE, OTHER, OUTSIDE, OWN_FILE,
                                REQUIREMENT_GONE, REWORDED, REWRITTEN, SAME, SOURCE, STAYS, UNSURE, FEWER, WRONG, Advice, Case, Column, Load, Prior)

FULL, CHAT, PAGE, DATA = "full", "chat", "page", "data"  # the report, the chat (the answer of ``select`` and the rows of ``zephyr_file.load``), the page, ``report.json``
HEAD = "Что делать в Zephyr"
ARCHIVED = "Кейсы в Zephyr ищите по названию. Не удаляйте, а убирайте в архив: с удалённым пропадёт история запусков."
ONCE = "Файл загружайте один раз: повторная загрузка создаёт дубли."
WHOLE_SET = "Хотите заменить набор целиком — скажите агенту «верни все кейсы», уберите в архив все прежние и загрузите весь файл."
PRICE = f"{REPLACE_PRICE[0].upper()}{REPLACE_PRICE[1:]}; история запусков прежних кейсов уйдёт в архив."
COMPARE = f"«{COMPARE_WORDS}»"
_LESS = {"narrower": lambda _count: "взято меньше документов или разделов",
         "excluded": lambda count: f"исключено {count} {plural(count, 'требование', 'требования', 'требований')}",
         "refused": lambda count: f"ревью не приняло {_cases(count)}" if count else "ревью приняло не все кейсы",
         "unnamed": lambda count: f"в этом наборе нет {count} {plural(count, 'требования', 'требований', 'требований')} прежнего",
         "lost": lambda _count: "прежний набор не прочитался"}
LETTERS = "АБВГ"
STEPS = ("Убрать в архив", "Загрузить", "Проверить")  # the columns of the table, in the order they are done
ORDER = {SOURCE: 0, OTHER: 1, NOTHING: 2, SAME: 3}  # the rows as a person looks for theirs; a run by the export keeps the order of its advice
_NO_PLACE = "Нужен и верен — оставьте; устарел — в архив."
_BY_SIGHT = "Откройте в Zephyr оба: заменённый новым — в архив, тот, что по действующему файлу, оставьте."
_ADDED = {MENDED: "исправлен доработкой", REQUIREMENT_GONE: "его требования в документе больше нет"}


class Block(NamedTuple):
    """What one column says: its title, its cells of the table by step, and its lines, each with its kind (``step``, ``text``, ``head``, ``item``)."""

    title: str
    cells: dict[str, str]
    short: str
    parts: list[tuple[str, str]]


def _cases(count: int, of: str = "") -> str:
    return f"{count} {plural(count, of + 'ий кейс' if of else 'кейс', of + 'их кейса' if of else 'кейса', of + 'их кейсов' if of else 'кейсов')}"


def _names(labels: Sequence[str]) -> str:
    """A list of requirements or their links in a line: three, and how many more."""
    return ", ".join(labels[:3]) + (f" и ещё {len(labels) - 3}" if len(labels) > 3 else "")


def _of_run(column: Column) -> str:
    """The earlier run a comparison goes against, as a person knows it: its number and its day."""
    return f"прогона {column.against[:8]}{f' от {column.against_day}' if column.against_day else ''}"


def _again(labels: Sequence[str]) -> str:
    """The same requirements named a second time under one head: a list is not printed twice."""
    return labels[0] if len(labels) == 1 else "этих требованиях" if labels else ""


def _requirements(labels: Sequence[str]) -> str:
    return f"Требовани{'я' if len(labels) > 1 else 'е'} {_names(labels)}"


def _whole(load: Load | None) -> bool:
    """Whether the file to load is the whole set: only then do all the earlier cases make way for it."""
    return load is not None and load.whole


def _file(load: Load) -> tuple[str, str, str]:
    """The words of the file: in the step, in the cell of the table, in the chat.  It is called by its name: where it lies the report says among its files."""
    name = PurePosixPath(load.file).name
    if load.only and load.whole:  # the whole set, and the file holds what was taken out as wrong too
        return f"**Загрузите** `{name}` — весь набор без неверных, {_cases(load.count)}. Не загружайте эти:", f"весь набор без неверных: {load.count}", f"весь файл без неверных ({load.count})"
    if load.only:
        return f"**Загрузите** из `{name}` только эти {_cases(load.count)}:", f"только {load.count} из файла", f"из файла только {load.count}"
    if load.new_only:
        kind, cell, brief = "новые из вашего выбора" if load.chosen else "только новые", "новые:", f"новые {load.count}"
    else:
        kind, cell = ("ваш выбор", "ваш выбор:") if load.chosen else ("весь набор", "весь файл:") if load.whole else ("файл этого прогона", "файл:")
        brief = f"{cell.rstrip(':')} ({load.count})"
    return f"**Загрузите** `{name}` — {kind}, {_cases(load.count)}.", f"{cell} {load.count}", brief


def _nothing(column: Column, advice: Advice) -> str:
    """Why a column loads nothing."""
    export = advice.export
    if column.nothing == AFTER_EXPORT:
        return "Этот файл не грузите: в Zephyr уже лежат ваши кейсы с Key. Сделайте свежую выгрузку из Zephyr и повторите прогон по ней."
    if column.nothing == EXPORT_USED and export is not None and export.keyless:
        return "Не грузите: в файле не было ни одного Key, и лягут копии. Сделайте выгрузку из Zephyr и повторите прогон по ней."
    if column.nothing == EXPORT_USED:
        return "Не грузите: новые кейсы задвоятся. Сделайте свежую выгрузку из Zephyr и повторите прогон по ней."
    if column.nothing == ALL_STAY and export is not None:
        return nothing_to_load(export.stayed)
    return {NOTHING_NEW: "Загружать нечего: новых кейсов нет.", OWN_FILE: "Ничего не грузите: этот файл уже загружен."}.get(column.nothing or "", "Ничего не грузите.")


def _title(column: Column, advice: Advice) -> tuple[str, str]:
    """``(the row of the table, the row of the chat)``."""
    export = advice.export
    if export is not None and column.loaded in (NOTHING, OTHER):
        if export.keyless:
            said = "Кейсов из вашего файла в Zephyr ещё нет" if column.loaded == NOTHING else "Кейсы из вашего файла уже в Zephyr"
        else:
            said = "После этой выгрузки ничего не грузили" if column.loaded == NOTHING else "После этой выгрузки уже что-то грузили"
        return said, said[0].lower() + said[1:]
    returned = any(other.restore for other in advice.columns if other.loaded == SAME)  # a case is in the set again: who loaded the file without it is not who loaded this one
    if column.loaded == NOTHING:
        return "Ничего не грузили", "ничего не грузили"
    if column.loaded == SOURCE:
        run = str(column.run_id or "")[:8]
        return f"По прогону {run}{f' от {column.day}' if column.day else ''} (весь файл или только новые)", f"по прогону {run}"
    if column.loaded == OTHER:
        if any(other.loaded == SOURCE for other in advice.columns):
            if returned:
                return "Грузили без возвращённых кейсов, по другому прогону или не помните", "грузили без возвращённых, по другому или не помните"
            return "По другому прогону или не помните", "по другому или не помните"
        if returned:
            return "Грузили без возвращённых кейсов, прошлые прогоны или не помните", "грузили без возвращённых или прошлые кейсы"
        return "Кейсы прошлых прогонов или не помните", "грузили прошлые кейсы"
    if returned:
        return "Файл этого прогона вместе с возвращёнными, а потом меняли выбор", "этот файл уже грузили вместе с ними, потом меняли выбор"
    done = "сняли кейсы" if any(case.why == DROPPED_HERE for case in column.cases) else "меняли выбор"
    return f"Файл этого прогона, а потом {done}", f"этот файл уже грузили, потом {done}"


class _Printer:
    def __init__(self, advice: Advice, escape: Callable[[str], str]) -> None:
        self.advice, self.escape = advice, escape
        self.before = len({case.case.title for column in advice.columns for case in column.cases if case.why == DROPPED_BEFORE})

    def titled(self, case: Case) -> str:
        number = f" (прежний {case.number})" if case.number else ""
        return f"«{self.escape(case.title)}»{number}"

    def named(self, case: Prior, more: str = "") -> str:
        return f"{self.titled(case.case)}{more}"

    def spared(self) -> tuple[str, str]:
        """What «all» must not take while the question is open, for the cell and for the step: the file asked about may hold cases of the very same titles, and on «no» they stay."""
        if self.advice.question is None:
            return "", ""
        names = self.advice.question.files
        files, many = ", ".join(f"`{self.escape(name)}`" for name in names), len(names) > 1
        return f" (при ответе «нет» — кроме кейсов {'файлов' if many else 'файла'} из вопроса)", f" При ответе «нет» на вопрос выше кейсы {'файлов' if many else 'файла'} {files} не трогайте, даже названные так же."

    def block(self, column: Column) -> Block:
        asked = [case for case in column.cases if case.asked]
        cases = [case for case in column.cases if not case.asked]
        archive = [case for case in cases if case.fate == ARCHIVE]
        check = [case for case in cases if case.fate == CHECK]
        copies = [case for case in cases if case.fate == STAYS and case.why == DROPPED_HERE and case.said == DOUBLE]
        steps: list[tuple[str, list[tuple[str, str]]]] = []  # the head of a numbered step and what stands under it
        cells, short = {}, []
        advice = self.advice
        apart = column.unpaired and not advice.doubles  # nothing carried and no repeat taken out
        unnamed = advice.lost and column.loaded == OTHER and column.load is not None and not column.unpaired  # a set that does not read: its cases have no names here
        if unnamed and column.load.whole:
            but, kept = self.spared()
            cell = f"все прежние {about(advice.documents)}{but}"
            steps.append((f"**Уберите в архив все кейсы Камертона {about(advice.documents)}**, какие есть в Zephyr: набор одного из прошлых прогонов не прочитался, по названиям его кейсы пакет не назовёт.{kept}", []))
            cells[STEPS[0]] = cell
            short.append(f"убрать в архив {cell}")
        elif archive:
            head, lines, cell = self.archive(column, cases, archive)
            steps.append((head, lines))
            cells[STEPS[0]] = cell
            short.append(f"убрать в архив {cell if cell.startswith('все') else len(archive)}")
        if copies:
            steps.append(("**Вы сняли повторы** — уберите в архив только лишнюю копию, одну оставьте:", [("item", self.named(case)) for case in copies]))
            cells[STEPS[0]] = ", ".join([*([cells[STEPS[0]]] if STEPS[0] in cells else []), f"лишние копии: {len(copies)}"])
            short.append(f"убрать в архив лишние копии: {len(copies)}")
        doubled = column.loaded == NOTHING and column.load is not None and advice.export is None and advice.doubles > 0
        parts: list[tuple[str, str]] = []
        if column.taken_out:  # nothing was carried, and what a person took out of an earlier set the record of its choice still tells
            found, many = len(column.taken_out), len(column.taken_out) > 1
            named = ", ".join(self.titled(case) for case in column.taken_out[:5]) + (f" и ещё {found - 5} — их названия спросите у агента" if found > 5 else "")
            where = f"В прогоне {column.taken_run[:8]}" if column.taken_run else "В прошлых прогонах"
            there = ("Те из них, что лежат в Zephyr с тем, за что вы их сняли, уберите в архив" if many  # by the title alone it may be another case: a later run writes it anew
                     else "Если он лежит в Zephyr и в нём то, за что вы его сняли, уберите его в архив")
            again = "их заново: такие" if many else "его заново: такой"  # nothing was carried, so the new file may bring the very content a person took out
            parts.append(("text", f"{where} вы сняли как неверные или лишние {_cases(found)}. {there} до загрузки: {named}. Этот прогон мог написать {again} не грузите."))
            cells[STEPS[0]] = f"снятые вами раньше: {found}"
            short.append(f"убрать в архив снятые вами раньше, где в Zephyr лежит то самое: {found}; написанные прогоном заново такие же не грузить")
        if doubled and advice.doubles * 2 > advice.total:  # taken for doubles of the earlier cases: they lie nowhere else
            steps += [("Скажите агенту «верни все кейсы»: снятые как повторы больше нигде не лежат.", []), (f"**Загрузите** весь набор — {_cases(advice.total)}: после возврата агент назовёт файл.", [])]
            cells[STEPS[1]] = f"весь набор: {advice.total}"
            short.append(f"сначала скажите «верни все кейсы», потом загрузить весь набор ({advice.total})")
        elif apart and column.new_only:  # the run was made against the earlier set: nothing is loaded before its repeats are out
            steps.append(("Повторы прежнего набора ещё не сняты — до снятия ничего не грузите; после снятия грузите только файл выбора.", []))
            cells[STEPS[1]] = "после снятия повторов — файл выбора"
            short.append("повторы прежнего набора ещё не сняты: до снятия ничего не грузить, после — только файл выбора")
        elif apart:  # keeping the earlier cases is advised; the replacement is the second way, where this run covers no less than they do
            unheld, unrecognised = (", ".join(labels[:5]) + (f" и ещё {len(labels) - 5}" if len(labels) > 5 else "") for labels in (column.unheld, column.unrecognised))
            why = "; ".join(_LESS[name](count) + (f": {self.escape(unheld)}" if name == "unnamed" else "") for name, count in column.less if name != "unknown")
            unknown = next((count for name, count in column.less if name == "unknown"), 0)  # not a word of absence: this set may name them in other words
            named = f": {self.escape(unrecognised)}" if unrecognised else ""
            said = (f"{unknown} {plural(unknown, 'требование', 'требования', 'требований')} прежнего набора пакет в этом наборе не узнал{named} — "
                    f"{plural(unknown, 'его', 'их', 'их')} могли записать другими словами.") if unknown else ""
            if why:
                parts.append(("text", f"Прежние кейсы не убирайте: этот прогон покрывает не всё, что прежний набор ({why}).{f' И ещё {said}' if said else ''}"))
            elif said:
                parts.append(("text", f"Прежние кейсы не убирайте: {said}"))
            lead = "Чтобы не было повторов," if column.less else "Советуем сохранить прежние и добавить только новое:"
            steps.append((f"{lead} скажите агенту {COMPARE} и **Загрузите** только оставшиеся.", []))
            name = PurePosixPath(column.load.file).name
            if column.against:  # the repeats of a set Zephyr does not hold would take the new cases with them
                said = f"Сравнение пойдёт с набором {_of_run(column)}."
                if column.others:
                    said += (" Если в Zephyr лежат кейсы другого прогона, назовите его агенту: сравнивать надо с тем, что там лежит. "
                             f"Не знаете, что там лежит, — не сравнивайте: загрузите весь файл `{name}` и уберите повторы в Zephyr.")
                steps[-1][1].append(("text", said))
            if back := [case for other in advice.columns if other.loaded == SAME for case in other.restore]:  # this run's file was loaded already, without them
                named = ", ".join(self.titled(case) for case in back[:5]) + (f" и ещё {len(back) - 5} — все они названы в строке этого прогона" if len(back) > 5 else "")
                steps[-1][1].append(("text", f"Грузили файл этого прогона без возвращённых кейсов — не сравнивайте: из `{name}` загрузите только те из них, чьей проверки в Zephyr ещё нет (снятые как повтор лежат там прежними кейсами): {named}."))
            if any(name == "lost" for name, _count in column.less):
                steps[-1][1].append(("text", f"Сравнить не с чем — загрузите весь файл `{name}`: повтор лучше требования без проверки."))
            cells[STEPS[1]] = "только новые после сравнения"
            which = f" (с набором {_of_run(column)}{'; лежит другой — назовите его' if column.others else ''})" if column.against else ""
            kept = "; ".join(part for part in (f"покрыто не всё: {why}" if why else "", f"не узнано требований прежнего набора: {unknown}" if unknown else "") if part)
            short.append(f"{f'прежние не убирать ({kept})' if kept else 'сохранить прежние'}: {COMPARE}{which} и загрузить только оставшиеся")
        else:
            head, lines, cells[STEPS[1]], brief = self.load(column)
            steps.append((head, lines))
            if doubled and len(advice.columns) > 1:  # a few: of what they are doubles the person alone knows
                parts.append(("text", "Если сняли повторы прежних кейсов, сначала скажите агенту «верни все кейсы» и грузите весь набор: эти кейсы больше нигде не лежат."))
                brief += " (если снимали повторы прежних — сначала «верни все кейсы»)"
            short.append(brief)
        if check:
            steps.append((f"**Проверьте {_cases(len(check), 'прежн')}.**", self.check(check)))
            cells[STEPS[2]] = _cases(len(check))
            short.append(f"проверить {len(check)}")
        for number, (head, lines) in enumerate(steps, 1):
            parts.append(("step", f"{number}. {head}" if len(steps) > 1 else head))
            parts += lines
        parts += self.rest(column, cases, archive, check, copies)
        if column.turned:  # nothing was carried: which earlier case is out of date is not known, the requirements that changed are
            many, named = len(column.turned) > 1, ", ".join(self.escape(label) for label in column.turned)  # all of them: the rest of the cases is found by the numbers
            known = ", ".join(self.titled(case) for case in column.turned_cases[:5])
            if len(column.turned_cases) > 5:
                known += f" и ещё {len(column.turned_cases) - 5} — все на странице приёмки прогона, кейсы которого вы грузили"
            them = "ним" if many else "нему"
            parts.append(("text", f"Документ меняли после прогона {column.turned_after[:8]}: требовани{'я' if many else 'е'} {named} изменил{'ись' if many else 'ось'}, "
                                  f"кейсы по {them} могли устареть. " + (f"Прежние кейсы по {them}: {known}. " if known else "")
                                  + "Проверьте их или выгрузите кейсы из Zephyr и идите путём «обнови кейсы из выгрузки»: он перепишет их под прежними ключами."))
            short.append(f"по изменённым требованиям ({len(column.turned)}) кейсы могли устареть")
        if unnamed and not column.load.whole:
            parts.append(("text", "Набор одного из прошлых прогонов не прочитался, его кейсы пакет не назовёт: проверьте прежние кейсы по этому документу сами."))
        if column.restore:
            short.append(f"вернуть из архива, если убирали: {len(column.restore)}")
        if apart and not column.less and not column.new_only:
            kept = self.spared()[1]
            name = PurePosixPath(column.load.file).name
            parts.append(("text", f"Или замените набор: уберите в архив все прежние кейсы {about(advice.documents)}, какие есть в Zephyr, и загрузите `{name}` — {_cases(column.load.count)}. {PRICE}{kept}"))
            short.append(f"или заменить набор: все прежние в архив, загрузить весь файл ({column.load.count}) — проверки прежнего набора, которых нет в новом, пропадут")
        elif column.unpaired and not apart:
            short.append(f"прежние не трогать ({repeats_taken(advice.doubles, advice.total)})")
        if _offers_whole(column, advice.doubles):
            short.append("или заменить набор целиком («верни все кейсы»)")
        if asked:
            parts.append(("step", "Если да:"))
            for fate, words in ((ARCHIVE, "Уберите в архив и эти:"), (CHECK, "Проверьте и эти:")):
                if of := [case for case in asked if case.fate == fate]:
                    parts += [("text", words), *(("item", self.named(case)) for case in of), *(self.fewer(of) if fate == ARCHIVE else ())]
        return Block(_title(column, self.advice)[0], cells, ", ".join(short), parts)

    def archive(self, column: Column, cases: Sequence[Prior], archive: Sequence[Prior]) -> tuple[str, list[tuple[str, str]], str]:
        runs = list(dict.fromkeys(case.run_id[:8] for case in archive))
        if len(archive) == len(cases) and _whole(column.load) and len(cases) > 1:  # «all» goes with the whole set alone
            but, kept = self.spared()
            if len(runs) == 1:
                every = f"все {_cases(len(archive))} прогона {runs[0]}"
                return f"**Уберите в архив {every}**, какие есть в Zephyr.{kept}", self.fewer(archive), every + but
            every = f"все прежние {about(self.advice.documents)}"
            head = f"**Уберите в архив все кейсы Камертона {about(self.advice.documents)}** — из прогонов {', '.join(runs[:-1])} и {runs[-1]}, какие из них есть в Zephyr.{kept}"
            return head, self.fewer(archive), every + but
        lines = []
        for case in (case for case in archive if case.why != REWORDED and not (case.why == REWRITTEN and case.new) and not case.fewer):  # those are named in their own line
            why = (f"вы сняли его как «{case.said}»" if case.said else "вы сняли без причины") if case.why == DROPPED_HERE else _ADDED.get(case.why, "")
            if case.why == MENDED and case.new:
                why += f", в файле новый «{self.escape(case.new[0].title)}»"
            lines.append(("item", self.named(case, f" — {why}" if why else "")))
        instead: dict[tuple[str, ...], list[Prior]] = {}
        for case in (case for case in archive if case.why == REWRITTEN and case.new):
            instead.setdefault(tuple(dict.fromkeys(found.title for found in case.new)), []).append(case)
        for titles, cases_of in instead.items():
            lines.append(("text", f"Вместо {'него' if len(cases_of) == 1 else 'них'} в файле: {self.listed(titles)}."))
            lines += [("item", self.named(case)) for case in cases_of]
        anew: dict[tuple[str, ...], list[Prior]] = {}
        for case in (case for case in archive if case.why == REWORDED):
            anew.setdefault(case.changed, []).append(case)
        for changed, cases_of in anew.items():
            many, one = len(changed) > 1, len(cases_of) == 1
            titles = list(dict.fromkeys(found.title for case in cases_of for found in case.new))
            written = "кейс по {} написан" if len(titles) == 1 else "кейсы по {} написаны"
            lines.append(("text", f"{_requirements(changed)} в документе не {'менялись' if many else 'менялось'}, но {written.format('ним' if many else 'нему')} заново. "
                                  f"{'Прежний — в архив, вместо него' if one else 'Прежние — в архив, вместо них'} в файле: {self.listed(titles)}."))
            lines += [("item", self.named(case)) for case in cases_of]
        return f"**Уберите в архив {_cases(len(archive), 'прежн')}:**", [*lines, *self.fewer(archive)], _cases(len(archive))

    def fewer(self, archive: Sequence[Prior]) -> list[tuple[str, str]]:
        """One line for each requirement the file holds fewer cases of: its earlier cases go like the rest, and the person may keep the one that checks what no new one does."""
        told: dict[tuple[str, int, tuple[Case, ...]], list[Prior]] = {}
        for case in archive:
            for counts in case.fewer:
                told.setdefault(counts, []).append(case)
        lines = []
        for (label, was, new), cases in told.items():
            anew = f"Новые: {self.listed([found.title for found in new])}." if new else "Новых по нему в файле нет."
            lines.append(("text", f"По требованию {label} новых кейсов меньше, чем было: {len(new)} вместо {was}. Если какой-то прежний проверяет то, чего нет у новых, оставьте его. "
                                  f"Прежние без одноимённого нового: {', '.join(self.named(case) for case in cases)}. {anew}"))
        return lines

    def load(self, column: Column) -> tuple[str, list[tuple[str, str]], str, str]:
        if column.load is None:
            said = _nothing(column, self.advice)
            brief = "ничего не грузить" if column.nothing == OWN_FILE else said[0].lower() + said[1:].rstrip(".")
            return said, [], "ничего: новых кейсов нет" if column.nothing == NOTHING_NEW else "не грузить", brief
        head, cell, brief = _file(column.load)
        named = column.load.only
        if named and column.load.whole:
            named = tuple(dict.fromkeys(case.case for case in column.cases if case.why == DROPPED_HERE and case.said == WRONG))
        lines = [("item", f"«{self.escape(case.title)}»") for case in named]
        export = self.advice.export
        before = self.before if _whole(column.load) and export is None else 0  # taken out before and in the whole file again
        if export is not None:
            lines.append(("text", "Все они создадутся как новые." if export.keyless else "Кейсы с Key обновятся" + (f", без Key ({export.without_key}) — новые." if export.without_key else ".")))
        if before:
            lines.append(("text", f"Среди них {before}, которые вы снимали в прошлом прогоне; не нужны — скажите агенту снять."))
        taken = f" — среди них {before} снятых вами раньше, не нужные скажите снять" if before else ""
        return head, lines, cell, f"загрузить {brief}{taken}"

    def listed(self, titles: Sequence[str]) -> str:
        return ", ".join(f"«{self.escape(title)}»" for title in titles)

    def beside(self, cases: Sequence[Prior], changed: str) -> tuple[tuple[str, str], list[tuple[str, str]]]:
        """``(what to look at, the cases of the file by the requirement)`` under «check» where the file holds them: a word to keep the case without looking would leave its copy.
        *changed* — the requirements that changed, «» where none did."""
        kept = any(case.beside == "kept" for case in cases)
        one, them = ("один из кейсов файла по нему", "у них") if kept else ("один из новых в файле", "у новых")
        also = f", или то, что в {changed} изменилось" if changed else ""
        text = ("text", f"Проверяет то же, что {one}{also or ''}, — в архив; проверяет то, чего {them} нет, — оставьте.")
        titles = list(dict.fromkeys(found.title for case in cases for found in case.new))
        return text, [("text", f"{'По нему' if kept else 'Новые по нему'} в файле: {self.listed(titles)}.")] if titles else []

    def otherwise(self, why: str, changed: tuple[str, ...], cases: Sequence[Prior]) -> list[tuple[str, str]]:
        """Cases of requirements the document did not change, or may not have, that the person compares: fewer are in the file (FEWER), or the package does not know (UNSURE)."""
        many = len(changed) > 1
        if why == FEWER:
            head = (f"{_requirements(changed)} в документе не {'менялись' if many else 'менялось'}, но кейсов по {'ним' if many else 'нему'} стало меньше: "
                    f"было {cases[0].was}, теперь {cases[0].now}.")
        else:
            head = f"{_requirements(changed)} {'записаны' if many else 'записано'} иначе, чем в прошлом прогоне, — {_cases(len(cases))}."
        text, new = self.beside(cases, "")
        if not any(case.new for case in cases):
            text = ("text", f"По {'ним' if many else 'нему'} в файле нет ни одного кейса: {_NO_PLACE[0].lower()}{_NO_PLACE[1:]}")
        return [("head", head), text, *new, *(("item", self.named(case)) for case in cases)]

    def doubled(self, changed: Sequence[str], links: Sequence[tuple[str, str]], cases: Sequence[Prior]) -> list[tuple[str, str]]:
        """The new cases were taken out as doubles: each earlier one is read only against the new ones left in the file by its requirements, so they are listed by those.  *changed*,
        *links* — the requirements of the earlier cases that changed, and ``(own, changed one it refers to)``."""
        of = tuple(dict.fromkeys([*changed, *(cited for _own, cited in links)]))
        if of:
            owners = tuple(dict.fromkeys(own for own, _cited in links if own not in of))
            one = len(of) == 1
            linked = f" ({_names(owners)} на {'него' if one else 'них'} ссыла{'ется' if len(owners) == 1 else 'ются'})" if owners else ""
            head = (f"Требовани{'е' if one else 'я'} {_names(of)} изменил{'ось' if one else 'ись'}{linked}, а новые кейсы по {'нему' if one and not owners else 'ним'} "
                    f"вы сняли как дубль — {_cases(len(cases), 'прежн')}.")
            text = (f"Прежний кейс уберите в архив, если он проверяет то, что в {_again(of)} изменилось, или если его повторяет один из новых, оставленных в файле. "
                    f"Остальные оставьте.")
        else:
            stays = "остаётся" if len(cases) % 10 == 1 and len(cases) % 100 != 11 else "остаются"
            head = f"Новые кейсы по этим требованиям вы сняли как дубль — {_cases(len(cases), 'прежн')} {stays}."
            text = "Уберите в архив только тот прежний, который повторяет новый из файла."
        lines = [("head", head), ("text", text)]
        left: dict[tuple[str, ...], list[Prior]] = {}
        for case in cases:
            left.setdefault(tuple(dict.fromkeys(found.title for found in case.new)), []).append(case)
        for titles, beside in left.items():
            lines.append(("text", f"Оставлен{'ы' if len(titles) > 1 else ''} в файле: {self.listed(titles)} — прежние по тем же требованиям:"))
            lines += [("item", self.named(case)) for case in beside]
        return lines

    def check(self, check: Sequence[Prior]) -> list[tuple[str, str]]:
        groups: dict[tuple[object, ...], list[Prior]] = {}
        for case in check:  # new cases taken out for one reason are one act of the person, whatever requirements they stand on
            key = (case.why, case.said if case.beside is None else case.said == DOUBLE, case.beside is not None, case.beside is not None and bool(case.changed or case.by_link)) if case.why == NEW_DROPPED else (case.why, case.changed, case.by_link, case.was, case.now, case.beside is not None)
            groups.setdefault(key, []).append(case)
        told = []
        for cases in groups.values():
            changed = tuple(dict.fromkeys(name for case in cases for name in case.changed))
            told.append((changed, tuple(dict.fromkeys(link for case in cases for link in case.by_link)), cases[0].why, cases))
        lines: list[tuple[str, str]] = []
        for changed, links, why, cases in sorted(told, key=lambda group: not group[0] and bool(group[1])):  # changed by a link alone: fewer of them are out of date, they stand last
            if why in (FEWER, UNSURE):
                lines += self.otherwise(why, changed, cases)
                continue
            beside = why == REWRITTEN or any(case.beside for case in cases)
            said = [f"Изменил{'ось требование' if len(changed) == 1 else 'ись требования'} {_names(changed)}"] if changed else []
            said += [f"{own} ссылается на {cited}, а оно изменилось" for own, cited in links[:3]] + ([f"И таких ссылок ещё {len(links) - 3}"] if len(links) > 3 else [])
            gone = {NEW_DROPPED: ("Часть новых кейсов по требованию вы сняли", "Новый кейс на это место вы сняли: замены в файле нет"),
                    NEW_REFUSED: ("Часть новых кейсов по требованию ревью не приняло", "Ревью не приняло новый кейс на это место: замены в файле нет")}
            said += [gone[why][0 if beside else 1]] if why in gone else {DROPPED_HERE: ["Вы сняли без причины"], NOT_CARRIED: ["Не перенесён и не написан заново"],
                     NAMESAKE: ["Такое же название есть в наборе по другому файлу"], NOT_NAMED: ["Требования нет в этом наборе"],
                     NOT_KNOWN: [f"В этом наборе пакет {'их' if len(changed) > 1 else 'его'} не узнал" if changed else "Требование в этом наборе пакет не узнал"]}.get(why) or ([] if changed or links else ["По требованию написаны новые кейсы"])
            names = tuple(dict.fromkeys([*changed, *(cited for _own, cited in links)]))  # what a case is to be read against; the head has named them
            of = _again(names)
            double = why == NEW_DROPPED and cases[0].said == DOUBLE
            if double and beside:
                lines += self.doubled(changed, links, cases)
                continue
            if double:  # the person said the earlier case will do: what stays comes first
                lines.append(("head", f"Новые вы сняли как повтор — {_cases(len(cases))}."))
                lines.append(("text", f"Прежние оставьте; в архив только те, где осталось то, что в {_names(names)} изменилось." if of else "Прежние оставьте."))
                lines += [("item", self.named(case)) for case in cases]
                continue
            lines.append(("head", f"{'. '.join(said)} — {_cases(len(cases))}."))
            if why == NOT_NAMED and changed and all(case.bare for case in cases):
                lines.append(("text", f"Нового кейса по {'нему' if len(changed) == 1 else 'ним'} в файле нет."))
            if beside:
                text, new = self.beside(cases, of)
                lines += [text, *new]
            elif why == NOT_KNOWN:  # the file may hold these checks under the record of another requirement: a word to keep the case unread would leave its copy
                also = f", или то, что в {of} изменилось" if of else ""
                lines.append(("text", f"Проверяет то же, что один из кейсов файла{also}, — в архив; проверяет то, чего у них нет, — оставьте."))
            else:
                lines.append(("text", _BY_SIGHT if why == NAMESAKE else "Сняли как повтор — оставьте; как неверный или лишний — в архив." if why == DROPPED_HERE else
                              f"Проверяет то, что в {of} изменилось, — в архив; остальное оставьте." if of else _NO_PLACE))
            lines += [("item", self.named(case)) for case in cases]
        return lines

    def rest(self, column: Column, cases: Sequence[Prior], archive: Sequence[Prior], check: Sequence[Prior], copies: Sequence[Prior]) -> list[tuple[str, str]]:
        """What is left alone, what to bring back, and the second way beside a file that is not the whole set."""
        lines: list[tuple[str, str]] = []
        stays = sum(case.fate == STAYS for case in cases) - len(copies)
        if stays:
            rest = ("Остальной " if stays % 10 == 1 and stays % 100 != 11 else "Остальные ") if archive or check or copies else ""
            lines.append(("text", f"{rest}{_cases(stays, 'прежн')} не трогайте."))
        if column.unpaired and self.advice.doubles:  # the person said the earlier ones will do
            lines.append(("text", f"{_cases(column.there, 'прежн')} не трогайте." if column.there else "Прежние кейсы не трогайте."))
            said = repeats_taken(self.advice.doubles, self.advice.total)
            lines.append(("text", f"{said[0].upper()}{said[1:]}."))
            if column.against:
                lines.append(("text", f"Повторы снимали по набору {_of_run(column)}" + (", если вы не называли агенту другой. Лежат кейсы другого прогона — скажите «верни все кейсы» и назовите его."
                                      if column.others else ".")))
        if outside := sum(case.fate == OUTSIDE for case in cases):
            lines.append(("text", f"{_cases(outside, 'прежн')} вне охвата этого прогона не трогайте."))
        if column.restore:
            lines += [("text", "Верните из архива Zephyr, если убирали их туда:"), *(("item", f"«{self.escape(case.title)}»") for case in column.restore)]
        return lines


def _second_way(advice: Advice) -> list[str]:
    """The whole set instead of the checks, under the table: said where a column offers it."""
    offered = [column for column in advice.columns if _offers_whole(column, advice.doubles)]
    return [f"{WHOLE_SET} {PRICE}" if any(column.unpaired for column in offered) else WHOLE_SET] if offered else []


def _offers_whole(column: Column, doubles: int) -> bool:
    """Whether the file is not the whole set and earlier cases are left to the person; of an unpaired column — where the repeats were taken out and the earlier cases stay."""
    if column.unpaired:
        return doubles > 0 and column.load is not None and not column.less and not column.new_only
    return column.loaded == OTHER and column.load is not None and column.load.chosen and any(case.fate in (CHECK, STAYS) and not case.asked for case in column.cases)


def _question(advice: Advice, escape: Callable[[str], str]) -> list[str]:
    if advice.question is None:
        return []
    names = advice.question.files
    files = ", ".join(f"`{escape(name)}`" for name in names)
    if len(names) > 1:
        asked, no = f"По файлам {files} в проекте есть наборы. Это прежние версии этого документа, и они больше не действуют?", "они действуют вместе с новой — не убирайте в архив ни одного их кейса"
    else:
        opening = f"Файл {files} ещё лежит в проекте" if advice.question.code == OLD_FILE else f"По файлу {files} в проекте есть набор"  # a renamed document may be gone
        asked, no = f"{opening}. Это прежняя версия этого документа, и она больше не действует?", "она действует вместе с новой — не убирайте в архив ни одного её кейса"
    apart = any(case.asked for column in advice.columns for case in column.cases)  # none where every one of them bears a title of a newer set
    return [f"**Сначала ответьте:** {asked} Да — делайте всё по своей строке{', вместе с тем, что под «Если да»' if apart else ''}. Нет, или {no}, что бы ни говорила ваша строка."]


def _above(advice: Advice, escape: Callable[[str], str]) -> list[str]:
    said = []
    if advice.not_carried is not None:
        run, reason = advice.not_carried
        reason = reason.partition('; fix: ')[0].rstrip('.')
        if reason == REASONS["OTHER_MODULE"].format(module="."):  # «.» is the root of the project: the words the scan asks with
            reason = NOT_CARRIED_WHY["OTHER_MODULE"]
        said.append(f"Из {f'прогона {run[:8]}' if run else 'прошлых прогонов'} ничего не перенесено, все кейсы написаны заново: {escape(reason)}.")
    if len(advice.columns) > 1:
        said.append(f"Пакет не видит ваш Zephyr. Найдите свою строку — что вы грузили {about(advice.documents)} в прошлый раз — и сделайте только её шаги.")
    return [*said, *_question(advice, escape)]


def _below(blocks: Sequence[Block]) -> str:
    said = [ARCHIVED] if any(STEPS[0] in block.cells or STEPS[2] in block.cells for block in blocks) else []
    return " ".join([*said, *([ONCE] if any(kind == "step" and "**Загрузите**" in text for block in blocks for kind, text in block.parts) else [])])


def _markdown(advice: Advice, blocks: Sequence[Block], escape: Callable[[str], str]) -> list[str]:
    lines = [f"## {HEAD}", ""]
    for said in _above(advice, escape):
        lines += [said, ""]
    if len(blocks) > 1:
        steps = [step for step in STEPS if any(step in block.cells for block in blocks)]
        lines.append("| Что вы грузили в прошлый раз | " + " | ".join(f"{number}. {step}" for number, step in enumerate(steps, 1)) + " |")
        lines.append("|---" * (len(steps) + 1) + "|")
        lines += [f"| {LETTERS[place]}. {block.title} | " + " | ".join(block.cells.get(step, "—") for step in steps) + " |" for place, block in enumerate(blocks)]
        lines.append("")
    for said in _second_way(advice):
        lines += [said, ""]
    if below := _below(blocks):
        lines += [below, ""]
    for place, block in enumerate(blocks):
        if len(blocks) > 1:
            lines += [f"### {LETTERS[place]}. {block.title}", ""]
        previous = ""
        for kind, text in block.parts:
            if previous and not previous == kind == "item":
                lines.append("")
            lines.append(f"- {text}" if kind == "item" else f"**{text}**" if kind == "head" else text)
            previous = kind
        lines.append("")
    return lines


def _talk(advice: Advice, blocks: Sequence[Block]) -> list[str]:
    plain = str
    if len(blocks) == 1:
        lines = [f"{HEAD}: {blocks[0].short}."]
    else:
        lines = [f"{HEAD} — по тому, что вы грузили {about(advice.documents)} в прошлый раз:"]
        rows = [f"- {_title(column, advice)[1]}: {block.short}" for column, block in zip(advice.columns, blocks)]
        lines += [*(f"{row};" for row in rows[:-1]), f"{rows[-1]}."]
    lines += [text.replace("**", "").replace("`", "") for text in _question(advice, plain)]
    named = any(kind in ("item", "head") for block in blocks for kind, _text in block.parts)
    if named or any(column.load for column in advice.columns):  # the chat counts: the names of the cases and of the files are in the report
        order = "Сначала архив, потом загрузка. " if any(STEPS[0] in block.cells for block in blocks) else ""
        lines.append(f"{order}{'Названия кейсов и что проверить' if named else 'Какой файл грузить'} — в отчёте, раздел «{HEAD}».")
    return lines


def _data(advice: Advice) -> dict[str, Any]:
    """The advice for a program: the fates, the reasons and the counts as they are, and every case by its number — no title is in it."""

    def numbers(cases: Sequence[Case]) -> list[str]:
        return [case.number for case in cases]

    def load(found: Load | None) -> dict[str, Any] | None:
        return None if found is None else {**found._asdict(), "only": numbers(found.only)}

    def prior(found: Prior) -> dict[str, Any]:
        told = {key: value for key, value in found._asdict().items() if key != "case"}
        return {**told, "number": found.case.number, "new": numbers(found.new), "changed": list(found.changed), "by_link": [list(pair) for pair in found.by_link]}

    return {"columns": [{**column._asdict(), "load": load(column.load), "cases": [prior(case) for case in column.cases], "restore": numbers(column.restore), "turned_cases": numbers(column.turned_cases), "taken_out": numbers(column.taken_out)} for column in advice.columns],
            "documents": list(advice.documents), "question": advice.question and {"code": advice.question.code, "files": list(advice.question.files)},
            "export": advice.export and advice.export._asdict(), "not_carried": advice.not_carried and advice.not_carried._asdict(), "doubles": advice.doubles, "total": advice.total, "lost": advice.lost}


def render(advice: Advice, view: str, escape: Callable[[str], str] = str) -> Any:
    """The advice as lines of the report (``FULL``, titles through *escape*) or of the chat (``CHAT``), as what the page lays out (``PAGE``: the same lines without the markup of Markdown) or as the
    data of ``report.json`` (``DATA``)."""
    if view == DATA:
        return _data(advice)
    if not advice.columns:
        return {} if view == PAGE else []
    if advice.export is None:
        advice = advice._replace(columns=tuple(sorted(advice.columns, key=lambda column: ORDER[column.loaded])))
    printer = _Printer(advice, escape if view == FULL else str)
    blocks = [printer.block(column) for column in advice.columns]
    if view == CHAT:
        return _talk(advice, blocks)
    if view == FULL:
        return _markdown(advice, blocks, escape)

    def plain(text: str) -> str:
        return text.replace("**", "").replace("`", "")

    return {"head": HEAD, "above": [plain(text) for text in _above(advice, str)], "second": _second_way(advice), "below": _below(blocks),
            "rows": [{"title": f"{LETTERS[place]}. {block.title}" if len(blocks) > 1 else block.title, "summary": block.short, "parts": [[kind, plain(text)] for kind, text in block.parts]}
                     for place, block in enumerate(blocks)]}
