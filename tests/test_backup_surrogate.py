"""Tests for a lone surrogate escape in tracker-config.json (phase 7, plan 07-04; POL-01, D-16): a hand edit can leave
a lone surrogate (written "\\ud800" in the file), which UTF-8 cannot hold. Such a file no longer fails the backup, and
the settings reach the backup repo with the same value. The same holds for a lone surrogate in a profile or hub
label, and a backup without one is written as before.
Run: python -m unittest discover -s tests -p "test_backup_surrogate.py"

Isolation: as tests/test_backup_run.py, whose Base this file uses: every test works in its own temp root, with
TRACKER_HOME, HOME and USERPROFILE inside it, against a local bare repo only: no port, no network, nothing read from
or written to the real ~/.claude. The phone view runs for real here; its screenshot is off (PHONE_IMAGE).
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import hashlib
import json
import os
import sys
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import tracker  # noqa: E402
import tracker_backup  # noqa: E402
import backup_fixtures as bf  # noqa: E402
import test_backup_run as br  # noqa: E402  (read only; br.Base, so that its tests are not collected here)

tracker.PHONE_IMAGE = False
REAL_PHONE_VIEW = tracker.write_phone_view   # br.Base replaces it with a stub

CONFIG = "machines/m1/tracker-config.json"
# made-up settings: a lone surrogate in an area name, in a folder value, in an extra member key and in an ignore text
SETTINGS = {
    "notify": False,
    "areas": [{"name": "area \ud800 one", "env": "windows", "folders": ["C:/made-up/\udc01 folder"],
               "extra \ud802 key": 1}],
    "ignore": ["made-up \udc03 text"],
}


class Case(br.Base):

    def setUp(self):
        super().setUp()
        p = unittest.mock.patch.object(tracker, "write_phone_view", REAL_PHONE_VIEW)
        p.start()
        self.addCleanup(p.stop)

    def config(self, obj):
        """tracker-config.json with the default ASCII escaping: every surrogate is the escape text on disk, as a hand
        edit leaves it."""
        br.write_text(os.path.join(self.personal, "tracker-config.json"), json.dumps(obj, indent=2))

    def plant(self):
        bf.write_machine(self.personal, br.MID)
        br.write_text(os.path.join(self.personal, "session-events.jsonl"), br.line("s1"))


class Tracer(Case):

    def test_a_surrogate_in_the_settings_backs_up_and_keeps_them(self):
        remote, clone, branch = self.repo()
        self.plant()
        self.config(SETTINGS)
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        self.assertTrue(msg.startswith("backup: committed "), msg)
        self.assertNotIn("phone view skipped", msg)
        self.assertNotIn(tracker.BACKUP_CONFIG_SKIPPED, msg)
        data = br.blob(remote, f"{branch}:{CONFIG}")
        self.assertTrue(data.isascii(), data)
        self.assertEqual(json.loads(data), SETTINGS)
        self.assertIn("machines/m1/README.md", bf.remote_files(remote, branch))
        self.assertEqual(self.backup(clone), (True, "backup: nothing changed, pushed"))
        self.assertTrue(self.last(clone)["ok_at"])


HUB = "http://hub-a:47399"
PROFILE_LABEL = "work \ud800"
HUB_LABEL = "hub \udc01"


class Sites(Case):
    """The machine file holds no "profiles" and no "hubs": both are read from tracker-config.json, as before the
    one-time move."""

    def profiles(self):
        return [{"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": PROFILE_LABEL}]

    def plant(self):
        super().plant()
        br.write_text(os.path.join(self.work, "session-events.jsonl"), br.line("w1"))

    def settings_blob(self, remote, branch):
        data = br.blob(remote, f"{branch}:{br.SETTINGS}")
        self.assertTrue(data.isascii(), data)
        return json.loads(data)

    def test_a_surrogate_profile_label_still_backs_up_that_profile(self):
        remote, clone, branch = self.repo()
        self.plant()
        self.config({"profiles": self.profiles()})
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        rel = f"machines/m1/profiles/{tracker.profile_folder(PROFILE_LABEL)}/session-events.jsonl"
        self.assertEqual(br.blob(remote, f"{branch}:{rel}").decode("utf-8"), br.line("w1"))
        self.assertEqual(json.loads(br.blob(remote, f"{branch}:{br.SETTINGS}"))["profiles"], self.profiles())

    def test_a_surrogate_hub_label_still_writes_the_machine_settings(self):
        remote, clone, branch = self.repo()
        self.plant()
        self.config({"hubs": [{"url": HUB, "label": HUB_LABEL}]})
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        self.assertEqual(self.settings_blob(remote, branch)["hubs"], [{"url": HUB, "label": HUB_LABEL}])

    def test_every_site_at_once_and_no_other_step_fails(self):
        def fake_png(page, height, out):   # as tests/test_backup_phone.py: Edge never starts
            with open(out, "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n\x00shot")
            return ""

        for p in (unittest.mock.patch.object(tracker, "PHONE_IMAGE", True),
                  unittest.mock.patch.object(tracker, "phone_png", side_effect=fake_png)):
            p.start()
            self.addCleanup(p.stop)
        remote, clone, branch = self.repo()
        self.plant()
        self.config(dict(SETTINGS, profiles=self.profiles(), hubs=[{"url": HUB, "label": HUB_LABEL}]))
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        self.assertNotIn("skipped", msg)
        self.assertNotIn("backup failed", br.log_text(self.personal))
        self.assertIn("phone-view.png", bf.remote_files(remote, tracker_backup.image_branch(br.MID)))
        link = f"/../{tracker_backup.image_branch(br.MID)}/{tracker_backup.IMAGE_FILE}"
        self.assertIn(tracker.PHONE_IMAGE_MD.format(link=link),
                      bf.remote_text(remote, f"{branch}:machines/m1/README.md"))
        self.assertEqual(json.loads(br.blob(remote, f"{branch}:{CONFIG}")), SETTINGS)
        settings = self.settings_blob(remote, branch)
        self.assertEqual(settings["profiles"], self.profiles())
        self.assertEqual(settings["hubs"], [{"url": HUB, "label": HUB_LABEL}])


class Unchanged(Case):
    """Guards: without a lone surrogate, the same bytes and folder names as before this plan."""

    def test_files_without_a_surrogate_are_written_as_before(self):
        remote, clone, branch = self.repo()
        self.plant()
        label = "B\u00fcro"
        bf.write_machine(self.personal, br.MID, label=label)
        settings = {"notify": False, "areas": [{"name": "caf\u00e9", "env": "windows", "folders": ["C:/made-up"]}]}
        self.config(settings)
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        for rel, obj in ((CONFIG, settings), (br.SETTINGS, {"id": br.MID, "label": label})):
            with self.subTest(rel=rel):
                self.assertEqual(br.blob(remote, f"{branch}:{rel}"),
                                 (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

    def test_profile_folder_names_do_not_move(self):
        for label, slug in (("work", "work"), ("wsl", "wsl"), ("B\u00fcro", "b-ro"), ("..", "profile")):
            with self.subTest(label=label):
                digest = hashlib.sha256(label.casefold().encode("utf-8")).hexdigest()[:6]
                self.assertEqual(tracker.profile_folder(label), f"{slug}-{digest}")


if __name__ == "__main__":
    unittest.main()
