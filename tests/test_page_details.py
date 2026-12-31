"""The opened details of a session row: the headline and buttons, the move note, the two folds and the copy of the
session id. With the node harness of test_page_settings.py (skipped without node). All names are made up.
Run: python -m unittest discover -s tests -p "test_page_details.py"
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_page_settings import NODE, run_page  # noqa: E402

SETUP = r"""
const rows = () => [...box("main").walk()].filter(e => e.className.split(" ").includes("row"));
const rowFor = id => rows().find(r => r.dataset.k.endsWith(":" + id));
const inRow = (id, c) => [...rowFor(id).walk()].filter(e => e.className.split(" ").includes(c));
const textsOf = (id, c) => inRow(id, c).map(e => e.textContent);
// the buttons of the opened details only (not the row line's pin, hide and bell, nor the line under the row)
const detButtons = id => [...inRow(id, "detin")[0].walk()].filter(e => e.tagName === "BUTTON")
  .map(e => e.textContent || e.title);
const labels = id => [...inRow(id, "detin")[0].walk()].filter(e => e.className === "k").map(e => e.textContent);
const folds = id => inRow(id, "tfold").map(f => { const b = f.children[0], body = f.children[1];
  return [b.textContent, b.getAttribute("aria-expanded"), body.hidden]; });
const press = (id, text) => { const b = [...rowFor(id).walk()].find(e => e.tagName === "BUTTON"
  && (e.textContent === text || e.title === text)); b.onclick(ev); return b; };
const URL1 = "https://claude.ai/public/artifacts/demo";
const full1 = (id, extra) => item(id, Object.assign({ start: T0, end: T1, resume: "claude --resume " + id,
  handoff: "C:\\demo\\HANDOFF.md", next: "run the second sample", artifacts: [{ url: URL1, title: "demo page", at: T0 }],
  comments: [{ id: "c-" + id, at: T0, text: "a note" }] }, extra || {}));
const all = () => snapOf({ moves: true, wsl: true, groups: {
  running: [item("run", { state: "running", resume: "claude --resume run", start: T0, end: "" })],
  parked: [full1("park", { state: "parked", marked: T1, end_reason: "prompt_input_exit" })],
  notparked: [item("ended", { resume: "r" }), item("crash", { state: "crashed", aborted: true, resume: "r", end: "" }),
    item("wsl", { host: "wsl", cwd: "/home/demo/proj", resume: "r" }),
    item("none", { resume: "", no_conversation: true }),
    item("arr", { resume: "r", state: "parked", mark: "park", marked: T0, arrived: { from: "laptop one", at: T1 },
      end_reason: "moved_in", comments: [{ id: "c", at: T0, text: "go on here" }] }),
    item("back", { resume: "r", arrived: { from: "laptop one", at: T1 }, end_reason: "moved_in" })],
  done: [item("done", { state: "done", marked: T1, resume: "r" })],
  moved: [item("gone", { state: "moved", resume: "", move_count: 2,
      moved: { to: "laptop two", at: T1, accepted: true },
      moves: [{ from: "one", to: "two", at: T0, accepted: true, back: false },
              { from: "two", to: "three", at: T1, accepted: true, back: false }] }),
    item("wait", { state: "moved", resume: "", move_count: 0, moved: { to: "laptop two", at: "", accepted: false },
      moves: [{ from: "one", to: "two", at: T1, accepted: false, back: false }] })] },
  legacy: [{ kind: "legacy", name: "old row", cwd: "C:\\demo\\old", id: "", artifacts: [], resume: "claude -r old",
    batch: false, repos: [] }] });
const show = () => { box("done").checked = true; box("moved").checked = true; showSnap(all()); };
"""


@unittest.skipUnless(NODE, "node is not installed")
class Facts(unittest.TestCase):
    """Every fact and action is still there, for every kind of row."""

    def run_page(self, body):
        return run_page(SETUP + body)

    def test_each_kind_of_row_has_its_actions_and_facts(self):
        got = self.run_page("""show(); const out = {};
          for (const id of ["run","park","ended","crash","wsl","none","arr","done","gone","wait"]) out[id] =
            { buttons: detButtons(id), labels: labels(id) };
          out.old = { buttons: detButtons("old row"), labels: labels("old row") }; return out;""")
        facts, copy = "Folder, session ID and times", "Copy session id"
        base = ["Folder", "Resume", "Session id", "Started", "Ended"]
        hide, mark = "\U0001f648 Hide", "\U0001f4ac Add comment"
        note = ["edit", "delete", "Add comment"]
        with self.subTest("running"):
            self.assertEqual(got["run"]["buttons"], ["Copy rename to Done", mark, hide, "Add comment", facts, copy])
        with self.subTest("parked"):
            self.assertEqual(got["park"]["buttons"],
                             ["Copy resume command", hide, "Dismiss", *note, "Copy link",
                              facts, copy])
            self.assertEqual(got["park"]["labels"], ["Artifact", "Folder", "HANDOFF", "Resume", "Session id",
                                                     "Started", "Ended", "Marked"])
        for id in ("ended", "crash", "wsl"):
            with self.subTest(id):
                self.assertEqual(got[id]["buttons"],
                                 ["Copy resume command", mark, hide, "Dismiss", "Add comment", facts, copy])
        with self.subTest("no conversation"):
            self.assertNotIn("Copy resume command", got["none"]["buttons"])
            self.assertIn("Resume", got["none"]["labels"])
        with self.subTest("done: no Dismiss"):
            self.assertNotIn("Dismiss", got["done"]["buttons"])
            self.assertEqual(got["done"]["labels"], base + ["Marked"])
        with self.subTest("arrived: no start, its own time of arrival"):
            self.assertEqual(got["arr"]["labels"], ["Folder", "Resume", "Session id", "Moved in", "Marked"])
        with self.subTest("moved out: no resume, no Dismiss"):
            self.assertEqual([x for x in got["gone"]["buttons"] if x in ("Copy resume command", "Dismiss")], [])
            self.assertIn("What happened?", got["gone"]["buttons"])
            self.assertIn("What happened?", got["wait"]["buttons"])
        with self.subTest("legacy"):
            self.assertEqual(got["old"]["buttons"], ["Copy resume command", hide, "Dismiss", facts])

    def test_a_session_on_its_way_has_move_in_under_its_line_and_the_rest_in_the_details(self):
        got = self.run_page("""showSnap(all());
          await takeMoves({ computers: [], jobs: [], incoming: [{ id: "new", name: "report", from: "laptop one", at: T1,
            here: false, hub: true }] }); redraw();
          return [[...inRow("new", "inc")[0].walk()].filter(e => e.tagName === "BUTTON").map(e => e.textContent),
            detButtons("new"), textsOf("new", "dh1"), folds("new").map(f => f[0])];""")
        under, details, headline, fold_names = got
        self.assertEqual(under, ["Move in", "Check now"])
        self.assertEqual(details, ["\U0001f4ac Add comment", "\U0001f648 Hide", "Add comment",
                                   "Folder, session ID and times", "Copy session id"])
        self.assertEqual(headline, [])   # the State column says it already
        self.assertEqual(fold_names, ["Folder, session ID and times"])

    def test_comments_are_in_sight_where_there_are_some(self):
        got = self.run_page("""show(); return ["park", "ended"].map(id =>
          [inRow(id, "cwrap")[0].className.split(" ").includes("on"), detButtons(id).includes("\U0001f4ac Add comment")]);""")
        self.assertEqual(got, [[True, False], [False, True]])

    def test_the_headline_and_its_times(self):
        got = self.run_page("""show(); const out = {};
          for (const id of ["run","park","ended","crash","none","arr","back","done","old row"])
            out[id] = [textsOf(id, "dh1"), textsOf(id, "dh2"), textsOf(id, "dwhen")];
          out.when = [when(T0), when(T1)]; return out;""")
        t0, t1 = [x.replace("\n", ", ") for x in got.pop("when")]
        self.assertEqual(got["run"][:2], [["Running"], []])
        self.assertEqual(got["park"], [["Next: run the second sample"], [],
                                       [f"Started {t0} · Ended {t1} · Parked {t1}"]])
        self.assertEqual(got["ended"][0], ["Ended with /exit, without /park or /close"])
        self.assertEqual(got["crash"][0], ["Aborted: never exited (crash, restart or closed window)"])
        self.assertEqual(got["none"][0], ["not resumable (no saved conversation)"])
        self.assertEqual(got["arr"], [["Was parked on laptop one: go on here"], [],
                                      [f"Moved in {t1} · Parked {t0}"]])
        self.assertEqual(got["back"][0], ["Moved in from laptop one"])
        self.assertEqual(got["done"][0], ["Closed with /close or dismissed"])
        self.assertEqual(got["old row"], [["Old Notion row"], [], []])

    def test_an_arrived_row_with_a_next_step_shows_both(self):
        got = self.run_page("""showSnap(snapOf({ groups: { running: [], parked: [], done: [], notparked: [
            item("a", { state: "parked", mark: "park", marked: T0, next: "<b>write</b> it", resume: "r",
              arrived: { from: "one", at: T1 } })] } }));
          return [textsOf("a", "dh1"), textsOf("a", "dh2"), htmls(box("main")).join("").includes("<b>")];""")
        self.assertEqual(got, [["Was parked on one"], ["Next: <b>write</b> it"], False])

    def test_the_session_id_is_copied_by_its_icon(self):
        got = self.run_page("""return (async () => { const wrote = [];
          navigator.clipboard = { writeText: async t => { wrote.push(t); } }; show();
          const b = press("park", "Copy session id"); await settle();
          return [wrote, b.getAttribute("aria-label"), b.parent.textContent];})();""")
        self.assertEqual(got, [["park"], "Copy session id", "park"])

    def test_the_move_history_is_newest_first_and_a_waiting_move_stays_outside_the_fold(self):
        got = self.run_page("""show();
          const lines = id => inRow(id, "tfbody").map(b => b.children.map(c => c.textContent));
          return [folds("gone")[0][0], lines("gone")[0], textsOf("wait", "dwait"), folds("wait").map(f => f[0]),
            when(T1), full(T0), full(T1)];""")
        label, lines, waiting, wait_folds, w1, f0, f1 = got
        self.assertEqual(label, "Moved 2 times, last " + w1.replace("\n", ", "))
        self.assertEqual(lines[:2], ["two → three, " + f1, "one → two, " + f0])
        self.assertIn("one → two, " + f1 + " (waiting)", waiting[0])
        self.assertIn("What happened?", waiting[0])
        self.assertEqual(wait_folds, ["Folder, session ID and times"])


ROWS = r"""
// the fake DOM has no attribute selectors: what drawMoves needs to change a row in place
document.querySelectorAll = s => s === "#main .row[data-k]" ? rows() : [];
FakeEl.prototype.replaceWith = function (n) { const p = this.parent; if (!p) return;
  p.children[p.children.indexOf(this)] = n; n.parent = p; };
"""


@unittest.skipUnless(NODE, "node is not installed")
class Folds(unittest.TestCase):
    def run_page(self, body):
        return run_page(SETUP + ROWS + body)

    def test_a_fold_is_closed_until_asked_for_and_then_stays_open(self):
        got = self.run_page("""show(); const out = [folds("gone")];
          press("gone", "Folder, session ID and times"); out.push(folds("gone"));
          press("gone", folds("gone")[0][0]); out.push(folds("gone").map(f => f[1]));
          redraw(); out.push(folds("gone").map(f => f[1]));
          await takeMoves({ computers: [], jobs: [], incoming: [] }); out.push(folds("gone").map(f => f[1]));
          showSnap(all()); out.push(folds("gone").map(f => f[1])); out.push(folds("park").map(f => f[1]));
          press("gone", "Folder, session ID and times"); redraw(); out.push(folds("gone").map(f => f[1]));
          return out;""")
        first, one, both, redrawn, moved, reread, other, shut = got
        self.assertEqual([f[1:] for f in first], [["false", True], ["false", True]])
        self.assertEqual([f[1:] for f in one], [["false", True], ["true", False]])
        self.assertEqual((both, redrawn, moved, reread), ((["true", "true"],) * 4))
        self.assertEqual(other, ["false"])                        # one row's fold opens no other row's
        self.assertEqual(shut, ["true", "false"])

    def test_a_fold_stays_open_over_a_reload_of_the_page(self):
        got = self.run_page("""show(); press("park", "Folder, session ID and times");
          savePageState(); openFold.clear(); restoreState(); redraw(); return folds("park").map(f => f[1]);""")
        self.assertEqual(got, ["true"])

    def test_a_refusal_is_never_folded(self):
        got = self.run_page("""showSnap(all());
          await takeMoves({ computers: [], incoming: [], jobs: [{ id: "ended", kind: "move", to: "two", to_id: "b",
            state: "refused", until: 0, problems: ["the folder is not clean"], take_back: false }] }); redraw();
          const hidden = [...rowFor("ended").walk()].filter(e => e.className.split(" ").includes("tfbody"))
            .flatMap(b => [...b.walk()].map(e => e.textContent)).join();
          return [textsOf("ended", "mvtx"), [...rowFor("ended").walk()].filter(e => e.tagName === "LI")
            .map(e => e.textContent), hidden.includes("not clean"), rowFor("ended").textContent.includes("not clean")];""")
        self.assertEqual(got, [["Not moved out to two:"], ["the folder is not clean"], False, True])

    def test_the_note_of_a_move_in_is_in_sight_with_its_close_button(self):
        got = self.run_page("""showSnap(all());
          await takeMoves({ computers: [], jobs: [{ id: "arr", kind: "in", to: "laptop one", to_id: "", state: "note",
            until: 0, problems: ["the old HANDOFF is kept in C:\\\\demo\\\\backup"], take_back: false, name: "it",
            at: T1, resume: "r", again: true, choices: [] }], incoming: [] }); redraw();
          return [textsOf("arr", "dnote"), [...inRow("arr", "dnote")[0].walk()].filter(e => e.tagName === "BUTTON")
            .map(e => e.textContent), inRow("arr", "tfbody").map(b => b.textContent).join().includes("HANDOFF is kept")];""")
        note, buttons, folded = got
        self.assertIn("the old HANDOFF is kept in C:\\demo\\backup", note[0])
        self.assertEqual((buttons, folded), (["Close"], False))

    def test_the_details_are_the_same_with_one_profile_and_with_none(self):
        got = self.run_page("""const dump = e => typeof e === "string" ? e : [e.className, e.title, e.children.map(dump)];
          const one = x => x ? Object.assign({ machine: "office laptop", profile: "" }, x) : x;
          const seen = () => rows().map(r => dump(inRow(r.dataset.k.split(":")[1], "detin")[0]));
          show(); const a = seen(); const d = all(); d.machine = "office laptop"; d.profiles = [];
          for (const k in d.groups) d.groups[k] = d.groups[k].map(one); showSnap(d);
          return [JSON.stringify(a) === JSON.stringify(seen()), a.length];""")
        self.assertTrue(got[0])
        self.assertGreater(got[1], 8)


if __name__ == "__main__":
    unittest.main()
