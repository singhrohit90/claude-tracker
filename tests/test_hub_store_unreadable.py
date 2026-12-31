"""Tests for plan 07-03 (POL-01, D-13): a snapshot store that exists but cannot be read or parsed is not "never
pushed", so a second pairing code of a machine does not replace the entry already bound to it.
Run: python -m unittest discover -s tests -p "test_hub_store_unreadable.py"
Every test works in its own temp TRACKER_HOME (Home in test_setup_hub.py, which asserts that its files lie inside it);
no socket is opened and no real ~/.claude is read. Codes and tokens are never put into a failure message or a subTest
label."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import os
import sys
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_setup_hub as hubbase  # noqa: E402

th = hubbase.th
OTHER_MID = "fedcba9876543210fedcba9876543210"
NOT_JSON = b"not json"


def put(path, data):
    with open(path, "wb") as f:
        f.write(data)


class StoreCase(hubbase.Home):
    """A hub with one accepted machine, and a store file of the test's choosing."""

    def write_store(self, data):
        put(th.store_path(), data)

    def working(self):
        """Accept a first code of the machine; its token."""
        code, token = self.make()
        self.assertEqual(th.accept_code(code, now=hubbase.NOW), ("home desktop", ""))
        return token

    def assert_kept(self, stale_code, working_token):
        """The stale code is refused and neither file changes. The answer is compared first, so a failure names the
        reason and prints no token."""
        hub_before = hubbase.state_of(th.hub_path())
        is_file = os.path.isfile(th.store_path())
        store_before = hubbase.state_of(th.store_path()) if is_file else None
        self.assertEqual(th.accept_code(stale_code, now=hubbase.NOW + 5), (None, hubbase.ON_HUB("home desktop")))
        self.assertEqual(hubbase.state_of(th.hub_path()), hub_before)
        self.assertEqual([e["sha256"] for e in self.entries()], [hubbase.sha256(working_token)])
        if is_file:
            self.assertEqual(hubbase.state_of(th.store_path()), store_before)

    def assert_each_kept(self, stores):
        """stores: (short name, bytes). The hub file is written back first, so one failure cannot change what the next
        case sees."""
        token = self.working()
        stale, _ = self.make()
        saved = hubbase.read_bytes(th.hub_path())
        for name, data in stores:
            with self.subTest(name):
                put(th.hub_path(), saved)
                self.write_store(data)
                self.assert_kept(stale, token)


class Tracer(StoreCase):
    def test_an_old_code_cannot_replace_a_machine_while_the_store_is_broken(self):
        token = self.working()
        self.assertEqual(self.push(th.Hub(), token, hubbase.MID), hubbase.OK)
        stale, stale_token = self.make()
        self.write_store(NOT_JSON)
        self.assert_kept(stale, token)
        self.assertEqual(self.push(th.Hub(), stale_token, hubbase.MID), hubbase.NO_TOKEN)
        self.assertEqual(self.push(th.Hub(), token, hubbase.MID), hubbase.OK)


class StoreStates(StoreCase):
    def test_a_store_that_cannot_be_opened_keeps_the_entry(self):
        token = self.working()
        stale, _ = self.make()
        os.mkdir(th.store_path())   # a folder at the store's path: it is there and no read of it works
        with unittest.mock.patch.object(th, "_IO_WAIT", 0):   # Windows tries the refused open several times
            self.assert_kept(stale, token)

    def test_a_store_that_is_not_utf8_keeps_the_entry(self):
        token = self.working()
        stale, _ = self.make()
        self.write_store(b"\xff\xfe\x00")
        self.assert_kept(stale, token)

    def test_a_store_that_is_not_json_keeps_the_entry(self):
        self.assert_each_kept([("empty", b""), ("blank", b"  \n\n"),
                               ("truncated", b'{"format": 1, "machines": {"' + hubbase.MID.encode("ascii")),
                               ("nested too deep", b"[" * 100000)])

    def test_json_that_is_not_a_store_keeps_the_entry(self):
        self.assert_each_kept([("a list", b"[]"), ("null", b"null"), ("a string", b'"store"'),
                               ("no format", b'{"machines": {}}'), ("format 2", b'{"format": 2, "machines": {}}'),
                               ("format as text", b'{"format": "1", "machines": {}}'),
                               ("format true", b'{"format": true, "machines": {}}'), ("no machines", b'{"format": 1}'),
                               ("machines null", b'{"format": 1, "machines": null}'),
                               ("machines a list", b'{"format": 1, "machines": []}')])

    def test_the_same_code_pasted_again_is_refused_again_and_changes_nothing(self):
        token = self.working()
        stale, _ = self.make()
        self.write_store(NOT_JSON)
        self.assert_kept(stale, token)
        self.assert_kept(stale, token)

    def test_after_remove_the_same_code_adds_the_machine(self):
        token = self.working()
        stale, stale_token = self.make()
        self.write_store(NOT_JSON)
        self.assert_kept(stale, token)
        store = hubbase.state_of(th.store_path())
        self.assertEqual(th.remove_machine("home desktop"), (True, ""))
        self.assertEqual(th.accept_code(stale, now=hubbase.NOW + 6), ("home desktop", ""))
        self.assertEqual([e["sha256"] for e in self.entries()], [hubbase.sha256(stale_token)])
        self.assertEqual(hubbase.state_of(th.store_path()), store)

    def test_a_broken_store_does_not_stop_a_new_machine(self):
        self.write_store(NOT_JSON)
        store = hubbase.state_of(th.store_path())
        code, token = self.make()
        self.assertEqual(th.accept_code(code, now=hubbase.NOW), ("home desktop", ""))
        self.assertEqual([e["sha256"] for e in self.entries()], [hubbase.sha256(token)])
        self.assertEqual(hubbase.state_of(th.store_path()), store)

    def test_no_store_file_still_replaces_an_unused_entry(self):
        self.working()
        second, token = self.make()
        self.assertFalse(os.path.exists(th.store_path()))
        self.assertEqual(th.accept_code(second, now=hubbase.NOW + 5), ("home desktop", ""))
        self.assertEqual([e["sha256"] for e in self.entries()], [hubbase.sha256(token)])

    def test_a_readable_store_without_this_machine_still_replaces_the_entry(self):
        self.working()
        second, _ = self.make()
        self.write_store(b'{"format": 1, "machines": {}}\n')
        self.assertEqual(th.accept_code(second, now=hubbase.NOW + 5), ("home desktop", ""))
        # a store a real Hub wrote after only another machine pushed
        other, other_token = self.make(mid=OTHER_MID, label="work laptop")
        self.assertEqual(th.accept_code(other, now=hubbase.NOW + 6), ("work laptop", ""))
        self.assertEqual(self.push(th.Hub(), other_token, OTHER_MID), hubbase.OK)
        stored = hubbase.read_json(th.store_path())["machines"]
        self.assertEqual(list(stored), [OTHER_MID])
        third, token = self.make()
        self.assertEqual(th.accept_code(third, now=hubbase.NOW + 7), ("home desktop", ""))
        self.assertEqual([e["sha256"] for e in self.entries()],
                         [hubbase.sha256(other_token), hubbase.sha256(token)])


if __name__ == "__main__":
    unittest.main()
