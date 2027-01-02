"""The update bar at the top of the list and the update lines of Settings > Server, with the node harness of
test_page_settings.py (skipped without node)."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_page_settings import NODE, run_page  # noqa: E402

SETUP = r"""
const URL_ = "https://github.com/some-owner/some-repo/releases/tag/v3.4.0";
const offer = extra => Object.assign({ tag: "v3.4.0", url: URL_, breaks: false, cannot: "", later: false }, extra || {});
const upd = extra => Object.assign({ running: "v3.3.0 build 2 (abc1234)", checked: "", checking: false, note: "",
  updating: "", offer: null, failed: null, done: "" }, extra || {});
let now = upd(), answers = [];
route("/api/status", () => Promise.resolve(answer(200, { available: true, sessions: {}, update: now })));
route("/api/update", opts => { const word = JSON.parse(opts.body).do;
  const a = answers.length ? answers.shift() : { code: 200, body: { ok: true, message: "" } };
  return Promise.resolve(answer(a.code, a.body)); });
const show = async u => { now = u; polling = false; await poll(); await settle(); };
const bar = () => box("update");
const barText = () => bar().hidden ? null : bar().textContent;
const barButtons = () => [...bar().walk()].filter(e => e.tagName === "BUTTON").map(e => e.textContent);
const press = async text => { [...bar().walk()].find(e => e.tagName === "BUTTON" && e.textContent === text).onclick(ev);
  await settle(); };
const links = root => [...root.walk()].filter(e => e.tagName === "A").map(e => [e.textContent, e.href, e.target, e.rel]);
const sent = () => posts("/api/update").map(c => JSON.parse(c[1].body).do);
showSnap(snapOf());
"""


@unittest.skipUnless(NODE, "node is not installed")
class Bar(unittest.TestCase):
    def run_page(self, body):
        return run_page(SETUP + "return (async () => {\n" + body + "\n})();")

    def test_nothing_without_a_release(self):
        got = self.run_page("await show(upd()); return barText();")
        self.assertIsNone(got)

    def test_the_offer(self):
        got = self.run_page("await show(upd({ offer: offer() })); return [barText(), barButtons(), links(bar())];")
        text, buttons, links = got
        self.assertIn("New software is available: v3.4.0 (this computer runs v3.3.0)", text)
        self.assertEqual(buttons, ["Update now", "Later"])
        self.assertEqual(links, [["What's new", "https://github.com/some-owner/some-repo/releases/tag/v3.4.0",
                                  "_blank", "noopener noreferrer"]])
        self.assertNotIn("together", text)

    def test_an_address_that_is_not_github_is_not_linked(self):
        got = self.run_page('await show(upd({ offer: offer({ url: "javascript:alert(1)" }) })); return links(bar());')
        self.assertEqual(got, [])

    def test_update_now_and_later_send_one_word(self):
        got = self.run_page("""
await show(upd({ offer: offer() })); await press("Update now"); await press("Later");
return [sent(), posts("/api/update").map(c => [c[1].method, c[1].headers["X-Tracker-Token"] !== undefined])];""")
        self.assertEqual(got, [["now", "later"], [["POST", True], ["POST", True]]])

    def test_later_hides_it(self):
        got = self.run_page("await show(upd({ offer: offer({ later: true }) })); return barText();")
        self.assertIsNone(got)

    def test_a_release_that_breaks_the_link_asks_twice(self):
        got = self.run_page("""
await show(upd({ offer: offer({ breaks: true }) })); const first = barText();
await press("Update now"); const asked = [barButtons(), sent()];
await press("Cancel"); const back = barButtons();
await press("Update now"); await press("Update this computer now");
return [first, asked, back, sent()];""")
        first, asked, back, sent = got
        self.assertIn("Update all your computers together:", first)
        self.assertEqual(asked, [["Update this computer now", "Cancel"], []])
        self.assertEqual(back, ["Update now", "Later"])
        self.assertEqual(sent, ["now-all"])

    def test_a_copy_that_may_not_update_says_what_to_do(self):
        got = self.run_page("""
await show(upd({ offer: offer({ cannot: "Not on branch main: <b>switch</b>." }) }));
const a = [barText(), barButtons(), htmls(bar())]; await press("Check now"); return [a, sent()];""")
        (text, buttons, html), sent = got
        self.assertIn("Not on branch main: <b>switch</b>.", text)
        self.assertEqual((buttons, "".join(html), sent), (["Check now", "Later"], "", ["check"]))

    def test_updating_failed_and_done(self):
        got = self.run_page("""
await show(upd({ updating: "v3.4.0", offer: offer() })); const a = [barText(), barButtons()];
await show(upd({ failed: { tag: "v3.4.0", reason: "install failed: x", url: URL_ }, offer: offer() }));
const b = [barText(), barButtons()];
await show(upd({ done: "v3.4.0", running: "v3.4.0" })); const c = [barText(), barButtons()];
await press("OK"); return [a, b, c, sent()];""")
        updating, failed, done, sent = got
        self.assertIn("Updating to v3.4.0…", updating[0])
        self.assertEqual(updating[1], [])
        self.assertIn("The update to v3.4.0 did not work: install failed: x", failed[0])
        self.assertIn("This computer runs v3.3.0.", failed[0])
        self.assertEqual(failed[1], ["Update now", "Later"])
        self.assertIn("Updated to v3.4.0. Restart open Claude Code sessions: they still use the old commands and tools.",
                      done[0])
        self.assertEqual((done[1], sent), (["OK"], ["later"]))

    def test_what_was_not_updated_is_said_with_the_done_word(self):
        got = self.run_page('await show(upd({ done: "v3.4.0", note_done: "Run: python tracker.py wsl-setup d u" }));'
                            ' return barText();')
        self.assertIn("Run: python tracker.py wsl-setup d u", got)

    def test_a_refusal_is_said(self):
        got = self.run_page("""
await show(upd({ offer: offer() }));
answers = [{ code: 409, body: { ok: false, message: "a backup is running" } }];
await press("Update now"); return [box("toast").textContent, barButtons()];""")
        self.assertEqual(got, ["a backup is running", ["Update now", "Later"]])

    def test_the_server_going_away_during_an_update_is_waited_for(self):
        got = self.run_page("""
await show(upd({ updating: "v3.4.0" }));
route("/api/status", () => Promise.reject(new TypeError("gone"))); polling = false; await poll(); await settle();
return [stopped, box("banner").textContent];""")
        self.assertEqual(got, [True, "Updating to v3.4.0… this page reloads when it is back."])

    def test_settings_server_lines(self):
        got = self.run_page("""
serveSetup(setupOf()); serveConfig(cfgOf({}));
await show(upd({ checked: "2026-03-04T05:06:00+00:00", note: "You have the newest release." }));
await openSettingsPanel(); navBtn("Server").onclick(ev); await settle();
const sec = () => secBox("server"); const a = sec().textContent;
await show(upd({ offer: offer({ later: true, breaks: true }), note: "" })); const b = sec().textContent;
const names_ = [...sec().walk()].filter(e => e.tagName === "BUTTON").map(e => e.textContent);
[...sec().walk()].find(e => e.textContent === "Check now" && e.tagName === "BUTTON").onclick(ev); await settle();
return [a, b, names_, sent()];""")
        first, second, names, sent = got
        for part in ("Running version: v3.3.0 build 2 (abc1234)", "Last looked for a new release:",
                     "You have the newest release."):
            self.assertIn(part, first)
        self.assertIn("New software is available: v3.4.0", second)
        self.assertIn("Update all your computers together:", second)
        for name in ("Check now", "Update now", "Restart server"):
            self.assertIn(name, names)
        self.assertEqual(sent, ["check"])
        self.assertNotIn("automatically", first + second)

    def test_an_update_that_did_not_finish(self):
        got = self.run_page("await show(upd({ offer: offer({ finish: true }) })); return [barText(), barButtons()];")
        text, buttons = got
        self.assertIn("The update to v3.4.0 did not finish", text)
        self.assertNotIn("this computer runs", text)
        self.assertNotIn("New software is available", text)
        self.assertEqual(buttons, ["Finish update", "Later"])

    def test_a_failure_that_can_be_finished(self):
        got = self.run_page("await show(upd({ offer: offer({ finish: true }), failed: { tag: 'v3.4.0', url: '',"
                            " reason: 'it stopped during the step install.' } })); return [barText(), barButtons()];")
        text, buttons = got
        self.assertIn("The update to v3.4.0 did not finish: it stopped during the step install.", text)
        self.assertNotIn("did not work", text)
        self.assertNotIn("this computer runs", text.lower())
        self.assertEqual(buttons, ["Finish update", "Later"])

    def test_a_newer_release_keeps_its_buttons_beside_a_failure(self):
        got = self.run_page("await show(upd({ offer: offer({ tag: 'v3.5.0' }), failed: { tag: 'v3.4.0', url: '',"
                            " reason: 'it stopped.' } })); return [barText(), barButtons()];")
        text, buttons = got
        self.assertIn("The update to v3.4.0 did not work: it stopped.", text)
        self.assertIn("New software is available: v3.5.0", text)
        self.assertEqual(buttons, ["Update now", "Later"])


if __name__ == "__main__":
    unittest.main()
