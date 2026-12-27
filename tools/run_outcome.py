"""What a run came to, in words for a person: one place says it for ``status``, ``finish``'s report, the first lines of the report and the page of the acceptance.

Here: the state of a run, the words of its tests, why it is not accepted and what to do next.  Not here: the facts (``run_report.build_report`` and ``run_facts`` read them; the functions below take
the report as a dict and read no file), the words about the file to load into Zephyr (``run_facts.human_summary``, ``zephyr_template``)."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from tools.fixes import SECOND_PASS, WINDOW_CLOSED_WHY
from tools.names import PROFILE_CASES_ONLY, VERDICT_ACCEPTED, plural

DONE = "Готово, отчёт: {path}."  # the one thing left after ``report`` of a run whose whole set is accepted, and of a check
CLOSED = "{said}. Отчёт: {path}."  # of any other closed run: what it came to, first
INVALID = ": запись о его закрытии не сходится, начните новый прогон"  # after «Прогон не принят»
FELL = " из-за упавших автотестов; на принятые кейсы это не влияет"  # the same place: the set is accepted and the tests fell
CHANGED = ": файлы проекта или среда сборки изменились до его закрытия, начните новый прогон"  # the same place: the tests passed, then a file of the project changed before the closing
_DRIFTS = {"BASELINE_DRIFT", "SKILLSRC_DRIFT", "BASELINE_INCOMPLETE"}  # the reasons of such a closing (``finalize_attempt.freeze_drift``): it keeps no test in the project


def kinds_clause(kinds: Mapping[str, int]) -> str:
    """`` (77 — не удалась подготовка; 16 нашли расхождение)``: the kinds of the failures of a Java run in the words of a person who reads them for the first time (the
    terms are in the paragraph «Находки»); empty when the run did not class its failures.  No word says that a failure of the test is not a fault of the application."""
    said = [f"{kinds['setup']} — не удалась подготовка"] if kinds.get("setup") else []
    said += [f"{kinds['check']} {plural(kinds['check'], 'нашёл расхождение', 'нашли расхождение', 'нашли расхождение')}"] if kinds.get("check") else []
    said += [f"{kinds[name]} — {words}" for name, words in (("test_code", "исключение в коде теста, вне проверки"), ("project", "исключение в коде проекта"),
                                                           ("stand", "стенд не ответил (нет соединения или таймаут)"), ("unclear", "по трассе не определить")) if kinds.get(name)]
    return f" ({'; '.join(said)})" if said else ""


def _invalid(report: Mapping[str, Any]) -> bool:
    """A closing that does not read back: it accepts nothing, in either mode."""
    return (report.get("counts") or {}).get("completion") == "FATAL" or (report.get("stops") or {}).get("reason_code") == "FINALIZATION_INVALID"


closing_invalid = _invalid  # the reasons of the set (``set_trust``) hold the loading by it


def why_not(report: Mapping[str, Any]) -> str:
    """What stands after «Прогон не принят» where the words of the tests do not say it; "" where they do."""
    if _invalid(report):
        return INVALID
    passed = (report.get("counts") or {}).get("execution") == "PASS" and not _hidden(report)
    return CHANGED if passed and (report.get("stops") or {}).get("reason_code") in _DRIFTS else ""


def fell_words(report: Mapping[str, Any]) -> str:
    """What stands after «Прогон не принят» of a run whose set is accepted and whose tests fell, as the report and the page say it; "" where the words are others."""
    counts, stats = report.get("counts") or {}, report.get("execution_stats") or {}
    fell = counts.get("execution") == "FAIL" and stats.get("failed", 0) + stats.get("errors", 0) > 0
    of_set = (report.get("acceptance") or {}).get("outcome") in ("ACCEPTED_WHOLE", "PARTIAL")
    return FELL if fell and of_set and not why_not(report) and not _hidden(report) else ""


def _in_part(report: Mapping[str, Any]) -> bool:
    """Every test passed and the closing did not accept the run for one reason: a part of the cases has no test, or was not accepted.  The run is accepted in part."""
    counts = report.get("counts") or {}
    return (counts.get("execution") == "PASS" and counts.get("accepted") is False and bool(report.get("execution_stats")) and not _hidden(report) and not why_not(report)
            and ((report.get("stops") or {}).get("reason_code") == "AUTOMATION_PARTIAL" or (report.get("acceptance") or {}).get("outcome") == "PARTIAL"))


def _hidden(report: Mapping[str, Any]) -> bool:
    """The tests were run and their result is not shown here: the record does not read, or it is of the files of another folder."""
    moved = report.get("moved_run") or {}
    return bool(report.get("run_record_unread")) or moved.get("changed", 0) != 0 and bool(moved["ran"])


def manual_words(report: Mapping[str, Any], advice: bool = True) -> str:
    """«5 кейсов без автотестов, проверьте их вручную» of a run accepted in part because of them; "" for any other run."""
    if not _in_part(report) or (report.get("stops") or {}).get("reason_code") != "AUTOMATION_PARTIAL":
        return ""
    manual = len((report.get("automation_split") or {}).get("manual") or ())
    said = f"{manual} {plural(manual, 'кейс', 'кейса', 'кейсов')} без автотестов" if manual else "часть кейсов без автотестов"
    return f"{said}, проверьте {'его' if manual == 1 else 'их'} вручную" if advice else said


def tests_clause(report: Mapping[str, Any]) -> str:
    """The words of the first line about the tests of a run with automation (the numbers of the run of the human and the quarantine) and about the run as a whole."""
    words, accepted = tests_said(report)
    said = f"Автотесты: {words}." if words else ""
    if accepted is None:
        return said
    if _in_part(report):  # «принят частично» of the cases stands before this clause; the cases without a test are said here
        run = f"Прогон принят частично: {manual}." if (manual := manual_words(report)) else ""
    else:
        run = "Прогон принят." if accepted else f"Прогон не принят{why_not(report) or fell_words(report)}."
    return " ".join(filter(None, (said, run)))


def _held_count(stats: Mapping[str, Any], unit: Any) -> str:
    """How many tests hold the result back: «нестабильных 2 и пропущено 1 из 10»."""
    flaky, skipped = stats.get("flaky", 0), stats.get("skipped", 0)
    return " и ".join([*([f"нестабильных {flaky}"] if flaky else []), *([f"пропущено {skipped}"] if skipped else [])]) + f" из {unit}"


def _held_words(stats: Mapping[str, Any], unit: str) -> str:
    """The words of a run whose reports were read and which has no result because of a flaky or a skipped test: neither is a pass.  The way on is a new run — the result of an attempt is written
    once (a second ``ingest`` of other reports answers ``INGEST_REPORT_CHANGED``); a test is skipped most often for want of the address of the stand."""
    said = _held_count(stats, unit)
    if not stats.get("skipped"):
        return f"{said} (упали, на повторе прошли), результат не определён"
    return f"{said}, результат не определён: пропущенный тест не считается прошедшим (чаще всего не задан адрес стенда); задайте его и начните новый прогон"


def tests_said(report: Mapping[str, Any]) -> tuple[str, bool | None]:
    """``(the words of the tests, whether the closing accepted the run)`` as the first line says them: no words where it says nothing of the tests, ``None`` where the closing
    says nothing of the run.  The first line and the page of the acceptance take the state of the run from here (``run_state``)."""
    counts, stats = report.get("counts") or {}, report.get("execution_stats") or {}
    if counts.get("execution") == "FAIL" and stats.get("total") and counts.get("accepted") is None and not counts.get("automation") and report.get("policy_profile") not in (None, PROFILE_CASES_ONLY):
        return f"упали {stats.get('failed', 0) + stats.get('errors', 0)} из {stats['total']}; попытка не закрыта", None  # the first run failed and the attempt stays open (the repair is asked): the failures are said
    if not counts.get("automation"):  # no accepted automation: none by the profile or a run still open or accepted says nothing; a run closed not accepted says its tests are not in the project
        if report.get("policy_profile") in (None, PROFILE_CASES_ONLY) or counts.get("accepted") is not False: return "", False if _invalid(report) else None
        stops = report.get("stops") or {}
        why = (WINDOW_CLOSED_WHY if stops.get("window_closed") else SECOND_PASS.get(str(stops.get("reason_code")), "")).partition(";" if stops.get("window_closed") else ":")[0]  # the review did not fit the window: no retry was spent
        return f"в проект не записаны{f' ({why})' if why else ''}", False
    if report.get("run_record_unread"):
        return "запуск был, но запись о нём не читается", bool(counts.get("accepted"))
    moved = report.get("moved_run") or {}
    if moved.get("changed", 0) != 0 and moved["ran"]:
        return "результат запуска из другой папки к этим файлам не относится", bool(counts.get("accepted"))
    failed = stats.get("failed", 0) + stats.get("errors", 0)
    unit = f"{stats.get('total')} {plural(stats.get('total') or 0, 'метода', 'методов', 'методов')}"  # Maven and Gradle show the runs: the unit is named
    groups = report.get("failure_groups") or []  # the causes are told when every failure has its text: a failure without it is no cause
    causes = f", групп похожих падений: {len(groups)}" if groups and all(group["rule"] != "unknown" for group in groups) else ""
    kinds = kinds_clause(report.get("failure_kinds") or {})
    tests = ("тесты не запустились (сборка или окружение)" if counts.get("execution") == "NOT_RUNNABLE" else
             _held_words(stats, unit) if counts.get("execution") == "UNKNOWN" and (stats.get("flaky") or stats.get("skipped")) else  # the reports were read: the run has no result because of them
             "результаты запуска не получены" if counts.get("execution") == "UNKNOWN" or (counts.get("execution") in {"PASS", "FAIL"} and not stats) else  # closed without reports (the numbers of such a close are zeros), no verdict or a receipt of the run that is lost
             f"прошли {stats['passed']} из {unit}" if counts.get("execution") == "PASS" and stats else
             f"упали {failed} из {unit}{kinds}{causes}" if stats else "запуск не выполнен")
    return tests, bool(counts.get("accepted"))


def run_state(report: Mapping[str, Any]) -> str:
    """The state of the run in one word — ``accepted``, ``partial``, ``not_accepted`` or ``open`` — as the first line of the report says it (``_acceptance_lines``): the closing's
    word about the tests where the line has one, else the line's own «ПРИНЯТ» / «ПРИНЯТ ЧАСТИЧНО» / «Прогон не завершён».  The page of the acceptance shows this word; it counts none."""
    acc, counts = report.get("acceptance"), report.get("counts") or {}
    if not acc:
        return "unread" if counts.get("completion") is not None and no_set(report) == "unread" else "open"
    done = counts.get("completion") is not None  # a closed run has its terminal result; an open one is not called accepted
    accepted = None if _in_part(report) else tests_said(report)[1]
    if acc["outcome"] not in ("ACCEPTED_WHOLE", "PARTIAL") or accepted is False:
        return "not_accepted"
    if acc["outcome"] == "PARTIAL" or _in_part(report):
        return "partial" if done else "open"
    return "accepted" if accepted or done else "open"


def _closed_said(report: Mapping[str, Any]) -> str | None:
    """What a closed run came to, in one phrase; ``None`` where all of it is accepted (a check of a document or of cases accepts nothing and has nothing else to say)."""
    acc, counts = report.get("acceptance"), report.get("counts") or {}
    if report.get("check"):
        return None
    if why := why_not(report):
        return f"Прогон не принят{why}"
    if stands := base_stands(report):
        return stands
    if not acc:
        return _NO_SET[no_set(report)][2] + _record(report)
    if acc["outcome"] not in ("ACCEPTED_WHOLE", "PARTIAL"):
        return "Набор не принят ревью"
    part = acc["outcome"] == "PARTIAL"
    of = f"{acc['accepted']} из {acc['generated']} {plural(acc['generated'], 'кейса', 'кейсов', 'кейсов')}"
    if counts.get("automation") and _hidden(report):  # the first line shows no result of the tests: neither do the last words, whatever the closing said
        return f"{'Кейсы приняты частично' if part else 'Кейсы приняты'}, автотесты: {tests_said(report)[0]}"
    if report.get("policy_profile") in (None, PROFILE_CASES_ONLY) or counts.get("accepted"):
        return f"Набор принят частично: {of}" if part else None
    if _in_part(report):
        return f"Прогон принят частично: {manual_words(report, False) or of}"
    cases, stats = "Кейсы приняты частично" if part else "Кейсы приняты", report.get("execution_stats") or {}
    if not counts.get("automation"):
        return f"{cases}, автотесты в проект не записаны"
    if counts.get("execution") == "NOT_RUNNABLE":
        return f"{cases}, автотесты не запустились"
    if counts.get("execution") == "FAIL" and stats.get("total"):
        return f"{cases}, автотесты: упали {stats.get('failed', 0) + stats.get('errors', 0)} из {stats['total']}"
    if counts.get("execution") == "NOT_APPLICABLE":  # the tests were not written whole: nothing was run
        return f"{cases}, автотесты не запускались"
    if counts.get("execution") == "UNKNOWN" and (stats.get("flaky") or stats.get("skipped")):  # the reports were read, as ``tests_said`` says
        return f"{cases}, результат автотестов не определён: {_held_count(stats, stats['total'])}"
    return f"{cases}, результат автотестов не получен"


def ask(report: Mapping[str, Any], path: str) -> str:
    """The last words of a closed run, in the answer of ``report`` and in ``status``: what it came to and where the report is.  «Готово» is said of an accepted set alone."""
    said = _closed_said(report)
    if report.get("zephyr_gone") and (report.get("acceptance") or {}).get("outcome") in ("ACCEPTED_WHOLE", "PARTIAL") and not why_not(report):
        said = f"{said or 'Кейсы приняты'}, но файла для Zephyr в прогоне нет"
    return DONE.format(path=path) if said is None else CLOSED.format(said=said, path=path)


_NOTHING, _ANEW = "Загружать в Zephyr нечего.", "Скажите агенту начать новый прогон"
UNREAD = "Набор принят ревью, но не читается запись прогона"
_NO_PAGE = "Страницы приёмки нет: "
# a run without an accepted set, by why it has none (``no_set``): the first words of the report, the line about the page, the phrase of ``ask`` of a closed run
_NO_SET = {
    "rejected": ("Набор не принят ревью: загружать в Zephyr нечего.", "набор не принят.", "Набор не принят ревью"),
    "unread": (UNREAD + ".** Чисел ревью в этом отчёте нет.", "запись прогона не читается.", UNREAD),
    "independence": (f"**Набор не принят: ревьюер его одобрил, но не подтверждено, что он работал в свежей сессии.** {_NOTHING} {_ANEW}; если согласны на ревью в той же сессии, скажите и это.",
                     "набор не принят.", "Набор не принят: не подтверждено ревью в свежей сессии"),
    "window": (f"**Прогон закрыт: ревью не поместилось в окно модели, набор не проверен.** {_NOTHING} Начните новый прогон по разделам документа.", "набор не проверен.",
               "Прогон закрыт, набор не проверен"),
    "unreviewed": (f"**Прогон закрыт, а ревью не закончилось: набор не проверен.** {_NOTHING} {_ANEW}.", "набор не проверен.", "Прогон закрыт, набор не проверен"),
    "left": (f"**Прогон оставлен до ревью: набор не проверен.** {_NOTHING} {_ANEW}.", "набор не проверен.", ""),
    "rework": ("Ревью вернуло часть кейсов, идёт доработка: загружать в Zephyr пока нечего.", "идёт доработка.", ""),
    "open": ("Набор ещё не проверен ревью: загружать в Zephyr пока нечего.", "набор ещё не проверен.", ""),
}


def _record(report: Mapping[str, Any]) -> str:
    """The name of the record that does not read, after the words of a set the review accepted."""
    return f" {report['unread_record']}" if no_set(report) == "unread" and report.get("unread_record") else ""


record_said = _record


def no_set(report: Mapping[str, Any]) -> str:
    """Why a run has no accepted set, a key of ``_NO_SET``: «ещё» and «пока» are said only of a run that goes on."""
    stops, counts = report.get("stops") or {}, report.get("counts") or {}
    if stops.get("reason_code") == "INDEPENDENCE_UNVERIFIED":
        return "independence"
    if counts.get("review_verdict") == VERDICT_ACCEPTED:  # the review took the set: what does not read is another record of the run
        return "unread"
    if counts.get("review_verdict") is not None:
        return "rejected"
    if counts.get("completion") is not None:
        return "window" if stops.get("window_closed") else "unreviewed"
    return "left" if stops.get("left") else "rework" if stops.get("rework") else "open"


# a complement that ended with nothing added (``complement.stands``), by why: the set it began with is there all the same
_NOT_ADDED = {"rejected": "Дописанное ревью не приняло", "independence": "Дописанное не принято: не подтверждено, что ревьюер работал в свежей сессии",
              "window": "Дописанное не проверено: ревью не поместилось в окно модели", "unreviewed": "Дописанное не проверено: ревью не закончилось",
              "left": "Дописанное не проверено: прогон оставлен до ревью"}


def base_stands(report: Mapping[str, Any]) -> str:
    """«Дописанное ревью не приняло. Набор прогона 317e21f6 остаётся в силе: …» of a complement that added nothing and goes on no more; "" for any other run."""
    base = report.get("base_stands")
    why = _NOT_ADDED.get("rejected" if report.get("acceptance") else no_set(report)) if base else None
    return f"{why}. Набор прогона {base['from'][:8]} остаётся в силе" + (f": {base['file']}" if base["file"] else "") if base and why else ""


def no_set_lines(report: Mapping[str, Any]) -> tuple[str, str]:
    """``(the first words of the report, the line about the page)`` of a run with no accepted set."""
    said, page, ask_said = _NO_SET[no_set(report)]
    if no_set(report) == "unread":
        said = f"**{ask_said}{_record(report)}{said.removeprefix(UNREAD)}"
    if stands := base_stands(report):
        said = f"**{stands}.**{said.partition(_NOTHING)[2]}"
    return said, _NO_PAGE + page


def added_said(acceptance: Mapping[str, Any] | None, closed: bool, none: bool = False) -> str:
    """What became of the cases a complement («дополни набор») wrote: the review of this run judges them alone, the base was accepted by another.  *none*: it took none of them."""
    if none:
        return "дописанное ревью не приняло"
    if not acceptance:
        return "дописанное не проверено" if closed else "дописанное ещё не проверено"
    return {"ACCEPTED_WHOLE": "дописанное — ревью этого прогона", "PARTIAL": "дописанное принято частично"}.get(acceptance["outcome"], "дописанное ревью не приняло")
