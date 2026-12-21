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
const [pageFile, scenarioFile] = process.argv.slice(2);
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
  matches() { return false; } closest() { return null; }
  getBoundingClientRect() { return { top: 0, bottom: 0, left: 0, right: 0, width: 0, height: 0 }; }
  get offsetHeight() { return 0; } get offsetWidth() { return 0; }
  *walk() { for (const c of this.children) if (typeof c !== "string") { yield c; yield* c.walk(); } }
  _test(sel) { if (sel.startsWith(".")) return this.classList.contains(sel.slice(1));
    return this.tagName === sel.toUpperCase(); }
  querySelector(sel) { if (!/^\.?[\w-]+$/.test(sel)) return null; for (const e of this.walk()) if (e._test(sel)) return e; return null; }
  querySelectorAll() { return []; }
}
const ids = {}, execs = [];
const document = {
  querySelector(sel) { if (!/^#[\w-]+$/.test(sel)) return null; return ids[sel] || (ids[sel] = new FakeEl("div")); },
  querySelectorAll() { return []; }, createElement(t) { return new FakeEl(t); },
  documentElement: new FakeEl("html"), body: new FakeEl("body"), activeElement: null, title: "initial title", hidden: false,
  addEventListener() {}, execCommand(cmd) { execs.push(cmd); return true; },
};
const store = () => { const m = new Map(); return { getItem: k => m.has(k) ? m.get(k) : null,
  setItem: (k, v) => { m.set(k, String(v)); }, removeItem: k => { m.delete(k); }, entries: () => [...m] }; };
const calls = [], routes = {}, timers = [], cleared = [], intervals = [], replaced = [];
let timerId = 0;
const ctx = { document, localStorage: store(), sessionStorage: store(), navigator: {}, calls, routes, timers, cleared,
  intervals, replaced, execs, __ids: ids,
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
  innerWidth: 1500, scrollY: 0, scrollTo() {}, addEventListener() {}, console, Event: class {}, FakeEl };
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext("Date.now=()=>Date.UTC(2026,11,12,12,0,0);", ctx);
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
function cell(l, cls) { return kids(l).find(c => c.className.split(" ")[0] === cls); }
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
"""


def run_page(body, page=None):
    """Run the page script under node with the fake DOM, then `body` (async JS ending in `return <value>`); returns
    the value as Python data. `page` is the page's text (default: tracker_all.html as it is now)."""
    with tempfile.TemporaryDirectory() as d:
        h, p, s = (os.path.join(d, n) for n in ("harness.js", "page.html", "scenario.js"))
        with open(h, "w", encoding="utf-8") as f:
            f.write(HARNESS_JS)
        with open(p, "w", encoding="utf-8") as f:
            f.write(page if page is not None else page_text())
        with open(s, "w", encoding="utf-8") as f:
            f.write("(async()=>{\n" + PRELUDE_JS + "\n" + body + "\n})()")
        r = subprocess.run(["node", h, p, s], capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode != 0:
        raise AssertionError("node failed: " + r.stderr[-3000:])
    if not r.stdout:
        raise AssertionError("scenario produced no value (a promise that never settles?)")
    return json.loads(r.stdout)


# ---------------------------------------------------------------- Task 1: /api/all to rows, end to end
@unittest.skipUnless(NODE, "node not installed")
class AllPageTracer(unittest.TestCase):
    """HUB-08: one row per row of every machine, and Copy resume as the only control on it (D-24, D-26, A3-03)."""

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

    def test_every_line_has_the_six_cells_in_order(self):
        cells = run_page("""give(three()); await load();
          return [...lines(), ...heads()].map(l => kids(l).map(c => c.className.split(" ")[0]))""")
        self.assertEqual(len(cells), 8)
        for c in cells:
            self.assertEqual(c, ["mach", "name", "sig", "dir", "when", "copy"])

    def test_state_and_last_active(self):
        r = run_page("""give([own("home desktop", [
            row("a", { group: "running", state: "running", asks: true, start: iso(7*60), end: iso(8*60), marked: iso(9*60) }),
            row("b", { state: "parked", start: iso(17*60), end: iso(18*60), marked: iso(19*60) }),
            row("c", { group: "done", state: "done", start: iso(27*60), end: iso(28*60), marked: iso(29*60) }),
            row("d", { group: "notparked", state: "exited", start: iso(37*60), end: iso(38*60), marked: iso(39*60) }),
            row("e", { group: "notparked", state: "crash", start: iso(47*60), end: null, marked: iso(49*60) }),
            row("f", { group: "notparked", state: "crash", start: iso(57*60), end: null, marked: null })])]);
          await load(); const want = { a: 7, b: 19, c: 29, d: 38, e: 49, f: 57 }, out = {};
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
        labels, wrote, toast = run_page("""const wrote = []; navigator.clipboard = { writeText: async t => { wrote.push(t); } };
          give(three()); await load();
          const b = lines().map(l => buttons(cell(l, "copy")));
          const labels = b.map(x => x.map(y => y.textContent)); await b[1][0].onclick(); return [labels, wrote, toastText()]""")
        self.assertEqual(labels, [["Copy resume (home desktop)"], ["Copy resume (office laptop)"],
                                  ["Copy resume (work)"], ["Copy resume (office laptop)"]])
        self.assertEqual(wrote, ["claude --resume s2"])
        self.assertIn("office laptop", toast)

    def test_copy_resume_is_the_only_control_on_a_row(self):
        ctl, none, handlers = run_page("""give([own("home desktop", [row("a"), row("b", { resume: null })]),
            block("m2", "office laptop", [row("c")])]); await load();
          const on = lines().flatMap(l => [l, ...l.walk()].filter(e => e.tagName !== "BUTTON" &&
            Object.keys(e).some(k => /^on/.test(k))));
          return [lines().map(l => controls(l).map(c => c.tagName + " " + c.textContent)),
            cell(lines()[1], "copy").textContent, on.length]""")
        self.assertEqual(ctl, [["BUTTON Copy resume (home desktop)"], [], ["BUTTON Copy resume (office laptop)"]])
        self.assertEqual(none, "")
        self.assertEqual(handlers, 0)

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
function chipEls() { return kids(box("machines")); }
function chipOf(label) { return chipEls().find(c => c.querySelector(".mlabel").textContent === label); }
function tick(label, on) { const i = chipOf(label).querySelector("input"); i.checked = on; i.onchange(); }
function ticks() { return Object.fromEntries(chipEls().map(c => [c.querySelector(".mlabel").textContent, !!c.querySelector("input").checked])); }
function poll() { return intervals[0].fn(); }
function banner() { const b = box("banner"); return [b.hidden, b.textContent]; }
"""
KEY_MESSAGE = ("Viewer key needed: open /all?key=<viewer key> "
               "(on the hub: python tracker.py hub-serve --viewer-key)")


def run2(body):
    return run_page(CHIPS_JS + body)


@unittest.skipUnless(NODE, "node not installed")
class MachinesFilter(unittest.TestCase):
    """One tick-box chip per machine, all ticked at start (D-24)."""
    LIST = """const A = () => own("home desktop", [row("a1"), row("a2", { group: "running", state: "running" })]),
      B = () => block("m2", "office laptop", [row("b1")]), C = () => block("m3", "work", []),
      P = () => block("m4", "personal", [row("p1")]);"""

    def test_one_chip_per_machine_also_without_rows(self):
        r = run2(self.LIST + """give([A(), B(), C()]); await load(); return chipEls().map(c => { const i = c.querySelector("input");
          return [c.tagName, c.classList.contains("chip"), i.type, !!i.checked, c.querySelector(".mlabel").tagName,
            c.querySelector(".mlabel").textContent, c.querySelector("b").textContent]; })""")
        self.assertEqual(r, [["LABEL", True, "checkbox", True, "SPAN", "home desktop", "2"],
                             ["LABEL", True, "checkbox", True, "SPAN", "office laptop", "1"],
                             ["LABEL", True, "checkbox", True, "SPAN", "work", "0"]])

    def test_untick_hides_that_machines_rows(self):
        off, on = run2(self.LIST + """give([A(), B(), C()]); await load(); tick("office laptop", false);
          const off = [names(), h2s(), ticks()]; tick("office laptop", true); return [off, [names(), h2s(), ticks()]]""")
        self.assertEqual(off[0], ["session a2", "session a1"])
        self.assertEqual(off[1][:2], ["Running (1)", "Parked (1 of 2)"])
        self.assertEqual(off[2], {"home desktop": True, "office laptop": False, "work": True})
        self.assertEqual(on[0], ["session a2", "session a1", "session b1"])
        self.assertEqual(on[1][:2], ["Running (1)", "Parked (2)"])
        self.assertTrue(all(on[2].values()))

    def test_a_section_with_only_hidden_rows_says_so(self):
        r = run2(self.LIST + """give([B()]); await load(); tick("office laptop", false); return [h2s(), texts("main", "empty")]""")
        self.assertEqual(r[0][1], "Parked (0 of 1)")
        self.assertEqual(r[1], ["None.", "No match for the filter.", "None.", "None."])

    def test_the_choice_survives_polls(self):
        r = run2(self.LIST + """const out = [], see = async l => { give(l); await load(); out.push([names(), ticks()]); };
          give([A(), B()]); await load(); tick("office laptop", false);
          await see([A(), B()]); await see([A(), B(), P()]); await see([A()]); await see([A(), B()]); return out""")
        a = ["session a2", "session a1"]
        self.assertEqual(r[0], [a, {"home desktop": True, "office laptop": False}])
        self.assertEqual(r[1], [a + ["session p1"], {"home desktop": True, "office laptop": False, "personal": True}])
        self.assertEqual(r[2], [a, {"home desktop": True}])
        self.assertEqual(r[3], [a + ["session b1"], {"home desktop": True, "office laptop": True}])   # forgotten

    def test_own_empty_id_is_an_ordinary_key(self):
        r = run2(self.LIST + """give([A(), B()]); await load(); tick("home desktop", false); return [names(), ticks()]""")
        self.assertEqual(r, [["session b1"], {"home desktop": False, "office laptop": True}])


@unittest.skipUnless(NODE, "node not installed")
class StaleMachines(unittest.TestCase):
    def test_stale_machine_is_greyed_with_its_last_contact(self):
        r = run2("""const at = iso(900); give([own("home desktop", [row("a")]),
            block("m2", "office laptop", [row("b"), row("c", { group: "done", state: "done" })], { stale: true, last_contact: at }),
            block("m3", "work", [], { stale: true, last_contact: at }), block("m4", "personal", [row("d")], { stale: true, last_contact: null })]);
          await load(); return { want: "last contact " + clock(at), mins: mins(at),
            chips: chipEls().map(c => [c.classList.contains("stale"), (c.querySelector(".lc") || { textContent: null }).textContent]),
            rows: Object.fromEntries(lines().map(l => [cell(l, "name").textContent, l.classList.contains("stale")])) }""")
        self.assertIn(r["mins"], r["want"])
        self.assertEqual(r["chips"], [[False, None], [True, r["want"]], [True, r["want"]], [True, "last contact unknown"]])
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
        self.assertEqual(r, [["home desktop: tracker-machine.json missing or unreadable"], ["None."] * 4, 1])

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
    STATE = """const state = () => [kids(box("main")).map(e => e.textContent), lines().length, chipEls().length, box("banner").hidden];"""

    def test_first_answer_401(self):
        r = run2(self.STATE + """route("/api/all", async () => answer(401, { error: "viewer key needed" })); await load(); return state()""")
        self.assertEqual(r, [[KEY_MESSAGE], 0, 0, True])

    def test_key_replaced_while_the_page_is_open(self):
        shown, refused, back = run2(self.STATE + """give(three()); await load(); const shown = state();
          route("/api/all", async () => answer(401)); await poll(); await settle(); const refused = state();
          give(three()); await poll(); await settle(); return [shown.slice(1), refused, state().slice(1)]""")
        self.assertEqual(shown, [4, 3, True])
        self.assertEqual(refused, [[KEY_MESSAGE], 0, 0, True])
        self.assertEqual(back, [4, 3, True])

    def test_failure_after_a_401_keeps_the_key_message(self):
        r = run2(self.STATE + """give(three()); await load(); route("/api/all", async () => answer(401)); await load();
          route("/api/all", async () => answer(500)); await load(); return [state(), banner()]""")
        self.assertEqual(r, [[[KEY_MESSAGE], 0, 0, False], [False, "Hub not reachable"]])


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
                r = run2(setup + """give(three()); await load(); await buttons(lines()[1])[0].onclick();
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
          return lines().map(l => [cell(l, "mach").textContent, ...buttons(l).map(b => b.textContent)])""")
        self.assertEqual(r, [["office laptop · personal", "Copy resume (office laptop)"],
                             ["work · personal", "Copy resume (work)"]])


# ---------------------------------------------------------------- Task 3: untrusted text, bad shapes, no other request
@unittest.skipUnless(NODE, "node not installed")
class ControlCharacters(unittest.TestCase):
    """A resume text with a line break runs when it is pasted into many terminals: such a text cannot be copied."""

    def test_no_button_but_a_visible_reason(self):
        bad = [chr(c) for c in [*range(0x20), *range(0x7f, 0xa0), 0x2028, 0x2029]]
        fine = ["claude --resume a", "cd \"C:\\\\x y\"; claude --resume a", "Überprüfung 試験 ☕ \u200b\U0001f600"]
        texts = ["claude --resume a" + c + "calc" for c in bad] + ["\r\ncalc", "calc\n"] + fine
        rows = run2("""give([block("m2", "office laptop", %s.map((resume, n) => row("r" + n, { resume })))]); await load();
          return lines().map(l => [cell(l, "name").textContent, cell(l, "copy").textContent, buttons(l).length,
            [...cell(l, "copy").walk()].map(e => e.title).join()])""" % json.dumps(texts))
        self.assertEqual(len(rows), len(texts))   # every row is shown
        for text, (name, shown, n, title) in zip(texts, rows):
            with self.subTest(resume=ascii(text)):
                if text in fine:
                    self.assertEqual((shown, n), ("Copy resume (office laptop)", 1))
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
          const l = lines()[0], c = k => [cell(l, k).textContent, cell(l, k).title], b = buttons(l)[0];
          const wrote = []; navigator.clipboard = { writeText: async t => { wrote.push(t); } }; await b.onclick();
          return { chip: [chipEls()[0].querySelector(".mlabel").textContent, chipEls()[0].querySelector(".mlabel").title],
            mach: c("mach"), name: c("name"), dir: c("dir"), btn: [b.textContent, b.title], problem: texts("main", "problem"), wrote,
            toast: toastText(), html: [...htmls(box("main")), ...htmls(box("machines")), ...htmls(box("toast"))],
            tags: [...new Set([...box("main").walk(), ...box("machines").walk()].map(e => e.tagName))].sort() }"""
                 % json.dumps([label, name, profile, folder, resume]))
        self.assertEqual(r["chip"], [label, label])
        self.assertEqual(r["mach"], [label + " · " + profile] * 2)
        self.assertEqual(r["name"], [name, name])
        self.assertEqual(r["dir"], [folder, folder])
        self.assertEqual(r["btn"], ["Copy resume (" + label + ")",
                                    "Copy the resume command to run on " + label + ": " + resume])
        self.assertEqual(r["problem"], [label + ": " + name])
        self.assertEqual(r["wrote"], [resume])
        self.assertIn(label, r["toast"])
        self.assertEqual(r["html"], [])
        self.assertEqual(r["tags"], ["B", "BUTTON", "DIV", "H2", "INPUT", "LABEL", "SECTION", "SPAN"])


@unittest.skipUnless(NODE, "node not installed")
class Robustness(unittest.TestCase):
    """T-03-05-6: bad blocks and rows never stop the good ones from showing."""

    def test_bad_shapes(self):
        r = run2("""const num = { name: 5, profile: 5, cwd: 5, resume: 5, state: 5, start: 5, end: 5, marked: 5 };
          give([null, 5, "x", [], {}, block("m1", "home desktop", null), block("m2", "office laptop", [null, 3, "s", [],
            row("legacy", { group: "legacy" }), row("num", num), row("a1", { asks: "true" }), row("a2", { asks: 1 }),
            row("art", { artifacts: [null, {}, { url: 5 }] }), row("time", { marked: "not a time" }), row("good", { asks: true })]),
            { id: {}, label: 5, rows: 5, stale: true, last_contact: 5, problem: 5 }]);
          await load(); return { chips: chipEls().map(c => c.textContent), problems: texts("main", "problem"),
            rows: lines().map(l => [cell(l, "name").textContent, cell(l, "mach").textContent, cell(l, "sig").textContent,
              cell(l, "dir").textContent, cell(l, "when").textContent !== "", buttons(l).length]), h2: h2s() }""")
        self.assertEqual(r["chips"], ["(unnamed machine)0", "home desktop0", "office laptop7",
                                      "(unnamed machine)0last contact unknown"])
        self.assertEqual(r["problems"], [])
        m, d = "office laptop · personal", "C:\\demo\\proj"
        self.assertEqual(r["rows"], [
            ["(no name)", "office laptop", "no exit (crash/reboot)", "", False, 0],
            ["session a1", m, "parked", d, True, 1], ["session a2", m, "parked", d, True, 1],
            ["session art", m, "parked", d, True, 1], ["session time", m, "parked", d, False, 1],
            ["session good", m, "❓ asks you · parked", d, True, 1]])
        self.assertEqual(r["h2"][1], "Parked (6)")

    def test_missing_generated_time(self):
        r = run2("""route("/api/all", async () => answer(200, { generated: 5, machines: three() })); await load();
          const foot = texts("main", "foot"); route("/api/all", async () => answer(500)); await load();
          return [foot, banner(), names().length, Intl.DateTimeFormat().resolvedOptions().timeZone]""")
        zone = r[3]
        self.assertEqual(r[:3], [["times in " + (zone or "this browser's zone") + " · refreshes every 30 s"],
                                 [False, "Hub not reachable"], 4])


@unittest.skipUnless(NODE, "node not installed")
class NoOtherRequest(unittest.TestCase):
    """T-03-05-2: nothing on the page asks the server for anything but GET /api/all, and nothing signals 'asks you'."""

    def test_every_click_tick_and_error(self):
        calls, title, toasts = run2("""give(three()); await load(); await poll(); tick("office laptop", false); tick("office laptop", true);
          let n = 0; const all = async () => { for (const b of buttons(box("main"))) { await b.onclick(); n++; } };
          await all(); navigator.clipboard = { writeText: async () => {} }; await all();
          route("/api/all", async () => answer(401)); await poll(); route("/api/all", async () => { throw new TypeError("x"); }); await poll();
          give(three()); await poll(); for (const t of timers) t.fn(); await settle(); return [calls, document.title, n]""")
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
          tick("office laptop", false); await load(); const now = document.activeElement;
          return [now !== was, now === chipOf("office laptop").querySelector("input")]""")
        self.assertEqual(r, [True, True])


# ---------------------------------------------------------------- CSS: cascade and width budget per window width
# Helpers copied from tests/test_page_profiles.py; css_rules also returns what it could not read (`unread`).
CELLS = ("mach", "name", "sig", "dir", "when", "copy")   # AllPageTracer checks this against the DOM order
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
        return cells, need

    def test_every_width_fits(self):
        ws = widths(self.rules)
        self.assertGreaterEqual(len(ws), 4, "no breakpoint found")
        for w in ws:
            for extra in ((), ("colhead",), ("stale",)):
                with self.subTest(width=w, row=extra):
                    cells, need = self.budget(w, extra)
                    self.assertLessEqual(need, w, "at %d px the cells %s need %d px" % (w, cells, need))

    def test_the_state_wraps_and_is_never_cut(self):
        """The longest state, "❓ asks you · no exit (crash/reboot)", is wider than its column at every width."""
        for w in widths(self.rules):
            with self.subTest(width=w):
                self.assertEqual(cascade(self.rules, ("sig",), "white-space", w), "normal")
                self.assertEqual(cascade(self.rules, ("sig",), "overflow-wrap", w), "anywhere")
                self.assertIsNone(cascade(self.rules, ("sig",), "text-overflow", w))
                # "(crash/reboot)", its longest piece without a space, needs about 80 px in Segoe UI 12 px
                self.assertGreaterEqual(tracks(cascade(self.rules, ("line",), "grid-template-columns", w))[2], 90)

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
                if c != "sig" and cascade(self.rules, (c,), "display", w) != "none":
                    for prop, ok in ELLIPSIS.items():
                        with self.subTest(width=w, cell=c, prop=prop):
                            self.assertIn(cascade(self.rules, (c,), prop, w), ok)

    def test_button_and_chips_shrink_too(self):
        for w in widths(self.rules):
            get = lambda cls, prop: cascade(self.rules, (cls,), prop, w)
            with self.subTest(width=w):
                self.assertEqual(get("cpb", "max-width"), "100%")
                self.assertEqual([get("cpb", p) for p in ("overflow", "text-overflow", "white-space")],
                                 ["hidden", "ellipsis", "nowrap"])
                self.assertEqual(get("chips", "flex-wrap"), "wrap")
                self.assertEqual(get("chip", "max-width"), "100%")
                self.assertIn(get("chip", "min-width"), ("0", "0px"))
                for cls in ("mlabel", "lc"):
                    for prop, ok in ELLIPSIS.items():
                        self.assertIn(get(cls, prop), ok, cls + " " + prop)

    def test_the_parser_reads_tracks_right(self):
        with self.assertRaises(ValueError):
            tracks("16px 10em 1fr")
        self.assertEqual(tracks("60px minmax(80px,1.5fr) 1fr auto"), [60, 80, 0, 0])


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
        self.assertNotIn("max-width", rule_for(self.rules, "main"))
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
                 "Notification", "setAppBadge", "Audio", "vibrate", "setItem", "sessionStorage")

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
