"""Hub status lines and the Sync now button on the sessions page (v2 phase 2, plan 02-04: PUSH-05, PUSH-06).

Three kinds of checks:
- node tests run the page's main <script> in a `vm` context with a small fake DOM, per-URL fetch routes and
  recorded timers (skipped without node);
- NoHubsGolden compares the DOM the page builds with the DOM the pre-v2 page builds for a snapshot without
  `hubs` (the page builds no new element, D-28);
- FooterMarkup, FooterCss and StaticGuards read the page in pure Python (they run without node, also on WSL).

The file reads only tracker_page.html (and the pre-v2 copy through git) and writes only into a
TemporaryDirectory, so it never touches ~/.claude or ~/.claude-work and needs no TRACKER_HOME (it does not import
tracker, D-27). Hosts in fixtures are made up: office-laptop, 127.0.0.1, hub.example.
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
PAGE = os.path.join(ROOT, "tracker_page.html")
NODE = shutil.which("node")


def page_text():
    with open(PAGE, encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------- node harness: the page script with a fake DOM
# Copied from tests/test_page_profiles.py, with four changes: fetch answers from per-URL `routes`, setTimeout and
# clearTimeout are recorded (`timers`, `cleared`), the `#id` map is exposed as `__ids`, and the scenario's value is
# awaited (the scenario is an async function).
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
const calls = [], routes = {}, timers = [], cleared = [];
let timerId = 0;
const ctx = { document, localStorage: store(), sessionStorage: store(), navigator: {}, calls, routes, timers, cleared,
  __ids: ids,
  fetch: (url, opts) => { calls.push([url, opts || null]); const f = routes[String(url).split("?")[0]];
    return f ? f(opts) : new Promise(() => {}); },
  setTimeout: (fn, ms) => { const id = ++timerId; timers.push({ id, fn, ms }); return id; },
  clearTimeout: id => { cleared.push(id); }, setInterval: () => 0, clearInterval() {}, queueMicrotask, TextEncoder,
  confirm: () => true, CSS: { escape: s => s }, getSelection: () => ({ isCollapsed: true }), innerHeight: 800,
  innerWidth: 1500, scrollY: 0, scrollTo() {}, location: { reload() {} }, addEventListener() {}, console, Event: class {},
  FakeEl };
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
function htmls(e) { const out = []; for (const x of [e, ...e.walk()]) if (x.html != null) out.push(x.html); return out; }
// the time `sec` seconds before the pinned page clock, in the server's utc_iso form (seconds, +00:00)
function ago_iso(sec) { return new Date(Date.now() - sec * 1000).toISOString().replace(/\.\d{3}Z$/, "+00:00"); }
function hub(host, extra) { return Object.assign({ host, last_ok: null, error: null, token: true }, extra || {}); }
function hubLines() { return box("hubinfo").children.filter(c => typeof c !== "string")
  .map(e => ({ text: e.textContent, cls: e.className, title: e.title })); }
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


# ---------------------------------------------------------------- footer status lines (PUSH-06)
@unittest.skipUnless(NODE, "node not installed")
class HubStatusLines(unittest.TestCase):
    """One `.hubline` per entry of `hubs`, by the first contract rule that applies (D-24, D-34, D-09)."""

    def test_prd_lines_in_data_order(self):
        r = run_page(r"""
showSnap(snapOf({ hubs: [hub("office-laptop", { token: false }), hub("office-laptop", { error: "not reachable" }),
  hub("office-laptop", { last_ok: ago_iso(120) }), hub("127.0.0.1")] }));
return { lines: hubLines().map(l => l.text), sync: box("sync").hidden, info: box("hubinfo").hidden };
""")
        self.assertEqual(r["lines"], ["office-laptop: no token", "office-laptop: not reachable",
                                      "office-laptop: last contact 2 min ago", "127.0.0.1: no contact yet"])
        self.assertIs(r["sync"], False)
        self.assertIs(r["info"], False)

    def test_first_rule_wins(self):
        r = run_page(r"""
showSnap(snapOf({ hubs: [hub("office-laptop", { token: false, error: "not reachable", last_ok: ago_iso(120) }),
  hub("hub.example", { error: "token refused (HTTP 401)", last_ok: ago_iso(120) }),
  hub("127.0.0.1", { last_ok: ago_iso(120) })] }));
return hubLines();
""")
        self.assertEqual([l["text"] for l in r], ["office-laptop: no token", "hub.example: token refused (HTTP 401)",
                                                  "127.0.0.1: last contact 2 min ago"])
        self.assertIn("err", r[1]["cls"].split())
        self.assertNotIn("err", r[0]["cls"].split())
        self.assertNotIn("err", r[2]["cls"].split())
        for l in r:
            self.assertIn("hubline", l["cls"].split())

    def test_ago_forms(self):
        r = run_page(r"""
showSnap(snapOf({ hubs: [hub("office-laptop", { last_ok: ago_iso(30) }), hub("hub.example", { last_ok: ago_iso(3 * 3600) })] }));
return hubLines().map(l => l.text);
""")
        self.assertEqual(r, ["office-laptop: last contact just now", "hub.example: last contact 3 h ago"])

    def test_hidden_without_hubs(self):
        r = run_page(r"""
const out = [];
for (const h of [undefined, null, [], "office-laptop", {}]) {
  const d = snapOf(); if (h !== undefined) d.hubs = h; showSnap(d);
  out.push([box("sync").hidden, box("hubinfo").hidden, box("hubinfo").children.length]); }
showSnap(snapOf({ hubs: [hub("office-laptop"), hub("hub.example")] }));
const before = [box("sync").hidden, box("hubinfo").children.length];
showSnap(snapOf());
out.push([box("sync").hidden, box("hubinfo").hidden, box("hubinfo").children.length]);
return { out, before };
""")
        self.assertEqual(r["before"], [False, 2])
        for row in r["out"]:
            self.assertEqual(row, [True, True, 0])

    def test_lines_follow_each_render(self):
        r = run_page(r"""
showSnap(snapOf({ hubs: [hub("office-laptop", { error: "not reachable" }), hub("hub.example")] }));
showSnap(snapOf({ hubs: [hub("127.0.0.1", { last_ok: ago_iso(120) })] }));
return hubLines().map(l => l.text);
""")
        self.assertEqual(r, ["127.0.0.1: last contact 2 min ago"])

    def test_held_refresh_redraws_lines(self):
        r = run_page(r"""
showSnap(snapOf({ hubs: [hub("office-laptop", { error: "not reachable" })] }));
const B = snapOf({ hubs: [hub("office-laptop", { last_ok: ago_iso(120) }), hub("hub.example", { token: false })] });
holding = () => true;
route("/api/sessions", () => Promise.resolve(answer(200, B)));
await load(true);
return { lines: hubLines().map(l => l.text), fails: loadFails, held: pending === B };
""")
        self.assertEqual(r["fails"], 0)
        self.assertIs(r["held"], True)          # the held branch ran, not render()
        self.assertEqual(r["lines"], ["office-laptop: last contact 2 min ago", "hub.example: no token"])

    def test_a_hub_that_is_not_reachable_brings_a_hint_about_its_address(self):
        r = run_page(r"""
const hint = () => box("hubhint").hidden ? "" : box("hubhint").textContent;
const out = {};
showSnap(snapOf({ hubs: [hub("office-laptop", { error: "not reachable" }), hub("hub.example")] }));
out.down = hint();
for (const [k, h] of [["ok", hub("office-laptop", { last_ok: ago_iso(30) })],
  ["no token", hub("office-laptop", { token: false })],
  ["refused", hub("office-laptop", { error: "token refused (HTTP 401)" })]]) {
  showSnap(snapOf({ hubs: [h] })); out[k] = hint(); }
showSnap(snapOf({ hubs: [hub("office-laptop", { error: "not reachable" })] })); showSnap(snapOf());
out.none = hint();
return out;
""")
        self.assertIn("old address", r["down"])
        self.assertIn("new code", r["down"])
        self.assertNotIn("\n", r["down"])
        self.assertEqual([r[k] for k in ("ok", "no token", "refused", "none")], [""] * 4)

    def test_text_only(self):
        r = run_page(r"""
showSnap(snapOf({ hubs: [hub("<img src=x onerror=alert(1)>", { error: "<b>x</b>" })] }));
return { lines: hubLines(), htmls: htmls(box("hubinfo")) };
""")
        self.assertEqual(r["lines"][0]["text"], "<img src=x onerror=alert(1)>: <b>x</b>")
        self.assertEqual(r["htmls"], [])

    def test_title_holds_full_last_contact(self):
        r = run_page(r"""
const t = ago_iso(120);
showSnap(snapOf({ hubs: [hub("office-laptop", { last_ok: t })] }));
return { line: hubLines()[0], full: new Date(t).toLocaleString() };
""")
        title = r["line"]["title"]
        self.assertTrue(title.startswith(r["line"]["text"]), title)
        second = title.split("\n")[1]
        self.assertIn("Last contact", second)
        self.assertIn(r["full"], second)


# ---------------------------------------------------------------- Sync now (PUSH-05)
# A snapshot with status lines, a /api/sync route answering `ans` and a click; the click is awaited.
SYNC_SETUP = r"""
const S = snapOf({ hubs: [hub("office-laptop", { last_ok: ago_iso(120) }), hub("hub.example", { error: "not reachable" })] });
showSnap(S);
const STATUS = hubLines().map(l => l.text);
async function click(ans) { route("/api/sync", () => Promise.resolve(ans)); await box("sync").onclick(); }
function results(at) { return [{ host: "office-laptop", ok: true, status: 200, at },
  { host: "hub.example", ok: false, error: "not reachable", at }]; }
function btn() { return [box("sync").disabled, box("sync").textContent]; }
"""


@unittest.skipUnless(NODE, "node not installed")
class SyncButton(unittest.TestCase):
    """The Sync now click: one token-checked POST /api/sync, the per-hub result for 10 s, toasts (D-23)."""

    def sync(self, body):
        return run_page(SYNC_SETUP + body)

    def test_in_flight(self):
        r = self.sync(r"""
const dd = deferred(); route("/api/sync", () => dd.promise);
box("sync").onclick();
const c = posts("/api/sync");
return { btn: btn(), n: c.length, method: c[0] && c[0][1].method, tok: c[0] && c[0][1].headers["X-Tracker-Token"],
  token: TOKEN };
""")
        self.assertEqual(r["btn"], [True, "Syncing…"])
        self.assertEqual(r["n"], 1)
        self.assertEqual(r["method"], "POST")
        self.assertEqual(r["tok"], r["token"])

    def test_200_shows_results(self):
        r = self.sync(r"""
const at = ago_iso(5);
await click(answer(200, { ok: false, hubs: results(at) }));
const i = calls.findIndex(c => c[0] === "/api/sync"), j = calls.findIndex((c, n) => n > i && String(c[0]).startsWith("/api/sessions"));
return { lines: hubLines(), btn: btn(), after: j > i, tens: timers.filter(t => t.ms === 10000).length,
  full: new Date(at).toLocaleString() };
""")
        self.assertEqual([l["text"] for l in r["lines"]], ["office-laptop: sent just now", "hub.example: not reachable"])
        self.assertNotIn("err", r["lines"][0]["cls"].split())
        self.assertIn("err", r["lines"][1]["cls"].split())
        for l in r["lines"]:
            self.assertTrue(l["title"].startswith(l["text"]), l["title"])
            self.assertIn(r["full"], l["title"])
        self.assertEqual(r["btn"], [False, "Sync now"])
        self.assertIs(r["after"], True)
        self.assertEqual(r["tens"], 1)

    def test_result_held_for_10_s(self):
        r = self.sync(r"""
await click(answer(200, { ok: false, hubs: results(ago_iso(5)) }));
showSnap(snapOf({ hubs: [hub("office-laptop", { token: false })] }));
const afterRender = hubLines().map(l => l.text);
holding = () => true;
route("/api/sessions", () => Promise.resolve(answer(200, snapOf({ hubs: [hub("127.0.0.1")] }))));
await load(true);
const afterHeld = hubLines().map(l => l.text);
fire(10000);
return { afterRender, afterHeld, fails: loadFails, after: hubLines().map(l => l.text) };
""")
        sent = ["office-laptop: sent just now", "hub.example: not reachable"]
        self.assertEqual(r["afterRender"], sent)
        self.assertEqual(r["fails"], 0)
        self.assertEqual(r["afterHeld"], sent)
        self.assertEqual(r["after"], ["127.0.0.1: no contact yet"])

    def test_second_sync_restarts_the_hold(self):
        r = self.sync(r"""
await click(answer(200, { ok: true, hubs: results(ago_iso(5)) }));
const first = timers.filter(t => t.ms === 10000).map(t => t.id);
await click(answer(200, { ok: true, hubs: [{ host: "hub.example", ok: true, status: 200, at: ago_iso(1) }] }));
return { first, cleared, lines: hubLines().map(l => l.text) };
""")
        self.assertEqual(len(r["first"]), 1)
        self.assertIn(r["first"][0], r["cleared"])
        self.assertEqual(r["lines"], ["hub.example: sent just now"])

    def test_400_toasts_message(self):
        r = self.sync(r"""
await click(answer(400, { ok: false, message: "no hubs configured", hubs: [] }));
return { toast: toastText(), lines: hubLines().map(l => l.text), status: STATUS, btn: btn() };
""")
        self.assertEqual(r["toast"], "no hubs configured")
        self.assertEqual(r["lines"], r["status"])
        self.assertEqual(r["btn"], [False, "Sync now"])

    def test_403_toasts_reload(self):
        r = self.sync(r"""
await click(answer(403, { error: "forbidden" }));
return { toast: toastText(), btn: btn() };
""")
        self.assertEqual(r["toast"], "Not synced. Server was restarted: reload this page first")
        self.assertEqual(r["btn"], [False, "Sync now"])

    def test_other_answers_toast_status(self):
        r = self.sync(r"""
await click(answer(500));
const t500 = toastText();
await click(answer(200, { ok: true, hubs: [] }));
return { t500, t200: toastText(), lines: hubLines().map(l => l.text), status: STATUS };
""")
        self.assertEqual(r["t500"], "error 500")
        self.assertEqual(r["t200"], "error 200")
        self.assertEqual(r["lines"], r["status"])

    def test_network_failure(self):
        r = self.sync(r"""
route("/api/sync", () => Promise.reject(new TypeError("Failed to fetch")));
await box("sync").onclick();
const i = calls.findIndex(c => c[0] === "/api/sync");
return { toast: toastText(), btn: btn(), after: calls.slice(i + 1).some(c => String(c[0]).startsWith("/api/sessions")) };
""")
        self.assertEqual(r["toast"], "Page server not reachable")
        self.assertEqual(r["btn"], [False, "Sync now"])
        self.assertIs(r["after"], True)

    def test_no_sync_by_itself(self):
        r = self.sync(r"""
render(); render();
holding = () => true;
route("/api/sessions", () => Promise.resolve(answer(200, S)));
await load(true);
for (const t of timers.slice()) if (t.ms !== 30000) fire(t.ms);
return { n: posts("/api/sync").length, fails: loadFails };
""")
        self.assertEqual(r["fails"], 0)
        self.assertEqual(r["n"], 0)


# ---------------------------------------------------------------- footer markup and CSS (pure Python)
def foot2(page):
    side = page[page.index('<nav id="side"'):]
    return side[side.index('<div class="foot2">'):side.index("</nav>")]


def tag_of(html, tag, id_):
    m = re.search(r"<%s\b[^>]*\bid=\"%s\"[^>]*>" % (tag, id_), html)
    return m.group(0) if m else None


def has_attr(tag, name):
    """True when the opening tag carries a bare attribute `name` (quoted values do not count)."""
    bare = re.sub(r'"[^"]*"', '""', tag)
    return re.search(r"\s%s(?=[\s>/])" % re.escape(name), bare) is not None


class FooterMarkup(unittest.TestCase):
    """#hubinfo and #sync sit in the sidebar footer after #backup, hidden before the first load (contract G)."""

    def test_order_of_footer_ids(self):
        f = foot2(page_text())
        pos = [f.find('id="%s"' % i) for i in ("bkinfo", "backup", "hubinfo", "sync")]
        self.assertNotIn(-1, pos, pos)
        self.assertEqual(pos, sorted(pos))

    def test_hubinfo_tag(self):
        t = tag_of(foot2(page_text()), "div", "hubinfo")
        self.assertIsNotNone(t)
        self.assertRegex(t, r'\bclass="small"')
        self.assertTrue(has_attr(t, "hidden"), t)

    def test_sync_tag(self):
        f = foot2(page_text())
        t = tag_of(f, "button", "sync")
        self.assertIsNotNone(t)
        self.assertRegex(t, r'\bclass="btn"')
        self.assertTrue(has_attr(t, "hidden"), t)
        self.assertIn(t + "Sync now</button>", f)

    def test_hidden_button_rule_kept(self):
        self.assertIn("button.btn[hidden]{display:none!important}", page_text())


def style_of(page):
    return page[page.index("<style>") + 7:page.index("</style>")]


# Copied from tests/test_page_profiles.py (no shared helper module).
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


class FooterCss(unittest.TestCase):
    """A long hub line stays inside the 244 px sidebar and ends in an ellipsis (T-02-33); the hidden attribute keeps
    hiding #hubinfo (no display declaration on it)."""

    def setUp(self):
        self.rules = css_rules(style_of(page_text()))

    def norm(self, d):
        return {k: v.strip().lower() for k, v in d.items()}

    def test_hubline_ellipsis(self):
        d = self.norm(rule_for(self.rules, ".hubline"))
        self.assertEqual(d.get("overflow"), "hidden")
        self.assertEqual(d.get("text-overflow"), "ellipsis")
        self.assertEqual(d.get("white-space"), "nowrap")
        self.assertEqual(d.get("max-width"), "100%")

    def test_hubinfo_box(self):
        d = self.norm(rule_for(self.rules, "#hubinfo"))
        self.assertEqual(d.get("min-width"), "0")
        self.assertEqual(d.get("max-width"), "100%")
        self.assertRegex(d.get("font-size", ""), r"^\d+(\.\d+)?px$")

    def test_no_display_on_hubinfo(self):
        for sels, decls, _cond, _n in self.rules:
            for s in sels:
                if "#hubinfo" in s and "[hidden]" not in s:
                    self.assertNotIn("display", decls, s)

    def test_foot2_can_shrink(self):
        d = self.norm(rule_for(self.rules, "#side .foot2"))
        self.assertEqual(d.get("min-width"), "0")
        self.assertEqual(d.get("max-width"), "100%")
        self.assertEqual(d.get("margin-top"), "auto")


# ---------------------------------------------------------------- no hubs: no new DOM (D-28)
# Copied from tests/test_page_profiles.py (no shared helper module).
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


# The phase 1 golden fixture with a backup block and no `hubs` key; returns a dump of every #id the page touched.
GOLDEN_FIXTURE = r"""
const v2 = __V2__, M = "office laptop";
const add = x => v2 ? Object.assign({ machine: M, profile: "" }, x) : x;
const d = snapOf({ wsl: true, areas: [{ name: "demo", folders: ["C:\\demo"] }],
  backup: { set: true, ok_at: T0, url: "https://hub.example/backup", last: "" },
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
const o = {}; for (const k in __ids) o[k] = dump(__ids[k]); return o;
"""


@unittest.skipUnless(NODE, "node not installed")
class NoHubsGolden(unittest.TestCase):
    """Without `hubs` the page builds what the pre-v2 page builds: every id the old page touches dumps the same,
    every id only the new page touches (#hubinfo, #sync, phase 1's #machines and #profiles) has no children."""

    def golden(self, v2):
        base = merge_base()
        if not base:
            self.skipTest("no pre-v2 commit to compare with (git or commit 8a54348 missing, or HEAD is that commit)")
        old = old_page(base)
        if old is None:
            self.skipTest("the pre-v2 commit has no tracker_page.html")
        # v3.1: the server keeps pins and hides, so these two tooltips dropped "in this browser only"
        for title in ("Unpin every pinned row (pins are kept in this browser only)",
                      "Show every hidden row again (the list of hidden rows is kept in this browser only)"):
            old = old.replace(title, title.split(" (")[0])
        body = GOLDEN_FIXTURE.replace("__V2__", "true" if v2 else "false")
        new, was = run_page(body), run_page(body, old)
        new["#main"], removed = drop_zone_note(new["#main"])
        self.assertEqual(removed, 1, "the footer zone note is not in #main exactly once")
        new["#main"], removed = drop_row_mute(new["#main"])
        self.assertGreater(removed, 0, "the row mute control is not on every session row exactly once")
        self.assertEqual(removed, session_rows(new["#main"]), "the row mute control is not on every session row exactly once")
        # the machine's name in the top row, and "Waiting for me" dimmed at 0 as every option is
        self.assertEqual(new.pop("#heading")["kids"], ["office laptop"] if v2 else [])
        self.assertEqual([c["cls"] for c in new.pop("#aborts")["kids"]], ["chip zero"])   # the Aborted view
        chip = new["#waits"]["kids"][0]
        self.assertEqual(chip["cls"], "chip zero")
        chip["cls"] = "chip"
        # the Hidden tick lists only the hidden rows (#62), and its tooltip says so
        hid = new["#hids"]["kids"][0]
        self.assertEqual(hid["title"], "Show only the rows you hid (\U0001F648). Hide a row with the \U0001F648 after "
                                       "its name, or Hide in its details")
        hid["title"] = was["#hids"]["kids"][0]["title"]
        (new["#main"], removed), (was["#main"], old_removed) = drop_countdown(new["#main"]), drop_countdown(was["#main"])
        self.assertEqual((removed, old_removed), (1, 1), "the footer says once when it refreshes")
        (new["#main"], rows), (was["#main"], old_rows) = drop_details(new["#main"]), drop_details(was["#main"])
        self.assertEqual(rows, old_rows)
        self.assertGreater(rows, 0)
        self.assertIn("#bkinfo", was)
        self.assertIn("#main", was)
        for k, v in was.items():
            self.assertIn(k, new, k + " no longer touched")
            self.assertEqual(new[k], v, k + " differs from the pre-v2 page")
        for k in set(new) - set(was):
            self.assertEqual(new[k]["kids"], [], k + " has children on a page without hubs")
        self.assertIn("#hubinfo", new)
        self.assertIn("#sync", new)
        self.assertGreater(len(json.dumps(new["#main"])), 2000)   # the list really rendered

    def test_v1_snapshot_builds_no_new_dom(self):
        self.golden(False)

    def test_v2_single_profile_snapshot_builds_no_new_dom(self):
        self.golden(True)


# ---------------------------------------------------------------- malformed data and privacy (T-02-32, T-02-36)
@unittest.skipUnless(NODE, "node not installed")
class HubRobustness(unittest.TestCase):

    def test_malformed_status_entries(self):
        r = run_page(r"""
showSnap(snapOf({ groups: { running: [], parked: [], notparked: [item("e1")], done: [] },
  hubs: [null, 5, "x", {}, { host: 7, error: 3 }] }));
return { lines: hubLines().map(l => l.text), rows: [...box("main").walk()].filter(e => e.classList.contains("row")).length };
""")
        self.assertEqual(r["lines"], ["(unnamed hub): no contact yet", "(unnamed hub): 3"])
        self.assertEqual(r["rows"], 1)

    def test_malformed_sync_results(self):
        r = run_page(r"""
showSnap(snapOf({ hubs: [hub("office-laptop")] }));
route("/api/sync", () => Promise.resolve(answer(200, { ok: false, hubs: [null, {}, { host: "office-laptop" }] })));
await box("sync").onclick();
return hubLines().map(l => l.text);
""")
        self.assertEqual(r, ["(unnamed hub): error", "office-laptop: error"])

    def test_no_url_or_token_on_the_page(self):
        r = run_page(r"""
const LEAK = "tok-" + "test-1234", URL_ = "http://office-laptop:47321";
const e = hub("office-laptop", { url: URL_ }); e.token = LEAK;
showSnap(snapOf({ hubs: [e] }));
return { lines: hubLines(), leak: LEAK, url: URL_ };
""")
        self.assertEqual([l["text"] for l in r["lines"]], ["office-laptop: no contact yet"])
        for l in r["lines"]:
            for secret in (r["leak"], r["url"]):
                self.assertNotIn(secret, l["text"])
                self.assertNotIn(secret, l["title"])


# ---------------------------------------------------------------- the footer's backup and hub groups (D-10)
# The footer's two groups and the controls inside each, in screen order.
BACKUP_IDS = ("bkinfo", "backup")
HUB_IDS = ("alllink", "hubnote", "hubinfo", "hubhint", "sync", "check")
FOOTER_IDS = ("footbackup",) + BACKUP_IDS + ("foothub",) + HUB_IDS

# full(): a snapshot with everything the footer can show. load(): the page's own load() answered with `d`.
# hid(): each element's `hidden`, null for one the page never set.
GROUP_SETUP = "const IDS = " + json.dumps(FOOTER_IDS) + r""";
const BK = { set: true, ok_at: T0, url: "", last: "" };
const DOWN = () => [hub("office-laptop", { error: "not reachable" })];   // also shows the old-address hint
const full = () => snapOf({ backup: BK, hub: { on: true, restart: true }, hubs: DOWN() });
async function load1(d) { route("/api/sessions", () => Promise.resolve(answer(200, d))); await load(); return hid(); }
function hid() { const o = {}; for (const i of IDS) o[i] = box(i).hidden ?? null; return o; }
"""
BACKUP_GROUP = ("footbackup",) + BACKUP_IDS
HUB_GROUP = ("foothub",) + HUB_IDS


@unittest.skipUnless(NODE, "node not installed")
class FooterGroups(unittest.TestCase):
    """A group of the footer shows when something in it shows, and takes no space otherwise; neither group's data
    hides or shows the other."""

    def groups(self, body):
        return run_page(GROUP_SETUP + body)

    def assert_group(self, seen, ids, hidden):
        self.assertEqual({i: seen[i] for i in ids}, {i: hidden for i in ids})

    def test_all_seven_items_in_two_groups(self):
        r = self.groups(r"""
const seen = await load1(full());
return { seen, fails: loadFails };
""")
        self.assertEqual(r["fails"], 0)
        self.assertEqual(r["seen"], {i: False for i in FOOTER_IDS})

    def test_backup_only(self):
        r = self.groups(r"""
return await load1(snapOf({ backup: BK }));
""")
        self.assert_group(r, BACKUP_GROUP, False)
        self.assert_group(r, HUB_GROUP, True)

    def test_hub_only(self):
        r = self.groups(r"""
return await load1(snapOf({ hub: { on: true, restart: true }, hubs: DOWN() }));
""")
        self.assert_group(r, HUB_GROUP, False)
        self.assert_group(r, BACKUP_GROUP, True)

    def test_nothing(self):
        r = self.groups(r"""
return await load1(snapOf());
""")
        self.assertEqual(r, {i: True for i in FOOTER_IDS})

    def test_hub_machine_without_hubs(self):
        r = self.groups(r"""
const out = [];
for (const h of [{ on: true }, { restart: true }]) out.push(await load1(snapOf({ hub: h })));
return out;
""")
        for seen, shown in zip(r, ("alllink", "hubnote")):
            self.assertEqual((seen["foothub"], seen[shown], seen["hubinfo"], seen["footbackup"]),
                             (False, False, True, True))

    def test_each_group_follows_its_own_data(self):
        r = self.groups(r"""
const noBackup = full(); noBackup.backup = {};
const noHub = snapOf({ backup: BK });
const out = [];
for (const d of [full(), noBackup, full(), noHub, full()]) {
  const s = await load1(d); out.push([s.footbackup, s.foothub]); }
return out;
""")
        self.assertEqual(r, [[False, False], [True, False], [False, False], [False, True], [False, False]])


class FooterTree(html.parser.HTMLParser):
    """For each element of the footer with an id: the ids (or "foot2") of the elements around it, outermost first."""
    VOID = ("br", "img", "input", "hr", "meta", "link")

    def __init__(self):
        super().__init__()
        self.stack, self.around, self.order, self.tags = [], {}, [], {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        name = a.get("id") or (a.get("class") if a.get("class") == "foot2" else None)
        if a.get("id"):
            self.around[name] = [x for x in self.stack if x]
            self.order.append(name)
            self.tags[name] = a
        if tag not in self.VOID:
            self.stack.append(name)

    def handle_endtag(self, tag):
        if tag not in self.VOID and self.stack:
            self.stack.pop()


class FooterGroupMarkup(unittest.TestCase):
    """The backup group above the hub group, both direct children of the footer and hidden before the first load."""

    def setUp(self):
        self.page = page_text()
        self.tree = FooterTree()
        self.tree.feed(foot2(self.page))

    def test_controls_sit_in_their_group(self):
        want = {i: ["foot2", "footbackup"] for i in BACKUP_IDS}
        want.update({i: ["foot2", "foothub"] for i in HUB_IDS})
        want.update({g: ["foot2"] for g in ("footbackup", "foothub")})
        want["ver"] = []   # the running version: after the footer, a child of the sidebar
        self.assertEqual(self.tree.around, want)

    def test_screen_order(self):
        self.assertEqual(self.tree.order, list(FOOTER_IDS) + ["ver"])

    def test_groups_start_hidden(self):
        for g in ("footbackup", "foothub"):
            with self.subTest(group=g):
                self.assertIn("hidden", self.tree.tags.get(g, {}))

    def test_hidden_wins_over_the_group_display(self):
        rules = css_rules(style_of(self.page))
        for g in ("#footbackup", "#foothub"):
            with self.subTest(group=g):
                if "display" in rule_for(rules, g):
                    self.assertEqual(rule_for(rules, g + "[hidden]").get("display"), "none")


class StaticGuards(unittest.TestCase):

    def test_two_script_blocks(self):
        self.assertEqual(len(re.findall(r"<script>(.*?)</script>", page_text(), re.S)), 2)


if __name__ == "__main__":
    unittest.main()
