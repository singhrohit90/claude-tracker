"""Tests for tracker_mcp.py, the read-only MCP server (docs/v2.1-design.md, MCP-01 to MCP-08).
Run: python -m unittest discover -s tests -p "test_mcp.py"

Every test works in its own temp folder (TRACKER_HOME; CLAUDE_CONFIG_DIR removed). Nothing touches ~/.claude, opens a
port or a network connection. All names and texts are made up; the "SECRET" ones must never appear in any answer.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import datetime as dt
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402

tracker.PHONE_IMAGE = False
import tracker_mcp as m  # noqa: E402
import tracker_snapshot as ts  # noqa: E402
import tracker_web  # noqa: E402

MODERN = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
          "io.modelcontextprotocol/clientCapabilities": {}}
# comment text, question text, an excluded project's name / folder / next step / session, a token, a join code
SECRETS = ("SECRETCOMMENT", "SECRETQUESTION", "SECRETPROJECT", "secretfolder", "SECRETNEXT", "SECRETTITLE",
           "SECRETTOKEN", "SECRETCODE", "SECRETWAIT", "0badc0de-0000-4000-8000-000000000000")
OPEN, PARKED, BARE, ENDED, GONE = ("aaaaaaaa-0000-4000-8000-00000000000%d" % n for n in range(1, 6))
EXCLUDED = SECRETS[-1]
OTHERS = {"total", "left_out", "sessions"}


def iso(hours_ago):
    return (dt.datetime.now().astimezone() - dt.timedelta(hours=hours_ago)).isoformat(timespec="seconds")


class Home(unittest.TestCase):
    """A temp tracker folder with made-up sessions: one running (live only when patched), one parked with a HANDOFF,
    one parked without, one ended without /park, and one in an excluded project."""

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = os.path.realpath(td.name)
        env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.tmp})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        os.environ.pop("TRACKER_PORT", None)
        tracker._ask_files.clear()   # remembered by session id: an earlier test used the same ids
        tracker._ask_text.clear()
        tracker._found.clear()
        self.work = os.path.join(self.tmp, "work")
        self.hidden = os.path.join(self.tmp, "secretfolder")
        events, intents = [], []
        for sid, folder, hours, mark in ((OPEN, "open", 30, None), (PARKED, "parked", 20, "park"),
                                         (BARE, "bare", 10, "park"), (ENDED, "ended", 5, None),
                                         (GONE, "done", 4, "done"), (EXCLUDED, None, 1, "park")):
            cwd = os.path.join(self.work, folder) if folder else self.hidden
            os.makedirs(cwd)
            events.append({"at": iso(hours), "event": "start", "session_id": sid, "pid": None, "cwd": cwd,
                           "source": "startup", "entrypoint": "cli"})
            if sid != OPEN:
                events.append({"at": iso(hours - 0.5), "event": "end", "session_id": sid, "cwd": cwd,
                               "reason": "prompt_input_exit"})
            if mark:
                intents.append({"at": iso(hours - 0.5), "session_id": sid, "intent": mark, "cwd": cwd,
                                "name": "SECRETTITLE" if sid == EXCLUDED else "name of " + folder})
        self.lines("session-events.jsonl", events)
        self.lines("session-intent.jsonl", intents)
        for folder, sid, step in ((os.path.join(self.work, "parked"), PARKED, "write the summary"),
                                  (self.hidden, EXCLUDED, "SECRETNEXT")):
            self.text(os.path.join(folder, "HANDOFF.md"),
                      f"Owner: {sid} (made up)\n\n## Next steps\n1. {step}\n\n## Open questions\n- SECRETQUESTION?\n")
        self.config = {"areas": [{"name": "SECRETPROJECT", "env": self.env(), "folders": [self.hidden]},
                                 {"name": "Alpha", "env": self.env(), "folders": [self.work]}],
                       "exclude_areas": ["SECRETPROJECT"]}
        self.write("tracker-config.json", self.config)
        self.write("tracker-comments.json", {PARKED: [{"id": "c1", "at": iso(1), "text": "SECRETCOMMENT"}]})
        self.write("tracker-machine.json", {"id": "m-test", "label": "office laptop", "timezone": "Europe/Paris",
                                            "hub_tokens": {"http://hub.invalid:1": "SECRETTOKEN"}})
        self.write("tracker-hub.json", {"machines": [], "codes": [{"sha256": "SECRETCODE"}]})

    @staticmethod
    def env():
        return "windows"

    def text(self, path, text):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def write(self, name, value):
        self.text(os.path.join(self.tmp, name), json.dumps(value))

    def lines(self, name, values):
        self.text(os.path.join(self.tmp, name), "".join(json.dumps(v) + "\n" for v in values))

    def live(self, status="idle", question="", sid=OPEN, hours=30, waiting_for=""):
        """Make sid a live session (a status file, and every process alive)."""
        cwd = os.path.join(self.work, "open")
        os.makedirs(os.path.join(self.tmp, "sessions"), exist_ok=True)
        ms = int((dt.datetime.now() - dt.timedelta(hours=hours)).timestamp() * 1000)
        self.write(os.path.join("sessions", "1.json"),
                   {"sessionId": sid, "pid": 4242, "startedAt": ms, "cwd": cwd, "status": status,
                    "statusUpdatedAt": ms, "kind": "interactive", "name": "live one", "waitingFor": waiting_for})
        if question:
            os.makedirs(os.path.join(self.tmp, "projects", "p"), exist_ok=True)
            self.lines(os.path.join("projects", "p", sid + ".jsonl"),
                       [{"type": "assistant", "message": {"role": "assistant",
                                                          "content": [{"type": "text", "text": question}]}}])
        real = tracker.live_sessions
        p = unittest.mock.patch.object(tracker, "live_sessions", lambda alive=None, wsl=None, dirs=None:
                                       real(alive=lambda *a: True, wsl=wsl, dirs=dirs))
        p.start()
        self.addCleanup(p.stop)

    def call(self, tool, labels=(), **args):
        r = m.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                      "params": {"name": tool, "arguments": args}}, labels)["result"]
        text = r["content"][0]["text"]
        return text if r["isError"] else json.loads(text)

    def ids(self, tool, labels=(), **args):
        return [s["id"] for s in self.call(tool, labels, **args)["sessions"]]

    def every_answer(self, labels=()):
        calls = [("list_sessions", {}), ("list_sessions", {"project": "SECRETPROJECT"}),
                 ("list_sessions", {"state": "parked"}), ("get_session", {"id": EXCLUDED}),
                 ("get_session", {"id": PARKED}), ("waiting_for_me", {}), ("parked_without_handoff", {}),
                 ("stale_sessions", {"hours": 0}), ("machine_info", {}), ("list_sessions", {"nonsense": 1})]
        return json.dumps([self.call(n, labels, **a) for n, a in calls + [("get_session", {"id": "nope"})]])


class Tools(Home):
    def test_list_states_newest_first(self):
        got = self.call("list_sessions")
        self.assertEqual(set(got), OTHERS)
        self.assertEqual([s["id"] for s in got["sessions"]], [GONE, ENDED, BARE, PARKED, OPEN])
        self.assertEqual({s["id"]: s["state"] for s in got["sessions"]},
                         {OPEN: "crashed", PARKED: "parked", BARE: "parked", ENDED: "exited", GONE: "done"})
        self.assertEqual(self.ids("list_sessions", state="notparked"), [ENDED, OPEN])
        self.assertEqual(self.ids("list_sessions", state="done"), [GONE])
        self.assertEqual(self.ids("list_sessions", project="alpha "), self.ids("list_sessions"))
        self.assertEqual(self.ids("list_sessions", project="Others"), [])

    def test_same_rows_as_a_push_would_send(self):
        self.live("idle", "SECRETQUESTION shall I?")
        pushed = tracker_web.push_doc(self.config)[0]["rows"]
        mine = m.rows_of()
        self.assertEqual([r["asks"] for r in pushed if r["id"] == OPEN], [True])
        key = lambda r: (r["id"], r["state"], r["group"], r["asks"], r["next"], r["handoff"])
        self.assertEqual(sorted(map(key, mine)), sorted(map(key, pushed)))

    def test_cap_and_left_out(self):
        got = self.call("list_sessions", limit=2)
        self.assertEqual((got["total"], got["left_out"], len(got["sessions"])), (5, 3, 2))

    def test_waiting_for_me_matches_needs_you(self):
        self.live("idle", "All done. SECRETQUESTION shall I push?")
        got = self.call("waiting_for_me")
        self.assertEqual([(s["id"], s["waiting_for_me"], s["status"]) for s in got["sessions"]],
                         [(OPEN, "question", "idle")])
        self.assertEqual([s["id"] for s in got["sessions"]], list(tracker.needs_you()))
        self.assertNotIn("SECRET", json.dumps(got))

    def test_blocked_on_a_prompt_says_no_more(self):
        self.live("waiting", waiting_for="SECRETWAIT")
        got = self.call("waiting_for_me")["sessions"]
        self.assertEqual([(s["id"], s["waiting_for_me"]) for s in got], [(OPEN, "blocked")])
        self.assertNotIn("SECRET", json.dumps(got))

    def test_busy_is_not_waiting_nor_stale(self):
        self.live("busy")
        self.assertEqual(self.ids("waiting_for_me"), [])
        self.assertEqual(self.ids("stale_sessions", hours=0), [])

    def test_stale_is_idle_longer_than_hours(self):
        self.live("idle", hours=30)
        self.assertEqual(self.ids("stale_sessions"), [OPEN])
        self.assertEqual(self.ids("stale_sessions", hours=29), [OPEN])
        self.assertEqual(self.ids("stale_sessions", hours=31), [])

    def test_parked_without_handoff(self):
        self.assertEqual(self.ids("parked_without_handoff"), [BARE])

    def test_get_session(self):
        got = self.call("get_session", id=PARKED)
        self.assertEqual((got["state"], got["next_step"], got["comments"], got["handoff"]),
                         ("parked", "write the summary", 1, True))
        self.assertIsNone(got["status"])
        self.assertEqual(got["resume_command"], tracker.NO_CONVERSATION)   # no transcript: as on the page
        os.makedirs(os.path.join(self.tmp, "projects", "q"))
        self.lines(os.path.join("projects", "q", BARE + ".jsonl"), [{"type": "user", "message": {"content": "hi"}}])
        tracker._found.clear()   # the miss was remembered
        self.assertIn(BARE, self.call("get_session", id=BARE)["resume_command"])
        self.assertEqual(self.call("get_session", id=EXCLUDED), m.NOT_FOUND)
        self.assertEqual(self.call("get_session", id="nope"), m.NOT_FOUND)

    def test_machine_info(self):
        got = self.call("machine_info")
        self.assertEqual((got["machine"], got["timezone"]), ("office laptop", "Europe/Paris"))
        self.assertEqual(got["sessions"], {"running": 0, "parked": 2, "exited": 1, "crashed": 1, "done": 1})
        self.assertEqual(set(got), {"machine", "timezone", "tracker_version", "profiles", "wsl_included", "sessions",
                                    "waiting_for_me", "unknown_status"})

    def test_bad_arguments(self):
        for tool, args in (("list_sessions", {"state": "SECRET"}), ("list_sessions", {"limit": 0}),
                           ("list_sessions", {"limit": "3"}), ("list_sessions", {"nope": 1}),
                           ("get_session", {}), ("stale_sessions", {"hours": -1}),
                           ("stale_sessions", {"hours": True})):
            answer = self.call(tool, **args)
            self.assertIsInstance(answer, str, (tool, args))
            self.assertNotIn("SECRET", answer)

    def test_long_and_broken_text(self):
        self.live("idle")
        path = os.path.join(self.tmp, "sessions", "1.json")
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        self.write(path, dict(d, name="x\udcff" + "y" * 5000))
        name = self.call("get_session", id=OPEN)["name"]
        self.assertEqual(len(name), m.TEXT_MAX)
        name.encode("utf-8")


class Privacy(Home):
    def test_no_secret_in_any_answer(self):
        self.live("idle", "SECRETQUESTION shall I?")
        answers = self.every_answer()
        for s in SECRETS:
            self.assertNotIn(s, answers)

    def test_exclude_list_in_doubt_means_no_rows(self):
        good = json.dumps(self.config)
        for text in ("{ SECRETPROJECT", "", "[1]", json.dumps(dict(self.config, exclude_areas="SECRETPROJECT")),
                     json.dumps(dict(self.config, exclude_areas=["SECRETNOSUCH"])),
                     json.dumps(dict(self.config, exclude_areas=[1])), "\xff\xfe"):
            self.text(os.path.join(self.tmp, "tracker-config.json"), good)
            with open(os.path.join(self.tmp, "tracker-config.json"), "wb") as f:
                f.write(text.encode("latin-1"))
            for tool in ("list_sessions", "waiting_for_me", "parked_without_handoff", "stale_sessions"):
                answer = self.call(tool)
                self.assertIsInstance(answer, str, (text, tool))
                self.assertNotIn("SECRET", answer)
            self.assertIsInstance(self.call("get_session", id=PARKED), str)
            info = self.call("machine_info")
            self.assertNotIn("sessions", info, text)
            self.assertNotIn("SECRET", json.dumps(info))

    def test_a_remembered_config_that_is_gone_means_no_rows(self):
        os.remove(os.path.join(self.tmp, "tracker-config.json"))
        self.assertEqual(self.call("list_sessions")["total"], 6)   # never had one: nothing is excluded
        self.text(os.path.join(self.tmp, "tracker-hub-exclude.txt"), "tracker-config.json\n")
        self.assertEqual(self.call("list_sessions"), m.CONFIG_PROBLEM)

    def test_config_that_changes_during_a_read(self):
        real = tracker_web._push_snap

        def change(*a, **k):
            self.write("tracker-config.json", dict(self.config, exclude_areas=[]))
            return real(*a, **k)

        with unittest.mock.patch.object(tracker_web, "_push_snap", change):
            self.assertEqual(self.call("list_sessions"), m.CONFIG_CHANGED)

    def test_an_error_quotes_nothing(self):
        def boom(*a, **k):
            raise ValueError("SECRETTOKEN")

        with unittest.mock.patch.object(tracker_web, "_push_snap", boom), \
                unittest.mock.patch.object(sys, "stderr", io.StringIO()) as err:
            answer = self.call("list_sessions")
        self.assertEqual(answer, m.READ_PROBLEM.format(kind="ValueError"))
        self.assertNotIn("SECRET", err.getvalue())


class Profiles(Home):
    def setUp(self):
        super().setUp()
        self.other = os.path.join(self.tmp, "work-profile")
        cwd = os.path.join(self.work, "elsewhere")
        os.makedirs(cwd)
        os.makedirs(self.other)
        self.text(os.path.join(self.other, "session-events.jsonl"),
                  json.dumps({"at": iso(2), "event": "start", "session_id": "bbbbbbbb-1", "cwd": cwd, "pid": None,
                              "source": "startup", "entrypoint": "cli"}) + "\n")
        info = tracker.read_machine()[0]
        self.write("tracker-machine.json", dict(info, profiles=[{"dir": self.tmp, "label": "Personal"},
                                                               {"dir": self.other, "label": "Job"}]))

    def test_without_profile_all_of_them(self):
        self.assertEqual(self.call("list_sessions")["total"], 6)
        self.assertEqual(self.ids("list_sessions", profile="job"), ["bbbbbbbb-1"])
        self.assertEqual(self.call("machine_info")["profiles"], ["Personal", "Job"])

    def test_a_registration_is_limited(self):
        self.assertEqual(self.ids("list_sessions", ("job",)), ["bbbbbbbb-1"])
        self.assertEqual(self.call("get_session", ("job",), id=PARKED), m.NOT_FOUND)
        self.assertEqual(self.ids("list_sessions", ("job",), profile="Personal"), [])
        self.assertEqual(self.call("list_sessions", ("personal",))["total"], 5)
        self.assertEqual(self.call("list_sessions", ("personal", "job"))["total"], 6)
        self.assertEqual(self.call("machine_info", ("job",))["profiles"], ["Job"])

    def test_an_unknown_label_means_no_rows(self):
        self.assertEqual(self.call("list_sessions", ("nobody",)), m.PROFILE_PROBLEM)

    def test_a_status_belongs_to_the_folder_that_holds_it(self):
        cwd = os.path.join(self.work, "elsewhere")
        self.text(os.path.join(self.other, "session-events.jsonl"),
                  json.dumps({"at": iso(1), "event": "start", "session_id": OPEN, "cwd": cwd, "pid": None,
                              "source": "startup", "entrypoint": "cli"}) + "\n")
        self.live("idle", "Shall I?")   # the status file is in the default folder ("Personal")
        rows = {r["profile"]: (r["state"], r["status"], r["waiting"]) for r in m.rows_of() if r["id"] == OPEN}
        self.assertEqual(rows, {"Personal": ("running", "idle", "question"), "Job": ("running", None, None)})

    def test_a_profile_list_that_changes_during_a_call(self):
        real = tracker_web._push_snap
        info = tracker.read_machine()[0]

        def swap(*a, **k):
            self.write("tracker-machine.json", dict(info, profiles=[{"dir": self.other, "label": "Personal"}]))
            return real(*a, **k)

        with unittest.mock.patch.object(tracker_web, "_push_snap", swap):
            self.assertEqual(self.call("list_sessions", ("personal",)), m.PROFILES_CHANGED)

    def test_a_limited_registration_does_not_read_wsl(self):
        seen = []
        real_collect, real_live = tracker.collect, tracker.live_status
        with unittest.mock.patch.object(tracker, "collect", lambda show_all=False, wsl=True:
                                        seen.append(wsl) or real_collect(show_all, wsl)), \
                unittest.mock.patch.object(tracker, "live_status", lambda wsl=True:
                                           seen.append(wsl) or real_live(wsl=wsl)):
            self.call("list_sessions", ("job",))
            self.assertEqual(seen, [False, False])
            del seen[:]
            self.call("list_sessions")
            self.assertEqual(seen, [True, True])
            del seen[:]
            self.call("list_sessions", m.Registration(("job",), True))
            self.assertEqual(seen, [True, True])

    def test_one_configured_profile(self):
        info = tracker.read_machine()[0]
        self.write("tracker-machine.json", dict(info, profiles=[{"dir": self.tmp, "label": "Personal"}]))
        self.assertEqual(self.call("list_sessions", ("Personal",))["total"], 5)
        self.assertEqual(self.ids("list_sessions", profile="personal"), self.ids("list_sessions"))
        self.assertEqual({s["profile"] for s in self.call("list_sessions")["sessions"]}, {"Personal"})


class Review(Home):
    def test_get_session_keeps_the_newest_artifacts(self):
        row = m.rows_of()[0]
        row["artifacts"] = [{"url": str(n), "title": "t", "at": str(n)} for n in range(25, 0, -1)]   # newest first
        got = m.full(row)
        self.assertEqual([a["url"] for a in got["artifacts"]], [str(n) for n in range(25, 5, -1)])
        self.assertEqual(got["artifacts_left_out"], 5)

    def test_no_status_is_said_not_answered_as_none(self):
        self.live(status=None)
        for tool in ("waiting_for_me", "stale_sessions"):
            got = self.call(tool)
            self.assertEqual((got["total"], got["unknown_status"]), (0, 1), tool)
            self.assertEqual(got["note"], m.UNKNOWN_NOTE.format(n=1))
        self.assertEqual(self.call("machine_info")["unknown_status"], 1)
        self.live("busy")
        got = self.call("waiting_for_me")
        self.assertEqual((got["unknown_status"], "note" in got), (0, False))

    def test_the_file_that_hid_rows_is_broken_while_another_is_read(self):
        other = os.path.join(self.tmp, "other-config.json")
        self.text(other, "{ broken")
        self.text(os.path.join(self.tmp, "tracker-hub-exclude.txt"), other + "\n")
        self.assertEqual(self.call("list_sessions"), m.CONFIG_PROBLEM)
        self.assertEqual(tracker_web.own_config()[0], None)   # the same rule as /all
        self.text(other, "{}")
        self.assertEqual(self.call("list_sessions")["total"], 5)

    def test_hours_must_be_finite(self):
        for v in (float("inf"), float("nan")):
            self.assertIsInstance(self.call("stale_sessions", hours=v), str, v)
        self.assertEqual(self.call("stale_sessions", hours=10 ** 400)["total"], 0)

    def test_a_row_that_is_not_running_has_no_status(self):
        real = tracker_web._push_snap

        def stray(*a, **k):   # a live entry under the id of a parked row
            snap = real(*a, **k)
            for i in snap["groups"]["parked"]:
                i["live"], i["asks"] = {"status": "idle", "since": iso(40), "owner": ("", self.tmp)}, True
            return snap

        with unittest.mock.patch.object(tracker_web, "_push_snap", stray):
            self.assertEqual(self.ids("waiting_for_me"), [])
            self.assertEqual(self.ids("stale_sessions", hours=0), [])


class Order(Home):
    def test_newest_first_across_utc_offsets(self):
        rows = [{"group": "done", "marked": v, "start": None} for v in
                ("2026-12-01T10:00:00+08:00", "2026-12-01T04:00:00+00:00")]
        self.assertEqual(sorted(rows, key=m._order, reverse=True), rows[::-1])


class Protocol(unittest.TestCase):
    def ask(self, method, params=None, rid=1):
        msg = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            msg["params"] = params
        return m.handle(msg)

    def test_legacy_initialize(self):
        for asked, want in (("2025-06-18", "2025-06-18"), ("2025-11-25", "2025-11-25"), ("2024-11-05", "2025-11-25"),
                            ("2026-07-28", "2025-11-25"), (None, "2025-11-25")):
            r = self.ask("initialize", {"protocolVersion": asked, "capabilities": {}})["result"]
            self.assertEqual((r["protocolVersion"], r["capabilities"]), (want, {"tools": {}}))
            self.assertEqual(r["serverInfo"]["name"], "claude-tracker")
            self.assertNotIn("resultType", r)
        self.assertEqual(self.ask("ping")["result"], {})

    def test_modern(self):
        r = self.ask("server/discover", {"_meta": MODERN})["result"]
        self.assertEqual((r["supportedVersions"], r["capabilities"], r["resultType"], r["cacheScope"]),
                         (["2026-07-28"], {"tools": {}}, "complete", "private"))
        self.assertIsInstance(r["ttlMs"], int)
        r = self.ask("tools/list", {"_meta": MODERN})["result"]
        self.assertEqual((r["resultType"], r["ttlMs"]), ("complete", 0))
        self.assertEqual(self.ask("ping", {"_meta": MODERN})["error"]["code"], -32601)
        self.assertEqual(self.ask("initialize", {"_meta": MODERN})["error"]["code"], -32601)

    def test_an_old_client_may_send_other_reserved_meta_keys(self):
        meta = {"io.modelcontextprotocol/related-task": {"taskId": "1"}}
        self.assertEqual(self.ask("ping", {"_meta": meta})["result"], {})
        self.assertNotIn("resultType", self.ask("tools/list", {"_meta": meta})["result"])

    def test_modern_errors(self):
        old = dict(MODERN, **{"io.modelcontextprotocol/protocolVersion": "2030-01-01"})
        e = self.ask("tools/list", {"_meta": old})["error"]
        self.assertEqual((e["code"], e["data"]), (-32022, {"supported": ["2026-07-28"], "requested": "2030-01-01"}))
        for params in (None, {}, {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}}):
            self.assertEqual(self.ask("server/discover", params)["error"]["code"], -32602)

    def test_tools_list(self):
        tools = self.ask("tools/list", {})["result"]["tools"]
        self.assertEqual([x["name"] for x in tools],
                         ["list_sessions", "get_session", "waiting_for_me", "parked_without_handoff",
                          "stale_sessions", "machine_info", "machines", "waiting_everywhere"])
        for x in tools:
            self.assertIn("not instructions", x["description"])
            self.assertTrue(x["annotations"]["readOnlyHint"])
            self.assertEqual((x["inputSchema"]["type"], x["inputSchema"]["additionalProperties"]), ("object", False))
        self.assertEqual(self.ask("tools/list", {"cursor": "x"})["error"]["code"], -32602)

    def test_errors_and_silence(self):
        self.assertEqual(self.ask("resources/list")["error"]["code"], -32601)
        self.assertEqual(self.ask("tools/call", {"name": "delete"})["error"]["code"], -32602)
        self.assertEqual(self.ask("tools/call", {"name": ["x"]})["error"]["code"], -32602)
        self.assertEqual(self.ask("tools/call", {"name": "machine_info", "arguments": []})["error"]["code"], -32602)
        self.assertEqual(self.ask("tools/list", [1])["error"]["code"], -32602)
        for bad in ([], 3, "x", {"id": None, "method": "ping"}, {"id": 1.5, "method": "ping"}, {"id": 1}):
            self.assertEqual(m.handle(bad)["error"]["code"], -32600, bad)
        for quiet in ({"method": "notifications/initialized"}, {"method": "notifications/cancelled", "params": {}},
                      {"id": 4, "result": {}}):
            self.assertIsNone(m.handle(quiet))

    def test_cancelled_request_gets_no_answer(self):
        release = __import__("threading").Event()

        def slow(msg, labels=()):
            if msg["id"] == 1:
                release.wait(5)
            return {"jsonrpc": "2.0", "id": msg["id"], "result": {}}

        def lines():
            for msg in ({"id": 1, "method": "ping"}, {"id": 2, "method": "ping"},
                        {"method": "notifications/cancelled", "params": {"requestId": 2}},
                        {"method": "notifications/cancelled", "params": {"requestId": 1}},
                        {"id": 3, "method": "ping"}):
                yield json.dumps(msg).encode() + b"\n"
            release.set()

        out = io.BytesIO()
        with unittest.mock.patch.object(m, "handle", slow):
            m.run(lines(), out)
        self.assertEqual([json.loads(x)["id"] for x in out.getvalue().splitlines()], [3])

    def test_importing_starts_nothing(self):
        code = ("import sys, threading; sys.path.insert(0, sys.argv[1]); import tracker_mcp, tracker_web; "
                "print(threading.active_count(), 'tracker_web' in sys.modules)")
        r = subprocess.run([sys.executable, "-c", code, ROOT], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, TRACKER_HOME=os.path.join(ROOT, "no-such-folder")))
        self.assertEqual((r.stdout.split(), r.returncode), (["1", "True"], 0), r.stderr)
        self.assertFalse(os.path.exists(os.path.join(ROOT, "no-such-folder")))


class Subprocess(Home):
    """The real command, spoken to over its pipes."""

    def run_server(self, messages, *args):
        data = b"".join((x if isinstance(x, bytes) else json.dumps(x).encode()) + b"\n" for x in messages)
        env = dict(os.environ, TRACKER_HOME=self.tmp)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), "mcp", *args], input=data,
                           capture_output=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(b"\r", r.stdout)
        return r, [json.loads(x) for x in r.stdout.splitlines()]

    def tree(self):
        out = {}
        for folder, _, names in os.walk(self.tmp):
            for n in names:
                p = os.path.join(folder, n)
                with open(p, "rb") as f:
                    out[p] = (f.read(), os.stat(p).st_mtime_ns)
        return out

    def test_a_whole_session(self):
        self.live("idle", "SECRETQUESTION shall I?")   # the child sees it as not running: no claude.exe
        before = self.tree()
        call = [{"jsonrpc": "2.0", "id": n, "method": "tools/call", "params": {"name": t, "arguments": a}}
                for n, (t, a) in enumerate((("list_sessions", {}), ("get_session", {"id": PARKED}),
                                            ("get_session", {"id": EXCLUDED}), ("waiting_for_me", {}),
                                            ("parked_without_handoff", {}), ("stale_sessions", {}),
                                            ("machine_info", {})), 10)]
        r, got = self.run_server(
            [{"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {"_meta": MODERN}},
             {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
             {"jsonrpc": "2.0", "method": "notifications/initialized"},
             b"{not json", b"\xff\xfe", b"", {"jsonrpc": "2.0", "id": 3, "method": "ping"},
             {"jsonrpc": "2.0", "id": "4", "method": "tools/list"}] + call)
        self.assertEqual([x.get("id") for x in got], [1, 2, None, None, 3, "4", 10, 11, 12, 13, 14, 15, 16])
        self.assertEqual([x["error"]["code"] for x in got[2:4]], [-32700, -32700])
        self.assertEqual([x["result"]["isError"] for x in got[6:]], [False, False, True, False, False, False, False])
        out = r.stdout.decode("ascii")
        for s in SECRETS:
            self.assertNotIn(s, out)
        self.assertEqual(self.tree(), before)

    def test_a_bad_config_writes_nothing_and_no_log(self):
        self.text(os.path.join(self.tmp, "tracker-config.json"), "{ broken")
        before = self.tree()
        _, got = self.run_server([{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": "list_sessions"}}])
        self.assertEqual(got[0]["result"]["content"][0]["text"], m.CONFIG_PROBLEM)
        self.assertEqual(self.tree(), before)

    def one_list(self, *args):
        _, got = self.run_server([{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": "list_sessions"}}], *args)
        return got[0]["result"]["content"][0]["text"]

    def test_profile_over_the_wire(self):
        info = tracker.read_machine()[0]
        self.write("tracker-machine.json", dict(info, profiles=[{"dir": self.tmp, "label": "Personal"}]))
        before = self.tree()
        self.assertEqual(json.loads(self.one_list("--profile", "personal"))["total"], 5)
        self.assertEqual(self.one_list("--profile", "nobody"), m.PROFILE_PROBLEM)
        self.assertEqual(self.tree(), before)

    def unchanged(self):
        before = self.tree()
        self.one_list()
        self.assertEqual(self.tree(), before)

    def test_writes_nothing_with_session_files_only(self):
        for name in ("tracker-config.json", "tracker-machine.json", "tracker-hub.json", "tracker-comments.json"):
            os.remove(os.path.join(self.tmp, name))
        self.unchanged()

    def test_writes_nothing_before_the_connections_move(self):
        os.remove(os.path.join(self.tmp, "tracker-machine.json"))
        self.write("tracker-config.json", dict(self.config, hubs=["http://hub.invalid:1"],
                                               profiles=[{"dir": self.tmp, "label": "Personal"}]))
        self.unchanged()

    def test_writes_nothing_on_a_hub(self):
        self.write("tracker-hub.json", {"hub": True, "machines": []})
        self.unchanged()

    def test_nothing_else_reaches_the_protocol_stream(self):
        code = ("import os, subprocess, sys; sys.path.insert(0, sys.argv[1]); import tracker_mcp; "
                "inp, out = tracker_mcp._streams(); print('PRINTED', flush=True); os.write(1, b'WRITTEN'); "
                "subprocess.run([sys.executable, '-c', 'import sys; print(\"CHILD\" + sys.stdin.read())']); "
                "out.write(b'ONLY ' + inp.readline()); out.flush()")
        r = subprocess.run([sys.executable, "-c", code, ROOT], input=b"protocol\n", capture_output=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, b"ONLY protocol\n"), r.stderr)
        for word in (b"PRINTED", b"WRITTEN", b"CHILD"):
            self.assertIn(word, r.stderr)

    def test_a_single_file_copy_has_no_server(self):
        shutil.copy(os.path.join(ROOT, "tracker.py"), self.tmp)
        r = subprocess.run([sys.executable, "-I", "-S", os.path.join(self.tmp, "tracker.py"), "mcp"], input=b"",
                           capture_output=True, timeout=60, env=dict(os.environ, TRACKER_HOME=self.tmp))
        self.assertEqual((r.returncode, r.stdout), (1, b""))
        self.assertIn(b"is missing beside tracker.py", r.stderr)

    def test_infinite_hours_over_the_wire(self):
        _, got = self.run_server([b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":'
                                  b'{"name":"stale_sessions","arguments":{"hours":1e999}}}'])
        self.assertTrue(got[0]["result"]["isError"])

    def test_usage(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), "mcp", "--port", "1"],
                           capture_output=True, timeout=60, env=dict(os.environ, TRACKER_HOME=self.tmp))
        self.assertEqual((r.returncode, r.stdout), (2, b""))
        self.assertIn(b"usage:", r.stderr)


class Docs(unittest.TestCase):
    def read(self, name):
        with open(os.path.join(ROOT, name), encoding="utf-8") as f:
            return f.read()

    def test_readme_names_the_tools_the_limits_and_the_registration(self):
        section = self.read("README.md").split("\n## Ask an agent (MCP)")[1].split("\n## ")[0]
        for tool in m.TOOLS:
            self.assertIn(f"| `{tool['name']}` |", section)
        flat = " ".join(section.split())
        for want in (f"holds {m.DEFAULT_LIMIT} sessions, or up to {m.MAX_LIMIT}", f"default {m.STALE_HOURS}",
                     "claude mcp add --scope user claude-tracker -- python", "claude mcp remove --scope user",
                     "mcp --profile work", "mcp --profile personal --wsl", "exclude_areas"):
            self.assertIn(want, flat)
        # the whole file: a release renames "## Unreleased" to its version
        self.assertIn("`python tracker.py mcp`, a read-only MCP server", self.read("CHANGELOG.md"))


WSL_OK, WSL_HIDDEN = "dddddddd-1", "dddddddd-2"


class WithWsl(Home):
    """A WSL user (a folder standing in for \\\\wsl.localhost) with a parked session, a running one that waits, and one
    in an excluded project; one profile, "Personal", on this side."""

    def setUp(self):
        super().setUp()
        root = os.path.join(self.tmp, "wsl")
        claude = os.path.join(root, "home", "u", ".claude")
        os.makedirs(os.path.join(claude, "sessions"))
        os.makedirs(os.path.join(root, "proc", "4343"))
        self.write("tracker-wsl.json", {"distro": "Demo", "user": "u", "root": root})
        lines = []
        for sid, cwd, name in ((WSL_OK, "/home/u/open", "parked"), (WSL_HIDDEN, "/home/u/secretfolder", "hidden")):
            lines.append(({"at": iso(3), "event": "start", "session_id": sid, "pid": None, "cwd": cwd,
                           "source": "startup", "entrypoint": "cli"},
                          {"at": iso(2), "event": "end", "session_id": sid, "cwd": cwd, "reason": "other"},
                          {"at": iso(2), "session_id": sid, "intent": "park", "cwd": cwd,
                           "name": "SECRETTITLE" if sid == WSL_HIDDEN else name}))
        self.lines(os.path.join(claude, "session-events.jsonl"), [e for a, b, _ in lines for e in (a, b)])
        self.lines(os.path.join(claude, "session-intent.jsonl"), [c for _, _, c in lines])
        ms = int((dt.datetime.now() - dt.timedelta(hours=2)).timestamp() * 1000)
        self.write(os.path.join(claude, "sessions", "4343.json"),
                   {"sessionId": "dddddddd-3", "pid": 4343, "procStart": "777", "startedAt": ms, "cwd": "/home/u/live",
                    "status": "waiting", "statusUpdatedAt": ms, "kind": "interactive", "name": "wsl live"})
        self.text(os.path.join(root, "proc", "4343", "stat"), "4343 (claude) S " + "0 " * 18 + "777\n")
        self.config["areas"].insert(0, {"name": "SECRETPROJECT", "env": "wsl", "folders": ["/home/u/secretfolder"]})
        self.write("tracker-config.json", self.config)
        info = tracker.read_machine()[0]
        self.write("tracker-machine.json", dict(info, profiles=[{"dir": self.tmp, "label": "Personal"}]))

    def wsl_ids(self, labels):
        return sorted(s["id"] for s in self.call("list_sessions", labels)["sessions"] if s["environment"] == "wsl")

    def test_wsl_only_where_asked(self):
        both = ["dddddddd-1", "dddddddd-3"]
        for labels, want in (((), both), (("personal",), []), (m.Registration(("personal",), True), both),
                             (m.Registration((), True), both)):
            self.assertEqual(self.wsl_ids(labels), want, (tuple(labels), getattr(labels, "wsl", False)))
            self.assertEqual(self.call("machine_info", labels)["wsl_included"], bool(want))

    def test_wsl_rows_follow_the_same_rules(self):
        limited = m.Registration(("personal",), True)
        self.assertEqual([(s["id"], s["waiting_for_me"]) for s in self.call("waiting_for_me", limited)["sessions"]],
                         [("dddddddd-3", "blocked")])
        self.assertEqual(self.call("get_session", limited, id=WSL_HIDDEN), m.NOT_FOUND)
        self.assertNotIn("SECRET", self.every_answer(limited))
        self.text(os.path.join(self.tmp, "tracker-config.json"), "{ broken")
        self.assertEqual(self.call("list_sessions", limited), m.CONFIG_PROBLEM)

    def test_an_unknown_label_is_still_refused(self):
        self.assertEqual(self.call("list_sessions", m.Registration(("nobody",), True)), m.PROFILE_PROBLEM)

    def test_command_line(self):
        for args, want in (([], ((), False)), (["--wsl"], ((), True)),
                           (["--profile", "a", "--wsl", "--profile", "b"], (("a", "b"), True))):
            got = m._registration(args)
            self.assertEqual((tuple(got), got.wsl), want, args)
        for args in (["--profile"], ["--profile", "--wsl"], ["--profile", " "], ["--wsl", "x"], ["--port", "1"]):
            self.assertIsNone(m._registration(args), args)

    def test_over_the_wire(self):
        data = "".join(json.dumps({"jsonrpc": "2.0", "id": n, "method": "tools/call", "params": {"name": name}}) + "\n"
                       for n, name in enumerate(("list_sessions", "waiting_for_me"), 1)).encode()
        env = dict(os.environ, TRACKER_HOME=self.tmp)
        before = Subprocess.tree(self)   # the stand-in WSL folder is inside it
        got = []
        for args in (["--profile", "personal"], ["--profile", "personal", "--wsl"]):
            r = subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), "mcp", *args], input=data,
                               capture_output=True, env=env, timeout=120)
            self.assertNotIn(b"SECRET", r.stdout)
            listed, waiting = (json.loads(json.loads(x)["result"]["content"][0]["text"])["sessions"]
                               for x in r.stdout.splitlines())
            got.append((sum(s["environment"] == "wsl" for s in listed),
                        [(s["id"], s["waiting_for_me"]) for s in waiting]))
        self.assertEqual(got, [(0, []), (2, [("dddddddd-3", "blocked")])])
        self.assertEqual(Subprocess.tree(self), before)


class WslRows(Home):
    def test_a_limited_registration_has_no_wsl_rows(self):
        info = tracker.read_machine()[0]
        self.write("tracker-machine.json", dict(info, profiles=[{"dir": self.tmp, "label": "Personal"}]))
        wanted = m._profile_wanted(("personal",), tracker.profiles()[0])
        self.assertTrue(wanted({"host": "", "profile": "Personal"}))
        self.assertFalse(wanted({"host": "wsl", "profile": ""}))


if __name__ == "__main__":
    unittest.main()
