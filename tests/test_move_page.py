"""The "Moved out" section of the sessions page, with the node harness of test_page_settings.py (skipped without node).
Run: python -m unittest discover -s tests -p "test_move_page.py"
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_page_settings import NODE, run_page  # noqa: E402

SETUP = r"""
const gone = (id, accepted, to, extra) => item(id, Object.assign({ state: "moved", resume: "", no_conversation: false,
  moved: { to, at: accepted ? T1 : "", accepted }, move_count: accepted ? 2 : 0,
  moves: [{ from: "<b>one</b>", to, at: T0, accepted, back: false }] }, extra || {}));
const snap = () => snapOf({ moves: true, groups: { running: [], parked: [], notparked: [item("here", { resume: "r" })],
  done: [], moved: [gone("acc", true, "<i>two</i>"), gone("wait", false, "")] } });
const text = () => box("main").textContent;
const titles = () => [...box("main").walk()].filter(e => e.tagName === "H2").map(e => e.textContent);
const buttonsOf = id => [...rowOf(id).walk()].filter(e => e.tagName === "BUTTON").map(e => e.textContent);
"""


@unittest.skipUnless(NODE, "node is not installed")
class MovedOut(unittest.TestCase):
    def run_page(self, body):
        return run_page(SETUP + body)

    def test_nothing_without_session_move(self):
        got = self.run_page("""showSnap(snapOf()); box("moved").checked = true; render();
return [box("movedbox").hidden, titles().filter(x => x.startsWith("Moved")), box("counts").textContent.includes("Moved")];""")
        self.assertEqual(got, [True, [], False])

    def test_unticked_shows_only_the_moves_nobody_accepted(self):
        got = self.run_page("""showSnap(snap());
return [box("movedbox").hidden, titles().filter(x => x.startsWith("Moved")), !!rowOf("acc"), whenOf("wait"),
  box("counts").textContent.includes("Moved out")];""")
        self.assertEqual(got, [False, ["Moved out (1)"], False, "Moved out, waiting for another computer", True])

    def test_ticked_shows_all_with_history_as_text_and_no_resume(self):
        got = self.run_page("""showSnap(snap()); box("moved").checked = true; render();
const html = htmls(box("main")).join("");
return [titles().filter(x => x.startsWith("Moved")), whenOf("acc"), kvOf("acc", "Moved"), kvOf("acc", "Resume"),
  buttonsOf("acc").filter(x => ["Copy resume command", "Dismiss"].includes(x)), text().includes("no saved conversation"),
  html.includes("<i>two") || html.includes("<b>one"), buttonsOf("here").includes("Dismiss")];""")
        titles, when, moved, resume, buttons, no_conversation, as_html, other = got
        self.assertEqual((titles, resume, buttons, no_conversation, as_html, other),
                         (["Moved out (2)"], None, [], False, False, True))
        self.assertTrue(when.startswith("Moved to <i>two</i>, "), when)
        self.assertIn("2 times", moved)
        self.assertIn("<b>one</b> → <i>two</i>", moved)

    def test_no_time_when_unknown(self):
        got = self.run_page("""const d = snap(); d.groups.moved[0].moved.at = ""; showSnap(d);
box("moved").checked = true; render(); return whenOf("acc");""")
        self.assertEqual(got, "Moved to <i>two</i>")

    def test_the_tick_is_kept_over_a_reload(self):
        got = self.run_page("""box("moved").checked = true; savePageState(); box("moved").checked = false;
restoreState(); return box("moved").checked;""")
        self.assertTrue(got)


if __name__ == "__main__":
    unittest.main()
