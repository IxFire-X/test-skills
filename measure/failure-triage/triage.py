"""Разбор упавших автотестов моделью: сбор падений, таблица для проверки, итог в числах.

    python triage.py collect   собрать падения последнего запуска в out/failures.md
    python triage.py sheet     после ответа модели: таблица для ваших отметок out/marks.txt
    python triage.py result    после отметок: RESULT.md (только числа)

Только стандартная библиотека Python 3.11. Сети и других программ скрипт не трогает. Проект только читает;
пишет в папку out и в файл RESULT.md рядом с собой.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
FAILURES = OUT / "failures.md"
COLLECTED = OUT / "collected.json"
STARTED = OUT / "started.txt"
ANSWER = OUT / "answer.json"
MARKS = OUT / "marks.txt"
RESULT = HERE / "RESULT.md"
CMD = f"python {HERE.name}/triage.py"  # as the human types it from the project root

EMPTY = "—"
LIMIT = 12  # every verdict is checked by a human, 2-3 minutes each
SKIP_DIRS = {".git", ".gradle", ".idea", ".m2", ".pilot-runs", ".venv", "venv", "node_modules", "__pycache__"}
BUILD_DIRS = {"target", "build", "out", "bin"}
SOURCE_SUFFIXES = (".java", ".kt", ".groovy", ".scala")
NOISE = (
    "at org.junit.", "at java.base/", "at java.lang.reflect.", "at jdk.internal.", "at jdk.proxy", "at sun.",
    "at org.apache.maven.surefire.", "at org.gradle.", "at com.intellij.", "at org.springframework.test.context.",
    "at org.apache.catalina.", "at org.apache.tomcat.", "at jakarta.servlet.", "at org.springframework.web.filter.",
)
VERDICTS = ("APP_DEFECT", "TEST_ERROR", "ENVIRONMENT", "UNKNOWN")
NAMES = {
    "APP_DEFECT": "дефект приложения",
    "TEST_ERROR": "ошибка теста",
    "ENVIRONMENT": "окружение",
    "UNKNOWN": "не знаю",
}
CONFIDENCE = {"high": "высокая", "medium": "средняя", "low": "низкая"}
MANUAL = (
    "Тесты ходят на отдельный стенд (да/нет)",
    "Код приложения был в открытой папке (да/нет)",
    "Минут ушло на вашу проверку (число)",
    "Пригодился бы такой разбор в работе (да/нет)",
)


def say(text: str = "") -> None:
    print(text)


def stop(text: str) -> None:
    raise SystemExit(text)


def read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def walk(root: Path, skip: set[str]):
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in skip and Path(folder, d) != HERE)
        yield Path(folder), files


# ---------------------------------------------------------------- collect

def report_files(project: Path, extra: list[Path]) -> list[Path]:
    if extra:
        found = [path for root in extra for path in root.rglob("*.xml")]
    else:
        found = [folder / name for folder, files in walk(project, SKIP_DIRS) for name in files
                 if name.startswith("TEST-") and name.endswith(".xml")]
    return sorted(set(found), key=lambda p: (p.stat().st_mtime, str(p)))


def read_cases(files: list[Path]) -> tuple[dict, int]:
    """Every test case by (class, method); a newer report replaces an older one."""
    cases: dict[tuple[str, str], dict] = {}
    broken = 0
    for path in files:
        try:
            root = ET.parse(path).getroot()
        except (ET.ParseError, OSError):
            broken += 1
            continue
        for case in root.iter("testcase"):
            cls = case.get("classname") or root.get("name") or ""
            name = case.get("name") or ""
            record = {"cls": cls, "name": name, "report": path, "status": "passed", "type": "", "message": "", "stack": ""}
            bad = case.find("failure")
            status = "failure"
            if bad is None:
                bad, status = case.find("error"), "error"
            if bad is not None:
                record.update(status=status, type=bad.get("type") or "", stack=(bad.text or "").strip(),
                              message=(bad.get("message") or "").strip())
            elif case.find("skipped") is not None:
                record["status"] = "skipped"
            elif case.find("flakyFailure") is not None or case.find("flakyError") is not None:
                record["status"] = "flaky"
            cases[(cls, name)] = record
    return cases, broken


def gist(record: dict, width: int = 200) -> str:
    """The start of the message as one line: the first line alone is often just a label."""
    text = record["message"] or record["stack"] or record["type"]
    return " ".join([line.strip() for line in text.splitlines() if line.strip()][:5])[:width]


def signature(record: dict) -> str:
    """What makes two failures look like one kind: same type and same message apart from labels, quotes and long numbers."""
    line = re.sub(r"\[[^\]\n]*\d[^\]\n]*\]", " ", gist(record, 400))
    line = re.sub(r"\"[^\"]*\"|'[^']*'", "…", line)
    line = re.sub(r"@[0-9a-f]{5,}|\d{4,}", "N", line)
    return f"{record['type']}|{' '.join(line.split())[:160]}"


def pick(failed: list[dict], limit: int) -> tuple[list[dict], int]:
    """One failure of every kind first, then the second of every kind, and so on."""
    groups: dict[str, list[dict]] = {}
    for record in sorted(failed, key=lambda r: (r["cls"], r["name"])):
        groups.setdefault(signature(record), []).append(record)
    ordered = sorted(groups.values(), key=len, reverse=True)
    picked: list[dict] = []
    depth = 0
    while len(picked) < limit and any(len(g) > depth for g in ordered):
        for group in ordered:
            if len(group) > depth and len(picked) < limit:
                picked.append(group[depth])
        depth += 1
    return picked, len(groups)


def trim_stack(stack: str, width: int = 4500) -> str:
    kept: list[str] = []
    frames = skipped = 0
    for line in stack.splitlines():
        bare = line.strip()
        if bare.startswith("at "):
            if bare.startswith(NOISE) or frames >= 15:
                skipped += 1
                continue
            frames += 1
        else:
            frames = 0
        kept.append(line[:400])
    text = "\n".join(kept)
    if len(text) > width:
        text = text[: width * 2 // 3] + "\n… (середина пропущена)\n" + text[-width // 3:]
    return text + (f"\n… (пропущено служебных строк: {skipped})" if skipped else "")


def source_index(project: Path) -> list[str]:
    found = []
    for folder, files in walk(project, SKIP_DIRS | BUILD_DIRS):
        found += [(folder / n).relative_to(project).as_posix() for n in files if n.endswith(SOURCE_SUFFIXES)]
    return found


def test_source(index: list[str], cls: str) -> str:
    stem = cls.split("$")[0].replace(".", "/")
    for suffix in SOURCE_SUFFIXES:
        hits = [p for p in index if ("/" + p).endswith(f"/{stem}{suffix}")]
        if hits:
            return hits[0]
    return ""


def shown(path: Path, project: Path) -> str:
    try:
        return path.resolve().relative_to(project).as_posix()
    except ValueError:
        return str(path)


def collect(args: argparse.Namespace) -> None:
    project = Path(args.project).resolve() if args.project else HERE.parent
    if not project.is_dir():
        stop(f"Нет такой папки: {project}")
    if ANSWER.exists() or MARKS.exists():
        stop("В папке out уже лежит ответ прошлого раза. Переименуйте или удалите папку out и повторите.")
    extra = [Path(p).resolve() for p in args.reports or []]
    files = report_files(project, extra)
    if not files:
        stop(f"Отчётов JUnit (TEST-*.xml) не нашлось в {project}.\nЗапустите тесты и повторите, или укажите папку: --reports <папка>.")
    cases, broken = read_cases(files)
    failed = [r for r in cases.values() if r["status"] in ("failure", "error")]
    newest = time.strftime("%d.%m %H:%M", time.localtime(files[-1].stat().st_mtime))
    say(f"Папка проекта: {project}")
    say(f"Файлов отчётов: {len(files)}, самый свежий от {newest}" + (f", не прочитано: {broken}" if broken else ""))
    say(f"Тестов: {len(cases)}, упавших: {len(failed)}")
    if not failed:
        stop("Упавших тестов нет — разбирать нечего. Возьмите запуск, где есть падения.")
    picked, groups = pick(failed, max(1, args.max))
    index = source_index(project)

    lines = ["# Падения последнего запуска", "",
             f"Тестов всего: {len(cases)}, упало: {len(failed)}. Ниже {len(picked)} из них. Пути — от корня проекта.", ""]
    given = []
    for number, record in enumerate(picked, 1):
        ident = f"F{number:02d}"
        source = test_source(index, record["cls"])
        lines += [f"## {ident}", "",
                  f"Тест: {record['cls']} :: {record['name']}",
                  "Вид: " + ("проверка не прошла" if record["status"] == "failure" else "ошибка во время выполнения"),
                  f"Файл теста: {source or 'не найден'}",
                  f"Полный отчёт: {shown(record['report'], project)}",
                  f"Тип: {record['type'] or EMPTY}",
                  "Сообщение:", "````", (record["message"] or gist(record))[:700], "````",
                  "След стека:", "````", trim_stack(record["stack"]) or EMPTY, "````", ""]
        given.append({"id": ident, "test": f"{record['cls'].split('.')[-1]}.{record['name']}", "message": gist(record)})

    OUT.mkdir(exist_ok=True)
    STARTED.unlink(missing_ok=True)
    FAILURES.write_text("\n".join(lines), encoding="utf-8")
    COLLECTED.write_text(json.dumps({
        "project": str(project), "tests": len(cases), "failed": len(failed),
        "errors": sum(1 for r in failed if r["status"] == "error"),
        "flaky": sum(1 for r in cases.values() if r["status"] == "flaky"),
        "groups": groups, "given": given}, ensure_ascii=False, indent=1), encoding="utf-8")
    say(f"Разных видов падений: {groups}. Модели отдаём: {len(picked)}.")
    say(f"Записано: {FAILURES}")
    say("Дальше: вставьте задание из README.md в вашу CLI-программу, открытую в папке проекта.")


# ---------------------------------------------------------------- sheet

def load_collected() -> dict:
    if not COLLECTED.exists():
        stop(f"Сначала выполните: {CMD} collect")
    return json.loads(COLLECTED.read_text(encoding="utf-8"))


def verdict_of(raw: str) -> str:
    value = str(raw or "").strip().upper().replace("-", "_").replace(" ", "_")
    if value.startswith("APP"):
        return "APP_DEFECT"
    if value.startswith("TEST"):
        return "TEST_ERROR"
    if value.startswith("ENV"):
        return "ENVIRONMENT"
    return "UNKNOWN"


def load_answer() -> dict[str, dict]:
    if not ANSWER.exists():
        stop(f"Нет файла {ANSWER}.\nПопросите программу: «Запиши ответ в этот файл ровно в том виде, как в задании».")
    text = read_text(ANSWER)
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start:end + 1])
        rows = data["tests"]
        return {str(r["id"]).strip().upper(): r for r in rows if isinstance(r, dict) and "id" in r}
    except (ValueError, KeyError, TypeError):
        stop("Файл answer.json не читается как JSON с полем tests.\n"
             "Попросите программу: «Исправь failure-triage/out/answer.json: это должен быть JSON ровно того вида, как в задании».")
    return {}


def check_place(project: Path, index: list[str], row: dict) -> dict:
    name = str(row.get("file") or "").strip().replace("\\", "/")
    try:
        line = int(row.get("line") or 0)
    except (TypeError, ValueError):
        line = 0
    place = {"file": name, "line": line, "file_ok": False, "line_ok": False, "in_app": False}
    if not name:
        return place
    path = project / name
    if not path.is_file():
        tail = "/" + name.lstrip("./")
        hits = [p for p in index if ("/" + p).endswith(tail)]
        if len(hits) != 1:
            return place
        path = project / hits[0]
    relative = "/" + shown(path, project).lower()
    place["file_ok"] = True
    place["line_ok"] = 1 <= line <= len(read_text(path).splitlines())
    place["in_app"] = "/src/test/" not in relative and "/test/" not in relative and "/src/inttest/" not in relative
    return place


def sheet(_: argparse.Namespace) -> None:
    collected = load_collected()
    answer = load_answer()
    if MARKS.exists():
        stop(f"Файл {MARKS} уже есть, ваши отметки не перезаписываю. Нужна новая таблица — удалите его.")
    project = Path(collected["project"])
    index = source_index(project)
    missing = [g["id"] for g in collected["given"] if g["id"] not in answer]
    rows = [(g, answer[g["id"]]) for g in collected["given"] if g["id"] in answer]
    if not rows:
        stop("В answer.json нет ни одного номера из failures.md (F01, F02, …).")
    rows.sort(key=lambda pair: (str(pair[1].get("cause") or "~"), pair[0]["id"]))

    lines = ["ПРОВЕРКА ВЕРДИКТОВ", "",
             "Допишите ответ после двоеточия: да, нет или ? (не знаю). Остальной текст не меняйте.",
             "Сначала решите по тесту и коду, потом сверяйте с объяснением модели.",
             "Одинаковая «причина» у соседних падений — модель считает, что виновато одно и то же.",
             f"Потом сохраните файл и выполните: {CMD} result", ""]
    checks = {}
    for given, row in rows:
        ident, verdict = given["id"], verdict_of(row.get("verdict"))
        place = check_place(project, index, row)
        checks[ident] = place
        confidence = CONFIDENCE.get(str(row.get("confidence", "")).lower(), "не названа")
        lines += ["=" * 70, f"{ident}   {given['test']}",
                  f"Упал: {given['message']}", "",
                  f"Модель говорит: {NAMES[verdict].upper()} (уверенность {confidence}; причина {row.get('cause') or EMPTY})"]
        if place["file"]:
            note = "" if place["line_ok"] else (" — такой строки в файле нет" if place["file_ok"] else " — такого файла нет")
            lines.append(f"Место: {place['file']}:{place['line']}{note}")
        lines += [f"Почему: {row.get('why') or EMPTY}", "", f"{ident} вердикт верен: "]
        if verdict == "APP_DEFECT":
            lines.append(f"{ident} место верно: ")
        lines += [f"{ident} если неверен, то на самом деле это (дефект/тест/окружение): ", ""]

    MARKS.write_text("\n".join(lines), encoding="utf-8-sig")
    collected["places"] = checks
    COLLECTED.write_text(json.dumps(collected, ensure_ascii=False, indent=1), encoding="utf-8")
    say(f"Модель ответила по {len(rows)} из {len(collected['given'])}.")
    if missing:
        say(f"Нет ответа по: {', '.join(missing)}. Можно попросить программу дописать их, удалить marks.txt и повторить.")
    say(f"Откройте и отметьте: {MARKS}")


# ---------------------------------------------------------------- result

MARK_LINE = re.compile(r"^\s*(F\d+)\s+(вердикт верен|место верно|если неверен)[^:]*:(.*)$")


def yes_no(text: str) -> str | None:
    value = text.strip().lower().strip(".!")
    if not value:
        return ""
    if value in ("да", "д", "+", "y", "yes"):
        return "yes"
    if value in ("нет", "н", "-", "n", "no"):
        return "no"
    if value.startswith("?") or value in ("не знаю", "незнаю", "хз"):
        return "unsure"
    return None


def actual_of(text: str) -> str:
    value = text.strip().lower()
    if value.startswith(("деф", "прил", "баг")):
        return "APP_DEFECT"
    if value.startswith("тест"):
        return "TEST_ERROR"
    if value.startswith(("окр", "стенд", "сред", "настрой")):
        return "ENVIRONMENT"
    return ""


def read_marks() -> tuple[dict, list[str]]:
    if not MARKS.exists():
        stop(f"Сначала выполните: {CMD} sheet")
    marks: dict[str, dict] = {}
    unclear = []
    for line in read_text(MARKS).splitlines():
        found = MARK_LINE.match(line)
        if not found:
            continue
        ident, question, value = found.groups()
        entry = marks.setdefault(ident, {"verdict": "", "place": "", "actual": ""})
        if question == "если неверен":
            entry["actual"] = actual_of(value)
            continue
        parsed = yes_no(value)
        if parsed is None:
            unclear.append(f"{ident} {question}: «{value.strip()}»")
            continue
        entry["verdict" if question == "вердикт верен" else "place"] = parsed
    return marks, unclear


def manual_values() -> dict[str, str]:
    values = {name: EMPTY for name in MANUAL}
    if RESULT.exists():
        for line in read_text(RESULT).splitlines():
            for name in MANUAL:
                if line.startswith(f"- {name}:"):
                    values[name] = line.split(":", 1)[1].strip() or EMPTY
    return values


def result(_: argparse.Namespace) -> None:
    collected = load_collected()
    answer = load_answer()
    marks, unclear = read_marks()
    if unclear:
        stop("Не понял отметки (нужно да, нет или ?):\n  " + "\n  ".join(unclear))
    places = collected.get("places", {})
    answered = [g["id"] for g in collected["given"] if g["id"] in answer]

    table = {v: {"said": 0, "yes": 0, "no": 0, "unsure": 0, "": 0} for v in VERDICTS}
    confidence = {c: {"said": 0, "yes": 0, "no": 0} for c in CONFIDENCE}
    actual = {v: 0 for v in VERDICTS[:3]}
    causes: dict[str, set] = {v: set() for v in VERDICTS}
    app = {"named": 0, "exists": 0, "in_app": 0, "yes": 0, "no": 0, "unsure": 0, "": 0}
    for ident in answered:
        row = answer[ident]
        verdict = verdict_of(row.get("verdict"))
        mark = marks.get(ident, {"verdict": "", "place": "", "actual": ""})
        table[verdict]["said"] += 1
        table[verdict][mark["verdict"]] += 1
        causes[verdict].add(str(row.get("cause") or ident))
        level = str(row.get("confidence", "")).lower()
        if level in confidence:
            confidence[level]["said"] += 1
            if mark["verdict"] in ("yes", "no"):
                confidence[level][mark["verdict"]] += 1
        if mark["verdict"] == "no" and mark["actual"]:
            actual[mark["actual"]] += 1
        if verdict == "APP_DEFECT":
            place = places.get(ident, {})
            app["named"] += bool(place.get("file"))
            app["exists"] += bool(place.get("line_ok"))
            app["in_app"] += bool(place.get("line_ok") and place.get("in_app"))
            app[mark["place"]] += 1

    minutes = EMPTY
    if STARTED.exists() and ANSWER.exists():
        spent = (ANSWER.stat().st_mtime - STARTED.stat().st_mtime) / 60
        if spent > 0:
            minutes = f"{spent:.1f}".replace(".", ",")
    total = {key: sum(table[v][key] for v in VERDICTS) for key in ("said", "yes", "no", "unsure", "")}
    lines = ["# Разбор упавших автотестов моделью (только числа)", "",
             "## Что разбирали", "",
             f"- Тестов в запуске: {collected['tests']}",
             f"- Упало: {collected['failed']} (из них ошибкой выполнения: {collected['errors']})",
             f"- Разных видов падений по тексту: {collected['groups']}",
             f"- Отдано модели: {len(collected['given'])}",
             f"- Модель ответила: {len(answered)}",
             f"- Минут модели: {minutes}", "",
             "## Вердикты", "",
             "| вердикт модели | сказала | верно | неверно | проверить не смог | не отмечено | разных причин |",
             "|---|---|---|---|---|---|---|"]
    for verdict in VERDICTS:
        t = table[verdict]
        lines.append(f"| {NAMES[verdict]} | {t['said']} | {t['yes']} | {t['no']} | {t['unsure']} | {t['']} | {len(causes[verdict])} |")
    lines += [f"| **всего** | {total['said']} | {total['yes']} | {total['no']} | {total['unsure']} | {total['']} | |", "",
              "Там, где модель ошиблась, на самом деле было: "
              f"дефект приложения {actual['APP_DEFECT']}, ошибка теста {actual['TEST_ERROR']}, окружение {actual['ENVIRONMENT']}.", "",
              "## Место дефекта (только вердикты «дефект приложения»)", "",
              f"- Всего таких вердиктов: {table['APP_DEFECT']['said']}",
              f"- Назван файл: {app['named']}",
              f"- Такие файл и строка есть: {app['exists']}",
              f"- Из них не в тестах: {app['in_app']}",
              f"- По вашей проверке место верно: {app['yes']}, неверно: {app['no']}, проверить не смогли: {app['unsure']}, не отмечено: {app['']}", "",
              "## Уверенность модели", "",
              "| уверенность | сказано | верно | неверно |", "|---|---|---|---|"]
    for level, name in CONFIDENCE.items():
        c = confidence[level]
        lines.append(f"| {name} | {c['said']} | {c['yes']} | {c['no']} |")
    lines += ["", "## Вписывает человек (только число или да/нет)", ""]
    lines += [f"- {name}: {value}" for name, value in manual_values().items()]
    RESULT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    say("\n".join(lines))
    say("")
    if total[""]:
        say(f"Без отметки осталось: {total['']}. Можно дописать в marks.txt и повторить.")
    say(f"Записано: {RESULT}. Впишите в нём четыре строки внизу.")


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="Разбор упавших автотестов моделью")
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("collect", help="собрать падения")
    c.add_argument("--project", help="корень проекта (по умолчанию — папка, в которой лежит этот комплект)")
    c.add_argument("--reports", action="append", help="папка с отчётами JUnit, если они лежат не в проекте")
    c.add_argument("--max", type=int, default=LIMIT, help=f"сколько падений отдать модели (по умолчанию {LIMIT})")
    c.set_defaults(run=collect)
    sub.add_parser("sheet", help="таблица для отметок").set_defaults(run=sheet)
    sub.add_parser("result", help="итог в числах").set_defaults(run=result)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
