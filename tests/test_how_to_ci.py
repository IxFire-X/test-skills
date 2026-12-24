"""C20 step 1: the guide says that the build may run in the CI of the project — what the package takes of such a run (the same command, the files of materialize,
the reports in ``report_location``, fresher than materialize) and what it does not do.  The refusals the paragraph names are held in test_p4_ingest."""
from __future__ import annotations

from pathlib import Path

GUIDE = (Path(__file__).resolve().parent.parent / "HOW-TO-USE-AUTOTESTS.md").read_text(encoding="utf-8")


def test_the_guide_says_the_build_may_run_in_the_ci() -> None:
    paragraph = next(line for line in GUIDE.splitlines() if line.startswith("**Сборку можно выполнить в вашем CI.**"))
    for words in ("та же команда, что напечатал `materialize`", "без него отчёт Maven или pytest пакет не примет", "у Gradle слова нет", "закоммитьте их, не правя",
                  "`report_location`", "свежее `materialize`", "`INGEST_REPORT_STALE`", "Пакет CI не настраивает и не запускает"):
        assert words in paragraph, words
