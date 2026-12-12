# -*- coding: utf-8 -*-
"""Динамический бенчмарк решений: фиксация прогонов, задания модели-судье, проверка ответов, показатели, отчёт.

Только стандартная библиотека. Запуск всегда: python bench-dynamic/bench.py <команда>
Пишет только в папку out/ рядом с этим файлом. Проект только читает.
Единственное исключение — флаг `after --move-new`: он ПЕРЕНОСИТ в out/ новые файлы прогона из проекта
(файлы, существовавшие до прогона, не трогаются никогда); обратно их возвращает команда `restore`.
"""
import argparse
import bisect
import csv
import datetime
import hashlib
import io
import json
import os
import random
import re
import shutil
import statistics
import sys
import time
import xml.etree.ElementTree as ET

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'out')
SELF_PATH = os.path.abspath(__file__)

LETTERS = list('АБВГДЕЖЗИКЛМНОПРСТУФХЦЧШЭЮЯ')
SKIP_DIRS = {'.git', 'node_modules', '.venv', 'venv', '__pycache__', 'target', 'build', '.gradle', '.idea',
             'bench-static', 'bench-dynamic'}
TYPES = ['позитивный', 'негативный', 'граница', 'состояние', 'права', 'сочетание', 'сценарий', 'иное']
KINDS = ['противоречие', 'пробел', 'расплывчато', 'непроверяемо', 'расхождение с кодом', 'иное']
CODE_EXT = {'.py', '.java', '.kt', '.kts', '.js', '.jsx', '.ts', '.tsx', '.mjs', '.cs', '.go', '.rb', '.php',
            '.feature', '.groovy', '.scala', '.c', '.cpp', '.h', '.rs', '.sql', '.sh', '.ps1'}
CARD_FIELDS = [('confirm', 'подтверждений'), ('questions', 'вопросов решения'),
               ('nodata', 'из них ответ «данных нет»'), ('manual', 'ручных вмешательств'),
               ('restarts', 'остановок и перезапусков'), ('self', 'завершилось само (да/нет)'),
               ('notes', 'заметки')]
MAP_BATCH = 25
POOL_LIMIT = 60
ISSUE_BATCH = 60
MAX_ERRS = 40

# ----------------------------------------------------------------------------------------------- общие утилиты


def die(msg, code=1):
    print(msg)
    sys.exit(code)


def now_iso():
    return datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def ws(s):
    return ' '.join(str(s).split())


def write_text(path, text):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = path + '.tmp~'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    os.replace(tmp, path)


def write_json(path, obj):
    write_text(path, json.dumps(obj, ensure_ascii=False, indent=1) + '\n')


def write_bytes_copy(src, dst):
    d = os.path.dirname(dst)
    os.makedirs(d, exist_ok=True)
    tmp = dst + '.tmp~'
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)


def read_json(path, default=None):
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            return json.load(f)
    except Exception:
        return default


def read_text(path):
    with open(path, 'rb') as f:
        raw = f.read()
    try:
        return raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        return raw.decode('cp1251', errors='replace')


def rel_of(full, root):
    return os.path.relpath(full, root).replace(os.sep, '/')


def p(*parts):
    return os.path.join(OUT, *parts)


LOOK = str.maketrans({'А': 'A', 'В': 'B', 'Е': 'E', 'К': 'K', 'М': 'M', 'Н': 'H', 'О': 'O', 'Р': 'P', 'С': 'C',
                      'Т': 'T', 'Х': 'X', 'а': 'A', 'в': 'B', 'е': 'E', 'к': 'K', 'м': 'M', 'н': 'H', 'о': 'O',
                      'р': 'P', 'с': 'C', 'т': 'T', 'х': 'X'})


def canon(s):
    """Каноническая форма номера: без пробелов, одинаковые тире, русские буквы-двойники -> латинские, регистр."""
    s = re.sub(r'[\s\u200b\ufeff]+', '', str(s))
    s = re.sub(r'[\u2010-\u2015\u2212]', '-', s)
    return s.translate(LOOK).upper()


def canon_type(s, allowed):
    t = ws(s).casefold()
    for a in allowed:
        if a.casefold() == t:
            return a
    return None


def med(vals):
    v = [x for x in vals if x is not None]
    return statistics.median(v) if v else None


# ----------------------------------------------------------------------------------------------- состояние


def load_state():
    st = read_json(p('state.json'))
    if not st:
        die('Нет out/state.json. Сначала выполните: python bench-dynamic/bench.py init --project ПУТЬ --doc ПУТЬ --solution ИМЯ')
    migrate_old_maps()
    return st


def migrate_old_maps():
    """Ответы старого вида map-<буква>-<n>-<bb> больше не используются: перемещаем в out/judge/old/."""
    moved = 0
    stamp = time.strftime('%Y%m%d-%H%M%S') + '-oldmap'
    for sub in (('judge', 'accepted'), ('judge',), ('tasks',)):
        d = p(*sub)
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            full = os.path.join(d, f)
            if os.path.isfile(full) and re.match(r'^map-(?!\d)', f):
                dst_dir = p('judge', 'old', stamp, *sub)
                os.makedirs(dst_dir, exist_ok=True)
                os.replace(full, os.path.join(dst_dir, f))
                moved += 1
    if moved:
        print('Файлы заданий старого вида map-<буква>-<n>-<bb> (%d шт.) перенесены в out/judge/old/%s: теперь разбор общий, map-<bb>.' % (moved, stamp))


def save_state(st):
    write_json(p('state.json'), st)


def sol_by_name(st, name):
    for s in st['solutions']:
        if s['name'] == name:
            return s
    low = [s for s in st['solutions'] if s['name'].casefold() == name.casefold()]
    if low:
        return low[0]
    names = ', '.join(s['name'] for s in st['solutions'])
    die('Решения «%s» нет в списке. Известные решения: %s. Добавить: init --solution ИМЯ' % (name, names))


def sol_by_letter(st, letter):
    for s in st['solutions']:
        if canon(s['letter']) == canon(letter):
            return s
    return None


def run_dirs(st, sol):
    base = p('runs', sol['name'])
    out = []
    if os.path.isdir(base):
        for d in os.listdir(base):
            if d.isdigit() and os.path.isdir(os.path.join(base, d)):
                out.append(int(d))
    return sorted(out)


def run_path(sol, n, *parts):
    return p('runs', sol['name'], str(n), *parts)


def run_closed(sol, n):
    return os.path.isfile(run_path(sol, n, 'diff.json'))


def closed_runs(st):
    res = []
    for sol in st['solutions']:
        for n in run_dirs(st, sol):
            if run_closed(sol, n):
                res.append({'sol': sol, 'n': n, 'letter': sol['letter'], 'id': '%s-%d' % (sol['letter'], n),
                            'prefix': '%s%d' % (sol['letter'], n)})
    return res


def open_runs(st):
    res = []
    for sol in st['solutions']:
        for n in run_dirs(st, sol):
            if os.path.isfile(run_path(sol, n, 'before.json')) and not run_closed(sol, n):
                res.append((sol, n))
    return res


# ----------------------------------------------------------------------------------------------- снимок проекта


def snapshot(root):
    files = []
    dirs = []
    for dp, dn, fn in os.walk(root):
        dn[:] = sorted(d for d in dn if d not in SKIP_DIRS)
        r = rel_of(dp, root)
        if r != '.':
            dirs.append(r)
        for f in sorted(fn):
            full = os.path.join(dp, f)
            try:
                stt = os.stat(full)
            except OSError:
                continue
            sha = None
            if stt.st_size <= 5 * 1024 * 1024:
                try:
                    h = hashlib.sha1()
                    with open(full, 'rb') as fh:
                        for chunk in iter(lambda: fh.read(1 << 20), b''):
                            h.update(chunk)
                    sha = h.hexdigest()
                except OSError:
                    sha = None
            files.append({'path': rel_of(full, root), 'size': stt.st_size, 'mtime': stt.st_mtime, 'sha1': sha})
    return files, dirs


def diff_snaps(before, after):
    b = {f['path']: f for f in before}
    a = {f['path']: f for f in after}
    new = sorted(x for x in a if x not in b)
    deleted = sorted(x for x in b if x not in a)
    changed = []
    for x in sorted(a):
        if x in b:
            fb, fa = b[x], a[x]
            if fb['sha1'] and fa['sha1']:
                if fb['sha1'] != fa['sha1']:
                    changed.append(x)
            elif fb['size'] != fa['size'] or abs(fb['mtime'] - fa['mtime']) > 1e-6:
                changed.append(x)
    return new, changed, deleted


def is_text_file(path):
    try:
        with open(path, 'rb') as f:
            raw = f.read(65536)
        if b'\0' in raw:
            return False
        try:
            raw.decode('utf-8')
        except UnicodeDecodeError:
            try:
                raw.decode('cp1251')
            except UnicodeDecodeError:
                return False
        return True
    except OSError:
        return False


def under_skip(rel):
    return any(part in SKIP_DIRS for part in rel.split('/'))


# ----------------------------------------------------------------------------------------------- init


def cmd_init(a):
    os.makedirs(OUT, exist_ok=True)
    st = read_json(p('state.json'))
    if st is None:
        if not a.project:
            die('Первый init требует --project ПУТЬ.')
        if not a.doc:
            die('Первый init требует хотя бы один --doc ПУТЬ.')
        if not a.solution:
            die('Первый init требует хотя бы одно --solution ИМЯ.')
        root = os.path.abspath(a.project)
        if not os.path.isdir(root):
            die('Проект не найден: %s' % root)
        st = {'project': root, 'docs': [], 'solutions': [], 'seed': random.SystemRandom().randrange(1, 2 ** 31),
              'created': now_iso()}
    else:
        if a.project and os.path.abspath(a.project) != st['project']:
            die('В state уже записан другой проект: %s. Новый проект — другая папка bench-dynamic.' % st['project'])
    root = st['project']
    msgs = []
    reqs_done = os.path.isfile(p('judge', 'accepted', 'requirements.json'))
    for d in a.doc or []:
        full = os.path.abspath(d if os.path.isabs(d) else d)
        if not os.path.isfile(full):
            alt = os.path.join(root, d)
            if os.path.isfile(alt):
                full = alt
            else:
                die('Документ не найден: %s' % d)
        if os.path.commonpath([os.path.normcase(full), os.path.normcase(root)]) != os.path.normcase(root):
            die('Документ вне проекта (нужен путь внутри %s): %s' % (root, full))
        rel = rel_of(full, root)
        with open(full, 'rb') as f:
            raw = f.read()
        known = [x for x in st['docs'] if x['path'] == rel]
        if known:
            if known[0]['sha256'] != hashlib.sha256(raw).hexdigest():
                msgs.append('Внимание: документ %s изменился после первого init, в state оставлена прежняя сумма.' % rel)
            continue
        if reqs_done:
            msgs.append('Документ %s не добавлен: список требований уже принят.' % rel)
            continue
        st['docs'].append({'path': rel, 'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)})
    new_names = []
    for nm in a.solution or []:
        nm = nm.strip()
        if not nm or nm in ('.', '..') or re.search(r'[\\/:*?"<>|]', nm):
            die('Недопустимое имя решения «%s»: без символов \\ / : * ? " < > |' % nm)
        if any(s['name'] == nm for s in st['solutions']) or nm in new_names:
            continue
        new_names.append(nm)
    if len(st['solutions']) + len(new_names) > len(LETTERS):
        die('Слишком много решений (максимум %d).' % len(LETTERS))
    rnd = random.Random(st['seed'] + len(st['solutions']))
    rnd.shuffle(new_names)
    for nm in new_names:
        st['solutions'].append({'name': nm, 'letter': LETTERS[len(st['solutions'])]})
    save_state(st)
    for m in msgs:
        print(m)
    print('Проект: %s' % root)
    print('Документы: %s' % ', '.join(d['path'] for d in st['docs']))
    print('Решения и их буквы (буквы в заданиях модели, имена — только вам):')
    for s in st['solutions']:
        print('  %s = %s' % (s['letter'], s['name']))
    print('')
    print('Порядок действий оператора:')
    print('  Для каждого решения и каждого прогона:')
    print('    1. python bench-dynamic/bench.py before ИМЯ      — снимок проекта до прогона')
    print('    2. запустите решение как обычно на документе(ах) выше')
    print('    3. python bench-dynamic/bench.py after ИМЯ --move-new   — снимок после, результаты в out/, новые файлы убираются из проекта')
    print('       (junit ИМЯ ПУТЬ — если решение выдало отчёты JUnit; заполните out/runs/ИМЯ/N/card.txt)')
    print('  Затем, когда все прогоны закрыты:')
    print('    4. python bench-dynamic/bench.py next      — выдаёт задание модели-судье; после её ответа — check ID; повторять до конца')
    print('    5. python bench-dynamic/bench.py sheet     — выборка для ваших отметок (out/marks.txt: да / нет / ?)')
    print('    6. python bench-dynamic/bench.py report    — out/report.html и out/RESULT.md')
    print('  status — где остановились. Любую команду можно повторить.')


# ----------------------------------------------------------------------------------------------- before / after


def last_run_n(st, sol):
    r = run_dirs(st, sol)
    return r[-1] if r else 0


def cmd_before(a):
    st = load_state()
    sol = sol_by_name(st, a.name)
    root = st['project']
    last = last_run_n(st, sol)
    if last and os.path.isfile(run_path(sol, last, 'before.json')) and not run_closed(sol, last):
        print('Прогон %s № %d уже открыт (%s). Закройте его: after %s' % (sol['name'], last,
              read_json(run_path(sol, last, 'before.json'), {}).get('start', '?'), sol['name']))
        print('Если прогон надо начать заново — переименуйте или уберите папку %s сами (скрипт ничего не удаляет).'
              % run_path(sol, last))
        sys.exit(1)
    # остатки прежних прогонов в проекте
    leftovers = []
    for r in closed_runs(st):
        diff = read_json(run_path(r['sol'], r['n'], 'diff.json'), {})
        for f in diff.get('new', []):
            if os.path.exists(os.path.join(root, f)) and f not in diff.get('moved', []):
                leftovers.append(f)
    n = last + 1
    files, dirs = snapshot(root)
    start = time.time()
    bj = {'name': sol['name'], 'letter': sol['letter'], 'n': n, 'start': now_iso(), 'start_ts': start, 'root': root,
          'files': files, 'dirs': dirs}
    if getattr(a, 'task', None):
        bj['task'] = ws(a.task)
    write_json(run_path(sol, n, 'before.json'), bj)
    docs = ', '.join(d['path'] for d in st['docs'])
    print('Прогон %s № %d открыт, снимок проекта: %d файлов.' % (sol['name'], n, len(files)))
    if leftovers:
        print('ВНИМАНИЕ: в проекте остались новые файлы прежних прогонов (они попадут в «новые» этого прогона):')
        for f in leftovers[:15]:
            print('  ' + f)
        if len(leftovers) > 15:
            print('  … и ещё %d' % (len(leftovers) - 15))
        print('Уберите их (after --move-new делает это сам) и выполните before заново после того, как удалите папку этого прогона.')
    print('Теперь запустите решение как обычно, на документе: %s . Когда закончит — выполните after %s' % (docs, sol['name']))


def card_template():
    return ''.join('%s:\n' % label for _, label in CARD_FIELDS)


def parse_card(path):
    """Пустое поле = None (нет данных), не ноль."""
    if not os.path.isfile(path):
        return None
    text = read_text(path)
    vals = {}
    for line in text.split('\n'):
        for key, label in CARD_FIELDS:
            if line.startswith(label + ':'):
                vals[key] = line[len(label) + 1:].strip()
    res = {}
    for key, _ in CARD_FIELDS:
        v = vals.get(key, '')
        if key == 'notes':
            res[key] = v or None
        elif key == 'self':
            lv = v.casefold()
            res[key] = 1 if lv.startswith('да') else (0 if lv.startswith('нет') else None)
        else:
            m = re.search(r'\d+', v)
            res[key] = int(m.group()) if m else None
    return res


TEST_PY = re.compile(r'^\s*(?:async\s+)?def\s+(test_\w*)\s*\(')
TEST_JS = re.compile(r'\b(?:it|test)(?:\.\w+)?\s*\(\s*([\'"`])(.*?)\1')
TEST_FEATURE = re.compile(r'^\s*(?:Scenario Outline|Scenario|Сценарий|Структура сценария)\s*:\s*(.*)$')
ASSERT_RE = re.compile(r'\bassert|\bexpect\s*\(|\.should\b|\bverify\w*\s*\(|pytest\.raises')
THEN_RE = re.compile(r'^\s*(?:Then|Тогда)\s')
SECRET_RE = re.compile(r'''(?i)\b(?:password|passwd|pwd|token|secret|api_?key)\b['"]?\s*[:=]\s*['"][^'"\s]+['"]''')
SIG_RE = re.compile(r'(\w+)\s*\(')


def scan_autotests(res_dir):
    tests = []
    secrets = 0
    scanned = []
    if os.path.isdir(res_dir):
        for dp, dn, fn in os.walk(res_dir):
            for f in sorted(fn):
                ext = os.path.splitext(f)[1].lower()
                if ext not in CODE_EXT:
                    continue
                full = os.path.join(dp, f)
                rel = rel_of(full, res_dir)
                scanned.append(rel)
                lines = read_text(full).replace('\r\n', '\n').replace('\r', '\n').split('\n')
                starts = []
                for i, line in enumerate(lines):
                    if SECRET_RE.search(line):
                        secrets += 1
                    name = None
                    if ext == '.feature':
                        m = TEST_FEATURE.match(line)
                        if m:
                            name = m.group(1).strip() or 'Scenario'
                    elif ext == '.py':
                        m = TEST_PY.match(line)
                        if m:
                            name = m.group(1)
                    elif ext in ('.js', '.jsx', '.ts', '.tsx', '.mjs'):
                        m = TEST_JS.search(line)
                        if m:
                            name = m.group(2)
                    elif ext in ('.java', '.kt', '.kts', '.cs', '.groovy', '.scala'):
                        if re.match(r'^\s*@(Test|Fact|Theory|ParameterizedTest)\b', line):
                            for j in range(i + 1, min(i + 8, len(lines))):
                                nxt = lines[j]
                                if not nxt.strip() or nxt.strip().startswith('@'):
                                    continue
                                m = SIG_RE.search(nxt)
                                if m:
                                    name = m.group(1)
                                break
                            if name is None:
                                name = '?'
                    if name is not None:
                        starts.append((i, name))
                for idx, (i, name) in enumerate(starts):
                    end = starts[idx + 1][0] if idx + 1 < len(starts) else len(lines)
                    cnt = 0
                    for line in lines[i:end]:
                        if ext == '.feature':
                            if THEN_RE.match(line):
                                cnt += 1
                        elif ASSERT_RE.search(line):
                            cnt += 1
                    tests.append({'file': rel, 'line': i + 1, 'name': name, 'asserts': cnt})
    return {'files': scanned, 'tests': tests, 'tests_total': len(tests),
            'without_asserts': sum(1 for t in tests if t['asserts'] == 0),
            'asserts_total': sum(t['asserts'] for t in tests), 'secrets': secrets}


def same_bytes(x, y):
    """Два файла совпадают байт в байт (сравнение по частям, без чтения целиком в память)."""
    try:
        if os.path.getsize(x) != os.path.getsize(y):
            return False
        with open(x, 'rb') as fx, open(y, 'rb') as fy:
            while True:
                bx, by = fx.read(1 << 20), fy.read(1 << 20)
                if bx != by:
                    return False
                if not bx:
                    return True
    except OSError:
        return False


def cmd_after(a):
    st = load_state()
    sol = sol_by_name(st, a.name)
    root = st['project']
    ops = [(s, n) for s, n in open_runs(st) if s['name'] == sol['name']]
    if not ops:
        last = last_run_n(st, sol)
        if last:
            print('Открытого прогона у %s нет (последний № %d уже закрыт). Новый: before %s' % (sol['name'], last, sol['name']))
        else:
            print('У решения %s ещё нет прогонов. Сначала: before %s' % (sol['name'], sol['name']))
        sys.exit(1)
    n = ops[-1][1]
    before = read_json(run_path(sol, n, 'before.json'))
    if not before:
        die('Не читается %s' % run_path(sol, n, 'before.json'))
    # --results: проверка путей до всякой работы
    named = None
    if a.results:
        named = []
        for rpath in a.results:
            cand = rpath if os.path.isabs(rpath) else os.path.abspath(rpath)
            if not os.path.exists(cand):
                alt = os.path.join(root, rpath)
                if os.path.exists(alt):
                    cand = alt
            cand = os.path.abspath(cand)
            try:
                inside = os.path.commonpath([os.path.normcase(cand), os.path.normcase(root)]) == os.path.normcase(root)
            except ValueError:
                inside = False
            if not inside:
                die('Отказ: путь вне проекта: %s (проект: %s)' % (rpath, root))
            if not os.path.exists(cand):
                die('Путь из --results не найден: %s' % rpath)
            named.append(rel_of(cand, root))
    pend = run_path(sol, n, 'diff.pending.json')
    res_dir = run_path(sol, n, 'results')
    moved_dir = run_path(sol, n, 'moved')
    pending = read_json(pend)
    if pending:
        diff = pending
        end_ts = diff['end_ts']
        print('Найден незавершённый прежний запуск after — продолжаю с него.')
    else:
        end_ts = time.time()
        files_after, _ = snapshot(root)
        new, changed, deleted = diff_snaps(before['files'], files_after)
        write_json(run_path(sol, n, 'after.json'), {'end': now_iso(), 'end_ts': end_ts, 'files': files_after})
        diff = {'name': sol['name'], 'n': n, 'start': before['start'], 'start_ts': before['start_ts'],
                'end': now_iso(), 'end_ts': end_ts,
                'minutes': round((end_ts - before['start_ts']) / 60.0, 1),
                'new': new, 'changed': changed, 'deleted': deleted, 'named_results': named,
                'copied': [], 'not_copied': [], 'moved': [], 'move_failed': []}
        write_json(pend, diff)
    # копирование в results
    if named is not None:
        todo = []
        for r in named:
            full = os.path.join(root, r)
            if os.path.isdir(full):
                for dp, dn, fn in os.walk(full):
                    dn[:] = sorted(d for d in dn if d not in SKIP_DIRS)
                    for f in sorted(fn):
                        todo.append(rel_of(os.path.join(dp, f), root))
            else:
                todo.append(r)
        todo = sorted(set(todo))
    else:
        todo = sorted(set(diff['new']) | set(diff['changed']))
    copied, not_copied = [], []
    for r in todo:
        full = os.path.join(root, r)
        if not os.path.isfile(full):
            # возможно, файл уже перенесён прошлым запуском
            if os.path.isfile(os.path.join(res_dir, r)) or os.path.isfile(os.path.join(moved_dir, r)):
                if os.path.isfile(os.path.join(res_dir, r)):
                    copied.append(r)
                continue
            not_copied.append({'path': r, 'reason': 'файла уже нет'})
            continue
        if under_skip(r):
            not_copied.append({'path': r, 'reason': 'служебная папка'})
            continue
        if os.path.getsize(full) > 2 * 1024 * 1024:
            not_copied.append({'path': r, 'reason': 'больше 2 МБ'})
            continue
        if not is_text_file(full):
            not_copied.append({'path': r, 'reason': 'не текстовый файл'})
            continue
        write_bytes_copy(full, os.path.join(res_dir, r))
        copied.append(r)
    os.makedirs(res_dir, exist_ok=True)
    diff['copied'] = copied
    diff['not_copied'] = not_copied
    # перемещение новых файлов (единственное изменение проекта)
    moved, failed = list(diff.get('moved', [])), []
    if a.move_new:
        before_dirs = set(before.get('dirs', []))
        for r in diff['new']:
            if under_skip(r):
                continue
            src = os.path.join(root, r)
            dst = os.path.join(moved_dir, r)
            if not os.path.isfile(src):
                continue
            try:
                if not (os.path.isfile(dst) and same_bytes(src, dst)):
                    write_bytes_copy(src, dst)
                if not same_bytes(src, dst):
                    raise OSError('копия не совпала с исходным файлом')
                os.remove(src)
                if r not in moved:
                    moved.append(r)
            except OSError as e:
                failed.append({'path': r, 'reason': str(e)})
                continue
            parent = os.path.dirname(r)
            while parent and parent not in before_dirs:
                fp = os.path.join(root, parent)
                try:
                    if os.path.isdir(fp) and not os.listdir(fp):
                        os.rmdir(fp)
                    else:
                        break
                except OSError:
                    break
                parent = os.path.dirname(parent)
    diff['moved'] = sorted(moved)
    diff['move_failed'] = failed
    card_path = run_path(sol, n, 'card.txt')
    if not os.path.isfile(card_path):
        write_text(card_path, card_template() + (('задание: %s\n' % before['task']) if before.get('task') else ''))
    auto = scan_autotests(res_dir)
    write_json(run_path(sol, n, 'autotests.json'), auto)
    write_json(run_path(sol, n, 'diff.json'), diff)   # последним: это метка «прогон закрыт»
    try:
        os.replace(pend, pend + '.done')
    except OSError:
        pass
    print('Прогон %s № %d: %.1f мин. Файлов: новых %d, изменённых %d, удалённых %d.' % (
        sol['name'], n, diff['minutes'], len(diff['new']), len(diff['changed']), len(diff['deleted'])))
    if diff['changed'] or diff['deleted']:
        print('ВМЕШАТЕЛЬСТВО В ПРОЕКТ: существовавшие до прогона файлы')
        for lab, lst in (('изменены', diff['changed']), ('удалены', diff['deleted'])):
            if lst:
                print('  %s (%d):' % (lab, len(lst)))
                for f in lst[:30]:
                    print('    ' + f)
                if len(lst) > 30:
                    print('    … и ещё %d' % (len(lst) - 30))
        print('  (скрипт их не трогает и не откатывает)')
    print('Скопировано в results: %d, не скопировано: %d%s.' % (
        len(copied), len(not_copied),
        ''.join(' [%s: %s]' % (x['path'], x['reason']) for x in not_copied[:5])))
    if a.move_new:
        print('Перенесено из проекта в out/.../moved: %d новых файлов%s.' % (
            len(diff['moved']), (', НЕ перенесено %d: %s' % (len(failed), ', '.join(x['path'] for x in failed[:5]))) if failed else ''))
    else:
        print('Напоминание: перед запуском следующего решения уберите из проекта результаты этого '
              '(скрипт сам ничего не удаляет; можно было указать --move-new) и заполните card.txt.')
    print('Заполните карточку: %s (пустое поле = «нет данных»).' % card_path)
    print('Тестовых функций найдено: %d (без проверок: %d), мест, похожих на пароль: %d.' % (
        auto['tests_total'], auto['without_asserts'], auto['secrets']))
    print('Прогон %s № %d закрыт: %.1f мин, новых файлов %d (перенесено %d), изменено существовавших %d, удалено %d. Карточка: %s' % (
        sol['name'], n, diff['minutes'], len(diff['new']), len(diff['moved']), len(diff['changed']),
        len(diff['deleted']), card_path))


def cmd_restore(a):
    st = load_state()
    sol = sol_by_name(st, a.name)
    n = a.run or last_run_n(st, sol)
    if not n:
        die('У решения %s нет прогонов.' % sol['name'])
    moved_dir = run_path(sol, n, 'moved')
    if not os.path.isdir(moved_dir):
        die('Для прогона %s № %d нет папки moved — нечего возвращать.' % (sol['name'], n))
    root = st['project']
    restored, skipped = [], []
    for dp, dn, fn in os.walk(moved_dir):
        for f in sorted(fn):
            src = os.path.join(dp, f)
            r = rel_of(src, moved_dir)
            dst = os.path.join(root, r)
            if os.path.commonpath([os.path.normcase(os.path.abspath(dst)), os.path.normcase(root)]) != os.path.normcase(root):
                skipped.append(r + ' (вне проекта)')
                continue
            if os.path.exists(dst):
                skipped.append(r)
                continue
            write_bytes_copy(src, dst)
            restored.append(r)
    print('Возвращено в проект: %d файлов. Пропущено (уже существуют, не перезаписаны): %d.' % (len(restored), len(skipped)))
    for s in skipped[:30]:
        print('  пропущен: ' + s)
    print('Копии в out/.../moved остаются на месте.')


# ----------------------------------------------------------------------------------------------- junit


def cmd_junit(a):
    st = load_state()
    sol = sol_by_name(st, a.name)
    n = a.run or last_run_n(st, sol)
    if not n or not os.path.isdir(run_path(sol, n)):
        die('У решения %s нет прогона № %s.' % (sol['name'], n))
    xmls = []
    for pth in a.paths:
        if os.path.isdir(pth):
            for dp, dn, fn in os.walk(pth):
                for f in sorted(fn):
                    if f.lower().endswith('.xml'):
                        xmls.append(os.path.join(dp, f))
        elif os.path.isfile(pth):
            xmls.append(pth)
        else:
            print('Путь не найден: %s' % pth)
    total = passed = failed = errors = skipped = 0
    secs = 0.0
    bad, used, fails = [], [], []
    for x in xmls:
        try:
            root = ET.parse(x).getroot()
        except Exception as e:
            bad.append('%s: %s' % (x, e))
            continue
        cases = list(root.iter('testcase'))
        if not cases:
            continue
        used.append(x)
        for tc in cases:
            total += 1
            try:
                secs += float((tc.get('time') or '0').replace(',', '.'))
            except ValueError:
                pass
            name = ((tc.get('classname') + '.') if tc.get('classname') else '') + (tc.get('name') or '?')
            f = tc.find('failure')
            e = tc.find('error')
            if f is not None or e is not None:
                node = f if f is not None else e
                if f is not None:
                    failed += 1
                else:
                    errors += 1
                msg = node.get('message') or (node.text or '')
                fails.append((name, ws(msg)[:300]))
            elif tc.find('skipped') is not None:
                skipped += 1
            else:
                passed += 1
    if not used:
        print('Не найдено ни одного отчёта JUnit с тестами среди %d xml-файлов.' % len(xmls))
        for b in bad[:5]:
            print('  не разобран: ' + b)
        sys.exit(1)
    write_json(run_path(sol, n, 'junit.json'), {'total': total, 'passed': passed, 'failed': failed, 'errors': errors,
                                                'skipped': skipped, 'seconds': round(secs, 2), 'files': len(used),
                                                'bad_files': bad})
    old = parse_failures(run_path(sol, n, 'failures.txt'))
    lines = ['# По упавшему тесту допишите после «причина:» одно из: дефект, тест, среда, ?']
    for i, (name, msg) in enumerate(fails, 1):
        lines.append('[%d] %s' % (i, name))
        lines.append('сообщение: %s' % msg)
        lines.append('причина: %s' % old.get(name, '?'))
        lines.append('')
    write_text(run_path(sol, n, 'failures.txt'), '\n'.join(lines) + '\n')
    print('JUnit %s № %d: всего %d, прошло %d, упало %d, ошибок %d, пропущено %d, %.1f с. Файлов отчётов: %d.' % (
        sol['name'], n, total, passed, failed, errors, skipped, secs, len(used)))
    if fails:
        print('Разберите упавшие: %s (причина: дефект / тест / среда / ?)' % run_path(sol, n, 'failures.txt'))
    for b in bad[:5]:
        print('Не разобран: ' + b)


def parse_failures(path):
    res = {}
    if not os.path.isfile(path):
        return res
    name = None
    for line in read_text(path).split('\n'):
        m = re.match(r'^\[\d+\]\s+(.*)$', line)
        if m:
            name = m.group(1).strip()
        elif line.startswith('причина:') and name is not None:
            res[name] = line[len('причина:'):].strip() or '?'
    return res


# ----------------------------------------------------------------------------------------------- текст и цитаты


class TextIndex:
    """Нормализованный текст файла: поиск дословной цитаты и её строки."""

    def __init__(self, text, is_csv=False):
        lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
        parts, self.starts, self.line_of = [], [], []
        pos = 0
        for ln, line in enumerate(lines, 1):
            for tok in line.split():
                if parts:
                    pos += 1
                self.starts.append(pos)
                self.line_of.append(ln)
                parts.append(tok)
                pos += len(tok)
        self.norm = ' '.join(parts)
        self.lines = lines
        self.alt = None
        if is_csv:
            try:
                cells = []
                for row in csv.reader(io.StringIO(text)):
                    cells.extend(row)
                self.alt = ws(' '.join(cells))
            except Exception:
                self.alt = None

    def find(self, quote, near=None):
        """-> (строка, последняя строка) или None. (0, 0) — найдено только в разборе csv."""
        q = ws(quote)
        if not q:
            return None
        occ = []
        i = self.norm.find(q)
        while i != -1 and len(occ) < 200:
            occ.append(i)
            i = self.norm.find(q, i + 1)
        if occ:
            best = None
            for pos in occ:
                s = bisect.bisect_right(self.starts, pos) - 1
                e = bisect.bisect_right(self.starts, pos + len(q) - 1) - 1
                l1, l2 = self.line_of[s], self.line_of[max(e, s)]
                if best is None or (near is not None and abs(l1 - near) < abs(best[0] - near)):
                    best = (l1, l2)
                    if near is None:
                        break
            return best
        if self.alt is not None and q in self.alt:
            return (0, 0)
        return None


_IDX = {}


def text_index(path):
    key = os.path.abspath(path)
    mt = os.path.getmtime(key)
    if key not in _IDX or _IDX[key][0] != mt:
        _IDX[key] = (mt, TextIndex(read_text(key), key.lower().endswith('.csv')))
    return _IDX[key][1]


def doc_path(st, rel):
    return os.path.join(st['project'], rel)


def find_in_docs(st, quote):
    for d in st['docs']:
        r = text_index(doc_path(st, d['path'])).find(quote)
        if r:
            return d['path']
    return None


class Errs:
    def __init__(self):
        self.items = []

    def add(self, msg):
        self.items.append(msg)

    def __bool__(self):
        return bool(self.items)

    def report(self):
        for m in self.items[:MAX_ERRS]:
            print('ОШИБКА: ' + m)
        if len(self.items) > MAX_ERRS:
            print('… и ещё %d ошибок (исправьте эти и проверьте снова).' % (len(self.items) - MAX_ERRS))


def as_int(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, str) and v.strip().isdigit():
        return int(v.strip())
    return None


def short(s, n=50):
    s = ws(s)
    return s if len(s) <= n else s[:n] + '…'


# ----------------------------------------------------------------------------------------------- идентификаторы заданий


def tail(tid):
    return ('Ничего не запускай, в сеть не ходи, файлы проекта и решений не меняй. Пиши только в файл ответа.\n'
            'Когда файл записан, выполни: python %s check %s\n'
            'Скрипт напечатает ошибки. Исправь их и выполни проверку ещё раз; больше двух кругов исправлений не делай.\n'
            % (SELF_PATH, tid))


def acc_path(tid):
    return p('judge', 'accepted', tid + '.json')


def accepted(tid):
    return read_json(acc_path(tid))


def ans_path(st, tid):
    if tid == 'requirements':
        return p('judge', 'requirements.json')
    m = re.match(r'^normalize-(.+)-(\d+)$', tid)
    if m:
        sol = sol_by_letter(st, m.group(1))
        return run_path(sol, int(m.group(2)), 'cases.json')
    return p('judge', tid + '.json')


def acc_sig(prefixes):
    h = hashlib.sha1()
    d = p('judge', 'accepted')
    if os.path.isdir(d):
        for f in sorted(os.listdir(d)):
            if any(f.startswith(x) for x in prefixes):
                h.update(f.encode('utf-8'))
                with open(os.path.join(d, f), 'rb') as fh:
                    h.update(fh.read())
    return h.hexdigest()


def pool_sig():
    return acc_sig(('requirements', 'map-'))


def issues_sig():
    return acc_sig(('requirements', 'normalize-'))


def archive_stage(prefix, stamp=None):
    stamp = stamp or time.strftime('%Y%m%d-%H%M%S')
    moved = 0
    for sub in (('judge', 'accepted'), ('judge',), ('tasks',)):
        d = p(*sub)
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            full = os.path.join(d, f)
            if os.path.isfile(full) and f.startswith(prefix):
                dst_dir = p('judge', 'old', stamp, *sub)
                os.makedirs(dst_dir, exist_ok=True)
                dst = os.path.join(dst_dir, f)
                k = 1
                while os.path.exists(dst):
                    dst = os.path.join(dst_dir, '%d-%s' % (k, f))
                    k += 1
                os.replace(full, dst)
                moved += 1
    return moved


def refresh_stale():
    out = []
    for prefix, sigf, planname, label in (('pool-', pool_sig, 'pool-plan.json', 'общий пул'),
                                          ('issues', issues_sig, 'issues-plan.json', 'замечания к документу')):
        plan = read_json(p('tasks', planname))
        if plan and plan.get('sig') != sigf():
            n = archive_stage(prefix)
            out.append('Входные данные изменились — %s устарел и будет построен заново (старые файлы: out/judge/old/, %d шт.).' % (label, n))
    return out


def pool_state():
    plan = read_json(p('tasks', 'pool-plan.json'))
    if not plan:
        return 'none'
    return 'ok' if plan.get('sig') == pool_sig() else 'stale'


# ----------------------------------------------------------------------------------------------- планирование


def get_reqs():
    a = accepted('requirements')
    return a['requirements'] if a else None


def get_norm(r):
    return accepted('normalize-%s-%d' % (r['letter'], r['n']))


def map_plan():
    return read_json(p('map-plan.json')) or {'batches': []}


def case_catalog(st):
    """-> ({id кейса: (прогон, кейс)}, [прогоны с принятым normalize в порядке])."""
    cat = {}
    runs = []
    for r in closed_runs(st):
        nm = get_norm(r)
        if nm:
            runs.append(r)
            for c in nm['cases']:
                cat[c['id']] = (r, c)
    return cat, runs


def ensure_map_plan(st):
    """План пачек map: строится, когда приняты normalize всех закрытых прогонов; существующие пачки неизменны."""
    cat, runs = case_catalog(st)
    allruns = closed_runs(st)
    if not allruns or len(runs) != len(allruns):
        return None
    plan = map_plan()
    planned = {c for b in plan['batches'] for c in b['cases']}
    new = [c['id'] for r in runs for c in get_norm(r)['cases'] if c['id'] not in planned]
    if new:
        rnd = random.Random('%d-map-%d' % (st['seed'], len(plan['batches'])))
        rnd.shuffle(new)
        chunks = [new[k:k + MAP_BATCH] for k in range(0, len(new), MAP_BATCH)]

        def sol(cid):
            return cat[cid][0]['letter']
        for ci, ch in enumerate(chunks):          # в каждой пачке по возможности кейсы двух и более решений
            if len(chunks) and len({sol(x) for x in ch}) == 1 and len({sol(x) for x in new}) > 1:
                for cj, other in enumerate(chunks):
                    if cj == ci:
                        continue
                    done = False
                    for a_i, x in enumerate(other):
                        if sol(x) != sol(ch[0]):
                            ch[0], other[a_i] = other[a_i], ch[0]
                            if len({sol(y) for y in other}) > 1 or len({sol(y) for y in ch}) > 1:
                                done = True
                                break
                            ch[0], other[a_i] = other[a_i], ch[0]
                    if done:
                        break
        for ch in chunks:
            bid = 'map-%02d' % (len(plan['batches']) + 1)
            plan['batches'].append({'id': bid, 'cases': ch})
            write_json(p('tasks', bid + '.map.json'), {'c%03d' % (k + 1): cid for k, cid in enumerate(ch)})
        write_json(p('map-plan.json'), plan)
    return plan


def map_batch_cases(st, bid):
    """-> список кейсов пачки с обезличенными номерами c001…: [{'id': 'c001', 'real': ..., + поля кейса}]."""
    cat, _ = case_catalog(st)
    for b in map_plan()['batches']:
        if b['id'] == bid:
            out = []
            for k, cid in enumerate(b['cases'], 1):
                if cid in cat:
                    c = dict(cat[cid][1])
                    c['real'] = cid
                    c['id'] = 'c%03d' % k
                    out.append(c)
            return out
    return None


def all_map_items():
    items = {}
    for b in map_plan()['batches']:
        a = accepted(b['id'])
        if a:
            items.update(a['items'])
    return items


def known_task_ids(st):
    ids = ['requirements']
    runs = closed_runs(st)
    for r in runs:
        ids.append('normalize-%s-%d' % (r['letter'], r['n']))
    ids.extend(b['id'] for b in map_plan()['batches'])
    for pl in ('pool-plan.json', 'issues-plan.json'):
        plan = read_json(p('tasks', pl))
        if plan:
            ids.extend(plan.get('ids', []))
    return ids


def resolve_task_id(st, raw):
    cr = canon(raw)
    for t in known_task_ids(st):
        if canon(t) == cr:
            return t
    return None


def normal_order(items):
    return items


def req_block(r):
    return '%s | %s\n    цитата: %s' % (r['id'], r['title'], r['quote'])


def case_block(c):
    lines = ['### %s' % c['id'], 'Название: %s' % c['title']]
    if c.get('variant'):
        lines.append('набор данных: %s' % c['variant'])
    for key, lab in (('preconditions', 'Предусловия'), ('steps', 'Шаги'), ('data', 'Данные'), ('expected', 'Ожидаемое')):
        v = c.get(key) or []
        if v:
            lines.append('%s:' % lab)
            for i, x in enumerate(v, 1):
                lines.append('  %d. %s' % (i, x))
        else:
            lines.append('%s: (нет)' % lab)
    return '\n'.join(lines)


def task_requirements(st):
    paths = ['%s  (полный путь: %s)' % (d['path'], doc_path(st, d['path'])) for d in st['docs']]
    ans = p('judge', 'requirements.json')
    return ('# Список требований\n'
            'Прочитай документ(ы): %s. Выпиши ВСЕ проверяемые утверждения о том, как система должна себя вести, в порядке документа.\n'
            'Одно утверждение — одна запись. Не объединяй разные правила в одну запись и не пропускай мелкие.\n'
            'Цитата — дословно из документа, от 15 до 600 знаков: копируй, не пересказывай. Заголовки, вводные слова и описания без\n'
            'поведения не выписывай. Если документ большой, иди по разделам и не останавливайся, пока не дойдёшь до конца.\n'
            'В поле doc пиши путь документа так, как он указан до скобки выше.\n'
            'Файл ответа: %s\n'
            '{"requirements": [{"doc": "путь/документа.md", "line": 12, "quote": "дословная цитата", "title": "короткое название до 100 знаков", "doc_id": "номер из документа или пусто"}]}\n\n'
            % ('; '.join(paths), ans)) + tail('requirements')


def task_normalize(st, r):
    res = run_path(r['sol'], r['n'], 'results')
    files = []
    if os.path.isdir(res):
        for dp, dn, fn in os.walk(res):
            for f in sorted(fn):
                full = os.path.join(dp, f)
                files.append('%s (%d байт)' % (rel_of(full, res), os.path.getsize(full)))
    fl = '\n'.join('  - ' + x for x in files) if files else '  (папка пуста)'
    tid = 'normalize-%s-%d' % (r['letter'], r['n'])
    return ('# Приведение результатов к общему виду\n'
            'В папке %s лежит то, что выдало одно из решений: тест-кейсы в каком-то своём формате, возможно автотесты и вопросы аналитику.\n'
            'Перепиши ВСЕ тест-кейсы в общий вид. Ничего не улучшай и не исправляй: название, шаги и ожидаемые результаты копируй дословно.\n'
            'Если кейсы есть только в виде автотестов или сценариев — кейсом считай один тест или сценарий: название — его имя,\n'
            'шаги — действия, ожидаемое — строки проверок.\n'
            'Отдельно выпиши вопросы и замечания к документу требований, если решение их оставило (вопросы аналитику, найденные противоречия,\n'
            'расхождения кода и требований) — тоже дословно.\n'
            'Файлы:\n%s\n'
            'Файл ответа: %s\n'
            '{"cases": [{"own_id": "номер кейса у решения или пусто", "file": "путь/от/results", "line": 10, "title": "дословно", "variant": "",\n'
            '  "preconditions": ["дословно"], "steps": ["дословно"], "data": ["дословно"], "expected": ["дословно"]}],\n'
            ' "questions": [{"file": "…", "line": 5, "text": "дословно"}],\n'
            ' "no_cases_reason": ""}\n'
            'В конце одной строкой напиши, сколько кейсов и вопросов выписано и сколько, по-твоему, их было в исходных файлах.\n'
            'Путь в поле file — относительно папки results, как в списке выше.\n'
            'Единица счёта у всех решений одна — одна проверка на одном наборе данных. Если кейс перечисляет несколько наборов данных\n'
            '(таблица вариантов, «для каждого поля», список значений), запиши по отдельной записи на каждый набор: остальные поля те же,\n'
            'а в поле variant — дословная строка или ячейки этого набора из файла. Кейс с одним набором данных — одна запись, поле variant пустое.\n\n'
            % (res, fl, ans_path(st, tid))) + tail(tid)


def task_map(st, tid, cases, reqs):
    rl = '\n'.join(req_block(r) for r in reqs)
    cl = '\n\n'.join(case_block(c) for c in cases)
    return ('# Разбор кейсов по требованиям\n'
            'Перед тобой список требований и пачка тест-кейсов. Кейсы взяты из разных наборов вперемешку; чей кейс — не важно и не показано.\n'
            'По каждому кейсу ответь:\n'
            '- reqs — какие требования он проверяет (номера; обычно одно, не больше пяти). Проверяет то, чего в требованиях нет, — пустой\n'
            '  список и invented = true.\n'
            '- type — одно из: "позитивный", "негативный", "граница", "состояние" (проверяет, что данные после действия изменились или\n'
            '  не изменились), "права", "сочетание", "сценарий", "иное".\n'
            '- check — суть проверки своими словами: what (какое правило), data (на каких данных; нет — "—"), expect (что должно произойти).\n'
            '- flags: invented — проверяет то, чего в требованиях нет; contradicts — ожидаемый результат противоречит требованию;\n'
            '  unclear — кейс нельзя выполнить без догадок (нет данных, шаги неясны); no_expectation — нет проверяемого ожидаемого результата.\n'
            '- why — обязательно, если хоть один флаг true: одно-два предложения. Для contradicts добавь doc_quote — дословную цитату\n'
            '  требования, которому кейс противоречит.\n'
            'Суди строго по тексту требований, а не по тому, как «обычно бывает». Номера кейсов копируй точно.\n'
            'Файл ответа: %s\n'
            '{"items": [{"case": "<номер>", "reqs": ["R003"], "type": "негативный", "check": {"what": "…", "data": "…", "expect": "…"},\n'
            '  "flags": {"invented": false, "contradicts": false, "unclear": false, "no_expectation": false}, "why": "", "doc_quote": ""}]}\n\n'
            '## Требования\n%s\n\n## Кейсы (%d)\n%s\n\n' % (ans_path(st, tid), rl, len(cases), cl)) + tail(tid)


def build_pairs(st):
    reqs = get_reqs() or []
    items = all_map_items()
    pairs = []
    for r in closed_runs(st):
        nm = get_norm(r)
        for c in (nm['cases'] if nm else []):
            it = items.get(c['id'])
            if not it:
                continue
            for rq in it['reqs']:
                pairs.append({'req': rq, 'run': r['id'], 'case': c['id'], 'type': it['type'], 'check': it['check']})
    return reqs, pairs


def build_pool_plan(st):
    reqs, pairs = build_pairs(st)
    rnd = random.Random('%d-pool' % st['seed'])
    order = list(range(len(pairs)))
    rnd.shuffle(order)
    width = max(3, len(str(len(pairs))))
    for k, i in enumerate(order, 1):
        pairs[i]['k'] = 'k%0*d' % (width, k)
    by_req = {}
    for pr in sorted(pairs, key=lambda x: x['k']):
        by_req.setdefault(pr['req'], []).append(pr)
    batches, cur, cnt = [], [], 0
    for r in reqs:
        lst = by_req.get(r['id'])
        if not lst:
            continue
        if cur and cnt + len(lst) > POOL_LIMIT:
            batches.append(cur)
            cur, cnt = [], 0
        cur.append((r, lst))
        cnt += len(lst)
    if cur:
        batches.append(cur)
    ids = []
    for bi, b in enumerate(batches, 1):
        tid = 'pool-%02d' % bi
        ids.append(tid)
        kmap = {pr['k']: {'req': pr['req'], 'run': pr['run'], 'case': pr['case']} for r, lst in b for pr in lst}
        write_json(p('tasks', tid + '.map.json'), {'reqs': [r['id'] for r, _ in b], 'k': kmap})
        txt = ['# Общий список проверок',
               'По каждому требованию ниже даны проверки, которые сделали разные решения. Склей одинаковые.',
               'Две проверки одинаковы, если они поймали бы одну и ту же ошибку системы: то же правило, тот же класс данных, то же ожидание.',
               'Значение ровно на границе и значение сразу за границей — разные проверки. Одно правило для разных полей или разных значений — тоже разные проверки. Разные формулировки одного и того же — одна.',
               'Каждая проверка должна попасть ровно в одну группу своего требования. Группа может состоять из одной проверки.',
               'summary — одной строкой: что проверяется; на каких данных; что ожидается (15–300 знаков).',
               'type — одно из: ' + ', '.join('"%s"' % t for t in TYPES) + '.',
               'Файл ответа: %s' % p('judge', tid + '.json'),
               '{"requirements": [{"req": "R003", "groups": [{"summary": "…", "type": "граница", "members": ["k001", "k007"]}]}]}',
               '']
        for r, lst in b:
            txt.append('## %s — %s' % (r['id'], r['title']))
            txt.append('Цитата: %s' % r['quote'])
            for pr in lst:
                c = pr['check']
                txt.append('%s | тип: %s | правило: %s | данные: %s | ожидается: %s' % (pr['k'], pr['type'], c['what'], c['data'], c['expect']))
            txt.append('')
        write_text(p('tasks', tid + '.md'), '\n'.join(txt) + '\n' + tail(tid))
    write_json(p('tasks', 'pool-plan.json'), {'sig': pool_sig(), 'ids': ids, 'pairs': len(pairs), 'built': now_iso()})
    return ids


def build_issues_plan(st):
    qs = []
    for r in closed_runs(st):
        nm = get_norm(r)
        if nm:
            for q in nm['questions']:
                qs.append({'run': r['id'], 'qid': q['id'], 'text': q['text']})
    rnd = random.Random('%d-issues' % st['seed'])
    order = list(range(len(qs)))
    rnd.shuffle(order)
    width = max(3, len(str(len(qs))))
    for k, i in enumerate(order, 1):
        qs[i]['q'] = 'q%0*d' % (width, k)
    qs.sort(key=lambda x: x['q'])
    batches = [qs[i:i + ISSUE_BATCH] for i in range(0, len(qs), ISSUE_BATCH)]
    ids = []
    for bi, b in enumerate(batches, 1):
        tid = 'issues' if len(batches) == 1 else 'issues-%02d' % bi
        ids.append(tid)
        write_json(p('tasks', tid + '.map.json'), {'q': {x['q']: {'run': x['run'], 'qid': x['qid']} for x in b}})
        txt = ['# Замечания к документу требований',
               'Ниже вопросы и замечания, которые оставили разные решения. Склей те, что говорят об одном и том же месте и одной и той же',
               'трудности документа. kind — одно из: ' + ', '.join('"%s"' % k for k in KINDS) + '.',
               'Если видно, о каком месте документа речь, дай doc_quote — дословную цитату из документа (или пусто).',
               'Вопросы не о документе (о настройке, путях, служебные) перечисли в not_issues. Каждый номер q — ровно в одном месте.',
               'Файл ответа: %s' % p('judge', tid + '.json'),
               '{"issues": [{"summary": "…", "kind": "пробел", "doc_quote": "", "members": ["q001", "q004"]}], "not_issues": ["q002"]}',
               '']
        for x in b:
            txt.append('%s: %s' % (x['q'], ws(x['text'])))
        write_text(p('tasks', tid + '.md'), '\n'.join(txt) + '\n\n' + tail(tid))
    write_json(p('tasks', 'issues-plan.json'), {'sig': issues_sig(), 'ids': ids, 'questions': len(qs), 'built': now_iso()})
    return ids


def next_task(st):
    """-> (id, текст) или (None, причина)."""
    reqs = get_reqs()
    if reqs is None:
        return 'requirements', task_requirements(st)
    runs = closed_runs(st)
    if not runs:
        return None, 'Нет закрытых прогонов. Выполните before / after для решений.'
    for r in runs:
        tid = 'normalize-%s-%d' % (r['letter'], r['n'])
        if not accepted(tid):
            return tid, task_normalize(st, r)
    mplan = ensure_map_plan(st)
    for b in (mplan or {'batches': []})['batches']:
        if not accepted(b['id']):
            return b['id'], task_map(st, b['id'], map_batch_cases(st, b['id']), reqs)
    stale_msgs = refresh_stale()
    plan = read_json(p('tasks', 'pool-plan.json'))
    if not plan:
        build_pool_plan(st)
        plan = read_json(p('tasks', 'pool-plan.json'))
    for tid in plan['ids']:
        if not accepted(tid):
            return tid, read_text(p('tasks', tid + '.md'))
    iplan = read_json(p('tasks', 'issues-plan.json'))
    if not iplan:
        build_issues_plan(st)
        iplan = read_json(p('tasks', 'issues-plan.json'))
    for tid in iplan['ids']:
        if not accepted(tid):
            return tid, read_text(p('tasks', tid + '.md'))
    return None, 'done'


def say_line(tid, path):
    return 'Прочитай файл %s и выполни задание из него (задание %s).' % (path, tid)


def cmd_next(a):
    st = load_state()
    for m in refresh_stale():
        print(m)
    for sol, n in open_runs(st):
        print('Замечание: прогон %s № %d ещё не закрыт (after) — в задания он не входит.' % (sol['name'], n))
    for d in st['docs']:
        full = doc_path(st, d['path'])
        if os.path.isfile(full):
            with open(full, 'rb') as f:
                if hashlib.sha256(f.read()).hexdigest() != d['sha256']:
                    print('ВНИМАНИЕ: документ %s изменён после init.' % d['path'])
    tid, text = next_task(st)
    if tid is None:
        if text == 'done':
            print('Все задания судье выполнены. Дальше: sheet (выборка для ваших отметок) и report.')
        else:
            print(text)
        return
    path = p('tasks', tid + '.md')
    if not os.path.isfile(path) or read_text(path) != text:
        write_text(path, text)
    print('Задание: %s' % tid)
    print('Файл задания: %s' % path)
    ap = ans_path(st, tid)
    if os.path.isfile(ap):
        print('Файл ответа уже существует (%d байт) — возможно, он ждёт проверки: python %s check %s' % (os.path.getsize(ap), SELF_PATH, tid))
    if len(text) > 150000:
        print('ВНИМАНИЕ: задание длинное (%d знаков) — слабая модель может не вместить его целиком.' % len(text))
    print('Что сказать модели: «%s»' % say_line(tid, path))


# ----------------------------------------------------------------------------------------------- check


def load_answer(path):
    if not os.path.isfile(path):
        d = os.path.dirname(path)
        alt = []
        if os.path.isdir(d):
            for f in os.listdir(d):
                if canon(f) == canon(os.path.basename(path)) and os.path.isfile(os.path.join(d, f)):
                    alt.append(os.path.join(d, f))
        if len(alt) == 1:
            print('Замечание: файл ответа назван иначе (русская/латинская буква?) — прочитан %s' % alt[0])
            path = alt[0]
        else:
            print('Файл ответа не найден: %s' % path)
            print('Запишите ответ именно в этот файл (имя копируйте из задания).')
            sys.exit(2)
    try:
        text = read_text(path)
    except OSError as e:
        print('Файл ответа не читается: %s' % e)
        sys.exit(2)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        print('Файл ответа не разбирается как JSON: строка %d, столбец %d: %s' % (e.lineno, e.colno, e.msg))
        if text.lstrip().startswith('```'):
            print('Уберите обрамление ``` из файла: в нём должен быть только JSON.')
        else:
            print('Частые причины: лишняя запятая перед ] или }, одинарные кавычки вместо двойных, комментарии, неэкранированная кавычка внутри текста (пишите \\").')
        sys.exit(2)
    if not isinstance(data, dict):
        print('Файл ответа должен содержать JSON-объект {...} на верхнем уровне.')
        sys.exit(1)
    return data


def need_list(data, key, errs):
    v = data.get(key)
    if not isinstance(v, list):
        errs.add('Поле "%s" должно быть списком [...]; сейчас: %s.' % (key, 'нет поля' if key not in data else type(v).__name__))
        return None
    return v


def str_list(item, key, where, errs, idx_text):
    v = item.get(key, [])
    if v is None:
        v = []
    if not isinstance(v, list):
        errs.add('%s: поле "%s" должно быть списком строк ["…"], а не %s.' % (where, key, type(v).__name__))
        return None
    out = []
    for j, x in enumerate(v, 1):
        if not isinstance(x, str):
            errs.add('%s: "%s", элемент %d — не строка.' % (where, key, j))
            continue
        out.append(x)
    return out


def req_completeness(st, reqs):
    """По каждому документу: строк, строка последней цитаты, число требований, оборвался ли список (последняя цитата раньше 80 %)."""
    out = []
    for d in st['docs']:
        lines = text_index(doc_path(st, d['path'])).lines
        m = len(lines)
        while m and not lines[m - 1].strip():
            m -= 1
        mine = [r for r in reqs if r['doc'] == d['path']]
        last = max([r.get('line_end') or r.get('line') or 0 for r in mine] or [0])
        out.append({'doc': d['path'], 'lines': m, 'last_line': last, 'count': len(mine), 'cut': bool(m) and last < 0.8 * m})
    return out


def completeness_warnings(st):
    reqs = get_reqs()
    if not reqs:
        return []
    res = []
    for c in req_completeness(st, reqs):
        if c['cut']:
            res.append('список требований, похоже, оборвался на строке %d из %d: проверьте конец документа%s' % (
                c['last_line'], c['lines'], (' (%s)' % c['doc']) if len(st['docs']) > 1 else ''))
    return res


def check_requirements(st, data):
    errs = Errs()
    lst = need_list(data, 'requirements', errs)
    res = []
    if lst is not None:
        if not lst:
            errs.add('Список "requirements" пуст: нужна хотя бы одна запись.')
        seen = {}
        docmap = {canon(d['path']): d for d in st['docs']}
        for i, it in enumerate(lst, 1):
            w = 'Требование №%d' % i
            if not isinstance(it, dict):
                errs.add('%s: запись должна быть объектом {...}.' % w)
                continue
            quote = it.get('quote')
            title = it.get('title')
            if not isinstance(quote, str) or not quote.strip():
                errs.add('%s: нет цитаты (поле "quote").' % w)
                continue
            w = 'Требование №%d («%s»)' % (i, short(quote, 40))
            q = ws(quote)
            if len(q) < 15 or len(q) > 600:
                errs.add('%s: цитата %d знаков, нужно от 15 до 600.' % (w, len(q)))
            if not isinstance(title, str) or not title.strip():
                errs.add('%s: нет короткого названия (поле "title").' % w)
            elif len(ws(title)) > 100:
                errs.add('%s: название %d знаков, нужно до 100.' % (w, len(ws(title))))
            dv = it.get('doc')
            d = None
            if isinstance(dv, str):
                d = docmap.get(canon(dv.replace('\\', '/')))
                if d is None:
                    cands = [x for k, x in docmap.items() if k.endswith(canon(dv.replace('\\', '/'))) and dv.strip()]
                    if len(cands) == 1:
                        d = cands[0]
            if d is None and len(st['docs']) == 1 and (dv in (None, '') or isinstance(dv, str)):
                d = st['docs'][0]
            if d is None:
                errs.add('%s: поле "doc" = %r не совпадает ни с одним документом. Допустимо: %s.' % (
                    w, dv, ', '.join(x['path'] for x in st['docs'])))
                continue
            idx = text_index(doc_path(st, d['path']))
            near = as_int(it.get('line'))
            found = idx.find(quote, near)
            if not found:
                errs.add('%s: цитаты нет в документе %s дословно (после склейки пробелов). Скопируйте фрагмент из документа без изменений.' % (w, d['path']))
                continue
            key = ws(quote)
            if key in seen:
                errs.add('%s: повтор цитаты — такая же запись №%d.' % (w, seen[key]))
                continue
            seen[key] = i
            did = it.get('doc_id', '')
            did = '' if did is None else str(did).strip()
            res.append({'doc': d['path'], 'line': found[0], 'line_end': found[1], 'quote': q, 'title': ws(title) if isinstance(title, str) else '',
                        'doc_id': did, '_di': st['docs'].index(d), '_pos': idx.norm.find(q)})
    if errs:
        return errs, None, ''
    res.sort(key=lambda x: (x['_di'], x['line'], x['_pos']))
    for i, r in enumerate(res, 1):
        r['id'] = 'R%03d' % i
        del r['_di'], r['_pos']
    # покрытие строк документа
    tot = cov = 0
    for d in st['docs']:
        idx = text_index(doc_path(st, d['path']))
        covered = set()
        for r in res:
            if r['doc'] == d['path'] and r['line']:
                covered.update(range(r['line'], r['line_end'] + 1))
        for ln, line in enumerate(idx.lines, 1):
            if len(line.strip()) > 20:
                tot += 1
                cov += ln in covered
    share = cov / tot if tot else 1.0
    info = 'Принято требований: %d. Доля строк документа (длиннее 20 знаков) в цитатах: %.0f%%.' % (len(res), share * 100)
    if share < 0.4:
        info += '\nПРЕДУПРЕЖДЕНИЕ: возможно, выписано не всё (доля ниже 40%). Это не отказ; проверьте, дошла ли модель до конца документа.'
    comp = req_completeness(st, res)
    for c in comp:
        info += '\nДокумент %s: строк %d, последняя цитата на строке %d, требований %d.' % (c['doc'], c['lines'], c['last_line'], c['count'])
        if c['cut']:
            info += '\nПРЕДУПРЕЖДЕНИЕ: список требований, похоже, оборвался на строке %d из %d: проверьте конец документа.' % (c['last_line'], c['lines'])
    return errs, {'requirements': res, 'coverage': round(share, 3), 'completeness': comp}, info


def result_files(st, r):
    res = run_path(r['sol'], r['n'], 'results')
    out = []
    if os.path.isdir(res):
        for dp, dn, fn in os.walk(res):
            for f in fn:
                out.append(rel_of(os.path.join(dp, f), res))
    return res, sorted(out)


def resolve_result(files, f):
    if not isinstance(f, str) or not f.strip():
        return None
    s = f.replace('\\', '/').strip()
    while s.startswith('./'):
        s = s[2:]
    cands = [s, s[len('results/'):] if s.startswith('results/') else s]
    for c in cands:
        if c in files:
            return c
    low = {x.casefold(): x for x in files}
    for c in cands:
        if c.casefold() in low:
            return low[c.casefold()]
    suf = [x for x in files if s.endswith('/' + x) or x.endswith('/' + s)]
    if len(suf) == 1:
        return suf[0]
    return None


def count_source_cases(cases):
    """Исходный кейс — записи с одинаковым непустым own_id или одинаковыми file+line (строка 0 — неизвестна, запись отдельна)."""
    parent = list(range(len(cases)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    first = {}
    for i, c in enumerate(cases):
        keys = []
        if c.get('own_id'):
            keys.append(('id', c['own_id']))
        if c.get('line'):
            keys.append(('fl', c.get('file'), c.get('line')))
        for k in keys:
            if k in first:
                parent[find(i)] = find(first[k])
            else:
                first[k] = i
    return len({find(i) for i in range(len(cases))})


def check_normalize(st, r, data):
    errs = Errs()
    res_dir, files = result_files(st, r)
    cases_in = need_list(data, 'cases', errs)
    qs_in = data.get('questions', [])
    if not isinstance(qs_in, list):
        errs.add('Поле "questions" должно быть списком [...] (может быть пустым).')
        qs_in = []
    reason = data.get('no_cases_reason', '')
    cases_out, qs_out = [], []
    referenced = set()
    if cases_in is not None:
        if not cases_in and not (isinstance(reason, str) and reason.strip()):
            errs.add('Список "cases" пуст, а "no_cases_reason" не заполнен: объясните, почему кейсов нет.')
        for i, c in enumerate(cases_in, 1):
            w = 'Кейс №%d' % i
            if not isinstance(c, dict):
                errs.add('%s: запись должна быть объектом {...}.' % w)
                continue
            title = c.get('title')
            if isinstance(title, str):
                w = 'Кейс №%d («%s»)' % (i, short(title, 40))
            f = resolve_result(files, c.get('file'))
            if f is None:
                errs.add('%s: файла %r нет среди файлов результатов (путь пишите относительно results). Есть: %s%s.' % (
                    w, c.get('file'), ', '.join(files[:8]), ' …' if len(files) > 8 else ''))
                continue
            referenced.add(f)
            idx = text_index(os.path.join(res_dir, f))
            near = as_int(c.get('line'))
            line = near or 0
            if not isinstance(title, str) or len(ws(title)) < 3:
                errs.add('%s: нет названия (поле "title", не короче 3 знаков).' % w)
                title = ''
            else:
                fd = idx.find(title, near)
                if not fd:
                    errs.add('%s: название не найдено дословно в файле %s. Копируйте как есть.' % (w, f))
                else:
                    line = fd[0] or line
            row = {'own_id': '' if c.get('own_id') is None else str(c.get('own_id')).strip(), 'file': f, 'line': line,
                   'title': ws(title)}
            vr = c.get('variant', '')
            if vr is None:
                vr = ''
            if not isinstance(vr, str):
                errs.add('%s: поле "variant" должно быть строкой (пустой, если набор данных один).' % w)
            elif ws(vr):
                if len(ws(vr)) >= 3 and not idx.find(vr):
                    errs.add('%s: набор данных (variant «%s») не найден дословно в файле %s.' % (w, short(vr, 60), f))
                row['variant'] = ws(vr)
            for key, lab in (('preconditions', 'предусловие'), ('steps', 'шаг'), ('data', 'данные'), ('expected', 'ожидаемое')):
                lst = str_list(c, key, w, errs, '')
                if lst is None:
                    continue
                keep = []
                for j, x in enumerate(lst, 1):
                    if len(ws(x)) < 3:
                        if ws(x):
                            keep.append(ws(x))
                        continue
                    if not idx.find(x):
                        errs.add('%s: %s %d («%s») не найдено дословно в файле %s.' % (w, lab, j, short(x, 60), f))
                    keep.append(ws(x))
                row[key] = keep
            cases_out.append(row)
    for i, q in enumerate(qs_in, 1):
        w = 'Вопрос №%d' % i
        if not isinstance(q, dict):
            errs.add('%s: запись должна быть объектом {...}.' % w)
            continue
        t = q.get('text')
        f = resolve_result(files, q.get('file'))
        if f is None:
            errs.add('%s: файла %r нет среди файлов результатов.' % (w, q.get('file')))
            continue
        referenced.add(f)
        if not isinstance(t, str) or len(ws(t)) < 3:
            errs.add('%s: нет текста (поле "text").' % w)
            continue
        w = 'Вопрос №%d («%s»)' % (i, short(t, 40))
        fd = text_index(os.path.join(res_dir, f)).find(t, as_int(q.get('line')))
        if not fd:
            errs.add('%s: текст не найден дословно в файле %s.' % (w, f))
            continue
        qs_out.append({'file': f, 'line': fd[0] or as_int(q.get('line')) or 0, 'text': ws(t)})
    if errs:
        return errs, None, ''
    for i, c in enumerate(cases_out, 1):
        c['id'] = '%s-C%03d' % (r['prefix'], i)
    for i, q in enumerate(qs_out, 1):
        q['id'] = '%s-Q%02d' % (r['prefix'], i)
    info = 'Принято записей: %d (исходных кейсов: %d), вопросов: %d.' % (len(cases_out), count_source_cases(cases_out), len(qs_out))
    unused = [f for f in files if f not in referenced]
    if unused:
        info += '\nПредупреждение: на эти файлы не ссылается ни один кейс и вопрос (возможно, пропущено): %s' % ', '.join(unused[:8])
    return errs, {'run': r['id'], 'cases': cases_out, 'questions': qs_out,
                  'no_cases_reason': reason if isinstance(reason, str) else ''}, info


def check_map(st, tid, cases, data):
    errs = Errs()
    reqs = get_reqs() or []
    req_ids = {canon(r['id']): r['id'] for r in reqs}
    case_ids = {canon(c['id']): c['id'] for c in cases}
    items = need_list(data, 'items', errs)
    out = {}
    if items is not None:
        for i, it in enumerate(items, 1):
            w = 'Элемент №%d' % i
            if not isinstance(it, dict):
                errs.add('%s: запись должна быть объектом {...}.' % w)
                continue
            raw = it.get('case')
            cid = case_ids.get(canon(raw)) if raw is not None else None
            if cid is None:
                errs.add('%s: кейса %r нет в этой пачке. Номера пачки: %s …' % (w, raw, ', '.join(c['id'] for c in cases[:3])))
                continue
            w = 'Кейс %s' % cid
            if cid in out:
                errs.add('%s: встречается больше одного раза.' % w)
                continue
            reqs_in = it.get('reqs')
            rl = []
            if not isinstance(reqs_in, list):
                errs.add('%s: "reqs" должно быть списком номеров ["R003"] (пустым, если кейс выдуман).' % w)
            else:
                for x in reqs_in:
                    rr = req_ids.get(canon(x)) if isinstance(x, str) else None
                    if rr is None:
                        errs.add('%s: требования %r не существует (есть R001…R%03d).' % (w, x, len(reqs)))
                    elif rr not in rl:
                        rl.append(rr)
                if len(rl) > 5:
                    errs.add('%s: больше пяти требований (%d) — оставьте самые прямые.' % (w, len(rl)))
            ty = canon_type(it.get('type', ''), TYPES) if isinstance(it.get('type'), str) else None
            if ty is None:
                errs.add('%s: type %r недопустим; нужно одно из: %s.' % (w, it.get('type'), ', '.join(TYPES)))
            chk = it.get('check')
            what = expect = data_s = ''
            if not isinstance(chk, dict):
                errs.add('%s: "check" должно быть объектом {"what": …, "data": …, "expect": …}.' % w)
            else:
                what, expect, data_s = chk.get('what'), chk.get('expect'), chk.get('data')
                if not isinstance(what, str) or len(ws(what)) < 5:
                    errs.add('%s: check.what короче 5 знаков или не строка.' % w)
                if not isinstance(expect, str) or len(ws(expect)) < 5:
                    errs.add('%s: check.expect короче 5 знаков или не строка.' % w)
                if not isinstance(data_s, str) or not data_s.strip():
                    errs.add('%s: check.data должно быть строкой; если данных нет — "—".' % w)
            fl = it.get('flags')
            flags = {}
            if not isinstance(fl, dict):
                errs.add('%s: "flags" должно быть объектом с четырьмя полями true/false.' % w)
            else:
                for k in ('invented', 'contradicts', 'unclear', 'no_expectation'):
                    v = fl.get(k)
                    if not isinstance(v, bool):
                        errs.add('%s: flags.%s должно быть true или false (без кавычек), сейчас %r.' % (w, k, v))
                    flags[k] = v is True
            why = it.get('why', '')
            why = why if isinstance(why, str) else ''
            if flags and isinstance(reqs_in, list):
                if not rl and not flags.get('invented'):
                    errs.add('%s: "reqs" пуст, но invented = false. Кейс без требований — это invented = true.' % w)
                if rl and flags.get('invented'):
                    errs.add('%s: invented = true, но "reqs" не пуст. Выдуманный кейс — пустой список требований.' % w)
            if any(flags.values()) and len(ws(why)) < 15:
                errs.add('%s: стоит флаг, но "why" короче 15 знаков — объясните одним-двумя предложениями.' % w)
            dq = it.get('doc_quote', '')
            dq = dq if isinstance(dq, str) else ''
            if flags.get('contradicts'):
                if not dq.strip() or not find_in_docs(st, dq):
                    errs.add('%s: contradicts = true, но doc_quote пуст или не найден в документе дословно.' % w)
            out[cid] = {'reqs': rl, 'type': ty or 'иное', 'check': {'what': ws(what) if isinstance(what, str) else '',
                        'data': ws(data_s) if isinstance(data_s, str) else '', 'expect': ws(expect) if isinstance(expect, str) else ''},
                        'flags': flags or {k: False for k in ('invented', 'contradicts', 'unclear', 'no_expectation')},
                        'why': ws(why), 'doc_quote': ws(dq)}
        miss = [c['id'] for c in cases if c['id'] not in out]
        # пропуски сообщаем только если не было ошибок по самим элементам этих кейсов
        if miss:
            errs.add('Пропущены кейсы пачки (%d): %s.' % (len(miss), ', '.join(miss[:15]) + (' …' if len(miss) > 15 else '')))
    if errs:
        return errs, None, ''
    return errs, {'items': out}, 'Принято кейсов: %d.' % len(out)


def check_pool(st, tid, data):
    errs = Errs()
    plan = read_json(p('tasks', 'pool-plan.json'))
    mp = read_json(p('tasks', tid + '.map.json'))
    if not plan or not mp:
        return errs, None, 'Нет плана пула: выполните next.'
    if plan.get('sig') != pool_sig():
        errs.add('Задание устарело: входные данные изменились. Выполните next — пул будет построен заново.')
        return errs, None, ''
    kmap = mp['k']
    kc = {canon(k): k for k in kmap}
    reqs = {canon(r): r for r in mp['reqs']}
    lst = need_list(data, 'requirements', errs)
    placed = {}
    groups_out = []
    seen_req = set()
    if lst is not None:
        for i, rq in enumerate(lst, 1):
            w = 'Требование-запись №%d' % i
            if not isinstance(rq, dict):
                errs.add('%s: запись должна быть объектом {...}.' % w)
                continue
            rid = reqs.get(canon(rq.get('req', '')))
            if rid is None:
                errs.add('%s: требования %r нет в этой пачке (есть: %s).' % (w, rq.get('req'), ', '.join(mp['reqs'])))
                continue
            w = 'Требование %s' % rid
            if rid in seen_req:
                errs.add('%s: записано дважды; соберите все группы в одну запись.' % w)
                continue
            seen_req.add(rid)
            grs = rq.get('groups')
            if not isinstance(grs, list) or not grs:
                errs.add('%s: "groups" должно быть непустым списком.' % w)
                continue
            for gi, g in enumerate(grs, 1):
                gw = '%s, группа №%d' % (w, gi)
                if not isinstance(g, dict):
                    errs.add('%s: запись должна быть объектом {...}.' % gw)
                    continue
                s = g.get('summary')
                if not isinstance(s, str) or not (15 <= len(ws(s)) <= 300):
                    errs.add('%s: summary %s, нужно 15–300 знаков.' % (gw, 'не строка' if not isinstance(s, str) else '— %d знаков' % len(ws(s))))
                ty = canon_type(g.get('type', ''), TYPES) if isinstance(g.get('type'), str) else None
                if ty is None:
                    errs.add('%s: type %r недопустим; нужно одно из: %s.' % (gw, g.get('type'), ', '.join(TYPES)))
                mem = g.get('members')
                if not isinstance(mem, list) or not mem:
                    errs.add('%s: "members" должно быть непустым списком номеров k.' % gw)
                    continue
                ml = []
                for x in mem:
                    k = kc.get(canon(x)) if isinstance(x, str) else None
                    if k is None:
                        errs.add('%s: номера %r нет в пачке.' % (gw, x))
                        continue
                    if kmap[k]['req'] != rid:
                        errs.add('%s: %s относится к %s, а не к %s.' % (gw, k, kmap[k]['req'], rid))
                        continue
                    if k in placed:
                        errs.add('%s: %s уже стоит в другой группе (%s) — один номер только в одной группе.' % (gw, k, placed[k]))
                        continue
                    placed[k] = 'группа №%d требования %s' % (gi, rid)
                    ml.append(k)
                groups_out.append({'req': rid, 'summary': ws(s) if isinstance(s, str) else '', 'type': ty or 'иное',
                                   'members': ml})
    miss = sorted(k for k in kmap if k not in placed)
    if miss and lst is not None:
        errs.add('Не распределены по группам (%d): %s.' % (len(miss), ', '.join(miss[:25]) + (' …' if len(miss) > 25 else '')))
    for r in mp['reqs']:
        if lst is not None and r not in seen_req:
            errs.add('Требование %s отсутствует в ответе.' % r)
    if errs:
        return errs, None, ''
    counters = {}
    final = []
    for g in groups_out:
        counters[g['req']] = counters.get(g['req'], 0) + 1
        final.append({'id': '%s-P%02d' % (g['req'], counters[g['req']]), 'req': g['req'], 'summary': g['summary'],
                      'type': g['type'], 'members': [{'k': k, 'run': kmap[k]['run'], 'case': kmap[k]['case']} for k in g['members']]})
    return errs, {'groups': final}, 'Принято групп: %d (из %d проверок).' % (len(final), len(kmap))


def check_issues(st, tid, data):
    errs = Errs()
    plan = read_json(p('tasks', 'issues-plan.json'))
    mp = read_json(p('tasks', tid + '.map.json'))
    if not plan or not mp:
        return errs, None, 'Нет плана замечаний: выполните next.'
    if plan.get('sig') != issues_sig():
        errs.add('Задание устарело: входные данные изменились. Выполните next.')
        return errs, None, ''
    qmap = mp['q']
    qc = {canon(k): k for k in qmap}
    lst = need_list(data, 'issues', errs)
    placed = {}
    out = []
    if lst is not None:
        for i, it in enumerate(lst, 1):
            w = 'Замечание №%d' % i
            if not isinstance(it, dict):
                errs.add('%s: запись должна быть объектом {...}.' % w)
                continue
            s = it.get('summary')
            if not isinstance(s, str) or len(ws(s)) < 10:
                errs.add('%s: summary короче 10 знаков или не строка.' % w)
            kd = canon_type(it.get('kind', ''), KINDS) if isinstance(it.get('kind'), str) else None
            if kd is None:
                errs.add('%s: kind %r недопустим; нужно одно из: %s.' % (w, it.get('kind'), ', '.join(KINDS)))
            dq = it.get('doc_quote', '')
            dq = dq if isinstance(dq, str) else ''
            if dq.strip() and not find_in_docs(st, dq):
                errs.add('%s: doc_quote не найден в документе дословно. Скопируйте цитату без изменений или оставьте пустой.' % w)
            ml = []
            mem = it.get('members')
            if not isinstance(mem, list) or not mem:
                errs.add('%s: "members" должно быть непустым списком номеров q.' % w)
                mem = []
            for x in mem:
                q = qc.get(canon(x)) if isinstance(x, str) else None
                if q is None:
                    errs.add('%s: номера %r нет среди вопросов.' % (w, x))
                elif q in placed:
                    errs.add('%s: %s уже стоит в другом месте (%s).' % (w, q, placed[q]))
                else:
                    placed[q] = w
                    ml.append(q)
            out.append({'summary': ws(s) if isinstance(s, str) else '', 'kind': kd or 'иное', 'doc_quote': ws(dq), 'members': ml})
    ni = data.get('not_issues', [])
    nl = []
    if not isinstance(ni, list):
        errs.add('"not_issues" должно быть списком номеров q (может быть пустым).')
        ni = []
    for x in ni:
        q = qc.get(canon(x)) if isinstance(x, str) else None
        if q is None:
            errs.add('not_issues: номера %r нет среди вопросов.' % (x,))
        elif q in placed:
            errs.add('not_issues: %s уже стоит в другом месте (%s).' % (q, placed[q]))
        else:
            placed[q] = 'not_issues'
            nl.append(q)
    miss = sorted(q for q in qmap if q not in placed)
    if miss and lst is not None:
        errs.add('Не размещены вопросы (%d): %s — каждый номер q должен быть ровно в одном месте.' % (len(miss), ', '.join(miss[:25])))
    if errs:
        return errs, None, ''
    start = 0
    for pid in plan['ids']:
        if pid == tid:
            break
        a = accepted(pid)
        if a:
            start += len(a['issues'])
    final = []
    for j, it in enumerate(out, 1):
        it['id'] = 'I%02d' % (start + j)
        it['members'] = [{'q': q, 'run': qmap[q]['run'], 'qid': qmap[q]['qid']} for q in it['members']]
        final.append(it)
    return errs, {'issues': final, 'not_issues': [{'q': q, 'run': qmap[q]['run'], 'qid': qmap[q]['qid']} for q in nl]}, \
        'Принято замечаний: %d, не о документе: %d.' % (len(final), len(nl))


def cmd_check(a):
    st = load_state()
    tid = resolve_task_id(st, a.id)
    if tid is None:
        known = known_task_ids(st)
        print('Задание «%s» пока неизвестно. Известные: %s. Выполните next.' % (a.id, ', '.join(known) or '—'))
        sys.exit(1)
    path = ans_path(st, tid)
    data = load_answer(path)
    info = ''
    if tid == 'requirements':
        errs, res, info = check_requirements(st, data)
    elif tid.startswith('normalize-'):
        m = re.match(r'^normalize-(.+)-(\d+)$', tid)
        run = [r for r in closed_runs(st) if r['letter'] == m.group(1) and r['n'] == int(m.group(2))][0]
        errs, res, info = check_normalize(st, run, data)
    elif tid.startswith('map-'):
        cases = map_batch_cases(st, tid)
        if get_reqs() is None or cases is None:
            die('Не хватает входных данных для %s: выполните next.' % tid)
        errs, res, info = check_map(st, tid, cases, data)
        if res is not None:
            real = {c['id']: c['real'] for c in cases}
            res = {'items': {real[k]: v for k, v in res['items'].items()}}
    elif tid.startswith('pool-'):
        errs, res, info = check_pool(st, tid, data)
    else:
        errs, res, info = check_issues(st, tid, data)
    if errs:
        print('Ответ по заданию %s не принят: ошибок %d.' % (tid, len(errs.items)))
        errs.report()
        print('Исправьте файл %s и выполните проверку ещё раз.' % path)
        sys.exit(1)
    if res is None:
        print(info)
        sys.exit(1)
    write_json(acc_path(tid), res)
    print('Принято: %s. %s' % (tid, info))
    print('Дальше: python %s next' % SELF_PATH)


# ----------------------------------------------------------------------------------------------- sheet / marks


def pool_groups():
    plan = read_json(p('tasks', 'pool-plan.json'))
    groups = []
    if plan:
        for tid in plan['ids']:
            a = accepted(tid)
            if a:
                groups.extend(a['groups'])
    return groups


def issues_list():
    plan = read_json(p('tasks', 'issues-plan.json'))
    out, notiss = [], []
    if plan:
        for tid in plan['ids']:
            a = accepted(tid)
            if a:
                out.extend(a['issues'])
                notiss.extend(a['not_issues'])
    return out, notiss


def gkey(gid):
    m = re.match(r'R(\d+)-P(\d+)', gid)
    return (int(m.group(1)), int(m.group(2))) if m else (10 ** 9, 0)


def parse_marks(path):
    """-> {id: (отметка, текст проверки)}."""
    res = {}
    if not os.path.isfile(path):
        return res
    cur = None
    for line in read_text(path).split('\n'):
        m = re.match(r'^\[([A-Z]\d+(?:-P\d+)?|K-[0-9a-f]{8})\]', line)
        if m:
            cur = m.group(1)
            res[cur] = {'mark': '', 'text': ''}
            continue
        if cur is None:
            continue
        if line.startswith('Проверка:') or line.startswith('Замечание:') or line.startswith('Кейс:'):
            res[cur]['text'] = ws(line.split(':', 1)[1])
        elif line.startswith('по делу:') or line.startswith('судья прав:'):
            v = line.split(':', 1)[1].strip().casefold()
            res[cur]['mark'] = v if v in ('да', 'нет', '?') else ''
    return res


def valid_marks():
    """Только отметки, чей блок совпадает с текущим содержимым пула/замечаний."""
    raw = parse_marks(p('marks.txt'))
    groups = {g['id']: g for g in pool_groups()}
    issues = {i['id']: i for i in issues_list()[0]}
    out, dropped = {}, 0
    for k, v in raw.items():
        if k.startswith('K-'):
            continue
        cur = groups.get(k) or issues.get(k)
        if cur is None or ws(cur['summary']) != v['text']:
            if v['mark']:
                dropped += 1
            continue
        if v['mark']:
            out[k] = v['mark']
    return out, dropped


FLAG_WORDS = [('invented', 'выдуман'), ('contradicts', 'противоречит документу'),
              ('unclear', 'нельзя выполнить без догадок'), ('no_expectation', 'нет проверяемого ожидания')]


def case_kid(cid):
    return 'K-' + hashlib.sha1(cid.encode('utf-8')).hexdigest()[:8]


def judge_line(it):
    fl = [w for k, w in FLAG_WORDS if it['flags'].get(k)]
    if not fl:
        return 'замечаний нет'
    return '%s — %s' % ('; '.join(fl), it.get('why') or '')


def case_sample(st):
    """Выборка кейсов для проверки замечаний судьи; хранится и не меняется, пока не менялись принятые пачки map."""
    items = all_map_items()
    if not items:
        return None
    sig = acc_sig(('map-',))
    old = read_json(p('sheet-cases.json'))
    if old and old.get('sig') == sig:
        return old
    rnd = random.Random(st['seed'] ^ 0xC0DE)
    flagged = sorted(c for c, it in items.items() if any(it['flags'].values()))
    clean = sorted(c for c, it in items.items() if not any(it['flags'].values()))
    rnd.shuffle(flagged)
    rnd.shuffle(clean)
    pick = flagged[:10] + clean[:10]
    rnd.shuffle(pick)
    res = {'sig': sig, 'order': pick, 'kids': {case_kid(c): c for c in pick}}
    write_json(p('sheet-cases.json'), res)
    return res


def case_marks():
    """{номер кейса: отметка} — только для кейсов текущей выборки и при совпадении названия."""
    sample = read_json(p('sheet-cases.json'))
    if not sample or sample.get('sig') != acc_sig(('map-',)):
        return {}
    raw = parse_marks(p('marks.txt'))
    out = {}
    for kid, cid in sample['kids'].items():
        v = raw.get(kid)
        if v and v['mark']:
            out[cid] = v['mark']
    return out


def judge_check_score():
    cm = case_marks()
    items = all_map_items()
    yn = {c: m for c, m in cm.items() if m in ('да', 'нет') and c in items}
    fl = {c: m for c, m in yn.items() if any(items[c]['flags'].values())}
    cl = {c: m for c, m in yn.items() if c not in fl}

    def share(d):
        return (sum(1 for m in d.values() if m == 'да') / len(d)) if d else None
    return {'n': len(yn), 'agree': share(yn), 'flagged_n': len(fl), 'flagged_agree': share(fl),
            'clean_n': len(cl), 'clean_agree': share(cl)}


def cmd_sheet(a):
    st = load_state()
    groups = pool_groups()
    issues, _ = issues_list()
    if not groups and not issues and not all_map_items():
        print('Пул, замечания и разбор кейсов ещё не построены: сначала next/check.')
        return
    old = parse_marks(p('marks.txt'))
    reqs = {r['id']: r for r in (get_reqs() or [])}
    gm = {g['id']: g for g in groups}
    im = {i['id']: i for i in issues}
    keep_g = [k for k, v in old.items() if k in gm and ws(gm[k]['summary']) == v['text']]
    keep_i = [k for k, v in old.items() if k in im and ws(im[k]['summary']) == v['text']]
    lost = [k for k, v in old.items() if v['mark'] and not k.startswith('K-') and k not in keep_g and k not in keep_i]
    if lost and os.path.isfile(p('marks.txt')):
        bak = p('marks.old-%s.txt' % time.strftime('%Y%m%d-%H%M%S'))
        write_text(bak, read_text(p('marks.txt')))
        print('Внимание: %d отметок относились к устаревшему пулу и сброшены; прежний файл сохранён: %s' % (len(lost), bak))
    rnd = random.Random(st['seed'] ^ 0x5A5A)
    rest = [g['id'] for g in groups if g['id'] not in keep_g]
    rnd.shuffle(rest)
    chosen_g = sorted(set(keep_g) | set(rest[:max(0, 40 - len(keep_g))]), key=gkey)
    rest_i = [i['id'] for i in issues if i['id'] not in keep_i]
    rnd.shuffle(rest_i)
    chosen_i = sorted(set(keep_i) | set(rest_i[:max(0, 20 - len(keep_i))]))
    lines = ['# Допишите после «по делу:» одно из: да, нет, ?  (да — проверка осмысленна и относится к требованию)',
             '# Строки «[...]», «Проверка:» и «Замечание:» не меняйте: по ним скрипт узнаёт блок.', '']
    for gid in chosen_g:
        g = gm[gid]
        lines.append('[%s] Требование: %s' % (gid, short(reqs.get(g['req'], {}).get('quote', ''), 250)))
        lines.append('Проверка: %s' % ws(g['summary']))
        lines.append('по делу: %s' % old.get(gid, {}).get('mark', ''))
        lines.append('')
    for iid in chosen_i:
        i = im[iid]
        lines.append('[%s] Место в документе: %s' % (iid, short(i['doc_quote'], 250) if i['doc_quote'] else '—'))
        lines.append('Замечание: %s' % ws(i['summary']))
        lines.append('по делу: %s' % old.get(iid, {}).get('mark', ''))
        lines.append('')
    ncases = 0
    sample = case_sample(st)
    if sample:
        cat, _ = case_catalog(st)
        items = all_map_items()
        lines.append('# ==== Замечания судьи к кейсам ====')
        lines.append('# После «судья прав:» напишите да (замечания судьи верны / кейс без замечаний действительно чист), нет или ?')
        lines.append('')
        for cid in sample['order']:
            if cid not in cat or cid not in items:
                continue
            c, it = cat[cid][1], items[cid]
            kid = case_kid(cid)
            if it['reqs']:
                rq = {r['id']: r for r in (get_reqs() or [])}
                first = rq.get(it['reqs'][0], {})
                reqline = '%s: %s' % (', '.join(it['reqs']), short(first.get('quote', ''), 150))
            else:
                reqline = 'нет'
            lines.append('[%s] Требование: %s' % (kid, reqline))
            lines.append('Кейс: %s' % ws(c['title']))
            lines.append('Ожидается: %s' % short(' / '.join(c['expected']), 300))
            lines.append('Судья: %s' % judge_line(it))
            lines.append('судья прав: %s' % old.get(kid, {}).get('mark', ''))
            lines.append('')
            ncases += 1
    write_text(p('marks.txt'), '\n'.join(lines))
    got, _ = valid_marks()
    cm = case_marks()
    print('Выборка записана: %s (групп пула: %d, замечаний: %d, кейсов для проверки судьи: %d). Уже поставлено отметок: %d, по кейсам: %d.' % (
        p('marks.txt'), len(chosen_g), len(chosen_i), ncases, len(got), len(cm)))
    print('Допишите «да», «нет» или «?» после «по делу:» и выполните report.')


# ----------------------------------------------------------------------------------------------- status


def cmd_status(a):
    st = load_state()
    print('Проект: %s' % st['project'])
    print('Документы: %s' % ', '.join(d['path'] for d in st['docs']))
    print('Прогоны:')
    any_run = False
    for sol in st['solutions']:
        for n in run_dirs(st, sol):
            any_run = True
            b = read_json(run_path(sol, n, 'before.json'), {})
            d = read_json(run_path(sol, n, 'diff.json'))
            if d:
                card = parse_card(run_path(sol, n, 'card.txt'))
                filled = bool(card) and any(card[k] is not None for k, _ in CARD_FIELDS)
                print('  %s (%s) № %d: закрыт, %.1f мин, карточка %s' % (sol['name'], sol['letter'], n, d['minutes'],
                                                                         'заполнена' if filled else 'НЕ заполнена'))
            else:
                print('  %s (%s) № %d: открыт с %s' % (sol['name'], sol['letter'], n, b.get('start', '?')))
    if not any_run:
        print('  прогонов пока нет')
    done, left = [], []
    if get_reqs() is None:
        left.append('requirements')
    else:
        done.append('requirements')
    runs = closed_runs(st)
    for r in runs:
        tid = 'normalize-%s-%d' % (r['letter'], r['n'])
        (done if accepted(tid) else left).append(tid)
    mp = map_plan()['batches']
    if not mp:
        left.append('map-… (после всех normalize)')
    for b in mp:
        (done if accepted(b['id']) else left).append(b['id'])
    for pl in ('pool-plan.json', 'issues-plan.json'):
        plan = read_json(p('tasks', pl))
        if plan:
            for tid in plan['ids']:
                (done if accepted(tid) else left).append(tid)
        else:
            left.append(('pool-… ' if pl.startswith('pool') else 'issues ') + '(будет построено позже)')
    ps = pool_state()
    for w in completeness_warnings(st):
        print('ВНИМАНИЕ: ' + w)
    print('Задания судье: сделано %d, осталось %d.' % (len(done), len(left)))
    if left:
        print('  осталось: ' + ', '.join(left[:12]) + (' …' if len(left) > 12 else ''))
    if ps == 'stale':
        print('  Пул устарел (появились новые данные) — выполните next.')
    marks, dropped = valid_marks()
    print('Отметки человека: %s' % ('%d (по группам и замечаниям)' % len(marks) if marks else 'нет'))
    cm = case_marks()
    print('Отметки по замечаниям судьи к кейсам: %d (да/нет: %d)' % (len(cm), sum(1 for m in cm.values() if m in ('да', 'нет'))))
    if dropped:
        print('  отметок от устаревшего пула: %d (не учитываются)' % dropped)


# ----------------------------------------------------------------------------------------------- анализ


METRICS = [
    ('S1', 'Сила', 'S1 доля групп пула, покрытых решением', 'pct'),
    ('S2', 'Сила', 'S2 то же среди групп, отмеченных человеком «да»', 'pct'),
    ('S3', 'Сила', 'S3 доля требований хотя бы с одним кейсом', 'pct'),
    ('S4', 'Сила', 'S4 групп пула на покрытое требование', 'num'),
    ('S5', 'Сила', 'S5 групп, покрытых только этим решением', 'int'),
    ('S6', 'Сила', 'S6 групп, покрытых двумя и более другими, но не этим', 'int'),
    ('S8', 'Сила', 'S8 покрытие, усреднённое по требованиям', 'pct'),
] + [('S7:' + t, 'Сила', 'S7 покрытие типа «%s»' % t, 'pct') for t in TYPES] + [
    ('T0', 'Точность', 'T0 доля кейсов хотя бы с одним замечанием судьи', 'pct'),
    ('T1', 'Точность', 'T1 доля кейсов invented', 'pct'),
    ('T2', 'Точность', 'T2 доля кейсов contradicts', 'pct'),
    ('T3', 'Точность', 'T3 доля кейсов unclear', 'pct'),
    ('T4', 'Точность', 'T4 доля кейсов no_expectation', 'pct'),
    ('T5', 'Точность', 'T5 доля повторов', 'pct'),
    ('T6', 'Точность', 'T6 доля «да» среди отмеченных групп решения', 'pct'),
    ('cases', 'Состав', 'число кейсов', 'int'),
    ('V1', 'Состав', 'V1 исходных кейсов (как написано решением)', 'int'),
] + [('C:' + t, 'Состав', 'доля кейсов типа «%s»' % t, 'pct') for t in TYPES] + [
    ('steps', 'Состав', 'шагов на кейс', 'num'),
    ('expected', 'Состав', 'ожидаемых на кейс', 'num'),
    ('gpc', 'Состав', 'групп пула на кейс', 'num'),
    ('questions', 'Документ', 'вопросов', 'int'),
    ('issues', 'Документ', 'различных замечаний', 'int'),
    ('issues_only', 'Документ', 'замечаний только у этого решения', 'int'),
] + [('K:' + k, 'Документ', 'замечаний вида «%s»' % k, 'int') for k in KINDS] + [
    ('not_issues', 'Документ', 'вопросов не о документе', 'int'),
    ('issues_yes', 'Документ', 'доля «да» у человека по замечаниям', 'pct'),
    ('tests', 'Автотесты', 'тестовых функций', 'int'),
    ('asserts', 'Автотесты', 'проверок на тест', 'num'),
    ('no_assert', 'Автотесты', 'тестов без проверок', 'int'),
    ('secrets', 'Автотесты', 'мест, похожих на пароль в коде', 'int'),
    ('j_total', 'Автотесты', 'junit: всего', 'int'),
    ('j_passed', 'Автотесты', 'junit: прошло', 'int'),
    ('j_failed', 'Автотесты', 'junit: упало', 'int'),
    ('j_errors', 'Автотесты', 'junit: ошибок', 'int'),
    ('f_defect', 'Автотесты', 'упавших: дефект', 'int'),
    ('f_test', 'Автотесты', 'упавших: ошибка теста', 'int'),
    ('f_env', 'Автотесты', 'упавших: среда', 'int'),
    ('minutes', 'Процесс', 'минут прогона', 'num'),
    ('card_confirm', 'Процесс', 'подтверждений', 'int'),
    ('card_questions', 'Процесс', 'вопросов решения (карточка)', 'int'),
    ('card_nodata', 'Процесс', 'из них «данных нет»', 'int'),
    ('card_manual', 'Процесс', 'ручных вмешательств', 'int'),
    ('card_restarts', 'Процесс', 'остановок и перезапусков', 'int'),
    ('card_self', 'Процесс', 'завершилось само (1 да / 0 нет)', 'int'),
    ('new_files', 'Процесс', 'новых файлов', 'int'),
    ('changed_existing', 'Процесс', 'изменено существовавших', 'int'),
    ('deleted', 'Процесс', 'удалено', 'int'),
    ('changed_code', 'Процесс', 'из изменённых — файлов кода', 'int'),
]


def jaccard(a, b):
    u = a | b
    return (len(a & b) / len(u)) if u else None


def analyze(st):
    A = {'warnings': []}
    reqs = get_reqs() or []
    A['reqs'] = reqs
    reqd = {r['id']: r for r in reqs}
    runs = []
    ALLITEMS = all_map_items()
    for r in closed_runs(st):
        rec = dict(r)
        rec['diff'] = read_json(run_path(r['sol'], r['n'], 'diff.json'), {})
        rec['card'] = parse_card(run_path(r['sol'], r['n'], 'card.txt'))
        rec['auto'] = read_json(run_path(r['sol'], r['n'], 'autotests.json'))
        rec['junit'] = read_json(run_path(r['sol'], r['n'], 'junit.json'))
        fp = run_path(r['sol'], r['n'], 'failures.txt')
        rec['failures'] = parse_failures(fp) if os.path.isfile(fp) else None
        nm = get_norm(r)
        rec['cases'] = nm['cases'] if nm else None
        rec['questions'] = nm['questions'] if nm else []
        mp = {c['id']: ALLITEMS[c['id']] for c in (rec['cases'] or []) if c['id'] in ALLITEMS}
        rec['map'] = mp
        rec['map_ok'] = rec['cases'] is not None and len(mp) == len(rec['cases'])
        runs.append(rec)
    A['runs'] = runs
    groups = pool_groups()
    A['pool_state'] = pool_state()
    A['warnings'].extend(completeness_warnings(st))
    if A['pool_state'] == 'stale':
        A['warnings'].append('Пул устарел: появились новые данные после его построения (выполните next).')
    if A['pool_state'] == 'none':
        A['warnings'].append('Общий пул не построен — показатели силы: нет данных.')
    marks, dropped = valid_marks()
    A['marks'] = marks
    A['marks_dropped'] = dropped
    gd = {g['id']: g for g in groups}
    cov_run = {r['id']: set() for r in runs}
    for g in groups:
        for m in g['members']:
            if m['run'] in cov_run:
                cov_run[m['run']].add(g['id'])
    sols = [s for s in st['solutions'] if any(r['letter'] == s['letter'] for r in runs)]
    # сравнение между решениями — по первым K прогонам с полным разбором у каждого решения
    full = {s['letter']: sorted([r for r in runs if r['letter'] == s['letter'] and r['map_ok']], key=lambda x: x['n']) for s in sols}
    counts = [len(v) for v in full.values() if v]
    K = min(counts) if counts else 0
    A['K'] = K
    used_runs = {l: [r['id'] for r in v[:K]] for l, v in full.items()}
    A['used_runs'] = used_runs
    used_ids = {i for v in used_runs.values() for i in v}
    if counts and max(counts) != K:
        A['warnings'].append('У решений разное число прогонов (от %d до %d). Сравнение между решениями посчитано по одинаковому числу прогонов каждого — %d (первые по порядку); '
                             'остальные прогоны учтены только в разбросе.' % (K, max(counts), K))
    cov_sol = {s['letter']: set().union(*([cov_run[i] for i in used_runs[s['letter']]] or [set()])) for s in sols}
    cov_by_group = {g['id']: {l for l, c in cov_sol.items() if g['id'] in c} for g in groups}
    issues, notiss = issues_list()
    A.update(groups=groups, issues=issues, not_issues=notiss, cov_run=cov_run, cov_sol=cov_sol, sols=sols,
             cov_by_group=cov_by_group)
    N = len(groups)
    nreq = len(reqs)
    # требования <- кейсы
    req_cases = {r['id']: {} for r in reqs}
    for rec in runs:
        if rec['id'] not in used_ids:
            continue
        for cid, it in rec['map'].items():
            for rq in it['reqs']:
                req_cases.setdefault(rq, {}).setdefault(rec['letter'], set()).add(cid)
    A['req_cases'] = req_cases
    issue_letters = {}
    for it in issues:
        issue_letters[it['id']] = {m['run'].split('-')[0] for m in it['members'] if m['run'] in used_ids}
    A['issue_letters'] = issue_letters

    def run_metrics(rec):
        m = {k: None for k, _, _, _ in METRICS}
        L = rec['letter']
        cov = cov_run[rec['id']]
        if N:
            m['S1'] = len(cov) / N
            per_req = {}
            for g in groups:
                per_req.setdefault(g['req'], []).append(g['id'] in cov)
            m['S8'] = (sum(sum(v) / len(v) for v in per_req.values()) / len(per_req)) if per_req else None
            yes = [g for g in groups if marks.get(g['id']) == 'да']
            if yes:
                m['S2'] = sum(1 for g in yes if g['id'] in cov) / len(yes)
            reqs_cov = {gd[g]['req'] for g in cov}
            m['S4'] = (len(cov) / len(reqs_cov)) if reqs_cov else None
            m['S5'] = sum(1 for g in cov if not (cov_by_group[g] - {L}))
            m['S6'] = sum(1 for g in groups if g['id'] not in cov and len(cov_by_group[g['id']] - {L}) >= 2)
            for t in TYPES:
                tot = [g for g in groups if g['type'] == t]
                if tot:
                    m['S7:' + t] = sum(1 for g in tot if g['id'] in cov) / len(tot)
            tm = [gd[g]['id'] for g in cov if marks.get(g) in ('да', 'нет')]
            if tm:
                m['T6'] = sum(1 for g in tm if marks[g] == 'да') / len(tm)
            pairs = sum(1 for g in groups for mm in g['members'] if mm['run'] == rec['id'])
            if pairs:
                m['T5'] = (pairs - len(cov)) / pairs
        cases = rec['cases']
        if cases is not None:
            m['cases'] = len(cases)
            m['V1'] = count_source_cases(cases)
            if cases:
                m['steps'] = sum(len(c['steps']) for c in cases) / len(cases)
                m['expected'] = sum(len(c['expected']) for c in cases) / len(cases)
                if N:
                    m['gpc'] = len(cov) / len(cases)
            mapped = [rec['map'][c['id']] for c in cases if c['id'] in rec['map']]
            if mapped:
                m['T0'] = sum(1 for x in mapped if any(x['flags'].values())) / len(mapped)
                for k, key in (('T1', 'invented'), ('T2', 'contradicts'), ('T3', 'unclear'), ('T4', 'no_expectation')):
                    m[k] = sum(1 for x in mapped if x['flags'].get(key)) / len(mapped)
                for t in TYPES:
                    m['C:' + t] = sum(1 for x in mapped if x['type'] == t) / len(mapped)
            if nreq and rec['map_ok']:
                m['S3'] = len({rq for it in rec['map'].values() for rq in it['reqs']}) / nreq
            m['questions'] = len(rec['questions'])
        if issues:
            mine = [i for i in issues if any(x['run'] == rec['id'] for x in i['members'])]
            m['issues'] = len(mine)
            m['issues_only'] = sum(1 for i in mine if issue_letters[i['id']] == {L})
            for k in KINDS:
                m['K:' + k] = sum(1 for i in mine if i['kind'] == k)
            m['not_issues'] = sum(1 for x in notiss if x['run'] == rec['id'])
            mk = [marks[i['id']] for i in mine if marks.get(i['id']) in ('да', 'нет')]
            if mk:
                m['issues_yes'] = sum(1 for x in mk if x == 'да') / len(mk)
        au = rec['auto']
        if au:
            m['tests'] = au['tests_total']
            m['asserts'] = (au['asserts_total'] / au['tests_total']) if au['tests_total'] else None
            m['no_assert'] = au['without_asserts']
            m['secrets'] = au['secrets']
        ju = rec['junit']
        if ju:
            m['j_total'], m['j_passed'], m['j_failed'], m['j_errors'] = ju['total'], ju['passed'], ju['failed'], ju['errors']
        if rec['failures'] is not None:
            fv = list(rec['failures'].values())
            m['f_defect'] = sum(1 for x in fv if x.casefold() == 'дефект')
            m['f_test'] = sum(1 for x in fv if x.casefold() == 'тест')
            m['f_env'] = sum(1 for x in fv if x.casefold() == 'среда')
        d = rec['diff']
        m['minutes'] = d.get('minutes')
        m['new_files'] = len(d.get('new', []))
        m['changed_existing'] = len(d.get('changed', []))
        m['deleted'] = len(d.get('deleted', []))
        m['changed_code'] = sum(1 for f in d.get('changed', []) if os.path.splitext(f)[1].lower() in CODE_EXT)
        if rec['card']:
            for key in ('confirm', 'questions', 'nodata', 'manual', 'restarts', 'self'):
                m['card_' + key] = rec['card'][key]
        return m

    runm = {rec['id']: run_metrics(rec) for rec in runs}
    A['runm'] = runm
    agg = {}
    for s in sols:
        L = s['letter']
        ids = [r['id'] for r in runs if r['letter'] == L]
        agg[L] = {}
        for k, _, _, _ in METRICS:
            vals = [runm[i][k] for i in ids if runm[i][k] is not None]
            agg[L][k] = {'med': med(vals), 'min': min(vals) if vals else None, 'max': max(vals) if vals else None, 'n': len(vals)}
    A['agg'] = agg
    # повторяемость
    rep = {}
    for s in sols:
        L = s['letter']
        rr = [r for r in runs if r['letter'] == L]
        if len(rr) < 2:
            continue
        sets = [cov_run[r['id']] for r in rr]
        js = [jaccard(sets[i], sets[j]) for i in range(len(sets)) for j in range(i + 1, len(sets))]
        js = [x for x in js if x is not None]
        s1 = [runm[r['id']]['S1'] for r in rr if runm[r['id']]['S1'] is not None]
        cs = [runm[r['id']]['cases'] for r in rr if runm[r['id']]['cases'] is not None]
        union = set().union(*sets)
        allr = set.intersection(*sets) if sets else set()
        rep[L] = {'jaccard': (sum(js) / len(js)) if js else None, 's1_range': (max(s1) - min(s1)) if s1 else None,
                  'cases_range': (max(cs) - min(cs)) if cs else None,
                  'all_runs': (len(allr) / len(union)) if union else None, 'runs': len(rr)}
    A['rep'] = rep
    # между решениями
    letters = [s['letter'] for s in sols]
    jac = [[jaccard(cov_sol[a], cov_sol[b]) for b in letters] for a in letters]
    pair = [[((len(cov_sol[a] | cov_sol[b]) / N) if N else None) for b in letters] for a in letters]
    indist, any_rep = [], any(l in rep for l in letters)
    for i, a in enumerate(letters):
        for j in range(i + 1, len(letters)):
            b = letters[j]
            sa, sb = agg[a]['S1']['med'], agg[b]['S1']['med']
            if sa is None or sb is None:
                continue
            ra = (rep[a]['s1_range'] or 0) if a in rep else 0
            rb = (rep[b]['s1_range'] or 0) if b in rep else 0
            thr = max(ra, rb) if (a in rep or b in rep) else 0.05
            if abs(sa - sb) <= thr:
                indist.append([a, b])
    A['between'] = {'letters': letters, 'jaccard': jac, 'pair_cov': pair, 'indist': indist, 'any_repeat': any_rep, 'runs_used': K,
                    'rank_s8': rank_of({l: agg[l]['S8']['med'] for l in letters})}
    # только одно / упущено
    only = {}
    for s in sols:
        L = s['letter']
        only[L] = {'only': sorted([g['id'] for g in groups if cov_by_group[g['id']] == {L}], key=gkey),
                   'missed': sorted([g['id'] for g in groups if L not in cov_by_group[g['id']] and cov_by_group[g['id']]], key=gkey)}
    A['only'] = only
    A['hard'] = {'none': [r['id'] for r in reqs if not req_cases.get(r['id'])],
                 'single': [[r['id'], list(req_cases[r['id']].keys())[0]] for r in reqs if len(req_cases.get(r['id'], {})) == 1]}
    A['judge_check'] = judge_check_score()
    return A


def fmt_val(v, kind):
    if v is None:
        return 'нет данных'
    if kind == 'pct':
        return '%.1f%%' % (v * 100)
    if kind == 'int':
        return ('%d' % v) if float(v).is_integer() else '%.1f' % v
    return '%.2f' % v


def fmt_agg(g, kind):
    if g is None or g['med'] is None:
        return 'нет данных'
    s = fmt_val(g['med'], kind)
    if g['n'] >= 2 and (g['min'] != g['max']):
        s += ' (%s–%s)' % (fmt_val(g['min'], kind), fmt_val(g['max'], kind))
    return s


def write_result_md(st, A):
    lines = ['# Результаты динамического бенчмарка', '']
    sols = A['sols']
    letters = [s['letter'] for s in sols]
    lines.append('Дата: %s' % datetime.date.today().isoformat())
    lines.append('')
    lines.append('| Показатель | Значение |')
    lines.append('|---|---|')
    lines.append('| требований | %d |' % len(A['reqs']))
    lines.append('| групп пула | %d |' % len(A['groups']))
    lines.append('| решений | %d |' % len(sols))
    lines.append('| закрытых прогонов | %d |' % len(A['runs']))
    lines.append('| отметок человека | %d |' % len(A['marks']))
    lines.append('| замечаний к документу | %d |' % len(A['issues']))
    lines.append('| число прогонов на решение в сравнении между решениями (K) | %d |' % A['K'])
    jc = A['judge_check']
    lines.append('| кейсов проверено человеком (замечания судьи) | %d |' % jc['n'])
    lines.append('| доля «да» по всем проверенным кейсам | %s |' % fmt_val(jc['agree'], 'pct'))
    lines.append('| проверено кейсов с замечаниями судьи / доля «да» | %d / %s |' % (jc['flagged_n'], fmt_val(jc['flagged_agree'], 'pct')))
    lines.append('| проверено кейсов без замечаний / доля «да» | %d / %s |' % (jc['clean_n'], fmt_val(jc['clean_agree'], 'pct')))
    lines.append('| состояние пула | %s |' % {'ok': 'актуален', 'stale': 'устарел', 'none': 'нет данных'}[A['pool_state']])
    lines.append('')
    lines.append('В ячейках: медиана по прогонам решения, в скобках минимум–максимум (если прогонов два и больше). «нет данных» — показатель не вычислен.')
    lines.append('')
    sections = []
    for k, sec, lab, kind in METRICS:
        if sec not in sections:
            sections.append(sec)
    for sec in sections:
        lines.append('## %s' % sec)
        lines.append('')
        lines.append('| Показатель | ' + ' | '.join(letters) + ' |')
        lines.append('|---|' + '---|' * len(letters))
        for k, s2, lab, kind in METRICS:
            if s2 != sec:
                continue
            lines.append('| %s | ' % lab + ' | '.join(fmt_agg(A['agg'][l][k], kind) for l in letters) + ' |')
        lines.append('')
    lines.append('## Повторяемость')
    lines.append('')
    if A['rep']:
        lines.append('| Показатель | ' + ' | '.join(l for l in letters if l in A['rep']) + ' |')
        lines.append('|---|' + '---|' * len([l for l in letters if l in A['rep']]))
        for key, lab, kind in (('runs', 'прогонов', 'int'), ('jaccard', 'среднее попарное пересечение покрытых групп', 'pct'),
                               ('s1_range', 'размах S1', 'pct'), ('cases_range', 'размах числа кейсов', 'int'),
                               ('all_runs', 'доля групп, покрытых во всех прогонах (от объединения)', 'pct')):
            lines.append('| %s | ' % lab + ' | '.join(fmt_val(A['rep'][l][key], kind) for l in letters if l in A['rep']) + ' |')
    else:
        lines.append('Повторов (двух и более прогонов у решения) нет.')
    lines.append('')
    b = A['between']
    lines.append('## Между решениями')
    lines.append('')
    lines.append('Пересечение покрытых групп (Жаккар):')
    lines.append('')
    lines.append('| | ' + ' | '.join(letters) + ' |')
    lines.append('|---|' + '---|' * len(letters))
    for i, l in enumerate(letters):
        lines.append('| %s | ' % l + ' | '.join(fmt_val(x, 'pct') for x in b['jaccard'][i]) + ' |')
    lines.append('')
    lines.append('Доля пула, покрытая парой решений вместе:')
    lines.append('')
    lines.append('| | ' + ' | '.join(letters) + ' |')
    lines.append('|---|' + '---|' * len(letters))
    for i, l in enumerate(letters):
        lines.append('| %s | ' % l + ' | '.join(fmt_val(x, 'pct') for x in b['pair_cov'][i]) + ' |')
    lines.append('')
    if b['any_repeat']:
        lines.append('Не различимо (разница S1 не больше наибольшего размаха S1 этих двух): ' +
                     (', '.join('%s–%s' % tuple(x) for x in b['indist']) or 'таких пар нет') + '.')
    else:
        lines.append('Повторов нет, разницу меньше 5 п. п. различием не считать. Пары с разницей S1 меньше 5 п. п.: ' +
                     (', '.join('%s–%s' % tuple(x) for x in b['indist']) or 'таких пар нет') + '.')
    lines.append('')
    lines.append('## Трудные требования')
    lines.append('')
    lines.append('| Показатель | Число |')
    lines.append('|---|---|')
    lines.append('| требований без кейсов ни у кого | %d |' % len(A['hard']['none']))
    lines.append('| требований, покрытых только одним решением | %d |' % len(A['hard']['single']))
    for l in letters:
        lines.append('| из них только у %s | %d |' % (l, sum(1 for _, x in A['hard']['single'] if x == l)))
    lines.append('')
    write_text(p('RESULT.md'), '\n'.join(lines))


# ----------------------------------------------------------------------------------------------- report.html


def build_report_data(st, A):
    sols = A['sols']
    groups = A['groups']
    runs = A['runs']
    reqs = A['reqs']
    cases_of = {}
    for rec in runs:
        for c in rec['cases'] or []:
            cases_of[c['id']] = (rec, c)
    D = {'meta': {'date': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'), 'docs': [d['path'] for d in st['docs']],
                  'n_reqs': len(reqs), 'n_sols': len(sols), 'n_runs': len(runs), 'n_groups': len(groups),
                  'n_marks': len(A['marks']), 'pool_state': A['pool_state'], 'warnings': A['warnings'],
                  'judge_check': A['judge_check'], 'runs_used': A['K']},
         'sols': [{'letter': s['letter'], 'name': s['name']} for s in sols],
         'metrics': [{'key': k, 'section': sec, 'label': lab, 'fmt': kind} for k, sec, lab, kind in METRICS],
         'types': TYPES, 'kinds': KINDS, 'agg': A['agg'], 'runm': A['runm'], 'rep': A['rep'], 'between': A['between'],
         'hard': A['hard'], 'only': A['only']}
    D['reqs'] = [{'id': r['id'], 'title': r['title'], 'quote': r['quote'], 'doc': r['doc'], 'line': r['line'],
                  'doc_id': r['doc_id'], 'cases': {l: len(v) for l, v in A['req_cases'].get(r['id'], {}).items()}} for r in reqs]
    gl = []
    for g in groups:
        cs = {}
        for m in g['members']:
            if m['case'] in cases_of:
                rec, c = cases_of[m['case']]
                cs.setdefault(rec['letter'], []).append({'id': c['id'], 'run': rec['id'], 'title': c['title'], 'expected': c['expected']})
        gl.append({'id': g['id'], 'req': g['req'], 'type': g['type'], 'summary': g['summary'],
                   'cov': sorted(A['cov_by_group'][g['id']]), 'mark': A['marks'].get(g['id'], ''), 'cases': cs})
    D['groups'] = gl
    ex = {}
    for s in sols:
        L = s['letter']
        lst = []
        for rec in runs:
            if rec['letter'] != L:
                continue
            for c in rec['cases'] or []:
                it = rec['map'].get(c['id'])
                if not it:
                    continue
                for flag in ('contradicts', 'invented', 'unclear', 'no_expectation'):
                    if it['flags'].get(flag):
                        lst.append({'flag': flag, 'case': c['id'], 'title': c['title'], 'why': it['why']})
                        break
        by_flag = {}
        for x in lst:
            by_flag.setdefault(x['flag'], []).append(x)
        pick = []
        i = 0
        while len(pick) < 3 and any(by_flag.values()):
            for fl in list(by_flag):
                if by_flag[fl] and len(pick) < 3:
                    pick.append(by_flag[fl].pop(0))
            i += 1
        ex[L] = pick
    D['examples'] = ex
    D['issues'] = [{'id': i['id'], 'summary': i['summary'], 'kind': i['kind'], 'quote': i['doc_quote'],
                    'letters': sorted(A['issue_letters'][i['id']]), 'mark': A['marks'].get(i['id'], '')} for i in A['issues']]
    D['runs'] = []
    for rec in runs:
        d = rec['diff']
        D['runs'].append({'id': rec['id'], 'letter': rec['letter'], 'n': rec['n'], 'minutes': d.get('minutes'),
                          'task': (read_json(run_path(rec['sol'], rec['n'], 'before.json'), {}) or {}).get('task', ''),
                          'card': rec['card'], 'new': len(d.get('new', [])), 'moved': len(d.get('moved', [])),
                          'changed': d.get('changed', []), 'deleted': d.get('deleted', []),
                          'auto': ({'tests': rec['auto']['tests_total'], 'asserts': rec['auto']['asserts_total'],
                                    'none': rec['auto']['without_asserts'], 'secrets': rec['auto']['secrets']} if rec['auto'] else None),
                          'junit': rec['junit'], 'fail_reasons': list(rec['failures'].values()) if rec['failures'] is not None else None,
                          'cases': [{'id': c['id'], 'title': c['title'], 'type': (rec['map'].get(c['id']) or {}).get('type', ''),
                                     'reqs': (rec['map'].get(c['id']) or {}).get('reqs', [])} for c in (rec['cases'] or [])]})
    sp = {}
    for s in sols:
        L = s['letter']
        strong, weak = [], []
        for r in reqs:
            gs = [g for g in groups if g['req'] == r['id']]
            if not gs:
                continue
            c = sum(1 for g in gs if L in A['cov_by_group'][g['id']])
            if c == len(gs):
                strong.append(r['id'])
            elif c == 0 and any(A['cov_by_group'][g['id']] for g in gs):
                weak.append(r['id'])
        sp[L] = {'strong': strong, 'weak': weak}
    D['solpage'] = sp
    return D


def json_for_html(obj):
    s = json.dumps(obj, ensure_ascii=True, separators=(',', ':'))
    return s.replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')


HTML_TEMPLATE = r'''<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><title>Сравнение решений на одних требованиях</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
/* Раскладка: липкая шапка с оглавлением; сверху вывод и таблица лиги; ниже главы с номерами, в каждой — панели с графиками. */
:root{color-scheme:light;--page:#f3f5f8;--surface:#ffffff;--surface2:#eef1f6;--ink:#131922;--ink2:#566170;--ink3:#8791a0;--grid:#e4e8ef;--axis:#c2c9d4;
--border:#dde2ea;--series:#257de0;--soft:#e9f1fd;--mute:#c9ced8;--neg:#e0524b;--c1:#257de0;--c2:#f47230;--c3:#00b894;--c4:#f2a600;
--q1:#cce3fd;--q2:#9dc8f7;--q3:#6aabf1;--q4:#338ced;--q5:#1b64be;--qa:#131922;--qb:#131922;--qc:#ffffff}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){color-scheme:dark;--page:#0d1014;--surface:#171b21;--surface2:#222831;--ink:#eceff3;--ink2:#a1abb8;--ink3:#737d8b;
--grid:#2a313b;--axis:#444d59;--border:#2a313b;--series:#338ced;--soft:#17283f;--mute:#465060;--neg:#eb6263;--c1:#338ced;--c2:#e76624;--c3:#00a888;--c4:#d28e05;
--q1:#0e3d7e;--q2:#1757ac;--q3:#2370cd;--q4:#338ced;--q5:#84b9f3;--qa:#ffffff;--qb:#0b0b0b;--qc:#0b0b0b}}
:root[data-theme="dark"]{color-scheme:dark;--page:#0d1014;--surface:#171b21;--surface2:#222831;--ink:#eceff3;--ink2:#a1abb8;--ink3:#737d8b;
--grid:#2a313b;--axis:#444d59;--border:#2a313b;--series:#338ced;--soft:#17283f;--mute:#465060;--neg:#eb6263;--c1:#338ced;--c2:#e76624;--c3:#00a888;--c4:#d28e05;
--q1:#0e3d7e;--q2:#1757ac;--q3:#2370cd;--q4:#338ced;--q5:#84b9f3;--qa:#ffffff;--qb:#0b0b0b;--qc:#0b0b0b}
:root{--shadow:0 1px 2px rgba(16,24,40,.05),0 4px 14px rgba(16,24,40,.05)}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--shadow:none}}
:root[data-theme="dark"]{--shadow:none}
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:64px}
body{margin:0;background:var(--page);color:var(--ink);font:14.5px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;-webkit-font-smoothing:antialiased}
h1,h2,h3{margin:0;text-wrap:balance;font-weight:650;letter-spacing:-.01em}
header{position:sticky;top:0;z-index:20;background:var(--surface);border-bottom:1px solid var(--border);padding:8px 28px;display:flex;flex-wrap:wrap;gap:6px 22px;align-items:center}
header b{font-size:14.5px;font-weight:650;white-space:nowrap;display:flex;align-items:center}
header b:before{content:"";width:11px;height:11px;border-radius:3px;background:var(--series);margin-right:10px}
nav{display:flex;flex-wrap:wrap;gap:2px;flex:1}
nav a{color:var(--ink2);text-decoration:none;font-size:13px;padding:5px 10px;border-radius:6px}nav a:hover{background:var(--surface2);color:var(--ink)}
.ctl{display:flex;gap:8px;align-items:center;font-size:13px;color:var(--ink2)}
.seg{display:inline-flex;background:var(--surface2);border-radius:8px;padding:2px}
.seg button{border:0;background:transparent;color:var(--ink2);padding:4px 11px;font:inherit;font-size:13px;border-radius:6px;cursor:pointer}
.seg button.on{background:var(--surface);color:var(--ink);box-shadow:0 0 0 1px var(--border)}
select{font:inherit;font-size:13px;color:var(--ink);background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:5px 8px;max-width:240px}
button:focus-visible,select:focus-visible,a:focus-visible,[tabindex]:focus-visible{outline:2px solid var(--series);outline-offset:2px}
main{max-width:1200px;margin:0 auto;padding:28px 28px 90px}
.warn{border-left:3px solid var(--c4);padding:8px 12px;background:var(--surface);border-radius:0 8px 8px 0;margin:0 0 14px;font-size:13.5px}
.hero{display:grid;grid-template-columns:minmax(330px,5fr) minmax(540px,8fr);gap:24px;align-items:start}
.hero.big{grid-template-columns:1fr}
@media (max-width:1040px){.hero{grid-template-columns:1fr}}
.lead{padding:10px 6px}.lead h1{font-size:31px;line-height:1.14;margin-bottom:18px;letter-spacing:-.02em}
.meta{color:var(--ink3);font-size:12.5px;margin:18px 0 0}
.stats{display:flex;flex-wrap:wrap;row-gap:10px;margin:0 0 26px}.stats div{padding:0 14px;border-left:1px solid var(--border)}.stats div:first-child{padding-left:0;border-left:0}
.stats b{display:block;font-size:21px;font-weight:650;line-height:1.2}.stats span{font-size:12px;color:var(--ink2)}
.fig{display:flex;align-items:baseline;gap:14px;margin:0 0 4px}.fig b{white-space:nowrap;flex:none;font-size:64px;line-height:1;font-weight:650;letter-spacing:-.035em;color:var(--series)}
.fig span{color:var(--ink2);font-size:13.5px;max-width:230px;line-height:1.35}
.find{list-style:none;margin:22px 0 0;padding:0;display:grid;gap:11px}
.find li{display:grid;grid-template-columns:78px 1fr;gap:12px;font-size:14.5px;line-height:1.45;align-items:start}
.find li i{font-style:normal;font-size:11.5px;line-height:20px;text-align:center;border-radius:6px;background:var(--soft);color:var(--ink);margin-top:1px}
.find li.c{color:var(--ink2)}.find li.c i{background:var(--surface2);color:var(--ink2)}
.panel{background:var(--surface);border:1px solid var(--border);border-radius:14px;padding:20px 22px;min-width:0;box-shadow:var(--shadow)}
.panel h3{font-size:15px;margin:0 0 3px}.sub{color:var(--ink2);font-size:13px;margin:0 0 14px;max-width:70ch}
.note{color:var(--ink2);font-size:13px;margin:12px 0 0;max-width:80ch}
.lg{display:grid;font-size:13.5px;align-items:center;column-gap:10px;overflow-x:auto}
.lg .h{color:var(--ink3);font-size:12px;padding:0 0 8px;line-height:1.25;align-self:end}
.lg .r{display:contents;cursor:pointer}
.lg .r>div{padding:8px 0;border-top:1px solid var(--grid);height:100%;display:flex;align-items:center;min-width:0}
.lg .r:hover>div{background:var(--surface2)}.lg .r.f>div{background:var(--soft)}.lg .r>div:first-child{padding-left:6px;border-radius:8px 0 0 8px}.lg .r>div:last-child{padding-right:6px;border-radius:0 8px 8px 0}
.lg .r.top .rk{color:var(--ink);font-weight:650}.lg .r.top .t{font-weight:650}
.lg .n{font-variant-numeric:tabular-nums;justify-content:flex-end}.lg .rk{color:var(--ink3);font-variant-numeric:tabular-nums}
.nm{display:flex;align-items:center;gap:8px;min-width:0}.nm span.t{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:550}
.bdg{display:inline-flex;align-items:center;justify-content:center;min-width:22px;height:22px;padding:0 5px;border-radius:6px;background:var(--surface2);color:var(--ink);font-size:12px;font-weight:650;flex:none}
.bdg.f{background:var(--series);color:#fff}
.pill{display:inline-block;border-radius:10px;padding:0 7px;font-size:11.5px;line-height:18px;background:var(--surface2);color:var(--ink2);white-space:nowrap}
.cb{display:grid;grid-template-columns:1fr 46px;gap:10px;align-items:center;width:100%}
.ch{margin-top:40px}.ch-h{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:baseline;margin:0 0 16px;padding:26px 4px 0;border-top:1px solid var(--border)}
.ch-h i{font-style:normal;background:var(--ink);color:var(--surface);border-radius:6px;padding:0 7px;font-size:12px;font-weight:650;line-height:20px;font-variant-numeric:tabular-nums;position:relative;top:-2px}
.ch-h h2{font-size:21px}.ch-h p{margin:0;color:var(--ink2);font-size:13.5px}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(440px,1fr));gap:16px}.stack{display:grid;gap:16px}
.brow{display:grid;grid-template-columns:minmax(110px,190px) 1fr 58px;gap:12px;align-items:center;min-height:28px}
.bl{overflow:hidden;min-width:0}.bt{position:relative;height:10px;background:var(--surface2);border-radius:5px}
.bar{position:absolute;left:0;top:0;height:10px;border-radius:5px;background:var(--series);min-width:4px}.bar.m{background:var(--mute)}
.wh{position:absolute;top:-2px;height:14px;border-left:2px solid var(--ink);border-right:2px solid var(--ink)}
.wh:before{content:"";position:absolute;left:0;right:0;top:6px;border-top:2px solid var(--ink)}
.bv{font-size:13px;font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}
.sg{position:absolute;top:0;height:10px;border-radius:3px}
.dv{position:relative;height:12px}.dv:before{content:"";position:absolute;left:50%;top:-6px;bottom:-6px;border-left:1px solid var(--axis)}
.dv i{position:absolute;top:0;height:12px;background:var(--series)}.dv i.l{right:50%;border-radius:4px 0 0 4px;background:var(--neg)}.dv i.r{left:50%;border-radius:0 4px 4px 0}.dv i.m{background:var(--mute)}
.drow{display:grid;grid-template-columns:minmax(110px,190px) 34px 1fr 34px;gap:10px;align-items:center;min-height:28px}
.axis{display:grid;grid-template-columns:minmax(110px,190px) 1fr 58px;gap:12px;color:var(--ink3);font-size:11.5px;margin-top:4px}.axis div{display:flex;justify-content:space-between}
.legend{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:12.5px;color:var(--ink2);margin:0 0 12px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;vertical-align:-1px}
.scale{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--ink2);margin:0 0 12px}.scale i{display:inline-block;width:26px;height:10px;border-radius:2px;margin-left:-6px}
.key{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:12.5px;color:var(--ink2);margin:0 0 12px}.key span{display:inline-flex;gap:6px;align-items:center}
.hm{display:grid;gap:2px;font-size:12.5px;overflow-x:auto;align-items:stretch}
.hm .h{display:flex;justify-content:center;align-items:end;padding:0 0 4px}.hm .h.t{justify-content:flex-start;color:var(--ink3);font-size:12px}
.hm .rl{padding:5px 10px 5px 0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13.5px;min-width:0}
.hm .rl.click{cursor:pointer}.hm .rl.click:hover{color:var(--series)}.hm .rl small{color:var(--ink3);font-size:12px}
.hm .c{border-radius:5px;text-align:center;padding:6px 1px;font-variant-numeric:tabular-nums;white-space:nowrap}
.hm .q1{background:var(--q1);color:var(--qa)}.hm .q2{background:var(--q2);color:var(--qa)}.hm .q3{background:var(--q3);color:var(--qa)}.hm .q4{background:var(--q4);color:var(--qb)}.hm .q5{background:var(--q5);color:var(--qc)}
.hm .c.z{background:var(--surface2);color:var(--ink3)}.hm .c.na{background:transparent;color:var(--ink3)}
.hm .g{padding:4px 10px 4px 20px;font-size:13px;color:var(--ink2);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}
.hm .d{text-align:center;padding:4px 0}.hm .d.y{cursor:pointer}
.dot{display:inline-block;width:10px;height:10px;border-radius:50%;border:1.5px solid var(--axis)}.dot.y{background:var(--series);border-color:var(--series)}
.pop{grid-column:1/-1;background:var(--surface2);border-radius:8px;padding:10px 14px;font-size:13px;margin:2px 0 8px}.pop p{margin:3px 0}.pop .t{font-weight:600}
.lens{display:grid;gap:0 16px;font-size:13px;overflow-x:auto;align-items:center}
.lens .h{color:var(--ink3);font-size:12px;line-height:1.25;align-self:end;padding-bottom:8px}
.lens .rw{display:contents}.lens .rw>div{padding:6px 0;border-top:1px solid var(--grid);height:100%;display:flex;align-items:center;min-width:0}
.lens .rw>div.v{display:grid;grid-template-columns:40px minmax(40px,1fr);gap:8px;font-variant-numeric:tabular-nums}
.lens .v i{display:block;height:8px;border-radius:0 3px 3px 0;background:var(--series);min-width:2px}.lens .v i.m{background:var(--mute)}
.strip{position:relative;height:12px}.strip:before{content:"";position:absolute;left:0;right:0;top:50%;border-top:1px solid var(--grid)}
.strip u{position:absolute;top:5px;height:2px;background:var(--axis)}
.strip b{position:absolute;top:0;width:12px;height:12px;margin-left:-6px;border-radius:50%;background:var(--series);border:2px solid var(--surface)}.strip b.m{background:var(--mute)}
svg text{font:12px system-ui,-apple-system,"Segoe UI",sans-serif;fill:var(--ink)}svg text.a{fill:var(--ink3);font-size:11.5px}
details{margin-top:12px}summary{cursor:pointer;color:var(--ink2);font-size:13.5px}summary:hover{color:var(--ink)}
table{border-collapse:collapse;font-size:13px;margin-top:10px}th,td{border-bottom:1px solid var(--grid);padding:5px 12px;text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
th:first-child,td:first-child{text-align:left;white-space:normal}th{color:var(--ink3);font-weight:500;font-size:12px}
.scroll{overflow-x:auto}ul.plain{margin:8px 0;padding-left:18px}ul.plain li{margin:3px 0}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px 22px;margin:0 0 16px}
.kv div b{display:block;font-size:22px;font-weight:650;line-height:1.2}.kv div span{color:var(--ink2);font-size:12.5px}
.foot{margin:52px 0 0;color:var(--ink3);font-size:12.5px;text-align:center}
#tip{position:fixed;z-index:50;pointer-events:none;background:var(--ink);color:var(--surface);padding:7px 10px;border-radius:7px;font-size:12.5px;line-height:1.4;max-width:380px;display:none;white-space:pre-line}
@media print{header{position:static}.panel{break-inside:avoid}body{background:#fff}}
@media (prefers-reduced-motion: reduce){html{scroll-behavior:auto}}
</style></head><body>
<header><b>Сравнение решений на одних требованиях</b><nav id="nav"></nav>
<div class="ctl">подписи <span class="seg" id="sw"></span></div>
<div class="ctl"><label for="focus">выделить</label> <select id="focus"></select></div>
</header>
<main id="main"></main><div id="tip"></div>
<script type="application/json" id="data">__DATA__</script>
<script>
(function(){
const D=JSON.parse(document.getElementById('data').textContent);
let MODE='names',FOCUS='',SORT='diff';const TOP=10;const OPEN=new Set();let SEL=null,PAGE='';
const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const cut=(s,n)=>{s=String(s==null?'':s);return s.length>n?s.slice(0,n-1)+'…':s};
const SOL={};D.sols.forEach(s=>SOL[s.letter]=s);
const nm=L=>MODE==='names'?(SOL[L]?SOL[L].name:L):('решение '+L);
const full=L=>SOL[L]?(L+' — '+SOL[L].name):L;
const ag=(L,k)=>{const a=D.agg[L]&&D.agg[L][k];return a||{med:null,min:null,max:null,n:0}};
const pc=v=>v==null?'—':(v*100).toFixed(v>0&&v<0.1?1:0).replace('.',',')+' %';
const n1=v=>v==null?'—':(Math.round(v*10)/10).toString().replace('.',',');
const fmt=(v,k)=>v==null?'—':k==='pct'?pc(v):k==='int'?String(Math.round(v)):n1(v);
const ORDER=D.sols.map(s=>s.letter).sort((a,b)=>{const x=ag(a,'S1').med,y=ag(b,'S1').med;return (y==null?-1:y)-(x==null?-1:x)});
const fcl=L=>FOCUS&&FOCUS!==L?' m':'';
const tip=t=>' data-tip="'+esc(t)+'"';
const bdg=L=>'<span class="bdg'+(FOCUS===L?' f':'')+'" title="'+esc(full(L))+'">'+esc(L)+'</span>';
const who=L=>'<span class="nm">'+bdg(L)+(MODE==='names'?'<span class="t" title="'+esc(full(L))+'">'+esc(SOL[L]?SOL[L].name:L)+'</span>':'')+'</span>';
const G={};D.groups.forEach(g=>{(G[g.req]=G[g.req]||[]).push(g)});
const multi=D.sols.some(s=>ag(s.letter,'S1').n>1);const BIG=ORDER.length>10;
const plural=(n,a,b,c)=>{const m=n%100,k=n%10;return n+' '+(m>10&&m<20?c:k===1?a:k>1&&k<5?b:c)};
const panel=(title,sub,body)=>'<div class="panel"><h3>'+title+'</h3>'+(sub?'<p class="sub">'+sub+'</p>':'')+body+'</div>';
const CH=[];const chapter=(id,title,desc,body)=>{if(!body)return '';CH.push([id,title]);const n=String(CH.length).padStart(2,'0');
 return '<section class="ch" id="'+id+'"><div class="ch-h"><i>'+n+'</i><h2>'+title+'</h2><p>'+desc+'</p></div>'+body+'</section>'};

function findings(){const out=[],ind=D.between.indist||[],L1=ORDER[0],L2=ORDER[1];const a1=L1?ag(L1,'S1').med:null;
 if(L1&&a1!=null&&L2&&ag(L2,'S1').med!=null){const tie=ind.some(p=>(p[0]===L1&&p[1]===L2)||(p[0]===L2&&p[1]===L1));
  out.push([tie?'c':'','лидер', tie?'Разница между первым и вторым ('+esc(nm(L2))+', '+pc(ag(L2,'S1').med)+') меньше разброса между прогонами: уверенно назвать лидера по этим данным нельзя.'
   :'Второе место — '+esc(nm(L2))+': '+pc(ag(L2,'S1').med)+' общего пула.'])}
 (function(){const s8=ORDER.map(L=>[L,ag(L,'S8').med]).filter(x=>x[1]!=null).sort((a,b)=>b[1]-a[1]);if(s8.length&&L1&&s8[0][0]!==L1)out.push(['c','по требованиям','Если каждое требование весит одинаково, первым выходит '+esc(nm(s8[0][0]))+' ('+pc(s8[0][1])+'): лидер зависит от способа счёта.'])})();
 const t0=ORDER.map(L=>[L,ag(L,'T0').med]).filter(x=>x[1]!=null);
 if(t0.length){if(t0.every(x=>x[1]===0))out.push(['c','чистота','Судья не оставил замечаний ни к одному кейсу: по чистоте наборы этим прогоном не различаются.']);
  else{t0.sort((a,b)=>a[1]-b[1]);out.push(['','чистота','Меньше всего замечаний судьи к кейсам — у '+esc(nm(t0[0][0]))+': '+pc(t0[0][1])+' кейсов.'])}}
 const u=ORDER.map(L=>[L,ag(L,'S5').med||0]).sort((a,b)=>b[1]-a[1]);
 if(u.length&&u[0][1]>0)out.push(['','находки','Больше всего проверок, которых нет ни у кого другого, — у '+esc(nm(u[0][0]))+': '+Math.round(u[0][1])+'.']);
 const none=(D.hard.none||[]).length,single=(D.hard.single||[]).length;
 if(none||single)out.push(['','пробелы','Требований без единой проверки ни у кого: '+none+'; покрытых только одним решением: '+single+'.']);
 if(!D.between.any_repeat)out.push(['c','разброс','У каждого решения один прогон. Разницу меньше 5 п. п. различием не считать.']);
 const jc=D.meta.judge_check;out.push(['c','доверие',jc&&jc.n?('Человек проверил '+jc.n+' суждений судьи о кейсах и согласился с '+pc(jc.agree)+'.'):'Суждения судьи о кейсах человеком не проверены.']);
 return out}

function hero(){const m=D.meta,L1=ORDER[0],a1=L1?ag(L1,'S1').med:null;
 const w=(m.warnings||[]).map(x=>'<div class="warn">'+esc(x)+'</div>').join('');
 const yes=D.groups.filter(g=>g.mark==='да').length,no=D.groups.filter(g=>g.mark==='нет').length;
 const w1=(n,a,b,c)=>plural(n,a,b,c).replace(/^\d+ /,'');
 const stats='<div class="stats">'+[[m.n_sols,w1(m.n_sols,'решение','решения','решений')],[m.n_runs,w1(m.n_runs,'прогон','прогона','прогонов')],[m.n_reqs,w1(m.n_reqs,'требование','требования','требований')],
  [m.n_groups,w1(m.n_groups,'проверка в пуле','проверки в пуле','проверок в пуле')]].map(x=>'<div><b>'+x[0]+'</b><span>'+x[1]+'</span></div>').join('')+'</div>';
 const fig=a1==null?'<p class="sub">Общий пул проверок ещё не построен: сначала задания судьи.</p>':
  '<div class="fig"><b>'+pc(a1).replace(' %','')+'<small style="font-size:26px;font-weight:600"> %</small></b><span>общего пула проверок покрывает лидер — '+esc(nm(L1))+'</span></div>';
 const lead='<div class="lead"><h1>Кто лучше покрывает требования</h1>'+stats+fig+
  '<ul class="find">'+findings().map(f=>'<li class="'+f[0]+'"><i>'+f[1]+'</i><span>'+f[2]+'</span></li>').join('')+'</ul>'+
  '<p class="meta">Документ: '+esc((m.docs||[]).join(', '))+' · '+esc(m.date)+(m.n_marks?' · человек признал «по делу» '+yes+' из '+(yes+no)+' проверок выборки':'')+'</p></div>';
 return w+'<div class="hero'+(BIG?' big':'')+'" id="top">'+lead+league()+'</div>'}

function league(){
 let h='<div class="lg" style="grid-template-columns:20px minmax(118px,1.5fr) minmax(104px,1.6fr) 56px 62px 48px 50px 42px 32px"><div class="h"></div><div class="h">решение</div>'+
  '<div class="h">покрытие общего пула</div><div class="h" style="text-align:right">по требо-<br>ваниям</div><div class="h" style="text-align:right">без замечаний</div><div class="h" style="text-align:right">только у него</div><div class="h" style="text-align:right">упустило</div><div class="h" style="text-align:right">кейсов</div><div class="h" style="text-align:right">мин</div>';
 ORDER.forEach((L,i)=>{const a=ag(L,'S1'),t0=ag(L,'T0').med;let wh='';if(a.n>1&&a.max>a.min)wh='<div class="wh" style="left:'+(a.min*100)+'%;width:'+((a.max-a.min)*100)+'%"></div>';
  h+='<div class="r'+(FOCUS===L?' f':'')+(i===0?' top':'')+'" data-act="focus" data-id="'+esc(L)+'"'+tip(full(L)+'\nпокрытие пула '+pc(a.med)+(a.n>1?' (от '+pc(a.min)+' до '+pc(a.max)+', прогонов '+a.n+')':' (один прогон)')+'\nщелчок — выделить на всех графиках')+'>'+
   '<div class="rk">'+(i+1)+'</div><div>'+who(L)+'</div>'+
   '<div><div class="cb"><div class="bt">'+(a.med==null?'':'<div class="bar'+fcl(L)+'" style="width:'+(a.med*100)+'%"></div>'+wh)+'</div><div class="bv">'+pc(a.med)+'</div></div></div>'+
   '<div class="n"'+tip('покрытие, усреднённое по требованиям: каждое требование весит одинаково')+'>'+pc(ag(L,'S8').med)+'</div>'+
   '<div class="n">'+(t0==null?'—':pc(1-t0))+'</div><div class="n">'+fmt(ag(L,'S5').med,'int')+'</div><div class="n">'+fmt(ag(L,'S6').med,'int')+'</div><div class="n">'+fmt(ag(L,'cases').med,'int')+'</div><div class="n">'+fmt(ag(L,'minutes').med,'int')+'</div></div>'});
 return '<div class="panel"><h3>Все решения одним взглядом</h3><p class="sub">По убыванию покрытия. '+(multi?'Чёрная скоба — от худшего прогона до лучшего. ':'')+'Щелчок по строке выделяет решение на всех графиках.</p>'+h+'</div></div>'}

function barRows(key,kind,max){let h='';ORDER.forEach(L=>{const a=ag(L,key);if(a.med==null){h+='<div class="brow"><div class="bl">'+who(L)+'</div><div class="bt"></div><div class="bv">—</div></div>';return}
 const w=max?a.med/max*100:0;let wh='';if(a.n>1&&a.max>a.min)wh='<div class="wh" style="left:'+(a.min/max*100)+'%;width:'+((a.max-a.min)/max*100)+'%"></div>';
 h+='<div class="brow"'+tip(full(L)+'\n'+fmt(a.med,kind)+(a.n>1?' (от '+fmt(a.min,kind)+' до '+fmt(a.max,kind)+', прогонов '+a.n+')':''))+'><div class="bl">'+who(L)+'</div><div class="bt"><div class="bar'+fcl(L)+'" style="width:'+w+'%"></div>'+wh+'</div><div class="bv">'+fmt(a.med,kind)+'</div></div>'});return h}
const axis=(a,b)=>'<div class="axis"><span></span><div><span>'+a+'</span><span>'+b+'</span></div><span></span></div>';

function scatter(){const pts=ORDER.map(L=>({L,x:ag(L,'S1').med,y:ag(L,'T0').med})).filter(p=>p.x!=null&&p.y!=null).map(p=>({L:p.L,x:p.x*100,y:(1-p.y)*100}));
 if(!pts.length)return '';const W=560,H=350,l=52,r=120,t=12,b=40;
 const lo=a=>Math.max(0,Math.floor((Math.min(...a)-6)/10)*10),hi=a=>Math.min(100,Math.ceil((Math.max(...a)+6)/10)*10);
 let x0=lo(pts.map(p=>p.x)),x1=hi(pts.map(p=>p.x)),y0=lo(pts.map(p=>p.y)),y1=hi(pts.map(p=>p.y));if(x1-x0<20){x0=Math.max(0,x0-10);x1=Math.min(100,x1+10)}if(y1-y0<20){y0=Math.max(0,y0-10);y1=Math.min(100,y1+10)}
 const X=v=>l+(v-x0)/(x1-x0)*(W-l-r),Y=v=>H-b-(v-y0)/(y1-y0)*(H-t-b);let s='';
 for(let i=0;i<=4;i++){const vx=x0+(x1-x0)*i/4,vy=y0+(y1-y0)*i/4;
  s+='<line x1="'+X(vx)+'" x2="'+X(vx)+'" y1="'+t+'" y2="'+(H-b)+'" stroke="var(--grid)"/><text class="a" x="'+X(vx)+'" y="'+(H-b+16)+'" text-anchor="middle">'+Math.round(vx)+'</text>';
  s+='<line x1="'+l+'" x2="'+(W-r)+'" y1="'+Y(vy)+'" y2="'+Y(vy)+'" stroke="var(--grid)"/><text class="a" x="'+(l-8)+'" y="'+(Y(vy)+4)+'" text-anchor="end">'+Math.round(vy)+'</text>'}
 s+='<text class="a" x="'+((l+W-r)/2)+'" y="'+(H-6)+'" text-anchor="middle">покрытие общего пула, %</text><text class="a" transform="translate(13,'+((t+H-b)/2)+') rotate(-90)" text-anchor="middle">кейсов без замечаний, %</text>';
 s+='<text class="a" x="'+(W-r-6)+'" y="'+(t+14)+'" text-anchor="end">много и чисто</text><text class="a" x="'+(l+6)+'" y="'+(H-b-8)+'">мало и с замечаниями</text>';
 const lab=pts.map(p=>({L:p.L,px:X(p.x),py:Y(p.y),ly:Y(p.y)})).sort((a,c)=>a.ly-c.ly);
 for(let k=0;k<8;k++)for(let i=1;i<lab.length;i++){const a=lab[i-1],c=lab[i];if(Math.abs(a.px-c.px)<100&&c.ly-a.ly<15)c.ly=a.ly+15}
 let pt='',lb='';
 if(BIG){lab.sort((a,c)=>(FOCUS===a.L?1:0)-(FOCUS===c.L?1:0)).forEach(p=>{const m=FOCUS&&FOCUS!==p.L;
  pt+='<g'+tip(full(p.L)+'\nпокрытие пула '+pc(ag(p.L,'S1').med)+'\nкейсов с замечаниями '+pc(ag(p.L,'T0').med))+'><circle cx="'+p.px+'" cy="'+p.py+'" r="10" fill="'+(m?'var(--mute)':'var(--series)')+'" stroke="var(--surface)" stroke-width="2"/>'+
   '<text x="'+p.px+'" y="'+(p.py+4)+'" text-anchor="middle" style="fill:#fff;font-size:11px;font-weight:650">'+esc(p.L)+'</text></g>'});s+=pt;
  return panel('Сила и чистота вместе','Правее — больше нашло. Выше — меньше кейсов, к которым у судьи есть замечания. Буквы — как в таблице сверху.','<svg viewBox="0 0 '+W+' '+H+'" width="100%" role="img" aria-label="Покрытие пула и доля кейсов без замечаний">'+s+'</svg>')}
 lab.forEach(p=>{const m=FOCUS&&FOCUS!==p.L;if(Math.abs(p.ly-p.py)>3)pt+='<line x1="'+(p.px+6)+'" y1="'+p.py+'" x2="'+(p.px+11)+'" y2="'+(p.ly-1)+'" stroke="var(--axis)"/>';
  pt+='<circle cx="'+p.px+'" cy="'+p.py+'" r="6" fill="'+(m?'var(--mute)':'var(--series)')+'" stroke="var(--surface)" stroke-width="2"'+tip(full(p.L)+'\nпокрытие пула '+pc(ag(p.L,'S1').med)+'\nкейсов с замечаниями '+pc(ag(p.L,'T0').med))+'/>';
  lb+='<text x="'+(p.px+13)+'" y="'+(p.ly+4)+'" stroke="var(--surface)" stroke-width="3" paint-order="stroke"'+(FOCUS===p.L?' font-weight="650"':'')+'>'+esc(MODE==='names'?cut(nm(p.L),17):p.L)+'</text>'});s+=pt+lb;
 return panel('Сила и чистота вместе','Правее — больше нашло. Выше — меньше кейсов, к которым у судьи есть замечания.','<svg viewBox="0 0 '+W+' '+H+'" width="100%" role="img" aria-label="Покрытие пула и доля кейсов без замечаний">'+s+'</svg>')}

function onlyMissed(){let mx=1;ORDER.forEach(L=>{mx=Math.max(mx,ag(L,'S5').med||0,ag(L,'S6').med||0)});let h='';
 ORDER.forEach(L=>{const u=ag(L,'S5').med,m=ag(L,'S6').med;h+='<div class="drow"'+tip(full(L)+'\nнашло только оно: '+fmt(u,'int')+'\nупустило общее: '+fmt(m,'int'))+'><div class="bl">'+who(L)+'</div><div class="bv">'+fmt(m,'int')+'</div><div class="dv"><i class="l'+fcl(L)+'" style="width:'+((m||0)/mx*50)+'%"></i><i class="r'+fcl(L)+'" style="width:'+((u||0)/mx*50)+'%"></i></div><div class="bv" style="text-align:left">'+fmt(u,'int')+'</div></div>'});
 return panel('Находки и пропуски','Вправо — проверки, которых нет больше ни у кого. Влево — проверки, которые есть у двух и более других решений, а у этого нет.',
 '<div class="legend"><span><i style="background:var(--neg)"></i>упустило общее</span><span><i style="background:var(--series)"></i>нашло только оно</span></div>'+h)}

function cell(v,txt,t){if(v==null)return '<div class="c na"'+tip(t)+'>—</div>';if(v<=0)return '<div class="c z"'+tip(t)+'>'+txt+'</div>';
 const i=Math.min(4,Math.floor(v*5-1e-9));return '<div class="c q'+(i+1)+'"'+tip(t)+'>'+txt+'</div>'}
const cols=(w,l)=>'grid-template-columns:minmax('+(l||'240px')+',1fr) repeat('+ORDER.length+',minmax('+(l?'34px':'46px')+','+w+'))';
const heads=first=>'<div class="h t">'+first+'</div>'+ORDER.map(L=>'<div class="h">'+bdg(L)+'</div>').join('');
const keyLine=()=>MODE==='names'?'<div class="key">'+ORDER.map(L=>'<span>'+bdg(L)+esc(SOL[L]?SOL[L].name:L)+'</span>').join('')+'</div>':'';
const scale=txt=>'<div class="scale"><span>'+txt+':</span><span>0</span><i style="background:var(--q1);margin-left:0"></i><i style="background:var(--q2)"></i><i style="background:var(--q3)"></i><i style="background:var(--q4)"></i><i style="background:var(--q5)"></i><span>100 %</span></div>';

function reqHeat(){if(!D.groups.length)return '';
 let rows=D.reqs.map(r=>{const gs=G[r.id]||[];const cov={};ORDER.forEach(L=>cov[L]=gs.filter(g=>g.cov.indexOf(L)>=0).length);
  const mean=gs.length?ORDER.reduce((a,L)=>a+cov[L],0)/(gs.length*ORDER.length):-1;
  const sh=gs.length?ORDER.map(L=>cov[L]/gs.length):[0];return {r,gs,cov,mean,spread:Math.max(...sh)-Math.min(...sh)}});
 const total=rows.length;let rest='';
 if(SORT==='hard')rows=rows.slice().sort((a,b)=>a.mean-b.mean).slice(0,TOP);
 else if(SORT==='diff'){const s=rows.slice().sort((a,b)=>b.spread-a.spread||b.gs.length-a.gs.length);rows=s.slice(0,TOP);
  if(s.length>TOP&&s[TOP].spread<0.5)rest='У остальных '+(s.length-TOP)+' разница между лучшим и худшим решением не больше '+pc(s[TOP].spread)+'.'}
 const shown=rows.length;let h='<div class="hm" style="'+cols('76px')+'">'+heads('требование');
 rows.forEach(o=>{const r=o.r,n=o.gs.length,op=OPEN.has(r.id);
  h+='<div class="rl click" role="button" tabindex="0" data-act="open" data-id="'+esc(r.id)+'" title="'+esc(r.quote)+'">'+(op?'▾ ':'▸ ')+'<small>'+esc(r.doc_id||r.id)+'</small> '+esc(cut(r.title,78))+'</div>';
  ORDER.forEach(L=>{const c=o.cov[L];h+=n?cell(c/n,c+'/'+n,full(L)+'\n'+(r.doc_id||r.id)+': покрыто '+c+' из '+n+' проверок'):'<div class="c na"'+tip('по этому требованию нет кейсов ни у кого')+'>·</div>'});
  if(op)o.gs.forEach(g=>{h+='<div class="g" title="'+esc(g.summary)+'"><span class="pill">'+esc(g.type)+'</span> '+(g.mark?'<span class="pill">человек: '+esc(g.mark)+'</span> ':'')+esc(cut(g.summary,120))+'</div>';
   ORDER.forEach(L=>{const y=g.cov.indexOf(L)>=0;h+='<div class="d'+(y?' y':'')+'"'+(y?' data-act="sel" data-g="'+esc(g.id)+'" data-l="'+esc(L)+'"':'')+tip(full(L)+(y?': проверка есть (щелчок — кейсы)':': проверки нет'))+'><span class="dot'+(y?' y':'')+'"></span></div>'});
   if(SEL&&SEL.g===g.id){const cs=(g.cases[SEL.l]||[]);h+='<div class="pop"><p class="t">'+esc(full(SEL.l))+' — кейсы этой проверки</p>'+cs.map(c=>'<p>'+esc(c.title)+'<br><span style="color:var(--ink2)">ожидается: '+esc((c.expected||[]).join(' / '))+'</span></p>').join('')+'</div>'}})});
 h+='</div>';const none=(D.hard.none||[]).length,single=(D.hard.single||[]).length;
 const ttl=SORT==='diff'?'Требования, где решения расходятся сильнее всего':SORT==='hard'?'Требования, которые хуже всего покрыты у всех':'Все требования по порядку документа';
 return panel(ttl,'В ячейке — «покрыто / всего разных проверок по требованию». Щелчок по требованию раскрывает сами проверки. Показано '+shown+' из '+total+'. '+rest+' Без кейсов ни у кого: '+none+'; покрыто только одним решением: '+single+'.',
 '<div style="display:flex;flex-wrap:wrap;gap:8px 24px;align-items:center;justify-content:space-between">'+scale('доля покрытых проверок')+
 '<div class="ctl" style="margin-bottom:12px">показать <span class="seg"><button data-act="sort" data-id="diff" class="'+(SORT==='diff'?'on':'')+'">самые спорные</button><button data-act="sort" data-id="hard" class="'+(SORT==='hard'?'on':'')+'">трудные всем</button><button data-act="sort" data-id="doc" class="'+(SORT==='doc'?'on':'')+'">все '+total+'</button></span></div></div>'+keyLine()+h)}

function typeHeat(){const ts=D.types.filter(t=>D.groups.some(g=>g.type===t));if(!ts.length)return '';
 let h='<div class="hm" style="'+(BIG?cols('76px'):cols('76px','120px'))+'">'+heads('тип проверки');
 ts.forEach(t=>{const n=D.groups.filter(g=>g.type===t).length;h+='<div class="rl">'+esc(t)+' <small>'+n+'</small></div>';
  ORDER.forEach(L=>{const v=ag(L,'S7:'+t).med;h+=cell(v,v==null?'—':Math.round(v*100),full(L)+'\n'+t+': покрыто '+pc(v)+' из '+n)})});
 return panel('Покрытие по типам проверок, %','Где решение слабее: на границах, на состоянии после действия, на правах. Серое число — сколько таких проверок в пуле.',h+'</div>')}

function overlap(){const Ls=D.between.letters||[];if(Ls.length<2)return '';const ix={};Ls.forEach((L,i)=>ix[L]=i);
 let h='<div class="hm" style="'+(BIG?cols('76px'):cols('76px','120px'))+'">'+heads('');
 ORDER.forEach(a=>{h+='<div class="rl">'+who(a)+'</div>';ORDER.forEach(b=>{if(a===b||ix[a]==null||ix[b]==null){h+='<div class="c na"></div>';return}
  const v=D.between.jaccard[ix[a]][ix[b]];h+=cell(v,v==null?'—':Math.round(v*100),full(a)+' и '+full(b)+'\nобщего в найденном: '+pc(v))})});
 return panel('Насколько решения находят одно и то же, %','Доля общих проверок у пары. Бледная ячейка — решения дополняют друг друга, насыщенная — находят одно и то же.',h+'</div>')}

function precision(){const F=[['T1','выдумано: в требованиях этого нет','--c1'],['T2','противоречит документу','--c2'],['T3','нельзя выполнить без догадок','--c3'],['T4','нет проверяемого ожидания','--c4']];
 let mx=0.01;ORDER.forEach(L=>{mx=Math.max(mx,F.reduce((a,f)=>a+(ag(L,f[0]).med||0),0))});let h='';
 ORDER.forEach(L=>{let x=0,segs='',tt=full(L);const tot=F.reduce((a,f)=>a+(ag(L,f[0]).med||0),0);
  F.forEach(f=>{const v=ag(L,f[0]).med||0;tt+='\n'+f[1]+': '+pc(ag(L,f[0]).med);if(v>0){const w=v/mx*100;segs+='<div class="sg" style="left:calc('+x+'% + 1px);width:calc('+w+'% - 2px);background:var('+f[2]+')'+(FOCUS&&FOCUS!==L?';opacity:.35':'')+'"></div>';x+=w}});
  h+='<div class="brow"'+tip(tt)+'><div class="bl">'+who(L)+'</div><div class="bt">'+segs+'</div><div class="bv">'+pc(tot)+'</div></div>'});
 let ex='';ORDER.forEach(L=>{const e=D.examples[L]||[];if(e.length)ex+='<p style="margin:10px 0 2px">'+who(L)+'</p><ul class="plain">'+e.map(x=>'<li>'+esc(x.title)+' — <i>'+esc(x.flag)+'</i>: '+esc(x.why)+'</li>').join('')+'</ul>'});
 const jc=D.meta.judge_check;
 return panel('Замечания судьи к кейсам, доля кейсов','Чем короче полоса, тем чище набор. Кейс с двумя замечаниями учтён в обеих частях.',
 '<div class="legend">'+F.map(f=>'<span><i style="background:var('+f[2]+')"></i>'+f[1]+'</span>').join('')+'</div>'+h+axis('0 %',pc(mx))+
 '<p class="note">'+(jc&&jc.n?('Человек проверил '+jc.n+' кейсов и согласился с судьёй в '+pc(jc.agree)+': среди кейсов с замечаниями — '+pc(jc.flagged_agree)+', без замечаний — '+pc(jc.clean_agree)+'.'):
 'Замечания судьи человеком не проверены. Пока выборка в marks.txt не отмечена, этой оси доверять нельзя.')+'</p>'+
 (ex?'<details><summary>Примеры кейсов с замечаниями</summary>'+ex+'</details>':''))}

function dupes(){let mx=0.01;ORDER.forEach(L=>{mx=Math.max(mx,ag(L,'T5').max||ag(L,'T5').med||0)});
 return panel('Повторы внутри набора','Доля кейсов, которые проверяют уже проверенное этим же решением. Много повторов — набор длиннее, чем нужно.',barRows('T5','pct',mx)+axis('0 %',pc(mx)))}

function lens(title,sub,C){C=C.filter(c=>ORDER.some(L=>ag(L,c[0]).med!=null));if(!C.length)return '';
 let h='<div class="lens" style="grid-template-columns:minmax(120px,190px) repeat('+C.length+',minmax(104px,1fr))"><div class="h"></div>'+C.map(c=>'<div class="h">'+c[1]+'</div>').join('');
 const mx=C.map(c=>Math.max(1e-9,...ORDER.map(L=>ag(L,c[0]).med||0)));
 ORDER.forEach(L=>{h+='<div class="rw"><div>'+who(L)+'</div>';C.forEach((c,i)=>{const a=ag(L,c[0]);
  h+='<div class="v"'+tip(full(L)+'\n'+c[1]+': '+fmt(a.med,c[2])+(a.n>1?' (от '+fmt(a.min,c[2])+' до '+fmt(a.max,c[2])+')':''))+'><span>'+fmt(a.med,c[2])+'</span>'+(a.med==null?'<span></span>':'<i class="'+(FOCUS&&FOCUS!==L?'m':'')+'" style="width:'+(a.med/mx[i]*100)+'%"></i>')+'</div>'});h+='</div>'});
 return panel(title,sub,h+'</div>')}

function issues(){if(!D.issues.length)return '';
 let h='<div class="hm" style="'+cols('76px')+'">'+heads('трудное место документа');
 D.issues.forEach(i=>{h+='<div class="g" style="padding-left:0;color:var(--ink);white-space:normal" title="'+esc(i.summary+(i.quote?'\n«'+i.quote+'»':''))+'"><span class="pill">'+esc(i.kind)+'</span> '+(i.mark?'<span class="pill">человек: '+esc(i.mark)+'</span> ':'')+esc(cut(i.summary,170))+'</div>';
  ORDER.forEach(L=>{const y=i.letters.indexOf(L)>=0;h+='<div class="d"'+tip(full(L)+(y?': заметило':': не заметило'))+'><span class="dot'+(y?' y':'')+'"></span></div>'})});
 return panel('Кто заметил трудные места документа','Противоречия, пробелы и расплывчатые формулировки, о которых решения спросили или предупредили. Всего разных: '+D.issues.length+'.',keyLine()+h+'</div>')}

function repeat(){const Ls=ORDER.filter(L=>D.rep[L]);if(!Ls.length)return panel('Покрытие пула в каждом прогоне','У каждого решения один прогон: разброс не измерен. Повторите прогоны, чтобы увидеть, какие различия настоящие.','');
 let h='';Ls.forEach(L=>{const rs=D.runs.filter(r=>r.letter===L).map(r=>D.runm[r.id]&&D.runm[r.id].S1).filter(v=>v!=null);const a=ag(L,'S1'),rp=D.rep[L];
  h+='<div class="brow"'+tip(full(L)+'\nпрогонов '+rp.runs+'\nпокрытие пула от '+pc(a.min)+' до '+pc(a.max)+'\nсовпадение найденного между прогонами '+pc(rp.jaccard))+'><div class="bl">'+who(L)+'</div><div class="strip"><u style="left:'+(a.min*100)+'%;width:'+((a.max-a.min)*100)+'%"></u>'+rs.map(v=>'<b class="'+(FOCUS&&FOCUS!==L?'m':'')+'" style="left:'+(v*100)+'%"></b>').join('')+'</div><div class="bv">'+pc(rp.jaccard)+'</div></div>'});
 return panel('Покрытие пула в каждом прогоне','Точка — прогон. Число справа — насколько совпадает найденное между прогонами одного решения: 100 % значит, что нашло то же самое.',h+axis('0 %','100 %'))}

function solPage(){const L=PAGE||FOCUS||ORDER[0];if(!L)return '';const sp=D.solpage[L]||{strong:[],weak:[]};const rq={};D.reqs.forEach(r=>rq[r.id]=r);
 const lst=a=>a.length?a.map(id=>'<span class="pill" title="'+esc(rq[id]?rq[id].quote:'')+'">'+esc((rq[id]&&rq[id].doc_id)||id)+'</span>').join(' '):'—';
 const on=D.only[L]||{only:[],missed:[]};const gs={};D.groups.forEach(g=>gs[g.id]=g);
 const gl=a=>a.length?'<ul class="plain">'+a.slice(0,40).map(id=>'<li>'+esc(gs[id]?gs[id].summary:id)+'</li>').join('')+(a.length>40?'<li>… ещё '+(a.length-40)+'</li>':'')+'</ul>':'<p class="sub">нет</p>';
 const runs=D.runs.filter(r=>r.letter===L);
 let rt=runs.map(r=>'<details><summary>Прогон № '+r.n+': '+fmt(r.minutes,'num')+' мин, кейсов '+r.cases.length+', новых файлов '+r.new+', изменено файлов проекта '+r.changed.length+', удалено '+r.deleted.length+'</summary>'+
  (r.changed.length?'<p class="sub">Изменены файлы проекта: '+esc(r.changed.join(', '))+'</p>':'')+(r.deleted.length?'<p class="sub">Удалены файлы проекта: '+esc(r.deleted.join(', '))+'</p>':'')+
  '<ul class="plain">'+r.cases.map(c=>'<li>'+esc(c.title)+' <span style="color:var(--ink3)">['+esc(c.type||'не разобран')+'; '+esc((c.reqs||[]).join(', ')||'—')+']</span></li>').join('')+'</ul></details>').join('');
 return '<div class="panel"><div class="ctl" style="margin:0 0 16px"><label for="page">решение</label> <select id="page" data-act="page">'+ORDER.map(x=>'<option value="'+esc(x)+'"'+(x===L?' selected':'')+'>'+esc(full(x))+'</option>').join('')+'</select></div>'+
 '<div class="kv">'+[['S1','покрытие общего пула','pct'],['S3','требований с кейсами','pct'],['cases','кейсов','int'],['T0','кейсов с замечаниями','pct'],['minutes','минут на прогон','num']].map(k=>'<div><b>'+fmt(ag(L,k[0]).med,k[2])+'</b><span>'+k[1]+'</span></div>').join('')+'</div>'+
 '<p><b>Требования, покрытые полностью:</b> '+lst(sp.strong)+'</p><p><b>Требования, по которым проверки есть у других, а у него нет:</b> '+lst(sp.weak)+'</p>'+
 '<details><summary>Проверки, которые нашло только оно ('+on.only.length+')</summary>'+gl(on.only)+'</details><details><summary>Проверки, которые оно упустило ('+on.missed.length+')</summary>'+gl(on.missed)+'</details>'+rt+'</div>'}

function allTable(){const secs=[];D.metrics.forEach(m=>{if(secs.indexOf(m.section)<0)secs.push(m.section)});let h='';
 secs.forEach(s=>{h+='<tr><th colspan="'+(ORDER.length+1)+'" style="text-align:left;color:var(--ink);padding-top:14px;font-size:13px">'+esc(s)+'</th></tr>';
  D.metrics.filter(m=>m.section===s).forEach(m=>{if(!ORDER.some(L=>ag(L,m.key).med!=null))return;h+='<tr><td>'+esc(m.label)+'</td>'+ORDER.map(L=>{const a=ag(L,m.key);return '<td>'+fmt(a.med,m.fmt)+(a.n>1&&a.max>a.min?' <span style="color:var(--ink3)">('+fmt(a.min,m.fmt)+'–'+fmt(a.max,m.fmt)+')</span>':'')+'</td>'}).join('')+'</tr>'})});
 return '<details><summary>Все показатели таблицей: медиана по прогонам, в скобках от и до</summary><div class="scroll"><table><tr><th></th>'+ORDER.map(L=>'<th title="'+esc(full(L))+'">'+esc(MODE==='names'&&SOL[L]?cut(SOL[L].name,14):L)+'</th>').join('')+'</tr>'+h+'</table></div></details>'}

function method(){return '<div class="panel"><ul class="plain" style="max-width:86ch">'+
 ['Ключа правильных ответов нет. Сила решения меряется относительно общего пула — всех разных проверок, найденных всеми решениями вместе. Чего не нашёл никто, того в пуле нет.',
 'Пул растёт с числом решений, поэтому покрытие нельзя сравнивать между отчётами с разным составом решений.',
 'Судья — модель. Кейсы всех решений она разбирала вперемешку и под номерами, не видя, чей кейс. Всё, что она назвала дословной цитатой, сверено скриптом с файлами. Её суждения человек видел только на выборке.',
 'Всё, где решения сравниваются друг с другом, посчитано по одинаковому числу прогонов каждого'+(D.between.runs_used?' ('+D.between.runs_used+')':'')+'.',
 'Один прогон ничего не говорит о разбросе: различие между решениями настоящее, только если оно больше разницы между прогонами одного решения.',
 'Порядок решений на всех графиках один: по убыванию покрытия пула.'].concat(['Единица счёта — одна проверка на одном наборе данных: кейс с таблицей из десяти вариантов и десять отдельных кейсов считаются одинаково.',
 'Покрытий два. «Покрытие общего пула» считает каждую проверку поровну и любит перечисления; «по требованиям» сначала считает долю по каждому требованию, потом усредняет.']).map(x=>'<li>'+x+'</li>').join('')+'</ul>'+tasks()+allTable()+'</div>'}
function tasks(){const rs=(D.runs||[]).filter(r=>r.task);if(!rs.length)return '<p class="sub">Чем запускали решения, не записано: фраза запуска в карточки прогонов не попала.</p>';
 const seen={},rows=[];rs.forEach(r=>{const k=(r.letter||r.sol)+'|'+r.task;if(!seen[k]){seen[k]=1;rows.push(r)}});
 return '<h3 style="margin-top:18px">Чем запускали решения</h3><div class="scroll"><table><tr><th>решение</th><th>задание, которое дали решению</th></tr>'+rows.map(r=>'<tr><td>'+esc(full(r.letter||r.sol))+'</td><td>'+esc(r.task)+'</td></tr>').join('')+'</table></div>'}

function render(){const m=document.getElementById('main');const y=window.scrollY;CH.length=0;
 m.innerHTML=hero()+
 chapter('sila','Сила','сколько нашло каждое решение и на чём оно слабее',BIG?'<div class="stack"><div class="grid2">'+scatter()+repeat()+'</div>'+typeHeat()+'</div>':'<div class="grid2">'+scatter()+typeHeat()+'</div>')+
 chapter('treb','Требования','где решения расходятся',reqHeat())+
 chapter('kach','Качество набора','можно ли кейсам верить','<div class="stack"><div class="grid2">'+precision()+dupes()+'</div>'+issues()+'</div>')+
 (BIG?chapter('razbros','Сходство решений','повторяют ли решения друг друга или дополняют',overlap()):chapter('razbros','Повторяемость и сходство','устойчив ли результат и повторяют ли решения друг друга','<div class="grid2">'+repeat()+overlap()+'</div>'))+
 chapter('cena','Объём и цена','сколько работы и внимания это стоило','<div class="stack">'+
  lens('Объём, время и вмешательства','Полоса — относительно наибольшего значения в столбце.',[['cases','кейсов','int'],['gpc','проверок пула на кейс','num'],['steps','шагов на кейс','num'],['minutes','минут на прогон','num'],['card_confirm','подтверждений','int'],['card_manual','ручных вмешательств','int'],['changed_existing','изменено файлов проекта','int']])+
  lens('Вопросы к документу','Сколько вопросов и замечаний решение оставило аналитику.',[['questions','вопросов всего','int'],['issues','разных трудных мест','int'],['issues_only','заметило только оно','int'],['not_issues','вопросов не о документе','int']])+
  lens('Автотесты','Только для решений, которые написали автотесты.',[['tests','тестов','int'],['asserts','проверок на тест','num'],['no_assert','тестов без проверок','int'],['j_passed','прошло при запуске','int'],['j_failed','упало','int'],['f_defect','упало из-за дефекта','int'],['f_test','упало из-за ошибки теста','int'],['secrets','мест, похожих на пароль','int']])+'</div>')+
 chapter('odno','Одно решение подробно','сильные и слабые требования, находки, прогоны',solPage())+
 chapter('metod','Как посчитано','и чему здесь нельзя верить',method())+'<p class="foot">Отчёт собран скриптом бенчмарка из файлов прогонов и ответов судьи. Открывается без сети.</p>';window.scrollTo(0,y);
 document.getElementById('nav').innerHTML='<a href="#top">Итог</a>'+CH.map(c=>'<a href="#'+c[0]+'">'+c[1]+'</a>').join('');
 document.getElementById('sw').innerHTML=[['names','имена'],['letters','буквы']].map(x=>'<button data-act="mode" data-id="'+x[0]+'" class="'+(MODE===x[0]?'on':'')+'">'+x[1]+'</button>').join('');
 document.getElementById('focus').innerHTML='<option value="">все решения</option>'+ORDER.map(L=>'<option value="'+esc(L)+'"'+(FOCUS===L?' selected':'')+'>'+esc(full(L))+'</option>').join('')}
function act(t){const a=t.dataset.act,id=t.dataset.id;
 if(a==='mode')MODE=id;else if(a==='sort')SORT=id;else if(a==='focus')FOCUS=FOCUS===id?'':id;else if(a==='open'){OPEN.has(id)?OPEN.delete(id):OPEN.add(id)}
 else if(a==='sel'){SEL=(SEL&&SEL.g===t.dataset.g&&SEL.l===t.dataset.l)?null:{g:t.dataset.g,l:t.dataset.l}}else return;render()}
document.addEventListener('click',e=>{const t=e.target.closest('[data-act]');if(!t||t.tagName==='SELECT')return;act(t)});
document.addEventListener('keydown',e=>{if(e.key!=='Enter'&&e.key!==' ')return;const t=e.target.closest('[data-act][tabindex]');if(t){e.preventDefault();act(t)}});
document.addEventListener('change',e=>{if(e.target.id==='focus'){FOCUS=e.target.value;render()}else if(e.target.dataset.act==='page'){PAGE=e.target.value;render()}});
const tp=document.getElementById('tip');
document.addEventListener('mousemove',e=>{const t=e.target.closest&&e.target.closest('[data-tip]');if(!t){tp.style.display='none';return}
 tp.textContent=t.dataset.tip;tp.style.display='block';const w=tp.offsetWidth,hh=tp.offsetHeight;
 tp.style.left=Math.max(8,Math.min(window.innerWidth-w-8,e.clientX+14))+'px';tp.style.top=Math.max(8,Math.min(window.innerHeight-hh-8,e.clientY+16))+'px'});
render();
})();
</script></body></html>
'''


def cmd_report(a):
    st = load_state()
    A = analyze(st)
    write_result_md(st, A)
    D = build_report_data(st, A)
    page = HTML_TEMPLATE.replace('__DATA__', json_for_html(D))
    write_text(p('report.html'), page)
    print('Отчёт построен: %s и %s' % (p('report.html'), p('RESULT.md')))
    print('Требований: %d, групп пула: %d, прогонов: %d, отметок человека: %d.' % (len(A['reqs']), len(A['groups']), len(A['runs']), len(A['marks'])))
    for w in A['warnings']:
        print('Внимание: ' + w)
    if A['marks_dropped']:
        print('Внимание: %d отметок относятся к устаревшему пулу и не учтены.' % A['marks_dropped'])
    if not A['marks']:
        print('Отметок человека нет: показатели S2, T6 и доли «да» — нет данных (sheet, затем отметки).')



# ----------------------------------------------------------------------------------------------- keep / rejudge / merge


def check_label(label):
    if not re.match(r'^[A-Za-z0-9_.\-]{1,40}$', label) or set(label) <= {'.'}:
        die('Недопустимая метка «%s»: буквы латиницы, цифры, - _ . , до 40 знаков.' % label)
    return os.path.join(HERE, 'out-' + label)


def cmd_keep(a):
    dst = check_label(a.label)
    if not os.path.isdir(OUT):
        die('Папки out нет — откладывать нечего.')
    st = read_json(p('state.json'))
    if not st:
        die('В out нет state.json — откладывать нечего.')
    if os.path.exists(dst):
        die('Метка занята: папка %s уже есть.' % dst)
    ops = open_runs(st)
    if ops:
        die('Есть открытый прогон (%s № %d): сначала after.' % (ops[0][0]['name'], ops[0][1]))
    try:
        os.rename(OUT, dst)
    except OSError as e:
        die('Не удалось переименовать out: %s' % e)
    print('Отложено в out-%s. Дальше — прогоны решений заново (на другой модели) тем же порядком.' % a.label)


def tree_files(root):
    res = []
    for dp, dn, fn in os.walk(root):
        for f in fn:
            res.append(rel_of(os.path.join(dp, f), root))
    return sorted(res)


def cmd_rejudge(a):
    dst = check_label(a.label)
    if not os.path.isdir(OUT):
        die('Папки out нет.')
    st = read_json(p('state.json'))
    if not st:
        die('В out нет state.json.')
    if os.path.exists(dst):
        die('Метка занята: папка %s уже есть.' % dst)
    if not closed_runs(st):
        die('Нет закрытых прогонов — судить заново нечего.')
    try:
        shutil.copytree(OUT, dst)
        fa, fb = tree_files(OUT), tree_files(dst)
        good = fa == fb and all(same_bytes(os.path.join(OUT, f), os.path.join(dst, f)) for f in fa)
    except OSError as e:
        good = False
        print('Ошибка копирования: %s' % e)
    if not good:
        shutil.rmtree(dst, ignore_errors=True)       # это наша неудачная копия; out не тронут
        die('Сверка копии байт в байт не сошлась — отказ, out не тронута.')
    for d in ('judge', 'tasks'):
        shutil.rmtree(p(d), ignore_errors=True)
    for f in ('map-plan.json', 'sheet-cases.json', 'marks.txt', 'report.html', 'RESULT.md'):
        if os.path.isfile(p(f)):
            os.remove(p(f))
    for sol in st['solutions']:
        for n in run_dirs(st, sol):
            cj = run_path(sol, n, 'cases.json')
            if os.path.isfile(cj):
                os.remove(cj)
    print('Работа прежнего судьи сохранена в out-%s. Запустите судью заново тем же текстом — на другой модели.' % a.label)


def analyze_dir(path):
    """Тот же анализ, что в report, но для названной папки out (корень out переключается на время расчёта)."""
    global OUT
    old = OUT
    OUT = path
    try:
        st = read_json(p('state.json'))
        if not st:
            return None, None
        return st, analyze(st)
    finally:
        OUT = old


def rank_of(vals):
    """{имя: место по S1}: 1 — лучший, равные — одинаковое место, нет данных — None."""
    r = {}
    for n, v in vals.items():
        if v is None:
            r[n] = None
        else:
            r[n] = 1 + sum(1 for w in vals.values() if w is not None and round(w, 9) > round(v, 9))
    return r


def sign(x, y):
    x, y = round(x, 9), round(y, 9)
    return '>' if x > y else ('<' if x < y else '=')


MERGE_TEMPLATE = r'''<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><title>Сведение вариантов: устойчив ли результат</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
/* Раскладка: липкая шапка с оглавлением; сверху вывод и таблица лиги; ниже главы с номерами, в каждой — панели с графиками. */
:root{color-scheme:light;--page:#f3f5f8;--surface:#ffffff;--surface2:#eef1f6;--ink:#131922;--ink2:#566170;--ink3:#8791a0;--grid:#e4e8ef;--axis:#c2c9d4;
--border:#dde2ea;--series:#257de0;--soft:#e9f1fd;--mute:#c9ced8;--neg:#e0524b;--c1:#257de0;--c2:#f47230;--c3:#00b894;--c4:#f2a600;
--q1:#cce3fd;--q2:#9dc8f7;--q3:#6aabf1;--q4:#338ced;--q5:#1b64be;--qa:#131922;--qb:#131922;--qc:#ffffff}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){color-scheme:dark;--page:#0d1014;--surface:#171b21;--surface2:#222831;--ink:#eceff3;--ink2:#a1abb8;--ink3:#737d8b;
--grid:#2a313b;--axis:#444d59;--border:#2a313b;--series:#338ced;--soft:#17283f;--mute:#465060;--neg:#eb6263;--c1:#338ced;--c2:#e76624;--c3:#00a888;--c4:#d28e05;
--q1:#0e3d7e;--q2:#1757ac;--q3:#2370cd;--q4:#338ced;--q5:#84b9f3;--qa:#ffffff;--qb:#0b0b0b;--qc:#0b0b0b}}
:root[data-theme="dark"]{color-scheme:dark;--page:#0d1014;--surface:#171b21;--surface2:#222831;--ink:#eceff3;--ink2:#a1abb8;--ink3:#737d8b;
--grid:#2a313b;--axis:#444d59;--border:#2a313b;--series:#338ced;--soft:#17283f;--mute:#465060;--neg:#eb6263;--c1:#338ced;--c2:#e76624;--c3:#00a888;--c4:#d28e05;
--q1:#0e3d7e;--q2:#1757ac;--q3:#2370cd;--q4:#338ced;--q5:#84b9f3;--qa:#ffffff;--qb:#0b0b0b;--qc:#0b0b0b}
:root{--shadow:0 1px 2px rgba(16,24,40,.05),0 4px 14px rgba(16,24,40,.05)}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--shadow:none}}
:root[data-theme="dark"]{--shadow:none}
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:64px}
body{margin:0;background:var(--page);color:var(--ink);font:14.5px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;-webkit-font-smoothing:antialiased}
h1,h2,h3{margin:0;text-wrap:balance;font-weight:650;letter-spacing:-.01em}
header{position:sticky;top:0;z-index:20;background:var(--surface);border-bottom:1px solid var(--border);padding:8px 28px;display:flex;flex-wrap:wrap;gap:6px 22px;align-items:center}
header b{font-size:14.5px;font-weight:650;white-space:nowrap;display:flex;align-items:center}
header b:before{content:"";width:11px;height:11px;border-radius:3px;background:var(--series);margin-right:10px}
nav{display:flex;flex-wrap:wrap;gap:2px;flex:1}
nav a{color:var(--ink2);text-decoration:none;font-size:13px;padding:5px 10px;border-radius:6px}nav a:hover{background:var(--surface2);color:var(--ink)}
.ctl{display:flex;gap:8px;align-items:center;font-size:13px;color:var(--ink2)}
.seg{display:inline-flex;background:var(--surface2);border-radius:8px;padding:2px}
.seg button{border:0;background:transparent;color:var(--ink2);padding:4px 11px;font:inherit;font-size:13px;border-radius:6px;cursor:pointer}
.seg button.on{background:var(--surface);color:var(--ink);box-shadow:0 0 0 1px var(--border)}
select{font:inherit;font-size:13px;color:var(--ink);background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:5px 8px;max-width:240px}
button:focus-visible,select:focus-visible,a:focus-visible,[tabindex]:focus-visible{outline:2px solid var(--series);outline-offset:2px}
main{max-width:1200px;margin:0 auto;padding:28px 28px 90px}
.warn{border-left:3px solid var(--c4);padding:8px 12px;background:var(--surface);border-radius:0 8px 8px 0;margin:0 0 14px;font-size:13.5px}
.hero{display:grid;grid-template-columns:minmax(330px,5fr) minmax(540px,8fr);gap:24px;align-items:start}
@media (max-width:1040px){.hero{grid-template-columns:1fr}}
.lead{padding:10px 6px}.lead h1{font-size:31px;line-height:1.14;margin-bottom:18px;letter-spacing:-.02em}
.meta{color:var(--ink3);font-size:12.5px;margin:18px 0 0}
.stats{display:flex;flex-wrap:wrap;row-gap:10px;margin:0 0 26px}.stats div{padding:0 14px;border-left:1px solid var(--border)}.stats div:first-child{padding-left:0;border-left:0}
.stats b{display:block;font-size:21px;font-weight:650;line-height:1.2}.stats span{font-size:12px;color:var(--ink2)}
.fig{display:flex;align-items:baseline;gap:14px;margin:0 0 4px}.fig b{white-space:nowrap;flex:none;font-size:64px;line-height:1;font-weight:650;letter-spacing:-.035em;color:var(--series)}
.fig span{color:var(--ink2);font-size:13.5px;max-width:230px;line-height:1.35}
.find{list-style:none;margin:22px 0 0;padding:0;display:grid;gap:11px}
.find li{display:grid;grid-template-columns:78px 1fr;gap:12px;font-size:14.5px;line-height:1.45;align-items:start}
.find li i{font-style:normal;font-size:11.5px;line-height:20px;text-align:center;border-radius:6px;background:var(--soft);color:var(--ink);margin-top:1px}
.find li.c{color:var(--ink2)}.find li.c i{background:var(--surface2);color:var(--ink2)}
.panel{background:var(--surface);border:1px solid var(--border);border-radius:14px;padding:20px 22px;min-width:0;box-shadow:var(--shadow)}
.panel h3{font-size:15px;margin:0 0 3px}.sub{color:var(--ink2);font-size:13px;margin:0 0 14px;max-width:70ch}
.note{color:var(--ink2);font-size:13px;margin:12px 0 0;max-width:80ch}
.lg{display:grid;font-size:13.5px;align-items:center;column-gap:10px;overflow-x:auto}
.lg .h{color:var(--ink3);font-size:12px;padding:0 0 8px;line-height:1.25;align-self:end}
.lg .r{display:contents;cursor:pointer}
.lg .r>div{padding:8px 0;border-top:1px solid var(--grid);height:100%;display:flex;align-items:center;min-width:0}
.lg .r:hover>div{background:var(--surface2)}.lg .r.f>div{background:var(--soft)}.lg .r>div:first-child{padding-left:6px;border-radius:8px 0 0 8px}.lg .r>div:last-child{padding-right:6px;border-radius:0 8px 8px 0}
.lg .r.top .rk{color:var(--ink);font-weight:650}.lg .r.top .t{font-weight:650}
.lg .n{font-variant-numeric:tabular-nums;justify-content:flex-end}.lg .rk{color:var(--ink3);font-variant-numeric:tabular-nums}
.nm{display:flex;align-items:center;gap:8px;min-width:0}.nm span.t{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:550}
.bdg{display:inline-flex;align-items:center;justify-content:center;min-width:22px;height:22px;padding:0 5px;border-radius:6px;background:var(--surface2);color:var(--ink);font-size:12px;font-weight:650;flex:none}
.bdg.f{background:var(--series);color:#fff}
.pill{display:inline-block;border-radius:10px;padding:0 7px;font-size:11.5px;line-height:18px;background:var(--surface2);color:var(--ink2);white-space:nowrap}
.cb{display:grid;grid-template-columns:1fr 46px;gap:10px;align-items:center;width:100%}
.ch{margin-top:40px}.ch-h{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:baseline;margin:0 0 16px;padding:26px 4px 0;border-top:1px solid var(--border)}
.ch-h i{font-style:normal;background:var(--ink);color:var(--surface);border-radius:6px;padding:0 7px;font-size:12px;font-weight:650;line-height:20px;font-variant-numeric:tabular-nums;position:relative;top:-2px}
.ch-h h2{font-size:21px}.ch-h p{margin:0;color:var(--ink2);font-size:13.5px}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(440px,1fr));gap:16px}.stack{display:grid;gap:16px}
.brow{display:grid;grid-template-columns:minmax(110px,190px) 1fr 58px;gap:12px;align-items:center;min-height:28px}
.bl{overflow:hidden;min-width:0}.bt{position:relative;height:10px;background:var(--surface2);border-radius:5px}
.bar{position:absolute;left:0;top:0;height:10px;border-radius:5px;background:var(--series);min-width:4px}.bar.m{background:var(--mute)}
.wh{position:absolute;top:-2px;height:14px;border-left:2px solid var(--ink);border-right:2px solid var(--ink)}
.wh:before{content:"";position:absolute;left:0;right:0;top:6px;border-top:2px solid var(--ink)}
.bv{font-size:13px;font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}
.sg{position:absolute;top:0;height:10px;border-radius:3px}
.dv{position:relative;height:12px}.dv:before{content:"";position:absolute;left:50%;top:-6px;bottom:-6px;border-left:1px solid var(--axis)}
.dv i{position:absolute;top:0;height:12px;background:var(--series)}.dv i.l{right:50%;border-radius:4px 0 0 4px;background:var(--neg)}.dv i.r{left:50%;border-radius:0 4px 4px 0}.dv i.m{background:var(--mute)}
.drow{display:grid;grid-template-columns:minmax(110px,190px) 34px 1fr 34px;gap:10px;align-items:center;min-height:28px}
.axis{display:grid;grid-template-columns:minmax(110px,190px) 1fr 58px;gap:12px;color:var(--ink3);font-size:11.5px;margin-top:4px}.axis div{display:flex;justify-content:space-between}
.legend{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:12.5px;color:var(--ink2);margin:0 0 12px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;vertical-align:-1px}
.scale{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--ink2);margin:0 0 12px}.scale i{display:inline-block;width:26px;height:10px;border-radius:2px;margin-left:-6px}
.key{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:12.5px;color:var(--ink2);margin:0 0 12px}.key span{display:inline-flex;gap:6px;align-items:center}
.hm{display:grid;gap:2px;font-size:12.5px;overflow-x:auto;align-items:stretch}
.hm .h{display:flex;justify-content:center;align-items:end;padding:0 0 4px}.hm .h.t{justify-content:flex-start;color:var(--ink3);font-size:12px}
.hm .rl{padding:5px 10px 5px 0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13.5px;min-width:0}
.hm .rl.click{cursor:pointer}.hm .rl.click:hover{color:var(--series)}.hm .rl small{color:var(--ink3);font-size:12px}
.hm .c{border-radius:5px;text-align:center;padding:6px 1px;font-variant-numeric:tabular-nums;white-space:nowrap}
.hm .q1{background:var(--q1);color:var(--qa)}.hm .q2{background:var(--q2);color:var(--qa)}.hm .q3{background:var(--q3);color:var(--qa)}.hm .q4{background:var(--q4);color:var(--qb)}.hm .q5{background:var(--q5);color:var(--qc)}
.hm .c.z{background:var(--surface2);color:var(--ink3)}.hm .c.na{background:transparent;color:var(--ink3)}
.hm .g{padding:4px 10px 4px 20px;font-size:13px;color:var(--ink2);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}
.hm .d{text-align:center;padding:4px 0}.hm .d.y{cursor:pointer}
.dot{display:inline-block;width:10px;height:10px;border-radius:50%;border:1.5px solid var(--axis)}.dot.y{background:var(--series);border-color:var(--series)}
.pop{grid-column:1/-1;background:var(--surface2);border-radius:8px;padding:10px 14px;font-size:13px;margin:2px 0 8px}.pop p{margin:3px 0}.pop .t{font-weight:600}
.lens{display:grid;gap:0 16px;font-size:13px;overflow-x:auto;align-items:center}
.lens .h{color:var(--ink3);font-size:12px;line-height:1.25;align-self:end;padding-bottom:8px}
.lens .rw{display:contents}.lens .rw>div{padding:6px 0;border-top:1px solid var(--grid);height:100%;display:flex;align-items:center;min-width:0}
.lens .rw>div.v{display:grid;grid-template-columns:40px minmax(40px,1fr);gap:8px;font-variant-numeric:tabular-nums}
.lens .v i{display:block;height:8px;border-radius:0 3px 3px 0;background:var(--series);min-width:2px}.lens .v i.m{background:var(--mute)}
.strip{position:relative;height:12px}.strip:before{content:"";position:absolute;left:0;right:0;top:50%;border-top:1px solid var(--grid)}
.strip u{position:absolute;top:5px;height:2px;background:var(--axis)}
.strip b{position:absolute;top:0;width:12px;height:12px;margin-left:-6px;border-radius:50%;background:var(--series);border:2px solid var(--surface)}.strip b.m{background:var(--mute)}
svg text{font:12px system-ui,-apple-system,"Segoe UI",sans-serif;fill:var(--ink)}svg text.a{fill:var(--ink3);font-size:11.5px}
details{margin-top:12px}summary{cursor:pointer;color:var(--ink2);font-size:13.5px}summary:hover{color:var(--ink)}
table{border-collapse:collapse;font-size:13px;margin-top:10px}th,td{border-bottom:1px solid var(--grid);padding:5px 12px;text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
th:first-child,td:first-child{text-align:left;white-space:normal}th{color:var(--ink3);font-weight:500;font-size:12px}
.scroll{overflow-x:auto}ul.plain{margin:8px 0;padding-left:18px}ul.plain li{margin:3px 0}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px 22px;margin:0 0 16px}
.kv div b{display:block;font-size:22px;font-weight:650;line-height:1.2}.kv div span{color:var(--ink2);font-size:12.5px}
.foot{margin:52px 0 0;color:var(--ink3);font-size:12.5px;text-align:center}
#tip{position:fixed;z-index:50;pointer-events:none;background:var(--ink);color:var(--surface);padding:7px 10px;border-radius:7px;font-size:12.5px;line-height:1.4;max-width:380px;display:none;white-space:pre-line}
@media print{header{position:static}.panel{break-inside:avoid}body{background:#fff}}
@media (prefers-reduced-motion: reduce){html{scroll-behavior:auto}}
.mg{display:grid;font-size:13.5px;align-items:center;column-gap:14px;overflow-x:auto}
.find{max-width:90ch}
.mg .h{color:var(--ink3);font-size:12px;padding:0 0 8px;line-height:1.25;align-self:end}
.mg .r{display:contents}.mg .r>div{padding:8px 0;border-top:1px solid var(--grid);height:100%;display:flex;align-items:center;min-width:0;gap:8px}
.mg .rk{font-variant-numeric:tabular-nums;font-weight:650;min-width:20px;text-align:right}
.mg .rk.off{background:var(--soft);border-radius:6px;padding:0 6px}
.mg .v{display:grid;grid-template-columns:22px minmax(50px,1fr) 44px;gap:8px;align-items:center;width:100%}
.sw{display:grid;gap:6px;font-size:13.5px}.sw div{padding:6px 0;border-top:1px solid var(--grid)}
</style></head><body>
<header><b>Сведение вариантов</b><nav id="nav"></nav></header>
<main id="main"></main><div id="tip"></div>
<script type="application/json" id="data">__DATA__</script>
<script>
(function(){
const D=JSON.parse(document.getElementById('data').textContent);
const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pc=v=>v==null?'—':(v*100).toFixed(v>0&&v<0.1?1:0).replace('.',',')+' %';
const LB=D.meta.labels||[],sols=(D.sols||[]).map(s=>s.name);
const M=(l,s)=>(D.metrics[l]&&D.metrics[l][s])||{};
const med=a=>{a=a.filter(x=>x!=null).sort((x,y)=>x-y);if(!a.length)return null;const k=a.length>>1;return a.length%2?a[k]:(a[k-1]+a[k])/2};
const mrank=s=>med(LB.map(l=>M(l,s).rank));const ms1=s=>med(LB.map(l=>M(l,s).S1));
const ORDER=sols.slice().sort((a,b)=>{const x=mrank(a),y=mrank(b);if(x==null&&y==null)return 0;if(x==null)return 1;if(y==null)return -1;return x-y||((ms1(b)||0)-(ms1(a)||0))});
const tip=t=>' data-tip="'+esc(t)+'"';
const panel=(title,sub,body)=>'<div class="panel"><h3>'+title+'</h3>'+(sub?'<p class="sub">'+sub+'</p>':'')+body+'</div>';
const plural=(n,a,b,c)=>{const m=n%100,k=n%10;return (m>10&&m<20?c:k===1?a:k>1&&k<5?b:c)};

function findings(){const out=[];const lead=LB.map(l=>{const s=sols.filter(x=>M(l,x).rank===1);return [l,s]});
 const names=lead.map(x=>x[1].join(', '));
 if(names.length&&names.every(n=>n&&n===names[0]))out.push(['','лидер','Во всех вариантах первое место у '+esc(names[0])+'.']);
 else out.push(['','лидер','Первое место зависит от варианта: '+lead.map(x=>esc(x[0])+' — '+esc(x[1].join(', ')||'нет данных')).join('; ')+'.']);
 const ra=D.rank_agree||[];if(ra.length){const v=ra.map(x=>x.same).filter(x=>x!=null);if(v.length){const lo=Math.min(...v),hi=Math.max(...v);
  out.push(['','порядок','Пары решений упорядочены одинаково в '+(lo===hi?pc(lo):pc(lo).replace(' %','')+'–'+pc(hi))+' случаев.'])}}
 const sw=(D.swaps||[]).length;out.push([sw?'':'c','перестановки',sw?('Пар решений, которые меняются местами от варианта к варианту: '+sw+'.'):'Ни одна пара решений не меняется местами.']);
 (D.outs||[]).filter(o=>o.same_runs_as).slice(0,3).forEach(o=>out.push(['c','судьи','Варианты '+esc(o.label)+' и '+esc(o.same_runs_as)+' — одни и те же прогоны, различается только судья.']));
 return out}

function hero(){const m=D.meta;const w=(m.warnings||[]).map(x=>'<div class="warn">'+esc(x)+'</div>').join('');
 const st=[[sols.length,plural(sols.length,'решение','решения','решений')],[LB.length,plural(LB.length,'вариант','варианта','вариантов')]];
 return w+'<div class="stack" id="top"><div class="lead"><h1>Устойчив ли результат</h1><div class="stats">'+st.map(x=>'<div><b>'+x[0]+'</b><span>'+x[1]+'</span></div>').join('')+'</div>'+
 '<ul class="find">'+findings().map(f=>'<li class="'+f[0]+'"><i>'+f[1]+'</i><span>'+f[2]+'</span></li>').join('')+'</ul>'+
 '<p class="meta">Вариант — отдельная папка результатов: другой судья на тех же прогонах или прогоны на другой модели. '+esc(m.date||'')+'</p></div>'+places()+'</div>'}

function places(){let h='<div class="mg" style="grid-template-columns:minmax(120px,1.4fr) 70px repeat('+LB.length+',minmax(150px,1fr))"><div class="h">решение</div><div class="h">сводное место</div>'+
 LB.map(l=>'<div class="h" title="'+esc(l)+'">'+esc(l)+': место и покрытие пула</div>').join('');
 ORDER.forEach(s=>{const mr=mrank(s);h+='<div class="r"><div><span class="nm"><span class="t">'+esc(s)+'</span></span></div><div><span class="rk">'+(mr==null?'—':String(mr).replace('.',','))+'</span></div>';
  LB.forEach(l=>{const x=M(l,s);const off=x.rank!=null&&mr!=null&&Math.abs(x.rank-mr)>=2;
   h+='<div'+tip(s+' — '+l+'\nместо '+(x.rank==null?'нет данных':x.rank)+'\nпокрытие пула '+pc(x.S1)+(x.S1min!=null&&x.S1max!=null&&x.S1max>x.S1min?' (от '+pc(x.S1min)+' до '+pc(x.S1max)+')':'')+'\nкейсов '+(x.cases==null?'—':Math.round(x.cases)))+'><div class="v"><span class="rk'+(off?' off':'')+'">'+(x.rank==null?'—':x.rank)+'</span>'+
    '<div class="bt">'+(x.S1==null?'':'<div class="bar" style="width:'+(x.S1*100)+'%"></div>')+'</div><div class="bv">'+pc(x.S1)+'</div></div></div>'});h+='</div>'});
 return '<div class="panel"><h3>Места решений в каждом варианте</h3><p class="sub">Строки — по сводному месту (медиана мест). Подсвечено место, которое отличается от сводного на два и больше.</p>'+h+'</div></div>'}

function agree(){const ra=D.rank_agree||[];if(!ra.length)return '';const g={};ra.forEach(x=>{g[x.a+'|'+x.b]=x;g[x.b+'|'+x.a]=x});
 let h='<div class="hm" style="grid-template-columns:minmax(120px,1fr) repeat('+LB.length+',minmax(60px,110px))"><div class="h t"></div>'+LB.map(l=>'<div class="h" style="font-size:12px;color:var(--ink2)">'+esc(l)+'</div>').join('');
 LB.forEach(a=>{h+='<div class="rl">'+esc(a)+'</div>';LB.forEach(b=>{const x=g[a+'|'+b];if(a===b||!x||x.same==null){h+='<div class="c na"></div>';return}
  const i=Math.min(4,Math.floor(x.same*5-1e-9));h+='<div class="c q'+(i+1)+'"'+tip(a+' и '+b+'\nодинаково упорядочено '+pc(x.same)+' пар решений из '+x.pairs)+'>'+Math.round(x.same*100)+'</div>'})});
 return panel('Насколько варианты согласны в порядке решений, %','Доля пар решений, которые два варианта упорядочили одинаково. 100 — порядок совпал полностью.',h+'</div>')}

function swaps(){const sw=D.swaps||[];if(!sw.length)return panel('Пары, которые меняются местами','Таких пар нет: порядок решений один во всех вариантах.','');
 return panel('Пары, которые меняются местами','По покрытию общего пула. Если различие мало, а место меняется — по этим данным решения не различить.',
 '<div class="sw">'+sw.slice(0,40).map(p=>'<div><b>'+esc(p.x)+'</b> и <b>'+esc(p.y)+'</b>: '+LB.filter(l=>p.order[l]).map(l=>esc(l)+' — '+(p.order[l]==='>'?esc(p.x)+' выше':p.order[l]==='<'?esc(p.y)+' выше':'наравне')).join('; ')+'</div>').join('')+(sw.length>40?'<div>… ещё '+(sw.length-40)+'</div>':'')+'</div>')}

function outs(){const o=D.outs||[];if(!o.length)return '';
 return panel('Что сравнивается','','<div class="scroll"><table><tr><th>вариант</th><th>требований</th><th>проверок в пуле</th><th>прогонов</th><th>прогонов в сравнении</th><th>человек согласен с судьёй</th><th>те же прогоны, что у</th></tr>'+
 o.map(x=>'<tr><td>'+esc(x.label)+'</td><td>'+(x.n_reqs==null?'—':x.n_reqs)+'</td><td>'+(x.n_groups==null?'—':x.n_groups)+'</td><td>'+(x.n_runs==null?'—':x.n_runs)+'</td><td>'+(x.runs_used==null?'—':x.runs_used)+'</td><td>'+(x.judge_check&&x.judge_check.n?pc(x.judge_check.agree)+' из '+x.judge_check.n:'не проверено')+'</td><td>'+esc(x.same_runs_as||'—')+'</td></tr>').join('')+'</table></div>')}

function method(){return '<div class="panel"><ul class="plain" style="max-width:86ch">'+
 ['Общий пул проверок у каждого варианта свой, поэтому покрытие между вариантами напрямую не сравнивается: сравниваются места решений и то, меняются ли они.',
 'Сводное место — медиана мест решения по вариантам. Скрипт ничего не усредняет «по смыслу» и не выбирает лучший вариант.',
 'Если варианты — разные судьи на одних прогонах, расхождение мест говорит о судье. Если это прогоны на разных моделях — о том, насколько решение зависит от модели.',
 'Согласие вариантов не доказывает правоту: модели одного семейства ошибаются одинаково. Оно говорит лишь, что порядок не случаен.'].map(x=>'<li>'+x+'</li>').join('')+'</ul></div>'}

const CH=[];const chapter=(id,title,desc,body)=>{if(!body)return '';CH.push([id,title]);const n=String(CH.length).padStart(2,'0');
 return '<section class="ch" id="'+id+'"><div class="ch-h"><i>'+n+'</i><h2>'+title+'</h2><p>'+desc+'</p></div>'+body+'</section>'};
document.getElementById('main').innerHTML=hero()+
 chapter('por','Порядок','где варианты расходятся','<div class="grid2">'+agree()+swaps()+'</div>')+
 chapter('var','Варианты','что именно сравнивается',outs())+
 chapter('metod','Как читать','и чему здесь нельзя верить',method())+'<p class="foot">Сведение собрано скриптом бенчмарка из папок результатов. Открывается без сети.</p>';
document.getElementById('nav').innerHTML='<a href="#top">Итог</a>'+CH.map(c=>'<a href="#'+c[0]+'">'+c[1]+'</a>').join('');
const tp=document.getElementById('tip');
document.addEventListener('mousemove',e=>{const t=e.target.closest&&e.target.closest('[data-tip]');if(!t){tp.style.display='none';return}
 tp.textContent=t.dataset.tip;tp.style.display='block';const w=tp.offsetWidth,hh=tp.offsetHeight;
 tp.style.left=Math.max(8,Math.min(window.innerWidth-w-8,e.clientX+14))+'px';tp.style.top=Math.max(8,Math.min(window.innerHeight-hh-8,e.clientY+16))+'px'});
})();
</script></body></html>
'''


def cmd_merge(a):
    cands = []
    warns = []
    if a.dirs:
        for d in a.dirs:
            if os.path.basename(d) != d or d in ('.', '..') or not (d == 'out' or d.startswith('out-')):
                die('Папка «%s»: нужны только папки рядом со скриптом вида out или out-МЕТКА (имя без пути).' % d)
            if not os.path.isdir(os.path.join(HERE, d)):
                die('Папки %s нет рядом со скриптом.' % d)
            cands.append(d)
    else:
        for d in sorted(os.listdir(HERE)):
            if d.startswith('out-') and os.path.isdir(os.path.join(HERE, d)):
                cands.append(d)
        if os.path.isfile(os.path.join(HERE, 'out', 'state.json')):
            cands.append('out')
    variants = []
    for d in cands:
        label = 'текущий' if d == 'out' else d[4:]
        path = os.path.join(HERE, d)
        st, A = analyze_dir(path)
        if st is None:
            warns.append('Вариант «%s» пропущен: в папке нет state.json.' % label)
            continue
        if A['pool_state'] == 'none' or not A['groups']:
            warns.append('Вариант «%s» пропущен: нет принятого общего пула.' % label)
            continue
        if A['pool_state'] == 'stale':
            warns.append('Вариант «%s»: пул устарел (посчитано как есть).' % label)
        variants.append({'label': label, 'path': path, 'st': st, 'A': A})
    if len(variants) < 2:
        for w in warns:
            print('Внимание: ' + w)
        die('Для сведения нужно не меньше двух вариантов с принятым пулом (найдено: %d).' % len(variants))
    count = {}
    for v in variants:
        for s in v['A']['sols']:
            count[s['name']] = count.get(s['name'], 0) + 1
    names = sorted(n for n, c in count.items() if c >= 2)
    for n, c in sorted(count.items()):
        if c < 2:
            warns.append('Решение «%s» есть только в одном варианте — в сведение не входит.' % n)
    metrics, outs, runs_sig = {}, [], {}
    for v in variants:
        A = v['A']
        lab = v['label']
        m = {}
        by_name = {s['name']: s['letter'] for s in A['sols']}
        s1 = {}
        for n in names:
            if n in by_name:
                g = A['agg'][by_name[n]]
                s1[n] = g['S1']['med']
                m[n] = {'S1': g['S1']['med'], 'S1min': g['S1']['min'], 'S1max': g['S1']['max'], 'S3': g['S3']['med'],
                        'T0': g['T0']['med'], 'S8': g['S8']['med'], 'S5': g['S5']['med'], 'S6': g['S6']['med'], 'cases': g['cases']['med'],
                        'minutes': g['minutes']['med']}
        rk = rank_of(s1)
        for n in m:
            m[n]['rank'] = rk[n]
        metrics[lab] = m
        sig = {}
        for r in A['runs']:
            sig['%s/%d' % (r['sol']['name'], r['n'])] = read_json(os.path.join(v['path'], 'runs', r['sol']['name'], str(r['n']), 'diff.json'))
        runs_sig[lab] = sig
        jc = A['judge_check']
        outs.append({'label': lab, 'n_reqs': len(A['reqs']), 'n_groups': len(A['groups']), 'n_runs': len(A['runs']),
                     'runs_used': A['K'], 'judge_check': jc if jc['n'] else None, 'same_runs_as': None})
    for o in outs:
        for other in outs:
            if other is not o and runs_sig[other['label']] == runs_sig[o['label']]:
                o['same_runs_as'] = other['label']
                break
    labels = [v['label'] for v in variants]
    rank_agree = []
    for i in range(len(labels)):
        for j in range(i + 1, len(labels)):
            x, y = labels[i], labels[j]
            common = [n for n in names if n in metrics[x] and n in metrics[y]
                      and metrics[x][n]['S1'] is not None and metrics[y][n]['S1'] is not None]
            tot = same = 0
            for k in range(len(common)):
                for l in range(k + 1, len(common)):
                    n1, n2 = common[k], common[l]
                    tot += 1
                    same += sign(metrics[x][n1]['S1'], metrics[x][n2]['S1']) == sign(metrics[y][n1]['S1'], metrics[y][n2]['S1'])
            rank_agree.append({'a': x, 'b': y, 'same': (same / tot) if tot else None, 'pairs': tot})
    swaps = []
    for k in range(len(names)):
        for l in range(k + 1, len(names)):
            n1, n2 = names[k], names[l]
            order = {lab: sign(metrics[lab][n1]['S1'], metrics[lab][n2]['S1']) for lab in labels
                     if n1 in metrics[lab] and n2 in metrics[lab] and metrics[lab][n1]['S1'] is not None and metrics[lab][n2]['S1'] is not None}
            if len(order) >= 2 and len(set(order.values())) > 1 and len(swaps) < 60:
                swaps.append({'x': n1, 'y': n2, 'order': order})
    Dm = {'meta': {'date': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'), 'labels': labels, 'n_sols': len(names), 'warnings': warns},
          'sols': [{'name': n} for n in names], 'outs': outs, 'metrics': metrics, 'rank_agree': rank_agree, 'swaps': swaps}
    mdir = os.path.join(HERE, 'merged')
    write_json(os.path.join(mdir, 'merge.json'), Dm)
    write_text(os.path.join(mdir, 'report.html'), MERGE_TEMPLATE.replace('__DATA__', json_for_html(Dm)))
    # RESULT.md: решения — буквами, варианты — В1, В2…
    vn = {lab: 'В%d' % (i + 1) for i, lab in enumerate(labels)}
    sl = {n: LETTERS[i] for i, n in enumerate(names)}
    L = ['# Сведение вариантов', '', 'Решений в сведении: %d. Вариантов: %d.' % (len(names), len(labels)), '']
    L += ['| Вариант | требований | групп пула | прогонов | прогонов в сравнении (K) |', '|---|---|---|---|---|']
    for o in outs:
        L.append('| %s | %d | %d | %d | %d |' % (vn[o['label']], o['n_reqs'], o['n_groups'], o['n_runs'], o['runs_used']))
    L += ['', 'S1 (медиана) и место внутри варианта:', '', '| Решение | ' + ' | '.join(vn[x] for x in labels) + ' |', '|---|' + '---|' * len(labels)]
    for n in names:
        cells = []
        for lab in labels:
            mm = metrics[lab].get(n)
            cells.append('нет данных' if not mm else '%s (%s)' % (fmt_val(mm['S1'], 'pct'), mm['rank'] if mm['rank'] is not None else '—'))
        L.append('| %s | ' % sl[n] + ' | '.join(cells) + ' |')
    L += ['', 'Доля одинаково упорядоченных по S1 пар решений:', '', '| Пара вариантов | доля | пар |', '|---|---|---|']
    for r in rank_agree:
        L.append('| %s–%s | %s | %d |' % (vn[r['a']], vn[r['b']], fmt_val(r['same'], 'pct'), r['pairs']))
    L += ['', 'Пар решений, меняющихся местами между вариантами: %d.' % len(swaps)]
    same_runs = [(vn[o['label']], vn[o['same_runs_as']]) for o in outs if o['same_runs_as']]
    L.append('Варианты с одним и тем же набором прогонов (различается только судья): %s.' % (', '.join('%s и %s' % x for x in same_runs) if same_runs else 'нет'))
    L.append('Предупреждений: %d.' % len(warns))
    write_text(os.path.join(mdir, 'RESULT.md'), '\n'.join(L) + '\n')
    print('Сведено вариантов: %d, решений: %d. Файлы: %s' % (len(labels), len(names), mdir))
    for w in warns:
        print('Внимание: ' + w)
    for r in rank_agree:
        print('Порядок по S1 совпал в %s пар (%d пар): %s и %s' % (fmt_val(r['same'], 'pct'), r['pairs'], r['a'], r['b']))
    print('Пар решений, меняющихся местами: %d.' % len(swaps))


# ----------------------------------------------------------------------------------------------- main


def main():
    ap = argparse.ArgumentParser(prog='bench.py', description='Динамический бенчмарк решений. Пишет только в out/ рядом со скриптом; '
                                 'проект только читает (единственное исключение — after --move-new).',
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd')
    s = sub.add_parser('init', help='создать/дополнить out/state.json')
    s.add_argument('--project')
    s.add_argument('--doc', action='append')
    s.add_argument('--solution', action='append')
    s = sub.add_parser('before', help='открыть прогон решения: снимок проекта')
    s.add_argument('name', metavar='ИМЯ')
    s.add_argument('--task', metavar='ТЕКСТ', help='текст задания, которое человек дал решению (хранится в карточке прогона)')
    s = sub.add_parser('after', help='закрыть прогон: снимок, разница, копия результатов, карточка, автотесты',
                       description='Закрывает последний открытый прогон. Проект НЕ меняется, кроме одного случая: с флагом --move-new '
                                   'все НОВЫЕ файлы прогона (которых не было в снимке before) ПЕРЕНОСЯТСЯ из проекта в '
                                   'out/runs/ИМЯ/N/moved/, а опустевшие новые папки убираются. Файлы, существовавшие до прогона, '
                                   'не трогаются никогда (изменённые и удалённые только перечисляются). Вернуть: restore ИМЯ.')
    s.add_argument('name', metavar='ИМЯ')
    s.add_argument('--results', nargs='+', metavar='ПУТЬ', help='копировать в results только эти файлы и папки (внутри проекта)')
    s.add_argument('--move-new', action='store_true', help='перенести новые файлы прогона из проекта в out/.../moved (это единственное изменение проекта)')
    s = sub.add_parser('restore', help='вернуть файлы из moved в проект, существующие не перезаписывая')
    s.add_argument('name', metavar='ИМЯ')
    s.add_argument('--run', type=int)
    s = sub.add_parser('junit', help='разобрать отчёты JUnit XML')
    s.add_argument('name', metavar='ИМЯ')
    s.add_argument('--run', type=int)
    s.add_argument('paths', nargs='+', metavar='ПУТЬ')
    sub.add_parser('next', help='следующее задание судье')
    s = sub.add_parser('check', help='проверить ответ судьи')
    s.add_argument('id')
    sub.add_parser('status', help='где остановились')
    sub.add_parser('sheet', help='выборка для отметок человека')
    sub.add_parser('report', help='out/report.html и out/RESULT.md')
    s = sub.add_parser('keep', help='отложить out в out-МЕТКА и начать заново (прогоны решений на другой модели)')
    s.add_argument('label', metavar='МЕТКА')
    s = sub.add_parser('rejudge', help='сохранить out в out-МЕТКА и убрать работу судьи (прогоны остаются)')
    s.add_argument('label', metavar='МЕТКА')
    s = sub.add_parser('merge', help='сравнить варианты: папки out-* и out; пишет только в merged/')
    s.add_argument('dirs', nargs='*', metavar='ПАПКА')
    a = ap.parse_args()
    if not a.cmd:
        ap.print_help()
        sys.exit(1)
    {'init': cmd_init, 'before': cmd_before, 'after': cmd_after, 'restore': cmd_restore, 'junit': cmd_junit,
     'next': cmd_next, 'check': cmd_check, 'status': cmd_status, 'sheet': cmd_sheet, 'report': cmd_report,
     'keep': cmd_keep, 'rejudge': cmd_rejudge, 'merge': cmd_merge}[a.cmd](a)


if __name__ == '__main__':
    main()
