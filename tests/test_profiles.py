"""Tests for profiles (several Claude config folders) and the machine file in tracker.py (phase 1, plan 01-01).
Run: python -m unittest discover -s tests -p "test_profiles.py"

Every test works in its own temp folder: TRACKER_HOME is patched in every test and every subprocess, and the
profile folders are absolute temp paths. Nothing here reads or writes the real ~/.claude or ~/.claude-work.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import builtins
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

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot

T0 = dt.datetime(2026, 11, 29, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
MS = int(T0.timestamp() * 1000)


def at(minutes):
    return (T0 + dt.timedelta(minutes=minutes)).isoformat()


def start(sid, m, pid=100, source="startup", cwd=r"C:\p", entry="cli"):
    return {"at": at(m), "event": "start", "session_id": sid, "source": source, "cwd": cwd,
            "pid": pid, "entrypoint": entry}


def end(sid, m, reason="prompt_input_exit", pid=100):
    return {"at": at(m), "event": "end", "session_id": sid, "reason": reason, "pid": pid}


def intent(sid, m, kind, name="n", cwd=None):
    i = {"at": at(m), "session_id": sid, "intent": kind, "name": name}
    if cwd:
        i["cwd"] = cwd
    return i


def write_jsonl(file, rows):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as f:
        f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def convo(folder, *sids):
    """A one-line transcript <folder>/projects/p/<sid>.jsonl per id, so the row is resumable (RES-01)."""
    for sid in sids:
        write_jsonl(os.path.join(folder, "projects", "p", sid + ".jsonl"), [{"type": "user"}])


def write_json(file, obj):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def read_lines(file):
    with open(file, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


# module state that test_tracker.py and test_web.py also use (one process runs every test file)
_STATE = ("_alias", "_last_good", "_last_good_by", "_found", "_ask_files", "_ask_text", "_wsl_projects",
          "_profile_projects")


def isolate_state(test):
    """Snapshot tracker's module state, restore it after the test, and start the test with it empty."""
    saved = {}
    for n in _STATE:
        if hasattr(tracker, n):
            v = getattr(tracker, n)
            saved[n] = (v, dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)

    def restore():
        for n, (obj, content) in saved.items():
            if isinstance(obj, dict):
                obj.clear()
                obj.update(content)
            elif isinstance(obj, list):
                obj[:] = content
            setattr(tracker, n, obj)
    test.addCleanup(restore)
    tracker._alias, tracker._last_good = {}, {}
    tracker._last_good_by.clear()
    tracker._found.clear()
    tracker._ask_files.clear()
    tracker._ask_text.clear()


class Base(unittest.TestCase):
    """personal = <tmp>/.claude (TRACKER_HOME, the default folder), work = <tmp>/.claude-work."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.personal = os.path.join(self.tmp, ".claude")
        self.work = os.path.join(self.tmp, ".claude-work")
        os.makedirs(self.personal)
        os.makedirs(self.work)
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        env["TRACKER_HOME"] = self.personal
        p = unittest.mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        isolate_state(self)

    def config(self, **kw):
        write_json(os.path.join(self.personal, "tracker-config.json"), kw)

    def two(self, reverse=False, work_label="work"):
        p = [{"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": work_label}]
        self.config(profiles=p[::-1] if reverse else p)

    def events(self, folder, *rows):
        write_jsonl(os.path.join(folder, "session-events.jsonl"), rows)

    def intents(self, folder, *rows):
        write_jsonl(os.path.join(folder, "session-intent.jsonl"), rows)

    def convo(self, folder, *sids):
        """A transcript per session id (RES-01: a row with none is not resumable and gets no resume command)."""
        convo(folder, *sids)

    def cost(self, folder, sid, usd):
        write_json(os.path.join(folder, "session-cost", sid + ".json"), {"cost_usd": usd})

    def status(self, folder, pid, sid, **kw):
        d = {"pid": pid, "sessionId": sid, "cwd": self.tmp, "name": f"n{pid}", "kind": "interactive",
             "entrypoint": "cli", "startedAt": MS, "statusUpdatedAt": MS, **kw}
        write_json(os.path.join(folder, "sessions", f"{pid}.json"), d)

    def collect(self, **kw):
        kw.setdefault("show_all", True)
        return tracker.collect(**kw)

    def rows(self, **kw):
        return self.collect(**kw)[0]

    def by(self, rows):
        return {(r.get("profile"), r["id"]): r for r in rows}

    def alive_live_sessions(self, calls=None):
        """tracker.live_sessions with every pid counted as running; records the keyword arguments of each call."""
        real = tracker.live_sessions

        def fake(alive=None, wsl=None, **kw):
            if calls is not None:
                calls.append(dict(kw, wsl=wsl))
            return real(lambda p, t: True, wsl, **kw)
        return unittest.mock.patch.object(tracker, "live_sessions", fake)

    def run_cli(self, *a):
        return subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), *a],
                              env=dict(os.environ, TRACKER_HOME=self.personal),
                              capture_output=True, text=True, encoding="utf-8")


# ---------------------------------------------------------------- Task 1: tracer

class TracerTwoProfiles(Base):
    def test_list_json_and_dismiss_read_and_write_each_profile_folder(self):
        self.two()
        self.events(self.personal, start("prof-p1", 0, cwd=self.tmp), end("prof-p1", 5))
        self.convo(self.personal, "prof-p1")
        self.events(self.work, start("prof-w1", 10, pid=200, cwd=self.tmp), end("prof-w1", 15, pid=200))
        out = self.run_cli("list", "--all", "--json")
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = json.loads(out.stdout)["sessions"]
        ids = [r["id"] for r in rows]
        self.assertTrue({"prof-p1", "prof-w1"} <= set(ids), ids)   # both folders are read
        byid = {r["id"]: r for r in rows}
        self.assertEqual((byid["prof-p1"].get("profile"), byid["prof-p1"].get("source_dir")),
                         ("personal", self.personal))
        self.assertEqual((byid["prof-w1"].get("profile"), byid["prof-w1"].get("source_dir")), ("work", self.work))
        self.assertLess(ids.index("prof-p1"), ids.index("prof-w1"))   # personal rows first (config order)
        self.assertEqual({r.get("machine") for r in rows}, {tracker.default_label()})

        d = self.run_cli("dismiss", "prof-w1")
        self.assertEqual(d.returncode, 0, d.stdout + d.stderr)
        lines = read_lines(os.path.join(self.work, "session-intent.jsonl"))
        self.assertEqual(len(lines), 1)
        self.assertEqual((lines[0]["session_id"], lines[0]["intent"], lines[0]["by"]), ("prof-w1", "done", "dismiss"))
        self.assertFalse(os.path.exists(os.path.join(self.personal, "session-intent.jsonl")))
        rows = json.loads(self.run_cli("list", "--all", "--json").stdout)["sessions"]
        self.assertEqual({r["id"]: r["state"] for r in rows}["prof-w1"], "done")
        self.assertFalse(os.path.exists(os.path.join(self.personal, "tracker-machine.json")))

    def test_non_ascii_labels_reach_the_json_rows(self):
        self.two(work_label="wörk")
        write_json(os.path.join(self.personal, "tracker-machine.json"),
                   {"id": "b" * 32, "label": "ö" * 24, "timezone": "UTC"})
        self.events(self.work, start("prof-w1", 0, cwd=self.tmp), end("prof-w1", 5))
        self.convo(self.work, "prof-w1")
        out = self.run_cli("list", "--all", "--json")
        self.assertEqual(out.returncode, 0, out.stderr)
        row = {r["id"]: r for r in json.loads(out.stdout)["sessions"]}["prof-w1"]
        self.assertEqual((row["profile"], row["machine"]), ("wörk", "ö" * 24))


# ---------------------------------------------------------------- Task 1: profiles() config parsing

class ProfileConfig(Base):
    def fallback(self):
        return [{"dir": tracker.home(), "label": "", "home": True}]

    def good(self):
        return [{"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": "work"}]

    def test_missing_null_or_empty_gives_the_fallback_and_no_problem(self):
        for cfg in ({}, {"profiles": None}, {"profiles": []}, {"other": 1}):
            self.assertEqual(tracker.profiles(cfg), (self.fallback(), []), cfg)
        self.assertEqual(tracker.profiles(), (self.fallback(), []))   # no config file at all
        self.assertEqual(tracker.profiles("not a dict"), (self.fallback(), []))

    def test_not_a_list_gives_the_fallback_and_a_problem(self):
        for v in ({}, "x", 5, True, {"dir": "x"}):
            self.assertEqual(tracker.profiles({"profiles": v}),
                             (self.fallback(), ['"profiles" must be a list; ignored']), v)

    def test_reads_the_default_folders_config_file(self):
        self.two()
        srcs, problems = tracker.profiles()
        self.assertEqual(problems, [])
        self.assertEqual(srcs, [{"dir": self.personal, "label": "personal", "home": True},
                                {"dir": self.work, "label": "work", "home": False}])

    def test_each_bad_entry_is_skipped_and_named(self):
        w2 = os.path.join(self.tmp, "w2")
        bad = ["x", 5, None, {"label": "w2"}, {"dir": "", "label": "w2"}, {"dir": 5, "label": "w2"},
               {"dir": os.path.join("rel", "dir"), "label": "w2"}, {"dir": w2 + "\x00", "label": "w2"},
               {"dir": w2 + "\x07", "label": "w2"}, {"dir": w2 + '"', "label": "w2"}, {"dir": w2},
               {"dir": w2, "label": ""}, {"dir": w2, "label": "   "}, {"dir": w2, "label": "a" * 25},
               {"dir": w2, "label": "a\tb"}, {"dir": w2, "label": "a\x85b"}, {"dir": w2, "label": 5},
               {"dir": w2, "label": "Work"}, {"dir": w2, "label": " WORK "},
               {"dir": self.work + os.sep, "label": "w2"}, {"dir": os.path.join(self.work, "."), "label": "w2"},
               {"dir": os.path.join(self.work, "x", ".."), "label": "w2"}]
        for b in bad:
            srcs, problems = tracker.profiles({"profiles": self.good() + [b]})
            self.assertEqual([s["label"] for s in srcs], ["personal", "work"], b)
            self.assertEqual(len(problems), 1, (b, problems))
            self.assertTrue(problems[0].startswith("profile 3: "), problems)
            self.assertGreater(len(problems[0]), len("profile 3: "))

    def test_a_dollar_or_backtick_in_dir_is_skipped_with_a_problem(self):
        # the folder goes into a PowerShell double-quoted string ($env:CLAUDE_CONFIG_DIR = "<dir>"), where $name
        # and a backtick expand
        for d in (os.path.join(self.tmp, "w$x"), os.path.join(self.tmp, "$env:TEMP"), os.path.join(self.tmp, "w`x")):
            srcs, problems = tracker.profiles({"profiles": self.good() + [{"dir": d, "label": "w2"}]})
            self.assertEqual([s["label"] for s in srcs], ["personal", "work"], d)
            self.assertEqual(len(problems), 1, (d, problems))
            self.assertTrue(problems[0].startswith("profile 3: "), problems)

    def test_numbering_is_one_based_and_several_problems_are_listed(self):
        srcs, problems = tracker.profiles({"profiles": ["x", {"dir": self.work, "label": "work"}, {"dir": self.work}]})
        self.assertEqual([s["label"] for s in srcs], ["work"])
        self.assertEqual([p[:11] for p in problems], ["profile 1: ", "profile 3: "])

    def test_every_entry_bad_gives_the_fallback_and_keeps_the_problems(self):
        srcs, problems = tracker.profiles({"profiles": ["x", {"dir": "rel", "label": "a"}]})
        self.assertEqual(srcs, self.fallback())
        self.assertEqual(len(problems), 2)

    def test_labels_count_characters_and_compare_with_casefold(self):
        ok = tracker.profiles({"profiles": [{"dir": self.personal, "label": "ö" * 24},
                                            {"dir": self.work, "label": "work"},
                                            {"dir": os.path.join(self.tmp, "w3"), "label": "wörk"}]})
        self.assertEqual(([s["label"] for s in ok[0]], ok[1]), (["ö" * 24, "work", "wörk"], []))
        srcs, problems = tracker.profiles({"profiles": [{"dir": self.personal, "label": "ö" * 25}]})
        self.assertEqual((srcs, len(problems)), (self.fallback(), 1))
        self.assertTrue(tracker.valid_label("ö" * 24))
        self.assertTrue(tracker.valid_label("  x  "))
        self.assertEqual(tracker.LABEL_MAX, 24)
        for v in ("ö" * 25, "", "  ", None, 5, "a\nb", "a\x7fb", "a\x9fb"):
            self.assertFalse(tracker.valid_label(v), repr(v))

    def test_letter_case_duplicate_folders_only_on_windows(self):
        srcs, problems = tracker.profiles({"profiles": self.good() + [{"dir": self.work.upper(), "label": "w2"}]})
        if os.name == "nt":
            self.assertEqual((len(srcs), len(problems)), (2, 1))
        else:
            self.assertEqual((len(srcs), problems), (3, []))

    def test_tilde_resolves_inside_the_patched_home(self):
        fake = os.path.join(self.tmp, "home")
        os.makedirs(fake)
        with unittest.mock.patch.dict(os.environ, {"USERPROFILE": fake, "HOME": fake}):
            srcs, problems = tracker.profiles({"profiles": [{"dir": "~/.claude-work", "label": "work"}]})
        self.assertEqual(problems, [])
        self.assertTrue(os.path.normcase(srcs[0]["dir"]).startswith(os.path.normcase(fake + os.sep)), srcs)
        self.assertEqual(os.path.normcase(srcs[0]["dir"]), os.path.normcase(os.path.join(fake, ".claude-work")))

    def test_home_flag_order_and_stripped_labels(self):
        srcs, problems = tracker.profiles({"profiles": [{"dir": self.work, "label": " work "},
                                                        {"dir": self.personal + os.sep, "label": "personal"}]})
        self.assertEqual(problems, [])
        self.assertEqual([(s["label"], s["home"]) for s in srcs], [("work", False), ("personal", True)])
        self.assertEqual(srcs[1]["dir"], os.path.abspath(self.personal))

    def test_a_missing_folder_is_valid(self):
        gone = os.path.join(self.tmp, "gone")
        srcs, problems = tracker.profiles({"profiles": [{"dir": gone, "label": "gone"}]})
        self.assertEqual((srcs, problems), ([{"dir": gone, "label": "gone", "home": False}], []))


# ---------------------------------------------------------------- Task 1: collect() per profile

class CollectProfiles(Base):
    def test_same_id_in_two_folders_gives_two_rows_with_their_own_data(self):
        self.two()
        self.events(self.personal, start("prof-s1", 0, cwd=self.tmp), end("prof-s1", 5))
        self.intents(self.personal, intent("prof-s1", 6, "park"))
        self.cost(self.personal, "prof-s1", 1.0)
        self.events(self.work, start("prof-s1", 10, cwd=self.tmp), end("prof-s1", 15))
        self.intents(self.work, intent("prof-s1", 16, "done"))
        self.cost(self.work, "prof-s1", 2.0)
        got = self.by(self.rows())
        p, w = got[("personal", "prof-s1")], got[("work", "prof-s1")]
        self.assertEqual((p["state"], p["cost"], p["source_dir"]), ("parked", 1.0, self.personal))
        self.assertEqual((w["state"], w["cost"], w["source_dir"]), ("done", 2.0, self.work))

    def test_clear_never_links_across_profiles(self):
        self.two()
        self.events(self.personal, start("prof-c1", 0, pid=55), end("prof-c1", 5, reason="clear", pid=55))
        self.events(self.work, start("prof-c2", 5, pid=55, source="clear"), end("prof-c2", 9, pid=55))
        got = self.by(self.rows())
        self.assertFalse(got[("personal", "prof-c1")]["hidden"])
        self.assertEqual(got[("work", "prof-c2")]["prev"], [])

    def test_intents_and_costs_stay_in_their_profile(self):
        self.two()
        self.events(self.personal, start("prof-p1", 0), end("prof-p1", 5))
        self.events(self.work, start("prof-w1", 0), end("prof-w1", 5))
        self.intents(self.personal, intent("prof-w1", 6, "done"))   # an intent for a work id in personal
        self.cost(self.personal, "prof-w1", 3.0)
        got = self.by(self.rows())
        self.assertEqual((got[("work", "prof-w1")]["state"], got[("work", "prof-w1")]["cost"]), ("exited", None))

    def test_missing_or_empty_profile_folder_adds_nothing(self):
        self.two()
        self.events(self.personal, start("prof-p1", 0), end("prof-p1", 5))
        self.assertEqual([r["id"] for r in self.rows()], ["prof-p1"])     # empty work folder
        shutil.rmtree(self.work)
        self.assertEqual([r["id"] for r in self.rows()], ["prof-p1"])     # missing work folder

    def test_rows_come_in_config_order(self):
        self.events(self.personal, start("prof-p1", 0), end("prof-p1", 5), start("prof-p2", 6), end("prof-p2", 8))
        self.events(self.work, start("prof-w1", 0), end("prof-w1", 5), start("prof-w2", 6), end("prof-w2", 8))
        self.two()
        self.assertEqual([r["id"] for r in self.rows()], ["prof-p1", "prof-p2", "prof-w1", "prof-w2"])
        self.two(reverse=True)
        rows = self.rows()
        self.assertEqual([r["id"] for r in rows], ["prof-w1", "prof-w2", "prof-p1", "prof-p2"])
        self.assertEqual([r["profile"] for r in rows], ["work", "work", "personal", "personal"])

    def test_exactly_one_configured_profile_has_an_empty_label(self):
        self.events(self.personal, start("prof-p1", 0), end("prof-p1", 5))
        self.events(self.work, start("prof-w1", 0), end("prof-w1", 5))
        self.config(profiles=[{"dir": self.work, "label": "work"}])
        rows = self.rows()
        self.assertEqual([(r["id"], r["profile"], r["source_dir"]) for r in rows], [("prof-w1", "", self.work)])

    def test_no_profiles_rows_equal_a_folder_without_config(self):
        self.events(self.personal, start("prof-p1", 0), end("prof-p1", 5), start("prof-p2", 6, pid=0),
                    end("prof-p2", 8, pid=0))
        self.intents(self.personal, intent("prof-p2", 9, "park"))
        base = self.rows()
        for cfg in ({"profiles": []}, {"profiles": None}, {"areas": []}, {"profiles": "x"},
                    {"profiles": ["x", {"dir": "rel", "label": "a"}]}):   # not a list / every entry bad: fallback
            write_json(os.path.join(self.personal, "tracker-config.json"), cfg)
            self.assertEqual(self.rows(), base, cfg)
        self.assertEqual({(r["profile"], r["source_dir"]) for r in base}, {("", tracker.home())})

    def wsl_root(self, sid="prof-x1"):
        root = os.path.join(self.tmp, "root")
        wh = os.path.join(root, "home", "u", ".claude")
        os.makedirs(os.path.join(wh, "sessions"))
        write_json(os.path.join(self.personal, "tracker-wsl.json"), {"distro": "D", "user": "u", "root": root})
        self.events(wh, start(sid, 0, pid=77, cwd="/home/u/proj"), end(sid, 5, pid=77))
        return wh

    def test_wsl_rows_fold_with_the_default_folder(self):
        self.wsl_root()
        self.events(self.personal, start("prof-p1", 0), end("prof-p1", 5))
        for setup in (lambda: None, self.two):
            setup()
            got = {r["id"]: r for r in self.rows()}
            self.assertEqual((got["prof-x1"]["host"], got["prof-x1"]["profile"], got["prof-x1"]["source_dir"]),
                             ("wsl", "", self.personal))

    def test_without_the_default_folder_wsl_folds_with_the_first_source(self):
        self.wsl_root()
        other = os.path.join(self.tmp, "other")
        self.events(self.personal, start("prof-p1", 0), end("prof-p1", 5))
        self.events(self.work, start("prof-w1", 0), end("prof-w1", 5))
        self.config(profiles=[{"dir": self.work, "label": "work"}, {"dir": other, "label": "other"}])
        got = {r["id"]: r for r in self.rows()}
        self.assertNotIn("prof-p1", got)                    # the default folder is not listed
        self.assertEqual((got["prof-x1"]["host"], got["prof-x1"]["source_dir"]), ("wsl", self.work))
        with unittest.mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(tracker.cmd_dismiss(["prof-x1"]), 0)
        self.assertEqual(read_lines(os.path.join(self.work, "session-intent.jsonl"))[0]["session_id"], "prof-x1")
        self.assertFalse(os.path.exists(os.path.join(self.personal, "session-intent.jsonl")))
        self.assertEqual({r["id"]: r for r in self.rows()}["prof-x1"]["state"], "done")

    def test_a_status_file_in_the_work_folder_makes_its_row_running(self):
        self.two()
        self.events(self.work, start("prof-w1", 0, pid=321), end("prof-w1", 5, pid=321))
        self.status(self.work, 321, "prof-w1", status="idle")
        calls = []
        with self.alive_live_sessions(calls):
            got = {r["id"]: r for r in self.rows()}
        self.assertEqual((got["prof-w1"]["state"], got["prof-w1"]["profile"]), ("running", "work"))
        self.assertEqual(len(calls), 1)                     # one call over both folders

    def test_no_profiles_keeps_todays_live_sessions_arguments(self):
        real = tracker.live_sessions
        self.events(self.personal, start("prof-p1", 0), end("prof-p1", 5))
        with unittest.mock.patch.object(tracker, "live_sessions", lambda wsl=None: real(lambda p, t: True, wsl)), \
                unittest.mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual([r["id"] for r in self.rows()], ["prof-p1"])
            self.assertEqual(tracker.main(["asks"]), 0)

    def test_a_clear_alias_of_the_first_profile_survives(self):
        self.two()
        self.events(self.personal, start("prof-a1", 0, pid=66), end("prof-a1", 5, reason="clear", pid=66),
                    start("prof-a2", 5, pid=66, source="clear"))
        self.status(self.personal, 66, "prof-a1", status="idle")    # the file still holds the old id
        self.events(self.work, start("prof-w1", 0, pid=67))
        self.status(self.work, 67, "prof-w1", status="busy")
        with self.alive_live_sessions():
            got = {r["id"]: r for r in self.rows()}
        self.assertEqual(tracker._alias.get("prof-a1"), "prof-a2")
        self.assertEqual((got["prof-a2"]["state"], got["prof-w1"]["state"]), ("running", "running"))

    def test_a_non_ascii_label_reaches_the_rows(self):
        self.two(work_label="wörk")
        self.events(self.work, start("prof-w1", 0), end("prof-w1", 5))
        self.assertEqual({r["id"]: r["profile"] for r in self.rows()}["prof-w1"], "wörk")

    def test_machine_label_on_every_row_and_no_file_created(self):
        self.events(self.personal, start("prof-p1", 0), end("prof-p1", 5))
        self.events(self.work, start("prof-w1", 0), end("prof-w1", 5))
        mf = os.path.join(self.personal, "tracker-machine.json")
        for setup in (lambda: None, self.two):
            setup()
            self.assertEqual({r["machine"] for r in self.rows()}, {tracker.default_label()})
            self.assertFalse(os.path.exists(mf))
        write_json(mf, {"id": "0" * 32, "label": "office laptop", "timezone": "UTC"})
        self.assertEqual({r["machine"] for r in self.rows()}, {"office laptop"})
        write_json(mf, {"id": "0" * 32, "label": "x" * 25, "timezone": "UTC"})
        self.assertEqual({r["machine"] for r in self.rows()}, {tracker.default_label()})

    def test_key_files_are_never_opened(self):
        self.two()
        for folder, pid in ((self.personal, 9), (self.work, 8)):
            self.events(folder, start(f"prof-k{pid}", 0, pid=pid))
            self.status(folder, pid, f"prof-k{pid}", status="idle")
            with open(os.path.join(folder, "sessions", f"{pid}.abc.key"), "w") as f:
                f.write("k")
        opened, real_open = [], builtins.open

        def spy(file, *a, **kw):
            opened.append(str(file))
            return real_open(file, *a, **kw)
        with self.alive_live_sessions(), unittest.mock.patch("builtins.open", spy):
            rows = self.rows()
        self.assertEqual({r["id"] for r in rows}, {"prof-k9", "prof-k8"})
        self.assertTrue(any(f.endswith("9.json") for f in opened))
        self.assertEqual([f for f in opened if f.endswith(".key")], [])


# ---------------------------------------------------------------- Task 2: live path per profile

class LiveProfiles(Base):
    def setUp(self):
        super().setUp()
        tracker._ask_logged.clear()
        self.two()

    def reply(self, folder, sid, text):
        d = os.path.join(folder, "projects", "C--p")
        os.makedirs(d, exist_ok=True)
        f = os.path.join(d, sid + ".jsonl")
        lines = [{"type": "user", "message": {"role": "user", "content": "go"}},
                 {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}},
                 {"type": "system", "subtype": "turn_duration"}]
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(x, separators=(",", ":")) + "\n" for x in lines))
        return f

    def test_a_waiting_work_session_needs_you(self):
        self.status(self.work, 31, "prof-w31", status="waiting", waitingFor="approve Bash")
        got = tracker.needs_you(lambda p, t: True)
        self.assertIn("prof-w31", got)
        self.assertEqual(got["prof-w31"]["why"], "approve Bash")

    def test_an_idle_work_session_in_live_status_with_the_same_keys(self):
        self.status(self.personal, 30, "prof-p30", status="busy")
        self.status(self.work, 31, "prof-w31", status="idle")
        st = tracker.live_status(lambda p, t: True)
        self.assertEqual(set(st), {"available", "unknown", "sessions"})
        self.assertEqual(set(st["sessions"]), {"prof-p30", "prof-w31"})
        self.assertEqual(set(st["sessions"]["prof-w31"]), {"status", "waitingFor", "asks", "since"})
        self.assertEqual(st["sessions"]["prof-w31"]["status"], "idle")

    def test_a_work_session_that_asks_is_read_from_the_work_transcripts(self):
        self.status(self.work, 32, "prof-w32", status="idle")
        self.reply(self.work, "prof-w32", "Done.\n\nShall I push?")
        self.assertEqual(tracker.live_status(lambda p, t: True)["sessions"]["prof-w32"]["asks"], "Shall I push?")
        self.assertEqual(tracker.needs_you(lambda p, t: True)["prof-w32"]["why"], "asks: Shall I push?")

    def test_one_live_sessions_call_each(self):
        self.status(self.personal, 30, "prof-p30", status="idle")
        self.status(self.work, 31, "prof-w31", status="waiting")
        for fn in (tracker.live_status, tracker.needs_you):
            calls = []
            with self.alive_live_sessions(calls):
                fn(lambda p, t: True)
            self.assertEqual(len(calls), 1, fn)
            self.assertEqual(calls[0].get("dirs"), [self.personal, self.work])

    def test_key_files_are_never_opened(self):
        self.status(self.work, 31, "prof-w31", status="waiting")
        with open(os.path.join(self.work, "sessions", "31.abc.key"), "w") as f:
            f.write("k")
        opened, real_open = [], builtins.open

        def spy(file, *a, **kw):
            opened.append(str(file))
            return real_open(file, *a, **kw)
        with unittest.mock.patch("builtins.open", spy):
            self.assertIn("prof-w31", tracker.live_status(lambda p, t: True)["sessions"])
            self.assertIn("prof-w31", tracker.needs_you(lambda p, t: True))
        self.assertEqual([f for f in opened if f.endswith(".key")], [])

    def test_a_half_written_file_keeps_its_last_value_once(self):
        self.status(self.personal, 41, "prof-p41", status="waiting", waitingFor="input needed")
        self.status(self.work, 42, "prof-w42", status="idle")
        tracker.live_status(lambda p, t: True)
        with open(os.path.join(self.personal, "sessions", "41.json"), "w") as f:
            f.write('{"pid": 41, "sess')
        st = tracker.live_status(lambda p, t: True)["sessions"]
        self.assertEqual((st["prof-p41"]["status"], st["prof-w42"]["status"]), ("waiting", "idle"))
        st = tracker.live_status(lambda p, t: True)["sessions"]
        self.assertEqual(set(st), {"prof-w42"})

    def test_transcript_of_finds_a_work_transcript_after_collect(self):
        self.events(self.work, start("prof-w33", 0), end("prof-w33", 5))
        f = self.reply(self.work, "prof-w33", "Ok.")
        tracker.collect(show_all=True)
        self.assertEqual(os.path.normcase(tracker.transcript_of("prof-w33", "")), os.path.normcase(f))

    def test_asks_command_prints_the_asking_work_session(self):
        self.status(self.work, 33, "prof-w33", status="idle")
        self.reply(self.work, "prof-w33", "Shall I push?")
        out = io.StringIO()
        with self.alive_live_sessions(), unittest.mock.patch("sys.stdout", out):
            self.assertEqual(tracker.main(["asks"]), 0)
        self.assertIn("asks  n33: Shall I push?", out.getvalue())


CLEAR = "Remove-Item Env:CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue; "


class ResumePrefix(Base):
    def resume(self, sid, **kw):
        return {r["id"]: tracker.resume_cmd(r) for r in self.rows(**kw)}[sid]

    def test_a_work_row_gets_the_config_dir_prefix(self):
        self.events(self.personal, start("prof-p1", 0, cwd=self.tmp), end("prof-p1", 5))
        self.convo(self.personal, "prof-p1")
        self.events(self.work, start("prof-w1", 0, cwd=self.tmp), end("prof-w1", 5))
        self.convo(self.work, "prof-w1")
        self.two()
        self.assertEqual(self.resume("prof-w1"),
                         f'$env:CLAUDE_CONFIG_DIR = "{self.work}"; cd "{self.tmp}"; claude --resume "prof-w1"')
        self.assertEqual(self.resume("prof-p1"), CLEAR + f'cd "{self.tmp}"; claude --resume "prof-p1"')

    def test_a_default_row_without_a_folder_to_change_to_is_cleared_too(self):
        self.two()
        self.events(self.personal, start("prof-p2", 0, cwd=""), end("prof-p2", 5))
        self.convo(self.personal, "prof-p2")
        self.assertEqual(self.resume("prof-p2"), CLEAR + 'claude --resume "prof-p2"')

    def test_only_the_default_folder_configured_is_cleared_too(self):
        self.config(profiles=[{"dir": self.personal, "label": "personal"}])
        self.events(self.personal, start("prof-p1", 0, cwd=self.tmp), end("prof-p1", 5))
        self.convo(self.personal, "prof-p1")
        self.assertEqual(self.resume("prof-p1"), CLEAR + f'cd "{self.tmp}"; claude --resume "prof-p1"')

    def test_without_profiles_the_default_folder_gets_no_prefix(self):
        self.events(self.personal, start("prof-p1", 0, cwd=self.tmp), end("prof-p1", 5))
        self.convo(self.personal, "prof-p1")
        self.assertEqual(self.resume("prof-p1"), f'cd "{self.tmp}"; claude --resume "prof-p1"')

    def test_the_list_the_phone_view_and_the_page_show_the_cleared_command(self):
        self.two()
        self.events(self.personal, start("prof-p1", 0, cwd=self.tmp), end("prof-p1", 5))
        self.intents(self.personal, intent("prof-p1", 4, "park"))
        self.convo(self.personal, "prof-p1")
        want = CLEAR + f'cd "{self.tmp}"; claude --resume "prof-p1"'
        out = self.run_cli("list")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("resume: " + want, out.stdout)
        groups = tracker.phone_groups(self.rows(show_all=False), comments={})
        self.assertEqual([i["resume"] for _, items in groups for i in items], [want])
        self.assertIn("`" + want + "`", tracker.phone_markdown(groups))
        import tracker_web
        snap = tracker_web.snapshot(True, False, local=False)
        self.assertEqual([i["resume"] for g in snap["groups"].values() for i in g], [want])

    def legacy(self, *rows):
        write_json(os.path.join(self.personal, "tracker-legacy.json"), list(rows))
        return {l["name"]: tracker.legacy_resume(l) for l in self.collect()[1]}

    def test_a_legacy_row_uses_the_folder_its_conversation_is_saved_in(self):
        self.two()
        self.convo(self.work, "prof-lw")
        self.convo(self.personal, "prof-lp")
        got = self.legacy({"name": "lw", "session_id": "prof-lw", "cwd": self.tmp},
                          {"name": "lp", "session_id": "prof-lp", "cwd": self.tmp},
                          {"name": "gone", "session_id": "prof-lg", "cwd": self.tmp},
                          {"name": "named only", "cwd": ""})
        self.assertEqual(got, {
            "lw": f'$env:CLAUDE_CONFIG_DIR = "{self.work}"; cd "{self.tmp}"; claude --resume "prof-lw"',
            "lp": CLEAR + f'cd "{self.tmp}"; claude --resume "prof-lp"',
            "gone": CLEAR + f'cd "{self.tmp}"; claude --resume "prof-lg"',
            "named only": CLEAR + 'claude --resume "named only"'})
        import tracker_web
        snap = tracker_web.snapshot(True, False, local=False)
        self.assertEqual({o["name"]: o["resume"] for o in snap["legacy"]}, got)

    def test_a_legacy_row_without_profiles_keeps_todays_command(self):
        self.convo(self.personal, "prof-lp")
        self.assertEqual(self.legacy({"name": "lp", "session_id": "prof-lp", "cwd": self.tmp}),
                         {"lp": f'cd "{self.tmp}"; claude --resume "prof-lp"'})

    def test_one_configured_non_default_profile_also_gets_the_prefix(self):
        self.events(self.work, start("prof-w1", 0, cwd=self.tmp), end("prof-w1", 5))
        self.convo(self.work, "prof-w1")
        self.config(profiles=[{"dir": self.work, "label": "work"}])
        r = {r["id"]: r for r in self.rows()}["prof-w1"]
        self.assertEqual(r["profile"], "")
        self.assertEqual(tracker.resume_cmd(r),
                         f'$env:CLAUDE_CONFIG_DIR = "{self.work}"; cd "{self.tmp}"; claude --resume "prof-w1"')

    def test_no_profiles_with_claude_config_dir_keeps_todays_command(self):
        cfg, fake = os.path.join(self.tmp, "cfg"), os.path.join(self.tmp, "home")
        os.makedirs(fake)
        self.events(cfg, start("prof-c1", 0, cwd=self.tmp), end("prof-c1", 5))
        self.convo(cfg, "prof-c1")
        env = {k: v for k, v in os.environ.items() if k != "TRACKER_HOME"}
        env.update(CLAUDE_CONFIG_DIR=cfg, USERPROFILE=fake, HOME=fake)
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            inside = os.path.normcase(self.tmp + os.sep)
            self.assertTrue(os.path.normcase(tracker.default_home()).startswith(inside), tracker.default_home())
            self.assertTrue(os.path.normcase(tracker.home()).startswith(inside), tracker.home())
            self.assertEqual(self.resume("prof-c1"), f'cd "{self.tmp}"; claude --resume "prof-c1"')

    def test_wsl_rows_and_rows_without_source_dir_keep_todays_command(self):
        root = os.path.join(self.tmp, "root")
        wh = os.path.join(root, "home", "u", ".claude")
        write_json(os.path.join(self.personal, "tracker-wsl.json"), {"distro": "D", "user": "u", "root": root})
        self.events(wh, start("prof-x1", 0, pid=77, cwd="/home/u/proj"), end("prof-x1", 5, pid=77))
        self.config(profiles=[{"dir": self.work, "label": "work"}, {"dir": self.personal, "label": "personal"}])
        self.assertEqual(self.resume("prof-x1"), 'wsl -d D -u u --cd "/home/u/proj" -- bash -lic "claude --resume prof-x1"')
        self.assertEqual(tracker.resume_cmd({"id": "prof-n1", "cwd": self.tmp, "host": ""}),
                         f'cd "{self.tmp}"; claude --resume "prof-n1"')

    def test_config_dir_prefix(self):
        self.assertEqual(tracker.config_dir_prefix("D:\\w"), '$env:CLAUDE_CONFIG_DIR = "D:\\w"; ')


# ---------------------------------------------------------------- review 1: a CLI or page run from a work shell

class WorkShell(Base):
    """A run inside a work session: no TRACKER_HOME, CLAUDE_CONFIG_DIR = the work folder, and the user's home
    patched to the temp folder, so default_home() is <tmp>/.claude (self.personal), never the real ~/.claude."""

    def work_shell(self):
        env = {k: v for k, v in os.environ.items() if k not in ("TRACKER_HOME", "TRACKER_BACKUP")}
        env.update(CLAUDE_CONFIG_DIR=self.work, USERPROFILE=self.tmp, HOME=self.tmp)
        return env

    def enter(self):
        p = unittest.mock.patch.dict(os.environ, self.work_shell(), clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.assertEqual(os.path.normcase(tracker.default_home()), os.path.normcase(self.personal))
        self.assertEqual(os.path.normcase(tracker.home()), os.path.normcase(self.work))

    def log(self, folder, *lines):
        with open(os.path.join(folder, "tracker.log"), "w", encoding="utf-8") as f:
            f.write("".join(l + "\n" for l in lines))

    def test_last_error_reads_every_profile_log_and_names_the_profile(self):
        self.two()
        self.log(self.personal, at(5) + " hook error: personal-old")
        self.log(self.work, at(1) + " hook error: work-older", at(9) + " hook error: work-newest", at(20) + " backup: x")
        self.assertEqual(tracker.last_error(), "work: " + at(9) + " hook error: work-newest")
        self.enter()
        self.assertEqual(tracker.last_error(), "work: " + at(9) + " hook error: work-newest")
        self.log(self.personal, at(10) + " hook error: personal-new")
        self.assertEqual(tracker.last_error(), "personal: " + at(10) + " hook error: personal-new")

    def test_resume_prefix_is_decided_against_the_default_folder(self):
        self.two()
        self.events(self.personal, start("prof-p1", 0, cwd=self.tmp), end("prof-p1", 5))
        self.convo(self.personal, "prof-p1")
        self.events(self.work, start("prof-w1", 0, cwd=self.tmp), end("prof-w1", 5))
        self.convo(self.work, "prof-w1")
        self.enter()
        cmds = {r["id"]: tracker.resume_cmd(r) for r in self.rows()}
        self.assertEqual(cmds["prof-w1"],
                         f'$env:CLAUDE_CONFIG_DIR = "{self.work}"; cd "{self.tmp}"; claude --resume "prof-w1"')
        self.assertEqual(cmds["prof-p1"], CLEAR + f'cd "{self.tmp}"; claude --resume "prof-p1"')

    def test_list_in_a_work_shell_prints_the_prefix(self):
        self.two()
        self.events(self.work, start("prof-w1", 0, cwd=self.tmp), end("prof-w1", 5))
        self.convo(self.work, "prof-w1")
        out = subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), "list"], env=self.work_shell(),
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn(f'resume: $env:CLAUDE_CONFIG_DIR = "{self.work}"; cd "{self.tmp}"; claude --resume "prof-w1"',
                      out.stdout)

    def shared_files(self, folder):
        """ignore, areas, WSL, a legacy row and a comment, all in folder."""
        root = os.path.join(self.tmp, "root")
        wh = os.path.join(root, "home", "u", ".claude")
        self.events(wh, start("prof-x1", 0, pid=77, cwd="/home/u/proj"), end("prof-x1", 5, pid=77))
        write_json(os.path.join(folder, "tracker-wsl.json"), {"distro": "D", "user": "u", "root": root})
        write_json(os.path.join(folder, "tracker-legacy.json"), [{"name": "old-one", "cwd": os.path.join(self.tmp, "o")}])
        write_json(os.path.join(folder, "tracker-comments.json"), {"prof-w1": [{"id": "c1", "at": at(1), "text": "hi"}]})
        cfg = os.path.join(folder, "tracker-config.json")
        c = tracker.read_config(cfg)
        c.update(ignore=[os.path.join(self.tmp, "skip")], areas=[self.area()])
        write_json(cfg, c)

    def area(self):
        return {"name": "a1", "env": "windows", "folders": [self.tmp]}

    def test_shared_settings_and_data_come_from_the_default_folder(self):
        self.two()
        self.shared_files(self.personal)
        skip = os.path.join(self.tmp, "skip")
        self.events(self.work, start("prof-w1", 0, cwd=self.tmp), end("prof-w1", 5),
                    start("prof-w2", 6, cwd=skip), end("prof-w2", 7))
        self.enter()
        rows, legacy, _ = self.collect()
        self.assertEqual(sorted(r["id"] for r in rows), ["prof-w1", "prof-x1"])   # WSL read, ignore applied
        self.assertEqual([l["name"] for l in legacy], ["old-one"])
        self.assertEqual(tracker.comment_counts(), {"prof-w1": 1})
        self.assertEqual(tracker.read_config().get("areas"), [self.area()])
        import tracker_web
        self.assertEqual(tracker_web.areas(), [self.area()])
        self.assertEqual(list(tracker_web.read_comments()), ["prof-w1"])
        tracker.save_legacy([{"name": "saved"}])   # writers go to the same folder
        self.assertEqual([l["name"] for l in tracker.legacy_rows()], ["saved"])
        self.assertFalse(os.path.exists(os.path.join(self.work, "tracker-legacy.json")))

    def test_the_work_hook_applies_the_default_folders_ignore_list(self):
        self.two()
        self.shared_files(self.personal)
        hook = {"hook_event_name": "SessionStart", "session_id": "prof-w9", "cwd": os.path.join(self.tmp, "skip", "x")}
        env = self.work_shell()
        out = subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), "hook"], env=env,
                             input=json.dumps(hook), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.work, "session-events.jsonl")))
        hook["cwd"] = self.tmp
        subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), "hook"], env=env,
                       input=json.dumps(hook), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual([l["session_id"] for l in read_lines(os.path.join(self.work, "session-events.jsonl"))],
                         ["prof-w9"])   # session files stay per profile

    def test_without_profiles_a_work_shell_reads_its_own_folder_as_today(self):
        self.shared_files(self.work)
        self.events(self.work, start("prof-w1", 0, cwd=self.tmp), end("prof-w1", 5))
        self.convo(self.work, "prof-w1")
        self.enter()
        rows, legacy, _ = self.collect()
        self.assertEqual(sorted(r["id"] for r in rows), ["prof-w1", "prof-x1"])
        self.assertEqual([l["name"] for l in legacy], ["old-one"])
        self.assertEqual(tracker.comment_counts(), {"prof-w1": 1})

    def test_last_error_without_profiles_is_todays_line(self):
        self.log(self.personal, at(5) + " hook error: p")
        self.log(self.work, at(9) + " hook error: w")
        self.assertEqual(tracker.last_error(), at(5) + " hook error: p")
        self.enter()
        self.assertEqual(tracker.last_error(), at(9) + " hook error: w")


# ---------------------------------------------------------------- Task 3: machine file, time zone, backup

def no_zone_data(names=()):
    """zoneinfo.available_timezones() patched, so no test depends on this machine's zone data."""
    try:
        import zoneinfo  # noqa: F401
    except ImportError:
        raise unittest.SkipTest("no zoneinfo (Python 3.8)")
    return unittest.mock.patch("zoneinfo.available_timezones", return_value=set(names))


class MachineFile(Base):
    def mf(self):
        return os.path.join(self.personal, "tracker-machine.json")

    def raw(self):
        with open(self.mf(), "rb") as f:
            return f.read()

    def test_ensure_machine_creates_the_file_once(self):
        info = getattr(tracker, "ensure_machine", lambda: None)()
        self.assertTrue(os.path.exists(self.mf()))
        self.assertEqual(set(info), {"id", "label", "timezone", "new_install"})
        self.assertRegex(info["id"], r"\A[0-9a-f]{32}\Z")
        self.assertEqual(info["label"], tracker.default_label())
        self.assertTrue(tracker.valid_timezone(info["timezone"]))
        with open(self.mf(), encoding="utf-8") as f:
            self.assertEqual(json.load(f), info)
        before, mtime = self.raw(), os.stat(self.mf()).st_mtime_ns
        with unittest.mock.patch.object(tracker, "system_timezone", return_value="Asia/Tokyo"):
            self.assertEqual(tracker.ensure_machine(), info)
        self.assertEqual((self.raw(), os.stat(self.mf()).st_mtime_ns), (before, mtime))
        self.assertEqual(tracker.read_machine(), (info, ""))

    def test_no_file_reads_as_none_without_a_problem(self):
        self.assertEqual(tracker.read_machine(), (None, ""))
        self.assertEqual(tracker.machine_label(), tracker.default_label())
        self.assertFalse(os.path.exists(self.mf()))

    def test_an_unusable_file_is_never_rewritten(self):
        for text in ("", "{", "[]", '{"label": "x"}', '{"id": ""}', '{"id": 5}'):
            with open(self.mf(), "w", encoding="utf-8") as f:
                f.write(text)
            before = self.raw()
            self.assertIsNone(tracker.ensure_machine(), text)
            self.assertEqual(self.raw(), before)
            info, why = tracker.read_machine()
            self.assertIsNone(info)
            self.assertTrue(why, text)
            self.assertEqual(tracker.machine_label(), tracker.default_label())

    def test_eight_threads_make_one_file_with_one_id(self):
        import threading
        results, errors = [], []

        def run():
            try:
                results.append(tracker.ensure_machine())
            except Exception as e:   # the test fails below
                errors.append(e)
        threads = [threading.Thread(target=run) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual([n for n in os.listdir(self.personal) if n.startswith("tracker-machine")],
                         ["tracker-machine.json"])
        with open(self.mf(), encoding="utf-8") as f:
            the_id = json.load(f)["id"]
        self.assertTrue(any(results))
        self.assertEqual({r["id"] for r in results if r is not None}, {the_id})

    def test_another_process_never_sees_a_half_written_file(self):
        # What a second process would read at the moment the content is being written: either no file yet, or
        # the whole file; never an empty or partial one (that made a concurrent "machine" run exit 1).
        seen, real_dump = [], json.dump

        def dump(*a, **k):
            seen.append(tracker.read_machine())
            return real_dump(*a, **k)
        with unittest.mock.patch.object(tracker.json, "dump", dump):
            info = tracker.ensure_machine()
        self.assertIsNotNone(info)
        self.assertTrue(seen)
        self.assertEqual(seen, [(None, "")] * len(seen))
        self.assertEqual(tracker.read_machine(), (info, ""))
        self.assertEqual([n for n in os.listdir(self.personal) if "machine" in n], ["tracker-machine.json"])

    def test_a_file_made_by_another_process_first_is_kept(self):
        # The other process wins between our temp file and the final name: its file and id stay, ours is dropped.
        other = {"id": "b" * 32, "label": "other", "timezone": "UTC"}
        real_dump = json.dump

        def dump(*a, **k):
            with open(self.mf(), "w", encoding="utf-8") as f:
                real_dump(other, f)
            return real_dump(*a, **k)
        with unittest.mock.patch.object(tracker.json, "dump", dump):
            self.assertEqual(tracker.ensure_machine(), other)
        with open(self.mf(), encoding="utf-8") as f:
            self.assertEqual(json.load(f), other)
        self.assertEqual([n for n in os.listdir(self.personal) if "machine" in n], ["tracker-machine.json"])

    def test_without_hard_links_the_file_is_still_made_once(self):
        with unittest.mock.patch("os.link", side_effect=OSError("not supported")):
            info = tracker.ensure_machine()
            self.assertEqual(tracker.ensure_machine(), info)
        self.assertEqual(tracker.read_machine(), (info, ""))
        self.assertEqual([n for n in os.listdir(self.personal) if "machine" in n], ["tracker-machine.json"])

    def test_without_hard_links_a_file_still_being_written_is_waited_for(self):
        # Another process made the file (still empty) just before us; it finishes writing during our first wait.
        other = {"id": "c" * 32, "label": "other", "timezone": "UTC"}

        def link(*a):
            open(self.mf(), "w").close()
            raise OSError("not supported")

        def sleep(_):
            with open(self.mf(), "w", encoding="utf-8") as f:
                json.dump(other, f)
        with unittest.mock.patch("os.link", side_effect=link), \
                unittest.mock.patch.object(tracker.time, "sleep", side_effect=sleep):
            self.assertEqual(tracker.ensure_machine(), other)
        self.assertEqual([n for n in os.listdir(self.personal) if "machine" in n], ["tracker-machine.json"])

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_the_file_is_readable_by_others_as_before(self):
        old = os.umask(0o022)
        try:
            tracker.ensure_machine()
        finally:
            os.umask(old)
        self.assertEqual(os.stat(self.mf()).st_mode & 0o777, 0o644)

    def test_a_default_folder_that_is_a_file_gives_none(self):
        plain = os.path.join(self.tmp, "plain")
        with open(plain, "w") as f:
            f.write("x")
        with unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": plain}):
            self.assertIsNone(tracker.ensure_machine())

    def test_a_non_ascii_label_and_a_bom_are_read(self):
        label = "ö" * 24
        with open(self.mf(), "w", encoding="utf-8-sig") as f:
            json.dump({"id": "a" * 32, "label": label, "timezone": "UTC"}, f, ensure_ascii=False)
        self.assertEqual(tracker.machine_label(), label)
        self.assertEqual(tracker.read_machine()[0]["label"], label)
        self.assertEqual(tracker.ensure_machine()["id"], "a" * 32)


class TimeZone(unittest.TestCase):
    def test_valid_timezone_without_zone_data(self):
        with no_zone_data():
            for z in ("UTC", "Asia/Singapore", "America/Argentina/Buenos_Aires", "Etc/GMT+12", "Etc/GMT-14"):
                self.assertTrue(tracker.valid_timezone(z), z)
            for z in ("", None, 5, "Asia", "../etc/passwd", "Asia/Singapore; x", "a/b/c/d", "Asia/Singapore\n",
                      "/Asia/Singapore", "Asia//Singapore", "Asia/Sing apore"):
                self.assertFalse(tracker.valid_timezone(z), repr(z))

    def test_valid_timezone_checks_zone_data_when_there_is_some(self):
        with no_zone_data({"Asia/Singapore"}):
            self.assertTrue(tracker.valid_timezone("Asia/Singapore"))
            self.assertTrue(tracker.valid_timezone("UTC"))
            self.assertFalse(tracker.valid_timezone("Asia/Nowhere"))

    def test_windows_is_always_utc(self):
        with unittest.mock.patch.object(sys, "platform", "win32"), \
                unittest.mock.patch.dict(os.environ, {"TZ": "Asia/Singapore"}):
            self.assertEqual(tracker.system_timezone(), "UTC")

    def test_linux_detection(self):
        with tempfile.TemporaryDirectory() as root, no_zone_data():
            env = {k: v for k, v in os.environ.items() if k != "TZ"}
            with unittest.mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(tracker._posix_timezone(root=root), "")       # nothing found
                os.makedirs(os.path.join(root, "etc"))
                with open(os.path.join(root, "etc", "timezone"), "w") as f:
                    f.write("Asia/Tokyo\nsecond line\n")
                self.assertEqual(tracker._posix_timezone(root=root), "Asia/Tokyo")
            for tz, want in (("Asia/Singapore", "Asia/Singapore"), (":Europe/Paris", "Europe/Paris"),
                             ("not a zone", "Asia/Tokyo")):
                with unittest.mock.patch.dict(os.environ, {"TZ": tz}):
                    self.assertEqual(tracker._posix_timezone(root=root), want, tz)
            os.remove(os.path.join(root, "etc", "timezone"))
            zi = os.path.join(root, "usr", "share", "zoneinfo", "Europe")
            os.makedirs(zi)
            with open(os.path.join(zi, "Berlin"), "w") as f:
                f.write("x")
            try:
                os.symlink(os.path.join(zi, "Berlin"), os.path.join(root, "etc", "localtime"))
            except (OSError, NotImplementedError):
                return   # no symlinks without the right on Windows; the rest is checked
            with unittest.mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(tracker._posix_timezone(root=root), "Europe/Berlin")

    def test_failed_detection_gives_utc(self):
        with unittest.mock.patch.object(sys, "platform", "linux"), \
                unittest.mock.patch.object(tracker, "_posix_timezone", side_effect=OSError("x")):
            self.assertEqual(tracker.system_timezone(), "UTC")
        with unittest.mock.patch.object(sys, "platform", "linux"), \
                unittest.mock.patch.object(tracker, "_posix_timezone", return_value=""):
            self.assertEqual(tracker.system_timezone(), "UTC")

    def test_the_running_platform_gives_a_valid_zone(self):
        self.assertTrue(tracker.valid_timezone(tracker.system_timezone()))


class BackupSkipsMachineFile(Base):
    def setUp(self):
        super().setUp()
        self.remote, self.clone = os.path.join(self.tmp, "remote.git"), os.path.join(self.tmp, "clone")
        git = lambda *a: subprocess.run(["git", *a], capture_output=True, text=True, check=True).stdout
        git("init", "-q", "--bare", self.remote)
        git("clone", "-q", self.remote, self.clone)
        self.git = git
        ident = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",   # this temp repo only
                 "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
                 "TRACKER_BACKUP": self.clone}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.events(self.personal, start("prof-b1", 0), end("prof-b1", 5))

    def test_backup_never_copies_the_machine_file(self):
        info = tracker.ensure_machine()
        self.assertIsNotNone(info)
        mid = info["id"]
        ok, msg = tracker.run_backup()
        self.assertTrue(ok, msg)
        self.assertFalse(os.path.exists(os.path.join(self.clone, "tracker-machine.json")))
        files = self.git("-C", self.clone, "ls-files").split()
        self.assertIn(f"machines/{mid}/session-events.jsonl", files)
        self.assertIn(f"machines/{mid}/machine-settings.json", files)   # the allow-listed copy only
        self.assertNotIn("tracker-machine.json", self.git("-C", self.clone, "ls-files"))
        settings = json.loads(self.git("-C", self.clone, "show", f"HEAD:machines/{mid}/machine-settings.json"))
        self.assertNotIn("new_install", settings)

    def test_backup_in_a_work_shell_copies_the_shared_files_of_the_default_folder(self):
        self.two()
        write_json(os.path.join(self.personal, "tracker-legacy.json"), [{"name": "old-one"}])
        write_json(os.path.join(self.personal, "tracker-comments.json"), {"prof-b1": []})
        self.events(self.work, start("prof-w1", 0), end("prof-w1", 5))
        write_json(os.path.join(self.personal, "tracker-machine.json"), {"id": "m1"})
        env = {k: v for k, v in os.environ.items() if k != "TRACKER_HOME"}
        env.update(CLAUDE_CONFIG_DIR=self.work, USERPROFILE=self.tmp, HOME=self.tmp)
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(os.path.normcase(tracker.default_home()), os.path.normcase(self.personal))
            ok, msg = tracker.run_backup()
        self.assertTrue(ok, msg)
        files = self.git("-C", self.clone, "ls-files").split()
        for name in ("tracker-legacy.json", "tracker-comments.json", "tracker-config.json"):
            self.assertIn("machines/m1/" + name, files)
        # both profiles are backed up whatever shell runs it: the default folder's at the top of machines/<id>/,
        # the work profile's under profiles/<its folder>/
        self.assertIn("prof-b1", self.git("-C", self.clone, "show", "HEAD:machines/m1/session-events.jsonl"))
        work = f"HEAD:machines/m1/profiles/{tracker.profile_folder('work')}/session-events.jsonl"
        self.assertIn("prof-w1", self.git("-C", self.clone, "show", work))

    def test_backup_does_not_create_the_machine_file(self):
        ok, msg = tracker.run_backup()
        self.assertEqual((ok, msg), (False, "backup failed: " + tracker.BACKUP_NO_ID))
        self.assertFalse(os.path.exists(os.path.join(self.personal, "tracker-machine.json")))


# ---------------------------------------------------------------- Task 1: no-profiles output equals the baseline

def _git(*a):
    r = subprocess.run(["git", "-C", ROOT, *a], capture_output=True)
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else None


def _baseline():
    """The commit before v2 (8a54348) as seen from HEAD, or None when it cannot be
    found or equals HEAD (then the diff would compare the file with itself)."""
    head = _git("rev-parse", "HEAD")
    base = _git("merge-base", "HEAD", "8a54348b714e815dcbb9823a7865ab0463c46932")   # main before v2
    return base if head and base and base != head else None


class GoldenNoProfiles(unittest.TestCase):
    """With no "profiles" and no machine file, today's list output must not change (COMP-01)."""

    @classmethod
    def setUpClass(cls):
        cls.base = _baseline()
        if not cls.base:
            raise unittest.SkipTest("no baseline commit (no git, commit 8a54348 missing, or HEAD is that commit)")
        old = subprocess.run(["git", "-C", ROOT, "show", cls.base + ":tracker.py"], capture_output=True)
        if old.returncode != 0 or not old.stdout:
            raise unittest.SkipTest("cannot read the baseline tracker.py")
        cls.tmp = tempfile.mkdtemp()
        cls.old = os.path.join(cls.tmp, "old", "tracker.py")
        os.makedirs(os.path.dirname(cls.old))
        with open(cls.old, "wb") as f:
            f.write(old.stdout)
        cls.home = os.path.join(cls.tmp, ".claude")
        cls.fixture()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    @classmethod
    def fixture(cls):
        h, tmp = cls.home, cls.tmp
        proj = os.path.join(tmp, "proj")
        os.makedirs(proj)
        with open(os.path.join(proj, "HANDOFF.md"), "w", encoding="utf-8") as f:
            f.write("Owner: prof-g2 (g2)\n## Next steps\n1. do the thing\n2. then this\n")
        write_jsonl(os.path.join(h, "session-events.jsonl"), [
            start("prof-g1", 0, pid=0, cwd=tmp), end("prof-g1", 5, pid=0),
            start("prof-g2", 10, pid=0, cwd=proj), end("prof-g2", 15, pid=0),
            start("prof-g3", 20, pid=0, cwd=tmp), end("prof-g3", 25, pid=0),
            start("prof-g4", 30, pid=41, cwd=tmp), end("prof-g4", 35, reason="clear", pid=41),
            start("prof-g5", 35, pid=41, source="clear", cwd=tmp), end("prof-g5", 40, pid=41),
            start("prof-g6", 45, pid=0, cwd=tmp, entry="sdk-cli"), end("prof-g6", 50, pid=0),
            start("prof-g7", 55, pid=0, cwd=tmp)])
        with open(os.path.join(h, "session-events.jsonl"), "a", encoding="utf-8") as f:
            f.write("{broken\n")
        convo(h, *(f"prof-g{n}" for n in range(1, 8)), "prof-gd")   # RES-01: every row has a conversation
        write_jsonl(os.path.join(h, "session-intent.jsonl"), [
            intent("prof-g2", 16, "park", name="parked one"), intent("prof-g3", 26, "done", name="done one")])
        for sid, usd in (("prof-g1", 0.5), ("prof-g4", 1.25), ("prof-g5", 2.0)):
            write_json(os.path.join(h, "session-cost", sid + ".json"), {"cost_usd": usd})
        write_json(os.path.join(h, "tracker-legacy.json"),
                   [{"name": "Old one", "cwd": tmp}, {"name": "v4.1 batch", "cwd": tmp}])
        root = os.path.join(tmp, "root")
        wh = os.path.join(root, "home", "u", ".claude")
        write_json(os.path.join(h, "tracker-wsl.json"), {"distro": "D", "user": "u", "root": root})
        write_jsonl(os.path.join(wh, "session-events.jsonl"),
                    [start("prof-gx", 0, pid=77, cwd="/home/u/proj"), end("prof-gx", 5, pid=77)])
        write_json(os.path.join(wh, "session-cost", "prof-gx.json"), {"cost_usd": 0.25})
        write_json(os.path.join(h, "sessions", "4194300.json"),
                   {"pid": 4194300, "sessionId": "prof-gd", "cwd": tmp, "startedAt": MS, "kind": "interactive",
                    "entrypoint": "cli", "status": "idle"})
        with open(os.path.join(h, "sessions", "4194300.abc.key"), "w") as f:
            f.write("k")
        write_json(os.path.join(h, "tracker-config.json"), {"ignore": ["~/never-tracked"]})

    def run_both(self, *args):
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "TRACKER_BACKUP")}
        env["TRACKER_HOME"] = self.home
        out = []
        for script in (self.old, os.path.join(ROOT, "tracker.py")):
            r = subprocess.run([sys.executable, script, *args], env=env, capture_output=True, cwd=self.tmp)
            self.assertEqual(r.returncode, 0, r.stderr)
            out.append(r.stdout)
        return out

    def test_list_all_prints_the_same_bytes(self):
        old, new = self.run_both("list", "--all")
        self.assertIn(b"prof-g", old)            # the fixture is read
        self.assertEqual(new, old)

    def test_list_all_json_gives_the_same_rows(self):
        old, new = (json.loads(x.decode("utf-8")) for x in self.run_both("list", "--all", "--json"))
        self.assertGreaterEqual(len(old["sessions"]), 7)
        self.assertTrue(any(r["host"] == "wsl" for r in old["sessions"]))
        self.assertTrue(old["legacy"])
        drop = ("machine", "profile", "source_dir", "no_conversation", "resume_id", "hooked", "nothing_yet",
                "aborted")
        self.assertEqual([{k: v for k, v in r.items() if k not in drop} for r in new["sessions"]], old["sessions"])
        self.assertEqual(new["legacy"], old["legacy"])
        self.assertFalse(os.path.exists(os.path.join(self.home, "tracker-machine.json")))


if __name__ == "__main__":
    unittest.main()
