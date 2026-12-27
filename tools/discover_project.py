#!/usr/bin/env python3
"""Read-only deterministic inventory of runnable project modules."""
from __future__ import annotations
import fnmatch, hashlib, json, posixpath, re, tomllib, xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Collection, Iterable, Mapping, Sequence

if __package__:  # as ``init_skillsrc`` takes its neighbours: by package or by the folder of the tools
    from .clock import utc_now_z
else:
    from clock import utc_now_z

if __package__:
    from .stack_catalog import (
        walk_confined,
        GO_FRAMEWORK_MARKERS,
        GO_TEST_MARKERS,
        JAVA_FRAMEWORK_MARKERS,
        JAVA_TEST_MARKERS,
        JS_FRAMEWORK_MARKERS,
        JS_TEST_MARKERS,
        DOCUMENT_SUFFIXES,
        MANIFEST_LANGUAGES,
        WORKSPACE_MANIFESTS,
        NO_MANIFESTS,
        NO_RUNNABLE,
        PYTHON_FRAMEWORK_MARKERS,
        PYTHON_TEST_MARKERS,
        confined_files,
        is_ignored_dir,
        is_ignored_path,
        manifest_language,
        pack_copies,
        through_link,
    )
    from .schema_validation import StrictJsonError, loads_json_strict
    from .module_ids import legacy_module_id, module_id_for
    from .confined_output import is_reparse as _is_reparse, read_confined_bytes
else:
    from stack_catalog import (
        walk_confined,
        GO_FRAMEWORK_MARKERS,
        GO_TEST_MARKERS,
        JAVA_FRAMEWORK_MARKERS,
        JAVA_TEST_MARKERS,
        JS_FRAMEWORK_MARKERS,
        JS_TEST_MARKERS,
        DOCUMENT_SUFFIXES,
        MANIFEST_LANGUAGES,
        WORKSPACE_MANIFESTS,
        NO_MANIFESTS,
        NO_RUNNABLE,
        PYTHON_FRAMEWORK_MARKERS,
        PYTHON_TEST_MARKERS,
        confined_files,
        is_ignored_dir,
        is_ignored_path,
        manifest_language,
        pack_copies,
        through_link,
    )
    from schema_validation import StrictJsonError, loads_json_strict
    from module_ids import legacy_module_id, module_id_for
    from confined_output import is_reparse as _is_reparse, read_confined_bytes

MARKERS = {"python": (PYTHON_FRAMEWORK_MARKERS, PYTHON_TEST_MARKERS, "pip"), "java": (JAVA_FRAMEWORK_MARKERS, JAVA_TEST_MARKERS, "maven"), "typescript": (JS_FRAMEWORK_MARKERS, JS_TEST_MARKERS, "npm"), "go": (GO_FRAMEWORK_MARKERS, GO_TEST_MARKERS, "go-mod")}
# JUnit 4 in the same build — spring-boot-starter-test alone is then no proof of JUnit 5.
_JUNIT4_MARKERS = re.compile(r"junit-vintage-engine|<artifactid>\s*junit\s*</artifactid>|['\"]junit:junit[:'\"]")
SOURCE_SUFFIXES = {"python": frozenset({".py"}), "java": frozenset({".java", ".kt"}), "typescript": frozenset({".ts", ".tsx", ".js", ".jsx"}), "go": frozenset({".go"})}
NOT_THE_CODE = frozenset({"tests", "test", "testing", "docs", "doc", "documentation", "examples", "example", "samples", "scripts", "benchmarks", "benchmark", "tools", "ci", "migrations", "fixtures", "e2e"})
NOT_LOOSE_CODE = frozenset({"setup.py", "conftest.py", "manage.py", "noxfile.py", "fabfile.py", "__init__.py", "gulpfile.js", "gruntfile.js"})  # files of a module root that are no code of the application
_CONFIG_NAME = re.compile(r"\..*|[^.]+\.(?:config|conf|setup)\.[a-z]+")  # .eslintrc.js, webpack.config.js, jest.setup.ts: the settings of a tool
def _parts(root: Path, path: Path) -> tuple[str, ...]:
    try:
        return path.relative_to(root).parts
    except ValueError:
        return ()
def _rel(root: Path, p: Path) -> str: return p.relative_to(root).as_posix() or "."
def _ok(root: Path, p: Path) -> bool:
    try: p.resolve().relative_to(root); return True
    except ValueError: return False
def _usable_dir(root: Path, path: Path) -> bool:
    if _is_reparse(path):
        return False
    try:
        return path.is_dir() and _ok(root, path)
    except OSError:
        return False
def _usable_below(root: Path, path: Path) -> bool:
    """``_usable_dir`` for a path of several parts: a link on the way is told by its own record too.  A walk never enters a link and asks ``_usable_dir`` alone."""
    return not through_link(root, path) and _usable_dir(root, path)
def own_file(path: Path) -> bool:
    """A build file or a wrapper of the folder itself: a link in its place is no file, and what it leads to is not asked."""
    return not _is_reparse(path) and path.is_file()
def _read(p: Path) -> str:
    try: return p.read_text(encoding="utf-8-sig", errors="replace")  # Notepad and PowerShell 5 put a BOM before a build file: the build reads it, so does the package
    except OSError: return ""
_CATALOG_REF = re.compile(r"\blibs\.(\w+(?:\.\w+)*)")
def _catalog_libraries(folder: Path, project: Path) -> dict[str, list[str]]:
    """``{accessor: ["group:artifact", …]}`` of the version catalog of the Gradle build *folder* lies in: the nearest ``gradle/libs.versions.toml`` from the folder
    up to the project root, read as a file of the project (through no link); {} without one or when it does not read."""
    if folder != project and project not in folder.parents: return {}
    for start in (folder, *folder.parents):
        catalog = start / "gradle" / "libs.versions.toml"
        if not through_link(project, catalog) and catalog.is_file() or start == project: break
    try:
        data = tomllib.loads((read_confined_bytes(project, catalog.parent, catalog) or b"").decode("utf-8-sig"))
    except (OSError, ValueError): return {}
    def accessor(alias: str) -> str: return re.sub(r"[-_]", ".", alias)
    libraries, bundles, found = data.get("libraries"), data.get("bundles"), {}
    for alias, value in libraries.items() if isinstance(libraries, dict) else ():
        if isinstance(value, str): coordinate = ":".join(value.split(":")[:2])
        elif isinstance(value, dict): coordinate = value.get("module") or f"{value.get('group')}:{value.get('name')}"
        else: continue
        if isinstance(coordinate, str): found[accessor(alias)] = [coordinate]
    for alias, names in bundles.items() if isinstance(bundles, dict) else ():
        if isinstance(names, list):
            found["bundles." + accessor(alias)] = [coordinate for name in names if isinstance(name, str) for coordinate in found.get(accessor(name), [])]
    return found
def _build_text(path: Path, project: Path) -> str:
    """The text of a build file; a ``build.gradle`` also names, quoted, the libraries it takes from the version catalog."""
    text = _read(path)
    if not path.name.startswith("build.gradle"): return text
    catalog = _catalog_libraries(path.parent, project)
    refs = dict.fromkeys(ref.removesuffix(".get").removesuffix(".asProvider") for ref in _CATALOG_REF.findall(text)) if catalog else {}
    return text + "".join(f'\n"{coordinate}"' for ref in refs for coordinate in catalog.get(ref, ()))
def _parse(p: Path) -> Any:
    text = _read(p)
    if p.name == "package.json": return loads_json_strict(text)
    if p.name == "pyproject.toml": return tomllib.loads(text)
    if p.name == "pom.xml": return ET.fromstring(text)
    return text
def _xml_name(element: ET.Element) -> str: return element.tag.rsplit("}", 1)[-1]
def _safe_module_ref(value: Any, depth: int = 0) -> bool:
    """A module of a pom by a relative path that stays in the project; ``depth``: the folders between the root and the pom (a flat layout names ``../core``)."""
    if not isinstance(value, str): return False
    value=value.strip()
    if not value or "\\" in value or value.startswith("/") or re.match(r"^[A-Za-z]:",value): return False
    parts = [part for part in value.removesuffix("/").split("/") if part != "."]  # ``./core`` and ``core/`` are ``core``, as Maven reads them
    if not parts: return False
    for part in parts:
        if part == "" or any(char in part for char in ':*?"<>|'): return False
        depth += -1 if part == ".." else 1
        if depth < 0: return False
    return True
class _OutsideModule(ValueError):
    """A pom names a module by a path the package does not follow: out of the project, rooted, or no path."""
_CONFLICT = re.compile(r"^(?:<{7}|>{7}) ", re.MULTILINE)
def _why_unread(path: Path, error: BaseException) -> str:
    """Why a build file does not read, in the words of a person, with its line where there is one; no text of the file."""
    text=_read(path)
    if (mark:=_CONFLICT.search(text)): return f"в нём остались метки конфликта слияния, строка {text.count(chr(10), 0, mark.start())+1}"
    if isinstance(error,_OutsideModule): return "в <modules> назван модуль, чей путь ведёт за пределы проекта или записан не как путь папки"
    if not text.strip(): return "он пустой"
    cause=error.__cause__ if isinstance(error.__cause__,json.JSONDecodeError) else error
    line=cause.lineno if isinstance(cause,json.JSONDecodeError) else error.position[0] if isinstance(error,ET.ParseError) else None
    if line is None and (found:=re.search(r"at line (\d+)",str(error))): line=int(found.group(1))
    return f"ошибка в строке {line}" if line else "ключ записан в нём дважды" if "duplicate" in str(error) else "его содержимое не разбирается"
def _task_folder(root: Path, folders: Iterable[str], named: Iterable[str], docs: Sequence[str]) -> set[str]:
    """The module folders the request is about, of the *folders* with a build file: those the person named, else the one that holds every document; empty where it is not told."""
    folders=set(folders)
    if own:={rel for rel in folders if _asked_for({"root":rel,"id":module_id_for(rel)},named,())[0]}: return own
    holders=[max((rel for rel in folders if rel!="." and doc.startswith(rel+"/")),key=len,default=None) for doc in docs]
    return set(holders) if holders and None not in holders and len(set(holders))==1 else set()
def _maven_refs(data: ET.Element) -> list[str]:
    return [module.text.strip() for modules in data if _xml_name(modules)=="modules" for module in modules if _xml_name(module)=="module"]
_PROPERTY = re.compile(r"\$\{([^${}]*)\}")  # ``${name}`` in a pom


def _taken(data: ET.Element, named: Collection[str]) -> list[str]:
    """The modules a pom takes into a build run from the root: its own, and those of its profiles that are on — the ones the command names, else the ones on by
    themselves (``activeByDefault``, which Maven turns off where the command names another profile of that pom); ``${…}`` in a name by the properties of the pom
    and of those profiles."""
    def of(node: ET.Element, *names: str) -> list[ET.Element]:
        found = [node]
        for name in names:
            found = [child for parent in found for child in parent if _xml_name(child) == name]
        return found

    profiles = of(data, "profiles", "profile")
    asked = [p for p in profiles if any((i.text or "").strip() in named for i in of(p, "id"))]
    on = asked or [p for p in profiles if any((d.text or "").strip() == "true" for d in of(p, "activation", "activeByDefault"))]
    values = {_xml_name(value): (value.text or "").strip() for source in (data, *on) for group in of(source, "properties") for value in group}
    return [_PROPERTY.sub(lambda found: values.get(found.group(1), found.group(0)), ref) for source in (data, *on) for ref in _maven_refs(source)]


def _validate_maven(data: ET.Element, depth: int = 0) -> None:
    if _xml_name(data)!="project": raise ValueError
    for modules in data:
        if _xml_name(modules)!="modules": continue
        if modules.text and not modules.text.isspace(): raise ValueError
        for module in modules:
            if _xml_name(module)!="module" or list(module) or not _safe_module_ref(module.text, depth): raise _OutsideModule
            if module.tail and not module.tail.isspace(): raise ValueError
def _own_pack_root(root: Path) -> Path | None:
    """The folder of this skill pack when it lies inside the project (HOW-TO-USE allows it beside the project's files) —
    the inventory leaves it out by skill-pack-root-v1, and so does discovery: it is no module of the project."""
    pack = Path(__file__).resolve().parents[1]
    return pack if pack != root and root in pack.parents else None
def _outside_pack(files: Sequence[Path], pack: Path | None, root: Path | None = None) -> list[Path]:
    """The files that are not the package's: not the running one (*pack*) and not another copy of it below *root* (``stack_catalog.pack_copies``): a copy is no module of the project."""
    copies = pack_copies(root, pack, files) if root is not None else []
    return [path for path in files if (pack is None or pack not in path.resolve().parents) and not any(copy in path.resolve().parents for copy in copies)]
def find_confined_manifests(root: Path, skill_pack_root: Path | None = None) -> list[Path]:
    found=[path for path in _outside_pack(confined_files(root), skill_pack_root, root) if path.name in MANIFEST_LANGUAGES or path.name in WORKSPACE_MANIFESTS]
    return sorted(found,key=lambda p:_rel(root,p))
def _refs(p: Path, data: Any) -> list[str]:
    if p.name=="package.json":
        work=data.get("workspaces",[]); return work.get("packages",[]) if isinstance(work,dict) else work
    if p.name=="pom.xml": return _maven_refs(data)
    if p.name.startswith("settings.gradle") or p.name.startswith("build.gradle"): return [x.replace(":","/").lstrip("/") for x in re.findall(r"include\s*[('\"]+\s*([^'\")]+)",data)]
    if p.name=="go.work": return re.findall(r"\./[^\s)]+",data)
    return []
INVALID_MANIFEST = "invalid manifest: "
def unread_build(project_dir: Path, errors: Iterable[str]) -> tuple[str, str] | None:
    """``(what is wrong, what to do)`` of the first build file the discovery stopped at (its *errors*); None where it stopped at something else."""
    from tools.secret_rules import shown_word  # the one check of a text a person is shown
    rel=next((error.removeprefix(INVALID_MANIFEST) for error in errors if error.startswith(INVALID_MANIFEST)),None)
    if rel is None: return None
    path=Path(project_dir).resolve()/rel; said=shown_word(rel,"файл сборки")
    try: value=_parse(path); why=_why_unread(path,_OutsideModule() if path.name=="pom.xml" and _xml_name(value)=="project" else ValueError())
    except (tomllib.TOMLDecodeError, ET.ParseError, ValueError) as error: why=_why_unread(path,error)
    return f"файл сборки {said} не читается: {why}", f"исправьте {said} и повторите команду; если задача о другом модуле, назовите его: --module <папка модуля>"
OUTSIDE_TASK = "модуль вне задачи, прогону не мешает"
_GRADLE_WORD = re.compile(r"""\binclude\b|["'][^"'\n]*["']|//[^\n]*|/\*|\*/|\S""")
def _gradle_projects(text: str) -> list[str]:
    """The folders of the subprojects a ``settings.gradle`` includes, each of a list (``include 'a', 'b:c'``, ``include(":a", ":b")``): the strings right after the word, comments aside."""
    found: list[str]=[]; reading=commented=False
    for match in _GRADLE_WORD.finditer(text):
        word=match.group()
        if word in ("/*","*/"): commented=word=="/*"
        elif commented or word.startswith("//"): continue
        elif word=="include": reading=True
        elif reading and word[0] in "\"'" and len(word)>1: found.append(word[1:-1].strip(":").replace(":","/"))
        elif word not in ("(",","): reading=False
    return [folder for folder in dict.fromkeys(found) if folder and _safe_module_ref(folder)]
def _built_above(root: Path, parsed: Mapping[Path,Any], owned: Mapping[Path,Any]) -> dict[Path,list[Path]]:
    """``{folder: [the build file of the parent]}`` of the Gradle subprojects with code and no build file of their own: the parent's build is theirs (``subprojects { … }``)."""
    found: dict[Path,list[Path]]={}
    for settings in parsed:
        if not settings.name.startswith("settings.gradle"): continue
        build=[path for path in owned.get(settings.parent,()) if path.name.startswith("build.gradle")]
        for folder in (settings.parent/name for name in _gradle_projects(parsed[settings]) if build):
            if folder not in owned and _usable_below(root,folder) and not is_ignored_path(_parts(root,folder)) and _has_code(root,folder): found[folder]=build
    return found
SAMPLE_BUILD = "файл сборки не разобран"  # ``ready`` shows the warnings that carry it
_SAMPLE_FOLDERS = frozenset({"testdata", "fixtures", "examples"})
def _sample_build(rel: str) -> bool:
    """A build file under ``src/test`` or in a folder of test data or examples: a sample the project reads, not a build of it."""
    folders = rel.casefold().split("/")[:-1]
    return not _SAMPLE_FOLDERS.isdisjoint(folders) or ("src", "test") in zip(folders, folders[1:])
def _is_named(folder: str, named: Sequence[str]) -> bool: return any(fnmatch.fnmatchcase(folder, ref) for ref in named)
def _named_folders(root: Path, parsed: Mapping[Path,Any]) -> list[str]:
    """The folders (or workspace patterns) the builds of the project name; a sample names one only where a build of the project names the sample."""
    named: list[str]=[]; left=dict(parsed)
    while taken := [p for p in left if not _sample_build(_rel(root, p)) or _is_named(_rel(root, p.parent), named)]:
        named += [posixpath.normpath(posixpath.join(_rel(root, p.parent), ref)) for p in taken for ref in _refs(p, left.pop(p))]
    return named
def _safe_parse(root: Path, manifests: Sequence[Path], named_modules: Iterable[str]=(), docs: Sequence[str]=()) -> tuple[dict[Path,Any],list[str],list[str]]:
    """``(what reads, errors, warnings)``: a sample that does not read and no build names as its module warns, and so does a build file of a module the request is not about; the build
    file of the module itself, or of a parent of its stack, stops — and so does any where the module is not told."""
    parsed={}; failed={}
    for p in manifests:
        try:
            value=_parse(p)
            if p.name in {"package.json","pyproject.toml"} and not isinstance(value,dict): raise ValueError
            if p.name=="pom.xml": _validate_maven(value, len(p.relative_to(root).parts) - 1)
            if p.name=="package.json" and "workspaces" in value:
                work=value["workspaces"]
                refs=work.get("packages") if isinstance(work,dict) else work
                if not isinstance(refs,list) or not all(isinstance(item,str) for item in refs): raise ValueError
            parsed[p]=value
        except (json.JSONDecodeError, tomllib.TOMLDecodeError, ET.ParseError, StrictJsonError, ValueError) as error: failed[p]=error
    named=_named_folders(root,parsed); task=_task_folder(root,{_rel(root,p.parent) for p in manifests},named_modules,docs) if failed else set()
    stacks={manifest_language(p.name) for p in manifests if _rel(root,p.parent) in task}
    def of_task(p: Path) -> bool:
        folder=_rel(root,p.parent)
        return not task or folder in task or manifest_language(p.name) in stacks and any(folder=="." or own.startswith(folder+"/") for own in task)
    errors=[]; warnings=[]
    for p in failed:
        rel = _rel(root, p)
        if _sample_build(rel) and not _is_named(_rel(root, p.parent), named):
            warnings.append(f"{''.join(c if c.isprintable() else '?' for c in rel)}: {SAMPLE_BUILD} — образец среди тестовых данных или примеров, модулем не считается")
        elif not of_task(p): warnings.append(f"{''.join(c if c.isprintable() else '?' for c in rel)}: {SAMPLE_BUILD} ({_why_unread(p,failed[p])}) — {OUTSIDE_TASK}")
        else: errors.append(f"{INVALID_MANIFEST}{rel}")
    return parsed,errors,warnings
def _id(rel: str) -> str:
    return module_id_for(rel)
def _declared_ids(root: Path) -> dict[str,str]:
    """The ids an existing .skillsrc gives the folders of its modules, an old hex one or a word of the person, stay their ids: the file is not rewritten and its
    modules are not taken for removed ones.  Left out: an id the field of a question cannot carry (``modules.<id>.stack.language``), one that is the id of another folder, and one the rules read as a password or a token (it would go into the words of a question)."""
    from tools.secret_rules import shown_word  # the one check of a text a person is shown
    try:
        if __package__: from .skillsrc_manifest import load_skillsrc
        else: from skillsrc_manifest import load_skillsrc
        modules=load_skillsrc(root/".skillsrc").get("modules",[])
    except Exception: return {}  # a missing or invalid .skillsrc is the business of scan and ready
    if not isinstance(modules,list): return {}
    named={m["root"]:m["id"] for m in modules if isinstance(m,dict) and isinstance(m.get("root"),str) and isinstance(m.get("id"),str)}
    return {rel:mid for rel,mid in named.items() if mid==legacy_module_id(rel) or mid!="root" and not set(mid)&set(".:") and list(named.values()).count(mid)==1 and shown_word(mid,"")==mid and not _usable_dir(root,root/mid)}
def _question(mid:str, field:str, values:dict[str,list[str]])->dict[str,Any]:
    return {"id":f"module:{mid}:{field}","field":f"modules.{mid}.{field}","impact":"Определяет шаблон генерации и средство запуска тестов","options":[{"id":v,"value":v,"evidence":sorted(values[v])} for v in sorted(values)]}
def _test_values(lang: str, texts: Mapping[str, str]) -> dict[str, list[str]]:
    """Test framework values found in lowered build files, with their evidence (path:marker.value)."""
    if lang == "java": texts = {rel: _without_exclusions(body) for rel, body in texts.items()}
    text = "\n".join(texts.values())
    values = {v: [f"{rel}:marker.{v}" for rel, body in texts.items() if needle in body] for needle, v in MARKERS[lang][1] if needle in text}
    if lang == "java" and "junit5" in values and "junit-jupiter" not in text and _JUNIT4_MARKERS.search(text):
        values.pop("junit5")
    return values
_TESTNG_MARKERS = re.compile(r"<artifactid>\s*testng\s*</artifactid>|org\.testng:testng|\busetestng\b")
_JUNIT5_SIGNS = re.compile(r"junit[-.]jupiter|junit5|usejunitplatform|spring-boot-starter-test")  # any of them: the tests may be JUnit 5
_TEST_IMPORT = re.compile(r"^[ \t]*import[ \t]+(?:static[ \t]+)?org\.(junit\.jupiter|junit\.(?:Test\b|\*)|testng\b)", re.MULTILINE)
def _without_exclusions(text: str) -> str:
    """The text of a pom without its ``<exclusions>``: what a dependency is told not to bring is no dependency."""
    first, *rest = text.split("<exclusions>")
    return first + "".join(piece.partition("</exclusions>")[2] for piece in rest)
def _imported_tests(root: Path, project: Path) -> tuple[str, Path] | None:
    """``(JUnit 4 or TestNG, a test file that imports it)`` where a test of the module does and none imports JUnit 5."""
    found: tuple[str, Path] | None = None
    for folder in ("src", "test", "tests"):
        if not _usable_dir(project, root / folder): continue
        for parent, directories, files, _links in walk_confined(root / folder):
            directories[:] = sorted(name for name in directories if not is_ignored_dir(_parts(project, parent), name) and _usable_dir(project, parent / name))
            for path in (parent / name for name in sorted(files) if name.endswith((".java", ".kt"))):
                if _is_reparse(path) or not _ok(project, path): continue
                for match in _TEST_IMPORT.finditer(_read(path)):
                    if match.group(1) == "junit.jupiter": return None
                    found = found or ("TestNG" if match.group(1) == "testng" else "JUnit 4", path)
    return found
def other_java_tests(module_root: Path, project_root: Path) -> tuple[str, str] | None:
    """``(JUnit 4 or TestNG, the file that shows it)`` where that is certain: the tests of the module import it, none imports JUnit 5, and no build file of the module or its parents has a sign
    of JUnit 5.  None where it is not: a parent outside the project or a version catalog may bring JUnit 5, so a build that names only JUnit 4 tells nothing by itself."""
    root, project = Path(module_root).resolve(), Path(project_root).resolve()
    own = [root / name for name in ("pom.xml", "build.gradle", "build.gradle.kts") if own_file(root / name)]
    around = [*build_files(root, project), *(project / name for name in ("build.gradle", "build.gradle.kts") if own_file(project / name))]
    if any(_JUNIT5_SIGNS.search(_without_exclusions(_build_text(path, project).lower())) for path in dict.fromkeys(around)): return None
    if (imported := _imported_tests(root, project)) is None: return None
    name, test = imported
    marker = _JUNIT4_MARKERS if name == "JUnit 4" else _TESTNG_MARKERS
    return name, _rel(project, next((path for path in own if marker.search(_without_exclusions(_build_text(path, project).lower()))), test))
def module_test_evidenced(project_dir: Path, module: Mapping[str, Any]) -> bool:
    """Is the module's test.framework seen in its own build files (not taken by default)?"""
    lang = (module.get("stack") or {}).get("language")
    framework = (module.get("test") or {}).get("framework")
    if lang not in MARKERS or lang == "go" or framework is None:
        return True
    root = Path(project_dir).resolve()
    texts = {}
    for rel in module.get("detected_from") or []:
        path = root / str(rel)
        if not through_link(root, path) and _ok(root, path) and path.is_file():
            texts[str(rel)] = _build_text(path, root).lower()
    return framework in _test_values(lang, texts)
def unproven_framework(project_dir: Path, module: Mapping[str, Any]) -> str | None:
    """The words about a test framework of ``.skillsrc`` the build files of the module do not show; None where they do."""
    from tools.secret_rules import shown_word  # the one check of a text a person is shown
    framework = (module.get("test") or {}).get("framework") if isinstance(module.get("test"), Mapping) else None
    if framework is None or module_test_evidenced(project_dir, module): return None
    said = shown_word(framework, ".skillsrc: test.framework")
    return (f"{shown_word(module.get('id'), '.skillsrc: id модуля')}: test.framework={said} указан в .skillsrc, а в сборке модуля нет признака тестового "
            f"фреймворка; проверьте, что тесты модуля на {said}, иначе исправьте .skillsrc")
_COMPILER_LEVEL_FIELDS = ("release", "testRelease", "source", "testSource", "target", "testTarget")
_GRADLE_LEVEL = (
    (re.compile(r"\b(?:source|target)Compatibility\s*=\s*(?:JavaVersion\.VERSION_)?['\"]?(1[._]\d+|\d+)"), "{}"),
    (re.compile(r"\blanguageVersion(?:\.set\(\s*|\s*=\s*)JavaLanguageVersion\.of\(\s*(\d+)\s*\)"), "toolchain {}"),
    (re.compile(r"\bjvmToolchain\s*(?:\(\s*)?(\d+)\s*\)?"), "jvmToolchain {}"),  # not \s*\(?\s*: two runs of spaces in a row backtrack in n² (release security review N1)
    (re.compile(r"\brelease(?:\.set\(\s*|\s*=\s*)(\d+)"), "options.release {}"),
)
GRADLE_TOOLCHAIN = (_GRADLE_LEVEL[1][0], _GRADLE_LEVEL[2][0])  # the two forms of a toolchain: the JDK a Gradle build asks for, whatever its source level (``ready`` names it against JAVA_HOME)
def _java_version(value: str | None) -> int | None:
    """``1.8``/``8``/``VERSION_1_8`` → 8; anything else (an unresolved property) → None."""
    match = re.fullmatch(r"\s*(?:1[._])?(\d+)\s*", value or "")
    return int(match.group(1)) if match and int(match.group(1)) >= 5 else None
_SHADOWED = {"source": "release", "target": "release", "testSource": "testRelease", "testTarget": "testRelease"}  # javac drops the first name when the second is set
def _pom_levels(pom: Path, data: ET.Element, own: Mapping[str, str], properties: Mapping[str, str], external: str | None) -> list[tuple[str | None, str, int, str, bool]]:
    """Java levels a pom states, as ``(field, kind, level, evidence, in a profile)``: compiler properties and plugin settings, animal-sniffer java1N when it checks
    test classes (no field); under an external parent (``external``: its artifactId) also ``java.version``/``java.release.version`` — the convention of
    spring-boot-starter-parent, mybatis-parent and their like, which pass it to the compiler as the release.  ``properties``: those of the whole chain."""
    def resolve(text: str | None) -> str | None:
        for _ in range(3):
            match = re.fullmatch(r"\s*\$\{([^}]+)\}\s*", text or "")
            if not match: return text
            text = properties.get(match.group(1))
        return None
    stated: list[tuple[str | None, str, int, str, bool]] = []
    for field in _COMPILER_LEVEL_FIELDS:
        name = "maven.compiler." + field
        level = _java_version(resolve(own.get(name)))
        if level is not None: stated.append((field, "property", level, f"{pom.name}: {name}={own[name]}", False))
    for name in ("java.version", "java.release.version") if external else ():
        level = _java_version(resolve(own.get(name)))
        if level is not None: stated.append(("release", "property", level, f"{pom.name}: {name}={own[name]} (родитель {external})", False))
    profiled = {node for child in data if _xml_name(child) == "profiles" for node in child.iter()}
    for plugin in (node for node in data.iter() if _xml_name(node) == "plugin"):
        artifact = next(((child.text or "").strip() for child in plugin if _xml_name(child) == "artifactId"), "")
        configurations = [node for node in plugin.iter() if _xml_name(node) == "configuration"]
        if artifact == "maven-compiler-plugin":
            for configuration in configurations:
                for item in configuration:
                    level = _java_version(resolve(item.text)) if _xml_name(item) in _COMPILER_LEVEL_FIELDS else None
                    if level is not None: stated.append((_xml_name(item), "setting", level, f"{pom.name}: maven-compiler-plugin {_xml_name(item)}={(item.text or '').strip()}", plugin in profiled))
        elif artifact == "animal-sniffer-maven-plugin":
            plugin_level = [item for item in plugin if _xml_name(item) == "configuration"]
            for configuration in configurations:
                for signature in (node for node in configuration.iter() if _xml_name(node) == "signature"):
                    name = next(((child.text or "").strip() for child in signature if _xml_name(child) == "artifactId"), "")
                    match = re.fullmatch(r"java1(\d)", name)
                    tests = any((node.text or "").strip() == "true" for scope in [configuration, *plugin_level] for node in scope.iter() if _xml_name(node) == "checkTestClasses")
                    if match and tests: stated.append((None, "signature", int(match.group(1)), f"{pom.name}: animal-sniffer {name} (checkTestClasses)", False))
    return stated
def _levels_in_force(stated: Sequence[tuple[int, str, str | None, str, int, str, bool]]) -> list[tuple[int, str]]:
    """The levels the tests of the module are built at, of ``(depth, prefix, field, kind, level, evidence, in a profile)`` — the larger depth is the nearer pom.
    What a nearer pom states replaces the farther one (a plugin setting beats a property, not the other way), a profile replaces nothing (it may be off),
    and tests take ``testRelease`` / ``testSource`` where the build states them."""
    nearest: dict[tuple[str, str], int] = {}
    for depth, _prefix, field, kind, _level, _evidence, profile in stated:
        if field and not profile: nearest[field, kind] = max(depth, nearest.get((field, kind), depth))
    def beyond(depth: int, field: str, kinds: tuple[str, ...]) -> bool:
        return any(nearest.get((field, kind), depth) > depth for kind in kinds)
    kept = [row for row in stated if row[2] is None or not (
        beyond(row[0], row[2], ("setting",) if row[3] == "setting" else ("setting", "property")) or (row[2] in _SHADOWED and beyond(row[0], _SHADOWED[row[2]], ("setting", "property"))))]
    own_tests = {row[2] for row in kept if not row[6]}
    if "testRelease" in own_tests: kept = [row for row in kept if row[2] in (None, "testRelease")]
    elif "testSource" in own_tests: kept = [row for row in kept if row[2] not in ("source", "target")]
    return [(row[4], row[1] + row[5]) for row in kept]
_PROJECT_MARKERS = (".skillsrc", ".pilot-runs", ".git")
def project_root_of(module_root: Path) -> Path | None:
    """The project a module lies in — the nearest directory (the module itself included) that holds a marker of the package or of git; None without one."""
    start = Path(module_root).resolve()
    return next((folder for folder in (start, *start.parents) if any((folder / marker).exists() for marker in _PROJECT_MARKERS)), None)
def _in_project(path: Path, project: Path) -> bool:
    return path == project or project in path.parents
def _plain_relative_path(value: str) -> bool:
    """A ``relativePath`` that names a place under the pom's own tree by a relative path: not empty-with-NUL, not rooted, no drive, no UNC (resolving one would reach the network)."""
    return "\x00" not in value and not value.startswith(("/", "\\")) and not re.match(r"^[A-Za-z]:", value) and not Path(value).is_absolute()
def _reactor_chain(root: Path, project_root: Path | None = None) -> tuple[list[Path], str | None]:
    """The module pom and its reactor parents (each lists its child), and the artifactId of the external parent at the top.
    A parent pom is opened only if ``relativePath`` leaves no trace outside the project (``project_root``, else the one the markers show); with no project, no parent is followed."""
    project = Path(project_root).resolve() if project_root is not None else project_root_of(root)
    chain, pom, external = [], root / "pom.xml", None
    while own_file(pom) and len(chain) < 6:
        chain.append(pom)
        try: data = ET.fromstring(_read(pom))
        except ET.ParseError: break
        parent = next((child for child in data if _xml_name(child) == "parent"), None)
        relative = next(((child.text or "").strip() for child in parent if _xml_name(child) == "relativePath"), "../pom.xml") if parent is not None else ""
        place = pom.parent.resolve() / (relative or "../pom.xml") if parent is not None and project is not None and _plain_relative_path(relative) else None
        candidate = place.resolve() if place is not None and not through_link(project, place) else None  # a link is told before anything follows it
        if candidate is not None and _in_project(candidate, project) and candidate.is_dir(): candidate = candidate / "pom.xml"
        if candidate is not None and (not _in_project(candidate, project) or through_link(project, candidate)): candidate = None
        try: listed = {(candidate.parent / ref).resolve() for ref in _maven_refs(ET.fromstring(_read(candidate))) if _plain_relative_path(ref) and not through_link(project, candidate.parent / ref)} if candidate is not None and candidate.is_file() else set()
        except ET.ParseError: listed = set()
        if pom.parent.resolve() not in listed:  # only a reactor parent of this project, never a pom outside it
            external = next(((child.text or "").strip() for child in parent if _xml_name(child) == "artifactId"), None) if parent is not None else None
            break
        pom = candidate
    return chain, external
def in_reactor(module_root: Path, project_root: Path, profiles: Collection[str] = ()) -> bool:
    """Whether the pom of the project root takes the module into its build: it, or a module it lists, names the folder.  A pom that only lies above the module does not."""
    project, wanted = Path(project_root).resolve(), Path(module_root).resolve()
    folders, seen = [project], set()
    while folders and len(seen) < 500:
        folder = folders.pop()
        if folder in seen or not own_file(folder / "pom.xml"): continue
        seen.add(folder)
        try: refs = _taken(ET.fromstring(_read(folder / "pom.xml")), profiles)
        except (ET.ParseError, OSError, ValueError): continue
        for ref in refs:
            if not _plain_relative_path(ref) or through_link(project, folder / ref): continue
            place = (folder / ref).resolve()
            if place.name == "pom.xml": place = place.parent
            if place == wanted: return True
            if _in_project(place, project): folders.append(place)
    return False
def build_files(module_root: Path, project_root: Path) -> list[Path]:
    """The build files of a module: its pom and the reactor parents' (the chain of ``java_api_level``) and its Gradle files; as found, not read."""
    root = Path(module_root).resolve()
    return [*_reactor_chain(root, project_root)[0], *(root / name for name in ("build.gradle", "build.gradle.kts") if own_file(root / name))]
_JUNIT_PARAMS_ARTIFACTS = frozenset({"junit-jupiter", "junit-jupiter-params", "spring-boot-starter-test"})
_BOOT_TEST_STARTER = re.compile(r"spring-boot-starter-[\w.-]+-test")  # Spring Boot 4 module test starters pull spring-boot-starter-test
def junit_params_available(module_root: Path, project_root: Path | None = None) -> bool:
    """Does the module's build give its tests junit-jupiter-params — a dependency (not a managed version) on
    junit-jupiter, junit-jupiter-params, spring-boot-starter-test or a Boot 4 `spring-boot-starter-*-test` in the module pom, its reactor parents or build.gradle.
    Read only; an external parent pom is not read, so what only it adds counts as absent."""
    root = Path(module_root).resolve()
    for pom in _reactor_chain(root, project_root)[0]:
        try: data = ET.fromstring(_read(pom))
        except ET.ParseError: continue
        for dependencies in (child for child in data.iter() if _xml_name(child) == "dependencies"):
            if any(_xml_name(node) == "dependencyManagement" for node in data.iter() if dependencies in list(node)):
                continue
            for dependency in dependencies:
                artifact = next(((child.text or "").strip() for child in dependency if _xml_name(child) == "artifactId"), "")
                if artifact in _JUNIT_PARAMS_ARTIFACTS or _BOOT_TEST_STARTER.fullmatch(artifact):
                    return True
    project = Path(project_root).resolve() if project_root is not None else project_root_of(root) or root
    for name in ("build.gradle", "build.gradle.kts"):
        text = _build_text(root / name, project) if own_file(root / name) else ""
        if re.search(r"""['"](?:org\.junit\.jupiter:junit-jupiter(?:-params)?|org\.springframework\.boot:spring-boot-starter-test)\b""", text):
            return True
    return False
def java_api_level(module_root: Path, project_root: Path | None = None) -> dict[str, Any] | None:
    """The Java level the module's build compiles and checks its tests against — ``{"level", "evidence"}`` or None.

    Read from the build files only, never by running them: Maven ``maven.compiler.release/source/target`` (and ``test*``)
    in properties or the compiler plugin, an animal-sniffer ``java1N`` signature that checks test classes, the parent poms
    of the reactor that list this module; Gradle ``sourceCompatibility``/``targetCompatibility``, toolchain, ``release``.
    What the module's pom states replaces its parents' (``_levels_in_force``).  Several values (profiles, executions) give the lowest: an API allowed by it
    compiles under every one of them."""
    root = Path(module_root).resolve()
    chain, external = _reactor_chain(root, project_root)
    poms: list[tuple[Path, ET.Element, dict[str, str]]] = []
    properties: dict[str, str] = {}
    for pom in reversed(chain):
        try: data = ET.fromstring(_read(pom))
        except ET.ParseError: continue
        own = {_xml_name(item): (item.text or "").strip() for block in data if _xml_name(block) == "properties" for item in block}
        properties.update(own)
        poms.append((pom, data, own))
    levels = _levels_in_force([(depth, "" if pom == chain[0] else f"{pom.parent.name}/", *row)
                               for depth, (pom, data, own) in enumerate(poms) for row in _pom_levels(pom, data, own, properties, external)])
    for name in ("build.gradle", "build.gradle.kts"):
        text = _read(root / name) if own_file(root / name) else ""
        for pattern, label in _GRADLE_LEVEL:
            for match in pattern.finditer(text):
                level = _java_version(match.group(1))
                if level is not None: levels.append((level, f"{name}: {label.format(match.group(1))}"))
    if not levels:
        return None
    lowest = min(level for level, _evidence in levels)
    return {"level": lowest, "evidence": list(dict.fromkeys(evidence for level, evidence in levels if level == lowest))[:3]}
def _source_dir_has_code(root: Path, directory: Path, suffixes: frozenset[str]) -> bool:
    for parent, directories, files, _links in walk_confined(directory):
        directories[:] = sorted(name for name in directories if not is_ignored_dir(_parts(root, parent), name) and _usable_dir(root, parent / name))
        for name in sorted(files):
            path = parent / name
            if path.suffix in suffixes and not _is_reparse(path) and _ok(root, path) and path.is_file():
                return True
    return False
def _application_code(root: Path, base: Path, suffixes: frozenset[str], others: Sequence[Path], samples: bool = False) -> bool:
    """Whether the folder *base* holds code of its language anywhere below it: not the settings of a tool, not what lies in another module (*others*), and — unless *samples* —
    not tests, documents, examples or scripts (``NOT_THE_CODE``), be it a folder inside or the way to *base* itself."""
    def aside(name: str) -> bool: return name.startswith(".") or not samples and name.casefold() in NOT_THE_CODE
    if any(aside(name) for name in _parts(root, base)): return False
    for parent, directories, files, _links in walk_confined(base):
        directories[:] = [name for name in directories if not aside(name) and parent / name not in others and not is_ignored_dir(_parts(root, parent), name)]
        if any(Path(name).suffix in suffixes and name.casefold() not in NOT_LOOSE_CODE and not _CONFIG_NAME.fullmatch(name) for name in files): return True
    return False
def _asked_for(module: Mapping[str, Any], named: Iterable[str], docs: Sequence[str]) -> tuple[bool, bool]:
    """``(the person named the module, a document of the task lies in its folder)``; the root of the project holds every document, so it is no sign there."""
    rel = module["root"]
    given = {name.strip().replace("\\", "/").rstrip("/") for name in named}
    return not given.isdisjoint({rel, module["id"], module_id_for(rel), legacy_module_id(rel)}), rel != "." and any(doc.startswith(rel + "/") for doc in docs)
def _paths(root:Path, base:Path)->dict[str,list[str]]:
    """Return source/test/resource dirs relative to the module root, not the project.  ``src`` that holds ``src/test`` and no
    ``src/main`` and no code of its own beside it is no source root: the module has tests only (its source question carries ``…:tests-only``)."""
    src,suffixes=base/"src",frozenset().union(*SOURCE_SUFFIXES.values())
    tests_only=_usable_below(root,src/"test") and not _usable_below(root,src/"main") and not any(
        _source_dir_has_code(root,item,suffixes) if _usable_dir(root,item) else item.suffix in suffixes and not _is_reparse(item) and _ok(root,item) and item.is_file() for item in sorted(src.iterdir()) if item.name!="test")
    sets={"source":("src/main/java","src/main/kotlin") if tests_only else ("src","src/main/java","src/main/kotlin"),"tests":("tests","test","src/test/java","src/test/kotlin"),"resources":("resources","src/main/resources","src/test/resources")}; out={}
    for k,names in sets.items():
        vals=sorted(name.replace("\\", "/") for name in names if _usable_below(root, base/name))
        if vals: out[k]=vals
    return out
def _go_sources_in_root(root:Path,base:Path)->bool:
    """A Go module with ``*.go`` files (not ``*_test.go``) right in its root: its source folder is the root (a module below it has its own go.mod)."""
    return any(path.suffix==".go" and not path.name.endswith("_test.go") and not _is_reparse(path) and _ok(root,path) and path.is_file() for path in sorted(base.iterdir()))
def kotlin_tests(module:dict[str,Any])->bool:
    """Is the one test folder of a JVM *module* a Kotlin one (``src/test/kotlin``)?  The package writes its Java autotests into that folder, and Gradle builds no ``.java`` file there."""
    tests=(module.get("paths") or {}).get("tests") if isinstance(module.get("paths"),dict) else None
    return isinstance(tests,list) and len(tests)==1 and isinstance(tests[0],str) and "kotlin" in tests[0].replace("\\","/").split("/")
def _has_code(root:Path,p:Path)->bool:
    suffixes=frozenset().union(*SOURCE_SUFFIXES.values())
    return any(_source_dir_has_code(root,p/name,suffixes) for name in ("src","src/main/java","src/main/kotlin") if _usable_below(root,p/name))
def _module_readiness(module: dict[str, Any]) -> str:
    paths = module.get("paths") if isinstance(module.get("paths"), dict) else {}
    if module.get("_source_ready"):
        return "source_ready"
    if paths.get("source") or paths.get("tests") or paths.get("resources"):
        return "needs_source"
    return "manifest_detected"
def _source_question(module: dict[str, Any]) -> dict[str, Any]:
    mid = module["id"]
    evidence: list[str] = []
    paths = module.get("paths") if isinstance(module.get("paths"), dict) else {}
    root = module.get("root") or "."
    for name in paths.get("tests") or []:
        evidence.append(f"{name}:tests-only" if root in {".", ""} else f"{root}/{name}:tests-only")
    if not evidence:
        evidence.extend(f"{item}:manifest" for item in module.get("detected_from") or [] if isinstance(item, str))
    if not evidence:
        evidence.append("manifest:detected")
    return {
        "id": f"module:{mid}:paths.source",
        "field": f"modules.{mid}.paths.source",
        "impact": "Следующий этап не может собрать непустой source snapshot без объявленного source root",
        "options": [
            {"id": "provide-source-root", "value": "provide-source-root", "evidence": sorted(set(evidence))},
        ],
    }
def analyze_module_roots(root:Path, manifests:Sequence[Path], named:Iterable[str]=(), docs:Sequence[str]=(), languages:Mapping[str,str]={}, frameworks:Mapping[str,str]={}, cases_only:bool=False)->tuple[list[dict[str,Any]],list[dict[str,Any]],list[str],list[str],set[str]]:
    parsed,errors,samples=_safe_parse(root,manifests,named,docs)
    by={}
    for p in parsed:
        if p.name not in WORKSPACE_MANIFESTS: by.setdefault(p.parent,[]).append(p)
    by.update(_built_above(root,parsed,by))
    modules=[]; qs=[]; unresolved=set(); declared=_declared_ids(root); answered=languages; left=[]
    task=_task_folder(root,[_rel(root,base) for base in by],named,docs)
    for base,owned in sorted(by.items(),key=lambda x:_rel(root,x[0])):
        # A workspace declaration with no real confined code is evidence-only even when nested.
        all_here=[p for p in parsed if p.parent==base]
        rel=_rel(root,base)
        if (workspaces:=[p for p in all_here if _refs(p,parsed[p])]) and not _has_code(root,base):
            def coded(p: Path) -> bool:  # the build of another language beside the workspace, or of a member of go.work, with code of its own
                lang=manifest_language(p.name)
                if p.name=="pyproject.toml" and "project" not in parsed[p] and "workspace" in parsed[p].get("tool",{}).get("uv",{}): return False  # the members of uv and no package of its own: the scripts beside it are no application
                return lang!="java" and _application_code(root,base,SOURCE_SUFFIXES[lang],[other for other in by if other!=base])
            of_scripts=all(p.name in {"package.json","go.work"} for p in workspaces)  # a pom.xml or a settings.gradle lists the modules of a build: a package.json of tools beside it is no second one
            beside=[p for p in owned if p not in workspaces and coded(p)] if of_scripts else []
            asked=_asked_for({"root":rel,"id":declared.get(rel) or _id(rel)},named,())[0]
            if not beside and not asked:
                left+=[f"{rel}: код в папке есть, но {_rel(root,p)} объявляет workspaces — модулем не считается; нужен — назовите его: --module" for p in owned if p in workspaces and coded(p)]
                continue
            owned=beside or owned
        mid=declared.get(rel) or _id(rel); languages={}
        for p in owned:
            lang=manifest_language(p.name); languages.setdefault(lang,[]).append(f"{_rel(root,p)}:manifest")
        stack={}
        chosen=answered.get(mid) if answered.get(mid) in languages else None
        if len(languages)>1 and chosen is None:  # the code tells: a package.json of tools beside a Java build is no second language
            with_code=[lang for lang in languages if _application_code(root,base,SOURCE_SUFFIXES[lang],[other for other in by if other!=base])]
            chosen=with_code[0] if len(with_code)==1 else None
        if chosen is not None:
            languages={chosen:languages[chosen]}; owned=[p for p in owned if manifest_language(p.name)==chosen]
        if len(languages)==1: stack["language"]=next(iter(languages))
        else:
            field=f"modules.{mid}.stack.language"; qs.append(_question(mid,"stack.language",languages)); unresolved.add(field)
        lang=stack.get("language"); tool_values={}
        if lang=="java":
            for p in owned: tool_values.setdefault("gradle" if p.name.startswith("build.gradle") else "maven",[]).append(f"{_rel(root,p)}:build-tool")
        elif lang: tool_values={MARKERS[lang][2]:[f"{_rel(root,p)}:build-tool" for p in owned]}
        if len(tool_values)==1: stack["build_tool"]=next(iter(tool_values))
        elif tool_values:
            field=f"modules.{mid}.stack.build_tool"; qs.append(_question(mid,"stack.build_tool",tool_values)); unresolved.add(field)
        module={"id":mid,"root":rel,"stack":stack,"detected_from":sorted(_rel(root,p) for p in by[base])}
        paths=_paths(root,base)
        if lang=="go" and "source" not in paths and _go_sources_in_root(root,base): paths["source"]=["."]; module["_auto_root"]=True  # a Go module keeps its sources in its root
        if paths: module["paths"]=paths
        suffixes=SOURCE_SUFFIXES.get(lang, frozenset().union(*SOURCE_SUFFIXES.values()))
        module["_source_ready"]=any(_source_dir_has_code(root,base/name,suffixes) for name in paths.get("source",[]))
        if lang:
            fm,tm,_=MARKERS[lang]; texts={p:_build_text(p,root).lower() for p in owned}; vals={}
            for needle,v in fm:
                hits=[f"{_rel(root,p)}:marker.{v}" for p in owned if needle in texts[p]]
                if hits: vals.setdefault(v,[]).extend(hits)
            vals={v:sorted(set(hits)) for v,hits in vals.items()}
            stack["framework"] = next(iter(vals)) if len(vals) == 1 else "unknown"
            supported_test = {"python": "pytest", "java": "junit5"}.get(lang)
            tv=_test_values(lang,{_rel(root,p):texts[p] for p in owned})
            if supported_test:
                tv = {value: evidence for value, evidence in tv.items() if value == supported_test}
            if lang=="go": tv={"go-testing":[f"{_rel(root,p)}:go-testing" for p in owned]}
            test={}
            if len(tv)==1:test["framework"]=next(iter(tv))
            elif tv:
                field=f"modules.{mid}.test.framework"; qs.append(_question(mid,"test.framework",tv)); unresolved.add(field)
            elif lang=="java" and (other_java_tests(base,root) if not cases_only and (not task or rel in task)  # the tests are read where autotests are asked of the module
                                   else any(_JUNIT4_MARKERS.search(text) or _TESTNG_MARKERS.search(text) for text in texts.values())):  # tests of another framework: no question whose one answer is false, but the word of the person is stronger than the look
                if frameworks.get(mid)==supported_test: test["framework"]=supported_test
            elif supported_test:
                field=f"modules.{mid}.test.framework"
                qs.append(_question(mid, "test.framework", {supported_test: ["host:supported-runner"]}))
                unresolved.add(field)
            wrappers={}
            if len(tool_values)==1:
                build=next(iter(tool_values)); choices=(("windows",("mvnw.cmd",) if build=="maven" else ("gradlew.bat",)),("linux",("mvnw",) if build=="maven" else ("gradlew",)))
                for platform,names in choices:
                    for name in names:
                        if own_file(base/name) and _ok(root,base/name): wrappers[platform]=name; break
            if wrappers:
                test["wrapper"] = wrappers
            if test:
                module["test"] = test
        modules.append(module)
    # A folder with one manifest of another stack and no code of its language (`examples/package.json` beside a Python package) is no module.
    sourced={m["stack"].get("language") for m in modules if m["_source_ready"] and not m.get("_auto_root")}  # the root taken by itself is no source folder of its own
    foreign=[m for m in modules if sourced and (not m.get("paths") or m.get("_auto_root")) and len(m["detected_from"])==1 and m["stack"].get("language") not in sourced|{None}]
    def kept(m: dict[str,Any]) -> bool:
        by_name,by_document=_asked_for(m,named,docs); base=root/m["root"]; others=[root/other["root"] for other in modules if other is not m]
        return by_name or _application_code(root,base,SOURCE_SUFFIXES.get(m["stack"]["language"],frozenset()),others,samples=by_document)
    foreign=[m for m in foreign if not kept(m)]
    warnings=samples+left+[f"{m['root']}: найден по {m['detected_from'][0]}, кода приложения в папке не видно — модулем не считается; нужен — назовите его: --module" for m in foreign]
    for m in foreign:
        qs=[q for q in qs if not q["field"].startswith(f"modules.{m['id']}.")]; unresolved={f for f in unresolved if not f.startswith(f"modules.{m['id']}.")}
    return [m for m in modules if m not in foreign],qs,warnings,errors,unresolved
def _module_evidence(modules: Sequence[Mapping[str, Any]] | Sequence[dict[str, Any]]) -> list[str]:
    extra: list[str] = []
    for module in modules:
        if not isinstance(module, dict):
            continue
        rel_root = module.get("root") or "."
        prefix = "" if rel_root in {".", ""} else f"{rel_root}/"
        paths = module.get("paths") if isinstance(module.get("paths"), dict) else {}
        for group in paths.values():
            if not isinstance(group, list):
                continue
            extra.extend(f"{prefix}{name}" for name in group if isinstance(name, str))
        wrappers = ((module.get("test") or {}).get("wrapper") or {})
        if isinstance(wrappers, dict):
            extra.extend(f"{prefix}{name}" for name in wrappers.values() if isinstance(name, str))
    return extra
def project_fingerprint(root:Path,evidence_paths:Sequence[str])->str:
    root=root.resolve(); h=hashlib.sha256()
    for rel in sorted(set(evidence_paths)):
        p=root/rel
        if through_link(root,p) or not _ok(root,p):
            continue
        h.update(rel.encode()); h.update(b"\0")
        if p.is_file():
            h.update(b"file\0"); h.update(p.read_bytes())
        elif p.is_dir():
            h.update(b"dir\0")
        h.update(b"\0")
    return h.hexdigest()
_QUESTION_SUFFIXES=("stack.language","stack.build_tool","test.framework","paths.source")
def validate_report(report:dict[str,Any], unresolved_fields:set[str]|None=None)->list[str]:
    questions=report.get("questions",[])
    errors=["duplicate option id" for q in questions if len({o["id"] for o in q["options"]})!=len(q["options"])]
    if report.get("status") not in {"ready","needs_input","needs_source"}: return errors
    modules={}
    for module in report.get("modules",[]):
        mid=module.get("id")
        if not isinstance(mid,str) or mid in modules: errors.append("duplicate module id")
        else: modules[mid]=module
    if unresolved_fields is None:
        required=("language","build_tool") if report.get("status")=="ready" else ("language",)
        expected={f"modules.{mid}.stack.{field}" for mid,module in modules.items() for field in required
                  if not (field=="build_tool" and module.get("stack",{}).get("language")=="documents")  # nothing to build
                  and (not isinstance(module.get("stack",{}).get(field),str) or not module["stack"][field].strip())}
        if report.get("status") == "ready":
            expected |= {
                f"modules.{mid}.test.framework"
                for mid, module in modules.items()
                if module.get("stack", {}).get("language") in {"python", "java"}
                and module.get("test", {}).get("framework") not in {"pytest", "junit5"}
            }
    else: expected=set(unresolved_fields)
    for field in expected:
        if not any(field==f"modules.{mid}.{suffix}" for mid in modules for suffix in _QUESTION_SUFFIXES): errors.append("invalid unresolved field")
    fields=[]
    for question in questions:
        field=question.get("field")
        if not isinstance(field,str) or not any(field==f"modules.{mid}.{suffix}" for mid in modules for suffix in _QUESTION_SUFFIXES): errors.append("invalid question field")
        elif field not in expected: errors.append("question for resolved field")
        fields.append(field)
    if len(fields)!=len(set(fields)): errors.append("duplicate question")
    missing=expected-set(fields)
    if missing: errors.append("missing critical question")
    status=report["status"]
    if not modules: errors.append(f"{status} report has no modules")
    if status=="ready":
        if questions or expected: errors.append("ready report has unresolved critical field")
        if any(module.get("readiness") != "source_ready" for module in modules.values()): errors.append("ready report has module without source")
    if status in {"needs_input","needs_source"} and not questions: errors.append(f"{status} report has no questions")
    return errors
def build_report(status,project_name,modules,questions,warnings,errors,fingerprint=None): return {"status":status,"project_name":project_name,"modules":modules,"questions":questions,"warnings":warnings,"errors":errors,"fingerprint":fingerprint or hashlib.sha256(b"").hexdigest(),"scanned_at":utc_now_z()}
def _documents_module(root: Path, skill_pack_root: Path | None = None, beside_code: bool = False) -> dict[str, Any] | None:
    """A project of requirement documents only — no build manifest and no source file — is one module `documents`
    at the root: cases from its documents (cases-only-v1), nothing to build or run. Any source file keeps the old refusal, unless *beside_code*: a run of cases only needs no code."""
    from tools.scan_rules import SOURCE_SUFFIXES as ANY_SOURCE

    files = _outside_pack(confined_files(root), skill_pack_root, root)
    if not beside_code and any(path.suffix.lower() in ANY_SOURCE and path.suffix.lower() not in DOCUMENT_SUFFIXES for path in files):
        return None
    documents = sorted(_rel(root, path) for path in files if path.suffix.lower() in DOCUMENT_SUFFIXES)
    if not documents:
        return None
    return {"id": "root", "root": ".", "stack": {"language": "documents"}, "detected_from": documents[:20], "readiness": "source_ready"}
def discover_project(project_dir:Path, skill_pack_root:Path|None=None, *, named:Iterable[str]=(), docs:Sequence[str]=(), cases_only:bool=False, languages:Mapping[str,str]={}, frameworks:Mapping[str,str]={})->dict[str,Any]:
    """The modules of the project.  *named* — the modules the person named, *docs* — the documents of the task by their paths from the root: what was asked for is not left out in silence.
    *cases_only* — cases are written by a document: where the package finds no module of a stack it reads, the project is one of documents and the person is told the code is not read.
    *languages* — the language of a module by its id, answered or written before: what follows from it (the build tool, the test runner) is looked for in the build of that language.
    *frameworks* — the test framework of a module by its id, answered or written before: taken where the tests of the module look like those of another."""
    root=project_dir.resolve(); pack=Path(skill_pack_root).resolve() if skill_pack_root is not None else _own_pack_root(root)
    manifests=find_confined_manifests(root,pack)
    if not manifests:
        documents = _documents_module(root, pack, cases_only)
        if documents is not None:
            return build_report("ready", root.name, [documents], [], [], [], project_fingerprint(root, documents["detected_from"]))
        return build_report("error",root.name,[],[],[],[NO_MANIFESTS])
    modules,qs,warnings,errors,unresolved=analyze_module_roots(root,manifests,named,docs,languages,frameworks,cases_only); evidence=[_rel(root,p) for p in manifests]
    if errors:return build_report("error",root.name,[],[],warnings,sorted(errors),project_fingerprint(root,evidence))
    if not modules and cases_only and (documents := _documents_module(root, pack, True)) is not None:
        return build_report("ready", root.name, [documents], [], warnings, [], project_fingerprint(root, [*evidence, *documents["detected_from"]]))
    if not modules:return build_report("error",root.name,[],[],warnings,[NO_RUNNABLE],project_fingerprint(root,evidence))
    modules=sorted(modules,key=lambda m:(m["root"],m["id"]))
    for module in modules:
        module["readiness"]=_module_readiness(module)
        module.pop("_source_ready",None); module.pop("_auto_root",None)
    evidence=list(evidence)+_module_evidence(modules)
    source_blockers=[module for module in modules if module.get("readiness")!="source_ready"]
    fingerprint=project_fingerprint(root,evidence)
    source_questions=[_source_question(module) for module in source_blockers]
    questions=sorted(qs+source_questions,key=lambda q:q["id"])
    expected=unresolved|{question["field"] for question in source_questions}
    status="needs_input" if qs else "needs_source" if source_questions else "ready"
    report=build_report(status,root.name,modules,questions,warnings,[],fingerprint); semantic=validate_report(report,expected)
    if semantic: return build_report("error",root.name,[],[],warnings,semantic,report["fingerprint"])
    return report