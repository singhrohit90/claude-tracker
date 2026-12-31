"""Fixes of the phase 6 review 1 findings (F1-F6, .planning/runs/20261221-1018-v2-backup/review-1b.md).

F1 the RES-01 label and tooltips claim no cause: a missing transcript may also be one Claude Code deleted
   (cleanupPeriodDays). F2 a row continued after /clear resumes the newest earlier id that has a transcript and is
   labelled only when none of its ids has one. F3 an unborn branch in the backup clone takes the remote's branch (its
   HEAD, else its heads), and "main" when the remote has none, never the local init.defaultBranch. F4 collect()
   calls running at the same time neither raise KeyError on the transcript cache nor mislabel WSL rows. F5 recover()
   removes git lock files a killed git step left. F6 the backup's tracker-config.json holds only the tracker's own
   settings (CONFIG_KEYS), never "hubs" or "profiles"; a file that does not parse is not copied.

Isolation as in tests/test_backup_run.py and tests/test_not_resumable.py (whose base classes these reuse): temp
folders through TRACKER_HOME, HOME and USERPROFILE, local bare repos only; git options are set per command (-c) or in
a test clone's own config, never globally.
Run: python -m unittest discover -s tests -p "test_backup_review1_fixes.py"
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import sys
import time
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import tracker  # noqa: E402
import tracker_backup as tb  # noqa: E402
import backup_fixtures as bf  # noqa: E402
import test_backup_run as br  # noqa: E402
import test_not_resumable as nr  # noqa: E402

LABEL = "not resumable (no saved conversation)"
CAUSES = ("ended before its first message", "cleanupPeriodDays")


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------- F1


class F1Wording(nr.Home):

    def test_the_label_claims_no_single_cause(self):
        self.assertEqual(tracker.NO_CONVERSATION, LABEL)
        a = nr.sid(101)
        self.events(nr.ev("start", a, 9), nr.ev("end", a, 5))
        text = self.list_text()
        self.assertIn("resume: " + LABEL, text)

    def test_the_page_and_hub_page_tooltips_name_both_causes(self):
        for name in ("tracker_page.html", "tracker_all.html"):
            with self.subTest(page=name):
                src = read(name)   # assertTrue, so a failure does not print the whole file
                self.assertTrue(LABEL in src, LABEL)
                self.assertFalse("(no conversation)" in src, "the old label")
                self.assertFalse("so there is no conversation to resume" in src, "the old tooltip")
                for c in CAUSES:
                    self.assertTrue(c in src, c)

    def test_readme_and_changelog_name_both_causes(self):
        for name in ("README.md", "CHANGELOG.md"):
            with self.subTest(doc=name):
                src = read(name)
                self.assertTrue(LABEL in src, LABEL)
                self.assertFalse("not resumable (no conversation)" in src, "the old label")
                self.assertTrue("cleanupPeriodDays" in src, "cleanupPeriodDays")


# ---------------------------------------------------------------- F2


class F2AfterClear(nr.Home):
    """/clear: the old id ends with reason "clear" and the new one starts in the same process (same pid), so
    link_clear hides the old id in the new row's prev."""

    PID = 424242

    def chain(self, *ids):
        es, m = [], 60
        for n, s in enumerate(ids):
            es.append(nr.ev("start", s, m, pid=self.PID, **({"source": "clear"} if n else {})))
            m -= 5
            es.append(nr.ev("end", s, m, pid=self.PID,
                            reason="clear" if n < len(ids) - 1 else "prompt_input_exit"))
        self.events(*es)

    def test_a_row_whose_newest_id_has_no_transcript_resumes_the_earlier_id(self):
        a, b = nr.sid(201), nr.sid(202)
        self.chain(a, b)
        self.transcript(a)
        rows = self.rows()
        r = rows[b]
        self.assertEqual(r["prev"], [a])
        self.assertNotEqual(r["state"], "running")
        self.assertFalse(r.get("no_conversation"))
        self.assertIn(f'claude --resume "{a}"', tracker.resume_cmd(r))
        self.assertNotIn(LABEL, self.list_text())
        i = self.snap_items()[b]
        self.assertEqual((i["no_conversation"], i["resume"]), (False, tracker.resume_cmd(r)))

    def test_the_newest_earlier_id_with_a_transcript_is_chosen(self):
        a, b, c = nr.sid(211), nr.sid(212), nr.sid(213)
        self.chain(a, b, c)
        self.transcript(a)
        self.transcript(b)
        r = self.rows()[c]
        self.assertEqual(r["prev"], [a, b])
        self.assertIn(f'claude --resume "{b}"', tracker.resume_cmd(r))

    def test_the_row_own_transcript_still_wins(self):
        a, b = nr.sid(221), nr.sid(222)
        self.chain(a, b)
        self.transcript(a)
        self.transcript(b)
        self.assertIn(f'claude --resume "{b}"', tracker.resume_cmd(self.rows()[b]))

    def test_a_row_none_of_whose_ids_has_a_transcript_is_labelled(self):
        a, b = nr.sid(231), nr.sid(232)
        self.chain(a, b)
        r = self.rows()[b]
        self.assertEqual(r["prev"], [a])
        self.assertTrue(r.get("no_conversation"))
        self.assertEqual(tracker.resume_cmd(r), "")


# ---------------------------------------------------------------- F4


class _RacyFound(dict):
    """The transcript cache as a concurrent collect() sees it: between this thread's membership check and its
    next read, another thread removes the entry (the check returns True, the key is gone)."""

    def __contains__(self, k):
        hit = dict.__contains__(self, k)
        if hit:
            dict.pop(self, k, None)
        return hit


class F4Concurrent(nr.Home):

    def test_a_concurrent_removal_of_a_remembered_miss_raises_no_key_error(self):
        a = nr.sid(301)
        self.events(nr.ev("start", a, 2))
        self.assertEqual(self.rows()[a]["state"], "running")
        self.assertEqual(tracker.transcript_of(a, ""), "")    # the miss is remembered
        self.events(nr.ev("end", a, 1))
        with unittest.mock.patch.object(tracker, "_found", _RacyFound(tracker._found)):
            r = self.rows()[a]                                # the old check-then-del raised KeyError here
        self.assertEqual(r["state"], "exited")

    def test_a_collect_without_wsl_in_the_middle_of_one_with_wsl_cannot_unlabel_wsl_rows(self):
        root = os.path.join(self.home, "root")
        wh = os.path.join(root, "home", "u", ".claude")
        os.makedirs(os.path.join(wh, "projects"))
        with open(os.path.join(self.home, "tracker-wsl.json"), "w") as f:
            json.dump({"distro": "D", "user": "u", "root": root}, f)
        gone, kept = nr.sid(311), nr.sid(312)
        self.events(nr.ev("start", gone, 30, cwd="/home/u/proj", pid=77), nr.ev("end", gone, 29),
                    nr.ev("start", kept, 30, cwd="/home/u/proj", pid=78), nr.ev("end", kept, 29), folder=wh)
        self.transcript(kept, projects=os.path.join(wh, "projects"))
        real_live, real_collect, done = tracker.live_sessions, tracker.collect, []

        def live(*a, **k):   # another thread's collect(wsl=False) runs between this one's setup and its rows
            if not done:
                done.append(1)
                real_collect(show_all=True, wsl=False)
            return real_live(*a, **k)

        with unittest.mock.patch.object(tracker, "live_sessions", side_effect=live):
            rows = self.rows(wsl=True)
        self.assertTrue(done)
        self.assertEqual((rows[gone]["host"], rows[gone]["state"]), ("wsl", "exited"))
        self.assertTrue(rows[gone].get("no_conversation"))
        self.assertFalse(rows[kept].get("no_conversation"))
        self.assertIn("claude --resume " + kept, tracker.resume_cmd(rows[kept]))


# ---------------------------------------------------------------- F3


def init_bare(where, head):
    path = os.path.join(where, "remote.git")
    bf.run_git("-c", "init.defaultBranch=" + head, "init", "-q", "--bare", path)
    return path


def clone_as(remote, path, default):
    """A fresh clone of an empty remote whose unborn branch is this laptop's own init.defaultBranch: protocol v0, so
    git does not take the name the remote's unborn HEAD advertises (as older git and some hosts do)."""
    bf.run_git("-c", "init.defaultBranch=" + default, "-c", "protocol.version=0", "clone", "-q", remote, path)
    return path


def data_heads(remote):
    out = bf.run_git("--git-dir", remote, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()
    return sorted(h for h in out if not h.startswith("phone-view-"))


class F3Branch(br.Base):

    def two_homes(self):
        bf.write_machine(self.personal, br.MID)
        br.write_text(os.path.join(self.personal, "session-events.jsonl"), br.line("a1"))
        home_b = os.path.join(self.root, ".claude-b")
        bf.write_machine(home_b, br.MID2)
        br.write_text(os.path.join(home_b, "session-events.jsonl"), br.line("b1"))
        return home_b

    def test_two_laptops_with_different_default_branches_back_up_to_one_branch(self):
        remote = init_bare(self.root, "trunk")
        a = clone_as(remote, os.path.join(self.root, "clone-a"), "alpha")
        b = clone_as(remote, os.path.join(self.root, "clone-b"), "beta")
        self.assertEqual((bf.branch_of(a), bf.branch_of(b)), ("alpha", "beta"))
        home_b = self.two_homes()
        ok, msg = self.backup(a)
        self.assertTrue(ok, msg)
        ok, msg = self.backup(b, home=home_b)
        self.assertTrue(ok, msg)
        self.assertEqual(data_heads(remote), ["main"])
        files = bf.remote_files(remote, "main")
        self.assertIn("machines/m1/session-events.jsonl", files)
        self.assertIn("machines/m2/session-events.jsonl", files)

    def test_a_remote_whose_head_names_a_branch_gets_the_backup_on_that_branch(self):
        remote = init_bare(self.root, "trunk")
        a = clone_as(remote, os.path.join(self.root, "clone-a"), "alpha")   # cloned while the remote was empty
        bf.push_from_other(remote, self.root, {"README.md": "base\n"})       # then trunk was made
        self.assertEqual(data_heads(remote), ["trunk"])
        self.two_homes()
        ok, msg = self.backup(a)
        self.assertTrue(ok, msg)
        self.assertEqual(data_heads(remote), ["trunk"])
        self.assertIn("machines/m1/session-events.jsonl", bf.remote_files(remote, "trunk"))
        self.assertIn("README.md", bf.remote_files(remote, "trunk"))

    def test_main_made_by_another_laptop_is_used_when_the_remote_head_names_no_branch(self):
        remote = init_bare(self.root, "trunk")   # HEAD names trunk, which never exists
        a = clone_as(remote, os.path.join(self.root, "clone-a"), "main")
        b = clone_as(remote, os.path.join(self.root, "clone-b"), "master")
        home_b = self.two_homes()
        ok, msg = self.backup(a)
        self.assertTrue(ok, msg)
        self.assertEqual(data_heads(remote), ["main"])
        ok, msg = self.backup(b, home=home_b)
        self.assertTrue(ok, msg)
        self.assertEqual(data_heads(remote), ["main"])
        self.assertIn("machines/m2/session-events.jsonl", bf.remote_files(remote, "main"))
        self.assertEqual(bf.branch_of(b), "main")

    def test_a_born_branch_is_kept(self):
        remote, clone, branch = self.repo(seed=True)
        self.assertEqual(tb.data_branch(clone), branch)


# ---------------------------------------------------------------- F5


def leftover(path):
    """Make a lock file old enough for recover() to treat it as a leftover (review 2, N2: a young one may be live)."""
    t = time.time() - tb.LOCK_AGE * tb.GIT_TIMEOUT - 60
    os.utime(path, (t, t))


class F5Locks(br.Base):

    def test_lock_files_a_killed_git_step_left_are_removed_and_the_backup_works(self):
        remote, clone, branch = self.repo(seed=True)
        bf.write_machine(self.personal, br.MID)
        events = os.path.join(self.personal, "session-events.jsonl")
        br.write_text(events, br.line("s1"))
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        locks = [os.path.join(clone, ".git", "index.lock"), os.path.join(clone, ".git", "HEAD.lock"),
                 os.path.join(clone, ".git", "refs", "heads", branch + ".lock")]
        for p in locks:
            br.write_bytes(p, b"")
            leftover(p)
        br.write_text(events, br.line("s1") + br.line("s1", "end"))
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        self.assertIn("index.lock", msg)
        self.assertIn("removed", msg)
        for p in locks:
            self.assertFalse(os.path.exists(p), p)
        self.assertEqual(br.blob(remote, branch + ":" + br.EVENTS), (br.line("s1") + br.line("s1", "end")).encode())

    def test_recover_removes_a_lock_in_a_branch_subfolder_and_says_so(self):
        remote, clone, branch = self.repo(seed=True)
        nested = os.path.join(clone, ".git", "refs", "heads", "team", "x.lock")
        idx = os.path.join(clone, ".git", "index.lock")
        br.write_bytes(nested, b"")
        br.write_bytes(idx, b"")
        leftover(nested)
        leftover(idx)
        note = tb.recover(clone)
        self.assertFalse(os.path.exists(nested))
        self.assertFalse(os.path.exists(idx))
        self.assertIn("index.lock", note)
        self.assertEqual(tb.recover(clone), "")   # nothing left: no note


# ---------------------------------------------------------------- F6


SECRET = "user" + ":" + "pass"   # built from parts, as test_backup_run's markers


class F6Config(br.Base):

    def scan(self, remote, clone):
        for f in bf.work_files(clone):
            self.assertNotIn(SECRET.encode(), br.read_bytes(f), f)
        blobs = bf.remote_blobs(remote)
        self.assertTrue(blobs)
        for n, data in enumerate(blobs):
            self.assertNotIn(SECRET.encode(), data, f"remote blob {n}")

    def test_hubs_profiles_and_unknown_keys_never_reach_the_backup(self):
        remote, clone, branch = self.repo()
        bf.write_machine(self.personal, br.MID)
        br.write_text(os.path.join(self.personal, "session-events.jsonl"), br.line("s1"))
        cfg = {"notify": False, "hubs": ["https://" + SECRET + "@example.invalid"],
               "profiles": [{"dir": self.personal, "label": "personal"}],
               "areas": [{"name": "a", "env": "windows", "folders": ["C:/demo"]}], "made_up": 1}
        config = b"\xef\xbb\xbf" + json.dumps(cfg, indent=2).replace("\n", "\r\n").encode("utf-8") + b"\r\n"
        br.write_bytes(os.path.join(self.personal, "tracker-config.json"), config)
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        got = br.blob(remote, branch + ":machines/m1/tracker-config.json")
        want = {"notify": False, "areas": cfg["areas"]}
        self.assertEqual(got, (json.dumps(want, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        self.scan(remote, clone)

    def test_a_config_that_does_not_parse_is_not_copied(self):
        remote, clone, branch = self.repo()
        bf.write_machine(self.personal, br.MID)
        br.write_text(os.path.join(self.personal, "session-events.jsonl"), br.line("s1"))
        br.write_bytes(os.path.join(self.personal, "tracker-config.json"),
                       b'{"hubs": ["https://' + SECRET.encode() + b'@example.invalid"], ')
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        self.assertIn("tracker-config.json", msg)
        self.assertNotIn("machines/m1/tracker-config.json", bf.remote_files(remote, branch))
        self.assertFalse(os.path.exists(os.path.join(clone, "machines", "m1", "tracker-config.json")))
        self.scan(remote, clone)


if __name__ == "__main__":
    unittest.main()
