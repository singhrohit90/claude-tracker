"""Time zone usability: the footers say whose zone each one is, a country or city finds its zone in the Region control,
and Region is reached through the Settings panel only.

Reuses the node harness of tests/test_page_tz.py (skipped without node); the rest reads files. It starts no server,
opens no socket and writes only into temporary folders, so it never touches ~/.claude.
Run: python -m unittest discover -s tests -p "test_page_region.py"
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import sys
import unittest
from unittest import mock

import test_page_all_tz as alltz
import test_page_tz as tz

sys.path.insert(0, tz.ROOT)
import tracker  # noqa: E402  (valid_timezone only: nothing is read or written)

OPEN = tz.PANEL_FX + r"""
route("/api/sessions", () => Promise.resolve(answer(200, panelSnap("UTC")))); await load(); await settle();
route("/api/timezone", o => Promise.resolve(okZone(JSON.parse(o.body).timezone)));
serveSetup(setupOf()); route("/api/config", () => new Promise(() => {}));
const item0 = menuItem("Settings"); item0.onclick(ev); await settle();
btn("Change Region", box("setmain")).onclick(ev);
"""


@unittest.skipUnless(tz.NODE, "node is not installed")
class Places(unittest.TestCase):
    def test_a_country_or_city_saves_its_zone(self):
        typed = {"India": "Asia/Kolkata", "kolkata": "Asia/Kolkata", "Calcutta": "Asia/Kolkata",
                 "Delhi": "Asia/Kolkata", " new delhi ": "Asia/Kolkata", "MUMBAI": "Asia/Kolkata",
                 "Bangalore": "Asia/Kolkata", "Nepal": "Asia/Kathmandu", "Kathmandu": "Asia/Kathmandu",
                 "Yangon": "Asia/Yangon", "Ho Chi Minh": "Asia/Ho_Chi_Minh", "Kyiv": "Europe/Kyiv",
                 "Beijing": "Asia/Shanghai", "Abu Dhabi": "Asia/Dubai", "San Francisco": "America/Los_Angeles",
                 "Dhaka": "Asia/Dhaka", "Tokyo": "Asia/Tokyo", "utc": "UTC",
                 "Europe/London": "Europe/London", "Asia/Calcutta": "Asia/Calcutta"}
        r = tz.run_page(OPEN + "const typed = " + json.dumps(list(typed)) + r""";
const out = [];
for (const t of typed) { const n = tzPosts().length; rf().value = t; await rbtn("Save").onclick(); await settle();
  out.push(tzPosts().length > n ? JSON.parse(tzPosts().pop()[1].body).timezone : regionBox().textContent); }
return out;
""", "Asia/Tokyo")
        for (t, want), got in zip(typed.items(), r):
            with self.subTest(typed=t):
                self.assertEqual(got, want)
                self.assertTrue(tracker.valid_timezone(got))

    def test_an_older_browser_gets_the_old_name(self):
        r = tz.run_page(OPEN + r"""
const F = Intl.DateTimeFormat;
Intl.DateTimeFormat = function (l, o) { if (o && o.timeZone === "Europe/Kyiv") throw new RangeError("unknown");
  return new F(l, o); };
rf().value = "Kyiv"; await rbtn("Save").onclick(); await settle();
Intl.DateTimeFormat = F;
return tzPosts().map(c => JSON.parse(c[1].body).timezone);
""", "Asia/Tokyo")
        self.assertEqual(r, ["Europe/Kiev"])

    def test_use_this_browsers_zone_saves_the_current_name_of_an_old_alias(self):
        want = {"Asia/Calcutta": "Asia/Kolkata", "Asia/Katmandu": "Asia/Kathmandu", "Asia/Rangoon": "Asia/Yangon",
                "Asia/Saigon": "Asia/Ho_Chi_Minh", "Europe/Kiev": "Europe/Kyiv", "Asia/Dacca": "Asia/Dhaka",
                "Europe/London": "Europe/London", "Asia/Kolkata": "Asia/Kolkata"}
        r = tz.run_page(OPEN + "const reported = " + json.dumps(list(want)) + r""";
const out = [], ro = Intl.DateTimeFormat.prototype.resolvedOptions;
for (const z of reported) { Intl.DateTimeFormat.prototype.resolvedOptions = function () { return { timeZone: z }; };
  const n = tzPosts().length; await rbtn("Use this browser's zone").onclick(); await settle();
  out.push(tzPosts().length > n ? JSON.parse(tzPosts().pop()[1].body).timezone : null); }
// a browser that does not know the current name keeps the one it reported
const F = Intl.DateTimeFormat;
F.prototype.resolvedOptions = function () { return { timeZone: "Europe/Kiev" }; };
Intl.DateTimeFormat = function (l, o) { if (o && o.timeZone === "Europe/Kyiv") throw new RangeError("unknown");
  return new F(l, o); };
Intl.DateTimeFormat.prototype = F.prototype;
await rbtn("Use this browser's zone").onclick(); await settle();
out.push(JSON.parse(tzPosts().pop()[1].body).timezone);
Intl.DateTimeFormat = F; F.prototype.resolvedOptions = ro;
return out;
""", "Asia/Tokyo")
        self.assertEqual(r, list(want.values()) + ["Europe/Kiev"])

    def test_the_list_carries_the_words_and_a_hint_says_to_type_them(self):
        r = tz.run_page(OPEN + r"""
const dl = [...regionBox().walk()].find(e => e.tagName === "DATALIST");
const opts = [...dl.walk()].filter(e => e.tagName === "OPTION").map(o => [o.value, o.label || o.attrs.label || ""]);
return { opts, text: regionBox().textContent };
""", "Asia/Tokyo")
        opts = dict(r["opts"])
        self.assertEqual(len(opts), len(r["opts"]), "a zone is listed twice")
        for word in ("India", "Kolkata", "Calcutta", "Delhi", "Mumbai", "Bangalore"):
            with self.subTest(word=word):
                self.assertIn(word, opts.get("Asia/Kolkata", ""))
        self.assertNotIn("Asia/Calcutta", opts)
        self.assertIn("Beijing", opts.get("Asia/Shanghai", ""))
        self.assertIn("country or a major city", r["text"])


@unittest.skipUnless(tz.NODE, "node is not installed")
class OneWayIn(unittest.TestCase):
    def test_the_menu_has_no_region_item_and_the_panel_opens_it_in_view(self):
        r = tz.run_page(tz.PANEL_FX + r"""
route("/api/sessions", () => Promise.resolve(answer(200, panelSnap("UTC")))); await load(); await settle();
const gone = menuItem("Region") === null;
let scrolled = 0; box("region").scrollIntoView = () => { scrolled++; };
// the settings file has not been read yet: the Region section is there all the same
route("/api/config", () => new Promise(() => {}));
menuItem("Settings").onclick(ev); await settle();
const loading = !!btn("Change Region", box("setmain"));
route("/api/config", () => Promise.resolve(answer(200, { run: RUN, config: null, problem: "cannot be read" })));
box("settings").onclick(ev); menuItem("Settings").onclick(ev); await settle();
const change = btn("Change Region", box("setmain"));
if (change) change.onclick(ev);
return { gone, loading, broken: !!change, shown: box("region").hidden === false, scrolled };
""", "Asia/Tokyo")
        self.assertEqual(r, {"gone": True, "loading": True, "broken": True, "shown": True, "scrolled": 1})
        title = tz.page_text().split('id="settings"')[1].split('title="')[1].split('"')[0]
        self.assertNotIn("Region", title)


@unittest.skipUnless(tz.NODE, "node is not installed")
class Footers(unittest.TestCase):
    def test_main_page_says_this_machines_region(self):
        r = tz.run_page(tz.PANEL_FX + r"""
const out = [];
for (const z of ["Asia/Singapore", "", "Mars/Base"]) { showSnap(panelSnap(z)); out.push(noteText()); }
return out;
""", "Asia/Tokyo")
        self.assertEqual(r, [" · times in this machine's Region (Asia/Singapore)",
                             " · times in UTC (this machine has no Region set)",
                             " · times in UTC (this machine's Region \"Mars/Base\" is not a known zone)"])

    def test_all_page_says_whose_zone_each_is(self):
        r = alltz.run_page(alltz.SLICE + "return { foot: foot(), updated: updated('Asia/Singapore') }",
                           "Asia/Singapore")
        self.assertEqual(r["foot"], r["updated"] + " · times in your browser's zone (Asia/Singapore)"
                         " · hub's Region: Asia/Singapore · refreshes every 30 s")

    def test_all_page_shows_the_time_of_a_sender_in_another_region(self):
        r = alltz.run_page("""
          give([own("home desktop", [], { timezone: "UTC" }),
                block("m2", "office laptop", [row("d1", { marked: AT })], { timezone: "Asia/Dhaka" })]);
          useClockTime(); await load();
          return { sender: senderOf(lines()[0]), hm: zhm(AT, "Asia/Dhaka") }""", "Asia/Singapore")
        self.assertEqual(r["sender"], " · " + r["hm"] + " Dhaka")


class ServerAccepts(unittest.TestCase):
    """The page saves one of these names; the server takes both, with and without zone data."""

    def test_new_and_old_india_names(self):
        import zoneinfo
        for known in (set(), {"Asia/Kolkata", "Asia/Calcutta"}):
            with mock.patch.object(zoneinfo, "available_timezones", return_value=known):
                for name in ("Asia/Kolkata", "Asia/Calcutta"):
                    with self.subTest(zones=len(known), name=name):
                        self.assertTrue(tracker.valid_timezone(name))


class ReadmeWording(unittest.TestCase):
    def test_only_an_accepting_answer_connects(self):
        with open(tz.README, encoding="utf-8") as f:
            text = " ".join(f.read().split())
        self.assertNotIn("one that the hub answers connects as usual", text)
        self.assertIn("one that the hub accepts connects as usual", text)
        self.assertNotIn("Settings > Region", text)


if __name__ == "__main__":
    unittest.main()
