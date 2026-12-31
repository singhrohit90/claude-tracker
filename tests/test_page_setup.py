"""Hub setup screen and the first-run choice on the sessions page (v2 phase 4.1, plan 04.1-07: SETUP-01, SETUP-02,
SETUP-03, SETUP-04, SETUP-06, SETUP-07, SETUP-09).

Two kinds of checks:
- node tests run the page's main <script> in a `vm` context with a small fake DOM, per-URL fetch routes and recorded
  timers and intervals (skipped without node);
- SetupMarkup and SetupCss read the page in pure Python (they run without node, also on WSL).

The file reads only tracker_page.html and writes only into a TemporaryDirectory: it imports no tracker module, starts
no server and opens no socket (fetch is answered by the harness's per-URL routes), so it never touches ~/.claude,
port 47321 or 0.0.0.0. Hosts in fixtures are made up: office-laptop, home-desktop, hub.example, 127.0.0.1 (and the
documentation addresses 192.0.2.10 and 198.51.100.7 as IPv4 values of Make a join code).
Run: python -m unittest discover -s tests -p "test_page_setup.py"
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


def tag_of(html, tag, id_):
    m = re.search(r"<%s\b[^>]*\bid=\"%s\"[^>]*>" % (tag, id_), html)
    return m.group(0) if m else None


def has_attr(tag, name):
    """True when the opening tag carries a bare attribute `name` (quoted values do not count)."""
    bare = re.sub(r'"[^"]*"', '""', tag)
    return re.search(r"\s%s(?=[\s>/])" % re.escape(name), bare) is not None


# ---------------------------------------------------------------- node harness: the page script with a fake DOM
# Copied from tests/test_page_check.py with three changes: setInterval records {id, fn, ms} in `intervals` and
# returns the id, clearInterval records the id in `cleared`, and location.reload() pushes into `reloads`.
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
vm.runInContext("Date.now=()=>Date.UTC(2026,11,12,12,0,0);", ctx);
vm.runInContext(main, ctx, { filename: "page.js" });
const out = vm.runInContext(fs.readFileSync(scenarioFile, "utf8"), ctx, { filename: "scenario.js" });
Promise.resolve(out).then(
  v => { process.stdout.write(JSON.stringify(v === undefined ? null : v)); },
  e => { process.stderr.write(String(e && e.stack || e)); process.exitCode = 1; });
"""

# Shared scenario helpers. Everything is inside one async IIFE with the test body, so no helper replaces a page
# global. The body is the function's code and ends with `return <value>`; it may use await. Scenarios never throw on
# a missing element or button: they record null or false and leave the assertion to Python, so a RED run is a FAIL.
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
  restart: false, name: "office-laptop", port: 47321, address: "office-laptop",
  check: "Test-NetConnection office-laptop -Port 47321", firewall: null, machines: [], problem: "" }, h || {}),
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
"""


def run_page(body, page=None):
    """Run the page script under node with the fake DOM, then `body` (async JS ending in `return <value>`); returns
    the value as Python data. `page` is the page's text (default: tracker_page.html as it is now)."""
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


CREATE_BANNER = "Restarting as a hub… this page reloads when it is back."
RESTARTING = {"ok": True, "message": "Restarting", "restart": True}
ALREADY_HUB = "This machine is already a hub."
RESTART_409 = "close the open diff viewer first (or press ■ stop), then restart"
RELOAD = "Server was restarted: reload this page first"
UNREACHABLE = "Page server not reachable"
TOKEN_JS = "__TOKEN__"


# ---------------------------------------------------------------- the tracer: open, Create hub, restart, reopen
@unittest.skipUnless(NODE, "node is not installed")
class Tracer(unittest.TestCase):
    def test_hub_setup_opens_and_create_hub_reopens_after_the_restart(self):
        a = run_page(consts(RESTARTING=RESTARTING) + r"""
if (!await openScreen(setupOf())) return { ok: false };
const opened = { hidden: box("setup").hidden, gets: gets(), text: screen(), names: names() };
route("/api/hub/create", () => Promise.resolve(answer(200, RESTARTING)));
const c = btn("Create hub"); if (c) await c.onclick(ev);
await settle();
const p = posts("/api/hub/create");
const sent = { n: p.length, method: p[0] ? p[0][1].method : null, token: p[0] ? p[0][1].headers["X-Tracker-Token"] : null,
  banner: box("banner").textContent, stopped };
route("/ping", () => Promise.resolve(answer(200, { app: "claude-tracker", run: "run-2" })));
route("/api/sessions", () => Promise.resolve(answer(200, snapOf({ run: "run-2" }))));
await fireEvery(1000);
return { ok: true, opened, sent, token: TOKEN, reloads: reloads.length, saved: sessionStorage.getItem("pageState") };
""")
        self.assertIs(a["ok"], True)
        self.assertIs(a["opened"]["hidden"], False)
        self.assertEqual(a["opened"]["gets"], 1)
        self.assertIn("Not a hub", a["opened"]["text"])
        self.assertIn("Create hub", a["opened"]["names"])
        self.assertIn("Close", a["opened"]["names"])
        self.assertEqual(a["sent"]["n"], 1)
        self.assertEqual(a["sent"]["method"], "POST")
        self.assertTrue(a["token"])
        self.assertEqual(a["sent"]["token"], a["token"])
        self.assertEqual(a["sent"]["banner"], CREATE_BANNER)
        self.assertIs(a["sent"]["stopped"], True)
        self.assertEqual(a["reloads"], 1)
        self.assertIsInstance(a["saved"], str)
        self.assertIs(json.loads(a["saved"])["setup"], True)
        b = run_page(consts(SAVED=a["saved"]) + r"""
sessionStorage.setItem("pageState", SAVED);
serveSetup(setupOf({ on: true, flag: true }));
restoreState();
await settle();
return { hidden: box("setup").hidden, gets: gets(), text: screen(), names: names(),
  saved: sessionStorage.getItem("pageState") };
""")
        self.assertIs(b["hidden"], False)
        self.assertEqual(b["gets"], 1)
        self.assertIn("Hub with 0 machines", b["text"])
        self.assertNotIn("Create hub", b["names"])
        self.assertIsNone(b["saved"])

    def test_create_hub_answers_and_close(self):
        r = run_page(consts(ALREADY_HUB=ALREADY_HUB, RESTART_409=RESTART_409) + r"""
if (!await openScreen(setupOf())) return { ok: false };
const shown = [];
const answers = [answer(200, { ok: true, message: ALREADY_HUB, restart: false }), answer(409, { error: RESTART_409 }),
  answer(400, { ok: false, message: "tracker-hub.json cannot be read (x)." }), answer(403, { error: "forbidden" }), null];
for (const a of answers) {
  route("/api/hub/create", () => a ? Promise.resolve(a) : Promise.reject(new TypeError("x")));
  const c = btn("Create hub"); if (c) await c.onclick(ev);
  await settle();
  shown.push(screen());
}
const after = { stopped, banner: box("banner").textContent };
const d = deferred(); route("/api/hub/create", () => d.promise);
const c1 = btn("Create hub"); if (c1) c1.onclick(ev);
await settle();
const n0 = posts("/api/hub/create").length;
const busy = { disabled: btn("Create hub") ? btn("Create hub").disabled : null };
const c2 = btn("Create hub"); if (c2) c2.onclick(ev);
await settle();
busy.extra = posts("/api/hub/create").length - n0;
d.resolve(answer(200, { ok: true, message: ALREADY_HUB, restart: false }));
await settle();
const g0 = gets();
const timer5 = timers.some(t => t.ms === 5000 && !cleared.includes(t.id));
fire(5000); await settle();
const refreshed = gets() - g0;
const cl = btn("Close"); if (cl) cl.onclick(ev);
const closed = { hidden: box("setup").hidden };
savePageState();
closed.saved = JSON.parse(sessionStorage.getItem("pageState")).setup;
const g1 = gets();
fire(5000); await settle();
closed.gets = gets() - g1;
return { ok: true, shown, after, busy, timer5, refreshed, closed };
""")
        self.assertIs(r["ok"], True)
        want = [ALREADY_HUB, RESTART_409, "tracker-hub.json cannot be read (x).", RELOAD, UNREACHABLE]
        for text, shown in zip(want, r["shown"]):
            self.assertIn(text, shown)
        self.assertIs(r["after"]["stopped"], False)
        self.assertEqual(r["after"]["banner"], "")
        self.assertIs(r["busy"]["disabled"], True)
        self.assertEqual(r["busy"]["extra"], 0)
        self.assertIs(r["timer5"], True)
        self.assertEqual(r["refreshed"], 1)
        self.assertIs(r["closed"]["hidden"], True)
        self.assertIs(r["closed"]["saved"], False)
        self.assertEqual(r["closed"]["gets"], 0)


# ---------------------------------------------------------------- markup in the body (pure Python)
class SetupMarkup(unittest.TestCase):
    def test_screen_panel_in_the_body(self):
        page = page_text()
        t = tag_of(page, "div", "setup")
        self.assertIsNotNone(t)
        self.assertTrue(has_attr(t, "hidden"), t)
        i = page.index(t)
        self.assertGreater(i, page.index("</header>"))
        self.assertLess(i, page.index('<main id="main">'))
        side = page[page.index('<nav id="side"'):]
        side = side[:side.index("</nav>")]
        self.assertNotIn('id="setup"', side)
        self.assertEqual(len(re.findall(r"<script>(.*?)</script>", page, re.S)), 2)

    def test_first_run_panel_in_the_body(self):
        page = page_text()
        t = tag_of(page, "div", "firstrun")
        self.assertIsNotNone(t)
        self.assertTrue(has_attr(t, "hidden"), t)
        i = page.index(t)
        self.assertGreater(i, page.index("</header>"))
        self.assertLess(i, page.index('<main id="main">'))
        side = page[page.index('<nav id="side"'):]
        self.assertNotIn('id="firstrun"', side[:side.index("</nav>")])


# ---------------------------------------------------------------- the hub half of the screen
PRODUCT_LINE = "Acme Guard runs the firewall here: no Windows rule is needed; run the check above"
NOTE = "Hub mode changes after Settings > Server > Restart server"
KEEP_WARNING = "A restart turns hub mode off unless you press Create hub."
STAYS_ON = "Hub mode stays on while machines are listed here: Remove them to stop being a hub."
ACCEPT_NOT_HUB = ("Only a hub accepts a pairing code: press Create hub on this machine first (if you just did, wait "
                  "for the restart), then paste the code again.")
ADDED = 'Added "office laptop": its sessions show on /all within 30 seconds.'
REMOVED = 'Removed "work laptop".'
NO_MACHINE = 'No machine labelled "work laptop".'
RESTART_BANNER = "Restarting the server… this page reloads when it is back."
EMPTY_CODE = "Paste the pairing code from the other machine first."
HUB_FX = consts(PRODUCT_LINE=PRODUCT_LINE, STAYS_ON=STAYS_ON, ACCEPT_NOT_HUB=ACCEPT_NOT_HUB, ADDED=ADDED,
                REMOVED=REMOVED, NO_MACHINE=NO_MACHINE, EMPTY_CODE=EMPTY_CODE, RESTARTING=RESTARTING) + r"""
const HUB2 = { on: true, flag: true, port: 47999, address: "http://office-laptop:47999",
  check: "Test-NetConnection office-laptop -Port 47999", firewall: PRODUCT_LINE,
  machines: [{ label: "home desktop", created: T0, last_contact: ago_iso(120), bound: true },
    { label: "work laptop", created: T0, last_contact: null, bound: false }] };
const KEY = { key: "Enter", preventDefault() {} };
"""


@unittest.skipUnless(NODE, "node is not installed")
class HubScreen(unittest.TestCase):
    def test_hub_details(self):
        r = run_page(HUB_FX + r"""
if (!await openScreen(setupOf(HUB2))) return { ok: false };
const nm = names(), count = x => nm.filter(n => n === x).length;
const out = { ok: true, text: screen(), remove: count("Remove"), copy: count("Copy"), add: count("Add"),
  stop: count("Stop being a hub"), create: count("Create hub"), pair: !!field("Pairing code") };
const c = btn("Copy"); if (c) await c.onclick(ev);
out.toast = toastText();
serveSetup(setupOf({ on: true, flag: true, firewall: null })); fire(5000); await settle();
out.plain = screen();
serveSetup(setupOf()); fire(5000); await settle();
out.off = { text: screen(), names: names(), pair: !!field("Pairing code") };
return out;
""")
        self.assertIs(r["ok"], True)
        for s in ("Hub with 2 machines",
                  "Name to type in Join hub on the other machine: http://office-laptop:47999",
                  "Check from the other machine (PowerShell): Test-NetConnection office-laptop -Port 47999",
                  PRODUCT_LINE, "Add a machine", "home desktop, last contact 2 min ago", "work laptop, no contact yet"):
            self.assertIn(s, r["text"])
        self.assertEqual((r["remove"], r["copy"], r["add"], r["stop"], r["create"]), (2, 1, 1, 1, 0))
        self.assertIs(r["pair"], True)
        self.assertEqual(r["toast"], "Copied - paste it in PowerShell on the other machine")
        self.assertIn("Name to type in Join hub on the other machine: office-laptop", r["plain"])
        self.assertNotIn(":47999", r["plain"])
        self.assertNotIn("runs the firewall", r["plain"])
        self.assertNotIn("install-hub", r["plain"])
        self.assertNotIn("Add a machine", r["off"]["text"])
        self.assertNotIn("Check from the other machine", r["off"]["text"])
        self.assertNotIn("Remove", r["off"]["names"])
        self.assertIs(r["off"]["pair"], False)

    def test_add_a_machine_answers(self):
        r = run_page(HUB_FX + r"""
FakeEl.prototype.focus = function () { document.activeElement = this; };
if (!await openScreen(setupOf(HUB2))) return { ok: false };
const F = () => field("Pairing code"), steps = {};
async function add(key, a, value, how) {
  F().value = value;
  route("/api/hub/accept", () => a ? Promise.resolve(a) : Promise.reject(new TypeError("x")));
  const n0 = posts("/api/hub/accept").length, g0 = gets();
  if (how === "enter") await F().onkeydown(KEY); else await btn("Add").onclick(ev);
  await settle();
  steps[key] = { sent: posts("/api/hub/accept").length - n0, value: F().value, text: screen(), gets: gets() - g0 };
}
await add("a", answer(200, { ok: true, label: "office laptop", message: ADDED }), "  ctpair-abc  ");
const first = posts("/api/hub/accept")[0];
steps.a.body = JSON.parse(first[1].body); steps.a.token = first[1].headers["X-Tracker-Token"];
steps.a.ctype = first[1].headers["Content-Type"];
await add("b", answer(400, { ok: false, message: "This pairing code has expired: make a new code on the other machine." }), "ctpair-abc");
await add("c", answer(409, { ok: false, message: ACCEPT_NOT_HUB }), "ctpair-abc");
await add("d", answer(400, { error: "bad body" }), "ctpair-abc");
await add("e", answer(200, { ok: true, message: ADDED }), "   ");
await add("f", answer(400, { ok: false, message: "no" }), "ctpair-abc", "enter");
const dd = deferred(); route("/api/hub/accept", () => dd.promise);
F().value = "ctpair-abc";
const n1 = posts("/api/hub/accept").length;
btn("Add").onclick(ev); await settle();
steps.g = { disabled: btn("Add").disabled };
const n2 = posts("/api/hub/accept").length;
btn("Add").onclick(ev); F().onkeydown(KEY); await settle();
steps.g.extra = posts("/api/hub/accept").length - n2; steps.g.first = n2 - n1;
dd.resolve(answer(400, { ok: false, message: "no" })); await settle();
F().value = "ctpair-x"; F().focus();
serveSetup(setupOf(HUB2)); fire(5000); await settle();
steps.h = { value: F().value, focused: document.activeElement === F() };
savePageState();
steps.leak = writes.some(w => w.includes("ctpair-abc")) || toastText().includes("ctpair-abc");
return { ok: true, steps };
""")
        self.assertIs(r["ok"], True)
        s = r["steps"]
        self.assertEqual(s["a"]["body"], {"code": "ctpair-abc"})
        self.assertTrue(s["a"]["token"])
        self.assertEqual(s["a"]["ctype"], "application/json")
        self.assertIn(ADDED, s["a"]["text"])
        self.assertEqual((s["a"]["value"], s["a"]["gets"]), ("", 1))
        self.assertIn("This pairing code has expired: make a new code on the other machine.", s["b"]["text"])
        self.assertEqual(s["b"]["value"], "ctpair-abc")
        self.assertIn(ACCEPT_NOT_HUB, s["c"]["text"])
        self.assertIn("bad body", s["d"]["text"])
        self.assertEqual(s["e"]["sent"], 0)
        self.assertIn(EMPTY_CODE, s["e"]["text"])
        self.assertEqual(s["f"]["sent"], 1)
        self.assertIs(s["g"]["disabled"], True)
        self.assertEqual((s["g"]["first"], s["g"]["extra"]), (1, 0))
        self.assertEqual(s["h"], {"value": "ctpair-x", "focused": True})
        self.assertIs(s["leak"], False)

    def test_remove_and_stop_being_a_hub(self):
        r = run_page(HUB_FX + consts(RESTART_BANNER=RESTART_BANNER) + r"""
if (!await openScreen(setupOf(HUB2))) return { ok: false };
const asked = []; let allow = false; window.confirm = m => { asked.push(m); return allow; };
const rm = () => buttons().filter(b => b.textContent.trim() === "Remove")[1];
const out = { ok: true };
route("/api/hub/remove", () => Promise.resolve(answer(200, { ok: true, message: REMOVED })));
await rm().onclick(ev); await settle();
out.declined = posts("/api/hub/remove").length; out.ask = asked[0];
allow = true; const g0 = gets();
await rm().onclick(ev); await settle();
const p = posts("/api/hub/remove");
out.bodies = bodies("/api/hub/remove"); out.token = p[0][1].headers["X-Tracker-Token"];
out.removed = screen(); out.gets = gets() - g0;
route("/api/hub/remove", () => Promise.resolve(answer(400, { ok: false, message: NO_MACHINE })));
await rm().onclick(ev); await settle(); out.no = screen();
route("/api/hub/stop", () => Promise.resolve(answer(200, { ok: true, message: STAYS_ON, restart: false })));
asked.length = 0; await btn("Stop being a hub").onclick(ev); await settle();
out.stay = { text: screen(), stopped, ask: asked[0] };
route("/api/hub/stop", () => Promise.resolve(answer(200, RESTARTING)));
await btn("Stop being a hub").onclick(ev); await settle();
const sp = posts("/api/hub/stop");
out.stop = { n: sp.length, token: sp[1] ? sp[1][1].headers["X-Tracker-Token"] : null, banner: box("banner").textContent, stopped };
out.tok = TOKEN;
return out;
""")
        self.assertIs(r["ok"], True)
        self.assertEqual(r["declined"], 0)
        self.assertIn("work laptop", r["ask"])
        self.assertEqual(r["bodies"], [{"label": "work laptop"}])
        self.assertEqual(r["token"], r["tok"])
        self.assertIn(REMOVED, r["removed"])
        self.assertEqual(r["gets"], 1)
        self.assertIn(NO_MACHINE, r["no"])
        self.assertIn(STAYS_ON, r["stay"]["text"])
        self.assertIs(r["stay"]["stopped"], False)
        self.assertIn("restarts", r["stay"]["ask"])
        self.assertEqual(r["stop"]["n"], 2)
        self.assertEqual(r["stop"]["token"], r["tok"])
        self.assertEqual(r["stop"]["banner"], RESTART_BANNER)
        self.assertIs(r["stop"]["stopped"], True)

    def test_state_lines(self):
        r = run_page(HUB_FX + r"""
const ONE = { label: "home desktop", created: T0, last_contact: ago_iso(60), bound: true };
if (!await openScreen(setupOf({ on: true, flag: false, machines: [ONE] }))) return { ok: false };
const snap = () => ({ text: screen(), names: names(), pair: !!field("Pairing code") });
async function next(s) { serveSetup(s); fire(5000); await settle(); return snap(); }
const out = { ok: true, a: snap() };
out.b = await next(setupOf({ on: false, flag: true, restart: true }));
out.c = await next(setupOf({ on: false, flag: false, restart: true, machines: [ONE] }));
out.d = await next(setupOf({ problem: "tracker-hub.json cannot be read (x)." }));
out.e = await next(setupOf());
await next(setupOf({ on: false, flag: true, restart: true }));
route("/api/restart", () => Promise.resolve(answer(200, { ok: true, message: "Restarting" })));
await btn("Restart server").onclick(ev); await settle();
const p = posts("/api/restart");
out.f = { n: p.length, token: p[0] ? p[0][1].headers["X-Tracker-Token"] : null, tok: TOKEN };
return out;
""")
        self.assertIs(r["ok"], True)
        self.assertIn("Hub with 1 machine", r["a"]["text"])
        self.assertNotIn("Hub with 1 machines", r["a"]["text"])
        self.assertIn(STAYS_ON, r["a"]["text"])
        self.assertNotIn("Stop being a hub", r["a"]["names"])
        self.assertNotIn("Create hub", r["a"]["names"])
        self.assertIn(NOTE, r["b"]["text"])
        self.assertIn("Restart server", r["b"]["names"])
        self.assertIn("Stop being a hub", r["b"]["names"])
        self.assertNotIn("Create hub", r["b"]["names"])
        self.assertIs(r["b"]["pair"], False)
        self.assertIn(NOTE, r["c"]["text"])
        self.assertEqual(r["c"]["names"].count("Remove"), 1)
        self.assertIn("tracker-hub.json cannot be read (x).", r["d"]["text"])
        self.assertIn("Not a hub", r["e"]["text"])
        self.assertIn("Create hub", r["e"]["names"])
        self.assertEqual(r["f"]["n"], 1)
        self.assertEqual(r["f"]["token"], r["f"]["tok"])

    def test_input_placeholders_show_samples(self):
        r = run_page(HUB_FX + r"""
if (!await openScreen(setupOf(HUB2))) return { ok: false };
const ph = label => { const f = field(label); return f ? f.attrs.placeholder : null; };
return { ok: true, address: ph("Hub address"), code: ph("Join code"), pair: ph("Pairing code") };
""")
        self.assertIs(r["ok"], True)
        self.assertEqual(r["address"], "Hub name or address, e.g. HUB-PC or 192.168.1.20")
        self.assertEqual(r["code"], "Code from the hub: cthub-... (whole line) or ctjoin-...")
        self.assertEqual(r["pair"], "Pairing code from Join hub on the other machine")
        for v in (r["address"], r["code"], r["pair"]):
            self.assertLessEqual(len(v), 60)

    def test_old_style_hub_without_machines_offers_create_hub(self):
        r = run_page(HUB_FX + r"""
if (!await openScreen(setupOf({ on: true, flag: false, restart: true, machines: [] }))) return { ok: false };
const out = { ok: true, text: screen(), names: names() };
route("/api/hub/create", () => Promise.resolve(answer(200, { ok: true, message: "Restarting", restart: true })));
const c = btn("Create hub"); if (c) await c.onclick(ev);
await settle();
out.posts = posts("/api/hub/create").length;
return out;
""")
        self.assertIs(r["ok"], True)
        self.assertIn("Hub with 0 machines", r["text"])
        self.assertIn(KEEP_WARNING, r["text"])
        self.assertIn("Create hub", r["names"])
        self.assertIn("Restart server", r["names"])   # next to Create hub: a user who wants hub mode off can restart
        self.assertNotIn(NOTE, r["text"])
        self.assertEqual(r["posts"], 1)

    def test_text_only_refresh_and_run_change(self):
        r = run_page(HUB_FX + r"""
const m = label => ({ label, created: T0, last_contact: null, bound: true });
const evil = ["<img src=x onerror=alert(1)>", "<script>alert(1)</script>", "<u>hub.example</u>", "<b>x</b>", "<i>y</i>"];
if (!await openScreen(setupOf({ on: true, flag: true, address: evil[2], firewall: evil[3], problem: evil[4],
  machines: [m(evil[0]), m(evil[1])] }))) return { ok: false };
const out = { ok: true, text: screen(), htmls: htmls(box("setup")).length };
async function next(s) { serveSetup(s); fire(5000); await settle(); return screen(); }
out.bad = [await next(Object.assign(setupOf(), { hub: null })), await next(Object.assign(setupOf(), { hub: "x" })),
  await next(setupOf({ on: true, machines: "x" }))];
serveSetup(setupOf()); const g0 = gets(); fire(5000); await settle(); out.refresh = gets() - g0;
route("/api/setup", () => Promise.resolve(answer(500, { error: "error, see tracker.log" })));
fire(5000); await settle();
out.e500 = { text: screen(), timer: timers.some(t => t.ms === 5000 && !cleared.includes(t.id)) };
route("/api/setup", () => Promise.reject(new TypeError("x")));
fire(5000); await settle(); out.down = screen();
const g1 = gets(); stopped = true; fire(5000); await settle();
out.stopped = { gets: gets() - g1, timers: timers.filter(t => t.ms === 5000 && !cleared.includes(t.id)).length };
stopped = false;
serveSetup(setupOf(null, null, { run: "run-3" }));
await loadSetup(); await settle();
out.run = { reloads: reloads.length, saved: sessionStorage.getItem("pageState") };
return out;
""")
        self.assertIs(r["ok"], True)
        for s in ("<img src=x onerror=alert(1)>", "<script>alert(1)</script>", "<u>hub.example</u>", "<b>x</b>",
                  "<i>y</i>"):
            self.assertIn(s, r["text"])
        self.assertEqual(r["htmls"], 0)
        self.assertIn("Not a hub", r["bad"][0])
        self.assertIn("Not a hub", r["bad"][1])
        self.assertIn("Hub with 0 machines", r["bad"][2])
        self.assertEqual(r["refresh"], 1)
        self.assertIn("Could not read the hub setup: error, see tracker.log", r["e500"]["text"])
        self.assertIs(r["e500"]["timer"], True)
        self.assertIn("Could not read the hub setup: page server not reachable", r["down"])
        self.assertEqual(r["stopped"], {"gets": 0, "timers": 0})
        self.assertEqual(r["run"]["reloads"], 1)
        self.assertIs(json.loads(r["run"]["saved"])["setup"], True)


# ---------------------------------------------------------------- direction A on the hub: Make a join code (D-19, D-21)
CODE_MADE = ("Paste the line into Join hub on the joining machine (or type one of these addresses there and paste "
             "the code): it starts sending at once, with nothing to paste back here. The code works once, within 15 "
             "minutes.")
CODE_NOT_HUB = "Only a hub makes a join code: press Create hub on this machine first (if you just did, wait for the restart)."
CANCELLED = "Join code cancelled: it no longer works."
NO_CODE = "No such join code: it was used, cancelled or has expired."
COPIED_JOIN = "Copied - paste it in Join hub on the joining machine"
LINE_LABEL = "Paste this whole line into Join hub on the other machine (right box), leave the left box empty"
CODE_LABEL = "Or type one of the addresses above in the left box and paste this code in the right box"
JOIN_FX = HUB_FX + consts(LINE_LABEL=LINE_LABEL, CODE_LABEL=CODE_LABEL,CODE_MADE=CODE_MADE, CODE_NOT_HUB=CODE_NOT_HUB, CANCELLED=CANCELLED, NO_CODE=NO_CODE) + r"""
const JCODE = "ctjoin-" + "B".repeat(43), JLINE = "cthub-" + "C".repeat(120);
const MADE = { ok: true, name: "office-laptop", ipv4: ["192.0.2.10", "198.51.100.7"], port: 47999, code: JCODE,
  line: JLINE, ref: "a1b2c3d4", label: "", valid_until: isoIn(900), message: CODE_MADE };
const PENDING = { ref: "a1b2c3d4", label: "", created: T0, valid_until: isoIn(900) };
const LABEL = "Label for the joining machine (optional)";
"""


@unittest.skipUnless(NODE, "node is not installed")
class HubJoinCode(unittest.TestCase):
    def test_make_a_join_code_shows_everything_once(self):
        r = run_page(JOIN_FX + consts(COPIED_JOIN=COPIED_JOIN) + r"""
if (!await openScreen(setupOf(HUB2))) return { ok: false };
const out = { ok: true, label: !!field(LABEL), make: !!btn("Make a join code") };
route("/api/hub/code", () => Promise.resolve(answer(200, MADE)));
const withCode = () => serveSetup(setupOf(HUB2, [], { codes: [PENDING] }));
withCode();
const leak = () => writes.some(w => w.includes(JCODE) || w.includes(JLINE)) || toastText().includes(JCODE)
  || toastText().includes(JLINE) || [box("setup"), ...box("setup").walk()].some(e => e.title.includes(JCODE) || e.title.includes(JLINE));
const g0 = gets(); const mb = btn("Make a join code"); if (mb) await mb.onclick(ev); await settle();
out.bodies = bodies("/api/hub/code"); const p0 = posts("/api/hub/code")[0];
out.token = p0 ? p0[1].headers["X-Tracker-Token"] : null; out.tok = TOKEN; out.gets = gets() - g0; out.text = screen();
const code = field("Join code to copy"), line = field("Join line to copy");
out.code = code ? { value: code.value, ro: code.readOnly } : null; out.line = line ? { value: line.value, ro: line.readOnly } : null;
out.order = [out.text.indexOf(LINE_LABEL), out.text.indexOf(CODE_LABEL)];
out.rows = [line ? line.rows : null, code ? code.rows : null];
const copies = buttons().filter(b => b.textContent.trim() === "Copy"); out.nCopy = copies.length;
if (copies[1]) { await copies[1].onclick(ev); out.t1 = toastText(); }
if (copies[2]) { await copies[2].onclick(ev); out.t2 = toastText(); }
out.time = clockOf(isoIn(900));
fire(5000); await settle(); out.kept = [!!field("Join code to copy"), !!field("Join line to copy")];
savePageState(); out.leak = leak();
serveSetup(setupOf(HUB2, [], { codes: [] })); fire(5000); await settle();
out.gone = [!!field("Join code to copy"), !!field("Join line to copy")];
withCode(); field(LABEL).value = "  spare  ";
await btn("Make a join code").onclick(ev); await settle();
out.bodies2 = bodies("/api/hub/code");
route("/api/hub/code", () => Promise.resolve(answer(200, Object.assign({}, MADE, { ipv4: [] }))));
await btn("Make a join code").onclick(ev); await settle(); out.none = screen();
serveSetup(setupOf(HUB2, [], { codes: [] })); fire(5000); await settle();
route("/api/hub/code", () => Promise.resolve(answer(409, { ok: false, message: CODE_NOT_HUB })));
await btn("Make a join code").onclick(ev); await settle();
out.r409 = { text: screen(), code: !!field("Join code to copy") };
route("/api/hub/code", () => Promise.resolve(answer(400, { error: "bad body" })));
await btn("Make a join code").onclick(ev); await settle(); out.rbad = screen();
const d = deferred(); route("/api/hub/code", () => d.promise);
btn("Make a join code").onclick(ev); await settle();
const n0 = posts("/api/hub/code").length;
out.busy = btn("Make a join code").disabled;
btn("Make a join code").onclick(ev); await settle(); out.extra = posts("/api/hub/code").length - n0;
d.resolve(answer(409, { ok: false, message: CODE_NOT_HUB })); await settle();
serveSetup(setupOf()); fire(5000); await settle(); out.off = !!btn("Make a join code");
return out;
""")
        self.assertIs(r["ok"], True)
        self.assertIs(r["label"], True)
        self.assertIs(r["make"], True)
        self.assertEqual(r["bodies"], [{}])
        self.assertTrue(r["tok"])
        self.assertEqual(r["token"], r["tok"])
        self.assertEqual(r["gets"], 1)
        for s in ("Computer name: office-laptop", "IPv4 addresses: 192.0.2.10, 198.51.100.7", "Port: 47999",
                  "Valid until " + r["time"] + ", works once", CODE_MADE):
            self.assertIn(s, r["text"])
        self.assertEqual(r["code"], {"value": "ctjoin-" + "B" * 43, "ro": True})
        self.assertEqual(r["line"], {"value": "cthub-" + "C" * 120, "ro": True})
        self.assertEqual(r["nCopy"], 3)
        self.assertGreaterEqual(r["order"][0], 0)   # the whole line is the main item, first; the code second, smaller
        self.assertGreater(r["order"][1], r["order"][0])
        self.assertGreater(r["rows"][0], r["rows"][1])
        self.assertEqual((r["t1"], r["t2"]), (COPIED_JOIN, COPIED_JOIN))
        self.assertEqual(r["kept"], [True, True])
        self.assertIs(r["leak"], False)
        self.assertEqual(r["gone"], [False, False])
        self.assertEqual(r["bodies2"], [{}, {"label": "spare"}])
        self.assertIn("IPv4 addresses: none found, use the computer name", r["none"])
        self.assertIn(CODE_NOT_HUB, r["r409"]["text"])
        self.assertIs(r["r409"]["code"], False)
        self.assertIn("bad body", r["rbad"])
        self.assertIs(r["busy"], True)
        self.assertEqual(r["extra"], 0)
        self.assertIs(r["off"], False)

    def test_pending_codes_and_cancel(self):
        r = run_page(JOIN_FX + r"""
const codes = [{ ref: "a1b2c3d4", label: "", created: T0, valid_until: isoIn(600) },
  { ref: "e5f6a7b8", label: "<b>spare</b>", created: T0, valid_until: isoIn(300) }, null, 5, { ref: 7 }];
if (!await openScreen(setupOf(HUB2, [], { codes }))) return { ok: false };
const out = { ok: true, text: screen(), htmls: htmls(box("setup")).length, cancels: names().filter(n => n === "Cancel").length,
  t600: clockOf(isoIn(600)), t300: clockOf(isoIn(300)) };
const cancel = i => buttons().filter(b => b.textContent.trim() === "Cancel")[i];
route("/api/hub/cancel", () => Promise.resolve(answer(200, { ok: true, message: CANCELLED })));
const g0 = gets(); await cancel(0).onclick(ev); await settle();
out.bodies = bodies("/api/hub/cancel"); out.token = posts("/api/hub/cancel")[0][1].headers["X-Tracker-Token"]; out.tok = TOKEN;
out.first = screen(); out.gets = gets() - g0;
route("/api/hub/cancel", () => Promise.resolve(answer(400, { ok: false, message: NO_CODE })));
await cancel(1).onclick(ev); await settle(); out.second = screen();
serveSetup(setupOf(HUB2, [], { codes: "x" })); fire(5000); await settle(); out.bad = screen();
return out;
""")
        self.assertIs(r["ok"], True)
        self.assertIn("Join code for any machine waiting, valid until " + r["t600"], r["text"])
        self.assertIn("Join code for <b>spare</b> waiting, valid until " + r["t300"], r["text"])
        self.assertEqual(r["cancels"], 2)
        self.assertEqual(r["htmls"], 0)
        self.assertEqual(r["bodies"], [{"ref": "a1b2c3d4"}])
        self.assertEqual(r["token"], r["tok"])
        self.assertIn(CANCELLED, r["first"])
        self.assertEqual(r["gets"], 1)
        self.assertIn(NO_CODE, r["second"])
        self.assertNotIn("waiting, valid until", r["bad"])


# ---------------------------------------------------------------- the sender half: Join hub (D-11, D-12, D-16)
JOIN_MSG = "Copy this code and paste it into Add a machine on office-laptop (Settings > Hubs) within 15 minutes."
LEFT = "Left office-laptop: this machine no longer sends to it."
PROBE = ("Cannot use office-laptop as a hub (not reachable): check the name, that Hub setup on that machine says it "
         "is a hub, and run the check it shows. Nothing was stored.")
EMPTY_ADDRESS = "Type the hub's computer name first."
NOT_SENDING = "Not sending to a hub"
CHOICE_Q = "How will you use this tracker?"
JOINED = "Sending to office-laptop: this machine's sessions are on its /all now and are sent every 30 seconds."
JOIN_MALFORMED = ("This join code is not whole: copy the code or the whole line again from Make a join code on the "
                  "hub.")
CODE_REFUSED = ("127.0.0.1 did not accept this join code (token refused (HTTP 401)): make a new join code on the hub "
                "and try again. Nothing was stored.")
SEND_FX = JOIN_FX + consts(JOIN_MSG=JOIN_MSG, LEFT=LEFT, PROBE=PROBE, JOINED=JOINED, JOIN_MALFORMED=JOIN_MALFORMED,
                           CODE_REFUSED=CODE_REFUSED) + r"""
const CODE = "ctpair-" + "A".repeat(170), U = "http://office-laptop:47321";
function entry(address, host, state, extra) { return Object.assign({ address, host, state, last_ok: null, error: null,
  valid_until: null }, extra || {}); }
const FOCUS = () => { FakeEl.prototype.focus = function () { document.activeElement = this; }; };
const leaked = secrets => writes.some(w => secrets.some(s => w.includes(s))) || secrets.some(s => toastText().includes(s))
  || [box("setup"), ...box("setup").walk()].some(e => secrets.some(s => e.title.includes(s)));
"""


@unittest.skipUnless(NODE, "node is not installed")
class JoinScreen(unittest.TestCase):
    def test_join_hub_shows_the_code_once(self):
        r = run_page(SEND_FX + r"""
FOCUS();
if (!await openScreen(setupOf())) return { ok: false };
const f = field("Hub address"); if (!f) return { ok: false };
f.value = "  office-laptop  ";
route("/api/hub/join", () => Promise.resolve(answer(200, { ok: true, code: CODE, host: "office-laptop", address: U,
  valid_until: isoIn(900), message: JOIN_MSG })));
const waiting = setupOf(null, [entry(U, "office-laptop", "waiting", { error: "token refused (HTTP 401)", valid_until: isoIn(900) })]);
serveSetup(waiting);
const g0 = gets(); await btn("Join hub").onclick(ev); await settle();
const out = { ok: true, bodies: bodies("/api/hub/join"), token: posts("/api/hub/join")[0][1].headers["X-Tracker-Token"],
  tok: TOKEN, gets: gets() - g0, text: screen(), time: clockOf(isoIn(900)) };
const cf = field("Pairing code to copy"); out.code = cf ? { value: cf.value, ro: cf.readOnly } : null;
const cp = btn("Copy"); if (cp) { await cp.onclick(ev); out.toast = toastText(); }
fire(5000); await settle(); out.kept = field("Pairing code to copy") ? field("Pairing code to copy").value === CODE : false;
savePageState(); out.leak = leaked([CODE]);
serveSetup(setupOf(null, [entry(U, "office-laptop", "sending", { last_ok: ago_iso(5) })])); fire(5000); await settle();
out.sending = { text: screen(), code: !!field("Pairing code to copy") };
field("Hub address").value = "   "; const n0 = posts("/api/hub/join").length;
await btn("Join hub").onclick(ev); await settle();
out.empty = { sent: posts("/api/hub/join").length - n0, text: screen() };
field("Hub address").value = "office-laptop"; await field("Hub address").onkeydown(KEY); await settle();
out.enter = posts("/api/hub/join").length - n0;
const d = deferred(); route("/api/hub/join", () => d.promise);
field("Hub address").value = "office-laptop";
btn("Join hub").onclick(ev); await settle();
const n1 = posts("/api/hub/join").length;
out.busy = btn("Join hub").disabled;
btn("Join hub").onclick(ev); await settle(); out.extra = posts("/api/hub/join").length - n1;
d.resolve(answer(400, { ok: false, message: PROBE })); await settle();
field("Hub address").value = "home-desktop"; field("Hub address").focus();
fire(5000); await settle();
out.focus = { value: field("Hub address").value, focused: document.activeElement === field("Hub address") };
return out;
""")
        self.assertIs(r["ok"], True)
        self.assertEqual(r["bodies"], [{"address": "office-laptop"}])
        self.assertTrue(r["tok"])
        self.assertEqual(r["token"], r["tok"])
        self.assertEqual(r["gets"], 1)
        self.assertIn(JOIN_MSG, r["text"])
        self.assertEqual(r["code"], {"value": "ctpair-" + "A" * 170, "ro": True})
        self.assertIn("Waiting for office-laptop to accept this machine (code valid until " + r["time"] + ")", r["text"])
        self.assertEqual(r["toast"], "Copied - paste it in Add a machine on office-laptop")
        self.assertIs(r["kept"], True)
        self.assertIs(r["leak"], False)
        self.assertIn("Sending to office-laptop, last contact just now", r["sending"]["text"])
        self.assertIs(r["sending"]["code"], False)
        self.assertNotIn(JOIN_MSG, r["sending"]["text"])   # accepted: no longer waiting for the paste
        self.assertEqual(r["empty"]["sent"], 0)
        self.assertIn(EMPTY_ADDRESS, r["empty"]["text"])
        self.assertEqual(r["enter"], 1)
        self.assertIs(r["busy"], True)
        self.assertEqual(r["extra"], 0)
        self.assertEqual(r["focus"], {"value": "home-desktop", "focused": True})

    def test_a_sender_that_is_not_reachable_brings_a_hint_about_the_hub_address(self):
        r = run_page(SEND_FX + r"""
const down = entry(U, "office-laptop", "sending", { last_ok: ago_iso(120), error: "not reachable" });
if (!await openScreen(setupOf(null, [down]))) return { ok: false };
const out = { ok: true, down: screen() };
serveSetup(setupOf(null, [entry(U, "office-laptop", "sending", { last_ok: ago_iso(5) })])); fire(5000); await settle();
out.up = screen();
// while waiting, a join code may still be on its way: no advice to join again
serveSetup(setupOf(null, [entry(U, "office-laptop", "waiting", { new_code: false, error: "not reachable",
  valid_until: ago_iso(60) })])); fire(5000); await settle();
out.waiting = screen();
return out;
""")
        self.assertIs(r["ok"], True)
        self.assertEqual(r["down"].count("may point to an old address"), 1)
        self.assertNotIn("old address", r["up"])
        self.assertIn("(not reachable)", r["waiting"])
        self.assertNotIn("old address", r["waiting"])

    def test_sender_lines(self):
        r = run_page(SEND_FX + r"""
const hubs =[entry(U, "office-laptop", "sending", { last_ok: ago_iso(120) }),
  entry("http://hub.example:47999", "hub.example", "sending", { last_ok: ago_iso(3 * 3600), error: "not reachable" }),
  entry("http://home-desktop:47321", "home-desktop", "waiting", { valid_until: isoIn(600) }),
  entry("http://127.0.0.1:47999", "127.0.0.1", "waiting", { valid_until: ago_iso(60), error: "not reachable" }),
  entry("http://home-desktop:47999", "home-desktop", "expired", { valid_until: ago_iso(300) }),
  entry("http://office-laptop:47999", "office-laptop", "no token"), null, 5, {}, { address: 7, host: "x" }];
if (!await openScreen(setupOf(null, hubs))) return { ok: false };
const nm = names(), out = { ok: true, text: screen(), make: nm.filter(n => n === "Make a new code").length,
  leave: nm.filter(n => n === "Leave hub").length, t600: clockOf(isoIn(600)), tAgo: clockOf(ago_iso(60)) };
serveSetup(setupOf()); fire(5000); await settle();
out.none = { text: screen(), leave: names().filter(n => n === "Leave hub").length };
serveSetup(Object.assign(setupOf(), { hubs: "x" })); fire(5000); await settle(); out.bad = screen();
return out;
""")
        self.assertIs(r["ok"], True)
        for s in ("Sending to office-laptop, last contact 2 min ago",
                  "Sending to hub.example: not reachable, last contact 3 h ago",
                  "Waiting for home-desktop to accept this machine (code valid until " + r["t600"] + ")",
                  "Waiting for 127.0.0.1 to accept this machine (code expired at " + r["tAgo"] +
                  "; 127.0.0.1 has not answered: not reachable)",
                  "The pairing code for home-desktop expired before home-desktop accepted it: make a new code and "
                  "paste it into Add a machine there.",
                  "office-laptop is listed without a token here: Leave hub, then Join hub again."):
            self.assertEqual(r["text"].count(s), 1, s)
        self.assertEqual((r["make"], r["leave"]), (3, 6))
        self.assertNotIn(NOT_SENDING, r["text"])
        self.assertIn(NOT_SENDING, r["none"]["text"])
        self.assertEqual(r["none"]["leave"], 0)
        self.assertIn(NOT_SENDING, r["bad"])

    def test_make_a_new_code_leave_and_join_refusals(self):
        r = run_page(SEND_FX + r"""
const H = "http://home-desktop:47321";
if (!await openScreen(setupOf(null, [entry(H, "home-desktop", "waiting", { valid_until: isoIn(600) }),
  entry(U, "office-laptop", "sending", { last_ok: ago_iso(5) })]))) return { ok: false };
const out = { ok: true };
route("/api/hub/join", () => Promise.resolve(answer(200, { ok: true, code: CODE, host: "home-desktop", address: H,
  valid_until: isoIn(900), message: "m" })));
const mk = btn("Make a new code"); if (mk) await mk.onclick(ev); await settle();
out.make = { bodies: bodies("/api/hub/join"), code: field("Pairing code to copy") ? field("Pairing code to copy").value === CODE : false };
const asked = []; let allow = false; window.confirm = m => { asked.push(m); return allow; };
const leave = i => buttons().filter(b => b.textContent.trim() === "Leave hub")[i];
route("/api/hub/leave", () => Promise.resolve(answer(200, { ok: true, message: "Left home-desktop: this machine no longer sends to it." })));
await leave(0).onclick(ev); await settle(); out.declined = posts("/api/hub/leave").length;
allow = true; await leave(0).onclick(ev); await settle();
out.leave = { bodies: bodies("/api/hub/leave"), ask: asked[1], token: posts("/api/hub/leave")[0][1].headers["X-Tracker-Token"], tok: TOKEN,
  text: screen(), code: !!field("Pairing code to copy") };
route("/api/hub/leave", () => Promise.resolve(answer(200, { ok: true, message: LEFT })));
await leave(1).onclick(ev); await settle(); out.left = screen();
const join = async a => { field("Hub address").value = "office-laptop"; route("/api/hub/join", () => a ? Promise.resolve(a) : Promise.reject(new TypeError("x")));
  await btn("Join hub").onclick(ev); await settle(); return { text: screen(), code: !!field("Pairing code to copy") }; };
out.probe = await join(answer(400, { ok: false, message: PROBE }));
out.bad = await join(answer(400, { error: "bad body" }));
out.r403 = await join(answer(403, { error: "forbidden" }));
out.down = await join(null);
return out;
""")
        self.assertIs(r["ok"], True)
        self.assertEqual(r["make"], {"bodies": [{"address": "http://home-desktop:47321"}], "code": True})
        self.assertEqual(r["declined"], 0)
        self.assertEqual(r["leave"]["bodies"], [{"address": "http://home-desktop:47321"}])
        self.assertIn("home-desktop", r["leave"]["ask"])
        self.assertEqual(r["leave"]["token"], r["leave"]["tok"])
        self.assertIn("Left home-desktop: this machine no longer sends to it.", r["leave"]["text"])
        self.assertIs(r["leave"]["code"], False)
        self.assertIn(LEFT, r["left"])
        self.assertIn(PROBE, r["probe"]["text"])
        self.assertIs(r["probe"]["code"], False)
        self.assertIn("bad body", r["bad"]["text"])
        self.assertIn(RELOAD, r["r403"]["text"])
        self.assertIn(UNREACHABLE, r["down"]["text"])


# ---------------------------------------------------------------- the first-run choice (D-15)
@unittest.skipUnless(NODE, "node is not installed")
class FirstRun(unittest.TestCase):
    def test_choice_shown_once(self):
        r = run_page(SEND_FX + consts(CHOICE_Q=CHOICE_Q) + r"""
showSnap(snapOf());
for (const v of ["true", 1, {}, null]) showSnap(snapOf({ first_run: v }));
const out = { ids: Object.keys(__ids).filter(k => k === "#firstrun" || k === "#setup") };
showSnap(snapOf({ first_run: true }));
const fr = box("firstrun");
out.shown = { hidden: fr.hidden, text: fr.textContent, names: names(fr) };
const d = deferred(); route("/api/setup-choice", () => d.promise);
const b = btn("Just this machine", fr); if (b) b.onclick(ev);
await settle();
out.disabled = buttons(fr).map(x => x.disabled);
d.resolve(answer(200, { ok: true })); await settle();
out.bodies = bodies("/api/setup-choice"); out.token = posts("/api/setup-choice")[0][1].headers["X-Tracker-Token"]; out.tok = TOKEN;
out.hidden = fr.hidden; out.gets = gets(); out.toast = toastText();
const n0 = posts("/api/setup-choice").length;
showSnap(snapOf({ first_run: true }));
out.again = { hidden: fr.hidden, sent: posts("/api/setup-choice").length - n0 };
return out;
""")
        self.assertEqual(r["ids"], [])
        self.assertIs(r["shown"]["hidden"], False)
        self.assertIn(CHOICE_Q, r["shown"]["text"])
        self.assertEqual(r["shown"]["names"], ["Just this machine", "Create hub", "Join hub"])
        self.assertEqual(r["disabled"], [True, True, True])
        self.assertEqual(r["bodies"], [{"choice": "single"}])
        self.assertEqual(r["token"], r["tok"])
        self.assertIs(r["hidden"], True)
        self.assertEqual(r["gets"], 0)
        self.assertIn("Settings > Hubs", r["toast"])
        self.assertEqual(r["again"], {"hidden": True, "sent": 0})

    def test_create_and_join_open_the_screen(self):
        a = run_page(SEND_FX + r"""
showSnap(snapOf({ first_run: true }));
route("/api/setup-choice", () => Promise.resolve(answer(200, { ok: true }))); serveSetup(setupOf());
const b = btn("Create hub", box("firstrun")); if (b) await b.onclick(ev); await settle();
return { bodies: bodies("/api/setup-choice"), hidden: box("firstrun").hidden, setup: box("setup").hidden, gets: gets(),
  created: posts("/api/hub/create").length, joined: posts("/api/hub/join").length, create: names().includes("Create hub") };
""")
        self.assertEqual(a["bodies"], [{"choice": "create"}])
        self.assertIs(a["hidden"], True)
        self.assertIs(a["setup"], False)
        self.assertEqual(a["gets"], 1)
        self.assertEqual((a["created"], a["joined"]), (0, 0))
        self.assertIs(a["create"], True)
        b = run_page(SEND_FX + r"""
FOCUS();
showSnap(snapOf({ first_run: true }));
route("/api/setup-choice", () => Promise.resolve(answer(200, { ok: true }))); serveSetup(setupOf());
const j = btn("Join hub", box("firstrun")); if (j) await j.onclick(ev); await settle();
return { bodies: bodies("/api/setup-choice"), setup: box("setup").hidden, focused: field("Hub address") ? document.activeElement === field("Hub address") : null,
  joined: posts("/api/hub/join").length };
""")
        self.assertEqual(b["bodies"], [{"choice": "join"}])
        self.assertIs(b["setup"], False)
        self.assertIs(b["focused"], True)
        self.assertEqual(b["joined"], 0)
        c = run_page(SEND_FX + r"""
showSnap(snapOf({ first_run: true }));
const fr = box("firstrun"), out = [];
for (const a of [answer(400, { ok: false, message: "Cannot read x (it does not exist)." }), answer(403, { error: "forbidden" }), null]) {
  route("/api/setup-choice", () => a ? Promise.resolve(a) : Promise.reject(new TypeError("x")));
  const b = btn("Join hub", fr); if (b) await b.onclick(ev); await settle();
  out.push({ text: fr.textContent, hidden: fr.hidden, enabled: buttons(fr).every(x => !x.disabled) });
}
return out;
""")
        want = ["Cannot read x (it does not exist).", RELOAD, UNREACHABLE]
        for text, got in zip(want, c):
            self.assertIn(text, got["text"])
            self.assertIs(got["hidden"], False)
            self.assertIs(got["enabled"], True)


# ---------------------------------------------------------------- markup and CSS of the choice and the screen (pure Python)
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


class SetupCss(unittest.TestCase):
    """The panels keep their text inside them at every width rule of the page (LEARN 2026-12-12). The measurement at
    real widths is the owner's merge-gate step; this reads the rules."""
    WIDTHS = (500, 990, 991, 1235, 1236, 1252, 1253, 1464, 1465, 1700)

    def test_screen_text_wraps_inside_the_panel(self):
        rules = css_rules(style_of(page_text()))
        seen = 0
        for w in self.WIDTHS:
            for sels, decl, cond, order in rules:
                if not active((sels, decl, cond, order), w):
                    continue
                for sel in sels:
                    if "#setup" not in sel and "#firstrun" not in sel:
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
        self.assertGreater(seen, 0)
        for ident in ("#setup", "#firstrun"):
            with self.subTest(ident=ident):
                merged = rule_for(rules, ident)
                self.assertEqual(merged.get("overflow-wrap"), "anywhere")
                self.assertIn("max-width", merged)
                if "display" in merged:
                    self.assertEqual(rule_for(rules, ident + "[hidden]").get("display"), "none")


# ---------------------------------------------------------------- direction A on the joining machine: Join code (D-20)
@unittest.skipUnless(NODE, "node is not installed")
class JoinWithCode(unittest.TestCase):
    def test_join_with_a_hub_code(self):
        r = run_page(SEND_FX + r"""
if (!await openScreen(setupOf())) return { ok: false };
const fc = field("Join code"); if (!fc) return { ok: false };
field("Hub address").value = "office-laptop:47999"; fc.value = "  " + JCODE + "  ";
route("/api/hub/join", () => Promise.resolve(answer(200, { ok: true, host: "office-laptop",
  address: "http://office-laptop:47999", message: JOINED })));
serveSetup(setupOf(null, [entry("http://office-laptop:47999", "office-laptop", "sending", { last_ok: ago_iso(1) })]));
const g0 = gets(); await btn("Join hub").onclick(ev); await settle();
const out = { ok: true, body: bodies("/api/hub/join")[0], token: posts("/api/hub/join")[0][1].headers["X-Tracker-Token"], tok: TOKEN,
  text: screen(), pairing: !!field("Pairing code to copy"), vals: [field("Hub address").value, field("Join code").value], gets: gets() - g0 };
field("Hub address").value = JLINE; field("Join code").value = "";
await btn("Join hub").onclick(ev); await settle();
out.line = bodies("/api/hub/join")[1];
field("Hub address").value = ""; field("Join code").value = JLINE;   // the line in the right box, the left one empty
await btn("Join hub").onclick(ev); await settle();
out.rightLine = bodies("/api/hub/join")[2];
out.rightText = screen();
field("Hub address").value = "office-laptop"; field("Join code").value = "ctjoin-x";
const n0 = posts("/api/hub/join").length;
await field("Join code").onkeydown(KEY); await settle(); out.enter = posts("/api/hub/join").length - n0;
FOCUS();
field("Hub address").value = "home-desktop"; field("Join code").value = "ctjoin-x"; fire(5000); await settle();
out.kept = [field("Hub address").value, field("Join code").value];
savePageState(); out.leak = leaked([JCODE, JLINE]);
return out;
""")
        self.assertIs(r["ok"], True)
        self.assertEqual(r["body"], {"address": "office-laptop:47999", "code": "ctjoin-" + "B" * 43})
        self.assertEqual(r["token"], r["tok"])
        self.assertIn(JOINED, r["text"])
        self.assertIs(r["pairing"], False)
        self.assertEqual(r["vals"], ["", ""])
        self.assertEqual(r["gets"], 1)
        self.assertIn("Sending to office-laptop, last contact just now", r["text"])
        self.assertEqual(r["line"], {"address": "cthub-" + "C" * 120})
        self.assertEqual(r["rightLine"], {"address": "cthub-" + "C" * 120})
        self.assertNotIn(EMPTY_ADDRESS, r["rightText"])
        self.assertEqual(r["enter"], 1)
        self.assertEqual(r["kept"], ["home-desktop", "ctjoin-x"])
        self.assertIs(r["leak"], False)

    def test_join_code_refusals(self):
        r = run_page(SEND_FX + r"""
if (!await openScreen(setupOf())) return { ok: false };
const out = [];
for (const a of [answer(400, { ok: false, message: JOIN_MALFORMED }), answer(400, { ok: false, message: CODE_REFUSED }),
  answer(403, { error: "forbidden" }), null]) {
  field("Hub address").value = "office-laptop:47999"; field("Join code").value = JCODE;
  route("/api/hub/join", () => a ? Promise.resolve(a) : Promise.reject(new TypeError("x")));
  await btn("Join hub").onclick(ev); await settle();
  out.push({ text: screen(), vals: [field("Hub address").value, field("Join code").value], code: !!field("Pairing code to copy") });
}
return { ok: true, out };
""")
        self.assertIs(r["ok"], True)
        for text, got in zip([JOIN_MALFORMED, CODE_REFUSED, RELOAD, UNREACHABLE], r["out"]):
            self.assertIn(text, got["text"])
            self.assertEqual(got["vals"], ["office-laptop:47999", "ctjoin-" + "B" * 43])
            self.assertIs(got["code"], False)


# ---------------------------------------------------------------- the setup read carries the page token (D-12)
@unittest.skipUnless(NODE, "node is not installed")
class SetupReadToken(unittest.TestCase):
    def test_every_setup_read_sends_the_token(self):
        r = run_page(r"""
if (!await openScreen(setupOf())) return { ok: false };
fire(5000); await settle();
const reads = posts("/api/setup").map(c => { const o = c[1] || {}; return { url: c[0],
  token: (o.headers || {})["X-Tracker-Token"] || null, cache: o.cache || null, method: "method" in o,
  body: "body" in o }; });
return { ok: true, reads, tok: TOKEN };
""")
        self.assertIs(r["ok"], True)
        self.assertTrue(r["tok"])
        want = {"url": "/api/setup", "token": r["tok"], "cache": "no-store", "method": False, "body": False}
        self.assertEqual(r["reads"], [want, want])   # the first read and the 5 s refresh


# ---------------------------------------------------------------- a join code still on its way to the hub (D-14)
ON_ITS_WAY = "Waiting for %s to accept this machine: the join code may still be on its way to %s"
# waiting(extra): one waiting entry. waitLine(): the waiting line's text and buttons. shot(): the screen with `hubs`.
WAIT_FX = SEND_FX + r"""
const waiting = extra => entry(U, "office-laptop", "waiting", Object.assign({ valid_until: isoIn(600) }, extra || {}));
function waitLine() { const r = [...box("setup").walk()].find(e => e.classList.contains("sb")
  && e.textContent.startsWith("Waiting for")); return r ? { text: r.children[0].textContent, names: names(r) } : null; }
async function shot(hubs) { serveSetup(setupOf(null, hubs)); fire(5000); await settle();
  return { text: screen(), names: names() }; }
"""


@unittest.skipUnless(NODE, "node is not installed")
class JoinOnItsWay(unittest.TestCase):
    """`new_code: false` on a waiting entry: the line says the code may still arrive and offers Leave hub only, as a new
    code would replace the token that send carries."""
    LINE = ON_ITS_WAY % ("office-laptop", "office-laptop")

    def test_no_new_code_while_on_its_way(self):
        r = run_page(WAIT_FX + r"""
if (!await openScreen(setupOf(null, [waiting({ new_code: false })]))) return { ok: false };
const out = { ok: true, line: waitLine(), all: names() };
route("/api/hub/leave", () => Promise.resolve(answer(200, { ok: true, message: LEFT })));
const l = btn("Leave hub"); if (l) await l.onclick(ev); await settle();
out.left = bodies("/api/hub/leave"); out.address = U;
return out;
""")
        self.assertIs(r["ok"], True)
        self.assertEqual(r["line"], {"text": self.LINE, "names": ["Leave hub"]})
        self.assertNotIn("Make a new code", r["all"])
        self.assertEqual(r["left"], [{"address": r["address"]}])

    def test_error_and_passed_time(self):
        r = run_page(WAIT_FX + r"""
const e = waiting({ new_code: false, error: "not reachable", valid_until: ago_iso(60) });
if (!await openScreen(setupOf(null, [e]))) return { ok: false };
return { ok: true, line: waitLine(), text: screen() };
""")
        self.assertIs(r["ok"], True)
        self.assertEqual(r["line"], {"text": self.LINE + " (not reachable)", "names": ["Leave hub"]})
        self.assertNotIn("code expired", r["text"])

    def test_offered_again(self):
        r = run_page(WAIT_FX + r"""
if (!await openScreen(setupOf(null, [waiting({ new_code: false })]))) return { ok: false };
const before = waitLine();
await shot([waiting()]);
return { ok: true, before, after: waitLine(), time: clockOf(isoIn(600)) };
""")
        self.assertIs(r["ok"], True)
        self.assertEqual(r["before"]["names"], ["Leave hub"])
        self.assertEqual(r["after"], {"text": "Waiting for office-laptop to accept this machine (code valid until %s)"
                                              % r["time"], "names": ["Make a new code", "Leave hub"]})

    def test_only_false_on_waiting(self):
        r = run_page(WAIT_FX + r"""
if (!await openScreen(setupOf())) return { ok: false };
const pairs = [];
for (const v of ["false", 0, null, true])
  pairs.push([await shot([waiting({ new_code: v })]), await shot([waiting()])]);
for (const state of ["sending", "expired", "no token"])
  pairs.push([await shot([entry(U, "office-laptop", state, { new_code: false })]),
    await shot([entry(U, "office-laptop", state)])]);
return { ok: true, pairs };
""")
        self.assertIs(r["ok"], True)
        self.assertEqual(len(r["pairs"]), 7)
        for i, (got, as_today) in enumerate(r["pairs"]):
            with self.subTest(case=i):
                self.assertEqual(got, as_today)
        self.assertIn("Make a new code", r["pairs"][5][0]["names"])   # expired still offers it

    def test_text_only(self):
        host, err = "<img src=x onerror=alert(1)>", "<b>x</b>"
        r = run_page(WAIT_FX + consts(EVIL=host, ERR=err) + r"""
const e = entry(U, EVIL, "waiting", { new_code: false, error: ERR, valid_until: isoIn(600) });
if (!await openScreen(setupOf(null, [e]))) return { ok: false };
return { ok: true, line: waitLine(), htmls: htmls(box("setup")) };
""")
        self.assertIs(r["ok"], True)
        self.assertEqual(r["line"]["text"], ON_ITS_WAY % (host, host) + " (" + err + ")")
        self.assertEqual(r["htmls"], [])


# ---------------------------------------------------------------- the sample in the label box (D-17)
SAMPLE = "Optional label, e.g. study laptop"


@unittest.skipUnless(NODE, "node is not installed")
class JoinLabelSample(unittest.TestCase):
    """The sample is a placeholder: never the box's value, never sent."""

    def test_sample(self):
        r = run_page(JOIN_FX + r"""
if (!await openScreen(setupOf(HUB2))) return { ok: false };
const see = () => { const f = field(LABEL); return f ? [f.attrs.placeholder, f.value] : null; };
const out = { ok: true, first: see() };
fire(5000); await settle(); out.refreshed = see();
route("/api/hub/code", () => Promise.resolve(answer(409, { ok: false, message: CODE_NOT_HUB })));
await btn("Make a join code").onclick(ev); await settle();
fire(5000); await settle();
out.bodies = bodies("/api/hub/code"); out.after = see();
return out;
""")
        self.assertIs(r["ok"], True)
        self.assertEqual((r["first"], r["refreshed"], r["after"]), ([SAMPLE, ""],) * 3)
        self.assertLessEqual(len(SAMPLE), 60)
        self.assertEqual(r["bodies"], [{}])

    def test_typed_label(self):
        typed = "  Bürö <b> laptop  "
        r = run_page(JOIN_FX + consts(TYPED=typed) + r"""
if (!await openScreen(setupOf(HUB2))) return { ok: false };
field(LABEL).value = TYPED;
route("/api/hub/code", () => Promise.resolve(answer(409, { ok: false, message: CODE_NOT_HUB })));
await btn("Make a join code").onclick(ev); await settle();
fire(5000); await settle();
return { ok: true, bodies: bodies("/api/hub/code"), value: field(LABEL).value };
""")
        self.assertIs(r["ok"], True)
        self.assertEqual(r["bodies"], [{"label": "Bürö <b> laptop"}])
        self.assertEqual(r["value"], typed)


if __name__ == "__main__":
    unittest.main()
