"""The "Moved out" section, Move out and the Incoming box of the sessions page, with the node harness of
test_page_settings.py (skipped without node).
Run: python -m unittest discover -s tests -p "test_move_page.py"
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_page_settings import NODE, run_page  # noqa: E402

ASK = "What happened?"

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


MOVES = r"""
const jobOf = (state, extra) => Object.assign({ id: "here", kind: "move", to: "<b>two</b>", to_id: "b", state,
  until: 0, problems: [], take_back: false }, extra || {});
const movesOf = (jobs, computers) => ({ computers: computers || [{ id: "b", label: "<b>two</b>" }], jobs: jobs || [] });
const lineOf = id => [...rowOf(id).walk()].find(e => e.className.split(" ").includes("mv"));
const pick = id => [...rowOf(id).walk()].find(e => e.className === "mvpick");
const click = (id, text) => [...rowOf(id).walk()].find(e => e.tagName === "BUTTON" && e.textContent === text).onclick(ev);
const show = async m => { await takeMoves(m); render(); };
route("/api/session-move-out", () => Promise.resolve(answer(200, { ok: true, message: "m" })));
route("/api/session-move-stop", () => Promise.resolve(answer(200, { ok: true, message: "s" })));
route("/api/session-move-back", () => Promise.resolve(answer(200, { ok: true, message: "t" })));
const sent = path => posts(path).map(c => JSON.parse(c[1].body));
"""


@unittest.skipUnless(NODE, "node is not installed")
class MoveOut(unittest.TestCase):
    def run_page(self, body):
        return run_page(SETUP + MOVES + body)

    def test_no_buttons_without_session_move(self):
        got = self.run_page("""return (async () => { showSnap(snap()); await show(null);
return [buttonsOf("here").includes("Move out"), buttonsOf("wait").includes("Take back")];})();""")
        self.assertEqual(got, [False, False])

    def test_which_rows_have_the_buttons(self):
        got = self.run_page("""return (async () => {
const d = snap(); d.groups.notparked.push(item("wsl", { host: "wsl" }), item("auto", { headless: true }),
  item("empty", { no_conversation: true, resume: "" })); d.wsl = true; showSnap(d); box("moved").checked = true;
await show(movesOf());
return [["here", "wsl", "auto", "empty", "acc"].map(id => buttonsOf(id).includes("Move out")),
  ["wait", "acc", "here"].map(id => buttonsOf(id).includes("Take back"))];})();""")
        self.assertEqual(got, [[True, False, False, False, False], [True, False, False]])

    def test_the_choice_stays_over_a_rebuild_and_sends_the_computer(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); await show(movesOf()); click("here", "Move out"); render(); render();
const shown = pick("here").textContent, asHtml = htmls(box("main")).join("").includes("<b>two");
click("here", "<b>two</b>"); await settle(); render();
const none = (await show(movesOf([], [])), click("here", "Move out"), render(), pick("here").textContent);
return [shown, asHtml, sent("/api/session-move-out"), none];})();""")
        self.assertEqual(got[:3], ["Move out to:<b>two</b>", False, [{"id": "here", "to": "b"}]])
        self.assertIn("No other computer yet", got[3])

    def test_what_a_waiting_row_says(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); const out = [];
for (const j of [jobOf("open"), jobOf("quiet", { until: Date.now() / 1000 + 107 }), jobOf("quiet"), jobOf("work")]) {
  await show(movesOf([j])); out.push([lineOf("here").textContent, buttonsOf("here").includes("Stop"),
    buttonsOf("here").includes("Move out")]); }
return out;})();""")
        to = "Moving out to <b>two</b>"
        self.assertEqual(got, [[to + ": type /exit in its windowStop", True, False], [to + " in 1:47Stop", True, False],
                               [to + " nowStop", True, False], [to + " now", False, False]])

    def test_the_exit_step_and_the_countdown_are_marked(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); const out = [], marked = c => [...lineOf("here").walk()].filter(e => e.className === c)
  .map(e => e.textContent);
await show(movesOf([jobOf("open")])); out.push([marked("mvdo"), marked("mvt"),
  [...lineOf("here").walk()].filter(e => e.tagName === "CODE").map(e => e.textContent)]);
const real = Date.now, start = real(); Date.now = () => start;
await show(movesOf([jobOf("quiet", { until: start / 1000 + 107 })]));
const line = lineOf("here"), clock = [...line.walk()].find(e => e.className === "mvt"); out.push(marked("mvt"));
document.querySelectorAll = () => [...box("main").walk()].filter(e => e.className === "mvtx");
const ticking = intervals.find(t => String(t.fn).includes("clock")).fn;
Date.now = () => start + 1000; ticking();
out.push([clock.textContent, lineOf("here") === line, [...line.walk()].includes(clock),
  line.textContent.includes("in 1:46"), htmls(box("main")).join("").includes("<b>two")]);
Date.now = () => start + 200000; ticking(); out.push([marked("mvt"), line.textContent]);
const said = [...line.walk()].some(e => e.getAttribute && (e.getAttribute("aria-live") || e.getAttribute("role")));
Date.now = real; return out.concat(said);})();""")
        self.assertEqual(got, [[["type /exit in its window"], [], ["/exit"]], ["1:47"],
                               ["1:46", True, True, True, False],
                               [[], "Moving out to <b>two</b> nowStop"], False])

    def test_a_refusal_lists_every_reason_with_try_again_and_close(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); await show(movesOf([jobOf("refused", { problems: ["one <i>", "two"] })]));
const text = lineOf("here").textContent, items = [...lineOf("here").walk()].filter(e => e.tagName === "LI").length;
click("here", "Try again"); await settle(); click("here", "Close"); await settle();
return [text, items, htmls(box("main")).join("").includes("<i>"), sent("/api/session-move-out"),
  sent("/api/session-move-stop")];})();""")
        self.assertEqual(got, ["Not moved out to <b>two</b>:one <i>twoTry againCloseWhat happened?", 2, False,
                               [{"id": "here", "to": "b"}], [{"id": "here"}]])

    def test_a_row_after_clear_shows_the_job_and_take_back_sends_the_row(self):
        got = self.run_page("""return (async () => {
const d = snap(); d.groups.notparked[0].prev = ["before"]; showSnap(d);
await show(movesOf([jobOf("open", { id: "before" })])); const line = lineOf("here").textContent;
click("here", "Stop"); click("wait", "Take back"); await settle();
return [line.includes("type /exit"), sent("/api/session-move-stop"), sent("/api/session-move-back")];})();""")
        self.assertEqual(got, [True, [{"id": "before"}], [{"id": "wait"}]])

    def test_the_rows_are_read_again_when_a_job_is_gone(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); await show(movesOf([jobOf("work")])); const before = posts("/api/sessions").length;
route("/api/sessions", () => Promise.resolve(answer(200, snap())));
await takeMoves(movesOf([])); const gone = posts("/api/sessions").length - before;
await takeMoves(movesOf([jobOf("work")])); await takeMoves(movesOf([jobOf("note", { problems: ["p"] })]));
return [gone, posts("/api/sessions").length - before - gone];})();""")
        self.assertEqual(got, [1, 1])

    def test_no_try_again_when_only_take_back_can_work_and_no_close_while_lost(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); await show(movesOf([jobOf("refused", { problems: ["x"], take_back: true })]));
const a = buttonsOf("here").filter(x => ["Try again", "Take back", "Close"].includes(x));
await show(movesOf([jobOf("lost")])); return [a, buttonsOf("here").filter(x => ["Stop", "Close"].includes(x))];})();""")
        self.assertEqual(got, [["Take back", "Close"], []])

    def test_what_happened_shows_the_answer_as_text_with_copy(self):
        got = self.run_page("""return (async () => {
route("/api/session-move-check", () => Promise.resolve(answer(200, { ok: true, answer: { where: "<i>here</i>",
  what: "w", now: "n", commands: ["python <x>", "second"] } })));
showSnap(snap()); box("moved").checked = true; render(); await show(movesOf());
const before = buttonsOf("acc").includes("What happened?"); click("acc", "What happened?"); await settle(); render();
const what = () => [...rowOf("acc").walk()].find(e => e.className === "what");
const shown = what().textContent, copies = buttonsOf("acc").filter(x => x.startsWith("Copy ") && x.includes("command")
  && x !== "Copy resume command"), asHtml = htmls(box("main")).join("").includes("<i>here");
await show(movesOf()); const kept = what().textContent === shown; click("acc", "Close answer"); render();
return [before, shown, copies, asHtml, kept, what().textContent, sent("/api/session-move-check"),
  buttonsOf("here").includes("What happened?")];})();""")
        before, shown, copies, as_html, kept, closed, sent, never_moved = got
        self.assertEqual((before, as_html, kept, closed, never_moved), (True, False, True, "What happened?", False))
        for part in ("Where: <i>here</i>", "What happened: w", "What to do: n", "python <x>", "second"):
            self.assertIn(part, shown)
        self.assertEqual(copies, ["Copy command", "Copy second command"])
        self.assertEqual(sent, [{"id": "acc"}])


INCOMING = r"""
const offer = (extra) => Object.assign({ id: "in1", name: "<b>it</b>", from: "<i>one</i>", at: T1, here: true },
  extra || {});
const inJob = (state, extra) => Object.assign({ id: "in1", kind: "in", to: "<i>one</i>", to_id: "", state, until: 0,
  problems: [], take_back: false, name: "<b>it</b>", at: T1, resume: "", again: true, choices: [] }, extra || {});
const inc = async (incoming, jobs) => { await takeMoves({ computers: [], jobs: jobs || [], incoming }); };
const all = () => [...box("incoming").walk()];
const incText = () => box("incoming").textContent;
const incButtons = () => all().filter(e => e.tagName === "BUTTON").map(e => e.textContent);
const press = async text => { all().find(e => e.tagName === "BUTTON" && e.textContent === text).onclick(ev);
  await settle(); };
route("/api/session-move-in", () => Promise.resolve(answer(200, { ok: true, message: "Moving in" })));
route("/api/sessions", () => Promise.resolve(answer(200, snap())));   // a job that is done reads the rows again
"""


@unittest.skipUnless(NODE, "node is not installed")
class Incoming(unittest.TestCase):
    def run_page(self, body):
        return run_page(SETUP + MOVES + INCOMING + body)

    def test_the_box_is_there_only_with_something_in_it_and_holds_text_only(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); await inc([]); const none = [box("incoming").hidden === true, incText()];
await inc([offer()]); const one = [box("incoming").hidden, incText().includes("<b>it</b>"),
  incText().includes("from <i>one</i>, moved out "), incText().includes("Arriving"), incButtons()];
const asHtml = htmls(box("incoming")).join("").includes("<b>it");
await inc([offer({ here: false })]); const arriving = [incText().includes("Arriving"), incButtons()];
await inc([]); return [none[1], one, asHtml, arriving, box("incoming").hidden, incText()];})();""")
        self.assertEqual(got, ["", [False, True, True, False, ["Move in"]], False, [True, ["Move in"]], True, ""])

    def test_from_move_in_to_the_resume_command(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); await inc([offer()]); await press("Move in"); const out = [sent("/api/session-move-in")];
await inc([offer()], [inJob("wait")]); out.push([incText().includes("waiting for the files"), incButtons()]);
await inc([offer()], [inJob("work")]); out.push([incText().includes("Moving in now"), incButtons()]);
await inc([], [inJob("note", { resume: "claude <resume>", problems: ["<u>changed</u>", "left"] })]);
out.push([incText().includes("Moved in from <i>one</i>"), incText().includes("claude <resume>"), incButtons(),
  all().filter(e => e.tagName === "LI").length, htmls(box("incoming")).join("").includes("<u>")]);
await press("Close"); out.push(sent("/api/session-move-stop")); return out;})();""")
        self.assertEqual(got, [[{"id": "in1"}], [True, ["Stop"]], [True, []],
                               [True, True, ["Copy resume command", "Close"], 2, False], [{"id": "in1"}]])

    def test_a_refusal_the_choice_of_a_profile_and_an_offer_that_is_gone(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); await inc([offer()], [inJob("refused", { problems: ["a", "b"] })]);
const out = [[all().filter(e => e.tagName === "LI").length, incButtons()]];
await inc([offer()], [inJob("refused", { problems: ["x"], choices: ["<b>w</b>", "two"] })]); out.push(incButtons());
await press("two"); out.push(sent("/api/session-move-in"));
await inc([offer()], [inJob("refused", { problems: ["gone"], again: false })]); out.push(incButtons());
await inc([], [inJob("refused", { problems: ["gone"] })]); out.push([incButtons(), incText().includes("<b>it</b>")]);
return out;})();""")
        self.assertEqual(got, [[2, ["Try again", "Close", ASK]], ["<b>w</b>", "two", "Close", ASK],
                               [{"id": "in1", "profile": "two"}], ["Close", ASK], [["Close", ASK], True]])

    def test_the_time_follows_the_region_that_comes_after_the_box(self):
        got = self.run_page("""return (async () => {
setRegion(""); await inc([offer()]); const utc = incText().includes(full(T1));
apply(Object.assign(snap(), { timezone: "Asia/Singapore" })); return [utc, ZONE, incText().includes(full(T1))];
})();""")
        self.assertEqual(got, [True, "Asia/Singapore", True])

    def test_its_job_is_in_no_row_and_the_row_keeps_its_buttons(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); await inc([offer({ id: "here" })], [inJob("wait", { id: "here" })]); render();
return [!!lineOf("here"), buttonsOf("here").includes("Move out")];})();""")
        self.assertEqual(got, [False, True])

    def test_a_rebuild_keeps_the_focus(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); await inc([offer()]); const old = all().find(e => e.tagName === "BUTTON"); let focused = "";
box("incoming").contains = () => true; document.activeElement = old;
box("incoming").querySelectorAll = () => all().filter(e => e.tagName === "BUTTON").map(b => {
  b.focus = () => { focused = b === old ? "old" : b.textContent; }; return b; });
await inc([offer({ here: false })]); return focused;})();""")
        self.assertEqual(got, "Move in")


if __name__ == "__main__":
    unittest.main()
