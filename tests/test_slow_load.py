"""Page load time: one collect lists the projects folders once and reads each folder's HANDOFF files once, however
many rows there are. Counted, not timed. Everything runs in a TemporaryDirectory through TRACKER_HOME. Run:
python -m unittest discover -s tests
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import glob
import os
import sys
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import tracker  # noqa: E402
import test_not_resumable as nr  # noqa: E402  (the temp-home fixture: events, transcript, rows)


class OneListing(nr.Home):
    def test_many_missing_transcripts_cost_one_listing_and_no_glob(self):
        for n in range(1, 21):
            self.events(nr.ev("start", nr.sid(n), 30), nr.ev("end", nr.sid(n), 20))
        found = self.transcript(nr.sid(1))
        projects = tracker.path("projects")
        listed, real_scandir = [], os.scandir
        globbed, real_glob = [], glob.glob

        def scandir(p="."):
            listed.append(tracker.norm(p))
            return real_scandir(p)

        def spy(pattern, *a, **k):
            if pattern.endswith(".jsonl"):
                globbed.append(pattern)
            return real_glob(pattern, *a, **k)

        with unittest.mock.patch.object(tracker.os, "scandir", scandir), \
                unittest.mock.patch.object(tracker.glob, "glob", spy):
            rows = self.rows()
        self.assertEqual(listed.count(tracker.norm(projects)), 1)
        self.assertEqual(globbed, [])
        self.assertFalse(rows[nr.sid(1)]["no_conversation"])
        self.assertTrue(rows[nr.sid(2)]["no_conversation"])
        self.assertEqual(tracker.transcript_of(nr.sid(1), ""), found)

    def test_no_search_no_listing(self):
        self.events(nr.ev("start", nr.sid(1), 30, transcript=self.transcript(nr.sid(1))), nr.ev("end", nr.sid(1), 20))
        with unittest.mock.patch.object(tracker.TranscriptIndex, "_list", side_effect=AssertionError):
            self.assertFalse(self.rows()[nr.sid(1)]["no_conversation"])

    def test_the_index_finds_what_the_glob_finds(self):
        first, second = os.path.join(self.home, "projects"), os.path.join(self.home, "other")
        a, b = nr.sid(1), nr.sid(2)
        self.transcript(a)
        self.transcript(a, second)
        self.transcript(b, second)
        os.makedirs(os.path.join(first, ".hidden"))
        with open(os.path.join(first, ".hidden", nr.sid(3) + ".jsonl"), "w"):
            pass
        with open(os.path.join(first, "stray"), "w"):
            pass
        dirs = [first, os.path.join(self.home, "nowhere"), second]
        index = tracker.TranscriptIndex(dirs)
        for s in (a, b, a.upper(), nr.sid(3), nr.sid(4)):
            globbed = [h for p in dirs for h in glob.glob(os.path.join(glob.escape(p), "*", s + ".jsonl"))]
            self.assertEqual(index.hits(s), globbed[:1], s)

    def test_rows_of_one_folder_read_its_handoff_once_and_each_gets_its_own(self):
        work = os.path.join(self.home, "work")
        os.makedirs(work)
        for n in (1, 2, 3):
            self.events(nr.ev("start", nr.sid(n), 30, cwd=work), nr.ev("end", nr.sid(n), 20))
        for n in (1, 2):
            with open(os.path.join(work, f"HANDOFF-{n}.md"), "w", encoding="utf-8") as f:
                f.write(f"Owner: {nr.sid(n)} (row {n})\n\n## Next steps\n1. step {n}\n")
        read, real = [], tracker._handoff_files
        with unittest.mock.patch.object(tracker, "_handoff_files", lambda cwd: read.append(cwd) or real(cwd)):
            rows = self.rows()
        self.assertEqual(read, [work])
        self.assertEqual([(rows[nr.sid(n)]["handoff"] or {}).get("next") for n in (1, 2, 3)],
                         ["step 1", "step 2", None])


if __name__ == "__main__":
    unittest.main()
