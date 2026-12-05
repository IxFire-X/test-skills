"""The texts of a delivery the user approved, word for word: two of v0.8 (02.12, items 18 and 19), of v0.9 (03.12) the recovery
after a cut and what the pack does not catch, the file of a closed attempt in the two guides and what a terminal transition asks for in USAGE."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REVIEW_MODEL = (
    "**Сильную модель для ревью.** Слабая модель пропускает больше ошибок в кейсах: на наших прогонах она нашла меньше половины "
    "подложенных ошибок, сильная — девять из десяти. Если CLI позволяет выбрать модель проверяющего, выберите самую сильную."
)
FAILED_TEST = (
    "В прогоне с автотестами упавший тест — находка, а не сбой пакета: разберите каждое падение (`report.md`, раздел «Находки»). "
    "Чаще это расхождение приложения с требованиями, но бывают и ошибки самих тестов — такой тест исправьте или уберите из сборки."
)


RECOVERY = (
    "Прогон восстанавливается после обрыва процесса: журнал заменяется целиком — остаётся прежний или новый, а отставшую на одну "
    "запись голову журнала допишет следующая пишущая команда."
)

BOUNDARY = (
    "Чего пакет не ловит. Папка прогона защищена согласованностью: отпечатки без ключа и без внешней точки. Тот, кто может "
    "писать в эту папку, может переписать прогон целиком или убрать конец журнала вместе с его головой — пакет этого не увидит. "
    "Что ревью независимое, говорит программа-агент; отчёт о тестах приносит человек."
)


CLOSED_ROW = "| `closure/<attempt_id>/terminal.json` | итоговый статус закрытой попытки — раздел `result` |"
CLOSED_MODE_B = "итог попытки в `closure/<attempt_id>/terminal.json` (раздел `result`)"
TRANSITION = (
    "Terminal transition требует опубликованный `closure/<attempt_id>/terminal.json` с разделом `finalization` (запись и чтение "
    "обратно — одна публикация), но этот раздел может иметь `valid=false`; тогда terminal reason — `FINALIZATION_INVALID`."
)


def _section(name: str, title: str) -> str:
    text = (ROOT / name).read_text(encoding="utf-8")
    return text.split(f"\n## {title}\n", 1)[1].split("\n## ", 1)[0]


def test_the_readme_asks_for_a_strong_review_model_right_after_the_program_with_a_model() -> None:
    items = _section("README.md", "Что лучше иметь для гладкого запуска").strip().split("\n\n")[0].split("\n- ")
    assert items[0].startswith("- **Программу с доступом к модели**") and " ".join(items[1].split()) == REVIEW_MODEL


def test_the_readme_says_how_a_cut_command_is_recovered() -> None:
    assert " ".join(_section("README.md", "Если команду оборвали").split()).startswith(RECOVERY + " Крах операционной системы")


def test_the_readme_names_what_the_pack_does_not_catch_after_the_recovery() -> None:
    paragraphs = [" ".join(item.split()) for item in _section("README.md", "Если команду оборвали").strip().split("\n\n")]
    assert paragraphs[1] == BOUNDARY


def test_the_guides_name_the_file_of_a_closed_attempt() -> None:
    assert f"\n{CLOSED_ROW}\n" in (ROOT / "HOW-TO-USE.md").read_text(encoding="utf-8")
    assert CLOSED_MODE_B in (ROOT / "HOW-TO-USE-MODE-B.md").read_text(encoding="utf-8")


def test_the_usage_says_what_a_terminal_transition_asks_for() -> None:
    assert TRANSITION in " ".join((ROOT / "USAGE.md").read_text(encoding="utf-8").split())


def test_the_mode_b_text_says_a_failed_test_is_a_finding_where_the_result_is_read() -> None:
    assert f"\n\n{FAILED_TEST}\n\n" in _section("HOW-TO-USE-MODE-B.md", "0. С чего начать").split("**Как читать итог.**", 1)[1]
