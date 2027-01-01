"""The shown time zone on the sessions page and Settings > Display > Region (v2 phase 5, plan 05-03: TZ-01, TZ-03).

Two kinds of checks:
- node tests run the page's main <script> in a `vm` context with a small fake DOM, per-URL fetch routes and recorded
  timers and intervals, each node run with its TZ set through the subprocess env (skipped without node);
- ZoneCss, RegionMarkup and RegionDocs read files in pure Python (they run without node, also on WSL).

The file reads only tracker_page.html, README.md and CHANGELOG.md and writes only into a TemporaryDirectory: it imports
no tracker module, starts no server and opens no socket (fetch is answered by the harness's per-URL routes), so it never
touches ~/.claude, port 47321 or 0.0.0.0. Names in fixtures are made up: office-laptop, hub.example, port 47999.
Run: python -m unittest discover -s tests -p "test_page_tz.py"
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PAGE = os.path.join(ROOT, "tracker_page.html")
README = os.path.join(ROOT, "README.md")
CHANGELOG = os.path.join(ROOT, "CHANGELOG.md")
NODE = shutil.which("node")


def page_text():
    with open(PAGE, encoding="utf-8") as f:
        return f.read()


# ------------------------------------------------------------ node harness: the page script with a fake DOM
# Copied from tests/test_page_setup.py with these changes: Date.now is pinned to 2026-12-20T00:00:00Z (so START is
# 7.5 h back and takes the Clock-time path, and the March instants are past 24 h); the port in setupOf is 47999;
# helpers for the shown zone are added at the end of the prelude; run_page takes the zone of the node run.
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
const calls = [], routes = {}, timers = [], cleared = [], intervals = [], reloads = [];
let timerId = 0;
const ctx = { document, localStorage: store(), sessionStorage: store(), navigator: {}, calls, routes, timers, cleared,
  intervals, reloads, __ids: ids,
  fetch: (url, opts) => { calls.push([url, opts || null]); const f = routes[String(url).split("?")[0]];
    return f ? f(opts) : new Promise(() => {}); },
  setTimeout: (fn, ms) => { const id = ++timerId; timers.push({ id, fn, ms }); return id; },
  clearTimeout: id => { cleared.push(id); },
  setInterval: (fn, ms) => { const id = ++timerId; intervals.push({ id, fn, ms }); return id; },
  clearInterval: id => { cleared.push(id); }, queueMicrotask, TextEncoder,
  confirm: () => true, CSS: { escape: s => s }, getSelection: () => ({ isCollapsed: true }), innerHeight: 800,
  innerWidth: 1500, scrollY: 0, scrollTo() {}, location: { reload() { reloads.push(1); } }, addEventListener() {},
  console, Event: class {}, FakeEl };
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext("Date.now=()=>Date.UTC(2026,11,20,0,0,0);", ctx);
vm.runInContext(main, ctx, { filename: "page.js" });
const out = vm.runInContext(fs.readFileSync(scenarioFile, "utf8"), ctx, { filename: "scenario.js" });
Promise.resolve(out).then(
  v => { process.stdout.write(JSON.stringify(v === undefined ? null : v)); },
  e => { process.stderr.write(String(e && e.stack || e)); process.exitCode = 1; });
"""

PRELUDE_JS = r"""
const T0 = "2026-12-12T10:00:00Z", T1 = "2026-12-12T11:00:00Z";
const writes = [];
for (const s of [localStorage, sessionStorage]) { const o = s.setItem; s.setItem = (k, v) => { writes.push(String(v)); return o(k, v); }; }
function snapOf(extra) { const d = Object.assign({ generated: T1, run: "__RUN__", wsl: false, areas: [], legacy: [],
  batch: [], bad_lines: 0, last_error: "", backup: {}, diff_warnings: [],
  groups: { running: [], parked: [], notparked: [], done: [] } }, extra || {});
  return d; }
function showSnap(d) { apply(d); render(); }
function box(id) { return document.querySelector("#" + id); }
function htmls(e) { const out = []; for (const x of [e, ...e.walk()]) if (x.html != null) out.push(x.html); return out; }
// the time `sec` seconds before the pinned page clock, in the server's utc_iso form (seconds, +00:00)
function ago_iso(sec) { return new Date(Date.now() - sec * 1000).toISOString().replace(/\.\d{3}Z$/, "+00:00"); }
function isoIn(sec) { return ago_iso(-sec); }
function answer(status, body) { return { status, ok: status >= 200 && status < 300,
  json: () => body === undefined ? Promise.reject(new SyntaxError("not JSON")) : Promise.resolve(body) }; }
function deferred() { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b; });
  return { promise, resolve, reject }; }
function route(path, fn) { routes[path] = fn; }
// run and remove every recorded timer with delay `ms`, in order; a cancelled one is removed without running
function fire(ms) { for (const t of timers.filter(t => t.ms === ms)) { timers.splice(timers.indexOf(t), 1);
  if (!cleared.includes(t.id)) t.fn(); } }
function toastText() { return box("toast").textContent; }
function posts(path) { return calls.filter(c => String(c[0]).split("?")[0] === path); }
const ev = { stopPropagation() {}, preventDefault() {} };
const settle = async () => { for (let i = 0; i < 50; i++) await Promise.resolve(); };
async function fireEvery(ms) { for (const t of intervals.filter(t => t.ms === ms)) { if (!cleared.includes(t.id)) await t.fn(); }
  await settle(); }
function setupOf(h, hubs, extra) { return Object.assign({ run: RUN, hub: Object.assign({ on: false, flag: false,
  restart: false, name: "office-laptop", port: 47999, address: "office-laptop",
  check: "Test-NetConnection office-laptop -Port 47999", firewall: null, machines: [], problem: "" }, h || {}),
  hubs: hubs || [], codes: [], first_run: false, choice: null }, extra || {}); }
function serveSetup(s) { route("/api/setup", () => Promise.resolve(answer(200, s))); }
function navBtns() { return [...box("setnav").walk()].filter(e => e.tagName === "BUTTON"); }
function navBtn(t) { return navBtns().find(b => b.textContent === t) || null; }
// "Settings": the ⚙ button, freshly opened. "Hub setup": Settings at its Hubs section.
function menuItem(text) {
  if (text === "Settings") return { onclick: () => { if (settingsOpen) box("settings").onclick(ev); box("settings").onclick(ev); } };
  if (text === "Hub setup") return { onclick: () => { if (!settingsOpen) box("settings").onclick(ev);
    if (setSec === "hubs") showHubSetup(); else navBtn("Hubs").onclick(ev); } };
  return navBtn(text); }
async function openScreen(s) { if (!data) showSnap(snapOf()); serveSetup(s); const m = menuItem("Hub setup");
  if (!m) return false; m.onclick(ev); await settle(); return true; }
function buttons(root) { const r = root || box("setup"); return [r, ...r.walk()].filter(e => e.tagName === "BUTTON"); }
function btn(text, root) { return buttons(root).find(b => b.textContent.trim() === text) || null; }
function names(root) { return buttons(root).map(b => b.textContent.trim()); }
function field(label, root) { const r = root || box("setup");
  return [r, ...r.walk()].find(e => (e.tagName === "INPUT" || e.tagName === "TEXTAREA") && e.attrs["aria-label"] === label) || null; }
function screen() { return box("setup").textContent; }
function bodies(path) { return posts(path).map(c => JSON.parse(c[1].body)); }
function gets() { return posts("/api/setup").length; }
function clockOf(iso) { return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); }

// --- added for the time-zone tests (plan 05-03). Every expected string is computed here, in the same node run, with an
// explicit timeZone; asserted hours, minutes and days are numbers read with formatToParts (hourCycle h23).
function zoneClock(iso, z) { const d = new Date(iso);
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: z }) + " " +
    d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", timeZone: z }); }
function ownClock(iso) { const d = new Date(iso);
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short" }) + " " +
    d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); }
function zoneHm(iso, z) { return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", timeZone: z }); }
function zoneFull(iso, z) { return new Date(iso).toLocaleString(undefined, { timeZone: z }); }
function zoneTime(iso, z) { return new Date(iso).toLocaleTimeString(undefined, { timeZone: z }); }
function parts(iso, z) { const o = {};
  for (const p of new Intl.DateTimeFormat("en-GB", { day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    timeZone: z }).formatToParts(new Date(iso))) if (p.type !== "literal") o[p.type] = Number(p.value);
  return { day: o.day, hour: o.hour, minute: o.minute }; }
function item(id, extra) { return Object.assign({ kind: "session", id, name: "session " + id,
  cwd: "C:\\demo\\proj", state: "exited", start: T0, end: T1, host: "" }, extra || {}); }
function foot() { const l = box("main").children.filter(c => typeof c !== "string" && c.className === "foot");
  return l.length ? l[l.length - 1] : null; }
function note() { const f = foot(), c = f && f.lastChild; return c && typeof c !== "string" && c.className === "zonenote" ? c : null; }
function noteText() { const n = note(); return n ? n.textContent : null; }
function footKids() { const f = foot(); return f ? f.children.map(c => typeof c === "string" ? c :
  { cls: c.className, id: c.id || null, text: c.textContent }) : null; }
function whenOf(id) { for (const e of box("main").walk()) if (e.dataset && e.dataset.k && e.dataset.k.endsWith(id))
  for (const c of e.walk()) if (c.className === "when") return c.textContent; return null; }
function hubLines() { return box("hubinfo").children.filter(c => typeof c !== "string")
  .map(e => ({ text: e.textContent, cls: e.className, title: e.title })); }
function rowOf(id) { for (const e of box("main").walk()) if (e.dataset && e.dataset.k && e.dataset.k.endsWith(id)) return e; return null; }
function kvOf(id, label) { const r = rowOf(id); if (!r) return null;
  for (const e of r.walk()) if (e.className === "k" && e.textContent === label) { const p = e.parent; return p.children[p.children.indexOf(e) + 1].textContent; }
  return null; }
function atTitle(id) { const r = rowOf(id); if (!r) return null; for (const e of r.walk()) if (e.className === "at") return e.title; return null; }
function smallText(boxId) { for (const e of box(boxId).walk()) if (e.className === "small") return e.textContent; return null; }
function running(id, start) { return { running: [item(id, { state: "running", start })], parked: [], notparked: [], done: [] }; }
"""


def run_page(body, tz, page=None):
    """Run the page script under node (its zone set to `tz`) with the fake DOM, then `body` (async JS ending in
    `return <value>`); returns the value as Python data. `page` is the page's text (default: tracker_page.html)."""
    with tempfile.TemporaryDirectory() as d:
        h, p, s = (os.path.join(d, n) for n in ("harness.js", "page.html", "scenario.js"))
        with open(h, "w", encoding="utf-8") as f:
            f.write(HARNESS_JS)
        with open(p, "w", encoding="utf-8") as f:
            f.write(page if page is not None else page_text())
        with open(s, "w", encoding="utf-8") as f:
            f.write("(async()=>{\n" + PRELUDE_JS + "\n" + body + "\n})()")
        r = subprocess.run(["node", h, p, s], capture_output=True, text=True, encoding="utf-8", timeout=60,
                           env=dict(os.environ, TZ=tz))
    if r.returncode != 0:
        raise AssertionError("node failed: " + r.stderr[-3000:])
    if not r.stdout:
        raise AssertionError("scenario produced no value (a promise that never settles?)")
    return json.loads(r.stdout)


def consts(**kw):
    """JS `const` lines for Python values, so scenarios use the exact texts written out in this file."""
    return "".join("const %s = %s;\n" % (k, json.dumps(v)) for k, v in kw.items())


START = "2026-12-19T16:30:00Z"      # 7.5 h before the pinned page clock (2026-12-20T00:00:00Z)
GENERATED = "2026-12-19T23:59:00Z"


# ---------------------------------------------------------------- the tracer: the Region drives the page's times (D-02, D-03, D-04)
@unittest.skipUnless(NODE, "node is not installed")
class ShownZone(unittest.TestCase):
    def test_region_moves_last_active_and_footer(self):
        """TZ-01 tracer: with node in New York and the Region Asia/Singapore, the Last active cell and the footer
        time are in Singapore, and the footer ends with the zone note."""
        r = run_page(consts(START=START, GENERATED=GENERATED) + r"""
route("/api/sessions", () => Promise.resolve(answer(200, snapOf({ timezone: "Asia/Singapore", generated: GENERATED,
  groups: running("r1", START) }))));
setTimeFmt("clock"); await load(); await settle();
return { cell: whenOf("r1"), sg: zoneClock(START, "Asia/Singapore"), own: ownClock(START), parts: parts(START, "Asia/Singapore"),
  kids: footKids(), gen: zoneTime(GENERATED, "Asia/Singapore") };
""", "America/New_York")
        self.assertEqual(r["cell"], "running, " + r["sg"])
        self.assertNotEqual(r["sg"], r["own"])
        self.assertEqual(r["parts"], {"day": 20, "hour": 0, "minute": 30})
        kids = r["kids"]
        self.assertIsNotNone(kids)
        self.assertEqual(kids[0], "Updated " + r["gen"])
        self.assertEqual(kids[1]["cls"], "nextin")
        self.assertEqual(kids[2]["id"], "livenote")
        self.assertEqual(len(kids), 4)
        self.assertEqual(kids[3]["cls"], "zonenote")
        self.assertEqual(kids[3]["text"], " · times in this machine's Region (Asia/Singapore)")

    def test_unusable_region_shows_utc_and_says_why(self):
        """D-03, D-04: an unknown, empty, missing or non-string Region shows UTC with a reason, never an exception."""
        r = run_page(consts(START=START, GENERATED=GENERATED) + r"""
const vals = ["Mars/Base", "America/Made_Up", "", { __missing: true }, null, 42, {}, [], "UTC", "Asia/Tokyo"];
const out = []; setTimeFmt("clock");
for (const v of vals) { const extra = { generated: GENERATED, groups: running("r1", START) };
  if (!(v && v.__missing === true)) extra.timezone = v;
  let threw = null; try { showSnap(snapOf(extra)); } catch (e) { threw = String(e); }
  const k = footKids();
  out.push({ threw, cell: whenOf("r1"), note: noteText(), first: k ? k[0] : null }); }
return { out, utc: zoneClock(START, "UTC"), own: ownClock(START) };
""", "Asia/Tokyo")
        notes = [" · times in UTC (this machine\'s Region \"Mars/Base\" is not a known zone)",
                 " · times in UTC (this machine\'s Region \"America/Made_Up\" is not a known zone)",
                 " · times in UTC (this machine has no Region set)", " · times in UTC (this machine has no Region set)", " · times in UTC (this machine has no Region set)",
                 " · times in UTC (this machine has no Region set)", " · times in UTC (this machine has no Region set)", " · times in UTC (this machine has no Region set)",
                 " · times in this machine's Region (UTC)", " · times in this machine's Region (Asia/Tokyo)"]
        labels = ["Mars/Base", "America/Made_Up", "empty", "missing", "null", "42", "{}", "[]", "UTC", "Asia/Tokyo"]
        self.assertEqual(len(r["out"]), len(notes))
        for label, o, note in zip(labels, r["out"], notes):
            with self.subTest(region=label):
                self.assertIsNone(o["threw"])
                self.assertEqual(o["note"], note)
                self.assertEqual(o["cell"], "running, " + (r["own"] if label == "Asia/Tokyo" else r["utc"]))
                self.assertTrue(o["first"].startswith("Updated "))


# ---------------------------------------------------------------- every other absolute time, and the edges (D-02, D-05)
@unittest.skipUnless(NODE, "node is not installed")
class TimeSites(unittest.TestCase):
    def test_every_absolute_time_uses_the_region(self):
        """TZ-01: with node in New York and the Region Asia/Kolkata, every absolute time on / is the same toLocale call
        with timeZone Asia/Kolkata, and differs from the node-zone string."""
        r = run_page(r"""
const z = "Asia/Kolkata", fz = i => zoneFull(i, z), fo = i => new Date(i).toLocaleString();
const E1S = "2026-12-18T05:10:00Z", E1E = "2026-12-18T06:20:00Z", CAT = "2026-12-18T05:40:00Z", P1M = "2026-12-17T09:05:00Z",
  BOK = "2026-12-19T10:00:00Z", BLAST = "2026-12-19T11:00:00Z", HUBOK = "2026-12-19T23:00:00Z", WAT = "2026-12-19T22:00:00Z",
  SYNCAT = "2026-12-19T23:30:00Z", CHKAT = "2026-12-19T23:40:00Z", CHKOK = "2026-12-19T23:20:00Z", GEN = "2026-12-19T23:59:00Z";
const e1 = item("e1", { state: "exited", start: E1S, end: E1E, comments: [{ id: "c1", text: "a note", at: CAT }] });
const p1 = item("p1", { state: "parked", start: E1S, marked: P1M });
open.add(key(e1)); open.add(key(p1)); openCmt.add(key(e1));
showSnap(snapOf({ timezone: z, generated: GEN, groups: { running: [], parked: [p1], notparked: [e1], done: [] },
  backup: { set: true, ok_at: BOK, last: "backup failed: x", last_at: BLAST, url: "" },
  hubs: [{ host: "office-laptop", last_ok: HUBOK, error: null, token: true }],
  diff_warnings: [{ id: "w1", name: "demo", folder: "C:\\demo", at: WAT, lines: ["x"] }] }));
const sites = [];
const add = (name, got, want, own) => sites.push({ name, got, want, own });
add("e1 cell", whenOf("e1"), "exited " + zoneClock(E1E, z), "exited " + ownClock(E1E));
add("p1 cell", whenOf("p1"), "parked " + zoneClock(P1M, z), "parked " + ownClock(P1M));
add("Started", kvOf("e1", "Started"), fz(E1S), fo(E1S));
add("Ended", kvOf("e1", "Ended"), fz(E1E), fo(E1E));
add("Marked", kvOf("p1", "Marked"), "parked " + fz(P1M), "parked " + fo(P1M));
add("comment title", atTitle("e1"), fz(CAT), fo(CAT));
add("diff warning", smallText("diffwarn"), "C:\\demo · " + fz(WAT), "C:\\demo · " + fo(WAT));
add("backup title", box("bkinfo").title, "Last good backup: " + fz(BOK) + "\nLast attempt: " + fz(BLAST) + "\nbackup failed: x",
  "Last good backup: " + fo(BOK) + "\nLast attempt: " + fo(BLAST) + "\nbackup failed: x");
add("hub last contact", hubLines()[0].title.split("\nLast contact: ")[1], fz(HUBOK), fo(HUBOK));
const k = footKids();
add("footer", k[0].split(" · ")[0], "Updated " + zoneTime(GEN, z), "Updated " + new Date(GEN).toLocaleTimeString());
route("/api/sync", () => Promise.resolve(answer(200, { ok: true, hubs: [{ host: "office-laptop", ok: true, status: 200, at: SYNCAT }] })));
await box("sync").onclick();
add("sync title", hubLines()[0].title.split("\n")[1], fz(SYNCAT), fo(SYNCAT));
route("/api/check", () => Promise.resolve(answer(200, { ok: true, hubs: [{ host: "office-laptop", ok: true,
  line: "reachable, token ok", last_ok: CHKOK, at: CHKAT }] })));
await box("check").onclick();
const ct = hubLines()[0].title;
add("check last contact", ct.split("\nLast contact: ")[1].split("\n")[0], fz(CHKOK), fo(CHKOK));
add("check checked", ct.split("\nChecked: ")[1], fz(CHKAT), fo(CHKAT));
const ahead = isoIn(900), back = isoIn(-600);
if (!await openScreen(setupOf({}, [{ address: "http://office-laptop:47999", host: "office-laptop", state: "waiting", valid_until: ahead },
  { address: "hub.example", host: "hub.example", state: "waiting", valid_until: back }]))) return { ok: false };
const own = i => new Date(i).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const scr = screen(), m1 = /code valid until ([^)]*)\)/.exec(scr), m2 = /code expired at ([^;]*);/.exec(scr);
add("code valid until", m1 && m1[1], zoneHm(ahead, z), own(ahead));
add("code expired at", m2 && m2[1], zoneHm(back, z), own(back));
return { ok: true, sites };
""", "America/New_York")
        self.assertTrue(r["ok"])
        self.assertEqual(len(r["sites"]), 15)
        for s in r["sites"]:
            with self.subTest(site=s["name"]):
                self.assertEqual(s["got"], s["want"])
                self.assertNotEqual(s["want"], s["own"], "the Region string equals the node-zone string")

    def test_relative_times_do_not_change(self):
        """D-02: just now, N min ago, N h ago and the sidebar's Last backup N h ago do not depend on the Region."""
        r = run_page(r"""
const out = {};
for (const z of ["Asia/Kolkata", "UTC", "Pacific/Kiritimati"]) {
  showSnap(snapOf({ timezone: z, backup: { set: true, ok_at: ago_iso(7200), last: "", last_at: "", url: "" },
    groups: { running: [item("r1", { state: "running", start: ago_iso(30) }), item("r2", { state: "running", start: ago_iso(600) }),
      item("r3", { state: "running", start: ago_iso(10800) })], parked: [], notparked: [], done: [] } }));
  out[z] = [whenOf("r1"), whenOf("r2"), whenOf("r3"), box("bkinfo").textContent]; }
return out;
""", "Asia/Tokyo")
        want = ["running, just now", "running, 10 min ago", "running, 3 h ago", "Last backup 2 h ago"]
        self.assertEqual(sorted(r), ["Asia/Kolkata", "Pacific/Kiritimati", "UTC"])
        for z, got in r.items():
            with self.subTest(region=z):
                self.assertEqual(got, want)


@unittest.skipUnless(NODE, "node is not installed")
class ZoneEdges(unittest.TestCase):
    def test_daylight_saving_and_midnight(self):
        """D-05: each instant follows the zone's rules for its own date (the BST change lies between the two March
        instants); midnight moves the day; ago() switches to the date form at exactly 24 h."""
        r = run_page(consts(START=START) + r"""
const A = "2026-03-29T00:30:00Z", B = "2026-03-29T01:30:00Z", z = "Europe/London";
const a = item("a", { state: "exited", end: A }), b = item("b", { state: "exited", end: B });
open.add(key(a)); open.add(key(b));
showSnap(snapOf({ timezone: z, groups: { running: [], parked: [], notparked: [a, b], done: [] } }));
const lon = { cellA: whenOf("a"), cellB: whenOf("b"), endA: kvOf("a", "Ended"), endB: kvOf("b", "Ended"),
  wantA: zoneClock(A, z), wantB: zoneClock(B, z), fullA: zoneFull(A, z), fullB: zoneFull(B, z), pa: parts(A, z), pb: parts(B, z) };
setTimeFmt("clock");
const mid = {};
for (const zz of ["Asia/Singapore", "UTC"]) { showSnap(snapOf({ timezone: zz, groups: running("r1", START) }));
  mid[zz] = { cell: whenOf("r1"), want: zoneClock(START, zz), p: parts(START, zz) }; }
const s86399 = ago(ago_iso(86399)), iso = ago_iso(86400), s86400 = ago(iso), want = zoneClock(iso, "UTC");
return { lon, mid, s86399, s86400, want };
""", "Asia/Tokyo")
        lon = r["lon"]
        self.assertEqual(lon["cellA"], "exited " + lon["wantA"])
        self.assertEqual(lon["cellB"], "exited " + lon["wantB"])
        self.assertEqual(lon["endA"], lon["fullA"])
        self.assertEqual(lon["endB"], lon["fullB"])
        self.assertEqual(lon["pa"], {"day": 29, "hour": 0, "minute": 30})
        self.assertEqual(lon["pb"], {"day": 29, "hour": 2, "minute": 30})
        sg, utc = r["mid"]["Asia/Singapore"], r["mid"]["UTC"]
        self.assertEqual(sg["cell"], "running, " + sg["want"])
        self.assertEqual(sg["p"], {"day": 20, "hour": 0, "minute": 30})
        self.assertEqual(utc["cell"], "running, " + utc["want"])
        self.assertEqual(utc["p"], {"day": 19, "hour": 16, "minute": 30})
        self.assertEqual(r["s86399"], "24 h ago")
        self.assertEqual(r["s86400"], r["want"])

    def test_seconds_and_part_hour_zones(self):
        """TZ-01 precision: seconds are dropped, never rounded up; +05:30 and +05:45 zones show their own minutes."""
        r = run_page(r"""
const S59 = "2026-12-19T16:30:59Z", S00 = "2026-12-19T16:30:00Z"; setTimeFmt("clock");
const cell = (z, iso) => { showSnap(snapOf({ timezone: z, groups: running("r1", iso) })); return whenOf("r1"); };
const out = { s59: cell("Asia/Singapore", S59), s00: cell("Asia/Singapore", S00) };
for (const z of ["Asia/Kolkata", "Asia/Kathmandu"]) out[z] = { cell: cell(z, S00), want: zoneClock(S00, z), p: parts(S00, z) };
return out;
""", "UTC")
        self.assertEqual(r["s59"], r["s00"])
        for z, hm in (("Asia/Kolkata", 0), ("Asia/Kathmandu", 15)):
            with self.subTest(region=z):
                self.assertEqual(r[z]["cell"], "running, " + r[z]["want"])
                self.assertEqual(r[z]["p"], {"day": 19, "hour": 22, "minute": hm})

    def test_region_text_is_only_text(self):
        """TZ-01 encoding: a Region with markup or 300 characters is shown verbatim as text, never as HTML."""
        long = "Area/" + "a" * 295
        r = run_page(consts(LONG=long) + r"""
const out = []; setTimeFmt("clock");
for (const v of ["<b>x</b>", LONG]) { let threw = null;
  try { showSnap(snapOf({ timezone: v, groups: running("r1", "2026-12-19T16:30:00Z") })); } catch (e) { threw = String(e); }
  out.push({ threw, note: noteText(), cell: whenOf("r1"), htmls: htmls(box("main")), utc: zoneClock("2026-12-19T16:30:00Z", "UTC") }); }
return out;
""", "UTC")
        for v, o in zip(("<b>x</b>", long), r):
            with self.subTest(region=v[:12]):
                self.assertIsNone(o["threw"])
                self.assertEqual(o["note"], " · times in UTC (this machine\'s Region \"%s\" is not a known zone)" % v)
                self.assertEqual(o["cell"], "running, " + o["utc"])
                self.assertFalse([h for h in o["htmls"] if v in h or "<b>" in h])

    def test_reply_order_and_setup_source(self):
        """TZ-01 ordering: /api/setup names the Region only until a /api/sessions answer is applied; an older
        /api/sessions reply never changes the shown zone."""
        r = run_page(r"""
const own = i => new Date(i).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const valid = () => { const m = /code valid until ([^)]*)\)/.exec(screen()); return m && m[1]; };
const ahead = isoIn(900), hubs = () => [{ address: "http://office-laptop:47999", host: "office-laptop", state: "waiting", valid_until: ahead }];
sessionStorage.setItem("pageState", JSON.stringify({ setup: true }));
serveSetup(setupOf({}, hubs(), { timezone: "Asia/Singapore" })); restoreState(); await settle();
const one = { time: valid(), sg: zoneHm(ahead, "Asia/Singapore"), own: own(ahead) };
route("/api/sessions", () => Promise.resolve(answer(200, snapOf({ timezone: "Asia/Singapore", groups: running("r1", "2026-12-19T16:30:00Z") }))));
await load(); await settle();
serveSetup(setupOf({}, hubs(), { timezone: "Europe/London" })); fire(5000); await settle();
const two = { note: noteText(), time: valid(), sg: one.sg };
const ds = [deferred(), deferred()]; let n = 0; route("/api/sessions", () => ds[n++].promise);
const p1 = load(), p2 = load();
ds[1].resolve(answer(200, snapOf({ timezone: "Asia/Tokyo", groups: running("r1", "2026-12-19T16:30:00Z") }))); await settle();
ds[0].resolve(answer(200, snapOf({ timezone: "Europe/London", groups: running("r1", "2026-12-19T16:30:00Z") }))); await p1; await p2; await settle();
return { one, two, three: { note: noteText() } };
""", "America/New_York")
        self.assertEqual(r["one"]["time"], r["one"]["sg"])
        self.assertNotEqual(r["one"]["sg"], r["one"]["own"])
        self.assertEqual(r["two"]["note"], " · times in this machine's Region (Asia/Singapore)")
        self.assertEqual(r["two"]["time"], r["two"]["sg"])
        self.assertEqual(r["three"]["note"], " · times in this machine's Region (Asia/Tokyo)")


# ---------------------------------------------------------------- CSS, pinning, docs
@unittest.skipUnless(NODE, "node is not installed")
class ZonePinning(unittest.TestCase):
    def test_every_page_harness_sets_node_zone(self):
        """D-21: no node page test depends on the zone of the machine that runs it."""
        import importlib
        body = "return Intl.DateTimeFormat().resolvedOptions().timeZone;"
        with mock.patch.dict(os.environ, {"TZ": "Pacific/Chatham"}):
            for name in ("test_page_hubs", "test_page_check", "test_page_profiles", "test_page_setup"):
                with self.subTest(module=name):
                    self.assertEqual(importlib.import_module(name).run_page(body), "UTC")
            # not Asia/Kolkata: node reports that zone under its old name Asia/Calcutta
            self.assertEqual(run_page(body, "Asia/Tokyo"), "Asia/Tokyo")


def tag_of(html, tag, id_):
    m = re.search(r"<%s\b[^>]*\bid=\"%s\"[^>]*>" % (tag, id_), html)
    return m.group(0) if m else None


def has_attr(tag, name):
    """True when the opening tag carries a bare attribute `name` (quoted values do not count)."""
    bare = re.sub(r'"[^"]*"', '""', tag)
    return re.search(r"\s%s(?=[\s>/])" % re.escape(name), bare) is not None


# ----


def style_of(page):
    return page[page.index("<style>") + 7:page.index("</style>")]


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


def rule_for(rules, selector):
    """Merged declarations of the plain (non-media) rules whose selector list holds `selector`."""
    d = {}
    for r in rules:
        if r[2] is None and selector in r[0]:
            d.update(r[1])
    return d


def active(rule, w):
    return rule[2] is None or rule[2][0] <= w <= rule[2][1]


class ZoneCss(unittest.TestCase):
    WIDTHS = (500, 990, 991, 1235, 1236, 1252, 1253, 1464, 1465, 1700)

    def check(self, words):
        rules = css_rules(style_of(page_text()))
        seen = 0
        for w in self.WIDTHS:
            for sels, decl, cond, order in rules:
                if not active((sels, decl, cond, order), w):
                    continue
                for sel in sels:
                    if not any(x in sel for x in words):
                        continue
                    seen += 1
                    with self.subTest(width=w, selector=sel):
                        self.assertNotIn(decl.get("white-space"), ("nowrap", "pre"))
                        for prop in ("width", "min-width"):
                            m = re.fullmatch(r"(\d+(?:\.\d+)?)px", decl.get(prop, ""))
                            if m:
                                self.assertLessEqual(float(m.group(1)), 452, prop)
                        if decl.get("display") == "flex" and "#region" in sel:
                            self.assertEqual(decl.get("flex-wrap"), "wrap")
        return rules, seen

    def test_footer_note_wraps_at_every_width(self):
        """D-20: a long zone name wraps inside the footer at every width rule of the page."""
        rules, seen = self.check((".zonenote", ".foot"))
        self.assertGreater(seen, 0)
        self.assertEqual(rule_for(rules, ".zonenote").get("overflow-wrap"), "anywhere")

    def test_region_panel_fits_every_width(self):
        """D-20: the Region panel keeps its text inside it at every width rule of the page."""
        rules, seen = self.check(("#region",))
        self.assertGreater(seen, 0)
        merged = rule_for(rules, "#region")
        self.assertEqual(merged.get("overflow-wrap"), "anywhere")
        self.assertIn("max-width", merged)
        self.assertEqual(rule_for(rules, "#region[hidden]").get("display"), "none")


class RegionDocs(unittest.TestCase):
    @staticmethod
    def section(text, heading):
        lines, out, level = text.splitlines(), [], len(heading) - len(heading.lstrip("#"))
        i = lines.index(heading)
        for ln in lines[i + 1:]:
            m = re.match(r"(#+) ", ln)
            if m and len(m.group(1)) <= level:
                break
            out.append(ln)
        return "\n".join(out)

    def test_readme_and_changelog(self):
        """README and CHANGELOG describe the Region on /, the first-page-load seed and the times on /all."""
        with open(README, encoding="utf-8") as f:
            readme = f.read()
        with open(CHANGELOG, encoding="utf-8") as f:
            changelog = f.read()
        self.assertIn("Region", self.section(readme, "## The page"))
        mine = self.section(readme, "### This machine")
        for phrase in ("⚙ Settings > Display", "Change Region", "Use this browser's zone", "first page load", "nobody chose"):
            with self.subTest(readme=phrase):
                self.assertIn(phrase, mine)
        self.assertNotIn("Times are in the browser's time zone.", readme)
        hub = self.section(readme, "## Hub mode")
        for phrase in ("viewing browser", "hub's Region: Asia/Singapore"):
            with self.subTest(hub=phrase):
                self.assertIn(phrase, hub)
        heads = [ln for ln in changelog.splitlines() if ln.startswith("## ")]
        unreleased = self.section(changelog, "## v2.0.0 (2026-12-24)")
        for phrase in ("Change Region", "first page load", "hub's Region: Asia/Singapore"):
            with self.subTest(changelog=phrase):
                self.assertIn(phrase, unreleased)


# ---------------------------------------------------------------- Settings > Display > Region (D-16, D-17) and the seed (D-23)
# A fixture used by the panel tests: the Region Asia/Singapore, rows r1 (kept by the filter "r1") and r2, Clock time.
PANEL_FX = consts(START=START, GENERATED=GENERATED) + r"""
function panelSnap(z, extra) { return snapOf(Object.assign({ timezone: z, generated: GENERATED,
  groups: { running: [item("r1", { state: "running", start: START }), item("r2", { state: "running", start: START })],
    parked: [], notparked: [], done: [] } }, extra || {})); }
const BAD_ZONE = "The time zone must be an IANA name such as Asia/Singapore or UTC.";
const okZone = (z, m) => answer(200, { ok: true, timezone: z, message: m || ("Region set to " + z + ".") });
function regionBox() { return box("region"); }
function rf() { return field("Region", regionBox()); }
function rbtn(t) { return btn(t, regionBox()); }
function zoneList() { const dl = [...regionBox().walk()].find(e => e.tagName === "DATALIST");
  return dl ? { id: dl.id, vals: [...dl.walk()].filter(e => e.tagName === "OPTION").map(e => e.value) } : null; }
function openRegionPanel() { route("/api/config", () => new Promise(() => {}));   // Settings, then Change Region
  if (!settingsOpen) box("settings").onclick(ev); navBtn("Display").onclick(ev); renderSettings(); const c = btn("Change Region", box("setmain"));
  if (!c) return false; c.onclick(ev); box("setmain").replaceChildren(); return true; }
function tzPosts() { return posts("/api/timezone"); }
function allText() { return [document.body, ...Object.values(__ids)].map(e => e.textContent).join("\n"); }
"""


@unittest.skipUnless(NODE, "node is not installed")
class RegionPanel(unittest.TestCase):
    def test_save_posts_with_token_and_rerenders_at_once(self):
        """D-17, D-07: Save sends one token-carrying POST and the page shows the new zone at once, keeping its state."""
        r = run_page(PANEL_FX + r"""
setTimeFmt("clock");
route("/api/sessions", () => Promise.resolve(answer(200, panelSnap("Asia/Singapore")))); await load(); await settle();
box("q").value = "r1"; open.add("session:r1"); redraw();
if (!await openScreen(setupOf())) return { ok: false, why: "no Hub setup" };
if (!openRegionPanel()) return { ok: false, why: "no Region item" };
const stored = rf() && rf().value;
rf().value = "Europe/London";
route("/api/timezone", () => Promise.resolve(okZone("Europe/London")));
const g0 = posts("/api/sessions").length;
await rbtn("Save").onclick(); await settle();
const c = tzPosts();
return { ok: true, stored, n: c.length, method: c[0] && c[0][1].method, ct: c[0] && c[0][1].headers["Content-Type"],
  tok: c[0] && c[0][1].headers["X-Tracker-Token"], token: TOKEN, body: c[0] && JSON.parse(c[0][1].body),
  note: noteText(), cell: whenOf("r1"), want: zoneClock(START, "Europe/London"), gets: posts("/api/sessions").length - g0,
  reloads: reloads.length, q: box("q").value, rowOpen: rowOf("r1").classList.contains("open"),
  regionShown: box("region").hidden === false, text: regionBox().textContent,
  setupShown: (navBtn("Hubs").onclick(ev), box("setup").hidden === false) };   // Hub setup kept its state under Hubs
""", "Asia/Tokyo")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertEqual(r["stored"], "Asia/Singapore")
        self.assertEqual(r["n"], 1)
        self.assertEqual(r["method"], "POST")
        self.assertEqual(r["ct"], "application/json")
        self.assertTrue(r["token"])
        self.assertEqual(r["tok"], r["token"])
        self.assertEqual(r["body"], {"timezone": "Europe/London"})
        self.assertEqual(r["note"], " · times in this machine's Region (Europe/London)")
        self.assertEqual(r["cell"], "running, " + r["want"])
        self.assertEqual(r["gets"], 0)
        self.assertEqual(r["reloads"], 0)
        self.assertEqual(r["q"], "r1")
        self.assertTrue(r["rowOpen"])
        self.assertTrue(r["setupShown"])
        self.assertTrue(r["regionShown"])
        self.assertIn("Region set to Europe/London.", r["text"])
        self.assertIn("Region of this machine: Europe/London", r["text"])

    def test_list_typed_and_browser_zone(self):
        """TZ-03 ordering: the list is UTC then the browser's zones (current names); a typed name or the browser's zone saves."""
        r = run_page(PANEL_FX + r"""
route("/api/sessions", () => Promise.resolve(answer(200, panelSnap("Asia/Singapore")))); await load(); await settle();
route("/api/timezone", o => Promise.resolve(okZone(JSON.parse(o.body).timezone)));
const out = {};
if (!openRegionPanel()) return { ok: false };
const l = zoneList(); out.list = l && l.vals; out.listId = l && l.id; out.listAttr = rf().attrs.list; out.shown = rf().value;
const NOW_NAMED = { "Asia/Calcutta": "Asia/Kolkata", "Asia/Katmandu": "Asia/Kathmandu", "Asia/Rangoon": "Asia/Yangon",
  "Asia/Saigon": "Asia/Ho_Chi_Minh", "Europe/Kiev": "Europe/Kyiv" };
out.want = ["UTC", ...Intl.supportedValuesOf("timeZone").filter(z => z !== "UTC").map(z => NOW_NAMED[z] || z)];
out.lines = regionBox().textContent;
await rbtn("Use this browser's zone").onclick(); await settle();
rf().value = "  Europe/London  ";
await rf().onkeydown({ key: "Enter", preventDefault() {} }); await settle();
out.bodies = tzPosts().map(c => JSON.parse(c[1].body));
rbtn("Close").onclick(); delete Intl.supportedValuesOf;
if (!openRegionPanel()) return { ok: false };
const l2 = zoneList(); out.noList = l2 ? l2.vals.length : 0;
rf().value = "Africa/Cairo"; await rbtn("Save").onclick(); await settle();
out.afterNoList = tzPosts().map(c => JSON.parse(c[1].body)).pop();
const before = tzPosts().length, ro = Intl.DateTimeFormat.prototype.resolvedOptions;
Intl.DateTimeFormat.prototype.resolvedOptions = function () { return {}; };
await rbtn("Use this browser's zone").onclick(); await settle();
Intl.DateTimeFormat.prototype.resolvedOptions = ro;
out.noZonePosts = tzPosts().length - before; out.noZoneText = regionBox().textContent;
showSnap(panelSnap("Mars/Base")); out.marsText = regionBox().textContent;
out.ok = true; return out;
""", "Asia/Tokyo")
        self.assertTrue(r["ok"])
        self.assertEqual(r["list"], r["want"])
        self.assertEqual(r["list"][0], "UTC")
        self.assertEqual(r["list"].count("UTC"), 1)
        self.assertTrue(r["listId"])
        self.assertEqual(r["listAttr"], r["listId"])
        self.assertEqual(r["shown"], "Asia/Singapore")
        self.assertIn("Region of this machine: Asia/Singapore", r["lines"])
        self.assertIn("Times on this page are in Asia/Singapore", r["lines"])
        self.assertEqual(r["bodies"], [{"timezone": "Asia/Tokyo"}, {"timezone": "Europe/London"}])
        self.assertEqual(r["noList"], 0)
        self.assertEqual(r["afterNoList"], {"timezone": "Africa/Cairo"})
        self.assertEqual(r["noZonePosts"], 0)
        self.assertIn("This browser does not name its time zone: type the Region instead.", r["noZoneText"])
        self.assertIn("Region of this machine: Mars/Base", r["marsText"])
        self.assertIn("Times on this page are in UTC (Region \"Mars/Base\" is not a known zone)", r["marsText"])

    def test_refusals_and_in_flight(self):
        """TZ-03 empty, encoding and idempotency, page side: refusals show the server's text and change nothing; a second
        click while a save is in flight sends nothing."""
        r = run_page(PANEL_FX + r"""
setTimeFmt("clock");
route("/api/sessions", () => Promise.resolve(answer(200, panelSnap("Asia/Singapore")))); await load(); await settle();
if (!openRegionPanel()) return { ok: false };
const state = () => ({ note: noteText(), cell: whenOf("r1"), text: regionBox().textContent, n: tzPosts().length });
const out = { start: state() }, tries = {};
async function save(v) { rf().value = v; await rbtn("Save").onclick(); await settle(); return state(); }
tries.empty = await save("   ");
route("/api/timezone", () => Promise.resolve(answer(400, { ok: false, message: BAD_ZONE }))); tries.bad = await save("Europe/London");
route("/api/timezone", () => Promise.resolve(answer(400, { ok: false, message: "<b>x</b>" }))); tries.markup = await save("Europe/London");
out.markupHtml = htmls(regionBox());
route("/api/timezone", () => Promise.resolve(answer(403, { error: "forbidden" }))); tries.forbidden = await save("Europe/London");
route("/api/timezone", () => Promise.reject(new TypeError("down"))); tries.down = await save("Europe/London");
route("/api/timezone", () => Promise.resolve(okZone("Area/Made_Up"))); tries.made = await save("Europe/London");
out.utc = zoneClock(START, "UTC");
const dd = deferred(); route("/api/timezone", () => dd.promise);
const n0 = tzPosts().length; rf().value = "Europe/London"; const p = rbtn("Save").onclick(); await settle();
out.busy = { save: rbtn("Save").disabled === true, use: rbtn("Use this browser's zone").disabled === true };
rbtn("Save").onclick(); await rf().onkeydown({ key: "Enter", preventDefault() {} }); await settle();
out.during = tzPosts().length - n0;
dd.resolve(okZone("Europe/London")); await p; await settle();
out.after = { save: !rbtn("Save").disabled, use: !rbtn("Use this browser's zone").disabled, n: tzPosts().length - n0 };
out.tries = tries; out.ok = true; return out;
""", "Asia/Tokyo")
        self.assertTrue(r["ok"])
        t, start = r["tries"], r["start"]
        self.assertEqual(t["empty"]["n"], 0)
        self.assertIn("Type or pick a Region first.", t["empty"]["text"])
        self.assertIn("The time zone must be an IANA name such as Asia/Singapore or UTC.", t["bad"]["text"])
        self.assertIn("<b>x</b>", t["markup"]["text"])
        self.assertFalse([h for h in r["markupHtml"] if "<b>x</b>" in h])
        self.assertIn("Server was restarted: reload this page first", t["forbidden"]["text"])
        self.assertIn("Page server not reachable", t["down"]["text"])
        for name in ("empty", "bad", "markup", "forbidden", "down"):
            with self.subTest(refusal=name):
                self.assertEqual(t[name]["note"], start["note"])
                self.assertEqual(t[name]["cell"], start["cell"])
        self.assertEqual(t["bad"]["n"], 1)
        self.assertEqual(t["made"]["note"], " · times in UTC (this machine\'s Region \"Area/Made_Up\" is not a known zone)")
        self.assertEqual(t["made"]["cell"], "running, " + r["utc"])
        self.assertEqual(r["busy"], {"save": True, "use": True})
        self.assertEqual(r["during"], 1)
        self.assertEqual(r["after"], {"save": True, "use": True, "n": 1})

    def test_a_zone_the_browser_cannot_format_is_refused_before_posting(self):
        """Review 1, finding 1: a typed or picked name the browser cannot format (Asia/Singapur) posts nothing, shows a
        plain message and changes nothing; a real zone and "Use this browser's zone" still post."""
        r = run_page(PANEL_FX + r"""
setTimeFmt("clock");
route("/api/sessions", () => Promise.resolve(answer(200, panelSnap("Asia/Singapore")))); await load(); await settle();
if (!openRegionPanel()) return { ok: false };
route("/api/timezone", o => Promise.resolve(okZone(JSON.parse(o.body).timezone)));
const start = { note: noteText(), cell: whenOf("r1") }, out = { tries: {} };
for (const v of ["Asia/Singapur", "Mars/Base", "not a zone", "../etc/passwd"]) {
  rf().value = v; await rbtn("Save").onclick(); await settle();
  out.tries[v] = { n: tzPosts().length, text: regionBox().textContent, note: noteText(), cell: whenOf("r1") };
}
rf().value = "  Asia/Singapur  "; await rf().onkeydown({ key: "Enter", preventDefault() {} }); await settle();
out.enter = tzPosts().length;
rf().value = "Europe/London"; await rbtn("Save").onclick(); await settle();
out.good = tzPosts().map(c => JSON.parse(c[1].body));
await rbtn("Use this browser's zone").onclick(); await settle();
out.browser = tzPosts().map(c => JSON.parse(c[1].body)).pop();
out.start = start; out.ok = true; return out;
""", "Asia/Tokyo")
        self.assertTrue(r["ok"])
        for v, t in r["tries"].items():
            with self.subTest(name=v):
                self.assertEqual(t["n"], 0)
                self.assertIn("Not a time zone this browser knows: " + v + ".", t["text"])
                self.assertEqual(t["note"], r["start"]["note"])
                self.assertEqual(t["cell"], r["start"]["cell"])
        self.assertEqual(r["enter"], 0)
        self.assertEqual(r["good"], [{"timezone": "Europe/London"}])
        self.assertEqual(r["browser"], {"timezone": "Asia/Tokyo"})

    def test_reply_requested_before_a_save_does_not_revert(self):
        """TZ-03 concurrency, page side: a reply requested before a save never turns the shown zone back."""
        a = run_page(PANEL_FX + r"""
route("/api/sessions", () => Promise.resolve(answer(200, panelSnap("UTC")))); await load(); await settle();
const dd = deferred(); route("/api/sessions", () => dd.promise); const p = load();
if (!openRegionPanel()) return { ok: false };
rf().value = "Europe/London"; route("/api/timezone", () => Promise.resolve(okZone("Europe/London")));
await rbtn("Save").onclick(); await settle();
dd.resolve(answer(200, panelSnap("Asia/Singapore"))); await p; await settle();
const held = noteText();
route("/api/sessions", () => Promise.resolve(answer(200, panelSnap("Asia/Singapore")))); await load(); await settle();
return { ok: true, held, later: noteText() };
""", "UTC")
        self.assertTrue(a["ok"])
        self.assertEqual(a["held"], " · times in this machine's Region (Europe/London)")
        self.assertEqual(a["later"], " · times in this machine's Region (Asia/Singapore)")
        b = run_page(PANEL_FX + r"""
const hubs = () => [{ address: "http://office-laptop:47999", host: "office-laptop", state: "waiting", valid_until: isoIn(900) }];
const valid = () => { const m = /code valid until ([^)]*)\)/.exec(screen()); return m && m[1]; };
sessionStorage.setItem("pageState", JSON.stringify({ setup: true }));
const first = setupOf({}, hubs(), { timezone: "UTC" }); serveSetup(first); restoreState(); await settle();
const dd = deferred(); route("/api/setup", () => dd.promise); fire(5000); await settle();
if (!openRegionPanel()) return { ok: false };
rf().value = "Europe/London"; route("/api/timezone", () => Promise.resolve(okZone("Europe/London")));
await rbtn("Save").onclick(); await settle();
dd.resolve(answer(200, setupOf({}, hubs(), { timezone: "Asia/Singapore" }))); await settle();
return { ok: true, time: valid(), want: zoneHm(first.hubs[0].valid_until, "Europe/London") };
""", "UTC")
        self.assertTrue(b["ok"])
        self.assertEqual(b["time"], b["want"])

    def test_no_write_without_a_click_once_set(self):
        """D-23, D-01: once the Region is chosen, only a click writes it; no storage holds the zone."""
        r = run_page(PANEL_FX + r"""
route("/api/sessions", () => Promise.resolve(answer(200, panelSnap("UTC", { timezone_set: true })))); await load(); await settle();
await fireEvery(30000); await fireEvery(1000); box("settings").onclick(ev); box("settings").onclick(ev);
if (!openRegionPanel()) return { ok: false };
const use = !!rbtn("Use this browser's zone"); rbtn("Close").onclick();
const out = { posts: tzPosts().length, note: noteText(), use };
route("/api/timezone", () => Promise.resolve(okZone("Europe/London")));
if (!openRegionPanel()) return { ok: false };
rf().value = "Europe/London"; await rbtn("Save").onclick(); await settle(); savePageState();
const st = JSON.parse(sessionStorage.getItem("pageState"));
out.writes = writes.filter(w => w.includes("Europe/London") || w.includes("Asia/Tokyo"));
out.keys = Object.keys(st).filter(k => /zone|region/i.test(k)); out.ok = true; return out;
""", "Asia/Tokyo")
        self.assertTrue(r["ok"])
        self.assertEqual(r["posts"], 0)
        self.assertEqual(r["note"], " · times in this machine's Region (UTC)")
        self.assertTrue(r["use"])
        self.assertEqual(r["writes"], [])
        self.assertEqual(r["keys"], [])


SEED_BODY = {"timezone": "Asia/Tokyo", "seed": True}
ALREADY = "The Region was already chosen, so this browser's zone was not saved."


@unittest.skipUnless(NODE, "node is not installed")
class RegionSeed(unittest.TestCase):
    def test_one_seed_per_page_load(self):
        """D-23: a never-chosen Region (timezone_set strictly false) is seeded once per page load, whatever the answer."""
        tail = r"""
await fireEvery(30000); await fireEvery(30000); await fireEvery(1000); await fireEvery(1000); await load(); await settle();
const c = tzPosts();
return { n: c.length, method: c[0] && c[0][1].method, ct: c[0] && c[0][1].headers["Content-Type"],
  tok: c[0] && c[0][1].headers["X-Tracker-Token"], token: TOKEN, body: c[0] && JSON.parse(c[0][1].body) };
"""
        sess = 'route("/api/sessions", () => Promise.resolve(answer(200, panelSnap("UTC", { timezone_set: false }))));\n'
        for how, route_js in (("409", 'route("/api/timezone", () => Promise.resolve(answer(409, { ok: false, message: ALREADY })));\n'),
                              ("rejected", 'route("/api/timezone", () => Promise.reject(new TypeError("no connection")));\n')):
            with self.subTest(seed=how):
                r = run_page(PANEL_FX + consts(ALREADY=ALREADY) + sess + route_js + "await load(); await settle();\n" + tail,
                             "Asia/Tokyo")
                self.assertEqual(r["n"], 1)
                self.assertEqual(r["method"], "POST")
                self.assertEqual(r["ct"], "application/json")
                self.assertTrue(r["token"])
                self.assertEqual(r["tok"], r["token"])
                self.assertEqual(r["body"], SEED_BODY)
        with self.subTest(seed="setup first"):
            r = run_page(PANEL_FX + consts(ALREADY=ALREADY) + sess + r"""
route("/api/timezone", () => Promise.resolve(answer(409, { ok: false, message: ALREADY })));
sessionStorage.setItem("pageState", JSON.stringify({ setup: true }));
serveSetup(setupOf({}, [], { timezone: "UTC", timezone_set: false })); restoreState(); await settle();
fire(5000); await settle(); fire(5000); await settle(); await load(); await settle();
""" + tail, "Asia/Tokyo")
            self.assertEqual(r["n"], 1)
            self.assertEqual(r["body"], SEED_BODY)

    def test_no_seed_when_set_missing_or_no_usable_browser_zone(self):
        """D-23: no seed when the Region is chosen, the flag is missing or not the boolean false, or the browser names no
        usable zone."""
        tail = r"""
await load(); await settle(); await fireEvery(30000); await fireEvery(1000); await load(); await settle();
return { n: tzPosts().length, note: noteText() };
"""
        variants = ['{ timezone_set: true }', '{}', '{ timezone_set: "false" }', '{ timezone_set: 0 }', '{ timezone_set: null }']
        for v in variants:
            with self.subTest(answer=v):
                r = run_page(PANEL_FX + 'route("/api/timezone", () => Promise.resolve(okZone("Asia/Tokyo")));\n'
                             'route("/api/sessions", () => Promise.resolve(answer(200, panelSnap("UTC", %s))));\n' % v + tail,
                             "Asia/Tokyo")
                self.assertEqual(r["n"], 0)
        for patch in ("{}", '{ timeZone: "" }', '{ timeZone: "Mars/Base" }'):
            with self.subTest(browser_zone=patch):
                r = run_page(PANEL_FX + 'route("/api/timezone", () => Promise.resolve(okZone("Asia/Tokyo")));\n'
                             'Intl.DateTimeFormat.prototype.resolvedOptions = function () { return %s; };\n' % patch +
                             'route("/api/sessions", () => Promise.resolve(answer(200, panelSnap("UTC", { timezone_set: false }))));\n'
                             + tail, "Asia/Tokyo")
                self.assertEqual(r["n"], 0)
                self.assertEqual(r["note"], " · times in this machine's Region (UTC)")

    def test_seed_answer_shows_at_once_or_changes_nothing(self):
        """D-23: a 200 seed re-renders at once with no message; a refused or failed seed changes nothing on screen."""
        msg = "Region set to Asia/Tokyo."
        a = run_page(PANEL_FX + consts(MSG=msg) + r"""
setTimeFmt("clock");
route("/api/sessions", () => Promise.resolve(answer(200, panelSnap("UTC", { timezone_set: false }))));
const dd = deferred(); route("/api/timezone", () => dd.promise);
await load(); await settle(); const g0 = posts("/api/sessions").length;
if (!openRegionPanel()) return { ok: false };
const pending = { save: rbtn("Save").disabled === true, use: rbtn("Use this browser's zone").disabled === true };
dd.resolve(okZone("Asia/Tokyo", MSG)); await settle();
return { ok: true, pending, note: noteText(), cell: whenOf("r1"), want: zoneClock(START, "Asia/Tokyo"), gets: posts("/api/sessions").length - g0,
  reloads: reloads.length, shown: allText().includes(MSG), panel: regionBox().textContent,
  enabled: !rbtn("Save").disabled && !rbtn("Use this browser's zone").disabled };
""", "Asia/Tokyo")
        self.assertTrue(a["ok"])
        self.assertEqual(a["pending"], {"save": True, "use": True})
        self.assertEqual(a["note"], " · times in this machine's Region (Asia/Tokyo)")
        self.assertEqual(a["cell"], "running, " + a["want"])
        self.assertEqual(a["gets"], 0)
        self.assertEqual(a["reloads"], 0)
        self.assertFalse(a["shown"])
        self.assertIn("Region of this machine: Asia/Tokyo", a["panel"])
        self.assertTrue(a["enabled"])
        for how, ans in (("409", 'answer(409, { ok: false, message: ALREADY })'),
                         ("400", 'answer(400, { ok: false, message: BAD_ZONE })'),
                         ("rejected", 'Promise.reject(new TypeError("no connection"))')):
            with self.subTest(refusal=how):
                b = run_page(PANEL_FX + consts(ALREADY=ALREADY) + r"""
setTimeFmt("clock");
route("/api/sessions", () => Promise.resolve(answer(200, panelSnap("UTC", { timezone_set: false }))));
route("/api/timezone", () => Promise.resolve(%s));
await load(); await settle();
return { note: noteText(), cell: whenOf("r1"), want: zoneClock(START, "UTC"), rows: [whenOf("r1"), whenOf("r2")],
  banner: box("banner").classList.contains("show"), said: allText().includes(ALREADY) || allText().includes(BAD_ZONE),
  hidden: box("region").hidden };
""" % ans, "Asia/Tokyo")
                self.assertEqual(b["note"], " · times in this machine's Region (UTC)")
                self.assertEqual(b["cell"], "running, " + b["want"])
                self.assertEqual(b["rows"], [b["cell"], b["cell"]])
                self.assertFalse(b["banner"])
                self.assertFalse(b["said"])
                self.assertIsNot(b.get("hidden"), False)   # undefined or true: the panel was not opened


class RegionMarkup(unittest.TestCase):
    def test_panel_in_the_body_and_menu_title(self):
        """D-16: the panel sits between the header and the list, outside the sidebar; the menu has no Region of its own."""
        page = page_text()
        tag = tag_of(page, "div", "region")
        self.assertIsNotNone(tag)
        self.assertTrue(has_attr(tag, "hidden"))
        at = page.index(tag)
        self.assertGreater(at, page.index("</header>"))
        self.assertLess(at, page.index('<main id="main"'))
        nav = re.search(r"<nav\b[^>]*\bid=\"side\"[^>]*>.*?</nav>", page, re.S)
        if nav:
            self.assertFalse(nav.start() < at < nav.end())
        self.assertEqual(page.count("<script"), 2)
        self.assertNotIn("Region", tag_of(page, "button", "settings"))
