"""Session move step 1: the pack and state stores, with two fake laptops sharing (or not yet sharing) a folder."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tracker_move as move  # noqa: E402

ONE, TWO, HOME = "1" * 32, "2" * 32, "3" * 32
SID = "11111111-2222-3333-4444-555555555555"
NEW = "aaaaaaaa-2222-3333-4444-555555555555"  # the ID after /clear


def offer_of(store, sender=ONE, ids=(SID,), parent="", to=""):
    return {"ids": list(ids), "parent": parent, "route": "office", "profile": "work", "from": sender,
            "from_label": "laptop", "to": to, "to_label": "", "name": "s", "size": 3, "sha256": "0" * 64,
            "pack": f"{store.key_for(list(ids))}/packs/{'a' * 32}.zip"}


class Stores(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "shared")
        self.one, self.two = move.FolderStateStore(self.root), move.FolderStateStore(self.root)

    def state(self, store, ids=(SID,)):
        h = store.holder(list(ids))
        return h["state"], h["machine"], h["claimed_by"]

    def sent(self, **kw):
        r = self.one.offer(offer_of(self.one, **kw))
        self.assertIsNotNone(r)
        return r

    def test_nothing_offered(self):
        self.assertEqual(self.state(self.one), ("none", "", ""))
        self.assertEqual(self.one.list(), [])

    def test_offer_claim_arrive_and_back(self):
        r = self.sent()
        self.assertEqual((r["generation"], self.state(self.two)), (1, ("offered", ONE, "")))
        self.assertFalse(self.two.arrived(r, TWO), "no claim yet")
        self.assertEqual(self.two.claim(r, TWO), "ok")
        self.assertEqual(self.two.claim(r, TWO), "ok", "a second run of the same laptop")
        self.assertEqual(self.one.claim(r, HOME), "taken")
        self.assertEqual(self.state(self.one), ("offered", ONE, TWO))
        self.assertTrue(self.two.arrived(r, TWO))
        self.assertTrue(self.two.arrived(r, TWO))
        self.assertEqual(self.state(self.one), ("held", TWO, ""))
        self.assertEqual(self.one.claim(r, ONE), "taken")
        back = self.two.offer(offer_of(self.two, sender=TWO, parent=r["id"]))
        self.assertEqual((back["generation"], self.state(self.one)), (2, ("offered", TWO, "")))
        self.assertEqual([h["record"]["id"] for h in self.one.list()], [back["id"]])

    def test_offer_refused(self):
        r = self.sent()
        self.assertIsNone(self.one.offer(offer_of(self.one, parent=r["id"])), "not arrived yet")
        self.two.claim(r, TWO)
        self.two.arrived(r, TWO)
        self.assertIsNone(self.one.offer(offer_of(self.one, parent=r["id"])), "the session is on the other laptop")
        self.assertIsNone(self.two.offer(offer_of(self.two, sender=TWO)), "parent is not the newest")

    def test_release_gives_the_offer_back(self):
        r = self.sent()
        self.assertFalse(self.two.release(r, TWO))
        self.two.claim(r, TWO)
        self.assertTrue(self.two.release(r, TWO))
        self.assertEqual(self.state(self.one), ("offered", ONE, ""))
        self.assertEqual(self.two.claim(r, TWO), "ok")
        self.two.arrived(r, TWO)
        self.assertFalse(self.two.release(r, TWO), "it has arrived")

    def test_cancel_only_by_the_sender_while_unclaimed(self):
        r = self.sent()
        self.assertFalse(self.two.cancel(r, TWO))
        self.two.claim(r, TWO)
        self.assertFalse(self.one.cancel(r, ONE))
        self.two.release(r, TWO)
        self.assertTrue(self.one.cancel(r, ONE))
        self.assertEqual((self.state(self.one), self.two.claim(r, TWO)), (("none", "", ""), "taken"))
        self.assertEqual(self.sent()["generation"], 1)

    def test_offer_for_one_laptop(self):
        r = self.sent(to=HOME)
        self.assertEqual(self.two.claim(r, TWO), "taken")
        self.assertEqual(self.two.claim(r, HOME), "ok")

    def test_clear_gives_a_new_id_and_it_is_the_same_session(self):
        r = self.sent()
        self.two.claim(r, TWO)
        self.two.arrived(r, TWO)
        back = self.two.offer(offer_of(self.two, sender=TWO, parent=r["id"], ids=(NEW, SID)))
        self.assertEqual(back["generation"], 2)
        self.assertEqual(self.one.holder([SID])["record"]["id"], back["id"])
        self.assertEqual(self.one.holder([NEW])["record"]["id"], back["id"])
        self.assertEqual(os.listdir(self.root), [SID])
        self.assertEqual(len(self.one.list()), 1)

    def unsynced(self):
        """Two copies of the folder as they are now, as two laptops have them before the next sync."""
        roots = [os.path.join(self.tmp.name, n) for n in ("on-one", "on-two")]
        for d in roots:
            shutil.copytree(self.root, d)
        return [move.FolderStateStore(d) for d in roots], roots

    def sync(self, roots):
        for d in roots:
            shutil.copytree(d, self.root, dirs_exist_ok=True)

    def test_two_claims_before_the_sync_are_a_split(self):
        r = self.sent()
        (a, b), roots = self.unsynced()
        self.assertEqual((a.claim(r, TWO), b.claim(r, HOME)), ("ok", "ok"))
        self.sync(roots)
        self.assertEqual(self.state(self.one), ("split", "", ""))
        self.assertEqual(self.one.claim(r, TWO), "taken")

    def test_one_side_arrives_before_the_other_claim_syncs(self):
        r = self.sent()
        (a, b), roots = self.unsynced()
        self.assertEqual((a.claim(r, TWO), b.claim(r, HOME)), ("ok", "ok"))
        self.assertTrue(a.arrived(r, TWO))
        self.sync(roots)
        self.assertEqual(self.state(self.one), ("held", TWO, ""))
        self.assertFalse(self.one.arrived(r, HOME), "it must undo its copy")
        self.assertTrue(self.one.release(r, HOME))
        self.assertEqual(self.state(self.one), ("held", TWO, ""))

    def test_session_ids_in_any_case_and_nothing_else(self):
        r = self.sent(ids=(NEW,))
        self.assertEqual(self.one.holder([NEW.upper()])["record"]["id"], r["id"])
        for bad in ([], [""], ["x"], [NEW + " "], [None]):
            with self.assertRaises(ValueError, msg=bad):
                self.one.holder(bad)

    def test_a_newer_version_may_add_a_key_or_a_record_kind(self):
        r = self.sent()
        with open(os.path.join(self.records(), f"offer-{r['id']}.json"), "w", encoding="utf-8") as f:
            json.dump(dict(r, later="x"), f)
        with open(os.path.join(self.records(), f"later-{'e' * 32}.json"), "w") as f:
            f.write("{}")
        self.assertEqual(self.state(self.one), ("offered", ONE, ""))

    def test_cancel_and_claim_before_the_sync_are_a_split(self):
        r = self.sent()
        (a, b), roots = self.unsynced()
        self.assertTrue(a.cancel(r, ONE))
        self.assertEqual(b.claim(r, TWO), "ok")
        self.sync(roots)
        self.assertEqual(self.state(self.one)[0], "split")

    def test_two_offers_on_one_parent_are_a_split(self):
        r = self.sent()
        self.two.claim(r, TWO)
        self.two.arrived(r, TWO)
        (a, b), roots = self.unsynced()
        for s in (a, b):
            self.assertIsNotNone(s.offer(offer_of(s, sender=TWO, parent=r["id"])))
        self.sync(roots)
        self.assertEqual(self.state(self.one)[0], "split")
        self.assertEqual([h["state"] for h in self.one.list()], ["split"])

    def records(self):
        return os.path.join(self.root, SID, "records")

    def test_a_record_that_cannot_be_read_makes_the_session_unknown(self):
        r = self.sent()
        for body in (b"", b"{half", b"[]", b"\xff\xfe", b"x" * (move.MAX_RECORD + 1),
                     json.dumps({"event": "claim", "id": "b" * 32, "offer": r["id"], "machine": "../x"}).encode(),
                     json.dumps({"event": "claim", "id": "c" * 32, "offer": r["id"], "machine": TWO}).encode()):
            path = os.path.join(self.records(), f"claim-{'b' * 32}.json")
            with open(path, "wb") as f:
                f.write(body)
            self.assertEqual(self.state(self.one)[0], "unknown", body[:40])
            self.assertEqual(self.one.claim(r, TWO), "taken")
            os.remove(path)
        self.assertEqual(self.state(self.one)[0], "offered")

    def test_a_record_that_arrives_before_its_offer_makes_the_session_unknown(self):
        r = self.sent()
        self.two.claim(r, TWO)
        os.remove(os.path.join(self.records(), f"offer-{r['id']}.json"))
        self.assertEqual(self.state(self.one)[0], "unknown")

    def test_other_files_are_ignored(self):
        self.sent()
        for name in ("notes.txt", "offer-x.json", f"offer-{'d' * 32}.json.part", "desktop.ini"):
            with open(os.path.join(self.records(), name), "w") as f:
                f.write("junk")
        os.makedirs(os.path.join(self.root, "not-a-session"))
        self.assertEqual(self.state(self.one)[0], "offered")

    def test_a_bad_record_is_not_written(self):
        for change in ({"route": "moon"}, {"profile": "x"}, {"sha256": "zz"}, {"size": -1}, {"name": "a\nb"},
                       {"pack": "../../x.zip"}, {"from": "a b"}):
            with self.assertRaises(ValueError, msg=change):
                self.one.offer(dict(offer_of(self.one), **change))
        self.assertFalse(os.path.exists(self.root))


class Packs(unittest.TestCase):
    def test_save_fetch_remove(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = os.path.join(d, "p.zip"), os.path.join(d, "back", "p.zip")
            with open(src, "wb") as f:
                f.write(b"abc")
            store = move.FolderPackStore(os.path.join(d, "shared"))
            ref = store.save(SID, src)
            store.fetch(ref, out)
            with open(out, "rb") as f:
                self.assertEqual(f.read(), b"abc")
            self.assertEqual(len(os.listdir(os.path.join(d, "shared", SID, "packs"))), 1)
            store.remove(ref)
            store.remove(ref)
            with self.assertRaises(FileNotFoundError):
                store.fetch(ref, out)

    def test_a_reference_cannot_leave_the_folder(self):
        store = move.FolderPackStore("root")
        for ref in ("../x.zip", f"{SID}/packs/../../x.zip", f"/etc/{'a' * 32}.zip", f"{'-' * 36}/packs/{'a' * 32}.zip",
                    None):
            with self.assertRaises(ValueError, msg=ref):
                store.fetch(ref, "out")


if __name__ == "__main__":
    unittest.main()
