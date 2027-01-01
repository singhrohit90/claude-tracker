"""The "Moved out" section, Move out and the Incoming box of the sessions page, with the node harness of
test_page_settings.py (skipped without node).
Run: python -m unittest discover -s tests -p "test_move_page.py"
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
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
const stateOf = id => [...rowOf(id).walk()].find(e => e.className.split(" ").includes("sig")).textContent;
const classed = (id, c) => [...rowOf(id).walk()].filter(e => e.className.split(" ").includes(c));
// the move history of the opened row: the fold's label and lines, and what stays outside it
const movedOf = id => classed(id, "tfold").concat(classed(id, "dwait")).map(e => e.textContent)
  .filter(t => t.includes("→") || t.startsWith("Moved") || t.startsWith("Move history")).join();
const headOf = id => classed(id, "dh1").map(e => e.textContent).join();
const noteOf = id => classed(id, "dnote").length > 0;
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
return [box("movedbox").hidden, titles().filter(x => x.startsWith("Moved")), !!rowOf("acc"), stateOf("wait"),
  whenOf("wait"), box("counts").textContent.includes("Moved out")];""")
        self.assertEqual(got, [False, ["Moved out (1)"], False, "Waiting for another computer", "", True])

    def test_ticked_shows_all_with_history_as_text_and_no_resume(self):
        got = self.run_page("""showSnap(snap()); box("moved").checked = true; render();
const html = htmls(box("main")).join("");
return [titles().filter(x => x.startsWith("Moved")), [stateOf("acc"), whenOf("acc") === when(T1)],
  movedOf("acc"), kvOf("acc", "Resume"),
  buttonsOf("acc").filter(x => ["Copy resume command", "Dismiss"].includes(x)), text().includes("no saved conversation"),
  html.includes("<i>two") || html.includes("<b>one"), buttonsOf("here").includes("Dismiss")];""")
        titles, when, moved, resume, buttons, no_conversation, as_html, other = got
        self.assertEqual((titles, resume, buttons, no_conversation, as_html, other),
                         (["Moved out (2)"], None, [], False, False, True))
        self.assertEqual(when, ["Moved to <i>two</i>", True])
        self.assertIn("2 times", moved)
        self.assertIn("<b>one</b> → <i>two</i>", moved)

    def test_no_time_when_unknown(self):
        got = self.run_page("""const d = snap(); d.groups.moved[0].moved.at = ""; showSnap(d);
box("moved").checked = true; render(); return [stateOf("acc"), whenOf("acc")];""")
        self.assertEqual(got, ["Moved to <i>two</i>", ""])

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
polling = false; route("/api/status", () => Promise.resolve(answer(200, { available: true, sessions: {},
  moves: movesOf() })));   // the harness's first status request never answers
click("here", "<b>two</b>"); await settle(); await settle(); render();
const none = (await show(movesOf([], [])), click("here", "Move out"), render(), pick("here").textContent);
return [shown, asHtml, sent("/api/session-move-out"), none];})();""")
        self.assertEqual(got[:3], ["Move out to:<b>two</b>Cancel", False, [{"id": "here", "to": "b"}]])
        self.assertIn("No other computer yet", got[3])

    def test_what_a_waiting_row_says(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); const out = [];
for (const j of [jobOf("open"), jobOf("quiet", { until: Date.now() / 1000 + 107 }), jobOf("quiet"), jobOf("work")]) {
  await show(movesOf([j])); out.push([lineOf("here").textContent, buttonsOf("here").includes("Stop"),
    [...rowOf("here").walk()].some(e => e.tagName === "BUTTON" && e.textContent === "Move out" && !e.disabled)]); }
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
// the harness finds no rows with querySelectorAll, so a line that changed in place is drawn by render()
const inc = async (incoming, jobs) => { await takeMoves({ computers: [], jobs: jobs || [], incoming }); render(); };
const lines = () => [...box("main").walk()].filter(e => e.className.split(" ").includes("inc"));
const all = () => lines().flatMap(e => [e, ...e.walk()]);
const incText = () => lines().map(e => e.textContent).join("");
const incButtons = () => all().filter(e => e.tagName === "BUTTON").map(e => e.textContent);
const press = async text => { all().find(e => e.tagName === "BUTTON" && e.textContent === text).onclick(ev);
  await settle(); };
const sections = () => titles().filter(x => x.startsWith("Moved in"));
const rowsIn = () => [...box("main").walk()].filter(e => e.tagName === "SECTION").filter(x =>
  [...x.walk()].find(e => e.tagName === "H2").textContent.startsWith("Moved in")).flatMap(x =>
  [...x.walk()].filter(e => e.className.split(" ").includes("row")).map(e => e.dataset.k.split(":")[1]));
const arrived = (id, extra) => item(id, Object.assign({ resume: "claude -r " + id,
  arrived: { from: "<i>one</i>", at: T1 } }, extra || {}));
route("/api/session-move-look", () => Promise.resolve(answer(200, { ok: true, at: T1, sent: T0,
  lines: ["The offer has <b>arrived</b>", "The files are complete"] })));
route("/api/session-move-in", () => Promise.resolve(answer(200, { ok: true, message: "Moving in" })));
route("/api/sessions", () => Promise.resolve(answer(200, snap())));   // a job that is done reads the rows again
"""


@unittest.skipUnless(NODE, "node is not installed")
class MovedIn(unittest.TestCase):
    def run_page(self, body):
        return run_page(SETUP + MOVES + INCOMING + body)

    def test_the_section_is_first_and_there_only_with_rows(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); await inc([]); const none = sections();
await inc([offer()]); const one = [titles()[0], rowsIn(), stateOf("in1"), whenOf("in1") === when(T1), incButtons(),
  incText().includes("Arriving"), box("counts").textContent.includes("Moved in")];
const asHtml = htmls(box("main")).join("").includes("<b>it");
await inc([offer({ here: false })]); const arriving = [incText().includes("Arriving"), incButtons()];
await inc([]); return [none, one, asHtml, arriving, sections()];})();""")
        self.assertEqual(got, [[], ["Moved in (1)", ["in1"], "Waiting: move in from <i>one</i>", True, ["Move in", "Check now"],
                                    False, True], False, [True, ["Move in", "Check now"]], []])

    def test_on_its_way_waiting_for_the_files_and_the_sync_hint(self):
        got = self.run_page("""return (async () => {
const soon = new Date(Date.now() - 125000).toISOString(), old = new Date(Date.now() - 700000).toISOString();
showSnap(snap()); await inc([offer({ hub: true, here: false, at: soon })]);
const out = [[stateOf("in1"), rowsIn(), incButtons(), incText().includes("may be paused")]];
await inc([offer({ hub: true, here: false, at: soon })], [inJob("wait")]);
out.push([incText().includes("the files have not arrived yet (sent 2 min ago)"), incButtons()]);
await inc([offer({ here: false, at: old })], [inJob("wait")]);
out.push([stateOf("in1"), rowsIn(), incText().includes("may be paused")]);
return out;})();""")
        self.assertEqual(got, [["On its way from <i>one</i>", ["in1"], ["Move in", "Check now"], False],
                               [True, ["Stop", "Check now"]],
                               ["Waiting: move in from <i>one</i>", ["in1"], True]])

    def test_check_now_answers_in_the_row_as_text(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); await inc([offer()]); await press("Check now"); render();
const asHtml = htmls(box("main")).join("").includes("<b>arrived");
box("moved").checked = true; render();
return [sent("/api/session-move-look"), incText().includes("The offer has <b>arrived</b>. The files are complete. Sent "),
  incText().includes("Looked at "), asHtml, buttonsOf("wait").includes("Check now"),
  buttonsOf("acc").includes("Check now"), buttonsOf("here").includes("Check now")];})();""")
        self.assertEqual(got, [[{"id": "in1"}], True, True, False, True, False, False])

    def test_an_answer_of_check_now_goes_when_the_offer_has_changed(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); await inc([offer({ here: false })]); await press("Check now"); await settle();
await inc([offer({ here: false })]); const same = incText().includes("Looked at ");
await inc([offer()]); return [same, incText().includes("Looked at "), incButtons()];})();""")
        self.assertEqual(got, [True, False, ["Move in", "Check now"]])

    def test_from_move_in_to_the_resume_command(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); await inc([offer()]); await press("Move in"); const out = [sent("/api/session-move-in")];
await inc([offer()], [inJob("wait")]); out.push([incText().includes("waiting for the files"), incButtons()]);
await inc([offer()], [inJob("work")]); out.push([incText().includes("Moving in now"), incButtons()]);
await inc([], [inJob("note", { resume: "claude <resume>", problems: ["<u>changed</u>", "left"] })]);
out.push([incText().includes("Moved in from <i>one</i>"), stateOf("in1"), incText().includes("claude <resume>"), incButtons(),
  all().filter(e => e.tagName === "LI").length, htmls(box("main")).join("").includes("<u>")]);
await press("Close"); out.push(sent("/api/session-move-stop")); return out;})();""")
        self.assertEqual(got, [[{"id": "in1"}], [True, ["Stop", "Check now"]], [True, []],
                               [True, "Moved in from <i>one</i>", True, ["Copy resume command", "Close"], 2,
                                False], [{"id": "in1"}]])

    def test_a_refusal_the_choice_of_a_profile_and_an_offer_that_is_gone(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); await inc([offer()], [inJob("refused", { problems: ["a", "b"] })]);
const out = [[all().filter(e => e.tagName === "LI").length, incButtons()]];
await inc([offer()], [inJob("refused", { problems: ["x"], choices: ["<b>w</b>", "two"] })]); out.push(incButtons());
await press("two"); out.push(sent("/api/session-move-in"));
await inc([offer()], [inJob("refused", { problems: ["gone"], again: false })]); out.push(incButtons());
await inc([], [inJob("refused", { problems: ["gone"] })]); render(); out.push([incButtons(), rowsIn()]);
return out;})();""")
        self.assertEqual(got, [[2, ["Try again", "Close", ASK]], ["<b>w</b>", "two", "Close", ASK],
                               [{"id": "in1", "profile": "two"}], ["Close", ASK], [["Close", ASK], ["in1"]]])

    def test_one_row_at_every_moment_of_a_move_back(self):
        got = self.run_page("""return (async () => {
const d = snap(); showSnap(d); box("moved").checked = true; render();
const count = () => [...box("main").walk()].filter(e => e.className.split(" ").includes("row")
  && e.dataset.k === "session:acc").length;
const seen = [], look = () => { render(); seen.push([count(), rowsIn(), rowOf("acc").dataset.state]); };
await inc([offer({ id: "acc" })]); look();
await inc([offer({ id: "acc" })], [inJob("work", { id: "acc" })]); look();
d.groups.moved = d.groups.moved.filter(i => i.id !== "acc"); d.groups.notparked.push(arrived("acc")); showSnap(d);
route("/api/sessions", () => Promise.resolve(answer(200, d)));
await inc([offer({ id: "acc" })], [inJob("work", { id: "acc" })]); look();
await inc([], [inJob("note", { id: "acc", resume: "r" })]); look();
return seen;})();""")
        self.assertEqual(got, [[1, ["acc"], "incoming"], [1, ["acc"], "incoming"], [1, ["acc"], "incoming"],
                               [1, ["acc"], "exited"]])

    def test_an_arrived_row_is_listed_here_with_move_out_until_it_starts(self):
        got = self.run_page("""return (async () => {
const d = snap(); d.groups.parked = [arrived("p", { state: "parked", mark: "park", marked: T0,
  comments: [{ id: "c", at: T0, text: "<go> on" }] })]; d.groups.done = [arrived("d", { state: "done", mark: "done",
  marked: T0 })]; showSnap(d); await show(movesOf());
const out = [sections(), rowsIn(), stateOf("p"), whenOf("p") === when(T1), headOf("p"),
  headOf("d"), buttonsOf("p").includes("Move out"), buttonsOf("p").includes("Copy resume command"),
  isAborted(d.groups.parked[0]), isWaiting(d.groups.parked[0]), titles().filter(x => x.startsWith("Parked")),
  htmls(box("main")).join("").includes("<go>")];
box("q").value = "session d"; render(); out.push(rowsIn()); box("q").value = "";
hidden = ["session:p"]; render(); out.push(rowsIn()); hidden = [];
const ran = d.groups.parked.pop(); delete ran.arrived; ran.state = "running"; d.groups.running.push(ran);
showSnap(d); out.push(rowsIn()); return out;})();""")
        self.assertEqual(got, [["Moved in (2)"], ["p", "d"], "Moved in from <i>one</i>", True,
                               "Was parked on <i>one</i>: <go> on", "Was done on <i>one</i>", True, True, False, False,
                               ["Parked (0)"], False, ["d"], ["d"], ["d"]])

    def test_an_arrived_row_has_dismiss_whatever_its_state(self):
        got = self.run_page("""return (async () => {
const d = snap(); d.groups.parked = [arrived("p", { state: "parked", mark: "park", marked: T0 })];
d.groups.done = [arrived("d", { state: "done", mark: "done", marked: T0 }),
  item("old", { state: "done", mark: "done", marked: T0 })];
showSnap(d); box("done").checked = true; render();
const out = ["p", "d", "old"].map(id => buttonsOf(id).includes("Dismiss"));
const seen = []; confirm = m => { seen.push(m.includes("already marked done")); return false; };
for (const id of ["d", "p"]) { const b = [...rowOf(id).walk()].find(e => e.tagName === "BUTTON"
  && e.textContent === "Dismiss"); if (b) b.onclick(ev); }
await settle(); return [out, seen];})();""")
        self.assertEqual(got, [[True, True, False], [True, False]])

    def test_after_the_move_in_and_the_start_there_is_one_row_only(self):
        got = self.run_page("""return (async () => {
const note = inJob("note", { resume: "claude -r in1", problems: ["only <the> notes came along"] });
const count = () => [...box("main").walk()].filter(e => e.className.split(" ").includes("row")
  && e.dataset.k === "session:in1").length;
const look = () => [count(), rowsIn(), lines().length, noteOf("in1"), kvOf("in1", "Ended")];
const d = snap(); d.groups.notparked.push(arrived("in1", { end_reason: "moved_in" })); showSnap(d);
const out = [];
await inc([], [note]); out.push([...look(), kvOf("in1", "Moved in") !== null, buttonsOf("in1").includes("Close"),
  htmls(box("main")).join("").includes("<the>")]);
showSnap(d); out.push(look());   // the page loaded again, or a new server with the same jobs file
const i = d.groups.notparked.pop(); delete i.arrived; i.state = "running"; delete i.end_reason; delete i.end;
d.groups.running.push(i); showSnap(d); out.push(look());
d.groups.running.pop(); i.state = "exited"; i.end = T1; i.end_reason = "prompt_input_exit"; d.groups.notparked.push(i);
showSnap(d); out.push(look().slice(0, 4));
return out;})();""")
        self.assertEqual(got, [[1, ["in1"], 0, True, None, True, True, False], [1, ["in1"], 0, True, None],
                               [1, [], 0, False, None], [1, [], 0, False]])

    def test_no_started_time_until_it_is_started_here(self):
        got = self.run_page("""return (async () => {
const d = snap(); d.groups.notparked.push(arrived("in1", { end_reason: "moved_in" })); showSnap(d);
const out = [[kvOf("in1", "Started"), kvOf("in1", "Moved in") !== null]];
const i = d.groups.notparked[d.groups.notparked.length - 1]; delete i.arrived; i.end_reason = "prompt_input_exit";
showSnap(d); out.push([kvOf("in1", "Started") !== null]); return out;})();""")
        self.assertEqual(got, [[None, True], [True]])

    def test_the_time_follows_the_region(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); setRegion(""); await inc([offer()]); timeFmt = "clock";
Date.now = () => Date.parse(T1) + 1000; render(); const utc = whenOf("in1") === clock(T1);
apply(Object.assign(snap(), { timezone: "Asia/Singapore" })); render();
return [utc, ZONE, whenOf("in1") === clock(T1)];})();""")
        self.assertEqual(got, [True, "Asia/Singapore", True])

    def test_a_job_of_a_row_that_is_here_takes_that_row(self):
        got = self.run_page("""return (async () => {
showSnap(snap()); await inc([offer({ id: "here" })], [inJob("wait", { id: "here" })]); render();
return [rowsIn(), buttonsOf("here").includes("Move out"), buttonsOf("here").includes("Dismiss")];})();""")
        self.assertEqual(got, [["here"], False, False])


if __name__ == "__main__":
    unittest.main()
