""""Move to <profile>" on the sessions page: the buttons, the panel of notices, the line under a row and the words
"Moved to" and "Moved from", with the node harness of test_page_settings.py (skipped without node).
Run: python -m unittest discover -s tests -p "test_page_switch.py"
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_page_settings import NODE, run_page  # noqa: E402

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
return rows.map(r => [r.id, has("Move to work", r.id), has("Move out", r.id)]).filter(x => theRow(x[0]));""")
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
go.onclick(ev); await settle(); render();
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

    def test_ready_gives_the_steps_and_take_back_sends_id_and_profile(self):
        got = self.run_page("""
showSnap(snap()); await show([jobOf("ready", { resume: "claude --resume x", problems: ["Memory notes copied: 1."] })]);
const steps = [...line().walk()].filter(e => e.tagName === "LI").map(e => e.textContent);
await click("Take back");
return [lineText(), steps, [...line().walk()].filter(e => e.tagName === "CODE").map(e => e.textContent),
  has("Copy command"), has("Move to work"), sent("/api/profile-move-stop")];""")
        text, steps, code, copy, offered, bodies = got
        self.assertTrue(text.startswith("Moving to work: ready. Do this:"))
        self.assertEqual(steps[0], "Copy and run this in PowerShell: claude --resume xCopy command")
        self.assertIn('"This session belongs to another account" choose "Copy to …"', steps[1])
        self.assertIn("Nothing more", steps[2])
        self.assertEqual(steps[3], "Memory notes copied: 1.")
        self.assertEqual((code, copy, offered, bodies), (["claude --resume x"], True, False,
                                                         [{"id": "here", "profile": "per"}]))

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
return [lineText("new"), has("Move to work", "new")];""")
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
showSnap(snap()); route("/api/sessions", () => Promise.resolve(answer(200, snap()))); await show([]);
open.add(rowKey(theRow().item));
const copies = () => all().filter(e => e.tagName === "BUTTON" && /copy.*command/i.test(
  e.textContent + " " + (e.getAttribute("aria-label") || ""))).map(e => [e.textContent, e.classList.contains("primary")]);
redraw(); const before = copies();
await show([jobOf("ready", { resume: "claude --resume x" })]); const during = copies();
await show([]); const after = copies();
return [before, during, after];""")
        before, during, after = got
        self.assertEqual(before, [["", False], ["Copy resume command", True]])
        self.assertEqual(during, [["Copy command", True]])
        self.assertEqual(after, before)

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
