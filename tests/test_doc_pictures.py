"""B30: the package does not read the pictures of the requirements and says so — in ``ready`` and ``scan``, in the report and in the questions to the analyst."""
from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from tools import ready, run_pipeline

PICTURES = "docs:pictures"


def _module():
    from tools import doc_pictures  # inside: on the base the tests of ready, scan and the report are red for what they say, not for the import

    return doc_pictures


def _found(text: str):
    return _module().look("docs/r.md", text)


@pytest.mark.parametrize("text, lines", [
    ("![Форма](x.png)", [1]),
    ("a\n![a][img]\n\n[img]: x.png", [2]),
    ('<img width="3" src="x.png">', [1]),
    ("![a](x.png) и ![b](y.png)", [1, 1]),
    ("```\n![a](x.png)\n```\n`![b](y.png)`", []),
    ("[![build](https://ci/badge.svg)](https://ci)\n[![a][i]][l]\n<a href=\"u\"><img src=\"b.png\"></a>", []),
    ("[текст](x.png) и <image>", []),
    ("```x``` — пример\n![a](x.png)", [2]),
    ('текст\n<img src="x.png"\nstyle="width:6in" />\n<IMG\nsrc="y.png">', [2, 4]),
    ('<img src="x.png"\n\nконец абзаца > и ещё', []),
    ("![[форма.png]] и ![[схема.svg|300]], ![[Заметка]]", [1, 1]),
    ("![форма]\n![нет такой]\n[![знак]](https://ci)\n\n[форма]: x.png\n[знак]: b.svg", [1]),
    ("[![Экран](img/pay-small.png)](img/pay.png)", [1]),  # a thumbnail that leads to the picture is one; a badge leads to a page
    ('<a href="media/full.PNG?raw=true"><img src="media/small.png"></a>', [1]),
    ("[![a][s]][f]\n\n[s]: s.png\n[f]: full.jpg", [1]),
])
def test_what_counts_as_a_picture(text: str, lines: list[int]) -> None:
    assert _found(text).lines == lines


@pytest.mark.parametrize("text, lost", [
    ("![Рис. 1](x.png)\nсм. рис. 3", ["3"]),
    ("![](x.png)\n**Рис. 1.** Форма\nсм. рис. 1 и на рисунке 2", ["2"]),
    ("см. рисунок 4", ["4"]),
    ("![](x.png)\nсм. рис. 3", []),  # no picture has a number: the numbers are not judged
    ('<img alt="Рис. 1"\nsrc="x.png"> см. рис. 2', ["2"]),
    ("![Рис. 1](x.png)\nКрис. 3 порции, `рис. 9`, рис. 1.", []),
])
def test_a_figure_named_without_its_picture(text: str, lost: list[str]) -> None:
    assert [number for _line, number in _found(text).lost] == lost


def test_a_picture_held_as_data_is_weighed() -> None:
    found = _found("![](data:image/png;base64," + "A" * 4000 + ")\n\n![x][i]\n\n[i]: <data:image/png;base64," + "B" * 2000 + ">")
    assert found.lines == [1, 3] and 6000 < found.data_bytes < 6100


def test_the_weight_of_a_picture_held_as_data_is_said() -> None:
    message = _module().message(_found("![](data:image/png;base64," + "A" * 2000 + ")"))
    assert "Картинка внутри текста (3 КБ) уходит в модель буквами" in message and "картинок: 1" in message, message


def test_a_link_to_a_file_is_looked_at_only_inside_the_project(tmp_path: Path) -> None:
    (tmp_path / "docs" / "img").mkdir(parents=True)
    (tmp_path / "docs" / "img" / "a b.png").write_bytes(b"x")
    text = "![](img/a%20b.png)\n![](img/none.png)\n![](../../out.png)\n![](https://host/x.png)\n![](C:/x.png)\n![](/docs/img/none.png)"
    assert _module().look("docs/r.md", text, tmp_path).gone == [2, 6]


def test_one_line_for_a_document_however_many_pictures() -> None:
    text = "\n".join(f"![]({number}.png)" for number in range(40))
    message = _module().message(_found(text))
    assert message.startswith("В документе картинок: 40 (docs/r.md, строки 1, 2, 3 и ещё 37) — пакет их не читает:"), message


def _project(tmp_path: Path, text: str) -> Path:
    project = tmp_path / "project"
    (project / "docs").mkdir(parents=True)
    (project / "docs" / "r.md").write_bytes(text.encode("utf-8"))
    (project / "docs" / "x.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    return project


def _rows(project: Path) -> list[dict]:
    return ready.check(project, ["docs/r.md"])["checks"]


def _scan(capsys: pytest.CaptureFixture[str], project: Path) -> str:
    assert run_pipeline.main(["scan", "--project", str(project), "--docs", "docs/r.md", "--profile", "cases-only-v1", "--accept-self-review"]) == 0
    return capsys.readouterr().out


def test_ready_and_scan_say_the_pictures_and_the_figure_that_is_not_there(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path, "# Заказ\n\nФорма заказа ![Рис. 1](x.png), см. рис. 3.\n")
    row = next(row for row in _rows(project) if row["id"] == PICTURES)
    assert row["level"] == "WARN" and "картинок: 1 (docs/r.md, строка 3)" in row["message"] and "называет рис. 3" in row["message"], row
    assert "текстом под картинкой" in row["fix"], row
    out = _scan(capsys, project)
    assert "пакет их не читает" in out and "называет рис. 3" in out and "впишите такие правила" in out and ".;" not in out, out


def test_a_document_without_pictures_gets_no_new_line(tmp_path: Path) -> None:
    project = _project(tmp_path, "[![build](https://ci/a.svg)](u)\n[![cov](https://ci/b.svg)](u)\n[![v](https://ci/c.svg)](u)\n\nПоле «имя» обязательно.\n")
    assert [row for row in _rows(project) if row["id"] == PICTURES] == []


@pytest.mark.parametrize("name, head", [("r.docx", None), ("r.pdf", b"%PDF-1.7\n\xe2\xe3\xcf\xd3"), ("r.png", b"\x89PNG\r\n\x1a\n\xff")])
def test_a_document_that_is_no_text_is_told_the_way_out(tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str, head: bytes | None) -> None:
    project = _project(tmp_path, "# Заказ\n")
    if head is None:
        with zipfile.ZipFile(project / "docs" / name, "w") as archive:
            archive.writestr("word/document.xml", b"\xff\xfe<w/>")
    else:
        (project / "docs" / name).write_bytes(head)
    row = next(row for row in ready.check(project, [f"docs/{name}"])["checks"] if row["level"] == "STOP" and "не текст" in row["message"])
    assert "Word" in row["message"] and "Markdown" in row["fix"], row


def test_the_reader_of_the_marking_says_the_same_of_a_file_that_is_no_text(tmp_path: Path) -> None:
    from tools.build_context import build_context  # inside: the second reader of --docs, its own refusal

    project = _project(tmp_path, "# Заказ\n")
    (project / "docs" / "r.pdf").write_bytes(b"%PDF-1.7\n\xff")
    with pytest.raises(ValueError, match="не текст .*Markdown"):
        build_context(project, [Path("docs/r.pdf")])


def test_a_text_in_another_encoding_keeps_its_words(tmp_path: Path) -> None:
    project = _project(tmp_path, "# Заказ\n")
    (project / "docs" / "r.md").write_bytes("Заказ".encode("cp1251"))
    assert any("не в UTF-8" in row["message"] for row in _rows(project) if row["level"] == "STOP")


@pytest.mark.parametrize("data", [True, False], ids=["pictures-in-the-text", "a-large-text"])
def test_a_document_over_the_batch_is_told_what_to_take_out(tmp_path: Path, data: bool) -> None:
    project = _project(tmp_path, "# Заказ\n\n" + ("![](data:image/png;base64," + "A" * 400_000 + ")\n" if data else "слово\n" * 60_000))
    row = next(row for row in _rows(project) if row["level"] == "STOP" and "больше пачки" in row["message"])
    assert ("context_batch_bytes" in row["fix"]) is not data and ("картинок внутри текста" in row["fix"]) is data, row


def test_the_report_and_the_questions_name_the_pictures(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path, "# Заказ\n\nЗаказ создаётся по кнопке ![Рис. 1](x.png), см. рис. 3.\n")
    run = next(line for line in _scan(capsys, project).splitlines() if line.startswith("run_id: ")).split()[1]
    assert run_pipeline.main(["report", "--project", str(project), "--run", run]) == 0
    root = project / ".pilot-runs" / run
    report, questions = (root / "report.md").read_text(encoding="utf-8"), (root / "questions-for-analyst.md").read_text(encoding="utf-8")
    assert "Картинки в требованиях: 1, пакет их не читал" in report and "docs/r.md" not in report.split("Картинки в требованиях")[1].splitlines()[0]
    assert "## Картинки в требованиях" in questions and "docs/r.md, строка 3: картинку пакет не читает" in questions and "названо «рис. 3», а картинки нет" in questions
    assert "вопросов нет" not in questions, questions
