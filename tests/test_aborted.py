"""Aborted sessions (the newest start has no end and the process is gone), "Park (stale)" (the user typed after the
newest /park or /close), and windows without a conversation.

Everything runs in a TemporaryDirectory through TRACKER_HOME; nothing reads ~/.claude. An open start is older than
NO_PID_RUNNING_HOURS and has no pid, so it reads as "process gone" on Windows and on Linux. Run:
python -m unittest discover -s tests -p "test_aborted.py"
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import datetime as dt
import json
import os
import subprocess
import sys
import types
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import tracker  # noqa: E402
import tracker_hub  # noqa: E402
import tracker_index  # noqa: E402
import tracker_mcp  # noqa: E402
import tracker_snapshot  # noqa: E402
import test_not_resumable as nr  # noqa: E402
import test_page_profiles as pp  # noqa: E402  (the page harness: run_page, NODE)

OLD = 3000   # minutes ago: past NO_PID_RUNNING_HOURS, so an open start with no pid is a process that is gone


def at(minutes):
    """An ISO time so many minutes ago, as transcripts write it."""
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def user(content, minutes, **extra):
    return dict({"type": "user", "timestamp": at(minutes), "message": {"role": "user", "content": content}}, **extra)


def reply(minutes, **message):
    return {"type": "assistant", "timestamp": at(minutes),
            "message": dict({"role": "assistant", "content": [{"type": "text", "text": "ok"}]}, **message)}


def command(name, minutes):
    return user(f"<command-message>{name}</command-message>\n<command-name>/{name}</command-name>", minutes)


class Home(nr.Home):

    def setUp(self):
        super().setUp()
        tracker._artifacts.clear()
        self.addCleanup(tracker._artifacts.clear)

    def write(self, s, *lines, mode="w"):
        f = os.path.join(self.home, "projects", "C--demo-proj", s + ".jsonl")
        with open(f, mode, encoding="utf-8") as fh:
            fh.write("".join(json.dumps(x) + "\n" for x in lines))
        return f

    def mark(self, s, kind, minutes):
        with open(os.path.join(self.home, "session-intent.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": at(minutes), "session_id": s, "intent": kind, "name": "n"}) + "\n")

    def session(self, s, kind="", typed=False, exited=True):
        self.events(nr.ev("start", s, OLD), *([nr.ev("end", s, OLD - 100)] if exited else []))
        lines = [user("hello", OLD - 1), reply(OLD - 2)]
        if kind:
            lines += [command("park" if kind == "park" else "close", OLD - 10), reply(OLD - 11)]
            self.mark(s, kind, OLD - 12)
        if typed:
            lines += [user("one more thing", OLD - 20), reply(OLD - 21)]
        self.write(s, *lines)

    def item(self, s):
        return self.snap_items()[s]


class Facts(Home):

    def test_parked_done_and_unmarked_with_and_without_typing_after_after_an_exit_and_an_abort(self):
        want, n = {}, 100
        for kind in ("park", "done", ""):
            for typed in (False, True):
                for exited in (True, False):
                    n += 1
                    self.session(nr.sid(n), kind, typed, exited)
                    state = {"park": "parked", "done": "done", "": "exited" if exited else "crashed"}[kind]
                    want[nr.sid(n)] = (state, not exited, bool(kind) and typed)
        got = self.snap_items()
        self.assertEqual({s: (got[s]["state"], got[s]["aborted"], got[s]["stale"]) for s in want}, want)

    def test_what_the_user_did_not_type_does_not_make_it_stale(self):
        s = nr.sid(1)
        self.session(s, "park")
        self.write(s, user([{"type": "tool_result", "content": "x"}], OLD - 30, toolUseResult={}),
                   user("This session is being continued", OLD - 31, isCompactSummary=True),
                   user("expanded command", OLD - 32, isMeta=True),
                   user("<task-notification>\n<task-id>1</task-id>", OLD - 33),
                   user("done it", OLD - 34, origin={"kind": "peer"}),
                   user("<agent-message from=\"a\">hi</agent-message>", OLD - 35),
                   user("sidechain prompt", OLD - 36, isSidechain=True),
                   user("[Request interrupted by user]", OLD - 37),
                   command("exit", OLD - 38), user("<local-command-stdout>Goodbye!</local-command-stdout>", OLD - 38),
                   command("model", OLD - 39),
                   {"type": "system", "subtype": "local_command", "content": "<local-command-stdout>x"},
                   reply(OLD - 40, model="<synthetic>"), reply(OLD - 41), command("can-close", OLD - 42),
                   reply(OLD - 43), mode="a")
        self.assertFalse(self.item(s)["stale"])

    def test_a_prompt_a_command_that_got_a_reply_and_an_image_count(self):
        for n, lines in enumerate([[user("go on", OLD - 30)], [command("code-review", OLD - 30), reply(OLD - 31)],
                                   [user([{"type": "image", "source": {}}], OLD - 30)],
                                   [user([{"type": "text", "text": "look"}], OLD - 30)]]):
            s = nr.sid(10 + n)
            self.session(s, "park")
            self.write(s, *lines, mode="a")
            with self.subTest(n=n):
                self.assertTrue(self.item(s)["stale"])

    def test_a_prompt_typed_while_claude_was_busy_counts_and_a_queued_message_of_others_does_not(self):
        def queued(**a):
            return json.dumps({"type": "attachment", "timestamp": "T", "attachment": dict(
                {"type": "queued_command", "prompt": "and this", "commandMode": "prompt"}, **a)}).encode()
        for a in ({}, {"origin": {"kind": "human"}}, {"prompt": [{"type": "text", "text": "and this"}]}):
            self.assertEqual(tracker._typed_step(queued(**a), "", ""), ("T", ""), a)
        for a in ({"commandMode": "task-notification", "origin": {"kind": "task-notification"}},
                  {"origin": {"kind": "peer"}, "isMeta": True}, {"origin": {"kind": "peer"}}, {"prompt": None}):
            self.assertEqual(tracker._typed_step(queued(**a), "", ""), ("", ""), a)

    def test_added_lines_are_read_from_where_the_reader_stopped(self):
        s = nr.sid(1)
        self.session(s, "park")
        self.write(s, command("code-review", OLD - 30), mode="a")   # no reply yet
        self.assertFalse(self.item(s)["stale"])
        self.write(s, reply(OLD - 31), mode="a")
        self.assertTrue(self.item(s)["stale"])

    def test_a_restarted_page_server_still_knows_it_is_stale(self):
        s = nr.sid(1)
        self.session(s, "park", typed=True)
        db = os.path.join(self.home, "index.db")
        store = tracker_index.Index(db, True, lambda m: None)
        store.open()
        with unittest.mock.patch.object(tracker, "_store", store):
            self.assertTrue(self.item(s)["stale"])
        for writable in (True, False):   # the page server, and the read-only reader (MCP, /sessions text)
            states = tracker_index.Index(db, writable, lambda m: None).open()
            tracker._artifacts.clear()
            tracker._load_saved(states)
            with unittest.mock.patch.object(tracker, "_read_transcript", side_effect=AssertionError("read again")):
                self.assertTrue(self.item(s)["stale"], writable)

    def test_stale_holds_across_clear(self):
        a, b = nr.sid(1), nr.sid(2)
        for typed_in in (None, a, b):
            with self.subTest(typed_in=typed_in):
                for f in ("session-events.jsonl", "session-intent.jsonl"):
                    open(os.path.join(self.home, f), "w").close()
                tracker._artifacts.clear()
                self.events(nr.ev("start", a, OLD, pid=5), nr.ev("end", a, OLD - 50, pid=5, reason="clear"),
                            nr.ev("start", b, OLD - 50, pid=5, source="clear"))
                self.mark(a, "park", OLD - 12)
                extra = [user("more", OLD - 20)]
                self.write(a, user("hello", OLD - 1), *(extra if typed_in == a else []))
                self.write(b, command("clear", OLD - 50), *([user("more", OLD - 60)] if typed_in == b else []))
                i = self.item(b)
                self.assertEqual((i["state"], i["aborted"], i["stale"]), ("parked", True, typed_in is not None))

    def test_resumed_it_is_running_and_no_longer_aborted(self):
        s = nr.sid(1)
        self.session(s, "park", exited=False)
        self.assertTrue(self.item(s)["aborted"])
        self.events(nr.ev("start", s, 1, source="resume"))
        i = self.item(s)
        self.assertEqual((i["state"], i["aborted"], i["stale"]), ("running", False, False))

    def test_a_claude_r_window_is_no_row_open_or_ended(self):
        s = nr.sid(1)
        live = {s: {"id": s, "pid": 7, "cwd": r"C:\demo\proj", "name": "", "derived": False, "entrypoint": "cli",
                    "started": dt.datetime.now(dt.timezone.utc), "host": "", "dir": self.home, "status": "idle",
                    "waiting_for": "", "asks": "", "since": None}}
        with unittest.mock.patch.object(tracker, "live_sessions", return_value=live):
            self.assertEqual(self.rows(), {})
        self.events(nr.ev("end", s, 1))
        self.assertEqual(self.rows(), {})

    def test_the_text_list_says_stale_and_aborted(self):
        self.session(nr.sid(1), "park", typed=True, exited=False)
        self.session(nr.sid(2), "park")
        text = self.list_text()
        self.assertEqual(text.count("Park (stale) "), 1)
        self.assertEqual(text.count(", aborted"), 1)

    def test_the_backup_view_says_it_too(self):
        self.session(nr.sid(1), "park", typed=True, exited=False)
        md = tracker.phone_markdown(tracker.phone_groups(list(self.rows().values()), comments={}))
        self.assertIn("| Park (stale), aborted |", md)

    def test_a_wsl_row_is_not_aborted_while_its_status_files_cannot_be_read(self):
        root = os.path.join(self.home, "root")
        wh = os.path.join(root, "home", "u", ".claude")
        os.makedirs(os.path.join(wh, "projects"))
        with open(os.path.join(self.home, "tracker-wsl.json"), "w") as f:
            json.dump({"distro": "D", "user": "u", "root": root}, f)
        s = nr.sid(1)
        self.events(nr.ev("start", s, OLD, cwd="/home/u/proj"), folder=wh)
        self.assertFalse(self.rows(wsl=True)[s]["aborted"])
        os.makedirs(os.path.join(wh, "sessions"))
        self.assertTrue(self.rows(wsl=True)[s]["aborted"])


class Hubs(Home):
    """The flags travel beside "state", which stays as it was, and only when true."""

    def pushed(self):
        self.session(nr.sid(1), "park", typed=True, exited=False)
        self.session(nr.sid(2), "park")
        snap = {"groups": {"parked": list(self.snap_items().values())}}
        return {r["id"]: r for r in tracker_snapshot.push_rows(snap, [], set())}

    def test_sent_only_when_true_and_read_by_this_hub_and_its_mcp(self):
        rows = self.pushed()
        a, b = rows[nr.sid(1)], rows[nr.sid(2)]
        self.assertEqual((a["state"], a["aborted"], a["stale"]), ("parked", True, True))
        self.assertFalse({"aborted", "stale", "typed", "nothing_yet"} & set(b))
        seen = tracker_hub._view_row(a)
        self.assertEqual((seen["aborted"], seen["stale"]), (True, True))
        self.assertNotIn("aborted", tracker_hub._view_row(dict(b, aborted="yes")))
        r = tracker_mcp._remote_row(seen)
        self.assertEqual((r["state"], r["aborted"], r["stale"]), ("parked", True, True))
        out = tracker_mcp.brief(dict(r, project="Others"))
        self.assertEqual((out["aborted"], out["handoff_stale"], "stale" in out), (True, True, False))
        r = tracker_mcp._remote_row(tracker_hub._view_row(b))   # also what an older sender's row gives
        self.assertEqual((r["aborted"], r["stale"]), (False, False))

    def test_the_hub_of_the_last_release_takes_the_rows(self):
        got = subprocess.run(["git", "-C", ROOT, "show", "v3.2.0:tracker_hub.py"], capture_output=True)
        if got.returncode:
            self.skipTest("the release tag is not in this copy")
        old = types.ModuleType("old_hub")
        exec(compile(got.stdout, "old_hub", "exec"), old.__dict__)
        rows = list(self.pushed().values())
        raw = json.dumps({"format": 1, "machine": {"id": "m1"}, "rows": rows}).encode()
        body = old._parse_body(raw)[0]
        self.assertEqual([old._view_row(r)["state"] for r in body["rows"]], ["parked", "parked"])
        self.assertNotIn("aborted", old._view_row(body["rows"][0]))


@unittest.skipUnless(pp.NODE, "node is not installed")
class Page(unittest.TestCase):
    DATA = """
    const P = (id, extra) => item(id, Object.assign({ state: "parked", marked: T0 }, extra || {}));
    showSnap(snapOf({ groups: { running: [item("run", { state: "running" })],
      parked: [P("p-old", { aborted: true }), P("p-new", { aborted: true, stale: true, typed: T1 }),
               P("p-ok"), P("p-nothing", { aborted: true, no_conversation: true })],
      notparked: [item("crash", { state: "crashed", aborted: true })],
      done: [item("d", { state: "done", aborted: true }), item("d-ok", { state: "done" })] } }));
    const input = () => [...box("aborts").walk()].find(e => e.tagName === "INPUT");
    const count = () => chipEls("aborts")[0].textContent;
    const tickIt = () => { const i = input(); i.checked = !i.checked; i.onchange(); };
    const folded = () => [...box("main").walk()].filter(e => e.tagName === "SECTION" && e.classList.contains("shut"))
      .length;
    const dot = k => [...rowEl(k).walk()].find(e => e.classList.contains("dot")).title;
    """

    def test_the_view_lists_the_aborted_rows_of_every_group_done_and_folded_ones_too(self):
        out = pp.run_page(self.DATA + """
          shut.add("parked"); redraw();
          const before = [count(), shown(), folded()]; tickIt();
          const on = [count(), shown(), folded()]; tickIt(); return [before, on, [count(), shown(), folded()]];""")
        before, on, after = out
        self.assertEqual(before[0], "\U0001F534 Aborted4")   # not the one with no conversation
        self.assertNotIn("session:d", before[1])
        self.assertEqual(on[1], ["session:p-new", "session:p-old", "session:crash", "session:d"])
        self.assertEqual((before[2], on[2], after[2]), (1, 0, 1))
        self.assertEqual(before, after)

    def test_the_state_says_stale_and_the_dot_says_what_its_colour_means(self):
        out = pp.run_page(self.DATA + """
          const cls = k => [rowEl(k).classList.contains("aborted"), dot(k)];
          return [status(data.groups.parked[1]), status(data.groups.parked[0]), status({ state: "done", stale: true }),
                  cls("session:p-new"), cls("session:p-ok"), cls("session:run"),
                  dotTitle({ state: "exited" }), cls("session:crash"),
                  dotTitle({ state: "exited", end_reason: "moved_in" })];""")
        self.assertTrue(out[0].startswith("Park (stale) "))
        self.assertTrue(out[1].startswith("parked "))
        self.assertTrue(out[2].startswith("Done (stale) "))
        red = [True, "Aborted: never exited (crash, restart or closed window)"]
        self.assertEqual(out[3], red)
        self.assertEqual(out[4], [False, "Parked with /park"])
        self.assertEqual(out[5], [False, "Running"])
        self.assertEqual(out[6], "Ended with /exit, without /park or /close")
        self.assertEqual(out[7], red)
        self.assertEqual(out[8], "Moved in from another computer, not resumed here yet")

    def test_the_hub_page(self):
        import test_page_all as pa
        out = pa.run_page("""give([own("home", [
            row("s1", { group: "parked", state: "parked", aborted: true, stale: true }),
            row("s2", { group: "parked", state: "parked" })])]); await load();
          return rowEls().map(r => [r.classList.contains("aborted"), cell(r.children[0], "sig").textContent,
                                    cell(r.children[0], "dot").title])""")
        self.assertEqual(sorted(out), [
            [False, "parked", "Parked with /park"],
            [True, "Park (stale)", "Aborted: never exited (crash, restart or closed window)"]])


if __name__ == "__main__":
    unittest.main()
