"""RES-01: a session with no conversation is labelled "not resumable (no saved conversation)" and gets no resume
command.

A row that is not running and whose transcript transcript_of() cannot find (a session opened and closed before its
first message, a conversation Claude Code deleted) cannot be resumed: `claude --resume
<id>` says the session does not exist. Such a row stays in the list, labelled, with no resume command anywhere one is
printed (list text, page, backup README). Not labelled: a running row (no transcript exists before the first
message), a WSL row while WSL's projects folder cannot be read, and a row with a transcript but no start line.
A window with neither a start line nor a transcript (such as the `claude -r` list) is not a session: no row.
A running row with no transcript yet has no resume command either ("nothing to resume yet").

Everything runs in a TemporaryDirectory through TRACKER_HOME; nothing reads ~/.claude. Run:
python -m unittest discover -s tests
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import contextlib
import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)   # the page harnesses of test_page_profiles and test_page_all, also when run as tests.<name>
import tracker  # noqa: E402
import tracker_web  # noqa: E402
import test_page_profiles as pp  # noqa: E402  (the page harness: run_page, NODE)

LABEL = "not resumable (no saved conversation)"


def sid(n):
    """A session id shaped like Claude Code's (built, not typed, so no literal id is repeated in the file)."""
    return f"{n:08x}-0000-4000-8000-{n:012x}"


def ev(kind, s, minutes, **extra):
    t = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=minutes)).isoformat()
    e = {"at": t, "event": kind, "session_id": s}
    if kind == "start":
        e.update(source="startup", cwd=r"C:\demo\proj", pid=0, entrypoint="cli")
    else:
        e.update(reason="other", pid=0)
    e.update(extra)
    return e


class Home(unittest.TestCase):
    """A temp TRACKER_HOME with session-events.jsonl and a projects folder."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = self.tmp.name
        p = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home})
        p.start()
        self.addCleanup(p.stop)
        os.makedirs(os.path.join(self.home, "projects", "C--demo-proj"))
        tracker._found.clear()
        self.addCleanup(tracker._found.clear)

    def events(self, *es, folder=None):
        with open(os.path.join(folder or self.home, "session-events.jsonl"), "a", encoding="utf-8") as f:
            f.write("".join(json.dumps(e) + "\n" for e in es))

    def transcript(self, s, projects=None):
        f = os.path.join(projects or os.path.join(self.home, "projects"), "C--demo-proj", s + ".jsonl")
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "user", "message": {"content": "hi"}}) + "\n")
        return f

    def rows(self, wsl=False):
        return {r["id"]: r for r in tracker.collect(show_all=True, wsl=wsl)[0]}

    def list_text(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            tracker.cmd_list([])
        return out.getvalue()

    def snap_items(self):
        s = tracker_web.snapshot(show_all=True, wsl=False, local=False)
        return {i["id"]: i for g in s["groups"].values() for i in g}


class Labelled(Home):
    def test_an_id_with_only_an_end_line_and_no_transcript_is_not_a_session(self):
        a = sid(1)
        self.events(ev("end", a, 5))                  # what `claude -r` or `claude mcp list` in a session writes
        self.assertNotIn(a, self.rows())
        self.assertNotIn(a, self.list_text())
        self.assertNotIn(a, self.snap_items())

    def test_a_session_opened_and_closed_before_its_first_message_is_labelled(self):
        b = sid(2)
        gone = os.path.join(self.home, "projects", "C--demo-proj", b + ".jsonl")   # named at start, never written
        self.events(ev("start", b, 30, transcript=gone), ev("end", b, 29, reason="prompt_input_exit"))
        r = self.rows()[b]
        self.assertEqual(r["state"], "exited")
        self.assertTrue(r.get("no_conversation"))
        self.assertEqual(tracker.resume_cmd(r), "")
        self.assertIn(LABEL, self.list_text())

    def test_the_backup_readme_shows_the_label_not_a_command(self):
        c = sid(3)
        self.events(ev("start", c, 30), ev("end", c, 29))
        with open(os.path.join(self.home, "session-intent.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"at": ev("end", c, 28)["at"], "session_id": c, "intent": "park", "name": "p"}) + "\n")
        rows = list(self.rows().values())
        md = tracker.phone_markdown(tracker.phone_groups(rows, comments={}))
        self.assertIn(LABEL, md)
        self.assertNotIn("--resume", md)


class NotLabelled(Home):
    def test_a_running_row_with_no_transcript_yet_has_nothing_to_resume_yet(self):
        a = sid(11)
        self.events(ev("start", a, 2))               # pid 0 and started minutes ago: running
        r = self.rows()[a]
        self.assertEqual(r["state"], "running")
        self.assertFalse(r.get("no_conversation"))
        self.assertEqual(tracker.resume_cmd(r), "")
        self.assertTrue(self.snap_items()[a]["nothing_yet"])
        self.transcript(a)                             # the first message is written
        self.assertIn(f'claude --resume "{a}"', tracker.resume_cmd(self.rows()[a]))

    def test_a_row_with_a_transcript_but_no_start_line_is_unchanged(self):
        a = sid(12)
        self.events(ev("end", a, 5))
        self.transcript(a)
        r = self.rows()[a]
        self.assertFalse(r.get("no_conversation"))
        self.assertIn(f'claude --resume "{a}"', tracker.resume_cmd(r))
        self.assertNotIn(LABEL, self.list_text())
        self.assertFalse(self.snap_items()[a]["no_conversation"])

    def test_a_session_with_a_conversation_is_unchanged(self):
        a = sid(13)
        self.events(ev("start", a, 30), ev("end", a, 20))
        self.transcript(a)
        r = self.rows()[a]
        self.assertFalse(r.get("no_conversation"))
        self.assertIn(f'claude --resume "{a}"', tracker.resume_cmd(r))

    def test_a_transcript_written_after_an_earlier_look_found_none_counts_once_the_session_stops(self):
        # The page looks for transcripts every refresh; a look before the first message finds none and that miss
        # is remembered for FIND_AGAIN_SECONDS. Once the session has ended it must be looked for again.
        a = sid(14)
        self.events(ev("start", a, 2))
        self.assertEqual(self.rows()[a]["state"], "running")
        self.assertEqual(tracker.transcript_of(a, ""), "")    # the miss is now remembered
        self.transcript(a)
        self.events(ev("end", a, 1))
        r = self.rows()[a]
        self.assertEqual(r["state"], "exited")
        self.assertFalse(r.get("no_conversation"))


class WslRows(Home):
    """A fake distro root in the temp folder stands in for \\\\wsl.localhost\\<distro> (as tests/test_tracker.py)."""

    def setUp(self):
        super().setUp()
        self.root = os.path.join(self.home, "root")
        self.wh = os.path.join(self.root, "home", "u", ".claude")
        os.makedirs(self.wh)
        with open(os.path.join(self.home, "tracker-wsl.json"), "w") as f:
            json.dump({"distro": "D", "user": "u", "root": self.root}, f)
        self.s = sid(21)
        self.events(ev("start", self.s, 30, cwd="/home/u/proj", pid=77), ev("end", self.s, 29), folder=self.wh)

    def test_a_wsl_row_is_not_labelled_while_wsl_projects_cannot_be_read(self):
        r = self.rows(wsl=True)[self.s]                # no projects folder there: WSL could not be searched
        self.assertEqual((r["host"], r["state"]), ("wsl", "exited"))
        self.assertFalse(r.get("no_conversation"))
        self.assertIn("claude --resume " + self.s, tracker.resume_cmd(r))

    def test_a_wsl_row_is_labelled_when_wsl_projects_was_read_and_holds_no_transcript(self):
        os.makedirs(os.path.join(self.wh, "projects"))
        r = self.rows(wsl=True)[self.s]
        self.assertTrue(r.get("no_conversation"))
        self.assertEqual(tracker.resume_cmd(r), "")

    def test_a_miss_remembered_while_wsl_was_unreachable_is_looked_up_again_when_it_is_back(self):
        self.assertFalse(self.rows(wsl=True)[self.s].get("no_conversation"))   # unreachable: a miss is remembered
        self.transcript(self.s, projects=os.path.join(self.wh, "projects"))    # WSL back, the transcript is there
        r = self.rows(wsl=True)[self.s]
        self.assertFalse(r.get("no_conversation"))
        self.assertIn("claude --resume " + self.s, tracker.resume_cmd(r))


@unittest.skipUnless(pp.NODE, "node is not installed")
class Page(unittest.TestCase):
    def render(self, extra):
        body = """
        const a = item("A", __EXTRA__), b = item("B", { resume: 'cd "C:\\\\demo\\\\proj"; claude --resume "B"' });
        showSnap(snapOf({ groups: { running: [], parked: [], notparked: [a, b], done: [] } }));
        const texts = k => [...rowEl(k).walk()].map(e => e.children.filter(c => typeof c === "string").join("")
          + "|" + e.title);
        const buttons = k => [...rowEl(k).walk()].filter(e => e.tagName === "BUTTON").map(e => e.textContent);
        const rcp = k => [...rowEl(k).walk()].some(e => e.classList.contains("rcp"));
        return { shown: shown(), a: texts("session:A"), aButtons: buttons("session:A"), aRcp: rcp("session:A"),
                 bButtons: buttons("session:B"), bRcp: rcp("session:B") };
        """.replace("__EXTRA__", json.dumps(extra))
        return pp.run_page(body)

    def test_the_page_labels_the_row_and_offers_no_resume_command(self):
        out = self.render({"resume": "", "no_conversation": True})
        self.assertEqual(out["shown"], ["session:A", "session:B"])         # never hidden
        joined = "\n".join(out["a"])
        self.assertIn(LABEL, joined)
        self.assertNotIn("--resume", joined)
        self.assertIn("Session id|", joined)                                # the session id still shows
        self.assertNotIn("Copy resume command", out["aButtons"])
        self.assertIn("|Copy session id", out["a"])                          # the copy icon beside the id
        self.assertFalse(out["aRcp"])
        self.assertIn("Copy resume command", out["bButtons"])               # a normal row is unchanged
        self.assertTrue(out["bRcp"])


@unittest.skipUnless(pp.NODE, "node is not installed")
class AllPage(unittest.TestCase):
    """/all (the hub's page): the pushed row's "resume" is "" for such a session, so it shows the label and no copy
    button. A missing "resume" (any older sender) is not labelled; nor is a running row."""

    def test_the_hub_page_labels_a_row_with_an_empty_resume(self):
        import test_page_all as pa
        out = pa.run_page("""give([own("home", [
            row("s1", { group: "notparked", state: "exited", resume: "" }),
            row("s2", { group: "notparked", state: "exited" }),
            row("s3", { group: "notparked", state: "exited", resume: null }),
            row("s4", { group: "running", state: "running", resume: "" })])]); await load();
          return lines().map(l => [cell(l, "name").textContent, cell(l, "copy").textContent,
                                   buttons(cell(l, "copy")).map(b => b.textContent)])""")
        got = {n: (text, b) for n, text, b in out}
        self.assertEqual(got["session s1"], (LABEL, []))
        self.assertEqual(got["session s2"], ("\u29c9 home", ["\u29c9 home"]))
        self.assertEqual(got["session s3"], ("", []))
        self.assertEqual(got["session s4"], ("", []))


if __name__ == "__main__":
    unittest.main()
