"""Check connection, the All machines link and the hub restart note on the sessions page (v2 phase 3, plan 03-04:
HUB-04, HUB-08, HUB-10).

Three kinds of checks:
- node tests run the page's main <script> in a `vm` context with a small fake DOM, per-URL fetch routes and
  recorded timers (skipped without node);
- NoHubGolden compares the DOM the page builds with the DOM the pre-v2 page builds for a snapshot without `hub`
  and `hubs` (the page builds no new element, D-36);
- CheckMarkup, CheckLineCss, HubMarkup, HubCss and StaticGuards read the page in pure Python (they run without node,
  also on WSL).

The file reads only tracker_page.html (and the pre-v2 copy through git) and writes only into a
TemporaryDirectory, so it never touches ~/.claude or ~/.claude-work and needs no TRACKER_HOME (it does not import
tracker, D-34). Hosts in fixtures are made up: office-laptop, 127.0.0.1, hub.example.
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
# Copied from tests/test_page_hubs.py: fetch answers from per-URL `routes`, setTimeout and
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
// one /api/check result item (plan 03-02's shape)
function check(host, ok, line, last_ok) { return { host, ok, line, last_ok: last_ok || null, at: ago_iso(1) }; }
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


# ---------------------------------------------------------------- Check connection (HUB-10)
# A snapshot with status lines, a /api/check route answering `ans` and a click; the click is awaited.
CHECK_SETUP = r"""
const S = snapOf({ hubs: [hub("office-laptop", { last_ok: ago_iso(120) }), hub("hub.example", { error: "not reachable" })] });
showSnap(S);
const STATUS = hubLines().map(l => l.text);
async function click(ans) { route("/api/check", () => Promise.resolve(ans)); await box("check").onclick(); }
function btns() { return [box("check").disabled, box("check").textContent, box("sync").disabled]; }
function texts() { return hubLines().map(l => l.text); }
function tens() { return timers.filter(t => t.ms === 10000).map(t => t.id); }
const GOOD = () => answer(200, { ok: true, hubs: [check("office-laptop", true, "reachable, token ok", ago_iso(120))] });
"""
IDLE = [False, "Check connection", False]      # btns() when no request runs
GOOD_LINE = "office-laptop: reachable, token ok, last contact 2 min ago"
STATUS_LINES = ["office-laptop: last contact 2 min ago", "hub.example: not reachable"]


@unittest.skipUnless(NODE, "node not installed")
class CheckTracer(unittest.TestCase):
    """The Check connection button from the snapshot's `hubs` to the POST and its 10 s result lines (D-29, D-41)."""

    def check(self, body):
        return run_page(CHECK_SETUP + body)

    def test_shown_with_hubs(self):
        r = run_page(r"""
const st = () => [box("check").hidden, box("sync").hidden, box("check").children.length];
const out = [], two = () => snapOf({ hubs: [hub("office-laptop"), hub("hub.example")] });
showSnap(two()); const shown = st();
for (const h of [undefined, null, [], "office-laptop", {}]) {
  showSnap(two());
  const d = snapOf(); if (h !== undefined) d.hubs = h; showSnap(d); out.push(st()); }
return { shown, out };
""")
        self.assertEqual(r["shown"], [False, False, 0])
        self.assertEqual(r["out"], [[True, True, 0]] * 5)

    def test_in_flight(self):
        r = self.check(r"""
const dd = deferred(); route("/api/check", () => dd.promise);
box("check").onclick();
const c = posts("/api/check");
return { btns: btns(), n: c.length, method: c[0][1].method, sent: c[0][1].headers["X-Tracker-Token"], page: TOKEN,
  body: "body" in c[0][1] };
""")
        self.assertEqual(r["btns"], [True, "Checking…", True])
        self.assertEqual(r["n"], 1)
        self.assertEqual(r["method"], "POST")
        self.assertTrue(r["page"])
        self.assertEqual(r["sent"], r["page"])
        self.assertIs(r["body"], False)

    def test_200_shows_lines(self):
        r = self.check(r"""
const a = ago_iso(120), b = ago_iso(3 * 3600);
await click(answer(200, { ok: false, hubs: [check("office-laptop", true, "reachable, token ok", a),
  check("hub.example", false, "token refused (HTTP 401)", null), check("127.0.0.1", false, "not reachable", b)] }));
return { lines: hubLines(), tens: tens().length, full: [a, null, b].map(t => t && new Date(t).toLocaleString()) };
""")
        self.assertEqual([l["text"] for l in r["lines"]],
                         [GOOD_LINE, "hub.example: token refused (HTTP 401)",
                          "127.0.0.1: not reachable, last contact 3 h ago"])
        self.assertEqual(["err" in l["cls"].split() for l in r["lines"]], [False, True, True])
        for l, full in zip(r["lines"], r["full"]):
            self.assertIn("hubline", l["cls"].split())
            self.assertTrue(l["title"].startswith(l["text"]), l["title"])
            if full:
                self.assertIn("Last contact: " + full, l["title"].split("\n"))
            else:
                self.assertNotIn("Last contact", l["title"])
            self.assertIn("\nChecked: ", l["title"])
        self.assertEqual(r["tens"], 1)

    def test_after_the_click(self):
        r = self.check(r"""
await click(GOOD());
const i = calls.findIndex(c => c[0] === "/api/check");
return { btns: btns(), n: posts("/api/check").length,
  after: i >= 0 && calls.slice(i + 1).some(c => String(c[0]).startsWith("/api/sessions")) };
""")
        self.assertEqual(r["btns"], IDLE)
        self.assertEqual(r["n"], 1)
        self.assertIs(r["after"], True)

    def test_back_to_status_after_10_s(self):
        r = self.check(r"""
await click(GOOD());
const during = texts();
fire(10000);
return { during, after: texts() };
""")
        self.assertEqual(r["during"], [GOOD_LINE])
        self.assertEqual(r["after"], STATUS_LINES)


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


class CheckMarkup(unittest.TestCase):
    """#check sits directly after Sync now, hidden before the first load (contract D)."""

    def test_order_of_footer_ids(self):
        f = foot2(page_text())
        pos = [f.find('id="%s"' % i) for i in ("bkinfo", "backup", "hubinfo", "sync", "check")]
        self.assertNotIn(-1, pos, pos)
        self.assertEqual(pos, sorted(pos))

    def test_check_tag(self):
        f = foot2(page_text())
        t = tag_of(f, "button", "check")
        self.assertIsNotNone(t)
        self.assertRegex(t, r'\bclass="btn"')
        self.assertTrue(has_attr(t, "hidden"), t)
        self.assertIn(t + "Check connection</button>", f)

    def test_directly_after_sync(self):
        f = foot2(page_text())
        t = tag_of(f, "button", "check")
        self.assertIsNotNone(t)
        between = f[f.index("Sync now</button>") + len("Sync now</button>"):f.index(t)]
        self.assertEqual(between.strip(), "")


# ---------------------------------------------------------------- answers, the 10 s hold, one busy state (HUB-10)
# A /api/sync click beside the Check one, for the tests where the two meet.
SYNC_CLICK = r"""
async function syncClick() { route("/api/sync", () => Promise.resolve(answer(200, { ok: false, hubs: [
  { host: "office-laptop", ok: true, status: 200, at: ago_iso(1) },
  { host: "hub.example", ok: false, error: "not reachable", at: ago_iso(1) }] }))); await box("sync").onclick(); }
"""
SENT_LINES = ["office-laptop: sent just now", "hub.example: not reachable"]


@unittest.skipUnless(NODE, "node not installed")
class CheckAnswers(unittest.TestCase):
    """Every answer of /api/check, the hold shared with Sync now, and both buttons disabled while either runs."""

    def check(self, body):
        return run_page(CHECK_SETUP + SYNC_CLICK + body)

    def test_result_held_for_10_s(self):
        r = self.check(r"""
await click(GOOD());
showSnap(snapOf({ hubs: [hub("office-laptop", { token: false })] }));
const afterRender = texts();
holding = () => true;
const B = snapOf({ hubs: [hub("127.0.0.1")] });
route("/api/sessions", () => Promise.resolve(answer(200, B)));
await load(true);
const afterHeld = texts(), held = pending === B;
fire(10000);
return { afterRender, afterHeld, held, fails: loadFails, after: texts() };
""")
        self.assertEqual(r["fails"], 0)
        self.assertIs(r["held"], True)
        self.assertEqual(r["afterRender"], [GOOD_LINE])
        self.assertEqual(r["afterHeld"], [GOOD_LINE])
        self.assertEqual(r["after"], ["127.0.0.1: no contact yet"])

    def test_second_check_restarts_the_hold(self):
        r = self.check(r"""
await click(GOOD());
const first = tens();
await click(answer(200, { ok: false, hubs: [check("hub.example", false, "not reachable")] }));
return { first, cleared, lines: texts() };
""")
        self.assertEqual(len(r["first"]), 1)
        self.assertIn(r["first"][0], r["cleared"])
        self.assertEqual(r["lines"], ["hub.example: not reachable"])

    def test_sync_after_check_wins(self):
        r = self.check(r"""
await click(GOOD());
const first = tens();
await syncClick();
const lines = texts();
fire(10000);
return { first, cleared, lines, after: texts() };
""")
        self.assertEqual(r["lines"], SENT_LINES)
        self.assertEqual(len(r["first"]), 1)
        self.assertIn(r["first"][0], r["cleared"])
        self.assertEqual(r["after"], STATUS_LINES)

    def test_check_after_sync_wins(self):
        r = self.check(r"""
await syncClick();
const first = tens(), sent = texts();
await click(GOOD());
const lines = texts();
fire(10000);
return { first, cleared, sent, lines, after: texts() };
""")
        self.assertEqual(r["sent"], SENT_LINES)
        self.assertEqual(r["lines"], [GOOD_LINE])
        self.assertEqual(len(r["first"]), 1)
        self.assertIn(r["first"][0], r["cleared"])
        self.assertEqual(r["after"], STATUS_LINES)

    def test_sync_in_flight_disables_both(self):
        r = self.check(r"""
const dd = deferred(); route("/api/sync", () => dd.promise);
const p = box("sync").onclick();
const during = [box("check").disabled, box("sync").disabled];
await box("check").onclick();
const n = posts("/api/check").length;
dd.resolve(answer(200, { ok: true, hubs: [{ host: "office-laptop", ok: true, status: 200, at: ago_iso(1) }] }));
await p;
return { during, n, after: [box("check").disabled, box("sync").disabled] };
""")
        self.assertEqual(r["during"], [True, True])
        self.assertEqual(r["n"], 0)
        self.assertEqual(r["after"], [False, False])

    def test_check_in_flight_sends_no_second(self):
        r = self.check(r"""
const dd = deferred(); route("/api/check", () => dd.promise);
const p = box("check").onclick();
await box("check").onclick();
const during = btns(), n = posts("/api/check").length;
dd.resolve(GOOD()); await p;
return { during, n, after: btns() };
""")
        self.assertEqual(r["n"], 1)
        self.assertEqual(r["during"], [True, "Checking…", True])
        self.assertEqual(r["after"], IDLE)

    def test_moved_rows_guard(self):
        # Check lines change the footer's height, so swapping them in or out feeds the click guard.
        r = self.check(r"""
let n = 0; const now = Date.now(), out = {};
onScreen = () => "pos" + n++;
over = () => false;
movedAt = 0; await click(GOOD()); out.shown = [movedAt === now, needMove];
movedAt = 0; fire(10000); out.ended = [movedAt === now, needMove];
await click(GOOD());
movedAt = 0; await syncClick(); out.sync = [movedAt === now, needMove];
over = () => true;
movedAt = 0; await click(GOOD()); out.overShown = [movedAt === now, needMove];
movedAt = 0; needMove = false; fire(10000); out.overEnded = [movedAt === now, needMove];
onScreen = () => "same";
movedAt = 0; needMove = false; await click(GOOD()); out.sameShown = [movedAt, needMove];
fire(10000); out.sameEnded = [movedAt, needMove];
return out;
""")
        self.assertEqual(r, {"shown": [True, False], "ended": [True, False], "sync": [True, False],
                             "overShown": [True, True], "overEnded": [True, True],
                             "sameShown": [0, False], "sameEnded": [0, False]})

    def test_moved_rows_guard_when_a_sync_result_ends_or_a_held_refresh_changes_the_lines(self):
        r = self.check(r"""
let n = 0; const now = Date.now(), out = {};
onScreen = () => "pos" + n++;
over = () => true;
await syncClick(); movedAt = 0; needMove = false; fire(10000); out.syncEnded = [movedAt === now, needMove];
route("/api/sessions", () => Promise.resolve(answer(200, S)));
holding = () => true; movedAt = 0; needMove = false; await load(true); out.held = [movedAt === now, needMove];
return out;
""")
        self.assertEqual(r, {"syncEnded": [True, True], "held": [True, True]})

    def test_400_toasts_message(self):
        r = self.check(r"""
await click(answer(400, { ok: false, message: "no hubs configured", hubs: [] }));
return { toast: toastText(), lines: texts(), btns: btns() };
""")
        self.assertEqual(r["toast"], "no hubs configured")
        self.assertEqual(r["lines"], STATUS_LINES)
        self.assertEqual(r["btns"], IDLE)

    def test_403_toasts_reload(self):
        r = self.check(r"""
await click(answer(403, { error: "forbidden" }));
return { toast: toastText(), lines: texts(), btns: btns() };
""")
        self.assertEqual(r["toast"], "Not checked. Server was restarted: reload this page first")
        self.assertEqual(r["lines"], STATUS_LINES)
        self.assertEqual(r["btns"], IDLE)

    def test_other_answers_toast_status(self):
        r = self.check(r"""
const out = [];
for (const a of [answer(500), answer(200, { ok: true, hubs: [] }), answer(200, { ok: true, hubs: "x" })]) {
  box("toast").textContent = ""; await click(a); out.push([toastText(), texts(), btns()]); }
return out;
""")
        self.assertEqual(r, [["error 500", STATUS_LINES, IDLE], ["error 200", STATUS_LINES, IDLE],
                             ["error 200", STATUS_LINES, IDLE]])

    def test_network_failure(self):
        r = self.check(r"""
route("/api/check", () => Promise.reject(new TypeError("Failed to fetch")));
await box("check").onclick();
const i = calls.findIndex(c => c[0] === "/api/check");
return { toast: toastText(), lines: texts(), btns: btns(),
  after: i >= 0 && calls.slice(i + 1).some(c => String(c[0]).startsWith("/api/sessions")) };
""")
        self.assertEqual(r["toast"], "Page server not reachable")
        self.assertEqual(r["lines"], STATUS_LINES)
        self.assertEqual(r["btns"], IDLE)
        self.assertIs(r["after"], True)

    def test_no_check_by_itself(self):
        r = self.check(r"""
render(); render();
holding = () => true;
route("/api/sessions", () => Promise.resolve(answer(200, S)));
await load(true);
for (const t of timers.slice()) if (t.ms !== 30000) fire(t.ms);
return { n: posts("/api/check").length, fails: loadFails };
""")
        self.assertEqual(r["fails"], 0)
        self.assertEqual(r["n"], 0)

    def test_lines_verbatim(self):
        lines = ["reachable, token ok", "token refused (HTTP 401)", "token refused (HTTP 403)", "not reachable",
                 "HTTP 500", "no token", "no answer within 12 s", "busy: another send to this hub is still running"]
        r = self.check("const L = " + json.dumps(lines) + r""";
await click(answer(200, { ok: false, hubs: L.map((l, i) => check("hub.example", i === 0, l)) }));
return texts();
""")
        self.assertEqual(r, ["hub.example: " + l for l in lines])

    def test_same_host_twice_in_answer_order(self):
        r = self.check(r"""
await click(answer(200, { ok: false, hubs: [check("office-laptop", false, "not reachable"),
  check("office-laptop", true, "reachable, token ok")] }));
return texts();
""")
        self.assertEqual(r, ["office-laptop: not reachable", "office-laptop: reachable, token ok"])


# ---------------------------------------------------------------- malformed results and privacy
# The classes checkLine gives an ok and a not-ok line. test_rendered_classes ties them to the page, so the CSS test
# below needs no node.
CHECK_CLASSES = ("hubline chk", "hubline chk err")


@unittest.skipUnless(NODE, "node not installed")
class CheckRobustness(unittest.TestCase):

    def check(self, body):
        return run_page(CHECK_SETUP + body)

    def test_malformed_results(self):
        r = self.check(r"""
showSnap(snapOf({ groups: { running: [], parked: [], notparked: [item("e1")], done: [] }, hubs: [hub("office-laptop")] }));
await click(answer(200, { ok: false, hubs: [null, 5, {}, { host: "office-laptop" }, { host: 7, line: 3, last_ok: 12 }] }));
render();
return { lines: hubLines(), toast: toastText(),
  rows: [...box("main").walk()].filter(e => e.classList.contains("row")).length };
""")
        self.assertEqual([l["text"] for l in r["lines"]],
                         ["(unnamed hub): error", "office-laptop: error", "(unnamed hub): error"])
        for l in r["lines"]:
            self.assertIn("err", l["cls"].split())
        self.assertEqual(r["toast"], "")
        self.assertEqual(r["rows"], 1)

    def test_text_only(self):
        r = self.check(r"""
await click(answer(200, { ok: false, hubs: [check("<img src=x onerror=alert(1)>", false, "<b>x</b>")] }));
return { lines: texts(), htmls: htmls(box("hubinfo")) };
""")
        self.assertEqual(r["lines"], ["<img src=x onerror=alert(1)>: <b>x</b>"])
        self.assertEqual(r["htmls"], [])

    def test_no_url_or_token_on_a_line(self):
        r = self.check(r"""
const LEAK = "tok-" + "test-1234", URL_ = "http://office-laptop:47321";
const e = check("office-laptop", true, "reachable, token ok", ago_iso(120)); e.url = URL_; e.token = LEAK;
await click(answer(200, { ok: true, hubs: [e] }));
return { lines: hubLines(), leak: LEAK, url: URL_ };
""")
        self.assertEqual([l["text"] for l in r["lines"]], [GOOD_LINE])
        for secret in (r["leak"], r["url"]):
            self.assertNotIn(secret, r["lines"][0]["text"])
            self.assertNotIn(secret, r["lines"][0]["title"])

    def test_rendered_classes(self):
        r = self.check(r"""
await click(answer(200, { ok: false, hubs: [check("office-laptop", true, "reachable, token ok"),
  check("hub.example", false, "not reachable")] }));
return hubLines().map(l => l.cls);
""")
        self.assertEqual([set(c.split()) for c in r], [set(c.split()) for c in CHECK_CLASSES])


# Copied from tests/test_page_hubs.py and tests/test_page_profiles.py (no shared helper module).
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


def rule_for(rules, selector):
    """Merged declarations of the plain (non-media) rules whose selector list holds `selector`."""
    d = {}
    for r in rules:
        if r[2] is None and selector in r[0]:
            d.update(r[1])
    return d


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


class CheckLineCss(unittest.TestCase):
    """A Check line wraps in the 244 px sidebar, so its last contact stays visible (D-29); status and Sync lines keep
    one line with an ellipsis. Pure Python, so it also runs where node is missing."""

    def test_check_lines_wrap_status_lines_do_not(self):
        rules = css_rules(style_of(page_text()))
        for w in (500, 1235, 1236, 1700):
            for c in CHECK_CLASSES:
                with self.subTest(width=w, classes=c):
                    self.assertEqual(cascade(rules, c.split(), "white-space", w), "normal")
                    self.assertEqual(cascade(rules, c.split(), "overflow-wrap", w), "anywhere")
            for c in ("hubline", "hubline err"):
                with self.subTest(width=w, classes=c):
                    self.assertEqual(cascade(rules, c.split(), "white-space", w), "nowrap")


# ---------------------------------------------------------------- All machines link and restart note (HUB-08, HUB-04)
NOTE = "Hub mode changes after Settings > Server > Restart server"
LINK_SETUP = r"""
const withHub = (h, extra) => { const d = snapOf(extra); if (h !== undefined) d.hub = h; return d; };
// [link hidden, note hidden, note text, note children, link children]
function ln() { return [box("alllink").hidden, box("hubnote").hidden, box("hubnote").textContent,
  box("hubnote").children.length, box("alllink").children.length]; }
"""
NOTHING = [True, True, "", 0, 0]


@unittest.skipUnless(NODE, "node not installed")
class HubLinkAndNote(unittest.TestCase):
    """#alllink follows `hub.on`, #hubnote follows `hub.restart`, both strictly `true` (D-26, D-12)."""

    def link(self, body):
        return run_page(LINK_SETUP + body)

    def test_shown_by_hub_flags(self):
        r = self.link(r"""
return [{ on: true, restart: false }, { on: false, restart: true }, { on: true, restart: true }]
  .map(h => { showSnap(withHub(h)); return ln(); });
""")
        self.assertEqual(r, [[False, True, "", 0, 0], [True, False, NOTE, 1, 0], [False, False, NOTE, 1, 0]])

    def test_hidden_for_anything_else(self):
        r = self.link(r"""
const out = [];
for (const h of [undefined, null, [], "on", { on: "true", restart: "true" }, { on: 1, restart: 1 }, {}]) {
  showSnap(withHub({ on: true, restart: true })); const before = ln()[0];
  showSnap(withHub(h)); out.push([before, ln()]); }
return out;
""")
        self.assertEqual(r, [[False, NOTHING]] * 7)

    def test_independent_of_hubs(self):
        r = self.link(r"""
const b = () => [box("check").hidden, box("sync").hidden];
showSnap(withHub({ on: true, restart: false })); const only = [ln(), b()];
showSnap(withHub(undefined, { hubs: [hub("office-laptop")] }));
return { only, hubs: [ln(), b()] };
""")
        self.assertEqual(r["only"], [[False, True, "", 0, 0], [True, True]])
        self.assertEqual(r["hubs"], [NOTHING, [False, False]])

    def test_held_refresh_redraws_both(self):
        r = self.link(r"""
showSnap(withHub(undefined)); const before = ln();
const B = withHub({ on: true, restart: true });
holding = () => true;
route("/api/sessions", () => Promise.resolve(answer(200, B)));
await load(true); const on = ln(), held = pending === B;
route("/api/sessions", () => Promise.resolve(answer(200, withHub(undefined))));
await load(true);
return { before, on, held, off: ln(), fails: loadFails };
""")
        self.assertEqual(r["fails"], 0)
        self.assertIs(r["held"], True)
        self.assertEqual(r["before"], NOTHING)
        self.assertEqual(r["on"], [False, False, NOTE, 1, 0])
        self.assertEqual(r["off"], NOTHING)

    def test_text_only(self):
        r = self.link(r"""
showSnap(withHub({ on: true, restart: true, text: "<b>x</b>" }));
return { htmls: [...htmls(box("hubnote")), ...htmls(box("alllink"))], href: "href" in box("alllink"), ln: ln() };
""")
        self.assertEqual(r["htmls"], [])
        self.assertIs(r["href"], False)          # the script never writes the link's href
        self.assertEqual(r["ln"], [False, False, NOTE, 1, 0])


# ---------------------------------------------------------------- no hub data: no new DOM (D-36)
# Copied from tests/test_page_hubs.py (no shared helper module).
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


# The phase 1 golden fixture with a backup block and no `hub` or `hubs` key; returns a dump of every #id the page touched.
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
class NoHubGolden(unittest.TestCase):
    """Without `hub` and `hubs` the page builds what the pre-v2 page builds: every id the old page touches dumps
    the same, every id only the current page touches has no children. The golden tests name no id as new."""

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
            self.assertEqual(new[k]["kids"], [], k + " has children on a page without hub data")
        self.assertGreater(len(json.dumps(new["#main"])), 2000)   # the list really rendered

    def test_v1_snapshot_builds_no_new_dom(self):
        self.golden(False)

    def test_v2_single_profile_snapshot_builds_no_new_dom(self):
        self.golden(True)

    def test_hub_elements_stay_hidden_and_empty(self):
        # needs no git, so it also runs on main itself
        for v2 in ("false", "true"):
            o = run_page(GOLDEN_FIXTURE.replace("__V2__", v2))
            for k in ("#check", "#alllink", "#hubnote", "#sync", "#hubinfo"):
                with self.subTest(v2=v2, id=k):
                    self.assertIn(k, sorted(o))
                    self.assertIs(o[k].get("hidden"), True)
                    self.assertEqual(o[k]["kids"], [])
                    self.assertNotIn("html", o[k])


class HubMarkup(unittest.TestCase):
    """The link and the note sit in the footer, hidden and (the note) empty before the first load (contract D)."""

    def test_link_tag(self):
        f = foot2(page_text())
        t = tag_of(f, "a", "alllink")
        self.assertIsNotNone(t)
        self.assertEqual(re.findall(r'\bhref="([^"]*)"', t), ["/all"])     # no page token, viewer key or query
        self.assertTrue(has_attr(t, "hidden"), t)
        self.assertIn(t + "All machines</a>", f)

    def test_note_tag(self):
        f = foot2(page_text())
        t = tag_of(f, "div", "hubnote")
        self.assertIsNotNone(t)
        self.assertRegex(t, r'\bclass="small"')
        self.assertTrue(has_attr(t, "hidden"), t)
        self.assertIn(t + "</div>", f)


class HubCss(unittest.TestCase):
    """The hidden attribute keeps hiding the three elements, and a shown note or link stays inside the sidebar."""

    def setUp(self):
        self.rules = css_rules(style_of(page_text()))

    def test_no_display(self):
        for sels, decls, _cond, _n in self.rules:
            for s in sels:
                if re.search(r"#(check|alllink|hubnote)\b", s) and "[hidden]" not in s:
                    self.assertNotIn("display", decls, s)

    def test_note_wraps(self):
        d = rule_for(self.rules, "#hubnote")
        self.assertEqual(d.get("min-width"), "0")
        self.assertEqual(d.get("max-width"), "100%")
        self.assertEqual(d.get("overflow-wrap"), "anywhere")
        self.assertNotEqual(d.get("white-space"), "nowrap")

    def test_link_width(self):
        self.assertEqual(rule_for(self.rules, "#alllink").get("max-width"), "100%")

    def test_hidden_button_rule_kept(self):
        self.assertIn("button.btn[hidden]{display:none!important}", page_text())


# ---------------------------------------------------------------- where the footer sits, by window size (D-11)
# A height-aware reading of the style block for one selector: css_rules() above skips height queries.
MEDIA_FEATURE = re.compile(r"\(\s*(min|max)-(width|height)\s*:\s*(\d+)px\s*\)")


def media_applies(head, w, h):
    """True for an `@media` head made only of min/max width and height features joined by "and" that all hold in a
    w x h window; False for every other @ block."""
    if not head.startswith("@media "):
        return False
    for part in head[len("@media "):].split(" and "):
        m = MEDIA_FEATURE.fullmatch(part.strip())
        if not m:
            return False
        size, n = w if m.group(2) == "width" else h, int(m.group(3))
        if (size < n) if m.group(1) == "min" else (size > n):
            return False
    return True


def computed(css, selector, w, h):
    """The declarations of `selector` in a w x h window: every rule whose selector list holds it, in source order."""
    out = {}

    def walk(text):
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
                if media_applies(head, w, h):
                    walk(inner)
            elif selector in [s.strip() for s in head.split(",")]:
                for part in inner.split(";"):
                    if ":" in part:
                        prop, value = part.split(":", 1)
                        out[prop.strip().lower()] = value.strip().lower()
            i = k
    walk(re.sub(r"/\*.*?\*/", "", css, flags=re.S))
    return out


STICKY_SIZES = ((1680, 983), (1680, 800), (1236, 800))
STATIC_SIZES = ((1680, 799), (1280, 600), (1236, 500), (1236, 799), (1235, 800), (1235, 500), (990, 600), (500, 500))


class FooterSizes(unittest.TestCase):
    """The footer sticks to the bottom of the sidebar only in a window that is wide and tall enough, so it never
    covers filters in a short one; above the list it takes a row of its own. Pure Python."""

    def foot(self, w, h):
        return computed(style_of(page_text()), "#side .foot2", w, h)

    def test_sticky_only_when_wide_and_tall(self):
        got = {"%dx%d" % s: self.foot(*s).get("position", "static") for s in STICKY_SIZES + STATIC_SIZES}
        want = {"%dx%d" % s: "sticky" for s in STICKY_SIZES}
        want.update({"%dx%d" % s: "static" for s in STATIC_SIZES})
        self.assertEqual(got, want)

    def test_the_version_covers_nothing_in_a_short_window(self):
        def ver(w, h):
            return computed(style_of(page_text()), "#ver", w, h)
        for w, h in STATIC_SIZES:
            self.assertNotEqual(ver(w, h).get("position"), "sticky", (w, h))
        for w, h in STICKY_SIZES:
            self.assertEqual(ver(w, h).get("position"), "sticky", (w, h))
        self.assertEqual(ver(1280, 600).get("order"), "-1")   # under the title, above the filters

    def test_own_row_when_above_the_list(self):
        def own_row(w, h):
            d = self.foot(w, h)
            return "100%" in (d.get("flex-basis"), d.get("width"))
        got = {(w, h): own_row(w, h) for w in (500, 990, 1235, 1236, 1680) for h in (500, 983)}
        self.assertEqual(got, {(w, h): w <= 1235 for w, h in got})

    def test_model_reads_height_queries(self):
        css = """#x{position:sticky;top:0}
@media (max-height:799px){#x{position:static}}
@media (min-height:900px){#x{top:1px}}
@media (min-width:600px) and (max-height:500px){a,#x{top:2px}}
@media (prefers-reduced-motion:reduce){#x{position:fixed}}
@keyframes k{to{top:9px}}"""
        got = [computed(css, "#x", w, h) for w, h in ((700, 799), (700, 800), (700, 900), (700, 500), (599, 500))]
        self.assertEqual([(d["position"], d["top"]) for d in got],
                         [("static", "0"), ("sticky", "0"), ("sticky", "1px"), ("static", "2px"), ("static", "0")])


# grp(): the hidden flags of the two footer groups. full(): a backup set and three made-up hubs.
GROUPS_SETUP = r"""
const BK = { set: true, ok_at: T0, url: "", last: "" };
const HOSTS = ["office-laptop", "home-desktop", "hub.example"];
const full = (backup, extra) => snapOf(Object.assign({ backup, hub: { on: true }, hubs: HOSTS.map(h => hub(h)) }, extra || {}));
const grp = () => [box("footbackup").hidden, box("foothub").hidden];
"""


@unittest.skipUnless(NODE, "node not installed")
class FooterGroupUpdates(unittest.TestCase):
    """Every way the footer is redrawn shows each group from its own data."""

    def test_held_refresh(self):
        r = run_page(GROUPS_SETUP + r"""
showSnap(full(BK)); const out = [{ g: grp() }];
holding = () => true;
for (const d of [full({}), snapOf({ backup: BK }), full(BK)]) {
  route("/api/sessions", () => Promise.resolve(answer(200, d)));
  await load(true); out.push({ g: grp(), held: pending === d }); }
return { out, fails: loadFails };
""")
        self.assertEqual(r["fails"], 0)
        self.assertEqual([o["g"] for o in r["out"]], [[False, False], [True, False], [False, True], [False, False]])
        self.assertEqual([o["held"] for o in r["out"][1:]], [True, True, True])

    def test_check_and_sync_results(self):
        r = run_page(GROUPS_SETUP + r"""
route("/api/check", () => Promise.resolve(answer(200, { ok: false,
  hubs: HOSTS.map(h => check(h, false, "not reachable")) })));
route("/api/sync", () => Promise.resolve(answer(200, { ok: true,
  hubs: HOSTS.map(h => ({ host: h, ok: true, status: 200, at: ago_iso(1) })) })));
const out = [];
for (const backup of [BK, {}]) {
  showSnap(full(backup)); const seen = [];
  for (const id of ["check", "sync"]) {
    await box(id).onclick(); seen.push([grp(), hubLines().length]);
    fire(10000); seen.push([grp(), hubLines().length]); }
  out.push(seen); }
return out;
""")
        self.assertEqual(r[0], [[[False, False], 3]] * 4)
        self.assertEqual(r[1], [[[True, False], 3]] * 4)


class StaticGuards(unittest.TestCase):

    def test_two_script_blocks(self):
        self.assertEqual(len(re.findall(r"<script>(.*?)</script>", page_text(), re.S)), 2)


if __name__ == "__main__":
    unittest.main()
