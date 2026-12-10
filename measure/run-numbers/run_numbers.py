"""Числа из прошлых прогонов пакета test-skills: сколько шли шаги, какого они размера, что накопилось.

    python run_numbers.py                                    искать прогоны в папке, где лежит этот комплект
    python run_numbers.py <папка проекта> [ещё папки]        искать в названных папках
    python run_numbers.py <папки> --package <папка пакета>   ещё проверить, остался ли в пакете tools/__pycache__

Печатает и пишет в RESULT.md рядом с собой ТОЛЬКО числа и названия шагов пакета: ни текстов, ни номеров
требований, ни путей, ни имён проектов и моделей. Прогоны только читает. Только стандартная библиотека Python 3.11,
без сети.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import glob
import json
import os
import re
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULT = HERE / "RESULT.md"
EMPTY = "—"
SHOWN = 6  # runs shown in detail, newest first
DEPTH = 5
SKIP_DIRS = {".git", ".gradle", ".idea", ".m2", ".venv", "venv", "node_modules", "target", "build", "__pycache__"}
CODE_FILE = re.compile(r"\.(java|kt|py|ts|js|go|cs|html|vue|tsx)\b")
ROLES = {
    "context-marker": "разметка",
    "tc-generator": "генератор кейсов",
    "tc-reviewer": "ревью кейсов",
    "tc-to-autotest": "генератор автотестов",
    "autotest-reviewer": "ревью автотестов",
}
MANUAL = (
    "Прогон с автотестами на Java: на шаге «ревью автотестов» программа сжимала историю сессии (да/нет/не видел)",
    "После крупного шага в новой сессии программа показала, занято тыс. токенов (число)",
    "Это был шаг номер (из таблицы «Шаги модели»)",
    "Шаг «генератор кейсов»: всех выходных токенов по счётчику программы (число или «не видно»)",
    "Из них раздумья (число или «не видно»)",
    "Генератор кейсов писал свой скрипт, чтобы собрать ответ (да/нет/не видел)",
)


def number(value, digits: int = 0) -> str:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return EMPTY
    return f"{value:.{digits}f}".replace(".", ",")


def load(path: str):
    with open(path, encoding="utf-8-sig") as stream:
        return json.load(stream)


def find_stores(paths: list[Path]) -> list[Path]:
    """Folders .pilot-runs under the given paths."""
    stores: set[Path] = set()
    for root in paths:
        root = root.resolve()
        if root.name == ".pilot-runs":
            stores.add(root)
            continue
        if root.parent.name == ".pilot-runs":
            stores.add(root.parent)
            continue
        base = len(root.parts)
        for folder, dirs, _files in os.walk(root):
            if ".pilot-runs" in dirs:
                stores.add(Path(folder) / ".pilot-runs")
            deep = len(Path(folder).parts) - base >= DEPTH
            dirs[:] = [] if deep else [d for d in dirs if d not in SKIP_DIRS and d != ".pilot-runs"]
    return sorted(stores)


def role_of(stage: str) -> str:
    head, _, tail = str(stage).partition(":")
    name = ROLES.get(head, "другой шаг")
    return name + (f", круг {tail[1:]}" if re.fullmatch(r"r\d+", tail) else "")


def section(text: str, name: str) -> str:
    return text.partition(f"\n## {name}\n")[2].partition("\n## ")[0]


def divergences(root: str, report: dict) -> dict | None:
    """How many «code vs requirement» lines and analyst questions the run produced (numbers only)."""
    canons = sorted(glob.glob(os.path.join(glob.escape(root), "published", "TCDOC-*.json")))
    if not canons:
        return None
    canon = load(canons[-1])
    to_source: dict = collections.defaultdict(set)
    for mapping in canon.get("source_to_canonical_mappings", []):
        for canonical in mapping["canonical_requirement_ids"]:
            to_source[canonical].add(mapping["source_requirement_id"])
    case_sources = {case["case_id"]: set().union(*[to_source[r] for r in case.get("requirement_ids", [])] or [set()])
                    for case in canon.get("test_cases", [])}
    questions_path = os.path.join(root, "questions-for-analyst.md")
    text = ""
    if os.path.exists(questions_path):
        with open(questions_path, encoding="utf-8-sig") as stream:
            text = stream.read()
    lines = [line for line in section(text, "Прочее").split("\n") if line.startswith("- ")]
    diverged = [line for line in lines if "требование ждёт" in line or CODE_FILE.search(line)]
    named = set(re.findall(r"SREQ-\d+", "\n".join(diverged)))
    asked = set((report.get("unconfirmed") or {}).get("requirements") or [])
    for canonical in (report.get("generator_questions") or {}).get("requirements") or []:
        asked |= to_source.get(canonical, set())
    on_questions = [case for case, sources in case_sources.items() if sources & asked]
    weight = {source: sum(1 for sources in case_sources.values() if source in sources) for source in asked}
    top5 = set(sorted(asked, key=lambda source: (-weight[source], source))[:5])
    asked_text = section(text, "Неясности в требованиях") + "\n" + section(text, "Вопросы генератора")
    row = {"requirements": len(canon.get("source_requirements", [])), "cases": len(case_sources),
           "diverged": len(diverged), "named": len(named), "asked": len(asked), "on_questions": len(on_questions),
           "on_top5": sum(1 for case in on_questions if case_sources[case] & top5),
           "question_lines": sum(1 for line in asked_text.split("\n") if "?" in line)}
    quarantine = report.get("quarantine")
    stats = report.get("execution_stats") or {}
    if quarantine is not None and stats.get("total"):
        failed_cases: set = set()
        for entry in quarantine:
            failed_cases.update(entry.get("failed_rows") or [])
            match = re.match(r"ASSERT-([A-Z0-9]+-\d+)", entry.get("ref") or "")
            if match:
                failed_cases.add("TC-" + match.group(1))
        red = set().union(*[case_sources.get(case, set()) for case in failed_cases] or [set()])
        row.update(tests=stats.get("total"), failed=stats.get("failed"), named_red=len(named & red),
                   named_green=len(named - red), red_unnamed=len(red - named))
    return row


def agent_gaps(root: str) -> list[float]:
    """Seconds between the last journal event of one command and the model request made by the next one."""
    path = os.path.join(root, "events.jsonl")
    if not os.path.exists(path):
        return []
    gaps, previous = [], None
    with open(path, encoding="utf-8-sig") as stream:
        for line in stream:
            try:
                event = json.loads(line)
                moment = dt.datetime.fromisoformat(event["observed_at"].replace("Z", "+00:00"))
            except (ValueError, KeyError, TypeError):
                continue
            if previous and event.get("event_type") == "MODEL_REQUESTED":
                gap = (moment - previous).total_seconds()
                # under 1.5 s: the same command wrote both events; over 10 min: a person was away
                if 1.5 <= gap <= 600:
                    gaps.append(gap)
            previous = moment
    return gaps


def one_run(root: str) -> dict | None:
    report_path = os.path.join(root, "report.json")
    if not os.path.exists(report_path):
        return None
    report = load(report_path)
    counts = report.get("counts") or {}
    commands = (report.get("calls") or {}).get("commands") or {}
    scan = [v for k, v in commands.items() if k.split()[-1] == "scan"]
    prepare = commands.get("api prepare") or {}
    steps = []
    for call in report.get("model_calls") or []:
        if call.get("by", "model") != "model":
            continue
        size_in = (call.get("input_bytes") or 0) + (call.get("role_bytes") or 0)
        size_out = call.get("output_raw_bytes") or call.get("output_bytes")
        seconds = call.get("step_sec") or call.get("journal_request_to_response_sec")
        steps.append({"role": role_of(call.get("stage", "")), "min": seconds / 60 if seconds else None,
                      "in_kb": size_in / 1024 if size_in else None,
                      "tokens": call["tokens_est"] / 1000 if call.get("tokens_est") else None,
                      "out_kb": size_out / 1024 if size_out else None, "fits": call.get("fits")})
    adapter = str((report.get("environment") or {}).get("adapter") or "").split(":")[0]
    level = (report.get("test_level") or {}).get("value")
    try:
        extra = divergences(root, report)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        extra = None
    return {
        "started": str(report.get("started_at") or ""),
        "autotests": bool(counts.get("automation")),
        "build": adapter if re.fullmatch(r"[a-z]{2,10}", adapter) else EMPTY,
        "stand": EMPTY if not counts.get("automation") else {"in-process": "нет", "stand": "да"}.get(level, EMPTY),
        "requirements": counts.get("requirements"), "cases": counts.get("cases"),
        "minutes": report["duration_sec"] / 60 if report.get("duration_sec") else None,
        "model_minutes": sum(s["min"] or 0 for s in steps) or None,
        "scan_ms": scan[0].get("ms") / scan[0].get("count") if scan and scan[0].get("count") else None,
        "prepare_ms": prepare.get("ms") / prepare["count"] if prepare.get("count") else None,
        "steps": steps, "diverged": extra, "gaps": agent_gaps(root),
    }


def manual_values() -> dict[str, str]:
    values = {name: EMPTY for name in MANUAL}
    if RESULT.exists():
        for line in RESULT.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            for name in MANUAL:
                if line.startswith(f"- {name}:"):
                    values[name] = line[len(name) + 3:].strip() or EMPTY
    return values


def render(per_project: list[int], runs: list[dict], unreadable: int, cache: str) -> list[str]:
    shown = runs[:SHOWN]
    sizes = sorted(per_project, reverse=True)
    listed = ", ".join(map(str, sizes[:15])) + (f"; остальные проекты ({len(sizes) - 15}) — не больше {sizes[15]}" if len(sizes) > 15 else "")
    lines = ["# Числа из прошлых прогонов (только числа)", "",
             "## Сколько прогонов копится", "",
             f"- Проектов с прогонами: {len(per_project)}",
             f"- Прогонов всего: {sum(sizes)}; по проектам: {listed or EMPTY}",
             f"- Из них с отчётом: {len(runs)}" + (f"; отчёт не прочитался: {unreadable}" if unreadable else ""),
             f"- С автотестами: {sum(1 for r in runs if r['autotests'])}", "",
             f"## Прогоны (последние {len(shown)}, новые сверху)", "",
             "| прогон | автотесты | сборка | отдельный стенд | требований | кейсов | всего, мин | модель, мин | scan, мс |",
             "|---|---|---|---|---|---|---|---|---|"]
    for index, run in enumerate(shown, 1):
        lines.append(f"| {index} | {'да' if run['autotests'] else 'нет'} | {run['build']} | {run['stand']} | "
                     f"{number(run['requirements'])} | {number(run['cases'])} | {number(run['minutes'])} | "
                     f"{number(run['model_minutes'])} | {number(run['scan_ms'])} |")
    lines += ["", "## Шаги модели", "",
              "| номер | прогон | шаг | мин | вход, КБ | вход, тыс. токенов (оценка пакета) | ответ, КБ | влез в бюджет |",
              "|---|---|---|---|---|---|---|---|"]
    step_number = 0
    for index, run in enumerate(shown, 1):
        for step in run["steps"]:
            step_number += 1
            fits = {True: "да", False: "нет"}.get(step["fits"], EMPTY)
            lines.append(f"| {step_number} | {index} | {step['role']} | {number(step['min'], 1)} | {number(step['in_kb'])} | "
                         f"{number(step['tokens'])} | {number(step['out_kb'])} | {fits} |")
    lines += ["", "## Расхождения «код — требование» и вопросы аналитику", "",
              "| прогон | требований | кейсов | расхождений | названо требований | требований с вопросом | кейсов на вопросах "
              "| из них на пяти тяжёлых | строк вопросов | тестов | упало | названо и упало | названо, не упало | упало, не названо |",
              "|" + "---|" * 14]
    keys = ("requirements", "cases", "diverged", "named", "asked", "on_questions", "on_top5", "question_lines",
            "tests", "failed", "named_red", "named_green", "red_unnamed")
    with_numbers = [(i, r["diverged"]) for i, r in enumerate(runs, 1) if r["diverged"]]
    for index, row in with_numbers[:SHOWN]:
        lines.append(f"| {index} | " + " | ".join(number(row.get(k)) for k in keys) + " |")
    if with_numbers:
        total = " | ".join(number(sum(row.get(k) or 0 for _, row in with_numbers)) for k in keys)
        lines.append(f"| всего по {len(with_numbers)} | {total} |")
        counts = [row["diverged"] for _, row in with_numbers]
        lines += ["", f"- Расхождений на прогон, медиана: {number(statistics.median(counts), 1)}; "
                      f"прогонов без расхождений: {sum(1 for c in counts if not c)}"]
    gaps = [g for r in runs for g in r["gaps"]]
    prepare = [r["prepare_ms"] for r in runs if r["prepare_ms"]]
    lines += ["", "## Прочее из файлов прогонов", ""]
    if gaps:
        lines.append(f"- Пауза между командами пакета (ход агента вместе с запуском команды), с: медиана "
                     f"{number(statistics.median(gaps), 1)}, от {number(min(gaps), 1)} до {number(max(gaps), 1)}, замеров {len(gaps)}")
    else:
        lines.append("- Пауза между командами пакета: —")
    lines += [f"- Команда prepare в среднем, мс: {number(statistics.mean(prepare)) if prepare else EMPTY}",
              f"- В папке пакета есть tools/__pycache__ (да/нет): {cache}", "",
              "## Вписывает человек (только число или да/нет; чего не видели — оставьте прочерк)", ""]
    lines += [f"- {name}: {value}" for name, value in manual_values().items()]
    return lines


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="Числа из прошлых прогонов пакета")
    parser.add_argument("folders", nargs="*", help="папки проектов, где запускали пакет")
    parser.add_argument("--package", help="папка пакета test-skills (в ней лежат tools и contracts)")
    args = parser.parse_args()
    paths = [Path(p) for p in args.folders] or [HERE.parent]
    for path in paths:
        if not path.is_dir():
            raise SystemExit(f"Нет такой папки: {path}")
    stores = find_stores(paths)
    per_project, runs, unreadable = [], [], 0
    for store in stores:
        folders = [f for f in sorted(store.iterdir())
                   if f.is_dir() and ((f / "run-manifest.json").exists() or (f / "events.jsonl").exists())]
        if not folders:
            continue
        per_project.append(len(folders))
        for folder in folders:
            try:
                run = one_run(str(folder))
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                unreadable += 1
                continue
            if run:
                runs.append(run)
    if not per_project:
        raise SystemExit("Прогонов не нашлось (папок .pilot-runs). Назовите папку проекта, где запускали пакет:\n"
                         "python run_numbers.py <папка проекта>")
    runs.sort(key=lambda r: r["started"], reverse=True)
    cache = EMPTY
    if args.package:
        tools = Path(args.package) / "tools"
        if tools.is_dir():
            cache = "да" if (tools / "__pycache__").is_dir() else "нет"
        else:
            print("В папке пакета нет подпапки tools — строку про __pycache__ оставляю пустой.")
    lines = render(per_project, runs, unreadable, cache)
    RESULT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\nЗаписано: {RESULT}")


if __name__ == "__main__":
    main()
