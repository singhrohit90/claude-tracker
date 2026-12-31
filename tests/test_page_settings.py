"""Plan 05.1-02 (NOTE-01..03, CFG-01..03): the row 🔕, the Settings screen and its Connections section on the
sessions page.

Two kinds of checks:
- node tests run the page's main <script> in a `vm` context with a small fake DOM and per-URL fetch routes, each node
  run with TZ=UTC set through the subprocess env (skipped without node);
- MuteCss, SettingsCss and SettingsMarkup read tracker_page.html in pure Python (they run without node, also on WSL).

The file reads only tracker_page.html and writes only into a TemporaryDirectory (the Editors' replay imports the
tracker modules with TRACKER_HOME set to one), starts
no server and opens no socket (fetch is answered by the harness's per-URL routes), so it never touches ~/.claude, port
47321 or 0.0.0.0. Names in fixtures are made up: work, home, personal, office-laptop, hub.example, port 47999,
C:/home/demo.
Run: python -m unittest discover -s tests -p "test_page_settings.py"
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PAGE = os.path.join(ROOT, "tracker_page.html")
NODE = shutil.which("node")


def page_text():
    with open(PAGE, encoding="utf-8") as f:
        return f.read()


# ------------------------------------------------------------ node harness: the page script with a fake DOM
# Copied from tests/test_page_tz.py with these changes: run_page has no zone argument and always runs node with
# TZ=UTC; the prelude is copied verbatim and gains the helpers of this file at its end (NOTIFY, AREAS_FX, rowsSnap,
# muteOf, allMutes, postsTo, getsOf, bodiesTo and the Settings panel helpers).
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
  innerWidth: 1500, scrollY: 0, scrollTo() {}, location: { reload() { reloads.push(1); } }, winListeners: [],
  addEventListener(t, f) { ctx.winListeners.push([t, f]); },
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

// --- added for plan 05.1-02: the row mute and the Settings panel
function NOTIFY(extra) { return Object.assign({ on: true, kinds: { prompt: true, question: true },
  mute: { areas: [], sessions: [] }, windows: true }, extra || {}); }
const AREAS_FX = [{ name: "work", env: "windows", folders: ["C:\\work"] }, { name: "home", env: "wsl", folders: ["/home/demo/home"] }];
const LEGACY_FX = { kind: "legacy", name: "old row", cwd: "C:\\demo\\old", id: "", artifacts: [], resume: "", batch: false, repos: [] };
const BATCH_FX = { kind: "legacy", name: "batch row", cwd: "C:\\demo\\b", id: "b1", artifacts: [], resume: "", batch: true, repos: [] };
function rowsSnap(extra) { return snapOf(Object.assign({ wsl: true, areas: AREAS_FX, notify: NOTIFY(),
  groups: { running: [item("r1", { state: "running", cwd: "C:\\work\\app" })], parked: [item("p1", { state: "parked", marked: T1 })],
    notparked: [item("e1"), item("w1", { host: "wsl", cwd: "/home/demo/home/x" })], done: [] },
  legacy: [Object.assign({}, LEGACY_FX)], batch: [Object.assign({}, BATCH_FX)] }, extra || {})); }
function copyOf(x) { return JSON.parse(JSON.stringify(x)); }
function serveRows(s) { route("/api/sessions", () => Promise.resolve(answer(200, copyOf(s)))); }
function isMuteBtn(e) { return e.tagName === "BUTTON" && String(e.className).split(/\s+/).includes("mutebtn"); }
function sessRow(id) { for (const e of box("main").walk()) if (e.dataset && e.dataset.k === "session:" + id && e.classList.contains("row")) return e;
  return null; }
function muteOf(id) { const r = sessRow(id); if (!r) return null; for (const e of r.walk()) if (isMuteBtn(e)) return e; return null; }
function allMutes() { return [...box("main").walk()].filter(isMuteBtn); }
function mstate(id) { const b = muteOf(id); return b ? [b.className, b.getAttribute("aria-pressed"), b.title, !!b.disabled] : null; }
function postsTo(path) { return posts(path).filter(c => c[1] && c[1].method === "POST"); }
function getsOf(path) { return posts(path).filter(c => !c[1] || c[1].method !== "POST"); }
function bodiesTo(path) { return postsTo(path).map(c => JSON.parse(c[1].body)); }
function rowEls(prefix) { return [...box("main").walk()].filter(e => e.classList.contains("row") && e.dataset && String(e.dataset.k || "").startsWith(prefix)); }
// the Settings panel (#settingsp) and GET /api/config (D-08): six keys, `keys` never lists hubs or profiles (D-40)
const CONFIG_KEYS = ["notify", "notify_after", "notify_kinds", "notify_mute", "areas", "exclude_areas", "ignore", "ask_patterns",
  "ask_paragraphs", "diff"];
const DEFAULTS = { notify: true, notify_after: 5, notify_kinds: { prompt: true, question: true }, notify_mute: { areas: [], sessions: [] },
  ask_patterns: ["default"], ask_paragraphs: 1 };
const CONN_FX = { hubs: [{ url: "http://office-laptop:47999" }], profiles: [{ dir: "C:/home/demo/.claude", label: "personal" },
  { dir: "C:/home/demo/.claude-work", label: "work" }], from: { hubs: "machine", profiles: "config" }, problem: "" };
function cfgOf(config, extra) { return Object.assign({ config, problem: "", has_last: true, defaults: DEFAULTS,
  keys: [...CONFIG_KEYS, ...Object.keys(config || {}).filter(k => !CONFIG_KEYS.includes(k) && k !== "hubs" && k !== "profiles")],
  connections: copyOf(CONN_FX) }, extra || {}); }
// GET answers `state` (or state() when it is a function); POST answers onPost(body), by default 200 "<key> saved."
function serveConfig(state, onPost) { route("/api/config", opts => {
  if (opts && opts.method === "POST") { const b = JSON.parse(opts.body);
    return onPost ? onPost(b) : Promise.resolve(answer(200, { ok: true, message: b.key + " saved." })); }
  return Promise.resolve(answer(200, copyOf(typeof state === "function" ? state() : state))); }); }
// the Settings screen's rebuilt content: its head, its sections and the hub list box
function sbox() { const parts = ["sethead", "setmain", "setraw"].map(box);
  return { get textContent() { return parts.map(p => p.textContent).join(""); }, get hidden() { return box("settingsp").hidden; },
    get children() { return parts.flatMap(p => p.children); }, *walk() { for (const p of parts) { yield p; yield* p.walk(); } } }; }
function secBox(k) { return box("setmain").children.find(c => c.dataset && c.dataset.sec === k) || null; }
function inSec(k, e) { const s = secBox(k); return !!s && !!e && [...s.walk()].includes(e); }
function shownSecs() { return box("setmain").children.filter(c => c.dataset && c.dataset.sec && !c.hidden).map(c => c.dataset.sec); }
function labelOf(c) { const l = under().find(e => e.tagName === "LABEL" && c && e.htmlFor === c.id); return l ? l.textContent : null; }
function sbtnIn(text) { return btn(text, sbox()); }
function under() { return [...sbox().walk()]; }
function check(label) { const l = under().find(e => e.tagName === "LABEL" && e.textContent.trim() === label);
  return l ? [...l.walk()].find(e => e.tagName === "INPUT" && e.type === "checkbox") || null : null; }
function projEntry(env, name) { return under().find(e => e.dataset && e.dataset.env === env && e.dataset.name === name) || null; }
function projBtn(env, name) { const e = projEntry(env, name); return e ? [...e.walk()].find(x => x.tagName === "BUTTON") || null : null; }
function projects() { return under().filter(e => e.dataset && typeof e.dataset.env === "string" && typeof e.dataset.name === "string")
  .map(e => { const b = [...e.walk()].find(x => x.tagName === "BUTTON"), s = [...e.walk()].find(x => x.tagName === "SPAN");
    return [e.dataset.env, e.dataset.name, s ? s.textContent : null, b ? b.textContent : null, b ? b.getAttribute("aria-pressed") : null]; }); }
function sessEntry(id) { return under().find(e => e.dataset && e.dataset.session === id) || null; }
function sessEntries() { return under().filter(e => e.dataset && typeof e.dataset.session === "string")
  .map(e => { const s = [...e.walk()].find(x => x.tagName === "SPAN"); return [e.dataset.session, s ? s.textContent : null]; }); }
function unmuteBtn(id) { const e = sessEntry(id); return e ? [...e.walk()].find(x => x.tagName === "BUTTON") || null : null; }
async function openSettingsPanel() { const m = menuItem("Settings"); if (!m) return false; m.onclick(ev); await settle(); return true; }
function msgs() { return under().filter(e => String(e.className).split(/\s+/).includes("sl")).map(e => [e.textContent, e.classList.contains("err")]); }
function afterBox() { return field("After seconds", sbox()); }
function saveNear(e) { return e && e.parent ? e.parent.children.find(x => typeof x !== "string" && x.tagName === "BUTTON" && x.textContent.trim() === "Save") || null : null; }
function settingsMenu() { return document.body.children.find(c => typeof c !== "string" && c.dataset && c.dataset.k === "settings") || null; }
// the key list (dataset.key), the Connections section (dataset.conn) and their message lines
function keyBox(k) { return under().find(e => e.dataset && e.dataset.key === k) || null; }
function keyText(k) { const b = keyBox(k); return b ? b.textContent : null; }
function ctlIn(b) { return b ? [...b.walk()].find(e => e.tagName === "TEXTAREA" || (e.tagName === "INPUT" && (e.type === "number" || e.type === "checkbox"))) || null : null; }
function keyCtl(k) { return ctlIn(keyBox(k)); }
function keyKeys() { return under().filter(e => e.dataset && typeof e.dataset.key === "string").map(e => e.dataset.key); }
function linesIn(b) { return b ? [...b.walk()].filter(e => String(e.className).split(/\s+/).includes("sl")).map(e => [e.textContent, e.classList.contains("err")]) : null; }
function keyMsgs(k) { return linesIn(keyBox(k)); }
function connBox(k) { return under().find(e => e.dataset && e.dataset.conn === k) || null; }
function connText(k) { const b = connBox(k); return b ? b.textContent : null; }
function connCtl(k) { const b = connBox(k); return b ? [...b.walk()].find(e => e.tagName === "TEXTAREA") || null : null; }
function connMsgs(k) { return linesIn(connBox(k)); }
function serveConn(onPost) { route("/api/connections", opts => { const b = JSON.parse(opts.body);
  return onPost ? onPost(b) : Promise.resolve(answer(200, { ok: true, message: b.key + " saved." })); }); }
function walkOrder(e) { return e ? under().indexOf(e) : -1; }
function inBox(b, text) { return b ? [...b.walk()].filter(e => e.tagName === "BUTTON" && e.textContent.trim() === text) : []; }
function writeButtons() { return under().filter(e => e.tagName === "BUTTON" && ["Save", "Remove", "Reset to last", "Reset to default"].includes(e.textContent.trim())); }
function headingEl(text) { return under().find(e => e.textContent === text && e.children.length === 1 && typeof e.children[0] === "string") || null; }
"""


def run_page(body, page=None):
    """Run the page script under node (TZ=UTC) with the fake DOM, then `body` (async JS ending in `return <value>`);
    returns the value as Python data. `page` is the page's text (default: tracker_page.html)."""
    with tempfile.TemporaryDirectory() as d:
        h, p, s = (os.path.join(d, n) for n in ("harness.js", "page.html", "scenario.js"))
        with open(h, "w", encoding="utf-8") as f:
            f.write(HARNESS_JS)
        with open(p, "w", encoding="utf-8") as f:
            f.write(page if page is not None else page_text())
        with open(s, "w", encoding="utf-8") as f:
            f.write("(async()=>{\n" + PRELUDE_JS + "\n" + body + "\n})()")
        r = subprocess.run(["node", h, p, s], capture_output=True, text=True, encoding="utf-8", timeout=60,
                           env=dict(os.environ, TZ="UTC"))
    if r.returncode != 0:
        raise AssertionError("node failed: " + r.stderr[-3000:])
    if not r.stdout:
        raise AssertionError("scenario produced no value (a promise that never settles?)")
    return json.loads(r.stdout)


def consts(**kw):
    """JS `const` lines for Python values, so scenarios use the exact texts written out in this file."""
    return "".join("const %s = %s;\n" % (k, json.dumps(v)) for k, v in kw.items())


UNMUTED = ["mutebtn", "false", "No notifications for this session"]
MUTED = ["mutebtn on", "true", "Muted: click to get notifications for this session again"]


# ---------------------------------------------------------------- the tracer: the row 🔕 (D-19, D-20, D-12, D-06)
@unittest.skipUnless(NODE, "node is not installed")
class RowMute(unittest.TestCase):
    def test_click_mutes_the_row_at_once(self):
        """NOTE-02 tracer: a click on r1's 🔕 sends one token-carrying POST /api/notify/mute and shows the new state at
        once, keeping the filter, the open row and the Hub setup panel; a second click unmutes."""
        r = run_page(r"""
serveRows(rowsSnap()); await load(); await settle();
box("q").value = "session"; open.add("session:r1"); redraw();
if (!await openScreen(setupOf())) return { ok: false, why: "no Hub setup" };
if (!muteOf("r1")) return { ok: false, why: "no mute button on r1" };
const before = mstate("r1");
route("/api/notify/mute", () => Promise.resolve(answer(200, { ok: true, message: "Session muted: no notifications for it." })));
const g0 = getsOf("/api/sessions").length;
await muteOf("r1").onclick(ev); await settle();
const c = postsTo("/api/notify/mute");
const after = mstate("r1"), sessions = data.notify && data.notify.mute ? data.notify.mute.sessions.slice() : null;
const out = { ok: true, before, after, sessions, n: c.length, method: c[0] && c[0][1].method,
  ct: c[0] && c[0][1].headers["Content-Type"], tok: c[0] && c[0][1].headers["X-Tracker-Token"], token: TOKEN,
  body: c[0] && JSON.parse(c[0][1].body), gets: getsOf("/api/sessions").length - g0, reloads: reloads.length,
  q: box("q").value, rowOpen: sessRow("r1").classList.contains("open"), setupShown: box("setup").hidden === false };
route("/api/notify/mute", () => Promise.resolve(answer(200, { ok: true, message: "Session unmuted." })));
await muteOf("r1").onclick(ev); await settle();
out.n2 = postsTo("/api/notify/mute").length; out.body2 = bodiesTo("/api/notify/mute")[1] || null; out.again = mstate("r1");
savePageState(); out.writes = writes.slice();
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertEqual(r["before"], UNMUTED + [False])
        self.assertEqual(r["n"], 1)
        self.assertEqual(r["method"], "POST")
        self.assertEqual(r["ct"], "application/json")
        self.assertTrue(r["token"])
        self.assertEqual(r["tok"], r["token"])
        self.assertEqual(r["body"], {"session": "r1", "muted": True})
        self.assertEqual(r["after"], MUTED + [False])
        self.assertIn("r1", r["sessions"])
        self.assertEqual(r["gets"], 0)
        self.assertEqual(r["reloads"], 0)
        self.assertEqual(r["q"], "session")
        self.assertTrue(r["rowOpen"])
        self.assertTrue(r["setupShown"])
        self.assertEqual(r["n2"], 2)
        self.assertEqual(r["body2"], {"session": "r1", "muted": False})
        self.assertEqual(r["again"], UNMUTED + [False])
        for w in r["writes"]:
            self.assertNotIn("notify", w)
            self.assertNotIn("mute", w)

    def test_only_session_rows_and_old_answers(self):
        """D-19, D-12 empty, D-06: only session rows get a 🔕; a missing or malformed `notify` counts as nothing
        muted; a row is muted by its row id or a `prev` id, and its click sends the row id only."""
        r = run_page(r"""
showSnap(rowsSnap());
if (!muteOf("r1")) return { ok: false, why: "no mute button on r1" };
const out = { ok: true };
const sess = rowEls("session:"), legacy = rowEls("legacy:");
out.a = { mutes: allMutes().length, sess: sess.length, per: sess.map(e => [...e.walk()].filter(isMuteBtn).length),
  legacy: legacy.length, legacyMutes: legacy.map(e => [...e.walk()].filter(isMuteBtn).length),
  cls: allMutes().map(b => b.className) };
out.b = [];
for (const v of ["DELETE", null, "x", { mute: "x" }, { mute: { sessions: "r1" } }, { mute: { areas: [1, null], sessions: [1, "", null] } },
    { on: "no", kinds: 7 }]) {
  const s = rowsSnap(); if (v === "DELETE") delete s.notify; else s.notify = v;
  let err = null; try { showSnap(s); } catch (e) { err = String(e); }
  out.b.push({ err, n: allMutes().length, cls: allMutes().map(b => b.className) });
}
showSnap(rowsSnap({ notify: NOTIFY({ mute: { areas: [], sessions: ["p1"] } }) }));
out.c = ["r1", "p1", "e1", "w1"].map(id => muteOf(id) && muteOf(id).className);
const s = rowsSnap({ notify: NOTIFY({ mute: { areas: [], sessions: ["old1", "e1"] } }) }); s.groups.parked[0].prev = ["old1"];
serveRows(s); await load(); await settle();
route("/api/notify/mute", () => Promise.resolve(answer(200, { ok: true, message: "Session unmuted." })));
out.d = { p1: mstate("p1"), r1: mstate("r1"), w1: mstate("w1"), e1: mstate("e1") };
await muteOf("p1").onclick(ev); await settle();
const c = postsTo("/api/notify/mute");
out.d.n = c.length; out.d.raw = c[0] && c[0][1].body; out.d.body = c[0] && JSON.parse(c[0][1].body);
out.d.sessions = data.notify.mute.sessions.slice(); out.d.p1After = mstate("p1");
route("/api/notify/mute", () => Promise.resolve(answer(200, { ok: true, message: "Session muted: no notifications for it." })));
await muteOf("p1").onclick(ev); await settle();
out.d.body2 = bodiesTo("/api/notify/mute")[1] || null; out.d.sessions2 = data.notify.mute.sessions.slice(); out.d.p1Again = mstate("p1");
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        a = r["a"]
        self.assertEqual(a["sess"], 4)
        self.assertEqual(a["mutes"], a["sess"])
        self.assertEqual(a["per"], [1, 1, 1, 1])
        self.assertEqual(a["legacy"], 2)                       # the legacy row and the batch row
        self.assertEqual(a["legacyMutes"], [0, 0])
        self.assertEqual(a["cls"], ["mutebtn"] * 4)
        for n, b in enumerate(r["b"]):
            with self.subTest(case=n):
                self.assertIsNone(b["err"])
                self.assertEqual(b["n"], 4)
                self.assertEqual(b["cls"], ["mutebtn"] * 4)
        self.assertEqual(r["c"], ["mutebtn", "mutebtn on", "mutebtn", "mutebtn"])
        d = r["d"]
        self.assertEqual(d["p1"], MUTED + [False])               # a prev id counts (D-06)
        self.assertEqual(d["r1"][:2], ["mutebtn", "false"])
        self.assertEqual(d["w1"][:2], ["mutebtn", "false"])
        self.assertEqual(d["e1"][:2], ["mutebtn on", "true"])
        self.assertEqual(d["n"], 1)
        self.assertEqual(d["body"], {"session": "p1", "muted": False})
        self.assertNotIn("old1", d["raw"])
        self.assertEqual(d["sessions"], ["e1"])
        self.assertEqual(d["p1After"], UNMUTED + [False])
        self.assertEqual(d["body2"], {"session": "p1", "muted": True})
        self.assertEqual(d["sessions2"], ["e1", "p1"])
        self.assertEqual(d["p1Again"], MUTED + [False])

    def test_refusals_in_flight_and_older_replies(self):
        """D-10 page side, D-20: one POST at a time per row; refusals show as toast text and change nothing; an older
        or held /api/sessions reply never turns a confirmed mute back, a newer one is applied as sent."""
        r = run_page(r"""
serveRows(rowsSnap()); await load(); await settle();
if (!muteOf("r1")) return { ok: false, why: "no mute button on r1" };
const out = { ok: true };
// (a) in flight
let d = deferred(); route("/api/notify/mute", () => d.promise);
const p = muteOf("r1").onclick(ev); await settle();
out.a = { disabled: !!muteOf("r1").disabled };
redraw(); out.a.redrawn = !!muteOf("r1").disabled;
muteOf("r1").onclick(ev); await settle(); out.a.n = postsTo("/api/notify/mute").length;
d.resolve(answer(200, { ok: true, message: "Session muted: no notifications for it." })); await p; await settle();
out.a.after = mstate("r1");
// (b) refusals, each from a fresh unmuted r1
out.b = [];
for (const ans of [() => Promise.resolve(answer(400, { ok: false, message: "<b>x</b> refused" })),
    () => Promise.resolve(answer(403, { error: "forbidden" })), () => Promise.reject(new TypeError("no connection"))]) {
  await load(); await settle(); const was = mstate("r1");
  route("/api/notify/mute", ans); await muteOf("r1").onclick(ev); await settle();
  out.b.push({ was, toast: box("toast").textContent, htmls: htmls(box("toast")), now: mstate("r1") });
}
// (c) an older reply: requested before the 200, answering after it without the mute
await load(); await settle();
let n = 0; const d1 = deferred();
route("/api/sessions", () => n++ === 0 ? d1.promise : Promise.resolve(answer(200, rowsSnap({ notify: NOTIFY() }))));
const lp = load();
route("/api/notify/mute", () => Promise.resolve(answer(200, { ok: true, message: "Session muted: no notifications for it." })));
await muteOf("r1").onclick(ev); await settle();
d1.resolve(answer(200, rowsSnap())); await lp; await settle();
out.c = { older: mstate("r1") };
await load(); await settle(); out.c.newer = mstate("r1");
// (d) a held reply
serveRows(rowsSnap()); await load(); await settle();
pending = rowsSnap();
await muteOf("r1").onclick(ev); await settle(); redraw();
out.d = mstate("r1");
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertTrue(r["a"]["disabled"])
        self.assertTrue(r["a"]["redrawn"])
        self.assertEqual(r["a"]["n"], 1)
        self.assertEqual(r["a"]["after"], MUTED + [False])
        texts = ["<b>x</b> refused", "Server was restarted: reload this page first", "Page server not reachable"]
        for b, text in zip(r["b"], texts):
            with self.subTest(text=text):
                self.assertEqual(b["was"], UNMUTED + [False])
                self.assertEqual(b["toast"], text)
                self.assertEqual(b["htmls"], [])
                self.assertEqual(b["now"], UNMUTED + [False])
        self.assertEqual(r["c"]["older"], MUTED + [False])
        self.assertEqual(r["c"]["newer"], UNMUTED + [False])
        self.assertEqual(r["d"], MUTED + [False])


# ---------------------------------------------------------------- CSS: the 🔕 inside the name cell (D-21)
# Copied from tests/test_page_profiles.py (WIDTHS .. rule_for) and CssBudget.budget as a module function.
WIDTHS = (500, 990, 991, 1235, 1236, 1252, 1253, 1464, 1465, 1700)
CELLS = ("caret", "dot", "namec", "env", "sig", "dirc", "when", "cmt", "pend", "cost", "art")
GUTTER = 17          # Chrome's scrollbar gutter (html{scrollbar-gutter:stable})
SIMPLE = re.compile(r"^(\.line>)?((?:\.[\w-]+)+)$")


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


def budget(rules, w, env_classes=("win",)):
    """CssBudget.budget of tests/test_page_profiles.py: the track minimums, the visible cells and the width the row
    needs at window width `w`."""
    line = [r for r in rules if r[0] == [".line"] and "grid-template-columns" in r[1]]
    if len(line) < 4:
        raise AssertionError("fewer than four .line grid rules found")
    template = cascade(rules, ("line",), "grid-template-columns", w)
    mins = tracks(template)
    extra = {"env": env_classes}
    cells = [c for c in CELLS if cascade(rules, (c,) + tuple(extra.get(c, ())), "display", w) != "none"]
    if len(mins) != len(cells):
        raise AssertionError("at %d px: %d tracks for %d visible cells %s" % (w, len(mins), len(cells), cells))
    base = rule_for(rules, ".line")
    gap = px(base["gap"])
    lpad = sum(sides(base["padding"]))
    mpad = sum(sides(rule_for(rules, "main")["padding"]))
    border = 2 * px(rule_for(rules, ".list")["border"].split()[0])
    side = px(rule_for(rules, "#side")["width"])
    above = any(active(r, w) and r[2] is not None and "#shell" in r[0] and r[1].get("display") == "block" for r in rules)
    need = sum(mins) + gap * (len(mins) - 1) + lpad + border + mpad + (0 if above else side) + GUTTER
    return dict(mins=mins, cells=cells, need=need)


class MuteCss(unittest.TestCase):
    def test_name_cell_still_cuts_at_every_size(self):
        """D-21: pin, 🔕, 🙈 and three gaps fit in the narrowest name track with 40 px left for the name."""
        rules = css_rules(style_of(page_text()))
        mute = rule_for(rules, "button.mutebtn")
        self.assertEqual(mute.get("flex"), "none", "button.mutebtn has no flex:none rule")
        mute_w = px(mute["width"])
        pin_w = px(rule_for(rules, "button.pin")["width"])
        hide = rule_for(rules, "button.hidebtn")
        self.assertNotIn("width", hide)
        hide_w = 1.5 * px(hide["font-size"]) + sum(sides(hide["padding"]))
        gap = px(rule_for(rules, ".namec")["gap"])
        controls = pin_w + mute_w + hide_w + 3 * gap
        self.assertEqual(controls, 70)
        for w in WIDTHS:
            with self.subTest(width=w):
                b = budget(rules, w)
                room = b["mins"][b["cells"].index("namec")]
                if room == 0:
                    room = w - b["need"]
                self.assertGreaterEqual(room - controls, 40, "at %d px the name has %d px" % (w, room - controls))
                self.assertNotEqual(cascade(rules, ("mutebtn",), "display", w), "none")
        self.assertEqual(rule_for(rules, ".namec").get("min-width"), "0")
        name = rule_for(rules, ".name")
        self.assertEqual(name.get("overflow"), "hidden")
        self.assertEqual(name.get("text-overflow"), "ellipsis")
        self.assertEqual(name.get("white-space"), "nowrap")


# ---------------------------------------------------------------- Settings: the screen and Notifications (D-15, D-16, D-18)
SNAP_MUTED = r"""
const SNAP = rowsSnap({ notify: NOTIFY({ mute: { areas: [{ env: "wsl", name: "home" }], sessions: ["e1", "gone-id"] } }) });
"""
WIN_ONLY = "Notifications show on Windows only. These settings are still saved."
KINDS_RULE = 'notify_kinds must be an object with only "prompt" and "question", each true or false; nothing saved.'


@unittest.skipUnless(NODE, "node is not installed")
class SettingsPanel(unittest.TestCase):
    def test_item_opens_the_panel_with_notifications(self):
        """D-15: Settings opens #settingsp and reads /api/config once; nothing reads it at load or on a timer;
        the Notifications section shows the switch, the kinds, the delay, the projects and the muted sessions."""
        r = run_page(SNAP_MUTED + r"""
serveRows(SNAP); await load(); await settle();
serveConfig(cfgOf({ notify_after: 5, areas: AREAS_FX }));
const out = { gets0: getsOf("/api/config").length, kids0: sbox().children.length };
await fireEvery(30000); await fireEvery(1000);
out.gets1 = getsOf("/api/config").length;
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
out.ok = true; out.hidden = sbox().hidden; out.gets = getsOf("/api/config").length; out.text = sbox().textContent;
out.close = !!sbtnIn("Close");
out.sw = check("Windows notifications") ? check("Windows notifications").checked : null;
out.kinds = ["✋ a permission prompt", "❓ a question"].map(l => check(l) ? check(l).checked : null);
out.after = afterBox() ? afterBox().value : null;
out.projects = projects(); out.sessions = sessEntries(); out.htmls = htmls(sbox());
out.menu = !!settingsMenu(); out.items = navBtns().map(b => b.textContent);
sbtnIn("Close").onclick(ev); out.closed = sbox().hidden;
await fireEvery(30000); out.gets2 = getsOf("/api/config").length;
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertEqual([r["gets0"], r["kids0"], r["gets1"]], [0, 0, 0])
        self.assertIs(r["hidden"], False)
        self.assertEqual(r["gets"], 1)
        text, at = r["text"], -1
        for part in ("Settings", "Display", "Theme", "Last active", "Region", "Notifications", "Takes effect at once",
                     "Windows notifications", "Notify when", "✋ a permission prompt", "❓ a question", "After", "seconds",
                     "Projects", "Muted sessions"):
            with self.subTest(part=part):
                n = text.find(part, at + 1)
                self.assertGreater(n, at, part + " missing or out of order")
                at = n
        self.assertTrue(r["close"])
        self.assertIs(r["sw"], True)
        self.assertEqual(r["kinds"], [True, True])
        self.assertEqual(r["after"], "5")
        self.assertEqual(r["projects"], [["windows", "work", "work", "Mute", "false"], ["wsl", "home", "home (WSL)", "Muted", "true"],
                                         ["windows", "", "Others", "Mute", "false"], ["wsl", "", "Others (WSL)", "Mute", "false"]])
        self.assertEqual(r["sessions"], [["e1", "session e1"], ["gone-id", "gone-id"]])
        self.assertNotIn("Windows only", text)
        self.assertEqual(r["htmls"], [])
        self.assertIs(r["menu"], False)   # the screen opens at once: no menu first
        self.assertEqual(r["items"], ["Display", "Notifications", "Projects", "Profiles", "Hubs", "Session move", "Server",
                                      "Advanced"])
        self.assertIs(r["closed"], True)
        self.assertEqual(r["gets2"], 1)

    def test_region_section_uses_the_region_control(self):
        """D-18: the Region section names the Region and opens the phase 5 Region panel, whose Save shows at once."""
        r = run_page(r"""
serveRows(rowsSnap({ timezone: "Asia/Singapore" })); await load(); await settle();
serveConfig(cfgOf({ notify_after: 5 }));
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
const out = { ok: true, text: sbox().textContent };
if (!sbtnIn("Change Region")) return { ok: false, why: "no Change Region button" };
sbtnIn("Change Region").onclick(ev); out.region = box("region").hidden;
field("Region", box("region")).value = "Europe/London";
route("/api/timezone", () => Promise.resolve(answer(200, { ok: true, timezone: "Europe/London", message: "Region set to Europe/London." })));
await btn("Save", box("region")).onclick(); await settle();
const c = postsTo("/api/timezone");
out.n = c.length; out.tok = c[0] && c[0][1].headers["X-Tracker-Token"] === TOKEN; out.body = c[0] && JSON.parse(c[0][1].body);
out.after = sbox().textContent;
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        for part in ("Region of this machine: Asia/Singapore", "Times on this page are in Asia/Singapore",
                     "Kept in tracker-machine.json: Reset to last and Reset to default do not change it."):
            self.assertIn(part, r["text"])
        self.assertIs(r["region"], False)
        self.assertEqual(r["n"], 1)
        self.assertTrue(r["tok"])
        self.assertEqual(r["body"], {"timezone": "Europe/London"})
        self.assertIn("Region of this machine: Europe/London", r["after"])


@unittest.skipUnless(NODE, "node is not installed")
class NotifySection(unittest.TestCase):
    def test_switch_kinds_and_delay_save(self):
        """NOTE-01, NOTE-03, D-01: the switch, the kinds and the delay each post one key; a 400 shows its message and
        the confirmed state; one POST of the panel at a time, so two quick kind toggles never lose the first."""
        r = run_page(consts(KINDS_RULE=KINDS_RULE) + r"""
serveRows(rowsSnap()); await load(); await settle();
let hold = null, refuse = null;
serveConfig(cfgOf({ notify_after: 5, areas: AREAS_FX }), b => hold ? hold.promise : Promise.resolve(refuse ||
  answer(200, { ok: true, message: b.key + " saved." })));
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
if (!check("Windows notifications")) return { ok: false, why: "no Windows notifications switch" };
const out = { ok: true }, P = () => postsTo("/api/config").length;
let g0 = getsOf("/api/config").length;
let c = check("Windows notifications"); c.checked = false; await c.onchange(); await settle();
let p = postsTo("/api/config")[0];
out.off = { body: JSON.parse(p[1].body), tok: p[1].headers["X-Tracker-Token"] === TOKEN, ct: p[1].headers["Content-Type"],
  on: data.notify.on, ticked: check("Windows notifications").checked, msgs: msgs(), gets: getsOf("/api/config").length - g0 };
c = check("Windows notifications"); c.checked = true; await c.onchange(); await settle();
out.onBody = bodiesTo("/api/config")[1]; out.onNow = data.notify.on;
// two quick kind toggles
hold = deferred(); const n0 = P();
c = check("✋ a permission prompt"); c.checked = false; const p1 = c.onchange(); await settle();
out.busy = ["✋ a permission prompt", "❓ a question", "Windows notifications"].map(l => !!check(l).disabled);
out.afterBusy = !!afterBox().disabled; out.projBusy = !!projBtn("windows", "work").disabled;
c = check("❓ a question"); c.checked = false; c.onchange(); await settle();
out.inFlight = P() - n0;
hold.resolve(answer(200, { ok: true, message: "notify_kinds saved." })); hold = null; await p1; await settle();
out.kinds = Object.assign({}, data.notify.kinds); out.qTicked = check("❓ a question").checked; out.freed = !!check("❓ a question").disabled;
c = check("❓ a question"); c.checked = false; await c.onchange(); await settle();
out.kindsBody = bodiesTo("/api/config").slice(-1)[0]; out.kinds2 = Object.assign({}, data.notify.kinds);
// a refused kind toggle
refuse = answer(400, { ok: false, message: KINDS_RULE });
c = check("✋ a permission prompt"); c.checked = true; await c.onchange(); await settle(); refuse = null;
out.refused = { msgs: msgs(), ticked: check("✋ a permission prompt").checked, kinds: Object.assign({}, data.notify.kinds) };
// After
const n1 = P();
afterBox().value = "12"; await afterBox().onkeydown({ key: "Enter", preventDefault() {} }); await settle();
out.afterBody = bodiesTo("/api/config").slice(-1)[0]; out.afterN = P() - n1;
const n2 = P();
afterBox().value = ""; await saveNear(afterBox()).onclick(ev); await settle();
out.empty = { msgs: msgs(), n: P() - n2 };
afterBox().value = "abc"; await saveNear(afterBox()).onclick(ev); await settle();
out.abc = { msgs: msgs(), n: P() - n2, box: afterBox().value };
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        off = r["off"]
        self.assertEqual(off["body"], {"key": "notify", "value": False})
        self.assertTrue(off["tok"])
        self.assertEqual(off["ct"], "application/json")
        self.assertIs(off["on"], False)
        self.assertIs(off["ticked"], False)
        self.assertIn(["notify saved.", False], off["msgs"])
        self.assertEqual(off["gets"], 1)
        self.assertEqual(r["onBody"], {"key": "notify", "value": True})
        self.assertIs(r["onNow"], True)
        self.assertEqual(r["busy"], [True, True, True])
        self.assertTrue(r["afterBusy"])
        self.assertTrue(r["projBusy"])
        self.assertEqual(r["inFlight"], 1)
        self.assertEqual(r["kinds"], {"prompt": False, "question": True})
        self.assertIs(r["qTicked"], True)
        self.assertIs(r["freed"], False)
        self.assertEqual(r["kindsBody"], {"key": "notify_kinds", "value": {"prompt": False, "question": False}})
        self.assertEqual(r["kinds2"], {"prompt": False, "question": False})
        self.assertIn([KINDS_RULE, True], r["refused"]["msgs"])
        self.assertIs(r["refused"]["ticked"], False)
        self.assertEqual(r["refused"]["kinds"], {"prompt": False, "question": False})
        self.assertEqual(r["afterBody"], {"key": "notify_after", "value": 12})
        self.assertIsInstance(r["afterBody"]["value"], int)
        self.assertEqual(r["afterN"], 1)
        self.assertIn(["Type a number of seconds first.", True], r["empty"]["msgs"])
        self.assertEqual(r["empty"]["n"], 0)
        self.assertIn(["notify_after must be a number of seconds; nothing saved.", True], r["abc"]["msgs"])
        self.assertEqual(r["abc"]["n"], 0)
        self.assertEqual(r["abc"]["box"], "abc")

    def test_project_and_session_mutes(self):
        """NOTE-02 page side: project mutes (Others and Others (WSL) included; names compared as area_key does), stale
        project entries, muted sessions (a prev id counts, D-06) with Unmute, one panel POST at a time."""
        mute_fx = r"""
const mbodies = [];
function muteAnswer(b) { mbodies.push(b); return Promise.resolve(answer(200, { ok: true, message: b.area ?
  (b.muted ? "Project muted: no notifications for its sessions." : "Project unmuted.") :
  (b.muted ? "Session muted: no notifications for it." : "Session unmuted.") })); }
let hold = null;
route("/api/notify/mute", opts => { const b = JSON.parse(opts.body); return hold ? (mbodies.push(b), hold.promise) : muteAnswer(b); });
serveConfig(cfgOf({ notify_after: 5, areas: AREAS_FX }));
"""
        r = run_page(mute_fx + r"""
serveRows(rowsSnap({ notify: NOTIFY({ mute: { areas: [{ env: "wsl", name: "home" }], sessions: [] } }) })); await load(); await settle();
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
if (!projBtn("windows", "work")) return { ok: false, why: "no project entries" };
const out = { ok: true, steps: [] };
for (const [env, name] of [["windows", "work"], ["wsl", "home"], ["windows", ""], ["wsl", ""]]) {
  const n = mbodies.length; await projBtn(env, name).onclick(ev); await settle();
  out.steps.push({ body: mbodies[n] || null, n: mbodies.length - n, text: projBtn(env, name).textContent,
    pressed: projBtn(env, name).getAttribute("aria-pressed"), areas: copyOf(data.notify.mute.areas), msgs: msgs() });
}
hold = deferred(); const n0 = mbodies.length;
const p = projBtn("windows", "work").onclick(ev); await settle();
out.busy = projects().map(x => !!projBtn(x[0], x[1]).disabled);
projBtn("wsl", "home").onclick(ev); await settle(); out.inFlight = mbodies.length - n0;
hold.resolve(answer(200, { ok: true, message: "Project unmuted." })); hold = null; await p; await settle();
out.freed = projects().map(x => !!projBtn(x[0], x[1]).disabled);
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        s = r["steps"]
        self.assertEqual(s[0]["body"], {"area": {"env": "windows", "name": "work"}, "muted": True})
        self.assertEqual([s[0]["text"], s[0]["pressed"]], ["Muted", "true"])
        self.assertIn({"env": "windows", "name": "work"}, s[0]["areas"])
        self.assertIn(["Project muted: no notifications for its sessions.", False], s[0]["msgs"])
        self.assertEqual(s[1]["body"], {"area": {"env": "wsl", "name": "home"}, "muted": False})
        self.assertEqual([s[1]["text"], s[1]["pressed"]], ["Mute", "false"])
        self.assertNotIn({"env": "wsl", "name": "home"}, s[1]["areas"])
        self.assertEqual(s[2]["body"], {"area": {"env": "windows", "name": ""}, "muted": True})
        self.assertEqual(s[3]["body"], {"area": {"env": "wsl", "name": ""}, "muted": True})
        self.assertEqual([x["n"] for x in s], [1, 1, 1, 1])
        self.assertEqual(s[3]["text"], "Muted")
        self.assertEqual(r["busy"], [True] * 4)
        self.assertEqual(r["inFlight"], 1)
        self.assertEqual(r["freed"], [False] * 4)

        r = run_page(mute_fx + r"""
serveRows(rowsSnap({ notify: NOTIFY({ mute: { areas: [{ env: "windows", name: " Work " }, { env: "windows", name: "Old project" }], sessions: [] } }) }));
await load(); await settle();
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
const out = { ok: true, projects: projects() };
await projBtn("windows", "Old project").onclick(ev); await settle();
out.body = mbodies[0] || null; out.after = projects();
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertIn(["windows", "work", "work", "Muted", "true"], r["projects"])
        self.assertEqual(r["projects"][-1], ["windows", "Old project", "Old project (not a project area now)", "Muted", "true"])
        self.assertEqual(r["body"], {"area": {"env": "windows", "name": "Old project"}, "muted": False})
        self.assertNotIn("Old project", [p[1] for p in r["after"]])

        r = run_page(mute_fx + r"""
const S = rowsSnap({ notify: NOTIFY({ mute: { areas: [], sessions: ["e1", "old1", "gone-id"] } }) }); S.groups.parked[0].prev = ["old1"];
serveRows(S); await load(); await settle();
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
if (!unmuteBtn("p1")) return { ok: false, why: "no muted session entries" };
const out = { ok: true, entries: sessEntries(), p1Row: mstate("p1") };
await unmuteBtn("p1").onclick(ev); await settle();
out.p1 = { body: mbodies[0] || null, raw: JSON.stringify(mbodies[0]), sessions: data.notify.mute.sessions.slice(), entries: sessEntries() };
await unmuteBtn("e1").onclick(ev); await settle();
out.e1 = { body: mbodies[1] || null, entries: sessEntries(), row: mstate("e1") };
await unmuteBtn("gone-id").onclick(ev); await settle();
out.gone = { body: mbodies[2] || null, sessions: data.notify.mute.sessions.slice(), text: sbox().textContent, entries: sessEntries() };
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertEqual(r["entries"], [["p1", "session p1"], ["e1", "session e1"], ["gone-id", "gone-id"]])
        self.assertEqual(r["p1Row"][:2], ["mutebtn on", "true"])
        self.assertEqual(r["p1"]["body"], {"session": "p1", "muted": False})
        self.assertNotIn("old1", r["p1"]["raw"])
        self.assertEqual(r["p1"]["sessions"], ["e1", "gone-id"])
        self.assertEqual(r["p1"]["entries"], [["e1", "session e1"], ["gone-id", "gone-id"]])
        self.assertEqual(r["e1"]["body"], {"session": "e1", "muted": False})
        self.assertEqual(r["e1"]["entries"], [["gone-id", "gone-id"]])
        self.assertEqual(r["e1"]["row"][:2], ["mutebtn", "false"])
        self.assertEqual(r["gone"]["body"], {"session": "gone-id", "muted": False})
        self.assertEqual(r["gone"]["sessions"], [])
        self.assertEqual(r["gone"]["entries"], [])
        self.assertIn("Muted sessions: none", r["gone"]["text"])

    def test_off_windows_old_answer_and_text_only(self):
        """D-16, D-12 empty, T-05.1-10: off Windows the section says so and still saves; an answer with no notify key
        is all on and nothing muted; area and row names are text only."""
        r = run_page(r"""
serveRows(rowsSnap({ notify: NOTIFY({ windows: false }) })); await load(); await settle();
serveConfig(cfgOf({ notify_after: 5 }));
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
const out = { ok: true, text: sbox().textContent };
const c = check("Windows notifications"); c.checked = false; await c.onchange(); await settle();
out.body = bodiesTo("/api/config")[0] || null;
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertIn(WIN_ONLY, r["text"])
        self.assertEqual(r["body"], {"key": "notify", "value": False})

        r = run_page(r"""
const S = rowsSnap(); delete S.notify; serveRows(S); await load(); await settle();
serveConfig(cfgOf({}));
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
return { ok: true, text: sbox().textContent, sw: check("Windows notifications") && check("Windows notifications").checked,
  kinds: ["✋ a permission prompt", "❓ a question"].map(l => check(l) ? check(l).checked : null), projects: projects() };
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertIs(r["sw"], True)
        self.assertEqual(r["kinds"], [True, True])
        self.assertEqual([p[3] for p in r["projects"]], ["Mute"] * 4)
        self.assertIn("Muted sessions: none", r["text"])
        self.assertNotIn("Windows only", r["text"])

        r = run_page(r"""
const S = rowsSnap({ areas: [{ name: "<b>a</b>", env: "windows", folders: ["C:\\work"] }],
  notify: NOTIFY({ mute: { areas: [], sessions: ["r1"] } }) });
S.groups.running[0].name = "<b>r</b>"; serveRows(S); await load(); await settle();
serveConfig(cfgOf({}));
let err = null; try { if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" }; } catch (e) { err = String(e); }
return { ok: true, err, text: sbox().textContent, htmls: htmls(sbox()) };
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertIsNone(r["err"])
        self.assertIn("<b>a</b>", r["text"])
        self.assertIn("<b>r</b>", r["text"])
        self.assertEqual(r["htmls"], [])


# ---------------------------------------------------------------- the key list, the Connections and the Resets (D-15..D-17, D-25, D-26, D-39, D-40)
HUBS_RULE = ('hubs must be a list of {"url": "http://<host>:<port>"} entries with http:// or https:// addresses, each hub '
             'listed once; nothing saved.')
SECRET = "tok-planted-0001"
REFRESH = "Takes effect at the next refresh"
UNUSED = "Not used by the tracker"
NOT_IN_FILE = "Not in the file: the default is used."
KEPT = "Kept in tracker-machine.json: Reset to last and Reset to default do not change it."
STILL_CONFIG = ("Still read from tracker-config.json: the next save here or the next page server start moves it to "
                "tracker-machine.json.")
HUB_SETUP_LINE = ("Hub setup is the guided way to join or leave a hub; hub tokens are kept in tracker-machine.json and never "
                  "shown here.")
TOKEN_LINE = "Removing a hub here keeps its token; Leave hub in Hub setup removes both."
NO_CONN = "Not available: the page server sent no connection settings."
ASK_RULE = "ask_paragraphs must be a whole number from 1 to 5; nothing saved."
BROKEN = ("tracker-config.json does not parse (line 3). Saves are refused until it is fixed; Reset to last or Reset to "
          "default replaces it.")
BACKUP_LINE = "The text that cannot be read becomes the last backup when you use a Reset."
KEPT_SENTENCE = "The hub link and the work profiles (Connections) are kept. Reset to last undoes it."
ASK_DEFAULT = "Replace the settings with the defaults? This removes: areas, ignore. " + KEPT_SENTENCE
ASK_DEFAULT_NONE = "Replace the settings with the defaults? " + KEPT_SENTENCE
ASK_DEFAULT_EXCLUDED = ("Replace the settings with the defaults? areas, exclude_areas and ignore are kept, so the "
                        "projects and folders they exclude are still not sent to a hub. diff stays as it is. "
                        + KEPT_SENTENCE)
ASK_DEFAULT_BROKEN = "Replace the settings with the defaults? The file that cannot be read becomes the last backup. " + KEPT_SENTENCE
ASK_LAST = ("Put back the settings from before the last change? exclude_areas, ignore and diff stay as they are now "
            "(areas too while exclude_areas is in use). Reset to last again undoes it.")
NO_LAST = "There is no last backup (tracker-config.json.last) yet; nothing changed."
TEXTS = consts(HUBS_RULE=HUBS_RULE, SECRET=SECRET, ASK_RULE=ASK_RULE, BROKEN=BROKEN, NO_LAST=NO_LAST)


@unittest.skipUnless(NODE, "node is not installed")
class KeyList(unittest.TestCase):
    def test_every_other_key_with_value_default_and_effect(self):
        """D-16: every key of `keys` other than the notify keys, hubs and profiles, in order, with its effect, its
        default and its value; Remove only for keys in the file; the Reset row and Close follow."""
        r = run_page(TEXTS + r"""
serveRows(rowsSnap()); await load(); await settle();
serveConfig(cfgOf({ notify_after: 5, areas: AREAS_FX, hubs: [{ url: "http://office-laptop:47999" }], ask_paragraphs: 2, my_note: "x" }));
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
if (!keyBox("areas")) return { ok: false, why: "no key list" };
const out = { ok: true, keys: keyKeys(), text: {}, ctl: {}, remove: {} };
for (const k of out.keys) { out.text[k] = keyText(k); const c = keyCtl(k);
  out.ctl[k] = c ? [c.tagName, c.tagName === "INPUT" ? c.type : null, c.value] : null; out.remove[k] = inBox(keyBox(k), "Remove").length; }
out.areasJson = JSON.stringify(AREAS_FX, null, 2);
out.order = [walkOrder(keyBox("my_note")), walkOrder(sbtnIn("Reset to last")), walkOrder(sbtnIn("Reset to default")), walkOrder(sbtnIn("Close"))];
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertEqual(r["keys"], ["areas", "exclude_areas", "ignore", "ask_patterns", "ask_paragraphs", "diff", "my_note"])
        t = r["text"]
        for k in ("areas", "exclude_areas", "ignore", "ask_patterns", "ask_paragraphs", "diff"):
            self.assertIn(REFRESH, t[k], k)
            self.assertNotIn(UNUSED, t[k], k)
        self.assertIn(UNUSED, t["my_note"])
        self.assertIn('Default: ["default"]', t["ask_patterns"])
        self.assertIn("Default: 1", t["ask_paragraphs"])
        for k in ("areas", "exclude_areas", "ignore", "diff", "my_note"):
            self.assertIn("Default: none (the key is left out)", t[k], k)
        self.assertEqual(r["ctl"]["areas"], ["TEXTAREA", None, r["areasJson"]])
        self.assertEqual(r["ctl"]["ask_paragraphs"], ["INPUT", "number", "2"])
        self.assertEqual(r["ctl"]["my_note"], ["TEXTAREA", None, '"x"'])
        for k in ("exclude_areas", "ignore", "ask_patterns"):
            self.assertIn(NOT_IN_FILE, t[k], k)
            self.assertEqual(r["ctl"][k][2], "", k)
        self.assertEqual(r["ctl"]["ask_patterns"][0], "TEXTAREA")
        self.assertIsNone(r["ctl"]["diff"])   # shown, never edited, from the page
        self.assertEqual(r["remove"], {"areas": 1, "exclude_areas": 0, "ignore": 0, "ask_patterns": 0, "ask_paragraphs": 1,
                                       "diff": 0, "my_note": 1})
        o = r["order"]   # Close sits at the top of the screen
        self.assertTrue(0 <= o[3] < o[0] < o[1] < o[2], o)

    def test_save_refuse_remove_and_in_flight(self):
        """CFG-01, D-09, D-14 page side: Save posts the parsed value; a 400 message stays beside the key and the typed
        text stays; page refusals post nothing; Remove; one POST of the panel at a time; nothing in browser storage."""
        r = run_page(TEXTS + r"""
serveRows(rowsSnap()); await load(); await settle();
let hold = null, next = null;
serveConfig(cfgOf({ notify_after: 5, areas: AREAS_FX, ask_paragraphs: 2, my_note: "x" }), b => {
  if (hold) return hold.promise; const a = next; next = null; return Promise.resolve(a || answer(200, { ok: true, message: b.key + " saved." })); });
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
if (!keyBox("areas")) return { ok: false, why: "no key list" };
const out = { ok: true }, P = () => postsTo("/api/config").length, AREAS_TEXT = '[{"name": "work", "env": "windows", "folders": ["C:/work"]}]';
let g0 = getsOf("/api/config").length;
keyCtl("areas").value = AREAS_TEXT; await inBox(keyBox("areas"), "Save")[0].onclick(ev); await settle();
let c = postsTo("/api/config")[0];
out.areas = { body: JSON.parse(c[1].body), tok: c[1].headers["X-Tracker-Token"] === TOKEN, msgs: keyMsgs("areas"), gets: getsOf("/api/config").length - g0 };
next = answer(400, { ok: false, message: ASK_RULE });
keyCtl("ask_paragraphs").value = "9"; await inBox(keyBox("ask_paragraphs"), "Save")[0].onclick(ev); await settle();
out.ask = { body: bodiesTo("/api/config").slice(-1)[0], msgs: keyMsgs("ask_paragraphs") };
await loadConfig(); await settle(); out.ask.box = keyCtl("ask_paragraphs").value;
let n = P();
keyCtl("ask_paragraphs").value = "two"; await inBox(keyBox("ask_paragraphs"), "Save")[0].onclick(ev); await settle();
out.two = { msgs: keyMsgs("ask_paragraphs"), n: P() - n };
keyCtl("my_note").value = ""; await inBox(keyBox("my_note"), "Save")[0].onclick(ev); await settle();
out.empty = { msgs: keyMsgs("my_note"), n: P() - n };
keyCtl("my_note").value = '{"a":'; await inBox(keyBox("my_note"), "Save")[0].onclick(ev); await settle();
out.bad = { msgs: keyMsgs("my_note"), n: P() - n, box: keyCtl("my_note").value };
await inBox(keyBox("my_note"), "Remove")[0].onclick(ev); await settle();
out.remove = bodiesTo("/api/config").slice(-1)[0];
hold = deferred(); n = P();
keyCtl("areas").value = AREAS_TEXT; const p = inBox(keyBox("areas"), "Save")[0].onclick(ev); await settle();
out.busy = { names: writeButtons().map(b => b.textContent.trim()), off: writeButtons().map(b => !!b.disabled),
  sw: !!check("Windows notifications").disabled, conn: ["hubs", "profiles"].map(k => inBox(connBox(k), "Save").map(b => !!b.disabled)) };
await inBox(keyBox("areas"), "Save")[0].onclick(ev); await settle(); out.busy.n = P() - n;
hold.resolve(answer(200, { ok: true, message: "areas saved." })); hold = null; await p; await settle();
out.freed = writeButtons().filter(b => b.textContent.trim() !== "Reset to last" || true).map(b => !!b.disabled);
savePageState(); out.writes = writes.slice();
out.state = (() => { try { return Object.keys(JSON.parse(sessionStorage.getItem("pageState") || "{}")); } catch (e) { return ["unreadable"]; } })();
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        a = r["areas"]
        self.assertEqual(a["body"], {"key": "areas", "value": [{"name": "work", "env": "windows", "folders": ["C:/work"]}]})
        self.assertTrue(a["tok"])
        self.assertIn(["areas saved.", False], a["msgs"])
        self.assertEqual(a["gets"], 2)   # areas is read again first, to judge what a save lets out
        self.assertEqual(r["ask"]["body"], {"key": "ask_paragraphs", "value": 9})
        self.assertIsInstance(r["ask"]["body"]["value"], int)
        self.assertIn([ASK_RULE, True], r["ask"]["msgs"])
        self.assertEqual(r["ask"]["box"], "9")
        self.assertIn(["ask_paragraphs must be a number; nothing saved.", True], r["two"]["msgs"])
        self.assertEqual(r["two"]["n"], 0)
        self.assertIn(["Type a value first, or use Remove.", True], r["empty"]["msgs"])
        self.assertEqual(r["empty"]["n"], 0)
        self.assertIn(["Not valid JSON; nothing saved.", True], r["bad"]["msgs"])
        self.assertEqual(r["bad"]["n"], 0)
        self.assertEqual(r["bad"]["box"], '{"a":')
        self.assertEqual(r["remove"], {"key": "my_note", "remove": True})
        b = r["busy"]
        for name in ("Save", "Remove", "Reset to last", "Reset to default"):
            self.assertIn(name, b["names"])
        self.assertTrue(all(b["off"]), b)
        self.assertTrue(b["sw"])
        self.assertEqual(b["conn"], [[True], [True]])
        self.assertEqual(b["n"], 1)
        self.assertFalse(any(r["freed"]))
        for w in r["writes"]:
            for word in ("notify", "mute", "my_note", "C:/work", "office-laptop:47999"):
                self.assertNotIn(word, w)
        for k in r["state"]:
            for word in ("settings", "cfg", "conn"):
                self.assertNotIn(word, k.lower())

    def test_odd_keys_and_markup_are_text(self):
        """CFG-01 encoding and ordering, T-05.1-10, T-05.1-16: odd keys are plain keys, markup anywhere is text only."""
        r = run_page(TEXTS + r"""
const S = rowsSnap({ areas: [{ name: "<b>a</b>", env: "windows", folders: ["C:\\work"] }] });
serveRows(S); await load(); await settle();
const before = htmls(box("main"));
const config = JSON.parse('{"notify_after": 5, "<b>k</b>": "<i>v</i>", "constructor": 1, "__proto__": {"x": 1}, "my_flag": true}');
const conn = copyOf(CONN_FX); conn.problem = "<b>p</b>"; conn.profiles[0].label = "<i>l</i>";
serveConfig(cfgOf(config, { connections: conn }), b => Promise.resolve(b.key === "<b>k</b>" ? answer(400, { ok: false, message: "<b>m</b>" }) :
  answer(200, { ok: true, message: "saved." })));
let err = null;
try { if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
  if (!keyBox("constructor")) return { ok: false, why: "no key list" };
  await inBox(keyBox("<b>k</b>"), "Save")[0].onclick(ev); await settle();
} catch (e) { err = String(e && e.stack || e); }
const out = { ok: true, err, keys: keyKeys(), unused: ["<b>k</b>", "constructor", "__proto__", "my_flag"].map(k => (keyText(k) || "").includes("Not used by the tracker")),
  text: sbox().textContent, values: under().filter(e => e.tagName === "TEXTAREA" || e.tagName === "INPUT").map(e => e.value),
  profiles: connCtl("profiles") ? connCtl("profiles").value : null,
  htmls: htmls(sbox()), main: htmls(box("main")), before, toast: htmls(box("toast")),
  ctor: keyCtl("constructor") ? [keyCtl("constructor").type, keyCtl("constructor").value] : null,
  flag: keyCtl("my_flag") ? [keyCtl("my_flag").type, keyCtl("my_flag").checked] : null };
const f = keyCtl("my_flag"); if (f) { f.checked = false; await f.onchange(); await settle(); }
out.flagBody = bodiesTo("/api/config").slice(-1)[0] || null;
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertIsNone(r["err"])
        self.assertEqual(r["keys"][-4:], ["<b>k</b>", "constructor", "__proto__", "my_flag"])
        self.assertEqual(r["keys"].index("<b>k</b>"), r["keys"].index("diff") + 1)
        self.assertEqual(r["unused"], [True] * 4)
        shown = r["text"] + "\n".join(r["values"])
        for s in ("<b>k</b>", "<i>v</i>", "<b>a</b>", "<b>p</b>", "<b>m</b>"):
            self.assertIn(s, shown)
        self.assertIn("<i>l</i>", r["profiles"])
        for s in ("<b>k</b>", "<i>v</i>", "<b>a</b>", "<b>p</b>", "<b>m</b>", "<i>l</i>"):
            for h in r["htmls"] + r["toast"]:
                self.assertNotIn(s, h)
        self.assertEqual(r["htmls"], [])
        self.assertEqual(r["main"], r["before"])
        self.assertEqual(r["ctor"], ["number", "1"])
        self.assertEqual(r["flag"], ["checkbox", True])
        self.assertEqual(r["flagBody"], {"key": "my_flag", "value": False})


@unittest.skipUnless(NODE, "node is not installed")
class ConnectionsSection(unittest.TestCase):
    def test_section_shows_both_keys_with_source_and_notes(self):
        """D-17, D-39, D-40, A-7, T-05.1-15: hubs then profiles from the connections block, with source, effect and the
        hub notes; never a token; never a key row; a missing or malformed block shows no box and no Save."""
        r = run_page(TEXTS + r"""
serveRows(rowsSnap()); await load(); await settle();
const conn = copyOf(CONN_FX); conn.hub_tokens = { "http://office-laptop:47999": SECRET };
serveConfig(cfgOf({ notify_after: 5, areas: AREAS_FX, ask_paragraphs: 2, my_note: "x" }, { connections: conn, hub_tokens: { "http://office-laptop:47999": SECRET } }));
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
if (!connBox("hubs")) return { ok: false, why: "no Connections section" };
const head = headingEl("Connections (never reset)");
const out = { ok: true, head: !!head, where: [inSec("advanced", head), inSec("advanced", connBox("profiles")),
  [...box("setraw").walk()].includes(connBox("hubs")), [...box("setraw").walk()].some(e => e.textContent === "Connections (never reset)")],
  hubs: connText("hubs"), profiles: connText("profiles"),
  hubsCtl: [labelOf(connCtl("hubs")), connCtl("hubs").value], profilesCtl: connCtl("profiles").value,
  hubsBtns: [inBox(connBox("hubs"), "Save").length, inBox(connBox("hubs"), "Remove").length],
  profilesBtns: [inBox(connBox("profiles"), "Save").length, inBox(connBox("profiles"), "Remove").length],
  secret: under().some(e => [e.textContent, e.value, e.title].some(v => String(v || "").includes(SECRET))),
  keyRows: [!!keyBox("hubs"), !!keyBox("profiles")], hubsJson: JSON.stringify(CONN_FX.hubs, null, 2),
  profilesJson: JSON.stringify(CONN_FX.profiles, null, 2) };
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertTrue(r["head"])
        self.assertEqual(r["where"], [True, True, True, True])
        for s in ("hubs", "Takes effect at the next push", KEPT, HUB_SETUP_LINE, TOKEN_LINE):
            self.assertIn(s, r["hubs"])
        self.assertEqual(r["hubsCtl"], ["Hubs as text", r["hubsJson"]])
        self.assertEqual(r["hubsBtns"], [1, 0])
        for s in ("profiles", "Takes effect after Restart server", STILL_CONFIG):
            self.assertIn(s, r["profiles"])
        for s in (HUB_SETUP_LINE, TOKEN_LINE):
            self.assertNotIn(s, r["profiles"])
        self.assertEqual(r["profilesCtl"], r["profilesJson"])
        self.assertEqual(r["profilesBtns"], [1, 0])
        self.assertFalse(r["secret"])
        self.assertEqual(r["keyRows"], [False, False])

        r = run_page(TEXTS + r"""
serveRows(rowsSnap()); await load(); await settle();
serveConfig(cfgOf({ notify_after: 5 }, { connections: { hubs: null, profiles: [], from: { hubs: "", profiles: "machine" },
  problem: "Cannot read tracker-machine.json (not valid JSON)" } }));
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
if (!connBox("hubs")) return { ok: false, why: "no Connections section" };
const probIn = k => [...secBox(k).walk()].find(e => e.textContent === "Cannot read tracker-machine.json (not valid JSON)" && e.classList.contains("err"));
const prob = probIn("advanced");
return { ok: true, hubs: [connCtl("hubs").value, connText("hubs")], profiles: [connCtl("profiles").value, connText("profiles")],
  rows: !!probIn("profiles"), order: [walkOrder(headingEl("Connections (never reset)")), walkOrder(prob), walkOrder(connBox("profiles"))] };
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertEqual(r["hubs"][0], "[]")
        self.assertIn("Not set.", r["hubs"][1])
        self.assertEqual(r["profiles"][0], "[]")
        self.assertIn(KEPT, r["profiles"][1])
        o = r["order"]
        self.assertTrue(0 <= o[0] < o[1] < o[2], o)
        self.assertTrue(r["rows"])   # Profiles says it too

        r = run_page(TEXTS + r"""
serveRows(rowsSnap()); await load(); await settle();
serveConfig(cfgOf({ areas: AREAS_FX, hubs: [{ url: "http://hub.example:47999" }], profiles: [{ dir: "C:/home/demo/.claude", label: "home" }],
  my_note: "x" }, { keys: [...CONFIG_KEYS, "hubs", "profiles", "my_note"] }));
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
return { ok: true, rows: [!!keyBox("hubs"), !!keyBox("profiles"), !!keyBox("my_note")], hubs: connCtl("hubs") ? connCtl("hubs").value : null,
  want: JSON.stringify(CONN_FX.hubs, null, 2) };
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertEqual(r["rows"], [False, False, True])
        self.assertEqual(r["hubs"], r["want"])

        r = run_page(TEXTS + r"""
serveRows(rowsSnap()); await load(); await settle();
const out = { ok: true, missing: [], odd: [] };
for (const c of ["DELETE", null, "x", [1]]) {
  const s = cfgOf({ notify_after: 5 }); if (c === "DELETE") delete s.connections; else s.connections = c; serveConfig(s);
  let err = null; try { if (!settingsOpen) await openSettingsPanel(); else { await loadConfig(); await settle(); } } catch (e) { err = String(e); }
  out.missing.push({ err, head: !!headingEl("Connections (never reset)"), text: sbox().textContent.includes("Not available: the page server sent no connection settings."),
    boxes: [!!connBox("hubs"), !!connBox("profiles")], areas: under().filter(e => e.tagName === "TEXTAREA" && String(e.id || "").startsWith("set-conn-")).length });
}
for (const c of [{ hubs: 5, from: "x" }, { from: { hubs: "weird" }, problem: 7 }]) {
  serveConfig(cfgOf({ notify_after: 5 }, { connections: c }));
  let err = null; try { await loadConfig(); await settle(); } catch (e) { err = String(e); }
  out.odd.push({ err, boxes: [!!connBox("hubs"), !!connBox("profiles")], hubs: connCtl("hubs") ? connCtl("hubs").value : null,
    text: connText("hubs") });
}
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        for m in r["missing"]:
            self.assertIsNone(m["err"])
            self.assertTrue(m["head"])
            self.assertTrue(m["text"])
            self.assertEqual(m["boxes"], [False, False])
            self.assertEqual(m["areas"], 0)
        for m, want in zip(r["odd"], ("5", "[]")):
            self.assertIsNone(m["err"])
            self.assertEqual(m["boxes"], [True, True])
            self.assertEqual(m["hubs"], want)
            self.assertIn("Not set.", m["text"])

    def test_save_refuse_and_text_only(self):
        """D-39 page side, CFG-03: a Connections Save posts exactly {key, value} with the token; 200 and 400 messages
        show inside its block; text that is not JSON posts nothing; one POST of the panel at a time."""
        r = run_page(TEXTS + r"""
serveRows(rowsSnap()); await load(); await settle();
serveConfig(cfgOf({ notify_after: 5, areas: AREAS_FX, my_note: "x" }));
let hold = null, next = null;
serveConn(b => hold ? hold.promise : Promise.resolve((() => { const a = next; next = null; return a || answer(200, { ok: true, message: b.key + " saved." }); })()));
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
if (!connBox("hubs")) return { ok: false, why: "no Connections section" };
const out = { ok: true }, P = () => postsTo("/api/connections").length;
const HUBS = [{ url: "http://office-laptop:47999" }, { url: "http://hub.example:47999", note: "<b>n</b>" }];
let g0 = getsOf("/api/config").length;
connCtl("hubs").value = JSON.stringify(HUBS); connCtl("hubs").oninput(); await inBox(connBox("hubs"), "Save")[0].onclick(ev); await settle();
let c = postsTo("/api/connections")[0];
out.a = { n: P(), method: c[1].method, ct: c[1].headers["Content-Type"], tok: c[1].headers["X-Tracker-Token"] === TOKEN,
  body: JSON.parse(c[1].body), keys: Object.keys(JSON.parse(c[1].body)), cfgPosts: postsTo("/api/config").length,
  msgs: connMsgs("hubs"), gets: getsOf("/api/config").length - g0, want: HUBS };
const PROF = [{ dir: "C:/home/demo/.claude", label: "wörk" }];
connCtl("profiles").value = JSON.stringify(PROF); await inBox(connBox("profiles"), "Save")[0].onclick(ev); await settle();
c = postsTo("/api/connections")[1];
out.b = { body: c && JSON.parse(c[1].body), raw: c && c[1].body, want: PROF };
next = answer(400, { ok: false, message: HUBS_RULE });
connCtl("hubs").value = '["http://a:1"]'; connCtl("hubs").oninput(); await inBox(connBox("hubs"), "Save")[0].onclick(ev); await settle();
out.c = { msgs: connMsgs("hubs") }; g0 = getsOf("/api/config").length;
await loadConfig(); await settle(); out.c.box = connCtl("hubs").value; out.c.gets = getsOf("/api/config").length - g0;
let n = P();
connCtl("hubs").value = '[{"url":'; await inBox(connBox("hubs"), "Save")[0].onclick(ev); await settle();
out.d = { hubs: connMsgs("hubs"), n: P() - n, box: connCtl("hubs").value, note: keyMsgs("my_note") };
connCtl("profiles").value = ""; await inBox(connBox("profiles"), "Save")[0].onclick(ev); await settle();
out.d.profiles = connMsgs("profiles"); out.d.n2 = P() - n;
hold = deferred(); n = P();
connCtl("profiles").value = JSON.stringify(PROF); const p = inBox(connBox("profiles"), "Save")[0].onclick(ev); await settle();
out.e = { off: writeButtons().map(b => !!b.disabled), sw: !!check("Windows notifications").disabled };
inBox(connBox("hubs"), "Save")[0].onclick(ev); await settle(); out.e.n = P() - n;
hold.resolve(answer(200, { ok: true, message: "profiles saved." })); hold = null; await p; await settle();
out.e.freed = writeButtons().map(b => !!b.disabled);
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        a = r["a"]
        self.assertEqual(a["n"], 1)
        self.assertEqual(a["method"], "POST")
        self.assertEqual(a["ct"], "application/json")
        self.assertTrue(a["tok"])
        self.assertEqual(a["body"], {"key": "hubs", "value": a["want"]})
        self.assertEqual(a["keys"], ["key", "value"])
        self.assertEqual(a["cfgPosts"], 0)
        self.assertIn(["hubs saved.", False], a["msgs"])
        self.assertEqual(a["gets"], 1)
        self.assertEqual(r["b"]["body"], {"key": "profiles", "value": r["b"]["want"]})
        self.assertIn("wörk", r["b"]["raw"])
        self.assertIn([HUBS_RULE, True], r["c"]["msgs"])
        self.assertEqual(r["c"]["box"], '["http://a:1"]')
        self.assertEqual(r["c"]["gets"], 1)
        d = r["d"]
        self.assertIn(["Not valid JSON; nothing saved.", True], d["hubs"])
        self.assertEqual(d["n"], 0)
        self.assertEqual(d["box"], '[{"url":')
        self.assertNotIn(["Not valid JSON; nothing saved.", True], d["note"])
        self.assertIn(["Not valid JSON; nothing saved.", True], d["profiles"])
        self.assertEqual(d["n2"], 0)
        e = r["e"]
        self.assertTrue(e["off"] and all(e["off"]), e)
        self.assertTrue(e["sw"])
        self.assertEqual(e["n"], 1)
        self.assertFalse(any(e["freed"]))


@unittest.skipUnless(NODE, "node is not installed")
class ResetButtons(unittest.TestCase):
    def test_confirm_cancel_and_both_resets(self):
        """D-25, D-23, D-24, CFG-02: each Reset asks first and sends nothing on Cancel; Reset to default names what it
        removes and keeps the Connections; a 200 drops key drafts, keeps a Connections draft and reads both answers."""
        r = run_page(TEXTS + r"""
serveRows(rowsSnap()); await load(); await settle();
const asked = []; let reply = false, resetAns = null;
globalThis.confirm = m => { asked.push(m); return reply; };
route("/api/config/reset", () => Promise.resolve(resetAns || answer(200, { ok: true, message: "Replaced the settings with the defaults. Reset to last undoes this." })));
serveConfig(cfgOf({ notify_after: 5, areas: AREAS_FX, hubs: [{ url: "http://office-laptop:47999" }], ignore: [] }));
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
if (!sbtnIn("Reset to default")) return { ok: false, why: "no Reset buttons" };
const out = { ok: true };
await sbtnIn("Reset to default").onclick(ev); await settle();
out.cancel = { asked: asked.slice(), n: postsTo("/api/config/reset").length };
keyCtl("areas").value = "[1]"; keyCtl("areas").oninput(); connCtl("hubs").value = "[2]"; connCtl("hubs").oninput();
reply = true; const gc = getsOf("/api/config").length, gs = getsOf("/api/sessions").length;
await sbtnIn("Reset to default").onclick(ev); await settle();
const c = postsTo("/api/config/reset");
out.ok1 = { n: c.length, body: c[0] && JSON.parse(c[0][1].body), tok: c[0] && c[0][1].headers["X-Tracker-Token"] === TOKEN, text: sbox().textContent,
  gc: getsOf("/api/config").length - gc, gs: getsOf("/api/sessions").length - gs, areas: keyCtl("areas").value, hubs: connCtl("hubs").value,
  want: JSON.stringify(AREAS_FX, null, 2) };
serveConfig(cfgOf({ notify: true, notify_after: 5, profiles: [{ dir: "C:/home/demo/.claude", label: "home" }] })); await loadConfig(); await settle();
reply = false; asked.length = 0; await sbtnIn("Reset to default").onclick(ev); await settle(); out.none = asked.slice();
asked.length = 0; const n0 = postsTo("/api/config/reset").length;
await sbtnIn("Reset to last").onclick(ev); await settle();
out.last = { asked: asked.slice(), n: postsTo("/api/config/reset").length - n0 };
reply = true; resetAns = answer(400, { ok: false, message: NO_LAST });
const gc2 = getsOf("/api/config").length, gs2 = getsOf("/api/sessions").length;
await sbtnIn("Reset to last").onclick(ev); await settle();
out.last.body = bodiesTo("/api/config/reset").slice(-1)[0]; out.last.msgs = msgs();
out.last.gets = [getsOf("/api/config").length - gc2, getsOf("/api/sessions").length - gs2];
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertEqual(r["cancel"], {"asked": [ASK_DEFAULT], "n": 0})
        o = r["ok1"]
        self.assertEqual(o["n"], 1)
        self.assertEqual(o["body"], {"to": "default"})
        self.assertTrue(o["tok"])
        self.assertIn("Replaced the settings with the defaults. Reset to last undoes this.", o["text"])
        self.assertEqual([o["gc"], o["gs"]], [1, 1])
        self.assertEqual(o["areas"], o["want"])
        self.assertEqual(o["hubs"], "[2]")
        self.assertEqual(r["none"], [ASK_DEFAULT_NONE])
        self.assertEqual(r["last"]["asked"], [ASK_LAST])
        self.assertEqual(r["last"]["n"], 0)
        self.assertEqual(r["last"]["body"], {"to": "last"})
        self.assertIn([NO_LAST, True], r["last"]["msgs"])
        self.assertEqual(r["last"]["gets"], [0, 0])

    def test_reset_to_default_says_areas_are_kept_while_excluded(self):
        """Review 1, finding 1 and review 2, finding A: while exclude_areas names an area, Reset to default keeps
        areas, exclude_areas and ignore, so the question does not list them as removed and says why they stay; with
        both empty, all three are removed."""
        r = run_page(TEXTS + r"""
serveRows(rowsSnap()); await load(); await settle();
const asked = []; globalThis.confirm = m => { asked.push(m); return false; };
serveConfig(cfgOf({ areas: AREAS_FX, exclude_areas: ["work"], ignore: ["x"], diff: {} }));
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
if (!sbtnIn("Reset to default")) return { ok: false, why: "no Reset buttons" };
await sbtnIn("Reset to default").onclick(ev); await settle();
serveConfig(cfgOf({ areas: AREAS_FX, exclude_areas: [], ignore: [] })); await loadConfig(); await settle();
await sbtnIn("Reset to default").onclick(ev); await settle();
return { ok: true, asked: asked.slice(), n: postsTo("/api/config/reset").length };
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertEqual(r["asked"], [ASK_DEFAULT_EXCLUDED, "Replace the settings with the defaults? This removes: "
                                                            "areas, exclude_areas, ignore. " + KEPT_SENTENCE])
        self.assertEqual(r["n"], 0)

    def test_broken_file_and_no_last_backup(self):
        """D-26, D-11 page side: a file that does not parse shows its problem, no Notifications and no key list, and
        still offers both Resets; with no last backup Reset to last is disabled; a failed read says why."""
        r = run_page(TEXTS + r"""
serveRows(rowsSnap()); await load(); await settle();
const asked = []; globalThis.confirm = m => { asked.push(m); return true; };
route("/api/config/reset", () => Promise.resolve(answer(200, { ok: true, message: "Replaced the settings with the defaults. Reset to last undoes this." })));
serveConfig(cfgOf(null, { problem: BROKEN, keys: CONFIG_KEYS }));
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
if (!sbtnIn("Reset to default")) return { ok: false, why: "no Reset buttons" };
const out = { ok: true, msgs: msgs(), text: sbox().textContent, sw: !!check("Windows notifications"), keys: keyKeys(),
  conn: [!!connBox("hubs"), !!connBox("profiles")], last: !!sbtnIn("Reset to last") && !sbtnIn("Reset to last").disabled };
await sbtnIn("Reset to default").onclick(ev); await settle();
out.asked = asked.slice(); out.body = bodiesTo("/api/config/reset")[0] || null;
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertIn([BROKEN, True], r["msgs"])
        self.assertIn(BACKUP_LINE, r["text"])
        self.assertFalse(r["sw"])
        self.assertNotIn("Projects", r["text"])
        self.assertEqual(r["keys"], [])
        self.assertIn("Region of this machine", r["text"])
        self.assertEqual(r["conn"], [True, True])
        self.assertTrue(r["last"])
        self.assertEqual(r["asked"], [ASK_DEFAULT_BROKEN])
        self.assertEqual(r["body"], {"to": "default"})

        r = run_page(TEXTS + r"""
serveRows(rowsSnap()); await load(); await settle();
const asked = []; globalThis.confirm = m => { asked.push(m); return true; };
route("/api/config/reset", () => Promise.resolve(answer(200, { ok: true, message: "x" })));
serveConfig(cfgOf({ notify_after: 5 }, { has_last: false }));
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
const b = sbtnIn("Reset to last"); if (!b) return { ok: false, why: "no Reset buttons" };
const out = { ok: true, off: !!b.disabled, text: sbox().textContent };
await b.onclick(ev); await settle(); out.n = postsTo("/api/config/reset").length; out.asked = asked.length;
return out;
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertTrue(r["off"])
        self.assertIn("No last backup yet: the first change makes one.", r["text"])
        self.assertEqual([r["n"], r["asked"]], [0, 0])

        r = run_page(TEXTS + r"""
serveRows(rowsSnap()); await load(); await settle();
route("/api/config", () => Promise.resolve(answer(500, { error: "error, see tracker.log" })));
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
const one = msgs();
route("/api/config", () => Promise.reject(new TypeError("no connection")));
await loadConfig(); await settle();
return { ok: true, one, two: msgs() };
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertIn(["Could not read the settings: error, see tracker.log", True], r["one"])
        self.assertIn(["Could not read the settings: page server not reachable", True], r["two"])


def tag_of(html, tag, id_):
    m = re.search(r"<%s\b[^>]*\bid=\"%s\"[^>]*>" % (tag, id_), html)
    return m.group(0) if m else None


def has_attr(tag, name):
    """True when the opening tag carries a bare attribute `name` (quoted values do not count)."""
    bare = re.sub(r'"[^"]*"', '""', tag)
    return re.search(r"\s%s(?=[\s>/])" % re.escape(name), bare) is not None


class SettingsCss(unittest.TestCase):
    def test_panel_wraps_at_every_size(self):
        """T-05.1-18: every rule naming #settingsp wraps, has no px width above 452 and no nowrap, at every width."""
        rules = css_rules(style_of(page_text()))
        seen = 0
        for w in WIDTHS:
            for sels, decl, cond, order in rules:
                if not active((sels, decl, cond, order), w):
                    continue
                for sel in sels:
                    if "#settingsp" not in sel:
                        continue
                    seen += 1
                    with self.subTest(width=w, selector=sel):
                        self.assertNotIn(decl.get("white-space"), ("nowrap", "pre"))
                        for prop in ("width", "min-width"):
                            m = re.fullmatch(r"(\d+(?:\.\d+)?)px", decl.get(prop, ""))
                            if m:
                                self.assertLessEqual(float(m.group(1)), 452, prop)
                        if decl.get("display") == "flex":
                            self.assertEqual(decl.get("flex-wrap"), "wrap")
        self.assertGreater(seen, 0, "no rule names #settingsp")
        merged = rule_for(rules, "#settingsp")
        self.assertEqual(merged.get("overflow-wrap"), "anywhere")
        self.assertIn("max-width", merged)
        self.assertEqual(rule_for(rules, "#settingsp[hidden]").get("display"), "none")


class SettingsMarkup(unittest.TestCase):
    def test_panel_div_menu_and_title(self):
        """P-6, P-7: the panel div sits after #region and before #main, outside the sidebar; two script blocks; the
        Settings button's title names it."""
        html = page_text()
        tag = tag_of(html, "div", "settingsp")
        self.assertIsNotNone(tag, "no <div id=\"settingsp\">")
        self.assertTrue(has_attr(tag, "hidden"))
        at = html.index(tag)
        self.assertGreater(at, html.index("</header>"))
        for inside in ("region", "setup"):   # both boxes sit in the screen
            self.assertLess(at, html.index('<div id="%s"' % inside))
            self.assertLess(html.index('<div id="%s"' % inside), html.index('<main id="main">'))
        nav = (html.index('<nav id="side"'), html.index("</nav>"))
        self.assertFalse(nav[0] < at < nav[1])
        self.assertEqual(html.count("<script"), 2)
        title = re.search(r'title="([^"]*)"', tag_of(html, "button", "settings")).group(1)
        for word in ("Settings", "Hub setup"):
            self.assertIn(word, title)


# ---------------------------------------------------------------- one screen with sections
@unittest.skipUnless(NODE, "node is not installed")
class Sections(unittest.TestCase):
    def test_one_section_shows_and_the_button_toggles(self):
        """⚙ opens the screen at once; the list on the left selects the one section shown; ⚙ again closes it."""
        r = run_page(r"""
serveRows(rowsSnap()); await load(); await settle();
serveConfig(cfgOf({ notify_after: 5, areas: AREAS_FX }));
box("settings").onclick(ev); await settle();
const cur = () => navBtns().filter(b => b.getAttribute("aria-current") === "page").map(b => b.textContent);
const out = { first: [shownSecs(), cur(), box("setraw").hidden, box("settings").getAttribute("aria-expanded")], steps: [] };
for (const l of ["Notifications", "Projects", "Profiles", "Hubs", "Session move", "Server", "Advanced"]) { navBtn(l).onclick(ev); await settle();
  out.steps.push([shownSecs(), cur(), box("setraw").hidden]); }
out.where = { exclude: inSec("advanced", keyBox("exclude_areas")), ignore: inSec("advanced", keyBox("ignore")),
  reset: inSec("advanced", sbtnIn("Reset to default")), stop: inSec("server", sbtnIn("Stop server")),
  restart: inSec("server", sbtnIn("Restart server")), sw: inSec("notifications", check("Windows notifications")) };
box("settings").onclick(ev);
out.closed = [box("settingsp").hidden, box("settings").getAttribute("aria-expanded"), getsOf("/api/config").length];
return out;
""")
        self.assertEqual(r["first"], [["display"], ["Display"], True, "true"])
        for label, step in zip(("Notifications", "Projects", "Profiles", "Hubs", "Session move", "Server", "Advanced"),
                               r["steps"]):
            self.assertEqual(step, [["move" if label == "Session move" else label.lower()], [label], label != "Hubs"],
                             label)
        self.assertTrue(all(r["where"].values()), r["where"])
        self.assertEqual(r["closed"], [True, "false", 1])   # selecting a section reads nothing again

    def test_escape_closes_and_asks_about_typed_text(self):
        """Escape closes the screen from inside it; typed and unsaved text is asked about; elsewhere Escape is left
        alone."""
        r = run_page(r"""
serveRows(rowsSnap()); await load(); await settle();
serveConfig(cfgOf({ notify_after: 5 }));
let reply = false; const asked = []; globalThis.confirm = m => { asked.push(m); return reply; };
const esc = t => settingsKey({ key: "Escape", target: t, preventDefault() {} });
box("settings").onclick(ev); await settle();
const out = {};
esc(box("q")); out.other = box("settingsp").hidden;
keyCtl("ask_patterns").value = "{"; keyCtl("ask_patterns").oninput();
esc(document.body); out.kept = [box("settingsp").hidden, asked.slice(), keyCtl("ask_patterns").value];
reply = true; esc(document.body); out.closed = box("settingsp").hidden;
box("settings").onclick(ev); await settle(); out.draft = keyCtl("ask_patterns").value;
asked.length = 0; esc(box("settings")); out.clean = [box("settingsp").hidden, asked.length];
return out;
""")
        self.assertIs(r["other"], False)
        self.assertEqual(r["kept"], [False, ["Close Settings without saving what you typed?"], "{"])
        self.assertIs(r["closed"], True)
        self.assertEqual(r["draft"], "")
        self.assertEqual(r["clean"], [True, 0])

    def test_a_redraw_keeps_section_focus_and_typing(self):
        """A redraw (a changed list on the 30 s refresh) keeps the section shown, the typed text and the control with
        the keyboard focus."""
        r = run_page(r"""
FakeEl.prototype.focus = function () { document.activeElement = this; };
serveRows(rowsSnap()); await load(); await settle();
serveConfig(cfgOf({ notify_after: 5 }));
box("settings").onclick(ev); await settle();
const out = { nav: document.activeElement === navBtn("Display") };
navBtn("Advanced").onclick(ev);
const a = keyCtl("ask_patterns"); a.value = '{"comm'; a.oninput(); a.focus();
serveRows(rowsSnap({ notify: NOTIFY({ on: false }) })); await fireEvery(30000);
const b = keyCtl("ask_patterns");
out.after = [a !== b, b.value, document.activeElement === b, shownSecs()];
const mute = projBtn("windows", "work"); mute.focus(); renderSettings();
out.button = [mute !== projBtn("windows", "work"), document.activeElement === projBtn("windows", "work")];
return out;
""")
        self.assertIs(r["nav"], True)
        self.assertEqual(r["after"], [True, '{"comm', True, ["advanced"]])
        self.assertEqual(r["button"], [True, True])

    def test_hub_setup_is_read_only_while_hubs_shows(self):
        """Hub setup is read on the first visit of Hubs and again on a return; no read runs while another section shows,
        and the typed pairing box keeps its text."""
        r = run_page(r"""
serveRows(rowsSnap()); await load(); await settle();
serveConfig(cfgOf({})); serveSetup(setupOf({ on: true, flag: true }));
box("settings").onclick(ev); await settle(); await fireEvery(1000); fire(5000);
const out = { before: posts("/api/setup").length };
navBtn("Hubs").onclick(ev); await settle(); out.first = [posts("/api/setup").length, box("setup").hidden];
field("Pairing code").value = "half typed";
navBtn("Server").onclick(ev); await settle(); fire(5000); await settle();
out.away = [posts("/api/setup").length, box("setup").hidden];
navBtn("Hubs").onclick(ev); await settle(); out.back = [posts("/api/setup").length, field("Pairing code").value];
return out;
""")
        self.assertEqual(r["before"], 0)
        self.assertEqual(r["first"], [1, False])
        self.assertEqual(r["away"], [1, True])
        self.assertEqual(r["back"], [2, "half typed"])


# ---------------------------------------------------------------- Projects cards and Profiles rows
EDITORS_JS = r"""
// a server that keeps what is saved; `log` is every write in order
let cfg = null, prof = null; const log = [], asked = []; let reply = true;
globalThis.confirm = m => { asked.push(m); return reply; };
function serveStore(config, profiles) { cfg = copyOf(config); prof = copyOf(profiles || CONN_FX.profiles);
  serveConfig(() => cfgOf(copyOf(cfg), { connections: Object.assign(copyOf(CONN_FX), { profiles: copyOf(prof) }) }),
    b => { log.push(["/api/config", b]); if (b.remove) delete cfg[b.key]; else cfg[b.key] = b.value;
      return Promise.resolve(answer(200, { ok: true, message: b.key + " saved." })); });
  route("/api/notify/mute", o => { log.push(["/api/notify/mute", JSON.parse(o.body)]);
    return Promise.resolve(answer(200, { ok: true, message: "muted" })); });
  route("/api/connections", o => { const b = JSON.parse(o.body); log.push(["/api/connections", b]); prof = b.value;
    return Promise.resolve(answer(200, { ok: true, message: "profiles saved." })); }); }
function cards(k) { return [...secBox(k).walk()].filter(e => e.className === "card"); }
function ctl(card, idStart) { return [...card.walk()].find(e => String(e.id || "").startsWith(idStart)) || null; }
function btnIn(card, text) { return [...card.walk()].find(e => e.tagName === "BUTTON" && e.textContent === text) || null; }
function tick(card) { return [...card.walk()].find(e => e.tagName === "INPUT" && e.type === "checkbox"); }
function type(c, v) { c.value = v; (c.oninput || c.onchange)(); }
function untick(c, on) { c.checked = on; c.onchange(); }
const click = async b => { await b.onclick(ev); await settle(); };
async function openAt(section) { box("settings").onclick(ev); await settle(); navBtn(section).onclick(ev); await settle(); }
"""
EXCLUDED_FX = {"areas": [{"name": "work", "env": "windows", "folders": ["C:/work", "D:/work"], "colour": "red"},
                         {"name": "home", "env": "wsl", "folders": ["/home/demo/home"]}],
               "exclude_areas": ["work"], "notify_mute": {"areas": [{"env": "windows", "name": "work"}], "sessions": []}}


def editors(body):
    return run_page(TEXTS + EDITORS_JS + consts(EXCLUDED_FX=EXCLUDED_FX) + r"""
serveRows(rowsSnap({ notify: NOTIFY({ mute: { areas: [{ env: "windows", name: "work" }], sessions: [] } }) }));
await load(); await settle();
""" + body)


@unittest.skipUnless(NODE, "node is not installed")
class Editors(unittest.TestCase):
    def test_save_writes_back_what_the_card_does_not_show(self):
        """An edited card keeps the entry's other members, the untouched entries and their order."""
        r = editors(r"""
serveStore(EXCLUDED_FX); await openAt("Projects");
const c = cards("projects")[0];
const out = { shown: [ctl(c, "area-name-").value, ctl(c, "area-env-").value, ctl(c, "area-folders-").value, tick(c).checked] };
type(ctl(c, "area-folders-"), "C:/work\n  D:/work  \n\nE:/more"); await click(btnIn(c, "Save"));
out.log = log; out.asked = asked; out.typed = areaDrafts.size;
return out;
""")
        self.assertEqual(r["shown"], ["work", "windows", "C:/work\nD:/work", True])
        want = [dict(EXCLUDED_FX["areas"][0], folders=["C:/work", "D:/work", "E:/more"]),
                EXCLUDED_FX["areas"][1]]
        self.assertEqual(r["log"], [["/api/config", {"key": "areas", "value": want}]])
        self.assertEqual((r["asked"], r["typed"]), ([], 0))

    def test_rename_keeps_the_exclusion_and_the_mute_at_every_step(self):
        """Renaming an excluded, muted project: the writes, replayed through the server's own rules, are all accepted
        and after every one of them the project's folders are still excluded; the mute follows the new name."""
        r = editors(r"""
serveStore(EXCLUDED_FX); await openAt("Projects");
const c = cards("projects")[0];
type(ctl(c, "area-name-"), "client"); await click(btnIn(c, "Save"));
return { log, asked, areas: cfg.areas, ex: cfg.exclude_areas, msg: secBox("projects").textContent };
""")
        self.assertEqual(r["asked"], [])
        self.assertEqual([a["name"] for a in r["areas"]], ["client", "home"])
        self.assertEqual(r["areas"][0]["colour"], "red")
        self.assertEqual(r["ex"], ["client"])
        self.assertIn("Saved", r["msg"])
        self.replay(EXCLUDED_FX, r["log"], "C:/work/app")
        mutes = [b for path, b in r["log"] if path == "/api/notify/mute"]
        self.assertEqual(mutes, [{"area": {"env": "windows", "name": "client"}, "muted": True},
                                 {"area": {"env": "windows", "name": "work"}, "muted": False}])

    def test_rename_when_another_project_shares_the_excluded_name(self):
        """exclude_areas is by name only: a WSL project of the same name stays excluded when the Windows one is renamed."""
        fx = dict(EXCLUDED_FX, areas=EXCLUDED_FX["areas"] + [{"name": "Work", "env": "wsl", "folders": ["/srv/work"]}])
        r = editors(consts(FX=fx) + r"""
serveStore(FX); await openAt("Projects");
const c = cards("projects")[0];
type(ctl(c, "area-name-"), "client"); await click(btnIn(c, "Save"));
return { log, ex: cfg.exclude_areas };
""")
        self.assertEqual(r["ex"], ["work", "client"])
        self.replay(fx, r["log"], "C:/work/app")

    def replay(self, start, log, cwd):
        """Apply the page's POST bodies with tracker's own set_config_key / set_notify_mute in a temporary home."""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if root not in sys.path:
            sys.path.insert(0, root)
        import tracker
        import tracker_snapshot
        import tracker_web
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": d}):
            path = os.path.join(d, "tracker-config.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(start, f)
            for n, (url, body) in enumerate(log):
                if url == "/api/config":
                    ok, message = tracker.set_config_key(body["key"], body["value"])
                else:
                    ok, message = tracker.set_notify_mute(area=body["area"], muted=body["muted"])
                self.assertTrue(ok, (n, body, message))
                with open(path, encoding="utf-8") as f:
                    cfg = json.load(f)
                areas = tracker_web.areas(cfg)
                keys, problem = tracker_snapshot.exclude_set(cfg["exclude_areas"], areas)
                self.assertEqual(problem, "", (n, body))
                area = tracker_snapshot.area_of({"cwd": cwd, "host": "windows"}, areas)
                self.assertIn(tracker_snapshot.area_key(area), keys, (n, body, area))

    def test_anything_that_sends_more_to_a_hub_asks_first(self):
        """Unticking, removing a folder and taking an excluded folder in an earlier project ask; Cancel writes nothing.
        An excluded project is not removed while it is ticked."""
        r = editors(r"""
serveStore({ areas: [{ name: "open", env: "windows", folders: ["C:/open"] }, ...EXCLUDED_FX.areas], exclude_areas: ["work"] });
await openAt("Projects"); reply = false; const out = { notes: [] };
let c = cards("projects")[1];
untick(tick(c), false); await click(btnIn(c, "Save")); c = cards("projects")[1];
untick(tick(c), true); type(ctl(c, "area-folders-"), "C:/work"); await click(btnIn(c, "Save")); c = cards("projects")[1];
type(ctl(c, "area-folders-"), "C:/work\nD:/work"); await click(btnIn(c, "Remove"));
out.notes.push(secBox("projects").textContent.includes("untick Don’t send to hubs and Save first"));
let o = cards("projects")[0]; type(ctl(o, "area-folders-"), "C:/open\nC:/work/sub"); await click(btnIn(o, "Save"));
o = cards("projects")[0]; await click(btnIn(o, "Remove"));
out.asked = asked; out.log = log;
return out;
""")
        self.assertEqual(r["log"], [])
        self.assertEqual(r["notes"], [True])
        self.assertEqual(len(r["asked"]), 4, r["asked"])
        self.assertIn("will be sent to hubs again", r["asked"][0])
        self.assertIn("D:/work", r["asked"][1])
        self.assertIn("comes before “work”", r["asked"][2])
        self.assertIn("Remove the project “open”", r["asked"][3])

    def test_new_project_goes_last_and_a_changed_entry_is_not_overwritten(self):
        r = editors(r"""
serveStore(EXCLUDED_FX); await openAt("Projects");
let n = cards("projects")[2]; type(ctl(n, "area-name-"), "lab"); type(ctl(n, "area-folders-"), "C:/lab"); untick(tick(n), true);
await click(btnIn(n, "Add project"));
const out = { log: log.slice() }; log.length = 0;
const c = cards("projects")[1]; type(ctl(c, "area-name-"), "mine");
cfg.areas[1] = { name: "elsewhere", env: "wsl", folders: ["/x"] }; await click(btnIn(c, "Save"));
out.changed = [log.length, secBox("projects").textContent.includes("changed elsewhere")];
return out;
""")
        self.assertEqual([b["key"] for _, b in r["log"]], ["areas", "exclude_areas"])
        self.assertEqual(r["log"][0][1]["value"][2], {"name": "lab", "env": "windows", "folders": ["C:/lab"]})
        self.assertEqual(r["log"][1][1]["value"], ["work", "lab"])
        self.assertEqual(r["changed"], [0, True])

    def test_cards_are_one_line_and_stay_as_left_over_a_redraw(self):
        r = editors(r"""
serveStore(EXCLUDED_FX); await openAt("Projects");
const shut = cards("projects").map(c => [c.tagName, !!c.open]);
let c = cards("projects")[0]; c.open = true; c.ontoggle(); type(ctl(c, "area-name-"), "lab");
const head = [...cards("projects")[0].walk()].find(e => e.tagName === "SUMMARY").textContent;
await fireEvery(30000);
const out = { shut, head, open: cards("projects").map(x => !!x.open) };
c = cards("projects")[0]; c.open = false; c.ontoggle(); await fireEvery(30000);
out.after = !!cards("projects")[0].open;
return out;
""")
        self.assertEqual(r["shut"], [["DETAILS", False]] * 3)
        self.assertIn("not saved", r["head"])
        self.assertEqual(r["open"], [True, False, False])
        self.assertFalse(r["after"])

    def test_a_redraw_keeps_a_half_typed_card_and_closing_asks(self):
        r = editors(r"""
FakeEl.prototype.focus = function () { document.activeElement = this; };
serveStore(EXCLUDED_FX); await openAt("Projects");
let n = cards("projects")[2]; const i = ctl(n, "area-name-"); type(i, "ha"); i.focus();
serveRows(rowsSnap({ notify: NOTIFY({ on: false }) })); await fireEvery(30000);
n = cards("projects")[2]; const j = ctl(n, "area-name-");
const out = { kept: [i !== j, j.value, document.activeElement === j, shownSecs()] };
reply = false; box("settings").onclick(ev); out.open = [box("settingsp").hidden, asked];
return out;
""")
        self.assertEqual(r["kept"], [True, "ha", True, ["projects"]])
        self.assertEqual(r["open"], [False, ["Close Settings without saving what you typed?"]])

    def test_a_shape_the_cards_do_not_understand_is_left_to_the_text_boxes(self):
        r = editors(r"""
serveStore({ areas: [{ name: "work", env: "windows", folders: "C:/work" }] }, "not a list"); await openAt("Projects");
const out = { cards: cards("projects").length, note: secBox("projects").textContent.includes("edit them as text under Advanced"),
  raw: inSec("advanced", keyBox("areas")), folded: under().some(e => e.tagName === "DETAILS") };
navBtn("Profiles").onclick(ev);
out.prof = [cards("profiles").length, inSec("advanced", connBox("profiles"))];
return out;
""")
        self.assertEqual(r, {"cards": 0, "note": True, "raw": True, "folded": False, "prof": [0, True]})

    def test_profile_rows_save_add_and_remove(self):
        r = editors(r"""
const profs = [{ dir: "C:/home/demo/.claude", label: "personal", extra: 1 }, { dir: "C:/home/demo/.claude-work", label: "work" }];
serveStore(EXCLUDED_FX, profs); await openAt("Profiles");
let c = cards("profiles")[0]; type(ctl(c, "prof-label-"), "me"); await click(btnIn(c, "Save"));
let n = cards("profiles")[2]; type(ctl(n, "prof-dir-"), "C:/home/demo/.claude-lab"); type(ctl(n, "prof-label-"), "lab");
await click(btnIn(n, "Add profile"));
reply = false; await click(btnIn(cards("profiles")[1], "Remove"));
reply = true; await click(btnIn(cards("profiles")[1], "Remove"));
return { log, asked: asked.length };
""")
        first = {"dir": "C:/home/demo/.claude", "label": "me", "extra": 1}
        work = {"dir": "C:/home/demo/.claude-work", "label": "work"}
        lab = {"dir": "C:/home/demo/.claude-lab", "label": "lab"}
        self.assertEqual([b for _, b in r["log"]], [{"key": "profiles", "value": v} for v in
                                                    ([first, work], [first, work, lab], [first, lab])])
        self.assertEqual(r["asked"], 2)


# ---------------------------------------------------------------- v2.0.1: unsaved text, Retry, the bell at once
@unittest.skipUnless(NODE, "node is not installed")
class UnsavedText(unittest.TestCase):
    def test_leaving_warns_only_while_typed_text_is_unsaved(self):
        r = run_page(r"""
const warns = () => { let n = 0; const e = { preventDefault() { n++; } };
  for (const [t, f] of winListeners) if (t === "beforeunload") f(e); return n > 0; };
serveRows(rowsSnap()); serveConfig(cfgOf({})); await load(); await settle();
const out = { closed: warns() };
await openSettings("notifications"); await settle(); out.open = warns();
cfgDrafts.set("notify_after", "9"); out.draft = warns(); cfgDrafts.clear(); out.saved = warns();
regionText = region; out.sameRegion = warns(); regionText = "Europe/Lon"; out.region = warns(); regionText = null;
setupVals.jcode = "ctjoin-x"; out.hubBox = warns(); setupVals.jcode = "";
setupVals.address = "HUB-PC"; out.joinedAddress = warns(); setupVals.address = "";
connDrafts.set("hubs", "[]"); settingsOpen = false; out.shut = warns();
return out;
""")
        self.assertEqual(r, {"closed": False, "open": False, "draft": True, "saved": False, "sameRegion": False,
                             "region": True, "hubBox": True, "joinedAddress": False, "shut": False})

    def test_the_reload_after_a_restart_waits_for_unsaved_text_and_then_happens(self):
        r = run_page(r"""
serveRows(rowsSnap()); serveConfig(cfgOf({})); await load(); await settle();
await openSettings("notifications"); await settle();
cfgDrafts.set("notify_after", "9");
const out = { held: reloadFor("run-2"), heldReloads: reloads.length, banner: box("banner").textContent };
cfgDrafts.clear();
out.after = reloadFor("run-2"); out.afterReloads = reloads.length;
return out;
""")
        self.assertEqual((r["held"], r["heldReloads"]), (False, 0))
        self.assertIn("unsaved text", r["banner"])
        self.assertEqual((r["after"], r["afterReloads"]), (True, 1))


    def test_status_and_hub_reads_go_on_while_the_reload_is_held(self):
        r = run_page(r"""
serveRows(rowsSnap()); serveConfig(cfgOf({})); await load(); await settle();
await openSettings("hubs"); await settle();
cfgDrafts.set("notify_after", "9");
route("/ping", () => Promise.resolve(answer(200, { run: "run-2" })));
const s = rowsSnap(); s.run = "run-2"; serveRows(s);
const st = getsOf("/api/status").length, su = getsOf("/api/setup").length, n = intervals.length;
polling = false;   // the page's own first poll() never got an answer here
waitForNewRun("Restarting", 0); await intervals[n].fn(); await settle();
return { status: getsOf("/api/status").length - st, setup: getsOf("/api/setup").length - su, reloads: reloads.length };
""")
        self.assertEqual(r, {"status": 1, "setup": 1, "reloads": 0})

    def test_close_asks_about_every_text_and_empties_the_boxes(self):
        r = run_page(r"""
const asked = []; confirm = m => { asked.push(m); return false; };
serveRows(rowsSnap()); serveConfig(cfgOf({})); await load(); await settle();
await openSettings("hubs"); await settle();
const out = { texts: [] };
for (const set of [() => regionText = "Europe/Lon", () => setupVals.pair = "ctpair-x",
    () => setupIn.address.value = "cthub-x"]) {
  set(); const n = asked.length; closeSettings(); out.texts.push([asked.length - n, settingsOpen]);
  regionText = null; delete setupVals.pair; setupIn.address.value = ""; }
out.q = asked[0];
setupVals.pair = "ctpair-x"; setupIn.address.value = "HUB-PC"; confirm = () => true; closeSettings();
await openSettings("hubs"); await settle();
out.left = [setupVals.pair || "", setupIn.address.value];
return out;
""")
        self.assertEqual(r["texts"], [[1, True]] * 3)
        self.assertIn("what you typed", r["q"])
        self.assertEqual(r["left"], ["", ""])

    def test_a_code_shown_once_holds_the_reload_and_warns(self):
        r = run_page(r"""
const warns = () => { let n = 0; const e = { preventDefault() { n++; } };
  for (const [t, f] of winListeners) if (t === "beforeunload") f(e); return n > 0; };
serveRows(rowsSnap()); serveConfig(cfgOf({})); await load(); await settle();
await openSettings("hubs"); await settle();
joinMade = { ref: "a" }; const made = [warns(), reloadFor("run-2")]; joinMade = null;
joinCode = { address: "http://h:1", code: "x" }; const code = [warns(), reloadFor("run-2")]; joinCode = null;
return { made, code, reloads: reloads.length };
""")
        self.assertEqual(r, {"made": [True, False], "code": [True, False], "reloads": 0})

    def test_a_reload_by_hand_while_held_keeps_drafts_and_filters(self):
        r = run_page(r"""
const hide = () => { for (const [t, f] of winListeners) if (t === "pagehide") f({}); };
serveRows(rowsSnap()); serveConfig(cfgOf({})); await load(); await settle();
drafts["session:r1"] = "half a comment"; box("q").value = "session";
hide(); const out = { before: sessionStorage.getItem("pageState") };
await openSettings("notifications"); await settle(); cfgDrafts.set("notify_after", "9");
reloadFor("run-2"); hide(); const s = JSON.parse(sessionStorage.getItem("pageState") || "{}");
out.draft = s.drafts && s.drafts["session:r1"]; out.q = s.q;
return out;
""")
        self.assertEqual(r, {"before": None, "draft": "half a comment", "q": "session"})


@unittest.skipUnless(NODE, "node is not installed")
class RetryRead(unittest.TestCase):
    def test_a_failed_read_offers_retry(self):
        r = run_page(r"""
const retry = () => [...box("sethead").walk()].find(e => e.tagName === "BUTTON" && e.textContent === "Retry");
serveRows(rowsSnap()); await load(); await settle();
route("/api/config", () => Promise.reject(new TypeError("no connection")));
await openSettings("notifications"); await settle();
const out = { failed: sbox().textContent.includes("Could not read the settings"), button: !!retry() };
if (!retry()) return out;
await retry().onclick(ev); await settle(); out.stillThere = !!retry();
serveConfig(cfgOf({})); await retry().onclick(ev); await settle();
out.gone = !retry() && !sbox().textContent.includes("Could not read the settings");
out.gets = getsOf("/api/config").length;
return out;
""")
        self.assertEqual(r, {"failed": True, "button": True, "stillThere": True, "gone": True, "gets": 3})


@unittest.skipUnless(NODE, "node is not installed")
class BellAtOnce(unittest.TestCase):
    def test_the_bell_changes_on_the_click_and_goes_back_when_refused(self):
        r = run_page(r"""
serveRows(rowsSnap()); await load(); await settle();
let d = deferred(); route("/api/notify/mute", () => d.promise);
let p = muteOf("r1").onclick(ev);
const out = { clicked: mstate("r1") };
redraw(); out.redrawn = mstate("r1");
await load(); await settle(); out.reloaded = mstate("r1");
d.resolve(answer(400, { ok: false, message: "refused" })); await p; await settle();
out.back = mstate("r1"); out.toast = box("toast").textContent;
return out;
""")
        self.assertEqual(r["clicked"], MUTED + [True])
        self.assertEqual(r["redrawn"], MUTED + [True])
        self.assertEqual(r["reloaded"], MUTED + [True])
        self.assertEqual(r["back"], UNMUTED + [False])
        self.assertIn("refused", r["toast"])

    def test_the_muted_list_offers_no_unmute_while_the_mute_is_saving(self):
        r = run_page(r"""
const unmute = () => [...box("setmain").walk()].filter(e => e.tagName === "BUTTON" && e.textContent === "Unmute");
serveRows(rowsSnap()); serveConfig(cfgOf({})); await load(); await settle();
await openSettings("notifications"); await settle();
const d = deferred(); route("/api/notify/mute", () => d.promise);
const p = muteOf("r1").onclick(ev);
const out = { saving: unmute().map(b => !!b.disabled) };
d.resolve(answer(200, { ok: true, message: "Session muted." })); await p; await settle();
out.saved = unmute().map(b => !!b.disabled);
return out;
""")
        self.assertEqual(r, {"saving": [True], "saved": [False]})

# ---------------------------------------------------------------- Session move
MOVE_JS = r"""
const M = { windows: true, problem: "", folder: "C:\\synced", projects: "C:\\projects", missing: false, gone: [],
  profiles: [{ label: "personal", personal: true }, { label: "work", personal: false }] };
let state = copyOf(M), reply = null;
route("/api/session-move", opts => { if (opts && opts.method === "POST") return Promise.resolve(reply || answer(200,
  { ok: true, message: "Saved." })); return Promise.resolve(answer(200, copyOf(state))); });
serveRows(rowsSnap()); await load(); await settle();
serveConfig(cfgOf({}));
const openMove = async () => { await openSettings("move"); await settle(); };
const F = () => field("Synced folder (full path)", sbox()) || under().find(e => e.id === "set-move-folder") || null;
const P = () => under().find(e => e.id === "set-move-projects") || null;
const type = (e, v) => { e.value = v; e.oninput(); };
const save = async () => { await btn("Save", secBox("move")).onclick(ev); await settle(); };
const sec = () => secBox("move").textContent;
const sent = () => bodiesTo("/api/session-move");
const boxes = () => [...secBox("move").walk()].filter(e => e.tagName === "INPUT" && e.type === "checkbox");
"""


@unittest.skipUnless(NODE, "node is not installed")
class MoveSection(unittest.TestCase):
    def test_set_up_read_on_the_visit_and_save_what_changed(self):
        r = run_page(MOVE_JS + r"""
box("settings").onclick(ev); await settle();
const out = { before: getsOf("/api/session-move").length };
navBtn("Session move").onclick(ev); await settle();
out.gets = getsOf("/api/session-move").length; out.shown = shownSecs(); out.text = sec();
out.values = [F().value, P().value, boxes().map(c => c.checked)];
await save(); out.nothing = [sent().length, sec().includes("Nothing changed.")];
type(F(), "  D:\\new  "); boxes()[1].checked = true; boxes()[1].onchange();
state = Object.assign(copyOf(M), { folder: "D:\\stored",
  profiles: [{ label: "personal", personal: true }, { label: "work", personal: true }] });
await save();
out.body = sent()[0]; out.tok = postsTo("/api/session-move")[0][1].headers["X-Tracker-Token"] === TOKEN;
out.after = [F().value, P().value, boxes().map(c => c.checked), sec().includes("Saved."), unsaved()];
return out;
""")
        self.assertEqual((r["before"], r["gets"], r["shown"]), (0, 1, ["move"]))
        self.assertIn("Set up on this computer.", r["text"])
        self.assertNotIn("Not set up", r["text"])
        self.assertEqual(r["values"], ["C:\\synced", "C:\\projects", [True, False]])
        self.assertEqual(r["nothing"], [0, True])
        self.assertEqual(r["body"], {"folder": "D:\\new", "personal": ["personal", "work"]})
        self.assertTrue(r["tok"])
        self.assertEqual(r["after"], ["D:\\stored", "C:\\projects", [True, True], True, False])

    def test_a_refusal_is_shown_and_the_typing_stays(self):
        r = run_page(MOVE_JS + r"""
await openMove();
reply = answer(400, { ok: false, message: "X:\\no is not an existing folder with a full path" });
type(F(), "X:\\no"); type(P(), "");
await save();
const out = { body: sent()[0], values: [F().value, P().value], msgs: msgs(), unsaved: unsaved() };
type(F(), "x".repeat(20000)); await save();
out.long = [sent().length, sec().includes("Too long to save from this screen. Nothing saved.")];
return out;
""")
        self.assertEqual(r["body"], {"folder": "X:\\no", "projects": ""})
        self.assertEqual(r["values"], ["X:\\no", ""])
        self.assertIn(["X:\\no is not an existing folder with a full path", True], r["msgs"])
        self.assertTrue(r["unsaved"])
        self.assertEqual(r["long"], [1, True])

    def test_the_states(self):
        r = run_page(MOVE_JS + r"""
const out = {};
state = Object.assign(copyOf(M), { folder: "", projects: "", profiles: [] });
await openMove(); out.fresh = [sec(), boxes().length]; await save(); out.freshBody = sent()[0];
state = Object.assign(copyOf(M), { missing: true, gone: ["old"] });
await loadMove(); await settle(); out.odd = [sec(), F().value, !!F().disabled];
await save(); out.goneBody = sent()[1];
state = Object.assign(copyOf(M), { windows: false });
await loadMove(); await settle(); out.other = [sec(), F(), btn("Save", secBox("move"))];
state = Object.assign(copyOf(M), { problem: "tracker-machine.json cannot be read" });
await loadMove(); await settle(); out.bad = [sec(), btn("Save", secBox("move"))];
route("/api/session-move", () => Promise.resolve(answer(404, { error: "not found" })));
await loadMove(); await settle(); out.old = [sec(), !!btn("Retry", secBox("move"))];
return out;
""")
        text, n = r["fresh"]
        self.assertIn("Not set up on this computer yet.", text)
        self.assertIn("one profile without a label", text)
        self.assertEqual(n, 0)
        self.assertEqual(r["freshBody"], {"folder": ""})
        text, value, disabled = r["odd"]
        self.assertIn("The synced folder is not there now: C:\\synced", text)
        self.assertIn("No profile here is labelled “old” any more. Save replaces the list with the ticked profiles.",
                      text)
        self.assertEqual((value, disabled), ("C:\\synced", False))
        self.assertEqual(r["goneBody"], {"personal": ["personal"]})
        self.assertIn("Session move works on Windows only.", r["other"][0])
        self.assertEqual(r["other"][1:], [None, None])
        self.assertIn("tracker-machine.json cannot be read", r["bad"][0])
        self.assertIsNone(r["bad"][1])
        self.assertIn("Could not read the session move settings: not found", r["old"][0])
        self.assertTrue(r["old"][1])


if __name__ == "__main__":
    unittest.main()
