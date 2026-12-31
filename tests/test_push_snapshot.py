"""Tests for the push document builder (tracker_snapshot.py; v2 phase 2, plan 02-02: PUSH-02, PUSH-03, PUSH-04, PUSH-08).
Run: python -m unittest discover -s tests -p "test_push_snapshot.py"

The builder is tested on hand-built snapshot()-shaped dicts. Every test works in its own temp folder: TRACKER_HOME is
patched to it and CLAUDE_CONFIG_DIR is removed, and each test checks that the machine file and the shared config
resolve inside it before it runs. The file reads only those temp folders, CHANGELOG.md and tracker_page.html; it
never touches ~/.claude or ~/.claude-work and opens no network connection. Names in fixtures are made up.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot
try:
    import tracker_snapshot as ts  # noqa: E402
except ModuleNotFoundError as e:   # the file still loads before the module exists (RED)
    if e.name != "tracker_snapshot":
        raise
    ts = None

# The D-17 kept fields, written out here on purpose (never imported from tracker_snapshot).
KEPT = ("kind", "id", "name", "cwd", "state", "start", "end", "marked", "end_reason", "mark", "next", "pending",
        "handoff", "resume", "artifacts", "headless", "host", "cost", "prev", "machine", "profile", "asks")


def item(id, **over):
    """A group item with exactly the 24 keys tracker_web.snapshot() builds today, every one set."""
    d = {"kind": "session", "id": id, "name": "session " + id, "cwd": "C:\\demo\\" + id, "state": "running",
         "start": "2026-12-13T09:00:00+08:00", "end": "2026-12-13T10:00:00+08:00",
         "marked": "2026-12-13T09:30:00+08:00", "end_reason": "exit", "mark": "park",
         "next": "write the summary", "pending": ["write tests"], "handoff": "HANDOFF.md",
         "resume": "claude --resume " + id, "artifacts": [{"title": "report", "url": "https://hub.example/a/1"}],
         "headless": False, "host": "", "cost": 1.25, "prev": ["s-old"],
         "comments": [{"text": "secret note one", "at": "2026-12-13T09:10:00+08:00"},
                      {"text": "secret note two", "at": "2026-12-13T09:20:00+08:00"}],
         "repos": ["D:/repo-only-path"], "diff": [{"name": "diff-only-entry"}],
         "machine": "office laptop", "profile": "personal"}
    d.update(over)
    return d


def snap_of(running=(), parked=(), notparked=(), done=(), areas=(), **extra):
    d = {"groups": {"running": list(running), "parked": list(parked), "notparked": list(notparked),
                    "done": list(done)},
         "legacy": [], "batch": [], "areas": list(areas)}
    d.update(extra)
    return d


def d31(doc, ensure_ascii=False):
    """The D-31 snapshot hash, recomputed here from its definition."""
    body = {k: v for k, v in doc.items() if k != "sent"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=ensure_ascii).encode("utf-8")).hexdigest()


def make_doc(*a, **k):
    f = getattr(ts, "make_doc", None)
    if f is None:
        return None, None, "tracker_snapshot.make_doc is missing"
    return f(*a, **k)


class Isolated(unittest.TestCase):
    """TRACKER_HOME = a fresh temp folder, CLAUDE_CONFIG_DIR removed; both restored afterwards."""

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = os.path.realpath(td.name)
        env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.tmp})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)   # patch.dict restores it on stop
        self.assertEqual(os.path.commonpath([os.path.realpath(tracker.machine_path()), self.tmp]), self.tmp)
        self.assertEqual(os.path.commonpath([os.path.realpath(tracker.shared_path("tracker-config.json")),
                                             self.tmp]), self.tmp)

    def write_machine(self, obj_or_text):
        p = os.path.join(self.tmp, "tracker-machine.json")
        text = obj_or_text if isinstance(obj_or_text, str) else json.dumps(obj_or_text)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def machine(self):
        return self.write_machine({"id": "m-test-1", "label": "office laptop", "timezone": "Europe/Paris"})

    def write_config(self, data):
        p = os.path.join(self.tmp, "tracker-config.json")
        with open(p, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        return p

    def listing(self):
        return sorted(os.listdir(self.tmp))


# ---------------------------------------------------------------- task 1: the tracer document

class TracerDocument(Isolated):
    def tracer_snap(self):
        self.a, self.b, self.c = item("s-a"), item("s-b", state="parked"), item("s-c", state="done", profile="work")
        return snap_of(running=[self.a], parked=[self.b], done=[self.c],
                       legacy=[{"kind": "legacy", "name": "legacy row name", "id": "s-l"}],
                       batch=[{"kind": "legacy", "name": "batch row name", "batch": True}])

    def test_document(self):
        self.machine()
        doc, digest, problem = make_doc(self.tracer_snap(), {})
        self.assertEqual(problem, "")
        self.assertEqual(set(doc), {"format", "machine", "version", "rows"})
        self.assertEqual(doc["format"], 1)
        self.assertEqual(doc["machine"], {"id": "m-test-1", "label": "office laptop", "timezone": "Europe/Paris"})
        self.assertEqual(doc["version"], ts.tracker_version())
        self.assertNotEqual(doc["version"], "unknown")
        self.assertEqual([r["id"] for r in doc["rows"]], ["s-a", "s-b", "s-c"])
        self.assertEqual([r["group"] for r in doc["rows"]], ["running", "parked", "done"])
        want = dict({k: self.a[k] for k in KEPT if k != "asks"}, asks=False)
        want.update(group="running", comments=2)
        self.assertEqual(doc["rows"][0], want)
        text = json.dumps(doc, ensure_ascii=False)
        for s in ("secret note", "D:/repo-only-path", "diff-only-entry", "legacy row name", "batch row name"):
            self.assertNotIn(s, text)
        self.assertEqual(digest, d31(doc))
        self.assertRegex(digest, r"\A[0-9a-f]{64}\Z")

    def test_exclusion_never_leaks(self):
        self.machine()
        snap = snap_of(running=[item("s-w", cwd="C:\\work\\a"), item("s-o", cwd="C:\\demo\\b")],
                       areas=[{"name": "work", "env": "windows", "folders": ["C:\\work"]}])
        doc, digest, problem = make_doc(snap, {"exclude_areas": ["work"]})
        if doc is None:
            self.assertTrue(problem)
        else:
            self.assertNotIn("s-w", [r["id"] for r in doc["rows"]])

    def test_constants(self):
        self.assertEqual(ts.FORMAT, 1)
        self.assertEqual(ts.GROUPS, ("running", "parked", "notparked", "done"))
        self.assertEqual(ts.KEEP, KEPT)
        self.assertEqual(ts.AREA_NAME_MAX, 40)
        self.assertEqual(ts.MACHINE_PROBLEM, "tracker-machine.json missing or unreadable (python tracker.py selftest)")


# ---------------------------------------------------------------- task 2: the area match (D-22) and exclude_areas (D-21)

# One table for the Python port and for the page itself (AreaParityNode). The expected names are written by hand.
AREAS = [
    {"name": "work", "env": "windows", "folders": ["C:\\Work"]},
    {"name": "first", "env": "windows", "folders": ["F:/same"]},
    {"name": "second", "env": "windows", "folders": ["F:/same/deeper"]},
    {"name": "home proj", "env": "windows", "folders": ["~/proj"]},
    {"name": "regex", "env": "windows", "folders": ["C:/a+b (x).y"]},
    {"name": "star", "env": "windows", "folders": ["D:/x*"]},
    {"name": "trailing", "env": "windows", "folders": ["E:/t/"]},
    {"name": "umlaut", "env": "windows", "folders": ["G:/\u00c4rger"]},
    {"name": "wsl github", "env": "wsl", "folders": ["~/github"]},
    {"name": "wsl any home", "env": "wsl", "folders": ["~"]},
    {"name": "wsl srv", "env": "wsl", "folders": ["/srv/data/"]},
]
CASES = [
    (("C:\\Work", ""), "work"),
    (("c:/work/sub/deep", ""), "work"),
    (("C:\\workshop", ""), None),                       # sibling prefix
    (("C:/WORK/", ""), "work"),                         # letter case and a trailing slash on the cwd
    (("F:\\same\\deeper\\x", ""), "first"),             # the first area in list order wins
    (("C:\\Users\\someone\\proj\\x", ""), "home proj"),
    (("C:\\Users\\someone\\projects", ""), None),
    (("C:\\Users\\proj", ""), None),
    (("/home/someone/proj", "wsl"), "wsl any home"),    # ~/proj is a windows area
    (("/home/someone/github/x", "wsl"), "wsl github"),
    (("/home/someone", "wsl"), "wsl any home"),
    (("C:\\Work", "wsl"), None),                        # env mismatch
    (("/srv/data", ""), None),
    (("/srv/data/x", "wsl"), "wsl srv"),
    (("c:/a+b (x).y/z", ""), "regex"),
    (("c:/a+b (x)zy", ""), None),                       # "." is a literal
    (("D:/x*/q", ""), "star"),
    (("D:/xyz", ""), None),                             # "*" is a literal
    (("E:/t", ""), "trailing"),
    (("G:\\\u00c4RGER\\1", ""), "umlaut"),
    (("", ""), None),
    ((None, ""), None),
    ((None, "wsl"), None),
    (("C:/Work\n", ""), None),                          # JS $ never matches before a final newline
]

# The harness of tests/test_page_profiles.py (copied: each test file carries its own; that file is frozen).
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


def run_page_scenario(body):
    """Run tracker_page.html's main script under node with the fake DOM, then `body` (JS ending in
    `return <value>`), called at once as an arrow function; returns the value as Python data."""
    with open(os.path.join(ROOT, "tracker_page.html"), encoding="utf-8") as f:
        page = f.read()
    with tempfile.TemporaryDirectory() as d:
        h, p, s = (os.path.join(d, n) for n in ("harness.js", "page.html", "scenario.js"))
        for path, text in ((h, HARNESS_JS), (p, page), (s, "(()=>{\n" + body + "\n})()")):
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        r = subprocess.run(["node", h, p, s], capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode != 0:
        raise AssertionError("node failed: " + r.stderr[-3000:])
    return json.loads(r.stdout)


class AreaMatch(Isolated):
    def test_table(self):
        got = [ts.area_of({"cwd": c, "host": h}, AREAS) for (c, h), _ in CASES]
        self.assertEqual(got, [want for _, want in CASES])

    def test_home_prefix_only_for_tilde(self):
        r = ts.area_re("~/proj", "windows")
        self.assertTrue(r.match("c:/users/x/proj"))
        self.assertFalse(r.match("c:/users/x/y/proj"))
        r = ts.area_re("~", "wsl")
        self.assertTrue(r.match("/home/x"))
        self.assertTrue(r.match("/home/x/y"))
        self.assertFalse(r.match("/homes/x"))

    def test_malformed_areas(self):
        areas = [5, None, {"name": 7, "env": "windows", "folders": ["C:/ok"]}, {"env": "windows", "folders": ["C:/ok"]},
                 {"name": "flat", "env": "windows", "folders": "C:/ok"},
                 {"name": "odd", "env": "windows", "folders": [5, "", None, ["C:/ok"]]},
                 {"name": "ok", "env": "windows", "folders": ["C:/ok"]}]
        self.assertEqual(ts.area_of({"cwd": "C:\\ok\\a", "host": ""}, areas), "ok")
        self.assertIsNone(ts.area_of({"cwd": "C:\\elsewhere", "host": ""}, areas))


class AreaParityNode(Isolated):
    def test_page_gives_same_names(self):
        if not shutil.which("node"):
            self.skipTest("node is not on PATH: the page's own area() cannot be run here")
        body = ("setAreas(" + json.dumps(AREAS) + ");\n"
                "return " + json.dumps([list(c) for c, _ in CASES]) + ".map(([cwd, host]) => {\n"
                "  const k = area({cwd, host});\n"
                "  return k === \"other\" || k === \"wother\" ? null : k.split(\":\").slice(2).join(\":\"); });")
        self.assertEqual(run_page_scenario(body), [want for _, want in CASES])


WORK = {"name": "work", "env": "windows", "folders": ["C:\\work"]}


class ExcludeAreas(Isolated):
    def build(self, running=None, parked=(), areas=(WORK,), cfg=None):
        if running is None:
            running = [item("s-w", cwd="C:\\work\\a"), item("s-o", cwd="C:\\demo\\b")]
        snap = snap_of(running=running, parked=parked, areas=areas)
        return make_doc(snap, {"exclude_areas": ["work"]} if cfg is None else cfg)

    def test_excluded_row_dropped(self):
        self.machine()
        doc, digest, problem = self.build()
        self.assertEqual(problem, "")
        ids = [r["id"] for r in doc["rows"]]
        self.assertIn("s-o", ids)
        self.assertNotIn("s-w", ids)
        o = item("s-o", cwd="C:\\demo\\b")
        w = item("s-w", cwd="C:\\work\\a")
        same = {
            "renamed": [[item("s-w", cwd="C:\\work\\a", name="another name"), o], []],
            "moved to parked": [[o], [item("s-w", cwd="C:\\work\\a", state="parked")]],
            "one more comment": [[item("s-w", cwd="C:\\work\\a", comments=w["comments"] + [{"text": "x"}]), o], []],
            "second work row": [[w, item("s-w2", cwd="C:\\work\\b"), o], []],
            "removed": [[o], []],
        }
        for what, (running, parked) in same.items():
            self.assertEqual(self.build(running, parked)[1], digest, what)
        self.assertNotEqual(self.build([w, item("s-o", cwd="C:\\demo\\b", name="renamed other")])[1], digest)

    def test_exclude_set_table(self):
        self.machine()
        areas = [WORK]
        self.assertEqual(ts.exclude_set(None, areas), (set(), ""))
        self.assertEqual(ts.exclude_set([], areas), (set(), ""))
        not_list = '"exclude_areas" must be a list of area names'
        cases = [("work", not_list), ({"a": 1}, not_list), (5, not_list),
                 ([5], "exclude_areas: entry 1 is not an area name"),
                 ([None], "exclude_areas: entry 1 is not an area name"),
                 (["work", ""], "exclude_areas: entry 2 is not an area name"),
                 (["work", "  "], "exclude_areas: entry 2 is not an area name"),
                 (["nope"], 'exclude_areas: no area named "nope"'),
                 (["nope", 5], 'exclude_areas: no area named "nope"')]
        # "broken" is listed in the config, but tracker_web.areas() drops it (env "mac"), so it is not in areas
        config_areas = [WORK, {"name": "broken", "env": "mac", "folders": ["C:/broken"]}]
        valid = [a for a in config_areas if a["env"] in ("windows", "wsl")]
        cases.append((["broken"], 'exclude_areas: no area named "broken"'))
        for raw, text in cases:
            self.assertEqual(ts.exclude_set(raw, valid), (set(), text), raw)
            snap = snap_of(running=[item("s-w", cwd="C:\\work\\a")], areas=valid)
            self.assertEqual(make_doc(snap, {"exclude_areas": raw}), (None, None, text), raw)
        self.assertEqual(ts.exclude_set(["WORK "], areas), ({"work"}, ""))

    def test_long_and_shared_names(self):
        self.machine()
        long_name = "a long area name with exactly 45 characters!!"
        self.assertEqual(len(long_name), 45)
        areas = [{"name": long_name[:40], "env": "windows", "folders": ["C:\\long"]}]   # as areas() cuts it
        snap = snap_of(running=[item("s-l", cwd="C:\\long\\x"), item("s-o", cwd="C:\\demo")], areas=areas)
        for entry in (long_name, long_name[:40].upper()):
            doc, _, problem = make_doc(snap, {"exclude_areas": [entry]})
            self.assertEqual(problem, "", entry)
            self.assertEqual([r["id"] for r in doc["rows"]], ["s-o"], entry)
        areas = [{"name": "work", "env": "windows", "folders": ["C:\\work"]},
                 {"name": "work", "env": "wsl", "folders": ["/srv/work"]}]
        snap = snap_of(running=[item("s-win", cwd="C:\\work\\x"), item("s-wsl", cwd="/srv/work/y", host="wsl"),
                                item("s-o", cwd="/srv/other", host="wsl")], areas=areas)
        doc, _, problem = make_doc(snap, {"exclude_areas": ["work"]})
        self.assertEqual(problem, "")
        self.assertEqual([r["id"] for r in doc["rows"]], ["s-o"])

    def test_config_read_fails_closed(self):
        self.machine()
        bad = "tracker-config.json cannot be read, so exclude_areas cannot be applied"
        none = snap_of(running=[item("s-o", cwd="C:\\demo")])
        work = snap_of(running=[item("s-w", cwd="C:\\work\\a"), item("s-o", cwd="C:\\demo")], areas=[WORK])
        cfg_path = os.path.join(self.tmp, "tracker-config.json")
        for text in ("{", "[]", "5"):
            self.write_config(text)
            self.assertEqual(make_doc(none), (None, None, bad), text)
        os.remove(cfg_path)
        self.assertEqual(make_doc(none)[2], "")                 # missing file, no areas
        self.assertFalse(os.path.exists(cfg_path))
        self.assertEqual(make_doc(work), (None, None, bad))      # missing file, but snapshot() saw areas
        for blank in ("", "   \n", "﻿"):
            # a file that exists but is blank (an editor or `areas --suggest --write` mid-save): fail closed, even
            # when snapshot()'s own areas() read saw the blank file too and found no areas
            self.write_config(blank)
            self.assertEqual(make_doc(none), (None, None, bad), repr(blank))
            self.assertEqual(make_doc(work), (None, None, bad), repr(blank))
        for data in (b'{"exclude_areas": ["work"]}', b"\xef\xbb\xbf" + b'{"exclude_areas": ["work"]}'):
            self.write_config(data)
            doc, _, problem = make_doc(work)
            self.assertEqual(problem, "", data)
            self.assertEqual([r["id"] for r in doc["rows"]], ["s-o"], data)
            with open(cfg_path, "rb") as f:
                self.assertEqual(f.read(), data)


# ---------------------------------------------------------------- task 3: fields, hash, version, machine, malformed input

def rows_of(snap):
    doc, _, problem = make_doc(snap, {})
    assert problem == "", problem
    return doc["rows"]


class RowFields(Isolated):
    def test_cost_not_finite_is_null(self):
        self.machine()
        for cost in (float("nan"), float("inf"), float("-inf"), True, False, "1.5"):
            row = rows_of(snap_of(running=[item("s-a", cost=cost)]))[0]
            self.assertIsNone(row["cost"], repr(cost))

    def test_cost_finite_kept(self):
        self.machine()
        for cost in (0.1 + 0.2, 7, 10 ** 30):
            doc, _, problem = make_doc(snap_of(running=[item("s-a", cost=cost)]), {})
            self.assertEqual(problem, "")
            self.assertEqual(doc["rows"][0]["cost"], cost)
            self.assertIs(type(doc["rows"][0]["cost"]), type(cost))
            self.assertEqual(json.loads(json.dumps(doc))["rows"][0]["cost"], cost)
        self.assertEqual(rows_of(snap_of(running=[item("s-a", cost=0.1 + 0.2)]))[0]["cost"], 0.30000000000000004)

    def test_boundary_keys(self):
        self.machine()
        full = rows_of(snap_of(running=[item("s-a")]))[0]
        self.assertEqual(len(full), 24)
        self.assertEqual(set(full), set(KEPT) | {"group", "comments"})
        bare = rows_of(snap_of(parked=[{"kind": "session"}]))[0]
        self.assertEqual(len(bare), 24)
        want = dict({k: None for k in KEPT}, asks=False)
        want.update(kind="session", group="parked", comments=0)
        self.assertEqual(bare, want)
        for comments, n in (("x", 0), ([], 0), ([{"text": "a"}, {"text": "b"}, {"text": "c"}], 3)):
            self.assertEqual(rows_of(snap_of(running=[item("s-a", comments=comments)]))[0]["comments"], n)
        no_comments = item("s-a")
        del no_comments["comments"]
        self.assertEqual(rows_of(snap_of(running=[no_comments]))[0]["comments"], 0)

    def test_not_session_and_same_id(self):
        self.machine()
        rows = rows_of(snap_of(running=[item("s-l", kind="legacy"), item("s-dup", profile="personal")],
                               done=[item("s-dup", profile="work", state="done")]))
        self.assertEqual([(r["id"], r["profile"]) for r in rows], [("s-dup", "personal"), ("s-dup", "work")])


class DocHash(Isolated):
    def test_stable_and_ordered(self):
        self.machine()
        snap = snap_of(running=[item("s-a")], done=[item("s-c", state="done")])
        doc, digest, _ = make_doc(snap, {})
        self.assertRegex(digest, r"\A[0-9a-f]{64}\Z")
        self.assertEqual(make_doc(snap, {})[1], digest)
        reverse = dict(reversed(list(item("s-a").items())))
        self.assertEqual(list(reverse)[0], "profile")
        self.assertEqual(make_doc(snap_of(running=[reverse], done=[item("s-c", state="done")]), {})[1], digest)
        moved = snap_of(done=[item("s-a"), item("s-c", state="done")])
        self.assertNotEqual(make_doc(moved, {})[1], digest)
        self.assertEqual(ts.snapshot_hash(dict(doc, sent="2026-12-13T08:00:00+00:00")), digest)
        self.assertEqual(ts.snapshot_hash(doc), digest)
        for other in (dict(doc, version="v0.0.1"), dict(doc, machine=dict(doc["machine"], label="other laptop")),
                      dict(doc, machine=dict(doc["machine"], timezone="UTC"))):
            self.assertNotEqual(ts.snapshot_hash(other), digest)

    def test_non_ascii(self):
        self.machine()
        doc, digest, _ = make_doc(snap_of(running=[item("s-a", name="\u00dcberpr\u00fcfung \u8a66\u9a13")]), {})
        self.assertEqual(digest, d31(doc))
        self.assertNotEqual(digest, d31(doc, ensure_ascii=True))


class TrackerVersion(Isolated):
    def version_of(self, data):
        p = os.path.join(self.tmp, "CHANGELOG.md")
        with open(p, "wb") as f:
            f.write(data)
        return ts.tracker_version(p)

    def test_headings(self):
        cases = [(b"# Changelog\n\n## v1.2.3 (2026-01-01)\n", "v1.2.3"),
                 (b"## Unreleased\n- x\n\n## v1.2.3 (2026-01-01)\n", "v1.2.3+unreleased"),
                 (b"## Unreleased\n- x\n", "unreleased"),
                 (b"", "unreleased"),
                 (b"## v2.0.0 (2026-02-02)\n## Unreleased\n", "v2.0.0"),
                 (b"### v9.9.9\n##v8.0.0\n", "unreleased"),
                 (b"## v1.2.3\n\xff\xfe", "unknown")]
        for data, want in cases:
            self.assertEqual(self.version_of(data), want, data)
        self.assertEqual(ts.tracker_version(os.path.join(self.tmp, "no such file.md")), "unknown")

    def test_explicit_file_read_every_call(self):
        self.assertEqual(self.version_of(b"## v1.0.0\n"), "v1.0.0")
        self.assertEqual(self.version_of(b"## v1.0.1\n"), "v1.0.1")

    def test_default_file_once_per_process(self):
        saved = dict(ts._version_cache)

        def restore():
            ts._version_cache.clear()
            ts._version_cache.update(saved)
        self.addCleanup(restore)
        ts._version_cache.clear()
        v = ts.tracker_version()
        self.assertEqual(v, ts.running_version(ROOT))   # tests/test_hub_version.py has its forms
        self.assertNotEqual(v, "unknown")
        with unittest.mock.patch("builtins.open", side_effect=AssertionError("read again")), \
                unittest.mock.patch.object(ts.subprocess, "run", side_effect=AssertionError("asked git again")):
            self.assertEqual(ts.tracker_version(), v)


class MachineBlock(Isolated):
    def test_only_id_label_timezone(self):
        self.write_machine({"id": "m-test-1", "label": "office laptop", "timezone": "Europe/Paris",
                            "hub_tokens": {"http://127.0.0.1:9": "hubkey-test-0001"}, "note": "x"})
        self.assertEqual(ts.machine_block(), {"id": "m-test-1", "label": "office laptop", "timezone": "Europe/Paris"})
        doc, _, problem = make_doc(snap_of(running=[item("s-a")]), {})
        self.assertEqual(problem, "")
        self.assertEqual(doc["machine"], {"id": "m-test-1", "label": "office laptop", "timezone": "Europe/Paris"})
        self.assertNotIn("hubkey-test-0001", json.dumps(doc))
        self.assertNotIn("note", json.dumps(doc["machine"]))

    def test_timezone_and_label_fallbacks(self):
        for tz in ("Nowhere", 5, None):
            info = {"id": "m-test-1", "label": "office laptop"}
            if tz is not None:
                info["timezone"] = tz
            self.write_machine(info)
            self.assertEqual(ts.machine_block()["timezone"], "UTC", tz)
        self.write_machine({"id": "m-test-1", "label": "", "timezone": "Europe/Paris"})
        self.assertEqual(ts.machine_block()["label"], tracker.machine_label())

    def test_no_or_unusable_file(self):
        self.assertIsNone(ts.machine_block())
        self.assertEqual(make_doc(snap_of(running=[item("s-a")]), {}), (None, None, ts.MACHINE_PROBLEM))
        self.assertEqual(self.listing(), [])
        p = os.path.join(self.tmp, "tracker-machine.json")
        for text in ("", "{", "[]", '{"label": "x"}'):
            self.write_machine(text)
            self.assertIsNone(ts.machine_block(), text)
            self.assertEqual(make_doc(snap_of(running=[item("s-a")]), {}), (None, None, ts.MACHINE_PROBLEM), text)
            with open(p, encoding="utf-8") as f:
                self.assertEqual(f.read(), text)
            self.assertEqual(self.listing(), ["tracker-machine.json"])

    def test_explicit_info(self):
        self.assertEqual(ts.machine_block({"id": "m-2", "timezone": "Europe/Paris"}),
                         {"id": "m-2", "label": tracker.machine_label(), "timezone": "Europe/Paris"})
        self.assertIsNone(ts.machine_block("x"))
        self.assertIsNone(ts.machine_block({"id": ""}))
        self.assertEqual(self.listing(), [])


class Malformed(Isolated):
    def check(self, snap, cfg=None):
        out = make_doc(snap, {} if cfg is None else cfg)
        self.assertIsInstance(out, tuple)
        self.assertEqual(len(out), 3)
        return out

    def test_shapes_never_raise(self):
        self.machine()
        for snap in (None, [], {}, {"groups": None}, {"groups": []},
                     {"groups": {"running": None, "parked": "x", "done": [5, None, "s"]}}):
            doc, digest, problem = self.check(snap)
            self.assertEqual(problem, "", snap)
            self.assertEqual(doc["rows"], [], snap)
            self.assertRegex(digest, r"\A[0-9a-f]{64}\Z")
        self.assertEqual(self.check({"areas": "bad", "groups": {}}, {"exclude_areas": ["work"]}),
                         (None, None, 'exclude_areas: no area named "work"'))
        snap = {"areas": [5, {"name": 7}, WORK],
                "groups": {"running": [item("s-w", cwd="C:\\work\\a"), item("s-o", cwd="C:\\demo")]}}
        doc, _, problem = self.check(snap, {"exclude_areas": ["work"]})
        self.assertEqual(problem, "")
        self.assertEqual([r["id"] for r in doc["rows"]], ["s-o"])
        doc, _, problem = self.check(snap_of(running=[item("s-a")]), [1])
        self.assertEqual(problem, "")
        self.assertEqual([r["id"] for r in doc["rows"]], ["s-a"])

    def test_unserialisable_rows(self):
        self.machine()
        deep = []
        for _ in range(100000):
            deep = [deep]
        for value in (object(), deep):
            out = self.check(snap_of(running=[item("s-a", artifacts=[value])]))
            # never repr the values themselves (the deep list cannot be printed)
            self.assertEqual(out[2], "snapshot not sendable")
            self.assertTrue(out[0] is None and out[1] is None)


IMPORT_CODE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
import tracker
before = set(sys.modules)
import tracker_snapshot
added = set(sys.modules) - before
print(json.dumps(sorted(m for m in added if m in ("tracker_web", "tracker_push")
                        or m.startswith(("urllib", "http", "socket")))))
"""


class NoNetwork(Isolated):
    def test_import_graph(self):
        env = dict(os.environ, TRACKER_HOME=self.tmp)
        env.pop("CLAUDE_CONFIG_DIR", None)
        r = subprocess.run([sys.executable, "-c", IMPORT_CODE, ROOT], capture_output=True, text=True, env=env,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [])

    def test_make_doc_opens_nothing(self):
        import socket
        import urllib.request
        self.machine()
        with unittest.mock.patch.object(socket.socket, "connect", side_effect=AssertionError("connect")) as c, \
                unittest.mock.patch.object(socket, "create_connection",
                                           side_effect=AssertionError("create_connection")) as cc, \
                unittest.mock.patch.object(urllib.request.OpenerDirector, "open",
                                           side_effect=AssertionError("open")) as o:
            doc, digest, problem = make_doc(snap_of(running=[item("s-a")], done=[item("s-c", state="done")]), {})
        self.assertEqual(problem, "")
        self.assertEqual(len(doc["rows"]), 2)
        for m in (c, cc, o):
            self.assertFalse(m.called)


if __name__ == "__main__":
    unittest.main()
