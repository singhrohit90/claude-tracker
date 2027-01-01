"""Machines and Profiles on the sessions page (v2 phase 1, plan 01-02: PAGE-01, PAGE-02, PAGE-03, COMP-01).

Three kinds of checks:
- node tests run the page's main <script> in a `vm` context with a small fake DOM (skipped without node);
- PageGolden compares the DOM the page builds with the DOM the pre-v2 page builds for the same snapshot
  (no profiles = the page renders exactly as before, D-01);
- CssBudget reads the <style> block in pure Python and checks, per window width, that the active row grid has one
  track per visible cell and fits the width (the LEARN 2026-12-12 width trap), with the CSS cascade applied.

The file reads only tracker_page.html (and the pre-v2 copy through git) and writes only into a
TemporaryDirectory; it never touches ~/.claude or ~/.claude-work. Labels in fixtures are made up.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PAGE = os.path.join(ROOT, "tracker_page.html")
NODE = shutil.which("node")


def page_text():
    with open(PAGE, encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------- node harness: the page script with a fake DOM
HARNESS_JS = r"""
const fs = require("fs"), vm = require("vm");
const [pageFile, scenarioFile] = process.argv.slice(2);
const html = fs.readFileSync(pageFile, "utf8");
const blocks = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
const main = blocks[1];   // the first block is the early theme script

class FakeEl {
  constructor(tag) { this.tagName = String(tag).toUpperCase(); this.className = ""; this.dataset = {}; this.style = {};
    this.attrs = {}; this.title = ""; this.value = ""; this.children = []; this.html = null; this.parent = null; }
  get classList() { const self = this, list = () => self.className.split(/\s+/).filter(Boolean);
    return { add(...c) { const l = list(); for (const x of c) if (!l.includes(x)) l.push(x); self.className = l.join(" "); },
      remove(...c) { self.className = list().filter(x => !c.includes(x)).join(" "); },
      toggle(c, force) { const has = list().includes(c), on = force === undefined ? !has : !!force;
        if (on && !has) this.add(c); if (!on && has) this.remove(c); return on; },
      contains(c) { return list().includes(c); } }; }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  set textContent(t) { this.children = t === "" || t == null ? [] : [String(t)]; this.html = null; }
  get textContent() { return this.children.map(c => typeof c === "string" ? c : c.textContent).join(""); }
  set innerHTML(h) { this.html = String(h); this.children = []; } get innerHTML() { return this.html || ""; }
  _add(x) { if (typeof x === "string" || typeof x === "number") return String(x); x.parent = this; return x; }
  append(...xs) { for (const x of xs) this.children.push(this._add(x)); }
  prepend(...xs) { this.children.unshift(...xs.map(x => this._add(x))); }
  replaceChildren(...xs) { this.children = xs.map(x => this._add(x)); this.html = null; }
  get firstChild() { return this.children[0] || null; } get lastChild() { return this.children[this.children.length - 1] || null; }
  focus() {} remove() {} replaceWith() {} scrollIntoView() {} addEventListener() {} select() {}
  contains() { return false; } matches() { return false; } closest() { return null; }
  getBoundingClientRect() { return { top: 0, bottom: 0, left: 0, right: 0, width: 0, height: 0 }; }
  get offsetHeight() { return 0; } get offsetWidth() { return 0; }
  *walk() { for (const c of this.children) if (typeof c !== "string") { yield c; yield* c.walk(); } }
  _test(sel) { if (sel.startsWith(".")) return this.classList.contains(sel.slice(1));
    return this.tagName === sel.toUpperCase(); }
  querySelector(sel) { if (!/^\.?[\w-]+$/.test(sel)) return null; for (const e of this.walk()) if (e._test(sel)) return e; return null; }
  querySelectorAll() { return []; }
}
const ids = {};
const document = {
  querySelector(sel) { if (!/^#[\w-]+$/.test(sel)) return null; return ids[sel] || (ids[sel] = new FakeEl("div")); },
  querySelectorAll() { return []; }, createElement(t) { return new FakeEl(t); },
  documentElement: new FakeEl("html"), body: new FakeEl("body"), activeElement: null, title: "", hidden: false,
  addEventListener() {}, execCommand() {},
};
const store = () => { const m = new Map(); return { getItem: k => m.has(k) ? m.get(k) : null,
  setItem: (k, v) => { m.set(k, String(v)); }, removeItem: k => { m.delete(k); } }; };
const calls = [];
const ctx = { document, localStorage: store(), sessionStorage: store(), navigator: {}, calls,
  fetch: (url, opts) => { calls.push([url, opts || null]); return new Promise(() => {}); },
  setTimeout: () => 0, setInterval: () => 0, clearTimeout() {}, clearInterval() {}, queueMicrotask, TextEncoder,
  confirm: () => true, CSS: { escape: s => s }, getSelection: () => ({ isCollapsed: true }), innerHeight: 800,
  innerWidth: 1500, scrollY: 0, scrollTo() {}, location: { reload() {} }, addEventListener() {}, console, Event: class {},
  FakeEl };
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext("Date.now=()=>Date.UTC(2026,11,12,12,0,0);", ctx);
vm.runInContext(main, ctx, { filename: "page.js" });
const out = vm.runInContext(fs.readFileSync(scenarioFile, "utf8"), ctx, { filename: "scenario.js" });
process.stdout.write(JSON.stringify(out === undefined ? null : out));
"""

# Shared scenario helpers. Everything is inside one IIFE with the test body, so no helper replaces a page global
# (the page has its own row() and show()). The body is the IIFE's code and ends with `return <value>`.
PRELUDE_JS = r"""
const T0 = "2026-12-12T10:00:00Z", T1 = "2026-12-12T11:00:00Z";
function item(id, extra) { return Object.assign({ kind: "session", id, name: "session " + id,
  cwd: "C:\\demo\\proj", state: "exited", start: T0, end: T1, host: "" }, extra || {}); }
function snapOf(extra) { const d = Object.assign({ generated: T1, run: "__RUN__", wsl: false, areas: [], legacy: [],
  batch: [], bad_lines: 0, last_error: "", backup: {}, diff_warnings: [],
  groups: { running: [], parked: [], notparked: [], done: [] } }, extra || {});
  return d; }
function showSnap(d) { apply(d); render(); }
function dump(e) { if (typeof e === "string") return e;
  const o = { tag: e.tagName, cls: e.className, title: e.title };
  if (e.className === "dot") o.title = "";   // new: the dot says what its colour means
  if (e.html != null) o.html = e.html;
  if (Object.keys(e.dataset).length) o.dataset = Object.assign({}, e.dataset);
  if (Object.keys(e.attrs).length) o.attrs = Object.assign({}, e.attrs);
  if (e.checked !== undefined) o.checked = e.checked; if (e.disabled !== undefined) o.disabled = e.disabled;
  if (e.hidden !== undefined) o.hidden = e.hidden;
  o.kids = e.children.map(dump); return o; }
function box(id) { return document.querySelector("#" + id); }
function chipEls(id) { return [...box(id).walk()].filter(e => e.tagName === "LABEL" && e.classList.contains("chip")); }
function chipList(id) { return chipEls(id).map(ch => { const inp = ch.children.find(c => typeof c !== "string" && c.tagName === "INPUT");
  return [inp.dataset.k, ch.children.filter(c => typeof c === "string").join(""), ch.classList.contains("on")]; }); }
function tick(id, k) { const ch = chipEls(id).find(ch => ch.children.some(c => typeof c !== "string" && c.tagName === "INPUT" && c.dataset.k === k));
  if (!ch) throw new Error("no chip " + k + " in #" + id);
  ch.children.find(c => typeof c !== "string" && c.tagName === "INPUT").onchange(); }
function rows() { return [...box("main").walk()].filter(e => e.classList.contains("row")); }
function shown() { return rows().map(r => r.dataset.k); }
function rowEl(k) { return rows().find(r => r.dataset.k === k); }
function lineOf(k) { return rowEl(k).children[0]; }
function whereOf(k) { return lineOf(k).children.find(c => typeof c !== "string" && c.classList.contains("env")); }
function nameCell(k) { return lineOf(k).children.find(c => typeof c !== "string" && c.classList.contains("namec")); }
function whereCells() { return rows().map(r => dump(r.children[0].children.find(c => typeof c !== "string" && c.classList.contains("env")))); }
function all(cls) { return [...box("main").walk()].filter(e => e.classList.contains(cls)); }
function stateCounts() { return chipEls("counts").map(ch => [ch.children.find(c => typeof c !== "string" && c.tagName === "INPUT").dataset.k,
  ch.children.find(c => typeof c !== "string" && c.tagName === "B").textContent]); }
function posted(url) { return calls.filter(c => c[0] === url).map(c => JSON.parse(c[1].body)); }
function htmls(e) { const out = []; for (const x of [e, ...e.walk()]) if (x.html != null) out.push(x.html); return out; }
"""


def run_page(body, page=None):
    """Run the page script under node with the fake DOM, then `body` (JS ending in `return <value>`); returns the
    value as Python data. `page` is the page's text (default: tracker_page.html as it is now)."""
    with tempfile.TemporaryDirectory() as d:
        h, p, s = (os.path.join(d, n) for n in ("harness.js", "page.html", "scenario.js"))
        with open(h, "w", encoding="utf-8") as f:
            f.write(HARNESS_JS)
        with open(p, "w", encoding="utf-8") as f:
            f.write(page if page is not None else page_text())
        with open(s, "w", encoding="utf-8") as f:
            f.write("(()=>{\n" + PRELUDE_JS + "\n" + body + "\n})()")
        r = subprocess.run(["node", h, p, s], capture_output=True, text=True, encoding="utf-8", timeout=60,
                           env=dict(os.environ, TZ="UTC"))
    if r.returncode != 0:
        raise AssertionError("node failed: " + r.stderr[-3000:])
    return json.loads(r.stdout)


def drop_zone_note(node):
    """(a copy of a dump without every kid whose cls is "zonenote", how many were removed): the footer zone note is
    the one element the new page adds to #main (plan 05-03, D-19)."""
    if not isinstance(node, dict):
        return node, 0
    out, n = dict(node), 0
    if "kids" in node:
        kids = []
        for k in node["kids"]:
            if isinstance(k, dict) and k.get("cls") == "zonenote":
                n += 1
                continue
            c, m = drop_zone_note(k)
            kids.append(c)
            n += m
        out["kids"] = kids
    return out, n


def drop_countdown(node):
    """(a copy of a dump without the footer's countdown element and without the old fixed words for the same, how many
    of the two were removed): the footer counts down to the next refresh now."""
    if isinstance(node, str):
        return node.replace(" \u00b7 refreshes every 30 s", ""), int(" \u00b7 refreshes every 30 s" in node)
    if not isinstance(node, dict):
        return node, 0
    out, n = dict(node), 0
    if "kids" in node:
        kids = []
        for k in node["kids"]:
            if isinstance(k, dict) and k.get("cls") == "nextin":
                n += 1
                continue
            c, m = drop_countdown(k)
            kids.append(c)
            n += m
        out["kids"] = kids
    return out, n


def drop_row_mute(node):
    """(a copy of a dump without every kid whose cls holds the class "mutebtn", how many were removed): the row 🔕
    is the one control plan 05.1-02 adds to each session row (D-19, D-21)."""
    if not isinstance(node, dict):
        return node, 0
    out, n = dict(node), 0
    if "kids" in node:
        kids = []
        for k in node["kids"]:
            if isinstance(k, dict) and "mutebtn" in str(k.get("cls") or "").split():
                n += 1
                continue
            c, m = drop_row_mute(k)
            kids.append(c)
            n += m
        out["kids"] = kids
    return out, n


def session_rows(node):
    """How many session rows a dump holds: a dataset.k starting with "session:" and a cls whose first word is "row"."""
    if not isinstance(node, dict):
        return 0
    cls = str(node.get("cls") or "").split()
    k = str((node.get("dataset") or {}).get("k", ""))
    n = 1 if cls[:1] == ["row"] and k.startswith("session:") else 0
    return n + sum(session_rows(c) for c in node.get("kids", []))


def drop_details(node):
    """(the tree without the rows' opened details, the rows it has). The details were laid out anew after v2 and are
    checked by test_page_details.py; here every row must have had exactly one of them."""
    rows = []

    def walk(n):
        if not isinstance(n, dict):
            return n
        kids = n.get("kids", [])
        kept = [c for c in kids if not (isinstance(c, dict) and str(c.get("cls") or "").split()[:1] == ["detail"])]
        if str(n.get("cls") or "").split()[:1] == ["row"]:
            assert len(kids) - len(kept) == 1, "a row without exactly one details block: %r" % n.get("cls")
            rows.append(n)
        return dict(n, kids=[walk(c) for c in kept])

    return walk(node), len(rows)


def merge_base():
    """The commit before v2 (8a54348) as seen from HEAD; None when git or that commit is missing, or when it is HEAD
    itself (then the page would be compared with itself)."""
    if not shutil.which("git"):
        return None
    for ref in ("8a54348b714e815dcbb9823a7865ab0463c46932",):   # main before v2
        r = subprocess.run(["git", "-C", ROOT, "merge-base", "HEAD", ref], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            base = r.stdout.strip()
            head = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
            return None if base == head else base
    return None


def old_page(base):
    r = subprocess.run(["git", "-C", ROOT, "show", base + ":tracker_page.html"], capture_output=True)
    return r.stdout.decode("utf-8") if r.returncode == 0 else None


GOLDEN_FIXTURE = r"""
const v2 = __V2__, M = "office laptop";
const add = x => v2 ? Object.assign({ machine: M, profile: "" }, x) : x;
const d = snapOf({ wsl: true, areas: [{ name: "demo", folders: ["C:\\demo"] }],
  groups: { running: [add(item("r1", { state: "running", name: "running one" }))],
    parked: [add(item("p1", { state: "parked", marked: T1, mark: "park", resume: "claude --resume p1",
      comments: [{ id: "c1", text: "a note", at: T0 }], cost: 1.25,
      artifacts: [{ url: "https://claude.ai/public/artifacts/demo", title: "demo page", at: T0 }] }))],
    notparked: [add(item("e1", { resume: "claude --resume e1" })), add(item("w1", { host: "wsl", cwd: "/home/demo/proj" }))],
    done: [] },
  legacy: [{ kind: "legacy", name: "old row", cwd: "C:\\demo\\old", id: "", artifacts: [], resume: "", batch: false, repos: [] }],
  batch: [{ kind: "legacy", name: "batch row", cwd: "C:\\demo\\b", id: "b1", artifacts: [], resume: "", batch: true, repos: [] }] });
if (v2) { d.machine = M; d.profiles = []; }
showSnap(d);
return ["main", "counts", "envs", "areas", "profiles", "machines"].map(id => dump(box(id)));
"""


@unittest.skipUnless(NODE, "node not installed")
class PageGolden(unittest.TestCase):
    """No profiles (v1 snapshot, or v2 with one machine and no profiles): the page builds the same DOM as the
    pre-v2 page (COMP-01, D-01)."""

    def golden(self, v2):
        base = merge_base()
        if not base:
            self.skipTest("no pre-v2 commit to compare with (git or commit 8a54348 missing, or HEAD is that commit)")
        old = old_page(base)
        if old is None:
            self.skipTest("the pre-v2 commit has no tracker_page.html")
        body = GOLDEN_FIXTURE.replace("__V2__", "true" if v2 else "false")
        new_dump, old_dump = run_page(body), run_page(body, old)
        new_dump[0], removed = drop_zone_note(new_dump[0])
        self.assertEqual(removed, 1, "the footer zone note is not in #main exactly once")
        new_dump[0], removed = drop_row_mute(new_dump[0])
        self.assertGreater(removed, 0, "the row mute control is not on every session row exactly once")
        self.assertEqual(removed, session_rows(new_dump[0]), "the row mute control is not on every session row exactly once")
        (new_dump[0], removed), (old_dump[0], old_removed) = drop_countdown(new_dump[0]), drop_countdown(old_dump[0])
        self.assertEqual((removed, old_removed), (1, 1), "the footer says once when it refreshes")
        (new_dump[0], rows), (old_dump[0], old_rows) = drop_details(new_dump[0]), drop_details(old_dump[0])
        self.assertEqual(rows, old_rows)
        self.assertGreater(rows, 0)
        for n, name in enumerate(("#main", "#counts", "#envs", "#areas")):
            self.assertEqual(new_dump[n], old_dump[n], name + " differs from the pre-v2 page")
        self.assertEqual(new_dump[4]["kids"], [])          # #profiles stays empty
        self.assertEqual(new_dump[5]["kids"], [])          # #machines stays empty
        self.assertGreater(len(json.dumps(new_dump[0])), 2000)   # the list really rendered

    def test_v1_snapshot_renders_as_before(self):
        self.golden(False)

    def test_v2_single_profile_snapshot_renders_as_before(self):
        self.golden(True)


# ---------------------------------------------------------------- CSS: cascade and width budget per window width
WIDTHS = (500, 990, 991, 1235, 1236, 1252, 1253, 1464, 1465, 1700)
CELLS = ("caret", "dot", "namec", "env", "sig", "dirc", "when", "cmt", "pend", "cost", "art")
GUTTER = 17          # Chrome's scrollbar gutter (html{scrollbar-gutter:stable})
SIMPLE = re.compile(r"^(\.line>)?((?:\.[\w-]+)+)$")


def css_rules(css):
    """[(selector list, {prop: value}, (min, max) or None, order)] for plain rules and @media width blocks; any
    other @ block (keyframes, colour scheme, reduced motion) is left out."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out, n = [], [0]

    def decls(body):
        d = {}
        for part in body.split(";"):
            if ":" in part:
                k, v = part.split(":", 1)
                d[k.strip().lower()] = v.strip()
        return d

    def walk(text, cond):
        i = 0
        while i < len(text):
            j = text.find("{", i)
            if j < 0:
                break
            head = text[i:j].strip()
            depth, k = 1, j + 1
            while depth:
                depth += {"{": 1, "}": -1}.get(text[k], 0)
                k += 1
            inner = text[j + 1:k - 1]
            if head.startswith("@"):
                if head.startswith("@media") and cond is None:
                    feats = re.findall(r"\(([^)]*)\)", head)
                    lo, hi, ok = 0, 10 ** 6, True
                    for f in feats:
                        m = re.fullmatch(r"\s*(min|max)-width\s*:\s*(\d+)px\s*", f)
                        if not m:
                            ok = False
                        elif m.group(1) == "min":
                            lo = int(m.group(2))
                        else:
                            hi = int(m.group(2))
                    if ok and feats:
                        walk(inner, (lo, hi))
            else:
                n[0] += 1
                out.append(([s.strip() for s in head.split(",")], decls(inner), cond, n[0]))
            i = k
    walk(css, None)
    return out


def active(rule, w):
    return rule[2] is None or rule[2][0] <= w <= rule[2][1]


def cascade(rules, classes, prop, w):
    """The value of `prop` for an element with `classes` at window width `w`: among rules whose selector is `.a.b`
    or `.line>.a.b` with every class on the element, more classes win, then the later rule; other forms skipped."""
    best = None
    for r in rules:
        if not active(r, w) or prop not in r[1]:
            continue
        for sel in r[0]:
            m = SIMPLE.match(sel)
            if not m:
                continue
            cls = m.group(2)[1:].split(".")
            if not set(cls) <= set(classes):
                continue
            spec = len(cls) + (1 if m.group(1) else 0)
            key = (spec, r[3])
            if best is None or key > best[0]:
                best = (key, r[1][prop])
    return best[1] if best else None


def px(v):
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)px", v.strip())
    if not m:
        raise ValueError("not a px size: " + v)
    return float(m.group(1))


def sides(v):
    """Left and right of a `padding` shorthand."""
    p = v.split()
    left = p[3] if len(p) == 4 else p[1] if len(p) > 1 else p[0]
    right = p[1] if len(p) > 1 else p[0]
    return px(left) if left != "0" else 0.0, px(right) if right != "0" else 0.0


def tracks(template):
    """Track minimums of a grid-template-columns value: px, the first argument of minmax(), 0 for fr and auto."""
    out, depth, cur = [], 0, ""
    for ch in template.strip() + " ":
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == " " and depth == 0:
            if cur:
                out.append(cur)
            cur = ""
        else:
            cur += ch
    mins = []
    for t in out:
        m = re.fullmatch(r"minmax\(([^,]+),.*\)", t)
        t = m.group(1).strip() if m else t
        if t.endswith("fr") or t == "auto":
            mins.append(0.0)
        else:
            mins.append(px(t))
    return mins


def rule_for(rules, selector):
    """Merged declarations of the plain (non-media) rules whose selector list holds `selector`."""
    d = {}
    for r in rules:
        if r[2] is None and selector in r[0]:
            d.update(r[1])
    return d


class CssBudget(unittest.TestCase):
    """Pure Python (no node): every grid fits its window and has one track per visible cell (PAGE-03, D-14)."""

    @classmethod
    def setUpClass(cls):
        page = page_text()
        cls.page = page
        cls.rules = css_rules(page[page.index("<style>") + 7:page.index("</style>")])

    def visible(self, cell, w, extra=()):
        return cascade(self.rules, (cell,) + tuple(extra), "display", w) != "none"

    def budget(self, w, env_classes=("win",)):
        rules = self.rules
        line = [r for r in rules if r[0] == [".line"] and "grid-template-columns" in r[1]]
        self.assertGreaterEqual(len(line), 4, "fewer than four .line grid rules found")
        template = cascade(rules, ("line",), "grid-template-columns", w)
        mins = tracks(template)
        extra = {"env": env_classes}
        cells = [c for c in CELLS if self.visible(c, w, extra.get(c, ()))]
        self.assertEqual(len(mins), len(cells), "at %d px: %d tracks for %d visible cells %s" % (w, len(mins), len(cells), cells))
        base = rule_for(rules, ".line")
        gap = px(base["gap"])
        lpad = sum(sides(base["padding"]))
        mpad = sum(sides(rule_for(rules, "main")["padding"]))
        border = 2 * px(rule_for(rules, ".list")["border"].split()[0])
        side = px(rule_for(rules, "#side")["width"])
        above = any(active(r, w) and r[2] is not None and "#shell" in r[0] and r[1].get("display") == "block" for r in rules)
        need = sum(mins) + gap * (len(mins) - 1) + lpad + border + mpad + (0 if above else side) + GUTTER
        return dict(mins=mins, cells=cells, need=need)

    def test_colhead_cell_order_is_the_one_checked(self):
        self.assertIn('["namec","Session"],["env","Where"],["sig","State"],["dirc","Project"],["when","Last active"],'
                      '["cmt",""],["pend","Tasks"],["cost","Cost"],["art","Artifacts"]', self.page)

    def test_every_grid_fits_with_one_track_per_visible_cell(self):
        for w in WIDTHS:
            for env_cls in (("win",), ("wsl",), ("win", "two"), ("wsl", "two")):
                with self.subTest(width=w, env=env_cls):
                    b = self.budget(w, env_cls)
                    self.assertLessEqual(b["need"], w, "at %d px the row needs %d px" % (w, b["need"]))
                    if w >= 1465:
                        self.assertEqual(b["mins"][b["cells"].index("env")], 112)   # Where track stays 112 px
                    if "two" in env_cls and "env" in b["cells"]:
                        track = b["mins"][b["cells"].index("env")]
                        pad = cascade(self.rules, ("env",) + env_cls, "padding-left", w)
                        left = px(pad) if pad else 0.0
                        shorthand = cascade(self.rules, ("env",) + env_cls, "padding", w)
                        if shorthand and not pad:
                            left = sides(shorthand)[0]
                        self.assertGreaterEqual(track - left, 60, "two-line Where text too narrow at %d px" % w)

    def test_known_budgets(self):
        # the frozen grids, as measured in Chrome: the parser reads them right
        self.assertEqual(self.budget(1465)["need"], 1465)
        self.assertEqual(self.budget(1253)["need"], 1253)
        self.assertEqual(self.budget(1252)["need"], 1233)

    def test_unknown_unit_fails(self):
        with self.assertRaises(ValueError):
            tracks("16px 10em 1fr")
        self.assertEqual(tracks("16px minmax(160px,1.2fr) 1fr auto"), [16, 160, 0, 0])

    def test_cascade_more_classes_then_later_rule(self):
        rules = css_rules(".a{display:flex}.a.b{display:block}.a{display:grid}"
                          "@media (max-width:900px){.a{display:none}}@media (prefers-reduced-motion:reduce){.a{display:none}}")
        self.assertEqual(cascade(rules, ("a",), "display", 1000), "grid")
        self.assertEqual(cascade(rules, ("a", "b"), "display", 1000), "block")
        self.assertEqual(cascade(rules, ("a",), "display", 900), "none")
        self.assertEqual(cascade(rules, ("a", "b"), "display", 900), "block")

    def test_prof_line_is_cut_inside_its_track(self):
        d = rule_for(self.rules, ".env .prof")
        self.assertTrue(d, "no rule for .env .prof")
        self.assertEqual(d.get("overflow"), "hidden")
        self.assertEqual(d.get("text-overflow"), "ellipsis")
        self.assertEqual(d.get("white-space"), "nowrap")
        self.assertEqual(d.get("min-width"), "0")
        two = rule_for(self.rules, ".env.two")
        for p in ("display", "width", "min-width", "padding", "padding-left", "padding-right"):
            self.assertNotIn(p, two, ".env.two must not set " + p)

    def test_profile_tag_shows_only_at_laptop_widths(self):
        found = [r for r in self.rules if ".ptag" in r[0] and "display" in r[1]]
        self.assertTrue(found, "no display rule for .ptag")
        for w in WIDTHS:
            with self.subTest(width=w):
                shown = cascade(self.rules, ("ptag",), "display", w) not in (None, "none")
                self.assertEqual(shown, w in (1253, 1464))
        for w in (1253, 1464):
            self.assertFalse(self.visible("env", w, ("win", "two")), "Machine · profile cell must stay hidden at %d" % w)
            b = self.budget(w, ("win", "two"))
            self.assertEqual(b["cells"].count("namec"), 1)
            self.assertGreaterEqual(b["mins"][b["cells"].index("namec")], 160)
            self.assertLessEqual(b["need"], w)
        tag = rule_for(self.rules, ".ptag")
        for k, v in (("overflow", "hidden"), ("text-overflow", "ellipsis"), ("white-space", "nowrap"),
                     ("min-width", "0"), ("max-width", "100%")):
            self.assertEqual(tag.get(k), v, ".ptag " + k)
        self.assertNotIn("px", tag.get("width", ""))
        self.assertNotIn("none", tag.get("flex", ""))
        self.assertNotEqual(tag.get("flex-shrink"), "0")
        self.assertEqual(rule_for(self.rules, ".nmw").get("min-width"), "0")
        self.assertEqual(rule_for(self.rules, ".namec").get("min-width"), "0")


# ---------------------------------------------------------------- sidebar markup (pure Python)
def side_ids(page):
    side = page[page.index('<nav id="side"'):page.index("</nav>")]
    return side, {m.group(1): m.start() for m in re.finditer(r'class="counts" id="(\w+)"', side)}


class SidebarMarkup(unittest.TestCase):
    """The new boxes exist in the real page (the fake document would create any #id on demand)."""

    def test_profiles_box_between_where_and_project(self):
        side, pos = side_ids(page_text())
        self.assertIn("profiles", pos)
        self.assertLess(pos["envs"], pos["profiles"])
        self.assertLess(pos["profiles"], pos["areas"])
        self.assertIn("<h2>Profiles</h2>", side)

    def test_machines_box_between_where_and_profiles(self):
        side, pos = side_ids(page_text())
        self.assertIn("machines", pos)
        self.assertLess(pos["envs"], pos["machines"])
        self.assertLess(pos["machines"], pos["profiles"])
        self.assertIn("<h2>Machines</h2>", side)


# ---------------------------------------------------------------- Profiles section, Where cell, profile tag (node)
TWO = r"""
const P = ["personal", "work"];
function two(extra) { return snapOf(Object.assign({ machine: "office laptop", profiles: P,
  groups: { running: [item("a1", { state: "running", profile: "work", machine: "office laptop" })], parked: [],
    notparked: [item("a2", { profile: "personal", machine: "office laptop" }),
      item("a3", { profile: "work", machine: "office laptop" })], done: [] } }, extra || {})); }
"""


@unittest.skipUnless(NODE, "node not installed")
class ProfilesSection(unittest.TestCase):
    """PAGE-01 / PAGE-02 / A-03 with fixture snapshots (labels made up)."""

    def run_js(self, body):
        return run_page(TWO + body)

    def test_hidden_without_two_profiles(self):
        r = self.run_js("""const out = [];
          for (const p of [undefined, null, "ab", [], ["work"]]) { const d = two(); if (p === undefined) delete d.profiles;
            else d.profiles = p; showSnap(d); out.push(box("profiles").children.length); }
          return out;""")
        self.assertEqual(r, [0, 0, 0, 0, 0])

    def test_shown_with_two_profiles_in_config_order(self):
        r = self.run_js('showSnap(two()); return chipEls("profiles").map(ch => [ch.children[1], ch.children[2].textContent]);')
        self.assertEqual(r, [["All", "3"], ["personal", "1"], ["work", "2"]])
        r = self.run_js('const d = two(); d.profiles = ["work", "personal"]; showSnap(d); return chipList("profiles").map(c => c[0]);')
        self.assertEqual(r, ["", "p:work", "p:personal"])

    def test_tick_filters_rows_and_state_counts(self):
        r = self.run_js("""showSnap(two()); const before = stateCounts(); tick("profiles", "p:work");
          const after = [shown(), stateCounts(), chipList("profiles")]; tick("profiles", ""); return [before, after, shown()];""")
        before, (rows_, counts, chips_), again = r
        self.assertEqual(sorted(rows_), ["session:a1", "session:a3"])
        self.assertEqual(dict(counts), {"": "2", "running": "1", "parked": "0", "notparked": "1"})
        self.assertEqual(dict(before)["notparked"], "2")
        self.assertIn(["p:work", "work", True], chips_)
        self.assertEqual(len(again), 3)

    def test_stale_tick_is_pruned_before_the_state_counts(self):
        r = self.run_js("""showSnap(two()); const full = stateCounts(); tick("profiles", "p:work");
          const d = two(); d.profiles = ["personal", "home"]; showSnap(d);
          const a = [[...onlyProfile], shown().length, stateCounts()];
          tick("profiles", "p:personal"); const e = two(); e.profiles = []; showSnap(e);
          return [full, a, [[...onlyProfile], box("profiles").children.length, stateCounts(), shown().length]];""")
        full, a, b = r
        self.assertEqual(a, [[], 3, full])
        self.assertEqual(b, [[], 0, full, 3])

    def test_where_cell_two_line_form(self):
        r = self.run_js("""const d = two(); d.groups.notparked.push(item("w1", { host: "wsl", profile: "", machine: "office laptop" }));
          showSnap(d); return [dump(whereOf("session:a3")), dump(whereOf("session:w1"))];""")
        win, wsl = r
        self.assertEqual(win["cls"], "env win two")
        prof = [k for k in win["kids"] if isinstance(k, dict) and k["cls"] == "prof"]
        self.assertEqual([p["kids"] for p in prof], [["work"]])
        self.assertEqual(win["title"], "work")
        self.assertEqual(wsl["cls"], "env wsl two")
        self.assertFalse([k for k in wsl["kids"] if isinstance(k, dict) and k["cls"] == "prof"])

    def test_where_cell_single_form_is_today(self):
        r = self.run_js("""const d = two(); d.profiles = []; d.groups.notparked.push(item("w1", { host: "wsl", profile: "" }));
          showSnap(d); return [dump(whereOf("session:a3")), dump(whereOf("session:w1"))];""")
        for cell, cls, text in zip(r, ("env win", "env wsl"), ("Windows", "WSL")):
            self.assertEqual(cell["cls"], cls)
            self.assertEqual(cell["title"], "")
            self.assertEqual(len(cell["kids"]), 2)
            self.assertEqual(cell["kids"][0]["cls"], "logo")
            self.assertTrue(cell["kids"][0]["html"].startswith("<svg"))
            self.assertEqual(cell["kids"][1], text)

    def test_profile_tag_under_the_name(self):
        r = self.run_js("""const d = two(); d.groups.notparked.push(item("w1", { host: "wsl", profile: "", machine: "office laptop" }));
          d.legacy = [{ kind: "legacy", name: "old row", cwd: "C:\\\\demo\\\\old", id: "", artifacts: [], resume: "", batch: false, repos: [] }];
          showSnap(d); return [dump(nameCell("session:a3")), dump(nameCell("session:w1")), dump(nameCell("legacy:old row"))];""")
        tagged, wsl, legacy = r
        self.assertEqual([k["cls"] for k in tagged["kids"]], ["pin", "nmw", "hidebtn", "mutebtn"])
        nmw = tagged["kids"][1]
        self.assertEqual([k["cls"] for k in nmw["kids"]], ["name", "ptag"])
        self.assertEqual(nmw["kids"][0]["kids"], ["session a3"])
        self.assertEqual(nmw["kids"][1]["kids"], ["work"])
        self.assertEqual(nmw["kids"][1]["title"], "work")
        self.assertEqual([k["cls"] for k in wsl["kids"]], ["pin", "name", "hidebtn", "mutebtn"])
        self.assertEqual([k["cls"] for k in legacy["kids"]], ["pin", "name", "hidebtn"])

    def test_no_profile_tag_without_two_profiles(self):
        r = self.run_js("""const out = [];
          for (const p of [undefined, null, [], ["work"]]) { const d = two(); if (p === undefined) delete d.profiles;
            else d.profiles = p; showSnap(d); out.push(all("nmw").length + all("ptag").length); }
          return out;""")
        self.assertEqual(r, [0, 0, 0, 0])

    def test_markup_label_is_text_only(self):
        r = self.run_js("""const X = "<img src=x onerror=alert(1)>"; const d = two(); d.profiles = [X, "work"];
          d.groups.notparked[0].profile = X; showSnap(d);
          const k = "session:a2", prof = whereOf(k).children.find(c => typeof c !== "string" && c.classList.contains("prof"));
          return [prof.textContent, all("ptag").map(e => e.textContent), chipList("profiles").map(c => c[1]),
            [...htmls(box("main")), ...htmls(box("profiles"))].filter(h => h.includes("<img")).length];""")
        X = "<img src=x onerror=alert(1)>"
        self.assertEqual(r[0], X)
        self.assertIn(X, r[1])
        self.assertIn(X, r[2])
        self.assertEqual(r[3], 0)


# ---------------------------------------------------------------- Machines section, "machine · profile", header (node)
MACH = r"""
const HOME = "office laptop";
function mach(ms, extra) { const its = ms.map((m, n) => item("m" + n, { machine: m, profile: n % 2 ? "work" : "personal" }));
  return snapOf(Object.assign({ machine: HOME, profiles: ["personal", "work"],
    groups: { running: [], parked: [], notparked: its, done: [] } }, extra || {})); }
function headEnv() { const h = [...box("main").walk()].find(e => e.classList.contains("colhead"));
  return h.children.find(c => typeof c !== "string" && c.classList.contains("env")); }
"""


@unittest.skipUnless(NODE, "node not installed")
class MachinesSection(unittest.TestCase):
    """PAGE-01 / PAGE-02 with more than one machine (fixture snapshots only in phase 1), A-02 no-profile chip."""

    def run_js(self, body):
        return run_page(MACH + body)

    def test_hidden_with_one_machine(self):
        r = self.run_js("""const a = mach([HOME, HOME]); a.groups.notparked.push(item("x", { profile: "work" })); showSnap(a);
          const n1 = box("machines").children.length; const b = mach([HOME]); delete b.machine;
          b.groups.notparked.forEach(i => delete i.machine); showSnap(b); return [n1, box("machines").children.length];""")
        self.assertEqual(r, [0, 0])

    def test_order_this_machine_first_then_alphabetical(self):
        r = self.run_js("""const d = mach([HOME, "spare laptop", "build box", "Attic pc"]); showSnap(d);
          const a = chipList("machines").map(c => c[1]); showSnap(d); return [a, chipList("machines").map(c => c[1])];""")
        want = ["All", "office laptop", "Attic pc", "build box", "spare laptop"]
        self.assertEqual(r, [want, want])

    def test_tick_and_prune(self):
        r = self.run_js("""const d = mach([HOME, "spare laptop", "build box"]); showSnap(d); const full = stateCounts();
          tick("machines", "m:spare laptop"); const one = shown();
          const e = mach([HOME, "build box", "build box"]); showSnap(e);
          const pruned = [[...onlyMachine], shown().length, stateCounts()];
          tick("machines", "m:build box"); showSnap(mach([HOME, HOME]));
          return [one, pruned, full, [...onlyMachine], box("machines").children.length];""")
        one, pruned, full, after, n = r
        self.assertEqual(one, ["session:m1"])
        self.assertEqual(pruned[0], [])
        self.assertEqual(pruned[1], 3)
        self.assertEqual(pruned[2], full)
        self.assertEqual((after, n), ([], 0))

    def test_second_line_machine_then_profile(self):
        r = self.run_js("""const d = mach([HOME, "spare laptop"]);
          d.groups.notparked.push(item("w1", { host: "wsl", profile: "", machine: HOME })); showSnap(d);
          const a = [dump(whereOf("session:m1")), dump(whereOf("session:w1"))];
          const e = mach([HOME, "spare laptop"]); e.profiles = []; showSnap(e);
          return [a, dump(whereOf("session:m1"))];""")
        (spare, wsl), noprof = r
        prof = lambda c: [k["kids"] for k in c["kids"] if isinstance(k, dict) and k["cls"] == "prof"]
        self.assertEqual(prof(spare), [["spare laptop · work"]])
        self.assertEqual(spare["title"], "spare laptop · work")
        self.assertEqual(prof(wsl), [["office laptop"]])
        self.assertIn("two", noprof["cls"].split())

    def test_tag_never_carries_the_machine(self):
        r = self.run_js("""const d = mach([HOME, "spare laptop"]); showSnap(d);
          const t = nameCell("session:m1").children[1].children[1]; const a = [t.textContent, t.title];
          const e = mach([HOME, "spare laptop"]); e.profiles = []; e.groups.notparked.forEach(i => i.profile = "work"); showSnap(e);
          return [a, all("ptag").length, whereOf("session:m1").classList.contains("two")];""")
        self.assertEqual(r, [["work", "work"], 0, True])

    def test_header_text_in_two_line_form(self):
        r = self.run_js("""showSnap(mach([HOME, HOME])); const a = [headEnv().textContent, headEnv().className];
          const d = mach([HOME, HOME]); d.profiles = []; showSnap(d); const b = [headEnv().textContent, headEnv().className];
          showSnap(mach([HOME, "spare laptop"])); return [a, b, [headEnv().textContent, headEnv().className]];""")
        self.assertEqual(r[0], ["Machine · profile", "env two"])
        self.assertEqual(r[1], ["Where", "env"])
        self.assertEqual(r[2], ["Machine · profile", "env two"])

    def test_no_profile_chip(self):
        r = self.run_js("""const out = [];
          const a = mach([HOME, HOME]); a.groups.notparked.push(item("w1", { host: "wsl", profile: "" })); a.wsl = true; showSnap(a);
          out.push(chipList("profiles").slice(-1)[0]);
          tick("profiles", "w:"); out.push(shown());
          const b = mach([HOME, HOME]); b.legacy = [{ kind: "legacy", name: "old row", cwd: "C:\\\\demo\\\\old", id: "", artifacts: [], resume: "", batch: false, repos: [] }];
          showSnap(b); out.push(chipList("profiles").slice(-1)[0]);
          showSnap(mach([HOME, HOME])); out.push(chipList("profiles").map(c => c[0]));
          return out;""")
        self.assertEqual(r[0][:2], ["w:", "WSL"])
        self.assertEqual(r[1], ["session:w1"])
        self.assertEqual(r[2][:2], ["p:", "No profile"])
        self.assertEqual(r[3], ["", "p:personal", "p:work"])

    def test_wsl_profile_and_wsl_rows_stay_apart(self):
        r = self.run_js("""const d = mach([HOME, HOME]); d.profiles = ["WSL", "work"]; d.groups.notparked[0].profile = "WSL";
          d.groups.notparked.push(item("w1", { host: "wsl", profile: "" })); d.wsl = true; showSnap(d);
          const keys = chipList("profiles").map(c => c[0]); tick("profiles", "p:WSL"); return [keys, shown()];""")
        self.assertEqual(r[0], ["", "p:WSL", "p:work", "w:"])
        self.assertEqual(r[1], ["session:m0"])

    def test_machine_and_profile_with_the_same_label(self):
        r = self.run_js("""const d = mach([HOME, "work"]); showSnap(d); tick("machines", "m:work");
          return [chipList("machines").filter(c => c[2]).map(c => c[0]), chipList("profiles").filter(c => c[2]).map(c => c[0])];""")
        self.assertEqual(r, [["m:work"], [""]])

    def test_labels_shown_verbatim(self):
        r = self.run_js("""const L = "W\\u00f6rk \\u5de5\\u4f5c \\ud83e\\uddea"; const d = mach([HOME, HOME]); d.profiles = ["personal", L];
          d.groups.notparked[1].profile = L; showSnap(d);
          const w = whereOf("session:m1").children.find(c => typeof c !== "string" && c.classList.contains("prof"));
          return [L, chipList("profiles").map(c => c[1]), w.textContent, all("ptag").map(e => e.textContent)];""")
        L = r[0]
        self.assertEqual(L, "Wörk 工作 🧪")
        self.assertIn(L, r[1])
        self.assertEqual(r[2], L)
        self.assertIn(L, r[3])


# ---------------------------------------------------------------- page state across a restart, POST bodies (node)
STATE = MACH + r"""
function button(root, text) { return [...root.walk()].find(e => e.tagName === "BUTTON" && e.textContent === text); }
"""


@unittest.skipUnless(NODE, "node not installed")
class PageStateAndBodies(unittest.TestCase):
    """PAGE-01 ticks kept across a server restart; `profile` in session POST bodies (contract "POST bodies")."""

    def run_js(self, body):
        return run_page(STATE + body)

    def test_save_keeps_machine_and_profile_ticks(self):
        r = self.run_js("""showSnap(mach([HOME, "spare laptop"])); tick("machines", "m:spare laptop"); tick("profiles", "p:work");
          savePageState(); return JSON.parse(sessionStorage.getItem("pageState"));""")
        self.assertEqual(r["onlyMachine"], ["m:spare laptop"])
        self.assertEqual(r["onlyProfile"], ["p:work"])
        for k in ("only", "onlyArea", "onlyEnv", "open", "openCmt", "drafts"):
            self.assertIn(k, r)

    def test_restore_ticks_them_again_and_prunes_stale_ones(self):
        r = self.run_js("""sessionStorage.setItem("pageState", JSON.stringify({ onlyProfile: ["p:work", "p:gone"],
            onlyMachine: ["m:office laptop"] }));
          restoreState(); showSnap(mach([HOME, "spare laptop", HOME, "spare laptop"]));
          return [chipList("profiles").filter(c => c[2]).map(c => c[0]), chipList("machines").filter(c => c[2]).map(c => c[0]),
            shown(), [...onlyProfile]];""")
        self.assertEqual(r[0], ["p:work"])
        self.assertEqual(r[1], ["m:office laptop"])
        self.assertEqual(r[2], [])            # m0 personal@office, m1 work@spare, m2 personal@office, m3 work@spare
        self.assertEqual(r[3], ["p:work"])

    def test_restore_shows_matching_rows(self):
        r = self.run_js("""sessionStorage.setItem("pageState", JSON.stringify({ onlyProfile: ["p:work"], onlyMachine: ["m:spare laptop"] }));
          restoreState(); showSnap(mach([HOME, "spare laptop", HOME, "spare laptop"])); return shown();""")
        self.assertEqual(sorted(r), ["session:m1", "session:m3"])

    def test_row_body_names_the_profile(self):
        r = self.run_js("""return [rowBody(item("a1", { profile: "work" })), rowBody(item("a2")),
          rowBody({ kind: "legacy", name: "old row", id: "x1" })].map(b => JSON.parse(JSON.stringify(b)));""")
        self.assertEqual(r[0], {"kind": "session", "id": "a1", "profile": "work", "wsl": True})
        self.assertEqual(r[1], {"kind": "session", "id": "a2", "wsl": True})
        self.assertNotIn("profile", r[1])
        self.assertEqual(r[2], {"kind": "legacy", "name": "old row", "id": "x1", "wsl": True})

    def test_dismiss_bodies(self):
        r = self.run_js("""const d = mach([HOME, HOME]);
          d.legacy = [{ kind: "legacy", name: "old row", cwd: "C:\\\\demo\\\\old", id: "x1", artifacts: [], resume: "", batch: false, repos: [] }];
          d.batch = [{ kind: "legacy", name: "batch row", cwd: "C:\\\\demo\\\\b", id: "b1", artifacts: [], resume: "", batch: true, repos: [] }];
          showSnap(d);
          button(rowEl("session:m1"), "Dismiss").onclick(); button(rowEl("legacy:x1"), "Dismiss").onclick();
          button(box("main"), "Dismiss all batch rows").onclick();
          const e = snapOf({ groups: { running: [], parked: [], notparked: [item("o1")], done: [] } }); showSnap(e);
          button(rowEl("session:o1"), "Dismiss").onclick();
          return posted("/api/dismiss");""")
        self.assertEqual(r, [{"kind": "session", "id": "m1", "profile": "work"},
                             {"kind": "legacy", "name": "old row", "id": "x1"},
                             {"kind": "batch"},
                             {"kind": "session", "id": "o1"}])
        for b in r:   # no folder or path beyond today's fields
            self.assertLessEqual(set(b), {"kind", "id", "name", "profile"})

    def test_session_posts_carry_the_profile_and_no_path(self):
        r = self.run_js("""const i = item("a1", { profile: "work", cwd: "C:\\\\demo\\\\proj", repos: [""] });
          openDir(i); showDiff(i, ""); stopDiff(i, ""); sendComment(i, { text: "hi" });
          return ["/api/open", "/api/diff", "/api/diff-stop", "/api/comment"].map(u => posted(u));""")
        for (body,) in r:
            self.assertEqual(body["profile"], "work")
            self.assertEqual(body["id"], "a1")
            self.assertLessEqual(set(body), {"kind", "id", "profile", "wsl", "repo", "text"})


class StaticGuards(unittest.TestCase):
    """Pure Python: page-level invariants the tasks rely on."""

    def test_exactly_two_script_blocks(self):
        self.assertEqual(len(re.findall(r"<script>(.*?)</script>", page_text(), re.S)), 2)

    def test_sidebar_box_order(self):
        side, pos = side_ids(page_text())
        order = [k for k in sorted(pos, key=pos.get) if k in ("envs", "machines", "profiles", "areas")]
        self.assertEqual(order, ["envs", "machines", "profiles", "areas"])
