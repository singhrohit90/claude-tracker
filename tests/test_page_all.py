"""The merged read-only page /all, tracker_all.html (v2 phase 3, plan 03-05: HUB-08, HUB-09 page side).

Three kinds of checks:
- node tests run the page's main <script> in a `vm` context with a small fake DOM, per-URL fetch routes, recorded
  timers, intervals, clipboard fallback and history (skipped without node);
- WidthBudget and MediaRules add up the page's own CSS at 500, 1700 px and both sides of every breakpoint, in pure
  Python (they run without node, also on WSL);
- StaticGuards look for what the page must never contain, in pure Python.

The file reads only tracker_all.html and writes only into a TemporaryDirectory, so it never touches ~/.claude or
~/.claude-work and needs no TRACKER_HOME (it does not import tracker, D-34). Labels in fixtures are made up: home
desktop, office laptop, work, personal.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import html.parser
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PAGE = os.path.join(ROOT, "tracker_all.html")
NODE = shutil.which("node")


def page_text():
    with open(PAGE, encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------- node harness: the page script with a fake DOM
# Copied from tests/test_page_hubs.py, with these changes: the main script is the last block; setInterval is recorded
# (`intervals`); `location`, `history` (`replaced`), execCommand (`execs`), URL, URLSearchParams and `__tick` exist;
# the fake storages list their entries().
HARNESS_JS = r"""
const fs = require("fs"), vm = require("vm");
const [pageFile, scenarioFile, setupFile] = process.argv.slice(2);
const html = fs.readFileSync(pageFile, "utf8");
const blocks = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
const main = blocks[blocks.length - 1];   // an early theme block may come first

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
  focus() { document.activeElement = this; }
  remove() {} replaceWith() {} scrollIntoView() {} addEventListener() {} select() {}
  contains(x) { if (x === this) return true; for (const e of this.walk()) if (e === x) return true; return false; }
  // only the selector for "typing in a box" is answered: it names text boxes, so it holds "textarea"
  matches(sel) { return sel.includes("textarea") && (["TEXTAREA", "SELECT"].includes(this.tagName)
    || (this.tagName === "INPUT" && !["checkbox", "radio", "button"].includes(this.type))); }
  closest() { return null; }
  getBoundingClientRect() { return { top: 0, bottom: 0, left: 0, right: 0, width: 0, height: 0 }; }
  get offsetHeight() { return 0; } get offsetWidth() { return 0; }
  *walk() { for (const c of this.children) if (typeof c !== "string") { yield c; yield* c.walk(); } }
  _test(sel) { if (sel.startsWith(".")) return this.classList.contains(sel.slice(1));
    return this.tagName === sel.toUpperCase(); }
  querySelector(sel) { if (!/^\.?[\w-]+$/.test(sel)) return null; for (const e of this.walk()) if (e._test(sel)) return e; return null; }
  querySelectorAll() { return []; }
}
const ids = {}, execs = [], docKeys = [], winOn = {};
const document = {
  querySelector(sel) { if (!/^#[\w-]+$/.test(sel)) return null; return ids[sel] || (ids[sel] = new FakeEl("div")); },
  querySelectorAll() { return []; }, createElement(t) { return new FakeEl(t); },
  documentElement: new FakeEl("html"), body: new FakeEl("body"), activeElement: null, title: "initial title", hidden: false,
  addEventListener(type, fn) { if (type === "keydown") docKeys.push(fn); },
  execCommand(cmd) { execs.push(cmd); return true; },
};
// The two logo drawings are static markup, which this harness does not parse: templates with a fake svg to clone.
for (const name of ["logo-win", "logo-wsl"]) {
  const drawing = () => { const s = new FakeEl("svg"); s.className = name; s.cloneNode = drawing; return s; };
  const template = new FakeEl("template"); template.content = { firstElementChild: drawing() }; ids["#" + name] = template; }
const store = () => { const m = new Map(); return { getItem: k => m.has(k) ? m.get(k) : null,
  setItem: (k, v) => { m.set(k, String(v)); }, removeItem: k => { m.delete(k); }, entries: () => [...m] }; };
const calls = [], routes = {}, timers = [], cleared = [], intervals = [], replaced = [];
let timerId = 0;
const ctx = { document, localStorage: store(), sessionStorage: store(), navigator: {}, calls, routes, timers, cleared,
  intervals, replaced, execs, docKeys, winOn, __ids: ids,
  fetch: (url, opts) => { calls.push([url, opts || null]); const f = routes[String(url).split("?")[0]];
    return f ? f(opts) : new Promise(() => {}); },
  setTimeout: (fn, ms) => { const id = ++timerId; timers.push({ id, fn, ms }); return id; },
  clearTimeout: id => { cleared.push(id); },
  setInterval: (fn, ms) => { const id = ++timerId; intervals.push({ id, fn, ms }); return id; },
  clearInterval: id => { cleared.push(id); }, queueMicrotask, TextEncoder, URL, URLSearchParams,
  __tick: () => new Promise(r => setImmediate(r)),
  location: { pathname: "/all", search: "", hash: "", reload() {} },
  history: { replaceState: (...a) => { replaced.push(a.map(x => x === null ? null : String(x))); } },
  confirm: () => true, CSS: { escape: s => s }, getSelection: () => ({ isCollapsed: true }), innerHeight: 800,
  innerWidth: 1500, scrollY: 0, scrollTo() {}, console, Event: class {}, FakeEl,
  addEventListener: (type, fn) => { (winOn[type] = winOn[type] || []).push(fn); } };
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext("Date.now=()=>Date.UTC(2026,11,12,12,0,0);", ctx);
// stands in for the head script, which this harness does not run, or breaks storage
if (setupFile) vm.runInContext(fs.readFileSync(setupFile, "utf8"), ctx, { filename: "setup.js" });
vm.runInContext(main, ctx, { filename: "page.js" });
const out = vm.runInContext(fs.readFileSync(scenarioFile, "utf8"), ctx, { filename: "scenario.js" });
Promise.resolve(out).then(
  v => { process.stdout.write(JSON.stringify(v === undefined ? null : v)); },
  e => { process.stderr.write(String(e && e.stack || e)); process.exitCode = 1; });
"""

# Shared scenario helpers. Everything is inside one async IIFE with the test body, so no helper replaces a page
# global. The body is the function's code and ends with `return <value>`; it may use await.
PRELUDE_JS = r"""
const T0 = "2026-12-12T10:00:00Z", T1 = "2026-12-12T11:00:00Z";
// the time `sec` seconds before the pinned page clock, in the server's utc_iso form (seconds, +00:00)
function iso(sec) { return new Date(Date.now() - sec * 1000).toISOString().replace(/\.\d{3}Z$/, "+00:00"); }
function row(id, extra) { return Object.assign({ kind: "session", id, name: "session " + id, cwd: "C:\\demo\\proj",
  state: "parked", start: T0, end: T1, marked: T1, end_reason: null, mark: null, next: null, pending: null,
  handoff: null, resume: "claude --resume " + id, artifacts: [], headless: false, host: "", cost: null, prev: null,
  machine: null, profile: "personal", asks: false, group: "parked", comments: 0 }, extra || {}); }
function block(id, label, rows, extra) { return Object.assign({ id, label, own: false, sender_label: label,
  timezone: "", version: "", last_contact: iso(60), received: iso(60), stale: false, problem: "", rows }, extra || {}); }
function own(label, rows, extra) { return block("", label, rows,
  Object.assign({ own: true, last_contact: null, received: null }, extra || {})); }
function allDoc(list) { return { generated: T1, stale_after: 600, machines: list }; }
function answer(status, body) { return { status, ok: status >= 200 && status < 300,
  json: () => body === undefined ? Promise.reject(new SyntaxError("not JSON")) : Promise.resolve(body) }; }
function deferred() { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b; });
  return { promise, resolve, reject }; }
function route(path, fn) { routes[path] = fn; }
function give(list) { route("/api/all", async () => answer(200, allDoc(list))); }   // the next answers: this list
async function settle() { for (let n = 0; n < 5; n++) await __tick(); }
function box(id) { return document.querySelector("#" + id); }
function ofLine(head) { return [...box("main").walk()].filter(e => e.classList.contains("line")
  && e.classList.contains("colhead") === head); }
function lines() { return ofLine(false); }
function heads() { return ofLine(true); }
function kids(e) { return e.children.filter(c => typeof c !== "string"); }
function cellTexts(l) { return kids(l).map(c => c.textContent); }
// a cell of a line by its class; a class inside a cell (the name in the Session cell) is found too
function cell(l, cls) { return kids(l).find(c => c.className.split(" ")[0] === cls)
  || [...l.walk()].find(c => c.classList.contains(cls)); }
function names() { return lines().map(l => cell(l, "name").textContent); }
function controls(e) { return [...e.walk()].filter(x => ["BUTTON", "A", "INPUT", "TEXTAREA", "SELECT"].includes(x.tagName)); }
function buttons(e) { return [...e.walk()].filter(x => x.tagName === "BUTTON"); }
function htmls(e) { const out = []; for (const x of [e, ...e.walk()]) if (x.html != null) out.push(x.html); return out; }
function toastText() { return box("toast").textContent; }
function gets() { return calls.filter(c => c[0] === "/api/all"); }
function mins(t) { return String(new Date(t).getMinutes()).padStart(2, "0"); }
function h2s() { return [...box("main").walk()].filter(e => e.tagName === "H2").map(e => e.textContent); }
function texts(root, cls) { return [...box(root).walk()].filter(e => e.classList.contains(cls)).map(e => e.textContent); }
// three machines with one row in every group; "work" has been silent for 15 minutes
function three() { return [
  own("home desktop", [row("s1", { group: "running", state: "running", asks: true, start: iso(7 * 60) })]),
  block("m2", "office laptop", [row("s2", { profile: "work", marked: iso(23 * 60) }),
    row("s3", { group: "done", state: "done", profile: "", marked: iso(31 * 60) })]),
  block("m3", "work", [row("s4", { group: "notparked", state: "exited", end: iso(42 * 60) })],
    { stale: true, last_contact: iso(900) })]; }
// a click as the browser delivers it (detail 1: a single click); "missing" is set when nothing listens
async function click(el, extra) { const e = Object.assign({ detail: 1, stopped: false, target: el,
    stopPropagation() { this.stopped = true; }, preventDefault() {} }, extra || {});
  if (!el || !el.onclick) { e.missing = true; return e; } await el.onclick(e); return e; }
function rowEls() { return [...box("main").walk()].filter(e => e.classList.contains("row")); }
// label -> value text of a row's details
function kvOf(rowEl) { const kv = rowEl && [...rowEl.walk()].find(e => e.classList.contains("kv")), out = {};
  for (let n = 0; kv && n < kids(kv).length; n += 2) out[kids(kv)[n].textContent] = kids(kv)[n + 1].textContent;
  return out; }
// Last active as date and time, for the tests that assert it
function useClockTime() { if (typeof setTimeFmt === "function") setTimeFmt("clock"); }
box("done").checked = true;   // the real page starts unticked (SidebarLayout pins that); ticked here: every row shows
// types in the search box, picks a theme: each says so when the page does not listen
function type(text) { const q = box("q"); q.value = text; if (!q.oninput) return "no input handler"; q.oninput(); }
function pick(value) { const s = box("theme"); s.value = value; if (!s.onchange) return "no theme handler"; s.onchange(); }
// a key press as the page's keydown listeners get it; returns whether one of them prevented the default
function press(key, opts) { const e = Object.assign({ key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false,
  target: document.body, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } }, opts || {});
  for (const f of docKeys) f(e); return e.defaultPrevented; }
"""


def run_page(body, page=None, setup=""):
    """Run the page script under node with the fake DOM, then `body` (async JS ending in `return <value>`); returns
    the value as Python data. `page` is the page's text (default: tracker_all.html as it is now). A non-empty
    `setup` runs in the page's context before the page script."""
    with tempfile.TemporaryDirectory() as d:
        h, p, s = (os.path.join(d, n) for n in ("harness.js", "page.html", "scenario.js"))
        with open(h, "w", encoding="utf-8") as f:
            f.write(HARNESS_JS)
        with open(p, "w", encoding="utf-8") as f:
            f.write(page if page is not None else page_text())
        with open(s, "w", encoding="utf-8") as f:
            f.write("(async()=>{\n" + PRELUDE_JS + "\n" + body + "\n})()")
        args = ["node", h, p, s]
        if setup:
            args.append(os.path.join(d, "setup.js"))
            with open(args[-1], "w", encoding="utf-8") as f:
                f.write(setup)
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode != 0:
        raise AssertionError("node failed: " + r.stderr[-3000:])
    if not r.stdout:
        raise AssertionError("scenario produced no value (a promise that never settles?)")
    return json.loads(r.stdout)


# ---------------------------------------------------------------- Task 1: /api/all to rows, end to end
@unittest.skipUnless(NODE, "node not installed")
class AllPageTracer(unittest.TestCase):
    """HUB-08: one row per row of every machine; pin, hide and Copy resume are its only controls (D-24, D-26, A3-03)."""

    def test_start_up_asks_once_and_polls_every_30_s(self):
        calls, every = run_page("return [calls, intervals.map(i => i.ms)]")
        self.assertEqual(len(calls), 1)
        url, opts = calls[0]
        self.assertEqual(url, "/api/all")
        self.assertEqual(opts["credentials"], "same-origin")
        self.assertEqual(opts.get("method", "GET"), "GET")
        self.assertEqual(every, [30000])

    def test_rows_end_to_end(self):
        mach, name, heads = run_page("""give(three()); await load();
          return [lines().map(l => cell(l, "mach").textContent), names(), h2s()]""")
        self.assertEqual(name, ["session s1", "session s2", "session s4", "session s3"])
        self.assertEqual(mach, ["home desktop · personal", "office laptop · work", "work · personal", "office laptop"])
        self.assertEqual(heads, ["Running (1)", "Parked (1)", "Ended without /park or /close (1)", "Done (1)"])

    def test_every_line_has_the_twelve_cells_in_order(self):
        cells = run_page("""give(three()); await load();
          return [...lines(), ...heads()].map(l => kids(l).map(c => c.className.split(" ")[0]))""")
        self.assertEqual(len(cells), 8)
        for c in cells:
            self.assertEqual(c, ["caret", "dot", "namec", "mach", "sig", "dir", "when", "cmt", "pend", "cost", "art",
                                 "copy"])

    def test_state_and_last_active(self):
        r = run_page("""give([own("home desktop", [
            row("a", { group: "running", state: "running", asks: true, start: iso(7*60), end: iso(8*60), marked: iso(9*60) }),
            row("b", { state: "parked", start: iso(17*60), end: iso(18*60), marked: iso(19*60) }),
            row("c", { group: "done", state: "done", start: iso(27*60), end: iso(28*60), marked: iso(29*60) }),
            row("d", { group: "notparked", state: "exited", start: iso(37*60), end: iso(38*60), marked: iso(39*60) }),
            row("e", { group: "notparked", state: "crash", start: iso(47*60), end: null, marked: iso(49*60) }),
            row("f", { group: "notparked", state: "crash", start: iso(57*60), end: null, marked: null })])]);
          useClockTime(); await load(); const want = { a: 7, b: 19, c: 29, d: 38, e: 49, f: 57 }, out = {};
          for (const l of lines()) { const id = cell(l, "name").textContent.slice(-1), t = iso(want[id] * 60);
            out[id] = [cell(l, "sig").textContent, cell(l, "when").textContent, clock(t), mins(t)]; }
          return out""")
        self.assertEqual(len(r), 6)
        for k, (_, when, want, minutes) in r.items():
            with self.subTest(row=k):
                self.assertEqual(when, want)
                self.assertIn(minutes, when)
        self.assertIn("❓ asks you", r["a"][0])
        self.assertIn("running", r["a"][0])
        self.assertEqual([r[k][0] for k in "bcdef"],
                         ["parked", "done", "exited", "no exit (crash/reboot)", "no exit (crash/reboot)"])

    def test_the_state_has_its_text_as_title(self):
        r = run_page("""give([own("home desktop", [row("a", { state: "running", asks: true }),
            row("b", { state: "crash", asks: true }), row("c", { state: "crash" }), row("d")])]); await load();
          return lines().map(l => [cell(l, "sig").textContent, cell(l, "sig").title])""")
        self.assertEqual(r, [["❓ asks you · running"] * 2, ["❓ asks you · no exit (crash/reboot)"] * 2,
                             ["no exit (crash/reboot)"] * 2, ["parked"] * 2])

    def test_copy_button_copies_that_rows_resume(self):
        labels, wrote, toast, stopped, opened = run_page("""const wrote = []; navigator.clipboard = { writeText: async t => { wrote.push(t); } };
          give(three()); await load();
          const b = lines().map(l => buttons(cell(l, "copy")));
          const labels = b.map(x => x.map(y => y.textContent)); const e = await click(b[1][0]);
          return [labels, wrote, toastText(), e.stopped, rowEls().map(r => r.classList.contains("open"))]""")
        self.assertEqual(labels, [["\u29c9 home desktop"], ["\u29c9 office laptop"],
                                  ["\u29c9 work"], ["\u29c9 office laptop"]])
        self.assertEqual(wrote, ["claude --resume s2"])
        self.assertIn("office laptop", toast)
        self.assertEqual((stopped, opened), (True, [False] * 4))     # the click does not reach the row's line

    def test_a_rows_only_controls_are_pin_hide_and_copy_resume(self):
        ctl, none, on_lines, elsewhere, below = run_page("""give([own("home desktop", [row("a"), row("b", { resume: null })]),
            block("m2", "office laptop", [row("c")])]); await load();
          const on = e => Object.keys(e).filter(k => /^on/.test(k)), all = lines();
          return [all.map(l => controls(l).map(c => c.tagName + " " + c.textContent)),
            cell(all[1], "copy").textContent, all.map(on),
            [...box("main").walk()].filter(e => e.tagName !== "BUTTON" && !all.includes(e) && on(e).length)
              .map(e => e.className),
            rowEls().map(r => controls(kids(r)[1]).map(c => c.tagName + " " + c.textContent))]""")
        pin, hide = "BUTTON \U0001f4cc", "BUTTON \U0001f648"
        self.assertEqual(ctl, [[pin, hide, "BUTTON \u29c9 home desktop"], [pin, hide],
                               [pin, hide, "BUTTON \u29c9 office laptop"]])
        self.assertEqual(below, [["BUTTON \U0001f648 Hide"]] * 3)
        self.assertEqual(none, "")
        self.assertEqual(on_lines, [["onclick"]] * 3)     # the row's own click, and nothing else has a handler
        self.assertEqual(elsewhere, ["when"])             # and the column name Last active, over the one list

    def test_text_only(self):
        n, found = run_page("give(three()); await load(); return [lines().length, htmls(box('main'))]")
        self.assertEqual(n, 4)
        self.assertEqual(found, [])


@unittest.skipUnless(NODE, "node not installed")
class ScriptParses(unittest.TestCase):
    def test_every_script_block_parses(self):
        blocks = re.findall(r"<script>(.*?)</script>", page_text(), re.S)
        self.assertGreaterEqual(len(blocks), 1)
        with tempfile.TemporaryDirectory() as d:
            for n, js in enumerate(blocks):
                path = os.path.join(d, "block%d.js" % n)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(js)
                r = subprocess.run(["node", "--check", path], capture_output=True, text=True, encoding="utf-8", timeout=60)
                self.assertEqual(r.returncode, 0, r.stderr)


# ---------------------------------------------------------------- Task 2: filter, stale, 401, failures, key, copy
CHIPS_JS = r"""
function chipEls(boxId) { return kids(box(boxId || "machines")).filter(c => !c.classList.contains("room")); }
function chipOf(label, boxId) { return chipEls(boxId).find(c => c.querySelector(".mlabel").textContent === label); }
// flips the chip's tick box, as a click does; says so when there is no such chip
function tick(boxId, label) { const c = chipOf(label, boxId); if (!c) return "no chip " + label + " in " + boxId;
  const i = c.querySelector("input"); i.checked = !i.checked; i.onchange(); }
function chipTexts(boxId) { return chipEls(boxId).map(c => c.textContent); }
function ticked(boxId) { return chipEls(boxId).filter(c => c.querySelector("input").checked)
  .map(c => c.querySelector(".mlabel").textContent); }
// ticks or unticks done; says so when the page does not listen
function done(on) { const d = box("done"); d.checked = on; if (!d.onchange) return "no done handler"; d.onchange(); }
function poll() { return intervals[0].fn(); }
function banner() { const b = box("banner"); return [b.hidden, b.textContent]; }
"""
KEY_MESSAGE = ("Viewer key needed: open /all?key=<viewer key> "
               "(on the hub: python tracker.py hub-serve --viewer-key)")


def run2(body, setup=""):
    return run_page(CHIPS_JS + body, setup=setup)


@unittest.skipUnless(NODE, "node not installed")
class Moving(unittest.TestCase):
    def test_a_session_moving_to_another_computer_says_so(self):
        got = run2("""give([block("m2", "office laptop",
            [row("t1", { state: "parked", group: "parked", resume: "", moving_to: "<b>home</b>" })])]);
          await load(); const t = box("main").textContent;
          return [t.includes("Waiting for <b>home</b>"), htmls(box("main")).join("").includes("<b>home")]""")
        self.assertEqual(got, [True, False])


@unittest.skipUnless(NODE, "node not installed")
class SidebarTracer(unittest.TestCase):
    """D-02, D-07: from the /api/all answer to the screen: All plus one tick per machine, a tick shows only its rows."""

    def test_ticking_a_machine_shows_only_its_rows(self):
        r = run2("""give([own("home desktop", [row("a1"), row("a2", { group: "running", state: "running" })]),
            block("m2", "office laptop", [row("b1")]), block("m3", "work", [])]); await load();
          const see = () => [chipTexts("machines"), ticked("machines"), names()], out = [see()];
          for (const label of ["office laptop", "home desktop", "All"]) { tick("machines", label); out.push(see()); }
          return out""")
        chips, every = ["All3", "home desktop2", "office laptop1", "work0"], ["session a2", "session a1", "session b1"]
        self.assertEqual(r, [[chips, ["All"], every], [chips, ["office laptop"], ["session b1"]],
                             [chips, ["home desktop", "office laptop"], every], [chips, ["All"], every]])


    def test_a_session_listed_twice_on_one_machine_opens_row_by_row(self):
        r = run2("""give([block("m2", "office laptop", [row("t1", { profile: "a" }), row("t1", { profile: "b" })])]);
          await load(); const out = [];
          for (const n of [0, 1]) { await click(lines()[n]); out.push(rowEls().map(r => r.classList.contains("open"))); }
          return out""")
        self.assertEqual(r, [[True, False], [True, True]])

    def test_keyboard_focus_stays_on_the_copy_it_was_on(self):
        r = run2("""const art = { artifacts: [{ url: "https://claude.ai/x" }] };
          give([block("m2", "office laptop", [row("t1", Object.assign({ profile: "a" }, art)),
            row("t1", Object.assign({ profile: "b" }, art))])]); await load();
          const part = cls => [...lines()[0].walk()].find(e => e.classList.contains(cls)), out = [];
          for (const [name, find] of [["pin", () => part("pin")], ["hide", () => part("hidebtn")],
              ["copy", () => buttons(cell(lines()[0], "copy"))[0]], ["details", () => buttons(rowEls()[0]).pop()],
              ["artifact", () => [...rowEls()[0].walk()].find(e => e.tagName === "A")]]) {
            const was = find(); if (!was) { out.push(name + " missing"); continue; }
            was.focus(); await load(); out.push([name, find() !== was, document.activeElement === find()]); }
          return out""")
        self.assertEqual(r, [[n, True, True] for n in ("pin", "hide", "copy", "details", "artifact")])


@unittest.skipUnless(NODE, "node not installed")
class MachinesFilter(unittest.TestCase):
    """All plus one tick-box chip per machine; only All ticked at start, a tick shows only that machine (D-07)."""
    LIST = """const A = () => own("home desktop", [row("a1"), row("a2", { group: "running", state: "running" })]),
      B = () => block("m2", "office laptop", [row("b1")]), C = () => block("m3", "work", []),
      P = () => block("m4", "personal", [row("p1")]);"""

    def test_one_chip_per_machine_also_without_rows(self):
        r = run2(self.LIST + """give([A(), B(), C()]); await load(); return chipEls().map(c => { const i = c.querySelector("input");
          return [c.tagName, c.classList.contains("chip"), i.type, !!i.checked, c.querySelector(".mlabel").tagName,
            c.querySelector(".mlabel").textContent, c.querySelector("b").textContent]; })""")
        self.assertEqual(r, [["LABEL", True, "checkbox", True, "SPAN", "All", "3"],
                             ["LABEL", True, "checkbox", False, "SPAN", "home desktop", "2"],
                             ["LABEL", True, "checkbox", False, "SPAN", "office laptop", "1"],
                             ["LABEL", True, "checkbox", False, "SPAN", "work", "0"]])

    def test_a_tick_shows_only_that_machine_and_all_clears(self):
        r = run2(self.LIST + """give([A(), B(), C()]); await load(); const out = [], see = () => out.push([names(), h2s().slice(0, 2), ticked("machines")]);
          for (const l of ["office laptop", "home desktop", "All", "work", "work"]) { tick("machines", l); see(); } return out""")
        every, full = ["session a2", "session a1", "session b1"], ["Running (1)", "Parked (2)"]
        self.assertEqual(r, [[["session b1"], ["Running (0 of 1)", "Parked (1 of 2)"], ["office laptop"]],
                             [every, full, ["home desktop", "office laptop"]], [every, full, ["All"]],
                             [[], ["Running (0 of 1)", "Parked (0 of 2)"], ["work"]], [every, full, ["All"]]])

    def test_a_section_with_only_filtered_rows_says_so(self):
        r = run2(self.LIST + """give([B(), C()]); await load(); tick("machines", "work"); return [h2s(), texts("main", "empty")]""")
        self.assertEqual(r[0][1], "Parked (0 of 1)")
        self.assertEqual(r[1], ["None.", "No match for the filter.", "None.", "None."])

    def test_the_choice_survives_polls(self):
        r = run2(self.LIST + """const out = [], see = async l => { give(l); await load(); out.push([names(), ticked("machines")]); };
          give([A(), B()]); await load(); tick("machines", "office laptop");
          await see([A(), B()]); await see([A(), B(), P()]); await see([A()]); await see([A(), B()]); return out""")
        a, only = ["session a2", "session a1"], [["session b1"], ["office laptop"]]
        self.assertEqual(r, [only, only, [a, ["All"]], [a + ["session b1"], ["All"]]])   # a machine that left is forgotten

    def test_own_empty_id_is_an_ordinary_key(self):
        r = run2(self.LIST + """give([A(), B()]); await load(); tick("machines", "home desktop"); return [names(), ticked("machines")]""")
        self.assertEqual(r, [["session a2", "session a1"], ["home desktop"]])


@unittest.skipUnless(NODE, "node not installed")
class StaleMachines(unittest.TestCase):
    def test_stale_machine_is_greyed_with_its_last_contact(self):
        r = run2("""const at = iso(900); give([own("home desktop", [row("a")]),
            block("m2", "office laptop", [row("b"), row("c", { group: "done", state: "done" })], { stale: true, last_contact: at }),
            block("m3", "work", [], { stale: true, last_contact: at }), block("m4", "personal", [row("d")], { stale: true, last_contact: null })]);
          await load(); return { want: ["2 sessions", "0 sessions"].map(n => n + " as of " + clock(at) + " · changes since then unknown"),
            mins: mins(at),
            chips: chipEls().map(c => [c.classList.contains("stale"), (c.querySelector(".lc") || { textContent: null }).textContent]),
            rows: Object.fromEntries(lines().map(l => [cell(l, "name").textContent, l.classList.contains("stale")])) }""")
        self.assertIn(r["mins"], r["want"][0])
        self.assertEqual(r["chips"], [[False, None], [False, None], [True, r["want"][0]], [True, r["want"][1]],
                                      [True, "1 session as of unknown · changes since then unknown"]])
        self.assertEqual(r["rows"], {"session a": False, "session b": True, "session c": True, "session d": True})

    def test_only_true_greys(self):
        r = run2("""give([false, "true", 1].map((v, n) => block("m" + n, "work", [row("r" + n)], { stale: v }))); await load();
          return [lines().length, [...box("main").walk(), ...box("machines").walk()].filter(e => e.classList.contains("stale")
            || e.classList.contains("lc")).length]""")
        self.assertEqual(r, [3, 0])


@unittest.skipUnless(NODE, "node not installed")
class Problems(unittest.TestCase):
    def test_own_problem_is_one_line(self):
        r = run2("""give([own("home desktop", [], { problem: "tracker-machine.json missing or unreadable" })]); await load();
          return [texts("main", "problem"), texts("main", "empty"), chipEls().length]""")
        self.assertEqual(r, [["home desktop: tracker-machine.json missing or unreadable"], ["None."] * 4, 2])

    def test_own_machine_only_shows_four_empty_sections(self):
        r = run2("""give([own("home desktop", [])]); await load(); return [texts("main", "problem"), texts("main", "empty"), h2s()]""")
        self.assertEqual(r, [[], ["None."] * 4,
                             ["Running (0)", "Parked (0)", "Ended without /park or /close (0)", "Done (0)"]])


@unittest.skipUnless(NODE, "node not installed")
class WslNote(unittest.TestCase):
    """wsl_idle (review 1 item 1): one short note that the hub's own WSL sessions are not being read."""

    def test_a_note_only_for_true(self):
        r = run2("""const out = [];
          for (const v of [true, false, undefined, "true", 1]) {
            route("/api/all", async () => answer(200, Object.assign(allDoc([own("home desktop", [row("a")]),
              block("m2", "office laptop", [])]), v === undefined ? {} : { wsl_idle: v })));
            await load(); out.push(texts("main", "wslnote")); }
          return out""")
        note = ("home desktop: WSL sessions are not listed now. They are read only while the main sessions page on "
                "that machine is open with its WSL box ticked, and leave this list about 3 minutes after it closes.")
        self.assertEqual(r, [[note], [], [], [], []])

    def test_the_note_stays_with_the_list_when_the_hub_is_not_reachable(self):
        r = run2("""route("/api/all", async () => answer(200, Object.assign(allDoc([own("home desktop", [])]), { wsl_idle: true })));
          await load(); route("/api/all", async () => answer(500)); await load();
          return [texts("main", "wslnote").length, banner()]""")
        self.assertEqual(r[0], 1)


@unittest.skipUnless(NODE, "node not installed")
class ViewerKey(unittest.TestCase):
    """HUB-09: a 401 shows how to get in, and no list (D-28)."""
    STATE = """const state = () => [kids(box("main")).map(e => e.textContent), lines().length,
      ["waits", "pins", "hids", "counts", "envs", "machines", "profiles"].map(b => chipEls(b).length), box("banner").hidden];"""

    def test_first_answer_401(self):
        r = run2(self.STATE + """route("/api/all", async () => answer(401, { error: "viewer key needed" })); await load(); return state()""")
        self.assertEqual(r, [[KEY_MESSAGE], 0, [0] * 7, True])

    def test_key_replaced_while_the_page_is_open(self):
        shown, refused, back = run2(self.STATE + """give(three()); await load(); const shown = state();
          route("/api/all", async () => answer(401)); await poll(); await settle(); const refused = state();
          give(three()); await poll(); await settle(); return [shown.slice(1), refused, state().slice(1)]""")
        self.assertEqual(shown, [4, [1, 1, 1, 5, 0, 4, 4], True])
        self.assertEqual(refused, [[KEY_MESSAGE], 0, [0] * 7, True])
        self.assertEqual(back, [4, [1, 1, 1, 5, 0, 4, 4], True])

    def test_a_401_also_hides_unpin_all_and_unhide_all(self):
        r = run2("""const bulk = () => [box("unpinall").hidden, box("unhideall").hidden];
          const part = cls => [...lines()[0].walk()].find(e => e.classList.contains(cls));
          give(three()); await load(); await click(part("pin")); await click(part("hidebtn")); const before = bulk();
          route("/api/all", async () => answer(401)); await load(); return [before, bulk()]""")
        self.assertEqual(r, [[False, False], [True, True]])

    def test_failure_after_a_401_keeps_the_key_message(self):
        r = run2(self.STATE + """give(three()); await load(); route("/api/all", async () => answer(401)); await load();
          route("/api/all", async () => answer(500)); await load(); return [state(), banner()]""")
        self.assertEqual(r, [[[KEY_MESSAGE], 0, [0] * 7, False], [False, "Hub not reachable"]])


@unittest.skipUnless(NODE, "node not installed")
class NotReachable(unittest.TestCase):
    def test_every_other_failure_keeps_the_list(self):
        rows = run2("""const bad = { network: async () => { throw new TypeError("Failed to fetch"); }, 500: async () => answer(500, {}),
            notJson: async () => answer(200), nullBody: async () => answer(200, null), list: async () => answer(200, []),
            noMachines: async () => answer(200, { generated: T1 }), machinesObject: async () => answer(200, { machines: {} }) }, out = [];
          give(three()); await load();
          for (const k in bad) { route("/api/all", bad[k]); await load(); const b = [k, names().length, ...banner(), clock(T1)];
            give(three()); await load(); out.push([...b, box("banner").hidden, names().length]); } return out""")
        self.assertEqual(len(rows), 7)
        for name, shown, hidden, text, at, hidden_after, after in rows:
            with self.subTest(failure=name):
                self.assertEqual((shown, hidden, hidden_after, after), (4, False, True, 4))
                self.assertEqual(text, "Hub not reachable - showing the list from " + at)

    def test_no_list_yet(self):
        r = run2("""route("/api/all", async () => { throw new TypeError("x"); }); await load(); return [banner(), lines().length]""")
        self.assertEqual(r, [[False, "Hub not reachable"], 0])


@unittest.skipUnless(NODE, "node not installed")
class PollOrder(unittest.TestCase):
    def test_the_interval_asks_again(self):
        r = run2("""give(three()); const before = gets().length; await poll(); return [before, gets().length, calls.length, names().length]""")
        self.assertEqual(r, [1, 2, 2, 4])

    def test_an_older_answer_never_replaces_a_newer_one(self):
        new = "answer(200, allDoc([own('home desktop', [row('new')])]))"
        for old in ("a.resolve(answer(200, allDoc([own('home desktop', [row('old')])])))", "a.resolve(answer(401))",
                    "a.resolve(answer(500))", "a.reject(new TypeError('x'))"):
            with self.subTest(old=old):
                r = run2("""const a = deferred(), b = deferred(), q = [a, b]; route("/api/all", () => q.shift().promise);
                  const one = load(), two = load(); b.resolve(%s); await two; %s; await one; await settle();
                  return [names(), box("banner").hidden]""" % (new, old))
                self.assertEqual(r, [["session new"], True])

    def test_an_older_body_that_arrives_late_is_dropped(self):
        r = run2("""const body = deferred(), q = [{ status: 200, ok: true, json: () => body.promise },
            answer(200, allDoc([own("home desktop", [row("new")])]))]; route("/api/all", async () => q.shift());
          const one = load(); await settle(); await load(); body.resolve(allDoc([own("home desktop", [row("old")])])); await one;
          return names()""")
        self.assertEqual(r, ["session new"])


@unittest.skipUnless(NODE, "node not installed")
class KeyRemoval(unittest.TestCase):
    """A3-16: the viewer key leaves the address bar after an answer and is never stored."""

    def load_with(self, search, reply, hash_=""):
        return run2("""location.search = %s; location.hash = %s; route("/api/all", async () => { %s }); await load();
          return [replaced, [...localStorage.entries(), ...sessionStorage.entries()]]"""
                    % (json.dumps(search), json.dumps(hash_), reply))

    def test_key_leaves_the_address_bar(self):
        ok, refused = "return answer(200, allDoc(three()));", "return answer(401);"
        for search, reply, hash_, want in (
                ("?key=vk-test-1234&x=1", ok, "#top", [[None, "", "/all?x=1#top"]]),
                ("?key=vk-test-1234&x=1", refused, "#top", [[None, "", "/all?x=1#top"]]),
                ("?key=vk-test-1234", ok, "", [[None, "", "/all"]]),
                ("?x=1", ok, "", []),
                ("", ok, "", []),
                ("?key=vk-test-1234", "throw new TypeError('x');", "", [])):
            with self.subTest(search=search, reply=reply):
                replaced, stored = self.load_with(search, reply, hash_)
                self.assertEqual(replaced, want)
                self.assertNotIn("vk-test-1234", json.dumps(stored))


@unittest.skipUnless(NODE, "node not installed")
class CopyFallback(unittest.TestCase):
    """A plain-http network viewer has no clipboard API: a selected textarea and execCommand copy instead."""

    def test_without_or_with_a_refusing_clipboard(self):
        for name, setup in (("absent", ""), ("no writeText", "navigator.clipboard = {};"),
                            ("rejects", "navigator.clipboard = { writeText: () => Promise.reject(new Error('no')) };")):
            with self.subTest(clipboard=name):
                r = run2(setup + """give(three()); await load(); await click(buttons(cell(lines()[1], "copy"))[0]);
                  return [execs, kids(document.body).filter(e => e.tagName === "TEXTAREA").map(e => e.value), toastText()]""")
                self.assertEqual(r[:2], [["copy"], ["claude --resume s2"]])
                self.assertIn("office laptop", r[2])


@unittest.skipUnless(NODE, "node not installed")
class Ordering(unittest.TestCase):
    def test_sections_then_machines_then_pushed_order(self):
        r = run2("""const G = ["done", "notparked", "running", "parked"], rows = p => [2, 1].flatMap(n => G.map(g => row(p + g + n, { group: g })));
          give([own("home desktop", rows("a-")), block("m2", "office laptop", rows("b-")), block("m3", "work", rows("c-"))]); await load();
          return names()""")
        self.assertEqual(r, ["session %s-%s%d" % (m, g, n) for g in ("running", "parked", "notparked", "done")
                             for m in "abc" for n in (2, 1)])

    def test_same_session_id_on_two_machines(self):
        r = run2("""give([block("m2", "office laptop", [row("s1")]), block("m3", "work", [row("s1")])]); await load();
          return lines().map(l => [cell(l, "mach").textContent, l.dataset.k, ...buttons(cell(l, "copy")).map(b => b.textContent)])""")
        self.assertEqual(r, [["office laptop · personal", "id:m2|session:s1", "\u29c9 office laptop"],
                             ["work · personal", "id:m3|session:s1", "\u29c9 work"]])


# ---------------------------------------------------------------- Task 3: untrusted text, bad shapes, no other request
@unittest.skipUnless(NODE, "node not installed")
class ControlCharacters(unittest.TestCase):
    """A resume text with a line break runs when it is pasted into many terminals: such a text cannot be copied."""

    def test_no_button_but_a_visible_reason(self):
        bad = [chr(c) for c in [*range(0x20), *range(0x7f, 0xa0), 0x2028, 0x2029]]
        fine = ["claude --resume a", "cd \"C:\\\\x y\"; claude --resume a", "Überprüfung 試験 ☕ \u200b\U0001f600"]
        texts = ["claude --resume a" + c + "calc" for c in bad] + ["\r\ncalc", "calc\n"] + fine
        rows = run2("""give([block("m2", "office laptop", %s.map((resume, n) => row("r" + n, { resume })))]); await load();
          return lines().map((l, n) => [cell(l, "name").textContent, cell(l, "copy").textContent, buttons(cell(l, "copy")).length,
            [...cell(l, "copy").walk()].map(e => e.title).join(), kvOf(rowEls()[n]).Resume])""" % json.dumps(texts))
        self.assertEqual(len(rows), len(texts))   # every row is shown
        for text, (name, shown, n, title, detail) in zip(texts, rows):
            with self.subTest(resume=ascii(text)):
                self.assertIsNotNone(detail)     # the Resume line of the details, which can be selected and copied
                self.assertNotRegex(detail, CONTROL_RE)
                self.assertEqual(detail == text, text in fine)
                if text not in fine:
                    self.assertIn("calc", detail)
                if text in fine:
                    self.assertEqual((shown, n), ("\u29c9 office laptop", 1))
                else:
                    self.assertEqual((shown, n), ("Not copyable: it has a control character", 0))
                    self.assertIn("calc", title)
                    self.assertNotRegex(title, "[\x00-\x1f\x7f-\x9f\u2028\u2029]")

    def test_the_title_spells_the_character_out(self):
        title = run2("""give([block("m2", "office laptop", [row("a", { resume: "one\\ntwo" })])]); await load();
          return [...cell(lines()[0], "copy").walk()].map(e => e.title).join()""")
        self.assertIn("one\\u000atwo", title)


@unittest.skipUnless(NODE, "node not installed")
class Encoding(unittest.TestCase):
    """T-03-05-1: text from other machines is shown as it is, never read as markup."""

    def test_markup_and_non_ascii_render_verbatim(self):
        label, name, profile = "<b>x</b>", "<img src=x onerror=alert(1)>", "Büro ☕ 日本"
        folder, resume = "C:\\a \"b\" 'c' &amp; <i>", "claude --resume \"<b>&amp;</b>\""
        r = run2("""const [label, name, profile, cwd, resume] = %s;
          give([block("m2", label, [row("a", { name, profile, cwd, resume })], { stale: true, problem: name })]); await load();
          const l = lines()[0], c = k => [cell(l, k).textContent, cell(l, k).title], b = buttons(cell(l, "copy"))[0];
          const wrote = []; navigator.clipboard = { writeText: async t => { wrote.push(t); } }; await click(b);
          const m = chipOf(label).querySelector(".mlabel");
          return { chip: [m.textContent, m.title],
            mach: c("mach"), name: c("name"), dir: c("dir"), btn: [b.textContent, b.title], problem: texts("main", "problem"), wrote,
            toast: toastText(), html: [...htmls(box("main")), ...htmls(box("machines")), ...htmls(box("toast"))],
            tags: [...new Set([...box("main").walk(), ...box("machines").walk()].map(e => e.tagName))].sort() }"""
                 % json.dumps([label, name, profile, folder, resume]))
        self.assertEqual(r["chip"], [label, label])
        self.assertEqual(r["mach"], [label + " · " + profile] * 2)
        self.assertEqual(r["name"], [name, name])
        self.assertEqual(r["dir"], [folder, folder])
        self.assertEqual(r["btn"], ["\u29c9 " + label,
                                    "Copy resume (" + label + "): " + resume])
        self.assertEqual(r["problem"], [label + ": " + name])
        self.assertEqual(r["wrote"], [resume])
        self.assertIn(label, r["toast"])
        self.assertEqual(r["html"], [])
        self.assertEqual(r["tags"], ["B", "BUTTON", "DIV", "H2", "INPUT", "LABEL", "SECTION", "SPAN", "SVG"])


@unittest.skipUnless(NODE, "node not installed")
class Robustness(unittest.TestCase):
    """T-03-05-6: bad blocks and rows never stop the good ones from showing."""

    def test_bad_shapes(self):
        r = run2("""const num = { name: 5, profile: 5, host: 5, cwd: 5, resume: 5, state: 5, start: 5, end: 5, marked: 5 };
          give([null, 5, "x", [], {}, block("m1", "home desktop", null), block("m2", "office laptop", [null, 3, "s", [],
            row("legacy", { group: "legacy" }), row("num", num), row("a1", { asks: "true" }), row("a2", { asks: 1 }),
            row("art", { artifacts: [null, {}, { url: 5 }] }), row("time", { marked: "not a time" }), row("good", { asks: true })]),
            { id: {}, label: 5, rows: 5, stale: true, last_contact: 5, problem: 5 }]);
          await load(); return { chips: chipEls().map(c => c.textContent), problems: texts("main", "problem"),
            other: ["waits", "envs", "profiles"].map(b => chipTexts(b)),
            rows: lines().map(l => [cell(l, "name").textContent, cell(l, "mach").textContent, cell(l, "sig").textContent,
              cell(l, "dir").textContent, cell(l, "when").textContent !== "", buttons(cell(l, "copy")).length]), h2: h2s() }""")
        self.assertEqual(r["chips"], ["All6", "(unnamed machine)0", "home desktop0", "office laptop6",
                                      "(unnamed machine)00 sessions as of unknown · changes since then unknown"])
        self.assertEqual(r["other"], [["❓ Asks you1"], [], []])
        self.assertEqual(r["problems"], [])
        m, d = "office laptop · personal", "C:\\demo\\proj"
        self.assertEqual(r["rows"], [
            ["(no name)", "office laptop", "no exit (crash/reboot)", "", False, 0],
            ["session a1", m, "parked", d, True, 1], ["session a2", m, "parked", d, True, 1],
            ["session art", m, "parked", d, True, 1], ["session time", m, "parked", d, False, 1],
            ["session good", m, "❓ asks you · parked", d, True, 1]])
        self.assertEqual(r["h2"][1], "Parked (6)")

    def test_odd_prev_pending_cost_and_artifacts(self):
        r = run2("""const odd = [5, "x", {}, { length: 1 }, [null, 5, {}, []], true, null];
          give([own("home desktop", odd.map((v, n) => row("r" + n, { prev: v, pending: v, cost: v, artifacts: v })))]);
          let err = null; try { await load(); } catch (e) { err = String(e); }
          const part = (l, cls) => [...l.walk()].find(e => e.classList.contains(cls)), first = lines().length;
          const no = [(await click(part(lines()[6], "pin"))).missing, (await click(part(lines()[1], "hidebtn"))).missing];
          return [err, first, no.filter(Boolean).length, names()]""")
        self.assertEqual(r, [None, 7, 0, ["session r" + str(n) for n in (6, 1, 2, 3, 4, 5)]])

    def test_missing_generated_time(self):
        r = run2("""route("/api/all", async () => answer(200, { generated: 5, machines: three() })); await load();
          const foot = texts("main", "foot"); route("/api/all", async () => answer(500)); await load();
          return [foot, banner(), names().length, Intl.DateTimeFormat().resolvedOptions().timeZone]""")
        zone = r[3]
        self.assertEqual(r[:3], [["times in your browser's zone" + (" (%s)" % zone if zone else "") + " · refreshes every 30 s"],
                                 [False, "Hub not reachable"], 4])


@unittest.skipUnless(NODE, "node not installed")
class NoOtherRequest(unittest.TestCase):
    """T-03-05-2: nothing on the page asks the server for anything but GET /api/all, and nothing signals 'asks you'."""

    def test_every_click_tick_and_error(self):
        calls, title, toasts, missed = run2("""const list = three(); list[1].rows[0].host = "wsl"; give(list); await load(); await poll();
          const chipsUsed = [["waits", "❓ Asks you"], ["counts", "Parked"], ["envs", "WSL"], ["machines", "office laptop"], ["profiles", "work"]];
          const missed = chipsUsed.map(([b, l]) => tick(b, l)); missed.push(done(false), done(true), pick("light"), pick("dark"), pick("system"));
          missed.push(type("s2")); press("/"); press("e", { ctrlKey: true }); press("Escape", { target: box("q") });
          missed.push(type("s2"), type("")); for (const [b, l] of chipsUsed.reverse()) missed.push(tick(b, l));
          for (const l of lines()) { await click(l); await click(l); }
          for (let i = 0; i < 3; i++) missed.push((await click(cell(heads()[0], "when"))).missing ? "no column click" : null);
          const part = cls => [...lines()[0].walk()].find(e => e.classList.contains(cls));
          const hit = async (what, e) => missed.push((await click(e)).missing ? "no " + what : null);
          await hit("pin", part("pin")); missed.push(tick("pins", "\U0001F4CC Pinned"), tick("pins", "\U0001F4CC Pinned"));
          await hit("unpin all", box("unpinall"));
          await hit("hide", part("hidebtn")); missed.push(tick("hids", "\U0001F648 Hidden"), tick("hids", "\U0001F648 Hidden"));
          await hit("unhide all", box("unhideall"));
          await hit("hide in the details", buttons(rowEls()[0]).pop()); await hit("unhide all again", box("unhideall"));
          let n = 0; const all = async () => { for (const l of lines()) for (const b of buttons(cell(l, "copy"))) {
            await click(b); n++; } };
          const heads2 = [...box("main").walk()].filter(e => e.tagName === "H2").flatMap(buttons);
          for (const b of [...heads2, box("expand")]) { await click(b); await click(b); }
          await all(); navigator.clipboard = { writeText: async () => {} }; await all();
          route("/api/all", async () => answer(401)); await poll(); route("/api/all", async () => { throw new TypeError("x"); }); await poll();
          give(three()); await poll(); for (const t of timers) t.fn(); await settle();
          return [calls, document.title, n, missed.filter(Boolean)]""")
        self.assertEqual(missed, [])
        self.assertEqual(toasts, 8)
        self.assertEqual(len(calls), 6)
        for url, opts in calls:
            self.assertEqual(url, "/api/all")
            self.assertEqual((opts or {}).get("method", "GET"), "GET")
            self.assertNotIn("body", opts or {})
        self.assertEqual(title, "initial title")


@unittest.skipUnless(NODE, "node not installed")
class ChipFocus(unittest.TestCase):
    def test_keyboard_focus_stays_on_the_chip_when_the_bar_is_rebuilt(self):
        r = run2("""give(three()); await load(); chipOf("office laptop").querySelector("input").focus(); const was = document.activeElement;
          tick("machines", "office laptop"); await load(); const now = document.activeElement;
          const kept = now === chipOf("office laptop").querySelector("input");
          chipOf("All").querySelector("input").focus(); const all = document.activeElement; await load();   // the key of All is ""
          return [now !== was, kept, document.activeElement !== all, document.activeElement === chipOf("All").querySelector("input")]""")
        self.assertEqual(r, [True, True, True, True])


# ---------------------------------------------------------------- the main page's other filters, and the logos
STATES = ["All", "Running", "Parked", "Ended without /park or /close", "Done"]
HEADS = ["Running (1)", "Parked (1)", "Ended without /park or /close (1)", "Done (1)"]


def counted(*n):
    """The texts of the State chips for the counts of All, Running, Parked, Ended and Done."""
    return [label + str(c) for label, c in zip(STATES, n)]


@unittest.skipUnless(NODE, "node not installed")
class DoneTick(unittest.TestCase):
    """D-02: Done sessions show only while done is ticked, which it is not at start."""

    def test_done_is_off_at_start(self):
        off, room, on = run2("""box("done").checked = false; give(three()); await load();
          const see = () => [names(), h2s(), chipTexts("counts")], off = see();
          const room = kids(box("counts")).filter(c => c.classList.contains("room"))
            .map(c => [c.textContent, c.classList.contains("chip"), !!c.querySelector("input").disabled]);
          done(true); return [off, room, see()]""")
        self.assertEqual(off, [["session s1", "session s2", "session s4"], HEADS[:3], counted(3, 1, 1, 1)])
        self.assertEqual(room, [["Done1", True, True]])
        self.assertEqual(on, [["session s1", "session s2", "session s4", "session s3"], HEADS, counted(4, 1, 1, 1, 1)])

    def test_a_done_state_tick_is_dropped_when_done_is_unticked(self):
        r = run2("""give(three()); await load(); tick("counts", "Done"); const only = [names(), h2s()]; done(false);
          return [only, names(), ticked("counts")]""")
        self.assertEqual(r, [[["session s3"], ["Done (1)"]], ["session s1", "session s2", "session s4"], ["All"]])


@unittest.skipUnless(NODE, "node not installed")
class StateFilter(unittest.TestCase):
    def test_ticked_states_show_only_those_sections(self):
        r = run2("""give(three()); await load(); const out = [];
          for (const s of ["Parked", "Running", "All"]) { tick("counts", s); out.push([names(), h2s(), ticked("counts")]); }
          return out""")
        self.assertEqual(r, [[["session s2"], [HEADS[1]], ["Parked"]],
                             [["session s1", "session s2"], HEADS[:2], ["Running", "Parked"]],
                             [["session s1", "session s2", "session s4", "session s3"], HEADS, ["All"]]])

    def test_the_counts_follow_where_machines_and_profiles(self):
        r = run2("""give([own("home desktop", [row("a", { group: "running", state: "running" }), row("b", { host: "wsl" })]),
            block("m2", "office laptop", [row("c", { profile: "work" }), row("d", { group: "done", state: "done" })])]);
          await load(); const out = [chipTexts("counts")];
          for (const [b, l] of [["machines", "office laptop"], ["envs", "WSL"], ["profiles", "work"]]) {
            tick(b, l); out.push(chipTexts("counts")); tick(b, "All"); }
          tick("counts", "Done"); return [out, chipTexts("envs"), chipTexts("machines"), chipTexts("profiles"), h2s()]""")
        self.assertEqual(r[0], [counted(4, 1, 2, 0, 1), counted(2, 0, 1, 0, 1), counted(1, 0, 1, 0, 0), counted(1, 0, 1, 0, 0)])
        # Where, Machines and Profiles count the rows of the states that are ticked
        self.assertEqual(r[1:], [["All1", "Windows1", "WSL0"], ["All1", "home desktop0", "office laptop1"],
                                 ["All1", "personal1", "work0"], ["Done (1)"]])


@unittest.skipUnless(NODE, "node not installed")
class WhereFilter(unittest.TestCase):
    def test_chips_only_with_a_wsl_row_and_a_tick_that_leaves_is_dropped(self):
        r = run2("""const H = () => own("home desktop", [row("h1", { host: "other" })]),
            W = () => block("m2", "office laptop", [row("w1", { host: "wsl" })]);
          const out = [], see = async l => { give(l); await load(); out.push([chipTexts("envs"), names()]); };
          await see([H()]); await see([H(), W()]); tick("envs", "WSL"); out.push([ticked("envs"), names()]);
          await see([H()]); await see([H(), W()]); return [out, ticked("envs")]""")
        both, two = ["All2", "Windows1", "WSL1"], ["session h1", "session w1"]
        self.assertEqual(r, [[[[], ["session h1"]], [both, two], [["WSL"], ["session w1"]], [[], ["session h1"]],
                              [both, two]], ["All"]])


@unittest.skipUnless(NODE, "node not installed")
class ProfileFilter(unittest.TestCase):
    def test_no_chips_with_one_name(self):
        r = run2("""give([own("home desktop", [row("a"), row("b", { profile: "" })])]); await load(); return chipTexts("profiles")""")
        self.assertEqual(r, [])

    def test_a_row_without_a_profile_is_under_the_last_chip(self):
        r = run2("""give(three()); await load(); const plain = chipTexts("profiles"); tick("profiles", "No profile");
          const bare = names(); tick("profiles", "All");
          give([own("home desktop", [row("a", { profile: "work" }), row("b", { profile: "Alpha" }),
            row("c", { profile: "", host: "wsl" })])]); await load(); return [plain, bare, chipTexts("profiles")]""")
        self.assertEqual(r, [["All4", "personal2", "work1", "No profile1"], ["session s3"],
                             ["All3", "Alpha1", "work1", "WSL1"]])

    def test_a_tick_that_leaves_is_dropped(self):
        r = run2("""const P = (...p) => [own("home desktop", p.map((profile, n) => row("r" + n, { profile })))];
          const out = [], see = () => out.push([ticked("profiles"), names()]);
          const go = async l => { give(l); await load(); see(); };
          give(P("work", "personal", "other")); await load(); tick("profiles", "other"); see();
          await go(P("personal", "other"));            // still offered: kept
          await go(P("work", "personal"));             // gone: dropped, so every row shows
          tick("profiles", "work"); await go(P("work"));   // one name left: no chips, dropped
          await go(P("work", "personal"));
          return out""")
        both = ["session r0", "session r1"]
        self.assertEqual(r, [[["other"], ["session r2"]], [["other"], ["session r1"]], [["All"], both],
                             [[], ["session r0"]], [["All"], both]])

    def test_a_name_with_markup_is_text(self):
        names = ["<b>x</b>", "Büro ☕ 日本"]
        r = run2("""const odd = %s; give([own("home desktop", odd.map((profile, n) => row("r" + n, { profile })))]);
          await load(); return [chipEls("profiles").map(c => c.querySelector(".mlabel").title), htmls(box("profiles"))]"""
                 % json.dumps(names))
        self.assertEqual(r, [["All", "<b>x</b>", "Büro ☕ 日本"], []])


@unittest.skipUnless(NODE, "node not installed")
class AsksFilter(unittest.TestCase):
    def test_only_true_counts_and_shows(self):
        r = run2("""give([own("home desktop", [row("a", { asks: true }), row("b", { asks: "true" }), row("c", { asks: 1 })]),
            block("m2", "office laptop", [row("d")])]); await load(); const before = chipTexts("waits"), out = [];
          tick("waits", "❓ Asks you"); out.push([names(), ticked("waits")]);
          tick("machines", "office laptop"); out.push([names(), chipTexts("waits")]); tick("machines", "All");
          tick("waits", "❓ Asks you"); out.push([names(), ticked("waits")]); return [before, out]""")
        self.assertEqual(r, [["❓ Asks you1"], [[["session a"], ["❓ Asks you"]], [[], ["❓ Asks you0"]],
                                               [["session a", "session b", "session c", "session d"], []]]])

    def test_keyboard_focus_stays_on_the_chip(self):
        r = run2("""give(three()); await load(); const i = () => chipOf("❓ Asks you", "waits").querySelector("input");
          i().focus(); const was = document.activeElement; await load(); return [i() !== was, document.activeElement === i()]""")
        self.assertEqual(r, [True, True])


@unittest.skipUnless(NODE, "node not installed")
class RowLogos(unittest.TestCase):
    """D-01: the Machine · profile cell starts with the Windows drawing, or the Ubuntu one for a WSL row."""

    def test_every_row_has_its_own_copy_of_its_drawing(self):
        r = run2("""give([own("home desktop", [row("a"), row("b"), row("w", { host: "wsl", profile: "work" })])]); await load();
          const cells = lines().map(l => cell(l, "mach")), logos = cells.map(c => kids(c)[0] || null);
          return [cells.map((c, n) => [c.textContent, c.title, c.classList.contains("wsl"), logos[n] && logos[n].className,
              logos[n] && kids(logos[n]).map(s => s.tagName + " " + s.className)]),
            new Set(logos.map(l => l && kids(l)[0])).size]""")
        home = "home desktop · personal"
        self.assertEqual(r, [[[home, home, False, "logo", ["SVG logo-win"]], [home, home, False, "logo", ["SVG logo-win"]],
                              ["home desktop · work · WSL", "home desktop · work · WSL", True, "logo", ["SVG logo-wsl"]]],
                             3])


# ---------------------------------------------------------------- the search box and its keys, column names, theme
NO_MATCH = "No match for the filter."


@unittest.skipUnless(NODE, "node not installed")
class SearchBox(unittest.TestCase):
    """D-03: the box filters by session name and folder, ignoring case, and by the start of a session ID (#62)."""

    def test_typing_narrows_the_rows(self):
        r = run2("""give([own("home desktop", [row("a", { name: "Fix the Parser" }), row("b", { name: "docs", cwd: "C:\\\\work\\\\Alpha" })]),
            block("m2", "office laptop", [row("c", { name: "other", group: "done", state: "done" })])]); await load();
          const out = [];
          for (const text of ["PARSER", "alpha", "  ", "nothing here"]) { const no = type(text); out.push([no || null, names(), h2s(), texts("main", "empty")]); }
          return out""")
        ended = "Ended without /park or /close (0)"
        heads = lambda p, d: ["Running (0)", "Parked (%s)" % p, ended, "Done (%s)" % d]
        self.assertEqual(r, [[None, ["Fix the Parser"], heads("1 of 2", "0 of 1"), ["None.", "None.", NO_MATCH]],
                             [None, ["docs"], heads("1 of 2", "0 of 1"), ["None.", "None.", NO_MATCH]],
                             [None, ["Fix the Parser", "docs", "other"], heads("2", "1"), ["None.", "None."]],
                             [None, [], heads("0 of 2", "0 of 1"), ["None.", NO_MATCH, "None.", NO_MATCH]]])

    def test_other_scripts_and_markup_match_literally(self):
        odd = ["Büro ☕", "日本語テスト", "<b>bold</b> fix"]
        r = run2("""const odd = %s; give([own("home desktop", odd.map((name, n) => row("r" + n, { name })))]); await load();
          return ["büro", "BÜRO", "日本", "<b>"].map(text => { type(text); return [names(), htmls(box("main"))]; })""" % json.dumps(odd))
        self.assertEqual(r, [[[odd[0]], []], [[odd[0]], []], [[odd[1]], []], [[odd[2]], []]])

    def test_the_start_of_an_id_or_of_an_earlier_one_finds_the_row(self):
        r = run2("""give([own("home desktop", [row("3f9a1c22-aaaa", { name: "one", prev: ["77bd0000-cccc", 5, null] }),
            row("b0b0b0b0-dddd", { name: "two" })])]); await load();
          return ["3f9a1c22-aaaa", " 3F9A ", "77bd", "b0b0", "aaaa", "9a1c", "5", "null"].map(text => {
            type(text); return names(); })""")
        self.assertEqual(r, [["one"], ["one"], ["one"], ["two"], [], [], [], []])

    def test_only_the_name_and_the_folder_are_searched(self):
        r = run2("""give([own("home desktop", [row("a", { name: "x", profile: "personal" })])]); await load();
          return ["personal", "home desktop", "resume", "demo", "x"].map(text => { type(text); return lines().length; })""")
        self.assertEqual(r, [0, 0, 0, 1, 1])

    def test_the_text_still_filters_after_the_next_poll(self):
        r = run2("""give(three()); await load(); type("s2"); await poll(); await settle(); return [box("q").value, names()]""")
        self.assertEqual(r, ["s2", ["session s2"]])

    def test_before_the_first_answer_and_after_a_401_nothing_changes(self):
        r = run2("""const before = [type("a") || null, done(true) || null, kids(box("main")).length];
          route("/api/all", async () => answer(401)); await load(); type("b"); done(false);
          return [before, lines().length, kids(box("main")).map(e => e.textContent)]""")
        self.assertEqual(r, [[None, None, 0], 0, [KEY_MESSAGE]])


@unittest.skipUnless(NODE, "node not installed")
class SearchKeys(unittest.TestCase):
    """D-03: the main page's keys."""
    BOX = """const q = box("q"); q.tagName = "INPUT"; q.type = "search"; let selected = 0; q.select = () => { selected++; };"""

    def test_slash_and_ctrl_e_move_to_the_box(self):
        r = run2(self.BOX + """const tickbox = document.createElement("input"); tickbox.type = "checkbox";
          const area = document.createElement("textarea");
          const see = (key, opts) => { document.activeElement = null; selected = 0;
            return [press(key, opts), document.activeElement === q, selected]; };
          return [see("/"), see("/", { target: tickbox }), see("e", { ctrlKey: true }), see("e", { metaKey: true }),
            see("E", { ctrlKey: true }), see("/", { target: q }), see("/", { target: area }), see("/", { ctrlKey: true }),
            see("E", { ctrlKey: true, shiftKey: true }), see("e", { ctrlKey: true, altKey: true }), see("e")]""")
        moved, not_moved = [True, True, 1], [False, False, 0]
        self.assertEqual(r, [moved] * 5 + [not_moved] * 6)

    def test_escape_in_the_box_empties_it(self):
        r = run2(self.BOX + """give(three()); await load(); type("s2"); const one = names(); press("Escape");
          const elsewhere = [q.value, names()]; press("Escape", { target: q }); return [one, elsewhere, q.value, names().length]""")
        self.assertEqual(r, [["session s2"], ["s2", ["session s2"]], "", 4])


@unittest.skipUnless(NODE, "node not installed")
class ColumnNames(unittest.TestCase):
    def test_every_list_with_rows_is_headed(self):
        r = run2("""give(three()); await load(); return heads().map(cellTexts)""")
        self.assertEqual(r, [["", "", "Session", "Machine · profile", "State", "Project", "Last active", "", "Tasks",
                              "Cost", "Artifacts", ""]] * 4)


@unittest.skipUnless(NODE, "node not installed")
class ThemeSwitch(unittest.TestCase):
    """D-01: the theme choice, by the main page's rule; theme is one of the five keys /all writes."""
    PICK = """const state = v => { const no = pick(v); return [no || null, document.documentElement.dataset.theme || null,
      localStorage.getItem("theme")]; };"""

    def test_the_choice_shows_the_stored_theme(self):
        self.assertEqual(run2("return box('theme').value", setup='document.documentElement.dataset.theme = "dark";'), "dark")
        self.assertEqual(run2("return box('theme').value"), "system")

    def test_a_pick_changes_the_page_and_is_kept(self):
        r = run2(self.PICK + """return ["light", "dark", "system"].map(state)""")
        self.assertEqual(r, [[None, "light", "light"], [None, "dark", "dark"], [None, None, None]])

    def test_storage_that_throws_still_switches(self):
        r = run2(self.PICK + """return ["dark", "system"].map(state)""",
                 setup='localStorage.setItem = localStorage.removeItem = () => { throw new Error("blocked"); };')
        self.assertEqual(r, [[None, "dark", None], [None, None, None]])

    def test_only_the_five_own_keys_are_written(self):
        setup = """var wrote = []; for (const k of ["hidden", "pins", "shut"]) localStorage.setItem(k, '["x"]');
          for (const s of [localStorage, sessionStorage]) { const set = s.setItem, remove = s.removeItem;
            s.setItem = (k, v) => { wrote.push(k); set(k, v); }; s.removeItem = k => { wrote.push(k); remove(k); }; }"""
        r = run2("""const list = three(); list[1].rows[0].host = "wsl"; give(list); await load();
          const part = cls => [...lines()[0].walk()].find(e => e.classList.contains(cls));
          await click(cell(heads()[0], "when")); await click(part("pin")); await click(part("hidebtn"));
          for (const [b, l] of [["waits", "❓ Asks you"], ["counts", "Parked"], ["envs", "WSL"], ["machines", "office laptop"],
              ["profiles", "work"]]) tick(b, l);
          done(false); type("s2"); press("/"); pick("dark"); await poll();
          for (const l of lines()) await click(l);
          for (const h of [...box("main").walk()].filter(e => e.tagName === "H2")) for (const b of buttons(h)) await click(b);
          await click(box("expand")); await click(box("expand"));
          return [wrote, Object.fromEntries([...localStorage.entries(), ...sessionStorage.entries()])]""", setup=setup)
        self.assertEqual(sorted(set(r[0])), ["all-hidden", "all-pins", "all-shut", "theme", "timefmt"])
        self.assertEqual([r[1][k] for k in ("hidden", "pins", "shut", "theme", "timefmt")],
                         ['["x"]'] * 3 + ["dark", "clock"])


# ---------------------------------------------------------------- Last active: "2 h ago", "Clock time", "Both"
# rows 30 s, 7 minutes, 2 hours and 3 days old; whens() is what each Last active cell holds, part by part
TIME_JS = """const AGES = [30, 7 * 60, 7200, 3 * 86400];
const giveAges = () => give([own("home desktop", AGES.map((s, n) => row("r" + n, { marked: iso(s) })))]);
const whens = () => lines().map(l => cell(l, "when").children.map(c => typeof c === "string" ? c
  : c.className + ": " + c.textContent));
const clocks = () => AGES.map(s => clock(iso(s)));
const column = () => heads()[0] && cell(heads()[0], "when");
const next = async () => (await click(column())).missing ? "no column click" : null;
const stored = () => localStorage.getItem("timefmt");
const fire = (key, newValue) => { const l = winOn.storage || []; for (const f of l) f({ key, newValue });
  return l.length ? null : "no storage listener"; };
"""
AGO = ["just now", "7 min ago", "2 h ago"]


def three_formats(clocks):
    """What the four rows of TIME_JS show in "2 h ago", "Clock time" and "Both"; past a day all three are alike."""
    day = [clocks[3]]
    return ([[a] for a in AGO] + [day], [[c] for c in clocks],
            [[a, "abs: " + c] for a, c in zip(AGO, clocks)] + [day])


def run5(body, setup=""):
    return run2(TIME_JS + body, setup=setup)


@unittest.skipUnless(NODE, "node not installed")
class TimeFormat(unittest.TestCase):
    """D-23: the column name Last active steps "2 h ago", "Clock time", "Both"; kept under the key timefmt."""

    def test_a_click_on_last_active_switches_and_is_kept(self):
        r = run5("""giveAges(); await load(); const first = whens(), no = await next(), second = whens();
          await poll(); await settle(); return { no, first, second, kept: whens(), stored: stored(), clocks: clocks() }""")
        ago, clock, _ = three_formats(r["clocks"])
        self.assertEqual(r["first"], ago)
        self.assertEqual((r["no"], r["second"], r["kept"], r["stored"]), (None, clock, clock, "clock"))
        again = run5("giveAges(); await load(); return whens()",
                     setup='localStorage.setItem("timefmt", %s);' % json.dumps(r["stored"]))
        self.assertEqual(again, clock)

    def test_the_column_name_steps_through_the_three(self):
        r = run5("""giveAges(); await load(); const out = [];
          const see = () => out.push([whens(), stored(), column().textContent, column().title,
            lines().map(l => cell(l, "when").title)]);
          see(); for (let n = 0; n < 3; n++) { await next(); see(); }
          return { out, clocks: clocks(), full: AGES.map(s => full(iso(s))) }""")
        ago, clock, both = three_formats(r["clocks"])
        head = ["Last active", "Click: 2 h ago / Clock time / Both", r["full"]]
        self.assertEqual(r["out"], [[ago, None, *head], [clock, "clock", *head], [both, "both", *head],
                                    [ago, None, *head]])

    def test_a_time_ahead_of_this_clock(self):
        r = run5("""give([own("home desktop", [row("a", { marked: iso(-600) })])]); await load(); const ago = whens();
          await next(); return [ago, whens(), clock(iso(-600))]""")
        self.assertEqual(r[:2], [[["just now"]], [[r[2]]]])

    def test_a_stored_choice_is_read_at_start(self):
        for value, which in (("both", 2), ("clock", 1), ("ago", 0), ("x", 0), ("", 0)):
            with self.subTest(stored=value):
                r = run5("giveAges(); await load(); return [whens(), clocks()]",
                         setup='localStorage.setItem("timefmt", %s);' % json.dumps(value))
                self.assertEqual(r[0], three_formats(r[1])[which])

    def test_storage_that_throws_still_switches(self):
        r = run5("""giveAges(); await load(); const first = whens(), no = await next(), second = whens();
          return [no, first, second, clocks()]""",
                 setup='localStorage.getItem = localStorage.setItem = localStorage.removeItem = '
                       '() => { throw new Error("blocked"); };')
        ago, clock, _ = three_formats(r[3])
        self.assertEqual(r[:3], [None, ago, clock])

    def test_a_change_made_in_the_other_page_is_followed(self):
        r = run5("""giveAges(); await load(); const out = [], no = [];
          for (const [k, v] of [["timefmt", "both"], ["timefmt", "x"], ["timefmt", "clock"], ["theme", "both"],
              ["timefmt", null]]) { no.push(fire(k, v)); out.push(whens()); }
          return [no.filter(Boolean), out, clocks()]""")
        ago, clock, both = three_formats(r[2])
        self.assertEqual(r[:2], [[], [both, ago, clock, clock, ago]])

    def test_an_event_before_the_first_answer_or_after_a_401_adds_no_row(self):
        r = run5("""const before = [fire("timefmt", "both"), lines().length, kids(box("main")).length];
          route("/api/all", async () => answer(401)); await load();
          return [before, [fire("timefmt", "clock"), lines().length, kids(box("main")).map(e => e.textContent)]]""")
        self.assertEqual(r, [[None, 0, 0], [None, 0, [KEY_MESSAGE]]])

    def test_artifact_times_do_not_follow_the_switch(self):
        r = run5("""give([own("home desktop", [row("a", { artifacts: [{ url: "https://claude.ai/x", title: "T",
            at: iso(7200) }] })])]); await load();
          const link = () => kvOf(rowEls()[0]).Artifact, out = [link()], no = [];
          for (let n = 0; n < 3; n++) { no.push(await next()); out.push(link()); }
          return [no.filter(Boolean), out]""")
        self.assertEqual(r, [[], ["T 2 h ago"] * 4])


# ---------------------------------------------------------------- the row's details: open, kept, shut
OPEN_JS = """const isOpen = () => rowEls().map(r => r.classList.contains("open"));"""


def run3(body):
    return run2(OPEN_JS + body)


@unittest.skipUnless(NODE, "node not installed")
class RowTracer(unittest.TestCase):
    """D-06: from the /api/all answer to the screen, a click opens a row's details; the 30 s redraw keeps them."""

    def test_a_click_opens_the_row_and_it_stays_open_after_a_poll(self):
        r = run3("""give([own("home desktop", [row("a"), row("b")])]); await load(); const out = [isOpen()];
          await click(lines()[0]); out.push(isOpen());
          const was = rowEls()[0] || null; await poll(); await settle(); out.push(isOpen(), was !== (rowEls()[0] || null));
          await click(lines()[0]); out.push(isOpen()); await poll(); await settle(); out.push(isOpen()); return out""")
        shut, first = [False, False], [True, False]
        self.assertEqual(r, [shut, first, first, True, shut, shut])

    def test_a_redrawn_open_row_is_built_open(self):
        # the class is there when the row enters the page, so its details do not slide a second time
        r = run3("""give([own("home desktop", [row("a"), row("b")])]); await load(); await click(lines()[1]);
          const m = box("main"), put = m.replaceChildren.bind(m), seen = [];
          m.replaceChildren = (...x) => { put(...x); seen.push(isOpen()); };
          await poll(); await settle(); return seen""")
        self.assertEqual(r, [[False, True]])

    def test_the_same_session_id_on_two_machines_opens_one_row(self):
        r = run3("""give([block("m2", "office laptop", [row("s1")]), block("m3", "work", [row("s1")])]); await load();
          await click(lines()[1]); const one = isOpen(); await poll(); await settle(); return [one, isOpen()]""")
        self.assertEqual(r, [[False, True], [False, True]])

    def test_a_row_is_its_line_and_then_its_details(self):
        states = ["running", "parked", "done", "exited", "crash", "<b> x", 5]
        r = run3("""give([own("home desktop", %s.map((state, n) => row("r" + n, { state })))]); await load();
          const cls = e => e ? kids(e).map(c => c.className) : [];
          return rowEls().map(r => { const d = kids(r)[1], i = d && kids(d)[0];
            return [r.className, cls(r), cls(d), cls(i)]; })""" % json.dumps(states))
        rest = [["line", "detail"], ["detin"], ["kv", "actions"]]
        self.assertEqual(r, [["row " + s, *rest] for s in
                             ("running", "parked", "done", "exited", "crashed", "crashed", "crashed")])

    def test_a_double_click_leaves_the_row_as_it_was(self):
        r = run3("""give([own("home desktop", [row("a")])]); await load(); const l = () => lines()[0], out = [];
          const double = async () => { await click(l()); await click(l(), { detail: 2 }); await click(l(), { detail: 3 }); };
          await double(); out.push(isOpen()); await click(l()); out.push(isOpen()); await double(); out.push(isOpen());
          return out""")
        self.assertEqual(r, [[False], [True], [True]])

    def test_a_click_while_text_is_selected_in_the_list_does_nothing(self):
        r = run3("""give([own("home desktop", [row("a")])]); await load(); const l = lines()[0];
          getSelection = () => ({ isCollapsed: false, anchorNode: l }); await click(l); const inside = isOpen();
          getSelection = () => ({ isCollapsed: false, anchorNode: box("banner") }); await click(l);
          return [inside, isOpen()]""")
        self.assertEqual(r, [[False], [True]])

    def test_the_line_says_how_to_open_it(self):
        r = run3("""give([own("home desktop", [row("a")])]); await load(); return [lines()[0].title, heads()[0].title]""")
        self.assertEqual(r, ["Click to expand, drag to select text", ""])


CONTROL_RE = "[\x00-\x1f\x7f-\x9f\u2028\u2029]"
ROW_CLASSES = {"mach", "name", "sig", "dir", "when", "copy", "cmt", "pend", "cost", "art", "caret", "dot", "namec",
               "line", "stale", "empty", "foot", "problem"}


@unittest.skipUnless(NODE, "node not installed")
class RowDetails(unittest.TestCase):
    """D-06, D-08: the pushed details as text only, in the main page's order; Hide is the only button under them."""

    def test_a_full_row_lists_every_detail_in_order(self):
        r = run3("""give([own("home desktop", [
            row("a", { next: "write the tests", handoff: "C:\\\\demo\\\\HANDOFF.md", start: iso(7200), end: iso(3600),
              end_reason: "prompt_input_exit", marked: iso(1800) }),
            row("b", { group: "done", state: "done", end: iso(3600), marked: iso(1800) })])]); await load();
          const mono = r => { const kv = [...r.walk()].find(e => e.classList.contains("kv"));
            return kv ? kids(kv).filter(c => c.classList.contains("mono")).map(c => c.textContent) : []; };
          return { rows: rowEls().map(r => Object.entries(kvOf(r))), mono: rowEls().map(mono),
            buttons: rowEls().map(r => buttons(r).map(b => b.textContent)),
            t: [full(iso(7200)), full(iso(3600)), full(iso(1800)), full(T0)] }""")
        start, end, marked, t0 = r["t"]
        cwd, handoff = "C:\\demo\\proj", "C:\\demo\\HANDOFF.md"
        self.assertEqual(r["rows"], [
            [["Next step", "write the tests"], ["Folder", cwd], ["Resume", "claude --resume a"], ["Session id", "a"],
             ["HANDOFF", handoff], ["Started", start], ["Ended", end + " (prompt_input_exit)"],
             ["Marked", "parked " + marked]],
            [["Folder", cwd], ["Resume", "claude --resume b"], ["Session id", "b"], ["Started", t0], ["Ended", end],
             ["Marked", "done " + marked]]])
        self.assertEqual(r["mono"], [[cwd, "claude --resume a", "a", handoff], [cwd, "claude --resume b", "b"]])
        self.assertEqual(r["buttons"], [["\U0001f4cc", "\U0001f648", "\u29c9 home desktop", "\U0001f648 Hide"]] * 2)

    def test_a_missing_or_wrong_typed_value_has_no_line(self):
        r = run3("""give([own("home desktop", [
            row("n", { id: null, next: null, cwd: null, resume: null, handoff: null, start: null, end: null,
              end_reason: "x", marked: null }),
            row("m", { id: 5, next: 5, cwd: 5, resume: 5, handoff: {}, start: 5, end: [], end_reason: 5, marked: true,
              artifacts: 5 }),
            row("t", { id: "", next: "", cwd: "", resume: null, start: "soon", end: "soon", marked: "soon" })])]);
          await load(); return rowEls().map(kvOf)""")
        self.assertEqual(r, [{}, {}, {}])

    def test_a_line_break_is_spelled_out_in_every_value(self):
        r = run3("""const bad = "a\\nb\\u2028c";
          give([own("home desktop", [row("x", { id: bad, next: bad, cwd: bad, resume: bad, handoff: bad,
            end_reason: bad })])]); await load(); return [kvOf(rowEls()[0]), full(T1)]""")
        kv, end = r
        want = "a\\u000ab\\u2028c"
        self.assertEqual([kv.get(k) for k in ("Next step", "Folder", "Resume", "Session id", "HANDOFF")], [want] * 5)
        self.assertEqual(kv["Ended"], end + " (" + want + ")")
        for label, value in kv.items():
            with self.subTest(label=label):
                self.assertNotRegex(value, CONTROL_RE)

    def test_no_saved_conversation_says_so(self):
        r = run3("""give([own("home desktop", [
            row("a", { resume: "" }), row("b", { resume: "", state: "running" }), row("c", { resume: "", kind: "legacy" }),
            row("d", { resume: undefined })])]); await load(); return rowEls().map(r => kvOf(r).Resume || null)""")
        self.assertEqual(r, ["not resumable (no saved conversation)", None, None, None])

    def test_markup_in_a_detail_is_text(self):
        text = "<img src=x onerror=alert(1)> &amp; ☕"
        r = run3("""const t = %s; give([own("home desktop", [row("a", { next: t, handoff: t, end_reason: t,
            artifacts: [{ url: "https://claude.ai/a", title: t }] })])]); await load(); const kv = kvOf(rowEls()[0]);
          return [kv["Next step"], kv.HANDOFF, kv.Artifact, htmls(box("main"))]""" % json.dumps(text))
        self.assertEqual(r, [text, text, text, []])

    def test_no_detail_element_takes_a_row_class(self):
        r = run3("""give([own("home desktop", [row("a", { next: "x", artifacts: [{ url: "https://claude.ai/a", at: T0 }] })])]);
          await load(); const d = [...box("main").walk()].find(e => e.classList.contains("detail"));
          return d ? [d, ...d.walk()].flatMap(e => e.className.split(" ").filter(Boolean)) : []""")
        self.assertIn("kv", r)
        self.assertEqual(sorted(ROW_CLASSES & set(r)), [])


@unittest.skipUnless(NODE, "node not installed")
class ArtifactLinks(unittest.TestCase):
    """D-08: the only links of a row are its artifacts on https claude.ai; D-23: their times read how long ago."""
    LINKS = """const links = r => [...r.walk()].filter(e => e.tagName === "A").map(a => [a.textContent, a.href, a.target, a.rel]);
      const made = r => [...r.walk()].find(e => e.classList.contains("links"));
      const shown = r => Object.keys(kvOf(r)).filter(k => k.startsWith("Artifact"));"""

    def test_an_https_claude_ai_address_is_a_link(self):
        r = run3(self.LINKS + """give([own("home desktop", [row("a", { artifacts: [
            { url: "https://claude.ai/code/artifact/abc", title: "Report" }, { url: "HTTPS://CLAUDE.ai/x", title: 5 }] })])]);
          await load(); return [rowEls().flatMap(links), rowEls().map(shown)]""")
        tail = ["_blank", "noopener noreferrer"]
        self.assertEqual(r, [[["Report", "https://claude.ai/code/artifact/abc", *tail],
                              ["(no title)", "https://claude.ai/x", *tail]], [["Artifacts"]]])

    def test_no_other_address_is_linked_or_counted(self):
        bad = ["http://claude.ai/x", "javascript:alert(1)", "data:text/html,x", "https://claude.ai.example/x",
               "https://example.com/claude.ai", "https://claude.ai@example.com/x", "https://www.claude.ai/x",
               "https://\u0441laude.ai/x", "file:///claude.ai/x", "//claude.ai/x", "claude.ai/x", "", "not an address",
               5, {}, None, ["https://claude.ai/x"], True]
        r = run3(self.LINKS + """const bad = %s; give([own("home desktop", bad.map((url, n) => row("r" + n,
            { artifacts: [{ url, title: "t" }] })))]); await load();
          return rowEls().map(r => [links(r).length, shown(r)])""" % json.dumps(bad))
        self.assertEqual(r, [[0, []]] * len(bad))

    def test_artifacts_that_are_not_a_list_of_objects_give_no_line(self):
        r = run3(self.LINKS + """const odd = [5, "x", { url: "https://claude.ai/x" }, null, true,
            [null, 5, "https://claude.ai/x", [], true]];
          give([own("home desktop", odd.map((artifacts, n) => row("r" + n, { artifacts })))]);
          let err = null; try { await load(); } catch (e) { err = String(e); }
          return [err, rowEls().map(r => [links(r).length, shown(r)])]""")
        self.assertEqual(r, [None, [[0, []]] * 6])

    def test_the_time_reads_how_long_ago(self):
        r = run3(self.LINKS + """const ats = [iso(30), iso(-600), iso(300), iso(7200), iso(3 * 86400), null, "soon", 5];
          give([own("home desktop", [row("a", { artifacts: ats.map(at => ({ url: "https://claude.ai/x", title: "T", at })) })])]);
          await load(); const v = rowEls()[0] && made(rowEls()[0]);
          return [v ? kids(v).map(d => d.textContent) : null, clock(iso(3 * 86400))]""")
        texts, old = r
        self.assertEqual(texts, ["T just now", "T just now", "T 5 min ago", "T 2 h ago", "T " + old, "T", "T", "T"])

    def test_a_title_is_spelled_out(self):
        r = run3(self.LINKS + """give([own("home desktop", [row("a", { artifacts: [
            { url: "https://claude.ai/x", title: "a\\nb" }] })])]); await load(); return rowEls().flatMap(links).map(l => l[0])""")
        self.assertEqual(r, ["a\\u000ab"])

    def test_one_artifact_is_labelled_so_and_has_no_button_beside_it(self):
        r = run3(self.LINKS + """give([own("home desktop", [row("a", { artifacts: [{ url: "https://claude.ai/x" }] })])]);
          await load(); const v = rowEls()[0] && made(rowEls()[0]);
          return [rowEls().map(shown), v ? buttons(v).length : null]""")
        self.assertEqual(r, [[["Artifact"]], 0])


# ---------------------------------------------------------------- the main page's columns, Expand all, folding
HEADING_JS = """const headings = () => [...box("main").walk()].filter(e => e.tagName === "H2");
  const foldButton = n => headings()[n] && buttons(headings()[n])[0];
  const sections = () => [...box("main").walk()].filter(e => e.tagName === "SECTION");
  const folded = () => sections().map(s => s.classList.contains("shut"));
  const label = () => box("expand").textContent, expand = () => click(box("expand"));
"""


def run4(body):
    return run3(HEADING_JS + body)


@unittest.skipUnless(NODE, "node not installed")
class Columns(unittest.TestCase):
    """D-01, D-04: comments, tasks, cost and artifacts as on the main page; blank for none or a wrong-typed value."""
    COUNTS = """const counts = l => ["cmt", "pend", "cost", "art"].map(c => { const x = cell(l, c);
      return x ? [x.textContent, !!x.title] : null; });"""

    def test_a_row_shows_comments_tasks_cost_and_artifacts(self):
        r = run4(self.COUNTS + """give([own("home desktop", [row("a", { comments: 2, pending: 3, cost: 1.5, artifacts: [
            { url: "https://claude.ai/a" }, { url: "https://claude.ai/b" }, { url: "http://claude.ai/c" }] })])]);
          await load(); const l = lines()[0], c = cell(l, "cmt");
          return [counts(l), c ? kids(c).map(e => [e.tagName, e.className]) : null]""")
        self.assertEqual(r, [[["\U0001f4ac 2", True], ["3 pending", True], ["$1.50", True], ["\u2197 2", True]],
                             [["SPAN", "pill"]]])

    def test_none_or_a_wrong_typed_value_is_blank(self):
        r = run4(self.COUNTS + """give([own("home desktop", [
            row("a", { comments: 0, pending: null, cost: null }),
            row("b", { comments: null, pending: "3", cost: "1.5" }),
            row("c", { comments: "2", pending: {}, cost: {}, artifacts: {} }),
            row("d", { comments: {}, pending: 2.5, cost: true, artifacts: "x" }),
            row("e", { comments: Infinity, pending: -1, cost: Infinity }),
            row("f", { comments: 0, pending: 0, cost: 0 })])]); await load(); return lines().map(counts)""")
        blank = [["", False]] * 4
        self.assertEqual(r, [blank] * 5 + [[["", False], ["0 pending", True], ["$0.00", True], ["", False]]])

    def test_the_session_cell_holds_the_name_with_its_title(self):
        r = run4("""give([own("home desktop", [row("a")])]); await load(); const c = cell(lines()[0], "namec");
          return c ? [c.tagName, kids(c).map(e => [e.tagName, e.className, e.textContent, e.title])] : null""")
        self.assertEqual(r, ["SPAN", [["BUTTON", "pin", "\U0001f4cc", "Pin: show first in its group"],
                                      ["SPAN", "name", "session a", "session a"],
                                      ["BUTTON", "hidebtn", "\U0001f648", "Hide this row (only on this screen)"]]])

    def test_a_wsl_row_says_so(self):
        r = run4("""give([own("home desktop", [row("w", { host: "wsl", profile: "" }), row("x")])]); await load();
          return lines().map(l => [cell(l, "mach").textContent, cell(l, "mach").title])""")
        self.assertEqual(r, [["home desktop \u00b7 WSL"] * 2, ["home desktop \u00b7 personal"] * 2])

    def test_a_group_heading_totals_its_shown_costs(self):
        r = run4("""give([own("home desktop", [row("a", { cost: 1.5 }), row("b", { cost: 2 }),
            row("c", { group: "running", state: "running", cost: 0 }),
            row("d", { group: "notparked", state: "exited", cost: "9" })])]); await load();
          const all = h2s(), spans = texts("main", "total"); type("session a"); return [all, spans, h2s()]""")
        ended = "Ended without /park or /close"
        self.assertEqual(r, [["Running (1)", "Parked (2) \u00b7 $3.50", ended + " (1)", "Done (0)"], [" \u00b7 $3.50"],
                             ["Running (0 of 1)", "Parked (1 of 2) \u00b7 $1.50", ended + " (0 of 1)", "Done (0)"]])


@unittest.skipUnless(NODE, "node not installed")
class ExpandAll(unittest.TestCase):
    """D-06: Expand all opens every shown row and unfolds the groups, then reads Collapse all and closes them."""

    def test_it_opens_every_shown_row_and_then_closes_them(self):
        r = run4("""give(three()); await load(); const see = () => [label(), isOpen()], out = [see()];
          await expand(); out.push(see()); await poll(); await settle(); out.push(see()); await expand(); out.push(see());
          return out""")
        shut, every = ["Expand all", [False] * 4], ["Collapse all", [True] * 4]
        self.assertEqual(r, [shut, every, every, shut])

    def test_the_label_follows_a_single_row(self):
        r = run4("""give([own("home desktop", [row("a"), row("b")])]); await load(); const out = [label()];
          for (const n of [0, 1, 1]) { await click(lines()[n]); out.push(label()); } return out""")
        self.assertEqual(r, ["Expand all", "Expand all", "Collapse all", "Expand all"])

    def test_rows_left_out_by_a_filter_or_the_search_are_not_opened(self):
        r = run4("""give(three()); await load(); tick("machines", "office laptop"); await expand(); const one = [label(), isOpen()];
          tick("machines", "All"); const two = [label(), isOpen()];
          await expand(); await expand(); type("s4"); await expand(); type(""); return [one, two, isOpen()]""")
        self.assertEqual(r, [["Collapse all", [True, True]], ["Expand all", [False, True, False, True]],
                             [False, False, True, False]])

    def test_it_unfolds_the_folded_groups(self):
        r = run4("""give(three()); await load(); await click(foldButton(1)); const before = folded();
          await expand(); return [before, folded(), isOpen()]""")
        self.assertEqual(r, [[False, True, False, False], [False] * 4, [True] * 4])

    def test_it_does_nothing_before_the_first_answer_and_after_a_401(self):
        r = run4("""const first = await expand(); const before = [!!first.missing, kids(box("main")).length];
          give(three()); await load(); await expand(); route("/api/all", async () => answer(401)); await load();
          const refused = label(); await expand(); const shown = kids(box("main")).map(e => e.textContent);
          give(three()); await load(); return [before, refused, shown, label(), isOpen()]""")
        self.assertEqual(r, [[False, 0], "Expand all", [KEY_MESSAGE], "Collapse all", [True] * 4])


@unittest.skipUnless(NODE, "node not installed")
class GroupFold(unittest.TestCase):
    """D-01: a group heading folds and unfolds its group, and the fold survives the 30 s refresh."""
    SEE = """const see = () => [folded(), headings().map((h, n) => foldButton(n) && foldButton(n).getAttribute("aria-expanded")),
      h2s()[1]];"""

    def test_a_heading_folds_and_unfolds_its_group(self):
        r = run4(self.SEE + """give(three()); await load(); const out = [see()];
          await click(foldButton(1)); out.push(see()); await poll(); await settle(); out.push(see());
          await click(foldButton(1)); out.push(see()); return out""")
        flat = [[False] * 4, ["true"] * 4, "Parked (1)"]
        shut = [[False, True, False, False], ["true", "false", "true", "true"], "Parked (1)"]
        self.assertEqual(r, [flat, shut, shut, flat])

    def test_a_folded_group_is_still_folded_after_a_reload(self):
        stored = run4("""give(three()); await load(); await click(foldButton(1)); return localStorage.entries()""")
        self.assertEqual(stored, [["all-shut", '["parked"]']])
        r = run2(HEADING_JS + """const see = () => [folded(), localStorage.getItem("all-shut")];
          give(three()); await load(); const out = [see()]; await click(foldButton(1)); out.push(see());
          await click(foldButton(0)); await expand(); out.push(see()); return out""",
                 setup='localStorage.setItem("all-shut", %s);' % json.dumps(stored[0][1]))
        self.assertEqual(r, [[[False, True, False, False], '["parked"]'], [[False] * 4, "[]"], [[False] * 4, "[]"]])

    def test_the_heading_is_a_button_with_a_caret(self):
        r = run4("""give(three()); await load(); return headings().map(h => kids(h).map(b =>
            [b.tagName, b.type, kids(b).map(c => c.className)]))""")
        self.assertEqual(r, [[["BUTTON", "button", ["caret"]]]] * 4)


@unittest.skipUnless(NODE, "node not installed")
class RedrawKeeps(unittest.TestCase):
    """D-06: what the viewer is doing survives the 30 s refresh."""

    def test_a_poll_leaves_the_list_while_text_in_it_is_selected(self):
        r = run3("""give([own("home desktop", [row("a")])]); await load(); const was = rowEls()[0] || null, l = lines()[0];
          getSelection = () => ({ isCollapsed: false, anchorNode: l });
          give([own("home desktop", [row("a", { name: "renamed" }), row("b")])]); await poll(); await settle();
          const held = [names(), was !== null && rowEls()[0] === was];
          getSelection = () => ({ isCollapsed: true }); await poll(); await settle(); return [held, names()]""")
        self.assertEqual(r, [[["session a"], True], ["renamed", "session b"]])

    def test_a_selection_outside_the_list_does_not_hold_it(self):
        r = run3("""give([own("home desktop", [row("a")])]); await load();
          getSelection = () => ({ isCollapsed: false, anchorNode: box("banner") });
          give([own("home desktop", [row("b")])]); await poll(); await settle(); return names()""")
        self.assertEqual(r, ["session b"])

    def test_folds_the_search_text_and_open_rows_survive_a_poll(self):
        r = run4("""give(three()); await load(); await click(lines()[0]); await click(foldButton(1)); type("session");
          await poll(); await settle(); return [box("q").value, isOpen(), folded()]""")
        self.assertEqual(r, ["session", [True, False, False, False], [False, True, False, False]])

    def test_keyboard_focus_stays_on_the_same_control(self):
        r = run4("""const art = { artifacts: [{ url: "https://claude.ai/x" }] };
          const both = () => [block("m2", "office laptop", [row("s1", art)]), block("m3", "work", [row("s1", art)])];
          give(both()); await load(); const out = [];
          for (const [name, find] of [["copy", () => buttons(cell(lines()[1], "copy"))[0]], ["heading", () => foldButton(1)],
              ["artifact", () => rowEls()[1] && [...rowEls()[1].walk()].find(e => e.tagName === "A")]]) {
            const was = find(); if (!was) { out.push(name + " missing"); continue; }
            was.focus(); await poll(); await settle(); out.push([find() !== was, document.activeElement === find()]); }
          return out""")
        self.assertEqual(r, [[True, True]] * 3)

    def test_focus_stays_on_a_pin_or_hide_button(self):
        r = run4("""give(three()); await load(); const out = [], part = (n, cls) => lines()[n]
              && [...lines()[n].walk()].find(e => e.classList.contains(cls));
          for (const [name, find] of [["pin", () => part(1, "pin")], ["hide", () => part(1, "hidebtn")],
              ["details", () => rowEls()[1] && buttons(rowEls()[1]).pop()]]) {
            const was = find(); if (!was) { out.push(name + " missing"); continue; }
            was.focus(); await poll(); await settle(); out.push([find() !== was, document.activeElement === find()]); }
          return out""")
        self.assertEqual(r, [[True, True]] * 3)

    def test_focus_follows_the_pin_of_a_row_that_moves(self):
        r = run4("""give([own("home desktop", [row("a"), row("b")])]); await load();
          const pin = n => [...lines()[n].walk()].find(e => e.classList.contains("pin")); if (!pin(1)) return "no pin";
          pin(1).focus(); await click(pin(1)); return [names(), document.activeElement === pin(0)]""")
        self.assertEqual(r, [["session b", "session a"], True])

    def test_pins_and_hidden_rows_survive_a_poll(self):
        r = run4("""give([own("home desktop", [row("a"), row("b"), row("c")])]); await load();
          const part = (n, cls) => lines()[n] && [...lines()[n].walk()].find(e => e.classList.contains(cls));
          await click(part(2, "pin")); await click(part(1, "hidebtn")); const before = names(); await poll(); await settle();
          return [before, names()]""")
        self.assertEqual(r, [["session c", "session b"]] * 2)

    def test_the_focus_is_given_back_without_scrolling(self):
        r = run4("""give(three()); await load(); const b = () => buttons(cell(lines()[1], "copy"))[0];
          b().focus(); const seen = [];
          FakeEl.prototype.focus = function (o) { seen.push(!!(o && o.preventScroll)); document.activeElement = this; };
          await poll(); await settle(); return seen""")
        self.assertEqual(r, [True])

    def test_focus_outside_the_list_is_left_where_it_is(self):
        r = run4("""give(three()); await load(); box("q").focus(); await poll(); await settle();
          return document.activeElement === box("q")""")
        self.assertTrue(r)


# ---------------------------------------------------------------- hide and pin, kept in this browser
HIDE = "\U0001f648 Hidden"
PIN = "\U0001f4cc Pinned"
# three parked rows on two machines; a button of a line by its class, the Hide button of the details, what is shown
PIN_JS = """const LIST = () => [own("home desktop", [row("a", { asks: true, cost: 2 }), row("b", { cost: 1 })]),
  block("m2", "office laptop", [row("c", { profile: "work", host: "wsl" })])];
const part = (n, cls) => lines()[n] && [...lines()[n].walk()].find(e => e.classList.contains(cls));
const hideBtn = n => part(n, "hidebtn"), pinBtn = n => part(n, "pin");
const detailBtn = n => rowEls()[n] && buttons(rowEls()[n]).filter(b => !b.classList.contains("cpb")).pop();
const stored = k => { try { return JSON.parse(localStorage.getItem(k) || "null"); } catch (e) { return "unreadable"; } };
const classes = () => rowEls().map(r => r.className);
const marks = cls => lines().map((l, n) => { const b = part(n, cls); return b
  ? [b.textContent, b.getAttribute("aria-label"), b.getAttribute("aria-pressed")] : null; });
const see = () => ({ names: names(), counts: chipTexts("counts"), envs: chipTexts("envs"), machines: chipTexts("machines"),
  profiles: chipTexts("profiles"), waits: chipTexts("waits"), pins: chipTexts("pins"), hids: chipTexts("hids"),
  parked: h2s()[1] });
const fire = (key, newValue) => { for (const f of winOn.storage || []) f({ key, newValue }); };
"""


def run6(body, setup=""):
    return run2(OPEN_JS + HEADING_JS + PIN_JS + body, setup=setup)


def seeded(**lists):
    """Setup JS that stores the lists as a reload would find them; "all_pins" is the key "all-pins"."""
    return "".join("localStorage.setItem(%s, %s);" % (json.dumps(k.replace("_", "-")), json.dumps(json.dumps(v)))
                   for k, v in lists.items())


@unittest.skipUnless(NODE, "node not installed")
class HideRows(unittest.TestCase):
    """D-02, D-05: a hidden row leaves the list, the counts, the totals and Expand all until "Hidden" is ticked."""

    def test_hide_takes_the_row_out_of_the_list_and_the_counts(self):
        r = run6("""give(LIST()); await load(); const before = see(); const e = await click(hideBtn(0));
          const after = see(), toast = toastText(), opened = isOpen(); await expand();
          return { before, after, e: [!!e.missing, e.stopped], toast, opened, all: [label(), isOpen()] }""")
        self.assertEqual(r["after"], {
            "names": ["session b", "session c"], "parked": "Parked (2) \u00b7 $1.00",
            "counts": counted(2, 0, 2, 0, 0), "envs": ["All2", "Windows1", "WSL1"],
            "machines": ["All2", "home desktop1", "office laptop1"], "profiles": ["All2", "personal1", "work1"],
            "waits": ["❓ Asks you0"], "pins": [PIN + "0"], "hids": [HIDE + "1"]})
        self.assertEqual(r["before"]["names"], ["session a", "session b", "session c"])
        self.assertEqual((r["before"]["parked"], r["before"]["hids"]), ("Parked (3) \u00b7 $3.00", [HIDE + "0"]))
        self.assertEqual(r["e"], [False, True])
        self.assertIn("session a", r["toast"])
        self.assertEqual(r["opened"], [False, False])
        self.assertEqual(r["all"], ["Collapse all", [True, True]])

    def test_hidden_ticked_shows_it_greyed_and_unhide_brings_it_back(self):
        r = run6("""give(LIST()); await load(); await click(hideBtn(0)); const no = tick("hids", "\U0001F648 Hidden");
          const shown = [names(), classes(), marks("hidebtn")]; await click(hideBtn(0));
          const back = [names(), classes(), stored("all-hidden")]; tick("hids", "\U0001F648 Hidden");
          return [no || null, shown, back, names()]""")
        every = ["session a", "session b", "session c"]
        # ticked, only the hidden row is listed (#62); unhidden there, it leaves that list
        self.assertEqual(r, [None, [["session a"], ["row parked hid"], [["\U0001f441", "Unhide", None]]],
                             [[], [], []], every])

    def test_hidden_ticked_leaves_the_views_own_counts(self):
        r = run6("""give(LIST()); await load(); await click(hideBtn(0)); const before = see();
          tick("hids", "\U0001F648 Hidden"); return [before, see()]""")
        before, only = r
        self.assertEqual(only["names"], ["session a"])
        self.assertEqual((only["pins"], only["waits"], only["hids"]), (before["pins"], before["waits"], before["hids"]))
        self.assertEqual(only["counts"], counted(1, 0, 1, 0, 0))

    def test_hide_and_unhide_in_the_details(self):
        r = run6("""give(LIST()); await load(); const text = () => detailBtn(1) && detailBtn(1).textContent, out = [text()];
          await click(detailBtn(1)); out.push(names()); tick("hids", "\U0001F648 Hidden"); out.push(detailBtn(0).textContent);
          await click(detailBtn(0)); tick("hids", "\U0001F648 Hidden"); out.push(names()); return out""")
        self.assertEqual(r, ["\U0001f648 Hide", ["session a", "session c"], "\U0001f441 Unhide",
                             ["session a", "session b", "session c"]])

    def test_unhide_all_asks_first(self):
        r = run6("""const asked = []; give(LIST()); await load(); const b = box("unhideall"), at = [b.hidden];
          await click(hideBtn(0)); await click(hideBtn(0)); tick("hids", "\U0001F648 Hidden"); at.push(b.hidden);
          confirm = q => { asked.push(q); return false; }; await click(b);
          const kept = [names().length, (stored("all-hidden") || []).length, ticked("hids")];
          confirm = q => { asked.push(q); return true; }; await click(b);
          return [at, asked, kept, names().length, stored("all-hidden"), ticked("hids"), b.hidden]""")
        ask = "Show all 2 hidden rows again?"
        self.assertEqual(r, [[True, False], [ask, ask], [2, 2, ["\U0001f648 Hidden"]], 3, [], [], True])

    def test_the_choice_survives_a_reload(self):
        kept = run6("give(LIST()); await load(); await click(hideBtn(0)); return localStorage.entries()")
        self.assertEqual(kept, [["all-hidden", '["id:|session:a"]']])
        r = run6("give(LIST()); await load(); return [names(), chipTexts('hids'), ticked('hids')]",
                 setup=seeded(all_hidden=json.loads(kept[0][1])))
        self.assertEqual(r, [["session b", "session c"], [HIDE + "1"], []])

    def test_a_hide_made_before_clear_counts_on_the_new_id(self):
        r = run6("""give([own("home desktop", [row("new", { prev: ["old"] }), row("other", { kind: "legacy", prev: ["gone"] }),
            row("z")])]); await load(); const before = names(); tick("hids", "\U0001F648 Hidden");
          await click(hideBtn(0)); return [before, stored("all-hidden")]""",
                 setup=seeded(all_hidden=["id:|session:old", "id:|session:gone"]))
        self.assertEqual(r, [["session other", "session z"], ["id:|session:gone"]])

    def test_the_same_session_id_on_two_machines(self):
        r = run6("""give([block("m2", "office laptop", [row("s1")]), block("m3", "work", [row("s1")])]); await load();
          await click(hideBtn(1)); return [lines().map(l => l.dataset.k), stored("all-hidden")]""")
        self.assertEqual(r, [["id:m2|session:s1"], ["id:m3|session:s1"]])

    def test_a_machine_without_a_text_id_is_not_stored(self):
        r = run6("""give([block(5, "office laptop", [row("a"), row("b")])]); await load(); await click(hideBtn(0));
          const one = names(); await poll(); await settle(); return [one, names(), stored("all-hidden")]""")
        self.assertEqual(r, [["session b"], ["session b"], []])


@unittest.skipUnless(NODE, "node not installed")
class PinRows(unittest.TestCase):
    """D-02, D-05: pinned rows come first in their group; "Pinned" ticked leaves only them."""
    TWO = """const TWO = () => [own("home desktop", [row("a"), row("b")]),
      block("m2", "office laptop", [row("c"), row("r", { group: "running", state: "running" })])];
      const at = id => names().indexOf("session " + id);"""

    def test_a_pin_puts_the_row_first_in_its_group(self):
        r = run6(self.TWO + """give(TWO()); await load(); const out = [names().map(n => n.slice(-1)).join("")], no = [];
          const press_pin = async id => { const e = await click(pinBtn(at(id))); no.push(!!e.missing, !e.stopped);
            out.push(names().map(n => n.slice(-1)).join("")); };
          await press_pin("c"); const one = [classes(), marks("pin"), toastText()];
          await press_pin("b"); await press_pin("b"); const off = toastText(); await press_pin("c");
          return [no.filter(Boolean).length, out, one, off]""")
        self.assertEqual(r[:2], [0, ["rabc", "rcab", "rbca", "rcab", "rabc"]])
        rows, marked, toast = r[2]
        self.assertEqual(rows, ["row running", "row parked pinned", "row parked", "row parked"])
        pin, unpin = ["\U0001f4cc", "Pin", "false"], ["\U0001f4cc", "Unpin", "true"]
        self.assertEqual(marked, [pin, unpin, pin, pin])
        self.assertEqual((toast, r[3]), ("Pinned session c", "Unpinned session b"))

    def test_pinned_ticked_shows_only_pinned_rows_and_unpin_all_asks_first(self):
        r = run6("""const asked = []; give(LIST()); await load(); const b = box("unpinall"), at = [b.hidden];
          await click(pinBtn(2)); const no = tick("pins", "\U0001F4CC Pinned"); at.push(b.hidden);
          const only = [names(), chipTexts("pins"), h2s()[1]];
          confirm = q => { asked.push(q); return false; }; await click(b); const kept = [names(), (stored("all-pins") || []).length];
          confirm = q => { asked.push(q); return true; }; await click(b);
          return [no || null, at, only, asked, kept, names(), stored("all-pins"), ticked("pins"), b.hidden]""")
        ask = "Unpin all 1 pinned rows?"
        self.assertEqual(r, [None, [True, False], [["session c"], [PIN + "1"], "Parked (1 of 3)"], [ask, ask],
                             [["session c"], 1], ["session a", "session b", "session c"], [], [], True])

    def test_the_pinned_count_follows_the_ticks(self):
        r = run6(self.TWO + """give(TWO()); await load(); await click(pinBtn(at("a"))); await click(pinBtn(at("r")));
          const out = [chipTexts("pins")];
          for (const [box_, label_] of [["counts", "Parked"], ["counts", "All"], ["machines", "office laptop"],
              ["machines", "All"]]) { tick(box_, label_); out.push(chipTexts("pins")); }
          await click(hideBtn(at("a"))); out.push(chipTexts("pins")); return out""")
        self.assertEqual(r, [[PIN + "2"], [PIN + "1"], [PIN + "2"], [PIN + "1"], [PIN + "2"], [PIN + "1"]])

    def test_pins_survive_a_reload(self):
        kept = run6("give(LIST()); await load(); await click(pinBtn(2)); return localStorage.entries()")
        self.assertEqual(kept, [["all-pins", '["id:m2|session:c"]']])
        r = run6("give(LIST()); await load(); return [names(), chipTexts('pins'), ticked('pins')]",
                 setup=seeded(all_pins=json.loads(kept[0][1])))
        self.assertEqual(r, [["session c", "session a", "session b"], [PIN + "1"], []])

    def test_a_pin_made_before_clear_counts_on_the_new_id(self):
        r = run6("""give([own("home desktop", [row("z"), row("new", { prev: ["older", "old"] })])]); await load();
          const before = [names(), classes()]; await click(pinBtn(0)); return [before, names(), stored("all-pins")]""",
                 setup=seeded(all_pins=["id:|session:old"]))
        self.assertEqual(r, [[["session new", "session z"], ["row parked pinned", "row parked"]],
                             ["session z", "session new"], []])

    def test_the_same_session_id_on_two_machines(self):
        r = run6("""give([block("m2", "office laptop", [row("s1")]), block("m3", "work", [row("s1")])]); await load();
          await click(pinBtn(1)); return [lines().map(l => l.dataset.k), classes(), stored("all-pins")]""")
        self.assertEqual(r, [["id:m3|session:s1", "id:m2|session:s1"], ["row parked pinned", "row parked"],
                             ["id:m3|session:s1"]])


@unittest.skipUnless(NODE, "node not installed")
class StorageKeys(unittest.TestCase):
    """D-05: hide, pin and fold write only all-hidden, all-pins and all-shut; bad or blocked storage is survived."""
    SPY = """var wrote = []; for (const s of [localStorage, sessionStorage]) { const set = s.setItem, remove = s.removeItem;
      s.setItem = (k, v) => { wrote.push(k); set(k, v); }; s.removeItem = k => { wrote.push(k); remove(k); }; }"""
    MAIN = {"hidden": ["id:|session:a"], "pins": ["id:|session:b"], "shut": ["parked"]}

    def test_only_the_all_keys_are_written_and_the_main_pages_lists_are_left_alone(self):
        r = run6("""give(LIST()); await load(); const first = [names(), folded(), classes()]; wrote.length = 0;
          await click(pinBtn(1)); await click(hideBtn(0)); await click(detailBtn(1)); await click(foldButton(1));
          await expand(); await expand(); await click(box("unpinall")); await click(box("unhideall"));
          return [first, wrote, ["hidden", "pins", "shut"].map(stored)]""", setup=seeded(**self.MAIN) + self.SPY)
        self.assertEqual(r[0], [["session a", "session b", "session c"], [False] * 4, ["row parked"] * 3])
        self.assertEqual(sorted(set(r[1])), ["all-hidden", "all-pins", "all-shut"])
        self.assertEqual(r[2], list(self.MAIN.values()))

    def test_nothing_is_written_without_a_click_on_such_a_control(self):
        r = run6("""give(LIST()); await load(); await poll(); type("a"); type(""); tick("machines", "office laptop");
          await click(lines()[0]); tick("pins", "\U0001F4CC Pinned"); tick("hids", "\U0001F648 Hidden");
          return [chipTexts("pins").length, wrote]""", setup=self.SPY)
        self.assertEqual(r, [1, []])

    def test_broken_stored_values_leave_the_list_complete(self):
        for value in ("not json", '{"a":1}', "[1,2,null]", '"id:|session:a"', "null"):
            with self.subTest(stored=value):
                setup = "".join("localStorage.setItem(%s, %s);" % (json.dumps(k), json.dumps(value))
                                for k in ("all-hidden", "all-pins", "all-shut"))
                r = run6("""give(LIST()); await load(); const first = [names(), folded(), classes()];
                  await click(pinBtn(2)); return [first, names(), stored("all-pins")]""", setup=setup)
                self.assertEqual(r, [[["session a", "session b", "session c"], [False] * 4, ["row parked"] * 3],
                                     ["session c", "session a", "session b"], ["id:m2|session:c"]])

    def test_storage_that_throws_leaves_the_page_working(self):
        r = run6("""give(LIST()); await load(); const first = names(); await click(pinBtn(2)); await click(hideBtn(1));
          await click(foldButton(1)); await poll(); await settle(); return [first, names(), folded()]""",
                 setup='localStorage.getItem = localStorage.setItem = localStorage.removeItem = '
                       '() => { throw new Error("blocked"); };')
        self.assertEqual(r, [["session a", "session b", "session c"], ["session c", "session b"],
                             [False, True, False, False]])

    def test_the_newest_300_entries_are_stored(self):
        r = run6("""give(LIST()); await load(); await click(pinBtn(0)); const p = stored("all-pins");
          return [p.length, p[0], p[299]]""", setup=seeded(all_pins=["id:x|session:%d" % n for n in range(300)]))
        self.assertEqual(r, [300, "id:x|session:1", "id:|session:a"])

    def test_a_change_in_another_tab_is_followed(self):
        r = run6("""give(LIST()); await load(); const out = [], see_ = () => out.push(names().map(n => n.slice(-1)).join(""));
          fire("all-hidden", '["id:|session:a"]'); see_(); fire("all-pins", '["id:m2|session:c"]'); see_();
          fire("all-hidden", null); see_(); fire("pins", '["id:|session:b"]'); fire("hidden", '["id:|session:b"]'); see_();
          fire("all-pins", "not json"); see_(); return out""")
        self.assertEqual(r, ["bc", "cb", "cab", "cab", "abc"])


# ---------------------------------------------------------------- CSS: cascade and width budget per window width
# Helpers copied from tests/test_page_profiles.py; css_rules also returns what it could not read (`unread`).
CELLS = ("caret", "dot", "namec", "mach", "sig", "dir", "when", "cmt", "pend", "cost", "art", "copy")   # as in the DOM
GUTTER = 17          # Chrome's scrollbar gutter (html{scrollbar-gutter:stable})
SIMPLE = re.compile(r"^(\.line>)?((?:\.[\w-]+)+)$")
MIN_WIDTH = re.compile(r"@media\s*\(\s*min-width\s*:\s*(\d+)px\s*\)")
LAYOUT = ("display", "grid-template-columns")
ELLIPSIS = {"min-width": ("0", "0px"), "overflow": ("hidden",), "text-overflow": ("ellipsis",), "white-space": ("nowrap",)}


def css_rules(css):
    """(rules, unread). rules = [(selector list, {prop: value}, min width or None, order)] of plain rules and of
    @media (min-width:<n>px) blocks. unread = what the budget cannot judge: any other width query, a nested @media,
    an @ block that is neither @media nor @keyframes, and a layout rule for a row or cell in a non-width @media."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out, unread, n = [], [], [0]

    def decls(body):
        d = {}
        for part in body.split(";"):
            if ":" in part:
                k, v = part.split(":", 1)
                d[k.strip().lower()] = v.strip()
        return d

    def walk(text, cond, media):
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
            m = MIN_WIDTH.fullmatch(head)
            if head.startswith("@keyframes"):
                pass
            elif head.startswith("@"):
                if media or not head.startswith("@media") or ("width" in head and not m):
                    unread.append(head)
                else:
                    walk(inner, int(m.group(1)) if m else None, "width" if m else "other")
            else:
                sels, d = [s.strip() for s in head.split(",")], decls(inner)
                if media != "other":
                    n[0] += 1
                    out.append((sels, d, cond, n[0]))
                elif set(LAYOUT) & set(d) and any(names_row(s) for s in sels):
                    unread.append(head)
            i = k
    walk(css, None, None)
    return out, unread


def names_row(selector):
    """True when a class token of the selector is the row or one of its cells."""
    return bool({"line", *CELLS} & set(re.findall(r"\.([\w-]+)", selector)))


def active(rule, w):
    return rule[2] is None or rule[2] <= w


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
            key = (len(cls) + (1 if m.group(1) else 0), r[3])
            if best is None or key > best[0]:
                best = (key, r[1][prop])
    return best[1] if best else None


def px(v):
    if v.strip() == "0":
        return 0.0
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)px", v.strip())
    if not m:
        raise ValueError("not a px size: " + v)
    return float(m.group(1))


def sides(v):
    """Left and right of a `padding` or `margin` shorthand."""
    p = v.split()
    return px(p[3] if len(p) == 4 else p[1] if len(p) > 1 else p[0]), px(p[1] if len(p) > 1 else p[0])


def tracks(template):
    """Track minimums of a grid-template-columns value: px, the first argument of minmax(), 0 for fr and auto."""
    out, depth, cur = [], 0, ""
    for ch in template.strip() + " ":
        depth += {"(": 1, ")": -1}.get(ch, 0)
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
        mins.append(0.0 if t.endswith("fr") or t == "auto" else px(t))
    return mins


def rule_for(rules, selector):
    """Merged declarations of the plain (non-media) rules whose selector list holds `selector`."""
    d = {}
    for r in rules:
        if r[2] is None and selector in r[0]:
            d.update(r[1])
    return d


def value_at(rules, selector, prop, w):
    """`prop` from the last rule, active at window width `w`, whose selector list holds exactly `selector`."""
    found = None
    for r in rules:
        if active(r, w) and selector in r[0] and prop in r[1]:
            found = r[1][prop]
    return found


def widths(rules):
    """500, 1700 and both sides of every breakpoint between them."""
    out = {500, 1700}
    for b in {r[2] for r in rules if r[2] is not None}:
        out |= {w for w in (b - 1, b) if 500 <= w <= 1700}
    return sorted(out)


class CssCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        page = page_text()
        cls.rules, cls.unread = css_rules(page[page.index("<style>") + 7:page.index("</style>")])


class WidthBudget(CssCase):
    """Pure Python (no node): the row fits its window from 500 to 1700 px and every cell is cut, not pushed out (D-40)."""

    def budget(self, w, extra=()):
        rules, line = self.rules, ("line",) + extra
        mins = tracks(cascade(rules, line, "grid-template-columns", w))
        cells = [c for c in CELLS if cascade(rules, (c,), "display", w) != "none"]
        self.assertEqual(len(mins), len(cells), "at %d px: %d tracks for the cells %s" % (w, len(mins), cells))
        gap = px(cascade(rules, line, "column-gap", w) or cascade(rules, line, "gap", w).split()[-1])
        margin = rule_for(rules, "body").get("margin")
        need = (sum(mins) + gap * (len(mins) - 1) + sum(sides(cascade(rules, line, "padding", w)))
                + 2 * px(rule_for(rules, ".list")["border"].split()[0]) + sum(sides(rule_for(rules, "main")["padding"]))
                + (16 if margin is None else sum(sides(margin))) + GUTTER)
        if value_at(rules, "#shell", "display", w) == "flex":     # the sidebar is beside the list, not above it
            need += px(value_at(rules, "#side", "width", w))
        return cells, need

    def test_every_width_fits(self):
        ws = widths(self.rules)
        self.assertGreaterEqual(len(ws), 4, "no breakpoint found")
        self.assertLessEqual({1235, 1236}, set(ws), "no breakpoint for the sidebar")
        for w in ws:
            for extra in ((), ("colhead",), ("stale",)):
                with self.subTest(width=w, row=extra):
                    cells, need = self.budget(w, extra)
                    self.assertLessEqual(need, w, "at %d px the cells %s need %d px" % (w, cells, need))

    def test_a_phone_width_row_fits_and_keeps_the_copy_button_on_the_first_line(self):
        """Below 500 px one line of five cells cut the copy button off at the list's right edge: the row takes two."""
        rules = self.rules
        for w in (360, 420, 475, 499):
            for extra in ((), ("colhead",)):
                with self.subTest(width=w, row=extra):
                    line = ("line",) + extra
                    mins = tracks(cascade(rules, line, "grid-template-columns", w))
                    gap = px(cascade(rules, line, "column-gap", w) or cascade(rules, line, "gap", w).split()[-1])
                    need = (sum(mins) + gap * (len(mins) - 1) + sum(sides(cascade(rules, line, "padding", w)))
                            + 2 * px(rule_for(rules, ".list")["border"].split()[0])
                            + sum(sides(rule_for(rules, "main")["padding"])) + GUTTER)
                    self.assertLessEqual(need, w)
                    self.assertEqual(cascade(rules, ("copy",), "grid-row", w), "1")
        for c in ("namec", "mach", "sig", "when", "copy"):      # from 500 px the row is one line again
            for prop in ("grid-row", "grid-column"):
                with self.subTest(cell=c, prop=prop):
                    self.assertIn(cascade(rules, (c,), prop, 500), (None, "auto"))

    def test_the_state_wraps_and_is_never_cut(self):
        """The longest state, "❓ asks you · no exit (crash/reboot)", is wider than its column at every width."""
        for w in widths(self.rules):
            with self.subTest(width=w):
                self.assertEqual(cascade(self.rules, ("sig",), "white-space", w), "normal")
                self.assertEqual(cascade(self.rules, ("sig",), "overflow-wrap", w), "anywhere")
                self.assertIsNone(cascade(self.rules, ("sig",), "text-overflow", w))
                # "(crash/reboot)", its longest piece without a space, needs about 80 px in Segoe UI 12 px
                cells = [c for c in CELLS if cascade(self.rules, (c,), "display", w) != "none"]
                mins = tracks(cascade(self.rules, ("line",), "grid-template-columns", w))
                self.assertGreaterEqual(mins[cells.index("sig")], 90)

    def test_last_active_fits_a_12_hour_time(self):
        """"Dec 15 06:48 AM" needs about 90 px in Segoe UI 12 px; below 900 px the column was 84 px and cut the AM/PM."""
        for w in widths(self.rules):
            with self.subTest(width=w):
                cells = [c for c in CELLS if cascade(self.rules, (c,), "display", w) != "none"]
                mins = tracks(cascade(self.rules, ("line",), "grid-template-columns", w))
                self.assertGreaterEqual(mins[cells.index("when")], 92)

    def test_every_visible_cell_ends_in_an_ellipsis(self):
        for w in widths(self.rules):
            for c in CELLS:
                if c not in ("sig", "caret", "dot", "namec") and cascade(self.rules, (c,), "display", w) != "none":
                    for prop, ok in ELLIPSIS.items():
                        with self.subTest(width=w, cell=c, prop=prop):
                            self.assertIn(cascade(self.rules, (c,), prop, w), ok)
            # the Session cell is a box that may shrink; the name inside it is what is cut
            with self.subTest(width=w, cell="namec"):
                self.assertEqual(cascade(self.rules, ("namec",), "display", w), "flex")
                self.assertIn(cascade(self.rules, ("namec",), "min-width", w), ("0", "0px"))
                for prop, ok in ELLIPSIS.items():
                    self.assertIn(cascade(self.rules, ("name",), prop, w), ok, prop)

    def test_the_kept_columns_show_at_every_width(self):
        for w in widths(self.rules):
            for c in ("namec", "mach", "sig", "when", "copy"):
                with self.subTest(width=w, cell=c):
                    self.assertNotEqual(cascade(self.rules, (c,), "display", w), "none")

    def test_each_width_tier_shows_its_columns(self):
        base, more = ("namec", "mach", "sig", "when", "copy"), ("caret", "dot")
        wide = more + ("dir", "cmt", "cost")
        for w, extra in ((500, ()), (619, ()), (620, more), (899, more), (900, wide), (1079, wide),
                         (1080, wide + ("pend", "art")), (1235, wide + ("pend", "art")), (1236, wide + ("art",)),
                         (1464, wide + ("art",)), (1465, wide + ("pend", "art")), (1700, wide + ("pend", "art"))):
            with self.subTest(width=w):
                self.assertEqual([c for c in CELLS if cascade(self.rules, (c,), "display", w) != "none"],
                                 [c for c in CELLS if c in base + extra])

    def test_button_and_chips_shrink_too(self):
        for w in widths(self.rules):
            get = lambda cls, prop: cascade(self.rules, (cls,), prop, w)
            with self.subTest(width=w):
                self.assertEqual(get("cpb", "max-width"), "100%")
                self.assertEqual([get("cpb", p) for p in ("overflow", "text-overflow", "white-space")],
                                 ["hidden", "ellipsis", "nowrap"])
                self.assertEqual(get("counts", "flex-wrap"), "wrap")
                self.assertEqual(get("chip", "max-width"), "100%")
                self.assertIn(get("chip", "min-width"), ("0", "0px"))
                for cls in ("mlabel", "lc"):
                    for prop, ok in ELLIPSIS.items():
                        self.assertIn(get(cls, prop), ok, cls + " " + prop)

    def test_the_parser_reads_tracks_right(self):
        with self.assertRaises(ValueError):
            tracks("16px 10em 1fr")
        self.assertEqual(tracks("60px minmax(80px,1.5fr) 1fr auto"), [60, 80, 0, 0])


class Markup(html.parser.HTMLParser):
    """The page's static elements: tag, attributes, the elements around each one and its text."""
    VOID = ("meta", "input", "br", "link")

    def __init__(self):
        super().__init__()
        self.stack, self.elements = [], []

    def handle_starttag(self, tag, attrs):
        e = {"tag": tag, "attrs": dict(attrs), "up": list(self.stack), "text": ""}
        self.elements.append(e)
        if tag not in self.VOID:
            self.stack.append(e)

    def handle_endtag(self, tag):
        while self.stack and self.stack.pop()["tag"] != tag:
            pass

    def handle_data(self, data):
        for e in self.stack:
            e["text"] += data


class TimeFormatStyle(CssCase):
    """D-23: the clock time of "Both" is a cut line of its own; the column name looks clickable (no node)."""

    def test_the_clock_line_is_a_cut_block(self):
        for w in widths(self.rules):
            with self.subTest(width=w):
                self.assertEqual(cascade(self.rules, ("abs",), "display", w), "block")
                for prop, ok in ELLIPSIS.items():
                    self.assertIn(cascade(self.rules, ("abs",), prop, w), ok, prop)

    def test_the_column_name_looks_clickable(self):
        self.assertEqual(value_at(self.rules, ".colhead>.when", "cursor", 500), "pointer")
        self.assertEqual(value_at(self.rules, ".colhead>.when:hover", "color", 500), "var(--accent)")


class SidebarLayout(CssCase):
    """D-01: the main page's shell, a sidebar beside the body from 1236 px and above it below that (no node)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        markup = Markup()
        markup.feed(page_text())
        cls.elements = markup.elements

    def by_id(self, i):
        found = [e for e in self.elements if e["attrs"].get("id") == i]
        self.assertEqual(len(found), 1, "id " + i)
        return found[0]

    def inside(self, e, i):
        return any(x["attrs"].get("id") == i for x in e["up"])

    def test_static_markup(self):
        ids = [e["attrs"]["id"] for e in self.elements if "id" in e["attrs"]]
        wanted = ["shell", "side", "waits", "counts", "envs", "machines", "profiles", "body", "done", "banner", "main",
                  "toast", "logo-win", "logo-wsl"]
        self.assertEqual([i for i in ids if i in wanted], wanted)
        for child, parent in (("side", "shell"), *((i, "side") for i in ("waits", "counts", "envs", "machines", "profiles")),
                              ("body", "shell"), ("done", "body"), ("banner", "body"), ("main", "body")):
            self.assertTrue(self.inside(self.by_id(child), parent), child + " in " + parent)
        self.assertFalse(self.inside(self.by_id("body"), "side"))
        self.assertFalse(self.inside(self.by_id("toast"), "shell"))
        side = self.by_id("side")
        self.assertEqual((side["tag"], side["attrs"].get("aria-label")), ("nav", "Filters"))
        self.assertEqual([(e["attrs"].get("id"), e["text"]) for e in self.elements if e["tag"] == "h1"],
                         [("heading", "All machines")])
        self.assertTrue(all(any(x["tag"] == "header" for x in e["up"]) for e in self.elements if e["tag"] == "h1"))

    def test_the_bulk_buttons_sit_under_the_views_boxes(self):
        ids = [e["attrs"]["id"] for e in self.elements if "id" in e["attrs"]]
        views = ["waits", "pins", "hids", "unpinall", "unhideall"]
        self.assertEqual([i for i in ids if i in views + ["counts"]], views + ["counts"])
        for i in ("unpinall", "unhideall"):
            e = self.by_id(i)
            self.assertEqual((e["tag"], e["attrs"].get("type"), e["attrs"].get("class"), "hidden" in e["attrs"]),
                             ("button", "button", "btn", True))
            self.assertIs(e["up"][-1], self.by_id("waits")["up"][-1])   # in the section, in none of the boxes

    def test_the_sidebar_sections(self):
        heads = [e["text"] for e in self.elements if e["tag"] == "h2" and self.inside(e, "side")]
        self.assertEqual(heads, ["Views", "State", "Where", "Machines", "Profiles"])
        self.assertEqual(value_at(self.rules, "#side .sec:has(>.counts:empty)", "display", 1236), "none")
        self.assertEqual(value_at(self.rules, ".chip.room", "visibility", 1236), "hidden")

    def test_the_header_controls(self):
        heads = [e for e in self.elements if e["tag"] == "header"]
        self.assertEqual(len(heads), 1)
        self.assertTrue(self.inside(heads[0], "body"))
        controls = [e for e in self.elements if e["tag"] in ("input", "select", "button", "a", "textarea")
                    and heads[0] in e["up"]]
        self.assertEqual([e["attrs"].get("id") for e in controls], ["expand", "q", "done", "theme", "settings"])
        expand = self.by_id("expand")
        self.assertEqual((expand["tag"], expand["attrs"].get("type"), expand["attrs"].get("class"), expand["text"]),
                         ("button", "button", "btn", "Expand all"))
        q = self.by_id("q")["attrs"]
        self.assertEqual([q.get(a) for a in ("type", "placeholder", "title")],
                         ["search", "Filter by name, folder or ID  ( / )", "Press / or Ctrl+E to jump here, Esc to clear"])
        theme = self.by_id("theme")
        self.assertEqual(theme["tag"], "select")
        self.assertEqual([(e["attrs"].get("value"), e["text"]) for e in self.elements if theme in e["up"]],
                         [("light", "Light"), ("system", "System"), ("dark", "Dark")])
        self.assertTrue(theme["up"][-1]["text"].strip().startswith("theme"))
        done = self.by_id("done")
        self.assertEqual((done["tag"], done["attrs"].get("type")), ("input", "checkbox"))
        self.assertNotIn("checked", done["attrs"])
        self.assertEqual(done["up"][-1]["text"].strip(), "done")

    def test_the_sidebar_is_beside_from_1236_px_and_above_below(self):
        at = lambda sel, prop, w: value_at(self.rules, sel, prop, w)
        self.assertEqual(at("#shell", "display", 1236), "flex")
        self.assertEqual([at("#side", p, 1236) for p in ("width", "position", "height", "overflow-y", "flex-direction")],
                         ["244px", "sticky", "100vh", "auto", "column"])
        self.assertEqual(at("#side", "border-right", 1236), "1px solid var(--line)")
        self.assertIn(at("#body", "min-width", 1236), ("0", "0px"))
        self.assertIn(at("#shell", "display", 1235), (None, "block"))
        self.assertIn(at("#side", "width", 1235), (None, "auto"))
        self.assertEqual([at("#side", p, 1235) for p in ("display", "flex-wrap")], ["flex", "wrap"])


class LogoMarkup(CssCase):
    """The drawings are static markup in the file (no HTML string), shown from 900 px (no node)."""

    def test_two_templates_each_with_one_drawing(self):
        markup = Markup()
        markup.feed(page_text())
        for i in ("logo-win", "logo-wsl"):
            with self.subTest(id=i):
                found = [e for e in markup.elements if e["attrs"].get("id") == i]
                self.assertEqual([e["tag"] for e in found], ["template"])
                inside = [e for e in markup.elements if e["up"] and e["up"][-1] is found[0]]
                self.assertEqual([e["tag"] for e in inside], ["svg"])
                self.assertNotIn("xmlns", inside[0]["attrs"])

    def test_shown_from_900_px_and_wsl_in_the_accent_colour(self):
        for w, display in ((500, "none"), (899, "none"), (900, "inline-flex"), (1700, "inline-flex")):
            with self.subTest(width=w):
                self.assertEqual(cascade(self.rules, ("logo",), "display", w), display)
                self.assertEqual(cascade(self.rules, ("mach", "wsl"), "color", w), "var(--accent)")
                self.assertEqual(cascade(self.rules, ("mach", "wsl"), "font-weight", w), "600")


class DetailsSlide(CssCase):
    """D-01: the details slide open and shut as on the main page (no node)."""

    def style(self):
        page = page_text()
        return page[page.index("<style>") + 7:page.index("</style>")]

    def at(self, selector, *props):
        return [value_at(self.rules, selector, p, 500) for p in props]

    def test_closed_details_have_no_height_and_cannot_be_focused(self):
        self.assertEqual(self.at(".detail", "display", "grid-template-rows", "opacity", "visibility"),
                         ["grid", "0fr", "0", "hidden"])
        self.assertEqual(self.at(".detin", "min-height", "overflow"), ["0", "hidden"])
        padding = self.at(".detin", "padding")[0].split()
        self.assertEqual((padding[0], padding[2]), ("0", "0"))

    def test_an_open_rows_details_are_shown_in_full(self):
        self.assertEqual(self.at(".row.open .detail", "grid-template-rows", "opacity", "visibility", "transition-delay"),
                         ["1fr", "1", "visible", "0s"])
        padding = self.at(".row.open .detin", "padding")[0].split()
        self.assertGreater(px(padding[0]) + px(padding[2]), 0)

    def test_height_fade_and_padding_are_transitions(self):
        self.assertEqual(self.at(".detail", "transition"),
                         ["grid-template-rows .22s var(--ease),opacity .18s,visibility 0s .22s"])
        self.assertEqual(self.at(".detin", "transition"), ["padding .22s var(--ease)"])
        self.assertIn("--ease", rule_for(self.rules, ":root"))
        self.assertNotIn("@keyframes", self.style())

    def test_no_motion_for_a_viewer_who_asks_for_reduced_motion(self):
        block = re.search(r"@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)\s*\{((?:[^{}]*\{[^{}]*\})*)\s*\}",
                          self.style())
        self.assertIsNotNone(block, "no reduced-motion query")
        off = {s.strip() for sels, body in re.findall(r"([^{}]+)\{([^{}]*)\}", block.group(1))
               if "transition:none" in body for s in sels.split(",")}
        self.assertLessEqual({".detail", ".detin"}, off)


class RowStyle(CssCase):
    """D-01: the caret, the dot's colours and the folded list, in the page's own CSS (no node)."""

    def style(self):
        page = page_text()
        return page[page.index("<style>") + 7:page.index("</style>")]

    def test_every_variable_used_is_defined(self):
        used = set(re.findall(r"var\((--[\w-]+)", self.style()))
        self.assertLessEqual({"--run", "--gone", "--park", "--warn"}, used)
        self.assertEqual(sorted(used - set(re.findall(r"(--[\w-]+)\s*:", self.style()))), [])

    def test_the_dot_takes_the_colour_of_the_rows_state(self):
        for selector, colour in ((".dot", "--gone"), (".running .dot", "--run"), (".parked .dot", "--park"),
                                 (".crashed .dot", "--warn")):
            with self.subTest(selector=selector):
                self.assertEqual(value_at(self.rules, selector, "background", 620), "var(%s)" % colour)

    def test_the_caret_is_a_drawn_chevron_that_turns_on_an_open_row(self):
        self.assertIn(value_at(self.rules, ".caret::before", "content", 620), ('""', "''"))
        self.assertIsNotNone(value_at(self.rules, ".caret::before", "border-width", 620))
        self.assertEqual(value_at(self.rules, ".row.open .caret", "transform", 620), "rotate(90deg)")
        self.assertIsNone(value_at(self.rules, ".caret::before", "display", 620))

    def test_the_heading_line_has_no_caret_and_no_dot(self):
        self.assertEqual(value_at(self.rules, ".colhead>.caret::before", "content", 620), "none")
        self.assertEqual(value_at(self.rules, ".colhead>.dot", "background", 620), "transparent")

    def test_the_comment_pill_stays_inside_its_narrow_cell(self):
        """The cell is 34 px from 900 px up; a wider pill would be replaced by an ellipsis, count and all."""
        got = [value_at(self.rules, ".pill", p, 900) for p in ("padding", "max-width", "overflow", "text-overflow")]
        self.assertEqual(got, ["1px 3px", "100%", "hidden", "ellipsis"])

    def test_pin_and_hide_show_on_hover_on_focus_or_when_pinned(self):
        for selector, value in (("button.pin", "0"), (".line:hover button.pin", ".45"),
                                (".line:hover button.pin:hover", ".9"), ("button.pin:focus-visible", "1"),
                                (".row.pinned button.pin", "1"), ("button.hidebtn", "0"),
                                (".line:hover button.hidebtn", ".7"), ("button.hidebtn:focus-visible", ".7"),
                                (".row.hid .line", ".55")):
            with self.subTest(selector=selector):
                self.assertEqual(value_at(self.rules, selector, "opacity", 500), value)

    def test_a_folded_group_hides_its_list(self):
        self.assertEqual(value_at(self.rules, "section.shut>.list", "display", 500), "none")


class MediaRules(CssCase):
    """No layout rule escapes the budget."""

    def test_only_integer_min_width_queries(self):
        self.assertEqual(self.unread, [])
        self.assertTrue(any(r[2] is None and ".line" in r[0] and "grid-template-columns" in r[1] for r in self.rules))

    def test_the_parser_reports_what_it_cannot_read(self):
        for q in ("@media (max-width:900px)", "@media (min-width:900.5px)", "@media (min-width:60em)",
                  "@media (width>=900px)", "@media (min-width:900px) and (max-width:1200px)", "@container (min-width:900px)"):
            with self.subTest(query=q):
                self.assertEqual(css_rules(q + "{.line{gap:1px}}"), ([], [q]))
        nested = "@media (prefers-color-scheme:dark){@media (min-width:900px){.line{gap:1px}}}"
        self.assertEqual(css_rules(nested), ([], ["@media (min-width:900px)"]))
        self.assertEqual(css_rules("@media (prefers-reduced-motion:reduce){.line{display:block}}"), ([], [".line"]))

    def test_frame_sizes_are_the_same_at_every_width(self):
        frame = re.compile(r"(padding|margin|border|width|max-width)(-|$)")
        for sels, decl, cond, _ in self.rules:
            for s in sels:
                if cond is not None and s in ("main", "#main", "body", "html", ".list"):
                    self.assertEqual([p for p in decl if frame.match(p)], [], "%s in a width query" % s)
        self.assertEqual(rule_for(self.rules, "main").get("max-width"), "1600px")   # as the main page's list
        self.assertEqual(rule_for(self.rules, "#main"), {})          # it would beat the `main` rule the budget reads

    def test_row_layout_rules_use_readable_selectors(self):
        seen = 0
        for sels, decl, _, _ in self.rules:
            self.assertFalse([v for v in decl.values() if "!important" in v], "%s: the cascade here has no !important" % sels)
            if set(LAYOUT) & set(decl):
                for s in sels:
                    if names_row(s):
                        seen += 1
                        self.assertRegex(s, SIMPLE, "a layout rule the budget cannot read")
        self.assertGreaterEqual(seen, 4)

    def test_hidden_attribute_hides_the_banner(self):
        for sels, decl, _, _ in self.rules:
            if any("#banner" in s and "[hidden]" not in s for s in sels):
                self.assertNotIn("display", decl)


class StaticGuards(unittest.TestCase):
    """The file is self-contained, read-only and holds no token (D-10, D-11, D-39)."""
    # the two placeholders are in pieces, so a search of the repo for them finds only the files that use them
    FORBIDDEN = ("__" + "TOKEN" + "__", "__" + "RUN" + "__", "X-Tracker-Token", "<form", "<link", "<iframe", "<img", "src=",
                 "url(", "@import", "http://", "https://", "innerHTML", "outerHTML", "insertAdjacentHTML",
                 "document.write", "POST", "XMLHttpRequest", "sendBeacon", "WebSocket", "EventSource", "serviceWorker",
                 "Notification", "setAppBadge", "Audio", "vibrate", "sessionStorage")

    def test_blocks(self):
        page = page_text()
        self.assertEqual(page.count("<style"), 1)
        self.assertGreaterEqual(page.count("<script>"), 1)
        self.assertEqual(page.count("<script"), page.count("<script>"))     # no script tag with attributes

    def test_nothing_forbidden(self):
        page = page_text()
        self.assertEqual([x for x in self.FORBIDDEN if x in page], [])

    def test_one_request_in_the_source(self):
        page = page_text()
        self.assertEqual(page.count("fetch("), 1)
        self.assertIn('fetch("/api/all",', page)


if __name__ == "__main__":
    unittest.main()
