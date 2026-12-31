"""Time zones on the merged read-only page /all, tracker_all.html (v2 phase 5, plan 05-02: TZ-02).

Times on /all are in the viewing browser's zone; the footer names that zone and the hub's Region; a row whose machine
shows a different clock also shows the sender's time `<hh:mm> <City>`.

- the node tests run the page's main script in a `vm` context with the fake DOM of tests/test_page_all.py, each with
  its own `TZ` passed to node through `env=` (never this machine's zone by accident); they are skipped without node;
- AllZoneWidth reads the page's CSS in pure Python (it runs without node, also on WSL).

The file reads only tracker_all.html, writes only into a TemporaryDirectory, imports no tracker module, starts no
server and opens no socket, so it never touches ~/.claude. Labels are made up: home desktop, office laptop, work.
Run: python -m unittest discover -s tests -p "test_page_all_tz.py"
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


# HARNESS_JS, PRELUDE_JS and CHIPS_JS: copied from tests/test_page_all.py with no change.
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

# Fixed instants, the expected-value helpers (each formats with an explicit zone and never calls the page's own
# helpers) and DOM readers. All of it is added after PRELUDE_JS and CHIPS_JS in every scenario.
ZONE_JS = r"""
const AT = "2026-12-19T14:05:00Z", AT59 = "2026-12-19T14:05:59Z", MID = "2026-12-19T16:30:00Z",
  DST0 = "2026-03-29T00:30:00Z", DST1 = "2026-03-29T01:30:00Z", KIRI = "2026-12-12T20:00:00Z", SUMMER = "2026-07-01T12:00:00Z";
function zclock(t, z) { const d = new Date(t); return d.toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: z })
  + " " + d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", timeZone: z }); }
function zhm(t, z) { return new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", timeZone: z }); }
function zfull(t, z) { return new Date(t).toLocaleString(undefined, { timeZone: z }); }
function zoff(t, z) { const p = new Intl.DateTimeFormat("en-US", { timeZone: z, timeZoneName: "shortOffset" })
    .formatToParts(new Date(t)).find(x => x.type === "timeZoneName");
  let v = (p ? p.value : "").replace(/^GMT/, "UTC"); if (v === "UTC") v = "UTC+0"; return v; }
function num(t, z) { const o = {}; for (const p of new Intl.DateTimeFormat("en-US", { timeZone: z, day: "numeric", hour: "numeric",
    minute: "numeric", hourCycle: "h23" }).formatToParts(new Date(t))) o[p.type] = Number(p.value);
  return { day: o.day, hour: o.hour, minute: o.minute }; }
function foot() { const f = texts("main", "foot"); return f.length ? f[0] : null; }
function whenOf(l) { return l ? cell(l, "when") || null : null; }
function senderOf(l) { const w = whenOf(l); const s = w && kids(w).find(c => c.classList.contains("sender")); return s ? s.textContent : null; }
function whenKids(l) { const w = whenOf(l); return w ? w.children.map(c => typeof c === "string" ? c : c.className) : null; }
function whenText(l) { const w = whenOf(l); return w ? w.textContent : null; }
function whenTitle(l) { const w = whenOf(l); return w ? w.title : null; }
function updated(z) { return "Updated " + new Date(T1).toLocaleTimeString(undefined, { timeZone: z }); }
"""


def run_page(body, tz, page=None):
    """Run the page script under node with the fake DOM, then `body` (async JS ending in `return <value>`); returns
    the value as Python data. Changes from tests/test_page_all.py: the scenario is PRELUDE_JS + CHIPS_JS + ZONE_JS +
    body, and `tz` (required) is passed to node as the TZ environment variable through `env=` (the shell form
    `TZ=... node` is not used: Git Bash ignores a zone name with a slash)."""
    with tempfile.TemporaryDirectory() as d:
        h, p, s = (os.path.join(d, n) for n in ("harness.js", "page.html", "scenario.js"))
        with open(h, "w", encoding="utf-8") as f:
            f.write(HARNESS_JS)
        with open(p, "w", encoding="utf-8") as f:
            f.write(page if page is not None else page_text())
        with open(s, "w", encoding="utf-8") as f:
            f.write("(async()=>{\n" + PRELUDE_JS + CHIPS_JS + ZONE_JS + "\n" + body + "\n})()")
        r = subprocess.run(["node", h, p, s], capture_output=True, text=True, encoding="utf-8", timeout=60,
                           env=dict(os.environ, TZ=tz))
    if r.returncode != 0:
        raise AssertionError("node failed: " + r.stderr[-3000:])
    if not r.stdout:
        raise AssertionError("scenario produced no value (a promise that never settles?)")
    return json.loads(r.stdout)


# the hub's own block (Singapore) and one machine in London with a row at AT
SLICE = """give([own("home desktop", [], { timezone: "Asia/Singapore" }),
  block("m2", "office laptop", [row("s1", { marked: AT })], { timezone: "Europe/London" })]);
  useClockTime(); await load();"""


@unittest.skipUnless(NODE, "node not installed")
class AllZoneSlice(unittest.TestCase):
    """TZ-02 tracer: the footer names both zones and a row from another clock shows the sender's time (D-10, D-11, D-14)."""

    def test_footer_names_both_zones_and_the_row_shows_the_sender_time(self):
        ny = "America/New_York"
        r = run_page(SLICE + """
          const l = lines()[0];
          return { foot: foot(), updated: updated("America/New_York"), cell: whenText(l), sender: senderOf(l), kids: whenKids(l),
            title: whenTitle(l), zclock: zclock(AT, "America/New_York"), hmL: zhm(AT, "Europe/London"),
            fullNY: zfull(AT, "America/New_York"), fullL: zfull(AT, "Europe/London"), off: zoff(AT, "Europe/London"),
            numNY: num(AT, "America/New_York"), numL: num(AT, "Europe/London") }""", ny)
        self.assertEqual(r["foot"], r["updated"] + " · times in your browser's zone (America/New_York) · hub's Region: Asia/Singapore · refreshes every 30 s")
        self.assertEqual(r["cell"], r["zclock"] + " · " + r["hmL"] + " London")
        self.assertEqual(r["sender"], " · " + r["hmL"] + " London")
        self.assertEqual(r["kids"], [r["zclock"], "sender"])
        self.assertEqual(r["title"], r["fullNY"] + "\n" + "London: " + r["fullL"] + " (Europe/London, UTC+0)")
        self.assertEqual(r["off"], "UTC+0")
        self.assertEqual(r["numNY"], {"day": 19, "hour": 9, "minute": 5})
        self.assertEqual(r["numL"], {"day": 19, "hour": 14, "minute": 5})

    def test_the_shown_zone_follows_the_browser(self):
        body = SLICE + """
          const l = lines()[0], z = Intl.DateTimeFormat().resolvedOptions().timeZone;
          return { zone: z, foot: foot(), cell: whenText(l), sender: senderOf(l), zclock: zclock(AT, z), num: num(AT, z) }"""
        sg, ny = run_page(body, "Asia/Singapore"), run_page(body, "America/New_York")
        self.assertEqual((sg["zone"], ny["zone"]), ("Asia/Singapore", "America/New_York"))
        self.assertIn(" · times in your browser's zone (Asia/Singapore) · hub's Region: Asia/Singapore · ", sg["foot"])
        self.assertIn(" · times in your browser's zone (America/New_York) · hub's Region: Asia/Singapore · ", ny["foot"])
        self.assertNotEqual(sg["foot"], ny["foot"])
        self.assertTrue(sg["cell"].startswith(sg["zclock"]), sg["cell"])
        self.assertTrue(ny["cell"].startswith(ny["zclock"]), ny["cell"])
        self.assertIsNotNone(sg["sender"])
        self.assertEqual(sg["sender"], ny["sender"])
        self.assertEqual((sg["num"]["hour"], sg["num"]["minute"]), (22, 5))
        self.assertEqual((ny["num"]["hour"], ny["num"]["minute"]), (9, 5))


# ---------------------------------------------------------------- Task 2: when the sender's time shows, and the edges
@unittest.skipUnless(NODE, "node not installed")
class AllSenderTime(unittest.TestCase):
    """D-13, D-14, D-15: the sender's time shows only when the machine's clock reads differently; bad zones give one time."""
    ROWS = """const rowsOf = () => lines().map(l => [cell(l, "name").textContent, whenText(l), senderOf(l), whenTitle(l)]);
    useClockTime();"""

    def test_same_clock_is_one_time(self):
        r = run_page(self.ROWS + """
          give([own("home desktop", [row("a1", { marked: AT })], { timezone: "Asia/Singapore" }),
            block("m2", "office laptop", [row("a2", { marked: AT })], { timezone: "Asia/Kuala_Lumpur" }),
            block("m3", "work", [row("a3", { marked: AT })], { timezone: "UTC" }),
            block("m4", "spare laptop", [row("a4", { marked: AT })], { timezone: "" })]); await load();
          return { rows: rowsOf(), zclock: zclock(AT, "Asia/Kuala_Lumpur"), zfull: zfull(AT, "Asia/Kuala_Lumpur"),
            hmU: zhm(AT, "UTC"), fullU: zfull(AT, "UTC") }""", "Asia/Kuala_Lumpur")
        rows = r["rows"]
        self.assertEqual(len(rows), 4)
        for i in (0, 1, 3):
            with self.subTest(row=i):
                self.assertEqual(rows[i][1], r["zclock"])
                self.assertIsNone(rows[i][2])
                self.assertEqual(rows[i][3], r["zfull"])
        self.assertEqual(rows[2][1], r["zclock"] + " · " + r["hmU"] + " UTC")
        self.assertEqual(rows[2][3], r["zfull"] + "\n" + "UTC: " + r["fullU"] + " (UTC, UTC+0)")

    def test_offsets_and_another_date(self):
        # (a) three machines, each with its own offset, seen from London
        a = run_page(self.ROWS + """
          const zs = ["Asia/Kolkata", "Asia/Kathmandu", "America/New_York"];
          give(zs.map((z, i) => block("m" + i, "machine " + i, [row("r" + i, { marked: AT })], { timezone: z }))); await load();
          return { rows: rowsOf(), own: zfull(AT, "Europe/London"),
            want: zs.map(z => ({ full: zfull(AT, z), off: zoff(AT, z), minute: num(AT, z).minute })) }""", "Europe/London")
        for row_, want, zone, city, off, minute in zip(
                a["rows"], a["want"], ("Asia/Kolkata", "Asia/Kathmandu", "America/New_York"),
                ("Kolkata", "Kathmandu", "New York"), ("UTC+5:30", "UTC+5:45", "UTC-5"), (35, 50, 5)):
            with self.subTest(zone=zone):
                self.assertIsNotNone(row_[2])
                self.assertTrue(row_[3].endswith("(" + zone + ", " + off + ")"), row_[3])
                self.assertEqual(want["off"], off)
                self.assertEqual(row_[3], a["own"] + "\n" + city + ": " + want["full"] + " (" + zone + ", " + off + ")")
                self.assertEqual(want["minute"], minute)
        # (b) the same hh:mm on another date still counts as a different clock
        b = run_page(self.ROWS + """
          give([block("m1", "office laptop", [row("r1", { marked: KIRI })], { timezone: "Pacific/Honolulu" })]); await load();
          return { rows: rowsOf(), same: zhm(KIRI, "Pacific/Kiritimati") === zhm(KIRI, "Pacific/Honolulu"),
            hm: zhm(KIRI, "Pacific/Honolulu"), fullH: zfull(KIRI, "Pacific/Honolulu"), fullK: zfull(KIRI, "Pacific/Kiritimati"),
            dayK: num(KIRI, "Pacific/Kiritimati").day, dayH: num(KIRI, "Pacific/Honolulu").day }""", "Pacific/Kiritimati")
        self.assertTrue(b["same"])
        self.assertEqual((b["dayK"], b["dayH"]), (13, 12))
        self.assertEqual(b["rows"][0][2], " · " + b["hm"] + " Honolulu")
        self.assertEqual(b["rows"][0][3], b["fullK"] + "\n" + "Honolulu: " + b["fullH"] + " (Pacific/Honolulu, UTC-10)")
        # (c) the same city in July
        c = run_page(self.ROWS + """
          give([block("m1", "office laptop", [row("r1", { marked: SUMMER })], { timezone: "Europe/London" })]); await load();
          return rowsOf()""", "Asia/Singapore")
        self.assertIsNotNone(c[0][2])
        self.assertTrue(c[0][3].endswith("(Europe/London, UTC+1)"), c[0][3])

    def test_unusable_machine_zone_is_one_time(self):
        r = run_page(self.ROWS + """
          const zs = ["", "gone", null, 5, true, [], {}, "Mars/Base", "<b>x</b>", "Europe/London ", "A".repeat(300), "Europe/London"];
          give(zs.map((z, i) => { const b = block("m" + (i + 1), "machine " + (i + 1), [row("r" + (i + 1), { marked: AT })], { timezone: z });
            if (z === "gone") delete b.timezone; return b; }));
          let err = null; try { await load(); } catch (e) { err = String(e); }
          return { err, n: lines().length, rows: rowsOf(), zclock: zclock(AT, "America/New_York"), zfull: zfull(AT, "America/New_York"),
            hmL: zhm(AT, "Europe/London") }""", "America/New_York")
        self.assertIsNone(r["err"])
        self.assertEqual(r["n"], 12)
        for i, row_ in enumerate(r["rows"][:11]):
            with self.subTest(row=i + 1):
                self.assertEqual(row_[1], r["zclock"])
                self.assertIsNone(row_[2])
                self.assertEqual(row_[3], r["zfull"])
        self.assertEqual(r["rows"][11][1], r["zclock"] + " · " + r["hmL"] + " London")

    def test_city_names(self):
        zones = (("Asia/Kuala_Lumpur", "Kuala Lumpur"), ("America/Argentina/Buenos_Aires", "Buenos Aires"),
                 ("America/North_Dakota/New_Salem", "New Salem"), ("Europe/London", "London"), ("UTC", "UTC"))
        r = run_page(self.ROWS + """
          const zs = %s;
          give(zs.map((z, i) => block("m" + i, "machine " + i, [row("r" + i, { marked: AT })], { timezone: z }))); await load();
          return { rows: rowsOf(), hm: zs.map(z => zhm(AT, z)) }""" % json.dumps([z for z, _ in zones]), "America/New_York")
        for row_, hm, (zone, city) in zip(r["rows"], r["hm"], zones):
            with self.subTest(zone=zone):
                self.assertEqual(row_[2], " · " + hm + " " + city)

    def test_minute_precision(self):
        r = run_page(self.ROWS + """
          give([block("m1", "office laptop", [row("r1", { marked: AT59 })], { timezone: "Asia/Kuala_Lumpur" }),
            block("m2", "work", [row("r2", { marked: AT59 })], { timezone: "Europe/London" })]); await load();
          return { rows: rowsOf(), zclock: zclock(AT59, "Asia/Singapore"), hmL: zhm(AT59, "Europe/London"),
            minute: num(AT59, "Europe/London").minute }""", "Asia/Singapore")
        self.assertEqual(r["rows"][0][1], r["zclock"])
        self.assertIsNone(r["rows"][0][2])
        self.assertIsNotNone(r["rows"][1][2])
        self.assertEqual(r["minute"], 5)
        self.assertEqual(r["rows"][1][2], " · " + r["hmL"] + " London")

    def test_order_unchanged(self):
        r = run_page("""
          const shape = () => ({ names: names(), h2: h2s(), cells: lines().map(l => kids(l).map(c => c.className.split(" ")[0])),
            sender: lines().map(l => senderOf(l)), kids: lines().map(l => whenKids(l)), text: lines().map(l => whenText(l)) });
          give(three()); await load(); const plain = shape();
          const z = three(); z[0].timezone = "Asia/Singapore"; z[1].timezone = "Europe/London"; z[2].timezone = "UTC";
          give(z); await load(); return { plain, zoned: shape() }""", "America/New_York")
        plain, zoned = r["plain"], r["zoned"]
        self.assertEqual(plain["names"], zoned["names"])
        self.assertEqual(plain["h2"], zoned["h2"])
        self.assertEqual(len(zoned["names"]), 4)
        for shape in (plain, zoned):
            for cells in shape["cells"]:
                self.assertEqual(cells, ["caret", "dot", "namec", "mach", "sig", "dir", "when", "cmt", "pend", "cost",
                                         "art", "copy"])
        self.assertEqual(plain["sender"], [None] * 4)
        for sender, kids, text in zip(zoned["sender"], zoned["kids"], zoned["text"]):
            self.assertIsNotNone(sender)
            self.assertEqual(len(kids), 2)
            self.assertEqual(kids[0], text.split(" · ")[0])
            self.assertEqual(kids[1], "sender")


@unittest.skipUnless(NODE, "node not installed")
class AllViewerTimes(unittest.TestCase):
    """D-05 and D-10: every time is in the viewer's zone, across midnight and the London daylight-saving change."""

    def test_midnight_in_the_viewer_zone(self):
        body = """give([block("m2", "office laptop", [row("a1", { marked: MID })])]); useClockTime(); await load();
          const z = Intl.DateTimeFormat().resolvedOptions().timeZone;
          return { cell: whenText(lines()[0]), zclock: zclock(MID, z), num: num(MID, z), foot: foot() }"""
        for tz, want in (("Asia/Singapore", {"day": 20, "hour": 0, "minute": 30}), ("UTC", {"day": 19, "hour": 16, "minute": 30})):
            with self.subTest(tz=tz):
                r = run_page(body, tz)
                self.assertEqual(r["cell"], r["zclock"])
                self.assertEqual(r["num"], want)
                self.assertIn(" · times in your browser's zone (" + tz + ") · ", r["foot"])

    def test_daylight_saving_in_the_viewer_zone(self):
        r = run_page("""
          give([block("m2", "office laptop", [row("a1", { marked: DST0 }), row("a2", { marked: DST1 })]),
            block("m3", "work", [row("a3", { marked: DST0 }), row("a4", { marked: DST1 })], { timezone: "UTC" })]);
          useClockTime(); await load(); const ls = lines();
          return { cells: ls.map(l => whenText(l)), senders: ls.map(l => senderOf(l)), titles: ls.map(l => whenTitle(l)),
            zc0: zclock(DST0, "Europe/London"), zc1: zclock(DST1, "Europe/London"), n0: num(DST0, "Europe/London"),
            n1: num(DST1, "Europe/London"), hmU: zhm(DST1, "UTC"), nU: num(DST1, "UTC") }""", "Europe/London")
        self.assertEqual(r["cells"][0], r["zc0"])
        self.assertEqual(r["cells"][1], r["zc1"])
        self.assertEqual((r["n0"]["hour"], r["n0"]["minute"]), (0, 30))
        self.assertEqual((r["n1"]["hour"], r["n1"]["minute"]), (2, 30))
        self.assertEqual(r["cells"][2], r["zc0"])
        self.assertIsNone(r["senders"][2])
        self.assertEqual(r["cells"][3], r["zc1"] + " · " + r["hmU"] + " UTC")
        self.assertEqual(r["senders"][3], " · " + r["hmU"] + " UTC")
        self.assertEqual((r["nU"]["hour"], r["nU"]["minute"]), (1, 30))
        self.assertTrue(r["titles"][3].endswith("(UTC, UTC+0)"), r["titles"][3])

    def test_chip_and_banner_in_the_viewer_zone(self):
        r = run_page("""
          give([own("home desktop", []), block("m3", "work", [], { stale: true, last_contact: AT })]); await load();
          const lc = chipOf("work").querySelector(".lc").textContent;
          route("/api/all", async () => answer(500)); await load();
          return { lc, banner: banner()[1], zAt: zclock(AT, "America/New_York"), zT1: zclock(T1, "America/New_York") }""",
                     "America/New_York")
        self.assertEqual(r["lc"], "0 sessions as of " + r["zAt"] + " · changes since then unknown")
        self.assertEqual(r["banner"], "Hub not reachable - showing the list from " + r["zT1"])


# ---------------------------------------------------------------- the sender's time in the three Last active formats
@unittest.skipUnless(NODE, "node not installed")
class AllZoneTimeFormat(unittest.TestCase):
    """D-23: the sender's time follows the shown time in "2 h ago", "Clock time" and "Both", on its own line."""

    def test_the_senders_time_stays_in_all_three_formats(self):
        r = run_page("""
          const at = iso(7200);
          give([block("m2", "office laptop", [row("s1", { marked: at })], { timezone: "Europe/London" }),
            block("m3", "work", [row("s2", { marked: at })], { timezone: "America/New_York" })]); await load();
          const parts = () => lines().map(l => whenOf(l).children.map(c => typeof c === "string" ? c
            : c.className + ": " + c.textContent));
          const out = [parts()];
          for (let n = 0; n < 2; n++) { await click(cell(heads()[0], "when")); out.push(parts()); }
          return { out, zclock: zclock(at, "America/New_York"), hm: zhm(at, "Europe/London") }""", "America/New_York")
        clock, sender = r["zclock"], "sender:  · " + r["hm"] + " London"
        self.assertEqual(r["out"], [[["2 h ago", sender], ["2 h ago"]], [[clock, sender], [clock]],
                                    [["2 h ago", "abs: " + clock, sender], ["2 h ago", "abs: " + clock]]])


# ---------------------------------------------------------------- Task 3: the cut line, footer edges, nothing stored or sent
# CSS helpers: copied from tests/test_page_all.py with no change.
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



class AllZoneWidth(CssCase):
    """D-20, pure Python (no node): the sender's time is a block of its own, cut with an ellipsis; the footer wraps."""

    def test_sender_time_is_its_own_cut_line(self):
        ws = widths(self.rules)
        self.assertGreaterEqual(len(ws), 4, "no breakpoint found")
        for w in ws:
            with self.subTest(width=w):
                self.assertEqual(cascade(self.rules, ("sender",), "display", w), "block")
                for prop, ok in ELLIPSIS.items():
                    self.assertIn(cascade(self.rules, ("sender",), prop, w), ok, prop)

    def test_footer_wraps_long_notes(self):
        for w in widths(self.rules):
            with self.subTest(width=w):
                self.assertEqual(cascade(self.rules, ("foot",), "overflow-wrap", w), "anywhere")
                self.assertIn(cascade(self.rules, ("foot",), "white-space", w), (None, "normal"))


@unittest.skipUnless(NODE, "node not installed")
class AllZoneFooter(unittest.TestCase):
    """D-11, D-12, D-10: the Hub note, zone text as text, an unknown viewer zone, and nothing stored or sent."""

    def test_hub_note_needs_an_own_block_with_a_zone(self):
        r = run_page("""
          const mk = z => own("home desktop", [], { timezone: z });
          const noKey = () => { const o = own("home desktop", []); delete o.timezone; return o; };
          const cases = [[mk("")], [mk(null)], [mk(5)], [mk(["UTC"])], [noKey()],
            [block("m2", "office laptop", [], { timezone: "Europe/London" })],
            [block("m9", "work", [], { own: "true", timezone: "UTC" })],
            [mk("Asia/Tokyo"), Object.assign(own("spare laptop", []), { id: "x2", timezone: "UTC" })]];
          const outs = []; for (const c of cases) { give(c); await load(); outs.push(foot()); }
          return { outs, updated: updated("America/New_York") }""", "America/New_York")
        plain = r["updated"] + " · times in your browser's zone (America/New_York) · refreshes every 30 s"
        two = r["updated"] + " · times in your browser's zone (America/New_York) · hub's Region: Asia/Tokyo · refreshes every 30 s"
        self.assertEqual(r["outs"], [plain] * 7 + [two])

    def test_zone_text_is_text(self):
        r = run_page("""
          const tagsOf = () => [...new Set([...box("main").walk(), ...box("machines").walk()].map(e => e.tagName))].sort();
          const out = {};
          for (const [k, z] of [["markup", "<b>x</b>"], ["long", "A".repeat(300)]]) {
            give([own("home desktop", [], { timezone: z })]); await load();
            out[k] = { foot: foot(), htmls: htmls(box("main")), tags: tagsOf() }; }
          return out""", "Asia/Singapore")
        self.assertIn(" · hub's Region: <b>x</b> · ", r["markup"]["foot"])
        self.assertIn(" · hub's Region: " + "A" * 300 + " · ", r["long"]["foot"])
        allowed = {"B", "BUTTON", "DIV", "H2", "INPUT", "LABEL", "SECTION", "SPAN"}
        for k in ("markup", "long"):
            self.assertEqual(r[k]["htmls"], [])
            self.assertLessEqual(set(r[k]["tags"]), allowed)

    def test_unknown_viewer_zone(self):
        r = run_page("""
          const was = Intl.DateTimeFormat.prototype.resolvedOptions;
          Intl.DateTimeFormat.prototype.resolvedOptions = function () { return Object.assign({}, was.call(this), { timeZone: undefined }); };
          const list = three(); list[0].timezone = "UTC"; give(list);
          let err = null; try { await load(); } catch (e) { err = String(e); }
          return { err, foot: foot(), n: lines().length, senders: lines().map(l => senderOf(l)), updated: updated("Europe/London") }""",
                     "Europe/London")
        self.assertIsNone(r["err"])
        self.assertEqual(r["foot"], r["updated"] + " · times in your browser's zone · hub's Region: UTC · refreshes every 30 s")
        self.assertEqual(r["n"], 4)
        self.assertEqual(r["senders"], [None] * 4)

    def test_no_rows_still_names_the_zone(self):
        r = run_page("""
          give([own("home desktop", [], { timezone: "Asia/Singapore" })]); await load(); const one = foot();
          give([]); await load(); return { one, two: foot(), updated: updated("UTC") }""", "UTC")
        self.assertEqual(r["one"], r["updated"] + " · times in your browser's zone (UTC) · hub's Region: Asia/Singapore · refreshes every 30 s")
        self.assertEqual(r["two"], r["updated"] + " · times in your browser's zone (UTC) · refreshes every 30 s")

    def test_poll_order_and_recompute(self):
        r = run_page("""
          const a = deferred(), b = deferred(), q = [a, b]; route("/api/all", () => q.shift().promise);
          const one = load(), two = load();
          b.resolve(answer(200, allDoc([own("home desktop", [], { timezone: "Europe/London" })]))); await two;
          a.resolve(answer(200, allDoc([own("home desktop", [], { timezone: "Asia/Tokyo" })]))); await one; await settle();
          const first = foot(), before = gets().length;
          give([own("home desktop", [], { timezone: "UTC" })]); await poll(); await settle();
          return { first, second: foot(), added: gets().length - before }""", "America/New_York")
        self.assertIn("hub's Region: Europe/London", r["first"])
        self.assertNotIn("Asia/Tokyo", r["first"])
        self.assertIn("hub's Region: UTC", r["second"])
        self.assertEqual(r["added"], 1)

    def test_nothing_stored_and_only_get_requests(self):
        """Copy resume writes nothing; hide, pin, fold and their controls write only the three all- keys."""
        r = run_page("""
          const wrote = [];
          for (const s of [localStorage, sessionStorage]) { const set = s.setItem, remove = s.removeItem;
            s.setItem = (k, v) => { wrote.push(k); set(k, v); }; s.removeItem = k => { wrote.push(k); remove(k); }; }
          const list = three(); list[0].timezone = "Asia/Singapore"; list[1].timezone = "Europe/London"; list[2].timezone = "UTC";
          give(list); await load(); await poll(); tick("machines", "office laptop"); tick("machines", "office laptop");
          navigator.clipboard = { writeText: async () => {} };
          for (const b of buttons(box("main")).filter(b => b.classList.contains("cpb"))) await click(b);
          const copied = wrote.splice(0), missed = [];
          const hit = async (what, e) => { if ((await click(e)).missing) missed.push(what); };
          const part = cls => [...lines()[0].walk()].find(e => e.classList.contains(cls));
          await hit("pin", part("pin")); await hit("hide", part("hidebtn"));
          await hit("hide in the details", buttons(rowEls()[0]).pop());
          for (const h of [...box("main").walk()].filter(e => e.tagName === "H2")) await hit("fold", buttons(h)[0]);
          await hit("expand", box("expand"));
          for (const [b, l] of [["pins", "\U0001F4CC Pinned"], ["hids", "\U0001F648 Hidden"]])
            for (let n = 0; n < 2; n++) { const no = tick(b, l); if (no) missed.push(no); }
          await hit("unpin all", box("unpinall")); await hit("unhide all", box("unhideall"));
          return { copied, missed, wrote, stored: [...localStorage.entries(), ...sessionStorage.entries()].map(e => e[0]),
            calls }""", "Asia/Singapore")
        own = ["all-hidden", "all-pins", "all-shut"]
        self.assertEqual((r["copied"], r["missed"]), ([], []))
        self.assertEqual(sorted(set(r["wrote"])), own)
        self.assertEqual(sorted(r["stored"]), own)
        for url, opts in r["calls"]:
            self.assertEqual(url, "/api/all")
            self.assertEqual((opts or {}).get("method", "GET"), "GET")
            self.assertNotIn("body", opts or {})

if __name__ == "__main__":
    unittest.main()
