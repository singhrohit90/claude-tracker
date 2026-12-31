"""Issue #62 on the sessions page: what Dismiss asks, a comment change on a session listed twice or open in another
window, and finding a session by its ID.

Runs the page's script with the fake DOM of test_page_hubs.py. Reads only tracker_page.html and writes only into
temporary folders. All names are made up.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import unittest

import test_page_hubs as main

# The fake DOM has no attribute selectors: the three the page uses to change rows in place are added here.
ROWS = r"""
const rows = () => [...box("main").walk()].filter(e => e.classList.contains("row"));
const byKey = sel => { const m = /^#main \.row\[data-k="(.*)"\]$/.exec(sel); return m && rows().filter(r => r.dataset.k === m[1]); };
const one = document.querySelector.bind(document);
document.querySelector = s => { const r = byKey(s); return r ? r[0] || null : one(s); };
document.querySelectorAll = s => s === "#main .row[data-k]" ? rows() : byKey(s) || [];
const inside = FakeEl.prototype.querySelector;
FakeEl.prototype.querySelector = function (sel) { const m = /^\.line \.(\w+)$/.exec(sel);
  if (!m) return inside.call(this, sel); for (const e of this.walk()) if (e.classList.contains(m[1])) return e; return null; };
FakeEl.prototype.replaceWith = function (n) { const p = this.parent; if (!p) return;
  p.children[p.children.indexOf(this)] = n; n.parent = p; };
const inRow = (r, c) => [...r.walk()].filter(x => x.classList.contains(c));
const see = () => rows().map(r => [inRow(r, "env")[0].textContent, inRow(r, "cmt")[0].textContent,
  inRow(r, "tx").map(x => x.textContent)]);
const press = (r, tag, text) => [...r.walk()].find(e => e.tagName === tag && e.textContent === text);
const settle = async () => { for (let k = 0; k < 30; k++) await new Promise(done => queueMicrotask(done)); };
const C = { id: "c1", at: T0, text: "a note" };
const comments = list => route("/api/comment", () => Promise.resolve(answer(200, { ok: true, message: "done", comments: list })));
// one session ID in two folders: a WSL copy and a Windows profile copy
const twice = c => snapOf({ wsl: true, profiles: ["a", "b"], groups: { running: [], notparked: [], done: [], parked: [
  item("s1", { state: "parked", host: "wsl", comments: c }), item("s1", { state: "parked", profile: "b", comments: c })] } });
"""


@unittest.skipUnless(main.NODE, "node not installed")
class DismissQuestion(unittest.TestCase):
    def test_each_kind_of_row_is_told_what_dismiss_does(self):
        r = main.run_page(r"""
const seen = []; confirm = m => { seen.push(m); return false; };
await dismiss({ kind: "session", id: "s1" }, "my work");
await dismiss({ kind: "legacy", name: "old one", id: "" }, "old one");
await dismiss({ kind: "batch" }, "all 3 batch rows");
return { seen, posted: posts("/api/dismiss").length };""")
        session, legacy, batch = r["seen"]
        self.assertEqual(r["posted"], 0)
        for text in r["seen"]:
            self.assertTrue(text.startswith("Dismiss "), text)
            self.assertNotIn("Hide", text)
            self.assertIn("resume it and /park", text)
        self.assertIn("my work", session)
        self.assertIn('marks it done: it is listed again when "done" is ticked', session)
        # these two are not marked done: no tick shows them again
        for text in (legacy, batch):
            self.assertIn('for good: not listed under "done"', text)
        self.assertIn("old one", legacy)
        self.assertIn("all 3 batch rows", batch)


    def test_a_session_that_is_already_done_is_told_what_dismiss_still_does(self):
        r = main.run_page(r"""
const seen = []; confirm = m => { seen.push(m); return false; };
await dismiss({ kind: "session", id: "s1" }, "my work", true);
return seen;""")
        [text] = r
        self.assertTrue(text.startswith("Dismiss my work?"), text)
        self.assertIn("already marked done", text)
        self.assertIn("Moved in", text)
        self.assertNotIn("marks it done", text)
        self.assertIn("resume it and /park", text)


@unittest.skipUnless(main.NODE, "node not installed")
class SessionListedTwice(unittest.TestCase):
    """Both rows have the same key; each keeps its own details and both take the change."""

    def run_rows(self, body):
        return main.run_page(ROWS + body)

    def test_delete_on_either_row_clears_both(self):
        for n in (0, 1):
            r = self.run_rows("""showSnap(twice([C])); comments([]);
              press(rows()[%d], "BUTTON", "delete").onclick({ stopPropagation() {} }); await settle(); return see();""" % n)
            self.assertEqual(r, [["WSL", "", []], ["Windowsb", "", []]], n)

    def test_add_and_edit_show_on_both(self):
        r = self.run_rows("""showSnap(twice([])); const out = [];
          comments([C]); const ta = [...rows()[1].walk()].find(e => e.tagName === "TEXTAREA"); ta.value = C.text;
          press(rows()[1], "BUTTON", "Add comment").onclick(); await settle(); out.push(see());
          press(rows()[1], "BUTTON", "edit").onclick({ stopPropagation() {} }); await settle();
          comments([{ id: "c1", at: T0, text: "new words" }]);
          press(rows()[1], "BUTTON", "save").onclick({ stopPropagation() {} }); await settle(); out.push(see());
          return out;""")
        for seen, text in zip(r, ("a note", "new words")):
            self.assertEqual([x[0] for x in seen], ["WSL", "Windowsb"])
            self.assertEqual([x[2] for x in seen], [[text], [text]])

    def test_the_edit_box_takes_the_cursor_in_the_row_clicked(self):
        r = self.run_rows("""showSnap(twice([C])); let got = null;
          FakeEl.prototype.focus = function () { if (this.tagName === "TEXTAREA") got = this; };
          Object.defineProperty(FakeEl.prototype, "isConnected", { get() { return true; } });
          press(rows()[1], "BUTTON", "edit").onclick({ stopPropagation() {} }); await settle();
          return rows().map(row => [...row.walk()].includes(got));""")
        self.assertEqual(r, [False, True])


    def test_each_row_opens_and_shows_its_comments_on_its_own(self):
        r = self.run_rows("""showSnap(twice([]));
          const was = FakeEl.prototype.querySelector;   // "Add comment" puts the cursor in the box
          FakeEl.prototype.querySelector = function (s) { return s === ".cmts>textarea" ? { focus() {} } : was.call(this, s); };
          const line = n => inRow(rows()[n], "line")[0];
          const state = () => rows().map((r, n) => [r.classList.contains("open"),
            inRow(rows()[n], "cwrap")[0].classList.contains("on")]);
          const click = n => line(n).onclick({ detail: 1, stopPropagation() {} });
          const add = n => press(rows()[n], "BUTTON", "\\u{1F4AC} Add comment").onclick();
          const out = []; click(0); click(1); out.push(state()); add(0); add(1); out.push(state());
          redraw(); out.push(state()); click(0); out.push(state()); return out;""")
        both, shown = [[True, False], [True, False]], [[True, True], [True, True]]
        self.assertEqual(r, [both, shown, shown, [[False, True], [True, True]]])


    def test_a_held_update_leaves_each_rows_bubble_on_its_own_row(self):
        r = self.run_rows("""showSnap(twice([])); takeStatus(twice([C]));
          [...inRow(rows()[0], "cmt")[0].walk()].find(e => e.tagName === "BUTTON").onclick({ stopPropagation() {} });
          return rows().map(row => row.classList.contains("open"));""")
        self.assertEqual(r, [True, False])


@unittest.skipUnless(main.NODE, "node not installed")
class OtherWindow(unittest.TestCase):
    def test_a_change_is_announced_and_another_window_reads_the_list_again(self):
        page = main.page_text().replace(
            "const TOKEN=", "const __L={};window.addEventListener=(t,f)=>(__L[t]=__L[t]||[]).push(f);\nconst TOKEN=", 1)
        r = main.run_page(ROWS + """showSnap(twice([C])); comments([]);
          press(rows()[0], "BUTTON", "delete").onclick({ stopPropagation() {} }); await settle();
          const said = localStorage.getItem("cmtAt"), before = posts("/api/sessions").length;
          for (const f of __L.storage) f({ key: "cmtAt", newValue: said });
          return { said, read: posts("/api/sessions").length - before };""", page)
        self.assertTrue(r["said"])
        self.assertEqual(r["read"], 1)


@unittest.skipUnless(main.NODE, "node not installed")
class HiddenView(unittest.TestCase):
    def test_ticked_it_lists_only_the_hidden_rows_and_the_views_own_counts_stay(self):
        r = main.run_page(r"""
showSnap(snapOf({ groups: { running: [], notparked: [item("e1", { name: "ended" })],
  done: [item("d1", { name: "closed", state: "done" })],
  parked: [item("p1", { name: "kept", state: "parked" }), item("p2", { name: "away", state: "parked" })] } }));
setPin(data.groups.parked[0], true); setHidden(data.groups.parked[1], true);
const chips = id => box(id).children.filter(c => typeof c !== "string").map(c => c.textContent);
const tick = id => { const i = [...box(id).walk()].find(e => e.tagName === "INPUT"); i.checked = !i.checked; i.onchange(); };
const see = () => ({ names: allItems().map(i => i.name), counts: chips("counts"), pins: chips("pins"), hids: chips("hids") });
const out = [see()]; tick("hids"); out.push(see()); tick("pins"); out.push(see().names); tick("pins"); tick("hids");
out.push(see()); return out;""")
        before, only, both, after = r
        self.assertEqual(before["names"], ["kept", "ended"])
        self.assertEqual(only["names"], ["away"])
        self.assertEqual(both, [])                       # hidden and pinned: none
        self.assertEqual(after, before)
        self.assertEqual(only["counts"], ["All1", "Running0", "Parked1", "Ended without /park or /close0", "Done0"])
        for seen in (before, only):
            self.assertEqual((seen["pins"], seen["hids"]), (["\U0001F4CC Pinned1"], ["\U0001F648 Hidden1"]))

    def test_a_ticked_old_notion_state_can_still_be_unticked_after_its_last_row_goes(self):
        r = main.run_page(r"""
const old = { kind: "legacy", name: "old row", cwd: "C:\\demo", id: "", artifacts: [], repos: [] };
showSnap(snapOf({ legacy: [old] }));
const chip = () => [...box("counts").walk()].filter(e => e.tagName === "LABEL" && e.textContent.startsWith("Old Notion"));
const tick = () => { const i = [...chip()[0].walk()].find(e => e.tagName === "INPUT"); i.checked = !i.checked; i.onchange(); };
tick(); showSnap(snapOf()); const out = [chip().map(c => c.textContent)]; tick(); out.push(chip().length); return out;""")
        self.assertEqual(r, [["Old Notion rows0"], 0])


@unittest.skipUnless(main.NODE, "node not installed")
class FindById(unittest.TestCase):
    def test_the_start_of_an_id_or_of_an_earlier_one_finds_the_row(self):
        r = main.run_page(r"""
showSnap(snapOf({ groups: { running: [], notparked: [], done: [], parked: [
  item("3f9a1c22-aaaa", { name: "one", state: "parked", prev: ["77bd0000-cccc"] }),
  item("b0b0b0b0-dddd", { name: "two", state: "parked" })] },
  legacy: [{ kind: "legacy", name: "old", cwd: "C:\\demo\\x", id: "e5e50000-ffff", artifacts: [], repos: [] }] }));
return ["3f9a1c22-aaaa", " 3F9A ", "77bd0000-cccc", "77bd", "b0b0", "e5e5", "aaaa", "9a1c", "zzzz"].map(text => {
  box("q").value = text; return allItems().map(i => i.name); });""")
        self.assertEqual(r, [["one"], ["one"], ["one"], ["one"], ["two"], ["old"], [], [], []])


if __name__ == "__main__":
    unittest.main()
