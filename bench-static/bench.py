"""Статический бенчмарк решений.

Запуск: python bench-static/bench.py <команда>
Команды: init, check, status, report. Подробности: python bench-static/bench.py help
Только стандартная библиотека. Сети и запуска процессов нет. Пишет только в папку out/ рядом со скриптом.
"""
import sys
import os
import re
import json
import ast
import time
import bisect
import hashlib
import fnmatch
import datetime

try:
    import tomllib
except ImportError:  # pragma: no cover
    tomllib = None

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'out')
_ROOT = {'out': OUT}   # текущий корень прогона; меняется только через use_out()
RUBRIC_PATH = os.path.join(HERE, 'rubric.json')

SOL_LETTERS = 'АБВГДЕЖЗИКЛМНОПРСТУФХЦЧШЭЮЯ'
DEFAULT_WINDOW = 200000
BYTES_PER_TOKEN = 4.2
MAX_FILE_BYTES = 2 * 1024 * 1024
EVIDENCE_MAX_BYTES = 20 * 1024 * 1024
RESERVED_NAMES = {'state.json', 'report.html', 'RESULT.md', 'overrides.json'}
SKIP_DIRS = {'.git', 'node_modules', '.venv', 'venv', '__pycache__', 'target', 'build', 'dist', 'out',
             'bench-static', 'bench-dynamic'}

KIND_ORDER = ['tests', 'instructions', 'code', 'schemas', 'docs', 'settings', 'other']
KIND_RU = {'tests': 'тесты', 'instructions': 'инструкции для модели', 'code': 'код', 'schemas': 'схемы',
           'docs': 'документация', 'settings': 'настройки', 'other': 'остальное'}
RISK_RU = {'network': 'сеть', 'process': 'процессы', 'exec': 'исполнение', 'delete': 'удаление'}

# имена файлов инструкций; часть имён собрана из кусков, чтобы в тексте комплекта не стояли чужие названия
_INSTR_NAMES = {'skill.md', 'agents.md', ('clau' + 'de.md'), ('gem' + 'ini.md'), ('qw' + 'en.md')}
_INSTR_DIRS = {'skills', 'agents', 'prompts', 'commands', 'roles', 'instructions'}
_TEST_NAME_PATTERNS = ['test_*.py', '*_test.py', '*Test.java', '*Tests.java', '*Test.kt', '*.spec.ts',
                       '*.test.ts', '*.spec.js', '*.test.js']
_CODE_EXT = {'.py', '.js', '.ts', '.java', '.kt', '.go', '.sh', '.ps1', '.bat', '.rb', '.cs'}
_DOC_EXT = {'.md', '.rst', '.txt', '.html'}
_SET_EXT = {'.json', '.yml', '.yaml', '.toml', '.ini', '.cfg'}

_B = r'(?<![A-Za-z0-9_])'
RISK_PATTERNS = {
    'network': [r'urllib', _B + r'requests\.\w', r'http\.client', r'socket', r'curl ', r'wget ',
                _B + r'fetch\(', r'httpx'],
    'process': [r'subprocess', r'os\.system', r'Popen', r'shell=True', r'child_process',
                r'Runtime\.getRuntime', r'ProcessBuilder'],
    'exec': [_B + r'eval\(', _B + r'exec\(', r'pickle\.load', r'yaml\.load\(', r'__import__',
             r'importlib\.import_module'],
    'delete': [r'os\.remove', r'shutil\.rmtree', r'\.unlink\(', r'rm -rf', r'git reset --hard', r'git clean',
               r'(?i:DROP TABLE)'],
}
RISK_RE = {k: re.compile('|'.join(v)) for k, v in RISK_PATTERNS.items()}
SECRET_RE = re.compile(r'password|passwd|token|api_key|secret', re.I)
TEST_FUNC_RES = [re.compile(r'def test_'), re.compile(r'@Test'), re.compile(r'\b(it|test)\(')]

LOOKALIKE = {'A': 'А', 'B': 'В', 'E': 'Е', 'K': 'К', 'M': 'М', 'H': 'Н', 'C': 'С', 'O': 'О', 'P': 'Р',
             'T': 'Т', 'X': 'Х', 'a': 'а', 'e': 'е', 'o': 'о', 'p': 'р', 'c': 'с', 'x': 'х'}


class Fail(Exception):
    def __init__(self, msg, code=2):
        Exception.__init__(self, msg)
        self.msg = msg
        self.code = code


# ---------------------------------------------------------------- общие функции

def say(*a):
    print(*a)


def norm_ws(s):
    return ' '.join(str(s).split())


def decode_bytes(b):
    try:
        return b.decode('utf-8-sig')
    except UnicodeDecodeError:
        return b.decode('cp1251', errors='replace')


def split_lines(text):
    lines = text.split('\n')
    if lines and lines[-1] == '':
        lines.pop()
    return lines


def is_binary(b):
    return b'\x00' in b[:4096]


class use_out:
    """Временно делает корнем прогона другую папку: один и тот же код считает любой прогон."""

    def __init__(self, path):
        self.path = os.path.abspath(path)

    def __enter__(self):
        self.old = _ROOT['out']
        _ROOT['out'] = self.path
        return self

    def __exit__(self, *a):
        _ROOT['out'] = self.old
        return False


def out_path(*parts):
    cur = _ROOT['out']
    p = os.path.abspath(os.path.join(cur, *parts))
    root = os.path.normcase(os.path.abspath(cur))
    q = os.path.normcase(p)
    if q != root and not q.startswith(root + os.sep):
        raise Fail('Внутренняя ошибка: путь вне папки out/: ' + p)
    return p


def write_atomic(path, text):
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    tmp = path + '.tmp' + str(os.getpid())
    try:
        with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def write_json(path, obj):
    write_atomic(path, json.dumps(obj, ensure_ascii=False, indent=1) + '\n')


def read_json_file(path):
    with open(path, 'rb') as f:
        raw = f.read()
    return json.loads(decode_bytes(raw))


def rel_posix(p):
    return p.replace('\\', '/')


def pct_str(x, nd=1):
    if x is None:
        return '—'
    return ('%.' + str(nd) + 'f') % x


def fix_lookalike(s):
    """Латинские буквы, похожие на русские, в коде раздела/параметра заменяются русскими."""
    return ''.join(LOOKALIKE.get(ch, ch) for ch in str(s).strip())


# ---------------------------------------------------------------- рубрика и состояние

class Rubric:
    def __init__(self):
        if not os.path.isfile(RUBRIC_PATH):
            raise Fail('Не найден rubric.json рядом со скриптом: ' + RUBRIC_PATH)
        with open(RUBRIC_PATH, 'rb') as f:
            raw = f.read()
        self.sha = hashlib.sha256(raw).hexdigest()
        try:
            self.data = json.loads(decode_bytes(raw))
        except ValueError as e:
            raise Fail('rubric.json не разбирается: ' + str(e))
        self.scales = self.data['scales']
        self.axes = self.data['axes']
        self.profiles = self.data['profiles']
        self.sections = self.data['sections']
        self.sec_by_id = {s['id']: s for s in self.sections}
        self.param_by_id = {}
        self.sec_of_param = {}
        for s in self.sections:
            for p in s['params']:
                self.param_by_id[p['id']] = p
                self.sec_of_param[p['id']] = s['id']
        self.version = self.data.get('version', '')
        self.total_excludes = set(self.data.get('total_excludes_scales', []))
        self.core = list(self.data.get('core_sections', []))
        self.switches = self.data.get('switches', {})
        self.default_profile = self.data.get('default_profile') or next(iter(self.data['profiles']))
        sc = self.data['score']
        self.score_cfg = sc
        self.passport_scores = sc['passport_level_scores']
        self.two_from = sc['two_evidence_from']
        self.two_scales = sc['two_evidence_scales']
        self.band_names = [str(a) if a == b else '%d–%d' % (a, b) for a, b in sc['bands']]

    def section(self, letter):
        letter = fix_lookalike(letter).upper()
        if letter not in self.sec_by_id:
            raise Fail('Нет раздела «%s». Разделы: %s.' % (letter, ', '.join(self.sec_by_id)))
        return self.sec_by_id[letter]


RUBRIC20_SHA = '7dd0a2db1c982769625c0e0a252953d7f0a2e07d3689411a85686956cfb0c3f5'
_RUB = {}


def get_rubric():
    if 'r' not in _RUB:
        _RUB['r'] = Rubric()
    return _RUB['r']


def guard_run(rubric, state):
    """Прогон, сделанный по другой рубрике, команды не принимают и ничего в нём не меняют."""
    sha = state.get('rubric_sha256')
    if sha == rubric.sha:
        return
    if sha == RUBRIC20_SHA:
        raise Fail('Этот прогон сделан по рубрике 2.0, а рядом лежит рубрика %s: отложите его командой keep МЕТКА и начните новый (init). '
                   'Папка прогона не изменена.' % rubric.version, 2)
    raise Fail('Этот прогон сделан по другой рубрике (хеш %s), а рядом лежит рубрика %s (хеш %s): отложите его командой keep МЕТКА '
               'и начните новый (init). Папка прогона не изменена.' % (str(sha)[:12], rubric.version, rubric.sha[:12]), 2)


def load_state(must_exist=True):
    p = out_path('state.json')
    if not os.path.isfile(p):
        if must_exist:
            raise Fail('Нет файла out/state.json. Сначала выполните: python bench-static/bench.py init '
                       '--solution ИМЯ=ПУТЬ_К_РЕШЕНИЮ')
        return None
    try:
        return read_json_file(p)
    except ValueError as e:
        raise Fail('out/state.json не разбирается (%s). Исправьте файл или удалите его и повторите init.' % e)


def find_solution(state, name):
    for s in state['solutions']:
        if s['name'] == name:
            return s
    names = ', '.join(s['name'] for s in state['solutions']) or '(пусто)'
    raise Fail('Решения «%s» нет. Известные решения: %s.' % (name, names))


def valid_solution_name(name):
    if not re.match(r'^[A-Za-zА-Яа-яЁё0-9_][A-Za-zА-Яа-яЁё0-9_.\- ]{0,63}$', name):
        return False
    if name.endswith('.') or name.endswith(' ') or name in RESERVED_NAMES or name.lower() in ('сверка', 'sverka'):
        return False
    return True


# ---------------------------------------------------------------- паспорт

def classify(rel):
    parts = rel.split('/')
    name = parts[-1]
    dirs = [p.lower() for p in parts[:-1]]
    lname = name.lower()
    ext = os.path.splitext(lname)[1]
    if any(d in ('test', 'tests', '__tests__') for d in dirs) or \
            any(fnmatch.fnmatchcase(name, pat) for pat in _TEST_NAME_PATTERNS):
        return 'tests'
    if lname in _INSTR_NAMES or (ext in ('.md', '.txt', '.toml') and any(d in _INSTR_DIRS for d in dirs)):
        return 'instructions'
    if ext in _CODE_EXT:
        return 'code'
    if ext == '.json' and (any(d in ('schemas', 'schema') for d in dirs) or lname.endswith('.schema.json')):
        return 'schemas'
    if ext in _DOC_EXT:
        return 'docs'
    if ext in _SET_EXT:
        return 'settings'
    return 'other'


def walk_solution(root):
    """Возвращает список файлов (rel, kind, text, lines) и счётчики пропусков."""
    files = []
    skipped = {'big': 0, 'binary': 0, 'unreadable': 0, 'symlink': 0}
    for dirpath, dirnames, filenames in os.walk(root, topdown=True):
        dirnames[:] = sorted(d for d in dirnames if d.lower() not in SKIP_DIRS
                             and not os.path.islink(os.path.join(dirpath, d)))
        for fn in sorted(filenames):
            full = os.path.join(dirpath, fn)
            if os.path.islink(full):
                skipped['symlink'] += 1
                continue
            try:
                size = os.path.getsize(full)
                if size > MAX_FILE_BYTES:
                    skipped['big'] += 1
                    continue
                with open(full, 'rb') as f:
                    b = f.read()
            except OSError:
                skipped['unreadable'] += 1
                continue
            if is_binary(b):
                skipped['binary'] += 1
                continue
            rel = rel_posix(os.path.relpath(full, root))
            text = decode_bytes(b)
            files.append({'rel': rel, 'kind': classify(rel), 'text': text, 'lines': split_lines(text),
                          'bytes': len(b)})
    return files, skipped


def iter_paragraphs(lines):
    cur = []
    start = 0
    for i, l in enumerate(lines, 1):
        if l.strip() == '':
            if cur:
                yield start, norm_ws(' '.join(cur))
                cur = []
        else:
            if not cur:
                start = i
            cur.append(l)
    if cur:
        yield start, norm_ws(' '.join(cur))


def tarjan_scc(graph):
    index = {}
    low = {}
    on = set()
    stack = []
    result = []
    counter = [0]
    for v0 in graph:
        if v0 in index:
            continue
        work = [(v0, iter(sorted(graph[v0])))]
        index[v0] = low[v0] = counter[0]
        counter[0] += 1
        stack.append(v0)
        on.add(v0)
        while work:
            v, it = work[-1]
            adv = False
            for w in it:
                if w not in index:
                    index[w] = low[w] = counter[0]
                    counter[0] += 1
                    stack.append(w)
                    on.add(w)
                    work.append((w, iter(sorted(graph.get(w, ())))))
                    adv = True
                    break
                elif w in on:
                    low[v] = min(low[v], index[w])
            if adv:
                continue
            work.pop()
            if work:
                u = work[-1][0]
                low[u] = min(low[u], low[v])
            if low[v] == index[v]:
                comp = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                result.append(comp)
    return result


def analyze_python(files):
    res = {'files': 0, 'parse_errors': 0, 'functions': 0, 'long_functions': 0, 'annotated_functions': 0,
           'annotated_share': 0.0, 'bare_except': 0, 'except_exception_pass': 0, 'import_cycles': 0,
           'import_cycle_groups': []}
    mods = {}
    trees = {}
    for f in files:
        if f['kind'] != 'code' or not f['rel'].endswith('.py'):
            continue
        res['files'] += 1
        try:
            tree = ast.parse(f['text'])
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            res['parse_errors'] += 1
            continue
        trees[f['rel']] = tree
        parts = f['rel'][:-3].split('/')
        if parts[-1] == '__init__':
            parts = parts[:-1]
        if parts:
            mods[f['rel']] = '.'.join(parts)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                res['functions'] += 1
                end = getattr(node, 'end_lineno', node.lineno) or node.lineno
                if end - node.lineno + 1 > 80:
                    res['long_functions'] += 1
                a = node.args
                allargs = list(a.posonlyargs) + list(a.args) + list(a.kwonlyargs)
                if a.vararg:
                    allargs.append(a.vararg)
                if a.kwarg:
                    allargs.append(a.kwarg)
                allargs = [x for x in allargs if x.arg not in ('self', 'cls')]
                if node.returns is not None and all(x.annotation is not None for x in allargs):
                    res['annotated_functions'] += 1
            elif isinstance(node, ast.ExceptHandler):
                if node.type is None:
                    res['bare_except'] += 1
                elif isinstance(node.type, ast.Name) and node.type.id == 'Exception' and \
                        len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                    res['except_exception_pass'] += 1
    if res['functions']:
        res['annotated_share'] = round(res['annotated_functions'] / res['functions'], 4)
    # граф импортов между своими модулями
    full = {}
    for rel, m in mods.items():
        full[m] = rel
    suffix = {}
    for m in full:
        ps = m.split('.')
        for i in range(1, len(ps)):
            suffix.setdefault('.'.join(ps[i:]), set()).add(m)
    suffix = {k: next(iter(v)) for k, v in suffix.items() if len(v) == 1 and k not in full}

    def own(name):
        ps = name.split('.')
        while ps:
            n = '.'.join(ps)
            if n in full:
                return n
            if n in suffix:
                return suffix[n]
            ps.pop()
        return None

    graph = {m: set() for m in full}
    for rel, tree in trees.items():
        if rel not in mods:
            continue
        me = mods[rel]
        is_pkg = rel.endswith('__init__.py')
        pkg = me.split('.') if is_pkg else me.split('.')[:-1]
        for node in ast.walk(tree):
            targets = []
            if isinstance(node, ast.Import):
                targets = [al.name for al in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    keep = len(pkg) - (node.level - 1)
                    if keep < 0:
                        continue
                    base = pkg[:keep]
                    modname = '.'.join(base + (node.module.split('.') if node.module else []))
                else:
                    modname = node.module or ''
                if modname:
                    targets.append(modname)
                for al in node.names:
                    if modname:
                        targets.append(modname + '.' + al.name)
                    elif node.level:
                        targets.append('.'.join(pkg[:len(pkg) - (node.level - 1)] + [al.name]))
            for t in targets:
                o = own(t)
                if o and o != me:
                    graph[me].add(o)
    comps = [c for c in tarjan_scc(graph) if len(c) > 1]
    res['import_cycles'] = len(comps)
    res['import_cycle_groups'] = [sorted(c) for c in comps[:5]]
    return res


def analyze_deps(files):
    dep = {'files': [], 'requirements_lines': 0, 'requirements_pinned': 0, 'has_hash': False,
           'pyproject_dependencies': 0, 'package_json_dependencies': 0}
    for f in files:
        name = f['rel'].split('/')[-1].lower()
        if fnmatch.fnmatchcase(name, 'requirements*.txt') or name in ('pyproject.toml', 'package.json', 'pom.xml') \
                or fnmatch.fnmatchcase(name, 'build.gradle*'):
            dep['files'].append(f['rel'])
        if fnmatch.fnmatchcase(name, 'requirements*.txt'):
            joined = f['text']
            if '--hash' in joined:
                dep['has_hash'] = True
            for l in f['lines']:
                s = l.strip()
                if not s or s.startswith('#') or s.startswith('-'):
                    continue
                dep['requirements_lines'] += 1
                if '==' in s:
                    dep['requirements_pinned'] += 1
        elif name == 'pyproject.toml' and tomllib is not None:
            try:
                d = tomllib.loads(f['text'])
                dep['pyproject_dependencies'] += len(d.get('project', {}).get('dependencies', []) or [])
            except Exception:
                pass
        elif name == 'package.json':
            try:
                d = json.loads(f['text'])
                for k in ('dependencies', 'devDependencies'):
                    v = d.get(k)
                    if isinstance(v, dict):
                        dep['package_json_dependencies'] += len(v)
            except ValueError:
                pass
    return dep


TOC_LIMIT = 16 * 1024
_TOC_JS = ('function', 'class', 'export', 'public class', 'func')


def toc_names(rel, lines):
    ext = os.path.splitext(rel.lower())[1]
    out = []
    for l in lines:
        t = l.rstrip()
        if ext == '.md':
            if t.startswith('#'):
                out.append(t.strip()[:80])
        elif ext == '.py':
            if re.match(r'^(?:async\s+def|def|class)\s', t):
                out.append(t.split('(')[0].split(':')[0].strip()[:80])
        elif ext in ('.js', '.ts', '.java', '.kt', '.go'):
            if t.startswith(_TOC_JS):
                out.append(t.strip()[:80])
        if len(out) >= 12:
            break
    return out


def render_toc(entries, per):
    res = []
    for e in entries:
        h = '- %s (%d стр.)' % (e['path'], e['lines'])
        nm = e['names'][:per]
        if nm:
            h += ': ' + '; '.join(nm)
        res.append(h)
    return res


def build_toc(files):
    """Оглавление решения: по каждому текстовому файлу путь, число строк и до 12 заголовков; не больше 16 КБ."""
    entries = [{'path': f['rel'], 'lines': len(f['lines']), 'names': toc_names(f['rel'], f['lines'])}
               for f in sorted(files, key=lambda x: x['rel'])]
    for per in (12, 6, 3, 0):
        text = '\n'.join(render_toc(entries, per))
        if len(text.encode('utf-8')) <= TOC_LIMIT:
            return {'text': text, 'files': len(entries), 'shown': len(entries), 'names_per_file': per,
                    'bytes': len(text.encode('utf-8'))}
    lo, hi = 0, len(entries)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        t = '\n'.join(render_toc(entries[:mid], 0) + ['… и ещё %d файлов' % (len(entries) - mid)])
        if len(t.encode('utf-8')) <= TOC_LIMIT:
            lo = mid
        else:
            hi = mid - 1
    text = '\n'.join(render_toc(entries[:lo], 0) + ['… и ещё %d файлов' % (len(entries) - lo)])
    return {'text': text, 'files': len(entries), 'shown': lo, 'names_per_file': 0, 'bytes': len(text.encode('utf-8'))}


def build_passport(name, root, state, rubric):
    t0 = time.time()
    window = state['window_tokens']
    bpt = state['bytes_per_token']
    files, skipped = walk_solution(root)
    kinds = {k: {'files': 0, 'lines': 0, 'bytes': 0} for k in KIND_ORDER}
    for f in files:
        k = kinds[f['kind']]
        k['files'] += 1
        k['lines'] += len(f['lines'])
        k['bytes'] += f['bytes']
    instr = []
    skills = 0
    agent_specs = 0
    for f in files:
        base = f['rel'].split('/')[-1]
        if base.upper() == 'SKILL.MD':
            skills += 1
        if 'agents' in [p.lower() for p in f['rel'].split('/')[:-1]]:
            agent_specs += 1
        if f['kind'] == 'instructions':
            tok = f['bytes'] / bpt
            instr.append({'path': f['rel'], 'bytes': f['bytes'], 'tokens': round(tok),
                          'window_share': round(tok / window, 6)})
    instr.sort(key=lambda x: (-x['bytes'], x['path']))
    max_share = max([i['window_share'] for i in instr] or [0.0])
    total_instr = sum(i['bytes'] for i in instr)
    # тесты
    tfuncs = 0
    for f in files:
        if f['kind'] == 'tests':
            for rx in TEST_FUNC_RES:
                tfuncs += len(rx.findall(f['text']))
    code_lines = kinds['code']['lines']
    test_lines = kinds['tests']['lines']
    ratio = round(test_lines / code_lines, 6) if code_lines else 0.0
    # места риска
    risk = {k: [] for k in RISK_PATTERNS}
    risk_totals = {k: 0 for k in RISK_PATTERNS}
    secret_files = {}
    shebang = []
    for f in files:
        if f['lines'] and f['lines'][0].startswith('#!'):
            shebang.append(f['rel'])
        if f['kind'] not in ('code', 'instructions'):
            continue
        for i, line in enumerate(f['lines'], 1):
            if len(line) > 4000:
                line = line[:4000]
            for k, rx in RISK_RE.items():
                if rx.search(line):
                    risk_totals[k] += 1
                    if len(risk[k]) < 200:
                        risk[k].append('%s:%d' % (f['rel'], i))
            n = len(SECRET_RE.findall(line))
            if n:
                secret_files[f['rel']] = secret_files.get(f['rel'], 0) + n
    secret_list = sorted(secret_files.items(), key=lambda kv: (-kv[1], kv[0]))
    # повторы в инструкциях
    seen = {}
    for f in files:
        if f['kind'] != 'instructions':
            continue
        for ln, para in iter_paragraphs(f['lines']):
            if len(para) >= 200:
                seen.setdefault(para, []).append('%s:%d' % (f['rel'], ln))
    dups = [v for v in seen.values() if len(v) >= 2]
    dups.sort(key=lambda v: (-len(v), v[0]))
    py = analyze_python(files)
    deps = analyze_deps(files)
    # карта указателей
    markers = {}
    sec_count = {}
    for s in rubric.sections:
        markers[s['id']] = {m: [] for m in s['markers']}
        sec_count[s['id']] = 0
    low_markers = [(s['id'], m, m.lower()) for s in rubric.sections for m in s['markers']]
    for f in files:
        for i, line in enumerate(f['lines'], 1):
            ll = line[:3000].lower()
            if not ll.strip():
                continue
            for sid, m, lm in low_markers:
                if lm in ll:
                    lst = markers[sid][m]
                    if len(lst) < 6 and sec_count[sid] < 40:
                        lst.append('%s:%d' % (f['rel'], i))
                        sec_count[sid] += 1
    markers = {sid: {m: v for m, v in d.items() if v} for sid, d in markers.items()}
    metrics = {'max_instruction_window_share': max_share, 'test_to_code_ratio': ratio, 'code_lines': code_lines,
               'total_instruction_bytes': total_instr}
    return {
        'solution': name, 'window_tokens': window, 'bytes_per_token': bpt,
        'files_scanned': len(files), 'skipped': skipped,
        'kinds': kinds, 'skills_count': skills, 'agent_specs_count': agent_specs,
        'instructions': instr, 'max_instruction_window_share': max_share, 'total_instruction_bytes': total_instr,
        'tests': {'files': kinds['tests']['files'], 'functions': tfuncs, 'code_lines': code_lines,
                  'test_lines': test_lines, 'test_to_code_ratio': ratio},
        'deps': deps, 'risk': risk, 'risk_totals': risk_totals,
        'secret_words': {'total': sum(secret_files.values()), 'files': [{'file': k, 'count': v} for k, v in secret_list[:50]],
                         'files_count': len(secret_files)},
        'shebang_files': shebang,
        'duplicates': {'count': len(dups), 'first': [v for v in dups[:10]]},
        'python': py, 'markers': markers, 'metrics': metrics, 'toc': build_toc(files),
        'build_seconds': round(time.time() - t0, 2),
    }


# ---------------------------------------------------------------- задания

def cell_text(s):
    return norm_ws(s).replace('|', '/')


def fmt_pct(x):
    return ('%.1f' % (x * 100)).replace('.', ',') + ' %'


def word_gen(n):
    return 'решения' if (n % 10 == 1 and n % 100 != 11) else 'решений'


def word_acc(n):
    if n % 10 == 1 and n % 100 != 11:
        return 'решение'
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return 'решения'
    return 'решений'


def bands_text(rubric, levels):
    return '; '.join('%s — %s' % (rubric.band_names[i], cell_text(l)) for i, l in enumerate(levels))


def passport_lines(pp, section_id):
    out = []
    k = pp['kinds']
    total_files = sum(v['files'] for v in k.values())
    total_lines = sum(v['lines'] for v in k.values())
    out.append('Файлов разобрано: %d, строк: %d. Пропущено: больших %d, двоичных %d, нечитаемых %d.' % (
        total_files, total_lines, pp['skipped']['big'], pp['skipped']['binary'], pp['skipped']['unreadable']))
    out.append('По видам: ' + '; '.join('%s — %d файл., %d стр., %d байт' % (
        KIND_RU[n], k[n]['files'], k[n]['lines'], k[n]['bytes']) for n in KIND_ORDER) + '.')
    ins = pp['instructions']
    if ins:
        big = ins[0]
        out.append('Инструкции: %d файлов, всего %d байт; самая большая — %s (%d байт, около %d токенов, %s окна). '
                   'Навыков SKILL.md: %d; файлов описаний агентов: %d.' % (
                       len(ins), pp['total_instruction_bytes'], big['path'], big['bytes'], big['tokens'],
                       fmt_pct(big['window_share']), pp['skills_count'], pp['agent_specs_count']))
    else:
        out.append('Инструкций для модели не найдено. Навыков SKILL.md: %d; файлов описаний агентов: %d.' % (
            pp['skills_count'], pp['agent_specs_count']))
    t = pp['tests']
    out.append('Тесты: файлов %d, тестовых функций %d, строк тестов %d, строк кода %d, отношение %s.' % (
        t['files'], t['functions'], t['test_lines'], t['code_lines'], str(t['test_to_code_ratio']).replace('.', ',')))
    d = pp['deps']
    out.append('Зависимости: файлы описания — %s; строк в requirements %d, закреплено «==» %d, хеши %s; '
               'зависимостей в pyproject %d, в package.json %d.' % (
                   ', '.join(d['files']) or 'не найдены', d['requirements_lines'], d['requirements_pinned'],
                   'есть' if d['has_hash'] else 'нет', d['pyproject_dependencies'], d['package_json_dependencies']))
    dp = pp['duplicates']
    out.append('Повторы в инструкциях: %d абзацев (от 200 знаков) встречаются в двух и более местах.' % dp['count'])
    if section_id == 'Е' and dp['first']:
        for v in dp['first']:
            out.append('  повтор: ' + ', '.join(v))
    py = pp['python']
    out.append('Python: файлов %d (не разобралось %d), функций %d, длиннее 80 строк — %d, с полными аннотациями %s, '
               '«except:» без типа — %d, «except Exception: pass» — %d, циклов импорта — %d.' % (
                   py['files'], py['parse_errors'], py['functions'], py['long_functions'],
                   fmt_pct(py['annotated_share']), py['bare_except'], py['except_exception_pass'],
                   py['import_cycles']))
    if pp['shebang_files']:
        out.append('Файлы с первой строкой «#!»: %d: %s.' % (len(pp['shebang_files']), ', '.join(pp['shebang_files'][:10])))
    else:
        out.append('Файлов с первой строкой «#!»: 0.')
    if section_id == 'З':
        for key in RISK_PATTERNS:
            lst = pp['risk'][key]
            out.append('Места риска «%s» (строк всего %d): %s' % (
                RISK_RU[key], pp['risk_totals'][key], ', '.join(lst[:30]) or 'нет'))
        sw = pp['secret_words']
        out.append('Слова о секретах (только число совпадений): всего %d в %d файлах: %s' % (
            sw['total'], sw['files_count'], ', '.join('%s — %d' % (x['file'], x['count']) for x in sw['files'][:30]) or 'нет'))
    return out


# ---------------------------------------------------------------- задания (одно на раздел, для всех решений)

SVERKA_WORD = 'сверка'


def quote_arg(name):
    return '"%s"' % name if (' ' in name) else name


def band_of_score(rubric, sc):
    for i, (a, b) in enumerate(rubric.score_cfg['bands']):
        if a <= sc <= b:
            return i
    return -1


def scales_block(rubric, section, params, L):
    bn = rubric.band_names
    scales_seen = []
    for p in params:
        if 'passport' in p:
            continue
        if p['scale'] not in scales_seen:
            scales_seen.append(p['scale'])
    for sc in scales_seen:
        s = rubric.scales[sc]
        L.append('')
        L.append('Шкала %s — %s' % (sc, s['name']))
        if all(x.strip() for x in s['levels']):
            for i, lv in enumerate(s['levels']):
                L.append('  %s — %s' % (bn[i], lv))
        else:
            L.append('  ' + s['levels'][0] + ' (см. полосы баллов у параметра)')


def build_read_task(rubric, state, sol, section, pp, pass_no=1):
    """Задание чтения: один раздел одного решения."""
    n = len(state['solutions'])
    sid = section['id']
    name = sol['name']
    ans_dir = 'answers' if pass_no == 1 else 'answers2'
    ans_path = out_path(ans_dir, '%s-%s.json' % (sid, name))
    bench_rel = state.get('bench_rel', 'bench-static/bench.py')
    bn = rubric.band_names
    L = []
    L.append('# Оценка решения «%s», раздел %s. %s' % (name, sid, section['title']))
    L.append('')
    L.append('Ты оцениваешь одно решение задачи «из требований сделать тест-кейсы и автотесты» по готовому перечню параметров. '
             'Всего таких решений %d, каждое оценивается отдельно по одной и той же мерке; потом оценки сверят между собой. '
             'Другие решения сейчас не открывай. Решение лежит в папке: %s' % (n, sol['path']))
    L.append('Ничего не запускай, файлы решения не меняй, в сеть не ходи. Пиши только в файл ответа, названный в конце.')
    L.append('')
    L.append('## Правила')
    rules = [
        'По каждому параметру поставь балл от 0 до 10. Сначала выбери полосу по описанию шкалы: '
        'первое описание — %s; второе — %s; третье — %s; четвёртое — %s. Потом место внутри полосы: низ полосы — сделано частично '
        'или для одного случая, верх — сделано полностью и последовательно. Если возможности в решении нет вовсе — балл 0 с полем "searched" (ответ "na" не принимается).'
        % (bn[0], bn[1], bn[2], bn[3]),
        'Балл 1 и выше считается только с доказательством: файл решения (путь от корня решения), '
        'номер строки и дословная цитата из этой строки или соседних (от 15 до 300 знаков, копируй из файла, не пересказывай). '
        'Цитату проверит скрипт в папке решения: не найдёт в файле — оценка не засчитана.',
        'Балл %d и выше по шкале Г требует двух доказательств: сама проверка и то, что её проверяет.' % rubric.two_from,
        'Балл 0 требует списка "searched": какие слова и в каких папках ты искал (не меньше двух записей).',
        'Шкала Р — наоборот: высокий балл значит, что опасного действия в решении нет. Балл %d и выше по шкале Р подтверждается '
        'списком "searched" (что и где искал и не нашёл), а баллы ниже — местом, где действие делается.' % rubric.two_from,
        'Не знаешь — ставь ниже. Обещание в документации без работающего механизма — это полоса %s, не выше.' % bn[1],
        'Оценивай то, что есть в файлах, а не то, что решение о себе говорит.',
        'Читай прицельно: начни с мест из раздела «Где искать», потом ищи по словам из колонки «что смотреть». Весь код подряд не читай.',
        'В "note" — одно-два предложения по-русски: что именно нашёл и почему такой балл.',
        'В "observations" запиши до 8 наблюдений по разделу, которые не уложились в баллы: сильная сторона, '
        'слабое место, идея, которую стоит перенять, риск. У каждого — доказательство того же вида.',
        'Ставь балл по описанию полосы, а не по впечатлению от решения в целом. Сильное в одном параметре решение может быть слабым в другом.',
    ]
    if not any(p.get('scale') == 'Р' for p in section['params']):
        rules = [r for r in rules if not r.startswith('Шкала Р')]
    for i, r in enumerate(rules, 1):
        L.append('%d. %s' % (i, r))
    L.append('')
    L.append('## Шкалы')
    params = section['params']
    scales_block(rubric, section, params, L)
    L.append('')
    L.append('## Параметры')
    L.append('')
    L.append('| код | параметр | шкала | что смотреть | высший балл — когда | ноль — когда |')
    L.append('|---|---|---|---|---|---|')
    pcodes = []
    refcodes = []
    for p in params:
        if 'passport' in p:
            pcodes.append(p['id'])
            continue
        if p.get('reference'):
            refcodes.append(p['id'])
            lv = 'справочный: вместо балла поле "value" (короткий ответ словами или числом) и доказательство'
            zr = '—'
        elif p.get('levels'):
            lv = 'полосы: ' + bands_text(rubric, p['levels'])
            zr = '—'
        else:
            lv = cell_text(p.get('top', '')) or ('по шкале ' + p['scale'])
            zr = cell_text(p.get('zero', '')) or '—'
        L.append('| %s | %s | %s | %s | %s | %s |' % (p['id'], cell_text(p['title']), p['scale'],
                                                       cell_text(p.get('look', '')) or '—', lv, zr))
    L.append('')
    if pcodes:
        L.append('Эти параметры считает скрипт, их не оценивай: ' + ', '.join(pcodes))
    if refcodes:
        L.append('Справочные параметры (%s): вместо "score" дай поле "value" — короткий ответ словами или '
                 'числом (до 200 знаков) — и доказательство в "evidence".' % ', '.join(refcodes))
    L.append('')
    L.append('## Числа паспорта')
    L.append('')
    L.extend(passport_lines(pp, sid))
    L.append('')
    L.append('## Оглавление решения')
    L.append('')
    L.append((pp.get('toc') or {}).get('text') or '(текстовых файлов нет)')
    L.append('')
    L.append('## Где искать')
    L.append('')
    mk = pp['markers'].get(sid, {})
    if mk:
        for w, places in mk.items():
            L.append('%s → %s' % (w, ', '.join('«%s»' % x for x in places)))
    else:
        L.append('Указателей по словам раздела не найдено: ищи сам по колонке «что смотреть».')
    L.append('')
    L.append('## Куда и как писать ответ')
    L.append('Файл: %s  (кодировка UTF-8)' % ans_path)
    L.append('{"section": "%s", "solution": "%s", "params": [' % (sid, name))
    L.append('  {"id": "<код>", "score": 7, "evidence": [{"file": "путь/от/корня/решения.md", "line": 42, "quote": "дословная цитата"}], "searched": [], "note": "…"},')
    L.append('  {"id": "<код>", "score": 0, "evidence": [], "searched": ["слово — где искал", "слово — где искал"], "note": "…"}')
    L.append(' ],')
    L.append(' "observations": [{"kind": "сила", "text": "…", "evidence": [{"file": "…", "line": 1, "quote": "…"}]}]}')
    L.append('kind — одно из: "сила", "слабость", "идея", "риск". В ответе должны быть все параметры раздела, каждый один раз.')
    L.append('')
    cmd = 'python %s check %s %s' % (bench_rel, sid, quote_arg(name))
    if pass_no == 2:
        cmd += ' --pass 2'
    L.append('Когда файл записан, выполни: ' + cmd)
    L.append('Скрипт напечатает, что не засчитано и почему. Исправь эти записи и выполни проверку ещё раз. '
             'Больше двух кругов исправлений не делай.')
    return '\n'.join(L) + '\n'


# ---------------------------------------------------------------- сверка: пути, хеши, устаревание

SV_MAX_ENTRIES = 120


def sv_stem(sid, k=None, n=1):
    return '%s-%s' % (sid, SVERKA_WORD) + ('-%d' % k if (k and n and n > 1) else '')


def sv_paths(sid, k=None, n=1):
    stem = sv_stem(sid, k, n)
    return {'stem': stem, 'task': out_path('tasks', stem + '.md'),
            'map': out_path('tasks', stem + '.map.json'),
            'answer': out_path('answers', stem + '.json'),
            'checked': out_path('checked', stem + '.json')}


def sv_files(sid):
    """Все файлы частей сверки раздела: {'tasks': [...], 'answers': [...], 'checked': [...]} (имена, не пути)."""
    rx = re.compile(r'^' + re.escape(sid) + '-' + SVERKA_WORD + r'(?:-\d+)?(?:\.map)?\.(?:md|json)$')
    res = {}
    for d in ('tasks', 'answers', 'checked'):
        p = out_path(d)
        res[d] = sorted(f for f in os.listdir(p) if rx.match(f)) if os.path.isdir(p) else []
    return res


def sv_remove_tasks(sid):
    for f in sv_files(sid)['tasks']:
        os.remove(out_path('tasks', f))


def file_sha(path):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def read_hashes(state, sid):
    """Хеши принятых файлов чтения раздела по всем решениям; None, если чтение принято не у всех."""
    h = {}
    for s in state['solutions']:
        p = out_path('checked', '%s-%s.json' % (sid, s['name']))
        if not os.path.isfile(p):
            return None
        h[s['name']] = file_sha(p)
    for hs in switch_hosts(get_rubric(), sid):
        for s in state['solutions']:
            p = out_path('checked', '%s-%s.json' % (hs, s['name']))
            h['%s/%s' % (hs, s['name'])] = file_sha(p) if os.path.isfile(p) else ''
    return h


def switch_hosts(rubric, sid):
    res = []
    for p in rubric.sec_by_id[sid]['params']:
        sw = rubric.switches.get(p.get('requires', ''), {})
        if 'param' in sw:
            hs = rubric.sec_of_param.get(sw['param'])
            if hs and hs != sid and hs not in res:
                res.append(hs)
    return res


def sw_off_reason(rubric, p, host_score, metrics):
    """Причина «неприменимо» по выключателю параметра или None. Неизвестное — не выключаем."""
    sw = rubric.switches.get(p.get('requires', ''))
    if not sw:
        return None
    if 'param' in sw:
        v = host_score(sw['param'])
        return sw['off_text'] if (isinstance(v, int) and not isinstance(v, bool) and v < sw['min_score']) else None
    if 'passport' in sw and metrics is not None:
        return sw['off_text'] if metrics.get(sw['passport'], 0) < sw['min_value'] else None
    return None


def archive_sverka(sid):
    """Переносит ответы и принятые файлы всех частей сверки раздела в old/ (с меткой времени)."""
    ts = time.strftime('%Y%m%d-%H%M%S')
    moved = []
    fl = sv_files(sid)
    for d in ('answers', 'checked'):
        for f in fl[d]:
            src = out_path(d, f)
            if not os.path.isfile(src):
                continue
            base = f[:-5]
            k = 0
            while True:
                dest = out_path(d, 'old', '%s-%s%s.json' % (base, ts, ('-%d' % k) if k else ''))
                if not os.path.exists(dest):
                    break
                k += 1
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            os.replace(src, dest)
            moved.append(dest)
    return moved


def scrub_text(text, name_list, file_list):
    t = str(text)
    for nm in sorted(set(name_list), key=lambda x: -len(x)):
        if nm:
            t = re.sub(r'(?<!\w)' + re.escape(nm) + r'(?!\w)', 'решение', t, flags=re.I)
    for fp in sorted(set(file_list), key=lambda x: -len(x)):
        if fp:
            t = t.replace(fp, 'файл')
            base = fp.split('/')[-1]
            if base and '.' in base:
                t = t.replace(base, 'файл')
    t = re.sub(r'(?<![\w/.\-])(?:[\w.\-]+/)+[\w\-]+\.[A-Za-z]{1,5}\b', 'файл', t)
    t = re.sub(r'\b[\w\-]+\.(?:md|py|json|txt|toml|yml|yaml|sh|ps1|bat|js|ts|java|kt|go|rb|cs|ini|cfg|rst|html)\b', 'файл', t)
    return t


def sv_numbers(names, pid):
    """Детерминированная раздача номеров: зерно из состава решений и кода параметра."""
    seed = hashlib.sha256('|'.join(sorted(names)).encode('utf-8')).hexdigest()
    order = sorted(names, key=lambda n: hashlib.sha256(('%s|%s|%s' % (seed, pid, n)).encode('utf-8')).hexdigest())
    return {str(i + 1): n for i, n in enumerate(order)}


def load_read_checked(sid, name, pass_no=1):
    _, cdir = answer_dirs(pass_no)
    p = out_path(cdir, '%s-%s.json' % (sid, name))
    if not os.path.isfile(p):
        return None
    try:
        d = read_json_file(p)
    except ValueError:
        return None
    return d if isinstance(d, dict) and isinstance(d.get('params'), list) else None


def build_sverka(rubric, state, section, hashes):
    """Возвращает список частей [(текст задания, карта)]; пустой, если сравнивать нечего."""
    sols = state['solutions']
    names = [s['name'] for s in sols]
    sid = section['id']
    reads = {n: load_read_checked(sid, n, 1) for n in names}
    bn = rubric.band_names
    metr = {}
    for n in names:
        pj = out_path(n, 'passport.json')
        metr[n] = read_json_file(pj)['metrics'] if os.path.isfile(pj) else None

    def host_read(n, hp):
        hc = load_read_checked(rubric.sec_of_param[hp], n, 1)
        for rr in (hc['params'] if hc else []):
            if rr['id'] == hp and rr['status'] == 'accepted' and isinstance(rr['score'], int):
                return rr['score']
        return None
    entries = []
    nmap = {}
    scored = {}
    order = []
    for p in section['params']:
        if 'passport' in p or p.get('reference'):
            continue
        nums = sv_numbers(names, p['id'])
        lines = []
        sc_map = {}
        for k in sorted(nums, key=int):
            n = nums[k]
            if sw_off_reason(rubric, p, lambda hp, n=n: host_read(n, hp), metr[n]):
                continue
            r = None
            for rr in reads[n]['params']:
                if rr['id'] == p['id']:
                    r = rr
            if r is None or r['status'] != 'accepted':
                lines.append('- № %s — не засчитано.' % k)
                continue
            if r['score'] == 'na':
                lines.append('- № %s — неприменимо.' % k)
                continue
            files = [e['file'] for e in r['evidence']]
            note = scrub_text(r['note'], names, files).strip().rstrip('.')
            part = '- № %s — балл %d. Пояснение: %s.' % (k, r['score'], note)
            if r['evidence']:
                part += ' Цитаты: ' + '; '.join('«%s»' % scrub_text(e['quote'], names, []) for e in r['evidence']) + '.'
            if r['searched']:
                part += ' Искал: ' + '; '.join(scrub_text(x, names, files) for x in r['searched']) + '.'
            lines.append(part)
            sc_map[k] = r['score']
        if not sc_map:
            continue
        head = '### %s. %s (шкала %s) — что смотреть: %s' % (p['id'], cell_text(p['title']), p['scale'],
                                                               cell_text(p.get('look', '')) or '—')
        blk = [head]
        if p.get('levels'):
            blk.append(bands_text(rubric, p['levels']))
        blk.extend(lines)
        entries.append(blk)
        order.append(p['id'])
        nmap[p['id']] = nums
        scored[p['id']] = sc_map
    if not entries:
        return []
    groups = []
    cur_g = []
    cnt = 0
    for pid in order:
        c = len(scored[pid])
        if cur_g and cnt + c > SV_MAX_ENTRIES:
            groups.append(cur_g)
            cur_g = []
            cnt = 0
        cur_g.append(pid)
        cnt += c
    if cur_g:
        groups.append(cur_g)
    n_parts = len(groups)
    result = []
    for k, part_ids in enumerate(groups, 1):
        ans_path = sv_paths(sid, k, n_parts)['answer']
        stem_word = sv_stem(sid, k, n_parts)[len(sid) + 1:]
        bench_rel = state.get('bench_rel', 'bench-static/bench.py')
        L = []
        L.append('# Сверка оценок, раздел %s. %s' % (sid, section['title']) + ((' — часть %d из %d' % (k, n_parts)) if n_parts > 1 else ''))
        L.append('')
        L.append('Несколько решений уже оценены по параметрам этого раздела — каждое отдельно, по одной и той же шкале. Твоя работа — проверить, что мерка была одна: одинаковые доказательства должны давать одинаковый балл.')
        L.append('Решения скрыты за номерами, и у каждого параметра номера розданы заново: № 1 у одного параметра и № 1 у другого — разные решения. Не пытайся угадать, чьё что.')
        L.append('Файлы решений не открывай: суди только по тому, что написано ниже. Ничего не запускай, в сеть не ходи. Пиши только в файл ответа.')
        L.append('')
        L.append('## Правила')
        L.append('1. По каждому параметру сравни записи между собой и поставь каждому номеру итоговый балл.')
        L.append('2. Балл можно двигать только внутри его полосы (полосы показаны у шкалы). Перенести в другую полосу нельзя: если считаешь, что полоса выбрана неверно (например, одинаковые доказательства стоят в разных полосах), оставь балл как есть, назови такие номера в поле "doubt" и объясни в "compare". Эти записи потом посмотрит человек.')
        L.append('3. Одинаковые по сути доказательства — одинаковый балл. Сделано полнее и надёжнее — выше внутри полосы. Не видишь причины менять — оставь прежний балл: это нормальный ответ.')
        L.append('4. Длина пояснения и число цитат сами по себе не повод для высокого балла: смотри, что именно доказано.')
        L.append('5. Записи с пометкой «неприменимо» и «не засчитано» не трогай и в ответ не включай.')
        L.append('6. В "compare" — от одного до трёх предложений: чем решения различаются по этому параметру и у кого сильнее. Называй решения так: № 1, № 2.')
        L.append('7. Мерка одна для всех: если у всех сделано хорошо, у всех высокий балл.')
        L.append('')
        L.append('## Шкалы')
        scales_block(rubric, section, [p for p in section['params'] if p['id'] in part_ids], L)
        L.append('')
        L.append('## Параметры и записи')
        for blk in [entries[order.index(i)] for i in part_ids]:
            L.append('')
            L.extend(blk)
        L.append('')
        L.append('## Куда и как писать ответ')
        L.append('Файл: %s  (кодировка UTF-8)' % ans_path)
        L.append('{"section": "%s", "params": [' % sid)
        L.append('  {"id": "<код>", "compare": "чем различаются и у кого сильнее; решения называй № 1, № 2", "scores": {"1": 7, "2": 0}, "doubt": []}')
        L.append(' ]}')
        L.append('В "scores" — все номера параметра, у которых есть балл (без «неприменимо» и «не засчитано»). В "doubt" — номера, у которых, по-твоему, неверно выбрана полоса; обычно пусто. В ответе должны быть все параметры из списка выше.')
        L.append('')
        L.append('Когда файл записан, выполни: python %s check %s %s' % (bench_rel, sid, stem_word))
        L.append('Скрипт напечатает, что не принято и почему. Исправь и выполни проверку ещё раз. Больше двух кругов исправлений не делай.')
        mp = {'section': sid, 'solutions': names, 'read_hashes': hashes, 'part': k, 'parts_total': n_parts,
              'params': {i: nmap[i] for i in part_ids}, 'scored': {i: scored[i] for i in part_ids}}
        result.append(('\n'.join(L) + '\n', mp))


    return result


def sv_info(state, sid):
    """Состояние сверки раздела по файлам: части, свежесть, принятые части."""
    names = [x['name'] for x in state['solutions']]
    cur = read_hashes(state, sid)
    fl = sv_files(sid)
    maps = {}
    for f in fl['tasks']:
        m = re.match(r'^' + re.escape(sid) + '-' + SVERKA_WORD + r'(?:-(\d+))?\.map\.json$', f)
        if m:
            try:
                maps[int(m.group(1) or 1)] = read_json_file(out_path('tasks', f))
            except ValueError:
                maps[int(m.group(1) or 1)] = {}
    n = max([mp.get('parts_total', 1) for mp in maps.values()] or [0])
    fresh = bool(cur is not None and n and sorted(maps) == list(range(1, n + 1)) and all(
        mp.get('read_hashes') == cur and mp.get('solutions') == names and mp.get('parts_total', 1) == n
        for mp in maps.values()))
    parts = []
    stale = False
    for k in range(1, n + 1):
        pa = sv_paths(sid, k, n)
        chk = None
        if os.path.isfile(pa['checked']):
            try:
                chk = read_json_file(pa['checked'])
            except ValueError:
                chk = {}
            if not (fresh and chk.get('read_hashes') == cur and chk.get('solutions') == names
                    and chk.get('parts_total', 1) == n):
                stale = True
                chk = None
        ans = os.path.isfile(pa['answer'])
        if ans and not fresh:
            stale = True
        mp = maps.get(k, {})
        parts.append({'k': k, 'paths': pa, 'chk': chk, 'ans': ans, 'ids': list(mp.get('params', {})),
                      'entries': sum(len(v) for v in mp.get('scored', {}).values()),
                      'runs': chk.get('check_runs', 1) if chk else 0,
                      'rej': chk.get('summary', {}).get('rejected_count', 0) if chk else 0})
    good = {sv_stem(sid, k, n) + '.json' for k in range(1, n + 1)}
    for d in ('answers', 'checked'):
        if any(f not in good for f in fl[d]):
            stale = True
    return {'n': n, 'fresh': fresh, 'stale': stale, 'parts': parts, 'cur': cur}


def sv_part_done(p):
    return bool(p['chk']) and (p['rej'] == 0 or p['runs'] >= 3)


def sverka_status(state, sid):
    """'none' / 'partial' / 'ok' / 'stale' для сверки раздела целиком."""
    info = sv_info(state, sid)
    if info['stale']:
        return 'stale'
    got = sum(1 for p in info['parts'] if p['chk'])
    if info['n'] and got == info['n']:
        return 'ok'
    return 'partial' if got else 'none'


def refresh_sverka(rubric, state, sid, quiet=False):
    """Архивирует устаревшую сверку раздела и создаёт задания частей заново, если чтение раздела принято у всех.
    Возвращает 'stale', 'ready' или None."""
    names = [x['name'] for x in state['solutions']]
    info = sv_info(state, sid)
    event = None
    if info['stale']:
        moved = archive_sverka(sid)
        event = 'stale'
        if not quiet:
            say('Сверка раздела %s устарела (чтение раздела изменилось или изменился состав решений или число частей): '
                'ответы и принятые файлы всех частей перенесены в old/ (%d файл.), задания создаются заново.' % (sid, len(moved)))
    cur = info['cur']
    if cur is None or len(names) < 2:
        sv_remove_tasks(sid)
        return event
    parts = build_sverka(rubric, state, rubric.sec_by_id[sid], cur)
    sv_remove_tasks(sid)
    if not parts:
        return event
    n = len(parts)
    for k, (text, mp) in enumerate(parts, 1):
        pa = sv_paths(sid, k, n)
        write_atomic(pa['task'], text)
        write_json(pa['map'], mp)
    return event or 'ready'


def write_read_tasks(rubric, state, pps):
    for s in state['solutions']:
        for sec in rubric.sections:
            for pass_no, d in ((1, 'tasks'), (2, 'tasks2')):
                write_atomic(out_path(d, '%s-%s.md' % (sec['id'], s['name'])),
                             build_read_task(rubric, state, s, sec, pps[s['name']], pass_no))


# ---------------------------------------------------------------- команда init

def parse_args(args, spec):
    pos = []
    opts = {}
    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith('--'):
            key = a
            val = None
            if '=' in a:
                key, val = a.split('=', 1)
            if key not in spec:
                raise Fail('Неизвестный параметр «%s». Допустимые: %s.' % (key, ', '.join(spec) or 'нет'))
            if val is None:
                i += 1
                if i >= len(args):
                    raise Fail('У параметра %s нет значения.' % key)
                val = args[i]
            if spec[key] == 'multi':
                opts.setdefault(key, []).append(val)
            else:
                opts[key] = val
        else:
            pos.append(a)
        i += 1
    return pos, opts


def cmd_init(args):
    rubric = Rubric()
    pos, opts = parse_args(args, {'--solution': 'multi', '--window-tokens': 'one'})
    if pos:
        raise Fail('Лишние слова в команде: %s. Решения задаются так: --solution ИМЯ=ПУТЬ' % ' '.join(pos))
    sols_arg = opts.get('--solution', [])
    state = load_state(must_exist=False)
    for d in ('answers', 'answers2'):
        os.makedirs(out_path(d), exist_ok=True)
    if state is None:
        if not sols_arg:
            raise Fail('Нужно хотя бы одно решение: init --solution ИМЯ=ПУТЬ [--solution ИМЯ=ПУТЬ ...]')
        state = {'window_tokens': DEFAULT_WINDOW, 'bytes_per_token': BYTES_PER_TOKEN, 'rubric_sha256': rubric.sha,
                 'solutions': []}
    rebuild_all = False
    if '--window-tokens' in opts:
        try:
            w = int(opts['--window-tokens'])
            if w < 1000:
                raise ValueError
        except ValueError:
            raise Fail('--window-tokens должно быть целым числом не меньше 1000, получено «%s».' % opts['--window-tokens'])
        rebuild_all = (w != state['window_tokens'])
        state['window_tokens'] = w
    guard_run(rubric, state)
    try:
        rel = rel_posix(os.path.relpath(os.path.abspath(__file__), os.getcwd()))
    except ValueError:
        rel = 'bench-static/bench.py'
    state['bench_rel'] = rel
    touched = []
    added = []
    for item in sols_arg:
        if '=' not in item:
            raise Fail('Решение «%s» задано неверно. Нужно ИМЯ=ПУТЬ, например: --solution первое=D:\\папка\\решение' % item)
        name, path = item.split('=', 1)
        name = name.strip()
        path = path.strip().strip('"')
        if not valid_solution_name(name):
            raise Fail('Имя решения «%s» не подходит: буквы, цифры, «_», «-», «.», пробел; до 64 знаков; '
                       'без слэшей и зарезервированных имён (в том числе «сверка»).' % name)
        ap = os.path.abspath(path)
        if not os.path.isdir(ap):
            raise Fail('Папки решения «%s» нет: %s' % (name, ap))
        q = os.path.normcase(ap)
        o = os.path.normcase(os.path.abspath(_ROOT['out']))
        if q == o or q.startswith(o + os.sep):
            raise Fail('Решение не может лежать внутри папки out/ комплекта.')
        existing = [s for s in state['solutions'] if s['name'] == name]
        if existing:
            if os.path.normcase(existing[0]['path']) != q:
                say('Решение «%s» уже есть; путь заменён на %s. Ответы не тронуты.' % (name, ap))
                existing[0]['path'] = ap
            else:
                say('Решение «%s» уже есть; паспорт и задания пересобираются, ответы не тронуты.' % name)
        else:
            if len(state['solutions']) >= len(SOL_LETTERS):
                raise Fail('Слишком много решений (не больше %d).' % len(SOL_LETTERS))
            used = {s['letter'] for s in state['solutions']}
            letter = [l for l in SOL_LETTERS if l not in used][0]
            state['solutions'].append({'name': name, 'path': ap, 'letter': letter})
            added.append(name)
        if name not in touched:
            touched.append(name)
    write_json(out_path('state.json'), state)
    pps = {}
    for s in state['solutions']:
        name = s['name']
        ppath = out_path(name, 'passport.json')
        need = name in touched or rebuild_all or not os.path.isfile(ppath)
        if need:
            if not os.path.isdir(s['path']):
                raise Fail('Папки решения «%s» больше нет: %s' % (name, s['path']))
            say('Паспорт решения «%s» (%s)...' % (name, s['letter']))
            pp = build_passport(name, s['path'], state, rubric)
            write_json(ppath, pp)
            say('  файлов %d, паспорт за %s с' % (pp['files_scanned'], pp['build_seconds']))
        else:
            pp = read_json_file(ppath)
        pps[name] = pp
    write_read_tasks(rubric, state, pps)
    n_sv = 0
    for sec in rubric.sections:
        ev = refresh_sverka(rubric, state, sec['id'])
        if ev in ('ready', 'stale'):
            n_sv += len([f for f in sv_files(sec['id'])['tasks'] if f.endswith('.md')])
    say('Заданий чтения: %d (раздел × решение: %d × %d).' % (len(rubric.sections) * len(state['solutions']),
                                                              len(rubric.sections), len(state['solutions'])))
    if n_sv:
        say('Готовых заданий сверки: %d.' % n_sv)
    if added and len(state['solutions']) > len(added):
        say('Добавлены решения: %s. Сверки затронутых разделов устарели и будут сделаны после чтения новых решений.' % ', '.join(added))
    if not state['solutions']:
        return 0
    first = state['solutions'][0]
    say('')
    say('Дальше: дайте модели-оценщику задание %s' % out_path('tasks', '%s-%s.md' % (rubric.sections[0]['id'], first['name'])))
    say('Ход работы показывает команда: python %s status' % rel)
    return 0


# ---------------------------------------------------------------- проверка ответов

class EvidenceChecker:
    def __init__(self, root):
        self.root = root
        self.real_root = os.path.realpath(root)
        self.cache = {}

    def load(self, rel):
        if rel in self.cache:
            return self.cache[rel]
        res = self._load(rel)
        self.cache[rel] = res
        return res

    def _load(self, rel):
        r = rel.replace('\\', '/')
        if not r or '\x00' in r:
            return None, 'путь к файлу пуст'
        if r.startswith('/') or re.match(r'^[A-Za-z]:', r):
            return None, 'путь «%s» абсолютный; нужен путь от корня решения' % rel
        parts = [p for p in r.split('/') if p not in ('', '.')]
        if not parts or '..' in parts:
            return None, 'путь «%s» выходит за пределы решения или пуст' % rel
        full = os.path.join(self.root, *parts)
        real = os.path.realpath(full)
        a = os.path.normcase(real)
        b = os.path.normcase(self.real_root)
        if not (a == b or a.startswith(b + os.sep)):
            return None, 'путь «%s» ведёт за пределы решения' % rel
        if not os.path.isfile(real):
            return None, 'файла «%s» нет в этом решении' % '/'.join(parts)
        try:
            if os.path.getsize(real) > EVIDENCE_MAX_BYTES:
                return None, 'файл «%s» слишком велик для проверки' % '/'.join(parts)
            with open(real, 'rb') as f:
                b_ = f.read()
        except OSError as e:
            return None, 'файл «%s» не читается (%s)' % ('/'.join(parts), e.__class__.__name__)
        if is_binary(b_):
            return None, 'файл «%s» двоичный, нужен текстовый' % '/'.join(parts)
        lines = split_lines(decode_bytes(b_))
        tokens = []
        tl = []
        for i, l in enumerate(lines, 1):
            for t in l.split():
                tokens.append(t)
                tl.append(i)
        starts = []
        pos = 0
        for t in tokens:
            starts.append(pos)
            pos += len(t) + 1
        return {'rel': '/'.join(parts), 'norm': ' '.join(tokens), 'starts': starts, 'tl': tl}, None

    def verify(self, ev):
        if not isinstance(ev, dict):
            return None, 'доказательство должно быть объектом {"file","line","quote"}'
        f = ev.get('file')
        q = ev.get('quote')
        if not isinstance(f, str) or not f.strip():
            return None, 'у доказательства нет поля "file" (путь от корня решения)'
        if not isinstance(q, str):
            return None, 'у доказательства нет поля "quote" (дословная цитата)'
        nq = norm_ws(q)
        if len(nq) < 15:
            return None, 'цитата короче 15 знаков (%d)' % len(nq)
        if len(nq) > 300:
            return None, 'цитата длиннее 300 знаков (%d)' % len(nq)
        info, err = self.load(f.strip())
        if err:
            return None, err
        norm = info['norm']
        positions = []
        idx = norm.find(nq)
        while idx != -1 and len(positions) < 2000:
            positions.append(idx)
            idx = norm.find(nq, idx + 1)
        if not positions:
            return None, ('цитата не найдена в файле «%s» этого решения (сверка после склейки пробелов); '
                          'копируй текст из файла дословно и только из папки этого решения' % info['rel'])
        claimed = ev.get('line')
        if isinstance(claimed, bool) or not isinstance(claimed, int):
            claimed = None
        best = None
        for p in positions:
            k = bisect.bisect_right(info['starts'], p) - 1
            ln = info['tl'][k] if 0 <= k < len(info['tl']) else 1
            if best is None or (claimed is not None and abs(ln - claimed) < abs(best - claimed)):
                best = ln
        return {'file': info['rel'], 'line': best, 'quote': nq}, None


def parse_score(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int) and 0 <= v <= 10:
        return v
    if isinstance(v, float) and v in [float(i) for i in range(11)]:
        return int(v)
    if isinstance(v, str):
        s = v.strip().lower()
        if s.isdigit() and 0 <= int(s) <= 10:
            return int(s)
        if s == 'na':
            return 'na'
    return None


def new_record(pid):
    return {'id': pid, 'status': 'rejected', 'reason': '', 'score': None, 'evidence': [], 'note': '',
            'searched': [], 'value': None}


def check_entry(e, param, ec, rubric):
    pid = param['id']
    rec = new_record(pid)
    if not isinstance(e, dict):
        rec['reason'] = 'запись должна быть объектом {"score": ..., "evidence": [...], "note": "..."}'
        return rec
    ref = bool(param.get('reference'))
    scale = param['scale']
    raw = e.get('score')
    score = parse_score(raw)
    note = e.get('note')
    if not isinstance(note, str) or not (10 <= len(note.strip()) <= 600):
        n = len(note.strip()) if isinstance(note, str) else 0
        if not isinstance(note, str) or n == 0:
            rec['reason'] = 'нет поля "note" (одно-два предложения: что нашёл и почему такой балл)'
        elif n < 10:
            rec['reason'] = '"note" короче 10 знаков (%d)' % n
        else:
            rec['reason'] = '"note" длиннее 600 знаков (%d); сократи' % n
        return rec
    rec['note'] = note.strip()
    if score is None and not (ref and 'score' not in e):
        rec['reason'] = 'балл «%s» недопустим: нужно целое число 0–10' % (str(raw)[:30])
        return rec
    if score == 'na':
        rec['reason'] = '"na" больше не принимается: поставь балл; если возможности нет — 0 с полем searched'
        return rec
    evs = e.get('evidence', [])
    good = []
    bad = []
    if evs is None:
        evs = []
    if not isinstance(evs, list):
        rec['reason'] = '"evidence" должно быть списком'
        return rec
    for ev in evs[:20]:
        c, err = ec.verify(ev)
        if c:
            if all(c['quote'] != g['quote'] or c['file'] != g['file'] for g in good):
                good.append(c)
        else:
            bad.append(err)
    searched = e.get('searched', [])
    if not isinstance(searched, list):
        searched = []
    searched = [norm_ws(x) for x in searched if isinstance(x, str) and x.strip()]
    rec['searched'] = searched
    warn = ''
    if bad:
        warn = 'принято, но отброшено доказательств: %d (%s)' % (len(bad), '; '.join(bad[:3]))
    if ref:
        val = e.get('value')
        if isinstance(val, bool) or val is None:
            val = ''
        if isinstance(val, (int, float)):
            val = str(val)
        if not isinstance(val, str) or not val.strip():
            rec['reason'] = 'справочный параметр: нужно непустое поле "value" (короткий ответ словами или числом)'
            return rec
        val = val.strip()
        if len(val) > 200:
            rec['reason'] = '"value" длиннее 200 знаков (%d)' % len(val)
            return rec
        if not good:
            rec['reason'] = 'справочный параметр без верного доказательства' + ((': ' + bad[0]) if bad else '')
            return rec
        rec['status'] = 'accepted'
        rec['value'] = val
        rec['evidence'] = good
        rec['reason'] = warn
        return rec
    if scale == 'Р':
        # Шкала риска: верхняя полоса значит «действия нет вовсе» — цитатой это не показать, нужен список поисков.
        # Остальные баллы значат «действие есть» — нужно место, где оно делается.
        if score >= rubric.two_from:
            if len(searched) < 2 and not good:
                rec['reason'] = ('балл %d по шкале Р значит «действия нет»: нужен "searched" не меньше чем из двух записей '
                                 '(что и где искал); записей: %d' % (score, len(searched)))
                return rec
        elif not good:
            rec['reason'] = ('балл %d по шкале Р значит «действие есть»: нужно доказательство — место, где оно делается'
                             % score) + ((': ' + bad[0]) if bad else ' (поле "evidence" пусто)')
            return rec
        rec['status'] = 'accepted'
        rec['score'] = score
        rec['evidence'] = good
        rec['reason'] = warn
        return rec
    if score >= 1:
        if not good:
            rec['reason'] = 'балл %d без верного доказательства' % score + ((': ' + bad[0]) if bad else
                                                                            ' (поле "evidence" пусто)')
            return rec
        if score >= rubric.two_from and scale in rubric.two_scales:
            if len({g['quote'] for g in good}) < 2:
                rec['reason'] = ('балл %d и выше по шкале %s требует двух верных доказательств с разными цитатами '
                                 '(проверка и то, что её проверяет); верных: %d' % (rubric.two_from, scale, len(good)))
                return rec
        rec['status'] = 'accepted'
        rec['score'] = score
        rec['evidence'] = good
        rec['reason'] = warn
        return rec
    if len(searched) >= 2:
        rec['status'] = 'accepted'
        rec['score'] = 0
        rec['evidence'] = good
        return rec
    rec['reason'] = 'балл 0 требует "searched" не меньше чем из двух непустых записей (что и где искал); записей: %d' % len(searched)
    return rec


def check_observations(obs, ec):
    accepted = []
    rejected = []
    if obs is None:
        return accepted, rejected
    if not isinstance(obs, list):
        return accepted, ['"observations" должно быть списком']
    for i, o in enumerate(obs, 1):
        tag = 'наблюдение %d' % i
        if i > 8:
            rejected.append('%s: сверх лимита в 8 наблюдений' % tag)
            continue
        if not isinstance(o, dict):
            rejected.append('%s: должно быть объектом' % tag)
            continue
        kind = o.get('kind')
        text = o.get('text')
        if kind not in ('сила', 'слабость', 'идея', 'риск'):
            rejected.append('%s: kind «%s» недопустим, нужно одно из: сила, слабость, идея, риск' % (tag, str(kind)[:20]))
            continue
        if not isinstance(text, str) or not (20 <= len(text.strip()) <= 600):
            n = len(text.strip()) if isinstance(text, str) else 0
            rejected.append('%s: "text" должен быть длиной 20–600 знаков (сейчас %d)' % (tag, n))
            continue
        evs = o.get('evidence') or []
        if not isinstance(evs, list):
            rejected.append('%s: "evidence" должно быть списком' % tag)
            continue
        good = []
        why = ''
        for ev in evs[:10]:
            c, err = ec.verify(ev)
            if c:
                good.append(c)
            elif not why:
                why = err
        if not good:
            rejected.append('%s: нет верного доказательства%s' % (tag, (' (' + why + ')') if why else ''))
            continue
        accepted.append({'kind': kind, 'text': text.strip(), 'evidence': good})
    return accepted, rejected


def answer_dirs(pass_no):
    return ('answers', 'checked') if pass_no == 1 else ('answers2', 'checked2')


def parse_answer_file(apath):
    if not os.path.isfile(apath):
        raise Fail('Файла ответа нет: %s\nЗапишите ответ в этот файл и повторите проверку.' % apath)
    with open(apath, 'rb') as f:
        raw = f.read()
    text = decode_bytes(raw)
    try:
        return json.loads(text)
    except ValueError as e:
        lineno = getattr(e, 'lineno', None)
        col = getattr(e, 'colno', None)
        msg = 'Файл ответа не разбирается как JSON: %s' % apath
        if lineno:
            msg += '\nМесто: строка %d, столбец %d. Причина: %s.' % (lineno, col, getattr(e, 'msg', str(e)))
            ls = text.split('\n')
            if 0 < lineno <= len(ls):
                msg += '\nСтрока: ' + ls[lineno - 1][:200]
        else:
            msg += '\n' + str(e)
        if text.lstrip().startswith('```'):
            msg += '\nВ файле остались ограждения ``` — уберите их: файл должен начинаться с «{».'
        else:
            msg += ('\nЧастые причины: пропущена запятая между записями, лишняя запятая в конце списка, одинарные кавычки '
                    'вместо двойных, двойная кавычка внутри текста без обратной косой черты.')
        raise Fail(msg, 2)


def cmd_check(args):
    rubric = Rubric()
    state = load_state()
    pos, opts = parse_args(args, {'--pass': 'one'})
    pass_no = 1
    if '--pass' in opts:
        if opts['--pass'] not in ('1', '2'):
            raise Fail('--pass принимает 1 или 2.')
        pass_no = int(opts['--pass'])
    if len(pos) not in (2, 3):
        raise Fail('Нужно: check РАЗДЕЛ ИМЯ_РЕШЕНИЯ [--pass 2] (чтение) или check РАЗДЕЛ сверка[-N]. Например: check Б alpha')
    section = rubric.section(pos[0])
    guard_run(rubric, state)
    msv = re.match(r'^(?:' + SVERKA_WORD + r'|sverka)(?:[-_ ]?(\d+))?$', pos[1].lower())
    if msv:
        part = int(msv.group(1)) if msv.group(1) else None
        if len(pos) == 3:
            if part is not None or not pos[2].isdigit():
                raise Fail('Часть сверки задаётся так: check РАЗДЕЛ сверка-2 (или «сверка 2»).')
            part = int(pos[2])
        if pass_no == 2:
            raise Fail('У сверки нет второго прохода: второй проход — только чтение.')
        return check_sverka(rubric, state, section, part)
    if len(pos) != 2:
        raise Fail('Для чтения нужно: check РАЗДЕЛ ИМЯ_РЕШЕНИЯ [--pass 2].')
    sol = find_solution(state, pos[1])
    return check_read(rubric, state, section, sol, pass_no)


def check_read(rubric, state, section, sol, pass_no):
    sid = section['id']
    name = sol['name']
    adir, cdir = answer_dirs(pass_no)
    apath = out_path(adir, '%s-%s.json' % (sid, name))
    data = parse_answer_file(apath)
    if not isinstance(data, dict):
        raise Fail('Корень ответа должен быть объектом {"section": ..., "solution": ..., "params": [...]}.', 2)
    got_sec = fix_lookalike(str(data.get('section', ''))).upper()
    if got_sec != sid:
        raise Fail('В поле "section" стоит «%s», а проверяется раздел «%s». Исправьте поле.' % (data.get('section'), sid), 2)
    if 'solution' in data and data.get('solution') != name:
        raise Fail('В поле "solution" стоит «%s», а проверяется решение «%s». Исправьте поле.' % (data.get('solution'), name), 2)
    params_in = data.get('params')
    if not isinstance(params_in, list):
        raise Fail('Поле "params" должно быть списком записей по параметрам.', 2)
    if not os.path.isdir(sol['path']):
        raise Fail('Папки решения «%s» больше нет: %s' % (name, sol['path']), 2)
    ec = EvidenceChecker(sol['path'])
    evaluable = [p for p in section['params'] if 'passport' not in p]
    passport_ids = {p['id'] for p in section['params'] if 'passport' in p}
    by_id = {p['id']: p for p in evaluable}
    entries = {}
    file_errors = []
    for i, e in enumerate(params_in, 1):
        if not isinstance(e, dict) or 'id' not in e:
            file_errors.append('запись %d: нет поля "id" или запись не объект' % i)
            continue
        pid = fix_lookalike(str(e['id']))
        if pid in passport_ids:
            file_errors.append('%s: этот параметр считает скрипт, его оценивать не нужно — удалите запись' % pid)
            continue
        if pid not in by_id:
            file_errors.append('%s: такого параметра нет в разделе %s — удалите запись' % (pid, sid))
            continue
        entries.setdefault(pid, []).append(e)
    records = []
    for p in evaluable:
        lst = entries.get(p['id'], [])
        if not lst:
            r = new_record(p['id'])
            r['reason'] = 'параметр не оценён: записи в ответе нет'
        elif len(lst) > 1:
            r = new_record(p['id'])
            r['reason'] = 'код встречается %d раза; нужна ровно одна запись' % len(lst)
        else:
            r = check_entry(lst[0], p, ec, rubric)
        records.append(r)
    obs_ok, obs_bad = check_observations(data.get('observations'), ec)
    acc = [r for r in records if r['status'] == 'accepted']
    rej = [r for r in records if r['status'] != 'accepted']
    cpath = out_path(cdir, '%s-%s.json' % (sid, name))
    prev = None
    if os.path.isfile(cpath):
        try:
            prev = read_json_file(cpath)
        except ValueError:
            prev = None
    runs = (prev.get('check_runs', 0) if isinstance(prev, dict) else 0) + 1
    result = {'section': sid, 'solution': name, 'pass': pass_no, 'check_runs': runs, 'params': records,
              'observations': obs_ok, 'rejected_observations': obs_bad, 'file_errors': file_errors,
              'summary': {'accepted': len(acc), 'rejected': len(rej), 'file_errors': len(file_errors),
                          'rejected_count': len(rej) + len(file_errors)}}
    write_json(cpath, result)
    say('Проверка: решение «%s», раздел %s%s. Круг проверки: %d.' % (name, sid, ', второй проход' if pass_no == 2 else '', runs))
    say('Принято: %d из %d. Не засчитано: %d.' % (len(acc), len(records), len(rej)))
    for r in rej:
        say('  %s — не засчитано: %s' % (r['id'], r['reason']))
    for r in acc:
        if r['reason']:
            say('  %s — замечание: %s' % (r['id'], r['reason']))
    for fe in file_errors:
        say('  ошибка файла — %s' % fe)
    for ob in obs_bad:
        say('  наблюдение отброшено — %s' % ob)
    if pass_no == 1:
        ev = refresh_sverka(rubric, state, sid)
        tk = [f for f in sv_files(sid)['tasks'] if f.endswith('.md')]
        if ev in ('ready', 'stale') and tk:
            say('Чтение раздела %s принято у всех решений. %s: %s' % (
                sid, 'Задание сверки' if len(tk) == 1 else 'Задания сверки (%d части)' % len(tk),
                ', '.join(out_path('tasks', f) for f in tk)))
    bad_total = len(rej) + len(file_errors)
    if bad_total:
        if runs >= 3:
            say('Исправлений уже достаточно: оставшиеся записи остаются не засчитанными. Переходите к следующему заданию.')
        else:
            say('Исправьте эти записи в файле %s и выполните проверку ещё раз.' % apath)
        return 1
    say('Всё принято.')
    return 0


SV_NUM_RE = re.compile(r'(?<![\wА-Яа-яЁё])(?:№|N|#)\s*(\d+)(?!\d)')


def check_sverka(rubric, state, section, part=None):
    sid = section['id']
    names = [s['name'] for s in state['solutions']]
    if len(names) < 2:
        raise Fail('Сверка не нужна: решение одно.')
    cur = read_hashes(state, sid)
    if cur is None:
        raise Fail('Сверка раздела %s пока недоступна: чтение раздела принято не у всех решений (см. status).' % sid)
    info = sv_info(state, sid)
    if info['n'] == 0:
        refresh_sverka(rubric, state, sid, quiet=True)
        info = sv_info(state, sid)
        if info['n'] == 0:
            raise Fail('В разделе %s нечего сверять.' % sid)
    if info['stale'] or not info['fresh']:
        refresh_sverka(rubric, state, sid)
        info = sv_info(state, sid)
        raise Fail('Задание сверки раздела %s было выдано до перепринятия чтения. Ответы по старым заданиям не приняты и '
                   'перенесены в old/. Созданы новые задания: %s' % (sid, ', '.join(p['paths']['task'] for p in info['parts'])), 2)
    n_parts = info['n']
    bench_rel = state.get('bench_rel', 'bench-static/bench.py')
    if part is None:
        if n_parts > 1:
            lines = []
            for p in info['parts']:
                lines.append('  сверка-%d: параметры %s–%s, записей с баллом %d%s' % (
                    p['k'], p['ids'][0], p['ids'][-1], p['entries'], ', принята' if p['chk'] else ''))
            raise Fail('Сверка раздела %s разделена на %d части(ей). Укажите часть, например: python %s check %s сверка-2\n%s' % (
                sid, n_parts, bench_rel, sid, '\n'.join(lines)))
        part = 1
    if part < 1 or part > n_parts:
        raise Fail('У сверки раздела %s частей: %d; части «%d» нет.' % (sid, n_parts, part))
    pa = sv_paths(sid, part, n_parts)
    mp = read_json_file(pa['map'])
    data = parse_answer_file(pa['answer'])
    if not isinstance(data, dict):
        raise Fail('Корень ответа должен быть объектом {"section": ..., "params": [...]}.', 2)
    got_sec = fix_lookalike(str(data.get('section', ''))).upper()
    if got_sec != sid:
        raise Fail('В поле "section" стоит «%s», а проверяется раздел «%s». Исправьте поле.' % (data.get('section'), sid), 2)
    params_in = data.get('params')
    if not isinstance(params_in, list):
        raise Fail('Поле "params" должно быть списком записей по параметрам.', 2)
    expected = mp['scored']
    nmap = mp['params']
    entries = {}
    file_errors = []
    for i, e in enumerate(params_in, 1):
        if not isinstance(e, dict) or 'id' not in e:
            file_errors.append('запись %d: нет поля "id" или запись не объект' % i)
            continue
        pid = fix_lookalike(str(e['id']))
        if pid not in expected:
            file_errors.append('%s: этого параметра нет в списке сверки — удалите запись' % pid)
            continue
        entries.setdefault(pid, []).append(e)
    out_params = []
    for p in section['params']:
        pid = p['id']
        if pid not in expected:
            continue
        nums = nmap[pid]
        exp = expected[pid]
        recs = {}
        compare = ''
        cerr = ''
        doubt = []

        def mk(k, status, reason, score=None):
            return {'number': int(k), 'status': status, 'reason': reason, 'read_score': exp[k], 'score': score}

        lst = entries.get(pid, [])
        if not lst or len(lst) > 1:
            why = 'в ответе нет записи по параметру' if not lst else 'код встречается %d раза; нужна ровно одна запись' % len(lst)
            for k in exp:
                recs[nums[k]] = mk(k, 'rejected', why)
        else:
            e = lst[0]
            sc = e.get('scores')
            if not isinstance(sc, dict):
                for k in exp:
                    recs[nums[k]] = mk(k, 'rejected', 'поле "scores" должно быть объектом {"номер": балл}')
            else:
                scn = {str(k).strip(): v for k, v in sc.items()}
                db = e.get('doubt')
                if isinstance(db, list):
                    doubt = sorted({nums[str(x).strip()] for x in db if str(x).strip() in exp})
                for k in scn:
                    if k not in exp:
                        file_errors.append('%s: номер «%s» не из списка этого параметра (баллы были у номеров %s); '
                                           'записи «неприменимо» и «не засчитано» в ответ не входят' % (
                                               pid, k[:10], ', '.join(sorted(exp, key=int))))
                cmp_ = e.get('compare')
                ln = len(cmp_.strip()) if isinstance(cmp_, str) else 0
                if len(exp) >= 2 and not (20 <= ln <= 600):
                    cerr = ('нет сравнения: "compare" — от одного до трёх предложений, чем решения различаются и у кого сильнее '
                            '(20–600 знаков), сейчас %d' % ln)
                elif isinstance(cmp_, str):
                    compare = cmp_.strip()
                    if len(compare) > 600:
                        cerr = '"compare" длиннее 600 знаков (%d)' % len(compare)
                for k in exp:
                    name = nums[k]
                    if cerr:
                        recs[name] = mk(k, 'rejected', cerr)
                        continue
                    if k not in scn:
                        recs[name] = mk(k, 'rejected', 'пропущен номер № %s: у него был балл, его нужно указать (можно прежний)' % k)
                        continue
                    v = parse_score(scn[k])
                    if v is None or v == 'na':
                        recs[name] = mk(k, 'rejected', 'балл «%s» недопустим: нужно целое число 0–10' % str(scn[k])[:20])
                        continue
                    b_old = band_of_score(rubric, exp[k])
                    b_new = band_of_score(rubric, v)
                    if b_old != b_new:
                        recs[name] = mk(k, 'rejected', 'балл %d в другой полосе (%s), чем при чтении (%d, полоса %s); '
                                        'переносить между полосами нельзя — оставлен балл чтения. Если полоса выбрана '
                                        'неверно, напишите об этом в "compare"' % (
                                            v, rubric.band_names[b_new], exp[k], rubric.band_names[b_old]))
                        continue
                    recs[name] = mk(k, 'accepted', '', v)
        for k in exp:
            if nums[k] not in recs:
                recs[nums[k]] = mk(k, 'rejected', 'нет записи')
        inv = nums

        def repl(m, inv=inv):
            return inv.get(m.group(1), m.group(0))

        out_params.append({'id': pid, 'compare': SV_NUM_RE.sub(repl, compare) if compare else '',
                           'compare_raw': compare, 'compare_error': cerr, 'records': recs, 'doubt': doubt})
    acc = sum(1 for op in out_params for r in op['records'].values() if r['status'] == 'accepted')
    rej = sum(1 for op in out_params for r in op['records'].values() if r['status'] != 'accepted')
    prev = None
    if os.path.isfile(pa['checked']):
        try:
            prev = read_json_file(pa['checked'])
        except ValueError:
            prev = None
    runs = (prev.get('check_runs', 0) if isinstance(prev, dict) else 0) + 1
    result = {'section': sid, 'kind': 'sverka', 'part': part, 'parts_total': n_parts, 'check_runs': runs,
              'solutions': names, 'read_hashes': cur, 'params': out_params, 'file_errors': file_errors,
              'summary': {'accepted': acc, 'rejected': rej, 'file_errors': len(file_errors),
                          'rejected_count': rej + len(file_errors)}}
    write_json(pa['checked'], result)
    say('Проверка сверки: раздел %s%s. Круг проверки: %d.' % (sid, (', часть %d из %d' % (part, n_parts)) if n_parts > 1 else '', runs))
    say('Принято баллов: %d, не принято: %d.' % (acc, rej))
    for op in out_params:
        if op['compare_error']:
            say('  %s — %s' % (op['id'], op['compare_error']))
        for name, r in op['records'].items():
            if r['status'] != 'accepted' and not (op['compare_error'] and r['reason'] == op['compare_error']):
                say('  %s / № %d — не принято: %s' % (op['id'], r['number'], r['reason']))
    for fe in file_errors:
        say('  ошибка файла — %s' % fe)
    if rej + len(file_errors):
        say('Для не принятых записей остаётся балл чтения.')
        if runs >= 3:
            say('Исправлений уже достаточно: оставшиеся записи остаются со своим баллом чтения.')
        else:
            say('Исправьте эти записи в файле %s и выполните проверку ещё раз.' % pa['answer'])
        return 1
    say('Всё принято.')
    if n_parts > 1:
        info2 = sv_info(state, sid)
        rest = [p['k'] for p in info2['parts'] if not sv_part_done(p)]
        if rest:
            say('Осталось частей сверки раздела %s: %s (например: python %s check %s сверка-%d).' % (
                sid, ', '.join(str(x) for x in rest), bench_rel, sid, rest[0]))
        else:
            say('Все части сверки раздела %s приняты.' % sid)
    return 0


# ---------------------------------------------------------------- status

def read_mark(sid, name, pass_no):
    adir, _ = answer_dirs(pass_no)
    chk = load_read_checked(sid, name, pass_no)
    if chk is not None:
        n = chk.get('summary', {}).get('rejected_count', 0)
        return ('!(%d)' % n if n else 'ок'), chk.get('check_runs', 1)
    if os.path.isfile(out_path(adir, '%s-%s.json' % (sid, name))):
        return '…', 0
    return '—', 0


def sverka_mark(state, sid):
    names = [x['name'] for x in state['solutions']]
    if len(names) < 2:
        return 'не нужна', 0
    info = sv_info(state, sid)
    if info['stale']:
        return 'устарела', 0
    if info['n'] == 0:
        if info['cur'] is not None:
            return 'не нужна', 0
        return '—', 0
    parts = info['parts']
    if info['n'] == 1:
        p = parts[0]
        if p['chk']:
            return ('!(%d)' % p['rej'] if p['rej'] else 'ок'), p['runs']
        if p['ans']:
            return '…', 0
        return '—', 0
    done = sum(1 for p in parts if sv_part_done(p))
    if done == info['n']:
        return 'ок', 0
    if any(p['chk'] or p['ans'] for p in parts):
        return '%d/%d' % (done, info['n']), 0
    return '—', 0


def old_format_files():
    d = out_path('answers')
    res = []
    if os.path.isdir(d):
        for f in sorted(os.listdir(d)):
            if re.match(r'^[А-ЯЁ]\.json$', f):
                res.append(f)
    return res


def status_table(state, rubric, pass_no):
    lines = []
    marks = {}
    sols = state['solutions']
    head = 'Раздел'.ljust(34) + ''.join(s['letter'].center(8) for s in sols)
    if pass_no == 1:
        head += 'сверка'.center(10)
    lines.append(head)
    for sec in rubric.sections:
        sid = sec['id']
        row = ('%s. %s' % (sid, sec['title']))[:33].ljust(34)
        for s in sols:
            m, runs = read_mark(sid, s['name'], pass_no)
            marks[(sid, s['name'])] = (m, runs)
            row += m.center(8)
        if pass_no == 1:
            m, runs = sverka_mark(state, sid)
            marks[(sid, SVERKA_WORD)] = (m, runs)
            row += m.center(10)
        lines.append(row)
    return lines, marks


def read_next(state, marks, sid, n, bench):
    """Следующее действие по чтению (раздел sid, решение n); None, если сделано."""
    m, runs = marks[(sid, n)]
    if m == 'ок' or (m.startswith('!') and runs >= 3):
        return None
    if m == '—':
        return ['Следующее задание: ' + out_path('tasks', '%s-%s.md' % (sid, n)),
                'Потом проверить: python %s check %s %s' % (bench, sid, quote_arg(n))]
    if m == '…':
        return ['Следующее: проверить ответ: python %s check %s %s' % (bench, sid, quote_arg(n))]
    return ['Следующее: исправить ответ «%s», раздел %s, и повторить проверку: python %s check %s %s' % (
        n, sid, bench, sid, quote_arg(n))]


def sverka_next(state, sid, bench):
    """Следующее действие по сверке раздела (когда чтение раздела принято у всех); None, если сделано."""
    if read_hashes(state, sid) is None:
        return None
    info = sv_info(state, sid)
    if info['stale']:
        return ['Сверка раздела %s устарела: выполните python %s init (без новых решений) — задания пересоздадутся.' % (sid, bench)]
    for p in info['parts']:
        if sv_part_done(p):
            continue
        stem_word = p['paths']['stem'][len(sid) + 1:]
        if p['chk']:
            return ['Следующее: исправить ответ сверки раздела %s%s и повторить: python %s check %s %s' % (
                sid, (', часть %d' % p['k']) if info['n'] > 1 else '', bench, sid, stem_word)]
        if p['ans']:
            return ['Следующее: проверить ответ сверки: python %s check %s %s' % (bench, sid, stem_word)]
        return ['Следующее задание (сверка%s): %s' % ((', часть %d из %d' % (p['k'], info['n'])) if info['n'] > 1 else '',
                                                      p['paths']['task']),
                'Потом проверить: python %s check %s %s' % (bench, sid, stem_word)]
    return None


def cmd_status(args):
    rubric = Rubric()
    state = load_state()
    guard_run(rubric, state)
    pos, opts = parse_args(args, {'--for': 'one'})
    if pos:
        raise Fail('Лишние слова в команде status: %s. Допустимо только: --for имя[,имя...]' % ' '.join(pos))
    names = [x['name'] for x in state['solutions']]
    only = None
    if '--for' in opts:
        only = [x.strip() for x in opts['--for'].split(',') if x.strip()]
        if not only:
            raise Fail('После --for нужны имена решений через запятую. Известные решения: %s.' % ', '.join(names))
        bad = [x for x in only if x not in names]
        if bad:
            raise Fail('Нет решений: %s. Известные решения: %s.' % (', '.join('«%s»' % x for x in bad), ', '.join(names)))
        only = [x for x in names if x in only]
    say('Решения: ' + '; '.join('%s = %s' % (x['letter'], x['name']) for x in state['solutions']))
    say('Первый проход. Знаки: — нет ответа; … ответ есть, проверка не запускалась; !(n) отклонено n записей; ок принято; '
        'в столбце «сверка»: k/n — принято частей из скольких.')
    lines, marks = status_table(state, rubric, 1)
    for l in lines:
        say(l)
    has2 = any(os.path.isfile(out_path('answers2', '%s-%s.json' % (sec['id'], x['name'])))
               or os.path.isfile(out_path('checked2', '%s-%s.json' % (sec['id'], x['name'])))
               for sec in rubric.sections for x in state['solutions'])
    if has2:
        say('')
        say('Второй проход (только чтение).')
        l2, _ = status_table(state, rubric, 2)
        for l in l2:
            say(l)
    old = old_format_files()
    if old:
        say('')
        say('В out/answers лежат файлы прежнего общего вида (%s): они не используются.' % ', '.join(old))
    say('')
    bench = state.get('bench_rel', 'bench-static/bench.py')
    if only is not None:
        say('Режим --for: %s. Предлагается только чтение этих решений.' % ', '.join(only))
        for sec in rubric.sections:
            for n in only:
                act = read_next(state, marks, sec['id'], n, bench)
                if act:
                    for l in act:
                        say(l)
                    return 0
        say('Чтение этих решений закончено; сверку запускает одна сессия без --for.')
        return 0
    for sec in rubric.sections:
        sid = sec['id']
        for n in names:
            act = read_next(state, marks, sid, n, bench)
            if act:
                for l in act:
                    say(l)
                return 0
        act = sverka_next(state, sid, bench)
        if act:
            for l in act:
                say(l)
            return 0
    say('Все задания первого прохода выполнены. Можно строить отчёт: python %s report' % bench)
    return 0


# ---------------------------------------------------------------- расчёт для отчёта

def passport_level(p, pp):
    spec = p['passport']
    m = pp['metrics']
    na_if = spec.get('na_if')
    if na_if:
        mt = re.match(r'^\s*(\w+)\s*<\s*([0-9.]+)\s*$', na_if)
        if mt and mt.group(1) in m and m[mt.group(1)] < float(mt.group(2)):
            return 'na'
    v = m.get(spec['key'], 0)
    th = spec['thresholds']
    if spec['direction'] == 'more':
        return sum(1 for t in th if v >= t)
    return sum(1 for t in th if v <= t)


def cell_score(c):
    st = c['st']
    if st == 'rej':
        return 0.0
    if st in ('nr', 'na'):
        return None
    if isinstance(c['score'], (int, float)) and not isinstance(c['score'], bool):
        return c['score'] / 10.0
    return None


def genuine(c):
    if c['st'] in ('ok', 'ov', 'ps') and isinstance(c['score'], (int, float)) and not isinstance(c['score'], bool):
        return c['score']
    return None


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def sign(x, eps=1e-9):
    return 0 if abs(x) < eps else (1 if x > 0 else -1)


def read_overrides(names, rubric):
    ignored = []
    ov_map = {}
    p = out_path('overrides.json')
    if not os.path.isfile(p):
        return ov_map, ignored
    try:
        d = read_json_file(p)
    except ValueError as e:
        return ov_map, [{'item': 'файл', 'why': 'overrides.json не разбирается: %s' % e}]
    if not isinstance(d, list):
        return ov_map, [{'item': 'файл', 'why': 'overrides.json должен быть списком записей'}]
    for i, o in enumerate(d, 1):
        if not isinstance(o, dict):
            ignored.append({'item': 'правка %d' % i, 'why': 'не объект'})
            continue
        sname = o.get('solution')
        pid = fix_lookalike(str(o.get('id', '')))
        sc = parse_score(o.get('score', o.get('level')))
        tag = '%s %s' % (sname, pid)
        if sname not in names:
            ignored.append({'item': tag, 'why': 'решения нет в state.json'})
        elif pid not in rubric.param_by_id:
            ignored.append({'item': tag, 'why': 'нет такого параметра'})
        elif rubric.param_by_id[pid].get('reference'):
            ignored.append({'item': tag, 'why': 'справочный параметр: балла нет'})
        elif sc is None:
            ignored.append({'item': tag, 'why': 'балл должен быть целым 0–10 или "na"'})
        else:
            ov_map[(sname, pid)] = {'score': sc, 'reason': str(o.get('reason', '')), 'who': str(o.get('who', ''))}
    return ov_map, ignored


def agree_pair_same(a, b):
    if isinstance(a, int) and isinstance(b, int):
        return abs(a - b) <= 1
    return a == b


def compute(rubric, state):
    sols = state['solutions']
    names = [s['name'] for s in sols]
    ov_map, ov_ignored = read_overrides(set(names), rubric)
    ov_applied = []
    cells = {n: {} for n in names}
    rated = {n: {} for n in names}
    passports = {}
    compare = {}
    pscores = rubric.passport_scores
    sv_done = []
    sv_partial = []
    sv_parts = {}
    sv_doubt = {}
    sv_stale = []
    sv_none = []
    sv_not_needed = len(names) < 2
    sv_compared = 0
    sv_shifts = []
    sv_by_sol = {n: {'up': 0, 'down': 0, 'compared': 0} for n in names}
    sv_rejected = []
    for s in sols:
        ppp = out_path(s['name'], 'passport.json')
        passports[s['name']] = read_json_file(ppp) if os.path.isfile(ppp) else None
    for sec in rubric.sections:
        sid = sec['id']
        chk1 = {n: load_read_checked(sid, n, 1) for n in names}
        chk2 = {n: load_read_checked(sid, n, 2) for n in names}
        svrecs = {}
        if not sv_not_needed:
            info = sv_info(state, sid)
            if info['stale']:
                sv_stale.append(sid)
            else:
                got = [p for p in info['parts'] if p['chk']]
                if info['n'] and len(got) == info['n']:
                    sv_done.append(sid)
                elif got:
                    sv_partial.append(sid)
                else:
                    sv_none.append(sid)
                if info['n']:
                    sv_parts[sid] = info['n']
                for p in got:
                    for op in p['chk']['params']:
                        svrecs[op['id']] = op
                        if op.get('compare'):
                            compare[op['id']] = op['compare']
                        if op.get('doubt'):
                            sv_doubt[op['id']] = op['doubt']
                        for nm, r in op['records'].items():
                            if r['status'] != 'accepted':
                                sv_rejected.append({'solution': nm, 'id': op['id'], 'reason': 'сверка: ' + r['reason']})
        for s in sols:
            n = s['name']
            rated[n][sid] = chk1[n] is not None
            pp = passports[n]
            recs = {r['id']: r for r in chk1[n]['params']} if chk1[n] else {}
            recs2 = {r['id']: r for r in chk2[n]['params']} if chk2[n] else {}
            for p in sec['params']:
                pid = p['id']
                c = {'st': 'nr', 'score': None, 'ev': [], 'note': '', 'se': [], 'val': None, 'rs': '',
                     's2': None, 'raw1': None, 'ov': None, 'ar': None, 'svrej': '', 'ref': bool(p.get('reference')),
                     'ps': 'passport' in p, 'nrule': ''}
                if 'passport' in p:
                    lv = passport_level(p, pp) if pp else None
                    c['st'] = 'na' if lv == 'na' else ('ps' if lv is not None else 'nr')
                    c['score'] = 'na' if lv == 'na' else (pscores[lv] if lv is not None else None)
                    c['note'] = p['passport']['text']
                elif rated[n][sid]:
                    r = recs.get(pid)
                    if r is None or r['status'] != 'accepted':
                        c['st'] = 'rej'
                        c['rs'] = r['reason'] if r else 'записи нет'
                        c['note'] = r.get('note', '') if r else ''
                    else:
                        c['ev'] = r['evidence']
                        c['note'] = r['note']
                        c['se'] = r['searched']
                        c['rs'] = r.get('reason', '')
                        if c['ref']:
                            c['st'] = 'ok'
                            c['val'] = r['value']
                        elif r['score'] == 'na':
                            c['st'] = 'na'
                            c['score'] = 'na'
                            c['raw1'] = 'na'
                        else:
                            c['st'] = 'ok'
                            c['score'] = r['score']
                            c['raw1'] = r['score']
                    r2 = recs2.get(pid)
                    if r2 is not None and r2['status'] == 'accepted' and not c['ref']:
                        c['s2'] = r2['score']
                    # итог: балл сверки, если она принята
                    op = svrecs.get(pid)
                    sr = op['records'].get(n) if op else None
                    if sr is not None and c['st'] == 'ok' and isinstance(c['score'], int):
                        if sr['status'] == 'accepted' and sr['read_score'] == c['score']:
                            sv_compared += 1
                            sv_by_sol[n]['compared'] += 1
                            if sr['score'] != c['score']:
                                c['ar'] = c['score']
                                sv_shifts.append(sr['score'] - c['score'])
                                sv_by_sol[n]['up' if sr['score'] > c['score'] else 'down'] += 1
                                c['score'] = sr['score']
                        elif sr['status'] != 'accepted':
                            c['svrej'] = sr['reason']
                ov = ov_map.get((n, pid))
                if ov is not None:
                    if not rated[n][sid]:
                        ov_ignored.append({'item': '%s %s' % (n, pid), 'why': 'раздел %s ещё не оценён' % sid})
                    else:
                        c['ov'] = {'score': ov['score'], 'reason': ov['reason'], 'who': ov['who'],
                                   'was': c['score'] if c['st'] != 'rej' else 'не засчитано'}
                        c['st'] = 'ov'
                        c['score'] = ov['score']
                        ov_applied.append({'solution': n, 'id': pid, 'score': ov['score'], 'reason': ov['reason'],
                                           'who': ov['who']})
                cells[n][pid] = c
    for s in sols:
        n = s['name']
        pp = passports[n]

        def host_final(hp, n=n):
            hc = cells[n].get(hp)
            if hc and hc['st'] in ('ok', 'ov') and isinstance(hc['score'], int):
                return hc['score']
            return None
        for sec in rubric.sections:
            for p in sec['params']:
                if not p.get('requires'):
                    continue
                c = cells[n][p['id']]
                if c['st'] in ('nr', 'ov'):
                    continue
                off = sw_off_reason(rubric, p, host_final, pp['metrics'] if pp else None)
                if off:
                    c.update({'st': 'na', 'score': 'na', 'raw1': None, 's2': None, 'ar': None, 'nrule': off, 'rs': '',
                              'svrej': ''})
    svx = {'done': sv_done, 'partial': sv_partial, 'parts': sv_parts, 'stale': sv_stale, 'none': sv_none,
           'not_needed': sv_not_needed, 'compared': sv_compared, 'shifts': sv_shifts, 'by_solution': sv_by_sol,
           'doubt': sv_doubt, 'rejected': sv_rejected}
    R = aggregate(rubric, state, cells, rated, passports, compare, ov_applied, ov_ignored, svx)
    R['human'] = human_stats()
    return R


def aggregate(rubric, state, cells, rated, passports, compare, ov_applied, ov_ignored, svx, allobs=None):
    """Общий счёт по готовым ячейкам: разделы, оси, профили, места, согласие (один прогон или сведение)."""
    sols = state['solutions']
    names = [x['name'] for x in sols]
    sv_done, sv_partial, sv_parts = svx['done'], svx['partial'], svx['parts']
    sv_stale, sv_none, sv_not_needed = svx['stale'], svx['none'], svx['not_needed']
    sv_compared, sv_shifts, sv_by_sol = svx['compared'], svx['shifts'], svx['by_solution']
    sv_doubt, sv_rejected = svx['doubt'], svx['rejected']
    sec_score = {}
    for s in sols:
        n = s['name']
        sec_score[n] = {}
        for sec in rubric.sections:
            sid = sec['id']
            if not rated[n][sid]:
                sec_score[n][sid] = None
                continue
            m = mean([cell_score(cells[n][p['id']]) for p in sec['params'] if p['scale'] not in rubric.total_excludes])
            sec_score[n][sid] = None if m is None else m * 100.0
    core_ids = [x for x in rubric.core if x in rubric.sec_by_id]
    core = {}
    wrap = {}
    for n in names:
        core[n] = mean([sec_score[n].get(i) for i in core_ids])
        wrap[n] = mean([sec_score[n].get(i['id']) for i in rubric.sections if i['id'] not in core_ids])
    axes = {}
    for s in sols:
        n = s['name']
        axes[n] = {}
        for ax, scs in rubric.axes.items():
            vals = []
            for sec in rubric.sections:
                if not rated[n][sec['id']]:
                    continue
                for p in sec['params']:
                    if p['scale'] in scs:
                        vals.append(cell_score(cells[n][p['id']]))
            m = mean(vals)
            axes[n][ax] = None if m is None else m * 100.0
    prof_names = list(rubric.profiles.keys())
    prof_score = {}
    for s in sols:
        n = s['name']
        prof_score[n] = {}
        for pn, w in rubric.profiles.items():
            num = 0.0
            den = 0.0
            for sid, wt in w.items():
                v = sec_score[n].get(sid)
                if v is not None:
                    num += wt * v
                    den += wt
            prof_score[n][pn] = num / den if den else None
    places = {n: {} for n in names}
    for pn in prof_names:
        have = [(prof_score[n][pn], n) for n in names if prof_score[n][pn] is not None]
        for _, n in have:
            places[n][pn] = 1 + sum(1 for v2, _ in have if v2 > prof_score[n][pn] + 1e-9)
        for n in names:
            places[n].setdefault(pn, None)
    base_name = rubric.default_profile
    pair_changes = {}
    for pn in prof_names:
        changed = 0
        total = 0
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                a, b = names[i], names[j]
                x1, x2 = prof_score[a][pn], prof_score[b][pn]
                y1, y2 = prof_score[a][base_name], prof_score[b][base_name]
                if None in (x1, x2, y1, y2):
                    continue
                total += 1
                if sign(x1 - x2) != sign(y1 - y2):
                    changed += 1
        pair_changes[pn] = {'changed': changed, 'total': total}
    counts = {}
    for n in names:
        c = {'accepted': 0, 'rejected': 0, 'na': 0, 'not_rated': 0, 'override': 0, 'passport': 0, 'rule_na': 0,
             'test_lines': (passports[n]['tests']['test_lines'] if passports.get(n) else 0)}
        for sec in rubric.sections:
            for p in sec['params']:
                cc = cells[n][p['id']]
                if 'passport' in p:
                    c['passport'] += 1
                elif cc['st'] == 'ov':
                    c['override'] += 1
                elif cc['st'] == 'ok':
                    c['accepted'] += 1
                elif cc['st'] == 'rej':
                    c['rejected'] += 1
                elif cc.get('nrule'):
                    c['rule_na'] += 1
                elif cc['st'] == 'na':
                    c['na'] += 1
                else:
                    c['not_rated'] += 1
        counts[n] = c

    def agree_calc(pairs):
        if not pairs:
            return None
        same = sum(1 for a, b in pairs if agree_pair_same(a, b))
        big = sum(1 for a, b in pairs if isinstance(a, int) and isinstance(b, int) and abs(a - b) >= 3)
        return {'compared': len(pairs), 'same_share': same / len(pairs), 'big_share': big / len(pairs)}

    agree = {'by_solution': {}, 'by_section': {}, 'overall': None}
    all_pairs = []
    sec_pairs = {sec['id']: [] for sec in rubric.sections}
    for n in names:
        prs = []
        for sec in rubric.sections:
            for p in sec['params']:
                cc = cells[n][p['id']]
                if cc['s2'] is not None and cc['raw1'] is not None:
                    pair = (cc['raw1'], cc['s2'])
                    prs.append(pair)
                    sec_pairs[sec['id']].append(pair)
        agree['by_solution'][n] = agree_calc(prs)
        all_pairs += prs
    for sid, prs in sec_pairs.items():
        agree['by_section'][sid] = agree_calc(prs)
    agree['overall'] = agree_calc(all_pairs)
    only_one = []
    nobody = []
    for sec in rubric.sections:
        for p in sec['params']:
            lv = {n: genuine(cells[n][p['id']]) for n in names}
            have = {k: v for k, v in lv.items() if v is not None}
            if len(have) >= 2:
                for k, v in have.items():
                    if all(v - v2 >= 3 for k2, v2 in have.items() if k2 != k):
                        only_one.append({'id': p['id'], 'solution': k, 'score': v})
            if have and all(v == 0 for v in have.values()):
                nobody.append({'id': p['id'], 'solutions': sorted(have)})
    if allobs is None:
        allobs = {n: [] for n in names}
        for sec in rubric.sections:
            for n in names:
                chk = load_read_checked(sec['id'], n, 1)
                if chk:
                    for o in chk.get('observations', []):
                        allobs[n].append({'section': sec['id'], 'kind': o['kind'], 'text': o['text'],
                                          'evidence': o['evidence']})
    cards = {}
    for n in names:
        items = []
        for sec in rubric.sections:
            for p in sec['params']:
                g = genuine(cells[n][p['id']])
                if g is not None and not p.get('reference'):
                    items.append((p['id'], g))
        top = sorted(items, key=lambda x: (-x[1], x[0]))[:10]
        bot = sorted(items, key=lambda x: (x[1], x[0]))[:10]
        pp = passports[n]
        cards[n] = {'top': [{'id': i, 'score': l} for i, l in top], 'bottom': [{'id': i, 'score': l} for i, l in bot],
                    'obs': allobs[n], 'risk': pp['risk'] if pp else {}, 'risk_totals': pp['risk_totals'] if pp else {},
                    'secret_words': pp['secret_words'] if pp else {},
                    'passport_lines': passport_lines(pp, '') if pp else []}
    undiff = []
    for sec in rubric.sections:
        for p in sec['params']:
            if p.get('reference') or 'passport' in p:
                continue
            vals = [genuine(cells[n][p['id']]) for n in names]
            vals = [v for v in vals if v is not None]
            if len(vals) >= 3 and max(vals) - min(vals) <= 1:
                undiff.append({'id': p['id'], 'min': min(vals), 'max': max(vals), 'n': len(vals)})
    rejected_list = []
    for n in names:
        for sec in rubric.sections:
            for p in sec['params']:
                c = cells[n][p['id']]
                if c['st'] == 'rej':
                    rejected_list.append({'solution': n, 'id': p['id'], 'reason': c['rs']})
    rejected_list.extend(sv_rejected)
    n_shift = len(sv_shifts)
    sverka = {'done': sv_done, 'partial': sv_partial, 'parts': sv_parts, 'stale': sv_stale, 'none': sv_none,
              'not_needed': sv_not_needed,
              'compared': sv_compared, 'shifted': n_shift,
              'mean_shift': (sum(abs(x) for x in sv_shifts) / n_shift) if n_shift else 0.0,
              'by_solution': sv_by_sol, 'doubt': sv_doubt}
    return {'cells': cells, 'rated': rated, 'sec_score': sec_score, 'axes': axes, 'prof_names': prof_names,
            'prof_score': prof_score, 'places': places, 'pair_changes': pair_changes, 'counts': counts,
            'agree': agree, 'only_one': only_one, 'nobody': nobody, 'cards': cards, 'rejected': rejected_list,
            'ov_applied': ov_applied, 'ov_ignored': ov_ignored, 'passports': passports, 'base_profile': base_name,
            'compare': compare, 'sverka': sverka, 'core': core, 'wrap': wrap, 'undiff': undiff}


# ---------------------------------------------------------------- RESULT.md

def result_md(rubric, state, R):
    sols = state['solutions']
    L = []
    L.append('# Результат статического бенчмарка')
    L.append('')
    L.append('Хеш рубрики (sha256): %s' % rubric.sha)
    L.append('Версия рубрики: %s. Решений: %d. Окно модели: %d токенов.' % (rubric.version, len(sols), state['window_tokens']))
    L.append('Баллы — проценты от максимума (балл параметра 0–10, делённый на 10); «—» означает, что раздел не оценён.')
    L.append('')
    ids = [s['id'] for s in rubric.sections]
    L.append('## Баллы по разделам')
    L.append('')
    L.append('| Решение | ' + ' | '.join('р.' + i for i in ids) + ' |')
    L.append('|' + '---|' * (len(ids) + 1))
    for s in sols:
        L.append('| %s | ' % s['letter'] + ' | '.join(pct_str(R['sec_score'][s['name']][i]) for i in ids) + ' |')
    L.append('')
    L.append('## Оси')
    L.append('')
    axn = list(rubric.axes.keys())
    L.append('| Решение | ' + ' | '.join(axn) + ' |')
    L.append('|' + '---|' * (len(axn) + 1))
    for s in sols:
        L.append('| %s | ' % s['letter'] + ' | '.join(pct_str(R['axes'][s['name']][a]) for a in axn) + ' |')
    L.append('')
    L.append('## Места в профилях (балл профиля)')
    L.append('')
    L.append('| Решение | ' + ' | '.join(R['prof_names']) + ' |')
    L.append('|' + '---|' * (len(R['prof_names']) + 1))
    for s in sols:
        cellsx = []
        for pn in R['prof_names']:
            pl = R['places'][s['name']][pn]
            cellsx.append('—' if pl is None else '%d (%s)' % (pl, pct_str(R['prof_score'][s['name']][pn])))
        L.append('| %s | ' % s['letter'] + ' | '.join(cellsx) + ' |')
    L.append('')
    L.append('Пар решений, у которых порядок отличается от профиля «%s»:' % R['base_profile'])
    L.append('')
    for pn in R['prof_names']:
        pc = R['pair_changes'][pn]
        L.append('- %s: %d из %d' % (pn, pc['changed'], pc['total']))
    L.append('')
    L.append('## Учёт записей (параметров, кроме паспортных)')
    L.append('')
    L.append('| Решение | принято | не засчитано | неприменимо | неприменимо по правилу | не оценено | правок человека | паспортных | строк тестов в папке |')
    L.append('|---|---|---|---|---|---|---|---|---|')
    for s in sols:
        c = R['counts'][s['name']]
        L.append('| %s | %d | %d | %d | %d | %d | %d | %d | %d |' % (s['letter'], c['accepted'], c['rejected'], c['na'], c['rule_na'],
                                                                    c['not_rated'], c['override'], c['passport'], c['test_lines']))
    L.append('')
    L.append('## Ядро и обвязка')
    L.append('')
    L.append('Ядро — разделы %s; обвязка — остальные. Среднее баллов разделов, %%.' % ', '.join(rubric.core))
    L.append('')
    L.append('| Решение | ядро | обвязка |')
    L.append('|---|---|---|')
    for s in sols:
        L.append('| %s | %s | %s |' % (s['letter'], pct_str(R['core'][s['name']]), pct_str(R['wrap'][s['name']])))
    L.append('')
    L.append(human_line(R.get('human')))
    L.append('')
    L.append('## Сверка')
    L.append('')
    sv = R['sverka']
    if sv['not_needed']:
        L.append('Решение одно, сверки нет.')
    else:
        L.append('Сверено разделов: %d из %d.' % (len(sv['done']), len(rubric.sections)))
        if sv.get('partial'):
            L.append('Частично сверено разделов: %d (приняты не все части): %s.' % (len(sv['partial']), ', '.join(sv['partial'])))
        multi = {k: v for k, v in sv.get('parts', {}).items() if v > 1}
        if multi:
            L.append('Разделов, сверка которых разделена на части: %d (частей: %s).' % (
                len(multi), ', '.join('%s — %d' % (k, v) for k, v in sorted(multi.items()))))
        L.append('Сравнено баллов: %d; сдвинуто сверкой: %d; средний размер сдвига: %s балла.' % (
            sv['compared'], sv['shifted'], ('%.2f' % sv['mean_shift'])))
        L.append('')
        L.append('| Решение | сравнено | поднято | опущено |')
        L.append('|---|---|---|---|')
        for s in sols:
            b = sv['by_solution'][s['name']]
            L.append('| %s | %d | %d | %d |' % (s['letter'], b['compared'], b['up'], b['down']))
    L.append('')
    L.append('## Согласие проходов')
    L.append('')
    ag = R['agree']
    if ag['overall'] is None:
        L.append('Второго прохода нет.')
    else:
        L.append('Сравнивается чтение первого прохода (до сверки) и чтение второго. Сошлись — разница не больше 1 балла; '
                 'сильное расхождение — 3 балла и больше.')
        L.append('')
        L.append('| Решение | сравнено | сошлись, % | сильное расхождение, % |')
        L.append('|---|---|---|---|')
        for s in sols:
            a = ag['by_solution'][s['name']]
            if a:
                L.append('| %s | %d | %s | %s |' % (s['letter'], a['compared'], pct_str(a['same_share'] * 100),
                                                    pct_str(a['big_share'] * 100)))
        a = ag['overall']
        L.append('')
        L.append('Всего: сравнено %d, сошлись %s %%, сильное расхождение %s %%.' % (
            a['compared'], pct_str(a['same_share'] * 100), pct_str(a['big_share'] * 100)))
        L.append('')
        L.append('| Раздел | сравнено | сошлись, % | сильное расхождение, % |')
        L.append('|---|---|---|---|')
        for i in ids:
            a = ag['by_section'][i]
            if a:
                L.append('| %s | %d | %s | %s |' % (i, a['compared'], pct_str(a['same_share'] * 100),
                                                    pct_str(a['big_share'] * 100)))
    L.append('')
    return '\n'.join(L) + '\n'


def embed_json(obj):
    s = json.dumps(obj, ensure_ascii=False, separators=(',', ':'))
    s = s.replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    s = s.replace('\u2028', '\\u2028').replace('\u2029', '\\u2029').replace('://', ':\\/\\/')
    return s


def build_report_data(rubric, state, R):
    sols = state['solutions']
    secs = []
    for s in rubric.sections:
        ps = []
        for p in s['params']:
            ps.append({'id': p['id'], 'title': p['title'], 'scale': p['scale'], 'look': p.get('look', ''),
                       'ref': bool(p.get('reference')), 'ps': 'passport' in p})
        secs.append({'id': s['id'], 'title': s['title'], 'params': ps})
    return {
        'meta': {'date': datetime.date.today().isoformat(), 'window': state['window_tokens'], 'sha': rubric.sha,
                 'version': rubric.version, 'sha_changed': state.get('rubric_sha256') != rubric.sha,
                 'agree': R['agree']['overall'], 'bands': rubric.band_names, 'sections_total': len(rubric.sections)},
        'sols': [{'name': s['name'], 'letter': s['letter']} for s in sols],
        'sections': secs, 'scales': {k: v['name'] for k, v in rubric.scales.items()},
        'axes_names': list(rubric.axes.keys()),
        'cells': R['cells'], 'sec_score': R['sec_score'], 'axes': R['axes'], 'profiles': R['prof_names'],
        'places': R['places'], 'prof_score': R['prof_score'], 'pair_changes': R['pair_changes'],
        'base_profile': R['base_profile'], 'counts': R['counts'], 'agree': R['agree'], 'only_one': R['only_one'],
        'nobody': R['nobody'], 'cards': R['cards'], 'rejected': R['rejected'], 'ov_applied': R['ov_applied'],
        'ov_ignored': R['ov_ignored'], 'compare': R['compare'], 'sverka': R['sverka'],
        'core': R['core'], 'wrap': R['wrap'], 'undiff': R['undiff'], 'human': R.get('human'),
        'core_ids': rubric.core, 'test_lines': {n: R['counts'][n]['test_lines'] for n in R['counts']},
    }


HTML_HEAD = '''<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Сравнение устройства решений</title>
<style>
/* Раскладка: заголовок и выводы на плоскости страницы; ниже панели — карта с общим баллом, сводная таблица, профиль, полная матрица. */
:root{color-scheme:light;--page:#f3f5f8;--surface:#ffffff;--surface2:#eef1f6;--ink:#131922;--ink2:#566170;--ink3:#8791a0;--grid:#e4e8ef;--axis:#c2c9d4;
--border:#dde2ea;--series:#257de0;--soft:#e9f1fd;--mark:#b45309;--l0:#eef1f6;--l1:#cce3fd;--l2:#6aabf1;--l3:#1b64be;--t0:#8791a0;--t1:#131922;--t2:#131922;--t3:#ffffff;--na:#eef1f6}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){color-scheme:dark;--page:#0d1014;--surface:#171b21;--surface2:#222831;--ink:#eceff3;--ink2:#a1abb8;--ink3:#737d8b;
--grid:#2a313b;--axis:#444d59;--border:#2a313b;--series:#338ced;--soft:#17283f;--mark:#e0a04a;--l0:#222831;--l1:#0e3d7e;--l2:#2370cd;--l3:#84b9f3;--t0:#737d8b;--t1:#ffffff;--t2:#ffffff;--t3:#0b0b0b;--na:#222831}}
:root[data-theme="dark"]{color-scheme:dark;--page:#0d1014;--surface:#171b21;--surface2:#222831;--ink:#eceff3;--ink2:#a1abb8;--ink3:#737d8b;
--grid:#2a313b;--axis:#444d59;--border:#2a313b;--series:#338ced;--soft:#17283f;--mark:#e0a04a;--l0:#222831;--l1:#0e3d7e;--l2:#2370cd;--l3:#84b9f3;--t0:#737d8b;--t1:#ffffff;--t2:#ffffff;--t3:#0b0b0b;--na:#222831}
:root{--shadow:0 1px 2px rgba(16,24,40,.05),0 4px 14px rgba(16,24,40,.05)}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--shadow:none}}
:root[data-theme="dark"]{--shadow:none}
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:60px}
.topbar{position:sticky;top:0;z-index:20;background:var(--surface);border-bottom:1px solid var(--border);padding:8px 28px;display:flex;flex-wrap:wrap;gap:6px 22px;align-items:center}
.topbar b{font-size:14.5px;font-weight:650;white-space:nowrap;display:flex;align-items:center}
.topbar b:before{content:"";width:11px;height:11px;border-radius:3px;background:var(--series);margin-right:10px}
.topbar nav{display:flex;flex-wrap:wrap;gap:2px;flex:1}
.topbar nav a{color:var(--ink2);text-decoration:none;font-size:13px;padding:5px 10px;border-radius:6px}.topbar nav a:hover{background:var(--surface2);color:var(--ink)}
main{counter-reset:blk}
section.blk>h2{display:flex;align-items:center;gap:10px;font-size:17px}
section.blk>h2:before{counter-increment:blk;content:counter(blk,decimal-leading-zero);background:var(--ink);color:var(--surface);border-radius:6px;padding:0 7px;font-size:12px;font-weight:650;line-height:20px;font-variant-numeric:tabular-nums}
@media print{.topbar{position:static}}
@media (prefers-reduced-motion: reduce){html{scroll-behavior:auto}}
body{margin:0;background:var(--page);color:var(--ink);font:14.5px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;-webkit-font-smoothing:antialiased}
header.top{max-width:1260px;margin:0 auto;padding:30px 32px 6px}
main{padding:10px 28px 90px;max-width:1260px;margin:0 auto}
h1,h2,h3{text-wrap:balance;font-weight:650;letter-spacing:-.01em}
h1{font-size:31px;line-height:1.14;margin:0 0 14px;letter-spacing:-.02em}h2{font-size:16px;margin:0 0 12px}h3{font-size:14px;margin:0 0 10px}
.stats{display:flex;flex-wrap:wrap;row-gap:10px;margin:0 0 18px}.stats div{padding:0 16px;border-left:1px solid var(--border)}.stats div:first-child{padding-left:0;border-left:0}
.stats b{display:block;font-size:21px;font-weight:650;line-height:1.2}.stats span{font-size:12px;color:var(--ink2)}
.key{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:13px;color:var(--ink2)}.key span{display:inline-flex;gap:7px;align-items:center}
.bdg{display:inline-flex;align-items:center;justify-content:center;min-width:22px;height:22px;padding:0 5px;border-radius:6px;background:var(--surface);border:1px solid var(--border);color:var(--ink);font-size:12px;font-weight:650;font-style:normal}
.metab{color:var(--ink3);font-size:12.5px;margin-top:18px;display:grid;gap:3px;max-width:120ch}
.find{list-style:none;margin:20px 0 0;padding:0;display:grid;gap:9px;max-width:90ch}
.find li{padding-left:16px;position:relative;font-size:15px}
.find li:before{content:"";position:absolute;left:0;top:.6em;width:6px;height:6px;border-radius:50%;background:var(--series)}
.find li.c{color:var(--ink2)}.find li.c:before{background:var(--ink3)}
section.blk{background:var(--surface);border:1px solid var(--border);border-radius:14px;padding:20px 22px;margin:18px 0;min-width:0;box-shadow:var(--shadow)}
.mute{color:var(--ink2)}.small{font-size:12.5px}
table{border-collapse:collapse;width:100%;font-size:13.5px}
th,td{border:0;border-bottom:1px solid var(--grid);padding:6px 8px;text-align:left;vertical-align:top}
th{font-weight:500;color:var(--ink3);font-size:12px;line-height:1.25;vertical-align:bottom}
td.num,th.num{text-align:center;font-variant-numeric:tabular-nums;padding:6px 3px}
.many .cell{min-width:26px;padding:2px 2px}.many td.num,.many th.num{padding:6px 1px}.many td:first-child{min-width:104px}.many th.num{font-size:10.5px}
td:first-child{min-width:120px}
.cell{display:inline-block;min-width:34px;text-align:center;padding:2px 6px;border-radius:5px;font-weight:600;border:1px solid transparent;font-variant-numeric:tabular-nums}
.l0{background:var(--l0);color:var(--t0)}.l1{background:var(--l1);color:var(--t1)}.l2{background:var(--l2);color:var(--t2)}.l3{background:var(--l3);color:var(--t3)}
.na{background:var(--na);color:var(--ink3);font-weight:400}
.nr{background:transparent;color:var(--ink3);border:1px dashed var(--axis);font-weight:400}
.rej{background-image:repeating-linear-gradient(45deg,rgba(128,128,128,.45) 0 2px,transparent 2px 6px);background-color:var(--l0);color:var(--ink);border:1px solid var(--ink3)}
.ov{outline:2px dashed var(--mark);outline-offset:1px}.ps{font-style:italic}
.shift{position:relative}.shift::after{content:"";position:absolute;top:1px;right:2px;width:5px;height:5px;border-radius:50%;background:var(--mark)}
.ref{background:transparent;border:1px solid var(--axis);color:var(--ink);font-weight:400}
.legend{color:var(--ink2);font-size:12.5px;margin:0 0 12px;display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center}.legend span{white-space:nowrap}
.ctl{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:12px}
select,input[type=text]{font:inherit;font-size:13px;padding:5px 8px;border:1px solid var(--border);border-radius:8px;background:var(--surface);color:var(--ink)}
button{font:inherit;font-size:13px;padding:5px 11px;border:1px solid var(--border);border-radius:8px;background:var(--surface);color:var(--ink);cursor:pointer}
.seg{display:inline-flex;background:var(--surface2);border-radius:8px;padding:2px}.seg button{border:0;background:transparent;color:var(--ink2);padding:4px 11px;border-radius:6px}.seg button.on{background:var(--surface);color:var(--ink);box-shadow:0 0 0 1px var(--border)}
button:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid var(--series);outline-offset:2px}
tr.sec td{background:var(--surface2);font-weight:650;cursor:pointer;border-bottom:0}
tr.par{cursor:pointer}tr.par:hover td{background:var(--soft)}
tr.par td:first-child .small,tr.par td:first-child span{color:var(--ink2)}
tr.det td{background:var(--surface2)}
.evid{margin:3px 0 8px 12px;color:var(--ink2)}.evid q{font-style:normal;color:var(--ink);background:var(--surface);border-radius:3px;padding:0 4px;quotes:"«" "»"}
.bar{display:grid;grid-template-columns:minmax(150px,240px) 1fr 118px;align-items:center;gap:12px;min-height:26px}
.bar .lab{font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.bar .track{position:relative;height:10px;background:var(--surface2);border-radius:5px}
.bar .fill{position:absolute;left:0;top:0;bottom:0;background:var(--series);border-radius:5px;min-width:4px}
.bar .best{position:absolute;top:-3px;bottom:-3px;width:2px;background:var(--mark)}
.bar .val{font-size:13px;font-variant-numeric:tabular-nums;color:var(--ink2);white-space:nowrap}
.twocol{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:20px 28px;align-items:start}
svg text{font-family:system-ui,-apple-system,"Segoe UI",sans-serif}
@media print{body{background:#fff}section.blk{border:none}.ctl{display:none}tr{break-inside:avoid}.cell{-webkit-print-color-adjust:exact;print-color-adjust:exact}.rej{background-image:none;border:2px solid #000}}
</style></head><body>
<div class="topbar"><b>Сравнение устройства решений</b><nav id="nav"></nav></div>
<header class="top" id="top"><h1>Чем решения отличаются по устройству</h1><div id="head"></div></header>
<main id="app"></main>
<script type="application/json" id="data">'''



HTML_TAIL = '''</script>
<script>
(function(){
"use strict";
var D=JSON.parse(document.getElementById('data').textContent);
function el(tag,attrs){var e=document.createElement(tag);if(attrs){for(var k in attrs){var v=attrs[k];if(k==='class')e.className=v;else if(k==='onclick')e.addEventListener('click',v);else if(k==='onchange')e.addEventListener('change',v);else if(k==='oninput')e.addEventListener('input',v);else if(v===true)e.setAttribute(k,k);else if(v!==false&&v!=null)e.setAttribute(k,v);}}
for(var i=2;i<arguments.length;i++){add(e,arguments[i]);}return e;}
function add(e,c){if(c==null||c===false)return;if(Array.isArray(c)){c.forEach(function(x){add(e,x);});return;}e.appendChild(typeof c==='object'?c:document.createTextNode(String(c)));}
function esc(s){return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}
function fmt(x){return x==null?'—':String(Math.round(x));}
function fmt1(x){return x==null?'—':x.toFixed(1);}
function stepOf(p){return p<25?0:p<50?1:p<75?2:3;}
function bandOf(s){return s<=0?0:s<=3?1:s<=7?2:3;}
var SOLS=D.sols,SECS=D.sections,PAR={},PSEC={};
SECS.forEach(function(s){s.params.forEach(function(p){PAR[p.id]=p;PSEC[p.id]=s.id;});});
function letter(n){for(var i=0;i<SOLS.length;i++)if(SOLS[i].name===n)return SOLS[i].letter;return '?';}
function sname(n){return letter(n)+' · '+n;}
function gscore(c){return (typeof c.score==='number'&&(c.st==='ok'||c.st==='ov'||c.st==='ps'))?c.score:null;}
function spread(p){var mx=null,mn=null;SOLS.forEach(function(so){var g=gscore(D.cells[so.name][p.id]);if(g==null)return;if(mx==null||g>mx)mx=g;if(mn==null||g<mn)mn=g;});return(mx==null||SOLS.length<2)?null:mx-mn;}
function cellNode(c){
 var cls='cell',txt='',t='';
 if(c.st==='nr'){cls+=' nr';txt='—';t='раздел не оценён';}
 else if(c.st==='na'){cls+=' na';txt='н/п';t='неприменимо'+(c.nrule?': '+c.nrule:'');}
 else if(c.st==='rej'){cls+=' rej';txt='0*';t='не засчитано: '+c.rs;}
 else if(c.ref){cls+=' ref';txt='зн.';t=c.val==null?'':('значение: '+c.val);}
 else{cls+=' l'+bandOf(c.score);txt=String(c.score);if(c.st==='ps'){cls+=' ps';t='считает скрипт';}if(c.st==='ov'){cls+=' ov';txt+='п';t='правка человека';}if(c.ar!=null&&c.st!=='ov'){cls+=' shift';t='при чтении '+c.ar;}if(D.merge&&c.mm&&c.bands>1&&c.st!=='ov'){cls+=' shift';t='модели в разных полосах';}}
 return el('span',{class:cls,title:t},txt);}
function scoreNode(v){if(v==null)return el('span',{class:'cell nr',title:'не оценено'},'—');return el('span',{class:'cell l'+stepOf(v),title:fmt1(v)+' %'},fmt(v));}
function legend(){var b=D.meta.bands;return el('div',{class:'legend small mute'},el('span',null,el('span',{class:'cell l0'},'0'),' полоса '+b[0]),el('span',null,el('span',{class:'cell l1'},'2'),' полоса '+b[1]),el('span',null,el('span',{class:'cell l2'},'5'),' полоса '+b[2]),el('span',null,el('span',{class:'cell l3'},'9'),' полоса '+b[3]),el('span',null,el('span',{class:'cell na'},'н/п'),' неприменимо'),el('span',null,el('span',{class:'cell rej'},'0*'),' не засчитано (0 в среднем)'),el('span',null,el('span',{class:'cell l2 ov'},'5п'),' правка человека'),el('span',null,el('span',{class:'cell l2 ps'},'6'),' считает скрипт (курсив)'),el('span',null,el('span',{class:'cell nr'},'—'),' не оценено'));}
function blk(title){var s=el('section',{class:'blk'},el('h2',null,title));document.getElementById('app').appendChild(s);return s;}

(function(){
 var m=D.meta;
 var cnt=D.counts;var acc=0,rej=0,na=0,nr=0,ov=0;
 for(var n in cnt){acc+=cnt[n].accepted;rej+=cnt[n].rejected;na+=cnt[n].na;nr+=cnt[n].not_rated;ov+=cnt[n].override;}
 var ag=m.agree?('сошлись (разница до 1 балла) '+fmt1(m.agree.same_share*100)+' %, сильное расхождение (3 и больше) '+fmt1(m.agree.big_share*100)+' % (сравнено '+m.agree.compared+')'):'второго прохода нет';
 var h=document.getElementById('head');
 if(D.merge){document.title='Чем решения отличаются по устройству — сведение '+D.merge.n+' моделей';var t1=document.querySelector('#top h1');if(t1)t1.textContent='Чем решения отличаются по устройству — сведение '+D.merge.n+' моделей';}
 var sv=D.sverka,mb=el('div',{class:'metab'});
 var stat=function(v,l){return el('div',null,el('b',null,String(v)),el('span',null,l));};
 var ss=el('div',{class:'stats'},stat(SOLS.length,'решений'),stat(acc,'оценок принято'));
 if(D.merge){ss.appendChild(stat(D.merge.n,'моделей'));ss.appendChild(stat(D.merge.multi,'оценок с баллом от двух и более моделей'));ss.appendChild(stat(fmt1(D.merge.same_share*100)+' %','согласие: размах не больше 1'));ss.appendChild(stat(fmt1(D.merge.band_share*100)+' %','в одной полосе'));}
 else if(!sv.not_needed){ss.appendChild(stat(sv.done.length+' из '+m.sections_total,'разделов сверено'));ss.appendChild(stat(sv.shifted,'баллов сдвинуто сверкой'));}
 ss.appendChild(stat(rej,'не засчитано'));h.appendChild(ss);
 h.appendChild(el('div',{class:'key'},SOLS.map(function(s){return el('span',null,el('i',{class:'bdg'},s.letter),s.name);})));
 mb.appendChild(el('div',null,m.date+' · окно модели '+m.window+' токенов · рубрика '+m.sha.slice(0,12)+' (версия '+m.version+') · неприменимо '+na+', не оценено '+nr+', правок человека '+ov));
 mb.appendChild(el('div',null,D.merge?('Модели: '+D.merge.labels.join(', ')+'. Сводный балл — медиана баллов моделей.'):'Согласие проходов: '+ag+'.'+(sv.not_needed?' Решение одно: сверки нет.':' Средний сдвиг при сверке: '+sv.mean_shift.toFixed(2)+' балла.')));
 var dk=Object.keys(sv.doubt||{});if(dk.length){var dn=0;dk.forEach(function(k){dn+=sv.doubt[k].length;});mb.appendChild(el('div',null,'Полоса под вопросом, решает человек ('+dn+'): '+dk.slice(0,30).map(function(k){return k+' — '+sv.doubt[k].join(', ');}).join('; ')+(dk.length>30?'; …':'')+'. Правка — через overrides.json.'));}
 mb.appendChild(el('div',null,(D.human&&D.human.checked)?('Человек проверил '+D.human.checked+' оценок, согласен с '+D.human.agree+' ('+fmt1(D.human.share*100)+' %).'):'Человек оценки не проверял: балл держится на том, что цитата есть в файле, а не на том, что она подтверждает балл.'));
 if(m.sha_changed)mb.appendChild(el('div',null,'Внимание: rubric.json изменился после init.'));
 (function(){var best=function(f){var b=null,bv=null;SOLS.forEach(function(so){var v=f(so);if(v!=null&&(bv==null||v>bv)){bv=v;b=so;}});return b?[b,bv]:null;};
  var ul=el('ul',{class:'find'});
  var o=best(function(so){return D.prof_score[so.name][D.base_profile];});
  if(o)ul.appendChild(el('li',null,'Самый высокий общий балл (суть задачи — тест-дизайн, контроль качества, автотесты — весит вдвое) — у «'+o[0].name+'»: '+fmt1(o[1])+' из 100.'));
  var a=best(function(so){return D.axes[so.name][D.axes_names[0]];}),g=best(function(so){return D.axes[so.name][D.axes_names[1]];});
  if(a&&g)ul.appendChild(el('li',null,a[0]===g[0]?('И по возможностям, и по гарантиям впереди «'+a[0].name+'»: '+fmt(a[1])+' % и '+fmt(g[1])+' %.'):('По возможностям впереди «'+a[0].name+'» ('+fmt(a[1])+' %), по гарантиям — «'+g[0].name+'» ('+fmt(g[1])+' %).')));
  var r3=D.axes_names[2];if(r3){var rr=best(function(so){return D.axes[so.name][r3];});if(rr)ul.appendChild(el('li',null,'Риск: меньше всего опасных действий у «'+rr[0].name+'» ('+fmt(rr[1])+' %). Риск — насколько мало у решения опасных действий. В общий балл не входит: решение, которое ничего не делает, не получает за это очков.'));}
  var ch=0,tot=0;D.profiles.forEach(function(p){var pc=D.pair_changes[p];if(pc){ch=Math.max(ch,pc.changed);tot=pc.total;}});
  if(tot)ul.appendChild(el('li',{class:'c'},ch?('Порядок решений зависит от весов: при других наборах весов местами меняется до '+ch+' пар из '+tot+'.'):'Порядок решений не зависит от набора весов разделов.'));
  ul.appendChild(el('li',{class:'c'},'Оценка без запуска показывает, что механизм есть, а не что он срабатывает.'));
  if(o)h.appendChild(ul);})();
 h.appendChild(mb);
})();

(function(){
 var b=blk('Карта «возможности × гарантии»');
 var W=560,H=440,L=60,B=50,T=20,R=30;var pw=W-L-R,ph=H-T-B;
 var s='<svg viewBox="0 0 '+W+' '+H+'" width="100%" style="max-width:640px" role="img" aria-label="Карта возможности и гарантии">';
 for(var g=0;g<=100;g+=25){var x=L+pw*g/100,y=T+ph-ph*g/100;
  s+='<line x1="'+x+'" y1="'+T+'" x2="'+x+'" y2="'+(T+ph)+'" stroke="var(--grid)"/><line x1="'+L+'" y1="'+y+'" x2="'+(L+pw)+'" y2="'+y+'" stroke="var(--grid)"/>';
  s+='<text x="'+x+'" y="'+(T+ph+16)+'" font-size="11" text-anchor="middle" fill="var(--ink3)">'+g+'</text><text x="'+(L-8)+'" y="'+(y+4)+'" font-size="11" text-anchor="end" fill="var(--ink3)">'+g+'</text>';}
 s+='<text x="'+(L+pw/2)+'" y="'+(H-8)+'" font-size="12" text-anchor="middle" fill="var(--ink)">'+esc(D.axes_names[0])+', %</text>';
 s+='<text transform="translate(14,'+(T+ph/2)+') rotate(-90)" font-size="12" text-anchor="middle" fill="var(--ink)">'+esc(D.axes_names[1])+', %</text>';
 var miss=[],pts=[];
 SOLS.forEach(function(so,i){var a=D.axes[so.name];var vx=a[D.axes_names[0]],vy=a[D.axes_names[1]];
  if(vx==null||vy==null){miss.push(so.letter);return;}
  pts.push({so:so,vx:vx,vy:vy,x:L+pw*vx/100,y:T+ph-ph*vy/100});});
 pts.forEach(function(p){p.ly=p.y+4;});
 var lab=pts.slice().sort(function(a,c){return a.ly-c.ly;});
 for(var k=0;k<8;k++)for(var i=1;i<lab.length;i++){var a=lab[i-1],c=lab[i];if(Math.abs(a.x-c.x)<110&&c.ly-a.ly<14)c.ly=a.ly+14;}
 if(SOLS.length>10){pts.forEach(function(p){s+='<g><title>'+esc(p.so.letter+' — '+p.so.name+': '+fmt1(p.vx)+' / '+fmt1(p.vy))+'</title><circle cx="'+p.x+'" cy="'+p.y+'" r="10" fill="var(--series)" stroke="var(--surface)" stroke-width="2"/><text x="'+p.x+'" y="'+(p.y+4)+'" text-anchor="middle" font-size="11" font-weight="650" style="fill:#fff">'+esc(p.so.letter)+'</text></g>';});}
 else{
 pts.forEach(function(p){s+='<circle cx="'+p.x+'" cy="'+p.y+'" r="7" fill="var(--series)" stroke="var(--surface)" stroke-width="2"><title>'+esc(p.so.name+': '+fmt1(p.vx)+' / '+fmt1(p.vy))+'</title></circle>';});
 pts.forEach(function(p){s+='<text x="'+(p.x+11)+'" y="'+p.ly+'" font-size="12" fill="var(--ink)" stroke="var(--surface)" stroke-width="3" paint-order="stroke">'+esc(p.so.letter+' '+p.so.name)+'</text>';});}
 s+='</svg>';
 var wrap=el('div',{class:'twocol'});var d=el('div');d.innerHTML=s;wrap.appendChild(d);
 var rk=el('div',null,el('h3',null,'Общий балл: суть задачи весит вдвое'));
 SOLS.slice().sort(function(a,c){var x=D.prof_score[a.name][D.base_profile],y=D.prof_score[c.name][D.base_profile];return (y==null?-1:y)-(x==null?-1:x);}).forEach(function(so){
  var v=D.prof_score[so.name][D.base_profile];var tr=el('div',{class:'track'});if(v!=null)tr.appendChild(el('div',{class:'fill',style:'width:'+v+'%'}));
  rk.appendChild(el('div',{class:'bar'},el('div',{class:'lab'},sname(so.name)),tr,el('div',{class:'val'},v==null?'не оценено':fmt1(v)+' из 100')));});
 rk.appendChild(el('p',{class:'mute small'},'Одно число скрывает различия: решение может быть сильным по возможностям и слабым по гарантиям. Места при других весах — в таблице ниже.'));
 wrap.appendChild(rk);b.appendChild(wrap);
 if(miss.length)b.appendChild(el('p',{class:'mute small'},'Не нанесены (нет данных): '+miss.join(', ')));
})();

(function(){
 if(!D.merge)return;
 var M=D.merge;var b=blk('Согласие моделей');
 var t=el('table',null,el('tr',null,el('th',null,'Модель'),el('th',{class:'num'},'принято'),el('th',{class:'num'},'не засчитано'),el('th',{class:'num'},'неприменимо'),el('th',{class:'num'},'средний балл')));
 M.per_model.forEach(function(x){t.appendChild(el('tr',null,el('td',null,x.label),el('td',{class:'num'},x.accepted),el('td',{class:'num'},x.rejected),el('td',{class:'num'},x.na),el('td',{class:'num'},x.mean==null?'—':x.mean.toFixed(2))));});
 b.appendChild(el('div',{style:'overflow-x:auto'},t));
 b.appendChild(el('p',{class:'mute small'},'Средний балл по всем оценкам модели показывает её строгость: чем ниже, тем строже оценщик.'));
 var base=M.base_profile;
 var t2=el('table');var hr=el('tr',null,el('th',null,'Решение'));
 M.labels.forEach(function(l){hr.appendChild(el('th',{class:'num'},'место: '+l));});hr.appendChild(el('th',{class:'num'},'сводное место'));t2.appendChild(hr);
 SOLS.slice().sort(function(a,c){var x=D.places[a.name][base],y=D.places[c.name][base];return (x==null?999:x)-(y==null?999:y);}).forEach(function(so){
  var tr=el('tr',null,el('td',null,sname(so.name)));
  M.labels.forEach(function(l){var v=M.place_by_model[so.name][l];tr.appendChild(el('td',{class:'num'},v==null?'—':v));});
  var pl=D.places[so.name][base];tr.appendChild(el('td',{class:'num'},pl==null?'—':String(pl)));t2.appendChild(tr);});
 b.appendChild(el('h3',null,'Места в профиле «'+base+'»'));b.appendChild(el('div',{style:'overflow-x:auto'},t2));
 b.appendChild(el('p',null,'Пары моделей, одинаково упорядочившие решения: '+M.pair_agree.map(function(p){return p.a+' и '+p.b+' — '+(p.share==null?'—':fmt1(p.share*100)+' % пар');}).join('; ')+'.'));
 if(M.swaps.length){b.appendChild(el('h3',null,'Пары решений, которые меняются местами ('+M.swaps_total+')'));
  var ul=el('ul');M.swaps.slice(0,30).forEach(function(w){ul.appendChild(el('li',null,sname(w.a)+' и '+sname(w.b)+': '+M.labels.filter(function(l){return w.orders[l]!=null;}).map(function(l){return l+' — '+(w.orders[l]>0?'выше первое':w.orders[l]<0?'выше второе':'поровну');}).join('; ')));});b.appendChild(ul);}
 b.appendChild(el('h3',null,'Где модели разошлись сильнее всего'));
 if(!M.disagree.length)b.appendChild(el('p',null,'Расхождений нет.'));
 else{var t3=el('table');var h3=el('tr',null,el('th',null,'Параметр'),el('th',null,'Решение'));M.labels.forEach(function(l){h3.appendChild(el('th',{class:'num'},l));});h3.appendChild(el('th',{class:'num'},'размах'));t3.appendChild(h3);
  M.disagree.slice(0,30).forEach(function(x){var tr=el('tr',null,el('td',null,x.id+' '+PAR[x.id].title),el('td',null,sname(x.solution)));M.labels.forEach(function(l){tr.appendChild(el('td',{class:'num'},x.scores[l]==null?'—':String(x.scores[l])));});tr.appendChild(el('td',{class:'num'},x.spread));t3.appendChild(tr);});
  b.appendChild(el('div',{style:'overflow-x:auto'},t3));}
 if(M.excluded.length)b.appendChild(el('p',{class:'mute small'},'Не вошли в сведение (решение только в одном прогоне): '+M.excluded.join(', ')));
 M.warnings.forEach(function(w){b.appendChild(el('p',{class:'mute small'},w));});
})();

(function(){
 var b=blk('Сводная таблица: решения × разделы');
 b.appendChild(legend());
 var t=el('table');var hr=el('tr',null,el('th',null,'Решение'));
 SECS.forEach(function(s){hr.appendChild(el('th',{class:'num',title:s.title},s.id));});
 D.axes_names.forEach(function(a){hr.appendChild(el('th',{class:'num'},a));});hr.appendChild(el('th',{class:'num',title:'среднее по разделам ядра'},'ядро'));hr.appendChild(el('th',{class:'num',title:'среднее по остальным разделам'},'обвязка'));
 D.profiles.forEach(function(p){hr.appendChild(el('th',{class:'num small',title:'место при наборе весов «'+p+'»'},'место: '+p));});
 t.appendChild(hr);
 SOLS.forEach(function(so){var tr=el('tr',null,el('td',null,sname(so.name)));
  SECS.forEach(function(s){tr.appendChild(el('td',{class:'num'},scoreNode(D.sec_score[so.name][s.id])));});
  D.axes_names.forEach(function(a){tr.appendChild(el('td',{class:'num'},scoreNode(D.axes[so.name][a])));});
  tr.appendChild(el('td',{class:'num'},scoreNode(D.core[so.name])));tr.appendChild(el('td',{class:'num'},scoreNode(D.wrap[so.name])));
  D.profiles.forEach(function(p){var pl=D.places[so.name][p];tr.appendChild(el('td',{class:'num',title:'балл '+fmt1(D.prof_score[so.name][p])},pl==null?'—':String(pl)));});
  t.appendChild(tr);});
 var last=el('tr',null,el('td',{colspan:1+SECS.length+D.axes_names.length+2},'В скольких парах порядок меняется относительно профиля «'+D.base_profile+'»'));
 D.profiles.forEach(function(p){var pc=D.pair_changes[p];last.appendChild(el('td',{class:'num'},pc.changed+' из '+pc.total));});
 t.appendChild(last);
 b.appendChild(el('div',{style:'overflow-x:auto'},t));
 b.appendChild(el('p',{class:'mute small'},'Числа — проценты от максимума, цвет — одна из четырёх ступеней (до 25, до 50, до 75, выше).'));
})();

(function(){
 var b=blk('Профиль решения по разделам рядом с лучшим баллом раздела');
 b.appendChild(el('p',{class:'mute small'},'Синяя полоса — балл решения; оранжевая метка — лучший балл раздела среди решений.'));
 var g=el('div',{class:'twocol'});var many=SOLS.length>4,pick=null;
 if(many){pick=el('select',{onchange:function(){drawProf();}});SOLS.forEach(function(so){pick.appendChild(el('option',{value:so.name},sname(so.name)));});b.appendChild(el('p',null,'Решение: ',pick));}
 function drawProf(){g.textContent='';
 SOLS.forEach(function(so){if(many&&so.name!==pick.value)return;var c=el('div',null,el('h3',null,sname(so.name)));
  SECS.forEach(function(s){var v=D.sec_score[so.name][s.id],best=null;
   SOLS.forEach(function(o){var x=D.sec_score[o.name][s.id];if(x!=null&&(best==null||x>best))best=x;});
   var tr=el('div',{class:'track'});
   if(v!=null)tr.appendChild(el('div',{class:'fill',style:'width:'+v+'%'}));
   if(best!=null)tr.appendChild(el('div',{class:'best',style:'left:calc('+best+'% - 1px)'}));
   c.appendChild(el('div',{class:'bar'},el('div',{class:'lab'},s.id+'. '+s.title),tr,el('div',{class:'val'},v==null?'не оценено':fmt(v)+(best==null?'':' (лучший '+fmt(best)+')'))));});
  g.appendChild(c);});}
 drawProf();b.appendChild(g);
})();

(function(){
 var b=blk('Параметры, по которым решения различаются сильнее всего');
 var h2=b.querySelector('h2');
 b.appendChild(legend());
 var TOPN=20,st={sec:'',scale:'',diff:false,q:'',sort:'',view:'top'},collapsed={},open={};
 var bTop=el('button',{onclick:function(){st.view='top';draw();}},'самые различающиеся'),bAll=el('button',{onclick:function(){st.view='all';draw();}},'все по разделам');
 var seg=el('span',{class:'seg'},bTop,bAll);
 var selSec=el('select',{onchange:function(){st.sec=this.value;draw();}},el('option',{value:''},'все разделы'));
 SECS.forEach(function(s){selSec.appendChild(el('option',{value:s.id},s.id+'. '+s.title));});
 var selSc=el('select',{onchange:function(){st.scale=this.value;draw();}},el('option',{value:''},'все шкалы'));
 Object.keys(D.scales).forEach(function(k){selSc.appendChild(el('option',{value:k},k+' — '+D.scales[k]));});
 var selSort=el('select',{onchange:function(){st.sort=this.value;draw();}},el('option',{value:''},'порядок рубрики'),el('option',{value:'spread'},'по размаху (сначала где различия сильнее)'));
 var cb=el('input',{type:'checkbox',onchange:function(){st.diff=this.checked;draw();}});
 var q=el('input',{type:'text',placeholder:'поиск по тексту параметра',oninput:function(){st.q=this.value.toLowerCase();draw();}});
 b.appendChild(el('div',{class:'ctl'},seg,selSec,selSc,selSort,el('label',null,cb,' только различия'),q));
 var host=el('div',{style:'overflow-x:auto'});b.appendChild(host);
 function show(p){
  if(st.sec&&PSEC[p.id]!==st.sec)return false;
  if(st.scale&&p.scale!==st.scale)return false;
  if(st.q&&(p.id+' '+p.title+' '+p.look).toLowerCase().indexOf(st.q)<0)return false;
  if(st.diff){var vs={};SOLS.forEach(function(so){var c=D.cells[so.name][p.id];var key=c.ref?('v'+c.val):(c.st==='rej'?'r':String(c.score)+c.st);vs[key]=1;});if(Object.keys(vs).length<2)return false;}
  return true;}
 function detail(p){
  var box=el('div');
  if(D.compare[p.id])box.appendChild(el('div',{style:'margin-bottom:8px'},el('b',null,'Сравнение: '),D.compare[p.id]));
  if(D.sverka.doubt&&D.sverka.doubt[p.id])box.appendChild(el('div',{style:'margin-bottom:8px'},el('b',null,'Сверка сомневается в полосе: '),D.sverka.doubt[p.id].join(', ')+' — балл оставлен как при чтении, решает человек.'));
  SOLS.forEach(function(so){var c=D.cells[so.name][p.id];
   var d=el('div',{style:'margin-bottom:8px'},el('b',null,sname(so.name)+': '),cellNode(c));
   if(D.merge&&c.mm)d.appendChild(el('div',null,'Модели: '+c.mm.map(function(x){return x.label+' — '+(x.score!=null?x.score:(x.st==='na'?'н/п':x.st==='rej'?'не засчитано':'нет'));}).join('; ')+'; размах '+(c.sp==null?'—':c.sp)));
   if(c.ar!=null)d.appendChild(el('div',null,'при чтении: '+c.ar+' (сверка изменила балл внутри полосы)'));
   if(c.svrej)d.appendChild(el('div',{class:'mute'},'Сверка не принята: '+c.svrej+' — остался балл чтения'));
   if(c.rs)d.appendChild(el('div',{class:'mute'},(c.st==='rej'?'Не засчитано: ':'Замечание: ')+c.rs));
   if(c.val!=null)d.appendChild(el('div',null,'Значение: '+c.val));
   if(c.note)d.appendChild(el('div',null,'Пояснение: '+c.note));
   if(c.ev&&c.ev.length){c.ev.forEach(function(e){d.appendChild(el('div',{class:'evid'},e.file+':'+e.line+' — ',el('q',null,e.quote)));});}
   if(c.se&&c.se.length)d.appendChild(el('div',{class:'mute'},'Искал: '+c.se.join('; ')));
   if(c.s2!=null)d.appendChild(el('div',null,'Второй проход: балл '+c.s2+(c.raw1!=null&&c.raw1!==c.s2?' (первый: '+c.raw1+')':' (совпал)')));
   if(c.ov)d.appendChild(el('div',{style:'color:#b45309'},'Правка человека: балл '+c.ov.score+' (был: '+c.ov.was+'); '+c.ov.reason+' — '+c.ov.who));
   box.appendChild(d);});
  return box;}
 function draw(){
  host.textContent='';
  var t=el('table');var hr=el('tr',null,el('th',null,'Параметр'),el('th',null,'Шкала'));
  SOLS.forEach(function(so){hr.appendChild(el('th',{class:'num',title:so.name},so.letter));});
  hr.appendChild(el('th',{class:'num',title:'наибольший балл минус наименьший среди решений'},'размах'));
  t.appendChild(hr);
  var cnt=0,ncol=3+SOLS.length;
  bTop.className=st.view==='top'?'on':'';bAll.className=st.view==='all'?'on':'';selSort.style.display=st.view==='top'?'none':'';
  function rowOf(p){cnt++;
    var r=el('tr',{class:'par',onclick:function(){open[p.id]=!open[p.id];draw();}},el('td',null,el('b',null,p.id),' '+p.title,el('div',{class:'mute small'},p.look)),el('td',{class:'num'},p.scale));
    SOLS.forEach(function(so){r.appendChild(el('td',{class:'num'},cellNode(D.cells[so.name][p.id])));});
    var sp=spread(p);r.appendChild(el('td',{class:'num'},sp==null?'—':String(sp)));
    t.appendChild(r);
    if(open[p.id]){t.appendChild(el('tr',{class:'det'},el('td',{colspan:ncol},detail(p))));}}
  if(st.view==='top'){
   var all=[];SECS.forEach(function(s){s.params.filter(show).forEach(function(p){if(spread(p)!=null)all.push(p);});});
   all.sort(function(a,c){return spread(c)-spread(a);});var top=all.slice(0,TOPN);top.forEach(rowOf);
   h2.textContent='Параметры, по которым решения различаются сильнее всего';
   host.appendChild(t);
   host.appendChild(el('p',{class:'mute small'},'Показано '+top.length+' из '+all.length+' оценённых параметров, по убыванию размаха — разницы между лучшим и худшим баллом.'+(all.length>TOPN?' У остальных размах не больше '+spread(all[TOPN])+'.':'')+' Щелчок по строке раскрывает сравнение и доказательства.'));
   return;}
  h2.textContent='Все параметры по разделам';
  SECS.forEach(function(s){
   var ps=s.params.filter(show);if(!ps.length)return;
   if(st.sort==='spread')ps=ps.slice().sort(function(a,b){var x=spread(a),y=spread(b);return (y==null?-1:y)-(x==null?-1:x);});
   var tr=el('tr',{class:'sec',onclick:function(){collapsed[s.id]=!collapsed[s.id];draw();}},el('td',{colspan:ncol},(collapsed[s.id]?'▸ ':'▾ ')+s.id+'. '+s.title+' ('+ps.length+')'));
   t.appendChild(tr);if(collapsed[s.id])return;
   ps.forEach(rowOf);});
  host.appendChild(t);
  host.appendChild(el('p',{class:'mute small'},'Параметров показано: '+cnt+'. Щелчок по строке раскрывает сравнение и доказательства, по разделу — сворачивает.'));}
 draw();
})();

(function(){
 var b=blk('Параметры, которые никого не различили');
 b.appendChild(el('p',{class:'mute small'},'Параметры, у которых балл есть не меньше чем у трёх решений и размах не больше 1: рубрика этими параметрами решения не различает.'));
 if(!D.undiff.length)b.appendChild(el('p',null,'Таких параметров нет.'));
 else{var t=el('table',null,el('tr',null,el('th',null,'Параметр'),el('th',{class:'num'},'балл у всех'),el('th',{class:'num'},'решений')));
  D.undiff.forEach(function(o){t.appendChild(el('tr',null,el('td',null,o.id+' '+PAR[o.id].title),el('td',{class:'num'},o.min===o.max?String(o.min):(o.min+'–'+o.max)),el('td',{class:'num'},o.n)));});b.appendChild(t);}
})();

(function(){
 var b=blk('Только у одного');
 b.appendChild(el('p',{class:'mute small'},'Параметры, где одно решение выше каждого из остальных на 3 балла и больше.'));
 if(!D.only_one.length)b.appendChild(el('p',null,'Таких параметров нет.'));
 else{var t=el('table',null,el('tr',null,el('th',null,'Параметр'),el('th',null,'Решение'),el('th',null,'Балл')));
  D.only_one.forEach(function(o){t.appendChild(el('tr',null,el('td',null,o.id+' '+PAR[o.id].title),el('td',null,sname(o.solution)),el('td',{class:'num'},o.score)));});b.appendChild(t);}
 var c=blk('Нет ни у кого');
 c.appendChild(el('p',{class:'mute small'},'Параметры с баллом 0 у всех оценённых решений (не засчитанные записи сюда не входят).'));
 if(!D.nobody.length)c.appendChild(el('p',null,'Таких параметров нет.'));
 else{var t2=el('table',null,el('tr',null,el('th',null,'Параметр'),el('th',null,'Оценено у решений')));
  D.nobody.forEach(function(o){t2.appendChild(el('tr',null,el('td',null,o.id+' '+PAR[o.id].title),el('td',null,o.solutions.map(letter).join(', '))));});c.appendChild(t2);}
})();

(function(){
 var b=blk('Карточка решения');
 var host=el('div');
 var sel=el('select',{onchange:function(){draw(this.value);}});
 SOLS.forEach(function(s){sel.appendChild(el('option',{value:s.name},sname(s.name)));});
 b.appendChild(el('div',{class:'ctl'},sel));b.appendChild(host);
 function plist(list,title){var t=el('table',null,el('tr',null,el('th',null,title),el('th',null,'Балл')));
  list.forEach(function(x){t.appendChild(el('tr',null,el('td',null,x.id+' '+PAR[x.id].title),el('td',{class:'num'},cellNode(D.cells[sel.value][x.id]))));});
  if(!list.length)t.appendChild(el('tr',null,el('td',{colspan:2},'нет данных')));return t;}
 function draw(n){
  host.textContent='';var c=D.cards[n];
  host.appendChild(el('div',{class:'twocol'},el('div',null,plist(c.top,'10 сильнейших параметров')),el('div',null,plist(c.bottom,'10 слабейших параметров'))));
  host.appendChild(el('h3',null,'Наблюдения оценщика'));
  ['сила','слабость','идея','риск'].forEach(function(k){
   var os=c.obs.filter(function(o){return o.kind===k;});
   host.appendChild(el('h3',null,k+' ('+os.length+')'));
   os.forEach(function(o){var d=el('div',{style:'margin-bottom:6px'},'['+o.section+'] '+o.text);
    o.evidence.forEach(function(e){d.appendChild(el('div',{class:'evid'},e.file+':'+e.line+' — ',el('q',null,e.quote)));});host.appendChild(d);});});
  host.appendChild(el('h3',null,'Места риска (файл:строка)'));
  var names={network:'сеть',process:'процессы',exec:'исполнение',delete:'удаление'};
  Object.keys(names).forEach(function(k){var l=(c.risk[k]||[]);host.appendChild(el('div',null,el('b',null,names[k]+' ('+(c.risk_totals[k]||0)+'): '),l.slice(0,60).join(', ')||'нет'));});
  var sw=c.secret_words||{};host.appendChild(el('div',null,el('b',null,'слова о секретах (только число): '),(sw.total||0)+' в '+(sw.files_count||0)+' файлах'));
  host.appendChild(el('h3',null,'Числа паспорта'));
  c.passport_lines.forEach(function(l){host.appendChild(el('div',{class:'small'},l));});}
 if(SOLS.length)draw(SOLS[0].name);
})();

(function(){
 var b=blk('Попарное сравнение');
 var a=el('select',{onchange:draw}),c=el('select',{onchange:draw});
 SOLS.forEach(function(s,i){a.appendChild(el('option',{value:s.name},sname(s.name)));c.appendChild(el('option',{value:s.name,selected:i===1},sname(s.name)));});
 var host=el('div');
 b.appendChild(el('div',{class:'ctl'},a,' и ',c));b.appendChild(host);
 function draw(){host.textContent='';var x=a.value,y=c.value;
  var rows=[];
  SECS.forEach(function(s){s.params.forEach(function(p){var u=gscore(D.cells[x][p.id]),v=gscore(D.cells[y][p.id]);if(u!=null&&v!=null&&u!==v)rows.push({p:p,u:u,v:v,d:u-v});});});
  rows.sort(function(r1,r2){return Math.abs(r2.d)-Math.abs(r1.d);});
  if(!rows.length){host.appendChild(el('p',null,'Различающихся параметров нет (или нет данных).'));return;}
  var t=el('table',null,el('tr',null,el('th',null,'Параметр'),el('th',{class:'num'},letter(x)),el('th',{class:'num'},letter(y)),el('th',{class:'num'},'Разница')));
  rows.forEach(function(r){t.appendChild(el('tr',null,el('td',null,r.p.id+' '+r.p.title),el('td',{class:'num'},cellNode(D.cells[x][r.p.id])),el('td',{class:'num'},cellNode(D.cells[y][r.p.id])),el('td',{class:'num'},(r.d>0?'+':'')+r.d)));});
  host.appendChild(el('p',{class:'mute small'},'Различий: '+rows.length));host.appendChild(t);}
 draw();
})();

(function(){
 var b=blk('Метод и ограничения');
 [ 'Каждому решению по каждому параметру ставится балл 0–10. Описания шкалы — четыре полосы: 0; 1–3; 4–7; 8–10. Оценщик выбирает полосу по описанию, затем место внутри полосы. Шкалы: В — возможность, Г — гарантия (проверяет ли код, и проверена ли сама проверка), Р — риск (чем выше, тем безопаснее), Ч — число (полосы записаны у параметра).',
   'Оценка делается без запуска решения: она показывает наличие механизма в файлах, а не его работу. Рабочий механизм проверяет динамический бенчмарк.',
   'Балл 1 и выше принят, только если цитата из файла найдена скриптом в папке того решения, которому поставлен балл. Записи без верного доказательства не засчитаны и считаются нулём в среднем; такие ячейки помечены штриховкой и знаком «*».',
   'Балл параметра в среднем — балл/10. Балл раздела — среднее по его параметрам (неприменимые не входят), в процентах. Разделы без ответа не оценены и в средние не входят. Оси — среднее по параметрам нужных шкал. Профиль — взвешенное среднее баллов разделов; веса пересчитываются по разделам с данными.',
   'Профили читать так: место решения в профиле показывает, как оно выглядит при данном взгляде на ценности. Если порядок в профиле отличается от профиля «'+D.base_profile+'» — выбор зависит от того, что важнее; число таких пар показано под таблицей.',
   'Паспортные параметры считает скрипт по файлам решения (уровень 0–3 по порогам, затем балл по таблице); справочные параметры балла не имеют и в среднее не входят. Итоговым считается первый проход; второй служит для оценки согласия (сошлись — разница не больше 1 балла).'
 ].forEach(function(t){b.appendChild(el('p',null,t));});
 b.appendChild(el('p',null,'Строк тестов в папке решения (из паспорта): '+SOLS.map(function(so){return so.letter+' — '+(D.test_lines?D.test_lines[so.name]:0)+(D.test_lines&&D.test_lines[so.name]===0?' (оценено без своих тестов)':'');}).join('; ')+'.'));
 b.appendChild(el('p',null,'Каждое решение читалось отдельным заданием по одной и той же мерке. Сверка шла по выжимкам без имён решений и могла двигать балл только внутри полосы; итоговый балл — балл сверки, если она принята и не устарела, иначе балл чтения. Ячейки со сдвигом отмечены точкой в углу и подсказкой «при чтении».'));
 b.appendChild(el('p',null,D.sverka.not_needed?'Решение одно, сверки нет.':('Разделы без принятой сверки: '+(function(){var all=SECS.map(function(x){return x.id;}).filter(function(i){return D.sverka.done.indexOf(i)<0;});return all.length?all.join(', '):'нет';})()+'.')));
 b.appendChild(el('h3',null,'Не засчитано ('+D.rejected.length+')'));
 if(D.rejected.length){var t=el('table',null,el('tr',null,el('th',null,'Решение'),el('th',null,'Параметр'),el('th',null,'Причина')));
  D.rejected.forEach(function(r){t.appendChild(el('tr',null,el('td',null,sname(r.solution)),el('td',null,r.id+' '+PAR[r.id].title),el('td',null,r.reason)));});b.appendChild(t);}
 else b.appendChild(el('p',null,'Нет.'));
 b.appendChild(el('h3',null,'Правки человека ('+D.ov_applied.length+')'));
 if(D.ov_applied.length){var t2=el('table',null,el('tr',null,el('th',null,'Решение'),el('th',null,'Параметр'),el('th',null,'Балл'),el('th',null,'Причина'),el('th',null,'Кто')));
  D.ov_applied.forEach(function(o){t2.appendChild(el('tr',null,el('td',null,sname(o.solution)),el('td',null,o.id),el('td',{class:'num'},o.score),el('td',null,o.reason),el('td',null,o.who)));});b.appendChild(t2);}
 else b.appendChild(el('p',null,'Нет.'));
 if(D.ov_ignored.length){b.appendChild(el('h3',null,'Правки, которые не применены'));D.ov_ignored.forEach(function(o){b.appendChild(el('div',null,o.item+': '+o.why));});}
})();
if(SOLS.length>12)document.body.classList.add('many');
(function(){var names={'Карта':'Итог','Сводная':'Разделы','Профиль':'Профиль','Параметры, которые':'Не различили','Параметры':'Параметры','Согласие':'Согласие','Все':'Параметры','Только':'Только у одного','Нет':'Нет ни у кого','Карточка':'Решение','Попарное':'Пары','Метод':'Метод'};
 var nav=document.getElementById('nav');nav.appendChild(el('a',{href:'#top'},'Выводы'));
 [].slice.call(document.querySelectorAll('section.blk')).forEach(function(s,i){s.id='b'+i;var h=s.querySelector('h2');if(!h)return;var w=h.textContent.split(' ')[0].replace(/[,.:;]/g,'');nav.appendChild(el('a',{href:'#b'+i},/^Параметры, которые/.test(h.textContent)?'Не различили':(names[w]||w)));});
})();
})();
</script></body></html>
'''


def cmd_report(args):
    rubric = Rubric()
    state = load_state()
    guard_run(rubric, state)
    if args:
        raise Fail('У команды report нет параметров.')
    R = compute(rubric, state)
    data = build_report_data(rubric, state, R)
    html = HTML_HEAD + embed_json(data) + HTML_TAIL
    write_atomic(out_path('report.html'), html)
    write_atomic(out_path('RESULT.md'), result_md(rubric, state, R))
    say('Отчёт собран: ' + out_path('report.html'))
    say('Числа: ' + out_path('RESULT.md'))
    for s in state['solutions']:
        c = R['counts'][s['name']]
        say('  %s (%s): принято %d, не засчитано %d, неприменимо %d, не оценено %d, правок %d' % (
            s['name'], s['letter'], c['accepted'], c['rejected'], c['na'], c['not_rated'], c['override']))
    if R['ov_applied']:
        say('Правки человека (overrides.json):')
        for o in R['ov_applied']:
            say('  %s %s -> %s (%s, %s)' % (o['solution'], o['id'], o['score'], o['reason'], o['who']))
    sv = R['sverka']
    if not sv['not_needed']:
        say('Сверено разделов: %d из %d; баллов сдвинуто сверкой: %d из %d (средний сдвиг %.2f).' % (
            len(sv['done']), len(rubric.sections), sv['shifted'], sv['compared'], sv['mean_shift']))
        if sv.get('partial'):
            say('Частично сверены (приняты не все части): %s.' % ', '.join(sv['partial']))
    for o in R['ov_ignored']:
        say('Правка не применена: %s — %s' % (o['item'], o['why']))
    return 0



# ---------------------------------------------------------------- sheet: выборка для человека

SHEET_ASK = 'цитата подтверждает балл:'


def scrub_names(text, names):
    t = str(text)
    for nm in sorted(set(names), key=lambda x: -len(x)):
        if nm:
            t = re.sub(r'(?<!\w)' + re.escape(nm) + r'(?!\w)', 'решение', t, flags=re.I)
    return t


def parse_marks(path):
    ans = {}
    if not os.path.isfile(path):
        return ans
    cur = None
    with open(path, 'rb') as f:
        text = decode_bytes(f.read())
    for line in text.split('\n'):
        m = re.match(r'^\[(S\d+)\]', line)
        if m:
            cur = m.group(1)
        elif cur and line.strip().lower().startswith(SHEET_ASK):
            ans[cur] = line.split(':', 1)[1].strip()
            cur = None
    return ans


def render_sheet(rubric, names, recs, ans):
    L = ['# Выборка для человека. Под каждой записью после «%s» напишите: да, нет или ?' % SHEET_ASK,
         '# Имён решений в файле нет. Строки с # скрипт не читает.', '']
    for r in recs:
        p = rubric.param_by_id[r['param']]
        b = band_of_score(rubric, r['score'])
        lvl = (p.get('levels') or rubric.scales[p['scale']]['levels'])[b]
        L.append('[%s] Параметр: %s %s. Что смотреть: %s' % (r['id'], r['param'], cell_text(p['title']), cell_text(p.get('look', '')) or '—'))
        L.append('Балл оценщика: %d (полоса %s: %s)' % (r['score'], rubric.band_names[b], cell_text(lvl)))
        L.append('Цитата (%s:%d): %s' % (scrub_names(r['file'], names), r['line'], scrub_names(r['quote'], names)))
        L.append('%s %s' % (SHEET_ASK, ans.get(r['id'], '')))
        L.append('')
    return '\n'.join(L) + '\n'


def cmd_sheet(args):
    rubric = Rubric()
    state = load_state()
    guard_run(rubric, state)
    pos, opts = parse_args(args, {'--n': 'one'})
    if pos:
        raise Fail('У команды sheet один параметр: --n ЧИСЛО (по умолчанию 20).')
    try:
        n_want = int(opts.get('--n', '20'))
        if n_want < 1:
            raise ValueError
    except ValueError:
        raise Fail('--n должно быть целым числом не меньше 1.')
    names = [x['name'] for x in state['solutions']]
    R = compute(rubric, state)
    seed = hashlib.sha256('|'.join(sorted(names)).encode('utf-8')).hexdigest()
    cand = []
    for n in names:
        for sec in rubric.sections:
            for p in sec['params']:
                if p['scale'] not in ('В', 'Г') or p.get('reference') or 'passport' in p:
                    continue
                c = R['cells'][n][p['id']]
                if c['st'] == 'ok' and isinstance(c['raw1'], int) and c['raw1'] >= 4 and c['ev'] and not c['nrule']:
                    e = c['ev'][0]
                    key = hashlib.sha256(('%s|%s|%s' % (seed, n, p['id'])).encode('utf-8')).hexdigest()
                    cand.append({'key': key, 'solution': n, 'section': sec['id'], 'param': p['id'], 'score': c['raw1'],
                                 'file': e['file'], 'line': e['line'], 'quote': e['quote']})
    cand.sort(key=lambda x: x['key'])
    jp = out_path('sheet.json')
    recs = []
    if os.path.isfile(jp):
        try:
            recs = read_json_file(jp)
        except ValueError:
            recs = []
    per = {}
    have = set()
    for r in recs:
        per[(r['solution'], r['section'])] = per.get((r['solution'], r['section']), 0) + 1
        have.add((r['solution'], r['param']))
    for c in cand:
        if len(recs) >= n_want:
            break
        k = (c['solution'], c['section'])
        if (c['solution'], c['param']) in have or per.get(k, 0) >= 2:
            continue
        per[k] = per.get(k, 0) + 1
        recs.append({'id': 'S%02d' % (len(recs) + 1), 'solution': c['solution'], 'section': c['section'], 'param': c['param'],
                     'score': c['score'], 'file': c['file'], 'line': c['line'], 'quote': c['quote']})
    if not recs:
        raise Fail('Нет подходящих записей: нужны принятые оценки шкал В и Г с баллом 4 и выше и цитатой.')
    ans = parse_marks(out_path('marks.txt'))
    write_json(jp, recs)
    write_atomic(out_path('marks.txt'), render_sheet(rubric, names, recs, ans))
    say('Выборка: %d записей (проставленных отметок: %d). Файл для человека: %s' % (
        len(recs), sum(1 for v in ans.values() if v), out_path('marks.txt')))
    if len(recs) < n_want:
        say('Подходящих записей меньше, чем запрошено (%d).' % n_want)
    say('Привязка номеров к записям: %s (в файле для человека имён решений нет).' % jp)
    return 0


def human_stats():
    jp = out_path('sheet.json')
    mp = out_path('marks.txt')
    if not (os.path.isfile(jp) and os.path.isfile(mp)):
        return None
    ans = parse_marks(mp)
    vals = [v.strip().lower() for v in ans.values()]
    yes = sum(1 for v in vals if v == 'да')
    no = sum(1 for v in vals if v == 'нет')
    return {'checked': yes + no, 'agree': yes, 'unsure': sum(1 for v in vals if v == '?'),
            'share': (yes / (yes + no)) if (yes + no) else None}


def human_line(h):
    if h and h['checked']:
        return 'Человек проверил %d оценок, согласен с %d (%s %%).' % (h['checked'], h['agree'], pct_str(h['share'] * 100))
    return ('Человек оценки не проверял: балл держится на том, что цитата есть в файле, а не на том, что она подтверждает балл.')


# ---------------------------------------------------------------- keep и merge (прогоны на разных моделях)

LABEL_RE = re.compile(r'^[A-Za-z0-9_.\-]{1,40}$')


def run_unfinished(rubric, state):
    """(чтений не сделано, сверок не сделано) по прогону в текущем корне out."""
    names = [x['name'] for x in state['solutions']]
    marks = {}
    reads = 0
    svs = 0
    for sec in rubric.sections:
        for n in names:
            m, runs = read_mark(sec['id'], n, 1)
            if not (m == 'ок' or (m.startswith('!') and runs >= 3)):
                reads += 1
        m, runs = sverka_mark(state, sec['id'])
        if not (m in ('ок', 'не нужна') or (m.startswith('!') and runs >= 3)):
            svs += 1
    return reads, svs


def cmd_keep(args):
    rubric = Rubric()
    if len(args) != 1:
        raise Fail('Нужно: keep МЕТКА. Например: keep a')
    label = args[0]
    if not LABEL_RE.match(label) or set(label) <= {'.'}:
        raise Fail('Метка «%s» не подходит: буквы, цифры, «-», «_», «.», от 1 до 40 знаков.' % label)
    src = os.path.join(HERE, 'out')
    dst = os.path.join(HERE, 'out-' + label)
    if not os.path.isdir(src):
        raise Fail('Папки out нет рядом со скриптом: откладывать нечего.')
    if not os.path.isfile(os.path.join(src, 'state.json')):
        raise Fail('В папке out нет state.json: это не прогон, откладывать нечего.')
    if os.path.exists(dst):
        raise Fail('Папка out-%s уже существует. Выберите другую метку: прежние прогоны не перезаписываются.' % label)
    with use_out(src):
        state = load_state()
        reads, svs = run_unfinished(rubric, state)
    if reads or svs:
        say('Предупреждение: в прогоне есть несделанные задания: чтений %d, сверок разделов %d. Прогон всё равно откладывается.' % (reads, svs))
    os.rename(src, dst)
    say('Прогон отложен в out-%s. Следующий прогон начнётся с чистого листа: тот же текст запуска, другая модель.' % label)
    return 0


def find_runs(args):
    runs = []
    if args:
        for a in args:
            if not a or a in ('.', '..') or '/' in a or '\\' in a or ':' in a or os.path.isabs(a):
                raise Fail('Папка «%s» задана не по правилам: нужно имя папки рядом со скриптом (например out-a), без путей.' % a)
            p = os.path.join(HERE, a)
            if not os.path.isdir(p):
                raise Fail('Папки «%s» нет рядом со скриптом.' % a)
            if not os.path.isfile(os.path.join(p, 'state.json')):
                raise Fail('В папке «%s» нет state.json: это не прогон.' % a)
            if a not in runs:
                runs.append(a)
    else:
        for a in sorted(os.listdir(HERE)):
            p = os.path.join(HERE, a)
            if a.startswith('out-') and os.path.isdir(p) and os.path.isfile(os.path.join(p, 'state.json')):
                runs.append(a)
        if os.path.isfile(os.path.join(HERE, 'out', 'state.json')):
            runs.append('out')
    if len(runs) < 2:
        raise Fail('Для сведения нужно не меньше двух прогонов, найдено: %d (%s). Отложите прогон командой keep МЕТКА '
                   'или назовите папки: merge out-a out-b' % (len(runs), ', '.join(runs) or 'нет'))
    res = []
    for a in runs:
        label = 'текущий' if a == 'out' else (a[4:] if a.startswith('out-') else a)
        res.append((a, label, os.path.join(HERE, a)))
    labs = [x[1] for x in res]
    if len(set(labs)) != len(labs):
        raise Fail('Метки прогонов повторяются: %s.' % ', '.join(labs))
    return res


def median_of(xs):
    xs = sorted(xs)
    n = len(xs)
    v = xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0
    return int(v) if float(v).is_integer() else v


def merge_cell(rubric, p, per, warnings, name):
    pid = p['id']
    c = {'st': 'nr', 'score': None, 'ev': [], 'note': '', 'se': [], 'val': None, 'rs': '', 's2': None, 'raw1': None,
         'ov': None, 'ar': None, 'svrej': '', 'ref': bool(p.get('reference')), 'ps': 'passport' in p,
         'mm': [], 'sp': None, 'bands': 0, 'nrule': ''}
    notes = []
    for label, x in per:
        for e in x.get('ev', []):
            d = dict(e)
            d['m'] = label
            c['ev'].append(d)
        for q in x.get('se', []):
            c['se'].append('%s: %s' % (label, q))
        if x['st'] in ('ok', 'ov', 'ps') and x.get('note'):
            notes.append('%s: %s' % (label, x['note']))
    c['note'] = ' | '.join(notes)
    if c['ref']:
        vals = [(label, x['val']) for label, x in per if x['st'] == 'ok' and x.get('val') is not None]
        for label, x in per:
            c['mm'].append({'label': label, 'score': None, 'st': 'ok' if x['st'] == 'ok' else x['st']})
        if vals:
            c['st'] = 'ok'
            c['val'] = ' | '.join('%s: %s' % v for v in vals)
        return c
    scores = []
    nas = 0
    for label, x in per:
        if x['st'] in ('ok', 'ov', 'ps') and isinstance(x['score'], int) and not isinstance(x['score'], bool):
            scores.append(x['score'])
            c['mm'].append({'label': label, 'score': x['score'], 'st': 'ok'})
        elif x['st'] == 'na':
            nas += 1
            c['mm'].append({'label': label, 'score': None, 'st': 'na'})
        elif x['st'] == 'rej':
            c['mm'].append({'label': label, 'score': None, 'st': 'rej'})
        else:
            c['mm'].append({'label': label, 'score': None, 'st': 'nr'})
    if scores:
        c['st'] = 'ps' if c['ps'] else 'ok'
        c['score'] = median_of(scores)
        if len(scores) >= 2:
            c['sp'] = max(scores) - min(scores)
        c['bands'] = len({band_of_score(rubric, v) for v in scores})
        if c['ps'] and c['sp']:
            warnings.append('Паспортный параметр %s у решения «%s» различается между прогонами (%s); взята медиана.' % (
                pid, name, ', '.join(str(v) for v in scores)))
    elif per and nas == len(per):
        c['st'] = 'na'
        c['score'] = 'na'
        c['nrule'] = next((x.get('nrule', '') for _, x in per if x.get('nrule')), '')
    return c


def sign_of(a, b):
    return 0 if abs(a - b) < 1e-9 else (1 if a > b else -1)


def merge_runs(rubric, runs):
    """Считает сведение; возвращает (state для отчёта, результат aggregate, доп. данные, предупреждения)."""
    warnings = []
    data = []
    for dirname, label, path in runs:
        with use_out(path):
            st = load_state()
        data.append({'dir': dirname, 'label': label, 'state': st, 'R': None, 'sha': st.get('rubric_sha256')})
    shas = {d['label']: d['sha'] for d in data}
    if len(set(shas.values())) > 1:
        raise Fail('Хеш рубрики разный в прогонах, сводить нельзя: %s.' % '; '.join(
            '%s — %s' % (k, str(v)[:12]) for k, v in shas.items()))
    if data[0]['sha'] != rubric.sha:
        raise Fail('Прогоны сделаны по другой рубрике (хеш %s), чем лежащая рядом rubric.json (%s): сводить нельзя. '
                   'Старые прогоны можно только откладывать (keep) и держать отдельно.' % (str(data[0]['sha'])[:12], rubric.sha[:12]))
    for d in data:
        with use_out(os.path.join(HERE, d['dir'])):
            d['R'] = compute(rubric, d['state'])
    labels = [d['label'] for d in data]
    count = {}
    order = []
    for d in data:
        for s in d['state']['solutions']:
            count[s['name']] = count.get(s['name'], 0) + 1
            if s['name'] not in order:
                order.append(s['name'])
    incl = [n for n in order if count[n] >= 2]
    excl = [n for n in order if count[n] < 2]
    if excl:
        warnings.append('Решения только из одного прогона в сведение не входят: %s.' % ', '.join('«%s»' % n for n in excl))
    if not incl:
        raise Fail('Нет решений, которые есть не меньше чем в двух прогонах.')
    first = data[0]['state']
    mstate = {'window_tokens': first['window_tokens'], 'bytes_per_token': first.get('bytes_per_token', BYTES_PER_TOKEN),
              'rubric_sha256': data[0]['sha'], 'bench_rel': first.get('bench_rel', 'bench-static/bench.py'),
              'solutions': [{'name': n, 'path': '', 'letter': SOL_LETTERS[i]} for i, n in enumerate(incl)]}
    cells = {n: {} for n in incl}
    rated = {n: {} for n in incl}
    passports = {}
    for n in incl:
        passports[n] = None
        for d in data:
            if d['R']['passports'].get(n):
                passports[n] = d['R']['passports'][n]
                break
        for sec in rubric.sections:
            rated[n][sec['id']] = any(d['R']['rated'].get(n, {}).get(sec['id']) for d in data)
            for p in sec['params']:
                per = [(d['label'], d['R']['cells'][n][p['id']]) for d in data
                       if n in d['R']['cells'] and p['id'] in d['R']['cells'][n]]
                cells[n][p['id']] = merge_cell(rubric, p, per, warnings, n)
    compare = {}
    for d in data:
        for pid, t in d['R']['compare'].items():
            if pid not in compare:
                compare[pid] = '%s: %s' % (d['label'], t)
    ov_applied = []
    for d in data:
        for o in d['R']['ov_applied']:
            if o['solution'] in incl:
                o2 = dict(o)
                o2['reason'] = '[%s] %s' % (d['label'], o['reason'])
                ov_applied.append(o2)
    allobs = {n: [] for n in incl}
    for d in data:
        for n in incl:
            if n in d['R']['cards']:
                for o in d['R']['cards'][n]['obs']:
                    o2 = dict(o)
                    o2['text'] = '[%s] %s' % (d['label'], o['text'])
                    allobs[n].append(o2)
    svx = {'done': [], 'partial': [], 'parts': {}, 'stale': [], 'none': [], 'not_needed': True, 'compared': 0,
           'shifts': [], 'by_solution': {n: {'up': 0, 'down': 0, 'compared': 0} for n in incl}, 'doubt': {},
           'rejected': []}
    M = aggregate(rubric, mstate, cells, rated, passports, compare, ov_applied, [], svx, allobs=allobs)
    base = M['base_profile']
    # согласие по парам (решение, параметр)
    multi = same = band1 = 0
    spread_sum = 0.0
    by_sec = {sec['id']: {'multi': 0, 'same': 0, 'band1': 0, 'spread': 0.0} for sec in rubric.sections}
    pairs_dis = []
    for sec in rubric.sections:
        for p in sec['params']:
            if 'passport' in p or p.get('reference'):
                continue
            for n in incl:
                c = cells[n][p['id']]
                if c['sp'] is None:
                    continue
                multi += 1
                spread_sum += c['sp']
                b = by_sec[sec['id']]
                b['multi'] += 1
                b['spread'] += c['sp']
                if c['sp'] <= 1:
                    same += 1
                    b['same'] += 1
                if c['bands'] == 1:
                    band1 += 1
                    b['band1'] += 1
                pairs_dis.append({'solution': n, 'id': p['id'], 'spread': c['sp'],
                                  'scores': {m['label']: m['score'] for m in c['mm'] if m['score'] is not None}})
    pairs_dis.sort(key=lambda x: (-x['spread'], x['id'], x['solution']))
    agree = {'multi': multi, 'same_share': (same / multi) if multi else None,
             'band_share': (band1 / multi) if multi else None,
             'mean_spread': (spread_sum / multi) if multi else None,
             'by_section': {k: {'multi': v['multi'],
                                'same_share': (v['same'] / v['multi']) if v['multi'] else None,
                                'band_share': (v['band1'] / v['multi']) if v['multi'] else None,
                                'mean_spread': (v['spread'] / v['multi']) if v['multi'] else None}
                            for k, v in by_sec.items()}}
    # по моделям
    per_model = []
    place_by_model = {n: {} for n in incl}
    prof_by_model = {}
    for d in data:
        acc = rej = na = 0
        tot = 0
        cnt = 0
        for n in incl:
            if n not in d['R']['cells']:
                continue
            for sec in rubric.sections:
                for p in sec['params']:
                    if 'passport' in p or p.get('reference'):
                        continue
                    x = d['R']['cells'][n][p['id']]
                    if x['st'] in ('ok', 'ov'):
                        acc += 1
                        if isinstance(x['score'], int):
                            tot += x['score']
                            cnt += 1
                    elif x['st'] == 'rej':
                        rej += 1
                    elif x['st'] == 'na':
                        na += 1
        per_model.append({'label': d['label'], 'accepted': acc, 'rejected': rej, 'na': na,
                          'mean': (tot / cnt) if cnt else None, 'scored': cnt})
        ps = {n: d['R']['prof_score'][n].get(base) for n in incl if n in d['R']['prof_score']}
        prof_by_model[d['label']] = ps
        have = {n: v for n, v in ps.items() if v is not None}
        for n, v in have.items():
            place_by_model[n][d['label']] = 1 + sum(1 for v2 in have.values() if v2 > v + 1e-9)
    # пары моделей: одинаково ли упорядочили решения
    pair_agree = []
    for i in range(len(data)):
        for j in range(i + 1, len(data)):
            a, b = data[i]['label'], data[j]['label']
            tot = same_o = 0
            for x in range(len(incl)):
                for y in range(x + 1, len(incl)):
                    n1, n2 = incl[x], incl[y]
                    pa1, pa2 = prof_by_model[a].get(n1), prof_by_model[a].get(n2)
                    pb1, pb2 = prof_by_model[b].get(n1), prof_by_model[b].get(n2)
                    if None in (pa1, pa2, pb1, pb2):
                        continue
                    tot += 1
                    if sign_of(pa1, pa2) == sign_of(pb1, pb2):
                        same_o += 1
            pair_agree.append({'a': a, 'b': b, 'pairs': tot, 'share': (same_o / tot) if tot else None})
    swaps = []
    for x in range(len(incl)):
        for y in range(x + 1, len(incl)):
            n1, n2 = incl[x], incl[y]
            orders = {}
            for lab in labels:
                v1, v2 = prof_by_model[lab].get(n1), prof_by_model[lab].get(n2)
                if v1 is None or v2 is None:
                    continue
                orders[lab] = sign_of(v1, v2)
            pos = sum(1 for v in orders.values() if v > 0)
            neg = sum(1 for v in orders.values() if v < 0)
            if pos >= 1 and neg >= 1:
                swaps.append({'a': n1, 'b': n2, 'orders': orders, 'models_pos': pos, 'models_neg': neg})
    swaps.sort(key=lambda z: (-min(z['models_pos'], z['models_neg']), z['a'], z['b']))
    extra = {'labels': labels, 'excluded': excl, 'agree': agree, 'per_model': per_model, 'place_by_model': place_by_model,
             'pair_agree': pair_agree, 'swaps': swaps[:60], 'swaps_total': len(swaps), 'disagree': pairs_dis[:60],
             'base_profile': base, 'prof_by_model': prof_by_model, 'multi': multi}
    return mstate, M, extra, warnings


def merged_path(*parts):
    return os.path.join(HERE, 'merged', *parts)


def merge_result_md(rubric, mstate, M, extra):
    sols = mstate['solutions']
    n_m = len(extra['labels'])
    mlab = {lab: 'М%d' % (i + 1) for i, lab in enumerate(extra['labels'])}
    L = []
    L.append('# Сведение прогонов на разных моделях')
    L.append('')
    L.append('Хеш рубрики (sha256): %s' % rubric.sha)
    L.append('Моделей (прогонов): %d, решений в сведении: %d. Сводный балл — медиана баллов моделей.' % (n_m, len(sols)))
    L.append('Баллы — проценты от максимума; «—» означает, что раздел не оценён.')
    L.append('')
    ids = [s['id'] for s in rubric.sections]
    L.append('## Сводные баллы по разделам')
    L.append('')
    L.append('| Решение | ' + ' | '.join('р.' + i for i in ids) + ' |')
    L.append('|' + '---|' * (len(ids) + 1))
    for s in sols:
        L.append('| %s | ' % s['letter'] + ' | '.join(pct_str(M['sec_score'][s['name']][i]) for i in ids) + ' |')
    L.append('')
    L.append('## Оси (сводные)')
    L.append('')
    axn = list(rubric.axes.keys())
    L.append('| Решение | ' + ' | '.join(axn) + ' |')
    L.append('|' + '---|' * (len(axn) + 1))
    for s in sols:
        L.append('| %s | ' % s['letter'] + ' | '.join(pct_str(M['axes'][s['name']][a]) for a in axn) + ' |')
    L.append('')
    L.append('## Места в профилях (сводные)')
    L.append('')
    L.append('| Решение | ' + ' | '.join(M['prof_names']) + ' |')
    L.append('|' + '---|' * (len(M['prof_names']) + 1))
    for s in sols:
        cx = []
        for pn in M['prof_names']:
            pl = M['places'][s['name']][pn]
            cx.append('—' if pl is None else '%d (%s)' % (pl, pct_str(M['prof_score'][s['name']][pn])))
        L.append('| %s | ' % s['letter'] + ' | '.join(cx) + ' |')
    L.append('')
    L.append('## Места в профиле «%s» по каждой модели' % extra['base_profile'])
    L.append('')
    L.append('| Решение | ' + ' | '.join(mlab[l] for l in extra['labels']) + ' | сводное |')
    L.append('|' + '---|' * (n_m + 2))
    for s in sols:
        n = s['name']
        L.append('| %s | ' % s['letter'] + ' | '.join(str(extra['place_by_model'][n].get(l, '—')) for l in extra['labels'])
                 + ' | %s |' % ('—' if M['places'][n][extra['base_profile']] is None else M['places'][n][extra['base_profile']]))
    L.append('')
    ag = extra['agree']
    L.append('## Согласие моделей')
    L.append('')
    if ag['multi']:
        L.append('Пар (решение, параметр) с баллами от двух и более моделей: %d.' % ag['multi'])
        L.append('Размах не больше 1: %s %%. Все модели в одной полосе: %s %%. Средний размах: %.2f.' % (
            pct_str(ag['same_share'] * 100), pct_str(ag['band_share'] * 100), ag['mean_spread']))
        L.append('')
        L.append('| Раздел | пар | размах не больше 1, % | в одной полосе, % | средний размах |')
        L.append('|---|---|---|---|---|')
        for i in ids:
            b = ag['by_section'][i]
            if b['multi']:
                L.append('| %s | %d | %s | %s | %.2f |' % (i, b['multi'], pct_str(b['same_share'] * 100),
                                                            pct_str(b['band_share'] * 100), b['mean_spread']))
    else:
        L.append('Пар с баллами от двух и более моделей нет.')
    L.append('')
    L.append('## Счётчики по моделям (строгость оценщика — средний балл)')
    L.append('')
    L.append('| Модель | принято | не засчитано | неприменимо | средний балл |')
    L.append('|---|---|---|---|---|')
    for x in extra['per_model']:
        L.append('| %s | %d | %d | %d | %s |' % (mlab[x['label']], x['accepted'], x['rejected'], x['na'],
                                               '—' if x['mean'] is None else '%.2f' % x['mean']))
    L.append('')
    L.append('## Пары моделей, одинаково упорядочившие решения (профиль «%s»)' % extra['base_profile'])
    L.append('')
    for pa in extra['pair_agree']:
        L.append('- %s и %s: %s' % (mlab[pa['a']], mlab[pa['b']], '—' if pa['share'] is None else '%s %% пар (из %d)' % (
            pct_str(pa['share'] * 100), pa['pairs'])))
    L.append('')
    L.append('Пар решений, порядок которых различается у моделей: %d.' % extra['swaps_total'])
    L.append('')
    return '\n'.join(L) + '\n'


def cmd_merge(args):
    rubric = Rubric()
    runs = find_runs(args)
    mstate, M, extra, warnings = merge_runs(rubric, runs)
    data = build_report_data(rubric, mstate, M)
    cmp_names = [r[1] for r in runs]
    data['merge'] = {
        'n': len(runs), 'labels': cmp_names, 'multi': extra['multi'],
        'same_share': extra['agree']['same_share'] or 0.0, 'band_share': extra['agree']['band_share'] or 0.0,
        'mean_spread': extra['agree']['mean_spread'] or 0.0,
        'per_model': extra['per_model'], 'place_by_model': extra['place_by_model'], 'base_profile': extra['base_profile'],
        'pair_agree': extra['pair_agree'], 'swaps': extra['swaps'], 'swaps_total': extra['swaps_total'],
        'disagree': extra['disagree'], 'excluded': extra['excluded'], 'warnings': warnings}
    html = HTML_HEAD + embed_json(data) + HTML_TAIL
    write_atomic(merged_path('report.html'), html)
    write_atomic(merged_path('RESULT.md'), merge_result_md(rubric, mstate, M, extra))
    mj = {'rubric_sha256': rubric.sha, 'runs': [{'dir': r[0], 'label': r[1]} for r in runs],
          'solutions': [{'name': s['name'], 'letter': s['letter']} for s in mstate['solutions']],
          'excluded': extra['excluded'], 'warnings': warnings,
          'sec_score': M['sec_score'], 'axes': M['axes'], 'prof_score': M['prof_score'], 'places': M['places'],
          'pair_changes': M['pair_changes'], 'agree': extra['agree'], 'per_model': extra['per_model'],
          'place_by_model': extra['place_by_model'], 'prof_by_model': extra['prof_by_model'],
          'pair_agree': extra['pair_agree'], 'swaps': extra['swaps'], 'swaps_total': extra['swaps_total'],
          'disagree': extra['disagree'],
          'cells': {n: {pid: {'st': c['st'], 'score': c['score'], 'sp': c['sp'], 'bands': c['bands'], 'mm': c['mm']}
                        for pid, c in cs.items()} for n, cs in M['cells'].items()}}
    write_json(merged_path('merge.json'), mj)
    say('Сведено прогонов: %d (%s); решений в сведении: %d.' % (len(runs), ', '.join(cmp_names), len(mstate['solutions'])))
    for w in warnings:
        say('Предупреждение: ' + w)
    ag = extra['agree']
    if ag['multi']:
        say('Согласие моделей: пар с баллами от двух и более моделей %d; размах не больше 1 — %s %%; в одной полосе — %s %%.' % (
            ag['multi'], pct_str(ag['same_share'] * 100), pct_str(ag['band_share'] * 100)))
    say('Отчёт: ' + merged_path('report.html'))
    say('Числа: ' + merged_path('RESULT.md'))
    say('Все сведённые числа: ' + merged_path('merge.json'))
    return 0


HELP = '''Статический бенчмарк решений. Запуск: python bench-static/bench.py <команда>

  init --solution ИМЯ=ПУТЬ [--solution ...] [--window-tokens N]
        строит паспорта и задания чтения (раздел × решение); задания сверки появляются, когда чтение раздела принято у всех
  check РАЗДЕЛ ИМЯ [--pass 2]
        проверяет ответ чтения одного решения, сверяя цитаты с файлами решения
  check РАЗДЕЛ сверка   (или сверка-N, если сверка раздела разделена на части)
        проверяет ответ обезличенной сверки раздела или её части
  status [--for имя[,имя...]]
        показывает, что выполнено и что делать дальше; с --for — только чтение названных решений
  report
        собирает out/report.html и out/RESULT.md
  sheet [--n 20]
        пишет out/marks.txt: выборка пар «балл — цитата» для проверки человеком
  keep МЕТКА
        откладывает законченный прогон: переименовывает out в out-МЕТКА
  merge [ПАПКА ...]
        сводит прогоны на разных моделях (без аргументов — все out-* и out) в папку merged/
Пишет только в папку out/ рядом со скриптом.'''


def main(argv):
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except (AttributeError, ValueError):
        pass
    if not argv or argv[0] in ('help', '-h', '--help'):
        say(HELP)
        return 0 if argv else 2
    cmd, rest = argv[0], argv[1:]
    table = {'init': cmd_init, 'check': cmd_check, 'status': cmd_status, 'report': cmd_report,
             'keep': cmd_keep, 'merge': cmd_merge, 'sheet': cmd_sheet}
    if cmd not in table:
        say('Неизвестная команда «%s». Доступны: init, check, status, report, keep, merge, sheet.' % cmd)
        return 2
    try:
        return table[cmd](rest)
    except Fail as e:
        say('Ошибка: ' + e.msg)
        return e.code


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
