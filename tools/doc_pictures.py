"""B30: the package does not read the pictures of the requirements, so it says so — a rule shown only on a picture gets no case.  Only the text of the documents is looked at:
no picture is opened, no address is asked, and whether the file of a link is there is looked at only inside the project and through no link.  A picture that is itself a
link (a badge of a build) is none.  A line is the line of the document."""
from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, Mapping, Sequence
from urllib.parse import unquote

from tools.confined_output import is_reparse
from tools.doc_sections import code_blocks
from tools.output_guard import OutputRefused, project_path
from tools.secret_rules import shown_word

HEADING = "## Картинки в требованиях"
FIX = "впишите такие правила текстом под картинкой и повторите"
FIX_LOST = "добавьте картинку или впишите то, что на ней, текстом и повторите"
NOT_TEXT_FIX = "сохраните содержимое как Markdown или обычный текст и назовите в --docs этот файл"
_BINARY = (b"PK\x03\x04", b"%PDF", b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"\xd0\xcf\x11\xe0")  # Word, PDF, a picture
_MARKDOWN = re.compile(r"!\[([^\]\n]{0,500})\]([(\[])")
_SHORT = re.compile(r"!\[([^\]\[\n]{1,500})\](?![(\[:\]])")  # ``![name]`` with its address in a line ``[name]: …``
_EMBED = re.compile(r"!\[\[([^\]\[\n|#]{1,300}\.(?:png|jpe?g|gif|svg|webp|bmp|tiff?))(?:[|#][^\]\[\n]{0,300})?\]\]", re.IGNORECASE)  # of Obsidian: the file lies anywhere
_OPEN_TAG = re.compile(r"<img\b[^<>]*$", re.IGNORECASE)
_TAG = re.compile(r"<img\b([^<>]*)>", re.IGNORECASE)
_ATTRIBUTE = re.compile(r"""(?<![-\w])(src|alt)\s{0,5}=\s{0,5}(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""", re.IGNORECASE)
_LINK_BEFORE = re.compile(r"<a\b([^<>]*)>\s{0,20}$", re.IGNORECASE)
_HREF = re.compile(r"""(?<![-\w])href\s{0,5}=\s{0,5}(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""", re.IGNORECASE)
_PICTURE_FILE = re.compile(r"\.(?:png|jpe?g|gif|svg|webp|bmp|tiff?)(?:[?#]|\Z)", re.IGNORECASE)  # a link that leads to one: the picture before it is a thumbnail, no badge
_DEFINITION = re.compile(r"\s{0,3}\[([^\]\n]{1,200})\]:[ \t]{0,20}<?([^\s>]+)")
_CODE = re.compile(r"`[^`\n]*`")
_NUMBER = r"(?:рис\.|рисун(?:ок|ка|ку|ком|ке))[ \t]{0,3}(?:№[ \t]{0,3})?(\d{1,3}(?:\.\d{1,3}){0,3})"
_MENTION = re.compile(r"(?<![а-яёa-z])" + _NUMBER, re.IGNORECASE)
_CAPTION = re.compile(r"[ \t*_>#|]{0,8}" + _NUMBER, re.IGNORECASE)
_DEPTH_SCAN = 2000


@dataclass
class Document:
    path: str
    lines: list[int] = field(default_factory=list)  # a line for each picture
    data_bytes: int = 0  # of the pictures held in the text as data:
    lost: list[tuple[int, str]] = field(default_factory=list)  # a «рис. N» the document has no picture of
    gone: list[int] = field(default_factory=list)  # a link to a file that is not in the project


def not_text(data: bytes) -> bool:
    """A file of Word, a PDF or a picture: no encoding makes it a document."""
    return data.startswith(_BINARY)


def _visible(text: str) -> Iterator[tuple[int, str]]:
    """The lines outside fenced code, with the code in backticks taken out."""
    lines = text.split("\n")
    code = {number for first, last in code_blocks(lines)[0] for number in range(first, last + 1)}
    for number, line in enumerate(lines, 1):
        if number not in code:
            yield number, _CODE.sub(" ", line.rstrip("\r"))


def _whole_tags(lines: Sequence[tuple[int, str]]) -> Iterator[tuple[int, str]]:
    """*lines* with a tag ``<img`` that goes on below as one line, the one it begins on; what follows the tag stays on its own.  A tag nothing closes before a blank line is none."""
    held: list[tuple[int, str]] = []
    for number, line in lines:
        if held and (not line.strip() or number != held[-1][0] + 1 or line.find("<") >= 0 and not 0 <= line.find(">") < line.find("<")):
            yield from held
            held = []
        if held:
            head, closed, rest = line.partition(">")
            held.append((number, line))
            if not closed:
                continue
            yield held[0][0], " ".join([*(text for _at, text in held[:-1]), head + closed])
            number, line, held = number, rest, []
        if _OPEN_TAG.search(line):
            held = [(number, line)]
        else:
            yield number, line
    yield from held


def _closed(line: str, start: int, end: str, last: int) -> int:
    """Where the bracket opened before *start* closes; -1 where it does not (*last*: the last *end* of the line — without it a line of a thousand open ones is read a thousand times).
    A data: address holds no bracket and may be a megabyte long."""
    if start > last:
        return -1
    if end == "]":
        return line.find(end, start, start + 500)
    if line.startswith(("data:", "<data:"), start):
        return line.find(end, start)
    depth = 0
    for at in range(start, min(len(line), start + _DEPTH_SCAN)):
        if line[at] == "(":
            depth += 1
        elif line[at] == ")":
            if not depth:
                return at
            depth -= 1
    return -1


def _badge(line: str, at: int, definitions: Mapping[str, str]) -> bool:
    """Whether the picture that ends at *at* stands in a link that leads elsewhere than to a picture: «[![build](…/badge.svg)](…)»."""
    if not line.startswith(("](", "]["), at):
        return False
    close = line.find(")" if line[at + 1] == "(" else "]", at + 2, at + 2000)  # an address is short: a line of openings is no pass for each
    address = line[at + 2:close] if close >= 0 else ""
    address = definitions.get(address.casefold(), "") if line[at + 1] == "[" else address.strip().lstrip("<").split(" ", 1)[0].rstrip(">")
    return _PICTURE_FILE.search(address) is None


def _pictures(line: str, definitions: Mapping[str, str]) -> Iterator[tuple[int, int, str, str]]:
    """``(from, to, the words of the picture, its address)`` of each picture of a line."""
    last, done = {"(": line.rfind(")"), "[": line.rfind("]")}, 0
    for found in _MARKDOWN.finditer(line):
        alt, opening = found.group(1), found.group(2)
        if found.start() < done:
            continue  # inside the address of the picture before
        stop = _closed(line, found.end(), ")" if opening == "(" else "]", last[opening])
        done = max(done, stop + 1)
        if stop < 0 or (line[found.start() - 1:found.start()] == "[" and _badge(line, stop + 1, definitions)):
            continue  # no picture, or a badge: a picture that is a link
        target = line[found.end():stop].strip()
        if opening == "[":
            target = definitions.get((target or alt).casefold(), "")
        else:
            target = target[1:target.find(">")] if target.startswith("<") else target.split(" ", 1)[0]
        yield found.start(), stop + 1, alt, target
    for found in _SHORT.finditer(line):
        badge = line[found.start() - 1:found.start()] == "[" and _badge(line, found.end(), definitions)
        if found.start() >= done and not badge and (target := definitions.get(found.group(1).casefold())):
            yield found.start(), found.end(), found.group(1), target
    for found in _EMBED.finditer(line):
        yield found.start(), found.end(), "", ""
    for found in _TAG.finditer(line):
        attributes = {name.lower(): first or second or third for name, first, second, third in _ATTRIBUTE.findall(found.group(1))}
        link = _LINK_BEFORE.search(line[max(0, found.start() - 500):found.start()])
        href = _HREF.search(link[1]) if link else None
        if "src" in attributes and (not link or href and _PICTURE_FILE.search(next(filter(None, href.groups()), ""))):
            yield found.start(), found.end(), attributes.get("alt", ""), attributes["src"]


def _gone(project: Path, folder: str, target: str) -> bool:
    """The address names a file of the project that is not there; False where that cannot be told without looking outside it."""
    target = unquote(target.split("#", 1)[0].split("?", 1)[0]).replace("\\", "/")
    if not target or ":" in target or target.startswith("//"):
        return False
    relative = posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join(folder, target))
    if relative in (".", "..") or relative.startswith("../"):
        return False
    try:
        project_path(project, relative)
        here = project
        for part in relative.split("/"):
            here = here / part
            if is_reparse(here):
                return False
        return not here.is_file()
    except (OutputRefused, OSError, ValueError):
        return False


def look(path: str, text: str, project: Path | None = None) -> Document:
    """What one document says of pictures; the files of its links are looked at only where *project* is given."""
    lines = list(_whole_tags(list(_visible(text))))
    definitions = {found.group(1).casefold(): found.group(2) for _number, line in lines if (found := _DEFINITION.match(line))}
    result, numbers, mentions = Document(path), set(), []
    for number, line in lines:
        bare, at = [], 0
        for start, stop, alt, target in sorted(_pictures(line, definitions)):
            bare.append(line[at:max(at, start)])
            at = max(at, stop)
            result.lines.append(number)
            numbers.update(_MENTION.findall(alt))
            if target.startswith("data:"):
                result.data_bytes += len(target)
            elif project is not None and _gone(project, posixpath.dirname(path), target):
                result.gone.append(number)
        rest = " ".join([*bare, line[at:]])
        if caption := _CAPTION.match(rest):
            numbers.add(caption.group(1))
        mentions += [(number, found) for found in _MENTION.findall(rest)]
    if not result.lines:
        numbers = set()
    elif not numbers:
        return result  # no picture has a number: the numbers are not judged
    said: set[str] = set()
    result.lost = [(line, found) for line, found in mentions if found not in numbers and not (found in said or said.add(found))]
    return result


def of_documents(documents: Mapping[str, str], project: Path | None = None) -> list[Document]:
    """The documents that have something to say, by their path from the project root."""
    found = (look(path, text, project) for path, text in sorted(documents.items()))
    return [document for document in found if document.lines or document.lost]


def of_bytes(documents: Mapping[str, bytes | None]) -> list[Document]:
    """The same of the documents of a run as it read them (``requirement_lines.run_documents``); the CSV of the cases is no document."""
    return of_documents({path: data.decode("utf-8", "replace") for path, data in documents.items() if data is not None and not path.lower().endswith(".csv")})


def _where(lines: Sequence[int]) -> str:
    unique = sorted(set(lines))
    more = f" и ещё {len(unique) - 3}" if len(unique) > 3 else ""
    return f"{'строка' if len(unique) == 1 else 'строки'} {', '.join(str(line) for line in unique[:3])}{more}"


def message(document: Document) -> str:
    """One warning for a document, however many pictures."""
    name, parts = shown_word(document.path, "имя документа"), []
    if document.lines:
        parts.append(f"В документе картинок: {len(document.lines)} ({name}, {_where(document.lines)}) — пакет их не читает: правило, показанное только на картинке, в кейсы не попадёт.")
    if document.lost:
        parts.append(f"{name} называет {', '.join(f'рис. {number}' for _line, number in document.lost[:3])}, а такой картинки в нём нет.")
    if document.gone:
        parts.append(f"{name}: ссылка на картинку ведёт на файл, которого нет в проекте ({_where(document.gone)}).")
    if document.data_bytes:
        parts.append(f"Картинка внутри текста ({-(-document.data_bytes // 1000)} КБ) уходит в модель буквами: вынесите её в файл и оставьте ссылку.")
    return " ".join(parts)


def fix(document: Document) -> str:
    return FIX if document.lines else FIX_LOST


def report_line(found: Sequence[Document]) -> str | None:
    """The line of ``report.md``: a number, no path."""
    total = sum(len(document.lines) for document in found)
    return f"Картинки в требованиях: {total}, пакет их не читал — правила, показанные только на них, кейсами не проверены." if total else None


def with_questions(text: str, found: Sequence[Document], empty: str) -> str:
    """*text* (the questions to the analyst, *empty* where there are none) with the section of the pictures."""
    rows: list[str] = []
    for document in found:
        name = shown_word(document.path, "имя документа")
        if document.lines:
            rows.append(f"- {name}, {_where(document.lines)}: картинку пакет не читает. Есть ли на ней то, чего нет в тексте: обязательные поля, границы, тексты ошибок, неактивные кнопки?")
        rows += [f"- {name}, строка {line}: названо «рис. {number}», а картинки нет. Что на ней?" for line, number in document.lost[:20]]
    if not rows:
        return text
    head = "# Вопросы аналитику\n\n" if text == empty else text.rstrip("\n") + "\n\n"
    return head + "\n".join([HEADING, "", *rows]) + "\n"
