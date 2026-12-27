"""The cases of a set as one collection of Postman v2.1 (Insomnia reads it too), built by the code from the machine layer of the canonical document — never written by the
model.  The package neither sends nor runs it: the file is for the person.  A literal of a document never becomes a template, a name of a variable and its place are the code's
alone, a script is a fixed template whose only changing part is a literal, and the address of a stand is a variable that starts at a host that does not exist.  Pure: no input,
no output."""
from __future__ import annotations

import json
import math
import re
import unicodedata
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.parse import quote

from tools.case_projections import PARTS_SHOWN, RequestWriter, escape_human, labelled, request_parts, section_labels
from tools.pult import case_labels
from tools.secret_rules import signature_rule

SCHEMA = "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"
NO_HOST = "https://adres-stenda.invalid"  # the start of every address variable: a request sent before the person writes the address goes nowhere
RUN_MARK = "<метка прогона>"  # what a case writes into the records it makes (shared-data.md)
RUN_LABEL = "\ue002"  # its place in a literal while the request is built
SECRET = "\ue003"  # the place of a literal that reads as a secret
WARNING = ("В файле тестовые пароли и адреса API, после запуска в переменных остаются токены стенда. Postman под учётной записью может отправить их в своё облако")
ONLY_STAND = "Запускайте только на тестовом стенде: запросы уходят сами, подряд."
_RESERVED = re.compile("[\ue000-\ue003]")  # the marks of the builders: a literal that holds one gives no request
# a «{» that opens «{{», «{%», «{#» — what Postman and Insomnia read as a template — or stands before a mark that becomes a variable
_OPENING = re.compile(r"\{(?=[{%#\ue002\ue003]|\\ue00[23])")
_VERBS = frozenset(("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"))
_SECRET_NAMES = re.compile(r"authorization|cookie|token|secret|password|api[-_]?key|session|x-auth|csrf|subscription-key|access-key|signature", re.I)
_OVERRIDE = frozenset(("x-http-method-override", "x-http-method", "x-method-override", "_method"))  # a header, or the field of a form that reads the same
_PATH_BAD = re.compile(r"[\\<>#{}\s\x00-\x1f\x7f]")
_PATH_PARAMETER = re.compile(r"\{[A-Za-z0-9_.-]+\}")
_DOTS = frozenset((".", "..", "%2e", "%2e.", ".%2e", "%2e%2e"))
_REGEX_LIMIT = 200
_ESCAPED = re.compile(r"\\.")
_CLASS = re.compile(r"\[[^\]]*\]")
_STACKED = re.compile(r"[*+?}]\+|\)[*+{]|\(\?(?!:)|\\[1-9]|\\[AZzk]")  # possessive, a repeated group, a look or a named group, a reference, the ends Python writes its own way
_REPEAT = re.compile(r"(?<!\()(?:[*+?]|\{(?!\})(\d*)(,?)(\d*)\})\??")  # every repeat with its lazy form; «(?:» is none
_SPAN = 64  # a repeat with more counts than this is as costly as an open one
_CHOICES = 1024  # how many ways the short repeats may share out a text, with no open repeat; every open one costs _OPEN_COST of them
_OPEN_COST = 8
_MATCH_LIMIT = 2000  # signs of a text a pattern is tried on; a longer one is left to the person
_TEXT_LIMIT = 300
_NAME_LIMIT = 80


class _Unbuildable(Exception):
    """A step whose request the collection must not hold: the words say what the person does by hand."""


def literal(value: Any) -> str:
    """*value* as a literal of a script or of a JSON body: ASCII, no opening of a template, no tag."""
    return _escaped(json.dumps(value, ensure_ascii=True, allow_nan=False))


def _escaped(text: str) -> str:
    return _OPENING.sub(r"\\u007b", text).replace("<", "\\u003c")



def safe_pattern(pattern: str) -> bool:
    """A regular expression a script may run on the answer of a stand: short, no construction that JavaScript reads another way, none that can run for ever on a short answer."""
    if len(pattern) > _REGEX_LIMIT:
        return False
    bare = _CLASS.sub("x", _ESCAPED.sub(lambda match: match.group() if match.group()[1] in "123456789AZzk" else "x", pattern))
    if _STACKED.search(bare):
        return False
    choices, groups = 1, [1]  # the words to choose from in every group that is still open, the pattern itself first
    for sign in bare:
        if sign == "(":
            groups.append(1)
        elif sign == "|":
            groups[-1] += 1
        elif sign == ")" and len(groups) > 1:
            choices *= groups.pop()
    opened = 0 if bare.startswith("^") and groups[0] == 1 else 1  # with no start of its own it is tried from every sign: one more open repeat
    choices *= math.prod(groups)
    if choices * _OPEN_COST ** opened > _CHOICES:
        return False
    for repeat in _REPEAT.finditer(bare):
        sign, low, comma, high = repeat[0][0], repeat[1], repeat[2], repeat[3]
        if sign == "{":
            span = (1 if int(low) <= _SPAN else None) if not comma else max(int(high) - int(low or 0) + 1, 1) if high else None
        else:
            span = 2 if sign == "?" else None
        if span is None or span > _SPAN:
            opened += 1
        else:
            choices *= span
        if opened > 2 or choices * _OPEN_COST ** opened > _CHOICES:
            return False
    return True


def _secret(text: str) -> bool:
    return signature_rule(Path("literal.txt"), text.encode("utf-8", errors="replace")) is not None


def _one_line(value: Any, limit: int) -> str:
    """A text of a document or of the model as a name or a description holds it: one line, without the signs that are not seen or turn a text over, cut, no opening of a
    template; a text that holds a token is not shown."""
    seen = "".join(" " if unicodedata.category(sign) == "Cc" else sign for sign in str(value) if unicodedata.category(sign) != "Cf")
    if _secret(seen):
        return "[похоже на секрет — в файл не пошло]"
    text = _OPENING.sub("{ ", " ".join(seen.split()))
    return text if len(text) <= limit else text[:limit] + "…"


def _said(value: Any, limit: int = _TEXT_LIMIT) -> str:
    """A text of a document or of the model in a description: one line, visible, no markup."""
    return escape_human(_one_line(value, limit))


def _description(lines: Sequence[str]) -> dict[str, str]:
    return {"content": "\n\n".join(lines), "type": "text/plain"}


class _Names:
    """The variables of one file: every name is made here, of letters, digits and «_», and stands for one thing."""

    def __init__(self) -> None:
        self.taken: dict[tuple[str, ...], str] = {}
        self.legend: dict[str, str] = {}
        self.count: dict[str, int] = {}

    def of(self, key: tuple[str, ...], prefix: str, said: str) -> str:
        if key not in self.taken:
            self.count[prefix] = self.count.get(prefix, 0) + 1
            name = prefix if prefix in ("base_url", "auth_scheme") and self.count[prefix] == 1 else f"{prefix}{self.count[prefix]}"  # the one of its kind has no number
            self.taken[key] = name
            self.legend[name] = said
        return self.taken[key]


class _Collection(RequestWriter):
    """What the builders of a request write into a collection, for one case: a literal that cannot become a template, a variable by a name of the code."""

    def __init__(self, names: _Names, case: int, display_orders: dict[str, int], setups: dict[str, int], outputs: dict[tuple[str, str], tuple[str, set[str]]],
                 mark: Any = False) -> None:
        super().__init__(display_orders, setups, {}, parts=(mark or 0) >= PARTS_SHOWN)
        self.unsaid = "" if self.parts else ", в файл не попадает"  # a literal may stand in the words of the step: a set of the rule before keeps its bytes
        self.names, self.case, self.outputs = names, case, outputs

    def base(self, name: str, line: str) -> str:
        return "{{" + self.names.of(("base", name), "base_url", _said(line)) + "}}"

    def response(self, source: Mapping[str, Any], form: str) -> str:
        """The name of the variable of an output of this case, in the *form* its place needs: ``""``, ``"_u"`` of an address, ``"_j"`` inside a JSON string."""
        owner = str(source.get("step_id") or source.get("setup_id"))
        step = source["kind"] == "step_output"
        key = (owner, str(source["output_id"]))
        if key not in self.outputs:
            where = f"s{self.display_orders[owner]}" if step else f"p{self.setups[owner] + 1}"
            name = self.names.of(("out", str(self.case), *key), f"tk{self.case}_{where}_", f"{_said(source['output_id'])} из ответа — ставит скрипт коллекции")
            self.outputs[key] = (name, set())
        name, forms = self.outputs[key]
        forms.add(form)
        return name + form

    def variable(self, source: dict[str, Any], place: str) -> str:
        kind = source["kind"]
        if kind in ("step_output", "setup_output"):
            return "{{" + self.response(source, {"path": "_u", "query": "_u", "body": "_j"}.get(place, "")) + "}}"
        if kind == "environment":
            name = self.names.of(("env", str(source["name"])), "env", f"переменная окружения {_said(source['name'])} — впишите")
        elif kind == "fixture":
            name = self.names.of(("fix", str(source["name"])), "fix", f"фикстура {_said(source['name'])} — впишите")
        else:
            name = self.names.of(("sec", str(source.get("safe_label") or kind)), "sec", f"секрет {_said(source.get('safe_label') or kind)} — впишите, в файл не попадает")
        return "{{" + name + "}}"

    def secret_name(self, name: str) -> bool:
        return super().secret_name(name) if self.parts else _SECRET_NAMES.search(name) is not None

    def secret_header(self, name: str, source: dict[str, Any], value: Any) -> str:
        if source.get("kind") in ("step_output", "setup_output"):
            value = "{{" + self.response(source, "") + "}}"
            if name.casefold() != "authorization":
                return value
            scheme = self.names.of(("scheme",), "auth_scheme", "начало заголовка Authorization вместе с пробелом, как в документе (бывает «Bearer » или «Token ») — впишите один раз")
            return "{{" + scheme + "}}" + value
        return "{{" + self.names.of(("sec", name.casefold()), "sec", f"значение заголовка {_said(name)} — впишите{self.unsaid}") + "}}"

    def text(self, value: Any) -> str:
        text = super().text(value)
        if _OPENING.search(text):
            raise _Unbuildable("значение заголовка, поля формы или пути похоже на шаблон программы — экранировать его там нечем")
        return text

    def dumps(self, value: Any) -> str:
        return literal_body(value, sort=False)

    def dumps_whole(self, value: Any) -> str:
        return literal_body(value, sort=True)


def literal_body(value: Any, *, sort: bool) -> str:
    return _escaped(json.dumps(value, ensure_ascii=True, sort_keys=sort, separators=(",", ":"), allow_nan=False))


def _prepared(value: Any, secrets: list[str]) -> Any:
    """A literal of an input as the builders get it: the run label and a value that reads as a secret stand as marks; a literal that holds a mark gives no request."""
    if isinstance(value, str):
        if _RESERVED.search(value):
            raise _Unbuildable("в значении служебный знак")
        if _secret(value):
            secrets.append(value)
            return SECRET + str(len(secrets) - 1) + SECRET
        return value.replace(RUN_MARK, RUN_LABEL)
    if isinstance(value, Mapping):
        return {_prepared(key, secrets): _prepared(item, secrets) for key, item in value.items()}
    if isinstance(value, list):
        return [_prepared(item, secrets) for item in value]
    return value


# The fixed parts of the scripts.  Nothing of a document stands in them: what changes is a literal (``literal``) or a name of this module.  No «{{», «{%», «{#»: a script is
# read as a template too.
_NEW_LABEL_SCRIPT = [
    'let label = "";',
    'while (label.length < 6) { label += "abcdefghijklmnopqrstuvwxyz"[Math.floor(Math.random() * 26)]; }',
    'pm.collectionVariables.set("run_label", label);',
]  # the first request of a case: the variables outlive a run, and a label of the run before is taken on the stand
_LABEL_SCRIPT = [
    'if (!pm.collectionVariables.get("run_label")) {',
    '  let label = "";',
    '  while (label.length < 6) { label += "abcdefghijklmnopqrstuvwxyz"[Math.floor(Math.random() * 26)]; }',
    '  pm.collectionVariables.set("run_label", label);',
    '}',
]
_BODY_SCRIPT = [
    'const body = (() => { try { return pm.response.json(); } catch (error) { return undefined; } })();',
    'const at = (path) => path.reduce((o, k) => (o !== null && typeof o === "object" && Object.prototype.hasOwnProperty.call(o, k) ? o[k] : undefined), body);',
]
_BODY_OR_TEXT = [  # since ``PARTS_SHOWN``: an answer that is no JSON is checked as the text it is, an empty one is no body
    'const body = (() => { try { return pm.response.json(); } catch (error) { return pm.response.text() || undefined; } })();',
    _BODY_SCRIPT[1],
]
_SAVE_SCRIPT = [
    'const save = (name, value, forms) => {',
    '  ["", "_u", "_j"].forEach((form) => pm.collectionVariables.unset(name + form));',
    '  const plain = (typeof value === "number" && Number.isFinite(value)) || (typeof value === "string" && value !== "" && !/\\x7b[\\x7b\\x25\\x23]/.test(value) && !/[\\x00-\\x1f\\x7f]/.test(value) && !(forms.includes("_u") && (value === "." || value === "..")));',
    '  pm.test("значение для следующих запросов принято: " + name, () => { pm.expect(plain).to.eql(true); });',
    '  if (!plain) { return; }',
    '  const text = String(value);',
    '  pm.collectionVariables.set(name, text);',
    '  if (forms.includes("_u")) { pm.collectionVariables.set(name + "_u", encodeURIComponent(text)); }',
    '  if (forms.includes("_j")) { pm.collectionVariables.set(name + "_j", JSON.stringify(text).slice(1, -1)); }',
    '};',
]
_NUMBERED = {"greater_than": "above", "greater_or_equal": "at.least", "less_than": "below", "less_or_equal": "at.most"}


def build(document: Mapping[str, Any], mark: Any = False) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(the collection, what it holds)`` of the accepted cases of *document*, in their order, by the print rule *mark* of the set: a folder a case, the preparations first; the second — the numbers of the steps and
    of their requests, of the requests that delete and of those that delete at an address no step of the case made, with the labels of their cases."""
    names, labels = _Names(), case_labels(document, section_labels(document, mark))
    totals: dict[str, Any] = {"steps": 0, "requests": 0, "deletes": 0, "ready_deletes": 0, "delete_cases": []}
    built = [_case(names, index, case, labels[case["case_id"]], totals, mark) for index, case in enumerate(document["test_cases"], 1)]
    text = json.dumps(built, ensure_ascii=False)
    label = "run_label" in text  # an address, a body or a check reads it
    for first, item in ((at == 0, found) for folder in built for at, found in enumerate(_requests(folder["item"]))):
        before = item.pop("_unset", [])
        if label or before:
            named = _NEW_LABEL_SCRIPT if first and (mark or 0) >= PARTS_SHOWN else _LABEL_SCRIPT
            item["event"].insert(0, _event("prerequest", [*(named if label else []), *before]))
    metadata = document.get("metadata") or {}
    title = _one_line((metadata.get("subject") or {}).get("name") or document.get("document_id") or "Кейсы", _NAME_LIMIT)
    bases = [name for key, name in names.taken.items() if key[0] == "base"]
    variables = [{"key": name, "value": NO_HOST} for name in bases] + ([{"key": "auth_scheme", "value": ""}] if ("scheme",) in names.taken else [])
    legend = [f"{name} — {line}" for name, line in names.legend.items() if not name.startswith("tk") and re.search(rf"\b{name}\b", text)]
    said = [ONLY_STAND, *delete_lines(totals["deletes"], totals["ready_deletes"], totals["delete_cases"]), WARNING + ".",
            "Переменные коллекции: " + "; ".join(legend) + ".",
            "Всё, что коллекция создаёт на стенде, там и остаётся: уборки, кроме шагов самих кейсов, в ней нет."]
    collection = {"info": {"name": title, "schema": SCHEMA, "description": _description(said)}, "variable": variables, "item": built}
    return collection, totals


def render(collection: Mapping[str, Any]) -> bytes:
    return (json.dumps(collection, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def delete_lines(count: int, ready: int, cases: Sequence[str]) -> list[str]:
    if not count:
        return []
    named = f" ({', '.join(cases[:20])}{' и другие' if len(cases) > 20 else ''})" if cases else ""
    other = f", из них {ready} — по готовому адресу, а не тому, что создал кейс" if ready else ""
    return [f"Запросов, которые удаляют данные: {count}{named}{other}; просмотри их до запуска."]


def _requests(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [found for item in items for found in (_requests(item["item"]) if "item" in item else [item])]


def _event(listen: str, lines: Sequence[str]) -> dict[str, Any]:
    return {"listen": listen, "script": {"type": "text/javascript", "exec": list(lines)}}


def _case(names: _Names, index: int, case: Mapping[str, Any], label: str, totals: dict[str, Any], mark: Any = False) -> dict[str, Any]:
    setups = {item["setup_id"]: item["precondition_index"] for item in case.get("setup") or []}
    orders = {**{step["step_id"]: step["display_order"] for step in case["steps"]}, **{key: value + 1 for key, value in setups.items()}}
    outputs: dict[tuple[str, str], tuple[str, set[str]]] = {}
    manual: list[str] = []
    prepared, steps, done = [], [], set()
    for setup in sorted(case.get("setup") or [], key=lambda item: item["display_order"]):
        text = _said((case.get("preconditions") or [])[setup["precondition_index"]] if setup["precondition_index"] < len(case.get("preconditions") or []) else "")
        try:
            request = _request(_Collection(names, index, orders, setups, outputs, mark), setup)
            if request["method"] == "DELETE" or request["override"]:
                raise _Unbuildable("подготовка с удалением сама не запускается")
            prepared.append((setup, f"Подготовка к предусловию {setup['precondition_index'] + 1}", request))
            done.add(setup["precondition_index"])
        except _Unbuildable as error:
            line = f"Подготовить вручную: предусловие {setup['precondition_index'] + 1} ({error}) — {text}"
            if line not in manual:  # two preparations of one precondition left for one reason: the person prepares it once
                manual.append(line)
    manual += [f"Подготовить вручную: {_said(line)}" for number, line in enumerate(case.get("preconditions") or []) if number not in done and number not in setups.values()]
    for step in sorted(case["steps"], key=lambda item: item["display_order"]):
        totals["steps"] += 1
        try:
            request = _request(_Collection(names, index, orders, setups, outputs, mark), step)
            totals["requests"] += 1
            steps.append((step, f"Шаг {step['display_order']} · {_one_line(step['action'], _NAME_LIMIT)}", request))
        except _Unbuildable as error:
            why = f" ({error})" if str(error) else ""
            expected = "; ".join(_said(labelled(item["text"], item, case, mark)) for item in step["expectations"])
            manual.append(f"Шаг {step['display_order']} — сделайте вручную{why}: {_said(step['action'])}" + (f" Ожидается: {expected}" if expected else ""))
    checks = {id(op): _checks(op, case, names, index, orders, setups, outputs, mark) for op, _title, _request_ in steps}
    items = {id(op): _item(title, request, op, checks.get(id(op), ([], [])), outputs, mark) for op, title, request in [*prepared, *steps]}
    first = [*prepared, *steps]
    methods = {(str(op.get("step_id") or op.get("setup_id")), str(output["output_id"])): (request["method"], output["source"]["kind"])
               for op, _title, request in first for output in op.get("outputs") or []}
    scripted = [key for key in outputs if methods.get(key, ("", ""))[1] in ("http_status", "http_header", "http_body")]
    saved = [outputs[key][0] + form for key in scripted for form in ["", *sorted(outputs[key][1] - {""})]]
    if saved:
        items[id(first[0][0])]["_unset"] = [f'pm.collectionVariables.unset("{name}");' for name in saved]
    for key, (name, forms) in outputs.items():
        if key not in scripted:  # what no request of the case gives the script: the person writes it, under the names the requests read
            manual.append(f"Впишите в переменные коллекции {', '.join(name + form for form in sorted(forms))} значение «{_said(key[1])}»: скрипт взять его не может.")
    deletes = [request for _op, _title, request in first if request["method"] == "DELETE" or request["override"] == "DELETE"]
    if deletes:
        created = ["{{" + name + form + "}}" for key, (name, forms) in outputs.items() if methods.get(key, ("", ""))[0] in ("POST", "PUT") for form in forms]
        ready = sum(not any(mark in json.dumps(request, ensure_ascii=False) for mark in created) for request in deletes)
        totals["deletes"] += len(deletes)
        totals["ready_deletes"] += ready
        totals["delete_cases"].append(label.split()[0] if label else f"№ {index}")
        manual[:0] = [ONLY_STAND, *delete_lines(len(deletes), ready, [])]
    inner = [{"name": "Подготовка", "item": [items[id(op)] for op, _title, _request_ in prepared]}] if prepared else []
    name = f"{label} · {_one_line(case['title'], _NAME_LIMIT)}" if label else _one_line(case["title"], _NAME_LIMIT)
    return {"name": name, **({"description": _description(manual)} if manual else {}), "item": inner + [items[id(op)] for op, _title, _request_ in steps]}


def _request(writer: _Collection, op: Mapping[str, Any]) -> dict[str, Any]:
    """The request of a step or of a preparation as the collection writes it, or ``_Unbuildable`` with what keeps it from the collection."""
    operation = op["operation"]
    if operation is None:
        raise _Unbuildable("")
    secrets: list[str] = []
    inputs = [{**item, "source": {**item["source"], "value": _prepared(item["source"]["value"], secrets)}} if item["source"]["kind"] == "literal" else item for item in op["inputs"]]
    if operation["kind"] == "http":
        template = _prepared(operation["path"], secrets)
    else:
        template = next((item["source"]["value"] for item in inputs if item["target"].get("name") == "path" and item["source"]["kind"] == "literal"), None)
    if isinstance(template, str) and not _plain_path(template, parameters=operation["kind"] == "http"):
        raise _Unbuildable("путь с недопустимым знаком или выходом за свой каталог")
    parts = request_parts({"operation": {**operation, **({"path": template} if operation["kind"] == "http" else {})}, "inputs": inputs, "test_data": op.get("test_data")}, writer)
    if parts is None:
        raise _Unbuildable("запрос нельзя собрать из записи целиком")
    method, url, headers, body, form = parts
    if method not in _VERBS:
        raise _Unbuildable("метод, которого коллекция не шлёт")
    if any(name.casefold() == "host" for name, _value in headers):
        raise _Unbuildable("заголовок Host ведёт запрос на другой узел")
    base = url[:url.index("}}") + 2] if url.startswith("{{base_url") else ""
    segments = url[len(base):].split("?")[0].split("/")[1:]
    if not base or not url[len(base):].startswith("/") or any(part.casefold() in _DOTS for part in segments) or "" in segments[:-1]:
        raise _Unbuildable("адрес выходит за пределы стенда или своего пути")
    def shown(text: str) -> str:
        for number, value in enumerate([None, *secrets]):
            mark = RUN_LABEL if value is None else SECRET + str(number - 1) + SECRET
            for form_ in (mark, quote(mark, safe=""), json.dumps(mark, ensure_ascii=True)[1:-1]):
                if form_ in text:
                    name = "run_label" if value is None else writer.names.of(("sec", "literal", value), "sec", f"значение, похожее на секрет, — впишите{writer.unsaid}")
                    text = text.replace(form_, "{{" + name + "}}")
        return text

    override = next((value.strip().upper() or "?" for name, value in [*headers, *(field.split("=", 1) for field in form)] if name.casefold() in _OVERRIDE), "")
    return {"method": method, "url": shown(url), "header": [{"key": name, "value": shown(value)} for name, value in headers], "body": None if body is None else shown(body),
            "form": [tuple(shown(field).split("=", 1)) for field in form], "override": override}


def _plain_path(path: str, *, parameters: bool) -> bool:
    """Whether a path of a document stays on the stand and in its own folder: one «/» at the start, no «//», no sign that reads another way, no «.» or «..»."""
    bare = _PATH_PARAMETER.sub("x", path) if parameters else path
    head, _, query = bare.partition("?")
    return (bare.startswith("/") and "//" not in head and "://" not in head and not _PATH_BAD.search(bare.replace(RUN_LABEL, "x"))
            and not any(part.casefold() in _DOTS for part in head.split("/")))


def _checks(step: Mapping[str, Any], case: Mapping[str, Any], names: _Names, index: int, orders: dict[str, int], setups: dict[str, int], outputs: dict[tuple[str, str], tuple[str, set[str]]],
            mark: Any = False) -> tuple[list[str], list[str]]:
    """``(the lines of the script, the texts a person checks by eye)`` of a step's expectations."""
    writer = _Collection(names, index, orders, setups, outputs, mark)
    lines, by_eye = [], []
    for expected in sorted(step["expectations"], key=lambda item: item["display_order"]):
        found = [_assertion(writer, row) for row in sorted(expected["assertions"], key=lambda item: item["display_order"])]
        order = expected["display_order"]
        for number, check in enumerate(found, 1):
            if check is not None:
                said = " ".join(f"pm.expect({value}).{chain};" for value, chain in check)
                lines.append(f'pm.test({literal(f"ожидание {order}, проверка {number}")}, () => {{ {said} }});')
        if not found or None in found:
            by_eye.append(_said(labelled(expected["text"], expected, case, mark)))
    return lines, by_eye


_WORD = r"0-9A-Za-z_\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f\u0400-\u052f"  # what «\w» of the document takes: JavaScript reads it as Latin alone


def _for_javascript(pattern: str) -> str | None:
    """*pattern* as JavaScript reads it the way the document means it: the letters of «\\w» by name, the zero of «{,3}» written; None where that cannot be said so (the edge of a word, all but its letters)."""
    if re.search(r"\\[WbB]", _ESCAPED.sub(lambda found: found[0] if found[0][1] in "WbB" else "xx", pattern)):
        return None
    out, inside, index = [], False, 0
    while index < len(pattern):
        sign = pattern[index]
        if sign == "\\":
            pair = pattern[index:index + 2]
            out.append(pair if pair != "\\w" else _WORD if inside else f"[{_WORD}]")
            index += 2
            continue
        inside = sign == "[" or inside and sign != "]"
        out.append("{0," if not inside and pattern.startswith("{,", index) else sign)
        index += 2 if out[-1] == "{0," else 1
    return "".join(out)


def _pattern(value: str, pattern: str, meant: bool) -> list[tuple[str, str]] | None:
    """The check of a text against the pattern of an accepted document; None where a script cannot run it safely or it holds a token.  Only a text is tried: a pattern reads
    «undefined» and «null» as words.  *meant*: a pattern JavaScript reads another way is written for it (a set built by ``PARTS_SHOWN``)."""
    if not safe_pattern(pattern) or _secret(pattern) or _RESERVED.search(pattern):
        return None
    if meant and (pattern := _for_javascript(pattern) or "") == "":
        return None
    made = literal(pattern.replace(RUN_MARK, RUN_LABEL))
    if RUN_MARK in pattern:
        made += f'.split({literal(RUN_LABEL)}).join(pm.collectionVariables.get("run_label"))'
    too_long = literal(f"текст длиннее {_MATCH_LIMIT} знаков, проверить глазами")
    return [(f'typeof {value} === "string" ? {value}.length : 0', f"to.be.at.most({_MATCH_LIMIT}, {too_long})"),
            (f'typeof {value} === "string" && new RegExp({made}).test({value})', "to.eql(true)")]


def _assertion(writer: _Collection, row: Mapping[str, Any]) -> list[tuple[str, str]] | None:
    """The expectations of one assertion, each ``(what is looked at, the chain of chai)``; None where the record does not say it in a way a script can check.  A value that is
    not there — no field, no header, nothing saved by an earlier step — fails every check but «not exists»: left to chai, «not equal» passes on it."""
    actual, operator, expected = row["actual"], row["operator"], row.get("expected")
    kind = actual["kind"]
    if kind == "http_status":
        value = "pm.response.code"
    elif kind == "http_body":
        value = f"at({literal([part.replace('~1', '/').replace('~0', '~') for part in actual['pointer'].split('/')[1:]])})"
    elif kind == "http_header":
        value = f"pm.response.headers.get({literal(actual['name'])})"
    elif kind == "step_output":
        value = f"pm.collectionVariables.get({literal(writer.response(actual, ''))})"
    else:
        return None
    if operator == "exists":
        return [(f"{value} !== undefined", "to.eql(true)")]
    if operator == "not_exists":
        return [(f"{value} === undefined", "to.eql(true)")]
    if expected["kind"] == "regex":
        return _pattern(value, expected["pattern"], writer.parts) if operator == "matches" else None
    needed = [] if kind == "http_status" else [value]  # as they are read, before a conversion makes a text or a number of nothing
    if expected["kind"] == "literal":
        wanted, secrets = expected["value"], []
        try:
            prepared = json.dumps(_prepared(wanted, secrets), ensure_ascii=False)
        except _Unbuildable:
            return None
        if secrets:
            return None  # a check against a token stays with the person: no script holds one
        said = literal(prepared)
        if RUN_LABEL in prepared:
            said += f'.split({literal(RUN_LABEL)}).join(pm.collectionVariables.get("run_label"))'
        said = f"JSON.parse({said})"
        if kind == "step_output":  # a variable holds text
            if isinstance(wanted, (int, float)) and not isinstance(wanted, bool):
                value = f"Number({value})"
            elif not isinstance(wanted, str):
                return None
    elif expected["kind"] in ("step_output", "setup_output"):
        wanted, said = None, f"pm.collectionVariables.get({literal(writer.response(expected, ''))})"
        needed.append(said)
        value = f"String({value})"
    elif expected["kind"] in ("environment", "fixture", "secret_handle"):
        wanted, said = None, f"pm.collectionVariables.get({literal(writer.variable(expected, 'header').strip('{}'))})"
        needed.append(said)
        value = f"String({value})"
    else:
        return None  # the schema of a file, or a kind this module does not know: the person checks it
    if operator in ("equals", "not_equals"):
        chain = ("to.not.eql(" if operator == "not_equals" else "to.eql(") + said + ")"
    elif operator == "contains":
        chain = f"to.deep.include({said})"
    elif operator in _NUMBERED and isinstance(wanted, (int, float)) and not isinstance(wanted, bool):
        chain = f"to.be.{_NUMBERED[operator]}({said})"
    elif operator == "length_equals" and isinstance(wanted, int) and not isinstance(wanted, bool):
        chain = f"to.have.lengthOf({said})"
    else:
        return None
    return [*((f"{read} !== undefined", "to.eql(true)") for read in needed), (value, chain)]


def _item(title: str, request: Mapping[str, Any], op: Mapping[str, Any], checks: tuple[list[str], list[str]], outputs: dict[tuple[str, str], tuple[str, set[str]]], mark: Any = False) -> dict[str, Any]:
    lines, by_eye = checks
    body = ({"mode": "raw", "raw": request["body"], "options": {"raw": {"language": "json"}}} if request["body"] is not None
            else {"mode": "urlencoded", "urlencoded": [{"key": key, "value": value} for key, value in request["form"]]} if request["form"] else None)
    saves = []
    owner = str(op.get("step_id") or op.get("setup_id"))
    for output in op.get("outputs") or []:
        key = (owner, str(output["output_id"]))
        if key in outputs:
            name, forms = outputs[key]
            source = output["source"]
            value = ("pm.response.code" if source["kind"] == "http_status" else f"pm.response.headers.get({literal(source['name'])})" if source["kind"] == "http_header"
                     else f"at({literal([part.replace('~1', '/').replace('~0', '~') for part in source['pointer'].split('/')[1:]])})" if source["kind"] == "http_body" else None)
            if value is not None:
                saves.append(f"save({literal(name)}, {value}, {literal(sorted(forms - {''}))});")
    reads = _BODY_OR_TEXT if (mark or 0) >= PARTS_SHOWN else _BODY_SCRIPT
    script = ([*reads] if any("at(" in line for line in [*saves, *lines]) else []) + ([*_SAVE_SCRIPT] if saves else []) + saves + lines
    described = ["Проверить глазами: " + "; ".join(by_eye)] if by_eye else []
    return {"name": title, "request": {"method": request["method"], "header": request["header"], "url": request["url"], **({"body": body} if body else {}),
                                       **({"description": _description(described)} if described else {})}, "event": [_event("test", script)] if script else []}
