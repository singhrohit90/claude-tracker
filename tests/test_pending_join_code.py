"""Tests for the mark of a waiting join that came from a hub's join code (phase 7, plan 07-04; POL-01, D-14, the stored
half): hub_store(..., join_code=True) with a waiting time adds "join_code": true to the hub_pending entry of
tracker-machine.json, pending_joins() reports it while the join waits, and every end of the wait drops it.
Run: python -m unittest discover -s tests -p "test_pending_join_code.py"

Isolation: as tests/test_setup_tracker.py, whose Home, addresses, tokens and times this file uses: a temp TRACKER_HOME
per test, a made-up host name, no port, no network, every subprocess.run refused. No failure message holds a token.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import tracker  # noqa: E402
import test_setup_tracker as st  # noqa: E402  (read only; st.Home, so that its tests are not collected here)


def waiting(created, **more):
    return dict({"created": created, "expired": False}, **more)


class Marker(st.Home):

    def mark(self, url, token, created):
        """hub_store with join_code=True; created None: no waiting time."""
        try:
            return tracker.hub_store(url, token, pending=created, join_code=True)
        except TypeError:
            self.fail("tracker.hub_store does not take join_code")

    def stored(self):
        """hub_pending of the machine file, None when the key is missing."""
        return self.read(self.mfile).get("hub_pending")

    def test_a_join_code_wait_is_marked(self):
        self.machine()
        self.assertEqual(self.mark(st.A, st.TJ, st.C1), ("added", ""))
        want = {st.A: waiting(st.C1, join_code=True)}
        self.assertEqual(tracker.pending_joins(), want)
        self.assertEqual(self.stored(), want)
        self.assertEqual(st.read_bytes(self.mfile).decode("utf-8").count(st.TJ), 1)
        self.assertFalse(st.TJ in json.dumps(self.stored()), "the token is inside hub_pending")
        before = self.state()
        self.assertEqual(self.mark(st.A, st.TJ, st.C1), ("already", ""))
        self.assertTrue(self.state() == before, "the same call again changed a file")

    def test_the_flag_without_a_waiting_time_does_nothing(self):
        self.machine()
        self.assertEqual(self.mark(st.A, st.TJ, None), ("added", ""))
        self.assertIsNone(self.stored())
        self.assertEqual(tracker.pending_joins(), {})

    def test_the_last_store_decides(self):
        self.machine()
        self.assertEqual(self.mark(st.A, st.TJ, st.C1), ("added", ""))
        self.assertEqual(tracker.hub_store(st.A, st.TJ, pending=st.C1), ("added", ""))
        self.assertEqual(self.stored(), {st.A: waiting(st.C1)})
        self.assertEqual(self.mark(st.A, st.TJ, st.C1), ("added", ""))
        self.assertEqual(self.stored(), {st.A: waiting(st.C1, join_code=True)})
        # an entry an older version wrote: no key
        self.machine(hubs=[{"url": st.A}], hub_tokens={st.A: st.TJ}, hub_pending={st.A: waiting(st.C1)})
        self.assertEqual(self.mark(st.A, st.TJ, st.C1), ("added", ""))
        self.assertEqual(self.stored(), {st.A: waiting(st.C1, join_code=True)})

    def test_every_end_of_the_wait_drops_the_mark(self):
        ends = (("hub --add", lambda: self.assertEqual(self.call("hub", "--add", st.A, "--token", st.TB)[0], 0)),
                ("hub_unstore", lambda: self.assertEqual(tracker.hub_unstore(st.A), (True, ""))),
                ("clear_pending", lambda: self.assertEqual(tracker.clear_pending(st.A), "")))
        for name, end in ends:
            with self.subTest(end=name):
                self.machine()
                self.assertEqual(self.mark(st.A, st.TJ, st.C1), ("added", ""))
                end()
                self.assertIsNone(self.stored())
                self.assertEqual(tracker.pending_joins(), {})
        self.machine()
        self.assertEqual(self.mark(st.A, st.TJ, st.C1), ("added", ""))
        self.assertEqual(tracker.expire_pending(st.A), "")
        want = {st.A: {"created": st.C1, "expired": True}}
        self.assertEqual(self.stored(), want)
        self.assertEqual(tracker.pending_joins(), want)

    def test_only_a_true_mark_on_a_waiting_join_is_reported(self):
        entries = {"http://a:1": waiting(st.C1, join_code=True),
                   "http://b:1": waiting(st.C1, join_code=1),
                   "http://c:1": waiting(st.C1, join_code="yes"),
                   "http://d:1": waiting(st.C1, join_code="true"),
                   "http://e:1": waiting(st.C1, join_code=False),
                   "http://f:1": {"created": st.C1, "expired": True, "join_code": True},
                   "http://g:1": waiting(st.C1)}
        self.machine(hub_pending=entries)
        got = tracker.pending_joins()
        self.assertEqual(sorted(got), sorted(entries))
        self.assertEqual(got.pop("http://a:1"), waiting(st.C1, join_code=True))
        self.assertEqual(got.pop("http://f:1"), {"created": st.C1, "expired": True})
        for url, entry in got.items():
            with self.subTest(url=url):
                self.assertEqual(entry, waiting(st.C1))

    def test_the_mark_survives_a_new_process(self):
        self.machine()
        self.assertEqual(self.mark(st.A, st.TJ, st.C1), ("added", ""))
        code = "import json, sys; sys.path.insert(0, sys.argv[1]); import tracker; " \
               "print(json.dumps(tracker.pending_joins()))"
        child = subprocess.Popen([sys.executable, "-c", code, ROOT], env=dict(os.environ), stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, encoding="utf-8")
        out, _ = child.communicate(timeout=60)
        self.assertEqual(child.returncode, 0)
        self.assertEqual(json.loads(out), {st.A: waiting(st.C1, join_code=True)})

    def test_the_backup_settings_leave_the_mark_out(self):
        self.machine()
        self.assertEqual(self.mark(st.A, st.TJ, st.C1), ("added", ""))
        info = self.read(self.mfile)
        self.assertEqual(info["hub_pending"], {st.A: waiting(st.C1, join_code=True)})
        out = tracker.safe_machine_settings(info)
        text = json.dumps(out)
        self.assertNotIn("hub_pending", out)
        self.assertNotIn("join_code", text)
        self.assertFalse(st.TJ in text, "the token is in the backup settings")


if __name__ == "__main__":
    unittest.main()
