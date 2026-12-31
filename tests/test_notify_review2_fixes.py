"""Tests for the fixes of review 2 of the notification-controls phase (05.1): Reset to default also keeps ignore
(finding A), the broken-file key check reads UTF-16 files and escaped key names (finding B), and Reset to last
refuses while a valid config still holds hubs or profiles that tracker-machine.json lacks (finding C).
Run: python -m unittest discover -s tests -p "test_notify_review2_fixes.py"

Every test works in its own temp TRACKER_HOME (ConfigHome of tests/test_config_settings.py): HOME and USERPROFILE at
the temp root, CLAUDE_CONFIG_DIR and TRACKER_BACKUP removed, subprocess.run refused. No port is opened and no server
is started. Every message text is written out here.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import tracker  # noqa: E402
import test_config_settings as base  # noqa: E402
import test_page_settings as page  # noqa: E402

DEFAULTS = base.DEFAULTS
HUB, TOK = base.HUB, base.TOK
read_bytes, write_bytes, write_json = base.read_bytes, base.write_bytes, base.write_json

RESET_DEFAULT_KEPT = ("Replaced the settings with the defaults, but kept areas, exclude_areas and ignore, so the "
                      "projects and folders they exclude are still not sent to a hub. Reset to last undoes this.")
RESET_LAST_DONE = "Restored the last settings. Reset to last again undoes this."
STOP_DEFAULT = "Reset to default stopped, so the hub link and the work profiles are not lost: "
STOP_LAST = "Reset to last stopped, so the hub link and the work profiles are not lost: "
STILL = "tracker-config.json still holds them and tracker-machine.json does not. Nothing changed."
HELD_STOP = ("tracker-config.json does not parse and may still hold them, and tracker-machine.json does not. Fix it "
             "by hand first (python tracker.py selftest says where). Nothing changed.")
EXCLUDE_STOP = ("Reset to default stopped, so the projects in exclude_areas and the folders in ignore are not sent to "
                "a hub: tracker-config.json does not parse and may name exclude_areas or ignore. Fix it by hand "
                "(python tracker.py selftest says where), or use Reset to last. Nothing changed.")
PANEL_HELD = ("Saves and both Resets are refused until it is fixed by hand, since it may still hold hubs or profiles "
              "that tracker-machine.json does not have.")
PANEL_EXCLUDE = ("Saves are refused until it is fixed; Reset to last replaces it. Reset to default is refused, since "
                 "the file may name exclude_areas or ignore.")
IGNORE = ["C:/clients/*"]
EXCL_TEXT = '{"exclude_areas": ["work"], "notify": true}'   # valid JSON; unreadable once saved as UTF-16
HUBS_TEXT = '{"hubs": [{"url": "http://home-desktop:47999"}], "notify": true}'
ASK_KEEP = ("Replace the settings with the defaults? areas, exclude_areas and ignore are kept, so the projects and "
            "folders they exclude are still not sent to a hub. The hub link and the work profiles (Connections) are "
            "kept. Reset to last undoes it.")


def utf16(text, bom=True):
    return (b"\xff\xfe" if bom else b"") + text.encode("utf-16-le")


class ResetKeepsIgnore(base.ConfigHome):
    """Finding A: ignore keeps folders off the hub too, so Reset to default must keep it."""

    def test_reset_to_default_keeps_ignore(self):
        self.machine(hubs=[{"url": HUB}], hub_tokens={HUB: TOK}, profiles=[])
        self.config({"ignore": IGNORE, "exclude_areas": [], "notify_after": 30})
        self.assertEqual(tracker.reset_config("default"), (True, RESET_DEFAULT_KEPT))
        self.assertEqual(self.read(self.cfile), dict(DEFAULTS, ignore=IGNORE, exclude_areas=[]))

    def test_reset_keeps_names_ignore(self):
        self.assertEqual(tracker.RESET_KEEPS, ("areas", "exclude_areas", "ignore"))

    def test_reset_to_default_refuses_a_broken_text_naming_ignore(self):
        self.machine(hubs=[{"url": HUB}], hub_tokens={HUB: TOK}, profiles=[])
        raw = b'{"ignore": ["C:/clients/*"], "notify": tru'
        write_bytes(self.cfile, raw)
        write_json(self.last, {"notify_after": 7})
        l0 = read_bytes(self.last)
        s0 = self.state(skip_log=True)
        self.assertEqual(tracker.reset_config("default"), (False, EXCLUDE_STOP))
        self.assertEqual(self.state(skip_log=True), s0)
        self.assertTrue(tracker.config_state()["problem"].endswith(". " + PANEL_EXCLUDE))
        self.assertEqual(tracker.reset_config("last"), (True, RESET_LAST_DONE))
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last)), (l0, raw))


@unittest.skipUnless(page.NODE, "node is not installed")
class PageKeepsIgnore(unittest.TestCase):
    def test_reset_to_default_question_keeps_ignore(self):
        """The question names all three kept settings while ignore alone has patterns."""
        r = page.run_page(page.TEXTS + r"""
serveRows(rowsSnap()); await load(); await settle();
const asked = []; globalThis.confirm = m => { asked.push(m); return false; };
serveConfig(cfgOf({ exclude_areas: [], ignore: ["x"] }));
if (!await openSettingsPanel()) return { ok: false, why: "no Settings item in the menu" };
if (!sbtnIn("Reset to default")) return { ok: false, why: "no Reset buttons" };
await sbtnIn("Reset to default").onclick(ev); await settle();
return { ok: true, asked: asked.slice(), n: postsTo("/api/config/reset").length };
""")
        self.assertTrue(r["ok"], r.get("why"))
        self.assertEqual(r["asked"], [ASK_KEEP])
        self.assertEqual(r["n"], 0)


class BrokenFileEncodings(base.ConfigHome):
    """Finding B: a UTF-16 file or an escaped key name must stop the Resets the plain text would stop."""

    def moved(self):
        self.machine(hubs=[{"url": HUB}], hub_tokens={HUB: TOK}, profiles=[])   # nothing left to move

    def test_utf16_file_naming_exclude_areas_stops_reset_to_default(self):
        self.moved()
        for raw in (utf16(EXCL_TEXT), utf16(EXCL_TEXT, bom=False)):
            with self.subTest(bom=raw[:2] == b"\xff\xfe"):
                write_bytes(self.cfile, raw)
                s0 = self.state(skip_log=True)
                self.assertEqual(tracker.reset_config("default"), (False, EXCLUDE_STOP))
                self.assertEqual(self.state(skip_log=True), s0)

    def test_utf16_file_stops_both_resets_while_hubs_were_not_moved(self):
        self.machine(hub_tokens={HUB: TOK})
        write_bytes(self.cfile, utf16(HUBS_TEXT))
        write_json(self.last, {"notify_after": 7})
        s0 = self.state(skip_log=True)
        for to, stop in (("default", STOP_DEFAULT), ("last", STOP_LAST)):
            self.assertEqual(tracker.reset_config(to), (False, stop + HELD_STOP), to)
            self.assertEqual(self.state(skip_log=True), s0, to)

    def test_escaped_key_names_are_found(self):
        self.moved()
        write_bytes(self.cfile, b'{"exclude\\u005fareas": ["work"], "notify": tru')
        self.assertEqual(tracker.reset_config("default"), (False, EXCLUDE_STOP))
        self.machine(hub_tokens={HUB: TOK})
        write_bytes(self.cfile, b'{"hub\\u0073": [{"url": "http://home-desktop:47999"}], "notify": tru')
        self.assertEqual(tracker.reset_config("default"), (False, STOP_DEFAULT + HELD_STOP))

    def test_the_panel_says_which_resets_work_for_utf16(self):
        write_bytes(self.cfile, utf16(EXCL_TEXT))
        self.moved()
        self.assertTrue(tracker.config_state()["problem"].endswith(". " + PANEL_EXCLUDE))
        self.machine(hub_tokens={HUB: TOK})
        self.assertTrue(tracker.config_state()["problem"].endswith(". " + PANEL_HELD))


class ResetLastChecksConnections(base.ConfigHome):
    """Finding C: Reset to last must not swap away the only copy of hubs or profiles."""

    def test_reset_to_last_refuses_while_the_config_holds_unmoved_hubs(self):
        self.machine(hub_tokens={HUB: TOK})   # made again: no hubs
        self.config({"hubs": [{"url": HUB}], "notify_after": 9})
        write_json(self.last, {"notify_after": 7})
        s0 = self.state(skip_log=True)
        self.assertEqual(tracker.reset_config("last"), (False, STOP_LAST + STILL))
        self.assertEqual(self.state(skip_log=True), s0)

    def test_reset_to_last_works_when_the_machine_file_holds_them(self):
        self.machine(hubs=[{"url": HUB}], hub_tokens={HUB: TOK}, profiles=[])
        self.config({"hubs": [{"url": HUB}], "notify_after": 9})
        c0 = read_bytes(self.cfile)
        write_json(self.last, {"notify_after": 7})
        l0 = read_bytes(self.last)
        self.assertEqual(tracker.reset_config("last"), (True, RESET_LAST_DONE))
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last)), (l0, c0))


if __name__ == "__main__":
    unittest.main()
