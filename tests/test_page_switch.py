""""Move to <profile>" on the sessions page: the buttons, the panel of notices, the line under a row and the words
"Moved to" and "Moved from", with the node harness of test_page_settings.py (skipped without node).
Run: python -m unittest discover -s tests -p "test_page_switch.py"
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_page_settings import NODE, run_page  # noqa: E402
from tracker_switch import COST, COST_LONG  # noqa: E402

SETUP = r"""
const per = (id, extra) => item(id, Object.assign({ profile: "per", resume: "r" }, extra || {}));
const snap = (rows, extra) => snapOf(Object.assign({ profiles: ["per", "work"], machine: "pc",
  groups: { running: [], parked: [], notparked: rows || [per("here")], done: [] } }, extra || {}));
const rowsBy = (id, profile) => [...box("main").walk()].filter(e => e.dataset && e.dataset.k === "session:" + id &&
  e.classList.contains("row") && (!profile || e.item.profile === profile));
const theRow = (id, profile) => rowsBy(id || "here", profile)[0];
const all = (id, profile) => [...theRow(id, profile).walk()];
const button = (text, id, profile) => all(id, profile).find(e => e.tagName === "BUTTON" && e.textContent === text);
const byF = (end, id) => all(id).find(e => e.dataset && e.dataset.f && e.dataset.f.endsWith(end));
const panel = id => all(id).find(e => e.className === "swp");
const line = (id, profile) => all(id, profile).find(e => e.className.split(" ").includes("swl"));
const lineText = (id, profile) => line(id, profile) ? line(id, profile).textContent : null;
const has = (text, id, profile) => !!button(text, id, profile);
const can = (text, id) => has(text, id) && !button(text, id).disabled;
const click = async (text, id, profile) => { button(text, id, profile).onclick(ev); await settle(); render(); };
const tick = (end, on) => { const c = byF(end); c.checked = on; c.onchange(); };
const show = async jobs => { await takeSwitches(jobs); render(); };
const sent = path => posts(path).map(c => JSON.parse(c[1].body));
const LOOK = { ok: true, to: "work", name: "n", comes: { pin: true, comments: 2 }, memory: 3,
  not_usable: "<i>hidden reasoning</i>", stays: { text: "Connectors stay", artifacts: 1,
  skills: ["a", "b", "c", "d", "e", "f", "<b>g</b>"], commands: [], mcp: ["m"], plugins: [] },
  cost: ["first", "long"], privacy: "Check it", check: true };
const serveLook = extra => route("/api/profile-move-look", () => Promise.resolve(answer(200,
  Object.assign({}, LOOK, extra || {}))));
route("/api/profile-move", () => Promise.resolve(answer(200, { ok: true, message: "Moving to work" })));
route("/api/profile-move-stop", () => Promise.resolve(answer(200, { ok: true, message: "Stopped" })));
const jobOf = (state, extra) => Object.assign({ id: "here", profile: "per", to: "work", name: "n", state, until: 0,
  problems: [] }, extra || {});
// "here" as the server lists it once it is copied (accepted false) or goes on as "new" in work (accepted true)
const away = (accepted, extra) => per("here", Object.assign({ name: "n", state: "moved", resume: "",
  moved: { to: "work", at: T1, accepted, profile: "per", id: "here", new_id: accepted ? "new" : "" } }, extra || {}));
const movedSnap = (rows, extra) => snap([], Object.assign({ moves: true,
  groups: { running: [], parked: [], notparked: [], done: [], moved: rows } }, extra || {}));
const ready = extra => jobOf("ready", Object.assign({ resume: "claude --resume x", at: T1, new_id: "" }, extra || {}));
const sections = () => box("main").children.filter(e => e.tagName === "SECTION").map(e => [
  e.children[0].textContent.replace(/\s*\(?\d.*$/, "").trim(),
  [...e.walk()].filter(r => r.classList.contains("row")).map(r => r.dataset.k.slice(8) + "|" + r.item.profile)])
  .filter(s => s[1].length);
// the rows read again are the rows on screen, unless a test serves others
route("/api/sessions", () => Promise.resolve(answer(200, data)));
const shownButtons = (id, profile) => all(id, profile).filter(e => e.tagName === "BUTTON" && e.textContent &&
  !/^(📌|🙈|👁|🔕|🔔)$/u.test(e.textContent) && e.className !== "tfb" && e.textContent !== "Add comment")
  .map(e => e.textContent);
const stateOf = (id, profile) => all(id, profile).find(e => e.className.split(" ").includes("sig")).textContent;
const detail = (id, profile) => all(id, profile).filter(e => e.className === "dht")[0].textContent;
const movedBox = on => { box("moved").checked = on; redraw(); };
const status = (switches, moves) => { polling = false; route("/api/status", () => Promise.resolve(answer(200,
  { available: true, sessions: {}, switches, moves: moves || null }))); };
"""


@unittest.skipUnless(NODE, "node is not installed")
class Switch(unittest.TestCase):
    def run_page(self, body):
        return run_page(SETUP + "return (async () => {\n" + body + "\n})();")

    def test_offered_only_with_the_status_and_a_second_profile(self):
        got = self.run_page("""
showSnap(snap()); const before = has("Move to work"); await show([]); const with_ = has("Move to work");
const own = has("Move to per"); showSnap(snap(null, { profiles: [] })); const one = has("Move to work");
return [before, with_, own, one];""")
        self.assertEqual(got, [False, True, False, False])

    def test_which_rows_are_offered(self):
        got = self.run_page("""
const rows = [per("here"), per("auto", { headless: true }), per("empty", { no_conversation: true, resume: "" }),
  per("away", { state: "moved", moved: { to: "x" } }), per("other", { machine: "laptop" }), per("ubuntu", { host: "wsl" }),
  per("busy"), per("packing"), per("was"), per("live", { state: "running" })];
showSnap(snap(rows, { wsl: true })); box("moved").checked = true;
await takeMoves({ computers: [{ id: "b", label: "two" }], jobs: [{ id: "packing", kind: "move", to: "two",
  state: "open", problems: [] }] });
await show([jobOf("open", { id: "busy" }), jobOf("refused", { id: "was", problems: ["x"] })]);
return rows.map(r => [r.id, can("Move to work", r.id), can("Move out", r.id)]).filter(x => theRow(x[0]));""")
        offered = {i: (to, out) for i, to, out in got}
        self.assertEqual([i for i, (to, _) in offered.items() if to], ["here", "was", "live"])
        self.assertEqual((offered["busy"], offered["here"][1], offered["was"][1]), ((False, False), True, True))

    def test_the_panel_says_looking_then_the_notices_as_text(self):
        got = self.run_page("""
const wait = deferred(); route("/api/profile-move-look", () => wait.promise);
showSnap(snap()); await show([]); await click("Move to work"); const looking = panel().textContent;
const expanded = byF("|sw|work").getAttribute("aria-expanded");
wait.resolve(answer(200, LOOK)); await settle(); render();
return [looking, expanded, panel().textContent, htmls(panel()).join(""), sent("/api/profile-move-look")];""")
        looking, expanded, text, html, bodies = got
        self.assertEqual((looking, expanded, html), ("Move to workLooking…Cancel", "true", ""))
        self.assertEqual(bodies, [{"id": "here", "profile": "per", "to": "work"}])
        for part in ("Comes along", "The conversation, its name, the pin, 2 comments", "3 memory notes",
                     "Not usable there<i>hidden reasoning</i>", "Stays behind", "This session has 1 artifact",
                     "Skills work does not have: a, b, c, d, e and 2 more", "MCP servers work does not have: m",
                     "Costfirstlong", "PrivacyCheck it", "Tick the box under Privacy first"):
            self.assertIn(part, text)
        self.assertNotIn("Commands work", text)
        self.assertNotIn("<b>g</b>", text)

    def test_a_move_in_note_is_not_shown_on_a_row_that_went_to_another_profile(self):
        """The server keeps the note until Close; the row that moved on shows neither it nor a Moved in row."""
        got = self.run_page("""
const note = { id: "here", kind: "in", to: "laptop", to_id: "", state: "note", name: "n", at: T1, until: 0,
  problems: ["only its notes came along"], resume: "claude --resume here", choices: [] };
showSnap(movedSnap([away(true)], { groups: { running: [], parked: [], done: [], moved: [away(true)],
  notparked: [per("new", { profile: "work", name: "n2", switched_from: { from: "per", old_id: "here" } })] } }));
await takeMoves({ computers: [], jobs: [note], incoming: [] }); await show([]); movedBox(true);
open.add(rowKey(theRow("here", "per").item)); open.add(rowKey(theRow("new", "work").item)); redraw();
return [sections().map(s => s[0]), box("main").textContent];""")
        sections, text = got
        self.assertNotIn("Moved in", sections)
        for gone in ("Move in note", "only its notes came along", "claude --resume here"):
            self.assertNotIn(gone, text)

    def test_the_long_chat_line_is_in_the_profile_panel_only(self):
        """It is advice for another account; a move to another computer stays in the same one."""
        got = self.run_page("""
serveLook({ cost: [%s, %s] }); showSnap(snap()); await takeMoves({ computers: [{ id: "b", label: "two" }], jobs: [] });
await show([]); await click("Move to work"); const profile = panel().textContent;
await click("Move out"); const text = all().find(e => e.className === "mvpick").textContent;
return [profile, text];""" % (json.dumps(COST), json.dumps(COST_LONG)))
        profile, computer = got
        self.assertIn(COST_LONG, profile)
        self.assertEqual(computer, "Move out to:twoCancel")
        self.assertNotIn("long chat", computer)

    def test_more_names_open_and_close(self):
        got = self.run_page("""
serveLook(); showSnap(snap()); await show([]); await click("Move to work");
await click("and 2 more"); const open = panel().textContent; await click("show fewer");
return [open, panel().textContent];""")
        self.assertIn("a, b, c, d, e, f, <b>g</b>", got[0])
        self.assertIn("and 2 more", got[1])

    def test_ticks_are_kept_and_the_button_waits_for_the_privacy_box(self):
        got = self.run_page("""
serveLook(); showSnap(snap()); await show([]); await click("Move to work");
const go = () => byF("|swgo"), why = () => all().find(e => e.className === "swwhy");
const out = [[go().disabled, why().hidden]];
tick("|swmem", true); tick("|swcheck", true); out.push([go().disabled, why().hidden]);
render(); await show([jobOf("open", { id: "someone" })]); redraw();
out.push([byF("|swmem").checked, byF("|swcheck").checked, go().disabled, why().hidden]);
const wait = deferred(); route("/api/profile-move", () => wait.promise);
go().onclick(ev); await settle(); render();
out.push([go().disabled, go().textContent, byF("|swmem").disabled]);
wait.resolve(answer(409, { ok: false, message: "you hid this session: show it first" })); await settle(); render();
const alert = all().find(e => e.className === "swerr");
out.push([go().disabled, byF("|swmem").checked, byF("|swcheck").checked, alert.textContent, alert.getAttribute("role")]);
route("/api/profile-move", () => Promise.resolve(answer(200, { ok: true, message: "Moving to work" })));
go().onclick(ev); await settle(); render();
return out.concat([sent("/api/profile-move")]);""")
        first, ticked, kept, sending, failed, bodies = got
        self.assertEqual((first, ticked, kept), ([True, False], [False, True], [True, True, False, True]))
        self.assertEqual(sending, [True, "Moving…", True])
        self.assertEqual(failed, [False, True, True, "you hid this session: show it first", "alert"])
        self.assertEqual(bodies, [{"id": "here", "profile": "per", "to": "work", "memory": True, "checked": True}] * 2)

    def test_the_confirm_button_sends_and_the_panel_goes(self):
        got = self.run_page("""
serveLook({ check: false }); showSnap(snap()); await show([]); await click("Move to work");
const go = byF("|swgo"), out = [go.disabled, !!byF("|swcheck")];
status([jobOf("open")]); go.onclick(ev); await settle(); await settle(); render();
return out.concat([!!panel(), toastText(), sent("/api/profile-move")]);""")
        self.assertEqual(got, [False, False, False, "Moving to work",
                               [{"id": "here", "profile": "per", "to": "work", "memory": False, "checked": False}]])

    def test_a_refused_look_says_why_with_try_again_and_close(self):
        got = self.run_page("""
route("/api/profile-move-look", () => Promise.resolve(answer(409, { ok: false, message: "<i>why</i>" })));
showSnap(snap()); await show([]); await click("Move to work"); const text = panel().textContent;
serveLook(); await click("Try again"); const again = panel().textContent.includes("Comes along");
await click("Cancel"); const cancelled = !panel();
route("/api/profile-move-look", () => Promise.reject(new Error("x")));
await click("Move to work"); const down = panel().textContent; await click("Close");
return [text, again, cancelled, down, !!panel()];""")
        self.assertEqual(got, ["Move to work<i>why</i>Try againClose", True, True,
                               "Move to workPage server not reachableTry againClose", False])

    def test_escape_closes_the_panel(self):
        got = self.run_page("""
serveLook(); showSnap(snap()); await show([]); await click("Move to work");
panel().onkeydown({ key: "Escape", stopPropagation() {} }); render(); return !!panel();""")
        self.assertFalse(got)

    def test_what_a_waiting_row_says(self):
        got = self.run_page("""
showSnap(snap()); route("/api/sessions", () => Promise.resolve(answer(200, snap()))); const out = [];
for (const j of [jobOf("checking"), jobOf("open"), jobOf("quiet", { until: Date.now() / 1000 + 107 }), jobOf("work"),
  jobOf("lost"), jobOf("refused", { problems: ["one <i>"] }), jobOf("note", { problems: ["kept"] })]) {
  await show([j]); out.push([lineText(), has("Stop"), has("Close")]); }
return out;""")
        head = "Moving to work"
        self.assertEqual(got, [[head + ": checking…Stop", True, False],
                               [head + ": type /exit in its windowStop", True, False],
                               [head + " in 1:47Stop", True, False], [head + " now", False, False],
                               [head + ": the server restarted during it, looking at what was copied…", False, False],
                               ["Not moved to work:one <i>Close", False, True],
                               ["Moved to work. Note:keptClose", False, True]])

    def test_waiting_it_is_under_moved_out_with_take_back_only(self):
        got = self.run_page("""
showSnap(movedSnap([away(false)])); await takeMoves({ computers: [{ id: "b", label: "two" }], jobs: [] });
await show([ready()]); open.add(rowKey(theRow("here", "per").item)); redraw();
const out = [sections().map(s => s[0]), stateOf("here", "per"), shownButtons("here", "per"), box("movedbox").hidden];
route("/api/sessions", () => Promise.resolve(answer(200, movedSnap([away(false)]))));
await click("Take back", "here", "per");
return out.concat([sent("/api/profile-move-stop"), sent("/api/session-move-back")]);""")
        groups, state, shown, hidden_box, stop, back = got
        self.assertEqual(groups, ["Moved in", "Moved out"])
        self.assertEqual((state, shown, hidden_box), ("Waiting for work", ["Take back"], False))
        self.assertEqual((stop, back), ([{"id": "here", "profile": "per"}], []))

    def test_the_row_under_moved_in_carries_the_steps(self):
        got = self.run_page("""
showSnap(movedSnap([away(false)])); await show([ready({ problems: ["Memory notes copied: 1."] })]);
open.add(rowKey(theRow("here", "work").item)); redraw();
const steps = [...line("here", "work").walk()].filter(e => e.tagName === "LI").map(e => e.textContent);
return [sections(), stateOf("here", "work"), lineText("here", "work"), steps, shownButtons("here", "work"),
  all("here", "work").filter(e => e.tagName === "TEXTAREA").length];""")
        groups, state, text, steps, shown, boxes = got
        self.assertEqual(groups, [["Moved in", ["here|work"]], ["Moved out", ["here|per"]]])
        self.assertEqual(state, "Waiting: move in from per")
        self.assertTrue(text.startswith("Moving to work: ready. Do this:"), text)
        self.assertEqual(steps[0], "Copy and run this in PowerShell: claude --resume xCopy command")
        self.assertIn('"This session belongs to another account" choose "Copy to …"', steps[1])
        self.assertIn("Nothing more", steps[2])
        self.assertEqual(steps[3], "Memory notes copied: 1.")
        self.assertEqual((shown, boxes), (["Copy command"], 0))

    def test_the_moved_in_row_comes_and_goes_with_the_job(self):
        got = self.run_page("""
showSnap(snap()); let next = movedSnap([away(false)]);
route("/api/sessions", () => Promise.resolve(answer(200, next)));
await takeSwitches([jobOf("work")]); const a = sections().map(s => s[0]);
await takeSwitches([ready()]); const b = sections();
next = snap(); await takeSwitches([]); return [a, b, sections()];""")
        before, during, after = got
        self.assertEqual(before, ["Ended without /park or /close"])
        self.assertEqual(during, [["Moved in", ["here|work"]], ["Moved out", ["here|per"]]])
        self.assertEqual(after, [["Ended without /park or /close", ["here|per"]]])

    def test_accepted_only_with_the_tick_and_it_says_where_it_goes_on(self):
        got = self.run_page("""
showSnap(movedSnap([away(true)], { groups: { running: [], parked: [], done: [], moved: [away(true)],
  notparked: [per("new", { profile: "work", name: "n2", switched_from: { from: "per", old_id: "here" } })] } }));
await show([]); const off = sections().flatMap(s => s[1]); movedBox(true);
open.add(rowKey(theRow("here", "per").item)); redraw();
const b = away(true, { switched_from: { from: "work", old_id: "before" } });
showSnap(movedSnap([b])); open.add(rowKey(theRow("here", "per").item)); redraw(); const line2 = lineText("here", "per");
showSnap(movedSnap([away(true)], { groups: { running: [], parked: [], done: [], moved: [away(true)],
  notparked: [per("new", { profile: "work", name: "n2", switched_from: { from: "per", old_id: "here" } })] } }));
open.add(rowKey(theRow("here", "per").item)); redraw();
if (line2 !== null) return [line2];
return [off, sections().flatMap(s => s[1]), stateOf("here", "per"), shownButtons("here", "per"), detail("here", "per"),
  lineText("here", "per"), lineText("new", "work"), has("Move to per", "new", "work")];""")
        off, on, state, shown, head, own, new, back = got
        self.assertEqual((off, on), (["new|work"], ["new|work", "here|per"]))
        self.assertEqual((state, shown, own), ("Moved to work", [], None))
        self.assertIn("It goes on as n2 in work.", head)
        self.assertNotIn("two versions", head)
        self.assertEqual((new, back), ("Moved from per", True))

    def test_a_hidden_moved_original_is_in_the_hidden_view(self):
        got = self.run_page("""
hidden = ["session:here"]; showSnap(movedSnap([away(true)])); await show([]);
const off = sections().flatMap(s => s[1]);
showHidden = true; redraw(); return [off, sections().flatMap(s => s[1]), has("👁", "here", "per")];""")
        off, on, unhide = got
        self.assertEqual((off, on, unhide), ([], ["here|per"], True))

    def test_the_note_of_a_finished_move_is_on_the_new_row(self):
        got = self.run_page("""
const rows = extra => movedSnap([], { groups: { running: [], parked: [], done: [], moved: [away(true)],
  notparked: [per("new", { profile: "work", switched_from: { from: "per", old_id: "here" } })] } });
showSnap(rows()); movedBox(true);
await show([jobOf("note", { problems: ["kept"], new_id: "new" })]);
const out = [lineText("here", "per"), lineText("new", "work")]; await click("Close", "new", "work");
return out.concat([sent("/api/profile-move-stop")]);""")
        self.assertEqual(got, [None, "Moved from perNote:keptClose", [{"id": "here", "profile": "per"}]])

    def test_used_again_it_says_where_it_went_and_can_still_be_taken_back(self):
        got = self.run_page("""
showSnap(snap()); await show([ready()]);
return [sections().map(s => s[0]), lineText("here", "per"), has("Take back", "here", "per")];""")
        self.assertEqual(got, [["Moved in", "Ended without /park or /close"],
                               "Moving to work: not accepted yetTake back", True])

    def test_the_countdown_keeps_its_own_words(self):
        got = self.run_page("""
showSnap(snap()); const real = Date.now, start = real(); Date.now = () => start;
await show([jobOf("quiet", { until: start / 1000 + 107 })]);
const l = line(); document.querySelectorAll = () => [...box("main").walk()].filter(e => e.className === "mvtx");
const ticking = intervals.find(t => String(t.fn).includes("clock")).fn;
Date.now = () => start + 1000; ticking(); const first = l.textContent;
Date.now = () => start + 200000; ticking(); Date.now = real; return [first, l.textContent];""")
        self.assertEqual(got, ["Moving to work in 1:46Stop", "Moving to work nowStop"])

    def test_by_id_and_profile_and_after_clear(self):
        got = self.run_page("""
showSnap(snap([per("here"), per("here", { profile: "work" }), per("new", { prev: ["old"] })]));
await show([jobOf("open", { profile: "work", to: "per" }), jobOf("refused", { id: "old", problems: ["x"] })]);
await click("Close", "new");
return [lineText("here", "per"), lineText("here", "work"), has("Move to work", "here", "per"),
  sent("/api/profile-move-stop")];""")
        self.assertEqual(got, [None, "Moving to per: type /exit in its windowStop", True,
                               [{"id": "old", "profile": "per"}]])

    def test_of_two_jobs_for_a_row_the_newest_shows(self):
        got = self.run_page("""
showSnap(snap([per("new", { prev: ["old"] })]));
await show([jobOf("refused", { id: "old", problems: ["x"] }), jobOf("open", { id: "new" })]);
return [lineText("new"), can("Move to work", "new")];""")
        self.assertEqual(got, ["Moving to work: type /exit in its windowStop", False])

    def test_moved_to_and_from(self):
        got = self.run_page("""
showSnap(snap([per("here", { name: "n", switched_to: { to: "work", at: T1, new_id: "new" } }),
  per("new", { profile: "work", name: "later name", switched_from: { from: "per", old_id: "here" } })]));
await show([]);
const head = id => all(id).filter(e => e.className === "dht")[0].textContent;
return [lineText("here"), lineText("new"), head("here"), head("new")];""")
        went, came, old_head, new_head = got
        self.assertEqual((went, came), ("Moved to work", "Moved from per"))
        self.assertIn("It goes on as later name in work. Going on here too makes two versions.", old_head)
        self.assertNotIn("Moved from", new_head)   # the line under the row says it

    def test_while_ready_the_only_copy_button_is_the_one_of_step_1(self):
        got = self.run_page("""
showSnap(movedSnap([away(false)])); await show([ready()]);
for (const p of ["per", "work"]) open.add(rowKey(theRow("here", p).item)); redraw();
const copies = p => all("here", p).filter(e => e.tagName === "BUTTON" && /copy.*command/i.test(
  e.textContent + " " + (e.getAttribute("aria-label") || ""))).map(e => [e.textContent, e.classList.contains("primary")]);
return [copies("per"), copies("work")];""")
        self.assertEqual(got, [[], [["Copy command", True]]])

    def test_once_moved_the_originals_command_is_named_and_not_primary(self):
        got = self.run_page("""
showSnap(snap([per("here", { switched_to: { to: "work", at: T1, new_id: "new" } })])); await show([]);
const b = button("Copy resume command of the original");
return [!!b && b.classList.contains("primary"), !!b, has("Copy resume command")];""")
        self.assertEqual(got, [False, True, False])

    def test_the_status_of_the_other_profiles_session_of_one_id_is_not_shown(self):
        got = self.run_page("""
showSnap(snap([per("here"), per("here", { profile: "work" })])); await show([]);
live = { here: { status: "busy", profile: "work" } }; for (const p of ["per", "work"]) paint(theRow("here", p));
const sig = p => all("here", p).find(e => e.className.split(" ").includes("sig")).textContent;
return [sig("per"), sig("work")];""")
        self.assertNotEqual(got[0], "working")
        self.assertEqual(got[1], "working")

    def test_nor_does_that_status_make_the_row_wait_for_you(self):
        got = self.run_page("""
showSnap(snap([per("here"), per("here", { profile: "work" })])); await show([]);
live = { here: { status: "waiting", profile: "work" } };
return ["per", "work"].map(p => isWaiting(theRow("here", p).item));""")
        self.assertEqual(got, [False, True])

    def test_a_click_on_that_row_does_not_mark_the_other_ones_question_as_seen(self):
        got = self.run_page("""
showSnap(snap([per("here"), per("here", { profile: "work" })])); await show([]);
live = { here: { status: "idle", asks: "Go on?", profile: "work" } };
const line = p => all("here", p).find(e => e.className === "line");
const seenAfter = p => { line(p).onclick(ev); return seenAsk.here || ""; };
return [seenAfter("per"), seenAfter("work")];""")
        self.assertEqual(got, ["", "Go on?"])

        got = self.run_page("""
showSnap(snap(null, { switches_problem: "session-switches.json is <b>damaged</b>" })); diffWarnings();
return [box("diffwarn").textContent, htmls(box("diffwarn")).join("")];""")
        self.assertIn("session-switches.json is <b>damaged</b>", got[0])
        self.assertEqual(got[1], "")

    def test_the_rows_are_read_again_when_a_switch_is_over(self):
        got = self.run_page("""
showSnap(snap()); route("/api/sessions", () => Promise.resolve(answer(200, snap())));
const n = () => posts("/api/sessions").length;
await show([jobOf("ready", { resume: "c" })]); const a = n(); await show([]); const b = n();
await show([jobOf("open")]); await show([jobOf("note", { problems: ["p"] })]); const c = n();
await show([]); return [b - a, c - b, n() - c];""")
        self.assertEqual(got, [1, 1, 0])


if __name__ == "__main__":
    unittest.main()

OPEN = r"""
const label = e => (e.getAttribute("aria-label") || e.textContent).replace(/^[^A-Za-z]+(?=(Unh|H)ide$)/, "");
const HELD = ["Copy resume command", "Move out", "Move to work", "Hide", "Dismiss"];
// [label, title] of every disabled button of the row; "on": the held ones that can still be pressed
const off = (id, profile) => all(id, profile).filter(e => e.tagName === "BUTTON" && e.disabled).map(e => [label(e), e.title]);
const on = (id, profile) => all(id, profile).filter(e => e.tagName === "BUTTON" && !e.disabled && HELD.includes(label(e))).map(label);
const labels = (id, profile) => off(id, profile).map(x => x[0]).sort();
const why = (id, profile) => [...new Set(off(id, profile).map(x => x[1]))];
const computers = jobs => takeMoves({ computers: [{ id: "b", label: "two" }], jobs: jobs || [] });
const moveJob = (state, extra) => Object.assign({ id: "here", kind: "move", to: "two", to_id: "b", state, until: 0,
  problems: [] }, extra || {});
const begin = async () => { showSnap(snap()); await computers(); await show([]); };
"""


@unittest.skipUnless(NODE, "node is not installed")
class OpenMove(unittest.TestCase):
    """While a move is prepared or runs, the row offers nothing that would cross it: cancel or stop first."""

    def run_page(self, body):
        return run_page(SETUP + OPEN + "return (async () => {\n" + body + "\n})();")

    EVERY = ["Copy resume command", "Copy resume command", "Dismiss", "Hide", "Hide", "Move out", "Move to work"]

    def test_nothing_is_held_without_a_move(self):
        got = self.run_page("await begin(); return [off('here'), on('here').length];")
        self.assertEqual(got, [[], len(self.EVERY)])

    def test_the_open_panel_holds_the_others_until_cancel(self):
        got = self.run_page("""
serveLook({ check: false }); await begin(); await click("Move to work");
const open_ = [labels("here"), why("here"), on("here"), has("Add comment")];
await click("Cancel"); return [open_, off("here")];""")
        (held, titles, live, comment), after = got
        self.assertEqual(live, ["Move to work", "Move to work"])   # the toggle and the panel's own button
        self.assertEqual(held, [x for x in self.EVERY if x != "Move to work"])
        self.assertEqual((titles, comment, after), (["Cancel the move first"], True, []))

    def test_the_open_picker_holds_the_others_and_has_its_cancel(self):
        got = self.run_page("""
serveLook(); await begin(); await click("Move out");
const held = [labels("here"), why("here"), has("two"), has("Cancel")];
await click("Cancel"); return [held, off("here"), has("two")];""")
        (held, titles, two, cancel), after, still = got
        self.assertEqual(held, [x for x in self.EVERY if x != "Move out"])
        self.assertEqual((titles, two, cancel, after, still), (["Cancel the move first"], True, True, [], False))

    def test_while_the_panel_sends_nothing_can_look_like_a_cancel(self):
        got = self.run_page("""
serveLook({ check: false }); await begin(); await click("Move to work");
const wait = deferred(); route("/api/profile-move", () => wait.promise);
byF("|swgo").onclick(ev); await settle(); render();
const cancel = byF("|swno"), out = [cancel.disabled, on("here")];
panel().onkeydown(Object.assign({ key: "Escape" }, ev)); render(); out.push(!!panel());
status([jobOf("open")], { computers: [], jobs: [] });
wait.resolve(answer(200, { ok: true, message: "Moving to work" })); await settle(); await settle(); render();
out.push(!!panel(), on("here"), why("here"), !!byF("|swstop").disabled);
await show([jobOf("refused", { problems: ["x"] })]); out.push(off("here"));
return out;""")
        cancel_off, live, kept, gone, after, titles, stop_off, refused = got
        self.assertEqual((cancel_off, live, kept), (True, [], True))
        self.assertEqual((gone, after, titles, stop_off, refused),
                         (False, [], ["Stop the move first"], False, []))

    def test_while_the_picker_sends_its_buttons_are_off(self):
        got = self.run_page("""
await begin(); await click("Move out");
const wait = deferred(); route("/api/session-move-out", () => wait.promise);
button("two").onclick(ev); await settle(); render();
const out = [button("two").disabled, button("Cancel").disabled, on("here")];
status([], { computers: [], jobs: [moveJob("quiet")] });
wait.resolve(answer(200, { ok: true, message: "ok" })); await settle(); await settle(); render();
out.push(has("two"), on("here"), why("here"));
await computers([moveJob("refused", { problems: ["x"] })]); render(); out.push(off("here"));
return out;""")
        two, cancel, live, still, after, titles, refused = got
        self.assertEqual((two, cancel, live), (True, True, []))
        self.assertEqual((still, after, titles, refused), (False, [], ["Stop the move first"], []))

    def test_every_running_job_holds_them_and_a_stopped_one_lets_go(self):
        got = self.run_page("""
await begin(); const out = [];
for (const s of ["checking", "open", "quiet", "work", "lost"]) {
  await computers([moveJob(s)]); render(); out.push([labels("here"), why("here")]);
  await computers(); render();
  await show([jobOf(s)]); out.push([labels("here"), why("here")]); await show([]);
}
return [out, off("here")];""")
        out, after = got
        self.assertEqual(out, [[self.EVERY, ["Stop the move first"]]] * 10)
        self.assertEqual(after, [])

    def test_used_again_while_not_accepted_the_command_is_shown_but_off(self):
        got = self.run_page("""
await begin(); await show([ready()]);
return [labels("here", "per"), has("Take back", "here", "per"), !!button("Take back", "here", "per").disabled];""")
        self.assertEqual(got, [self.EVERY, True, False])

    def test_a_hidden_row_can_still_be_shown_again(self):
        got = self.run_page("""
serveLook(); await begin(); hidden = ["session:here"]; showHidden = true; await show([jobOf("open")]);
return all("here").filter(e => e.tagName === "BUTTON" && /Unhide/.test(label(e))).map(e => !!e.disabled);""")
        self.assertEqual(got, [False, False])

    def test_focus_goes_to_stop_when_the_button_it_was_on_is_off(self):
        got = self.run_page("""
await begin(); await show([jobOf("open")]);
const seen = [], row_ = theRow(), dead = all().find(e => e.tagName === "BUTTON" && e.disabled);
for (const e of all()) e.focus = () => seen.push(label(e));
row_.querySelectorAll = () => all().filter(e => e.tagName === "BUTTON");
refocus(row_, dead); return seen;""")
        self.assertEqual(got, ["Stop"])


@unittest.skipUnless(NODE, "node is not installed")
class Countdown(unittest.TestCase):
    def run_page(self, body):
        return run_page(SETUP + r"""
const span = () => [...box("main").walk()].find(e => e.className === "nextin"), said = () => span().textContent, real = Date.now.bind(Date);
const later = s => { const t = real() + s * 1000; Date.now = () => t; paintNext(); const v = said(); Date.now = real; return v; };
return (async () => {""" + body + "\n})();")

    def test_it_counts_to_the_next_refresh_and_starts_again(self):
        got = self.run_page("""
showSnap(snap()); await load(true); await settle();
const out = [later(0), later(1), later(29.5), later(31)];
const timers_ = () => intervals.filter(t => t.ms === 30000 && !cleared.includes(t.id));
const first = timers_().map(t => t.id);
await load(); await settle(); out.push(later(0), timers_().length, timers_()[0].id !== first[0]);
return out;""")
        pad = "\u2007"
        self.assertEqual(got, [" · refreshes in 30 s", " · refreshes in 29 s", " · refreshes in %s1 s" % pad,
                               " · refreshing…", " · refreshes in 30 s", 1, True])

    def test_while_loading_held_or_not_reachable(self):
        got = self.run_page("""
showSnap(snap()); await load(true); await settle();
const wait = deferred(); route("/api/sessions", () => wait.promise); const going = load(true); paintNext();
const out = [said()]; wait.resolve(answer(200, data)); await going; await settle();
pending = data; out.push(later(0)); pending = null;
route("/api/sessions", () => Promise.resolve(answer(500, {})));
await load(true); out.push(later(0)); await load(true); out.push(later(0));
route("/api/sessions", () => Promise.resolve(answer(200, data))); await load(true); await settle(); out.push(later(0));
data.reading = { done: 1, total: 2 }; out.push(later(0)); delete data.reading;
stopped = true; out.push(later(0));
return out;""")
        self.assertEqual(got, [" · refreshing…", " · refreshes in 30 s · list update held", " · refreshing…", "",
                               " · refreshes in 30 s",
                               " · refreshing…", ""])

    def test_the_footer_has_it_without_reading_it_out(self):
        got = self.run_page("""
showSnap(snap()); await load(true); await settle(); render(); const f = [...box("main").walk()].find(e => e.className === "foot");
const s = span();
return [f.children.includes(s), s.textContent, f.textContent.includes("every 30 s"), Object.keys(s.attrs || {})];""")
        self.assertEqual(got, [True, " · refreshes in 30 s", False, []])
