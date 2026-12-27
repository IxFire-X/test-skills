"""The whole script of the page runs on the data of ``pult.build`` with a poor stand-in of the screen: a throw at its top is a page that shows nothing.  Run with node,
skipped where there is none."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_pult_data import DOC, _document, _report
from tests.test_pult_pick import _built
from tools import pult, pult_page

STAND_IN = r"""
const fs = require("fs"), html = fs.readFileSync(process.argv[2], "utf8");
const data = /<script type="application\/json" id="data">([\s\S]*?)<\/script>/.exec(html)[1];
const js = html.slice(html.lastIndexOf("<script>") + 8, html.lastIndexOf("</script>"));
// a call on what the screen gave is a method a browser has, and a selector names a class or an id the page has: else the script stops here as it stops in a browser
const METHODS = new Set(("add addEventListener after animate append appendChild arc at before beginPath bezierCurveTo blur clear clearRect click clip cloneNode close closePath closest codePointAt "
  + "concat contains createElement createElementNS createRange createTextNode createTreeWalker delete dispatchEvent entries every execCommand fill fillRect filter find "
  + "findIndex flat flatMap focus forEach get getAttribute getBoundingClientRect getClientRects getContext getElementById getItem getPropertyValue has hasAttribute includes "
  + "indexOf insertAdjacentElement insertBefore join keys lastIndexOf lineTo map match matches measureText moveTo nextNode observe open padStart pop preventDefault prepend "
  + "push pushState querySelector querySelectorAll rect reduce remove removeAttribute removeEventListener removeProperty repeat replace replaceAll replaceChildren replaceState "
  + "replaceWith requestAnimationFrame restore save scroll scrollBy scrollIntoView scrollTo search select selectNodeContents set setAttribute setItem setLineDash setProperty "
  + "setSelectionRange setTransform showModal slice some sort split startsWith stopPropagation stroke test then toFixed toLowerCase toString toUpperCase toggle toggleAttribute "
  + "translate trim trimEnd unobserve writeText").split(" "));
const styled = [...html.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map(got => got[1]).join(" ");
const classes = new Set([...styled.matchAll(/\.([A-Za-z_][\w-]*)/g)].map(got => got[1]));
for (const got of html.matchAll(/\b(?:class=|cls: )"([^"]*)"/g)) got[1].split(/\s+/).forEach(name => classes.add(name));
const selects = selector => {
  const bare = String(selector).replace(/\[[^\]]*\]/g, "");
  if (/[\[\]]/.test(bare)) throw new Error("no selector: " + selector);
  for (const [, sign, name] of bare.matchAll(/([.#])([\w-]+)/g)) if (!(sign === "." ? classes.has(name) : ids.has(name))) throw new Error("a selector of nothing on the page: " + selector);
};
const called = (name, given) => {
  if (name === "querySelector" || name === "querySelectorAll" || name === "closest" || name === "matches") selects(given[0]);
  else if (name && !METHODS.has(name)) throw new Error("no such method of the screen: " + name);
  return any();
};
const any = key => new Proxy(function () {}, {get: (o, k) => k === Symbol.toPrimitive ? () => 0 : k === "textContent" ? data : k === Symbol.iterator ? function* () {} : k === "length" ? 0 : any(typeof k === "string" ? k : ""),
  apply: (o, self, given) => called(key, given), construct: () => any(), set: () => true, has: () => true});
const no = () => {}, store = () => ({getItem: () => null, setItem: no});
// an element is there where the markup or the script gives something its id: a name of nothing is an error of the page, as null is in a browser
const ids = new Set([...html.matchAll(/\bid(?:=|: )"([\w-]+)"(?! \+)/g)].map(got => got[1])), heads = [...html.matchAll(/\bid: "([\w-]+)" \+/g)].map(got => got[1]);  // «id: "r-" + code»
const found = id => { if (!ids.has(id) && !heads.some(head => id.startsWith(head))) throw new Error("no element of the page: " + id); return any(); };
// the walk over the words of the header, which the strings are hung under, ends at once: any() would never end it
const page = new Proxy(any(), {get: (o, k) => k === "createTreeWalker" ? () => ({nextNode: () => null}) : k === "getElementById" ? found : o[k]});
const screen = {document: page, NodeFilter: {SHOW_TEXT: 4}, window: any(), location: {hash: process.argv[3] || "", reload: no}, history: {}, localStorage: store(), sessionStorage: store(), innerWidth: 1440, innerHeight: 1000,
  devicePixelRatio: 1, scrollY: 0, matchMedia: () => any(), addEventListener: no, removeEventListener: no, requestAnimationFrame: no, cancelAnimationFrame: no, setTimeout: no, clearTimeout: no,
  getComputedStyle: () => any(), ResizeObserver: any(), IntersectionObserver: any(), MutationObserver: any(), navigator: any(), performance: {now: () => 0}, scrollTo: no, Node: any(), CSS: any()};
process.stdout.write(String(new Function(...Object.keys(screen), js + "\n" + process.argv[4])(...Object.values(screen))));
"""
# in the part of the choice one case is taken out and «Готово» is pressed: that is the screen of the choice too
PRESS = "if (PICK) { set([MAIN[0]], false); recount(); changed(MAIN[0]); finish(true); } return PICK;"

# a document with no numbers of its own: the page names its requirements «№ n»
TEXT = "## Статьи\nСоздание статьи с заголовком.\nУдаление своей статьи.\n".encode()


def _page_with_a_gap() -> dict:
    """Every requirement has a case, and a case of one of them was rejected: the page says «подробность без кейса» and names the requirement."""
    document = _document([("TC-1", ["SREQ-1"], ["positive"], "HIGH"), ("TC-2", ["SREQ-2"], ["negative"], "MEDIUM")], lines={"SREQ-1": 2, "SREQ-2": 3})
    report = _report(acceptance={"outcome": "PARTIAL", "generated": 3, "accepted": 2, "removed": 1, "coverage_gaps": [{"requirement": "CREQ-2"}], "rework": None})
    report["counts"] = {**report["counts"], "completion": "COMPLETE"}
    return pult.build(report, document, {DOC: TEXT}, {"TC-1": 1, "TC-2": 2})["data"]


def test_a_gap_is_named_by_the_code_of_its_requirement() -> None:
    data = _page_with_a_gap()
    assert data["gaps"] == ["2"] and [row["code"] for row in data["requirements"] if row.get("gap")] == ["2"]  # the word «№» is put by the page


def _script(folder: Path, data: dict, part: str, then: str, swap: tuple[str, str] | None = None) -> str:
    """What the script of the page of *data* answers to *then*, run after it in the part *part*."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH: the script of the page is run only where it is")
    page, script = folder / "page.html", folder / "stand_in.js"
    made = pult_page.page(data)
    if swap:
        assert made.count(swap[0].encode()) >= 1, swap
        made = made.replace(swap[0].encode(), swap[1].encode())
    page.write_bytes(made)
    script.write_text(STAND_IN, encoding="utf-8")
    done = subprocess.run([node, str(script), str(page), part, then], capture_output=True, timeout=60)
    said = done.stderr.decode("utf-8", errors="replace")
    assert done.returncode == 0, said[max(said.find("Error:"), 0):][:900]  # from the error itself: the stack under it is long
    return done.stdout.decode("utf-8")


@pytest.mark.parametrize("part, choice", [("", "false"), ("#vybor", "true")], ids=["acceptance", "choice"])
def test_the_script_of_the_page_runs_to_its_end(tmp_path: Path, part: str, choice: str) -> None:
    assert _script(tmp_path, _page_with_a_gap(), part, PRESS) == choice


@pytest.mark.parametrize("swap", [('querySelector(".', 'querySelector(".no-'), ('$("lead").replaceChildren(', '$("lead").replaceChildrn(')], ids=["a selector of nothing", "no such method"])
def test_the_stand_in_stops_the_script_where_a_browser_does(tmp_path: Path, swap: tuple[str, str]) -> None:
    with pytest.raises(AssertionError, match="nothing on the page|no such method"):
        _script(tmp_path, _page_with_a_gap(), "", "return 1;", swap)


def test_a_question_of_no_requirement_is_not_denied_by_the_page(tmp_path: Path) -> None:
    document = _document([("TC-1", ["SREQ-1"], ["positive"], "HIGH")], lines={"SREQ-1": 2})
    data = pult.build(_report(), document, {DOC: TEXT}, {"TC-1": 1}, asked=[{"source_requirement_id": "SREQ-100", "what": "", "ask": "Что вернуть?"}])["data"]
    said = _script(tmp_path, data, "", "return HEAD.p;")
    assert said.endswith("Ещё 1 вопрос не привязан к требованиям: он в questions-for-analyst.md.") and "нет" not in said.split("Ещё")[1]


def test_a_variant_left_alone_stays_in_the_file(tmp_path: Path) -> None:
    then = 'set([byId.get("TC-5")], false); recount(); changed(byId.get("TC-5")); const got = choice(); finish(true); return JSON.stringify([got.n, got.off.length, totals().off]);'
    assert json.loads(_script(tmp_path, _built(), "#vybor", then)) == [7, 1, 1]  # eight cases, TC-6 of the same group stays


def test_an_element_the_page_does_not_have_is_an_error(tmp_path: Path) -> None:
    then = 'try { $("b-nowhere").hidden = true; return "silent"; } catch (e) { return e.message; }'
    assert _script(tmp_path, _page_with_a_gap(), "", then) == "no element of the page: b-nowhere"


def test_the_head_of_a_loss_says_the_requirements_left_without_a_check(tmp_path: Path) -> None:
    then = ('const some = ids => ids.map(id => byId.get(id)); set(some(["TC-2", "TC-7", "TC-8"]), false); recount(); const all = lossHead(); finish(); '
            'set(some(["TC-7", "TC-8"]), true); recount(); return JSON.stringify([all, lossHead()]);')
    assert json.loads(_script(tmp_path, _built(), "#vybor", then)) == ["Без проверки 4 требования; всего потеряно проверок: 5", "Потеряно проверок: 1"]  # T01 keeps a case, not its refusal


def test_both_windows_of_done_open_with_the_head_of_a_loss() -> None:
    text = (Path(__file__).resolve().parents[1] / "tools" / "pult_page.html").read_text(encoding="utf-8")
    assert text.count('lossHead() + ". Всё равно собрать строку?"') == 1 and text.count('el("b", {}, lossHead() + ". "), lossSay(LOST, 12)') == 1
