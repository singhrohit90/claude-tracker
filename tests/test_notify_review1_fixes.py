"""Tests for the fixes of review 1 of the notification-controls phase (05.1): Reset to default keeps areas and
exclude_areas while exclude_areas names an area (finding 1), a failed config write keeps the old .last (finding 2),
both Resets refuse while the one-time move has a problem and keep a broken file as .bak-<time> (finding 4), and a
broken tracker-config.json no longer blocks writes of tracker-machine.json that do not need it (finding 5).
Run: python -m unittest discover -s tests -p "test_notify_review1_fixes.py"

Every test works in its own temp TRACKER_HOME (ConfigHome of tests/test_config_settings.py): HOME and USERPROFILE at
the temp root, CLAUDE_CONFIG_DIR and TRACKER_BACKUP removed, subprocess.run refused. No port is opened and no server
is started. Tokens are never put into a failure message. Every message text is written out here.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import os
import sys
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import tracker  # noqa: E402
import tracker_snapshot as ts  # noqa: E402
import tracker_web  # noqa: E402
import test_config_settings as base  # noqa: E402

DEFAULTS = base.DEFAULTS
AREAS = base.AREAS
OLD = base.OLD
HUB, HUB2, TOK, TOK2 = base.HUB, base.HUB2, base.TOK, base.TOK2
read_bytes, write_bytes, write_json = base.read_bytes, base.write_bytes, base.write_json

RESET_DEFAULT_DONE = "Replaced the settings with the defaults. Reset to last undoes this."
RESET_DEFAULT_KEPT = ("Replaced the settings with the defaults, but kept areas, exclude_areas and ignore, so the "
                      "projects and folders they exclude are still not sent to a hub. Reset to last undoes this.")
RESET_LAST_DONE = "Restored the last settings. Reset to last again undoes this."
RESET_SAME = "The settings already are the defaults; nothing changed."
STOP_DEFAULT = "Reset to default stopped, so the hub link and the work profiles are not lost: "
STOP_LAST = "Reset to last stopped, so the hub link and the work profiles are not lost: "
RAW = b'\xef\xbb\xbf{\r\n "hubs": [{"url": "http://home-desktop:47999"}],\r\n "notify": tru'   # does not parse
RAW_PROFILES = b'{"profiles": [{"dir": "C:/x", "label": "work"}], "notify": tru'
RAW_EXCLUDE = b'{"areas": [], "exclude_areas": ["alpha"], "notify": tru'
HELD_STOP = ("tracker-config.json does not parse and may still hold them, and tracker-machine.json does not. Fix it "
             "by hand first (python tracker.py selftest says where). Nothing changed.")
EXCLUDE_STOP = ("Reset to default stopped, so the projects in exclude_areas and the folders in ignore are not sent to "
                "a hub: tracker-config.json does not parse and may name exclude_areas or ignore. Fix it by hand "
                "(python tracker.py selftest says where), or use Reset to last. Nothing changed.")
PANEL_BOTH = "Saves are refused until it is fixed; Reset to last or Reset to default replaces it."
PANEL_HELD = ("Saves and both Resets are refused until it is fixed by hand, since it may still hold hubs or profiles "
              "that tracker-machine.json does not have.")
PANEL_EXCLUDE = ("Saves are refused until it is fixed; Reset to last replaces it. Reset to default is refused, since "
                 "the file may name exclude_areas or ignore.")


def row(sid, cwd):
    return {"kind": "session", "id": sid, "cwd": cwd, "state": "running", "comments": [], "cost": None}


class ResetKeepsExclusion(base.ConfigHome):
    """Finding 1: Reset to default must not turn a hub push of excluded projects back on."""

    def sent_ids(self):
        """The row ids the next push would send, filtered as push_doc filters them (one push_config read)."""
        cfg = tracker.push_config()[0]
        self.assertIsInstance(cfg, dict)
        areas = tracker_web.areas(cfg)
        keys, why = ts.exclude_set(cfg.get("exclude_areas"), areas)
        self.assertEqual(why, "")
        snap = {"groups": {"running": [row("s-alpha", "C:/code/alpha/app"), row("s-other", "C:/code/other")]}}
        return [r["id"] for r in ts.push_rows(snap, areas, keys)]

    def test_reset_to_default_keeps_areas_and_exclude_areas(self):
        self.machine(hubs=[{"url": HUB}], hub_tokens={HUB: TOK}, profiles=[])
        self.config(dict(OLD, exclude_areas=["alpha"], notify_after=30))
        before = read_bytes(self.cfile)
        self.assertEqual(self.sent_ids(), ["s-other"])
        self.assertEqual(tracker.reset_config("default"), (True, RESET_DEFAULT_KEPT))
        self.assertEqual(self.read(self.cfile), dict(DEFAULTS, areas=AREAS, exclude_areas=["alpha"],
                                                     ignore=OLD["ignore"]))
        self.assertEqual(read_bytes(self.last), before)
        self.assertEqual(self.sent_ids(), ["s-other"])   # the excluded project is still not sent
        self.assertEqual(tracker.reset_config("default"), (True, RESET_SAME))   # already that: nothing written
        self.assertEqual(read_bytes(self.last), before)

    def test_empty_exclude_areas_is_reset_as_before(self):
        self.config(dict(OLD, exclude_areas=[], ignore=[]))   # an empty ignore keeps nothing either (review 2, A)
        self.assertEqual(tracker.reset_config("default"), (True, RESET_DEFAULT_DONE))
        self.assertEqual(self.read(self.cfile), DEFAULTS)


class WriteConfigKeepsLast(base.ConfigHome):
    """Finding 2: a config write that fails must leave the one .last backup as it was."""

    def refuse_config_replace(self):
        real = tracker._replace_retry

        def fake(src, dst):
            if self.same(dst, self.cfile):
                raise PermissionError(13, "Access is denied")
            return real(src, dst)
        m = unittest.mock.patch.object(tracker, "_replace_retry", fake)
        m.start()
        self.addCleanup(m.stop)

    def test_a_failed_write_keeps_the_old_last(self):
        self.config(OLD)
        write_json(self.last, {"notify_after": 7})
        c0, l0 = read_bytes(self.cfile), read_bytes(self.last)
        self.refuse_config_replace()
        ok, msg = tracker.set_config_key("notify_after", 10)
        self.assertIs(ok, False, msg)
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last)), (c0, l0))
        self.assertTrue(tracker._write_config(self.cfile, {"notify": False}, True))   # the dated CLI write too
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last)), (c0, l0))
        self.assertEqual(self.tmp_files(), [])

    def test_a_failed_write_with_no_last_leaves_none(self):
        self.config(OLD)
        c0 = read_bytes(self.cfile)
        self.refuse_config_replace()
        self.assertIs(tracker.set_config_key("notify_after", 10)[0], False)
        self.assertEqual(read_bytes(self.cfile), c0)
        self.assertIs(os.path.exists(self.last), False)
        self.assertEqual(self.tmp_files(), [])

    def test_reset_to_last_still_restores_the_file_before_the_last_change(self):
        self.config(OLD)
        a = read_bytes(self.cfile)
        self.assertIs(tracker.set_config_key("notify_after", 10)[0], True)
        b = read_bytes(self.cfile)
        m = unittest.mock.patch.object(tracker, "_replace_retry",
                                       side_effect=PermissionError(13, "Access is denied"))
        with m:
            self.assertIs(tracker.set_config_key("notify_after", 20)[0], False)
        self.assertEqual(tracker.reset_config("last"), (True, RESET_LAST_DONE))
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last)), (a, b))


class ResetBrokenConfig(base.ConfigHome):
    """Finding 4: no Reset may run while the move has a problem; a broken file is also kept as .bak-<time>."""

    def test_both_resets_refuse_while_the_broken_text_may_hold_an_unmoved_key(self):
        """Ruling A: refused only while the broken text names a connection key the machine file lacks."""
        for raw, extra in ((RAW, {}),   # names "hubs", hubs not moved
                           (RAW_PROFILES, {"hubs": [{"url": HUB}]})):   # names "profiles", profiles not moved
            with self.subTest(raw=raw[:20]):
                self.machine(hub_tokens={HUB: TOK}, **extra)
                write_bytes(self.cfile, raw)
                write_json(self.last, {"notify_after": 7})
                s0 = self.state(skip_log=True)
                for to, stop in (("default", STOP_DEFAULT), ("last", STOP_LAST)):
                    self.assertEqual(tracker.reset_config(to), (False, stop + HELD_STOP), to)
                    self.assertEqual(self.state(skip_log=True), s0, to)

    def test_a_single_profile_machine_can_repair_a_broken_file(self):
        """Ruling A: hubs moved, profiles never (one profile), the broken text names only "hubs": both Resets work."""
        self.machine(hubs=[{"url": HUB}], hub_tokens={HUB: TOK})
        write_bytes(self.cfile, RAW)
        self.assertEqual(tracker.reset_config("default"), (True, RESET_DEFAULT_DONE))
        self.assertEqual(read_bytes(self.last), RAW)
        self.assertEqual([read_bytes(os.path.join(self.home, n)) for n in self.baks()], [RAW])
        write_bytes(self.cfile, RAW)
        l0 = read_bytes(self.last)
        self.assertEqual(tracker.reset_config("last"), (True, RESET_LAST_DONE))
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last)), (l0, RAW))

    def test_a_broken_text_naming_no_key_is_reset_with_nothing_moved(self):
        write_bytes(self.cfile, b'{"notify": tru')   # no machine file, nothing named
        self.assertEqual(tracker.reset_config("default"), (True, RESET_DEFAULT_DONE))
        self.assertIs(os.path.exists(self.mfile), False)
        self.assertEqual(len(self.baks()), 1)

    def test_reset_to_default_refuses_a_broken_text_naming_exclude_areas(self):
        """Ruling B: the defaults would send the projects the broken file may exclude; Reset to last still works."""
        self.machine(hubs=[{"url": HUB}], hub_tokens={HUB: TOK}, profiles=[])
        write_bytes(self.cfile, RAW_EXCLUDE)
        write_json(self.last, {"notify_after": 7})
        l0 = read_bytes(self.last)
        s0 = self.state(skip_log=True)
        self.assertEqual(tracker.reset_config("default"), (False, EXCLUDE_STOP))
        self.assertEqual(self.state(skip_log=True), s0)
        self.assertEqual(tracker.reset_config("last"), (True, RESET_LAST_DONE))
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last)), (l0, RAW_EXCLUDE))

    def test_a_move_problem_has_one_ending(self):
        """Ruling C: a move problem that ends in "nothing written." gets one ending, not two."""
        self.config(OLD)
        why = f"{self.cfile} is not valid JSON (python tracker.py selftest says why). Fix it first, so its other " \
              "settings are not lost; nothing written."
        with unittest.mock.patch.object(tracker, "migrate_connections", return_value=([], why)):
            ok, msg = tracker.reset_config("default")
        self.assertEqual((ok, msg), (False, STOP_DEFAULT + why[:-len("; nothing written.")] + ". Nothing changed."))
        with unittest.mock.patch.object(tracker, "_migrate_core", return_value=([], why)):
            self.assertEqual(tracker.reset_config("last")[1],
                             STOP_LAST + why[:-len("; nothing written.")] + ". Nothing changed.")

    def test_a_failed_reset_after_the_bak_names_it(self):
        """Ruling D: the .bak was made, so the answer names it instead of saying nothing changed."""
        self.machine(hubs=[{"url": HUB}], hub_tokens={HUB: TOK}, profiles=[])
        real = tracker._replace_retry

        def fake(src, dst):
            if self.same(dst, self.cfile):
                raise PermissionError(13, "Access is denied")
            return real(src, dst)
        write_json(self.last, {"notify_after": 7})
        for to in ("default", "last"):
            with self.subTest(to=to):
                for n in self.baks():
                    os.remove(os.path.join(self.home, n))
                write_bytes(self.cfile, RAW)
                with unittest.mock.patch.object(tracker, "_replace_retry", fake):
                    ok, msg = tracker.reset_config(to)
                self.assertIs(ok, False)
                [bak] = self.baks()
                self.assertEqual(msg, f"Cannot write {self.cfile}: [Errno 13] Access is denied; the old file was "
                                      f"kept as {bak}.")
                self.assertEqual(read_bytes(self.cfile), RAW)

    def test_the_panel_says_which_resets_work(self):
        """Rulings A and B on the Settings screen: the broken-file text matches what the Resets will do."""
        self.machine(hubs=[{"url": HUB}], hub_tokens={HUB: TOK})   # one profile: profiles never moved
        for raw, end in ((RAW, PANEL_BOTH), (RAW_PROFILES, PANEL_HELD), (RAW_EXCLUDE, PANEL_EXCLUDE),
                         (RAW_PROFILES[:-3] + b'"exclude_areas": tru', PANEL_HELD)):
            with self.subTest(raw=raw[:24]):
                write_bytes(self.cfile, raw)
                problem = tracker.config_state()["problem"]
                self.assertTrue(problem.startswith("tracker-config.json does not parse"), problem)
                self.assertTrue(problem.endswith(". " + end), problem)

    def test_reset_to_last_does_not_run_the_move(self):
        """Since review 2, finding C, Reset to last also refuses while the config holds the only copy of hubs or
        profiles; it still never runs the move, so nothing is written at all."""
        self.sender()   # hubs and profiles still in the config, the move would succeed
        write_json(self.last, {"notify_after": 7})
        s0 = self.state(skip_log=True)
        self.assertEqual(tracker.reset_config("last"), (False, STOP_LAST + "tracker-config.json still holds them and "
                                                               "tracker-machine.json does not. Nothing changed."))
        self.assertEqual(self.state(skip_log=True), s0)

    def test_a_broken_file_is_kept_as_bak(self):
        self.machine(hubs=[{"url": HUB}], hub_tokens={HUB: TOK}, profiles=[])   # nothing left to move
        write_bytes(self.cfile, RAW)
        self.assertEqual(tracker.reset_config("default"), (True, RESET_DEFAULT_DONE))
        self.assertEqual(read_bytes(self.last), RAW)
        self.assertEqual(len(self.baks()), 1)
        self.assertEqual(read_bytes(os.path.join(self.home, self.baks()[0])), RAW)
        for n in self.baks():
            os.remove(os.path.join(self.home, n))
        write_bytes(self.cfile, RAW)
        write_json(self.last, {"notify_after": 7})
        l0 = read_bytes(self.last)
        self.assertEqual(tracker.reset_config("last"), (True, RESET_LAST_DONE))
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last)), (l0, RAW))
        self.assertEqual([read_bytes(os.path.join(self.home, n)) for n in self.baks()], [RAW])

    def test_a_good_file_gets_no_bak(self):
        self.machine(hubs=[{"url": HUB}], hub_tokens={HUB: TOK}, profiles=[])
        self.config(dict(OLD, ignore=[]))
        self.assertEqual(tracker.reset_config("default"), (True, RESET_DEFAULT_DONE))
        self.assertEqual(tracker.reset_config("last"), (True, RESET_LAST_DONE))
        self.assertEqual(self.baks(), [])


class MachineWritesWithBrokenConfig(base.ConfigHome):
    """Finding 5: a broken tracker-config.json blocks only the machine-file writes whose key may still be in it."""

    def setUp(self):
        super().setUp()
        write_bytes(self.cfile, RAW)

    def no_move_log(self):
        self.assertNotIn("connections: not moved", self.log_text())

    def test_hub_writes_proceed_when_hubs_were_moved(self):
        self.machine(hubs=[{"url": HUB}], hub_tokens={HUB: TOK})   # single profile: profiles never moved
        self.assertEqual(tracker.hub_store(HUB2, TOK2), ("added", ""))
        info = self.read(self.mfile)
        self.assertEqual(info["hubs"], [{"url": HUB}, {"url": HUB2}])
        self.assertTrue(info["hub_tokens"].get(HUB2) == TOK2)
        self.assertEqual(tracker.hub_unstore(HUB2), (True, ""))
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": HUB}])
        self.assertEqual(tracker.set_connection("hubs", [{"url": HUB}, {"url": HUB2}]), (True, "hubs saved."))
        self.assertEqual(read_bytes(self.cfile), RAW)
        self.no_move_log()

    def test_expire_pending_proceeds_when_hubs_were_moved(self):
        self.machine(hubs=[{"url": HUB}, {"url": HUB2}], hub_tokens={HUB: TOK, HUB2: TOK2},
                     hub_pending={HUB2: {"created": 1000, "expired": False}})
        self.assertEqual(tracker.expire_pending(HUB2, created=1000), "")
        info = self.read(self.mfile)
        self.assertEqual(info["hubs"], [{"url": HUB}])
        self.assertEqual(info["hub_pending"], {HUB2: {"created": 1000, "expired": True}})
        self.assertEqual(read_bytes(self.cfile), RAW)
        self.no_move_log()

    def test_cli_hub_add_and_remove_proceed_when_hubs_were_moved(self):
        self.machine(hubs=[{"url": HUB}], hub_tokens={HUB: TOK})
        code, out = self.call("hub", "--add", HUB2, "--token", TOK2)
        self.assertEqual(code, 0, out)
        self.assertIn(f"Added {HUB2}", out)
        self.assertIn("hubs and profiles are not all moved yet: " + self.cfile + " is not valid JSON", out)
        code, out = self.call("hub", "--remove", HUB2)
        self.assertEqual(code, 0, out)
        self.assertIn(f"Removed {HUB2}", out)
        self.assertIn("hubs and profiles are not all moved yet: " + self.cfile + " is not valid JSON", out)
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": HUB}])
        self.assertEqual(read_bytes(self.cfile), RAW)
        self.assertNotIn(TOK2, out)
        self.no_move_log()

    def test_a_write_whose_key_may_be_in_the_broken_file_is_refused(self):
        self.machine(hub_tokens={HUB: TOK})   # hubs not moved: the broken file may hold them
        s0 = self.state()
        outcome, problem = tracker.hub_store(HUB2, TOK2)
        self.assertIsNone(outcome)
        self.assertTrue(problem.startswith(self.cfile + " is not valid JSON"), problem)
        self.assertEqual(tracker.hub_unstore(HUB)[0], False)
        self.assertIs(tracker.set_connection("hubs", [{"url": HUB2}])[0], False)
        self.assertEqual(self.state(), s0)
        self.machine(hubs=[{"url": HUB}], hub_tokens={HUB: TOK})   # hubs moved, profiles not
        s1 = self.state()
        ok, msg = tracker.set_connection("profiles", [])
        self.assertIs(ok, False)
        self.assertTrue(msg.startswith(self.cfile + " is not valid JSON"), msg)
        self.assertEqual(self.state(), s1)


if __name__ == "__main__":
    unittest.main()
