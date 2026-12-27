"""The documents a person names with ``--docs``: a path of a flag is of this machine and inside the project, a folder of OpenSpec is the files it stands for, their limits,
and the way out for a document the inventory leaves out (``task_doc_fix``).

Not here: the bytes of a document and its sections (``run_scan``), its requirements and what the paths of OpenSpec mean for a run (``build_context``)."""
from __future__ import annotations

import re
from pathlib import Path

from tools.command_text import HostStop
from tools.confined_output import is_reparse as _is_reparse
from tools.output_guard import local_path_text
from tools.scan_rules import SECRET_DIRS
from tools.secret_rules import secret_rule
from tools.stack_catalog import inside_unlinked, walk_confined

ROOT = Path(__file__).resolve().parents[1]

_DOCS_MAX_FILE = 256 * 1024
_DOCS_MAX_TOTAL = 1024 * 1024
DOCS_MAX_FILE, DOCS_MAX_TOTAL = _DOCS_MAX_FILE, _DOCS_MAX_TOTAL  # the envelope of ``build_context`` keeps the same two
_OPENSPEC_PATH = re.compile(r"^openspec/(?:(specs)/(.+)|changes/([^/]+)/specs/(.+))/spec\.md$")
OPENSPEC_PATH = _OPENSPEC_PATH  # a spec or a delta of OpenSpec (public: the other modules of the package do not take the private name)
_OPENSPEC_FOLDER = re.compile(r"^openspec/(?:specs(?:/.+)?|changes/(?!archive$)([^/]+)|changes/archive/[^/]+)$")


def openspec_dir_files(folder: str, found: list[str]) -> list[str] | None:
    """The ``found`` files a folder of ``--docs`` stands for: the ``spec.md`` of ``openspec/specs[/<area>]``, the deltas (and the
    proposal, design, tasks as context) of ``openspec/changes/<name>``, all the deltas of ``openspec/changes/archive/<name>``.
    ``None``: the folder is none of these."""
    match = _OPENSPEC_FOLDER.fullmatch(folder)
    if not match:
        return None
    context = {f"{folder}/{name}.md" for name in ("proposal", "design", "tasks")} if match.group(1) else set()
    return [path for path in found if path in context or path.endswith("/spec.md") and (_OPENSPEC_PATH.fullmatch(path) or path.startswith(folder + "/specs/"))]


def docs_over_limit(sizes: list[int], named: tuple[int, ...] | list[int] = ()) -> bool:
    """The ``sizes`` of the files of folders beyond the limit of a file (256 KiB), with the ``named`` files beyond that of all (1 MiB)."""
    return max(sizes, default=0) > _DOCS_MAX_FILE or sum(sizes) + sum(named) > _DOCS_MAX_TOTAL


def _confined(project: Path, candidate: Path) -> Path:
    if (resolved := inside_unlinked(project, candidate)) is None:
        raise ValueError("outside the project or through a link")
    return resolved


def _local_input(raw: str, flag: str) -> None:
    """A path of a scan flag on a share or a device is refused by its text, before anything resolves or opens it."""
    if not local_path_text(str(raw)):
        raise HostStop("SNAPSHOT_DOCS", f"{raw}: не локальный путь (UNC или устройство)" if flag == "--docs" else f"{flag.removeprefix('--')} path is not a local path: {raw}",
                       fix=f"укажите {flag} путём внутри проекта, не UNC и не путём устройства")


def expand_docs(project: Path, docs: list[str] | None) -> list[str]:
    """``--docs`` with each folder replaced by the files it stands for (``openspec_dir_files``), once at the start of a scan;
    every reader of the request then sees files.  The walk is of the one named folder: no link, no reparse point (checked before it is
    entered or listed), inside the project; the bytes are read later by ``_input_files`` and every file must be of the inventory."""
    root, expanded, sized, named = project.resolve(), [], {}, []
    for raw in docs or []:
        _local_input(raw, "--docs")  # a share or a device is never looked at
        candidate = Path(raw)
        path = candidate if candidate.is_absolute() else project / candidate
        try:
            confined = _confined(project, path)  # first: a path outside the project is not looked at (no type, no size), _input_files refuses it
        except ValueError:
            expanded.append(raw)
            continue
        if not path.is_dir():  # a file (maybe path#Section): _docs_entries reads it
            expanded.append(raw)
            if "#" not in raw and path.is_file() and not _is_reparse(path):  # a section is counted later, by what it holds; a link is refused by _input_files
                named.append(confined)
            continue
        found: list[str] = []
        files = None
        folder = confined.relative_to(root).as_posix()
        if openspec_dir_files(folder, []) is not None and not _is_reparse(path):  # the rule of the folder and the link first: no walk of what is no folder of OpenSpec
            for current, dirs, names, _links in walk_confined(confined):
                dirs[:] = sorted(dirs)
                found += [(current / name).relative_to(root).as_posix() for name in sorted(names)]
            files = openspec_dir_files(folder, found)
        above, nested, inside = f"{folder}/".partition("/openspec/")
        if not files and nested:
            raise HostStop("SNAPSHOT_DOCS", f"{raw}: openspec/ лежит не в корне проекта",
                           fix=f"папку OpenSpec код раскрывает только из корня: назовите проектом папку {above} (--project), а в --docs — {f'openspec/{inside}'.rstrip('/')}")
        if not files:
            raise HostStop("SNAPSHOT_DOCS", f"в папке {raw} нет файлов OpenSpec для прогона (или это не папка, которую код раскрывает)", cause="folder",
                           fix="папкой в --docs можно назвать openspec/specs, openspec/specs/<область>, openspec/changes/<имя> или openspec/changes/archive/<имя>; остальное — файлами")
        sized.update((str(root / name), (root / name).stat().st_size) for name in files)
        expanded += files
    if sized:  # the total is for the files a folder brings, with the files named beside it: a large document without a folder has its own stop (CONTEXT_TASK_DOCUMENT_TOO_LARGE)
        rest = [item.stat().st_size for item in dict.fromkeys(named) if str(item) not in sized]
        if docs_over_limit(list(sized.values()), rest):
            raise HostStop("NEED_DOCS_LIMIT", f"документы --docs: {len(sized) + len(rest)} файл(ов), {sum(sized.values()) + sum(rest)} байт — предел 256 КиБ на файл папки и 1 МиБ на все")
    return list(dict.fromkeys(expanded))


def _scan_skill_pack_root(project: Path) -> Path | None:
    try:
        ROOT.resolve().relative_to(project.resolve())
    except ValueError:
        return None
    return ROOT


TASK_DOC_FIX = ("документ задачи должен лежать внутри проекта, вне исключённых папок (.git, build, node_modules и т. п.), "
                "быть текстом без секретов и не лежать в самом пакете: перенесите его или уберите названную причину")
_NAME_RULES = {"secret-filename-v1": "secret-filename", "secret-directory-v1": "secret-directory", "filename-dotenv-v1": "dotenv-name", "private-extension-v1": "private-extension"}


def _secret_word(stem: str) -> str:
    """The word of a file name the rule ``secret-filename-v1`` takes for a secret, as it stands in the name: one part, else two joined by their own separator
    (cut at «. _ -», a blank and a bracket), that the rule alone refuses — asked of the rule itself, so the words are never listed here twice."""
    parts = list(re.finditer(r"[^ ()._-]+", stem))
    for size in (1, 2):  # a single part first: «auth-credentials» is «credentials», «api_key» only as two
        for start in range(len(parts) - size + 1):
            word = stem[parts[start].start():parts[start + size - 1].end()]
            if (found := secret_rule(Path(word + ".md"), b"")) and found[0] == "secret-filename-v1":
                return word
    return "secret"


def _name_fix(cause: str, path: str) -> str:
    """The way out for a document the inventory leaves out by the name or the place of its file (the rule is the inventory's, the words are the same rule's)."""
    if cause == "secret-filename":
        word = _secret_word(Path(path).stem)
        return (f"в имени файла слово «{word}»: оно похоже на файл с секретами, и такие файлы пакет модели не отдаёт; переименуйте документ без этого слова, "
                "содержимое пакет проверяет отдельно")
    if cause == "secret-directory":
        folder = next((part for part in path.split("/")[:-1] if part.casefold() in SECRET_DIRS), "")
        return f"документ лежит в папке «{folder}», которую пакет считает хранилищем секретов и модели не отдаёт: перенесите документ из этой папки"
    if cause == "dotenv-name":
        return "имя файла начинается или кончается на .env, как у файла настроек, и пакет модели такие файлы не отдаёт: переименуйте документ (например, requirements.md)"
    return "расширение файла такое же, как у ключей и сертификатов, и пакет модели такие файлы не отдаёт: сохраните документ как .md или .txt"


def task_doc_cause(note: str) -> str:
    """The cause of a refusal by the name or the place of the file (the key of ``fixes.TASK_DOC_REASONS``) out of the text that names the rule, or ""."""
    found = re.search(r"правилом ([a-z0-9-]+)", note)
    return _NAME_RULES.get(found.group(1), "") if found else ""


def task_doc_fix(path: str, note: str = "") -> str:
    """The fix of TASK_DOC_OUTSIDE_CONTEXT; ``note`` is the text of the refusal, that names the rule the inventory left the document out by."""
    cause = task_doc_cause(note)
    fix = _name_fix(cause, path) if cause else TASK_DOC_FIX
    return fix + ("; файл взят из папки в --docs? назовите области файлами, без этого" if path.startswith("openspec/") else "")


# Public names: the same objects under names without an underscore.
confined = _confined
local_input = _local_input
scan_skill_pack_root = _scan_skill_pack_root
