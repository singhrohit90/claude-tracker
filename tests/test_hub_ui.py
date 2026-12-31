"""Header grouping, Sync now in Settings, the immediate sidebar hub line and the hub's Refresh. Page scenarios run
under node with the fake DOM of test_page_setup; the hub's Machines list runs on the page server of
test_web_setup_hub (temp folders only)."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import os
import re
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import test_page_setup as ps  # noqa: E402
import test_web_setup_hub as sh  # noqa: E402

# a sending laptop: routes whose answers change with `state`, and helpers reading both places
SENDER = r"""
let hubsNow = [], lastOk = null;
const entry = () => ({ address: "http://office-laptop:47321", host: "office-laptop", state: "sending",
  last_ok: lastOk, error: null, valid_until: null });
const live = () => route("/api/setup", () => Promise.resolve(answer(200, setupOf({}, hubsNow.length ? [entry()] : []))));
route("/api/sessions", () => Promise.resolve(answer(200, snapOf(hubsNow.length ?
  { hubs: [{ host: "office-laptop", last_ok: lastOk, error: null, token: true }] } : {}))));
const side = () => ({ hidden: box("sync").hidden, lines: box("hubinfo").children.map(e => e.textContent) });
const join = async () => { route("/api/hub/join", () => { hubsNow = [1]; return Promise.resolve(answer(200,
  { ok: true, message: "joined", host: "office-laptop", address: "http://office-laptop:47321" })); });
  field("Hub address").value = "office-laptop"; await btn("Join hub").onclick(ev); await settle(); };
"""


@unittest.skipUnless(__import__("shutil").which("node"), "node not installed")
class SendingLaptop(unittest.TestCase):
    def test_the_sidebar_hub_line_appears_at_once_after_join_and_goes_after_leave(self):
        r = ps.run_page(SENDER + r"""
globalThis.confirm = () => true;
showSnap(snapOf()); await openScreen(setupOf()); live();
const before = side();
await join();
const joined = side();
route("/api/hub/leave", () => { hubsNow = []; return Promise.resolve(answer(200, { ok: true, message: "left" })); });
await btn("Leave hub").onclick(ev); await settle();
return { before, joined, left: side() };
""")
        self.assertIs(r["before"]["hidden"], True)
        self.assertEqual(r["joined"], {"hidden": False, "lines": ["office-laptop: no contact yet"]})
        self.assertIs(r["left"]["hidden"], True)

    def test_sync_now_beside_leave_hub_sends_at_once_and_both_places_show_the_new_time(self):
        r = ps.run_page(SENDER + r"""
hubsNow = [1]; lastOk = ago_iso(600);
showSnap(snapOf({ hubs: [{ host: "office-laptop", last_ok: lastOk, error: null, token: true }] }));
await openScreen(setupOf({}, [entry()])); live();
const nm = names(), before = screen();
const dd = deferred(); route("/api/sync", () => dd.promise);
btn("Sync now").onclick(ev); await settle();
const busy = [btn("Syncing…") && btn("Syncing…").disabled, box("sync").disabled];
lastOk = ago_iso(1); dd.resolve(answer(200, { ok: true, hubs: [{ host: "office-laptop", ok: true, at: lastOk }] }));
await settle();
return { beside: nm.indexOf("Sync now") - nm.indexOf("Leave hub"), before, busy, after: screen(), side: side(),
  sent: posts("/api/sync").length, again: !!btn("Sync now") && !btn("Sync now").disabled };
""")
        self.assertEqual(r["beside"], 1)
        self.assertIn("last contact 10 min ago", r["before"])
        self.assertEqual(r["busy"], [True, True])
        self.assertIn("Sending to office-laptop, last contact just now", r["after"])
        self.assertEqual(r["side"]["lines"], ["office-laptop: sent just now"])
        self.assertIn("Sent to office-laptop", r["after"])
        self.assertNotIn("Sent to", r["before"])
        self.assertEqual(r["sent"], 1)
        self.assertIs(r["again"], True)


@unittest.skipUnless(__import__("shutil").which("node"), "node not installed")
class SidebarAndSettingsAgree(unittest.TestCase):
    """One hub, one moment, one age: the sidebar line and the Settings line."""

    def test_a_sidebar_line_drawn_earlier_is_redrawn_with_the_settings_line(self):
        r = ps.run_page(SENDER + r"""
hubsNow = [1]; lastOk = ago_iso(100);
const real = Date.now; Date.now = () => real() - 30000;   // the sidebar was drawn 30 s ago, at an age of 70 s
showSnap(snapOf({ hubs: [{ host: "office-laptop", last_ok: lastOk, error: null, token: true }] }));
const drawn = side().lines; Date.now = real;
await openScreen(setupOf({}, [entry()]));
return { drawn, side: side().lines, panel: screen() };
""")
        self.assertEqual(r["drawn"], ["office-laptop: last contact just now"])
        self.assertIn("Sending to office-laptop, last contact 2 min ago", r["panel"])
        self.assertEqual(r["side"], ["office-laptop: last contact 2 min ago"])

    def test_the_sidebar_takes_the_newer_contact_the_panel_read_first(self):
        r = ps.run_page(SENDER + r"""
hubsNow = [1];
showSnap(snapOf({ hubs: [{ host: "office-laptop", last_ok: ago_iso(600), error: null, token: true }] }));
lastOk = ago_iso(1);   // a send since the list was read
await openScreen(setupOf({}, [entry()]));
return { side: side().lines, panel: screen() };
""")
        self.assertIn("Sending to office-laptop, last contact just now", r["panel"])
        self.assertEqual(r["side"], ["office-laptop: last contact just now"])


@unittest.skipUnless(__import__("shutil").which("node"), "node not installed")
class HubScreenRefresh(unittest.TestCase):
    def test_refresh_beside_remove_reads_again_and_asks_no_machine_to_send(self):
        r = ps.run_page(r"""
const m = n => setupOf({ on: true, flag: true, machines: [{ label: "study-laptop", bound: true,
  last_contact: ago_iso(1), sessions: n }] });
showSnap(snapOf()); await openScreen(m(1));
route("/api/sessions", () => Promise.resolve(answer(200, snapOf())));
const nm = names(), before = screen();
serveSetup(m(2)); const n0 = posts("/api/sessions").length;
await btn("Refresh").onclick(ev); await settle();
return { beside: nm.indexOf("Refresh") - nm.indexOf("Remove"), before, after: screen(), toast: toastText(),
  reread: posts("/api/sessions").length - n0, asked: calls.filter(c => c[1] && c[1].method === "POST").map(c => c[0]) };
""")
        self.assertEqual(r["beside"], 1)
        self.assertIn("study-laptop, last contact just now, 1 session", r["before"])
        self.assertIn("study-laptop, last contact just now, 2 sessions", r["after"])
        self.assertEqual(r["toast"], "Showing what this hub has received")
        self.assertEqual(r["reread"], 1)
        self.assertEqual(r["asked"], [])


class HubMachinesList(sh.SetupCase):
    def test_the_machines_list_shows_a_heartbeat_before_the_store_file_does(self):
        tracker_web, th, tp = sh.tracker_web, sh.th, sh.tp
        tracker_web.HUB_ON = True
        token = th.add_machine("office laptop")[0]
        row = {"id": "s1"}
        doc = {"format": 1, "machine": {"id": "m-test-1", "label": "office laptop", "timezone": "UTC"},
               "version": "x", "areas": [], "rows": [row, row]}
        doc["sent"] = tp.utc_iso(time.time())
        now = time.time() - 30
        hub = tracker_web.HUB
        self.assertEqual(hub.receive("Bearer " + token, sh.wire(doc), "127.0.0.1", now=now)[0], 200)
        beat = tp.heartbeat_body(doc, sh.ts.snapshot_hash(doc), now)
        self.assertEqual(hub.receive("Bearer " + token, sh.wire(beat), "127.0.0.1", now=now + 20)[0], 204)
        self.assertEqual(th.machine_list()[0][0]["last_contact"], tp.utc_iso(now))   # the file is behind
        self.server()
        machine = self.setup()[1]["hub"]["machines"][0]
        self.assertEqual((machine["last_contact"], machine["sessions"], machine["version"]),
                         (tp.utc_iso(now + 20), 2, "x"))


class Header(unittest.TestCase):
    def test_the_header_controls_are_grouped_with_no_gap_on_both_pages(self):
        for name in ("tracker_page.html", "tracker_all.html"):
            with open(os.path.join(os.path.dirname(HERE), name), encoding="utf-8") as f:
                css = f.read()
            with self.subTest(page=name):
                self.assertRegex(css, r"(?m)^\.tools div\+div\{[^}]*justify-content:flex-end")
                self.assertIsNone(re.search(r"#settings\{[^}]*margin-left:auto", css))


if __name__ == "__main__":
    unittest.main()
