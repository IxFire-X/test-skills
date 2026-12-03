"""Замер: насколько сервер модели ускоряется, когда субагенты работают одновременно.

    python measure.py wave --probe --agents 12   проба: сколько субагентов программа запускает разом
    python measure.py wave --agents 4            волна замера: папки субагентов и файлы их заданий
    python measure.py report                     таблицы замера и заполненный RESULT.md (только числа)

Только стандартная библиотека Python 3.11. Сети и других программ скрипт не трогает; пишет в папку measure-out
и в файл RESULT.md рядом с собой. Документ requirements.md выдуманный: настоящие документы для замера не нужны.
Время берётся по часам файлов: начало субагента - его файл started.txt, конец - его последняя часть.
"""
from __future__ import annotations

import argparse
import json
import random
import secrets
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "requirements.md"
OUT = HERE / "measure-out"
RESULT = HERE / "RESULT.md"

PARTS = 4
CASES, INPUT_KB = 15, 200  # cases per part: a model writing 0.6-1.6 KB a case gives an answer of 36-96 KB
PROBE_CASES, PROBE_INPUT_KB = 2, 10  # the probe asks only who runs at once: small input, short answer
PLAN = (1, 2, 4, 1)
GO, NO = 2.7, 1.3  # speedup on four: GO and above is worth building, NO and below is not
NOISE = 1.5  # single waves this far apart: the measurement is too noisy
EMPTY = "—"
MANUAL = (
    "Сервер во время замера был занят другими (да/нет)",
    "Как запускали одновременно (субагенты/окна)",
    "Ошибок и перезапусков, замеченных вами (число)",
)

TASK = """Ты участник замера скорости. Работай только в папке {folder}

1. Первым действием создай в этой папке файл started.txt с одним словом start.
2. Прочитай ЦЕЛИКОМ файл input.txt из этой папки: читай по частям, пока не дойдёшь до строки КОНЕЦ ДОКУМЕНТА.
3. Напиши в этой папке по очереди четыре файла: part-1.md, part-2.md, part-3.md, part-4.md. Тест-кейсов в каждом файле ровно
   {cases}, на русском, по требованиям документа по порядку: в part-1.md по ТР-0001…ТР-{cases:04d}, в каждом следующем файле по следующим.
   Вид кейса:
   ### Кейс <номер>: <название>
   Требование: ТР-NNNN. Цель: <одно предложение>.
   1. Действие: <что сделать, с конкретными данными>. Ожидаемый результат: <что увидеть>.
   2. Действие: …  Ожидаемый результат: …
   3. Действие: …  Ожидаемый результат: …
   Каждый кейс пиши полностью: без «аналогично», «и так далее» и пропусков.
4. Каждый файл записывай отдельным действием сразу, как он готов; не копи все четыре.
5. В самом начале part-1.md перечисли пять строк вида КОД-ПРОВЕРКИ-N: xxxxxx, найденных в input.txt.

Кейсы пиши сам: программ и скриптов не пиши и не запускай, других файлов не читай и не изменяй.
В конце ответь одним словом: готово.
"""

_printed: list[str] = []


def say(text: str = "") -> None:
    _printed.append(text)
    print(text)


def _requirements() -> list[str]:
    lines = SOURCE.read_text(encoding="utf-8-sig").splitlines()
    found = [line.split(". ", 1)[1] for line in lines if line.startswith("ТР-") and ". " in line]
    if not found:
        raise SystemExit("В requirements.md нет строк вида «ТР-0001. …»: скопируйте комплект заново.")
    return found


def _document(texts: list[str], size_kb: int, codes: list[str]) -> str:
    """One agent's own copy: own first line and own order, so a server that caches equal beginnings cannot help it."""
    order = list(texts)
    random.Random("".join(codes)).shuffle(order)
    lines = [f"# Копия {secrets.token_hex(4)}: выдуманные требования для замера скорости"]
    target, written, number = size_kb * 1024, 0, 0
    marks = [int(target * share) for share in (0.0, 0.25, 0.5, 0.75, 0.97)]
    placed = 0
    while written < target:
        if placed < len(codes) and written >= marks[placed]:
            lines.append(f"КОД-ПРОВЕРКИ-{placed + 1}: {codes[placed]}")
            placed += 1
        line = f"ТР-{number + 1:04d}. {order[number % len(order)]}"
        number += 1
        lines.append(line)
        written += len(line.encode("utf-8")) + 1
    lines += [f"КОД-ПРОВЕРКИ-{index + 1}: {codes[index]}" for index in range(placed, len(codes))]
    lines.append("КОНЕЦ ДОКУМЕНТА")
    return "\n".join(lines) + "\n"


def _roots(kind: str) -> list[Path]:
    return sorted(path for path in OUT.glob(f"{kind}*-n*") if (path / "wave.json").is_file())


def wave(agents: int, input_kb: int, probe: bool) -> int:
    texts = _requirements()
    kind, cases, size = ("p", PROBE_CASES, PROBE_INPUT_KB) if probe else ("w", CASES, input_kb)
    OUT.mkdir(exist_ok=True)
    number = 1 + max((int(path.name[1:].split("-")[0]) for path in OUT.glob(f"{kind}*-n*")), default=0)
    root = OUT / f"{kind}{number:02d}-n{agents:02d}"
    root.mkdir()
    codes, tasks = [], []
    for index in range(1, agents + 1):
        folder = root / f"agent-{index:02d}"
        folder.mkdir()
        own = [secrets.token_hex(3) for _ in range(5)]
        (folder / "input.txt").write_text(_document(texts, size, own), encoding="utf-8")
        task = folder / "task.md"
        task.write_text(TASK.format(folder=folder, cases=cases), encoding="utf-8")
        codes.append(own)
        tasks.append(task)
    (root / "wave.json").write_text(json.dumps({"agents": agents, "input_kb": size, "codes": codes}), encoding="utf-8")
    (root / "start").write_text("start\n", encoding="utf-8")
    say(f"{'Проба' if probe else 'Волна'} {root.name}: субагентов {agents}, вход каждого {size} КБ.")
    say("Запусти всех ОДНИМ сообщением. Задание каждому: Прочитай файл <путь> и выполни всё, что в нём написано.")
    say("Пути:")
    for task in tasks:
        say(str(task))
    return 0


def _together(agents: list[dict]) -> int:
    """Most agents alive at one moment, each from its start to its last part."""
    events: list[tuple[float, int]] = []
    for agent in agents:
        if agent["started"] is not None and agent["ended"] > agent["started"]:
            events += [(agent["started"], 1), (agent["ended"], -1)]
    best = running = 0
    for _, change in sorted(events):  # at one instant an end sorts before a start
        running += change
        best = max(best, running)
    return best


def _measure(root: Path) -> dict:
    meta = json.loads((root / "wave.json").read_text(encoding="utf-8"))
    agents = []
    for index, codes in enumerate(meta["codes"], 1):
        folder = root / f"agent-{index:02d}"
        parts = [folder / f"part-{part}.md" for part in range(1, PARTS + 1)]
        found = [path for path in parts if path.is_file()]
        times = [path.stat().st_mtime for path in found]
        marker = folder / "started.txt"
        started = marker.stat().st_mtime if marker.is_file() else min(times, default=None)
        head = parts[0].read_text(encoding="utf-8", errors="replace") if parts[0].is_file() else ""
        agents.append({"done": len(found) == PARTS, "bytes": sum(path.stat().st_size for path in found), "started": started,
                       "ended": max(times, default=started), "read": all(code in head for code in codes)})
    row = {"agents": meta["agents"], "input_kb": meta["input_kb"], "done": sum(a["done"] for a in agents),
           "read": sum(a["read"] for a in agents), "together": _together(agents), "minutes": None, "kb": None, "rate": None}
    if row["done"]:
        begin = min(a["started"] for a in agents if a["started"] is not None)
        end = max(a["ended"] for a in agents if a["ended"] is not None)
        minutes = max(end - begin, 1.0) / 60
        kb = sum(a["bytes"] for a in agents) / 1024
        row.update(minutes=minutes, kb=kb, rate=kb / minutes)
    return row


def _number(value: float | None, digits: int = 1) -> str:
    return EMPTY if value is None else f"{value:.{digits}f}".replace(".", ",")


def _complete(row: dict) -> bool:
    return row["done"] == row["agents"] and row["rate"] is not None


def _verdict(probe: dict | None, waves: list[dict], base: list[float], four: dict | None, gain: float | None) -> str:
    alone = probe is not None and probe["agents"] > 1 and probe["done"] > 0 and probe["together"] <= 1
    if not waves:
        if probe is None:
            return EMPTY
        if not probe["done"]:
            return "проба не доделана, повторить"
        return "одновременно не запускается" if alone else "проба пройдена, дальше волны"
    if len({row["input_kb"] for row in waves}) > 1:
        return "волны с разным размером входа несравнимы: начать замер заново"
    if not base:
        return "нет законченной волны с одним субагентом"
    if len(base) > 1 and max(base) / min(base) >= NOISE:
        return "одиночные волны сильно расходятся: повторить замер"
    if four is None or gain is None:
        return "нет законченной волны с четырьмя субагентами"
    if gain >= GO:
        text = "порог пройден: параллельную работу делать"
    elif gain <= NO:
        text = "выигрыша почти нет: не делать"
    else:
        text = "между порогами: решает человек"
    if len(base) < 2:
        text += "; одиночная волна одна, шум не проверен"
    if four["read"] < four["done"]:
        text += "; не все прочли вход целиком, ускорение может быть завышено"
    if alone:
        text += "; но по пробе программа не запускает субагентов одновременно"
    return text


def render(probe: dict | None, waves: list[dict], manual: dict[str, str]) -> str:
    """The whole of RESULT.md: numbers and fixed words only, nothing the model wrote and no file names."""
    base = [row["rate"] for row in waves if row["agents"] == 1 and _complete(row)]
    single = sum(base) / len(base) if base else None
    fours = [row for row in waves if row["agents"] == 4 and _complete(row)]
    four = fours[-1] if fours else None
    gain = four["rate"] / single if four and single else None
    lines = ["# Итог замера (только числа)", "", "## Проба: сколько субагентов работают одновременно", "",
             "| просили | доделали | работали одновременно |", "|---|---|---|",
             f"| {probe['agents']} | {probe['done']} | {probe['together']} |" if probe else f"| {EMPTY} | {EMPTY} | {EMPTY} |",
             "", "## Волны", "",
             "| волна | субагентов | доделали | работали одновременно | время, мин | выход, КБ | КБ в минуту | ускорение | прочли вход |",
             "|---|---|---|---|---|---|---|---|---|"]
    for index, row in enumerate(waves, 1):
        speedup = row["rate"] / single if row["rate"] is not None and single else None
        lines.append(f"| {index} | {row['agents']} | {row['done']} | {row['together']} | {_number(row['minutes'])} | "
                     f"{_number(row['kb'], 0)} | {_number(row['rate'])} | {_number(speedup)} | {row['read']} |")
    for index in range(len(waves), len(PLAN)):
        lines.append(f"| {index + 1} | {PLAN[index]} | " + " | ".join([EMPTY] * 7) + " |")
    sizes = sorted({row["input_kb"] for row in waves})
    spread = max(base) / min(base) if len(base) > 1 else None
    lines += ["", "## Вывод", "",
              f"- Ускорение на четырёх: {_number(gain)}",
              "- Пороги: 2,7 и выше — делать; 1,3 и ниже — не делать; между ними решает человек.",
              f"- Одиночные волны расходятся, раз (1,5 и больше — повторить): {_number(spread, 2)}",
              f"- Вход одного субагента в волнах, КБ: {', '.join(map(str, sizes)) if sizes else INPUT_KB}",
              f"- Итог: {_verdict(probe, waves, base, four, gain)}",
              "", "## Вписывает человек (только число или да/нет)", ""]
    lines += [f"- {label}: {manual.get(label) or EMPTY}" for label in MANUAL]
    return "\n".join(lines) + "\n"


def _manual() -> dict[str, str]:
    """What the person has already typed into RESULT.md survives the next report."""
    values: dict[str, str] = {}
    if RESULT.is_file():
        for line in RESULT.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            for label in MANUAL:
                if line.startswith(f"- {label}:"):
                    values[label] = line.split(":", 1)[1].strip()
    return values


def report() -> int:
    probes = [_measure(path) for path in _roots("p")]
    waves = [_measure(path) for path in _roots("w")]
    if not probes and not waves:
        say("Замеров ещё нет: python measure.py wave --probe --agents 12")
        return 1
    text = render(probes[-1] if probes else None, waves, _manual())
    RESULT.write_text(text, encoding="utf-8")
    say(text.rstrip("\n"))
    say()
    say("Записано в RESULT.md.")
    return 0


def main(argv: list[str] | None = None) -> int:
    if sys.stdout.isatty():
        sys.stdout.reconfigure(errors="replace")
    else:  # captured by a program: most read UTF-8; measure-out/last.txt holds the same text for the rest
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Замер одновременной работы субагентов")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("wave", help="создать волну или пробу")
    start.add_argument("--agents", type=int, required=True, choices=range(1, 33), metavar="1..32")
    start.add_argument("--input-kb", type=int, default=INPUT_KB, choices=range(10, 601), metavar="10..600")
    start.add_argument("--probe", action="store_true", help="короткая проба одновременного запуска")
    commands.add_parser("report", help="посчитать замер и записать RESULT.md")
    args = parser.parse_args(argv)
    code = wave(args.agents, args.input_kb, args.probe) if args.command == "wave" else report()
    OUT.mkdir(exist_ok=True)
    (OUT / "last.txt").write_text("\n".join(_printed) + "\n", encoding="utf-8")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
