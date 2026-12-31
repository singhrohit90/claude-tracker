"""Tests for the docs of plan 07-07: README.md and CHANGELOG.md say what phase 7 changed (the merged page /all, the
sidebar footer, the five small fixes and the label sample), and every message and value they quote is the one the code
gives.
Run: python -m unittest discover -s tests -p "test_docs_all.py"

README.md, CHANGELOG.md and the two pages are read from the repo root. The classes that run tracker code do it in the
temp TRACKER_HOME of Home in test_docs_setup.py: no socket, no server, no real ~/.claude. All names are made up.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_docs_setup as ds  # noqa: E402  (its classes are reached as ds.X only, so its tests are not collected here)


def unreleased():
    """The v2.0.0 text of CHANGELOG.md, where this feature was released."""
    return ds.section(ds.read("CHANGELOG.md"), "## v2.0.0 (2026-12-24)")


def bullets():
    """The "- " bullets of the Unreleased text, each as one plain line."""
    return [ds.plain(b) for b in re.split(r"(?m)^- ", unreleased())[1:]]


class Docs:
    """Assertions that name the missing phrase, never the whole file."""

    def assert_holds(self, text, items, where):
        missing = [i for i in items if i not in text]
        self.assertFalse(missing, f"{where} lacks {missing}")

    def assert_lacks(self, text, items, where):
        there = [i for i in items if i in text]
        self.assertFalse(there, f"{where} still holds {there}")

    def assert_bullet(self, items):
        self.assertTrue(any(all(i in b for i in items) for b in bullets()),
                        f"no Unreleased bullet holds all of {items}")


class WaitingPush(Docs, ds.Home):
    def test_readme_and_changelog_say_what_a_waiting_push_carries(self):
        url = f"http://office-laptop:{ds.PORT}"
        doc = {"format": 1, "version": "9.9.9", "rows": [{"id": "s1", "name": "made-up session"}],
               "machine": {"id": ds.MID, "label": "home desktop", "timezone": "Asia/Singapore"}}
        sent = []

        def send(_url, _token, body):
            sent.append(body)
            return 200, None, ""

        hub = {"url": url, "host": "office-laptop", "token": "made-up", "waiting": True}
        ds.tp.sync_now(ds.tp.PushState(), lambda: (doc, "digest", ""), [hub], send=send)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["rows"], [])
        self.assertEqual(sorted(sent[0]["machine"]), ["id", "label", "timezone"])
        self.assertEqual(sent[0]["version"], "9.9.9")

        first = ds.plain(ds.subsections(ds.section(ds.read("README.md"), "## Hubs (v2)"))[0][1])
        self.assert_holds(first, ["no session rows", "machine id", "time zone", "tracker version", "empty row list"],
                          "Hubs (v2), Set up from the page,")
        self.assert_lacks(first, ["and a heartbeat)"], "Hubs (v2), Set up from the page,")
        self.assert_holds(ds.plain(unreleased()), ["no session rows"], "CHANGELOG Unreleased")


def all_block():
    """README "## Hub mode", from "The merged page /all." to "Viewer key.", as one plain line."""
    text = ds.plain(ds.section(ds.read("README.md"), "## Hub mode")).replace("*", "")
    start = text.index("The merged page /all.")
    return text[start:text.index("Viewer key.", start)]


class AllPageDocs(Docs, unittest.TestCase):
    def test_the_all_section_names_what_the_page_offers(self):
        block = all_block()
        self.assert_holds(block, ["sidebar", "State", "Where", "Machines", "Profiles", "Asks you", "Pinned", "Hidden",
                                  "done", "Ctrl+E", "Expand all", "Session", "Machine · profile", "Last active",
                                  "details", "all-hidden", "all-pins", "all-shut", "theme", "Light", "System", "Dark",
                                  "read-only", "how long ago", "Clock time", "Both", "timefmt",
                                  "Copy resume (home desktop)"], "the /all text")
        self.assert_lacks(block, ["filter at the top", "Its only button", "machine chips"], "the /all text")
        self.assert_holds(ds.read("tracker_all.html"), ["all-hidden", "all-pins", "all-shut", "timefmt", "Clock time",
                                                        "Expand all", "Asks you"], "tracker_all.html")

    def test_the_all_section_says_what_is_not_there(self):
        block = all_block()
        self.assert_holds(block, ["Not on /all"], "the /all text")
        rest = block[block.index("Not on /all"):].lower()
        self.assert_holds(rest, ["project", "permission prompt", "live status", "comment text", "headless", "wsl",
                                 "settings", "patterns", "open folder", "diff", "stop", "restart", "dismiss", "mute",
                                 "copy session id", "copy rename to done", "copy link", "menu"], "Not on /all")

    def test_changelog_names_the_all_page(self):
        self.assert_bullet(["/all", "sidebar", "Expand all", "hide", "pin", "Last active", "read-only"])


class FooterDocs(Docs, unittest.TestCase):
    def test_footer_groups_in_readme_and_changelog(self):
        page = ds.plain(ds.section(ds.read("README.md"), "## The page")).replace("*", "")
        self.assert_holds(page, ["two groups", "Back up now", "All machines", "Sync now", "Check connection",
                                 "1236 pixels wide", "800 pixels tall"], "The page")
        self.assert_lacks(page, ["it stays in view when the sidebar scrolls"], "The page")
        self.assert_bullet(["footer", "1236", "800"])


WAITING_WORDS = " to accept this machine: the join code may still be on its way to "


def part(heading):
    """One "## " section of README.md as one plain line."""
    return ds.plain(ds.section(ds.read("README.md"), heading))


class JoinCodeDocs(Docs, ds.Home):
    def test_a_join_code_on_its_way(self):
        sec = ds.section(ds.read("README.md"), "## Hubs (v2)")
        first = ds.plain(ds.subsections(sec)[0][1])
        web = ds.tracker_web
        minutes = (ds.th.PAIR_CODE_TTL + ds.th.PAIR_CODE_FUTURE) // 60
        self.assert_holds(first, [web.SETUP_CODE_SLOW.format(host=ds.HOST),
                                  web.SETUP_CODE_ON_ITS_WAY.format(host=ds.HOST),
                                  "Waiting for " + ds.HOST + WAITING_WORDS + ds.HOST, "Leave hub",
                                  f"{minutes} minutes"], "Hubs (v2), Set up from the page,")
        self.assert_holds(ds.plain(sec), ["join_code"], "Hubs (v2)")
        self.assert_holds(ds.read("tracker_page.html"), [WAITING_WORDS], "tracker_page.html")
        self.assert_bullet(["join code", "no new code"])


class BrokenStoreDocs(Docs, ds.Home):
    def test_the_quoted_refusal_is_the_codes(self):
        def code():
            return ds.th.make_pair_code(ds.MID, "home desktop", ds.secrets.token_urlsafe(32), ds.NOW)

        self.assertEqual(ds.th.accept_code(code(), now=ds.NOW), ("home desktop", ""))
        with open(ds.th.store_path(), "wb") as f:
            f.write(b"not json")
        label, problem = ds.th.accept_code(code(), now=ds.NOW + 5)
        self.assertIsNone(label)
        self.assertTrue(problem)
        self.assert_holds(part("## Hub mode"), [problem], "Hub mode")
        self.assert_bullet(["tracker-hub-snapshots.json", "cannot be read"])


class SmallFixDocs(Docs, unittest.TestCase):
    def test_hub_setup_without_the_token(self):
        self.assert_holds(part("## Develop"), ["without the page token", "writes nothing"], "Develop")
        self.assert_bullet(["page token"])

    def test_a_lone_surrogate_in_the_settings(self):
        self.assert_holds(part("## Back up"), ["lone surrogate"], "Back up")
        self.assert_bullet(["lone surrogate"])

    def test_the_sample_label(self):
        sample = "Optional label, e.g. study laptop"
        self.assert_holds(part("## Hub mode"), [sample], "Hub mode")
        self.assert_holds(ds.read("tracker_page.html"), [sample], "tracker_page.html")
        self.assert_bullet([sample])


if __name__ == "__main__":
    unittest.main()
