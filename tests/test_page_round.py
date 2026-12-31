"""The shared top row, the machine's name, Settings from /all, and the sidebar counts on both pages.

Runs the two pages' scripts with the fake DOMs of test_page_hubs.py (main page) and test_page_all.py (/all). Reads only
the two pages and writes only into temporary folders. All names are made up.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import re
import unittest

import test_page_all as merged
import test_page_hubs as main


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


MAIN, ALL = read(main.PAGE), read(merged.PAGE)

# Label and count of every chip of the boxes named, "~" after a dimmed one, "*" after a ticked one; `tick` clicks one.
CHIPS = r"""
function chipsOf(id) { return [...box(id).walk()].filter(e => e.classList.contains("chip") && !e.classList.contains("room"))
  .map(c => { const i = [...c.walk()].find(x => x.tagName === "INPUT"); return c.textContent
    + (c.classList.contains("zero") ? "~" : "") + (i && i.checked ? "*" : ""); }); }
function see(...ids) { const o = {}; for (const i of ids) o[i] = chipsOf(i); return o; }
function tick(id, label) { const c = [...box(id).walk()].find(e => e.classList.contains("chip")
    && e.textContent.startsWith(label)), i = c && [...c.walk()].find(x => x.tagName === "INPUT");
  if (!i || i.disabled || !i.onchange) throw new Error("cannot tick " + id + " " + label);
  i.checked = !i.checked; i.onchange(); }
"""

# Three rows: personal and work, Windows and WSL; one asks. p1 and w1 are parked, e1 (WSL, work) ended without a mark.
MAIN_ROWS = r"""
const d = snapOf({ wsl: true, machine: "example laptop", profiles: ["personal", "work"],
  areas: [{ name: "demo", env: "windows", folders: ["C:\\demo"] }],
  groups: { running: [], notparked: [item("e1", { profile: "work", host: "wsl", cwd: "/home/demo/x" })], done: [],
    parked: [item("p1", { profile: "personal", state: "parked" }),
             item("w1", { profile: "work", state: "parked", cwd: "D:\\else" })] } });
showSnap(d);
const BOXES = ["counts", "envs", "areas", "profiles"];
"""


@unittest.skipUnless(main.NODE, "node not installed")
class MainCounts(unittest.TestCase):
    """Every group counts the rows that pass all the OTHER groups' ticks."""

    def run_main(self, body):
        return main.run_page(CHIPS + MAIN_ROWS + body)

    def test_a_profile_tick_changes_every_other_group_but_not_its_own(self):
        r = self.run_main('tick("profiles", "personal"); return see(...BOXES);')
        self.assertEqual(r["profiles"], ["All3", "personal1*", "work2"])
        self.assertEqual(r["counts"], ["All1*", "Running0~", "Parked1", "Ended without /park or /close0~"])
        self.assertEqual(r["envs"], ["All1*", "Windows1", "WSL0~"])
        self.assertEqual(r["areas"], ["All1*", "demo1", "Others0~", "Others (WSL)0~"])

    def test_a_where_and_a_state_tick_combine(self):
        r = self.run_main('tick("envs", "Windows"); tick("counts", "Parked"); return see(...BOXES);')
        self.assertEqual(r["envs"], ["All2", "Windows2*", "WSL0~"])           # by State and the rest, not by itself
        self.assertEqual(r["counts"], ["All2", "Running0~", "Parked2*", "Ended without /park or /close0~"])
        self.assertEqual(r["profiles"], ["All2*", "personal1", "work1"])

    def test_a_ticked_option_at_zero_can_be_unticked(self):
        r = self.run_main("""tick("profiles", "personal"); tick("envs", "WSL");
          const at0 = see("envs", "profiles"); tick("envs", "WSL"); tick("profiles", "personal");
          return [at0, see("envs", "profiles")];""")
        self.assertEqual(r[0]["envs"], ["All1", "Windows1", "WSL0~*"])
        self.assertEqual(r[1], {"envs": ["All3*", "Windows2", "WSL1"], "profiles": ["All3*", "personal1", "work2"]})

    def test_pinned_is_a_group_and_its_own_count_ignores_it(self):
        r = self.run_main("""setPin(d.groups.parked[1], true); tick("pins", "📌"); const on = see("pins", ...BOXES);
          tick("profiles", "personal"); return [on, see("pins")];""")
        self.assertEqual(r[0]["pins"], ["📌 Pinned1*"])
        self.assertEqual(r[0]["profiles"], ["All1*", "personal0~", "work1"])
        self.assertEqual(r[0]["counts"][0], "All1*")
        self.assertEqual(r[1]["pins"], ["📌 Pinned0*"])     # ticked: still shown as ticked, and clickable

    def test_hidden_counts_the_hidden_rows_that_pass_the_other_groups(self):
        r = self.run_main("""setHidden(d.groups.parked[0], true); const a = see("hids"); tick("profiles", "work");
          return [a, see("hids")];""")
        self.assertEqual(r, [{"hids": ["🙈 Hidden1"]}, {"hids": ["🙈 Hidden0~"]}])

    def test_the_search_text_changes_no_count(self):
        r = self.run_main("""const a = see(...BOXES); box("q").value = "no such text"; redraw();
          return [a, see(...BOXES)];""")
        self.assertEqual(r[0], r[1])

    def test_waiting_for_me_follows_the_other_groups_and_the_title_does_not(self):
        r = self.run_main("""vm_live = { p1: { status: "waiting" } }; live = vm_live; patch();
          const a = [see("waits").waits[0], document.title]; tick("profiles", "work");
          return [a, [see("waits").waits[0], document.title]];""".replace("vm_live = ", "const vm_live = "))
        title = "(1) Claude sessions - example laptop"
        self.assertEqual(r, [["✋ Waiting for me1", title], ["✋ Waiting for me0~", title]])


@unittest.skipUnless(main.NODE, "node not installed")
class AllCounts(unittest.TestCase):
    ROWS = """give([own("example laptop", [row("a", { profile: "personal", asks: true }),
          row("b", { profile: "work", host: "wsl" })]), block("m2", "other desktop", [row("c", { profile: "work" })])]);
        await load(); const BOXES = ["waits", "counts", "envs", "machines", "profiles"];"""

    def test_a_tick_changes_every_other_group_but_not_its_own(self):
        r = merged.run_page(CHIPS + self.ROWS + 'tick("profiles", "work"); return see(...BOXES);')
        self.assertEqual(r["profiles"], ["All3", "personal1", "work2*"])
        self.assertEqual(r["waits"], ["❓ Asks you0~"])
        self.assertEqual(r["envs"], ["All2*", "Windows1", "WSL1"])
        self.assertEqual(r["machines"], ["All2*", "example laptop1", "other desktop1"])

    def test_asks_you_narrows_the_other_groups(self):
        r = merged.run_page(CHIPS + self.ROWS + 'tick("waits", "❓"); return see(...BOXES);')
        self.assertEqual(r["waits"], ["❓ Asks you1*"])
        self.assertEqual(r["machines"], ["All1*", "example laptop1", "other desktop0~"])
        self.assertEqual(r["envs"], ["All1*", "Windows1", "WSL0~"])


@unittest.skipUnless(main.NODE, "node not installed")
class Names(unittest.TestCase):
    def test_the_main_page_shows_this_machines_label_as_text(self):
        r = main.run_page("""showSnap(snapOf({ machine: "<b>example</b>" }));
          const h = box("heading"); return [h.textContent, h.title, htmls(h), document.title];""")
        self.assertEqual(r, ["<b>example</b>", "<b>example</b>", [], "Claude sessions - <b>example</b>"])

    def test_without_a_label_the_title_is_as_before(self):
        r = main.run_page('showSnap(snapOf({})); return [box("heading").textContent, document.title];')
        self.assertEqual(r, ["", "Claude sessions"])

    def test_the_way_back_names_the_machine_until_a_401(self):
        r = merged.run_page("""give([block("m2", "other desktop", []), own("example laptop", [])]); await load();
          const a = box("home").textContent; route("/api/all", async () => answer(401)); await load();
          return [a, box("home").textContent];""")
        self.assertEqual(r, ["← This machine (example laptop)", "← This machine"])


@unittest.skipUnless(main.NODE, "node not installed")
class SettingsFromAll(unittest.TestCase):
    SEE = 'return ["settings", "home", "brand"].map(id => !!box(id).hidden);'

    def test_only_loopback_gets_settings_and_the_way_back(self):
        for host in ("127.0.0.1", "localhost", "[::1]"):
            with self.subTest(host=host):
                r = merged.run_page(self.SEE, setup='location.hostname="%s";' % host)
                self.assertEqual(r, [False, False, True])
        for host in ("office-laptop", "192.0.2.7", "127.0.0.1.example"):
            with self.subTest(host=host):
                r = merged.run_page(self.SEE, setup='location.hostname="%s";' % host)
                self.assertEqual(r, [True, True, False])

    def test_the_link_is_hidden_in_the_page_as_sent_and_carries_no_key(self):
        tag = re.search(r'<a [^>]*id="settings"[^>]*>', ALL).group(0)
        self.assertIn(' href="/#settings"', tag)
        self.assertRegex(tag, r" hidden>$")

    def test_the_main_page_opens_settings_for_the_mark_and_drops_it(self):
        page = MAIN.replace("<script>\nconst TOKEN", "<script>\nlocation.hash='#settings';location.pathname='/';"
                            "location.search='';var history={gone:[],replaceState(a,b,c){this.gone.push(c)}};\nconst TOKEN")
        self.assertNotEqual(page, MAIN)
        r = main.run_page('return [box("settingsp").hidden, history.gone];', page)
        self.assertEqual(r, [False, ["/"]])

    def test_without_the_mark_settings_stays_shut(self):
        self.assertIsNot(main.run_page('return box("settingsp").hidden;'), False)


class TopRow(unittest.TestCase):
    """The same rules for the top row and the list on both pages, so switching moves little (no node)."""

    RULES = ("header{", "#heading{", ".tools{", ".tools div{", ".tools div+div{", "#expand{", ".brand{", "main{")

    @staticmethod
    def rule(page, start):
        m = re.search(r"^" + re.escape(start) + r"[^}]*\}", page, re.M)
        return m and m.group(0)

    def test_the_rules_are_the_same(self):
        for start in self.RULES:
            with self.subTest(rule=start):
                a, b = self.rule(MAIN, start), self.rule(ALL, start)
                self.assertIsNotNone(a)
                if start == "header{":    # the same properties, written in a different order
                    a, b = (sorted(x[len(start):-1].replace("\n", "").split(";")) for x in (a, b))
                self.assertEqual(a, b)

    def test_the_controls_in_order(self):
        for page, ids in ((MAIN, ["heading", "expand", "q", "done", "movedbox", "moved", "headless", "wslbox", "wsl",
                                  "settings"]),
                          (ALL, ["heading", "expand", "q", "done", "theme", "settings"])):
            head = page[page.index("<header>"):page.index("</header>")]
            self.assertEqual(re.findall(r'\bid="([^"]+)"', head), ids)


if __name__ == "__main__":
    unittest.main()
